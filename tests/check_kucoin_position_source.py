"""部位來源 (venue-onboarding §3 / §6) on KuCoin: lib.portfolio.reconcile's full path — manager/reconciler, lib.execute,
lib.venue_wiring and the real kucoin libs — against the offline fake (tests/kucoin_fake.py). No network. The fake answers
in the shapes of KuCoin's docs: none of it is a reply a real key gave.

  hedge       a hedge account: the user's long and short on the same symbol are never touched
  one_way     a one-way account: Blave's short comes off the user's long and goes back on it
  user_close  the user closes Blave's position in the app; the target goes flat: nothing is sold, no short opens
  flip        long → short: no order error, the short is there, the long is gone
  account     another account bound: HALT, no order, the book reset; resumed, its own position is not sold

A settlement date does not apply: KuCoin's USDT perpetuals have none (the funding settlement is in check_kucoin_lib).

Run: cd blave-agent && .venv/bin/python tests/check_kucoin_position_source.py
"""
import importlib
import json
import os
import shutil
import socket
import sys
import tempfile
import time

os.environ["BLAVE_AGENT_LOCAL"] = "1"

import coinw_chain  # noqa: E402
import kucoin_fake as fake  # noqa: E402

K1, K2, SECRET, PHRASE = coinw_chain.K1, coinw_chain.K2, coinw_chain.SECRET, "offline-fake-phrase"
SYM, V, LOT, ORDERS = "BTCUSDT", "XBTUSDTM", 0.001, "/api/v1/orders"


class Chain(coinw_chain.Chain):
    """coinw_chain's rounds, its clock and its checks, on KuCoin."""

    def __init__(self, name, **account):
        self.sym = SYM
        self.ws = os.path.realpath(tempfile.mkdtemp(prefix=f"kucoin-{name}-"))
        skip = shutil.ignore_patterns("__pycache__")
        for d in ("lib", "manager"):
            shutil.copytree(os.path.join(coinw_chain.ROOT, d), os.path.join(self.ws, d), ignore=skip)
        for d in (f"strategies/{coinw_chain.STRATEGY}", "state"):
            os.makedirs(os.path.join(self.ws, d))
        for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
            os.environ[k] = self.ws
        os.chdir(self.ws)
        self.bind(K1)
        self.sx = os.path.join(self.ws, "exchange.json")
        fake.new_state(self.sx, {k: {"uid": u, "secret": SECRET, "passphrase": PHRASE, **account} for k, u in ((K1, 111), (K2, 222))})
        fake.install(self.sx)

        def no_net(*a, **k):
            raise OSError("network is off in this test")
        socket.socket.connect = no_net
        self.off = 0.0
        real, nap = time.time, time.sleep
        time.time = lambda: real() + self.off
        time.monotonic = lambda: real() + self.off

        def sleep(s):
            self.off += max(0.0, s)
            nap(0.001)
        time.sleep = sleep
        sys.path.insert(0, self.ws)
        from lib import venue_traits
        venue_traits.TRAITS["kucoin"]["verified_modes"] = ("cross", "isolated")   # this process only
        from lib import account_kucoin, events, execute, guard, order_kucoin, portfolio, stock_perps, venue_wiring
        for m in (account_kucoin, order_kucoin, execute, portfolio, venue_wiring, guard):
            assert os.path.realpath(m.__file__).startswith(self.ws + os.sep), m.__file__

        class Clock(portfolio.datetime):   # the book's timestamps on the same clock
            @classmethod
            def utcnow(cls):
                return cls.utcfromtimestamp(time.time())
        portfolio.datetime = Clock
        self.ex, self.guard, self.pf = execute, guard, portfolio
        venue_wiring._binance_mark = lambda sym: fake.read(self.sx)["marks"].get({"BTCUSDT": V}.get(sym))
        stock_perps.binance_class = lambda sym: "COIN"
        execute._CHASE_TIMEOUT_S, execute._CHASE_POLL_S = 6.0, 0.2
        self.notes, self.out = [], []
        self.note = lambda m: self.notes.append(str(m))
        events._appender = lambda ev_type, payload=None, ts=None: 1
        execute._notify_fn = portfolio._notify_best_effort = self.note
        self.rec = importlib.import_module("manager.reconciler")
        self.rec._raw_send = self.note
        self.set_target(0)
        for _ in range(3):
            self.round()
        self.check(os.path.exists("manager/ledger_seed.json"), "(the book's baseline is written on the bare account)")

    def bind(self, key):
        with open(".env", "w") as f:
            f.write(f"KUCOIN_API_KEY={key}\nKUCOIN_SECRET_KEY={SECRET}\nKUCOIN_PASSPHRASE={PHRASE}\n")

    def set_target(self, usd):
        with open("manager/portfolio_config.json", "w") as f:
            json.dump({"amounts": {coinw_chain.STRATEGY: abs(usd) or 120}, "exchanges": {coinw_chain.STRATEGY: "kucoin"}}, f)
        self.ex.save_state(coinw_chain.STRATEGY, {"symbol": self.sym, "position": (usd > 0) - (usd < 0), "market": "swap",
                                                  "updated_at": int(time.time())})
        self.rec._min_order_gate.clear()

    def legs(self, key=K1):
        return {x["side"]: x["qty"] for x in fake.read(self.sx)["accounts"][key]["positions"] if x["symbol"] == V and x["qty"]}

    def book(self):
        """Contracts in Blave's book, signed."""
        return round(float((self.pf.ledger_book("kucoin").get(self.sym) or {}).get("qty") or 0) / LOT, 6)

    def sent(self):
        return fake.sent(self.sx)

    def closes(self):
        return [r for r in fake.sent(self.sx, "POST", ORDERS) if r["body"].get("reduceOnly")]


def hedge():
    c = Chain("hedge", hedge=1)
    fake.manual(c.sx, K1, V, 7, side="LONG", lev=5)
    fake.manual(c.sx, K1, V, -4, side="SHORT", lev=5)
    c.settle()
    c.check(c.legs() == {"LONG": 7, "SHORT": -4} and not c.sent(), "a flat target leaves both alone", c.legs())
    for usd, legs, book in ((120, {"LONG": 9, "SHORT": -4}, 2), (0, {"LONG": 7, "SHORT": -4}, 0),
                            (-120, {"LONG": 7, "SHORT": -6}, -2), (0, {"LONG": 7, "SHORT": -4}, 0)):
        c.set_target(usd)
        c.settle()
        c.check(c.legs() == legs and c.book() == book, f"target {usd}: only Blave's own 2 come and go", (c.legs(), c.book()))
    c.check(not c.errors(), "no order error", c.errors())
    return c.out, c.ws


def one_way():
    c = Chain("one-way")
    fake.manual(c.sx, K1, V, 7, lev=5)
    c.settle()
    c.check(c.legs() == {"BOTH": 7} and not c.sent(), "a flat target leaves it alone", c.legs())
    for usd, held, book in ((120, 9, 2), (0, 7, 0), (-120, 5, -2), (0, 7, 0)):
        c.set_target(usd)
        was, giving_back = c.legs(), book > c.book() and c.book() < 0
        c.settle(1)
        if giving_back:
            c.check(c.legs() == was, f"target {usd}: a short netted into the user's long waits for a second read", c.legs())
        c.off += c.pf._ACCOUNT_SHORT_MIN_S
        c.settle()
        c.check(c.legs() == {"BOTH": held} and c.book() == book, f"target {usd}: the user's 7 and Blave's {book}", (c.legs(), c.book()))
    c.check(not c.errors(), "no order error", c.errors())
    return c.out, c.ws


def user_close():
    c = Chain("user-close")
    c.set_target(120)
    c.settle()
    c.check(c.legs() == {"BOTH": 2} and c.book() == 2, "Blave holds 2", (c.legs(), c.book()))
    fake.manual(c.sx, K1, V, -2)
    n = len(c.sent())
    c.set_target(0)
    for _ in range(30):   # an account that reads empty is asked for longer than one short read
        c.off += 9
        c.settle(1)
    c.check(c.legs() == {} and len(c.sent()) == n, "nothing sold, no short opened", (c.legs(), c.sent()[n:]))
    c.check(c.book() == 0, "the book follows the account", c.book())
    return c.out, c.ws


def flip():
    c = Chain("flip")
    c.set_target(120)
    c.settle()
    c.set_target(-120)
    c.settle()
    c.check(c.legs() == {"BOTH": -2} and c.book() == -2, "the flip lands on short 2, the long is gone", (c.legs(), c.book()))
    c.check(len(c.closes()) == 1 and not c.errors(), "one close, no order error", (c.closes(), c.errors()))
    return c.out, c.ws


def account():
    c = Chain("account")
    c.set_target(120)
    c.settle()
    c.rec._key_fp = None   # a reconciler restart: its first round reads the account id again
    c.round()
    fake.manual(c.sx, K2, V, 20, lev=5)
    c.bind(K2)
    n = len(c.sent())
    c.round()
    c.check(c.guard.halted() and len(c.sent()) == n and c.book() == 0, "another account: HALT, no order, the book reset",
            (c.guard.halted(), c.sent()[n:], c.book()))
    c.guard.clear_halt("test")
    c.settle()
    c.check(c.legs(K2) == {"BOTH": 22} and c.legs() == {"BOTH": 2}, "resumed: 2 on top there, the old account untouched",
            (c.legs(K2), c.legs()))
    c.set_target(0)
    c.settle()
    c.check(c.legs(K2) == {"BOTH": 20}, "flat: its own 20 never sold", c.legs(K2))
    return c.out, c.ws


if __name__ == "__main__":
    sys.exit(coinw_chain.main(__file__, {"hedge": hedge, "one_way": one_way, "user_close": user_close, "flip": flip, "account": account}))
