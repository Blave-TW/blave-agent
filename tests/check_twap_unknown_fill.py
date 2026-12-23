"""分批下單 (and a custom executor) books every fill or parks the order — never reads one as "not
filled": under self_ledger the same amount would be bought again (a close takes the user's own
position) and no later round corrects the book. No network, no keys; every number is made up.

One-symbol runs on lib.execute._twap_thread / _custom_thread over a made-up account:
  T1  a slice filled, its price shows up a few reads later → booked, the slices go on
  T2  …never → parked under its order id, no more slices; what the earlier slices filled is
      booked; the next round books the parked one: account = book. An entry, a close, spot, custom
  T3  …and the order has no id to look it up by → HALT, the earlier slices booked
  T4  a slice sent and not answered → the same as T2
  T5  slices under the venue minimum, the one market order for the remainder: priced late, never,
      not answered, rejected, refused by 暫停 → the earlier slices are booked in every case
  T6  a slice that filled nothing is a failed slice, the run goes on
  T7  暫停, a restart or an account hold before anything filled is not an order error
Whole rounds, portfolio.reconcile to order_binance, only HTTP faked:
  R1  one slice of the entry / of the exit answers without a price for 2 / 10 reads, or its answer is
      lost (taken / not taken): account = book = target, the exit leaves the user's own part alone
  R2  the process dies after two slices → the next start HALTs, no order goes out
  R3  the marker that says so cannot be written → no entry starts; a close still goes out
  R4  the market order for the remainder is refused round after round: one notice at the 3rd in a row,
      an entry waits longer each time, a close is asked for every round; a fill ends the count
Spot market orders, HTTP faked, five venues:
  V1  no answer to the order → outcome unknown, sent once
  V2  the reads after it fail: a few → its fill, all → outcome unknown
  V3  ended with part of it filled → that part, not a rejection
  V4  accepted without an id → outcome unknown

Run: cd blave-agent && .venv/bin/python tests/check_twap_unknown_fill.py
"""
import importlib
import json
import os
import sys
import tempfile
import threading
import time
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="twap-unknown-", dir=os.environ.get("SCRATCHPAD") or None)
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
    os.environ[k] = WS
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT"):
    os.environ.pop(k, None)
for d in ("manager", "state", "strategies/s1"):
    os.makedirs(os.path.join(WS, d), exist_ok=True)
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
sys.path.insert(0, ROOT)


def _no_real_env(event, args):
    if event == "open" and os.path.abspath(str(args[0])) == os.path.join(ROOT, ".env"):
        raise PermissionError("the repo .env must never be read by a test")


sys.addaudithook(_no_real_env)
os.chdir(WS)

import requests  # noqa: E402

import lib.events as events  # noqa: E402
from lib import execute, guard, portfolio, stock_perps, unconfirmed, venue_wiring  # noqa: E402

stock_perps.binance_class = lambda sym: "COIN"
guard.check_account = lambda *a, **k: None
portfolio._ACCOUNT_SHORT_MIN_S = 0
notes, emitted = [], []
execute._notify_fn = notes.append
events.emit = lambda ev, **kw: emitted.append((ev, kw))
venue_wiring.instrument_gate = lambda *a, **k: None
real_auto, real_query = venue_wiring.auto_place_order, venue_wiring.query_parked_order
real_twap = execute.run_twap
execute.run_twap = lambda sym, side, qty, dur, n, *a, **k: real_twap(sym, side, qty, n * 0.01 / 60, n, *a, **k)
fails = 0


class Clock:
    """The order libs' and lib.execute's clock: a sleep passes at once."""
    skew = 0.0
    time = staticmethod(lambda: time.time() + Clock.skew)
    monotonic = staticmethod(lambda: time.monotonic() + Clock.skew)

    @staticmethod
    def sleep(s):
        Clock.skew += s


execute.time = Clock


def check(ok, name):
    global fails
    print(("ok   " if ok else "FAIL ") + name, flush=True)
    fails += 0 if ok else 1


def rows():
    try:
        return [json.loads(x) for x in open("manager/orders.jsonl")]
    except OSError:
        return []


def errors(kind=None):
    p = "manager/order_errors.json"
    out = json.load(open(p)) if os.path.exists(p) else []
    return [e for e in out if e.get("kind") == kind]


def booked():
    return round(sum(leg.get("signed_qty") or 0 for r in rows() for leg in r["legs"]), 6)


def parked():
    return list(unconfirmed.load().values())


def target(usd, style):
    json.dump({"symbol": "ETHUSDT", "position": (usd > 0) - (usd < 0), "market": "swap",
               "updated_at": int(time.time())}, open("strategies/s1/state.json", "w"))
    json.dump({"self_ledger": True, "amounts": {"s1": abs(usd) or 400}, "exchanges": {"s1": "binance"},
               "execution_default": style}, open("manager/portfolio_config.json", "w"))


def reset(usd=0, style=None):
    guard.clear_halt("test")
    execute._inflight.clear()
    for m in execute.list_inflight():
        execute._remove_inflight_marker(m["key"])
    getattr(portfolio, "_async_results", []).clear()
    portfolio._reject_mem = None
    for p in ("manager/order_errors.json", "manager/orders.jsonl", unconfirmed.PATH, "state/execution/kick",
              portfolio.REJECT_BACKOFF_PATH):
        if os.path.exists(p):
            os.remove(p)
    notes.clear()
    emitted.clear()
    json.dump({"seeded_at": "2026-01-01T00:00:00", "own_only_basis": 1, "symbols": {}},
              open("manager/ledger_seed.json", "w"))
    target(usd, style or {"type": "twap", "duration_min": 4})


# ── one-symbol runs ───────────────────────────────────────────────────────────

class Account:
    """auto_place_order over an account at price 100. says[n] = how the n-th order is answered:
    'unpriced', 'lost', 'below', 'rejected', 'halted', 'nothing', None = in full."""

    def __init__(self, says, known_after=10 ** 6, order_id=True):
        self.says, self.known_after, self.order_id = says, known_after, order_id
        self.n, self.held, self.fills, self.asked = 0, 0.0, {}, []

    def place(self, symbol, signed, spec=None, reduce_only=False, exchange=None, contributors=None, **kw):
        self.n += 1
        how = self.says.get(self.n)
        if how == "below":
            return False
        if how == "rejected":
            raise RuntimeError("venue refused the order")
        if how == "halted":
            guard.trip_halt("paused by the user", "test")
            raise guard.Halted("state/HALT is set")
        if how == "nothing":
            return {"exchange": "binance", "executed_qty": 0.0, "avg_price": 0.0, "order_id": str(self.n)}
        qty = round(signed / 100.0, 6)
        self.held = round(self.held + qty, 6)
        self.fills[str(self.n)] = abs(qty)
        if how == "lost":
            raise unconfirmed.OrderOutcomeUnknown("sent, no answer", venue="binance",
                                                  venue_symbol="ETHUSDT", order_id=str(self.n))
        out = {"exchange": "binance", "executed_qty": abs(qty),
               "avg_price": 0.0 if how == "unpriced" else 100.0}
        if self.order_id:
            out["order_id"] = str(self.n)
        if reduce_only:
            out["unit_cost"] = 80.0
        return out

    def query(self, entry):
        self.asked.append(entry)
        got = self.fills.get(str(entry.get("order_id")))
        return (got, 100.0) if got and len(self.asked) > self.known_after else None


def twap(a, usd=400.0, symbol="ETHUSDT", reduce_only=False, n=4):
    venue_wiring.auto_place_order, venue_wiring.query_parked_order = a.place, a.query
    stop = threading.Event()
    execute._twap_thread(symbol, usd, None, reduce_only, "binance", [{"strategy": "s1"}], n, n, stop)


def custom(a, usd=400.0, symbol="ETHUSDT", reduce_only=False, n=4):
    def fn(_symbol, _side, total, ctx):
        for _ in range(n):
            if ctx.stop_requested():
                return
            try:
                ctx.place_slice(total / n)
            except RuntimeError:
                pass   # an executor that shrugs a failed slice off
    venue_wiring.auto_place_order, venue_wiring.query_parked_order = a.place, a.query
    execute._custom_thread(symbol, usd, None, reduce_only, "binance", [{"strategy": "s1"}], "mine", fn,
                           threading.Event())


def held(a, name, sent, earlier, usd, symbol="ETHUSDT", oid=None):
    """The n-th order is parked, nothing followed it, the earlier fills are booked; the venue then
    tells what it filled and the book is the account."""
    p = parked()
    check(len(p) == 1 and p[0]["order_id"] == (oid or str(sent)) and p[0]["key"] == symbol
          and p[0]["venue"] == "binance" and p[0]["venue_symbol"] == "ETHUSDT" and not p[0]["manual"]
          and abs(p[0]["signed_diff"] - usd) < 1e-6,
          f"{name}: parked under its order id at what was asked for ({p})")
    check(a.n == sent and booked() == earlier and not guard.halted(),
          f"{name}: {sent} orders, {earlier} booked, no HALT ({a.n}, {booked()})")
    check(len(errors("order_unconfirmed")) == 1 and not errors(),
          f"{name}: one 結果不明 row, no order error ({errors('order_unconfirmed')}, {errors()})")
    a.known_after = 0
    portfolio._settle_parked()
    check(not parked() and booked() == a.held, f"{name}: the next round books it ({booked()} of {a.held})")


reset()
a = Account({2: "unpriced"}, known_after=2)
twap(a)
check(a.n == 4 and booked() == a.held == 4.0 and not parked() and not errors(),
      f"T1 the price arrives late: booked, all four slices went (account {a.held}, booked {booked()})")

for name, run in (("T2", twap), ("T2 custom", custom)):
    reset()
    a = Account({2: "unpriced"})
    run(a)
    held(a, f"{name} never priced", 2, 1.0, 100.0)
reset()
a = Account({1: "unpriced"})
twap(a)
held(a, "T2 the first slice", 1, 0.0, 100.0)
reset()
a = Account({2: "unpriced"})
twap(a, usd=-400.0, reduce_only=True)
held(a, "T2 a close", 2, -1.0, -100.0)
reset()
a = Account({2: "unpriced"})
twap(a, symbol="ETHUSDT@spot")
check([e.get("limit") for e in a.asked[-1:]] == [True] and all(e.get("limit") for e in parked()),
      f"T2 spot: asked of the spot order ({a.asked[-1:]}, {parked()})")
held(a, "T2 spot", 2, 1.0, 100.0, symbol="ETHUSDT@spot")

reset()
a = Account({2: "unpriced"}, order_id=False)
twap(a)
check(guard.halted() and a.n == 2 and booked() == 1.0 and [e["manual"] for e in parked()] == [True],
      f"T3 no id: HALT, the first slice booked ({a.n}, {booked()}, {parked()})")

for name, run in (("T4", twap), ("T4 custom", custom)):
    reset()
    a = Account({3: "lost"})
    run(a)
    held(a, f"{name} no answer", 3, 2.0, 100.0)

reset()
a = Account({3: "below", 4: "unpriced"}, known_after=2)
twap(a)
check(a.n == 4 and booked() == a.held == 4.0 and not parked() and not guard.halted(),
      f"T5 remainder priced late: booked ({a.held}, {booked()})")
for how in ("unpriced", "lost"):
    reset()
    a = Account({3: "below", 4: how})
    twap(a)
    held(a, f"T5 remainder {how}", 4, 2.0, 200.0)
reset()
a = Account({3: "below", 4: "rejected"})
twap(a)
if hasattr(portfolio, "_count_async_results"):   # the next round's first step
    portfolio._count_async_results(portfolio._RejectBackoff(False))
check(booked() == a.held == 2.0 and not guard.halted() and len(errors()) == 1
      and "refused" in errors()[0]["error"],
      f"T5 remainder rejected: the slices are booked, one order error, no HALT "
      f"({booked()} of {a.held}, {errors()}, halted {guard.halted()})")
reset()
a = Account({3: "below", 4: "halted"})
twap(a)
check(booked() == a.held == 2.0 and guard.halted() and not errors(),
      f"T5 remainder refused by 暫停: the slices are booked, no order error ({booked()} of {a.held}, {errors()})")

reset()
a = Account({2: "nothing"})
twap(a)
check(a.n == 4 and booked() == a.held == 3.0 and not parked(),
      f"T6 a slice that filled nothing: the others go on ({a.n}, {booked()} of {a.held})")

for name, where, stop_it, says in (
        ("暫停 between slices", guard, {"halted": lambda: True}, {}),
        ("a restart", guard, {"restart_stopped": lambda: True}, {}),
        ("an account hold", execute, {"_account_held": lambda ex: True}, {}),
        ("暫停 at the remainder", guard, {}, {1: "below", 2: "halted"})):
    reset()
    saved = {k: getattr(where, k) for k in stop_it}
    for k, x in stop_it.items():
        setattr(where, k, x)
    a = Account(says)
    twap(a)
    for k, x in saved.items():
        setattr(where, k, x)
    check(a.held == 0 and not errors() and not rows(), f"T7 {name}: no order error ({errors()})")

venue_wiring.auto_place_order, venue_wiring.query_parked_order = real_auto, real_query


# ── HTTP fakes ────────────────────────────────────────────────────────────────

class Resp:
    def __init__(self, body, code=200):
        self.status_code, self.body, self.text = code, body, json.dumps(body)
        self.ok, self.headers = code < 400, {}

    def json(self):
        return self.body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(str(self.status_code))


def wire(handle):
    def go(method, url, params=None, data=None, **k):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        q.update(params or {})
        if isinstance(data, str) and data.startswith("{"):
            q.update(json.loads(data))
        elif isinstance(data, str):
            q.update(urllib.parse.parse_qsl(data))
        return handle(method.upper(), u.path, q)
    requests.request = go
    requests.get = lambda url, **k: go("GET", url, **k)
    requests.post = lambda url, data=None, **k: go("POST", url, data=data, **k)


def cut():
    raise requests.exceptions.ReadTimeout("read timed out")


class Binance:
    """USDⓈ-M, one-way, ETHUSDT at 100, its own record of the position."""

    def __init__(self, user=0.0):
        self.pos, self.orders, self.unpriced, self.lose = user, {}, {}, {}

    def break_order(self, n, fault):
        self.unpriced = {n: fault["unpriced"]} if "unpriced" in fault else {}
        self.lose = {n: fault["lose"]} if "lose" in fault else {}

    def handle(self, method, path, q):
        if path.endswith("/time"):
            return Resp({"serverTime": int(time.time() * 1000)})
        if path.endswith("exchangeInfo"):
            return Resp({"symbols": [{
                "symbol": "ETHUSDT", "status": "TRADING", "contractType": "PERPETUAL", "underlyingType": "COIN",
                "baseAsset": "ETH", "quoteAsset": "USDT", "filters": [
                    {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001", "maxQty": "1000"},
                    {"filterType": "MARKET_LOT_SIZE", "stepSize": "0.001", "minQty": "0.001", "maxQty": "1000"},
                    {"filterType": "PRICE_FILTER", "tickSize": "0.01"},
                    {"filterType": "MIN_NOTIONAL", "notional": "20"}]}]})
        if path.endswith("premiumIndex"):
            return Resp({"symbol": "ETHUSDT", "markPrice": "100"})
        if path.endswith("positionSide/dual"):
            return Resp({"dualSidePosition": False})
        if path.endswith("positionRisk"):
            return Resp([{"symbol": "ETHUSDT", "positionAmt": str(self.pos), "positionSide": "BOTH",
                          "leverage": "5", "markPrice": "100", "entryPrice": "100", "unRealizedProfit": "0",
                          "notional": str(self.pos * 100), "marginType": "cross"}])
        if path == "/fapi/v1/order" and method == "POST":
            n = len(self.orders) + 1
            lose = self.lose.get(n)
            if lose == "not taken":
                self.orders[n] = None
                cut()
            qty = float(q["quantity"])
            if q.get("reduceOnly") == "true":
                qty = min(qty, abs(self.pos))
            self.pos = round(self.pos + (qty if q["side"] == "BUY" else -qty), 6)
            self.orders[n] = {"orderId": n, "clientOrderId": q["newClientOrderId"], "symbol": "ETHUSDT",
                              "status": "FILLED", "avgPrice": "100", "executedQty": str(qty), "origQty": str(qty)}
            if lose:
                cut()
            return Resp({**self.orders[n], "status": "NEW"})
        if path == "/fapi/v1/order":
            hit = [o for o in self.orders.values() if o and (
                str(o["orderId"]) == str(q.get("orderId")) or o["clientOrderId"] == q.get("origClientOrderId"))]
            if not hit:
                return Resp({"code": -2013, "msg": "Order does not exist."}, 400)
            o = dict(hit[0])
            if self.unpriced.get(o["orderId"], 0) > 0:
                self.unpriced[o["orderId"]] -= 1
                o["avgPrice"] = "0"
            return Resp(o)
        return Resp([])


def rounds(n):
    for _ in range(n):
        Clock.skew += 300
        portfolio.reconcile(get_positions_fn=venue_wiring.auto_get_positions,
                            place_order_fn=execute.dispatch_order, threshold=10, send_telegram_fn=notes.append)
        for r in list(execute._inflight.values()):
            r["thread"].join(30)


def book():
    return round(float((portfolio.ledger_positions().get("ETHUSDT") or {}).get("qty") or 0), 6)


bn = importlib.import_module("lib.order_binance")
bn.time = Clock
real_time = portfolio.time
portfolio.time = type("T", (), {**{k: staticmethod(getattr(time, k)) for k in ("strftime", "gmtime", "localtime")},
                                "time": Clock.time, "monotonic": Clock.monotonic, "sleep": Clock.sleep})
venue_wiring.read_env = lambda path=".env": {"BINANCE_API_KEY": "k", "BINANCE_SECRET_KEY": "s"}
for label, fault in (("two reads without a price", {"unpriced": 2}), ("ten reads without a price", {"unpriced": 10}),
                     ("its answer lost, taken", {"lose": "taken"}), ("its answer lost, not taken", {"lose": "not taken"})):
    for leg in ("entry", "exit"):
        v = Binance(user=0.7)
        wire(v.handle)
        reset(usd=400)
        v.break_order(2 if leg == "entry" else None, fault)
        rounds(8)
        bot = round(v.pos - 0.7, 6)
        check(bot == book() == 4.0 and not parked() and not guard.halted(),
              f"R1 {leg}, {label}: the bot's part of the account {bot}, book {book()}, wanted 4.0")
        v.break_order(len(v.orders) + 2 if leg == "exit" else None, fault)
        target(0, {"type": "twap", "duration_min": 4})
        rounds(8)
        check(v.pos == 0.7 and book() == 0 and not parked() and not guard.halted(),
              f"R1 {leg}, {label}: out again, the user's 0.7 stays ({v.pos}, book {book()})")

# R2: the marker and two slices' fills are all a dead process leaves
v = Binance()
wire(v.handle)
reset(usd=400)
gate = threading.Event()
execute.run_twap = lambda *a, **k: (a[5](a[0], a[1], 100.0), a[5](a[0], a[1], 100.0), gate.wait(30),
                                    (_ for _ in ()).throw(SystemExit))[0]
portfolio.reconcile(get_positions_fn=venue_wiring.auto_get_positions, place_order_fn=execute.dispatch_order,
                    threshold=10, send_telegram_fn=notes.append)
stop_at = time.time() + 10
while len(v.orders) < 2 and time.time() < stop_at:
    time.sleep(0.01)
execute._inflight.clear()   # the thread's registry dies with the process; the marker stays
found = execute.reap_dead_inflight()
rounds(2)
check(found == 1 and guard.halted() and len(v.orders) == 2 and v.pos == 2.0,
      f"R2 killed after two slices: HALT at the next start, nothing sent ({found}, {len(v.orders)} orders)")
gate.set()
execute.run_twap = lambda sym, side, qty, dur, n, *a, **k: real_twap(sym, side, qty, n * 0.01 / 60, n, *a, **k)

real_marker = execute._write_inflight_marker
for style in ({"type": "twap", "duration_min": 4}, {"type": "chase"}):
    v = Binance()
    wire(v.handle)
    reset(usd=400, style=style)
    execute._write_inflight_marker = lambda key, *a: False
    try:
        rounds(1)
    finally:
        execute._write_inflight_marker = real_marker
    check(not v.orders and not execute._inflight,
          f"R3 {style['type']}: no marker, no entry ({len(v.orders)} orders)")
v = Binance()
wire(v.handle)
reset(usd=400)
rounds(1)
target(0, {"type": "twap", "duration_min": 4})
execute._write_inflight_marker = lambda key, *a: False
try:
    rounds(2)
finally:
    execute._write_inflight_marker = real_marker
check(v.pos == 0 == book(), f"R3 a close goes out without one ({v.pos}, {book()})")

for leg in ("entry", "close"):
    v = Binance()
    wire(v.handle)
    reset(usd=400)
    if leg == "close":
        rounds(2)
        target(0, {"type": "twap", "duration_min": 4})
    notes.clear()
    refused, let = [], [False]

    def place(symbol, signed, *args, **kw):
        if let[0]:
            return real_auto(symbol, signed, *args, **kw)
        if abs(signed) < 399:
            return False
        refused.append(signed)
        raise RuntimeError("margin is not enough")
    venue_wiring.auto_place_order = place
    rounds(8)
    told = [n for n in notes if "margin is not enough" in n]
    loud = [e for e in errors() if not e.get("silent")]
    check(len(told) == len(loud) == 1 and not guard.halted(),
          f"R4 {leg}: {len(refused)} refused in 8 rounds, one notice ({notes}, {errors()})")
    check(len(refused) < 8 if leg == "entry" else len(refused) == 8,
          f"R4 {leg}: {'waits longer each time' if leg == 'entry' else 'asked for every round'} ({len(refused)})")
    let[0] = True
    rounds(30)
    check(v.pos == book() == (4.0 if leg == "entry" else 0), f"R4 {leg}: accepted at last ({v.pos}, {book()})")
    legs = json.load(open(portfolio.REJECT_BACKOFF_PATH))["legs"]
    check(not legs, f"R4 {leg}: a fill ends the count ({legs})")
venue_wiring.auto_place_order = real_auto
portfolio.time = real_time

# ── spot market orders ────────────────────────────────────────────────────────

RULES = {"min_notional": 5.0, "min_amt": 5.0, "min_quote": 5.0, "active": True, "min_qty": 0.001,
         "step": "0.001", "base_precision": "0.001"}
SPOT = {   # the answers: accepted, filled, half filled then ended
    "binance": (None,
                {"orderId": 7, "status": "FILLED", "executedQty": "1", "cummulativeQuoteQty": "100"},
                {"orderId": 7, "status": "EXPIRED", "executedQty": "0.5", "cummulativeQuoteQty": "50"}),
    "okx": ({"code": "0", "data": [{"ordId": "7", "sCode": "0"}]},
            {"code": "0", "data": [{"ordId": "7", "state": "filled", "accFillSz": "1", "avgPx": "100"}]},
            {"code": "0", "data": [{"ordId": "7", "state": "canceled", "accFillSz": "0.5", "avgPx": "100"}]}),
    "bybit": ({"retCode": 0, "result": {"orderId": "7"}},
              {"retCode": 0, "result": {"list": [{"orderId": "7", "orderStatus": "Filled", "cumExecQty": "1",
                                                  "avgPrice": "100", "cumExecFee": "0"}]}},
              {"retCode": 0, "result": {"list": [{"orderId": "7", "orderStatus": "PartiallyFilledCanceled",
                                                  "cumExecQty": "0.5", "avgPrice": "100", "cumExecFee": "0"}]}}),
    "bingx": ({"code": 0, "data": {"orderId": 7}},
              {"code": 0, "data": {"orderId": 7, "status": "FILLED", "executedQty": "1",
                                   "cummulativeQuoteQty": "100"}},
              {"code": 0, "data": {"orderId": 7, "status": "CANCELED", "executedQty": "0.5",
                                   "cummulativeQuoteQty": "50"}}),
    "gateio": ({"id": 7, "status": "open"},
               {"id": 7, "status": "closed", "type": "market", "side": "buy", "amount": "100",
                "avg_deal_price": "100", "filled_total": "100"},
               {"id": 7, "status": "cancelled", "type": "market", "side": "buy", "amount": "100",
                "avg_deal_price": "100", "filled_total": "50"}),
}
NO_ID = {"binance": {"status": "FILLED", "executedQty": "0", "cummulativeQuoteQty": "0"},
         "okx": {"code": "0", "data": [{"sCode": "0"}]}, "bybit": {"retCode": 0, "result": {}},
         "bingx": {"code": 0, "data": {}}, "gateio": {"status": "open"}}


def spot_buy(venue, post, reads=None, failed_reads=0):
    """(what place_spot_market_order gave or raised, order POSTs sent)."""
    lib = importlib.import_module(f"lib.order_{venue}")
    seen = {"post": 0, "read": 0}

    def handle(method, path, q):
        if method == "POST":
            seen["post"] += 1
            return post() if callable(post) else Resp(post)
        seen["read"] += 1
        if seen["read"] <= failed_reads:
            cut()
        return Resp(reads)
    env = {f"{venue.upper()}_{k}": "k" for k in ("API_KEY", "SECRET_KEY", "API_SECRET", "PASSPHRASE", "SECRET")}
    saved = {k: getattr(lib, k) for k in ("get_spot_rules", "_spot_rules", "time", "_time_offset") if hasattr(lib, k)}
    lib.time = Clock
    for k in ("get_spot_rules", "_spot_rules"):
        if hasattr(lib, k):
            setattr(lib, k, lambda *a, **kw: dict(RULES))
    wire(handle)
    try:
        got = lib.place_spot_market_order(env, "ETHUSDT", "buy", quote_qty=100.0, client_order_id="blt1")
    except Exception as e:
        got = e
    finally:
        for k, x in saved.items():
            setattr(lib, k, x)
    return got, seen["post"]


def unknown(e):
    return isinstance(e, unconfirmed.OrderOutcomeUnknown)


for venue, (accepted, full, half) in SPOT.items():
    got, sent = spot_buy(venue, cut)
    check(unknown(got) and sent == 1, f"V1 {venue} spot: no answer → unknown, sent once ({sent}, {got!r})")
    if accepted:
        got, _ = spot_buy(venue, accepted, full, failed_reads=2)
        check(isinstance(got, dict) and got["executed_qty"] == 1.0 and got["avg_price"] == 100.0,
              f"V2 {venue} spot: two failed reads → its fill ({got!r})")
        got, _ = spot_buy(venue, accepted, full, failed_reads=10 ** 6)
        check(unknown(got), f"V2 {venue} spot: never readable → unknown ({got!r})")
    got, _ = spot_buy(venue, accepted or half, half)
    check(isinstance(got, dict) and got["executed_qty"] == 0.5, f"V3 {venue} spot: ended half filled → 0.5 ({got!r})")
    got, _ = spot_buy(venue, NO_ID[venue], full)
    check(unknown(got), f"V4 {venue} spot: accepted without an id → unknown ({got!r})")

got, sent = spot_buy("bybit", cut, SPOT["bybit"][1])
check(isinstance(got, dict) and got["executed_qty"] == 1.0 and sent == 1,
      f"V1 bybit spot: no answer, but listed under our orderLinkId → its fill, sent once ({sent}, {got!r})")

print("ALL OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
