"""The Blave fee on Hyperliquid (spec hyperliquid-trading §6.3): which orders carry it, what the trade history records,
and that it never stands in the way of an order. Whole rounds of lib.portfolio.reconcile + lib.execute +
lib.order_hyperliquid, the real manager/flatten.py and manager/close_symbol.py, on a fake exchange (hyperliquid_fake).
No network, no key.

  K1  the constants: Blave's address on both networks, 0.02%
  C1  approved: entry, less, reversal, flat, TWAP, 暫停並關閉部位 (paused), the user's netted position given back, close_symbol —
      every order carries it once, and orders.jsonl has the fee of what filled, once
  C2  fill rows that stay incomplete, or that cannot be read: the fill is booked, its fee is left out, not written as 0
  R1  Hyperliquid refuses over the builder (either layer): the same order goes out once more without it and trades once.
      An entry when the words name the builder; every way of closing whatever the words are, a reason of its own excepted.
      Three in a row that were taken without it: not carried for an hour
  R2  not known whether it traded — the answer lost, or not one status for one order: parked, never sent again.
      Proven not taken: a close is sent again without it
  W1  the fee holds no close up: the approval has 3 s and one try a minute, the fill rows of a paused close one read
  F1  an order that traded is never an error, whatever its fill rows look like
  M1  the same on mainnet's setting (nothing is signed or sent)
  N1  not approved, less than 0.02%, revoked, approval not readable: carried by no order, every order goes out
  N2  a lib from before the fee, the user has approved: orders as ever, no fee, nothing asked

Run: cd blave-agent && .venv/bin/python tests/check_hl_fee.py
"""
import atexit
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="hl-fee-", dir=os.environ.get("SCRATCHPAD") or None)
atexit.register(shutil.rmtree, WS, True)
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
    os.environ[k] = WS
os.environ["BLAVE_HL_TESTNET"] = "1"
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT", "BLAVE_TURN_INTERRUPT_FILE", "BLAVE_TURN_ID", "BLAVE_TURN_PID"):
    os.environ.pop(k, None)
for d in ("manager", "state"):
    os.makedirs(os.path.join(WS, d), exist_ok=True)
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests"), os.path.join(ROOT, "runtime")]


def _no_real_env(event, args):
    if event == "open" and os.path.abspath(str(args[0])) == os.path.join(ROOT, ".env"):
        raise PermissionError("the repo .env must never be read by a test")


sys.addaudithook(_no_real_env)
os.chdir(WS)

import hyperliquid_fake as hf  # noqa: E402
import lib.account_hyperliquid as acct  # noqa: E402
import lib.events as events  # noqa: E402
import lib.order_hyperliquid as hl  # noqa: E402
from lib import execute, guard, hl_sign, portfolio, stock_perps, unconfirmed, venue_wiring  # noqa: E402

with open(".env", "w") as fh:
    fh.write("".join(f"{k}={v}\n" for k, v in hf.ENV.items()))
from manager import close_symbol, flatten, reconciler  # noqa: E402  (they chdir to ROOT)

os.chdir(WS)
sys.modules["flatten"] = flatten   # close_symbol imports it by its own name; loaded a second time it goes to ROOT
stock_perps.binance_class = lambda sym: "COIN"
venue_wiring.instrument_gate = lambda *a, **k: None
venue_wiring.read_env = reconciler._read_env = flatten._read_env = lambda path=".env": dict(hf.ENV)
venue_wiring.detect_venue = lambda env: "hyperliquid"
execute._FILL_READ_GAPS_S = (0.01, 0.01, 0.01)
_sleep = time.sleep
execute.time = types.SimpleNamespace(time=time.time, monotonic=time.monotonic, sleep=lambda s: _sleep(min(s, 0.02)))
AHEAD = [0.0]
hl.time = types.SimpleNamespace(time=time.time, monotonic=lambda: time.monotonic() + AHEAD[0], sleep=lambda s: _sleep(min(s, 0.01)),
                                gmtime=time.gmtime, strftime=time.strftime)
_wait = threading.Event.wait   # a TWAP waits a minute between slices on its stop event
threading.Event.wait = lambda self, timeout=None: _wait(self, min(timeout, 0.02) if timeout else timeout)
notes = []
execute._notify_fn = notes.append
reconciler.send_telegram = notes.append
events.emit = lambda ev, **kw: True
flatten._kick_reconciler = lambda: None
ADDRESS = "0xaF8995D86496D36835a68DF37a150F9628221188"
CARRIED = {"b": ADDRESS.lower(), "f": 20}
REFUSALS = (("the measured words", (False, "Builder fee has not been approved.")),
            ("the outer layer", (True, "Builder fee has not been approved.")),
            ("other words", (False, "Builder has insufficient balance to be approved.")),
            ("other words, the outer layer", (True, "Must approve builder first.")))
WORDLESS = (("a fee over what was approved", (False, "Fee rate exceeds the approved maximum.")),
            ("a balance", (True, "Insufficient perps balance.")))
fails = 0


def check(ok, name, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {detail}"), flush=True)
    fails += 0 if ok else 1


def target(style="market", **usd):
    amounts = {}
    for coin, want in usd.items():
        os.makedirs(f"strategies/{coin.lower()}", exist_ok=True)
        with open(f"strategies/{coin.lower()}/state.json", "w") as f:
            json.dump({"symbol": f"{coin}USDT", "position": (want > 0) - (want < 0), "market": "swap", "updated_at": int(time.time())}, f)
        amounts[coin.lower()] = abs(want) or 100
    execution = {"type": style, "duration_min": 5} if style == "twap" else {"type": style}
    with open("manager/portfolio_config.json", "w") as f:
        json.dump({"self_ledger": True, "amounts": amounts, "exchanges": {k: "hyperliquid" for k in amounts}, "execution_default": execution}, f)


def rounds(n=1):
    for _ in range(n):
        portfolio.reconcile(get_positions_fn=reconciler._get_positions_guarded, place_order_fn=execute.dispatch_order,
                            threshold=10, send_telegram_fn=notes.append)
        for r in list(execute._inflight.values()):
            r["thread"].join(60)


def netted_rounds():
    """The netting is believed on a second read, a while after the first."""
    rounds()
    portfolio._save_account_short({k: {**r, "first": r["first"] - portfolio._ACCOUNT_SHORT_MIN_S - 1}
                                   for k, r in portfolio._load_account_short().items()})
    rounds()


def desk(approved=20, own=0.0, **usd):
    """A fresh account holding what the strategies want, `own` = the user's own ETH beside it."""
    guard.clear_halt("test")
    AHEAD[0] = 0.0
    for path in ("manager/order_errors.json", "manager/orders.jsonl", unconfirmed.PATH, portfolio.REJECT_BACKOFF_PATH,
                 "state/last_flatten.json", hl.SENT_PATH, guard.AUDIT_PATH, portfolio._BOOK_CHECK_PATH):
        if os.path.exists(path):
            os.remove(path)
    portfolio._book_check = None
    with open("manager/ledger_seed.json", "w") as f:
        json.dump({"seeded_at": "2026-01-01T00:00:00", "own_only_basis": 1, "symbols": {}}, f)
    v = hf.Venue()
    hf.install(v, hl, acct, hl_sign)
    hl._builder_cache.clear()
    hl._builder_refusals.clear()
    v.pos["ETH"], v.approved = own, approved
    if usd:
        target(**usd)
        rounds()
    v.had = dict(v.pos)
    v.lines = len(history())
    v.fills_had = len(v.fill_rows)
    v.info_calls.clear()
    v.exchange.clear()
    notes.clear()
    return v


def history():
    try:
        with open("manager/orders.jsonl") as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def legs(v):
    return [leg for row in history()[v.lines:] for leg in row.get("legs") or []]


def held(v, coin="ETH"):
    return round(float(v.pos.get(coin) or 0), 6)


def book(coin="ETH"):
    row = portfolio.ledger_positions().get(f"{coin}USDT") or {}
    return round(abs(float(row.get("qty") or 0)) * (-1 if row.get("side") == "short" else 1), 6)


def carried(v):
    return [b["action"].get("builder") for b in v.sent()]


def asked(v, kind="maxBuilderFee"):
    return sum(q["type"] == kind for q in v.info_calls)


def charged(v):
    """What Hyperliquid took for Blave since desk(): the builderFee of its fill rows."""
    return round(sum(float(r.get("builderFee") or 0) for r in v.fill_rows[v.fills_had:]), 6)


def recorded(v):
    got = [leg.get("builder_fee") for leg in legs(v)]
    return None if None in got else round(sum(got), 6)


def close_all():
    try:
        return flatten.flatten()
    finally:
        if flatten._LOCK:
            flatten._LOCK.close()
            flatten._LOCK = None


def shut(side="long"):
    with contextlib.redirect_stdout(io.StringIO()):
        close_symbol.run_close(types.SimpleNamespace(sym="ETHUSDT", side=side, env=dict(hf.ENV), order=hl, acct=acct,
                                                     venue="hyperliquid", key="HYPERLIQUID_API_KEY", generic=True), share="all")


def parked():
    return list(unconfirmed.read_held().values()) if os.path.exists(unconfirmed.PATH) else []


def to_flat():
    target(ETH=0)
    rounds()


def to_flat_twap():
    target("twap", ETH=0)
    rounds(3)


# K1
check(hl.BUILDER_ADDRESS == {True: ADDRESS, False: ADDRESS} and hl.BUILDER_FEE_TENTHS_BP == 20, "K1 the address, both networks, and 0.02%",
      (hl.BUILDER_ADDRESS, hl.BUILDER_FEE_TENTHS_BP))

# C1
for name, start, act, n, end in (
        ("an entry", dict(ETH=0), lambda: (target(ETH=100), rounds()), 1, None),
        ("less", dict(ETH=100), lambda: (target(ETH=40), rounds()), 1, None),
        ("long to short", dict(ETH=100), lambda: (target(ETH=-100), rounds()), 2, None),
        ("flat", dict(ETH=100), to_flat, 1, 0),
        ("in by TWAP", dict(ETH=0), lambda: (target("twap", ETH=100), rounds()), None, None),
        ("out by TWAP", dict(ETH=100), to_flat_twap, None, 0),
        ("暫停並關閉部位", dict(ETH=100, BTC=-300), close_all, 2, 0),
        ("close_symbol", dict(ETH=100), shut, 1, 0),
        ("the user's netted position given back, a round", dict(own=-0.5, ETH=100), lambda: (target(ETH=0), netted_rounds()), 1, -0.5),
        ("the user's netted position given back, 暫停並關閉部位", dict(own=-0.5, ETH=100), close_all, 1, -0.5)):
    v = desk(**start)
    v.split = 2   # one trade written as two fill rows
    act()
    got = carried(v)
    check(got and all(b == CARRIED for b in got) and (n is None or len(got) == n) and (end is None or held(v) == end)
          and (end is not None or held(v) == book() != 0) and book("BTC") == held(v, "BTC") == 0
          and charged(v) > 0 and recorded(v) == charged(v) and not parked(),
          f"C1 {name}: every order carries it once, the history has the fee charged, once",
          (got, held(v), book(), charged(v), [(x.get("execution"), x["legs"]) for x in history()[v.lines:]], parked()))
    if name.startswith("暫停"):
        check(asked(v) == 0, f"C1 {name}: read less than a minute ago, not asked again for each position", (asked(v), len(got)))
least, execute._venue_min_slice_usd = execute._venue_min_slice_usd, lambda *a, **k: 1.0
v = desk(ETH=0)
target("twap", ETH=40)
rounds()
execute._venue_min_slice_usd = least
check(carried(v) == [CARRIED] and held(v) == book() > 0 and charged(v) > 0 and recorded(v) == charged(v),
      "C1 TWAP slices below the exchange's minimum: the one market order for the rest carries it, recorded", (carried(v), held(v), book(), charged(v), legs(v)))
v = desk(ETH=0)
r = hl.place_market_order(dict(hf.ENV), "ETHUSDT", "long", 0.04)
usd = r["executed_qty"] * r["avg_price"]
check(abs(r["builder_fee"] - usd * 0.0002) < 1e-6 and abs(r["commission"] - usd * 0.00065) < 1e-6,
      "C1 the order's commission is Hyperliquid's own total: the exchange's 0.045% and Blave's 0.02%, not added twice", r)

# C2
for name, broken in (("a row short", lambda v: setattr(v, "fill_lag", 99)), ("not readable", lambda v: v.http.update(userFillsByTime=[TimeoutError("t")] * 9))):
    v = desk(ETH=0)
    v.split = 3
    broken(v)
    target(ETH=100)
    rounds()
    check(held(v) == book() > 0 and len(legs(v)) == 1 and "builder_fee" not in legs(v)[0] and legs(v)[0]["fill_price"],
          f"C2 fill rows {name}: booked, the fee left out", (held(v), book(), legs(v)))

# R1
for how, says in REFUSALS + WORDLESS:
    for name, start, act, end in (*(() if (how, says) in WORDLESS else (("an entry", dict(ETH=0), lambda: (target(ETH=100), rounds()), None),)),
                                  ("a close", dict(ETH=100), to_flat, 0), ("a TWAP close", dict(ETH=100), to_flat_twap, 0),
                                  ("暫停並關閉部位", dict(ETH=100), close_all, 0), ("close_symbol", dict(ETH=100), shut, 0),
                                  ("a netted give-back, a round", dict(own=-0.5, ETH=100), lambda: (target(ETH=0), netted_rounds()), -0.5),
                                  ("a netted give-back, 暫停並關閉部位", dict(own=-0.5, ETH=100), close_all, -0.5)):
        v = desk(**start)
        v.builder_says = says
        act()
        got, fills = carried(v), v.fill_rows[v.fills_had:]
        traded = round(sum(float(f["sz"]) for f in fills), 6)
        orders = len({f["oid"] for f in fills})
        want = abs(round(held(v) - v.had.get("ETH", 0.0), 6))
        check(got[:2] == [CARRIED, None] and orders == got.count(None) and traded == want > 0 and (end is None and held(v) == book() or held(v) == end)
              and charged(v) == 0 == recorded(v) and not parked(),
              f"R1 {name}, {how}: once more without it, traded once", (got, held(v), v.had, traded, legs(v), parked(), notes))
v = desk(ETH=0)
v.builder_says = WORDLESS[0][1]
target(ETH=100)
rounds()
check(carried(v) == [CARRIED] and held(v) == 0, "R1 an entry refused in words that name no builder: a refusal like any other", (carried(v), held(v)))
for text in ("Order must have minimum value of $10. asset=1", "Order could not immediately match against any resting orders. asset=1",
             "Reduce only order would increase position. asset=1"):
    v = desk(ETH=100)
    v.builder_says = (False, text)
    to_flat()
    check(carried(v) == [CARRIED], f"R1 a close refused for a reason of its own ({text[:28]}…): not sent again without it", carried(v))
v = desk(ETH=100)
for i in range(4):
    v.refuses = WORDLESS[i % 2][1]
    with contextlib.suppress(hl.HyperliquidOrderError):
        hl.place_market_order(dict(hf.ENV), "ETHUSDT", "long", 0.04, reduce_only=True)
check(carried(v) == [CARRIED, None] * 4 and not hl._builder_refusals, "R1 refused with it and without it: not counted against the fee", carried(v))
v = desk(ETH=100)
v.builder_says, v.http["l2Book"] = WORDLESS[0][1], [None, TimeoutError("t")]
close_all()
check(carried(v) == [CARRIED, None] and held(v) == 0 == book(), "R1 the price cannot be read again: a close goes out at the one it had", (carried(v), held(v), notes))
v = desk(ETH=0)
v.builder_says = REFUSALS[2][1]
for i in range(4):
    hl.place_market_order(dict(hf.ENV), "ETHUSDT", "long", 0.01)
first = carried(v)
v.builder_says = None
AHEAD[0] = hl.BUILDER_PAUSE_S + 1
hl.place_market_order(dict(hf.ENV), "ETHUSDT", "long", 0.01)
check(first == [CARRIED, None] * 3 + [None] and carried(v)[-1] == CARRIED, "R1 three refusals in a row: not carried for an hour, then again", carried(v))

# R2
for name, act, cost in (("a close", to_flat, None), ("暫停並關閉部位", close_all, None), ("close_symbol", shut, None)):
    v = desk(ETH=100)
    v.builder_says, v.script = REFUSALS[0][1], ["lose"]
    act()
    check(len(v.sent()) == 1 and held(v) == v.had["ETH"] and len(parked()) == 1, f"R2 {name}, refused but the answer lost: parked, not sent again",
          (carried(v), held(v), parked(), notes))
    v = desk(ETH=100)
    v.script = ["lose"]
    act()
    check(len(v.sent()) == 1 and held(v) == 0 == book() and not parked(), f"R2 {name}, traded but the answer lost: found, booked, not sent again",
          (carried(v), held(v), book(), parked(), notes))
    v = desk(ETH=100)
    real = v.post
    hl._post = lambda path, body, timeout=None: (lambda r: r if body.get("action", {}).get("type") != "order" else
                                                 {"status": "ok", "response": {"type": "order", "data": {"statuses": [
                                                     {"error": "Builder fee has not been approved."}] + r["response"]["data"]["statuses"]}}})(
        real(path, body, timeout))
    act()
    check(len(v.sent()) == 1 and len(parked()) == 1, f"R2 {name}, two statuses for one order: parked, not sent again", (carried(v), parked(), notes))

for name, act, again in (("a close", to_flat, None), ("暫停並關閉部位", close_all, None), ("an entry", lambda: (target(ETH=200), rounds()), CARRIED)):
    v = desk(ETH=100)
    v.script = ["drop"]
    act()
    check([b["action"].get("builder") for k, b in v.exchange if k.startswith("order")] == [CARRIED, again] and held(v) == book() and not parked(),
          f"R2 {name}, no answer and proven not taken: sent again {'without' if again is None else 'with'} it", (v.exchange, held(v), book(), parked()))

# W1
v = desk(ETH=100, BTC=-300, SOL=100)
hl._builder_cache.clear()
v.http["maxBuilderFee"] = [TimeoutError("t")] * 9
v.waits.clear()
close_all()
slow = [t for k, t in v.waits if k in ("maxBuilderFee", "userFillsByTime")]
check(asked(v) == 1 and carried(v) == [None] * 3 and not any(v.pos.values()) and slow and max(t or 99 for t in slow) <= 3,
      "W1 暫停並關閉部位 of three, the approval does not answer: asked once, 3 s, all closed without the fee", (asked(v), carried(v), v.pos, v.waits))
AHEAD[0] = 61
guard.clear_halt("test")
target(ETH=100)
rounds()
check(asked(v) == 2, "W1 …asked again a minute later", asked(v))
v = desk(ETH=100, BTC=-300)
v.fill_lag = 99
close_all()
check(asked(v, "userFillsByTime") == 2 == len(carried(v)) and held(v) == 0 == book() and "builder_fee" not in legs(v)[0],
      "W1 …and the fill rows of each are read once, complete or not", (asked(v, "userFillsByTime"), legs(v)))

v = desk(ETH=100)
v.waits.clear()
to_flat()
slow = [t for k, t in v.waits if k == "userFillsByTime"]
check(slow and max(t or 99 for t in slow) <= 3, "W1 not paused: the fill rows have 3 s too", v.waits)

# F1
for name, bad in (("a fee that is no number", {"fee": "x"}), ("a size that is no number", {"sz": "?"}), ("a fee that is no value", {"builderFee": {"a": 1}}),
                  ("a fee of NaN", {"fee": "NaN"}), ("a Blave fee of NaN", {"builderFee": "nan"}), ("a fee without end", {"fee": "Infinity"})):
    v = desk(ETH=100)
    real = v.info
    v.info = lambda q: [{**r, **bad} for r in real(q)] if q["type"] == "userFillsByTime" else real(q)
    to_flat()
    check(len(v.sent()) == 1 and held(v) == 0 == book() and not parked() and not v.pos.get("ETH"), f"F1 {name}: closed once, booked", (carried(v), held(v), book(), notes))
    r = hl.place_market_order(dict(hf.ENV), "ETHUSDT", "long", 0.04)
    check(r["executed_qty"] == 0.04 and r["commission"] is None is r["builder_fee"], f"F1 {name}: the order's own answer stands, the fee not known", r)

# M1
hl_sign.IS_MAINNET = True
try:
    v = desk(ETH=0)
    v.mainnet = True
    target(ETH=100)
    rounds()
    opened = held(v)
    to_flat()
    check(opened > 0 == held(v) == book() and carried(v) == [CARRIED] * 2 and recorded(v) == charged(v) > 0, "M1 mainnet: in and out, the same address and rate",
          (opened, held(v), carried(v), charged(v), recorded(v)))
finally:
    hl_sign.IS_MAINNET = False

# N1
for name, how in (("not approved", 0), ("0.01%", 10), ("0.019%", 19), ("not readable", "http"), ("null", None), ("revoked after being read", "late")):
    for what, act in (("a round", to_flat), ("暫停並關閉部位", close_all), ("close_symbol", shut)):
        v = desk(ETH=100)
        if how == "http":
            v.http["maxBuilderFee"] = [TimeoutError("t")] * 9
            hl._builder_cache.clear()
        elif how == "late":
            v.approved = 0       # an order still goes by what was read before
        else:
            v.approved = how
            hl._builder_cache.clear()
        act()
        stale = how == "late"
        check(carried(v) == ([CARRIED, None] if stale else [None]) and held(v) == 0 == book() and charged(v) == 0 == recorded(v) and not parked(),
              f"N1 {name}, {what}: closed, without it", (carried(v), held(v), book(), legs(v), notes))

v = desk(ETH=100)
v.approved, AHEAD[0] = 0, 61
close_all()
check(carried(v) == [None] and held(v) == 0, "N1 revoked, 暫停並關閉部位 a minute after it was read: read again", carried(v))

# N2
hl.BUILDER_ADDRESS = {True: None, False: None}
v = desk(ETH=100)
target(ETH=-100)
rounds()
short = held(v)
close_all()
check(short < 0 and held(v) == 0 == book() and carried(v) == [None] * 3 and asked(v) == 0 and charged(v) == 0 == recorded(v) and not parked(),
      "N2 a lib from before the fee, the user has approved: in, out, reversed, 暫停並關閉部位, no fee, nothing asked", (short, carried(v), asked(v), legs(v), notes))

check(os.path.realpath(os.getcwd()) == os.path.realpath(WS), "the whole run stayed in its own folder", os.getcwd())
print(f"{fails} FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
