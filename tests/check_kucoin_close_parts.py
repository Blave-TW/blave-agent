"""A close the user asked for that KuCoin takes in several orders (spec kucoin-venue §4.4): close all (manager/flatten) and one symbol (manager/close_symbol).
Blave holds 10 contracts, the user 10 on the same side, Blave's stop is on. KuCoin fills 4 of the first order.

  parts       the second order is for what is left, and the first is in the book as it leaves; a full fill asks nothing more
  capped      … over KuCoin's largest market order: each at most that
  unknown     nobody knows what the second did: it alone is parked, and the book is right after either ending
  killed      the process ends: after the first filled, once it is booked, before the second, once that is out
  unwritten   the book cannot be written: no second order, the mark stays; close all goes on with the next symbol
  raced       the reconciler books the first by its mark at the same time: once
  started     trading is started between two (late: as the second is about to leave; all of the position goes on then): no second one. Not paused at first (one symbol): all of them go
  stop_fires  Blave's stop closed 2 between two: the second is for 2 less
  settles     no order is taken for a while: closed in the same go, or said as that with the stop back on
  time_up     the closing's time is up between two
  user_left   the user closed what is there between two
  refused     the second is refused: what is left has its stop back

Run: cd blave-agent && .venv/bin/python tests/check_kucoin_close_parts.py [scenario]
"""
import contextlib
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kucoin_chain import K, ORDERS, Chain, fake, main  # noqa: E402

HOWS = ("flatten", "blave", "all")


class Killed(BaseException):
    pass


def ready(name, theirs=10, n=10, depth=(4,), sym="ETHUSDT", paused=True, stop=True, **more):
    c = Chain(name, sym)
    c.set_target(n, **more)
    c.settle()
    if theirs:
        fake.manual(c.sx, K, c.v, theirs)
    if stop:
        c.order.place_protective_orders(c.env, c.sym, "long", sl_price=fake.MARKS[c.v] * 0.96)
    c.settle(2)
    c.check((c.held(), c.book(), c.stops()) == (n + theirs, n, [n] * stop), f"(Blave {n}, the user {theirs}, a stop)", (c.held(), c.book(), c.stops(), c.errors()))
    c.set_target(0, listed=False)
    if paused:
        c.guard.trip_halt("t", "test")
    c.state(depth={c.v: list(depth)})
    fake.update(c.sx, lambda st: st["log"].clear())
    c.said = ""
    return c


def press(c, how):
    """One press, as a process of its own."""
    for m in ("manager.flatten", "flatten", "close_symbol", "manager.close_symbol"):
        sys.modules.pop(m, None)
    if getattr(c, "fl", None):
        c.fl._LOCK = c.fl = None
    c.guard.on_order_attempt(None)
    c.order._me.clear()
    c.order._user_until[0] = float("-inf")
    beat = c.vw.p("state/heartbeat/reconciler")   # the reconciler is there
    os.makedirs(os.path.dirname(beat), exist_ok=True)
    open(beat, "w").close()
    c.at_beat = lambda: os.utime(beat, (time.time(),) * 2)
    c.at_beat()
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            if how == "flatten":
                from manager import flatten as fl
                os.chdir(c.ws)
                c.fl, fl._inflight_wait_s = fl, lambda: 0
                hook(c, fl)
                return 0 if fl.flatten() is True else 1
            from manager import close_symbol as cs
            import flatten as fl
            os.chdir(c.ws)
            hook(c, fl)
            return cs.close_symbol("kucoin", c.sym, "long", "KUCOIN_API_KEY", "KUCOIN_SECRET_KEY", "KUCOIN_PASSPHRASE", share=None if how == "none" else how)
    except Killed:
        return "killed"
    finally:
        c.said = out.getvalue()


def hook(c, fl):
    getattr(c, "hook", lambda fl: None)(fl)


def nth_post(c, n, before=None, after=None):
    """Around the n-th close that is sent (1 = the first)."""
    real, seen = c.acct._request if hasattr(c.acct, "_request") else None, [0]
    real = c.order._request

    def request(method, path, *a, **k):
        body = a[1] if len(a) > 1 else None
        close = method == "POST" and path == ORDERS and isinstance(body, dict) and body.get("reduceOnly") and not body.get("stop")
        if close:
            seen[0] += 1
            if seen[0] == n and before:
                before()
        got = real(method, path, *a, **k)
        if close and seen[0] == n and after:
            after()
        return got
    c.order._request = request
    return lambda: setattr(c.order, "_request", real)


def done(c, how, sizes, msg="", theirs=10):
    """All of Blave's is closed and none of the user's (all: theirs too)."""
    left = 0 if how == "all" else theirs
    c.check((c.closes(), c.held(), c.book(), c.stops()) == (sizes, left, 0, []) and not c.un.load(),
            f"{msg}{sizes} sent, {left} left, the book is empty, no stop of Blave's", (c.closes(), c.held(), c.book(), c.stops(), c.un.load(), c.errors()[-3:], c.said[-900:]))


def parts(how):
    c = ready(f"parts-{how}", theirs=0 if how == "none" else 10)
    at = []
    nth_post(c, 2, before=lambda: at.append(c.book()))
    got = press(c, how)
    done(c, how, [20, 16] if how == "all" else [10, 6], theirs=0 if how == "none" else 10)
    c.check(at == [6] and got == 0 and not [e for e in c.errors() if "未平完" in str(e.get("error"))], "  the first is in the book as the second leaves, and it is said to be done", (at, got, c.errors()))
    return c.out, c.ws


def whole(how):
    """One order fills all of it: nothing is asked in between."""
    c = ready(f"whole-{how}", depth=())
    press(c, how)
    done(c, how, [20] if how == "all" else [10])
    return c.out, c.ws


def capped(how):
    c = ready(f"capped-{how}", n=50, theirs=30, depth=(), sym="SOLUSDT")
    c.guard.clear_halt("test")
    c.set_target(120)   # an order a round
    c.settle()
    c.set_target(0, listed=False)
    c.guard.trip_halt("t", "test")
    c.check((c.held(), c.book()) == (150, 120), "(Blave 120, the user 30)", (c.held(), c.book(), c.stops(), c.errors()))
    n = len(c.closes())
    press(c, how)
    done(c, how, c.closes()[:n] + ([50, 50, 50] if how == "all" else [50, 50, 20]), theirs=30)
    return c.out, c.ws


def unknown(how, filled):
    c = ready(f"unknown-{how}-{filled}")

    def lost():
        fake.fault(c.sx, "POST", ORDERS, "lost" if filled else "lost_before")
        for _ in range(60):
            fake.fault(c.sx, "GET", f"{ORDERS}/*", ["500000", "busy"])
    undo = nth_post(c, 2, before=lost)
    press(c, how)
    undo()
    parked = [round(abs(e["sent_qty"]) / c.lot, 6) for e in c.un.load().values()] if c.un.load() and "sent_qty" in next(iter(c.un.load().values())) else len(c.un.load())
    c.check(c.closes() == ([20, 16] if how == "all" else [10, 6]) and c.book() == 6 and parked in (1, [6.0], [16.0]), "the first is booked, the second is parked", (c.closes(), c.book(), c.un.load(), c.said[-600:]))
    if how == "all":
        c.check([round((e.get("book_cap") or 0) / c.lot, 6) for e in c.un.load().values()] == [6], "  no more than Blave's 6 of it can come off the book", c.un.load())
    if how == "flatten":
        c.check(len([e for e in c.un.load().values() if abs(abs(e["signed_diff"]) - c.usd(6)) < 1]) == 1, "  held back: the 6 of that order, not the 10", c.un.load())
    fake.update(c.sx, lambda st: st["faults"].clear())
    for _ in range(4):
        c.off += 130
        c.pf._settle_parked()
    c.check(c.book() == (0 if filled else 6) and not c.un.load(), f"  known: {'0' if filled else '6'} left in the book", (c.book(), c.un.load()))
    n = len(c.closes())
    press(c, "flatten")
    theirs = 10 if how != "all" else (0 if filled else 10)
    c.check(c.closes()[n:] == ([] if filled else [6]) and c.held() == theirs and c.book() == 0, "  close all again: only what is left of Blave's", (c.closes()[n:], c.held(), c.book(), c.errors()[-2:]))
    return c.out, c.ws


def killed(how, where):
    """1 the first filled, nothing booked. 2 booked, its mark still on file. 3 booked and unmarked. 4 the second is out."""
    c = ready(f"killed-{how}-{where}")

    def die(*a, **k):
        raise Killed()

    def at(fl):
        if where == 1:
            nth_post(c, 1, after=die)
        elif where == 2:
            real = c.un.release_sending
            c.un.release_sending = die
            c.undo = lambda: setattr(c.un, "release_sending", real)
        elif where == 3:
            real = c.order.may_close_more
            c.order.may_close_more = die
            c.undo = lambda: setattr(c.order, "may_close_more", real)
        else:
            nth_post(c, 2, after=die)
    c.hook, c.undo = at, lambda: None
    req = c.order._request
    got = press(c, how)
    c.order._request = req
    c.undo()
    c.hook = lambda fl: None
    c.check(got == "killed", "(the process ends there)", (got, c.said[-500:]))
    marks, left = [round(-r["signed_diff"], 6) for r in c.un.load().values()], {1: 10, 2: 10, 4: 16 if how == "all" else 6}
    c.check(marks == [round(c.usd(min(left[where], 10 if where < 4 else 6)), 6)] if where != 3 else not marks, "  the order on its way is on file for what it closes of the book", marks)
    fill = c.held()
    for _ in range(3):
        c.off += 130
        c.settle(1)
    want = 0 if where == 4 else 6
    c.check(c.book() == want and not c.un.load(), f"after it: {want} in the book, booked once", (c.book(), c.un.load(), fill))
    c.state(depth={})
    n = len(c.closes())
    press(c, "flatten")
    theirs = 10 if how != "all" or where != 4 else 0
    c.check(c.closes()[n:] == ([6] if want else []) and c.held() == theirs and c.book() == 0, "  close all then sends only that, the user's are all there", (c.closes()[n:], c.held(), c.book()))
    return c.out, c.ws


def unwritten(how):
    c = ready(f"unwritten-{how}")
    real, broken = c.pf._append_line, [True]

    def line(path, text):
        if broken[0] and path == c.pf._ORDERS_LOG_PATH:
            raise OSError("disk full")
        return real(path, text)
    c.pf._append_line = line
    got = press(c, how)
    c.check(c.closes() == [20 if how == "all" else 10] and c.book() == 10 and [e.get("sending") for e in c.un.load().values()] == [True] and got == 1,
            "one order, its mark stays, not said to be done", (c.closes(), c.book(), c.un.load(), got))
    broken[0] = False
    for _ in range(3):
        c.off += 130
        c.settle(1)
    c.check(c.book() == 6 and not c.un.load() and c.stops() == [6], "  the next rounds book it, and the stop is for the 6 left", (c.book(), c.un.load(), c.stops()))
    return c.out, c.ws


def unwritten_two():
    """Two symbols: the mark of the first is there after the second is closed."""
    c = ready("unwritten-two", stop=False, SOLUSDT=174.0)
    c.sym, c.lot = "SOLUSDT", 0.1
    fake.update(c.sx, lambda st: st["accounts"][K]["positions"].sort(key=lambda x: x["symbol"], reverse=True))   # listed first, so closed first
    c.check(c.book() == 30, "(30 of SOL beside it)", (c.book(), c.errors()))
    real = c.pf._append_line

    def line(path, text):
        if path == c.pf._ORDERS_LOG_PATH and "SOLUSDT" in text:
            raise OSError("disk full")
        return real(path, text)
    c.pf._append_line = line
    c.state(depth={"SOLUSDTM": [4]})
    press(c, "flatten")
    c.pf._append_line = real
    c.check(c.closes() == [30, 10] and [(e["key"], bool(e.get("sending"))) for e in c.un.load().values()] == [("SOLUSDT", True)] and c.book() == 30 and c.held() == 10, "the other is closed, the first one's mark is still there", (c.closes(), c.un.load(), c.book()))
    for _ in range(3):
        c.off += 130
        c.settle(1)
    c.check(c.book() == 26 and not c.un.load(), "  and it is booked by that", (c.book(), c.un.load()))
    return c.out, c.ws


def raced(first):
    """The reconciler runs a round right after the first order filled, before or after it is booked here."""
    c = ready(f"raced-{first}", paused=False)

    def at(fl):
        from manager import close_symbol as cs
        real = cs._book

        def book(*a):
            if first == "reconciler":
                c.off += 1
                c.pf._settle_parked()
            got = real(*a)
            if first == "here":
                c.pf._settle_parked()
            seen.append(c.book())
            return got
        cs._book = book
    seen, c.hook = [], at
    press(c, "blave")
    c.check(seen[:1] == [6] and c.book() == 0 and c.held() == 10 and c.closes() == [10, 6], "booked once: 6 left after the first, none after the second", (seen, c.book(), c.held(), c.closes(), c.said[-500:]))
    return c.out, c.ws


def started(how, paused, late=False):
    c = ready(f"started-{how}-{paused}-{late}", paused=paused)
    nth_post(c, 1, after=lambda: c.guard.clear_halt("workspace") if paused and not late else None)
    if late:   # as the second is about to leave
        nth_post(c, 2, before=lambda: c.guard.clear_halt("workspace"))
    asks, ask = [], c.order.stopped_out
    c.order.stopped_out = lambda *a, **k: (asks.append(c.guard.halted()), ask(*a, **k))[1]
    got = press(c, how)
    c.order.stopped_out = ask
    late or not paused or c.check(asks and all(asks), "its stops are not looked at again once trading is started", asks)
    if not paused:
        done(c, how, [20, 16] if how == "all" else [10, 6], "never paused: ")
        return c.out, c.ws
    c.check(c.closes() == [20 if how == "all" else 10] and c.book() == 6 and c.held() == 16 and c.stops() == [6] and got == 1,
            "one order, the 6 left in the book have their stop", (c.closes(), c.book(), c.held(), c.stops(), got))
    if how == "flatten":
        c.check([e.get("reason") for e in c.errors()][-1:] == ["resumed"], "  the row says why", c.errors())
    else:
        c.check(f"你按了啟動下單，剩下的 {0.16 if how == 'all' else 0.06} 沒有平。" in c.said and "這次沒有平" not in c.said, "  and it is said how much is left", c.said)
    return c.out, c.ws


def stop_fires(how):
    """2 of Blave's 10 go by its stop between two orders: a stop of 2 that Blave has beside it, for the test."""
    c = ready(f"stop-fires-{how}")
    real, n = c.order.stopped_out, [0]

    def out(*a, **k):
        fired, unknown = real(*a, **k)
        n[0] += 1 if k.get("closing") else 0
        if c.closes() and k.get("closing"):
            if not c.gone:
                fake.manual(c.sx, K, c.v, -2)
                c.gone = True
            return fired + 2 * c.lot, unknown
        return fired, unknown
    c.gone, c.order.stopped_out = False, out
    press(c, how)
    c.check(c.closes() == ([20, 14] if how == "all" else [10, 4]) and c.held() == (0 if how == "all" else 10), "the second is for 2 less, the user's stay", (c.closes(), c.held(), c.said[-500:], c.errors()[-2:]))
    if how != "blave":
        c.check(c.book() == 0, "  nothing left in the book", c.book())
    return c.out, c.ws


def settles(how, ends):
    c = ready(f"settles-{how}-{ends}")
    nth_post(c, 1, after=lambda: c.state(settling=True))
    began = [None]

    def tick():
        if fake.read(c.sx)["settling"]:
            c.at_beat()
            began[0] = began[0] or time.time()
            if ends and time.time() - began[0] > 30:
                c.state(settling=False)
    c.at_sleep = tick
    told, c.vw.sent_alert = [], lambda vid, sym, side, reason, *a, **k: told.append(reason) or True
    got = press(c, how)
    if ends:
        c.check(c.book() == 0 and c.held() == (0 if how == "all" else 10) and got == 0, "over in 30 s: closed in the same go", (c.book(), c.held(), got, c.closes(), c.said[-500:]))
        return c.out, c.ws
    row = c.errors()[-1]
    c.check(c.book() == 6 and row.get("still_booked") == "settling" and "正在結算，暫時不收單。過幾分鐘再平一次。" in row["error"] and got == 1, "it does not end: said as that", (c.book(), row, got))
    if how != "flatten":
        c.check("SAY zh: KuCoin 正在結算，暫時不收單。過幾分鐘再平一次。" in c.said and "SAY en: KuCoin is settling and isn’t taking orders. Close it again in a few minutes." in c.said, "  to the user too", c.said)
    c.check(time.time() - began[0] < 200, "  within the closing's time", time.time() - began[0])
    c.check(told == [], "  and not that its stop is off: it goes back once that is over", told)
    c.state(settling=False)
    c.at_sleep = None
    for _ in range(3):
        c.off += 65
        c.vw.tell_missing_stops()
    c.check(c.stops() == [6], "  the stop is back, for the 6 left", c.stops())
    return c.out, c.ws


def settles_long():
    """It goes on past the closing: their stop is owed, and they are told once, after more tries."""
    c = ready("settles-long")
    nth_post(c, 1, after=lambda: c.state(settling=True))
    c.at_sleep = lambda: c.at_beat()
    told, c.vw.sent_alert = [], lambda vid, sym, side, reason, *a, **k: told.append(reason) or True
    press(c, "flatten")
    seen = [list(told)]
    for _ in range(4):
        c.off += 65
        c.at_beat()
        c.vw.tell_missing_stops()
        seen.append(list(told))
    c.check(seen[0] == [] and seen[-1] == ["missing"], "not at once, then once", seen)
    return c.out, c.ws


def settles_alone():
    """No reconciler to put it back while trading is paused: they are told there and then, and it is back once trading is started."""
    c = ready("settles-alone")
    nth_post(c, 1, after=lambda: (c.state(settling=True), os.remove(c.vw.p("state/heartbeat/reconciler"))))
    told, c.vw.sent_alert = [], lambda vid, sym, side, reason, *a, **k: told.append(reason) or True
    press(c, "flatten")
    c.check(told == ["missing"] and c.stops() == [], "told at once", (told, c.stops()))
    c.state(settling=False)
    c.set_target(6)
    c.guard.clear_halt("workspace")
    for _ in range(3):
        c.off += 65
        c.settle(1)
        c.vw.resize_protection()
    c.check(c.stops() == [c.book()] and c.book() > 0, "trading started: it is back", (c.stops(), c.book(), c.held()))
    return c.out, c.ws


def time_up(how):
    c = ready(f"time-up-{how}", depth=(1,) * 9)
    nth_post(c, 3, after=lambda: setattr(c, "off", c.off + 125))
    got = press(c, how)
    c.check(len(c.closes()) == 3 and c.book() == 7 and c.stops() == [7] and got == 1 and "未平完(成交 0.03 / 0" in str(c.errors()[-1]["error"]),
            "three went, no fourth: said how much closed in all, the stop is for the 7 left", (c.closes(), c.book(), c.stops(), got, c.errors()[-1:]))
    return c.out, c.ws


def user_left(how):
    """14 of the 16 left go by the user's hand after the first order: the second is for no more than is there."""
    c = ready(f"user-left-{how}")
    nth_post(c, 1, after=lambda: fake.manual(c.sx, K, c.v, -14))
    press(c, how)
    c.check(c.closes() == ([20, 2] if how == "all" else [10, 2]) and c.held() == 0, "the 2 that are there", (c.closes(), c.held(), c.book(), c.said[-500:]))
    return c.out, c.ws


def users_order():
    """An order the user set to buy more later is theirs: it is left where it is, and that it is there is said beside the close."""
    c = ready("users-order", theirs=0)
    fake.update(c.sx, lambda st: fake._place(st, st["accounts"][K], {"symbol": c.v, "clientOid": "theirs", "side": "buy", "type": "market", "size": 3, "leverage": 10,
                                                                    "stop": "up", "stopPrice": str(fake.MARKS[c.v] * 1.1), "stopPriceType": "MP"}))
    got = press(c, "none")
    c.check(c.closes() == [10, 6] and c.held() == 0 and c.stops() == [3] and "已平掉" in c.said and "still has open orders" in c.said and "cannot cancel" not in c.said, "Blave's stop is gone, theirs is not", (c.closes(), c.held(), c.stops(), got, c.said[-500:]))
    return c.out, c.ws


def refused(how):
    c = ready(f"refused-{how}")
    nth_post(c, 2, before=lambda: fake.fault(c.sx, "POST", ORDERS, ["300000", "no"]))
    got = press(c, how)
    c.check(c.book() == 6 and c.held() == 16 and c.stops() == [6] and not c.un.load() and got == 1 and "未平完(成交 0.04 / " in str(c.errors()[-1]["error"]),
            "not parked, 6 left with their stop, said how much closed in all", (c.book(), c.held(), c.stops(), c.un.load(), got, c.errors()[-1:]))
    return c.out, c.ws


SCENARIOS = {f"{f.__name__}_{h}": (lambda f=f, h=h: f(h)) for f in (parts, whole, capped, unwritten, stop_fires, time_up, user_left, refused) for h in HOWS}
SCENARIOS["parts_none"] = lambda: parts("none")
SCENARIOS.update({f"unknown_{h}_{'filled' if f else 'not'}": (lambda h=h, f=f: unknown(h, f)) for h in HOWS for f in (True, False)})
SCENARIOS.update({f"killed_{h}_{w}": (lambda h=h, w=w: killed(h, w)) for h in HOWS for w in (1, 2, 3, 4)})
SCENARIOS.update({f"settles_{h}_{'ends' if e else 'on'}": (lambda h=h, e=e: settles(h, e)) for h in HOWS for e in (True, False)})
SCENARIOS.update({f"started_{h}": (lambda h=h: started(h, True)) for h in HOWS})
SCENARIOS.update({f"started_late_{h}": (lambda h=h: started(h, True, True)) for h in ("flatten", "blave")})
SCENARIOS.update({f"unpaused_{h}": (lambda h=h: started(h, False)) for h in ("blave", "all")})
SCENARIOS.update(settles_long=settles_long, settles_alone=settles_alone, users_order=users_order, unwritten_two=unwritten_two, raced_reconciler=lambda: raced("reconciler"), raced_here=lambda: raced("here"))

if __name__ == "__main__":
    sys.exit(main(__file__, SCENARIOS))
