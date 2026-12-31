"""富邦期貨 with several lots, the whole path (tests/_fubon_world.py), under each of the four meanings its two lot columns may have
(Exchange.READS: which one a real account does is not measured). What holds under all of them: the real lots lie between
tradable_lot and orig_lots. So, whichever it is:

- no close of more than tradable_lot reaches 富邦, nothing turns the account round, the user's own lots stay;
- a resting close of the user's is never taken for lots closed by hand, and never stops the machine;
- what cannot be closed is told at once, and goes once the user takes their order back.

1. In with several, part of them out, all of them out; more in after a part.
2. The user's resting close: beside their own lots, over Blave's, taken back, filled between the read and the send.
3. The strategy turns, or gets out by its own stop, with everything resting.
4. 暫停並關閉部位. 5. Another account. 6. An outcome not known while the columns differ, a part filled, two orders for one entry.

Not covered: a stop kept at 富邦 (there is none yet: "stop" here is the strategy's own exit), and what 富邦 does with a resting close once the lots it was to close are gone (here it goes with them).

Run: cd blave-agent && .venv/bin/python tests/check_fubon_lots.py [scenario:reads …]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fubon_world import KEY2, Exchange, main  # noqa: E402

AT_ONCE_S = 120
N = 4


def look(w):
    return {"sent": w.sent(), "net": w.x.net, "columns": w.x.lots(w.near), "book": w.book(), "halt": w.guard.halt_info(), "refused": w.x.refused,
            "errors": [t[:170] for _, t in w.errors()], "parked": w.parked(), "last": [o[:110] for o in w.outcomes[-2:]]}


def told(w):
    """How many times the user was told that something is wrong; a trade's own message is not that."""
    return len(w.errors()) + len(w.tg_failures()) + len(w.events)


def quiet(w):
    """Nothing stopped, nothing refused, nothing read as closed by hand."""
    return not w.guard.halted() and not w.x.refused and "ledger_short" not in [k for k, _ in w.errors()]


def holding(world, reads, lots=N, own=0):
    """Blave holds `lots`, and `own` more in the month are the user's."""
    w = world(lots=lots, reads=reads)
    w.go(120)
    w.signal(1)
    w.go(200)
    assert w.net() == w.book() == lots, look(w)
    if own:
        w.x.by_hand(w.near, own)
        w.go(400)
    assert w.book() == lots and quiet(w) and not w.errors(), look(w)
    w.x.sent.clear(), w.x.nets.clear()
    return w


def never_short(w):
    return all(n.get(w.near, 0) >= 0 for n in w.x.nets)


# ── 1 ────────────────────────────────────────────────────────────────────────
def part_out(world, check, reads):
    w = holding(world, reads)
    w.signal(0.5)
    w.go(400)
    check(w.sent() == [("Close", w.near, -2)] and w.net() == w.book() == 2 and quiet(w), "half out: 2 of 4 closed, 2 on the book", look(w))
    w.go(1500)
    check(len(w.sent()) == 1 and w.book() == 2 and quiet(w) and not w.errors() and not w.events, "…25 minutes on: nothing sent, nothing told, 2 on the book", (look(w), w.events))
    w.signal(0)
    w.go(400)
    check(w.sent()[1:] == [("Close", w.near, -2)] and w.net() == w.book() == 0 and quiet(w), "…all out: the other 2", look(w))
    w.signal(1)
    w.go(400)
    check(w.sent()[2:] == [("New", w.near, N)] and w.net() == w.book() == N, "…in again: 4, no more", look(w))


def part_out_then_in(world, check, reads):
    w = holding(world, reads)
    w.signal(0.5)
    w.go(400)
    w.signal(1)
    w.go(400)
    check(w.sent() == [("Close", w.near, -2), ("New", w.near, 2)] and w.net() == w.book() == 4 and quiet(w), "half out, then all in: 2 go, 2 come", look(w))
    w.signal(0)
    w.go(700)
    check(w.net() == w.book() == 0 and quiet(w) and never_short(w) and sum(q for k, _, q in w.sent() if k == "Close") == -6, "…all out: 4 closed", look(w))


# ── 2 ────────────────────────────────────────────────────────────────────────
def resting_beside_own(world, check, reads):
    w = holding(world, reads, own=2)
    w.x.rest(w.near, 2)
    w.go(1500)
    check(not w.sent() and w.book() == 4 and quiet(w) and not w.errors() and not w.events, "the user's closes of their own 2 rest for 25 minutes: nothing told, 4 on the book", (look(w), w.events))
    w.signal(0.5)
    w.go(400)
    check(w.sent() == [("Close", w.near, -2)] and w.net() == 4 and w.book() == 2 and quiet(w), "…half out: Blave's 2", look(w))
    w.signal(0)
    w.go(400)
    check(w.sent()[1:] == [("Close", w.near, -2)] and w.net() == 2 and w.book() == 0 and quiet(w), "…all out: Blave's other 2, theirs stay", look(w))
    w.go(1500)
    check(w.net() == 2 and len(w.sent()) == 2 and quiet(w), "…and nothing more", look(w))


def resting_taken_back(world, check, reads):
    w = holding(world, reads)
    w.x.rest(w.near, 2)
    w.go(1500)
    check(not w.sent() and w.book() == 4 and quiet(w), "the user has closes of 2 of Blave's 4 resting for 25 minutes: 4 on the book", look(w))
    was = told(w)
    can = w.x.lots(w.near)[1]
    w.signal(0)
    w.go(AT_ONCE_S)
    check(w.sent() == [("Close", w.near, -can)] and w.net() == 4 - can and quiet(w), "…out: what can be closed goes at once, in one order", look(w))
    check(can == 4 or told(w) > was, "…what cannot is told at once", look(w))
    w.go(1500)
    check(w.book() == w.net() == 4 - can and quiet(w), "…and stays on the book", look(w))
    w.x.rest(w.near, 0)
    w.go(400)
    check(w.net() == w.book() == 0 and quiet(w) and never_short(w) and sum(q for *_, q in w.sent()) == -4, "…their order taken back: the rest goes by itself, 4 in all", look(w))


def resting_filled(world, check, reads):
    w = holding(world, reads)
    w.x.rest(w.near, 2)
    w.go(400)
    w.x.touch(w.near)
    w.go(1500)
    check(not w.sent() and w.net() == 2 and w.book() in ((2, 4) if w.x.lots(w.near)[0] == 4 else (2,)) and not w.guard.halted(), "it fills: 2 less on the book where the account can tell, nothing bought back", look(w))
    w.signal(0)
    w.go(1500)
    check(w.net() == w.book() == 0 and never_short(w) and not w.x.refused and not w.guard.halted() and sum(q for *_, q in w.sent()) == -2, "…out: the 2 left, never short", look(w))


def resting_filled_as_it_goes(world, check, reads):
    for when in ("read", "send"):   # before the worker's own read; after it, as the order gets there
        w = holding(world, reads) if when == "read" else w
        w.x.rest(w.near, 1)
        w.go(120)
        if when == "read":
            w.as_it_goes(lambda: w.x.touch(w.near))
        else:
            w.x.at_place.append(lambda: w.x.touch(w.near))
        w.signal(0)
        w.go(1500)
        check(w.net() == w.book() == 0 and never_short(w) and not w.guard.halted() and len(w.x.refused) <= (when == "send"),
              f"theirs of 1 fills between the {when} and what came before: flat, never short", look(w))
        w.signal(1)
        w.go(400)
        check(w.net() == w.book() == 4, "…in again: 4", look(w))
        w.x.sent.clear(), w.x.refused.clear(), w.x.nets.clear()


def resting_changes_as_it_goes(world, check, reads):
    w = holding(world, reads)
    w.as_it_goes(lambda: w.x.rest(w.near, 3))   # put up after the round's read
    w.signal(0)
    w.go(AT_ONCE_S)
    can = {"plain": 4, "left": 4}.get(reads, 1)
    check(w.sent()[:1] == [("Close", w.near, -can)] and quiet(w), "closes of 3 are put up as the close is on its way: it is cut to what can go, not refused", look(w))
    w.go(700)
    check(w.net() == w.book() == 4 - can and quiet(w), "…the book is what is left, not what was asked for", look(w))
    w.x.rest(w.near, 0)
    w.go(700)
    check(w.net() == w.book() == 0 and quiet(w) and never_short(w), "…taken back: flat", look(w))


# ── 3 ────────────────────────────────────────────────────────────────────────
def turned(world, check, reads):
    w = holding(world, reads)
    w.x.rest(w.near, 2)
    w.go(120)
    can = w.x.lots(w.near)[1]
    w.signal(-1)
    w.go(700)
    want = -4 if can == 4 else 2
    check(w.net() == w.book() == want and w.sent()[0] == ("Close", w.near, -can) and quiet(w), "turned with 2 resting: no entry the other way against what is still held", look(w))
    w.x.rest(w.near, 0)
    w.go(700)
    check(w.net() == w.book() == -4 and quiet(w) and [k for k, *_ in w.sent()].count("New") == 1, "…taken back: the rest closed, then 4 short in one entry", look(w))
    w.signal(-0.5)
    w.go(400)
    w.signal(0)
    w.go(400)
    check(w.net() == w.book() == 0 and quiet(w), "…and out of the short in two", look(w))


def entry_against_all_resting(world, check, reads):
    w = world(lots=N, reads=reads)
    w.x.by_hand(w.near, 2)
    w.x.rest(w.near, 2)
    w.go(120)
    w.signal(-1)
    w.go(700)
    check(not w.sent() and w.net() == 2 and w.book() == 0 and w.errors(), "the user is long 2, all of it resting: no short against it, and told", look(w))


def out_all_resting(world, check, reads):
    w = holding(world, reads)
    w.x.rest(w.near, 4)
    w.go(120)
    can, was = w.x.lots(w.near)[1], told(w)
    w.signal(0)
    w.go(AT_ONCE_S)
    check(w.net() == 4 - can and quiet(w) and (can or not w.sent() and told(w) > was), "the strategy's stop with all 4 resting: what can go goes, else told at once", look(w))
    w.go(1500)
    check(w.net() == w.book() == 4 - can and quiet(w), "…still on the book after 25 minutes", look(w))
    w.x.rest(w.near, 0)
    w.go(400)
    check(w.net() == w.book() == 0 and quiet(w) and sum(q for *_, q in w.sent()) == -4, "…taken back: it goes by itself", look(w))


# ── 4 ────────────────────────────────────────────────────────────────────────
def close_all(world, check, reads):
    w = holding(world, reads, own=2)
    w.signal(0.5)
    w.go(400)
    w.x.sent.clear()
    done = w.press()
    check(done is True and w.sent() == [("Close", w.near, -2)] and w.net() == 2 and w.book() == 0 and not w.errors() and not w.x.refused,
          "暫停並關閉部位 after half was closed: Blave's 2, the user's 2 stay", (done, look(w)))
    w.go(700)
    check(len(w.sent()) == 1 and w.net() == 2 and w.book() == 0 and "ledger_short" not in [k for k, _ in w.errors()], "…nothing after it", look(w))


def close_all_resting(world, check, reads):
    for p in (2, 4):
        w = holding(world, reads) if p == 2 else w
        w.x.rest(w.near, p)
        w.go(120)
        can, was = w.x.lots(w.near)[1], len(w.errors())
        done = w.press()
        check(done is (can == 4) and w.sent() == [("Close", w.near, -can)] * bool(can) and w.net() == w.book() == 4 - can and not w.x.refused and not w.parked(),
              f"暫停並關閉部位 with {p} of the 4 resting: what can go goes, the book keeps the rest", (done, look(w)))
        check((len(w.errors()) > was) == (can < 4), "…what is left is told, a whole close is not", look(w))
        w.x.rest(w.near, 0)
        w.go(700)
        check(w.net() == w.book() == 4 - can, "…taken back while paused: nothing by itself", look(w))
        done = w.press()
        check(done is True and w.net() == w.book() == 0 and not w.x.refused and never_short(w), "…pressed again: the rest", (done, look(w)))
        w.signal(0)
        w.resume()
        w.go(300)
        w.signal(1)
        w.go(400)
        w.x.sent.clear(), w.x.nets.clear()


# ── 5 ────────────────────────────────────────────────────────────────────────
def another_account(world, check, reads):
    w = holding(world, reads)
    w.x.rest(w.near, 1)
    w.go(120)
    first, second = w.x, w.account("7654321")
    second.net[w.near], second.opened[w.near] = 3, 5
    second.rest(w.near, 2)
    w.rebind(KEY2, second)
    w.go(400)
    check(w.book() == 0 and not first.sent and not second.sent, "another account's key, 3 of the user's there, 2 resting: the book starts again", (look(w), first.sent))
    w.guard.clear_halt("web")
    w.signal(0)
    w.go(700)
    w.signal(1)
    w.go(700)
    w.press()
    w.go(400)
    check(not first.sent and not second.sent and second.net == {w.near: 3} and w.book() == 0, "…out, in and 暫停並關閉部位: nothing of theirs is touched on either", (look(w), first.sent))


# ── 6 ────────────────────────────────────────────────────────────────────────
def outcome_unknown(world, check, reads):
    for how in ("filled", "untaken"):
        w = holding(world, reads) if how == "filled" else w
        w.x.rest(w.near, 1)
        w.go(120)
        w.x.answers.append(w.lost_as_sent(how))
        w.signal(0.5)
        w.go(1500)
        check(not w.guard.halted() and not w.x.refused and w.net() in (2, 4), f"half out, {how}, no answer, 1 of the user's resting: nothing stops", look(w))
        w.x.rest(w.near, 0)
        w.go(1500)
        check(w.net() == w.book() == 2 and not w.guard.halted() and quiet(w), "…taken back: 2 closed, 2 on the book", look(w))
        w.signal(0)
        w.go(1500)
        check(w.net() == w.book() == 0 and quiet(w) and never_short(w), "…all out: flat within 25 minutes", look(w))
        w.signal(1)
        w.go(400)
        w.x.sent.clear(), w.x.nets.clear()


def filled_not_listed(world, check, reads):
    """The close filled, no answer came, and 富邦's list does not have it."""
    w = holding(world, reads)
    filled = w.lost_as_sent("filled")

    def answer(x, o, r):
        x.rows.remove(r)
        return filled(x, o, r)
    w.x.answers.append(answer)
    w.signal(0.5)
    w.go(30)
    w.signal(0.25)   # the strategy wants one more out before it is known
    w.go(1500)
    known = reads in ("plain", "held_back")   # the two columns agree: the account tells
    left = 1 if known else 2
    check(w.net() == left and w.book() == (1 if known else N) and quiet(w) and len(w.sent()) == (2 if known else 1),
          "not taken for one that never went: " + ("booked by the account, the one more goes" if known else "4 stay on the book, nothing else goes"), look(w))
    if not known:
        check(told(w) == 2, "…told as it goes unanswered, and once more when nothing tells for 25 minutes", look(w))
        w.x.opened[w.near] = 2   # the columns agree again
        w.go(700)
        check(w.net() == w.book() == 1 and quiet(w) and len(w.sent()) == 2, "…the columns agree again: booked, and the one more goes", look(w))
    w.signal(0)
    w.go(400)
    check(w.net() == w.book() == 0 and quiet(w) and never_short(w), "…all out: flat", look(w))


def lots_shown(world, check, reads):
    w = holding(world, reads)
    w.signal(0.5)
    w.go(400)
    check(w.book() == w.shown() == 2, "half out: the page shows 2 on the account", (look(w), w.shown()))
    w.x.by_hand(w.near, 1)
    w.go(400)
    check(w.book() == 2 and w.shown() == 3 and quiet(w), "…the user buys 1: 3, and 2 of them Blave's", (look(w), w.shown()))


def part_filled(world, check, reads):
    def three(x, o, r):
        x.fill(r, 3)
        r.status = 30   # an IOC: the rest is over
    w = world(lots=N, reads=reads)
    w.go(120)
    w.x.answers.append(three)
    w.signal(1)
    w.go(1500)
    check(w.net() == w.book() == 4 and [q for *_, q in w.sent()] == [4, 1] and quiet(w), "4 asked for, 3 filled: 1 more, no more", look(w))
    w.x.answers.append(three)
    w.signal(0)
    w.go(1500)
    check(w.net() == w.book() == 0 and [q for *_, q in w.sent()][2:] == [-4, -1] and quiet(w) and never_short(w), "…the same out", look(w))


def two_orders(world, check, reads):
    w = world(lots=12, reads=reads)
    w.osj.max_lots = lambda now=None: 10
    w.go(120)
    w.signal(1)
    w.go(400)
    check([q for *_, q in w.sent()] == [10, 2] and w.net() == w.book() == 12, "12 in: 10, then 2", look(w))
    w.signal(0.25)
    w.go(400)
    check(w.net() == w.book() == 3 and quiet(w), "…a quarter kept: 3", look(w))
    done = w.press()
    check(done is True and w.net() == w.book() == 0 and not w.x.refused, "…暫停並關閉部位: flat", (done, look(w)))


SCENARIOS = {f"{f.__name__}:{reads}": (lambda world, check, f=f, reads=reads: f(world, check, reads)) for f in (
    part_out, part_out_then_in, resting_beside_own, resting_taken_back, resting_filled, resting_filled_as_it_goes, resting_changes_as_it_goes,
    turned, entry_against_all_resting, out_all_resting, close_all, close_all_resting, another_account, outcome_unknown, filled_not_listed,
    lots_shown, part_filled, two_orders)
    for reads in Exchange.READS}
if __name__ == "__main__":
    main(os.path.abspath(__file__), SCENARIOS)
