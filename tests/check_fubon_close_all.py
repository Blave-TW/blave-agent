"""富邦期貨, the whole path (tests/_fubon_world.py): 暫停並關閉部位 (manager/flatten.py as its own process would run it), and the line
to 富邦 lost while 1 lot is held. One lot throughout, whatever the cap is.

1. The press: one close, the book and the account flat, the user's own lots stay, nothing sent while paused.
2. The line goes as the close is sent: the outcome is asked for, not guessed; a second press before it is known sends nothing.
3. The two lot columns do not make a count, or none of the lots can be closed, at the press: not sent, told; nothing goes by itself later, a press once it can closes it.
4. Paused and not read: told while Blave holds a lot. The line lost and back, the signal as it was or turned meanwhile: no order twice, nothing bought back or written off.
5. An entry or a close on its way when the line goes: booked once if it filled, sent once more if it did not.

Not covered: the reconciler's own rounds while flatten.py runs (one after the other here), more than one lot.

Run: cd blave-agent && .venv/bin/python tests/check_fubon_close_all.py [scenario …]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fubon_world import main  # noqa: E402
from check_fubon_whole_path import all_of, holding, words  # noqa: E402

NOT_READ = "還沒讀到最新的部位，這次沒有平倉"
NO_CLOSE = "微台的停損、平倉送不出去"
NO_REPORT = "富邦還沒回報平倉有沒有成交"


def kinds(w):
    return [k for k, _ in w.errors()]


# ── 1 ────────────────────────────────────────────────────────────────────────
def press(world, check):
    w = holding(world)
    done = w.press()
    check(done is True and w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0 and w.guard.halted() and not w.errors(),
          "one close of 1 lot, flat, paused, nothing told as a failure", (done, all_of(w)))
    w.go(700)
    w.signal(-1)
    w.go(700)
    w.signal(1)
    w.go(700)
    check(len(w.sent()) == 1 and w.net() == w.book() == 0 and not w.parked() and not w.errors(), "…paused: the signal turns twice, nothing goes", all_of(w))
    check(w.press() is True and len(w.sent()) == 1, "…pressed again with nothing held: nothing goes", all_of(w))


def press_beside_own(world, check):
    w = holding(world)
    w.x.by_hand(w.near, 2)
    w.x.by_hand(w.far, -1)
    w.go(120)
    done = w.press()
    w.go(700)
    check(done is True and w.sent() == [("Close", w.near, -1)] and w.x.net == {w.near: 2, w.far: -1} and w.book() == 0 and not w.errors(),
          "the user holds 2 of the month and 1 short of the next: only Blave's 1 goes", (done, all_of(w)))


# ── 2 ────────────────────────────────────────────────────────────────────────
def _press_lost(world, check, how):
    w = holding(world)
    w.x.answers.append(w.lost_as_sent(how))
    done = w.press()
    left = 0 if how == "filled" else 1
    check(done is False and w.last["ok"] is False and len(w.sent()) == 1 and w.book() == 1 and w.parked() and kinds(w) == ["close_unconfirmed"] and NO_REPORT in words(w),
          f"{how}: not booked as closed, told that the result is not in", (done, all_of(w)))
    check(w.press() is False and len(w.sent()) == 1 and NOT_READ in words(w), "…pressed again at once: not sent, and told why", all_of(w))
    w.go(700)
    check(w.exits == [7] and not w.parked() and len(w.sent()) == 1 and w.net() == w.book() == left and w.guard.halted() and "ledger_short" not in kinds(w),
          f"…the line is back: the book is the account's {left}, by that order and not as a close by hand; no second one by itself", (w.exits, all_of(w)))
    row = w.read("manager/order_errors.json")[0]
    check(bool(row.get("still_open")) == bool(left), "…the row says whether it is still open", row)
    done = w.press()
    check(done is True and w.sent() == [("Close", w.near, -1)] * (1 + left) and w.net() == w.book() == 0, "…pressed again: what is left goes, once", (done, all_of(w)))
    w.signal(0)
    w.resume()
    w.go(700)
    check(w.net() == w.book() == 0 and len(w.sent()) == 1 + left and min(n.get(w.near, 0) for n in w.x.nets) == 0, "…started again: flat, never short", all_of(w))


def press_lost_filled(world, check):
    _press_lost(world, check, "filled")


def press_lost_unfilled(world, check):
    _press_lost(world, check, "unfilled")


def press_lost_untaken(world, check):
    _press_lost(world, check, "untaken")


def press_lost_beside_own(world, check):
    for how in ("filled", "untaken"):
        w = holding(world) if how == "filled" else w
        w.x.by_hand(w.near, 2)
        w.go(120)
        w.x.answers.append(w.lost_as_sent(how))
        w.press()
        w.go(90)
        w.press()
        check(len(w.sent()) == 1 and (w.book() == 0 and not w.parked() if how == "filled" else "上一筆單的結果還沒確定" in words(w)),
              f"{how}, the user holds 2 there: pressed again 90 s on, nothing goes, and " + ("the fill is booked already" if how == "filled" else "told why"), all_of(w))
        for _ in range(3):
            w.go(300)
            w.press()
        w.go(300)
        check(w.x.net == {w.near: 2} and w.book() == 0 and len(w.sent()) == (1 if how == "filled" else 2),
              "…pressed three times more once it is known: theirs stay, Blave's is closed", all_of(w))
        w.x.by_hand(w.near, -2)
        w.signal(0)
        w.resume()
        w.go(300)
        w.signal(1)
        w.go(300)
        w.x.sent.clear()


# ── 3 ────────────────────────────────────────────────────────────────────────
def press_columns_differ(world, check):
    w = holding(world)
    for shown, why in (((1, 2), NOT_READ), ((1, 0), NO_CLOSE)):
        _press_columns_differ(w, check, shown, why)
        w.signal(0)
        w.resume()
        w.go(300)
        w.signal(1)
        w.go(300)
        w.x.sent.clear()
        w.write("manager/order_errors.json", [])


def _press_columns_differ(w, check, shown, why):
    w.events.clear()
    w.x.columns[w.near] = shown
    w.go(70)
    done = w.press()
    notices = [25, 30] if shown == (1, 2) else []   # the account not read, Blave's lot open: told though paused
    said = lambda: [kw["minutes"] for kind, _, kw in w.events if kind == "exchange_unreachable"]   # noqa: E731
    check(done is False and not w.sent() and w.book() == 1 and len(w.errors()) == 1 and why in words(w),
          f"{shown[0]} held and {shown[1]} tradable since a minute: not sent, told, the lot stays on the book", (done, all_of(w)))
    w.go(2000)
    check(not w.sent() and w.book() == 1 and len(w.errors()) == 1 and said() == notices and len(w.events) == len(notices), f"…they stay so for half an hour: that row, and the notices {notices}", (all_of(w), w.events))
    w.x.columns.clear()
    w.go(1000)
    check(not w.sent() and w.net() == w.book() == 1 and w.guard.halted() and len(w.errors()) == 1 and len(w.events) == len(notices) and not w.tg,
          "…they agree again: paused, so it is not closed by itself, and nothing says that it can be now", (all_of(w), w.events, w.tg))
    done = w.press()
    check(done is True and w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0, "…pressed again: closed", (done, all_of(w)))


def press_as_columns_differ(world, check):
    w = holding(world)
    for shown, why in (((1, 2), "富邦的微台口數對不上，先不送，對上再照訊號送。"), ((1, 0), NO_CLOSE)):
        w.x.columns[w.near] = shown   # the read before the send is the first to see it
        done = w.press()
        check(done is False and not w.sent() and w.book() == 1 and not w.parked() and len(w.errors()) == 1 and why in words(w),
              f"{shown[0]} held and {shown[1]} tradable in the read before the send: not sent, told, the lot stays on the book", (done, all_of(w)))
        w.x.columns.clear()
        w.go(120)
        check(w.press() is True and w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0, "…pressed again once they agree: closed", all_of(w))
        w.signal(0)
        w.resume()
        w.go(300)
        w.signal(1)
        w.go(300)
        w.x.sent.clear()
        w.write("manager/order_errors.json", [])


def paused_not_read(world, check):
    """The account does not read for over half an hour while paused: told as long as Blave holds a lot, the user's own are not one."""
    w = holding(world)
    said = lambda: [kw["minutes"] for kind, _, kw in w.events if kind == "exchange_unreachable"]   # noqa: E731
    w.guard.trip_halt("paused", "web")
    w.x.by_hand(w.near, 2)
    w.go(120)
    w.events.clear()
    w.line_lost(3000)
    w.go(3000)
    check(not w.sent() and w.book() == 1 and said() == [25, 30], "Blave holds 1: told at 25 and 30 minutes, nothing sent", (all_of(w), w.events))
    w.go(900)
    done = w.press()
    check(done is True and w.sent() == [("Close", w.near, -1)] and w.book() == 0 and w.x.net == {w.near: 2}, "…back, pressed: only that 1 goes", (done, all_of(w)))
    w.go(300)
    w.events.clear()
    w.line_lost(3000)
    w.go(3000)
    check(len(w.sent()) == 1 and not said(), "Blave holds none, the user 2: no notice while paused", (all_of(w), w.events))


# ── 4 ────────────────────────────────────────────────────────────────────────
def line_back(world, check):
    w = holding(world)
    w.line_lost()
    w.go(900)
    check(w.exits == [7] and not w.sent() and w.net() == w.book() == 1 and not w.errors() and not w.guard.halted() and not w.events,
          "lost for a moment: no order, the lot is Blave's, nothing told", (w.exits, all_of(w), w.events))
    w.line_lost(600)
    w.go(400)
    check(w.press() is False and not w.sent() and w.book() == 1 and NOT_READ in words(w), "no login goes through: a press sends nothing, and says so", all_of(w))
    w.resume()
    w.go(1500)
    check(not w.sent() and w.net() == w.book() == 1 and "ledger_short" not in kinds(w), "…back after 10 minutes: no order, nothing written off", all_of(w))
    w.signal(0)
    w.go(400)
    check(w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0, "…the signal out then: the close goes, once", all_of(w))


def line_back_blank(world, check):
    w = holding(world)
    w.x.blank = True
    w.line_lost()
    w.go(1500)
    check(not w.sent() and w.book() == 1 and "ledger_short" not in kinds(w), "back, but the positions read empty with margin in use: not taken for a flat account", all_of(w))
    w.x.blank = False
    w.go(400)
    w.x.blank = w.x.no_margin = True
    w.line_lost()
    for _ in range(5):   # the strategy writes its state again: a round each time
        w.go(5)
        w.signal(1)
    w.x.blank = w.x.no_margin = False
    w.go(900)
    check(not w.sent() and w.net() == w.book() == 1 and "ledger_short" not in kinds(w), "…the first read after the login empty, the next right: nothing bought back or written off", all_of(w))
    w.x.blank = w.x.no_margin = True
    w.line_lost()
    w.go(500)
    w.x.blank = w.x.no_margin = False
    w.go(900)
    check(not w.sent() and w.net() == w.book() == 1 and "ledger_short" not in kinds(w), "…both empty for 8 minutes: the same", all_of(w))
    w.x.blank = w.x.no_margin = True
    w.line_lost()
    w.go(1200)
    w.x.blank = w.x.no_margin = False
    w.go(900)
    check(not w.sent() and w.net() == w.book() == 1 and "ledger_short" not in kinds(w), "…both empty for 20 minutes: the same", all_of(w))


def line_back_turned(world, check):
    w = holding(world)
    w.line_lost()
    w.go(10)
    w.signal(0)
    w.go(900)
    check(w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0 and not w.errors(), "the signal out while the line was gone: closed once it is back, once", all_of(w))
    w.signal(1)
    w.line_lost()
    w.go(900)
    check(w.sent()[1:] == [("New", w.near, 1)] and w.net() == w.book() == 1 and not w.errors(), "…in while it was gone: 1 lot in", all_of(w))


# ── 5 ────────────────────────────────────────────────────────────────────────
def _order_lost(world, check, signal, how):
    w = holding(world)
    if signal:
        w.signal(0)
        w.go(300)
        w.x.sent.clear()
    one = ("New", w.near, 1) if signal else ("Close", w.near, -1)
    w.x.answers.append(w.lost_as_sent(how))
    w.signal(signal)
    w.go(1500)
    check(w.sent() == [one] * (1 if how == "filled" else 2) and w.net() == w.book() == signal and not w.parked(),
          f"{one[0]}, {how}, the line lost as it was sent: " + ("booked, not sent again" if how == "filled" else "sent once more"), all_of(w))
    check({n.get(w.near, 0) for n in w.x.nets} <= {0, 1} and "ledger_short" not in kinds(w), "…never 2, never short, nothing read as traded by hand", (w.x.nets, w.errors()))


def entry_lost(world, check):
    _order_lost(world, check, 1, "filled")


def entry_lost_untaken(world, check):
    _order_lost(world, check, 1, "untaken")


def close_lost(world, check):
    _order_lost(world, check, 0, "filled")


def close_lost_untaken(world, check):
    _order_lost(world, check, 0, "untaken")


SCENARIOS = {f.__name__: f for f in (
    press, press_beside_own, press_lost_filled, press_lost_unfilled, press_lost_untaken, press_lost_beside_own, press_columns_differ,
    press_as_columns_differ, paused_not_read, line_back, line_back_blank, line_back_turned, entry_lost, entry_lost_untaken, close_lost, close_lost_untaken)}
if __name__ == "__main__":
    main(os.path.abspath(__file__), SCENARIOS)
