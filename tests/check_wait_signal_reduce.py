"""「等新訊號」(resume_wait, state/signal_gate.json) lets a REDUCE through (Wei 2026-12-04): a gated
strategy whose signal kept its direction but shrank reduces what is held toward the target — same
side, smaller, never past 0 — while an add still waits for a new signal and the gate stays. A shrink
is judged against the start (signal at least 10% under its record, or a lowered amount), not the last
round. A direction change (0 included) lifts the gate as before. Only a key held by signal gates
alone: NaN, an unrouted member, a Type C gate on the key still hold it as is, and so does a gated
member that grew. An UNGATED neighbour's own reduce on a waiting key is held with the key (Wei 12-04).
The real aggregate_portfolio → reconcile with a fake venue, self_ledger book and account read both;
network refused.

Run: cd blave-agent && .venv/bin/python tests/check_wait_signal_reduce.py
     BLAVE_SRC=<another checkout> … runs the same cases against that checkout's lib (red on old code)
"""
import glob
import json
import os
import shutil
import socket
import sys
import tempfile
import time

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


def regate(v, gate):
    """啟動，等新訊號 again: a round under HALT, the runtime rewrites the gate at the signals now, HALT clears."""
    portfolio.guard.trip_halt("user request", "web")
    out = v.round()
    json.dump(gate, open("state/signal_gate.json", "w"))
    portfolio.guard.clear_halt("test")
    portfolio.guard._halt_flag = False
    return out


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

    # Wei 12-05: the reduce is at most the shrunk waiting members' own shrink — a neighbour's held
    # reduce and another waiting strategy's surplus stay (audit rel-0172 B-1)
    v = run({"a": (-0.5, {}), "b": (-0.5, {"amount": 500})}, {"a": -1.0}, {B: -1500}, self_ledger)
    calls = v.round()
    again = v.round()
    check(calls == [(B, 500, True)] and again == [] and v.held[B] == -1000,
          f"{tag} a shrinks 500, ungated b reduced 500→250 (held): only a's 500, b's 250 stays, next round nothing ({calls}, {again})")
    check(snap_row().get("wait_used") == 500 and snap_row().get("wait_shrink") == 500,
          f"{tag} …snapshot: wait_shrink 500, wait_used 500 (the save dialog's room) ({snap_row().get('wait_shrink')}, {snap_row().get('wait_used')})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
    calls = v.round()
    again = v.round()
    check(calls == [(B, 500, True)] and again == [] and v.held[B] == -2500,
          f"{tag} a shrinks 500, waiting c holds 1000 over its target: only 500, c's surplus not chased ({calls}, {again})")
    v = run({"a": (-0.5, {}), "b": (-0.5, {"amount": 500})}, {"a": -1.0}, {B: -1500}, self_ledger, fill=0.5)
    seen = [v.round() for _ in range(3)]
    v.fill = 1.0
    seen += [v.round() for _ in range(2)]
    check(seen == [[(B, 500, True)], [(B, 250, True)], [(B, 125, True)], [(B, 62.5, True)], []] and v.held[B] == -1000,
          f"{tag} capped reduce with partial fills: the rest of a's 500 goes, never b's ({seen})")
    v = run({"a": (-0.5, {}), "b": (-0.5, {"amount": 500})}, {"a": -1.0}, {B: -1500}, self_ledger)
    v.round()
    portfolio._wait_state_loaded = False
    calls = v.round()
    check(calls == [], f"{tag} after a's reduce, a new reconciler process: the same shrink is not released again ({calls})")
    sig("a", -0.2)
    calls = v.round()
    check(calls == [(B, 300, True)] and v.held[B] == -700,
          f"{tag} …a shrinks on to −0.2: only the new 300 ({calls})")
    v = run(one("s", 1.0), {"s": 1.0}, {B: 1000}, self_ledger)
    v.round()
    set_amount("s", 600)
    first = v.round()
    portfolio._wait_state_loaded = False
    v.round()
    sig("s", 0.5)
    second = v.round()
    check(first == [(B, -400, True)] and second == [(B, -300, True)] and v.held[B] == 300,
          f"{tag} amount 1000→600 reduced, a new process (start 600, its 400 already held off), then the signal halves: 300 more, to the target (re-audit r4 B-1h) ({first}, {second})")
    v = run({"a": (-1.0, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -2000}, self_ledger)
    v.round()
    set_amount("a", 0)
    calls = v.round()
    check(calls == [] and snap_row().get("gated") is True and not snap_row().get("wait_shrunk"),
          f"{tag} a and c waiting, a's amount set to 0 (skipped, not a shrink), c unchanged: the key holds (audit B-7) ({calls})")
    v = run({"a": (-0.5, {}), "c": (-0.6, {})}, {"a": -1.0, "c": -1.0}, {B: -2000}, self_ledger)
    calls = v.round()
    check(calls == [(B, 900, True)], f"{tag} a and c both shrink (500 + 400): reduces their 900 ({calls})")
    v = run({"a": (-0.5, {}), "b": (-1, {"amount": 200})}, {"a": -1.0}, {B: -1100}, self_ledger)
    calls = v.round()
    check(calls == [(B, 400, True)], f"{tag} the net target nearer than the shrink: stops at the target, never past it ({calls})")

    # Re-audit rel-0173 (Wei 12-05 cap, "fewer orders, never more"): once a's 500 has gone out, nothing on
    # the key releases it again — not a change in who waits on the key (B-1a), not a record taken while the
    # book was flat or missing the key (B-1b), not a broken or unwritable record (B-1c). The cap is 500.
    sold = lambda seen: sum(abs(q) for r in seen for (_, q, _) in r)  # noqa: E731
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
    seen = [v.round(), v.round()]
    sig("c", float("nan"))
    seen.append(v.round())
    sig("c", -1.0)
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 500, True)] and sold(seen) == 500 and v.held[B] == -2500,
          f"{tag} B-1a a's 500 released, waiting c reads NaN one round then back: nothing more ({seen})")
    v = run({"a": (-0.5, {}), "b": (-0.5, {"amount": 500})}, {"a": -1.0}, {B: -1500}, self_ledger)
    seen = [v.round()]
    sig("a", float("nan"))
    seen.append(v.round())
    sig("a", -0.5)
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 500, True)] and sold(seen) == 500 and v.held[B] == -1000,
          f"{tag} B-1a a's 500 released, a reads NaN one round then back: b's own reduce stays ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -2000}, self_ledger)
    seen = [v.round()]
    sig("c", 0)
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 500, True)] and sold(seen) == 500 and v.held[B] == -1500 and gate_file() == {"a": -1.0},
          f"{tag} B-1a a's 500 released, then waiting c exits (its gate lifts): the key still waits on a, nothing more ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
    seen = [v.round()]
    set_amount("c", 0)
    seen.append(v.round())
    set_amount("c", 1000)
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 500, True)] and sold(seen) == 500 and v.held[B] == -2500,
          f"{tag} B-1a a's 500 released, waiting c's amount set to 0 then back: nothing more ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {}), "d": (-1.0, {})}, {"a": -1.0, "c": -1.0, "d": -1.0}, {B: -4000}, self_ledger)
    seen = [v.round()]
    sig("c", 0)
    sig("d", -1.5)
    seen.append(v.round())
    sig("d", -1.0)
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 500, True)] and sold(seen) == 500,
          f"{tag} B-1a c exits in the round waiting d grows (no shrink flag that round), d back: nothing more ({seen})")
    v = run(one("a", -1.0), {"a": -1.0}, {}, self_ledger)
    seen = [v.round()]
    v.held[B] = -1500
    if v.book is not None:
        v.book[B] = -1500
    sig("a", -0.5)
    seen += [v.round() for _ in range(3)]
    check(sold(seen) <= 500, f"{tag} B-1b waited flat (book 0), then −1500 shows up and a shrinks: never past a's own 500 ({seen})")
    v = run({"a": (-1.0, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {}, self_ledger)
    seen = [v.round()]
    v.held[B] = -3000
    sig("a", -0.5)
    seen += [v.round() for _ in range(4)]
    check(sold(seen) <= 500 and v.held[B] <= -2500, f"{tag} B-1b record taken with the key missing, then −3000 (c's surplus) and a shrinks: never past 500 ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
    v.held[B] = -3000
    seen = [v.round()]
    v.held[B] = -3300
    if v.book is not None:
        v.book[B] = -3300
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 500, True)] and sold(seen) == 500, f"{tag} B-1b book grows by 800 after a's release (a late fill): not sold ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
    seen = [v.round()]
    open("state/signal_gate_books.json", "w").write("{not json")
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 500, True)] and sold(seen) == 500, f"{tag} B-1c the record turns to broken JSON after a's release: nothing more ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
    seen = [v.round()]
    json.dump({B: "x"}, open("state/signal_gate_books.json", "w"))
    seen += [v.round(), v.round()]
    check(sold(seen) == 500, f"{tag} B-1c a malformed entry for the key after a's release: nothing more ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
    _wd, _os_replace = portfolio._write_dict, portfolio.atomic_replace

    def _no_books(src, dst, real=_os_replace):
        if dst.endswith("signal_gate_books.json"):
            raise OSError(28, "No space left on device")
        return real(src, dst)
    portfolio.atomic_replace = _no_books
    seen = [v.round() for _ in range(3)]
    portfolio.atomic_replace = _os_replace
    check(sold(seen) == 0 and v.held[B] == -3000, f"{tag} B-1c the record cannot be written: nothing released (fail closed) ({seen})")

    # Re-audit r3 B-1e: a record retaken in a round where a's shrink reads 0 (back within 10% of its start,
    # or grown) must not forget the 500 already released; a's next shrink to 0.5 sends nothing more.
    for why, step in (("restart while a is back at 0.95", lambda v: (sig("a", -0.95), setattr(portfolio, "_wait_state_loaded", False))),
                      ("restart while a grew to 1.2", lambda v: (sig("a", -1.2), setattr(portfolio, "_wait_state_loaded", False))),
                      ("a at 0.95 and waiting c reads NaN the same round", lambda v: (sig("a", -0.95), sig("c", float("nan"))))):
        v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
        seen = [v.round()]
        step(v)
        seen.append(v.round())
        sig("c", -1.0)
        seen.append(v.round())
        sig("a", -0.5)
        seen += [v.round(), v.round()]
        check(seen[0] == [(B, 500, True)] and sold(seen) == 500 and v.held[B] == -2500,
              f"{tag} B-1e a's 500 released, {why}, a back to 0.5: nothing more ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
    seen = [v.round()]
    sig("a", -0.95)
    seen.append(v.round())
    set_amount("c", 0)
    seen.append(v.round())
    sig("a", -0.5)
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 500, True)] and sold(seen) == 500,
          f"{tag} B-1e a's 500 released, a at 0.95, then c set to 0 (members change), a back to 0.5: nothing more ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
    seen = [v.round()]
    sig("a", -0.95)
    open("state/signal_gate_books.json", "w").write("{x")
    seen.append(v.round())
    sig("a", -0.5)
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 500, True)] and sold(seen) == 500,
          f"{tag} B-1e/B-1f a's 500 released, the record breaks while a is at 0.95, a back to 0.5: nothing more ({seen})")
    v = run({"a": (-0.5, {"spec": LOTS, "amount": 4}), "c": (-1.0, {"spec": LOTS, "amount": 4})}, {"a": -1.0, "c": -1.0}, {B: -12}, self_ledger)
    seen = [v.round()]
    sig("a", -0.95)
    portfolio._wait_state_loaded = False
    seen.append(v.round())
    sig("a", -0.5)
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 2, True)] and sold(seen) == 2 and v.held[B] == -10,
          f"{tag} B-1e lots: a's 2 lots released, restart while a is back at 0.95, a back to 0.5: nothing more ({seen})")

    # Re-audit r4 (Wei 12-06: what went out is kept per strategy; a strategy whose start is re-recorded
    # starts over at 0, the others keep theirs): a shrink after a new start is released (B-1h), an older
    # release of one strategy never eats another's (S3), a growing book never forgets it (B-1i).
    v = run(one("s", 1.0), {"s": 1.0}, {B: 1000}, self_ledger)
    v.round()
    set_amount("s", 600)
    seen = [v.round()]
    portfolio._wait_state_loaded = False
    seen.append(v.round())
    got = []
    for p in (0.5, 0.25, 0.1, 0.01):
        sig("s", p)
        v.round()
        got.append(round(v.held[B], 6))
    check(seen == [[(B, -400, True)], []] and got == [300, 150, 60, 6],
          f"{tag} B-1h S1 amount 1000→600 released, a new process (start 600), signal 0.5/0.25/0.1/0.01: down to each target ({seen}, {got})")
    v = run(one("s", 1.0), {"s": 1.0}, {B: 1000}, self_ledger)
    v.round()
    set_amount("s", 100)
    v.round()
    portfolio._wait_state_loaded = False
    v.round()
    for p in (0.5, 0.1):
        sig("s", p)
        v.round()
    check(v.held[B] == 10, f"{tag} B-1h S1b amount 1000→100 released, a new process, signal 0.5 then 0.1: down to 10 ({v.held[B]})")
    v = run(one("s", 1.0), {"s": 1.0}, {B: 1000}, self_ledger)
    v.round()
    sig("s", 0.5)
    first = v.round()
    regate(v, {"s": 0.5})
    v.round()
    for p in (0.25, 0.01):
        sig("s", p)
        v.round()
    check(first == [(B, -500, True)] and v.held[B] == 10,
          f"{tag} B-1h S2 1→0.5 released, 啟動，等新訊號 again at 0.5, then 0.25, 0.01: down to 10 ({first}, {v.held[B]})")
    v = run({"a": (1.0, {}), "b": (1.0, {})}, {"a": 1.0, "b": 1.0}, {B: 2000}, self_ledger)
    v.round()
    set_amount("a", 400)
    seen = [v.round()]
    portfolio._wait_state_loaded = False
    seen.append(v.round())
    sig("b", 0.5)
    seen.append(v.round())
    check(seen == [[(B, -600, True)], [], [(B, -500, True)]] and v.held[B] == 900,
          f"{tag} B-1h S3 a 1000→400 released, a new process, waiting b halves: b's own 500 goes, a's old 600 does not eat it ({seen})")
    v = run({"a": (1.0, {}), "c": (1.0, {})}, {"a": 1.0, "c": 1.0}, {B: 2000}, self_ledger)
    v.round()
    sig("a", 0.5)
    seen = [v.round()]
    set_amount("c", 500)
    portfolio._wait_state_loaded = False
    seen += [v.round(), v.round()]
    check(sold(seen) == 500 and v.held[B] == 1500,
          f"{tag} r4 counterexample: a's 500 released, c lowered 1000→500 while stopped (not chased), a new process: a's 500 not again, c's 500 not chased ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger)
    seen = [v.round()]
    sig("a", -0.95)
    v.held[B] -= 1000
    if v.book is not None:
        v.book[B] -= 1000
    seen.append(v.round())
    sig("a", -0.5)
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 500, True)] and sold(seen) == 500,
          f"{tag} B-1i a's 500 released, the book grows 1000 past the record while a is back at 0.95, a back to 0.5: nothing more ({seen})")
    v = run({"a": (0.5, {"spec": LOTS, "amount": 4}), "b": (1.0, {"spec": LOTS, "amount": 4})}, {"a": 1.0, "b": 1.0}, {B: 8}, self_ledger)
    seen = [v.round()]
    set_amount("a", 2)
    portfolio._wait_state_loaded = False
    seen.append(v.round())
    sig("b", 0.5)
    seen.append(v.round())
    check(seen == [[(B, -2, True)], [], [(B, -2, True)]] and v.held[B] == 4,
          f"{tag} B-1h lots: a's 2 lots released, a new process with a's amount 2 (its 1 lot not yet released counts as used, B-1d), b halves: b's 2 lots go ({seen}, {v.held[B]})")
    v = run(one("s", 1.0), {"s": 1.0}, {B: 1000}, self_ledger)
    v.round()
    sig("s", 0.5)
    seen = [v.round()]
    set_amount("s", 800)
    portfolio._wait_state_loaded = False
    seen += [v.round(), v.round()]
    sig("s", 0.25)
    seen.append(v.round())
    check(seen == [[(B, -500, True)], [], [], [(B, -200, True)]] and v.held[B] == 300,
          f"{tag} B-1h 1→0.5 released, amount 1000→800 at a new process: a plain reset would sell 400 more (it holds 500, target 400); "
          f"its unreleased 100 counts as used (B-1d), at 0.25 only the new 200 goes ({seen}, {v.held[B]})")
    v = run(one("s", 1.0, amount=4, spec=LOTS), {"s": 1.0}, {B: 4}, self_ledger)
    v.round()
    set_amount("s", 2)
    seen = [v.round()]
    portfolio._wait_state_loaded = False
    seen.append(v.round())
    sig("s", 0.5)
    seen.append(v.round())
    check(seen == [[(B, -2, True)], [], [(B, -1, True)]] and v.held[B] == 1,
          f"{tag} B-1h lots S1: 4→2 lots released, a new process, signal halves: 1 more lot, to the target ({seen})")
    v = run({"a": (-0.5, {"spec": LOTS, "amount": 4}), "c": (-1.0, {"spec": LOTS, "amount": 4})}, {"a": -1.0, "c": -1.0}, {B: -12}, self_ledger)
    seen = [v.round()]
    sig("a", -0.95)
    v.held[B] -= 2
    if v.book is not None:
        v.book[B] -= 2
    seen.append(v.round())
    sig("a", -0.5)
    seen += [v.round(), v.round()]
    check(seen[0] == [(B, 2, True)] and sold(seen) == 2, f"{tag} B-1i lots: a's 2 lots released, the book grows 2 lots while a is back at 0.95, a back: nothing more ({seen})")
    # Re-audit r5 P2-1: a release that fills late (async) while a is back at 0.95 or reads NaN; the fill is
    # still booked to a when it lands, and a's next shrink to 0.5 sends nothing more (cap 500)
    for why, wob in (("back at 0.95", -0.95), ("reads NaN", {"symbol": B, "position": float("nan")})):
        v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger, fill=0.0)
        seen = [v.round()]
        v.fill = 1.0
        sig("a", wob)
        seen.append(v.round())
        v.held[B] += 500   # the first release's late fill lands
        if v.book is not None:
            v.book[B] += 500
        seen.append(v.round())
        sig("a", -0.5)
        seen += [v.round(), v.round()]
        check(seen[0] == [(B, 500, True)] and sold(seen) == 500 and v.held[B] == -2500,
              f"{tag} P2-1 a's 500 sent, fills late after a {why}, a back to 0.5: nothing more ({seen})")
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger, fill=0.0)
    seen = [v.round()]
    v.fill = 1.0
    v.held[B] += 500
    if v.book is not None:
        v.book[B] += 500
    seen += [v.round(), v.round()]
    check(sold(seen) == 500 and v.held[B] == -2500, f"{tag} P2-1 control: a's 500 fills late with no wobble: nothing more ({seen})")
    rel = {c["strategy"]: c.get("wait_released") for c in snap_row().get("contributors") or []}
    check(rel == {"a": 500.0, "c": 0.0}, f"{tag} r5 P2-2 the snapshot's contributors carry what was released for each (the save dialog's per-strategy room) ({rel})")
    # Re-audit r6 P2-A: room a strategy had but never sent (held by another's growth, never filled) must
    # not soak up another strategy's fill later — that fill would leave the releasing one its room again
    M3, G3 = {"a": (1.0, {}), "b": (1.0, {}), "c": (1.0, {})}, {"a": 1.0, "b": 1.0, "c": 1.0}
    v = run(M3, G3, {B: 4000}, self_ledger)
    seen = [v.round()]
    sig("a", 0.5)
    sig("c", 1.2)
    seen.append(v.round())
    sig("a", 1.0)
    sig("c", 1.0)
    seen.append(v.round())
    sig("b", 0.5)
    seen += [v.round() for _ in range(6)]
    check(sold(seen) == 500 and v.held[B] == 3500, f"{tag} P2-A Z1 a's room held by c's growth, a back, then b halves: only b's 500 ({seen})")
    sig("a", 0.5)
    seen = [v.round(), v.round()]
    check(v.held[B] == 3000, f"{tag} P2-A Z1' …then a really halves: its 500 goes, 3000 ({seen})")
    v = run(M3, G3, {B: 4000}, self_ledger, fill=0.0)
    seen = [v.round()]
    sig("a", 0.5)
    seen.append(v.round())
    sig("a", 0.95)
    seen.append(v.round())
    v.fill = 1.0
    sig("b", 0.5)
    seen += [v.round() for _ in range(6)]
    check(v.held[B] == 3500, f"{tag} P2-A Z2 a's release never fills, a back at 0.95, b halves: b's 500 only ({seen}, {v.held[B]})")
    v = run(M3, G3, {B: 4000}, self_ledger)
    seen = [v.round()]
    sig("a", 0.5)
    sig("c", 1.2)
    seen.append(v.round())
    sig("a", 0.0)
    sig("c", 1.0)
    seen.append(v.round())
    sig("b", 0.5)
    seen += [v.round() for _ in range(6)]
    check(v.held[B] == 3500, f"{tag} P2-A Z3 a's room held, a lifts to 0 (b, c still wait), b halves: b's 500 only ({seen}, {v.held[B]})")
    if not self_ledger:
        v = run(M3, G3, {B: 4000}, False)
        seen = [v.round()]
        sig("a", 0.5)
        sig("c", 1.2)
        seen.append(v.round())
        sig("a", 1.0)
        sig("c", 1.0)
        seen.append(v.round())
        v.held[B] -= 300
        seen.append(v.round())
        sig("a", 0.5)
        seen += [v.round(), v.round()]
        check(sold(seen) <= 500 and v.held[B] == 3500,
              f"{tag} P2-A Z4 (account read) the user's own cut of 300 is booked to a's unsent room: a's later 500 sends 200 — fewer, never more (known limit) ({seen}, {v.held[B]})")
    # Re-audit r7 P2-W1: a release still filling (late) when its strategy's start is re-recorded stays booked to it
    v = run({"a": (-0.5, {}), "c": (-1.0, {})}, {"a": -1.0, "c": -1.0}, {B: -3000}, self_ledger, fill=0.0)
    seen = [v.round()]
    v.fill = 1.0
    sig("a", -0.95)
    seen.append(v.round())
    set_amount("a", 900)
    portfolio._wait_state_loaded = False
    seen.append(v.round())
    v.held[B] += 500
    if v.book is not None:
        v.book[B] += 500
    seen.append(v.round())
    sig("a", -0.5)
    seen += [v.round(), v.round(), v.round()]
    check(-2500 <= v.held[B] <= -2450 and sold(seen) <= 550,
          f"{tag} P2-W1 a's 500 fills late after a wobbled and its start was re-recorded (900): at most a's 50 more, never c's surplus ({seen}, {v.held[B]})")
    # Re-audit r8 P2-M: two waiting strategies release in one order that fills late after both are back within
    # 10%; whose part filled is unknown, so each counts it — b's next shrink sends nothing twice
    for rerec in (False, True):
        v = run({"a": (0.5, {}), "b": (0.5, {}), "c": (1.0, {})}, {"a": 1.0, "b": 1.0, "c": 1.0}, {B: 4000}, self_ledger, fill=0.0)
        seen = [v.round()]
        v.fill = 1.0
        sig("a", 0.95)
        sig("b", 0.95)
        seen.append(v.round())
        if rerec:
            set_amount("a", 900)
            portfolio._wait_state_loaded = False
        seen.append(v.round())
        for _ in range(2):
            v.held[B] -= 500
            if v.book is not None:
                v.book[B] -= 500
            seen.append(v.round())
            if _ == 0:
                sig("b", 0.5)
                seen += [v.round(), v.round()]
        seen.append(v.round())
        check(seen[0] == [(B, -1000, True)] and sold(seen) - 1000 == 0 and v.held[B] == 3000,
              f"{tag} P2-M a's and b's one late-filling order, both back at 0.95{', a re-recorded' if rerec else ''}, b shrinks again: nothing twice ({seen}, {v.held[B]})")
    # Re-audit r9 P2-P: a's late fill lands while b's own release is also out (sent, not filled); the fall from the
    # book is not booked to b alone, so a's next shrink sends nothing twice (a 500 + b 500 = 1000)
    v = run({"a": (0.5, {}), "b": (1.0, {}), "c": (1.0, {})}, {"a": 1.0, "b": 1.0, "c": 1.0}, {B: 4000}, self_ledger, fill=0.0)
    seen = [v.round()]
    sig("a", 0.95)
    seen.append(v.round())
    sig("b", 0.5)
    seen.append(v.round())
    v.held[B] -= 500   # a's order fills
    if v.book is not None:
        v.book[B] -= 500
    seen.append(v.round())
    sig("a", 0.5)
    seen.append(v.round())
    rest = sold(seen) - 500
    v.held[B] -= rest   # b's order (and anything sent since) fills
    if v.book is not None:
        v.book[B] -= rest
    v.fill = 1.0
    seen += [v.round(), v.round()]
    check(sold(seen) == 1000 and v.held[B] == 3000,
          f"{tag} P2-P a's late fill lands while b's release is out, a shrinks again: a 500 + b 500 only ({seen}, {v.held[B]})")
    # Re-audit r10: one fall of the book that is no order of ours (a cut by hand) is booked once in total, not once per
    # waiting strategy — three shrink 500 each while d's growth holds the key, the user cuts 500, d comes back: the
    # other 1000 still goes, the key ends at its target
    m4 = {n: (1.0, {}) for n in "abe"}
    m4["d"] = (1.0, {})
    v = run(m4, {n: 1.0 for n in "abe"}, {B: 4000}, self_ledger)
    seen = [v.round()]
    for n in "abe":
        sig(n, 0.5)
    sig("d", 2.5)
    seen += [v.round(), v.round()]
    v.held[B] -= 500
    if v.book is not None:
        v.book[B] -= 500
    seen.append(v.round())
    sig("d", 1.0)
    seen += [v.round(), v.round(), v.round()]
    check(v.held[B] == 2500 and sold(seen[3:]) == 1000,
          f"{tag} r10 a hand cut of 500 with three waiting strategies' room held: booked once, the other 1000 still goes, 2500 ({seen}, {v.held[B]})")
    # B-1g: a broken record holds only what it can no longer vouch for; another key and a new wait trade on
    v = run({"a": (-0.5, {}), "c": (-0.5, {"symbol": "ETHUSDT"})}, {"a": -1.0, "c": -1.0}, {B: -1000, "ETHUSDT": -1000}, self_ledger)
    json.dump({B: "x"}, open("state/signal_gate_books.json", "w"))
    seen = [v.round(), v.round()]
    check(sorted(c for r in seen for c in r) == [("ETHUSDT", 500, True)] and v.held[B] == -1000,
          f"{tag} B-1g a malformed entry for BTCUSDT: that key releases nothing, ETHUSDT's shrink goes ({seen})")
    v = run({"a": (-0.5, {}), "c": (-0.5, {"symbol": "ETHUSDT"})}, {"a": -1.0, "c": -1.0}, {B: -1000, "ETHUSDT": -1000}, self_ledger)
    v.round()
    open("state/signal_gate_books.json", "w").write("{x")
    sig("a", -0.25)
    sig("c", -0.25, "ETHUSDT")
    seen = [v.round(), v.round()]
    check(sold(seen) == 0 and len(glob.glob("state/signal_gate_books.json.corrupt-*")) == 1,
          f"{tag} B-1g the file breaks after both released: kept as .corrupt, neither key releases again on that start ({seen})")
    seen = [regate(v, {"a": -0.25, "c": -0.25})]
    sig("a", -0.1)
    seen.append(v.round())
    check(sold(seen) == 0, f"{tag} B-1g …啟動，等新訊號 again does not clear it: still nothing ({seen})")
    json.dump({}, open("state/signal_gate.json", "w"))   # 啟動並補齊部位: no gate, the key trades to its target
    v.round()
    regate(v, {"a": -0.1, "c": -0.25})
    sig("a", -0.05)
    seen = [v.round()]
    check(seen == [[(B, 50, True)]], f"{tag} B-1g …after 啟動並補齊部位 the key stops waiting, a new wait releases again ({seen})")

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
    v = run({"a": (0.5, {"amount": 3, "spec": LOTS}), "b": (0.5, {"amount": 4, "spec": LOTS})}, {"a": 1.0}, {B: 7}, self_ledger)
    calls = v.round()
    check(calls == [(B, -1, True)], f"{tag} lots: a shrinks 1.5 lots beside b's held reduce: 1 whole lot, never past the shrink ({calls})")
    v = run(one("s", 0.95, amount=5, spec=LOTS), {"s": 1.0}, {B: 5}, self_ledger)
    calls = v.round()
    check(calls == [], f"{tag} lots 1→0.95 rounds back to 5 lots: nothing ({calls})")

# Wei 12-04: an ungated neighbour's own reduce on a waiting key is NOT released (the neighbour-reduce
# build was withdrawn the same day): the whole key holds as before — no order whatever the neighbour,
# the book or a new process does. Repro shapes of the re-audits R1–R3 included.
pair = {"a": (-1.0, {}), "b": (-1.0, {"amount": 500})}
for self_ledger in (True, False):
    tag = "[book]" if self_ledger else "[account]"
    v = run(pair, {"a": -1.0}, {B: -1500}, self_ledger)
    seen = [v.round()]
    for pos in (-0.5, -1.5, -0.2, 3):
        sig("b", pos)
        seen.append(v.round())
    check(all(r == [] for r in seen) and snap_row().get("gated") is True and v.held[B] == -1500,
          f"{tag} a waits, b reduces / adds / flips: nothing goes out, gated ({seen})")
    v = run(pair, {"a": -1.0, "b": -1.0}, {B: -1500}, self_ledger)
    v.round()
    sig("b", 0)
    calls = v.round()
    check(calls == [] and gate_file() == {"a": -1.0},
          f"{tag} both waiting, b exits (its gate lifts): the key still waits on a ({calls})")
    v = run(pair, {"a": -1.0}, {B: -1500}, self_ledger)
    v.round()
    set_amount("a", 1500)
    sig("b", -0.5)
    calls = v.round()
    check(calls == [], f"{tag} a's amount raised (held), b reduces: nothing ({calls})")

# The record itself (re-audit r4, Wei 12-06): per strategy, its start (wp × wa) and what was released for it.
setup({}, {}, True)
mem = lambda n, wp, wa, amt, pos, sh: {"strategy": n, "wait_position": wp, "wait_amount": wa, "amount": amt,  # noqa: E731
                                       "position": pos, "wait_shrink": sh}
held = lambda x: {B: {"side": "short" if x < 0 else "long", "size": abs(x)}} if x else {}  # noqa: E731
books = lambda: json.load(open("state/signal_gate_books.json"))  # noqa: E731
R, _ = portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 1000, 1000, -0.5, 500), mem("c", -1.0, 1000, 1000, -1.0, 0)]}}, {B}, held(-3000))
check(R == {B: {"a": 500.0, "c": 0.0}}, f"a new wait: each strategy's room is its own shrink ({R})")
portfolio._wait_settle({B: 500.0})
m = books()[B]["members"]
check(m["a"]["released"] == 500 and m["c"]["released"] == 0 and books()[B]["book"] == -2500,
      f"this round's own fill is booked to the strategy that had room ({books()})")
R, _ = portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 1000, 1000, -0.95, 0), mem("c", -1.0, 1000, 1000, -1.0, 0)]}}, {B}, held(-3500))
check(R == {B: {"a": 0.0, "c": 0.0}} and books()[B]["members"]["a"]["released"] == 500,
      f"a back at 0.95 while the book grew by 1000: nothing booked, nothing forgotten (B-1i) ({R})")
R, _ = portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 1000, 1000, -0.5, 500), mem("c", -1.0, 1000, 1000, -1.0, 0)]}}, {B}, held(-3500))
check(R == {B: {"a": 0.0, "c": 0.0}}, f"a back at 0.5: its 500 already went (B-1e) ({R})")
R, _ = portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 600, 600, -0.5, 300), mem("c", -1.0, 1000, 1000, -1.0, 0)]}}, {B}, held(-3500))
check(R == {B: {"a": 0.0, "c": 0.0}} and books()[B]["members"]["a"] == {"wp": -1.0, "wa": 600.0, "released": 300.0, "left": 0.0, "late": 0.0},
      f"a's start re-recorded at 600 (it holds 500, exposure now 300): released = 600 − min(500, 300) — its unreleased 200 counts as used (B-1d) ({books()[B]['members']['a']})")
R, _ = portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 600, 600, -0.25, 450), mem("c", -1.0, 1000, 1000, -0.5, 500)]}}, {B}, held(-3500))
check(R == {B: {"a": 150.0, "c": 500.0}}, f"after it: a's further shrink and c's own shrink are each theirs (B-1h, S3) ({R})")
portfolio._wait_settle({B: 300.0})
m = books()[B]["members"]
check(abs(m["a"]["released"] - 300 - 150 * 300 / 650) < 1e-6 and abs(m["c"]["released"] - 500 * 300 / 650) < 1e-6,
      f"a partial fill is shared in proportion to what each had left ({m})")
R, _ = portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 600, 600, -0.25, 450), mem("c", -1.0, 1000, 1000, -0.5, 500)]}}, {B}, held(-3000))
# a fall read from the book (not this round's own fill) is booked to this round's room once in total, in
# proportion: 350 − 200 = 150 left (re-audit r10; ebb8b275 booked it to every strategy in full, so a hand cut of
# X with N strategies' room held was counted N times and the rest never went)
check(abs(sum(R[B].values()) - 150) < 1e-6, f"the book fell another 200 on its own (a late fill): booked once in total, 350 − 200 = 150 left ({R})")
R, _ = portfolio._wait_books({B: {"contributors": [mem("a", 1.0, 600, 600, 0.25, 0)]}}, {B}, held(-3000))
check(R == {B: {"a": 0.0}}, f"a start on the other side: nothing it held counts, nothing left to release ({books()[B]['members']['a']})")
for why, text in (("a malformed entry", json.dumps({B: {"book": "x"}, "ETHUSDT": {"book": -1.0, "members": {}}})),):
    open("state/signal_gate_books.json", "w").write(text)
    R, _ = portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 1000, 1000, -0.5, 500)]}, "ETHUSDT": {"contributors": [mem("e", -1.0, 1000, 1000, -0.5, 500)]}},
                              {B, "ETHUSDT"}, {**held(-1000), "ETHUSDT": {"side": "short", "size": 1000.0}})
    check(R[B] == {} and books()[B] == {"blocked": True} and R["ETHUSDT"] == {"e": 500.0},
          f"{why}: only that key is blocked, the other key keeps going (B-1g) ({R})")
json.dump({B: {"book": -1000.0, "members": {"a": {"wp": -1.0, "wa": 1000.0, "released": 0.0, "left": -5.0}}}}, open("state/signal_gate_books.json", "w"))
R, _ = portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 1000, 1000, -0.5, 500)]}}, {B}, held(-1000))
check(R[B] == {} and books()[B] == {"blocked": True}, f"a negative left (or late, released) is a malformed entry: that key is blocked (r7 P3) ({R})")
R, _ = portfolio._wait_books({"ETHUSDT": {"contributors": []}}, {"ETHUSDT"}, {})
check(B not in books(), "a blocked key that stops waiting is forgotten (the next wait starts clean)")
open("state/signal_gate_books.json", "w").write("{x")
R, _ = portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 1000, 1000, -0.5, 500)]}}, {B}, held(-1000))
check(R == {B: {}} and books() == {B: {"blocked": True}} and len(glob.glob("state/signal_gate_books.json.corrupt-*")) == 1,
      f"an unreadable file: kept as .corrupt, every key waiting now blocked, the file rewritten (B-1g) ({R})")
time.sleep(1.1)
open("state/signal_gate_books.json", "w").write("{y")
portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 1000, 1000, -0.5, 500)]}}, {B}, held(-1000))
check(len(glob.glob("state/signal_gate_books.json.corrupt-*")) == 2, "a second broken file keeps the first one's copy too (r5 P3-b)")
json.dump({B: {"book": -1000.0, "members": {"a": {"wp": -1.0, "wa": 1000.0, "released": 500.0, "left": 0.0}}}}, open("state/signal_gate_books.json", "w"))
_lj = portfolio.load_json


def _locked(path, **kw):
    if str(path).endswith("signal_gate_books.json"):
        raise PermissionError(13, "held by a scanner")
    return _lj(path, **kw)
portfolio.load_json = _locked
try:
    portfolio._wait_books({B: {"contributors": [mem("a", -1.0, 1000, 1000, -0.5, 500)]}}, {B}, held(-1000))
    raised = False
except OSError:
    raised = True
portfolio.load_json = _lj
check(raised and len(glob.glob("state/signal_gate_books.json.corrupt-*")) == 2 and books()[B]["members"]["a"]["released"] == 500,
      "the file cannot be read for a moment (OSError): this round releases nothing, the record is not set aside or blocked (r5 P3-c)")
cap_row = {"side": "short", "size": 500.0, "asset_spec": None, "exchange": "paper"}
check((portfolio._wait_reduce_cap(cap_row, -1200.0, 200.0) or {}).get("size") == 1000.0
      and portfolio._wait_reduce_cap(cap_row, -1200.0, 0.0) is None
      and (portfolio._wait_reduce_cap(cap_row, -1200.0, 5000.0) or {}).get("size") == 500.0,
      "the cap: at most the room, never past the net target")

# R1: the book grows by something that is not an order (a late fill, an adopted lot): nothing sold
v = run(one("s", 1.0), {"s": 1.0}, {B: 1000}, True)
v.round()
v.held[B] = 1300
calls = v.round()
check(calls == [], f"R1 lone waiting strategy, book 1000→1300 by a late fill: nothing sold ({calls})")
v = run(pair, {"a": -1.0}, {B: -1500}, True)
v.round()
v.held[B] = -1800
sig("b", -0.5)
calls = v.round()
check(calls == [], f"R1/R3 late fill, then b reduces: nothing sold ({calls})")
v = run({"a": (1.0, {}), "b": (0.5, {"amount": 400})}, {"a": 1.0}, {B: 1200}, True, fill=0.5)
v.round()
sig("b", 0.0)
first = v.round()
v.held[B] += 300
second = v.round()
check(first == [] and second == [], f"R3 b exits beside a waiting a, a late fill after: nothing ({first}, {second})")

# R2 shape: a new process whose first round waits on the baseline; a file a neighbour-reduce build
# left behind is removed on a fresh round
v = run(pair, {"a": -1.0}, {B: -1500}, True)
v.round()
json.dump({B: {"offset": 0.0, "base": {"a": -1000.0, "b": -500.0}}}, open("state/signal_wait_hold.json", "w"))
v.held[B] = -1800
sig("b", -0.5)
portfolio._wait_state_loaded = False
_ready, _auto = portfolio.book_ready, portfolio._auto_baseline
portfolio.book_ready = lambda cfg=None: False
portfolio._auto_baseline = lambda *a, **k: {"reason": "test"}
first = v.round()
portfolio.book_ready, portfolio._auto_baseline = _ready, _auto
second = v.round()
check(first == [] and second == [] and not os.path.exists("state/signal_wait_hold.json"),
      f"R2 new process on a baseline wait: nothing after it, the old anchor file removed ({first}, {second})")

# a key on the shrink path whose book is under the target: held
v = run(one("s", 0.5), {"s": 1.0}, {B: 400}, True)
check(v.round() == [] and snap_row().get("wait_shrunk"), "shrunk, book under the target: nothing")

# a member that joins a waiting key with its own state: nothing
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
    check(calls == [(B, -200, True)],
          f"{tag} …lowered again after it (600→400): reduces only that 200; the 400 lowered while stopped stays (Wei 12-05) ({calls})")
    # lowered under HALT (stopped, then 啟動，等新訊號): the start is what it was then, not chased
    v = run(one("s", 1.0), {"s": 1.0}, {B: 1000}, self_ledger)
    v.round()
    portfolio.guard.trip_halt("user request", "web")
    set_amount("s", 600)
    halted = v.round()
    portfolio.guard.clear_halt("test")
    portfolio.guard._halt_flag = False
    calls = v.round()
    check(halted == [] and calls == [], f"{tag} amount lowered under HALT: not chased after it clears ({halted}, {calls})")

    # who waits cannot be read (audit fix-028-hand-close-ledger-seed C1): nothing is opened, closes go out
    LOAD = portfolio.load_json

    def locked(path, **kw):
        if path == portfolio._SIGNAL_GATE_PATH:
            raise PermissionError(13, "locked")
        return LOAD(path, **kw)

    for how in ("locked", "broken", "a list"):
        v = run(one("s", 1.0), {"s": 1.0}, {}, self_ledger)
        v.round()
        if how == "locked":
            portfolio.load_json = locked
        else:
            open("state/signal_gate.json", "w").write("{" if how == "broken" else "[]")
        before = [open(f"state/{n}").read() for n in ("signal_gate.json", "signal_gate_books.json", "signal_gate_amounts.json") if os.path.exists(f"state/{n}")]
        calls = v.round() + v.round()
        after = [open(f"state/{n}").read() for n in ("signal_gate.json", "signal_gate_books.json", "signal_gate_amounts.json") if os.path.exists(f"state/{n}")]
        check(calls == [] and before == after, f"{tag} signal_gate.json {how}: the waiting strategy is not bought, the wait's files stay as they are ({calls}, {before == after})")
        v.held[B] = 1500.0
        if v.book is not None:
            v.book[B] = 1500.0
        # held 1500 against a target of 1000 is no order while it waits: once sold it is not bought back. At most
        # _GATE_UNREAD_MAX_S, for a stop may be among what is held; the entries until it reads
        ahead, clock = [0], time.time
        portfolio.time.time = lambda: clock() + ahead[0]
        calls = v.round()
        ahead[0] = portfolio._GATE_UNREAD_MAX_S - 10
        calls += v.round()
        check(calls == [], f"{tag} …{how}: no close either, up to {portfolio._GATE_UNREAD_MAX_S} s ({calls})")
        ahead[0] = portfolio._GATE_UNREAD_MAX_S + 10
        calls = v.round()
        check(calls == [(B, -500.0, True)], f"{tag} …{how}: past it a close goes out ({calls})")
        v.held[B] = 500.0
        if v.book is not None:
            v.book[B] = 500.0
        calls = v.round()
        said = [(r["symbol"], r["error"][:4], r.get("released")) for r in json.load(open("manager/order_errors.json")) if r.get("kind") == "signal_gate_unread"]
        portfolio.time.time, portfolio.load_json = clock, LOAD
        check(calls == [], f"{tag} …{how}: …an entry does not ({calls})")
        check(said == [("*", "新倉先停", None)], f"{tag} …{how}: one row for the account once closes go ({said})")
    # one round: the waiting strategy's reduce never goes, another strategy's exit goes with the next round
    v = run({"s": (1.0, {}), "n": (0, {"symbol": "ETHUSDT"})}, {"s": 1.0}, {B: 1500.0, "ETHUSDT": 700.0}, self_ledger)
    portfolio.load_json = locked
    seen = [v.round()]
    portfolio.load_json = LOAD
    seen += [v.round(), v.round()]
    check(seen == [[], [("ETHUSDT", -700.0, True)], []], f"{tag} signal_gate.json locked for one round: nothing in it, then the exit of the one that does not wait ({seen})")
    portfolio.load_json = locked
    v.round()
    first = portfolio._signal_gate_unread
    portfolio.load_json = LOAD
    v.round()
    check(first and portfolio._signal_gate_unread is None, f"{tag} …the wait is counted from each time it stops reading")
    v = run(one("s", 1.0), {"s": 1.0}, {}, self_ledger)
    open("state/signal_gate.json", "w").write('{"s": "x", "gone": "y"}')
    calls = v.round()
    check(calls == [] and gate_file() == {"s": 1.0, "gone": None}, f"{tag} one value is not a number: that strategy still waits, from the signal of now ({calls}, {gate_file()})")
    sig("s", -1.0)
    check(v.round() == [(B, -1000.0, False)] and "s" not in gate_file(), f"{tag} …and trades at its next new signal")

# old snapshots' readers only know `gated`: a held row stays gated, a reducing row does not
row = {"side": "short", "size": 500.0}
check(portfolio._wait_reduces(row, {"side": "short", "size": 600.0}) is True, "short 500 vs 600: reduces")
check(portfolio._wait_reduces(row, {"side": "short", "size": 500.0}) is False, "equal: not a reduce")
check(portfolio._wait_reduces(row, {"side": "long", "size": 600.0}) is False, "other side: not a reduce")
check(portfolio._wait_reduces({"side": None, "size": 0.0}, {"side": "short", "size": 600.0}) is False, "flat target: not a reduce")
check(portfolio._wait_reduces(row, None) is False, "nothing held: not a reduce")

print(f"\n{'PASS' if not fails else f'FAIL ({fails})'}")
sys.exit(1 if fails else 0)
