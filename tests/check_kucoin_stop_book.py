"""KuCoin stops remember which position they belong to, on the reconciler's real chain (tests/kucoin_chain.py): Blave's 10 with their stop beside the
user's own, the stop closes 4, the 6 left are closed once.

Run: cd blave-agent && .venv/bin/python tests/check_kucoin_stop_book.py [scenario …]"""
import sys
import time

import kucoin_fake as fake
from check_kucoin_close_parts import press
from check_kucoin_make_good import N, PX, fall, ready, rounds
from kucoin_chain import K, ORDERS, main

DEPTH, LEFT = 4, 6


def set_clock(c, by):
    """This computer's clock is set `by` seconds on; KuCoin's is not, nor the one that only counts."""
    counts = time.monotonic
    c.off += by
    fake.SKEW_S[0] -= by
    time.monotonic = lambda: counts() - by


def closed(name, by, then, held_for=0, theirs=N, again=False, off_by=0, agreed=True):
    """The clock is set `by` seconds on between the entry, `held_for` seconds back and more, and the stop; or is `off_by` seconds off all along.
    then: "rounds" the reconciler goes on, "press" 暫停並關閉部位, "exit" the strategy gets out. again: a new stop in place of it meanwhile.
    agreed: what the user holds beside it was read twice before the stop."""
    fake.SKEW_S[0] = -off_by
    c = ready(name, DEPTH, theirs, agreed)
    if held_for:
        c.off += held_for
        c.settle(1)
    set_clock(c, by)
    if agreed:
        c.settle(1)
    if again:
        c.order.place_protective_orders(c.env, c.sym, "long", sl_price=fake.MARKS[c.v] * PX * 0.998)
        c.check(c.stops() == [N], "(a new stop of the same size)", c.stops())
    fake.update(c.sx, lambda st: st["log"].clear())
    fall(c)
    c.check(c.held() == N + theirs - DEPTH, "(the stop closed 4)", c.held())
    if then == "rounds":
        rounds(c)
        c.check([t[2] for t in c.told if t[0] == "closed_by_blave"] == [LEFT] and c.vw.book_stop_qty(c.sym, "long") == 0, "what it left of Blave's is closed, told once", (c.told, c.vw.book_stop_qty(c.sym, "long")))
    c.off += 900
    if then == "press":
        c.set_target(0, listed=False)
        c.guard.trip_halt("t", "test")
        press(c, "flatten")
    else:
        c.set_target(0)
        rounds(c)
    c.check(c.closes() == [LEFT] and c.held() == theirs and c.book() == 0, "Blave's 6 are closed once, the user's stay, the book is empty", (c.closes(), c.held(), c.book(), c.told, c.errors()[-2:]))
    if then != "press":
        c.state(marks=dict(fake.MARKS))
        c.set_target(N)
        c.settle()
        c.check((c.held(), c.book(), round(c.vw.book_stop_qty(c.sym, "long") / c.lot, 6)) == (N + theirs, N, N), "in again: nothing of that stop is counted for the new 10", (c.held(), c.book(), c.vw.book_stop_qty(c.sym, "long")))
    return c.out, c.ws


def records():
    """What is written down, and how a record without it reads."""
    c = ready("records", DEPTH)
    pid, doc = c.order._of(c.sym, "long")
    since = c.vw._book_since(c.sym, "long")
    c.check(since and [s.get("began") for s in doc["stops"]] == [since], "a stop has when its book began", (since, doc["stops"]))
    fall(c)
    c.order.stopped_out(c.env, c.sym, "long", since)
    c.check([r.get("began") for r in c.order._load(pid)["ended"]] == [since], "… and still has it once it ended", c.order._load(pid)["ended"])
    rounds(c, 1)
    c.check([r.get("began") for r in c.order._load(pid)["ended"]] == [since] * 2 and c.closes() == [LEFT], "… as has Blave's order for what it left", (c.order._load(pid)["ended"], c.closes()))
    bodies = [r["body"] for r in fake.sent(c.sx, "POST", ORDERS)]
    c.check(bodies and not any("began" in b for b in bodies), "KuCoin is not sent it", bodies)
    row = {"cid": "x", "kind": c.order.BOOK, "filled": 1}
    for at, began, counts in ((100, None, False), (100, 150, False), (100, 200, True), (200, None, True), (250, None, True), (250, 150, True)):
        r = {**row, "at": at, **({"began": began} if began else {})}
        c.check((len(c.order._fired({"ended": [r]}, 200)), len(c.order._fired({"ended": [r]}))) == (int(counts), 1), f"ended at {at}, placed for the book of {began}: {'of' if counts else 'not of'} the one of 200", r)
    for began, ours in ((200, (3, 1)), (150, (4, None))):
        d = {**c.order._new(c.v, "long"), "ended": [{**row, "filled": 4, "at": 100, "began": began}]}
        c.order._mark_ours(d, 3, 200)
        r = d["ended"][0]
        c.check((r["ours"], r.get("yours")) == ours, f"4 closed, placed for the book of {began}, the one of 200 has 3: {ours[0]} are Blave's", r)
    book, c.vw._book_since = c.vw._book_since, lambda *a: 1 / 0
    c.check(c.order._began(doc, c.order.BOOK) == {} == c.order._began(doc, c.order.FIXED), "a book that does not read does not keep a stop off")
    c.vw._book_since = book
    return c.out, c.ws


CASES = [{"by": 0}, {"by": -600}, {"by": -600, "again": True}, {"by": -600, "theirs": 0}, {"by": -600, "held_for": 3600}, {"by": -3}, {"by": 600},
         {"by": 0, "off_by": 600}, {"by": 0, "off_by": -600}]
CASES += [{**case, "agreed": False} for case in CASES if "theirs" not in case]
SCENARIOS = {"records": records, **{f"{then}_{i}": (lambda i=i, then=then, case=case: closed(f"{then}-{i}", then=then, **case))
                                    for then in ("rounds", "press", "exit") for i, case in enumerate(CASES)}}

if __name__ == "__main__":
    sys.exit(main(__file__, SCENARIOS))
