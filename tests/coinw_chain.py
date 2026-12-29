"""The reconciler's real chain on tests/coinw_fake.py, for the coinw tests: a scratch workspace holding copies of
lib/ and manager/, loaded the way a machine loads them, the venue's gate opened for this process only and a clock that
sleeps by moving forward. One scenario per process: the reconciler and the book keep per-process state."""
import concurrent.futures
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
import _own_tmp  # noqa: E402
import coinw_fake as fake  # noqa: E402

_own_tmp.use()   # a workspace a scenario

K1, K2, SECRET = "offline-fake-key-1", "offline-fake-key-2", "offline-fake-secret"
SYM, STRATEGY = "BTCUSDT", "cwtest"
CLOSE, OPEN = "/v1/perpum/positions", "/v1/perpum/order"


class Chain:
    def __init__(self, name, sym=SYM, **account):
        self.sym, self.coin = sym, sym[:-4]
        self.ws = os.path.realpath(tempfile.mkdtemp(prefix=f"coinw-{name}-"))
        skip = shutil.ignore_patterns("__pycache__")
        shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(self.ws, "lib"), ignore=skip)
        shutil.copytree(os.path.join(ROOT, "manager"), os.path.join(self.ws, "manager"), ignore=skip)
        for d in (f"strategies/{STRATEGY}", "state"):
            os.makedirs(os.path.join(self.ws, d))
        for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
            os.environ[k] = self.ws
        os.chdir(self.ws)
        self.bind(K1)
        self.sx = os.path.join(self.ws, "exchange.json")
        account.setdefault("model", int(os.environ.get("COINW_MODEL", 1)))   # 0 = the account is in isolated margin
        fake.new_state(self.sx, accounts={k: {"uid": u, "secret": SECRET, **account} for k, u in ((K1, 111), (K2, 222))})
        fake.install(self.sx)

        def no_net(*a, **k):
            raise OSError("network is off in this test")
        socket.socket.connect = no_net
        self.off = 0.0
        real = time.time
        time.time = lambda: real() + self.off
        time.monotonic = lambda: real() + self.off
        nap = time.sleep

        def sleep(s):
            self.off += max(0.0, s)
            nap(0.001)
        time.sleep = sleep
        sys.path.insert(0, self.ws)
        from lib import venue_traits
        venue_traits.TRAITS["coinw"]["verified_modes"] = ("cross", "isolated")
        from lib import account_coinw, execute, guard, order_coinw, portfolio, unconfirmed, venue_wiring
        for m in (account_coinw, order_coinw, execute, portfolio, venue_wiring, guard):
            assert os.path.realpath(m.__file__).startswith(self.ws + os.sep), m.__file__

        class Clock(portfolio.datetime):   # the book's timestamps on the same clock
            @classmethod
            def utcnow(cls):
                return cls.utcfromtimestamp(time.time())
        portfolio.datetime = Clock
        self.acct, self.order, self.ex, self.guard = account_coinw, order_coinw, execute, guard
        self.pf, self.un, self.vw = portfolio, unconfirmed, venue_wiring
        venue_wiring._binance_mark = lambda sym: fake.read(self.sx)["marks"].get(sym[:-4])
        fake.speed_up(execute)
        self.notes = []
        note = lambda m: self.notes.append(str(m))   # noqa: E731
        from lib import events
        events._appender = lambda ev_type, payload=None, ts=None: 1   # the machine's events channel takes everything
        execute._notify_fn = note
        portfolio._notify_best_effort = note
        import importlib
        self.rec = importlib.import_module("manager.reconciler")
        self.rec._raw_send = note
        self.note = note
        self.out = []
        self.set_target(0)
        for _ in range(3):
            self.round()
        self.check(os.path.exists("manager/ledger_seed.json"), "(the book's baseline is written on the bare account)")

    def bind(self, key):
        self.env = {"COINW_API_KEY": key, "COINW_SECRET_KEY": SECRET}
        with open(".env", "w") as f:
            f.write("".join(f"{k}={v}\n" for k, v in self.env.items()))

    def check(self, cond, msg, detail=None):
        self.out.append((bool(cond), msg, None if cond else repr(detail)))

    def set_target(self, usd, style=None):
        path = "manager/portfolio_config.json"
        cfg = json.load(open(path)) if os.path.exists(path) else {}
        cfg["amounts"], cfg["exchanges"] = {STRATEGY: abs(usd) or 120}, {STRATEGY: "coinw"}
        if style:
            cfg["execution_default"] = style
        with open(path, "w") as f:
            json.dump(cfg, f)
        self.ex.save_state(STRATEGY, {"symbol": self.sym, "position": 0 if not usd else 1 if usd > 0 else -1,
                                      "market": "swap", "updated_at": int(time.time())})
        self.rec._min_order_gate.clear()

    def round(self):
        try:
            return self.pf.reconcile(get_positions_fn=self.rec._get_positions_guarded, place_order_fn=self.rec.place_order,
                                     threshold=self.rec._symbol_threshold, send_telegram_fn=self.note) or []
        except self.rec.ReadSkipped:
            return []

    def wait(self, timeout=40):
        """Until no executor thread runs (real seconds)."""
        end = time.perf_counter() + timeout
        while any(r["thread"].is_alive() for r in self.ex._inflight.values()) and time.perf_counter() < end:
            for r in list(self.ex._inflight.values()):
                r["thread"].join(0.05)

    def settle(self, rounds=4):
        for _ in range(rounds):
            self.round()
            self.wait()
            self.off += 1

    def legs(self, key=K1):
        return {d: n for d in ("long", "short") if (n := fake.leg(self.sx, key, d, self.coin))}

    def book(self):
        """Contracts in Blave's book, signed."""
        return round(float((self.pf.ledger_book("coinw").get(self.sym) or {}).get("qty") or 0) / float(fake.LOTS[self.coin]), 6)

    def sent(self, path=None):
        return fake.sent(self.sx, "POST" if path == OPEN else None, path)

    def errors(self):
        try:
            rows = json.load(open("manager/order_errors.json"))
        except FileNotFoundError:
            return []
        return [e for e in (rows if isinstance(rows, list) else rows.get("errors", [])) if not e.get("kind")]

    def settle_at(self, seconds_from_now):
        fake.update(self.sx, lambda st: st.update(settledAt=int((time.time() + seconds_from_now) * 1000)))
        self.acct._instruments.clear()


def main(path, scenarios, limits=()):
    """Run each scenario(name) in its own process, two at a time; print and count. limits = known limits: not done yet, so red, and counted apart; one that
    turns green has to leave that list."""
    if len(sys.argv) == 3 and sys.argv[1] == "--scenario":
        out, ws = scenarios[sys.argv[2]]()
        os.chdir(ROOT)
        shutil.rmtree(ws, ignore_errors=True)
        print("RESULT " + json.dumps(out))
        return 0
    env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_SECRET_KEY"))}

    def one(name):
        r = subprocess.run([sys.executable, os.path.abspath(path), "--scenario", name], env=env, cwd=ROOT,
                           capture_output=True, text=True, timeout=300)
        lines = [x for x in r.stdout.splitlines() if x.startswith("RESULT ")]
        return name, json.loads(lines[-1][7:]) if lines else None, (r.stdout + r.stderr)[-2500:]

    fails, short = 0, []
    only = [a for a in sys.argv[1:] if a in scenarios] or list(scenarios)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        for name, res, tail in pool.map(one, only):
            if name in limits:
                if res is None or all(good for good, _, _ in res):
                    print(f"FAIL {name}: {'no result' if res is None else 'green: not a known limit any more'}\n{tail if res is None else ''}")
                    fails += 1
                else:
                    print(f"LIMIT {name}: " + "; ".join(msg for good, msg, _ in res if not good))
                    short.append(name)
                continue
            if res is None:
                print(f"FAIL {name}: no result\n{tail}")
                fails += 1
            for good, msg, detail in res or []:
                print(("ok   " if good else "FAIL ") + f"{name}: {msg}" + ("" if good else f"  {detail}"))
                fails += 0 if good else 1
    if short:
        print(f"\n{len(short)} known limits, not done: {' '.join(short)}")
    print("\nall ok" if not fails else f"\n{fails} FAILED")
    return 1 if fails else 0
