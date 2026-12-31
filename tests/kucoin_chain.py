"""The reconciler's real chain on tests/kucoin_fake.py (tests/coinw_chain.py's, for KuCoin): a scratch workspace with copies of lib/ and manager/, the venue's
gate open for this process only, a clock that sleeps by moving forward. One scenario per process: run by coinw_chain.main."""
import json
import os
import shutil
import socket
import sys
import tempfile
import time

from coinw_chain import ROOT, main  # noqa: F401
import kucoin_fake as fake

K, SECRET, PHRASE = "offline-fake-key-1", "offline-fake-secret", "offline-fake-phrase"
ORDERS, STRATEGY = "/api/v1/orders", "kctest"


class Chain:
    def __init__(self, name, sym="ETHUSDT", **account):
        self.sym, self.v = sym, sym + "M"
        self.lot = fake.CONTRACTS[self.v][0]
        self.ws = os.path.realpath(tempfile.mkdtemp(prefix=f"kucoin-{name}-"))
        for d in ("lib", "manager"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(self.ws, d), ignore=shutil.ignore_patterns("__pycache__"))
        for d in (f"strategies/{STRATEGY}", "state"):
            os.makedirs(os.path.join(self.ws, d))
        for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
            os.environ[k] = self.ws
        os.environ["BLAVE_AGENT_LOCAL"] = "1"
        os.chdir(self.ws)
        self.env = {"KUCOIN_API_KEY": K, "KUCOIN_SECRET_KEY": SECRET, "KUCOIN_PASSPHRASE": PHRASE}
        with open(".env", "w") as f:
            f.write("".join(f"{k}={v}\n" for k, v in self.env.items()))
        self.sx = os.path.join(self.ws, "exchange.json")
        fake.new_state(self.sx, {K: {"uid": 165000215, "secret": SECRET, "passphrase": PHRASE, "equity": 100000, **account}})
        fake.install(self.sx)

        def no_net(*a, **k):
            raise OSError("network is off in this test")
        socket.socket.connect = no_net
        self.off = 0.0
        real, nap = time.time, time.sleep
        time.time = time.monotonic = lambda: real() + self.off
        self.at_sleep = None   # called at every sleep

        def sleep(s):
            self.off += max(0.0, s)
            nap(0.001)
            if self.at_sleep:
                self.at_sleep()
        time.sleep = sleep
        sys.path.insert(0, self.ws)
        from lib import venue_traits
        venue_traits.TRAITS["kucoin"]["verified_modes"] = ("cross", "isolated")
        from lib import account_kucoin, events, execute, guard, order_kucoin, portfolio, unconfirmed, venue_wiring
        for m in (account_kucoin, order_kucoin, execute, portfolio, venue_wiring, guard):
            assert os.path.realpath(m.__file__).startswith(self.ws + os.sep), m.__file__

        class Clock(portfolio.datetime):   # the book's timestamps on the same clock
            @classmethod
            def utcnow(cls):
                return cls.utcfromtimestamp(time.time())
        portfolio.datetime = Clock
        self.acct, self.order, self.ex, self.guard = account_kucoin, order_kucoin, execute, guard
        self.pf, self.un, self.vw = portfolio, unconfirmed, venue_wiring
        venue_wiring._binance_mark = lambda sym: fake.read(self.sx)["marks"].get(sym + "M")
        self.notes = []
        note = self.note = lambda m: self.notes.append(str(m))
        events._appender = lambda ev_type, payload=None, ts=None: 1
        execute._notify_fn = portfolio._notify_best_effort = note
        import importlib
        self.rec = importlib.import_module("manager.reconciler")
        self.rec._raw_send = note
        self.out = []
        self.set_target(0)
        for _ in range(3):
            self.round()
        self.check(os.path.exists("manager/ledger_seed.json"), "(the book's baseline is written on the bare account)")

    def check(self, cond, msg, detail=None):
        self.out.append((bool(cond), msg, None if cond else repr(detail)))

    def set_target(self, n, listed=True, style=None, **more):
        """The strategy wants n contracts, one of its own for each of `more` ({symbol: usd}) too. listed False: none is in the allocation."""
        names = {STRATEGY: (self.sym, self.usd(n)), **{f"{STRATEGY}_{s.lower()}": (s, usd) for s, usd in more.items()}}
        with open("manager/portfolio_config.json", "w") as f:
            json.dump({"amounts": {k: abs(usd) or 120 for k, (_, usd) in names.items() if listed}, "exchanges": {k: "kucoin" for k in names if listed},
                       **({"execution_default": style} if style else {})}, f)
        for k, (sym, usd) in names.items():
            os.makedirs(f"strategies/{k}", exist_ok=True)
            self.ex.save_state(k, {"symbol": sym, "position": (usd > 0) - (usd < 0), "market": "swap", "updated_at": int(time.time())})
        self.rec._min_order_gate.clear()

    def usd(self, n):
        return n * self.lot * fake.read(self.sx)["marks"][self.v]

    def round(self):
        try:
            return self.pf.reconcile(get_positions_fn=self.rec._get_positions_guarded, place_order_fn=self.rec.place_order,
                                     threshold=self.rec._symbol_threshold, send_telegram_fn=self.note) or []
        except self.rec.ReadSkipped:
            return []

    def settle(self, rounds=4):
        for _ in range(rounds):
            self.round()
            end = time.perf_counter() + 40
            while any(r["thread"].is_alive() for r in self.ex._inflight.values()) and time.perf_counter() < end:
                for r in list(self.ex._inflight.values()):
                    r["thread"].join(0.05)
            self.off += 1

    def held(self):
        return fake.held(self.sx, K, self.v)

    def book(self):
        """Contracts in Blave's book, signed."""
        return round(float((self.pf.ledger_book("kucoin").get(self.sym) or {}).get("qty") or 0) / self.lot, 6)

    def closes(self):
        """What each close sent asked for, contracts."""
        return [r["body"]["size"] for r in fake.sent(self.sx, "POST", ORDERS) if r["body"].get("reduceOnly") and not r["body"].get("stop")]

    def stops(self):
        return [o["size"] for o in fake.read(self.sx)["accounts"][K]["orders"] if o["stop"] and o["status"] == "open"]

    def state(self, **kw):
        fake.update(self.sx, lambda st: st.update(**kw))

    def errors(self):
        return json.load(open("manager/order_errors.json")) if os.path.exists("manager/order_errors.json") else []
