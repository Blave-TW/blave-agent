"""部位來源 (venue-onboarding §3 / §6) on CoinW: lib.portfolio.reconcile's full path — manager/reconciler, lib.execute,
lib.venue_wiring and the real coinw libs — against the offline fake (tests/coinw_fake.py). No network.

  manual      a position of the user's on the same symbol, either side, is never touched
  user_close  the user closes Blave's position in the app; the target goes flat: nothing is sold, no short opens
  flip        long → short: no order error, the short is there, the long is gone
  account     another account bound: HALT, no order, the book reset; resumed, its own position is not sold

A settlement date does not apply: CoinW's USDT perpetuals have none (the funding settlement is in check_coinw_exec).

Run: cd blave-agent && .venv/bin/python tests/check_coinw_position_source.py
"""
import sys

from coinw_chain import CLOSE, K1, K2, Chain, fake, main


def manual():
    c = Chain("manual")
    fake.manual(c.sx, K1, "long", 7, lev=5)
    fake.manual(c.sx, K1, "short", 4, lev=5)
    c.settle()
    c.check(c.legs() == {"long": 7, "short": 4} and not c.sent(), "a flat target leaves both alone", c.legs())
    c.set_target(120)
    c.settle()
    c.check(c.legs() == {"long": 9, "short": 4} and c.book() == 2, "Blave buys its 2 on top", (c.legs(), c.book()))
    c.set_target(0)
    c.settle()
    c.check(c.legs() == {"long": 7, "short": 4} and c.book() == 0, "flat again: only Blave's 2 sold", (c.legs(), c.book()))
    c.set_target(-120)
    c.settle()
    c.check(c.legs() == {"long": 7, "short": 6} and c.book() == -2, "short: 2 on top of the user's 4", (c.legs(), c.book()))
    c.set_target(0)
    c.settle()
    c.check(c.legs() == {"long": 7, "short": 4} and c.book() == 0, "flat: only those 2 bought back", (c.legs(), c.book()))
    c.check(not c.errors(), "no order error", c.errors())
    return c.out, c.ws


def user_close():
    c = Chain("user-close")
    c.set_target(120)
    c.settle()
    c.check(c.legs() == {"long": 2} and c.book() == 2, "Blave holds 2", (c.legs(), c.book()))
    fake.manual(c.sx, K1, "long", -2)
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
    c.check(c.legs() == {"short": 2} and c.book() == -2, "the flip lands on short 2, the long is gone", (c.legs(), c.book()))
    c.check(len(c.sent(CLOSE)) == 1 and not c.errors(), "one close, no order error", (c.sent(CLOSE), c.errors()))
    return c.out, c.ws


def account():
    c = Chain("account")
    c.set_target(120)
    c.settle()
    c.rec._key_fp = None   # a reconciler restart: its first round reads the account id again
    c.round()
    fake.manual(c.sx, K2, "long", 20, lev=5)
    c.bind(K2)
    n = len(c.sent())
    c.round()
    c.check(c.guard.halted() and len(c.sent()) == n and c.book() == 0, "another account: HALT, no order, the book reset",
            (c.guard.halted(), c.sent()[n:], c.book()))
    c.guard.clear_halt("test")
    c.settle()
    c.check(c.legs(K2) == {"long": 22} and c.legs() == {"long": 2}, "resumed: 2 on top there, the old account untouched",
            (c.legs(K2), c.legs()))
    c.set_target(0)
    c.settle()
    c.check(c.legs(K2) == {"long": 20}, "flat: its own 20 never sold", c.legs(K2))
    return c.out, c.ws


if __name__ == "__main__":
    sys.exit(main(__file__, {"manual": manual, "user_close": user_close, "flip": flip, "account": account}))
