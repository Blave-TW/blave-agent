"""Stops that close a fixed quantity follow the leg's size — StockCoin fixture, no network.

lib/order_stockcoin.resize_protective_orders, lib/venue_wiring.resize_protection and the
reconciler's call after a completed round, against an in-memory StockCoin (requests is replaced
for the whole run; open STOP rows carry clientOrderId and origQty, venue doc §4.6).

Asserts:
1. Every venue_traits venue with fixed_qty_stops ships lib/order_<id>.resize_protective_orders;
   StockCoin is one of them. guard.OWN_CID_RE: Blave's "rc" + 18 digits, a broker prefix in
   front allowed for search (the orphan sweep), nothing else.
2. The lib: each whole-leg stop it placed (origQty = the leg's last recorded size) is re-placed at
   its trigger (through format_price) for the leg's AVAILABLE contracts, new before the old one is
   cancelled; a stop covering part of the leg, a user's stop and the other leg's are not touched;
   no own stop, a flat leg, or stops already at size → nothing sent; every contract locked →
   ProtectionFailed; a failed placement leaves the old stop and the next pass finishes without a
   duplicate; an old stop still listed after its cancel, or a re-placed one listed at another
   size, is ProtectionFailed; HALT sends nothing and cancels nothing; a tick before every venue
   call. Replaced ids: cancel_algo_order(old id) cancels its successor too, across two resizes;
   an old stop gone before its cancel takes the new one with it.
3. venue_wiring: a leg seen the first time or unchanged is only recorded; a changed one is
   re-sized; a leg with no stop never gets one; a venue without the trait is not read; HALT, the
   restart stop and an account hold keep the old size until they clear, nobody told; a failure
   keeps the old size, sends one protect_not_resized (reason failed, change up|down) per leg per
   6 h; a part-covering stop sends one (reason partial); Telegram only when the event did not
   land, its words matching the change.
4. The reconciler calls it after a completed round, and its failure stays out of the round's.

Run: cd blave-agent && .venv/bin/python tests/check_protect_resize.py
"""
import ast
import importlib
import importlib.util
import itertools
import json
import math
import os
import shutil
import sys
import tempfile
import time
from urllib.parse import parse_qsl, urlsplit

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="protect-resize-"))  # guard's, the lib's and venue_wiring's state/ land here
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
AVAIL = {}    # same key -> available contracts, when a LIMIT close locks some
STOPS = {}    # orderId -> row as the open list answers it
POSTS, DELETES, SEQ = [], [], []
FAULT = {}    # "post": Resp for STOP POSTs; "keep": cancels leave the row; "qty": listed qty;
              # "fired": order ids a GET /futures/order answers as triggered and filled
_ids = itertools.count(1)


def _leg_rows(q):
    return [{"symbol": s, "side": sd, "position": str(n), "available": str(AVAIL.get((s, sd), n)),
             "lastPrice": str(FAULT.get("last", "200"))}
            for (s, sd), n in LEG.items() if n and (not q.get("side") or q["side"] == sd)
            and (not q.get("symbol") or q["symbol"] == s)]


def fake_request(method, url, headers=None, data=None, timeout=None, params=None):
    u = urlsplit(url)
    q = dict(parse_qsl(u.query))
    q.update(params or {})
    q.update(dict(parse_qsl(data)) if data else {})
    method = method.upper()
    SEQ.append("http")
    if u.path.endswith("/time"):
        return Resp({"serverTime": int(time.time() * 1000)})
    if u.path.endswith("/ticker/24hr"):
        return Resp([{"symbol": VS, "lastPrice": str(FAULT.get("last", "200"))}])
    if u.path.endswith("/contract/depth"):
        return Resp({"bids": [["199.99", "5"]], "asks": [["200.01", "5"]]})
    if u.path.endswith("/futures/positions"):
        return Resp(_leg_rows(q))
    if u.path.endswith("/futures/orders/open"):
        if q.get("orderType") != "STOP":
            return Resp([])
        return Resp([dict(v) for v in STOPS.values() if not q.get("symbol") or v["symbol"] == q["symbol"]])
    if u.path.endswith("/futures/order") and method == "GET":
        if q.get("orderId") in STOPS:
            return Resp(dict(STOPS[q["orderId"]]))
        if q.get("orderId") in FAULT.get("rejected", ()):
            return Resp({"orderId": q.get("orderId"), "symbol": q.get("symbol"), "orderType": "STOP",
                         "status": "ORDER_REJECTED", "executedQty": "0"})
        fired = q.get("orderId") in FAULT.get("fired", ())
        return Resp({"orderId": q.get("orderId"), "symbol": q.get("symbol"), "orderType": "STOP",
                     "status": "ORDER_FILLED" if fired else "ORDER_CANCELED", "executedQty": "2" if fired else "0"})
    if u.path.endswith("/futures/order") and method == "POST":
        POSTS.append(q)
        if "post" in FAULT:
            return FAULT["post"]
        oid = f"n{next(_ids)}"
        STOPS[oid] = {"orderId": oid, "clientOrderId": q["clientOrderId"], "symbol": q["symbol"],
                      "side": q["side"], "orderType": "STOP", "status": "ORDER_NEW",
                      "triggerPrice": q["triggerPrice"], "origQty": FAULT.get("qty", q["quantity"])}
        return Resp(dict(STOPS[oid]))
    if u.path.endswith("/futures/order") and method == "DELETE":
        DELETES.append(q["orderId"])
        row = STOPS.get(q["orderId"]) if FAULT.get("keep") else STOPS.pop(q["orderId"], None)
        if row is None:
            return Resp({"code": -2013, "msg": "Order does not exist."}, status=400)
        return Resp({**row, "status": "ORDER_NEW" if FAULT.get("keep") else "ORDER_CANCELED"})
    raise AssertionError(f"unmocked {method} {u.path}")


requests.request = fake_request
requests.get = lambda url, params=None, headers=None, timeout=None: fake_request("GET", url, headers, None, timeout, params)

from lib import guard, venue_traits, venue_wiring  # noqa: E402
from lib import order_stockcoin as order  # noqa: E402

order.time.sleep = lambda s: None
ENV = {"STOCKCOIN_API_KEY": "not-a-real-key", "STOCKCOIN_SECRET_KEY": "not-a-real-secret"}
C = 0.0001   # base per contract


def stop(oid, trigger, qty, side="SELL_CLOSE", cid=None, sym=VS):
    STOPS[oid] = {"orderId": oid, "clientOrderId": cid or f"rc261129031500{next(_ids):06d}", "symbol": sym,
                  "side": side, "orderType": "STOP", "status": "ORDER_NEW", "triggerPrice": trigger,
                  "origQty": str(qty)}


def reset(long=0, short=0):
    LEG.clear()
    LEG.update({(VS, "LONG"): long, (VS, "SHORT"): short})
    AVAIL.clear()
    STOPS.clear()
    FAULT.clear()
    del POSTS[:], DELETES[:], SEQ[:]
    for p in (order.SUCCESSORS_PATH,):
        if os.path.exists(p):
            os.remove(p)
    for d in ("WHOLE_STOPS_DIR", "PART_STOPS_DIR", "STOP_RECORDS_DIR"):
        shutil.rmtree(getattr(order, d, "state/none"), ignore_errors=True)


def legs_of(side):
    return sorted((v["triggerPrice"], v["origQty"]) for v in STOPS.values() if v["side"] == side
                  and guard.OWN_CID_RE.fullmatch(v["clientOrderId"]))


def resize(was, direction="long", **kw):
    return order.resize_protective_orders(ENV, "NVDAUSDT", direction, was_qty=was * C, **kw)


# ── 1. the trait, the interface it promises, the id ──────────────────────────
fixed = venue_traits.venues("fixed_qty_stops")
check("stockcoin" in fixed, "StockCoin declares fixed_qty_stops", sorted(fixed))
for vid in sorted(fixed):
    mod = importlib.import_module(f"lib.order_{vid}")
    check(callable(getattr(mod, "resize_protective_orders", None)),
          f"{vid}: fixed_qty_stops ships lib/order_{vid}.resize_protective_orders")
check(not venue_traits.has("binance", "fixed_qty_stops") and not venue_traits.has("okx", "fixed_qty_stops"),
      "a venue that closes the whole position does not declare it")
R = guard.OWN_CID_RE
check(R.fullmatch(order._cid()) and R.search("rc261129031500123456") and R.search("x-52DDFAFNrc261129031500123456")
      and R.search("t-rc261129031500123456"),
      "OWN_CID_RE: the lib's own cid whole; behind a broker prefix for search")
check(not any(R.fullmatch(c) for c in ("rc12345", "rc73cfc0461a2d4fd8", "web_rc261129031500123456",
                                        "rc2611290315001234567", "x-52DDFAFNrc261129031500123456"))
      and not R.search("rc261129031500123456x"),
      "OWN_CID_RE: a short, hex, prefixed (whole match) or trailing id is not ours")

# ── 2. the lib ───────────────────────────────────────────────────────────────
reset(long=2, short=3)
order._sync_time(ENV)
stop("sl", "170.5", 1)
stop("tp", "260.33", 1)
stop("app", "150", 1, cid="web_8812")                        # the user's own, from the StockCoin app
stop("sh", "250", 3, side="BUY_CLOSE")
res = resize(1)
check(legs_of("SELL_CLOSE") == [("170.50", "2"), ("260.33", "2")] and "sl" not in STOPS and "tp" not in STOPS,
      "added to 2 contracts: SL and TP re-placed at their triggers (format_price) for 2, old ones cancelled", STOPS)
check(STOPS.get("app", {}).get("origQty") == "1" and STOPS.get("sh", {}).get("origQty") == "3",
      "the user's stop and the short leg's stop are not touched")
check(all(p["orderType"] == "STOP" and p["side"] == "SELL_CLOSE" and p["priceType"] == "MARKET"
          and R.fullmatch(p["clientOrderId"]) for p in POSTS) and len(POSTS) == 2,
      "re-placed as STOP SELL_CLOSE at market with the lib's own clientOrderId", POSTS)
check(res["contracts"] == 2 and sorted(a for a, _ in res["replaced"]) == ["sl", "tp"] and res["partial"] == [],
      "returns what it replaced", res)

reset(long=2)
stop("sl", "170.500000000", 1)
resize(1)
check([p["triggerPrice"] for p in POSTS] == ["170.50"] and legs_of("SELL_CLOSE") == [("170.50", "2")],
      "a trigger listed with trailing zeros is sent at the book's decimals and reads back", POSTS)

reset(long=3)
stop("sl", "170", 2)
order_seq = []
_cs = order._cancel_stop
order._cancel_stop = lambda env, symbol, oid: (order_seq.append((oid, len(POSTS))), _cs(env, symbol, oid))[1]
resize(2)
order._cancel_stop = _cs
check(order_seq == [("sl", 1)], "the new stop is placed before the old one is cancelled", order_seq)

reset(long=1)
stop("sl", "170", 2)
resize(2)
check(legs_of("SELL_CLOSE") == [("170.00", "1")], "reduced to 1 contract: the stop re-placed for 1", STOPS)

reset(long=3)
AVAIL[(VS, "LONG")] = 2
stop("sl", "170", 1)
resize(1)
check(legs_of("SELL_CLOSE") == [("170.00", "2")],
      "a LIMIT close locks one of 3: re-placed for the 2 available (place_protective_orders' count)", STOPS)
reset(long=3)
AVAIL[(VS, "LONG")] = 0
stop("sl", "170", 1)
try:
    resize(1)
    check(False, "every contract locked raises")
except order.ProtectionFailed as e:
    check("locked" in str(e) and not POSTS and "sl" in STOPS, "every contract locked: ProtectionFailed, nothing sent")

reset(long=4)
stop("whole", "170", 2)
stop("half", "260", 1)
res = resize(2)
check(legs_of("SELL_CLOSE") == [("170.00", "4"), ("260", "1")] and res["partial"] == ["half"]
      and [a for a, _ in res["replaced"]] == ["whole"],
      "a stop covering part of the leg (1 of 2) is left as it is and returned under partial", (STOPS, res))
reset(long=4)
stop("half", "260", 1)
res = resize(2)
check(not POSTS and not DELETES and res["partial"] == ["half"] and res["replaced"] == [],
      "only a part-covering stop: nothing sent")

reset(long=2)
stop("app", "150", 1, cid="web_8812")
stop("hex", "160", 1, cid="rc73cfc0461a2d4fd8")
check(resize(1) is None and not POSTS and not DELETES,
      "no stop of its own on the leg: None, nothing placed (a user's or an unknown-format id does not count)")

reset(long=0)
stop("sl", "170", 1)
check(resize(1) is None and not POSTS and not DELETES, "a flat leg: None, nothing sent (the orphan sweep cancels its stops)")

reset(long=2)
stop("sl", "170", 2)
res = resize(1)
check(res["replaced"] == [] and not POSTS and not DELETES, "stops already at size: kept", res)

reset(long=2)
stop("a_sl", "170", 1)
stop("b_tp", "260", 1)
_orig_req = order._request
n_post = []


def fail_second(method, path, env, params=None, retries=3):
    if method == "POST":
        n_post.append(1)
        if len(n_post) == 2:
            raise order.StockcoinError("stockcoin: -1131 Balance insufficient", code="-1131")
    return _orig_req(method, path, env, params, retries)


order._request = fail_second
try:
    resize(1)
    check(False, "a failed placement raises")
except order.ProtectionFailed as e:
    check("after 1 done" in str(e) and "b_tp" in STOPS and "a_sl" not in STOPS,
          "a failed placement: ProtectionFailed, the first re-placed, the old TP still standing", (str(e), STOPS))
order._request = _orig_req
n_posts = len(POSTS)
resize(1)
check(legs_of("SELL_CLOSE") == [("170.00", "2"), ("260.00", "2")] and len(POSTS) == n_posts + 1,
      "the next pass re-places only the TP: no second SL", (STOPS, POSTS[n_posts:]))

reset(long=2)
stop("sl", "170", 1)
FAULT["keep"] = True
try:
    resize(1)
    check(False, "an old stop still listed after its cancel raises")
except order.ProtectionFailed as e:
    check("still open" in str(e) and "sl" in STOPS, "an old stop still listed after its cancel: ProtectionFailed", str(e))
FAULT.clear()
n_posts = len(POSTS)
resize(1)
check(len(POSTS) == n_posts and legs_of("SELL_CLOSE") == [("170.00", "2")],
      "the next pass only cancels the old one: the new one is not placed twice", STOPS)

reset(long=2)
stop("sl", "170", 1)
FAULT["qty"] = "1"
try:
    resize(1)
    check(False, "a re-placed stop listed at another size raises")
except order.ProtectionFailed as e:
    check("not at 2" in str(e), "read back: a re-placed stop listed at another size is ProtectionFailed", str(e))

reset(long=2)
stop("sl", "170", 1)
guard.trip_halt("test", "user")
try:
    resize(1)
    check(False, "HALT refuses the re-size")
except order.ProtectionFailed as e:
    check(isinstance(e.__cause__, guard.Halted) and not POSTS and not DELETES and "sl" in STOPS,
          "HALT: ProtectionFailed caused by Halted, nothing placed and the old stop not cancelled")
guard.clear_halt("test")

reset(long=2)
stop("sl", "170", 1)
stop("tp", "260", 1)
del SEQ[:]
resize(1, on_each=lambda: SEQ.append("tick"))
pairs = list(zip(SEQ, SEQ[1:]))
check(SEQ and SEQ[0] == "tick" and ("http", "http") not in pairs,
      "a tick before every venue call (hang watch)", SEQ)

# replaced ids: a monitor holding the old id still moves its stop
reset(long=2)
stop("A", "170", 1)
resize(1)
(_, b), = [r for r in order._successors().items()]
LEG[(VS, "LONG")] = 3
resize(2)
c = [k for k, v in STOPS.items() if v["triggerPrice"] == "170.00"]
check(order._successors().get("A") == b and order._successors().get(b) == c[0],
      "two resizes: A → B → C noted", order._successors())
out = order.cancel_algo_order(ENV, "NVDAUSDT", "A")
check(out["status"] == "order_not_found" and not legs_of("SELL_CLOSE")
      and [x["order_id"] for x in out["successors"]] == [b, c[0]],
      "cancel_algo_order(A) after two resizes cancels the stop standing in for it", (out, STOPS))
check(order._successors().get("A") == b, "cancel_algo_order only reads the record (the reconciler alone writes it)",
      order._successors())
check(order.prune_successors(ENV) == 0 and order._successors().get("A") == b,
      "prune_successors: an empty open list (a venue answering nothing) drops nothing", order._successors())
stop("other", "150", 1, side="BUY_CLOSE")
check(order.prune_successors(ENV) == 2 and order._successors() == {},
      "prune_successors: a chain whose last stop is gone is dropped", order._successors())
stop("Z", "150", 1)
order._note_successor("Y", "Z")
check(order.prune_successors(ENV) == 0 and order._successors() == {"Y": "Z"},
      "prune_successors: a chain ending in an open stop is kept", order._successors())

reset(long=2)
stop("A", "170", 1)
_cs = order._cancel_stop
gone = []


def cancelled_by_owner(env, symbol, oid):
    if oid == "A" and not gone:
        gone.append(STOPS.pop("A"))       # the monitor cancelled A between the read and our cancel
    return _cs(env, symbol, oid)


order._cancel_stop = cancelled_by_owner
res = resize(1)
order._cancel_stop = _cs
check(not legs_of("SELL_CLOSE") and res["replaced"] == [],
      "an old stop gone before its cancel (its owner moved it): the new one is cancelled too", (STOPS, res))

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


def fresh(long, *stops):
    reset(long=long)
    for s in stops:
        stop(*s)
    if os.path.exists(venue_wiring.PROTECT_LEGS_PATH):
        os.remove(venue_wiring.PROTECT_LEGS_PATH)
    venue_wiring.resize_protection()
    del EVENTS[:], TG[:]


fresh(2, ("sl", "170", 2))
check(not POSTS and saved()["legs"] == {"NVDAUSDT|long": 0.0002}, "first pass: the leg is recorded, nothing sent", saved())
check(venue_wiring.resize_protection() == [] and not POSTS, "unchanged: nothing sent")
LEG[(VS, "LONG")] = 3
check(venue_wiring.resize_protection() == ["NVDAUSDT|long"] and legs_of("SELL_CLOSE") == [("170.00", "3")]
      and saved()["legs"] == {"NVDAUSDT|long": 0.0003}, "added to 3: the stop re-placed for 3, size recorded", STOPS)
check(not EVENTS and not TG, "a clean re-size tells nobody")

fresh(2)
LEG[(VS, "LONG")] = 5
check(venue_wiring.resize_protection() == [] and not POSTS and not STOPS,
      "a leg with no stop changes size: no protective order is placed on it")

fresh(2, ("sl", "170", 2))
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

fresh(2, ("sl", "170", 2))
LEG[(VS, "LONG")] = 3
guard.trip_halt("test", "user")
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
check(legs_of("SELL_CLOSE") == [("170.00", "3")], "after 啟動下單 the change is taken up", STOPS)

fresh(2, ("sl", "170", 2))
LEG[(VS, "LONG")] = 3
FAULT["post"] = Resp({"code": -1131, "msg": "Balance insufficient"}, status=400)
venue_wiring.resize_protection()
ev = EVENTS[0][1] if EVENTS else {}
check(len(EVENTS) == 1 and EVENTS[0][0] == "protect_not_resized" and ev.get("venue") == "stockcoin"
      and ev.get("symbol") == "NVDAUSDT" and ev.get("side") == "long" and ev.get("reason") == "failed"
      and ev.get("change") == "up" and ev.get("error") and not TG,
      "a failure: one protect_not_resized (venue, symbol, side, reason failed, change up, error), no Telegram", EVENTS)
check(saved()["legs"] == {"NVDAUSDT|long": 0.0002} and "sl" in STOPS, "a failure keeps the old size and the old stop")
n_posts = len(POSTS)
venue_wiring.resize_protection()
check(len(EVENTS) == 1 and len(POSTS) == n_posts + 1, "still failing: retried, not told again inside 6 h")
st = saved()
st["alerted"]["NVDAUSDT|long|failed"] -= venue_wiring.PROTECT_ALERT_EVERY_S + 1
with open(venue_wiring.PROTECT_LEGS_PATH, "w") as f:
    json.dump(st, f)
LANDED[0] = False
venue_wiring.resize_protection()
check(len(EVENTS) == 2 and len(TG) == 1 and "StockCoin" in TG[0] and "NVDAUSDT 多單" in TG[0]
      and "多出來的部分沒有交易所停損" in TG[0] and "比部位多" not in TG[0] and "停損停利單還是舊數量" in TG[0],
      "6 h on, told again; an event that did not land goes out on Telegram, the grown-leg sentence", TG)
LANDED[0] = True
FAULT.clear()
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170.00", "3")] and saved()["alerted"] == {} and len(EVENTS) == 2,
      "recovered: re-placed, the alert stamp cleared, nothing more sent")

fresh(3, ("sl", "170", 3))
LEG[(VS, "LONG")] = 2
FAULT["post"] = Resp({"code": -1131, "msg": "Balance insufficient"}, status=400)
LANDED[0] = False
venue_wiring.resize_protection()
LANDED[0] = True
FAULT.clear()
check(EVENTS and EVENTS[0][1].get("change") == "down" and TG and "停損單數量比部位多" in TG[0]
      and "多出來的部分" not in TG[0], "a reduced leg: change down, the shrunk-leg sentence", (EVENTS, TG))

fresh(4, ("whole", "170", 4), ("half", "260", 2))
LEG[(VS, "LONG")] = 6
LANDED[0] = False
venue_wiring.resize_protection()
LANDED[0] = True
check(legs_of("SELL_CLOSE") == [("170.00", "6"), ("260", "2")] and len(EVENTS) == 1
      and EVENTS[0][1].get("reason") == "partial" and not EVENTS[0][1].get("error")
      and TG and "本來就只蓋部分部位" in TG[0] and not TG[0].startswith(("ℹ", "⚠")) and saved()["legs"] == {"NVDAUSDT|long": 0.0006},
      "a part-covering stop: the whole-leg one re-sized, the partial left, one reason=partial notice", (STOPS, EVENTS, TG))
LEG[(VS, "LONG")] = 7
venue_wiring.resize_protection()
check(len(EVENTS) == 1 and legs_of("SELL_CLOSE") == [("170.00", "7"), ("260", "2")],
      "the next change inside 6 h: re-sized again, the partial notice not repeated")
st = saved()
st["alerted"] = {k: v - 7 * 86400 for k, v in st.get("alerted", {}).items()}
with open(venue_wiring.PROTECT_LEGS_PATH, "w") as f:
    json.dump(st, f)
LEG[(VS, "LONG")] = 8
venue_wiring.resize_protection()
check(len(EVENTS) == 1 and legs_of("SELL_CLOSE") == [("170.00", "8"), ("260", "2")],
      "days later, the same part-covering stop: still not told again (once per order id)", EVENTS)
stop("third", "300", 3)
LEG[(VS, "LONG")] = 9
venue_wiring.resize_protection()
check(len(EVENTS) == 2 and EVENTS[1][1].get("reason") == "partial" and saved()["partial_told"] == {"NVDAUSDT|long": ["half", "third"]},
      "a new part-covering stop on the leg: told once", (EVENTS, saved()))

# M1: the old stop's cancel fails (it stays listed) and the leg changes again before the next pass:
# the stop re-placed the first time is a successor, so it is re-sized with the rest — one stop at the
# trigger, nobody told "part-covering", and the old id still follows to the stop that stands
fresh(2, ("A", "170", 2))
LEG[(VS, "LONG")] = 4
FAULT["keep"] = True
venue_wiring.resize_protection()
FAULT.clear()
check(sorted(legs_of("SELL_CLOSE")) == [("170", "2"), ("170.00", "4")] and len(EVENTS) == 1
      and EVENTS[0][1].get("reason") == "failed", "2→4 with the old cancel failing: both listed, told failed", (STOPS, EVENTS))
del EVENTS[:]
LEG[(VS, "LONG")] = 5
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170.00", "5")] and not EVENTS,
      "then 5: the stop left by the failed cancel is re-sized too — one stop for 5, no part-covering notice", (STOPS, EVENTS))
out = order.cancel_algo_order(ENV, "NVDAUSDT", "A")
check(not legs_of("SELL_CLOSE"), "cancel_algo_order(old id) still takes the stop standing in for it", (out, STOPS))

# S1: a whole-leg stop placed (qty=None) while a LIMIT close locks some contracts is recorded by id:
# the next change re-sizes it, it is not taken for a part-covering one
fresh(4)
AVAIL[(VS, "LONG")] = 3
order.place_protective_orders(ENV, "NVDAUSDT", "long", sl_price=170)
AVAIL.clear()
check(legs_of("SELL_CLOSE") == [("170.00", "3")] and len(order._whole_ids()) == 1,
      "placed while 1 is locked: 3 contracts, recorded as a whole-leg stop", (STOPS, order._whole_ids()))
LEG[(VS, "LONG")] = 5
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170.00", "5")] and not EVENTS,
      "the next change: re-sized for 5 by its id, no part-covering notice", (STOPS, EVENTS))
_osrc = open(os.path.join(ROOT, "lib", "order_stockcoin.py"), encoding="utf-8").read()
check('placed[kind] = {"algoId": str(o["orderId"]), "raw": o}\n            if qty is None:\n                _note_whole(o["orderId"])' in _osrc,
      "place_protective_orders records a stop as whole-leg only when placed with qty=None")

# S3: the old stop is gone at its cancel because it FIRED: the new one stays (the rest of the leg keeps a stop)
reset(long=2)
stop("A", "170", 1)
FAULT["fired"] = {"A"}


def fired_meanwhile(env, symbol, oid):
    if oid == "A" and "A" in STOPS:
        STOPS.pop("A")
    return _cs(env, symbol, oid)


order._cancel_stop = fired_meanwhile
res = resize(1)
order._cancel_stop = _cs
check(legs_of("SELL_CLOSE") == [("170.00", "2")] and res["replaced"] == [],
      "an old stop that fired before its cancel: the new one is kept", (STOPS, res))

# T1: the pass prunes the records, and a prune that raises does not cost the saved sizes
fresh(2, ("sl", "170", 2), ("other", "150", 1, "BUY_CLOSE"))
order._note_successor("dead", "gone")
venue_wiring.resize_protection()
check("dead" not in order._successors(), "resize_protection prunes the replaced-stop record", order._successors())
_ps = order.prune_successors
order.prune_successors = lambda env: (_ for _ in ()).throw(RuntimeError("boom"))
LEG[(VS, "LONG")] = 3
venue_wiring.resize_protection()
order.prune_successors = _ps
check(saved()["legs"] == {"NVDAUSDT|long": 0.0003} and legs_of("SELL_CLOSE") == [("170.00", "3")],
      "a prune that raises: the pass still saves the new size", saved())

# W1 (Wei 11-30): a half-leg take-profit shrunk to the leg stays part-covering — when the leg grows back it
# keeps its size and is told once, like any part-covering stop
fresh(4, ("sl", "170", 4), ("tp", "260", 2))
LEG[(VS, "LONG")] = 1
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170.00", "1"), ("260.00", "1")] and not EVENTS,
      "shrunk to 1: the stop-loss and the 2-contract take-profit both re-placed for 1", (STOPS, EVENTS))
LEG[(VS, "LONG")] = 4
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170.00", "4"), ("260.00", "1")] and len(EVENTS) == 1
      and EVENTS[0][1].get("reason") == "partial",
      "grown back to 4: the stop-loss follows, the take-profit stays at 1 and is told once as part-covering", (STOPS, EVENTS))
LEG[(VS, "LONG")] = 6
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170.00", "6"), ("260.00", "1")] and len(EVENTS) == 1,
      "the next change: still left, not told again", (STOPS, EVENTS))

# the leg shrinks below a part-covering stop (Wei 11-30): that one is re-placed for the leg (it would close
# the whole leg anyway), a part-covering stop still under the leg is left
fresh(5, ("whole", "170", 5), ("big", "260", 3), ("small", "250", 1))
LEG[(VS, "LONG")] = 2
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170.00", "2"), ("250", "1"), ("260.00", "2")]
      and len(EVENTS) == 1 and EVENTS[0][1].get("reason") == "partial" and "big" not in STOPS and "small" in STOPS,
      "shrunk to 2: the 3-contract part stop is re-placed for 2, the 1-contract one left and told", (STOPS, EVENTS))

# a LIMIT close locks some contracts when the stop is re-placed: it gets the available count, and that
# count (not the position) is what the next change matches — the stop is re-sized again, never "partial"
fresh(2, ("sl", "170", 2))
LEG[(VS, "LONG")] = 4
AVAIL[(VS, "LONG")] = 3
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170.00", "3")] and saved()["legs"] == {"NVDAUSDT|long": 0.0004}
      and math.isclose(saved()["aligned"]["NVDAUSDT|long"], 0.0003),
      "locked at re-size: the stop gets the 3 available, 3 recorded as aligned, 4 as the size", (STOPS, saved()))
AVAIL.clear()
LEG[(VS, "LONG")] = 5
res_legs = venue_wiring.resize_protection()
check(res_legs == ["NVDAUSDT|long"] and legs_of("SELL_CLOSE") == [("170.00", "5")] and not EVENTS,
      "the next change: that stop is re-sized for 5, not told as part-covering", (STOPS, EVENTS))

# ── 3a. available moves while the size does not (live 2026-12-01: a STOP for more contracts than the leg's
# available was taken, and ended ORDER_REJECTED with nothing executed when it triggered) ──
def qtys():
    return sorted(int(v["origQty"]) for v in STOPS.values())


fresh(3)
order.place_protective_orders(ENV, "NVDAUSDT", "long", sl_price=170)
venue_wiring.resize_protection()
AVAIL[(VS, "LONG")] = 2
venue_wiring.resize_protection()
check(qtys() == [2] and not EVENTS, "a LIMIT close locks 1 of 3, size unchanged: the stop is cut to the 2 it can execute", STOPS)
AVAIL.clear()
venue_wiring.resize_protection()
check(qtys() == [3], "the lock goes: the stop covers the whole leg again", STOPS)

fresh(4)
stop("half", "260", 2)
venue_wiring.resize_protection()
AVAIL[(VS, "LONG")] = 1
venue_wiring.resize_protection()
check(qtys() == [1], "a part-covering stop over available is cut too", STOPS)
AVAIL.clear()
venue_wiring.resize_protection()
check(qtys() == [2], "the lock goes: the part stop gets its own count back, not the leg's (a lock is not a smaller leg)", STOPS)
n_posts = len(POSTS)
venue_wiring.resize_protection()
check(len(POSTS) == n_posts and not EVENTS, "aligned: nothing sent, nobody told", EVENTS)

reset(long=2)
if os.path.exists(venue_wiring.PROTECT_LEGS_PATH):
    os.remove(venue_wiring.PROTECT_LEGS_PATH)
stop("old", "170", 3)          # a stop from before this shipped, on a leg reduced since
venue_wiring.resize_protection()
check(qtys() == [2], "first sighting: a stop over available is cut, not only recorded", STOPS)

fresh(3)
order.place_protective_orders(ENV, "NVDAUSDT", "long", sl_price=170)
venue_wiring.resize_protection()
AVAIL[(VS, "LONG")] = 0
n_posts = len(POSTS)
venue_wiring.resize_protection()
check(qtys() == [3] and len(POSTS) == n_posts and not EVENTS, "every contract locked: the stop is left, not told yet (a chase locks for a moment)", (STOPS, EVENTS))
st = saved()
st["locked_since"]["NVDAUSDT|long"] -= venue_wiring.PROTECT_LOCK_TELL_S + 1
with open(venue_wiring.PROTECT_LEGS_PATH, "w") as f:
    json.dump(st, f)
venue_wiring.resize_protection()
venue_wiring.resize_protection()
check([e[1].get("reason") for e in EVENTS] == ["locked"], "still locked after the wait: one notice, reason locked", EVENTS)
AVAIL.clear()
venue_wiring.resize_protection()
check(saved()["locked_since"] == {} and qtys() == [3], "unlocked: the episode ends", saved())

# a stop that triggered and was refused
fresh(3)
pid = order.place_protective_orders(ENV, "NVDAUSDT", "long", sl_price=170)["sl"]["algoId"]
venue_wiring.resize_protection()
STOPS.pop(pid)
stop("other", "150", 1, side="BUY_CLOSE")
FAULT["rejected"] = {pid}
AVAIL[(VS, "LONG")] = 2
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170.00", "2")] and len(EVENTS) == 1 and EVENTS[0][1].get("reason") == "rejected"
      and EVENTS[0][1].get("replaced") is True and "REJECTED" in EVENTS[0][1].get("error", ""),
      "refused at its trigger, price back over it: re-placed for available, one event (rejected, replaced)", (STOPS, EVENTS))
venue_wiring.resize_protection()
check(len(EVENTS) == 1, "told once", EVENTS)

for label, last, halt in (("price past the trigger", "160", False), ("HALT", "200", True)):
    fresh(3)
    pid = order.place_protective_orders(ENV, "NVDAUSDT", "long", sl_price=170)["sl"]["algoId"]
    venue_wiring.resize_protection()
    STOPS.pop(pid)
    stop("other", "150", 1, side="BUY_CLOSE")
    FAULT.update(rejected={pid}, last=last)
    if halt:
        guard.trip_halt("test", "user")
    venue_wiring.resize_protection()
    if halt:
        guard.clear_halt("test")
    check(not legs_of("SELL_CLOSE") and len(EVENTS) == 1 and EVENTS[0][1].get("reason") == "rejected"
          and EVENTS[0][1].get("replaced") is False and (not halt or "not put back" not in EVENTS[0][1]["error"]),
          f"refused, {label}: no stop placed (past the trigger it would rest the wrong way round), told all the same", (STOPS, EVENTS))

for label, how in (("the user cancelled it", {}), ("it filled", {"fired": None})):
    fresh(3)
    pid = order.place_protective_orders(ENV, "NVDAUSDT", "long", sl_price=170)["sl"]["algoId"]
    venue_wiring.resize_protection()
    STOPS.pop(pid)
    stop("other", "150", 1, side="BUY_CLOSE")
    FAULT.update({k: {pid} for k in how})
    venue_wiring.resize_protection()
    check(not EVENTS and not legs_of("SELL_CLOSE"), f"a stop gone because {label}: nothing re-placed, nobody told", (STOPS, EVENTS))

fresh(3)
pid = order.place_protective_orders(ENV, "NVDAUSDT", "long", sl_price=170)["sl"]["algoId"]
venue_wiring.resize_protection()
STOPS.pop(pid)
FAULT["rejected"] = {pid}
venue_wiring.resize_protection()
check(len(EVENTS) == 1, "the refused stop was the only one (the open list is empty): still seen", EVENTS)

reset(long=2)
stop("A", "170", 1)
FAULT["rejected"] = {"A"}
order._cancel_stop = fired_meanwhile
res = resize(1)
order._cancel_stop = _cs
check(legs_of("SELL_CLOSE") == [("170.00", "2")],
      "the old stop was refused while being replaced: the new one stays (it was taken for an owner's cancel)", (STOPS, res))

# ── 3b. the live script's transport gate (tests/live_stockcoin_protect_verify.py) ──
spec = importlib.util.spec_from_file_location("live_pv", os.path.join(ROOT, "tests", "live_stockcoin_protect_verify.py"))
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)
U = "https://api.stockcoin.ai/openapi/v1/futures/order"
px = lambda: 200.0
ok_body = {"symbol": VS, "quantity": "3"}
check(live.order_refusal("POST", U, ok_body, VS, px, C) is None
      and live.order_refusal("DELETE", U, {}, VS, px, C) is None
      and live.order_refusal("GET", "https://api.stockcoin.ai/openapi/v1/futures/positions", {}, VS, px, C) is None,
      "live gate: a 3-contract order on the run's symbol, a cancel and a read pass")
check(all(live.order_refusal(*args) for args in (
    ("GET", "https://evil.example/x", {}, VS, px, C),
    ("POST", U, {"symbol": VS, "quantity": "4"}, VS, px, C),
    ("POST", U, {"symbol": VS, "quantity": "3"}, VS, lambda: 1e5, C),
    ("POST", U, {"symbol": "BTC-PERP-USDT", "quantity": "1"}, VS, px, C),
    ("POST", "https://api.stockcoin.ai/openapi/v1/futures/leverage", {}, VS, px, C))),
      "live gate: another host, over the contract or USDT cap, another symbol, a non-order write are refused")

check(live.held_rows([{"position": "0", "available": "0"}, {"position": "2"}, {"position": "0.0"}]) == [{"position": "2"}]
      and live.held_rows([]) == [] and live.held_rows({"error": "x"}) == {"error": "x"},
      "the live script's bare / END checks skip zero-contract position rows, pass an error through")
src_live = open(os.path.join(ROOT, "tests", "live_stockcoin_protect_verify.py"), encoding="utf-8").read()
check(src_live.count("held_rows(raw(\"GET\", \"/futures/positions\"))") == 2 and "no running Blave machine" in src_live
      and "available with the 2-contract STOP open" in src_live,
      "the live script: both account checks filter zero rows, the key-not-bound warning, Q1 prints available")
check("min(v for v in ref.values() if v > 0) - tick, \"BUY\")" in src_live and "Q3_STEP_S" in src_live
      and live.Q3_WAIT_S >= 10 * live.Q3_STEP_S and "--probe-app-stops" in src_live and "cannot cancel it" in src_live,
      "the live script: Q3's sell STOP goes a tick under last / bid and follows the price down; a read-only app-stop "
      "probe; an app stop the API cannot see is cancelled by hand")

# ── 4. the reconciler ────────────────────────────────────────────────────────
src = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read()
tree = ast.parse(src)
main = next(n for n in tree.body if isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'")
rounds = [t for t in ast.walk(main) if isinstance(t, ast.Try)
          and any("reconcile(" in ast.unparse(s) for s in t.body)]
calls = [ast.unparse(s) for t in rounds for s in t.body]
check(rounds and "_resize_protection()" in calls
      and calls.index("_resize_protection()") > next(i for i, c in enumerate(calls) if "reconcile(" in c),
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
