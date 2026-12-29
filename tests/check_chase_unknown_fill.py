"""限價追價 never re-posts, and never sends a market remainder, over an order whose fill it cannot
read: the order is read again for a few seconds, then parked under its id, and its fill is booked
from the venue's answer. Under self_ledger a fill read as nothing is bought a second time (a close
takes the user's own position) and no later round corrects the book. No network, no keys; every
number is made up.

One-symbol toolkits on lib.execute._chase_thread:
  K1  the status read fails twice after the cancel → counted late, the rest re-posted, no park
  K2  …it never reads → parked by order id at what that order was posted for, one post, no market,
      no kick; what earlier orders filled is booked
  K3  filled quantity, no price: late → counted; never (entry, and a close with the book's rate) → parked
  K4  the cancel answers canceled but the order still reads open → parked
  K5  Bybit (real get_order): an order it does not list is not "canceled, nothing filled" → parked
  K6  the cancel is never confirmed → parked; the next round cancels it by its id and books it once
  K7  a status or quote read fails while the order rests → the chase goes on; the chase crashes
      there → the fill is booked, or parked when it cannot be read
  K8  暫停 while it rests, fill not readable → parked, no plain order error
  K9  the market remainder comes back filled with no price → parked
  K10 spot, a sell: parked, asked of the spot order and booked
  K11 an added account's id: parked under it, and asked of that venue's lib
  K13 Bybit / Bitget: the read-back of an accepted post-only order fails → still handed over by its
      id (raising left it resting, tracked by nobody)
  K14 a filled quantity or price that is not a finite number (audit fix-028-hand-close-ledger-seed C4) → parked, not nothing filled
  K15 the ended order reads 0 filled once, then what filled before the cancel → counted; two zeros → nothing filled
  K16 the fill reads, only late: re-posted as ever (straight to market is for an order lib that says FILL_READ_S)
  K12 the re-reads end inside the time 全部平倉 waits for a running chase
Each venue's own lookup of a parked limit order, part-filled then cancelled:
  V1  perp ×8 (Hyperliquid: R1) and spot ×5: its filled part and price; still open → unknown; a spot buy net of its fee
  V2  an ended order whose filled quantity is not given, or filled with 0 → unknown; cancelled with 0 → nothing filled
  V3  …in the answer to a market order, through reconcile: sent once, parked, booked when the venue gives it
Hyperliquid through real reconcile rounds (tests/hyperliquid_fake.py), its switch off:
  R1  the fill rows answer 429: account = book = target, one order
  R2  a partly filled order, the price moves, the rows lag: the same
  R3  a close beside the user's own position of the same coin: the user's stays whole
  R4  a market order that fills in part and whose answer is lost: booked at what filled, the exit leaves the user's
  R5  …and Hyperliquid knows no such order, only its fill rows, one of them missing: nothing booked or sent until the row
      comes, the oid on the rows finds the order, or the user says what filled; an entry and a close, beside the user's
      own position, across a restart
  R6  a market order filled, the answer without totalSz / avgPx: one order, booked from its status
Hyperliquid's switch:
  S1  限價追價 selected → a market order and the notice, no resting order

Run: cd blave-agent && .venv/bin/python tests/check_chase_unknown_fill.py
"""
import contextlib
import importlib
import json
import os
import sys
import tempfile
import threading
import time
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="chase-unknown-", dir=os.environ.get("SCRATCHPAD") or None)
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
    os.environ[k] = WS
os.environ["BLAVE_HL_TESTNET"] = "1"
os.environ.pop("BLAVE_AGENT_LOCAL", None)
for d in ("manager", "state", "strategies/s1"):
    os.makedirs(os.path.join(WS, d), exist_ok=True)
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]


def _no_real_env(event, args):
    if event == "open" and os.path.abspath(str(args[0])) == os.path.join(ROOT, ".env"):
        raise PermissionError("the repo .env must never be read by a test")


sys.addaudithook(_no_real_env)
os.chdir(WS)

import hyperliquid_fake as hf  # noqa: E402
import lib.account_hyperliquid as hl_acct  # noqa: E402
import lib.events as events  # noqa: E402
import lib.order_binance as bn  # noqa: E402
import lib.order_bitget as bg  # noqa: E402
import lib.order_bybit as bb  # noqa: E402
import lib.order_hyperliquid as hl  # noqa: E402
from lib import execute, guard, hl_sign, portfolio, stock_perps, unconfirmed, venue_wiring  # noqa: E402

stock_perps.binance_class = lambda sym: "COIN"
SHIPPED = (getattr(execute, "_FILL_READ_GAPS_S", None), getattr(execute, "_FILL_READ_MAX_S", None))
execute._FILL_READ_GAPS_S = (0.01, 0.01, 0.01)
execute._CHASE_POLL_S, execute._CHASE_TIMEOUT_S = 0.02, 3.0
_sleep = time.sleep
execute.time = type("T", (), {"time": staticmethod(time.time), "monotonic": staticmethod(time.monotonic),
                              "sleep": staticmethod(lambda s: _sleep(min(s, 0.02)))})
notes, emitted, market = [], [], []
execute._notify_fn = notes.append
events.emit = lambda ev, **kw: emitted.append((ev, kw))
venue_wiring.instrument_gate = lambda *a, **k: None
venue_wiring.read_env = lambda path=".env": {}
real_auto = venue_wiring.auto_place_order
fails = 0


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


def reset(style="chase", usd=0):
    guard.clear_halt("test")
    for p in ("manager/order_errors.json", "manager/orders.jsonl", unconfirmed.PATH, "state/execution/kick"):
        if os.path.exists(p):
            os.remove(p)
    for box in (notes, emitted, market):
        box.clear()
    json.dump({"seeded_at": "2026-01-01T00:00:00", "own_only_basis": 1, "symbols": {}},
              open("manager/ledger_seed.json", "w"))
    target(usd, style)


def target(usd, style="chase"):
    json.dump({"symbol": "ETHUSDT", "position": (usd > 0) - (usd < 0), "market": "swap",
               "updated_at": int(time.time())}, open("strategies/s1/state.json", "w"))
    json.dump({"self_ledger": True, "amounts": {"s1": abs(usd) or 50}, "exchanges": {"s1": "hyperliquid"},
               "execution_default": {"type": style}}, open("manager/portfolio_config.json", "w"))


class Desk:
    """One symbol at 100. fill[i] = base filled of the i-th post while it rests ("all" = to the end);
    the price moves once after the first post, so a post not yet filled is cancelled and re-posted.
    after(n, row) = what the n-th status read of the ENDED first order answers (a row or a raise)."""

    def __init__(self, fill=(0.3, "all"), after=None, cancel=None, poll=None):
        self.fill, self.after, self.cancel_ans, self.poll = fill, after, cancel, poll
        self.orders, self.px, self.reads, self.quote_fails = {}, 100.0, 0, 0

    def tools(self, venue="binance", rate=None):
        return {"venue": venue, "bbo": self.bbo, "place": self.place, "status": self.status,
                "cancel": self.cancel, "unit_cost": lambda buy: rate}

    def bbo(self):
        if self.orders and self.quote_fails:
            self.quote_fails -= 1
            raise RuntimeError("quote timed out")
        return self.px, self.px + 0.1

    def place(self, usd, px, cid, buy, sold=0.0):
        i = len(self.orders) + 1
        want = self.fill[i - 1] if i <= len(self.fill) else "all"
        size = usd / px
        self.orders[str(i)] = {"status": "filled" if want == "all" else "open", "orig_qty": size,
                               "executed_qty": size if want == "all" else want, "avg_price": px}
        if i == 1:
            self.px += 1
        return {"order_id": str(i)}

    def status(self, oid):
        o = dict(self.orders[oid])
        if oid == "1" and self.poll and o["status"] == "open":
            self.poll()
        if oid == "1" and self.after and o["status"] in ("filled", "canceled"):
            self.reads += 1
            return self.after(self.reads, o)
        return o

    def cancel(self, oid):
        if self.cancel_ans:
            return self.cancel_ans(self.orders[oid])
        if self.orders[oid]["status"] == "open":
            self.orders[oid]["status"] = "canceled"
        return {"status": "canceled"}

    def bought(self):
        return round(sum(o["executed_qty"] for o in self.orders.values()), 6)


def fails_for(n):
    def after(i, row):
        if i <= n:
            raise RuntimeError("read timed out")
        return row
    return after


def unpriced_for(n):
    return lambda i, row: {**row, "avg_price": 0.0} if i <= n else row


ALWAYS = 10 ** 6


def chase(d, usd=100.0, symbol="ETHUSDT", reduce_only=False, venue="binance", rate=None, remainder=None):
    venue_wiring.auto_place_order = lambda s, x, *a, **k: market.append(x) or remainder or False
    try:
        execute._chase_thread(symbol, usd, None, reduce_only, venue, [{"strategy": "s1"}],
                              d.tools(venue, rate), threading.Event())
    finally:
        venue_wiring.auto_place_order = real_auto


def parked():
    return list(unconfirmed.load().values())


def held(d, name, usd=100.0, oid="1", sent=0, posts=1, symbol="ETHUSDT", venue="binance"):
    """The order is parked as posted, and nothing went out after it."""
    p = parked()
    ok = (len(p) == 1 and p[0]["order_id"] == oid and p[0]["key"] == symbol and p[0]["venue"] == venue
          and p[0]["venue_symbol"] == "ETHUSDT" and abs(p[0]["signed_diff"] - usd) < 1e-6
          and p[0]["sign"] == (1 if usd > 0 else -1) and p[0].get("limit") is True
          and not p[0]["manual"])
    check(ok, f"{name}: parked under its order id at what it was posted for ({p})")
    check(len(d.orders) == posts and len(market) == sent,
          f"{name}: nothing sent after it ({len(d.orders)} posts, market {market})")
    check(len(errors("order_unconfirmed")) == 1 and not guard.halted()
          and not os.path.exists("state/execution/kick"),
          f"{name}: one 結果不明 row, no HALT, no kick ({errors('order_unconfirmed')})")


# K1
reset()
d = Desk(after=fails_for(2))
chase(d)
check(d.bought() == booked() and len(d.orders) == 2 and not parked() and not market,
      f"K1 two failed reads: counted late, the rest re-posted, no park (bought {d.bought()}, booked {booked()}, {parked()})")

# K16
def slowly(i, row):
    _sleep(execute._FILL_READ_MAX_S + 0.02)
    return row


keep, execute._FILL_READ_MAX_S = execute._FILL_READ_MAX_S, 0.05
reset()
d = Desk(after=slowly)
chase(d)
execute._FILL_READ_MAX_S = keep
check(d.bought() == booked() and len(d.orders) == 2 and not parked() and not market,
      f"K16 a read that answers past the limit: the rest still re-posted, not sent to market ({len(d.orders)} posts, market {market})")

# K2
reset()
d = Desk(after=fails_for(ALWAYS))
chase(d)
held(d, "K2 never reads")
check(not rows(), f"K2 nothing booked until it is known ({rows()})")
reset()
d = Desk(fill=(0.3, 0.2, "all"))


def second_dies(oid, real=d.status, d=d):
    if oid == "2" and d.orders["2"]["status"] != "open":
        raise RuntimeError("read timed out")
    if oid == "2":
        d.px += 1
    return real(oid)


d.status = second_dies
chase(d)
held(d, "K2 the second order", usd=70.0, oid="2", posts=2)
check(booked() == 0.3, f"K2 the first order's 0.3 is booked, the second waits ({booked()})")

# K3
reset()
d = Desk(after=unpriced_for(2))
chase(d)
check(d.bought() == booked() and len(d.orders) == 2 and not parked(),
      f"K3 the price arrives late: counted ({d.bought()}, {booked()}, {parked()})")
reset()
d = Desk(after=unpriced_for(ALWAYS))
chase(d)
held(d, "K3 cancelled part-filled, never priced")
reset()
d = Desk(fill=("all",), after=unpriced_for(ALWAYS))
chase(d)
held(d, "K3 filled, never priced")
reset()
d = Desk(fill=("all",), after=unpriced_for(ALWAYS))
chase(d, usd=-100.0, reduce_only=True, rate=90.0)
held(d, "K3 a close counted at the book's rate", usd=-100.0)

# K14
for field, bad in (("executed_qty", float("nan")), ("avg_price", float("inf"))):
    reset()
    d = Desk(after=lambda i, row: {**row, field: bad})
    chase(d)
    held(d, f"K14 {field} = {bad}")

# K4
reset()
d = Desk(after=lambda i, row: {**row, "status": "open"})
chase(d)
held(d, "K4 still open after the cancel")

# K5
reset()
d = Desk()
real_request = bb._request
bb._request = lambda *a, **k: {"list": []}
d.status = lambda oid, real=d.status, d=d: (real(oid) if d.orders["1"]["status"] == "open"
                                            else venue_wiring._norm_order(bb.get_order({}, "ETHUSDT", oid)))
spot_empty = None
try:
    chase(d, venue="bybit")
    try:
        spot_empty = bb.get_spot_order({}, "ETHUSDT", "1")
    except bb.BybitError:
        pass
finally:
    bb._request = real_request
held(d, "K5 Bybit does not list the order", venue="bybit")
check(spot_empty is None, f"K5 Bybit spot, not listed: raises ({spot_empty})")

# K6
reset()
d = Desk(cancel=lambda o: {"status": "cancel_accepted"})
chase(d)
held(d, "K6 cancel never confirmed")
check(sum("下單結果不明" in n for n in notes) == 1, f"K6 one notice ({notes})")
asked = []
real_q, real_c = bn.resolve_unknown_order, bn.cancel_order
bn.cancel_order = lambda env, sym, order_id=None, client_order_id=None: asked.append((sym, order_id)) or {}
bn.resolve_unknown_order = lambda env, sym, order_id=None, **k: (0.3, 100.0) if asked else None
try:
    left = portfolio._settle_parked()
    portfolio._settle_parked()
finally:
    bn.resolve_unknown_order, bn.cancel_order = real_q, real_c
check(asked == [("ETHUSDT", "1")] and not left and not parked() and booked() == 0.3,
      f"K6 the next round cancels it by its id and books its fill once ({asked}, {booked()})")


# K7
def raises_once():
    left = [1]

    def go(*a):
        if left:
            left.pop()
            raise RuntimeError("read timed out")
    return go


for what in ("status", "quote"):
    reset()
    d = Desk(poll=raises_once() if what == "status" else None)
    d.quote_fails = 1 if what == "quote" else 0
    chase(d)
    check(booked() == d.bought() and d.bought() > 0.9 and len(d.orders) == 2 and not parked() and not errors(),
          f"K7 one failed {what} read while it rests: the chase goes on (booked {booked()}, bought {d.bought()}, {errors()})")
real_held = execute._account_held
for after, name in ((None, "booked"), (fails_for(ALWAYS), "parked")):
    reset()
    d = Desk(after=after)
    once = raises_once()
    execute._account_held = lambda ex, d=d, once=once: bool(once()) if d.orders else False
    chase(d)
    execute._account_held = real_held
    if after is None:
        check(booked() == d.bought() == 0.3 and not parked(),
              f"K7 crashed with an order resting: the 0.3 it had filled is booked ({booked()}, bought {d.bought()})")
    else:
        held(d, "K7 crashed and its fill never reads")

# K8
reset()
d = Desk(after=fails_for(ALWAYS), poll=lambda: guard.trip_halt("user request", "web"))
chase(d)
check(len(parked()) == 1 and len(d.orders) == 1 and not market and not errors(),
      f"K8 paused, fill not readable: parked, no plain order error ({parked()}, {errors()})")

# K9
reset()
d = Desk()
d.place = lambda *a, **k: False   # below the venue minimum: straight to the market remainder
chase(d, remainder={"order_id": "m1", "executed_qty": 1.0, "avg_price": 0.0, "exchange": "binance"})
held(d, "K9 market remainder with no price", oid="m1", sent=1, posts=0)

# K10
reset()
d = Desk(after=fails_for(ALWAYS))
chase(d, usd=-100.0, symbol="ETHUSDT@spot", reduce_only=True, rate=100.0)
held(d, "K10 a spot sell", usd=-100.0, symbol="ETHUSDT@spot")
real_spot, real_cancel = bn.get_spot_order, bn.cancel_spot_order
state = {"status": "NEW"}
bn.get_spot_order = lambda env, sym, oid: {"status": state["status"], "orig_qty": 1.0, "executed_qty": 0.3,
                                           "avg_price": 100.0}
bn.cancel_spot_order = lambda env, sym, order_id=None, **k: state.update(status="CANCELED", id=order_id) or {}
try:
    portfolio._settle_parked()
finally:
    bn.get_spot_order, bn.cancel_spot_order = real_spot, real_cancel
check(state.get("id") == "1" and booked() == -0.3 and not parked(),
      f"K10 still resting: cancelled as a spot order, then booked ({state}, {booked()}, {parked()})")

# K11
reset()
d = Desk(after=fails_for(ALWAYS))
chase(d, venue="binance__a2")
held(d, "K11 an added account", venue="binance__a2")
asked = []
bn.resolve_unknown_order = lambda env, sym, order_id=None, **k: asked.append((sym, order_id)) or (0.3, 100.0)
try:
    portfolio._settle_parked()
finally:
    bn.resolve_unknown_order = real_q
check(asked == [("ETHUSDT", "1")] and booked() == 0.3
      and [r["legs"][0]["exchange"] for r in rows()] == ["binance__a2"],
      f"K11 asked of Binance's lib and booked under the account's id ({asked}, {rows()})")

# K15
def zero_for(n):
    return lambda i, row: {**row, "executed_qty": 0.0, "avg_price": 0.0} if i <= n else row


def ends_itself(d):
    """The venue cancels the resting order on its own: the poll reads its end, not our cancel."""
    def poll():
        d.orders["1"]["status"] = "canceled"
    return poll


for who in ("our cancel", "the venue's own"):
    for zeros, fill, name in ((1, 0.3, "0 once, then 0.3"), (ALWAYS, 0.0, "0 each time")):
        reset()
        d = Desk(fill=(fill, "all"), after=zero_for(zeros))
        if who != "our cancel":
            d.poll = ends_itself(d)
        chase(d)
        check(d.bought() == booked() and len(d.orders) == 2 and not parked() and not market,
              f"K15 {who}, {name}: bought {d.bought()}, booked {booked()}, {len(d.orders)} posts, {len(parked())} parked")

# K12
gaps, most = SHIPPED
check(gaps and sum(gaps) <= most <= 15, f"K12 re-reads are bounded in count and time ({SHIPPED})")

# K13
def no_read_back(posted):
    def go(*a, **k):
        if "POST" in a:
            return posted
        raise RuntimeError("read timed out")
    return go


saved = {m: {k: getattr(m, k) for k in names} for m, names in (
    (bb, ("_request", "get_contract_rules", "_linear", "_position_rows", "get_spot_rules", "format_spot_qty")),
    (bg, ("_request", "get_contract_rules", "_sized", "_modes", "format_price")))}
bb._request = no_read_back({"orderId": "7"})
bb._linear, bb._position_rows = lambda env, s: s, lambda env, s: []
bb.get_contract_rules = lambda env, s: {"step": "0.01", "tick": "0.1", "min_qty": 0.01, "min_notional": 5}
bb.get_spot_rules = lambda env, s: {"tick": "0.1", "min_amt": 5}
bb.format_spot_qty = lambda env, s, q: "1"
bg._request = no_read_back({"orderId": "7"})
bg.get_contract_rules = lambda env, s: {"min_notional": 5}
bg._sized = lambda *a: Decimal("1")
bg._modes = lambda env, s: ("classic", "one_way_mode", "crossed")
bg.format_price = lambda env, s, p, buy=True: str(p)
for name, go in (("Bybit", lambda: bb.place_limit_order({}, "ETHUSDT", "long", 1, 100.0, "rc1", post_only=True)),
                 ("Bybit spot", lambda: bb.place_spot_limit_order({}, "ETHUSDT", "buy", 1, 100.0, "rc1", post_only=True)),
                 ("Bitget", lambda: bg.place_limit_order({}, "ETHUSDT", "long", 1, 100.0, "rc1", post_only=True))):
    try:
        got = go()
    except Exception as e:
        got = e
    check(isinstance(got, dict) and got.get("order_id") == "7" and got.get("status") == "open",
          f"K13 {name}: accepted, its read-back fails → handed over by its id ({got!r})")
for m, names in saved.items():
    for k, v in names.items():
        setattr(m, k, v)

# ── V1: what each venue's lib makes of its own row ────────────────────────────
# 1 ETH limit at 2000, 0.25 filled, then cancelled / still resting. (open row, cancelled row), as the venue sends it
GONE = {
    "binance": [{"orderId": "7", "status": s, "avgPrice": "2000", "executedQty": "0.25", "origQty": "1"}
                for s in ("PARTIALLY_FILLED", "CANCELED")],
    "okx": [[{"ordId": "7", "state": s, "avgPx": "2000", "accFillSz": "2.5", "sz": "10"}]
            for s in ("partially_filled", "canceled")],
    "bybit": [{"list": [{"orderId": "7", "orderStatus": s, "avgPrice": "2000", "cumExecQty": "0.25", "qty": "1"}]}
              for s in ("PartiallyFilled", "Cancelled")],
    "bingx": [{"order": {"orderId": "7", "status": s, "avgPrice": "2000", "executedQty": "0.25", "origQty": "1"}}
              for s in ("PARTIALLY_FILLED", "CANCELLED")],
    "gateio": [{"id": 7, "status": s, "finish_as": f, "size": 100, "left": 75, "fill_price": "2000"}
               for s, f in (("open", None), ("finished", "cancelled"))],
    "bitget": [{"orderId": "7", "state": s, "priceAvg": "2000", "baseVolume": "0.25", "size": "1"}
               for s in ("partially_filled", "canceled")],
    "bitunix": [{"orderId": "7", "status": s, "avgPrice": "2000", "tradeQty": "0.25", "qty": "1"}
                for s in ("PART_FILLED", "PART_FILLED_CANCELED")],
    "stockcoin": [{"orderId": "7", "status": s, "avgPrice": "2000", "executedQty": "0.25", "origQty": "1"}
                  for s in ("PARTIALLY_FILLED", "CANCELED")],
}
SPOT = {
    "binance": [{"orderId": "7", "status": s, "cummulativeQuoteQty": "500", "executedQty": "0.25", "origQty": "1"}
                for s in ("PARTIALLY_FILLED", "CANCELED")],
    "okx": [[{"ordId": "7", "state": s, "avgPx": "2000", "accFillSz": "0.25", "sz": "1", "fee": "-0.001",
              "feeCcy": "ETH"}] for s in ("partially_filled", "canceled")],
    "bybit": [{"list": [{"orderId": "7", "orderStatus": s, "avgPrice": "2000", "cumExecQty": "0.25", "qty": "1",
                         "cumExecFee": "0.001"}]} for s in ("PartiallyFilled", "PartiallyFilledCanceled")],
    "bingx": [{"orderId": "7", "status": s, "cummulativeQuoteQty": "500", "executedQty": "0.25", "origQty": "1"}
              for s in ("PARTIALLY_FILLED", "CANCELED")],
    "gateio": [{"id": 7, "status": s, "type": "limit", "side": "buy", "avg_deal_price": "2000", "filled_total": "500",
                "amount": "1", "fee": "0.001", "fee_currency": "ETH"} for s in ("open", "cancelled")],
}


@contextlib.contextmanager
def faked(venue, answer):
    lib = importlib.import_module(f"lib.order_{venue}")
    fakes = {"_request": lambda *a, **k: answer, "_send": lambda *a, **k: answer,
             "_instrument": lambda *a, **k: {"ct_val": 0.1}, "_futures_rules": lambda *a, **k: {"multiplier": 0.01},
             "get_spot_fill_fees": lambda *a, **k: {"ETH": 0.001}, "_linear": lambda env, s: s,
             "_swap_symbol": lambda env, s: s, "get_contract_rules": lambda env, s: {"contract_value": 1.0}}
    real = {k: getattr(lib, k) for k in fakes if hasattr(lib, k)}
    mode = lib.acct.account_mode if venue == "bitget" else None
    for k in real:
        setattr(lib, k, fakes[k])
    if mode:
        lib.acct.account_mode = lambda env: "classic"
    try:
        yield lib
    finally:
        for k, v in real.items():
            setattr(lib, k, v)
        if mode:
            lib.acct.account_mode = mode


def lookup(venue, answer, spot=False, sign=1):
    with faked(venue, answer):
        return venue_wiring.query_parked_order(
            {"key": "ETHUSDT@spot" if spot else "ETHUSDT", "venue": venue, "venue_symbol": "ETHUSDT",
             "order_id": "7", "client_order_id": None, "sign": sign, "limit": True, "parked_at": time.time()})


def near(got, qty):
    return got is not None and abs(got[0] - qty) < 1e-9 and abs(got[1] - 2000) < 1e-6


for venue, (open_row, gone_row) in GONE.items():
    got = lookup(venue, open_row), lookup(venue, gone_row)
    check(got[0] is None and near(got[1], 0.25), f"V1 {venue}: resting → unknown, cancelled → 0.25 at 2000 {got}")
for venue, (open_row, gone_row) in SPOT.items():
    got = lookup(venue, open_row, True), lookup(venue, gone_row, True), lookup(venue, gone_row, True, -1)
    net = 0.25 * (1 - venue_wiring._SPOT_FEE_UNKNOWN_CAP) if venue == "bingx" else 0.249
    check(got[0] is None and near(got[1], net) and near(got[2], 0.25),
          f"V1 {venue} spot: resting → unknown, a buy net of its fee, a sell whole {got}")
unpriced = [{**r, "avg_deal_price": "0"} for r in SPOT["gateio"]]
check(lookup("gateio", unpriced[1], True) is None, "V1 gateio spot: filled with no price → unknown, not zero")

FIELD = {"okx": "accFillSz", "bybit": "cumExecQty", "gateio": "left", "bitget": "baseVolume", "bitunix": "tradeQty"}
DONE = {"okx": "filled", "bybit": "Filled", "gateio": "finished", "bitget": "filled"}


def said(venue, answer, field, ended="gone", **put):
    """The venue's ended row with its filled quantity replaced (`put`), or taken out; ended "done" = as filled."""
    out = json.loads(json.dumps(answer))
    row = out[0] if isinstance(out, list) else out["list"][0] if "list" in out else out.get("order", out)
    row.pop(field)
    row.update({field: v for v in put.values()})
    if ended == "done":
        row[{"okx": "state", "bybit": "orderStatus", "bitget": "state"}.get(venue, "status")] = DONE.get(venue, "FILLED")
        if "finish_as" in row:
            row["finish_as"] = "filled"
    return out


for venue, (_, gone_row) in GONE.items():
    f, zero = FIELD.get(venue, "executedQty"), 100 if venue == "gateio" else "0"
    bad = [lookup(venue, a) for a in (said(venue, gone_row, f), said(venue, gone_row, f, "done"), said(venue, gone_row, f, qty=""),
                                      said(venue, gone_row, f, "done", qty=zero))]
    none = lookup(venue, said(venue, gone_row, f, qty=zero))
    check(bad == [None] * 4 and none is not None and none[0] == 0,
          f"V2 {venue}: ended without its filled quantity, or filled with 0 → unknown; cancelled with 0 → nothing filled ({bad}, {none})")
for venue, (_, gone_row) in SPOT.items():
    f = "filled_total" if venue == "gateio" else FIELD.get(venue, "executedQty")
    bad, none = lookup(venue, said(venue, gone_row, f), True), lookup(venue, said(venue, gone_row, f, qty="0"), True)
    check(bad is None and none is not None and none[0] == 0, f"V2 {venue} spot: the same ({bad}, {none})")

for venue, (_, gone_row) in GONE.items():
    f = FIELD.get(venue, "executedQty")
    for ended, name in (("done", "filled"), ("gone", "cancelled part-filled")):
        reset(usd=500, style="market")
        cfg = json.load(open("manager/portfolio_config.json"))
        json.dump({**cfg, "exchanges": {"s1": venue}}, open("manager/portfolio_config.json", "w"))
        sends, skew = [], [0.0]

        def go(*a, **k):
            sends.append(a)
            env, sym = {}, "ETHUSDT"
            if venue in ("okx", "gateio"):
                return lib._confirm(env, sym, "7", lib.get_order, venue=venue)
            if venue in ("binance", "bingx"):
                return lib.confirm_order(env, sym, "7")
            return lib._confirm(env, sym, "7", *(["rc1"] if venue == "bitget" else []))

        def round_():
            portfolio.reconcile(get_positions_fn=lambda: {}, place_order_fn=go, threshold=10, send_telegram_fn=notes.append)

        with faked(venue, said(venue, gone_row, f, ended)) as lib:
            clock, lib.time = lib.time, type("T", (), {"time": staticmethod(lambda: time.time() + skew[0]), "strftime": time.strftime,
                                                       "gmtime": time.gmtime, "sleep": staticmethod(lambda s: skew.__setitem__(0, skew[0] + s))})
            try:
                for _ in range(3):
                    round_()
            finally:
                lib.time = clock
        p = parked()
        check(len(sends) == 1 and len(p) == 1 and p[0]["order_id"] == "7" and not p[0]["manual"] and not booked(),
              f"V3 {venue} {name}, its quantity not given: sent once in 3 rounds, parked ({len(sends)} sent, {p}, booked {booked()})")
        with faked(venue, gone_row) as lib:
            round_()
        check(booked() == 0.25, f"V3 {venue} {name}: booked when the venue gives it ({booked()})")

# ── Hyperliquid through reconcile ─────────────────────────────────────────────
venue_wiring.read_env = lambda path=".env": dict(hf.ENV)
venue_wiring.detect_venue = lambda env: "hyperliquid"
shipped_switch = getattr(hl, "CHASE_OFF", None)


def desk():
    v = hf.Venue()
    hf.install(v, hl, hl_acct, hl_sign)
    return v


def rounds(n=1):
    for _ in range(n):
        portfolio.reconcile(get_positions_fn=venue_wiring.auto_get_positions,
                            place_order_fn=execute.dispatch_order, threshold=10,
                            send_telegram_fn=notes.append)
        for r in list(execute._inflight.values()):
            r["thread"].join(60)


def account(v):
    return round(float(v.pos.get("ETH") or 0), 6)


def book():
    return round(float((portfolio.ledger_positions().get("ETHUSDT") or {}).get("qty") or 0), 6)


def same(v, name, sends):
    want = round(50 / 2499, 4)
    check(account(v) == book() and abs(book() - want) < 2e-4 and len(v.sent()) <= sends and not parked(),
          f"{name}: account {account(v)}, book {book()}, wanted {want}, {len(v.sent())} orders, {len(parked())} parked")


def half_then_move(v, late):
    """The first post fills half, then the price moves; its fill rows show up `late` reads later."""
    posts = []

    def go(oid, coin):
        posts.append(oid)
        if len(posts) > 1:
            return v.fill(oid)
        v.fill(oid, float(v.orders[oid]["order"]["sz"]) / 2)
        v.bid["ETH"] += 1
        v.ask["ETH"] += 1
        v.fill_lag = late
    return go


hl.CHASE_OFF = None
for n in (1, 4, 12):
    v = desk()
    reset(usd=50)
    v.on_order = lambda oid, coin, v=v: v.fill(oid)
    v.http["userFillsByTime"] = [hf.http(429)] * n
    rounds(7)
    same(v, f"R1 {n} fill reads answered 429", 1)
for n in (1, 4, 6, 12):
    v = desk()
    reset(usd=50)
    v.on_order = half_then_move(v, n)
    rounds(4)
    same(v, f"R2 fill rows {n} reads late after a part fill", 2)

v = desk()
reset(usd=50, style="market")
rounds()
bot = account(v)
v.pos["ETH"] = float(v.pos["ETH"]) + 0.5   # the user's own
target(0)
v.on_order = half_then_move(v, 6)
rounds(4)
check(bot > 0 and account(v) == 0.5 and book() == 0 and not parked(),
      f"R3 the bot's {bot} is closed, the user's 0.5 stays ({account(v)}, book {book()})")

for lost in ([], ["never"]):
    v = desk()
    v.pos["ETH"] = 0.5   # the user's own
    reset(usd=50, style="market")
    v.depth["ETH"], v.script, v.noops = 0.008, ["lose"], ["drop"] if lost else []
    rounds()
    v.depth.clear()
    rounds(3)
    got = account(v), book()
    target(0, "market")
    rounds(3)
    check(abs(got[0] - 0.5 - got[1]) < 1e-9 and got[1] > 0.008 and account(v) == 0.5 and book() == 0 and not parked(),
          f"R4 a part fill, the answer{' and the noop' if lost else ''} lost: account {got[0]}, book {got[1]}; out again {account(v)}")

for side, lost, late in ((s, l, n) for s in ("entry", "close") for l in ({"cloid"}, {"cloid", "oid"}) for n in (6, 10 ** 9)):
    v = desk()
    v.pos["ETH"] = 0.5   # the user's own
    reset(usd=50, style="market")
    if side == "close":
        rounds()
        target(0, "market")
    before, was = len(v.sent()), book()
    v.split, v.lost, v.fill_lag, v.script, v.noops = 2, lost, late, ["lose"], ["drop"]
    rounds(2)
    held = book() == was and len(v.sent()) == before + 1 and len(parked()) == 1
    hl._anchor = None   # a restart: only the files are left
    rounds()
    held = held and book() == was and len(v.sent()) == before + 1
    if late > 6:
        v.skew_ms += 400_000
    rounds(8)
    v.lost, v.fill_lag, v.split = set(), 0, 1
    got = account(v), book(), len(parked())
    name = f"R5 {side}, a fill row {'comes late' if late == 6 else 'never comes'}, the oid {'unknown too' if 'oid' in lost else 'known'}"
    check(held, f"{name}: nothing booked or sent while it is short")
    if late == 6 or lost == {"cloid"}:
        check(abs(got[0] - 0.5 - got[1]) < 1e-9 and not got[2] and (side == "entry") == (got[1] > 0), f"{name}: account {got[0]}, book {got[1]}")
    else:
        check(book() == was and len(v.sent()) == before + 1 and got[2] == 1, f"{name}: still parked, no second order")
        unconfirmed.resolve("ETHUSDT", 0.02, 2500.0)   # the agent, with what the user read on Hyperliquid
        rounds(2)
        check(abs(account(v) - 0.5 - book()) < 1e-9 and not parked(), f"{name}: resolved by the user: account {account(v)}, book {book()}")
    if side == "entry":
        target(0, "market")
        rounds(3)
    check(book() == 0 and not parked() and account(v) == 0.5, f"{name}: out in the end, the user's 0.5 left ({account(v)})")

for gone in ("totalSz", "avgPx"):
    v = desk()
    reset(usd=50, style="market")
    real_submit = hl._submit

    def short(*a, real=real_submit, gone=gone, **k):
        s, cid = real(*a, **k)
        return ({"filled": {x: y for x, y in s["filled"].items() if x != gone}} if "filled" in s else s), cid

    hl._submit = short
    rounds(3)
    hl._submit = real_submit
    rounds(2)
    same(v, f"R6 filled, {gone} not in the answer", 1)

# ── the switch ────────────────────────────────────────────────────────────────
hl.CHASE_OFF = shipped_switch
v = desk()
reset(usd=50)
rounds()
sent = [json.dumps(a) for a in v.sent()]
check(bool(shipped_switch) and len(sent) == 1 and "Ioc" in sent[0] and "Alo" not in sent[0],
      f"S1 限價追價 on Hyperliquid goes out as one market order ({sent})")
check([e for e, _ in emitted] == ["execution_fallback_market"] and not any("market order instead" in n for n in notes),
      f"S1 and the event tells the user, no machine Telegram beside it ({emitted}, {notes})")

print("ALL OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
