"""富邦期貨: an entry of Blave's filled, the line dropped before the account was read, and the account back reads empty for a while
(tests/_fubon_world.py). The lots stay on Blave's book, whichever way the fill was learned.

1. The fill reported, the line gone 3 or 15 seconds later. 2. The line gone as it was sent, the fill found in 富邦's order list.
3. 富邦 never had it: sent again, once. 4. Closed by hand meanwhile: off the book as soon as the account answers.
5. An order number used again on another day. 6. A close never told of, and what can be closed
moves alone.

Run: cd blave-agent && .venv/bin/python tests/check_fubon_bought.py [scenario …]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fubon_world import main  # noqa: E402
from check_fubon_told import NEVER, holding, look  # noqa: E402


def blank(w, seconds):
    """From now on positions and margin read empty, for `seconds`."""
    w.x.blank = w.x.no_margin = True
    w.clock.when.append((w.clock.t + seconds, lambda: (setattr(w.x, "blank", False), setattr(w.x, "no_margin", False))))


def entry(w, after, seconds, how="filled"):
    """The next entry: after=None: the line goes as it is sent (`how`); else it fills, and the line goes `after` seconds later."""
    def answer(x, o, r):
        if after is None:
            blank(w, seconds)
            return w.lost_as_sent(how)(x, o, r)
        x.fill(r, o.lot)
        w.clock.when.append((w.clock.t + after, lambda: (blank(w, seconds), w.line_lost())))
    w.x.answers.append(answer)


def kept(after, every, seconds):
    def scenario(world, check):
        w = world(lots=1, reads="plain")
        w.go(120)
        entry(w, after, seconds)
        w.signal(1)
        low, went = False, 0
        for _ in range(0, seconds + 900, every):
            w.go(every)
            w.signal(1)
            went = went or w.book()
            low = low or bool(went and not w.book())
        check(went == 1 and not low and w.net() == w.book() == 1 and w.sent() == [("New", w.near, 1)], "on the book from the fill on, one order", look(w))
        check("ledger_short" not in [k for k, _ in w.errors()] and not w.guard.halted(), "…not told that the lots went, no pause", look(w))
        w.signal(0)
        w.go(300)
        check(w.net() == w.book() == 0, "…and the exit closes it", look(w))
    return scenario


def never_had(world, check):
    w = world(lots=1, reads="plain")
    w.go(120)
    entry(w, None, 300, "untaken")
    w.signal(1)
    w.go(1800)
    check(w.net() == w.book() == 1 and w.sent() == [("New", w.near, 1)] * 2 and not w.guard.halted(), "sent again, once", look(w))


def closed_by_hand(after):
    def scenario(world, check):
        w = world(lots=1, reads="plain")
        w.go(120)
        entry(w, after, 1100)
        w.signal(1)
        w.go(240)
        check(w.net() == 1 and "ledger_short" not in [k for k, _ in w.errors()], "read empty: not told that it went", look(w))
        w.x.by_hand(w.near, -1)
        w.go(1200)
        check(w.net() == 0 and w.book() == 0 and len(w.sent()) == 1 and not w.guard.halted(), "closed in 富邦's app while it reads empty: flat, nothing sent", look(w))
    return scenario


def number_again(world, check):
    w = holding(world, lots=1)
    w.x.answers.append(w.lost_as_sent("untaken"))
    w.signal(0)
    w.go(5)
    told = w.w._TOLD or {}
    check(len(told) == 1, "a close nobody answered for", look(w))
    w.go(10)
    o = next(iter(told.values()))
    o.sent.seq_no, o.sent.order_no = "123", "A1"
    r = w.x._row(w.near, w.x.sent[-1].buy_sell, 1, "other1")
    r.seq_no, r.order_no, r.filled_lot, r.status = "123", "A1", 1, 50
    w.go(900)
    check(w.net() == w.book() == 0 and len(w.sent()) == 2 and not w.guard.halted(), "its number on an order with another mark is not it: not booked by it, sent again", look(w))


def tag_changed(how):
    """富邦's list gives the order's mark back changed: still its own order, never sent again."""
    def scenario(world, check):
        w = world(lots=1, reads="plain")
        w.go(120)
        real = w.x.futopt.get_order_results

        def listed(a):
            r = real(a)
            r.data = [type(o)(**{**vars(o), "user_def": how(o.user_def)}) for o in r.data]
            return r
        w.x.futopt.get_order_results = listed
        entry(w, None, 1100)
        w.signal(1)
        for _ in range(60):
            w.go(60)
            w.signal(1)
        check(w.sent() == [("New", w.near, 1)] and w.net() == w.book() == 1 and not w.guard.halted(), "the line lost, the account empty for 18 minutes: one order, on the book", look(w))
    return scenario


def close_never_told(reads, how):
    """Its line dropped, 富邦's list does not have it: as many lots as before, fewer that can be closed."""
    def scenario(world, check):
        w = holding(world)
        w.x.reads = reads

        def answer(x, o, r):
            if how == "untaken":
                x.rest(w.near, 1)
            else:
                x.fill(r, 1, report=False)
            return w.lost_as_sent("untaken")(x, o, r)
        w.x.answers.append(answer)
        w.signal(0.5)
        w.go(4 * 3600 + 600)   # its session over
        check(w.net() == (1 if how == "filled" else 2) and w.book() == 2 and len(w.sent()) == 1 and w.parked() and not w.guard.halted(),
              "not known: nothing off the book, nothing sent again", look(w))
        check(str(w.errors()).count(NEVER) == 1, "…the user is told, once", look(w))
        w.x.rest(w.near, 0)
        w.x.reads = "plain"   # the two counts agree again
        w.go(2 * 3600)
        check(w.net() == w.book() == 1 and len(w.sent()) == (1 if how == "filled" else 2) and not w.parked(),
              "…once the counts agree: " + ("off the book" if how == "filled" else "closed, once"), look(w))
    return scenario


SCENARIOS = {f"kept_{'sent' if after is None else after}_{every}_{seconds}": kept(after, every, seconds)
             for after in (None, 3, 15) for every in (60, 300) for seconds in (300, 740, 1100)}
SCENARIOS.update({f.__name__: f for f in (never_had, number_again)}, by_hand_3=closed_by_hand(3), by_hand_sent=closed_by_hand(None),
                 tag_capitals=tag_changed(str.upper), tag_cut=tag_changed(lambda m: m[:4]), tag_space=tag_changed(lambda m: m + "  "),
                 **{f"untold_{r}_{h}": close_never_told(r, h) for r, h in (("held_back", "untaken"), ("left", "filled"), ("both", "filled"))})
if __name__ == "__main__":
    main(os.path.abspath(__file__), SCENARIOS)
