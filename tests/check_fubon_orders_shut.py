"""富邦期貨 when a version shuts its orders alone (lib/venue_traits _FUBON_READ on, _FUBON_MODES empty) while Blave holds a lot:
the whole path of tests/_fubon_world.py, the switch turned under it as an update of the app does.

1. Nothing goes to 富邦: not an entry, not a close of the strategy's, not 暫停並關閉部位; the worker keeps reading the account, the book stays.
2. 暫停並關閉部位 with nothing else connected is no success, and says that nothing was closed.
3. Orders on again: what was held is still the book's, and closes once.

Run: cd blave-agent && .venv/bin/python tests/check_fubon_orders_shut.py [scenario …]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fubon_world import main  # noqa: E402
from check_fubon_whole_path import all_of, holding, words  # noqa: E402


def orders(w, on):
    from lib import venue_traits
    venue_traits.TRAITS["fubon"]["verified_modes"] = ("futures",) if on else ()
    w.osj.FUTURES_VERIFIED = w.w.TRADES = on


def kept(w):
    return not w.sent() and w.net() == w.book() == 1


def nothing_goes(world, check):
    w = holding(world)
    orders(w, False)
    for signal in (1, 0, -1):
        w.signal(signal)
        w.go(400)
        check(kept(w), f"signal {signal}: nothing sent, the lot stays in the account and in the book", all_of(w))
    snap = w.read(w.w.OUT_PATH, {})
    check(snap.get("ok") and w.clock.t - snap.get("read_at", 0) < 300, "the worker still reads the account", snap)


def press(world, check):
    w = holding(world)
    orders(w, False)
    w.go(60)
    done = w.press()
    check(done is False and w.last["ok"] is False and kept(w) and "nothing was closed" in words(w), "close all: no success, and told that nothing was closed", (done, w.last, all_of(w)))


def on_again(world, check):
    w = holding(world)
    orders(w, False)
    w.signal(0)
    w.go(700)
    orders(w, True)
    w.go(700)
    check(w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0, "on again: the close goes, once", all_of(w))


if __name__ == "__main__":
    main(os.path.abspath(__file__), {f.__name__: f for f in (nothing_goes, press, on_again)})
