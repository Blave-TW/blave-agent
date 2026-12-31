"""富邦期貨, a new key with a position on, the whole path (tests/_fubon_world.py): the bind asks whether it is the same account.
Once the new login says it is, the strategy's exit and turn and 暫停並關閉部位 go out; another account gets no order.
Run: cd blave-agent && .venv/bin/python tests/check_fubon_new_key.py [scenario …]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fubon_world import main  # noqa: E402


def rekeyed(world, exchange=None):
    """2 lots on, then the key changes: what runtime _mark_book_hold writes once the key is in .env."""
    w = world(lots=2)
    w.go(120)
    w.signal(1)
    w.go(300)
    assert w.net() == w.book() == 2, all_of(w)
    w.x.sent.clear()
    w.rebind("vault:key-2", exchange and w.account(exchange))
    w.write("state/venue_account.json", dict(w.read("state/venue_account.json", {}), book_hold={
        "venue": "fubon", "reason": "?", "since": int(w.clock.t), "ask": True, "halted": False}))
    return w


def all_of(w):
    return w.sent(), w.x.net, w.book(), w.errors(), w.outcomes[-4:], w.guard.halt_info(), w.read("state/venue_account.json")


def out(world, check):
    w = rekeyed(world)
    w.signal(0)
    w.go(900)
    check(w.sent() == [("Close", w.near, -2)] and w.net() == w.book() == 0 and not w.guard.halted(), "the same account: the exit goes, once", all_of(w))


def turn(world, check):
    w = rekeyed(world)
    w.signal(-1)
    w.go(900)
    check(w.sent() == [("Close", w.near, -2), ("New", w.near, -2)] and w.net() == w.book() == -2, "the same account: closed, then turned", all_of(w))


def quiet(world, check):
    w = rekeyed(world)
    w.go(900)
    check(not w.sent() and w.net() == w.book() == 2 and "book_hold" not in w.read("state/venue_account.json"), "the same account: nothing sent for the key alone, the question gone", all_of(w))


def press(world, check):
    w = rekeyed(world)
    w.go(900)
    ok = w.press()
    check(ok is True and w.sent() == [("Close", w.near, -2)] and w.net() == w.book() == 0, "the same account: 暫停並關閉部位 closes all of it", (ok, all_of(w), w.last))


def press_soon(world, check):
    w = rekeyed(world)
    w.clock.sleep(120)   # logged in, no round of the reconciler since
    ok = w.press()
    check(ok is True and w.sent() == [("Close", w.near, -2)] and w.net() == w.book() == 0, "the same account: 暫停並關閉部位 before the next round", (ok, all_of(w), w.last))


def other(world, check):
    w = rekeyed(world, "9999999")
    old = w.x
    w.x.net[w.near] = 5
    w.signal(0)
    w.go(900)
    check(not old.sent and old.net[w.near] == 5 and w.book() == 0 and w.guard.halted(), "another account: no order, paused, Blave's book empty", all_of(w))
    w.press()
    check(not old.sent and old.net[w.near] == 5, "… 暫停並關閉部位 leaves its position alone", all_of(w))


def down(world, check):
    w = rekeyed(world)
    w.x.down = True
    w.signal(0)
    w.go(1200)
    check(not w.sent() and w.net() == 2 and "book_hold" in w.read("state/venue_account.json"), "no login with the new key: no order, still asked", all_of(w))
    w.x.down = False
    w.go(1800)
    check(w.sent() == [("Close", w.near, -2)] and w.net() == w.book() == 0, "… logged in at last: the exit goes, once", all_of(w))


if __name__ == "__main__":
    main(os.path.abspath(__file__), dict(out=out, turn=turn, quiet=quiet, press=press, press_soon=press_soon, other=other, down=down))
