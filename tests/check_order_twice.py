"""An execution that ends while a round is on its way: the round read the book before it was booked, so what it
wanted is already there. One order for one gap, whichever style ran — the reconciler's real chain on the offline
fake exchange (tests/bitunix_fake.py), one process per scenario.

Run: cd blave-agent && .venv/bin/python tests/check_order_twice.py [scenario …]
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import bitunix_fake as fake  # noqa: E402

KEY, SYM, STRATEGY = "offline-fake-key-1", "BTCUSDT", "otwice"
KEY2, ACCT2 = "offline-fake-key-2", "bitunix__a2"
OTHERS = {"ETHUSDT": "otwice_eth", "SOLUSDT": "otwice_sol"}
CHASE, TWAP, CUSTOM = {"type": "chase"}, {"type": "twap", "duration_min": 2}, {"type": "custom", "module": "ot_exec"}
# state/ot_go lets it end; what it fills of the order before and after that is state/ot_fill
EXECUTOR = """import json, os, time
def execute(symbol, side, usd, ctx):
    first, then = json.load(open("state/ot_fill"))
    if first:
        ctx.place_slice(min(first, usd))
    while not os.path.exists("state/ot_go"):
        time.sleep(0.02)
    if then == "crash":
        raise ValueError("the executor broke")
    if then:
        ctx.place_slice(min(then, usd - first))
"""


class Chain:
    def __init__(self, mode="ONE_WAY", ledger=True, theirs=0.0, symbols=(SYM,), two=False, join=None):
        self.key, self.venue, self.symbols, self.two = KEY2 if join else KEY, ACCT2 if join else "bitunix", symbols, two or join
        if self.two:
            os.environ["BLAVE_ACCOUNT"] = self.venue
        if join:   # the second account's process, in the first one's workspace
            self.ws = join
            os.environ.update({"BLAVE_AGENT_HOME": join, "BLAVE_AGENT_WORKSPACE": join})
            os.chdir(join)
            return self.start(ledger)
        self.ws = os.path.realpath(tempfile.mkdtemp(prefix="otwice-"))
        for d in ("lib", "manager"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(self.ws, d), ignore=shutil.ignore_patterns("__pycache__"))
        for d in (f"strategies/{STRATEGY}", *(f"strategies/{x}" for x in OTHERS.values()), "state", "manager/executors"):
            os.makedirs(os.path.join(self.ws, d))
        for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
            os.environ[k] = self.ws
        os.chdir(self.ws)
        open("manager/executors/ot_exec.py", "w").write(EXECUTOR)
        open(".env", "w").write(f"BITUNIX_API_KEY={KEY}\nBITUNIX_SECRET_KEY=offline-fake-secret\n" + two * (
            f"BITUNIX__A2_API_KEY={KEY2}\nBITUNIX__A2_SECRET_KEY=offline-fake-secret\n"))
        self.sx = os.path.join(self.ws, "exchange.json")
        fake.new_state(self.sx, accounts={k: {"uid": n, "mode": mode, "available": 100000} for n, k in enumerate((KEY, KEY2), 1)},
                       limit_fill_reads=1)
        fake.update(self.sx, lambda st: st.update(symbols=list(symbols)))
        if theirs:
            fake.manual(self.sx, KEY, "BUY" if theirs > 0 else "SELL", abs(theirs))
        self.start(ledger)

    def start(self, ledger):
        self.sx = os.path.join(self.ws, "exchange.json")
        fake.install(self.sx)

        def no_net(*a, **k):
            raise OSError("network is off in this test")
        socket.socket.connect = no_net
        self.off = 0.0
        real, mono = time.time, time.monotonic
        time.time = lambda: real() + self.off
        time.monotonic = lambda: mono() + self.off
        sys.path.insert(0, self.ws)
        from lib import execute, portfolio, venue_wiring
        assert os.path.realpath(execute.__file__).startswith(self.ws + os.sep)

        class Clock(portfolio.datetime):
            @classmethod
            def utcnow(cls):
                return cls.utcfromtimestamp(time.time())
        portfolio.datetime = Clock
        self.ex, self.pf, self.ledger = execute, portfolio, ledger
        if hasattr(portfolio, "_last_logged"):   # read off the file's own time, which is not on this clock
            last, append = [0.0], portfolio._append_reconciler_log

            def logged(*a, **k):
                last[0] = time.time()
                return append(*a, **k)
            portfolio._append_reconciler_log, portfolio._last_logged = logged, lambda: last[0]
        venue_wiring._binance_mark = lambda sym: fake.read(self.sx)["mark"]
        fake.speed_up(execute)
        self.notes = []
        from lib import events
        events._appender = lambda ev_type, payload=None, ts=None: 1
        execute._notify_fn = portfolio._notify_best_effort = lambda m: self.notes.append(str(m))
        import importlib
        self.rec = importlib.import_module("manager.reconciler")
        self.rec._raw_send = execute._notify_fn
        self.out = []
        self.set_target(0)
        for _ in range(3):
            self.round()

    def set_target(self, usd, style=None):
        names = {{SYM: STRATEGY, **OTHERS}[x]: x for x in self.symbols}
        cfg = {"amounts": {n: abs(usd) or 600 for n in names}, "exchanges": {n: "bitunix" for n in names},
               "execution_default": style or {"type": "market"}}
        if not self.ledger:
            cfg["self_ledger"] = False
        if self.two:
            cfg["allocations"] = {STRATEGY: {"bitunix": abs(usd) or 600, ACCT2: abs(usd) or 600}}
        json.dump(cfg, open("manager/portfolio_config.json", "w"))
        for n, x in names.items():
            self.ex.save_state(n, {"symbol": x, "position": 0 if not usd else 1 if usd > 0 else -1,
                                          "market": "swap", "updated_at": int(time.time())})
        self.rec._min_order_gate.clear()

    def round(self, before_orders=None, later=6, at_place=None):
        """One round; `before_orders` runs once after the positions and the book were read, before any order; `at_place` once
        when the first order is on its way out."""
        gate, todo, placing = self.rec._symbol_threshold, [before_orders], [at_place]

        def place(symbol, signed_diff, asset_spec=None, **kw):
            if placing[0]:
                placing.pop(0)()
                placing.append(None)
            return self.rec.place_order(symbol, signed_diff, asset_spec, **kw)

        def hooked(symbol, reduce_only=False):
            if todo[0]:
                todo.pop(0)()
                todo.append(None)
            return gate(symbol, reduce_only)

        def close(symbol):
            hooked(symbol, True)
            return gate.close(symbol)
        hooked.flat, hooked.close = gate.flat, close
        self.off += later     # a poll later: a read is believed on the second look
        try:
            return self.pf.reconcile(get_positions_fn=self.rec._get_positions_guarded, place_order_fn=place,
                                     threshold=hooked, send_telegram_fn=self.ex._notify_fn) or []
        except self.rec.ReadSkipped as e:
            self.notes.append(f"round skipped: {e}")
            return []

    def wait(self, timeout=40):
        end = time.perf_counter() + timeout
        while any(r["thread"].is_alive() for r in list(self.ex._inflight.values())) and time.perf_counter() < end:
            for r in list(self.ex._inflight.values()):
                r["thread"].join(0.05)

    def settle(self, rounds=3):
        for _ in range(rounds):
            self.round()
            self.wait()

    def net(self, sym=SYM, key=None):
        return round(fake.net_qty(self.sx, key or self.key, sym), 6)

    def book(self, sym=SYM):
        r = self.pf.ledger_book(self.venue).get(sym) or {}
        return round(float(r.get("qty") or 0), 6)

    def running(self):
        return any(r["thread"].is_alive() for r in self.ex._inflight.values())

    def kicked(self):
        """Whether a round was asked for since the last look."""
        try:
            os.remove(self.ex._KICK_PATH)
            return True
        except FileNotFoundError:
            return False

    def fills(self, first, then):
        """What the custom executor fills at once and when it is let go; it waits again."""
        json.dump([first, then], open("state/ot_fill", "w"))
        if os.path.exists("state/ot_go"):
            os.remove("state/ot_go")

    def let_go(self, timeout=40):
        self.check(self.running(), "(it was still running)")
        open("state/ot_go", "w").close()
        self.wait(timeout)

    def check(self, cond, msg, detail=None):
        self.out.append((bool(cond), msg, None if cond else repr(detail)))


def overlap(c, style, now, late=False):
    """The target moves; the execution it starts ends inside the next round (`late`: as its order is on its way out).
    → net after that round, and settled."""
    c.set_target(now, style)
    fake.update(c.sx, lambda st: st.update(limit_fill_reads=None))   # a chase rests until then
    c.round()

    def ends():
        fake.update(c.sx, lambda st: st.update(limit_fill_reads=1))
        c.check(c.running(), "(it was still running)")
        c.wait()
    c.round(None if late else ends, later=0, at_place=ends if late else None)
    c.wait()
    at = c.net()
    c.settle()
    return at, c.net()


def entry(style, mode="ONE_WAY", ledger=True, theirs=0.0, late=False, symbols=(SYM,)):
    def go():
        c = Chain(mode, ledger, theirs, symbols)
        at, end = overlap(c, style, 600, late)
        want = round(0.01 + theirs, 6)
        c.check((at, end) == (want, want), "600 wanted at 60,000: 0.01, never more", (at, end, c.book(), c.notes[-6:]))
        for x in symbols:
            c.check(c.book(x) == 0.01 and (x == SYM or c.net(x) == 0.01), f"{x}: 0.01 on the book", (c.net(x), c.book(x)))
        return c.out, c.ws
    return go


def leaving(style, now, mode="ONE_WAY", ledger=True, theirs=0.0, want=0.0):
    """Long 0.01 of Blave's, then `now`; `theirs` = the user's own position on the account."""
    def go():
        c = Chain(mode, ledger, theirs)
        c.set_target(600)
        c.settle(2)
        c.check(c.net() == round(0.01 + theirs, 6), "(long 0.01 on top of theirs)", (c.net(), c.notes[-4:]))
        at, end = overlap(c, style, now)
        if want is not None:
            # a flip closes first: flat until the next round opens the other side
            c.check(round(at - theirs, 6) in (want, 0.0 if want < 0 else want) and end == round(want + theirs, 6),
                    f"Blave's part {want}, the user's {theirs} untouched",
                    (at, end, c.book(), c.notes[-6:]))
        return c.out, c.ws
    return go


def let_down():
    """The execution breaks after a fill, inside a round."""
    c = Chain()
    c.fills(300, "crash")
    c.set_target(600, CUSTOM)
    c.round()
    c.round(c.let_go, later=0)
    c.check((c.net(), c.kicked()) == (0.005, True), "the round leaves the rest to the next one, and asks for it", c.net())
    c.fills(0, 600)
    open("state/ot_go", "w").close()
    c.settle()
    c.check((c.net(), c.book()) == (0.01, 0.01), "the rest of it once: 0.01", (c.net(), c.book()))
    return c.out, c.ws


def wedged():
    """An execution that would not stop was given up on; it ends, with a fill, while a later round is on its way."""
    c = Chain()
    c.set_target(600)
    c.settle(2)
    c.fills(300, 0)
    c.set_target(1200, CUSTOM)
    c.round()
    end = time.perf_counter() + 20
    while c.net() < 0.015 and time.perf_counter() < end:
        time.sleep(0.05)
    c.set_target(0)
    c.round()
    stuck = c.ex._inflight[SYM]["thread"]
    c.round(later=c.ex._REDUCE_ESCAPE_S + 60)
    c.check(stuck.is_alive() and c.net() == 0.005 and c.book() == 0.0, "(it was given up on, the book's 0.01 closed)",
            (c.net(), c.book()))
    c.set_target(600)

    def ends():
        open("state/ot_go", "w").close()
        stuck.join(20)
    c.round(ends)
    c.check((c.net(), c.book()) == (0.005, 0.005), "nothing on top of what it had filled", (c.net(), c.book()))
    c.settle()
    c.check((c.net(), c.book()) == (0.01, 0.01), "0.01 in the end", (c.net(), c.book()))
    return c.out, c.ws


def no_record():
    """An execution whose own clean-up never ran."""
    c = Chain()
    reap, c.ex._reap_own = c.ex._reap_own, lambda *a: None
    at, end = overlap(c, CHASE, 600)
    c.ex._reap_own = reap
    c.check((at, end) == (0.01, 0.01), "0.01, never more", (at, end))
    return c.out, c.ws


def exit_while_growing():
    """The signal goes flat while a buy is running, and that buy ends inside the round: the close is not kept waiting."""
    c = Chain()
    c.set_target(600)
    c.settle(2)
    c.fills(0, 600)
    c.set_target(1200, CUSTOM)
    c.round()
    c.set_target(0, CUSTOM)
    c.fills(0, 600)

    def ends():
        c.let_go()
        c.check(c.net() == 0.02, "(the buy filled)", c.net())
        c.set_target(0)
    c.round(ends)
    c.check(c.net() == 0.01, "what the round knew of is sold in it", c.net())
    c.settle()
    c.check((c.net(), c.book()) == (0.0, 0.0), "…and the rest in the next", (c.net(), c.book()))
    return c.out, c.ws


def nothing_filled():
    """Ends that filled nothing: one more round each, and none that asks for the next by itself."""
    c = Chain()
    c.fills(0, 0)
    c.set_target(600, CUSTOM)
    c.round()
    c.kicked()
    c.round(c.let_go, later=0)
    c.check(not c.running() and c.kicked(), "the round leaves it, and asks for one more")
    c.fills(0, 0)
    c.round()
    c.check(c.running(), "…which starts it again")
    c.let_go()
    c.check(not c.kicked() and c.net() == 0, "…and its end, outside a round, asks for none")
    return c.out, c.ws


def in_a_row():
    """Every execution fills a quarter and ends inside a round: the position still gets there."""
    c = Chain()
    c.set_target(1200, CUSTOM)
    seen = []
    for _ in range(8):
        c.fills(0, 300)
        c.round(c.let_go if c.running() else None, later=0)
        seen.append(c.net())
    c.check(seen == [0, 0.005, 0.005, 0.01, 0.01, 0.015, 0.015, 0.02], "a quarter every other round", seen)
    c.fills(0, 300)
    c.round()
    c.check((c.net(), c.book(), c.running()) == (0.02, 0.02, False), "0.02 and no further", (c.net(), c.book()))
    return c.out, c.ws


def no_answer(style):
    """A close whose order nobody answers for ends inside a round: a whole close too waits for the round that knows of it."""
    def go():
        import requests
        c = Chain(theirs=0.02)
        c.set_target(600)
        c.settle(2)
        c.fills(0, 600)
        fake.update(c.sx, lambda st: st.update(limit_fill_reads=None))   # a chase rests until then
        c.set_target(0, style)
        c.round()
        send, deaf, sold = requests.adapters.HTTPAdapter.send, [False], []

        def answers(adapter, req, **kw):   # the exchange does what it is asked, only its answer is lost
            r = send(adapter, req, **kw)
            if deaf[0] and ("/trade/get_" in req.url or req.url.endswith("/place_order")):
                raise requests.ConnectionError("no answer")
            return r
        requests.adapters.HTTPAdapter.send = answers

        def ends():
            deaf[0] = True
            fake.update(c.sx, lambda st: st.update(limit_fill_reads=1))
            c.let_go(90)
            deaf[0] = False
            c.check(not c.running(), "(it ended)")
            sold.append(c.net())
        c.round(ends, later=0)   # no time passes: a chase's window is still open
        # in slices the first one's answer may be the one lost: the second is not sent then
        c.check(sold[0] in ((0.02, 0.025) if style == TWAP else (0.02,)), "(what it sent was filled)", sold)
        c.check(c.net() == sold[0], "the round sends nothing on top", (c.net(), sold, c.book(), c.notes[-4:]))
        c.settle()
        c.check((c.net(), c.book()) == (0.02, 0.0), "Blave's 0.01 is sold once and off the book, the user's 0.02 stay", (c.net(), c.book()))
        return c.out, c.ws
    return go


def accounts():
    """Two accounts of one exchange, a process each: the second one buys while the first one's execution ends."""
    c = Chain(two=True)
    c.set_target(600, CHASE)
    fake.update(c.sx, lambda st: st.update(limit_fill_reads=None))
    c.round()
    got = []

    def ends():
        fake.update(c.sx, lambda st: st.update(limit_fill_reads=1))
        c.wait()
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--second", c.ws], capture_output=True, text=True, timeout=120)
        got.append(c.net(key=KEY2) or (r.stdout + r.stderr)[-1500:])
    c.round(ends, later=0)
    c.check(got == [0.01], "the second account's 0.01 is bought in its own two rounds", got)
    c.settle()
    c.check((c.net(), c.net(key=KEY2)) == (0.01, 0.01), "0.01 each, never more", (c.net(), c.net(key=KEY2)))
    return c.out, c.ws


def second(ws):
    c = Chain(join=ws)
    c.set_target(600, CHASE)
    c.settle(2)
    print(c.net(), c.book(), c.notes[-6:])


SCENARIOS = {"entry_crash": let_down, "entry_wedged": wedged, "entry_nothing_filled": nothing_filled, "entry_in_a_row": in_a_row,
             "exit_no_answer": no_answer(CUSTOM), "accounts": accounts,
             "entry_no_record": no_record, "exit_while_growing": exit_while_growing,
             "entry_symbols": entry(CHASE, symbols=(SYM, *OTHERS)), "entry_symbols_late": entry(CHASE, symbols=(SYM, *OTHERS), late=True)}
for n, s in (("chase", CHASE), ("twap", TWAP)):
    SCENARIOS.update({
        f"entry_{n}": entry(s), f"entry_{n}_hedge": entry(s, "HEDGE"), f"entry_{n}_account": entry(s, ledger=False),
        f"entry_{n}_late": entry(s, late=True),
        f"entry_{n}_against": entry(s, theirs=-0.02), f"entry_{n}_against_hedge": entry(s, "HEDGE", theirs=-0.02),
        f"exit_{n}": leaving(s, 0), f"exit_{n}_theirs": leaving(s, 0, theirs=0.02),
        f"exit_{n}_theirs_hedge": leaving(s, 0, "HEDGE", theirs=0.02),
        f"exit_{n}_account": leaving(s, 0, ledger=False), f"exit_{n}_no_answer": no_answer(s),
        f"grow_{n}": leaving(s, 1200, want=0.02), f"shrink_{n}": leaving(s, 300, want=0.005),
        f"shrink_{n}_theirs": leaving(s, 300, theirs=0.02, want=0.005),
        f"flip_{n}": leaving(s, -600, want=-0.01), f"flip_{n}_hedge": leaving(s, -600, "HEDGE", want=-0.01),
    })


def main():
    if sys.argv[1:2] == ["--second"]:
        return second(*sys.argv[2:])
    if len(sys.argv) == 3 and sys.argv[1] == "--scenario":
        out, ws = SCENARIOS[sys.argv[2]]()
        os.chdir(ROOT)
        shutil.rmtree(ws, ignore_errors=True)
        print("RESULT " + json.dumps(out))
        return 0
    env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_SECRET_KEY"))}
    fails = 0
    for name in [a for a in sys.argv[1:] if a in SCENARIOS] or list(SCENARIOS):
        r = subprocess.run([sys.executable, os.path.abspath(sys.argv[0]), "--scenario", name], env=env, cwd=ROOT,
                           capture_output=True, text=True, timeout=300)
        res = [json.loads(x[7:]) for x in r.stdout.splitlines() if x.startswith("RESULT ")]
        if not res:
            print(f"FAIL {name}: no result\n{(r.stdout + r.stderr)[-2500:]}")
            fails += 1
        for good, msg, detail in res[-1] if res else []:
            print(("ok   " if good else "FAIL ") + f"{name}: {msg}" + ("" if good else f"  {detail}"), flush=True)
            fails += 0 if good else 1
    print("\nall ok" if not fails else f"\n{fails} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
