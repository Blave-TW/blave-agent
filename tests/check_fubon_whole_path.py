"""富邦期貨, the whole path (tests/_fubon_world.py): the user's own lots beside Blave's 1 lot, a turn, another key, and an account
that does not read. Everything but the last section holds one lot at most, whatever one order may hold.

1. The user's own lots of the same month and of another one are never closed, added to or opened into.
2. Blave's lot closed by hand: never a close that would turn the account round, never bought back without a new signal.
3. A turn: the close, then the entry, and nothing told as a failure.
4. An entry against the user's own lots, and a close the account no longer has the lots for: not sent.
5. Another account's key: its lots are not the book's. The same account's new key: the book stays.
6. The two lot columns differ: no order at all, told, and the close goes once they agree.
7. Several lots (for later: Fubon holds one lot at most for now; the cap here is this test's own).

Run: cd blave-agent && .venv/bin/python tests/check_fubon_whole_path.py [scenario …]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fubon_world import KEY2, main  # noqa: E402

OWN_MONTH = "你在富邦 app 自己持有"
AGAINST = "有反向的"


def words(w):
    return " / ".join(text for _, text in w.errors())


def all_of(w):
    return w.sent(), w.x.net, w.book(), w.errors(), w.outcomes[-4:], w.parked()


def holding(world, **k):
    """Blave holds its 1 lot, everything read since."""
    w = world(**k)
    w.go(120)
    w.signal(1)
    w.go(200)
    assert w.sent() == [("New", w.near, 1)] and w.net() == w.book() == 1, all_of(w)
    w.x.sent.clear(), w.x.sent_at.clear()
    return w


# ── 1 ────────────────────────────────────────────────────────────────────────
def own_lots_first(world, check):
    w = world()
    w.x.by_hand(w.near, 2)
    w.go(120)
    w.signal(1)
    w.go(700)
    check(not w.sent() and w.net() == 2 and w.book() == 0 and OWN_MONTH in words(w), "the user holds 2 of the month: no entry into it, and told", all_of(w))
    w.signal(0)
    w.go(700)
    check(not w.sent() and w.net() == 2, "…the signal out: theirs are not closed", all_of(w))
    w.signal(1)
    w.x.by_hand(w.near, -2)
    w.go(700)
    check(w.sent() == [("New", w.near, 1)] and w.net() == w.book() == 1, "…they closed theirs: the entry goes, 1 lot", all_of(w))


def own_lots_later(world, check):
    for own in (1, 3):
        w = holding(world) if own == 1 else w
        w.x.by_hand(w.near, own - (w.net() - w.book()))
        w.go(400)
        check(not w.sent() and w.book() == 1, f"the user buys {own} beside Blave's: nothing sent", all_of(w))
        w.signal(0)
        w.go(400)
        check(w.sent() == [("Close", w.near, -1)] and w.net() == own and w.book() == 0 and not w.errors(), f"…the signal out: 1 closed, their {own} stay", all_of(w))
        w.signal(1)
        w.go(400)
        check(len(w.sent()) == 1 and w.net() == own and OWN_MONTH in words(w), "…back in: not into their month", all_of(w))
        w.x.by_hand(w.near, -own)
        w.go(700)
        check(w.net() == w.book() == 1, "…they closed theirs: the entry goes", all_of(w))
        w.x.sent.clear()
        os.remove("manager/order_errors.json")


def own_other_month(world, check):
    for own in (2, -2):
        w = world() if own == 2 else w
        w.x.by_hand(w.far, own - w.net(w.far))
        w.go(120)
        w.x.sent.clear()
        for position, want in ((1, 1), (0, 0), (-1, -1), (0, 0)):
            w.signal(position)
            w.go(300)
            check(w.net() == w.book() == want and w.net(w.far) == own, f"the user holds {own:+d} of the next month, the signal {position:+d}: only this month moves", all_of(w))
        check({c for _, c, _ in w.sent()} == {w.near} and len(w.sent()) == 4 and not w.errors(), "…four orders, all of this month, nothing told as a failure", all_of(w))


# ── 2 ────────────────────────────────────────────────────────────────────────
def closed_by_hand(world, check):
    w = holding(world)
    w.x.by_hand(w.near, -1)
    w.go(1800)
    check(not w.sent() and w.net() == w.book() == 0 and [k for k, _ in w.errors()] == ["ledger_short"], "closed by hand, the signal still in: off the book, told once, not bought back", all_of(w))
    w.signal(0)
    w.go(600)
    check(not w.sent() and w.net() == 0, "…the signal out: nothing to close, nothing sent", all_of(w))
    w.signal(1)
    w.go(300)
    check(w.sent() == [("New", w.near, 1)] and w.net() == w.book() == 1, "…a new signal: in again", all_of(w))


def closed_by_hand_then_out(world, check):
    w = holding(world)
    for s in (0, 5, 20, 45, 65, 130, 400):   # before, between and after the reads that show it
        w.x.by_hand(w.near, -1)
        s and w.go(s)
        w.signal(0)
        w.go(900)
        check(not w.sent() and w.net() == w.book() == 0 and not w.guard.halted(), f"closed by hand {s} s before the signal goes out: no close is sent", all_of(w))
        w.signal(1)
        w.go(300)
        w.x.sent.clear()
    check(min(n.get(w.near, 0) for n in w.x.nets) == 0, "…never short", w.x.nets)


def closed_by_hand_then_turned(world, check):
    for s in (0, 45, 400):
        w = holding(world) if s == 0 else w
        w.x.by_hand(w.near, -1)
        s and w.go(s)
        w.signal(-1)
        w.go(1200)
        check(w.sent() == [("New", w.near, -1)] and w.net() == w.book() == -1, f"closed by hand {s} s before the signal turns: no close, 1 short, not 2", all_of(w))
        w.signal(1)
        w.go(300)
        w.x.sent.clear()
    check({n.get(w.near, 0) for n in w.x.nets} == {-1, 0, 1}, "…never more than 1 either way", w.x.nets)


def sold_past_flat(world, check):
    w = holding(world)
    w.x.by_hand(w.near, -2)
    w.go(400)
    w.signal(0)
    w.go(1200)
    check(not w.sent() and w.net() == -1 and w.book() == 0 and [k for k, _ in w.errors()] == ["ledger_short"], "the user sells 2 over Blave's 1: their short is not touched, Blave's is off the book", all_of(w))
    w.signal(1)
    w.go(700)
    check(not w.sent() and w.net() == -1 and w.book() == 0 and AGAINST in words(w), "…a new signal: the entry would close theirs, so it is not sent, and told", all_of(w))


# ── 3 ────────────────────────────────────────────────────────────────────────
def turned(world, check):
    w = holding(world)
    for position in (-1, 1):
        w.signal(position)
        w.go(300)
        check(w.sent() == [("Close", w.near, position), ("New", w.near, position)] and w.net() == w.book() == position, f"turned to {position:+d}: closed, then entered", all_of(w))
        gap = w.x.sent_at[1] - w.x.sent_at[0]
        check(w.vault.ORDER_SETTLE_S <= gap <= 90, "…the entry waits for a read begun after the close has settled, and no longer", gap)
        check(not w.errors() and not w.parked() and not w.tg_failures(), "…nothing told as a failure", (w.errors(), w.parked(), w.tg))
        w.x.sent.clear(), w.x.sent_at.clear()


# ── 4 ────────────────────────────────────────────────────────────────────────
def entry_against(world, check):
    w = world()
    w.x.by_hand(w.near, -1)
    w.go(120)
    w.signal(1)
    w.go(700)
    check(not w.sent() and w.net() == -1 and w.book() == 0 and not w.parked() and AGAINST in words(w), "the user is short 1: the entry is not sent, nothing booked, told", all_of(w))
    w.x.by_hand(w.near, 1)
    w.go(700)
    check(w.sent() == [("New", w.near, 1)] and w.net() == w.book() == 1, "…they closed it: the entry goes", all_of(w))
    w.signal(0)
    w.go(300)
    w.x.sent.clear()
    w.signal(1)
    w.as_it_goes(lambda: w.x.by_hand(w.near, -1))
    w.go(300)
    check(not w.sent() and w.net() == -1 and w.book() == 0, "sold in the app as the entry is on its way: not sent either", all_of(w))


def close_too_many(world, check):
    w = holding(world)
    w.signal(0)
    w.as_it_goes(lambda: w.x.by_hand(w.near, -1))
    w.go(1200)
    check(not w.sent() and w.net() == w.book() == 0 and not w.guard.halted() and not w.parked(), "closed by hand as Blave's close is on its way: not sent, the book flat", all_of(w))
    w.signal(1)
    w.go(300)
    check(w.sent() == [("New", w.near, 1)] and w.book() == 1, "…a new signal: in again", all_of(w))
    w.x.sent.clear()
    w.signal(0)
    w.as_it_goes(lambda: w.x.by_hand(w.near, -3))
    w.go(1200)
    check(not w.sent() and w.net() == -2 and w.book() == 0, "…sold past flat as it is on its way: a close would add to theirs, not sent", all_of(w))


# ── 5 ────────────────────────────────────────────────────────────────────────
def another_account(world, check):
    w = holding(world)
    first, second = w.x, w.account("7654321")
    second.net[w.near] = 1   # the user's own there: the same month, side and size as the book's
    w.rebind(KEY2, second)
    w.go(400)
    check(w.guard.halted() and "another fubon account" in str(w.guard.halt_info()) and w.book() == 0, "another account's key: the book starts again, trading stops and says why", (w.guard.halt_info(), all_of(w)))
    w.signal(0)
    w.go(400)
    check(not first.sent and not second.sent and second.net == {w.near: 1}, "…the signal out: the lot there is not closed", (first.sent, second.sent, second.net))
    w.guard.clear_halt("web")
    w.go(700)
    check(not second.sent and second.net == {w.near: 1}, "…nor once trading is started", all_of(w))
    w.signal(1)
    w.go(700)
    check(not second.sent and OWN_MONTH in words(w), "…a new signal: not into the user's month", all_of(w))
    second.by_hand(w.near, -1)
    w.go(700)
    check(w.sent() == [("New", w.near, 1)] and second.net == {w.near: 1} and w.book() == 1, "…they closed it: the entry goes, on this account", all_of(w))
    check(not first.sent and first.net == {w.near: 1}, "…the account before was sent nothing", (first.sent, first.net))


def another_key(world, check):
    w = holding(world)
    w.rebind(KEY2)
    w.go(400)
    check(not w.sent() and w.book() == 1 and not w.guard.halted() and not w.errors(), "the same account's new key: the book stays, nothing stops", (all_of(w), w.guard.halt_info()))
    w.signal(0)
    w.go(300)
    check(w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0, "…and Blave's lot is closed by it", all_of(w))


# ── 6 ────────────────────────────────────────────────────────────────────────
def columns_differ(world, check):
    for shown in ((1, 2), (0, 1)):   # (held, tradable) of the row, the account holding 1: more tradable than held is no count
        w = holding(world) if shown == (1, 2) else w
        began = w.clock.t
        w.x.columns[w.near] = shown
        w.events.clear()
        w.go(70)
        w.signal(0)
        w.go(1300)
        check(not w.sent() and w.book() == 1 and not w.guard.halted() and not w.errors() and not w.events,
              f"the row says {shown[0]} held and {shown[1]} tradable: the account is not read, no close, no pause, nothing written off", (all_of(w), w.events))
        w.go(600)
        got = [(kind, kw["venue"], kw["minutes"]) for kind, _, kw in w.events]
        check(got == [("exchange_unreachable", "fubon", 25), ("exchange_unreachable", "fubon", 30)]
              and all(0 <= at - began - 60 * kw["minutes"] <= 120 for _, at, kw in w.events), "…told at 25 minutes and, as the urgent notice, at 30", (w.events, began))
        w.signal(1)
        w.go(300)
        check(not w.sent(), "…nor an entry", all_of(w))
        w.signal(0)
        w.x.columns.clear()
        w.go(400)
        check(w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0, "…they agree again: the close goes, once", all_of(w))
        check([k for k, *_ in w.events][2:] == ["exchange_recovered"], "…and that it reads again is told", w.events)
        w.signal(1)
        w.go(300)
        w.x.sent.clear()


def columns_differ_as_it_goes(world, check):
    for shown in ((1, 2), (1, 0)):
        w = holding(world) if shown == (1, 2) else w
        w.signal(0)
        w.as_it_goes(lambda: w.x.columns.update({w.near: shown}))
        w.go(300)
        check(not w.sent() and w.book() == 1 and not w.parked() and not w.guard.halted(),
              f"{shown[0]} held and {shown[1]} tradable in the read before the send: the close is not sent, the lot stays on the book", all_of(w))
        w.x.columns.clear()
        w.go(400)
        check(w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0, "…they agree again: it goes", all_of(w))
        w.signal(1)
        w.go(300)
        w.x.sent.clear()


def none_can_be_closed(world, check):
    w = holding(world)
    w.x.columns[w.near] = (1, 0)
    w.go(1500)
    check(not w.sent() and w.book() == 1 and not w.guard.halted() and not w.errors() and not w.events and not w.tg, "1 held and 0 tradable, no close wanted: nothing told", (all_of(w), w.events, w.tg))
    w.signal(0)
    w.go(130)
    loud = [r for r in w.read("manager/order_errors.json", []) if not r.get("silent")]
    check(not w.sent() and w.book() == 1 and not w.guard.halted() and len(loud) == len(w.tg) == 1 and loud[0]["wont_clear"] == "reduce" and "富邦 app" in w.tg[0],
          "…a close wanted: not sent, told within two minutes, no pause", (all_of(w), w.tg))
    w.go(4000)
    check(not w.sent() and w.book() == 1 and not w.guard.halted() and len(w.tg) == 1 and not w.events, "…an hour on: told once", (all_of(w), w.tg, w.events))
    w.x.columns.clear()
    w.go(90)
    check(w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0, "…it can be closed again: it goes within a minute or so, once", all_of(w))


def more_held_than_tradable(world, check):
    for shown in ((2, 1), (10, 1)):
        w = holding(world) if shown == (2, 1) else w
        w.x.columns[w.near] = shown
        w.go(1500)
        check(not w.sent() and w.book() == 1 and not w.guard.halted() and not w.errors() and not w.events, f"{shown[0]} held and {shown[1]} tradable, the book 1: nothing sent, nothing told", (all_of(w), w.events))
        w.signal(0)
        w.go(130)
        check(w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0 and not w.errors(), "…out: the 1 goes", all_of(w))
        w.x.columns.clear()
        w.signal(1)
        w.go(300)
        w.x.sent.clear()


# ── 7. for later: several lots ───────────────────────────────────────────────
def several_lots(world, check):
    w = world(lots=3)
    w.osj.max_lots = lambda now=None: 10
    w.go(120)
    w.signal(1)
    w.go(300)
    check(w.sent() == [("New", w.near, 3)] and w.net() == w.book() == 3, "3 in", all_of(w))
    w.x.sent.clear()
    w.signal(0)
    w.as_it_goes(lambda: w.x.by_hand(w.near, -2))
    w.go(1200)
    check(w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0, "2 closed by hand as the close of 3 is on its way: that one is not sent, the next is of the 1 left", all_of(w))
    w.signal(1)
    w.go(300)
    w.x.sent.clear()
    w.x.by_hand(w.near, 2)
    w.go(120)
    w.signal(-1)
    w.go(400)
    check(w.sent() == [("Close", w.near, -3)] and w.net() == 2 and w.book() == 0, "turned beside the user's 2: Blave's 3 closed, no entry against theirs", all_of(w))
    check(min(n.get(w.near, 0) for n in w.x.nets) == 0, "…never short", w.x.nets)


SCENARIOS = {f.__name__: f for f in (
    own_lots_first, own_lots_later, own_other_month, closed_by_hand, closed_by_hand_then_out, closed_by_hand_then_turned, sold_past_flat, turned,
    entry_against, close_too_many, another_account, another_key, columns_differ, columns_differ_as_it_goes, none_can_be_closed, more_held_than_tradable, several_lots)}
if __name__ == "__main__":
    main(os.path.abspath(__file__), SCENARIOS)
