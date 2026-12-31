"""富邦期貨: what became of an order whose answer never came, and what is told while the account does not read, the whole path
(tests/_fubon_world.py). The lot columns are of the kind that cannot tell by themselves ("both").

1. 富邦's list not read is not an order that is not in it. 2. One order listed in two rows. 3. Never told: said once, nothing sent.
4. Ended between the book and the park file: taken once. 5. Paused with lots open: still told. 6. The margin follows a fill.

Run: cd blave-agent && .venv/bin/python tests/check_fubon_told.py [scenario …]"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fubon_world import main  # noqa: E402

NEVER = "一直查不到微台"


def look(w):
    return {"sent": w.sent(), "net": w.net(), "book": w.book(), "parked": w.parked(), "halt": w.guard.halt_info(), "errors": w.errors(), "events": w.events}


def holding(world, lots=2):
    w = world(lots=lots, reads="both")
    w.vault.MAX_HOLD_LOTS = 99
    w.go(120)
    w.signal(1)
    w.go(200)
    assert w.net() == w.book() == lots and not w.errors(), look(w)
    w.x.sent.clear(), w.x.nets.clear()
    return w


def list_fails(w):
    """The order list raises until the returned function is called."""
    real = w.x.futopt.get_order_results

    def broken(_a):
        raise RuntimeError("no answer")
    w.x.futopt.get_order_results = broken
    return lambda: setattr(w.x.futopt, "get_order_results", real)


def list_not_read(world, check):
    for how in ("filled", "untaken"):
        w = holding(world) if how == "filled" else w
        w.x.rest(w.near, 1)   # the two columns differ
        w.x.rest(w.near, 0)
        back = list_fails(w)
        w.x.answers.append(w.lost_as_sent(how))
        w.signal(0.5)
        w.go(600)
        first = ("Close", w.near, -1)
        settled = how == "filled"
        check(w.sent() == [first] and w.net() == (1 if settled else 2), f"{how}: 10 minutes with no list, nothing sent again", look(w))
        check(not w.guard.halted() and "ledger_short" not in [k for k, _ in w.errors()], "…no pause, not read as closed by hand", look(w))
        back()
        w.go(600)
        check(w.sent() == [first] * (1 if settled else 2) and w.net() == w.book() == 1 and not w.parked(),
              "…the list reads: " + ("booked, once" if settled else "never there, so it goes again, once"), look(w))
        w.signal(1)
        w.go(300)
        assert w.net() == w.book() == 2, look(w)
        w.x.sent.clear()


def two_rows(world, check):
    w = holding(world, lots=3)

    def split(x, o, r):
        """富邦 lists it as two rows, 2 lots and 1, each with a serial number."""
        x.fill(r, 3, report=False)
        r.lot = r.after_lot = r.filled_lot = 2
        other = copy.copy(r)
        other.seq_no, other.lot, other.after_lot, other.filled_lot = r.seq_no[:-1] + "x", 1, 1, 1
        x.rows.append(other)
        w.line_lost()
        raise RuntimeError("connection lost")
    w.x.answers.append(split)
    w.signal(0)
    began, took = w.clock.t, None
    for _ in range(180):
        w.go(5)
        if took is None and w.sent() and not w.parked():
            took = w.clock.t - began
    check(took is not None and took <= 180, f"the line lost as it was sent, back at once: known within 3 minutes ({took and round(took)} s)", took)
    check(w.sent() == [("Close", w.near, -3)] and w.net() == w.book() == 0 and not w.parked() and [k for k, _ in w.errors()] == ["order_unconfirmed"], "a close of 3 in two rows: 3 off the book, nothing sent again", look(w))


def never_told(world, check):
    w = holding(world)
    list_fails(w)
    w.x.reads = "both"
    w.x.columns[w.near] = (2, 1)
    w.go(120)
    w.x.answers.append(w.lost_as_sent("untaken"))
    w.signal(0)
    w.go(900)
    check(NEVER not in str(w.errors()), "15 minutes: not yet", look(w))
    w.go(600)
    check(str(w.errors()).count(NEVER) == 1 and len(w.sent()) == 1 and w.book() == 2 and w.parked(), "25 minutes: told, the lots stay on the book, nothing sent again", look(w))
    late = [e for e in w.read("manager/order_errors.json", []) if NEVER in e.get("error", "")]
    check([(e.get("overdue"), e.get("reduce_only")) for e in late] == [(True, True)], "…the row says so, for the pages", late)
    w.signal(1)
    w.go(1800)
    w.signal(0)
    w.go(1800)
    check(str(w.errors()).count(NEVER) == 1 and len(w.sent()) == 1 and not w.guard.halted(), "…an hour more, the signal turning twice: told once, nothing sent", look(w))


def ended_before_saved(world, check):
    class Ended(BaseException):
        pass
    w = holding(world)
    w.x.answers.append(w.lost_as_sent("filled"))
    w.signal(0.5)
    w.go(20)
    real, died = w.rec._save_claimed, []

    def ends(*a, **k):
        died.append(w.book())
        raise Ended
    w.rec._save_claimed = ends
    try:
        w.go(900)
    except Ended:
        pass
    w.rec._save_claimed = real
    check(died == [1] and w.parked(), "the process ends with the fill booked and the park file as it was", (died, look(w)))
    w.go(1200)
    check(w.net() == w.book() == 1 and len(w.sent()) == 1 and not w.parked() and not w.guard.halted(), "…started again: 1 off the book in all, nothing sent", look(w))


def paused_and_unread(world, check):
    w = holding(world)
    w.guard.trip_halt("user", "web")
    w.go(120)
    w.x.down = True
    w.line_lost()
    w.go(2100)
    got = [(k, kw["minutes"]) for k, _, kw in w.events]
    check(got == [("exchange_unreachable", 25), ("exchange_unreachable", 30)] and not w.sent(), "paused, 2 lots open, no login: told at 25 and at 30 minutes", look(w))
    w.x.down = False
    w.go(2400)
    w.resume()
    w.signal(0)
    w.go(400)
    assert w.net() == w.book() == 0, look(w)
    w.guard.trip_halt("user", "web")
    w.go(120)
    w.events.clear()
    w.x.down = True
    w.line_lost()
    w.go(2100)
    check(not w.events, "…paused with nothing open: not told", look(w))


def margin_follows(world, check):
    w = world(lots=1, reads="both")
    w.go(120)
    asked = []
    real = w.x.futopt_accounting.query_margin_equity
    w.x.futopt_accounting.query_margin_equity = lambda a: asked.append(w.clock.t) or real(a)
    snap = lambda: w.read("state/fubon_account.json", {}).get("initial_margin")   # noqa: E731
    check(snap() == 0.0, "flat: none in use", snap())
    w.signal(1)
    w.go(75)
    check(w.net() == 1 and snap() == 20000.0, "1 lot in: the margin in use shows within 75 seconds", (look(w), snap()))
    w.signal(0)
    w.go(75)
    check(w.net() == 0 and snap() == 0.0 and len(asked) <= 6, "…out: gone as soon, and it is not asked for over and over", (look(w), snap(), len(asked)))


def tag_noted(world, check):
    """Whether 富邦 gives an order's user_def back as it was sent is written down once, no value with it, and changes nothing."""
    w = world(lots=1, reads="plain")
    w.go(120)
    real, audit, how = w.x.futopt.get_order_results, w.guard.audit, [None]

    def listed(a):
        r = real(a)
        r.data = [type(o)(**{**vars(o), "user_def": how[0](o.user_def)}) for o in r.data if how[0](o.user_def) is not None]
        return r

    def broken(event, **kw):
        if event == "fubon_tag_seen":
            raise OSError("disk full")
        return audit(event, **kw)
    w.x.futopt.get_order_results = listed
    at, sent = 1, []
    for name, change, note, want in (("as sent", lambda m: m, audit, ("same", "list")), ("in capitals", str.upper, audit, ("different", "list")),
                                     ("cut", lambda m: m[:4], audit, ("different", "list")), ("with a space", lambda m: m + " ", audit, ("different", "list")),
                                     ("blank", lambda m: "", audit, ("blank", "list")), ("in the reports only", lambda m: None, audit, ("same", "report")),
                                     ("not to be written", lambda m: m, broken, None)):
        how[0], w.guard.audit = change, note
        with open("state/audit.jsonl", encoding="utf-8") as f:
            before = len(f.readlines())
        w.signal(at)
        w.go(200)
        sent.append(("New" if at else "Close", w.near, 1 if at else -1))
        with open("state/audit.jsonl", encoding="utf-8") as f:
            rows = [json.loads(x) for x in f.readlines()[before:] if "fubon_tag_seen" in x]
        check([{k: v for k, v in r.items() if k != "ts"} for r in rows] == ([{"event": "fubon_tag_seen", "tag": want[0], "source": want[1]}] if want else []),
              f"the tag comes back {name}: {want}, once", rows)
        check(w.sent() == sent and w.net() == w.book() == at and not w.parked() and not w.errors(), "…the order as ever", look(w))
        at = 1 - at


SCENARIOS = {f.__name__: f for f in (list_not_read, two_rows, never_told, ended_before_saved, paused_and_unread, margin_follows, tag_noted)}
if __name__ == "__main__":
    main(os.path.abspath(__file__), SCENARIOS)
