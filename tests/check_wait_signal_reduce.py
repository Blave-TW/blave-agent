"""「等新訊號」(resume_wait, state/signal_gate.json) lets a REDUCE through (Wei 2026-12-04): a gated
strategy whose signal kept its direction but shrank reduces what is held toward the target — same
side, smaller, never past 0 — while an add still waits for a new signal and the gate stays. A shrink
is judged against the start (signal at least 10% under its record, or a lowered amount), not the last
round. A direction change (0 included) lifts the gate as before. Only a key held by signal gates alone: NaN,
an unrouted member, a Type C gate on the key still hold it as is; a gated member that grew holds the
shrink path. An UNGATED neighbour's own reduce on a waiting key goes out too (book mode only), the gated
part frozen at its record, never past 0. The real aggregate_portfolio → reconcile with a fake venue, self_ledger book and account read
both; network refused.

Run: cd blave-agent && .venv/bin/python tests/check_wait_signal_reduce.py
     BLAVE_SRC=<another checkout> … runs the same cases against that checkout's lib (red on old code)
"""
import json
import os
import shutil
import socket
import sys
import tempfile

ROOT = os.environ.get("BLAVE_SRC") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="wait-reduce-"))


def _no_net(*a, **k):
    raise OSError("network refused in tests")


socket.socket.connect = _no_net
socket.create_connection = _no_net
socket.getaddrinfo = _no_net

from lib import portfolio  # noqa: E402

fails = 0
B = "BTCUSDT"
LOTS = {"type": "futures_contracts", "contract_value": 1, "currency": "USD", "lot_size": 1}


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def setup(members, gate, self_ledger):
    """members: {name: (position | state dict | None = no state yet, opts)}; opts: amount, spec, exchange, symbol."""
    for d in ("manager", "strategies", "state"):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs("manager")
    os.makedirs("state/bar_wait")
    cfg = {"self_ledger": self_ledger, "amounts": {}, "exchanges": {}, "asset_specs": {}}
    for name, (pos, opts) in members.items():
        os.makedirs(f"strategies/{name}")
        open(f"strategies/{name}/strategy.py", "w").write('INTERVAL = "1h"\n'
                                                          + (f'SYMBOL = "{opts.get("symbol", B)}"\n' if pos is None else ""))
        if pos is not None:
            sig(name, pos, opts.get("symbol", B))
        cfg["amounts"][name] = opts.get("amount", 1000)
        cfg["exchanges"][name] = opts.get("exchange", "paper")
        if opts.get("spec"):
            cfg["asset_specs"][name] = opts["spec"]
    json.dump(cfg, open("manager/portfolio_config.json", "w"))
    json.dump(gate, open("state/signal_gate.json", "w"))


def sig(name, pos, symbol=B):
    state = pos if isinstance(pos, dict) else {"symbol": symbol, "position": pos}
    open(f"strategies/{name}/state.json", "w").write(json.dumps(state))


def _rows(d):
    return {k: {"side": "long" if v > 0 else "short", "size": abs(v)} for k, v in d.items() if v}


class Venue:
    """`book`: the bot's own book when it differs from the account (the user's manual part on top)."""
    def __init__(self, held, fill=1.0, book=None):
        self.held, self.calls, self.fill, self.book = dict(held), [], fill, None if book is None else dict(book)

    def positions(self):
        return _rows(self.held)

    def ledger(self):
        return _rows(self.held if self.book is None else self.book)

    def place(self, symbol, signed_diff, asset_spec, reduce_only=False):
        self.calls.append((symbol, round(signed_diff, 4), reduce_only))
        done = signed_diff * self.fill
        self.held[symbol] = round(self.held.get(symbol, 0) + done, 6)
        if self.book is not None:
            self.book[symbol] = round(self.book.get(symbol, 0) + done, 6)
        return {"executed_qty": abs(done), "avg_price": 1.0}

    def round(self):
        del self.calls[:]
        portfolio.reconcile(self.positions, self.place)
        return list(self.calls)


_real = {n: getattr(portfolio, n) for n in ("book_ready", "claim_unvenued_rows", "resolve_pending",
                                            "_report_ledger_adoption", "settle_expired_months",
                                            "ledger_positions", "book_venue", "drift_band")}


def run(members, gate, held, self_ledger, fill=1.0, book=None):
    setup(members, gate, self_ledger)
    v = Venue(held, fill, book)
    for n, f in _real.items():
        setattr(portfolio, n, f)
    portfolio.drift_band = lambda symbol: portfolio._DRIFT_BAND_FLOOR  # no kline fetch
    if self_ledger:
        portfolio.book_ready = lambda cfg=None: True
        portfolio.claim_unvenued_rows = lambda venue=None: None
        portfolio.resolve_pending = lambda t, a, c: set()
        portfolio._report_ledger_adoption = lambda: None
        portfolio.settle_expired_months = lambda actual, venue=None, now=None: None
        portfolio.book_venue = lambda: "paper"
        portfolio.ledger_positions = lambda venue=None: v.ledger()
    return v


def set_amount(name, amount):
    cfg = json.load(open("manager/portfolio_config.json"))
    cfg["amounts"][name] = amount
    json.dump(cfg, open("manager/portfolio_config.json", "w"))


def gate_file():
    return json.load(open("state/signal_gate.json"))


def snap_row(key=B):
    return (json.load(open("manager/last_reconcile.json")).get("target") or {}).get(key) or {}


def one(name, pos, **opts):
    return {name: (pos, opts)}


for self_ledger in (True, False):
    tag = "[book]" if self_ledger else "[account]"

    # the 12-04 case: BTCUSDT target −528.96, held −662.14, waiting all night
    v = run(one("s", -0.52896), {"s": -0.66214}, {B: -662.14}, self_ledger)
    calls = v.round()
    check(calls == [(B, 133.18, True)], f"{tag} shrink −0.662→−0.529 on −662.14 held: buys back 133.18, reduce-only ({calls})")
    check(gate_file() == {"s": -0.66214}, f"{tag} …the gate stays ({gate_file()})")
    row = snap_row()
    check(row.get("gated") is False and row.get("wait_reduce") is True,
          f"{tag} …snapshot: not gated this round (it trades), wait_reduce flagged ({row.get('gated')}, {row.get('wait_reduce')})")
    calls = v.round()
    row = snap_row()
    check(calls == [] and row.get("gated") is True and row.get("wait_reduce") is True,
          f"{tag} next round at the target: nothing, gated again, still wait_reduce ({calls}, {row.get('gated')})")
    sig("s", -0.6)
    calls = v.round()
    check(calls == [] and v.held[B] == -528.96, f"{tag} −0.529→−0.6 (still under the recorded size) is an add: held ({calls})")
    sig("s", -0.9)
    calls = v.round()
    check(calls == [] and gate_file() == {"s": -0.66214}, f"{tag} past the recorded size: held, gate kept ({calls})")
    sig("s", -0.4)
    calls = v.round()
    check(calls == [(B, 128.96, True)], f"{tag} −0.4 (under the record again): reduces 528.96→400 ({calls})")

    # add: held at the recorded size, the signal grows
    v = run(one("s", -0.8), {"s": -0.66214}, {B: -662.14}, self_ledger)
    calls = v.round()
    row = snap_row()
    check(calls == [] and row.get("gated") is True and row.get("wait_reduce") is True and gate_file() == {"s": -0.66214},
          f"{tag} grow −0.662→−0.8: no order, gated + wait_reduce, gate kept ({calls})")

    # long side
    v = run(one("s", 0.5), {"s": 1.0}, {B: 1000}, self_ledger)
    calls = v.round()
    check(calls == [(B, -500, True)], f"{tag} long 1→0.5 on 1000 held: sells 500 reduce-only ({calls})")

    # flip: the old rule, the gate lifts
    v = run(one("s", 0.5), {"s": -0.66214}, {B: -662.14}, self_ledger)
    calls = v.round()
    check(calls == [(B, 662.14, True), (B, 500, False)] and v.held[B] == 500 and gate_file() == {},
          f"{tag} flip −0.662→+0.5: lifted, trades to +500 ({calls})")

    # to zero: the old rule, the gate lifts and closes
    v = run(one("s", 0), {"s": -0.66214}, {B: -662.14}, self_ledger)
    calls = v.round()
    check(calls == [(B, 662.14, True)] and gate_file() == {}, f"{tag} signal 0: lifted, closes 662.14 ({calls})")

    # nothing held (start-and-wait on a flat account): a shrink buys nothing
    v = run(one("s", -0.5), {"s": -0.66214}, {}, self_ledger)
    calls = v.round()
    row = snap_row()
    check(calls == [] and row.get("gated") is True, f"{tag} nothing held, shrink: no entry ({calls})")

    # the signal has not moved since the start, the book is above it: the user chose not to catch up
    v = run(one("s", -0.52896), {"s": -0.52896}, {B: -662.14}, self_ledger)
    calls = v.round()
    check(calls == [], f"{tag} unchanged signal, book above target: held as chosen ({calls})")

    # partial fill: the rest goes next round, never past the target
    v = run(one("s", -0.5), {"s": -1.0}, {B: -1000}, self_ledger, fill=0.5)
    first = v.round()
    second = v.round()
    v.fill = 1.0
    third = v.round()
    fourth = v.round()
    check(first == [(B, 500, True)] and second == [(B, 250, True)] and third == [(B, 125, True)]
          and fourth == [] and v.held[B] == -500,
          f"{tag} partial fills: 500, 250, then the 125 left, then nothing; held −500 ({first}, {second}, {third}, {fourth})")

    # under the minimum order: nothing, and nothing past it
    v = run(one("s", -0.66), {"s": -0.66214}, {B: -662.14}, self_ledger)
    calls = v.round()
    check(calls == [], f"{tag} shrink of 2.14 (< the 10 threshold): no order ({calls})")

    # several strategies on one key
    v = run({"a": (-0.5, {}), "b": (-1, {"amount": 500})}, {"a": -1.0}, {B: -1500}, self_ledger)
    calls = v.round()
    check(calls == [(B, 500, True)], f"{tag} gated a shrinks −1→−0.5 beside ungated b: reduces 500 ({calls})")
    v = run({"a": (-0.5, {}), "c": (-1.4, {})}, {"a": -1.0, "c": -1.0}, {B: -2000}, self_ledger)
    calls = v.round()
    check(calls == [] and snap_row().get("gated") is True,
          f"{tag} gated a shrinks, gated c grows on the same key: held ({calls})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -2000}, self_ledger)
    calls = v.round()
    check(calls == [(B, 500, True)], f"{tag} gated a shrinks, gated c unchanged: reduces 500 ({calls})")
    v = run({"a": (-1.0, {}), "b": (-0.5, {"amount": 500})}, {"a": -1.0}, {B: -1500}, self_ledger)
    calls = v.round()
    check(calls == [], f"{tag} gated a unchanged, b already at −0.5 when the wait starts: not caught up ({calls})")
    v = run({"a": (-0.5, {}), "b": (1.0, {"amount": 700})}, {"a": -1.0}, {B: -1000}, self_ledger)
    calls = v.round()
    check(calls == [], f"{tag} a shrinks but the net target is on the other side (b long): held, never flips ({calls})")

    # other holds on the key still win
    v = run({"a": (-0.5, {}), "n": (float("nan"), {})}, {"a": -1.0}, {B: -1000}, self_ledger)
    calls = v.round()
    check(calls == [] and not snap_row().get("wait_reduce"),
          f"{tag} a NaN neighbour: held, no wait_reduce ({calls})")
    v = run({"a": (-0.5, {}), "u": (-1, {"exchange": "", "amount": 100})}, {"a": -1.0}, {B: -1000}, self_ledger)
    calls = v.round()
    check(calls == [] and not snap_row().get("wait_reduce"),
          f"{tag} an unrouted neighbour: held, no wait_reduce ({calls})")
    tc = {"type": "portfolio", "weights": {B: 1.0}, "rebalance_at": 5}
    v = run({"a": (-0.5, {}), "c": (tc, {"amount": 100})}, {"a": -1.0, "c": 5}, {B: -900}, self_ledger)
    calls = v.round()
    check(calls == [] and not snap_row().get("wait_reduce"),
          f"{tag} a Type C gated on the key: held, no wait_reduce ({calls})")

    # whole lots
    v = run(one("s", 0.6, amount=5, spec=LOTS), {"s": 1.0}, {B: 5}, self_ledger)
    calls = v.round()
    check(calls == [(B, -2, True)], f"{tag} lots 1→0.6 on 5 lots: sells 2 ({calls})")
    v = run(one("s", 0.95, amount=5, spec=LOTS), {"s": 1.0}, {B: 5}, self_ledger)
    calls = v.round()
    check(calls == [], f"{tag} lots 1→0.95 rounds back to 5 lots: nothing ({calls})")

# Wei 12-04 (second ruling): gated a unchanged, ungated b reduces on its own — b's reduce goes out,
# a's part stays frozen at its record; b's add waits; b past the net's zero only reduces to 0.
# Book mode only: an account read moves with the mark.
for self_ledger in (True, False):
    tag = "[book]" if self_ledger else "[account]"
    pair = {"a": (-1.0, {}), "b": (-1.0, {"amount": 500})}
    v = run(pair, {"a": -1.0}, {B: -1500}, self_ledger)
    first = v.round()
    sig("b", -0.5)
    calls = v.round()
    if not self_ledger:
        check(first == [] and calls == [], f"{tag} b reduces beside a waiting a: held (account read) ({first}, {calls})")
        continue
    check(first == [] and calls == [(B, 250, True)],
          f"{tag} a waits, b −1→−0.5: b's 250 goes out, reduce-only ({first}, {calls})")
    check(snap_row().get("gated") is False and gate_file() == {"a": -1.0}, f"{tag} …snapshot not gated, a's gate kept")
    calls = v.round()
    check(calls == [] and snap_row().get("gated") is True, f"{tag} …then nothing, gated again ({calls})")
    sig("b", -1.5)
    calls = v.round()
    check(calls == [] and v.held[B] == -1250 and snap_row().get("gated") is True,
          f"{tag} b adds −0.5→−1.5: waits, gated ({calls})")
    sig("b", -0.2)
    calls = v.round()
    check(calls == [(B, 150, True)], f"{tag} b −0.2: reduces to a's 1000 + b's 100 ({calls})")
    sig("b", 3)
    calls = v.round()
    check(calls == [(B, 1100, True)] and v.held[B] == 0,
          f"{tag} b flips to +1500: the net would turn long, it only closes to 0 ({calls}, {v.held})")
    calls = v.round()
    check(calls == [], f"{tag} …and never opens the other side ({calls})")

    # what the start left uncaught-up stays: book 2000 against a 1000 + b 500
    v = run(pair, {"a": -1.0}, {B: -2000}, self_ledger)
    check(v.round() == [] and v.round() == [], f"{tag} book above the target at the start: held as chosen")
    sig("b", -0.5)
    calls = v.round()
    check(calls == [(B, 250, True)], f"{tag} …b's own 250 only, not the 500 left at the start ({calls})")

    # a grows (waits), b reduces: b's reduce still goes out, a stays at its record
    v = run(pair, {"a": -1.0}, {B: -1500}, self_ledger)
    v.round()
    sig("a", -1.4)
    sig("b", -0.5)
    calls = v.round()
    check(calls == [(B, 250, True)] and gate_file() == {"a": -1.0},
          f"{tag} a grows, b reduces: b's 250 goes out, a's add waits ({calls})")

    # partial fills: the rest of b's reduce goes next round
    v = run(pair, {"a": -1.0}, {B: -1500}, self_ledger, fill=0.5)
    v.round()
    sig("b", -0.5)
    first, second = v.round(), v.round()
    v.fill = 1.0
    third, fourth = v.round(), v.round()
    check(first == [(B, 250, True)] and second == [(B, 125, True)] and third == [(B, 62.5, True)] and fourth == []
          and v.held[B] == -1250, f"{tag} b's reduce in partial fills ({first}, {second}, {third}, {fourth})")

    # under the minimum order: nothing
    v = run(pair, {"a": -1.0}, {B: -1500}, self_ledger)
    v.round()
    sig("b", -0.99)
    calls = v.round()
    check(calls == [], f"{tag} b's 5 (< 10): nothing ({calls})")

    # b's exit lifts nothing of a's: MS-06 with held positions (both gated, b's exit lifts its gate)
    v = run(pair, {"a": -1.0, "b": -1.0}, {B: -1500}, self_ledger)
    v.round()
    sig("b", 0)
    calls = v.round()
    check(calls == [(B, 500, True)] and gate_file() == {"a": -1.0},
          f"{tag} both waiting, b exits (its gate lifts): b's 500 closes, a's 1000 stays ({calls})")

    # 啟動下單 restarts the reconciler: a move made while it was stopped is not chased
    v = run(pair, {"a": -1.0}, {B: -1500}, self_ledger)
    v.round()
    sig("b", -0.5)
    portfolio._wait_state_loaded = False  # a new reconciler process
    calls = v.round()
    check(calls == [], f"{tag} new reconciler process: b's move while stopped is not chased ({calls})")
    sig("b", -0.2)
    calls = v.round()
    check(calls == [(B, 150, True)], f"{tag} …b's next move after it is ({calls})")
    # a move under HALT is not chased either
    v = run(pair, {"a": -1.0}, {B: -1500}, self_ledger)
    v.round()
    portfolio.guard.trip_halt("user request", "web")
    sig("b", -0.5)
    calls = v.round()
    check(snap_row().get("gated") is True, f"{tag} under HALT the key shows held")
    portfolio.guard.clear_halt("test")
    portfolio.guard._halt_flag = False
    calls += v.round()
    check(calls == [], f"{tag} b's move under HALT is not chased after it clears ({calls})")
    # the anchor survives a copy of the workspace (no mtime in it)
    v = run(pair, {"a": -1.0}, {B: -1500}, self_ledger)
    v.round()
    data = open("state/signal_wait_hold.json").read() if os.path.exists("state/signal_wait_hold.json") else "{}"
    if os.path.exists("state/signal_wait_hold.json"):
        os.remove("state/signal_wait_hold.json")
    open("state/signal_wait_hold.json", "w").write(data)
    sig("b", -0.5)
    calls = v.round()
    check(calls == [(B, 250, True)], f"{tag} anchor file rewritten byte for byte: still b's 250 ({calls})")

    # whole lots
    lots = {"a": (1.0, {"amount": 3, "spec": LOTS}), "b": (1.0, {"amount": 2, "spec": LOTS})}
    v = run(lots, {"a": 1.0}, {B: 5}, self_ledger)
    v.round()
    sig("b", 0.4)
    calls = v.round()
    check(calls == [(B, -1, True)], f"{tag} lots: b 2→0.8 lots rounds to 1, sells 1 ({calls})")

    # another hold on the key still wins
    v = run({"a": (-1.0, {}), "b": (-1.0, {"amount": 500}), "n": (float("nan"), {})}, {"a": -1.0}, {B: -1500}, self_ledger)
    v.round()
    sig("b", -0.5)
    calls = v.round()
    check(calls == [], f"{tag} a NaN member on the key: b's reduce waits too ({calls})")
    v = run({"a": (-1.0, {}), "b": (-1.0, {"amount": 500}), "u": (-1, {"exchange": "", "amount": 100})},
            {"a": -1.0}, {B: -1500}, self_ledger)
    v.round()
    sig("b", -0.5)
    calls = v.round()
    check(calls == [], f"{tag} an unrouted member on the key: b's reduce waits too ({calls})")

# re-audit R1: the book grows by something that is not an order this round (a late fill settled,
# a lot the baseline adopts) while no ungated signal moved — nothing is sold
v = run(one("s", 1.0), {"s": 1.0}, {B: 1000}, True)
v.round()
v.held[B] = 1300
calls = v.round()
check(calls == [], f"R1 lone waiting strategy, book 1000→1300 by a late fill: nothing sold ({calls})")
pair = {"a": (-1.0, {}), "b": (-1.0, {"amount": 500})}
v = run(pair, {"a": -1.0}, {B: -1500}, True)
v.round()
v.held[B] = -1800
calls = v.round()
check(calls == [], f"R1 neighbour unchanged, book −1500→−1800 by a late fill: nothing sold ({calls})")
sig("b", -0.5)
calls = v.round()
check(calls == [(B, 250, True)], f"R1 …b's own reduce after it: 250 only, the late 300 stays ({calls})")
v = run(pair, {"a": -1.0}, {B: -1500}, True, fill=0.5)
v.round()
sig("b", -0.5)
first = v.round()
second = v.round()
check(first == [(B, 250, True)] and second == [(B, 125, True)],
      f"R1 partial fill keeps the anchor (no re-anchor on the half-done book): the rest goes ({first}, {second})")

# re-audit R2: a new process whose first round waits on the baseline still starts the anchors over
v = run(pair, {"a": -1.0}, {B: -1500}, True)
v.round()
v.held[B] = -1800
sig("b", -0.5)
portfolio._wait_state_loaded = False
_ready, _auto = portfolio.book_ready, portfolio._auto_baseline
portfolio.book_ready = lambda cfg=None: False
portfolio._auto_baseline = lambda *a, **k: {"reason": "test"}
first = v.round()
portfolio.book_ready, portfolio._auto_baseline = _ready, _auto
second = v.round()
check(first == [] and second == [], f"R2 new process, first round on a baseline wait: nothing chased after it ({first}, {second})")

# re-audit N11: a's frozen part is its START amount — a raised amount does not hold b's reduce
v = run(pair, {"a": -1.0}, {B: -1500}, True)
v.round()
set_amount("a", 1500)
sig("b", -0.5)
calls = v.round()
check(calls == [(B, 250, True)], f"N11 a's amount raised (held), b reduces: b's 250 goes ({calls})")

# re-audit N15: a key waiting on a pending baseline is not anchored nor shown as trading
v = run(pair, {"a": -1.0}, {B: -1500}, True)
v.round()
sig("b", -0.5)
portfolio.resolve_pending = lambda t, a, c: {B}
calls = v.round()
held = snap_row().get("gated")
portfolio.resolve_pending = lambda t, a, c: set()
check(calls == [] and held is True, f"N15 pending key: nothing, still gated in the snapshot ({calls}, {held})")
calls = v.round()
check(calls == [(B, 250, True)], f"N15 …pending resolved: b's 250 goes ({calls})")

# re-audit N16: a key on the shrink path keeps no neighbour anchor (here held: the book is under the target)
v = run(one("s", 0.5), {"s": 1.0}, {B: 400}, True)
check(v.round() == [] and snap_row().get("wait_shrunk"), "N16 shrunk, book under the target: nothing")
hold = json.load(open("state/signal_wait_hold.json")) if os.path.exists("state/signal_wait_hold.json") else {}
check(B not in hold, f"N16 shrink-path key: no neighbour anchor kept ({hold})")

# a member that joins a waiting key with its own state is a start, not a move: nothing
v = run(one("a", -1.0), {"a": -1.0}, {B: -1000}, True)
v.round()
os.makedirs("strategies/b")
open("strategies/b/strategy.py", "w").write('INTERVAL = "1h"\n')
sig("b", 0.5)
cfg = json.load(open("manager/portfolio_config.json"))
cfg["amounts"]["b"], cfg["exchanges"]["b"] = 500, "paper"
json.dump(cfg, open("manager/portfolio_config.json", "w"))
calls = v.round()
check(calls == [] and snap_row().get("gated") is True, f"a long newcomer on a waiting short key: nothing ({calls})")

# the book closed by hand under the reduce b asks for: never a buy-back, still gated
v = run(pair, {"a": -1.0}, {B: -1500}, True)
v.round()
v.held[B] = -1000
sig("b", -0.5)
calls = v.round()
check(calls == [] and snap_row().get("gated") is True,
      f"book closed by hand to −1000, b's reduce asks −1250: nothing bought back, gated ({calls})")

# audit M1: a step after the judgement (the stale share) pushed a released key's target past the
# book and an ADD went out. A stale short b beside a waiting long a that shrank: reduce only.
_real_age = portfolio._stale_target_age
for self_ledger in (True, False):
    tag = "[book]" if self_ledger else "[account]"
    portfolio._stale_share_unsaved = None
    v = run({"a": (0.3, {"amount": 3000}), "b": (-1, {})}, {"a": 1.0}, {B: 1000}, self_ledger)
    portfolio._stale_target_age = lambda name, now=None: 99999 if name == "b" else None
    first = v.round()
    sig("a", 0.5)
    calls = v.round()
    portfolio._stale_target_age = _real_age
    check(first == [] and calls == [(B, -500, True)],
          f"{tag} audit M1: stale short neighbour, a shrinks: sells 500 reduce-only, never buys ({first}, {calls})")
    if os.path.exists("state/stale_share.json"):
        check(B not in json.load(open("state/stale_share.json")), f"{tag} …no stale share anchored on the waiting key")

# the last word itself: any later step that turns a released key into an add or a flip is dropped
_real_share = portfolio._stale_share_targets
for push, what in ((2000, "an add past the book"), (-300, "a flip")):
    v = run(one("s", 0.5), {"s": 1.0}, {B: 1000}, True)
    portfolio._stale_share_unsaved = {}
    portfolio._stale_share_targets = lambda target, book, skip=(), stale_keys=None, push=push: dict(
        target, **{B: portfolio._signed_target_row(target[B], push)})
    calls = v.round()
    portfolio._stale_share_targets = _real_share
    portfolio._stale_share_unsaved = None
    check(calls == [], f"a later step makes the released key {what}: nothing goes out ({calls})")

# audit M2: judged on the book the round diffs against, not the account read (the user's manual
# −1000 on top of the bot's −500)
v = run(one("s", -0.7), {"s": -1.0}, {B: -1500}, True, book={B: -500})
calls = v.round()
check(calls == [] and snap_row().get("gated") is True,
      f"book −500, account −1500, target −700: an add against the book, nothing, still gated ({calls})")
v = run(one("s", -0.3), {"s": -1.0}, {B: -1500}, True, book={B: -500})
calls = v.round()
check(calls == [(B, 200, True)] and v.held[B] == -1300,
      f"…target −300: reduces the bot's 200 only, the user's −1000 untouched ({calls}, {v.held})")
v = run({"a": (-1.0, {}), "b": (-1.0, {"amount": 500})}, {"a": -1.0}, {B: -2500}, True, book={B: -1500})
v.round()
sig("b", -0.5)
calls = v.round()
check(calls == [(B, 250, True)] and v.held[B] == -2250,
      f"neighbour reduce on book −1500 beside a manual −1000: b's 250 only ({calls})")

# audit S1: a funded member still waiting for its first signal holds the key, shrink or not
v = run({"a": (-0.5, {}), "n": (None, {"amount": 200})}, {"a": -1.0}, {B: -1000}, True)
calls = v.round()
row = snap_row()
check(calls == [] and not row.get("wait_shrunk") and row.get("awaiting"),
      f"a newcomer without a first signal on the key: a's shrink waits too ({calls})")

# Wei 12-04 (third ruling): a signal must be at least 10% under its record before the wait
# reduces; a lowered amount reduces too, a raised one is held
for self_ledger in (True, False):
    tag = "[book]" if self_ledger else "[account]"
    v = run(one("s", 0.91), {"s": 1.0}, {B: 1000}, self_ledger)
    calls = v.round()
    check(calls == [] and not snap_row().get("wait_shrunk"), f"{tag} signal 9% under its record: nothing ({calls})")
    sig("s", 0.89)
    calls = v.round()
    check(calls == [(B, -110, True)], f"{tag} 11% under: reduces 110 ({calls})")
    sig("s", 0.95)
    calls = v.round()
    check(calls == [], f"{tag} back to 0.95 (above the 890 now held): an add, held ({calls})")
    v = run(one("s", 0.9), {"s": 1.0}, {B: 1000}, self_ledger)
    calls = v.round()
    check(calls == [(B, -100, True)], f"{tag} exactly 10% under: reduces ({calls})")

    # the amount: lowered → reduce, raised → held; judged against the amount at the start
    v = run(one("s", 1.0), {"s": 1.0}, {B: 1000}, self_ledger)
    check(v.round() == [], f"{tag} waiting, nothing moved")
    set_amount("s", 600)
    calls = v.round()
    check(calls == [(B, -400, True)] and gate_file() == {"s": 1.0},
          f"{tag} amount 1000→600, signal unchanged: reduces 400, the gate stays ({calls})")
    set_amount("s", 1500)
    calls = v.round()
    check(calls == [] and v.held[B] == 600, f"{tag} amount raised to 1500: held, nothing bought ({calls})")
    c = snap_row()["contributors"][0]
    check(c.get("wait_position") == 1.0 and c.get("wait_amount") == 1000 and c.get("amount") == 1500,
          f"{tag} snapshot contributor carries what the wait is judged against ({c})")
    set_amount("s", 950)
    calls = v.round()
    check(calls == [], f"{tag} amount 950 (under the start, above the 600 held): nothing ({calls})")
    set_amount("s", 500)
    calls = v.round()
    check(calls == [(B, -100, True)], f"{tag} amount 500: reduces to it ({calls})")
    v = run(one("s", 0.95), {"s": 1.0}, {B: 1000}, self_ledger)
    v.round()
    set_amount("s", 1100)
    calls = v.round()
    check(calls == [], f"{tag} signal −5%, amount +10% (more than at the start): held ({calls})")
    set_amount("s", 1000)
    sig("s", 0.5)
    v.round()
    set_amount("s", 1500)
    sig("s", 0.6)
    calls = v.round()
    check(calls == [], f"{tag} after a reduce to 500: amount 1500 × 0.6 = 900 is an add, held ({calls})")

    # exposure, not the signal alone: a's signal −20% but its amount +50% is growth, and holds c's shrink
    v = run({"a": (1.0, {}), "c": (1.0, {})}, {"a": 1.0, "c": 1.0}, {B: 2000}, self_ledger)
    check(v.round() == [], f"{tag} a and c waiting, nothing moved")
    sig("a", 0.8)
    sig("c", 0.5)
    set_amount("a", 1500)
    calls = v.round()
    check(calls == [] and snap_row().get("gated") is True,
          f"{tag} a 0.8 × 1500 = 1200 over its start 1000 (grew) beside c's shrink: held ({calls})")

    # lowered while the reconciler was stopped: that is the start the user chose, not chased
    v = run(one("s", 1.0), {"s": 1.0}, {B: 1000}, self_ledger)
    v.round()
    set_amount("s", 600)
    portfolio._wait_state_loaded = False
    calls = v.round()
    check(calls == [], f"{tag} amount lowered, then a new reconciler process: not chased ({calls})")
    set_amount("s", 400)
    calls = v.round()
    check(calls == [(B, -600, True)], f"{tag} …lowered again after it: reduces to 400 ({calls})")

# old snapshots' readers only know `gated`: a held row stays gated, a reducing row does not
row = {"side": "short", "size": 500.0}
check(portfolio._wait_reduces(row, {"side": "short", "size": 600.0}) is True, "short 500 vs 600: reduces")
check(portfolio._wait_reduces(row, {"side": "short", "size": 500.0}) is False, "equal: not a reduce")
check(portfolio._wait_reduces(row, {"side": "long", "size": 600.0}) is False, "other side: not a reduce")
check(portfolio._wait_reduces({"side": None, "size": 0.0}, {"side": "short", "size": 600.0}) is False, "flat target: not a reduce")
check(portfolio._wait_reduces(row, None) is False, "nothing held: not a reduce")

print(f"\n{'PASS' if not fails else f'FAIL ({fails})'}")
sys.exit(1 if fails else 0)
