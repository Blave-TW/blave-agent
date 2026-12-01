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
ENDS = []     # order ids whose end was asked
TRADES = []   # /futures/trades rows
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
    if u.path.endswith("/futures/trades"):
        if "trades" in FAULT:
            return FAULT["trades"]
        return Resp([t for t in TRADES if "nofilter" in FAULT or int(t["time"]) >= int(q["startTime"])])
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
    if u.path.endswith("/futures/order") and method == "GET" and q.get("clientOrderId"):
        row = next((v for v in STOPS.values() if v["clientOrderId"] == q["clientOrderId"]), None)
        if row is None or "nolookup" in FAULT:
            return Resp({"code": -2013, "msg": "Order does not exist."}, status=400)
        return Resp(dict(row))
    if u.path.endswith("/futures/order") and method == "GET":
        if q.get("orderId") in FAULT.get("timeout", ()):
            return Resp({"code": -1007, "msg": "timeout"}, status=400)
        ENDS.append(q.get("orderId"))
        if q.get("orderId") in FAULT.get("unreadable", ()):
            return Resp({"code": -2013, "msg": "Order does not exist."}, status=400)
        if q.get("orderId") in STOPS:
            return Resp(dict(STOPS[q["orderId"]]))
        if q.get("orderId") in FAULT.get("rejected", ()):
            return Resp({"orderId": q.get("orderId"), "symbol": q.get("symbol"), "orderType": "STOP",
                         "status": "ORDER_REJECTED", "time": FAULT.get("at", AT)})
        fired = q.get("orderId") in FAULT.get("fired", ())
        return Resp({"orderId": q.get("orderId"), "symbol": q.get("symbol"), "orderType": "STOP",
                     "status": "ORDER_FILLED" if fired else "ORDER_CANCELED", "time": AT})
    if u.path.endswith("/futures/order") and method == "POST":
        POSTS.append(q)
        if "post" in FAULT:
            return FAULT["post"]
        if any(v["clientOrderId"] == q["clientOrderId"] for v in STOPS.values()):
            return Resp({"code": -1141, "msg": "Duplicate order"}, status=400)
        if "on_post" in FAULT:
            FAULT.pop("on_post")()
        oid = f"n{next(_ids)}"
        STOPS[oid] = {"orderId": oid, "clientOrderId": q["clientOrderId"], "symbol": q["symbol"],
                      "side": q["side"], "orderType": "STOP", "status": "ORDER_NEW",
                      "triggerPrice": q["triggerPrice"], "origQty": FAULT.get("qty", q["quantity"])}
        if FAULT.pop("lost", None):
            raise requests.exceptions.ReadTimeout("reply lost")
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
AT = 10 ** 13  # a refusal newer than every stop the tests place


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
    for d in (order.STOP_RECORDS_DIR, order.REJECTED_DIR):
        shutil.rmtree(d, ignore_errors=True)
    del TRADES[:]


def legs_of(side):
    return sorted((v["triggerPrice"], v["origQty"]) for v in STOPS.values() if v["side"] == side
                  and guard.OWN_CID_RE.fullmatch(v["clientOrderId"]))


def kinds():
    return sorted(str(order._stop_rec(i)["kind"]) for i in order._stop_ids(order.STOP_RECORDS_DIR))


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
venue_wiring.resize_protection()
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
check(legs_of("SELL_CLOSE") == [("170.00", "3")] and kinds() == ["whole"],
      "placed while 1 is locked: 3 contracts, recorded as a whole-leg stop", (STOPS, kinds()))
LEG[(VS, "LONG")] = 5
venue_wiring.resize_protection()
check(legs_of("SELL_CLOSE") == [("170.00", "5")] and not EVENTS,
      "the next change: re-sized for 5 by its id, no part-covering notice", (STOPS, EVENTS))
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
check(venue_wiring.PROTECT_FULL_TELL_S == 60, "locked_full waits 60 s")
venue_wiring.PROTECT_FULL_TELL_S = 0   # its 60 s: below
n_posts = len(POSTS)
venue_wiring.resize_protection()
check(qtys() == [3] and len(POSTS) == n_posts and not EVENTS, "every contract locked: the stop is left, not told on the first pass (a chase locks for a moment)", (STOPS, EVENTS))
venue_wiring.resize_protection()
venue_wiring.resize_protection()
check([e[1].get("reason") for e in EVENTS] == ["locked_full"], "all locked two passes in a row: one notice, reason locked_full", EVENTS)
AVAIL.clear()
venue_wiring.resize_protection()
check(saved()["full_locked"] == {} and qtys() == [3], "unlocked: the episode ends", saved())
AVAIL[(VS, "LONG")] = 0
venue_wiring.resize_protection()
AVAIL.clear()
venue_wiring.resize_protection()
AVAIL[(VS, "LONG")] = 0
venue_wiring.resize_protection()
check(len(EVENTS) == 1, "locked, free, locked: not two in a row, not told", EVENTS)
venue_wiring.resize_protection()
check(len(EVENTS) == 2, "a second lock is told again", EVENTS)
_gp = venue_wiring.importlib.import_module("lib.account_stockcoin")
_gpf = _gp.get_positions
for label, blink in (("open stops", "rows"), ("positions", "pos")):
    _or = order._open_rows
    if blink == "rows":
        order._open_rows = lambda env, symbol, kind: []
    else:
        _gp.get_positions = lambda env: []
    venue_wiring.resize_protection()
    order._open_rows, _gp.get_positions = _or, _gpf
    venue_wiring.resize_protection()
    venue_wiring.resize_protection()
    check(len(EVENTS) == 2 and saved()["full_locked"].get("NVDAUSDT|long"), f"one empty read of the {label}: still the same lock, not told again", (EVENTS, saved()))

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
          and EVENTS[0][1].get("replaced") is False and EVENTS[0][1].get("past") is (not halt) and not POSTS[1:],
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

# ── 3a-2. what a stop is meant to cover is kept through locks and sizes; a refused one is told, and tried
# again every pass until it is back, given up, or the position is gone ──
def placed(n, **kw):
    """A leg of n with stops placed by the lib (recorded); {kind: order id}."""
    fresh(n)
    out = {k: v["algoId"] for k, v in order.place_protective_orders(ENV, "NVDAUSDT", "long", **kw).items()}
    venue_wiring.resize_protection()
    del EVENTS[:], POSTS[:]
    return out


def refused(oid, **fault):
    STOPS.pop(oid)
    FAULT.update({"rejected": {oid}, **fault})


def run():
    return venue_wiring.resize_protection()


def reasons():
    return [(e[1]["reason"], e[1].get("replaced")) for e in EVENTS]


# M1: a part stop whose count equals the aligned one is never grown with the leg
placed(4, sl_price=170)
order.place_protective_orders(ENV, "NVDAUSDT", "long", qty=2 * C, tp_price=260)
AVAIL[(VS, "LONG")] = 2
run()
AVAIL.clear()
run()
check(legs_of("SELL_CLOSE") == [("170.00", "4"), ("260.00", "2")], "M1: locked to 2 and back: the 2-contract take-profit stays 2", STOPS)
LEG[(VS, "LONG")] = 2
run()
LEG[(VS, "LONG")] = 4
run()
check(legs_of("SELL_CLOSE") == [("170.00", "4"), ("260.00", "2")], "M1: the leg 4 → 2 → 4: the take-profit stays 2", STOPS)
AVAIL[(VS, "LONG")] = 1
run()
LEG[(VS, "LONG")] = 1
run()
LEG[(VS, "LONG")] = 5
AVAIL.clear()
run()
check(legs_of("SELL_CLOSE") == [("170.00", "5"), ("260.00", "1")], "W1 through a lock: a leg that really shrank to 1 keeps the take-profit at 1", STOPS)

# M2: a failed read loses nothing
ids = placed(3, sl_price=170, tp_price=260)
for x in ids.values():
    refused(x)
FAULT["rejected"] = set(ids.values())
_lh, boom = order._leg_held, [1]


def held_once(*a):
    if boom:
        boom.pop()
        raise order.StockcoinError("read failed")
    return _lh(*a)


order._leg_held = held_once
run()
order._leg_held = _lh
run()
check(len(EVENTS) == 2 and {e[1]["reason"] for e in EVENTS} == {"rejected"}, "M2: one leg read fails: both refused stops are still told", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"])
_pa = venue_wiring._protect_alert
venue_wiring._protect_alert = lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt())   # the process dies here
FAULT["last"] = "160"
try:
    run()
except KeyboardInterrupt:
    pass
venue_wiring._protect_alert = _pa
run()
check(reasons() == [("rejected", False)], "M2: killed before the notice: told by the next pass", EVENTS)

# M3: never put back on a position that is not the one it protected, nor beside a newer stop
for label, trades, extra, want in (
        ("closed and reopened since", [("SELL_CLOSE", 3, 1), ("BUY_OPEN", 3, 2)], False, []),
        ("partly closed and added to", [("SELL_CLOSE", 2, 1), ("BUY_OPEN", 2, 2)], False, [("170.00", "3")]),
        ("a newer stop of ours rests on its side", [], True, [("185", "3")])):
    ids = placed(3, sl_price=170)
    refused(ids["sl"], at=10 ** 12 if extra else AT)
    TRADES.extend({"time": AT + t, "side": sd, "quantity": str(q)} for sd, q, t in trades)
    if extra:
        stop("new", "185", 3)
        order._record_stop(ENV, "new", VS, "long", "185", False, "whole", 3)
    run()
    check(legs_of("SELL_CLOSE") == want and bool(EVENTS) == (want == [("170.00", "3")]), f"M3: {label}", (STOPS, EVENTS))
ids = placed(3, sl_price=170, tp_price=260)
refused(ids["sl"])
run()
check(legs_of("SELL_CLOSE") == [("170.00", "3"), ("260.00", "3")], "M3: the take-profit on the other side does not stand in for the stop-loss", STOPS)
ids = placed(3, sl_price=170)
refused(ids["sl"], at=10 ** 12)
stop("newtp", "260", 3)
order._record_stop(ENV, "newtp", VS, "long", "260", True, "whole", 3)
run()
check(legs_of("SELL_CLOSE") == [("170.00", "3"), ("260", "3")], "M3: a newer take-profit does not stand in for the stop-loss either", STOPS)
ids = placed(3, sl_price=170)
refused(ids["sl"])
stop("same", "170", 1)
order._record_stop(ENV, "same", VS, "long", "170", False, "part", 1, 1, {"born": 1})
run()
check(legs_of("SELL_CLOSE") == [("170", "1"), ("170.00", "3")] and reasons() == [("rejected", True)],
      "N3: another stop of ours at the same trigger does not stand in for it: told, put back", (STOPS, EVENTS))
ids = placed(3, sl_price=170)
refused(ids["sl"])
TRADES.extend({"time": AT, "side": "BUY_OPEN", "quantity": "0"} for _ in range(500))
run()
check(not legs_of("SELL_CLOSE") and reasons() == [("rejected", False)], "M3: a full page of fills may be cut off: not put back, told", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"], trades=Resp({"code": -1001, "msg": "x"}, status=400))
run()
check(not legs_of("SELL_CLOSE") and reasons() == [("rejected", False)], "M3: fills unreadable: not put back, told", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"], at=None)
run()
check(not legs_of("SELL_CLOSE") and reasons() == [("rejected", False)], "M3: no time on the refusal: not put back, told", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"], last="160")
run()
order.cancel_algo_order(ENV, "NVDAUSDT", ids["sl"])
FAULT["last"] = "200"
run()
check(not legs_of("SELL_CLOSE"), "a strategy that cancels the refused id is not given it back", STOPS)

# M4: the side it rests on is the one it was placed on
ids = placed(3, sl_price=170)
FAULT["last"] = "160"
AVAIL[(VS, "LONG")] = 2
run()
check([order._stop_rec(i)["above"] for i in STOPS] == [False], "M4: re-placed with the price just past it: still a stop under the price", STOPS)
reset(long=3)
os.path.exists(venue_wiring.PROTECT_LEGS_PATH) and os.remove(venue_wiring.PROTECT_LEGS_PATH)
stop("bare", "170", 3)
FAULT["last"] = ""
order.stop_alignment(ENV)
check(order._stop_rec("bare")["above"] is None, "M4: no price, no record: the side stays unknown, not guessed", order._stop_rec("bare"))

# M5: an unreadable end is not the owner's cancel
reset(long=2)
stop("A", "170", 1)
FAULT["unreadable"] = {"A"}
order._cancel_stop = fired_meanwhile
try:
    resize(1)
    check(False, "M5: raises")
except order.ProtectionFailed:
    check(legs_of("SELL_CLOSE") == [("170.00", "2")], "M5: the old stop's end is unreadable: the new one stays, ProtectionFailed", STOPS)
order._cancel_stop = _cs

# M6: records whose end cannot be read do not hide the others, and are given up
ids = placed(3, sl_price=170)
for i in range(25):
    order._record_stop(ENV, f"0dead{i:02d}", VS, "long", "1", False, "whole", 1)
refused(ids["sl"], unreadable={f"0dead{i:02d}" for i in range(25)})
for _ in range(2):
    run()
check(reasons() == [("rejected", True)], "M6: 25 unreadable records ahead of it: the refused one is seen on the second pass", EVENTS)
for _ in range(12):
    run()
check(len([i for i in order._stop_ids(order.STOP_RECORDS_DIR) if i.startswith("0dead")]) == 25, "M6: 'no such order' a dozen times within half an hour (the query side lags): kept")
_ms, order.REJECT_READ_MS = order.REJECT_READ_MS, 0
for _ in range(4):
    run()
check(_ms == 1800 * 1000 and not [i for i in order._stop_ids(order.STOP_RECORDS_DIR) if i.startswith("0dead")], "M6: over half an hour: given up")
order._record_stop(ENV, "0once", VS, "long", "1", False, "whole", 1)
FAULT["unreadable"] = {"0once"}
run()
run()
check("0once" in order._stop_ids(order.STOP_RECORDS_DIR), "M6: twice is not enough")
run()
check("0once" not in order._stop_ids(order.STOP_RECORDS_DIR), "M6: three times is")
order.REJECT_READ_MS = _ms
ids = placed(3, sl_price=170)
for i in range(25):
    order._record_stop(ENV, f"0slow{i:02d}", VS, "long", "1", False, "whole", 1)
refused(ids["sl"], timeout={ids["sl"], *(f"0slow{i:02d}" for i in range(25))})
for _ in range(12):
    run()
check(not EVENTS and len(order._stop_ids(order.STOP_RECORDS_DIR)) >= 26, "N3: a read that fails is never counted: every record is kept", EVENTS)
FAULT["timeout"] = FAULT["timeout"] - {ids["sl"]}
run()
run()
check(reasons() == [("rejected", True)], "N3: readable again after a dozen failed passes, behind 25 that are not: told and put back", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"])
del SEQ[:]
order.rejected_stops(ENV, on_each=lambda: SEQ.append("tick"))
check(("http", "http") not in list(zip(SEQ, SEQ[1:])) and SEQ.count("http") == 3, "M6: a tick before every call of the detection", SEQ)
oid, rec = order.rejected_stops(ENV)[0]
del SEQ[:]
order.rejected_stops(ENV, on_each=lambda: SEQ.append("tick"))
order.replace_rejected_stop(ENV, oid, rec, on_each=lambda: SEQ.append("tick"))
check(("http", "http") not in list(zip(SEQ, SEQ[1:])) and "http" in SEQ, "M6: a tick before every venue call", SEQ)

# M7: how often, and what is said
ids = placed(3, sl_price=170)
refused(ids["sl"])
for _ in range(8):
    run()
    for x in [i for i, v in STOPS.items() if v["side"] == "SELL_CLOSE"]:
        STOPS.pop(x)
        FAULT["rejected"] = FAULT["rejected"] | {x}
check(reasons() == [("rejected", True), ("rejected_gave_up", None)] and len(POSTS) == order.REJECT_TRIES - 1,
      "N4: refused again every time: put back a bounded number of times, then told once that it stops", (EVENTS, len(POSTS)))
for px in ("160", "200", "200"):
    FAULT["last"] = px
    run()
check(len(EVENTS) == 2 and len(POSTS) == order.REJECT_TRIES - 1 and not order._stop_ids(order.REJECTED_DIR),
      "N4: the price past the trigger and back: it stays stopped, nothing more is said", EVENTS)
for px in ("160", "200"):   # refused a third time while the price is past the trigger, or trading is paused
    ids = placed(3, sl_price=170)
    order._write_stop(order.STOP_RECORDS_DIR, ids["sl"], {**order._stop_rec(ids["sl"]), "tries": 2, "last_reject": AT, "told": ["replaced"]})
    refused(ids["sl"], last=px)
    if px == "200":
        guard.trip_halt("test", "user")
    run()
    run()
    guard.clear_halt("test")
    run()
    check(reasons() == [("rejected_gave_up", None)] and not POSTS, f"N4: the third refusal {'past the trigger' if px == '160' else 'under HALT'}: only that it stops is told", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"], last="160")
for _ in range(3):
    run()
check(reasons() == [("rejected", False)] and EVENTS[0][1].get("past") is True and not POSTS, "past the trigger: told once (past), kept", EVENTS)
FAULT["last"] = "200"
run()
check(reasons() == [("rejected", False), ("restored", None)] and legs_of("SELL_CLOSE") == [("170.00", "3")],
      "the price is back: put back, restored", EVENTS)
run()
check(len(EVENTS) == 2, "restored once", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"])
guard.trip_halt("test", "user")
run()
run()
guard.clear_halt("test")
check(reasons() == [("rejected", False)] and not POSTS, "HALT: told once, nothing sent", (EVENTS, POSTS))
run()
check(reasons()[-1] == ("restored", None) and legs_of("SELL_CLOSE") == [("170.00", "3")], "after 啟動下單: put back, restored", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"])
FAULT["post"] = Resp({"code": -1149, "msg": "x"}, status=400)
run()
run()
check(reasons() == [("rejected", False)] and EVENTS[0][1].get("past") is False, "the placement is refused: told once", EVENTS)
FAULT.pop("post")
AVAIL[(VS, "LONG")] = 0
run()
check(len(EVENTS) == 1 and not legs_of("SELL_CLOSE"), "nothing available: waits, not told again", EVENTS)
AVAIL.clear()
run()
check(reasons()[-1] == ("restored", None), "available again: put back", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"], last="160")
run()
LEG[(VS, "LONG")] = 0
run()
check(order._stop_ids(order.REJECTED_DIR) == {ids["sl"]} and len(EVENTS) == 1, "its leg reads zero once: the entry stays, nothing said")
run()
check(not order._stop_ids(order.REJECTED_DIR) and len(EVENTS) == 1, "the position goes: the entry goes with it")
ids = placed(3, sl_price=170)
refused(ids["sl"])
LEG[(VS, "LONG")] = 0
run()
check(not EVENTS, "refused on a leg that is already flat (the pair's other stop): nobody told", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"])
LEG[(VS, "LONG")] = 0
guard.trip_halt("test", "user")
run()
check(not EVENTS, "the same under HALT", EVENTS)
LEG[(VS, "LONG")] = 3
guard.clear_halt("test")
ids = placed(3, sl_price=170)
refused(ids["sl"])
_rr, called = order.replace_rejected_stop, []
order.replace_rejected_stop = lambda *a, **k: (called.append(1), _rr(*a, **k))[1]
guard.trip_halt("test", "user")
run()
guard.clear_halt("test")
order.replace_rejected_stop = _rr
check(not called and reasons() == [("rejected", False)], "HALT: no placement is even tried", (called, EVENTS))

fresh(4)
order.place_protective_orders(ENV, "NVDAUSDT", "long", qty=1 * C, tp_price=260)
AVAIL[(VS, "LONG")] = 2
run()
check(not saved()["locked_since"], "M7: a 1-contract stop with 2 available covers all it is meant to: not locked", saved())
ids = placed(3, sl_price=170)
AVAIL[(VS, "LONG")] = 1
run()
t0 = saved()["locked_since"]["NVDAUSDT|long"]
_or = order._open_rows
order._open_rows = lambda env, symbol, kind: [] if symbol is None else _or(env, symbol, kind)
run()
order._open_rows = _or
_sa = order.stop_alignment
order.stop_alignment = lambda env: (_ for _ in ()).throw(order.StockcoinError("read failed"))
run()
order.stop_alignment = _sa
check(saved()["locked_since"].get("NVDAUSDT|long") == t0, "M7: an empty or failed read of the stops does not restart the lock's clock", saved())
_gp.get_positions = lambda env: []
run()
_gp.get_positions = _gpf
run()
check(saved()["locked_since"].get("NVDAUSDT|long") == t0, "M7: one empty read of the positions does not either", saved())
st = saved()
st["locked_since"]["NVDAUSDT|long"] -= venue_wiring.PROTECT_LOCK_TELL_S + 1
with open(venue_wiring.PROTECT_LEGS_PATH, "w") as f:
    json.dump(st, f)
venue_wiring.PROTECT_FULL_TELL_S = 60
for avail in (1, 1, 0, 0, 0):
    AVAIL[(VS, "LONG")] = avail
    run()
check([e[1]["reason"] for e in EVENTS] == ["locked"], "all locked three passes in a row but under 60 s: not told yet", EVENTS)
st = saved()
st["full_locked"]["NVDAUSDT|long"][1] -= 61
with open(venue_wiring.PROTECT_LEGS_PATH, "w") as f:
    json.dump(st, f)
run()
run()
check([e[1]["reason"] for e in EVENTS] == ["locked", "locked_full"], "part locked, then all of it for 60 s: one notice each", EVENTS)
ids = placed(3, sl_price=170)
AVAIL[(VS, "LONG")] = 2
FAULT["post"] = Resp({"code": -1149, "msg": "x"}, status=400)
run()
check(EVENTS and EVENTS[0][1]["reason"] == "failed" and EVENTS[0][1]["change"] is None
      and "部位大小變了" not in venue_wiring._protect_words("stockcoin", "X", "long", "failed", None),
      "an alignment that fails with the size unchanged: change None, not 'the size changed'", EVENTS)
fresh(3)
LEG[(VS, "LONG")] = 3
_rq = order._request
order._request = lambda m, path, env, *a, **k: ([{**r, "available": None} for r in _rq(m, path, env, *a, **k)]
                                                if path == "/futures/positions" else _rq(m, path, env, *a, **k))
stop("sl", "170", 3)
run()
order._request = _rq
check(not saved()["locked_since"] and not saved()["full_locked"] and legs_of("SELL_CLOSE") == [("170", "3")], "available not given: not taken for locked, nothing cut", saved())

# M8: a stop from before the record gets one, so its refusal is seen
reset(long=3)
os.path.exists(venue_wiring.PROTECT_LEGS_PATH) and os.remove(venue_wiring.PROTECT_LEGS_PATH)
stop("before", "170", 3)
run()
del EVENTS[:]
refused("before")
run()
check(reasons() == [("rejected", True)], "M8: a stop placed before the record existed, refused: told and put back", EVENTS)

# ── 3a-3. a part stop never turns into a whole one ──
def tp_after(*steps):
    """The take-profit's counts after each (held, available or None)."""
    out = []
    for held, avail in steps:
        LEG[(VS, "LONG")] = held
        AVAIL.clear()
        if avail is not None:
            AVAIL[(VS, "LONG")] = avail
        run()
        out.append([v["origQty"] for v in STOPS.values() if v["triggerPrice"].startswith("260")])
    return out


def part_tp(n, qty):
    fresh(n)
    pid = order.place_protective_orders(ENV, "NVDAUSDT", "long", qty=qty * C, tp_price=260)["tp"]["algoId"]
    run()
    del EVENTS[:], POSTS[:]
    return pid


part_tp(4, 3)
FAULT["nolookup"], FAULT["lost"] = True, True
AVAIL[(VS, "LONG")] = 2
run()
got = tp_after((4, 2), (4, None))
check(got == [["2"], ["3"]], "N1: the reply of a re-placed part stop is lost: found, cut once, back to its own 3", (got, STOPS))
old = part_tp(4, 3)
AVAIL[(VS, "LONG")] = 2
run()
cut_id = next(iter(STOPS))
_cs2 = order._cancel_stop


def second_fails(env, symbol, oid):
    if str(oid) == cut_id:
        raise order.StockcoinError("down")
    return _cs2(env, symbol, oid)


order._cancel_stop = second_fails
try:
    order.cancel_algo_order(ENV, "NVDAUSDT", old)
except order.StockcoinError:
    pass
order._cancel_stop = _cs2
got = tp_after((4, None))
check(got == [["3"]], "N1: its owner's cancel failed half-way: the stop still resting keeps its kind and count", (got, STOPS))
reset(long=4)
os.path.exists(venue_wiring.PROTECT_LEGS_PATH) and os.remove(venue_wiring.PROTECT_LEGS_PATH)
stop("before", "260", 2)
run()
del EVENTS[:]
got = tp_after((2, None), (4, None), (4, None))
check(got == [["2"]] * 3 and [e[1]["reason"] for e in EVENTS] == ["partial"], "N1: a half-leg take-profit from before the record, 4 → 2 → 4: stays 2, told once", (got, EVENTS))
ids = placed(3, sl_price=170)
tp_after((0, None), (0, None))
got = [LEG.__setitem__((VS, "LONG"), 5), run(), run(), legs_of("SELL_CLOSE")][-1]
check(got == [("170.00", "3")], "a stop left on a leg that went flat does not grow with the next position", got)

# ── 3a-4. a refused stop only comes back to the position it was on ──
def back(label, want, **fault):
    run()
    check((legs_of("SELL_CLOSE") == [("170.00", str(want))]) == bool(want) and reasons() == [("rejected", bool(want))], label, (STOPS, EVENTS))


ids = placed(3, sl_price=170)
refused(ids["sl"])
LEG[(VS, "LONG")] = 2
back("N2: closed and reopened as 2, the fills not listed yet: they do not add up, not put back, told", 0)
TRADES.extend({"time": AT + i, "side": sd, "quantity": q} for i, (sd, q) in enumerate([("SELL_CLOSE", "3"), ("BUY_OPEN", "2")]))
run()
check(not legs_of("SELL_CLOSE") and not order._stop_ids(order.REJECTED_DIR), "N2: the fills arrive: it was flat, the entry goes")
ids = placed(3, sl_price=170)
refused(ids["sl"])
LEG[(VS, "LONG")] = 2
TRADES.extend({"time": AT + i, "side": sd, "quantity": q} for i, (sd, q) in enumerate([("SELL", "3"), ("BUY", "2")]))
back("N2: side words not known: not put back, told", 0)
ids = placed(3, sl_price=170)
refused(ids["sl"], nofilter=True)
TRADES.append({"time": 1, "side": "BUY_OPEN", "quantity": "3"})
back("N2: startTime ignored, the opening fill comes too: filtered here, put back", 3)
ids = placed(3, sl_price=170)
refused(ids["sl"])
LEG[(VS, "LONG")] = 5
TRADES.append({"time": AT + 1, "side": "BUY_OPEN", "quantity": "2"})
back("added to since, the fills add up: put back for the 5", 5)
ids = placed(3, sl_price=170)
rec = order._stop_rec(ids["sl"])
order._write_stop(order.STOP_RECORDS_DIR, ids["sl"], {**rec, "leg": None})
refused(ids["sl"])
back("N2: no count to add the fills up from: not put back, told", 0)
_key = ENV["STOCKCOIN_API_KEY"]
for told, halt, down in ((True, False, False), (False, False, False), (True, True, False), (False, False, True)):
    ids = placed(3, sl_price=170)
    refused(ids["sl"], last="160")
    if told:
        run()
    else:
        order.rejected_stops(ENV)
    del EVENTS[:]
    FAULT["last"] = "200"
    ENV["STOCKCOIN_API_KEY"] = "another-account"   # its NVDA long is another position
    if halt:
        guard.trip_halt("test", "user")
    _lr = order._leg_row
    if down:
        order._leg_row = lambda *a: (_ for _ in ()).throw(order.StockcoinError("down"))
    run()
    run()
    order._leg_row = _lr
    guard.clear_halt("test")
    run()
    ENV["STOCKCOIN_API_KEY"] = _key
    check(not legs_of("SELL_CLOSE") and not EVENTS and not order._stop_ids(order.REJECTED_DIR) and not POSTS,
          f"N2: the key changed ({'promised' if told else 'nothing said yet'}{', HALT' if halt else ''}{', reads failing' if down else ''}): the entry goes, nothing placed, nothing said", (STOPS, EVENTS))
ids = placed(3, sl_price=170)
order._write_stop(order.STOP_RECORDS_DIR, "theirs", {**order._stop_rec(ids["sl"]), "acct": "another"})
FAULT["rejected"] = {"theirs"}
del ENDS[:]
run()
check("theirs" not in order._stop_ids(order.STOP_RECORDS_DIR) and "theirs" not in ENDS and not EVENTS, "N2: a record of another key goes unasked", ENDS)

for label, at, held_then, now_held, want in (
        ("counted in", 5, 3, 3, 3), ("not counted in", 5, 2, 3, 3), ("before the read: not looked at", -5, 3, 3, 3), ("after the read: counted", 15, 2, 3, 3),
        ("after the read and unaccounted for", 15, 3, 3, 0)):
    ids = placed(now_held, sl_price=170)
    t = int(time.time() * 1000)
    order._write_stop(order.STOP_RECORDS_DIR, ids["sl"], {**order._stop_rec(ids["sl"]), "leg": {"held": held_then, "t": t, "t2": t + 10}})
    refused(ids["sl"], at=AT)
    TRADES.append({"time": t + at, "side": "BUY_OPEN", "quantity": "1"})
    back(f"a fill while the count was being read, {label}", want)

# ── 3a-4b. one empty read of the positions is not a close ──
def blink(fn):
    _gr = order._request
    order._request = lambda m, path, env, *a, **k: [] if path == "/futures/positions" else _gr(m, path, env, *a, **k)
    _gp.get_positions = lambda env: []
    fn()
    order._request, _gp.get_positions = _gr, _gpf


ids = placed(3, sl_price=170)
refused(ids["sl"])
blink(run)
check(not EVENTS and ids["sl"] in order._stop_ids(order.STOP_RECORDS_DIR), "empty when the refusal is found: kept")
run()
check(reasons() == [("rejected", True)] and legs_of("SELL_CLOSE") == [("170.00", "3")], "back next pass: told, put back", (EVENTS, STOPS))
ids = placed(3, sl_price=170)
refused(ids["sl"])
blink(run)
_lr = order._leg_row
order._leg_row = lambda *a: (0, 0, None)
run()
order._leg_row = _lr
check(not EVENTS and order._stop_ids(order.REJECTED_DIR) == {ids["sl"]}, "held when the refusal is noted, zero right after: a first zero, nothing said yet", EVENTS)
run()
check(reasons() == [("rejected", True)], "then told and put back", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"], last="160")
run()
for _ in range(3):   # zero, held, zero, held …: never two in a row
    blink(run)
    run()
FAULT["last"] = "200"
run()
check(reasons() == [("rejected", False), ("restored", None)], "empty while it waits to be put back, again and again: kept, put back", EVENTS)
ids = placed(3, sl_price=170)
for _ in range(3):
    blink(run)
    run()
got = tp_after((5, None)) and legs_of("SELL_CLOSE")
check(got == [("170.00", "5")], "empty when the stops are aligned: the whole-leg stop stays one and follows the leg", got)

# ── 3a-5. no way to lose the notice ──
ids = placed(3, sl_price=170)
refused(ids["sl"], lost=True, nolookup=True)
run()
check(reasons() == [("rejected", False)] and legs_of("SELL_CLOSE") == [("170.00", "3")], "N3: put back but the reply is lost: told none stands", EVENTS)
run()
check(reasons()[1:] == [("restored", None)] and len(legs_of("SELL_CLOSE")) == 1, "N3: found next pass by its clientOrderId: restored, one stop", (EVENTS, STOPS))
ids = placed(3, sl_price=170)
refused(ids["sl"])
_pd = order._put_back_done
order._put_back_done = lambda *a: (_ for _ in ()).throw(KeyboardInterrupt())
try:
    run()
except KeyboardInterrupt:
    pass
order._put_back_done = _pd
run()
check(reasons() == [("rejected", True)] and len(legs_of("SELL_CLOSE")) == 1, "N3: killed right after the placement: told, one stop", (EVENTS, STOPS))
order.cancel_algo_order(ENV, "NVDAUSDT", ids["sl"])
check(not legs_of("SELL_CLOSE"), "N3: and the old id still takes the stop put back for it", STOPS)
ids = placed(3, sl_price=170)
refused(ids["sl"])
_ws = order._write_stop
order._write_stop = lambda where, oid, c: False if where == order.REJECTED_DIR else _ws(where, oid, c)
run()
order._write_stop = _ws
run()
check(reasons() == [("rejected", True)], "the entry could not be written: its record is kept, told next pass", EVENTS)
_ds = order._drop_stop
ids = placed(3, sl_price=170)
refused(ids["sl"])
seen = []
order._drop_stop = lambda where, oid: (seen.append(order._stop_rec(oid, order.REJECTED_DIR) is not None)
                                       if where == order.STOP_RECORDS_DIR and oid == ids["sl"] else None, _ds(where, oid))[1]
run()
order._drop_stop = _ds
check(seen == [True], "the entry is written before the record goes", seen)

# ── 3a-6. its owner comes first ──
for label, act in (("cancels it", lambda: order.cancel_algo_order(ENV, "NVDAUSDT", ids["sl"])),
                   ("cancels everything on the symbol", lambda: order.cancel_protective_orders(ENV, "NVDAUSDT")),
                   ("places a newer stop", lambda: (stop("own", "185", 3), order._record_stop(ENV, "own", VS, "long", "185", False, "whole", 3)))):
    ids = placed(3, sl_price=170)
    refused(ids["sl"], at=10 ** 12)
    FAULT["on_post"] = act
    run()
    check([t for t, _ in legs_of("SELL_CLOSE") if t == "170.00"] == [] and not EVENTS, f"its owner {label} while it is being put back: taken away again", (STOPS, EVENTS))
ids = placed(3, sl_price=170)
refused(ids["sl"])
oid, rec = order.rejected_stops(ENV)[0]
order.settle_rejected(oid)
check(order.replace_rejected_stop(ENV, oid, rec)[0] == "gone" and not POSTS, "cancelled just before the placement: nothing is sent", POSTS)
for before in (True, False):
    ids = placed(3, sl_price=170)
    refused(ids["sl"], last="160")
    if not before:
        run()
    order.cancel_protective_orders(ENV, "NVDAUSDT")
    FAULT["last"] = "200"
    run()
    run()
    check(not legs_of("SELL_CLOSE"), f"cancel_protective_orders {'before' if before else 'after'} the refusal is seen: not put back", STOPS)
fresh(2, ("A", "170", 2))
LEG[(VS, "LONG")] = 4
run()
new = next(iter(STOPS))
refused(new, last="160")
run()
check(order._successors() == {"A": new}, "a chain that ends in a refused stop is not pruned", order._successors())
stop("x", "150", 1, side="BUY_CLOSE")
run()
check(order._successors() == {"A": new}, "nor when the open list is not empty", order._successors())
order.cancel_algo_order(ENV, "NVDAUSDT", "A")
check(not order._stop_ids(order.REJECTED_DIR), "cancelling the old id ends the retries of the stop that stood in for it")
ids = placed(3, sl_price=170)
t0 = order._stop_rec(ids["sl"])["born"]
order._write_stop(order.STOP_RECORDS_DIR, ids["sl"], {**order._stop_rec(ids["sl"]), "born": 5})
AVAIL[(VS, "LONG")] = 2
run()
check([order._stop_rec(i)["born"] for i in STOPS] == [5], "a re-sized stop is as old as the one it stands for", STOPS)
pid = part_tp(4, 3)
refused(pid)
AVAIL[(VS, "LONG")] = 1
oid, rec = order.rejected_stops(ENV)[0]
order.replace_rejected_stop(ENV, oid, rec)
check(legs_of("SELL_CLOSE") == [("260.00", "1")], "a refused part stop comes back for no more than available", STOPS)
got = tp_after((4, None))
check(got == [["3"]], "and gets its own count back when the lock goes", got)
ids = placed(3, sl_price=170)
refused(ids["sl"])
run()
for x in [i for i, v in STOPS.items() if v["side"] == "SELL_CLOSE"]:
    refused(x, rejected=FAULT["rejected"] | {x}, at=AT + order.REJECT_WINDOW_MS + 1)
run()
check(reasons() == [("rejected", True)] * 2, "refused again more than a day later: its own event, told", EVENTS)
ids = placed(3, sl_price=170)
refused(ids["sl"], last="170")
run()
check(not POSTS and EVENTS[0][1].get("past") is True, "the price exactly at the trigger: not put back", (POSTS, EVENTS))
part_tp(4, 3)
stop("wsame", "260", 4)
order._record_stop(ENV, "wsame", VS, "long", "260", True, "whole", 4, leg={"held": 4, "t": 1})
got = tp_after((4, 2), (4, None))
check([sorted(x) for x in got] == [["2", "2"], ["3", "4"]], "a whole and a part stop at one trigger, cut to one count: still two stops, each gets its own back", (got, STOPS))
part_tp(4, 2)
stop("wsame", "260", 4)
order._record_stop(ENV, "wsame", VS, "long", "260", True, "whole", 4, leg={"held": 4, "t": 1})
got = tp_after((4, 2), (4, None))
check([sorted(x) for x in got] == [["2", "2"], ["2", "4"]], "a whole and a part stop at one trigger stay two stops", (got, STOPS))

check(not hasattr(order, "watch_stops"), "the hotfix's own detection is gone (two would tell one refusal twice)")
# stops that are not ours count for nothing
reset(long=3)
os.path.exists(venue_wiring.PROTECT_LEGS_PATH) and os.remove(venue_wiring.PROTECT_LEGS_PATH)
stop("theirs", "170", 5, cid="web_abc")
run()
check(not POSTS and not DELETES and order.stop_alignment(ENV) == {} and not kinds(), "another's stop over available is not ours to align or record")
# put back for what it is meant to cover
fresh(4)
pid = order.place_protective_orders(ENV, "NVDAUSDT", "long", qty=2 * C, tp_price=260)["tp"]["algoId"]
run()
refused(pid)
oid, rec = order.rejected_stops(ENV)[0]
check(order.replace_rejected_stop(ENV, oid, rec)[0] == "replaced" and legs_of("SELL_CLOSE") == [("260.00", "2")],
      "a refused part stop comes back at its own count", STOPS)
check(order.replace_rejected_stop(ENV, oid, rec)[0] == "replaced" and len(legs_of("SELL_CLOSE")) == 1,
      "put back but not settled (killed in between): not placed twice", STOPS)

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
