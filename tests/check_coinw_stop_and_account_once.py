"""What a CoinW stop of Blave's closed is known two ways: by CoinW's list (lib/order_coinw.fired_qty) and by the account holding less
(lib/portfolio.follow_account, settle_hand_closes). One fall of the account comes off Blave's part once, whichever is first.

After every round: (what the book lost) + (what the stops are known to have closed) is never more than the account lost. In the end it is all of
it, the next position of Blave's is whole, and the user's lots stand.

Run: cd blave-agent && .venv/bin/python tests/check_coinw_stop_and_account_once.py [scenario]"""
import json
import os
import sys

from coinw_exec_cases import CLOSE, K1, SYM, Chain, fake, fire, late_rows, pass_, quiet, stop_sizes, with_stop
from coinw_chain import main

BLAVE = 8


def once(user, stop, by_hand, lag, paused):
    """Blave 8, `user` of theirs. A stop of `stop` fires, the user closes `by_hand` of Blave's in the same moment; CoinW's list has it `lag`
    seconds later; trading is `paused` meanwhile or not."""
    c = with_stop(f"once-{user}-{stop}-{by_hand}-{lag}-{int(paused)}", user, stop)
    quiet(c, 130)
    if BLAVE > stop:
        c.set_target(BLAVE * 60)
        c.round()
        c.wait()
    c.check(stop_sizes(c) == [stop] and c.legs() == {"long": user + BLAVE} and c.book() == BLAVE, "the start", (stop_sizes(c), c.legs(), c.book()))
    if paused:
        c.guard.trip_halt("t", "test")
    fire(c)
    if by_hand:
        fake.manual(c.sx, K1, "long", -by_hand)
    listed = late_rows(c) if lag else None
    gone, over, seen = stop + by_hand, [], []

    def look():
        off = BLAVE - c.book() + c.order.fired_qty(SYM, "long", c.vw._book_since(SYM, "long")) * 1000 * bool(c.book())
        seen.append(round(off, 6))
        if off > gone + 1e-6:
            over.append((off, c.book()))

    def rounds(seconds, looked=True):
        for _ in range(seconds // 10):
            c.off += 9
            pass_(c)
            if looked:
                look()
    rounds(lag or 60)
    if listed:
        listed()
    rounds(400)
    if paused:
        c.guard.clear_halt("test")
        rounds(200)
    c.check(not over, f"never more than the {gone} the account lost", (over[:3], seen))
    c.check(gone in seen, "  and all of it in the end", seen)
    n, left = len(c.sent(CLOSE)), c.legs().get("long", 0) - user   # started again after a close by hand, the strategy may have bought
    if not (paused and by_hand):
        c.check(left == BLAVE - gone, "nothing is bought back", c.legs())
    c.set_target(0)
    rounds(300, False)
    sold = sum(s["body"]["closeNum"] for s in c.sent(CLOSE)[n:])
    c.check(sold == left and c.legs() == ({"long": user} if user else {}) and c.book() == 0 and not c.un.load(),
            f"the exit sells the {left} of Blave's there, the user's {user} stay", (sold, c.legs(), c.book(), c.un.load()))
    c.set_target(300)
    rounds(60, False)
    c.check(c.legs() == {"long": user + 5} and c.book() == 5 and c.vw.book_stop_qty(SYM, "long") == 0.005, "the next 5 are all Blave's",
            (c.legs(), c.book(), c.vw.book_stop_qty(SYM, "long")))
    c.set_target(0)
    rounds(60, False)
    c.check(c.legs() == ({"long": user} if user else {}) and c.book() == 0, "  and all sold", (c.legs(), c.book()))
    return c.out, c.ws


def nothing_left(entry, how):
    """Blave buys (first: 8 beside the user's 5; add: 6 to 8) and right after it, before a read has shown both, all of the position is closed by hand;
    stop: its stop closes Blave's 8 and the user 1 of their own. None is left whose it was could be asked of: what came off the book is told once, else nothing."""
    if entry == "add":
        c = with_stop(f"nothing-left-{entry}-{how}", 5, 6)
        quiet(c, 130)
        c.set_target(480)
        c.round()
        c.wait()
    else:
        c = Chain(f"nothing-left-{entry}-{how}")
        fake.manual(c.sx, K1, "long", 5, lev=5)
        c.set_target(0)
        c.settle()
        quiet(c, 130)
        c.set_target(480)
        c.round()
        c.wait()
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    c.check(c.legs() == {"long": 13} and c.book() == 8, "Blave 8, the user 5", (c.legs(), c.book()))
    if how == "stop":
        fire(c)
    fake.manual(c.sx, K1, "long", -(1 if how == "stop" else 13))
    quiet(c, 400)
    said = [e["kind"] for e in json.load(open("manager/order_errors.json")) if str(e.get("kind")).startswith("ledger_")] if os.path.exists("manager/order_errors.json") else []
    c.check(said == ([] if how == "stop" else ["ledger_short"]), "told once what came off the book" if how == "hand" else "nothing is asked", said)
    c.set_target(0)
    quiet(c, 100)
    c.check(c.legs() == ({"long": 4} if how == "stop" else {}) and c.book() == 0 and not c.un.load(), "  the user's stay, the book is empty", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def two_waits():
    """Two waits of 10 s in two files that have to stay in order."""
    c = Chain("two-waits")
    c.check(c.order.EVIDENCE_S >= c.pf._LEFT_READ_S,
            "order_coinw.EVIDENCE_S is not shorter than portfolio._LEFT_READ_S: follow_account goes by that order", (c.order.EVIDENCE_S, c.pf._LEFT_READ_S))
    return c.out, c.ws


if __name__ == "__main__":
    sys.exit(main(__file__, {f"user{u}_stop{s}_hand{h}_lag{g}{'_paused' * p}": lambda a=(u, s, h, g, p): once(*a)
                             for u in (0, 5) for s, h in ((6, 0), (6, 1), (8, 0)) for g in (0, 30, 200) for p in (False, True)}
                  | {f"nothing_left_{e}_{h}": lambda a=(e, h): nothing_left(*a) for e, h in (("first", "hand"), ("add", "hand"), ("first", "stop"))}
                  | {"two_waits": two_waits}))
