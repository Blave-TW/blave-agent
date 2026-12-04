"""「等新訊號」(resume_wait, state/signal_gate.json) lets a REDUCE through (Wei 2026-12-04): a gated
strategy whose signal kept its direction but shrank reduces what is held toward the target — same
side, smaller, never past 0 — while an add still waits for a new signal and the gate stays. A
direction change (0 included) lifts the gate as before. Only a key held by signal gates alone: NaN,
an unrouted member, a Type C gate on the key still hold it as is; a gated member that grew holds it
too. The real aggregate_portfolio → reconcile with a fake venue, self_ledger book and account read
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
    """members: {name: (position | state dict, opts)}; opts: amount, spec, exchange, symbol."""
    for d in ("manager", "strategies", "state"):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs("manager")
    os.makedirs("state/bar_wait")
    cfg = {"self_ledger": self_ledger, "amounts": {}, "exchanges": {}, "asset_specs": {}}
    for name, (pos, opts) in members.items():
        os.makedirs(f"strategies/{name}")
        open(f"strategies/{name}/strategy.py", "w").write('INTERVAL = "1h"\n')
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


class Venue:
    def __init__(self, held, fill=1.0):
        self.held, self.calls, self.fill = dict(held), [], fill

    def positions(self):
        return {k: {"side": "long" if v > 0 else "short", "size": abs(v)} for k, v in self.held.items() if v}

    def place(self, symbol, signed_diff, asset_spec, reduce_only=False):
        self.calls.append((symbol, round(signed_diff, 4), reduce_only))
        done = signed_diff * self.fill
        self.held[symbol] = round(self.held.get(symbol, 0) + done, 6)
        return {"executed_qty": abs(done), "avg_price": 1.0}

    def round(self):
        del self.calls[:]
        portfolio.reconcile(self.positions, self.place)
        return list(self.calls)


_real = {n: getattr(portfolio, n) for n in ("book_ready", "claim_unvenued_rows", "resolve_pending",
                                            "_report_ledger_adoption", "settle_expired_months",
                                            "ledger_positions", "book_venue", "drift_band")}


def run(members, gate, held, self_ledger, fill=1.0):
    setup(members, gate, self_ledger)
    v = Venue(held, fill)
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
        portfolio.ledger_positions = lambda venue=None: {k: dict(r) for k, r in v.positions().items()}
    return v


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
    check(calls == [], f"{tag} gated a unchanged, ungated b shrinks: held as before (MS-06 rule) ({calls})")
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

# old snapshots' readers only know `gated`: a held row stays gated, a reducing row does not
row = {"side": "short", "size": 500.0}
check(portfolio._wait_reduces(row, {"side": "short", "size": 600.0}) is True, "short 500 vs 600: reduces")
check(portfolio._wait_reduces(row, {"side": "short", "size": 500.0}) is False, "equal: not a reduce")
check(portfolio._wait_reduces(row, {"side": "long", "size": 600.0}) is False, "other side: not a reduce")
check(portfolio._wait_reduces({"side": None, "size": 0.0}, {"side": "short", "size": 600.0}) is False, "flat target: not a reduce")
check(portfolio._wait_reduces(row, None) is False, "nothing held: not a reduce")

print(f"\n{'PASS' if not fails else f'FAIL ({fails})'}")
sys.exit(1 if fails else 0)
