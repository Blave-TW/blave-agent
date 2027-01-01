"""CoinW: a stop of Blave's that fired is found, and counted for its book, whatever this computer's clock is against
CoinW's (lib/order_coinw._fast). On tests/coinw_fake.py, one scenario per process.

Blave 8 with a stop of 5 (`part`: it fires, 3 are left) or Blave 10 with a stop of 10 (`whole`), the user 10 or none
beside it; then close all, or the strategy leaves.

  t_<fast>_<part|whole>_<user>_<flatten|exit>[_<wait>]
                 the clock `fast` seconds ahead of CoinW's from the start (negative: behind), the stop fires `wait`
                 seconds on: what is left of Blave's is closed, the user's stay, nothing is parked
  unknown        the difference was not measured when the stop was placed: as before — parked, nothing sent
  under          measured as half of what it is: parked, nothing sent
  over           measured as 600 s when there is none: the stop's close is still found and counted
  old_record     a stop on record from before this was kept: as before — parked, nothing sent
  jump_forward   the clock right when the stop was placed, 600 s ahead from then on: as before
  set_back       … 600 s back from then on: the 3 closed, at once or once the clock has caught up; never the user's
  fast_then_right  600 s ahead when the stop was placed, put right after: the same
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coinw_exec_cases as X  # noqa: E402
from coinw_chain import CLOSE, K1, SYM, Chain, fake, main  # noqa: E402


def start(name, mode, user, fast=0, measured=None):
    """with_stop's, and fired_then_short's for `part`; measured: what the clock's difference reads as when the stop is placed."""
    fake.SKEW_S[0] = -fast
    blave = 10 if mode == "whole" else 5
    c = Chain(name)
    if user:
        fake.manual(c.sx, K1, "long", user, lev=5)
    c.set_target(blave * 60)
    c.settle()
    real = c.order.acct.clock_ahead
    if measured is not None:
        c.order.acct.clock_ahead = lambda: measured
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    finally:
        c.order.acct.clock_ahead = real
    c.check(c.legs() == {"long": user + blave} and c.book() == blave, f"(Blave {blave}, the user {user})", (c.legs(), c.book()))
    if mode == "part":
        X.stay(c)
        fake.update(c.sx, lambda st: st.update(no_update=True))
        c.set_target(480)
        X.passes(c, 1) if user else c.settle()
    return c


def shift(c, by):
    """This computer's clock moves by `by` seconds; CoinW's and the monotonic one do not."""
    c.off += by
    fake.SKEW_S[0] -= by
    wall, was = time.time, time.monotonic() - time.time()
    time.monotonic = lambda: wall() + was - by


def kept(c):
    """Is `fast` on any record this workspace holds."""
    for d, _, names in os.walk(os.path.join(c.ws, "state")):
        for n in names:
            try:
                if n.endswith(".json") and '"fast"' in open(os.path.join(d, n)).read():
                    return True
            except OSError:
                pass
    return False


def sent(c):
    return [r["body"].get("closeNum") for r in c.sent(CLOSE)]


def parks(c):
    return [r.get("client_order_id") for r in c.un.load().values()]


def close_all(c):
    c.guard.trip_halt("t", "test")
    from manager import flatten as fl
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    return fl.flatten()


def leave(c):
    c.set_target(0)
    c.settle(3)


def table(fast, mode, user, how, wait=60):
    def f():
        c = start(f"sc-{fast}-{mode}-{user}-{how}-{wait}", mode, user, fast)
        c.off += wait
        X.fire(c)
        left, theirs = (3 if mode == "part" else 0), ({"long": user} if user else {})
        got = close_all(c) if how == "flatten" else leave(c)
        c.check(sent(c) == [left] * bool(left) and c.legs() == theirs and c.book() == 0 and not parks(c) and got in (True, None),
                f"clock {fast:+d} s, the stop fired after {wait} s, {how}: {left} closed, the user's {user} stay, nothing parked",
                (got, sent(c), c.legs(), c.book(), parks(c)))
        c.off += 3700
        c.guard.clear_halt("test") if how == "flatten" else None
        c.set_target(0)
        c.settle(3)
        c.check(sent(c) == [left] * bool(left) and c.legs() == theirs and c.book() == 0 and not parks(c), "  an hour on: the same", (sent(c), c.legs(), c.book(), parks(c)))
        c.check(kept(c) == (fast > 5) or fast == 5, "  `fast` is on record only when the clock is ahead past what is allowed for (5 s: either)", kept(c))
        return c.out, c.ws
    return f


def parked(c, label):
    """Fired within the difference, and the stop's record cannot say so: parked, nothing sent, the user's stay."""
    c.off += 60
    X.fire(c)
    got = close_all(c)
    c.check(not sent(c) and c.legs() == {"long": 13} and c.book() == 8 and len(parks(c)) == 1 and parks(c)[0].startswith("cwstop.") and got is not True,
            f"{label}: nothing sent, the user's 10 and Blave's 3 stay, the stop is asked about", (got, sent(c), c.legs(), c.book(), parks(c)))
    c.guard.clear_halt("test")
    c.off += 3700
    c.set_target(0)
    c.settle(3)
    c.check(not sent(c) and c.legs() == {"long": 13} and len(parks(c)) == 1, "  an hour on: the same", (sent(c), c.legs(), parks(c)))
    return c.out, c.ws


def unknown():
    return parked(start("sc-unknown", "part", 10, 600, measured=0.0), "the difference not measured")


def under():
    return parked(start("sc-under", "part", 10, 600, measured=-300.0), "measured as half")


def old_record():
    c = start("sc-old", "part", 10, 600)
    n = 0
    for pid in c.order._names(c.order.TPSL_DIR):
        doc = c.order._load(c.order.TPSL_DIR, pid)
        for s in doc.get("stops") or []:
            n += s.pop("fast", None) is not None
        c.order._save(c.order.TPSL_DIR, pid, doc)
    c.check(n == 1 and not kept(c), "(the record as it was written before)", n)
    return parked(c, "a record from before")


def over():
    c = start("sc-over", "part", 10, 0, measured=-600.0)
    c.off += 60
    X.fire(c)
    got = close_all(c)
    c.check(got is True and sent(c) == [3] and c.legs() == {"long": 10} and c.book() == 0 and not parks(c),
            "measured as 600 s with none there: the 3 closed, the user's 10 stay", (got, sent(c), c.legs(), c.book(), parks(c)))
    return c.out, c.ws


def moved(name, fast, by):
    """The clock moves by `by` after the stop was placed; it fires 60 s on."""
    c = start(name, "part", 10, fast)
    shift(c, by)
    c.off += 60
    X.fire(c)
    return c


def jump_forward():
    c = moved("sc-forward", 0, 600)
    got = close_all(c)
    c.check(got is True and sent(c) == [3] and c.legs() == {"long": 10} and c.book() == 0 and not parks(c),
            "ahead only after the stop was placed: the 3 closed, the user's 10 stay", (got, sent(c), c.legs(), c.book(), parks(c)))
    return c.out, c.ws


def back(name, fast):
    c = moved(name, fast, -600)
    got = close_all(c)
    c.check(sent(c) in ([], [3]) and c.legs() in ({"long": 13}, {"long": 10}) and (got is True) == (sent(c) == [3]),
            "back after the stop was placed: close all sends the 3 or nothing, never one of the user's 10", (got, sent(c), c.legs()))
    c.off += 700
    c.guard.clear_halt("test")
    c.set_target(0)
    c.settle(4)
    c.check(sent(c) == [3] and c.legs() == {"long": 10} and not parks(c),
            "  once it has caught up and the strategy has left: the 3 closed, the user's 10 stay", (sent(c), c.legs(), c.book(), parks(c), c.guard.halted()))
    return c.out, c.ws


SCENARIOS = {f"t_{f}_{m}_{u}_{h}": table(f, m, u, h) for f, m, u, h in (
    (0, "part", 0, "flatten"), (5, "part", 0, "flatten"), (60, "part", 0, "flatten"), (61, "part", 0, "flatten"),
    (0, "part", 10, "flatten"), (0, "whole", 10, "flatten"),
    (600, "part", 10, "flatten"), (3600, "part", 10, "flatten"), (600, "whole", 10, "flatten"), (600, "whole", 0, "flatten"),
    (600, "part", 0, "flatten"), (3600, "part", 0, "flatten"), (600, "part", 10, "exit"), (600, "part", 0, "exit"),
    (-600, "part", 10, "flatten"), (-600, "whole", 10, "exit"))}
SCENARIOS.update(t_600_part_10_flatten_700=table(600, "part", 10, "flatten", 700), t_61_part_10_flatten_30=table(61, "part", 10, "flatten", 30),
                 unknown=unknown, under=under, over=over, old_record=old_record, jump_forward=jump_forward,
                 set_back=lambda: back("sc-back", 0), fast_then_right=lambda: back("sc-fast-right", 600))

if __name__ == "__main__":
    sys.exit(main(__file__, SCENARIOS))
