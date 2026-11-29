"""Stops that close a fixed quantity follow the leg's size — StockCoin fixture, no network.

lib/order_stockcoin.resize_protective_orders, lib/venue_wiring.resize_protection and the
reconciler's call after a completed round, against an in-memory StockCoin (requests is replaced
for the whole run; open STOP rows carry clientOrderId and origQty as measured live in T8).

Asserts:
1. Every venue_traits venue with fixed_qty_stops ships lib/order_<id>.resize_protective_orders;
   StockCoin is one of them.
2. The lib: each stop it placed on the leg ('rc…') is re-placed at its trigger for the
   contracts held, new before the old one is cancelled; a user's stop and the other leg's are not
   touched; no own stop, a flat leg, or stops already at size → nothing sent; a failed placement
   leaves the old stop and the next pass finishes without a duplicate; an old stop still listed
   after its cancel, or a re-placed one listed at another size, is ProtectionFailed; HALT sends
   nothing and cancels nothing.
3. venue_wiring: a leg seen the first time or unchanged is only recorded; a changed one is
   re-sized; a leg with no stop never gets one; a venue without the trait is not read; HALT and
   the restart stop keep the old size until they clear; a failure keeps the old size, sends one
   protect_resize_failed (P2) per leg per 6 h — Telegram only when the event did not land.
4. The reconciler calls it after a completed round, and its failure stays out of the round's.

Run: cd blave-agent && .venv/bin/python tests/check_protect_resize.py
"""
import ast
import importlib
import json
import os
import sys
import tempfile
import time
from urllib.parse import parse_qsl, urlsplit

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="protect-resize-"))  # guard's and venue_wiring's state/ land here
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = os.getcwd()

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


class Resp:
    def __init__(self, body, status=200):
        self.status_code = status
        self.text = json.dumps(body)

    def json(self):
        return json.loads(self.text)


VS = "NVDA-PERP-USDT"
LEG = {}      # (vsym, "LONG"|"SHORT") -> contracts
STOPS = {}    # orderId -> row as the open list answers it
POSTS, DELETES = [], []
FAULT = {}    # "post": Resp to answer the next STOP POSTs with; "keep": cancels that leave the row; "qty": listed qty


def _leg_rows(q):
    return [{"symbol": s, "side": sd, "position": str(n), "available": str(n), "lastPrice": "200"}
            for (s, sd), n in LEG.items() if n and (not q.get("side") or q["side"] == sd)
            and (not q.get("symbol") or q["symbol"] == s)]


def fake_request(method, url, headers=None, data=None, timeout=None, params=None):
    u = urlsplit(url)
    q = dict(parse_qsl(u.query))
    q.update(params or {})
    q.update(dict(parse_qsl(data)) if data else {})
    method = method.upper()
    if u.path.endswith("/time"):
        return Resp({"serverTime": int(time.time() * 1000)})
    if u.path.endswith("/futures/positions"):
        return Resp(_leg_rows(q))
    if u.path.endswith("/futures/orders/open"):
        if q.get("orderType") != "STOP":
            return Resp([])
        return Resp([dict(v) for v in STOPS.values() if not q.get("symbol") or v["symbol"] == q["symbol"]])
    if u.path.endswith("/futures/order") and method == "POST":
        POSTS.append(q)
        if "post" in FAULT:
            return FAULT["post"]
        oid = f"n{len(POSTS)}"
        STOPS[oid] = {"orderId": oid, "clientOrderId": q["clientOrderId"], "symbol": q["symbol"],
                      "side": q["side"], "orderType": "STOP", "status": "ORDER_NEW",
                      "triggerPrice": q["triggerPrice"], "origQty": FAULT.get("qty", q["quantity"])}
        return Resp(dict(STOPS[oid]))
    if u.path.endswith("/futures/order") and method == "DELETE":
        DELETES.append(q["orderId"])
        row = STOPS.get(q["orderId"]) if FAULT.get("keep") else STOPS.pop(q["orderId"], None)
        return Resp({**(row or {"orderId": q["orderId"]}), "status": "ORDER_NEW" if FAULT.get("keep") else "ORDER_CANCELED"})
    raise AssertionError(f"unmocked {method} {u.path}")


requests.request = fake_request
requests.get = lambda url, params=None, headers=None, timeout=None: fake_request("GET", url, headers, None, timeout, params)

from lib import guard, venue_traits, venue_wiring  # noqa: E402
from lib import order_stockcoin as order  # noqa: E402

order.time.sleep = lambda s: None
ENV = {"STOCKCOIN_API_KEY": "not-a-real-key", "STOCKCOIN_SECRET_KEY": "not-a-real-secret"}


def stop(oid, trigger, qty, side="SELL_CLOSE", cid=None, sym=VS):
    STOPS[oid] = {"orderId": oid, "clientOrderId": cid or f"rc26112900000{oid}", "symbol": sym, "side": side,
                  "orderType": "STOP", "status": "ORDER_NEW", "triggerPrice": trigger, "origQty": str(qty)}


def reset(long=0, short=0):
    LEG.clear()
    LEG.update({(VS, "LONG"): long, (VS, "SHORT"): short})
    STOPS.clear()
    FAULT.clear()
    del POSTS[:], DELETES[:]


def legs_of(side):
    return sorted((v["triggerPrice"], v["origQty"]) for v in STOPS.values() if v["side"] == side
                  and v["clientOrderId"].startswith("rc"))


# ── 1. the trait and the interface it promises ───────────────────────────────
fixed = venue_traits.venues("fixed_qty_stops")
check("stockcoin" in fixed, "StockCoin declares fixed_qty_stops", sorted(fixed))
for vid in sorted(fixed):
    mod = importlib.import_module(f"lib.order_{vid}")
    check(callable(getattr(mod, "resize_protective_orders", None)),
          f"{vid}: fixed_qty_stops ships lib/order_{vid}.resize_protective_orders")
check(not venue_traits.has("binance", "fixed_qty_stops") and not venue_traits.has("okx", "fixed_qty_stops"),
      "a venue that closes the whole position does not declare it")

# ── 2. the lib ───────────────────────────────────────────────────────────────
reset(long=2, short=3)
stop("sl", "170.5", 1)
stop("tp", "260.33", 1)
stop("app", "150", 1, cid="web_8812")                        # the user's own, from the StockCoin app
stop("sh", "250", 3, side="BUY_CLOSE")
res = order.resize_protective_orders(ENV, "NVDAUSDT", "long")
check(legs_of("SELL_CLOSE") == [("170.5", "2"), ("260.33", "2")] and "sl" not in STOPS and "tp" not in STOPS,
      "added to 2 contracts: SL and TP re-placed at their triggers for 2, the old ones cancelled", STOPS)
check(STOPS.get("app", {}).get("origQty") == "1" and STOPS.get("sh", {}).get("origQty") == "3",
      "the user's stop and the short leg's stop are not touched")
check(all(p["orderType"] == "STOP" and p["side"] == "SELL_CLOSE" and p["priceType"] == "MARKET"
          and p["clientOrderId"].startswith("rc") for p in POSTS) and len(POSTS) == 2,
      "re-placed as STOP SELL_CLOSE at market with an rc clientOrderId", POSTS)
check(res["contracts"] == 2 and sorted(a for a, _ in res["replaced"]) == ["sl", "tp"], "returns what it replaced", res)

DEL_BEFORE = []
_orig_cancel = order.cancel_algo_order


def cancel_seen(env, symbol, oid):
    DEL_BEFORE.append((oid, len(POSTS)))
    return _orig_cancel(env, symbol, oid)


reset(long=3)
stop("sl", "170", 2)
order.cancel_algo_order = cancel_seen
order.resize_protective_orders(ENV, "NVDAUSDT", "long")
order.cancel_algo_order = _orig_cancel
check(DEL_BEFORE == [("sl", 1)], "the new stop is placed before the old one is cancelled", DEL_BEFORE)

reset(long=1)
stop("sl", "170", 2)
order.resize_protective_orders(ENV, "NVDAUSDT", "long")
check(legs_of("SELL_CLOSE") == [("170", "1")], "reduced to 1 contract: the stop re-placed for 1", STOPS)

reset(long=2)
stop("app", "150", 1, cid="web_8812")
check(order.resize_protective_orders(ENV, "NVDAUSDT", "long") is None and not POSTS and not DELETES,
      "no stop of its own on the leg: None, nothing placed (a user's stop does not count)")

reset(long=0)
stop("sl", "170", 1)
check(order.resize_protective_orders(ENV, "NVDAUSDT", "long") is None and not POSTS and not DELETES,
      "a flat leg: None, nothing sent (the orphan sweep cancels its stops)")

reset(long=2)
stop("sl", "170", 2)
res = order.resize_protective_orders(ENV, "NVDAUSDT", "long")
check(res == {"contracts": 2, "replaced": []} and not POSTS and not DELETES, "stops already at size: kept", res)

reset(long=2)
stop("a_sl", "170", 1)
stop("b_tp", "260", 1)
_orig_post = order._request
n_post = []


def fail_second(method, path, env, params=None, retries=3):
    if method == "POST":
        n_post.append(1)
        if len(n_post) == 2:
            raise order.StockcoinError("stockcoin: -1131 Balance insufficient", code="-1131")
    return _orig_post(method, path, env, params, retries)


order._request = fail_second
try:
    order.resize_protective_orders(ENV, "NVDAUSDT", "long")
    check(False, "a failed placement raises")
except order.ProtectionFailed as e:
    check("after 1 done" in str(e) and "b_tp" in STOPS and "a_sl" not in STOPS,
          "a failed placement: ProtectionFailed, the first re-placed, the old TP still standing", (str(e), STOPS))
order._request = _orig_post
n_posts = len(POSTS)
order.resize_protective_orders(ENV, "NVDAUSDT", "long")
check(legs_of("SELL_CLOSE") == [("170", "2"), ("260", "2")] and len(POSTS) == n_posts + 1,
      "the next pass re-places only the TP: no second SL", (STOPS, POSTS[n_posts:]))

reset(long=2)
stop("sl", "170", 1)
FAULT["keep"] = True
try:
    order.resize_protective_orders(ENV, "NVDAUSDT", "long")
    check(False, "an old stop still listed after its cancel raises")
except order.ProtectionFailed as e:
    check("still open" in str(e) and "sl" in STOPS, "an old stop still listed after its cancel: ProtectionFailed", str(e))
FAULT.clear()
n_posts = len(POSTS)
order.resize_protective_orders(ENV, "NVDAUSDT", "long")
check(len(POSTS) == n_posts and legs_of("SELL_CLOSE") == [("170", "2")],
      "the next pass only cancels the old one: the new one is not placed twice", STOPS)

reset(long=2)
stop("sl", "170", 1)
FAULT["qty"] = "1"
try:
    order.resize_protective_orders(ENV, "NVDAUSDT", "long")
    check(False, "a re-placed stop listed at another size raises")
except order.ProtectionFailed as e:
    check("not at 2" in str(e), "read back: a re-placed stop listed at another size is ProtectionFailed", str(e))

reset(long=2)
stop("sl", "170", 1)
guard.trip_halt("test", "user")
try:
    order.resize_protective_orders(ENV, "NVDAUSDT", "long")
    check(False, "HALT refuses the re-size")
except order.ProtectionFailed as e:
    check(isinstance(e.__cause__, guard.Halted) and not POSTS and not DELETES and "sl" in STOPS,
          "HALT: ProtectionFailed caused by Halted, nothing placed and the old stop not cancelled")
guard.clear_halt("test")

# ── 3. venue_wiring.resize_protection ────────────────────────────────────────
VID = ["stockcoin"]
venue_wiring.read_env = lambda path=".env": ENV
venue_wiring.detect_venue = lambda env: VID[0]
EVENTS, TG, LANDED = [], [], [True]
import lib.events as events  # noqa: E402
import lib.notify as notify  # noqa: E402
events.emit = lambda t, **p: (EVENTS.append((t, p)), {"id": 1} if LANDED[0] else None)[1]
notify.send_text = lambda m: TG.append(m)


def saved():
    with open(venue_wiring.PROTECT_LEGS_PATH) as f:
        return json.load(f)


reset(long=2)
stop("sl", "170", 2)
check(venue_wiring.resize_protection() == [] and not POSTS and saved()["legs"] == {"NVDAUSDT|long": 0.0002},
      "first pass: the leg is recorded, nothing sent", saved())
check(venue_wiring.resize_protection() == [] and not POSTS, "unchanged: nothing sent")
LEG[(VS, "LONG")] = 3
check(venue_wiring.resize_protection() == ["NVDAUSDT|long"] and legs_of("SELL_CLOSE") == [("170", "3")]
      and saved()["legs"] == {"NVDAUSDT|long": 0.0003}, "added to 3: the stop re-placed for 3, size recorded", STOPS)

reset(long=2)
os.remove(venue_wiring.PROTECT_LEGS_PATH)
venue_wiring.resize_protection()
LEG[(VS, "LONG")] = 5
check(venue_wiring.resize_protection() == [] and not POSTS and not STOPS,
      "a leg with no stop changes size: no protective order is placed on it")

reset(long=2)
stop("sl", "170", 2)
os.remove(venue_wiring.PROTECT_LEGS_PATH)
venue_wiring.resize_protection()
LEG[(VS, "LONG")] = 0
venue_wiring.resize_protection()
check(not POSTS and saved()["legs"] == {}, "a leg gone flat is dropped, nothing re-placed")
LEG[(VS, "LONG")] = 4
venue_wiring.resize_protection()
check(not POSTS and saved()["legs"] == {"NVDAUSDT|long": 0.0004}, "reopened: recorded as a first sighting")

VID[0] = "binance"
_imp = venue_wiring.importlib.import_module
touched = []
venue_wiring.importlib.import_module = lambda n: (touched.append(n), _imp(n))[1]
check(venue_wiring.resize_protection() == [] and not touched, "a venue without the trait: no lib imported, nothing read")
venue_wiring.importlib.import_module = _imp
VID[0] = "stockcoin"

reset(long=2)
stop("sl", "170", 2)
os.remove(venue_wiring.PROTECT_LEGS_PATH)
venue_wiring.resize_protection()
LEG[(VS, "LONG")] = 3
guard.trip_halt("test", "user")
del EVENTS[:], TG[:]
venue_wiring.resize_protection()
check(not POSTS and not DELETES and saved()["legs"] == {"NVDAUSDT|long": 0.0002} and not EVENTS and not TG,
      "HALT: nothing sent, the old size kept, nobody told (the pass waits, it did not fail)")
guard.clear_halt("test")
_rs = guard.restart_stopped
guard.restart_stopped = lambda: True
venue_wiring.resize_protection()
check(not POSTS and saved()["legs"] == {"NVDAUSDT|long": 0.0002} and not EVENTS,
      "restart stop: nothing sent, the old size kept, nobody told")
guard.restart_stopped = _rs
os.makedirs("state", exist_ok=True)
with open(guard.ACCOUNT_GUARD_PATH, "w") as f:
    json.dump({"book_hold": {"venue": "stockcoin"}}, f)
venue_wiring.resize_protection()
check(not POSTS and saved()["legs"] == {"NVDAUSDT|long": 0.0002} and not EVENTS,
      "account hold on the venue: nothing sent, the old size kept, nobody told")
os.remove(guard.ACCOUNT_GUARD_PATH)
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170", "3")], "after 啟動下單 the change is taken up", STOPS)

reset(long=2)
stop("sl", "170", 2)
os.remove(venue_wiring.PROTECT_LEGS_PATH)
venue_wiring.resize_protection()
LEG[(VS, "LONG")] = 3
FAULT["post"] = Resp({"code": -1131, "msg": "Balance insufficient"}, status=400)
del EVENTS[:], TG[:]
venue_wiring.resize_protection()
check(len(EVENTS) == 1 and EVENTS[0][0] == "protect_resize_failed"
      and EVENTS[0][1].get("venue") == "stockcoin" and EVENTS[0][1].get("symbol") == "NVDAUSDT"
      and EVENTS[0][1].get("side") == "long" and EVENTS[0][1].get("error") and not TG,
      "a failure: one protect_resize_failed event (venue, symbol, side, error), no machine Telegram", EVENTS)
check(saved()["legs"] == {"NVDAUSDT|long": 0.0002} and "sl" in STOPS, "a failure keeps the old size and the old stop")
n_posts = len(POSTS)
venue_wiring.resize_protection()
check(len(EVENTS) == 1 and len(POSTS) == n_posts + 1, "still failing: retried, not told again inside 6 h")
st = saved()
st["alerted"]["NVDAUSDT|long"] -= venue_wiring.PROTECT_ALERT_EVERY_S + 1
with open(venue_wiring.PROTECT_LEGS_PATH, "w") as f:
    json.dump(st, f)
LANDED[0] = False
venue_wiring.resize_protection()
check(len(EVENTS) == 2 and len(TG) == 1 and "StockCoin" in TG[0] and "NVDAUSDT" in TG[0],
      "6 h on, told again; an event that did not land goes out on the machine's Telegram", TG)
LANDED[0] = True
FAULT.clear()
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170", "3")] and saved()["alerted"] == {} and len(EVENTS) == 2,
      "recovered: re-placed, the alert stamp cleared, nothing more sent")

# ── 4. the reconciler ────────────────────────────────────────────────────────
src = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read()
tree = ast.parse(src)
main = next(n for n in tree.body if isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'")
rounds = [t for t in ast.walk(main) if isinstance(t, ast.Try)
          and any("reconcile(" in ast.unparse(s) for s in t.body)]
calls = [ast.unparse(s) for t in rounds for s in t.body]
check(rounds and calls.index("_resize_protection()") > next(i for i, c in enumerate(calls) if "reconcile(" in c),
      "the main loop re-sizes after reconcile() returned, inside the completed-round branch", calls)
from manager import reconciler as rec  # noqa: E402
rec._hand_wired_routed = lambda: None
venue_wiring.resize_protection = lambda on_each=None: (_ for _ in ()).throw(RuntimeError("positions unreadable"))
try:
    rec._resize_protection()
    check(True, "a failing re-size pass is logged, never raised into the round")
except Exception as e:
    check(False, "a failing re-size pass is logged, never raised into the round", e)
seen = []
venue_wiring.resize_protection = lambda on_each=None: seen.append(on_each)
rec._hand_wired_routed = lambda: "capital"
rec._resize_protection()
check(not seen, "a round routed to a hand-wired broker skips it")
rec._hand_wired_routed = lambda: None
rec._resize_protection()
check(seen == [rec._progress], "the pass gets the progress stamp (hang watch)")

print(f"\n{'ALL OK' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
