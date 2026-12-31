"""What a stop on KuCoin did not close is closed at the market for Blave's part only, on the reconciler's real chain: the book is corrected by portfolio.follow_account
itself, beside a part of the user's who sells some of it in the app meanwhile. While KuCoin takes no order for the region it is sent again each round."""
import os
import sys
import threading
import time

import kucoin_fake as fake
from check_kucoin_region import region
from kucoin_chain import K, Chain, main

N, THEIRS, PX = 10, 5, 0.96


def ready(name, depth, theirs=THEIRS, agreed=True, reopens=False):
    """Blave's 10 with their stop, the user's beside them, both agreed on (else: theirs came a moment ago); at its trigger the market takes `depth`."""
    c = Chain(f"good-{name}")
    c.state(reopens=reopens)
    c.set_target(N)
    c.settle()
    if theirs:
        fake.manual(c.sx, K, c.v, theirs)
    c.order.place_protective_orders(c.env, c.sym, "long", sl_price=fake.MARKS[c.v] * PX)
    for _ in range(4 if agreed else 1):   # two reads a minute apart
        c.settle(1)
        c.off += 61
    c.check(round(c.pf.beside_book(c.sym, "long")[0] / c.lot, 6) == (theirs if agreed else 0), "(what the user holds is known)", c.pf.beside_book(c.sym, "long"))
    c.told = []
    c.vw.sent_alert = lambda vid, sym, side, reason, change=None, *a, **k: c.told.append((reason, change, (k.get("stop") or {}).get("contracts"))) or True
    c.check((c.held(), c.book(), c.stops()) == (N + theirs, N, [N]), "(ready)", (c.held(), c.book(), c.stops(), c.errors()))
    c.state(depth={c.v: [depth] if depth else []})
    fake.update(c.sx, lambda st: st["log"].clear())
    return c


def entries_go(c):
    """Nothing of it holds an entry back any more."""
    rounds(c, 1)
    c.order.sweep_orphan_stops(c.env)   # as the main loop does each round
    c.off += c.order.ENTRY_LOOKS_S + 1
    c.check(c.order.entry_hold_until(c.sym) is None, "… and entries go", c.told)
    return c.out, c.ws


def fall(c, trigger=True):
    marks = fake.read(c.sx)["marks"]
    c.state(marks={**marks, c.v: round(fake.MARKS[c.v] * PX * 0.99, 2)})
    if trigger:
        fake.trigger(c.sx, K)
    c.state(depth={})


def rounds(c, n=5):
    """As the main loop does them: the book first, then the stops."""
    seen = []
    for _ in range(n):
        at = c.vw.time.time()
        c.settle(1)
        c.vw.ROUND_AT, c.vw.FOLLOW_FAILED = at, False
        c.vw.resize_protection()
        c.vw.tell_missing_stops()
        seen.append((c.held(), c.book(), c.closes()))
        c.off += 61
    return seen


def beside(name, depth, sold, closes, first=False, theirs=THEIRS, agreed=True, **more):
    """The user sells `sold` in the app, before the stop triggers (`first`) or after it closed `depth`."""
    c = ready(name, depth, theirs, agreed, **more)
    if first:
        fake.manual(c.sx, K, c.v, -sold)
    fall(c)
    if sold and not first:
        fake.manual(c.sx, K, c.v, -sold)
    there = c.held()
    seen = rounds(c)
    c.check(c.closes() == closes and c.held() == there - sum(closes), f"{there} are there: {closes or 'none'} closed, the rest stays", (seen, c.told))
    c.check([t[2] for t in c.told if t[0] == "closed_by_blave"] == closes and c.vw.book_stop_qty(c.sym, "long") == 0, "… told of that alone, and nothing of Blave's is left", (c.told, c.vw.book_stop_qty(c.sym, "long")))
    c.check(seen[0][2] == (closes if not sold or not theirs else []), "at once where nothing is missing or nothing is the user's, else once two reads agree", seen)
    return c.out, c.ws


def fills_behind(name, late, during=(), theirs=0, **more):
    """KuCoin lists a fill `late` seconds after it. After the stop closed 3 the user closes the 7 left and buys 7: right before the round, or
    `during` the look at the position before the order goes ((seconds into it, contracts), …)."""
    c = ready(name, 3, theirs, **more)
    c.state(fills_s=late)
    fall(c)
    c.off += 5
    if not during:
        fake.manual(c.sx, K, c.v, -7)
        fake.manual(c.sx, K, c.v, 7)
    steady, todo = c.order._steady, list(during)

    def look(*a, **k):
        start = c.vw.time.time()

        def then():
            while todo and c.vw.time.time() - start >= todo[0][0]:
                fake.manual(c.sx, K, c.v, todo.pop(0)[1])
        c.at_sleep = then
        try:
            return steady(*a, **k)
        finally:
            c.at_sleep = None
            while todo:   # the look ended at the first of them
                c.off += 2
                fake.manual(c.sx, K, c.v, todo.pop(0)[1])
    c.order._steady = look
    rounds(c, 14)
    c.check(not todo and c.closes() == [] and c.held() == 7 + theirs, "nothing is sent", (c.closes(), c.held(), c.told))
    c.check([t[:2] for t in c.told] == [LEFT], "the owner is told, once", c.told)
    return entries_go(c)


def moves(name, theirs):
    """The opening time KuCoin gives moves as the user sells 4: that is not taken for the same position."""
    c = ready(name, 3, theirs, reopens=True)
    fall(c)
    c.off += 1
    fake.manual(c.sx, K, c.v, -4)
    rounds(c, 14)
    c.check(c.closes() == [] and c.held() == 3 + theirs and [t[:2] for t in c.told] == [LEFT], "nothing is sent, the owner is told, once", (c.closes(), c.held(), c.told))
    return entries_go(c)


def slow_answers():
    """KuCoin takes seconds to answer: the others that wait for the lock do not give up on it."""
    c = ready("slow", 3, 0)
    fall(c)
    steady, rows, took = c.order._steady, c.order.acct.position_rows, []

    def slow(*a, **k):
        c.off += 9
        return rows(*a, **k)

    def look(*a, **k):
        start, c.order.acct.position_rows = c.vw.time.time(), slow
        try:
            return steady(*a, **k)
        finally:
            c.order.acct.position_rows = rows
            took.append(c.vw.time.time() - start)
    c.order._steady = look
    rounds(c, 6)
    c.check(len(took) >= 5 and max(took) < c.order.LOCK_WAIT_S and c.closes() == [] and [t[0] for t in c.told] == ["failed"], "the lock is let go in time, nothing is sent yet, told once as anything not read", (took, c.closes(), c.told))
    c.order._steady = steady
    rounds(c, 2)
    c.check(c.closes() == [7] and c.held() == 0, "answering again: closed", (c.closes(), c.held()))
    return entries_go(c)


def pace(c, until):
    """Rounds as the main loop starts them: for a file touched, a fill, a wake, or its heartbeat. Returns the second each began."""
    timers, began, start, waits = [], [], time.time(), threading.Timer

    class Timer:
        def __init__(self, wait, fn, args=()):
            self.at, self.fn, self.args = time.time() + wait, fn, args

        def start(self):
            timers.append(self)

        def is_alive(self):
            return self in timers
    c.pf._follow_timers.clear()
    threading.Timer, rec = Timer, c.rec
    try:
        files, last, more, rec._entry_wake_at = rec._active_state_mtimes(), time.time(), True, None
        while time.time() - start < until:
            for t in [t for t in timers if t.at <= time.time()]:
                timers.remove(t)
                t.fn(*t.args)
            now, wake = rec._active_state_mtimes(), rec._entry_wake_at is not None and time.time() >= rec._entry_wake_at
            if now != files or more or wake or time.time() - last > rec.RECONCILE_EVERY_S:
                began.append(round(time.time() - start))
                rec._entry_wake_at = None if wake else rec._entry_wake_at
                rec._next_round()
                done = False
                try:
                    more = bool(c.pf.reconcile(get_positions_fn=rec._get_positions_guarded, place_order_fn=rec.place_order,
                                               threshold=rec._symbol_threshold, send_telegram_fn=c.note))
                    end = time.perf_counter() + 40
                    for r in list(c.ex._inflight.values()):
                        r["thread"].join(max(0.0, end - time.perf_counter()))
                    rec._resize_protection()
                    done = rec._stops_passed
                except rec.ReadSkipped:   # the stops wait too
                    more = False
                files, last = now, time.time()
                rec._after_settlement(done)
            c.off += rec.POLL_INTERVAL
            c.vw.tell_missing_stops()
    finally:
        threading.Timer = waits
    return began


def unread(c, n, took=0.0):
    """Right before what the stop left is closed KuCoin is not read, in n rounds: the connection drops after `took` seconds. Returns when each was."""
    steady, send, at = c.order._steady, c.order.acct.send, []

    def look(*a, **k):
        at.append(time.time())
        if len(at) > n:
            return steady(*a, **k)

        def none(*x, **y):
            c.off += took
            raise c.order.requests.exceptions.ConnectionError("dropped")
        c.order.acct.send = none
        try:
            return steady(*a, **k)
        finally:
            c.order.acct.send = send
    c.order._steady = look
    return at


def noting(c):
    """(second, symbol, contracts) of each close sent from here on, the refused ones too."""
    send, start, sent = c.order.acct.send, time.time(), []

    def noted(env, method, path, params=None, body=None, **k):
        if method == "POST" and (body or {}).get("reduceOnly") and not body.get("stop"):
            sent.append((round(time.time() - start), body["symbol"], body["size"]))
        return send(env, method, path, params=params, body=body, **k)
    c.order.acct.send = noted
    return sent


def read_again(n, most, took=0.0):
    """KuCoin is not read in n rounds in a row: closed within `most` seconds, once."""
    c = ready(f"again-{n}-{took:g}", 3)
    sent = noting(c)
    unread(c, n, took)
    fall(c)
    pace(c, 1000)
    c.check([s[1:] for s in sent] == [(c.v, 7)] and sent[0][0] <= most and c.held() == THEIRS, f"closed once, within {most} s", (sent, c.held()))
    return entries_go(c)


def never_read():
    """KuCoin is not read again: looked at within seconds for as long as it is Blave's to close, then the owner is told and it ends."""
    c = ready("never-read", 3)
    sent, at, start = noting(c), unread(c, 10**6), time.time()
    fall(c)
    began = pace(c, 2400)
    c.check(sent == [] and [t[0] for t in c.told] == ["failed", "stop_short"], "nothing is sent, the owner is told once of each", (sent, c.told))
    c.check(len(at) > 9 and at[-1] - start < c.order.GOOD_WAIT_S + 60, "looked at until then", [round(a - start) for a in at])
    late = [b for b in began if b > c.order.GOOD_WAIT_S + 60]
    c.check(late and all(b - a >= 300 for a, b in zip(late, late[1:])), "… and no round is asked for after it", began)
    return c.out, c.ws


def region_unread(other, code="40010"):
    """KuCoin refuses a close for the region (or `code`), of what this stop left or of another symbol (`other`), and is not read for this one either: no close is sent faster."""
    c = ready(f"region-unread-{other}-{code}", 3)
    if other:
        c.set_target(N, SOLUSDT=1000)
        c.settle()
        c.set_target(N, SOLUSDT=0)
    region(c, lambda b: b.get("reduceOnly") and not b.get("stop"), (code, "refused (offline)"))
    sent = noting(c)
    if not other:
        fall(c)
        rounds(c, 1)
    at = unread(c, 10**6)
    if other:
        fall(c)
    began = pace(c, 1500)
    mine = [s[0] for s in sent if s[1] != c.v] if other else began
    c.check(len(at) > 1 and len(mine) > 3 and all(b - a >= 290 for a, b in zip(mine[2:], mine[3:])), "one each heartbeat, as without it", (mine, began, sent))
    return c.out, c.ws


def not_put():
    """No stop fired: one that cannot be brought to size is tried at the heartbeat, as before."""
    c, tried = ready("not-put", 3), []

    def none(*a, **k):
        tried.append(1)
        raise c.order.requests.exceptions.ConnectionError("dropped")
    c.order._shape = none
    c.set_target(N + 5)
    c.settle()
    began = pace(c, 1000)
    late = [b for b in began if b > 60]
    c.check(len(tried) >= len(late) >= 2 and all(b - a >= 290 for a, b in zip(late, late[1:])), "no round is asked for", (began, len(tried)))
    return c.out, c.ws


def many_fills():
    """KuCoin lists as many fills as it does at the most: there may be more."""
    c = ready("many", 3, 0)
    fall(c)

    def add(st):
        fills = st["accounts"][K]["fills"]
        fills.extend({**fills[-1], "tradeId": f"x{i}", "orderId": "other", "side": "sell", "createdAt": fills[-1]["createdAt"] + 1} for i in range(1000))
    fake.update(c.sx, add)
    rounds(c, 14)
    c.check(c.closes() == [] and c.held() == 7, "nothing is sent", (c.closes(), c.held()))
    c.check([t[:2] for t in c.told] == [LEFT], "the owner is told, once", c.told)
    return entries_go(c)


def bought_back(name, whole=False, **more):
    """Nothing of the user's is there; after the stop closed 3 they close the 7 left and buy 7. whole: there is no book beside the position."""
    c = ready(name, 3, 0, **more)
    if whole:
        c.vw._own_only = lambda: False
    fall(c)
    c.off += 5
    fake.manual(c.sx, K, c.v, -7)
    fake.manual(c.sx, K, c.v, 7)
    rounds(c, 14)
    c.check(c.closes() == [] and c.held() == 7, "nothing is sent", (c.closes(), c.held(), c.told))
    c.check([t[:2] for t in c.told] == [("stop_short", "unfilled")], "the owner is told, once", c.told)
    return entries_go(c)


def whole(name, sold, closes):
    """There is no book beside the position: all of it is Blave's. The user sells `sold` in the app after the stop closed 3."""
    c = ready(name, 3, 0)
    c.vw._own_only = lambda: False
    fall(c)
    if sold:
        c.off += 5
        fake.manual(c.sx, K, c.v, -sold)
    rounds(c)
    c.check(c.closes() == closes and c.held() == 0 and [t[:2] for t in c.told] == [CLOSED], f"{closes} closed at once, told once", (c.closes(), c.held(), c.told))
    return entries_go(c)


def sold_soon():
    """The user buys the 5 a moment before the stop triggers and sells 7 right after: the size alone does not say whose the rest is."""
    c = ready("soon", 3, agreed=False)
    fall(c)
    fake.manual(c.sx, K, c.v, -7)
    seen = rounds(c, 6)
    c.check(c.closes() == [] and c.held() == 5, "nothing is closed", (seen, c.told))
    c.check([t[:2] for t in c.told] == [("stop_short", "unfilled")], "the owner is told, once", c.told)
    return c.out, c.ws


def price_passed():
    """The strategy goes down to 7, the price passes the stop while it is off for that, and the user sells 4."""
    c = ready("past", 0)
    c.state(depth={})
    c.set_target(7)
    put, c.order._put = c.order._put, lambda *a, **k: (fall(c, trigger=False), put(*a, **k))[1]
    c.settle(1)
    c.order._put = put
    c.check(c.closes() == [3] and c.stops() == [] and c.held() == 7 + THEIRS, "(the 3 are closed, no stop stands)", (c.closes(), c.stops(), c.held()))
    fake.update(c.sx, lambda st: st["log"].clear())
    fake.manual(c.sx, K, c.v, -4)
    seen = rounds(c)
    c.check(c.closes() == [3] and c.held() == THEIRS and seen[0][2] == [], "it waits for the book, then the 3 left of Blave's are closed", (seen, c.told))
    return c.out, c.ws


def list_behind():
    """The user sells 4 right before the stop triggers; the list of positions shows neither yet."""
    c = ready("behind", 3)
    c.state(list_s=1.7)
    fake.manual(c.sx, K, c.v, -4)
    fall(c)
    c.vw.ROUND_AT, c.vw.FOLLOW_FAILED = c.vw.time.time(), False
    c.vw.resize_protection()
    c.check(c.closes() == [], "nothing goes by the older list: some are missing, the book says first whose", c.closes())
    rounds(c)
    c.check(c.closes() == [3] and c.held() == THEIRS, "then the 3 left of Blave's are closed", (c.closes(), c.held(), c.told))
    return c.out, c.ws


def shut(name, theirs=THEIRS, n=1, what=lambda b: b.get("reduceOnly"), depth=3, **more):
    """The stop closes `depth` of the 10 and KuCoin takes no order for the region: n rounds of that. Returns (c, the refused orders, how to lift it)."""
    c = ready(name, depth, theirs, **more)
    got, lift = region(c, what)
    fall(c)
    rounds(c, n)
    return c, got, lift


def said(c):
    """The rows of a refused close the owner is told by, and what the stops told."""
    return [(r.get("wont_clear"), r.get("closes"), bool(r.get("reminder"))) for r in c.errors() if not r.get("silent") and r.get("leg") == "reduce"], [t[:2] for t in c.told]


FIRST, AGAIN, CLOSED, LEFT = ("region", "all", False), ("region", "all", True), ("closed_by_blave", None), ("stop_short", "unfilled")


def refused(theirs, **more):
    """Refused for longer than anything else is tried, then taken."""
    c, got, lift = shut(f"region-{theirs}", theirs, 15, **more)
    c.check([b["size"] for b in got] == [7] * 15 and len({b["clientOid"] for b in got}) == 15, "what is left is sent once each round, Blave's 7 alone", [b["size"] for b in got])
    c.check(said(c) == ([FIRST], []) and c.held() == 7 + theirs and c.order.entry_hold_until(c.sym), "told once, as a refused close; no entry goes before it", (said(c), c.held()))
    row = (c.errors() or [{"error": ""}])[0]
    c.check((row.get("leg"), row.get("symbol"), row.get("exchange"), row["error"].split("]")[0]) == ("reduce", c.sym, "kucoin", "[order_reject:region_blocked"), "(the row of a close)", row)
    lift()
    rounds(c, 3)
    c.off += c.order.ENTRY_LOOKS_S
    c.check(c.closes() == [7] and c.held() == theirs and c.vw.book_stop_qty(c.sym, "long") == 0 and c.order.entry_hold_until(c.sym) is None,
            "KuCoin takes orders again: the 7 are closed, once, the user's stay", (c.closes(), c.held()))
    c.check(said(c) == ([FIRST], [CLOSED]) and c.told[0][2] == 7, "… and told", (said(c), c.told))
    c.check(not [k for k in c.pf._RejectBackoff(False).legs if k.endswith("|reduce")], "… and a later refusal is told from the start", c.pf._RejectBackoff(False).legs)
    return entries_go(c)


def refused_days():
    """More than a day of it: longer than KuCoin lists what was filled."""
    c, got, lift = shut("days")
    fake.manual(c.sx, K, c.v, 2)   # they buy 2 more on the first day
    for _ in range(27):
        c.off += 3600
        rounds(c, 1)
    c.check(len(got) >= 25 and set(b["size"] for b in got) == {7} and said(c) == ([FIRST, AGAIN], []), "still sent, told once more after a day", (len(got), said(c)))
    lift()
    rounds(c, 3)
    c.check(c.closes() == [7] and c.held() == THEIRS + 2 and said(c) == ([FIRST, AGAIN], [CLOSED]), "then it is closed", (c.closes(), c.held(), said(c)))
    return entries_go(c)


def then_user(name, trades, closes, held, tells, theirs=THEIRS, apart=False, first=1, whole=False, **more):
    """While it is refused the user trades in the app: at once, or with a day and rounds in between (`apart`). first = how often the refusal is told: once
    more each time the book has what they sold, as for any close. whole: all of the position is Blave's, there is no book beside it."""
    c, got, lift = shut(name, theirs, 1 if whole else 2, **more)
    if whole:
        c.vw._own_only = lambda: False
        rounds(c, 1)
    for i, n in enumerate(trades):
        if i and apart:
            rounds(c, 5)
            for _ in range(26):
                c.off += 3600
                rounds(c, 1)
        fake.manual(c.sx, K, c.v, n)
    asked = len(got)
    rounds(c, 6)
    after = [b["size"] for b in got[asked:]]
    lift()
    rounds(c, 6)
    c.check(c.closes() == closes and c.held() == held, f"they trade {trades}: {closes or 'nothing'} is closed, {held} stay", (c.closes(), c.held(), len(got), c.told))
    c.check(set(after) == set(closes), f"… nor was anything else asked for while it was refused: {after}", [b["size"] for b in got])
    c.check(said(c)[1] == tells and [r for r in said(c)[0] if not r[2]] == [FIRST] * first, f"told: {tells or 'nothing more'}", said(c))
    return entries_go(c)


def refused_sold_before():
    """The user sold 8 before the stop triggers, and the order for the 2 left of Blave's is refused."""
    c = ready("r-before", 0)
    fake.manual(c.sx, K, c.v, -8)
    got, lift = region(c, lambda b: b.get("reduceOnly"))
    fall(c)
    rounds(c, 14)
    c.check(len(got) >= 10 and {b["size"] for b in got} == {2} and said(c) == ([FIRST], []), "the 2 are sent each round", ([b["size"] for b in got], said(c)))
    lift()
    rounds(c, 3)
    c.check(c.closes() == [2] and c.held() == THEIRS and said(c)[1] == [CLOSED], "… until they are closed", (c.closes(), c.held(), said(c)))
    return entries_go(c)


def refused_unknown(mode, held, tells):
    """Refused, then one goes and its answer is lost: it filled, or it never got there."""
    c, got, lift = shut(f"unknown-{mode}", n=3)
    lift()
    fake.fault(c.sx, "POST", "/api/v1/orders", mode)
    rounds(c, 1)
    c.check(c.closes() == [7], "(one was sent)", c.closes())
    more, _ = region(c)
    rounds(c, 14)
    c.check(not more and c.closes() == [7] and c.held() == held, "no second one goes", (len(more), c.closes(), c.held()))
    c.check(said(c) == ([FIRST], tells), "… told what became of it", said(c))
    return entries_go(c)


def refused_paused():
    """Trading is paused while it is refused."""
    c, got, lift = shut("paused", n=2)
    with open(c.guard.HALT_PATH, "w") as f:
        f.write("{}")
    for _ in range(3):
        c.order.sweep_orphan_stops(c.env)
        rounds(c, 1)
    c.check(len(got) == 2 and said(c)[1] == [LEFT], "nothing is sent, the owner is told what is left", (len(got), said(c)))
    lift()
    os.remove(c.guard.HALT_PATH)
    rounds(c, 5)
    c.check(c.closes() == [] and c.held() == 7 + THEIRS and said(c)[1] == [LEFT], "nor once it is started again: theirs to close since", (c.closes(), c.held(), said(c)))
    return entries_go(c)


def refused_other():
    """Refused for something else after the region: that is the last one."""
    c, got, lift = shut("other", n=3)
    lift()
    fake.fault(c.sx, "POST", "/api/v1/orders", ["300000", "no"])
    rounds(c, 10)
    c.check(c.held() == 7 + THEIRS and len(c.closes()) <= 1 and said(c)[1] == [LEFT], "not sent again, the owner is told what is left", (c.closes(), c.held(), said(c)))
    return entries_go(c)


def refused_pieces():
    """More than one order holds, the second is refused."""
    c = ready("pieces", 3)
    rules, size = c.order.get_contract_rules, []
    c.order.get_contract_rules = lambda *a, **k: {**rules(*a, **k), "max_market": 4}
    got, lift = region(c, lambda b: b.get("reduceOnly") and (size.append(b["size"]) or len(size) > 1))
    fall(c)
    rounds(c, 4)
    c.check(size[:2] == [4, 3] and set(size[1:]) == {3} and c.held() == 3 + THEIRS, "the 4 are closed, the other 3 are sent again", (size, c.held()))
    lift()
    rounds(c, 3)
    c.check(c.closes() == [4, 3] and c.held() == THEIRS, "… until they are", (c.closes(), c.held(), c.told))
    return entries_go(c)


def refused_grown():
    """Blave's part grew by 5 before its stop was made to follow, and the second order is refused."""
    c = ready("grown", 3)
    c.set_target(N + 5)
    for _ in range(3):
        c.settle(1)
        c.off += 61
    c.check((c.held(), c.book(), c.stops()) == (N + 5 + THEIRS, N + 5, [N]), "(the stop is for 10 of the 15)", (c.held(), c.book(), c.stops()))
    c.state(depth={c.v: [3]})
    fake.update(c.sx, lambda st: st["log"].clear())
    rules, size = c.order.get_contract_rules, []
    c.order.get_contract_rules = lambda *a, **k: {**rules(*a, **k), "max_market": 4}
    got, lift = region(c, lambda b: b.get("reduceOnly") and (size.append(b["size"]) or len(size) > 1))
    fall(c)
    rounds(c, 4)
    lift()
    rounds(c, 4)
    c.check(c.closes() == [4, 3] and c.held() == 5 + THEIRS, "what the stop was for is closed and no more", (size, c.closes(), c.held(), c.told))
    c.check(said(c)[0] == [("region", "part", False)] and said(c)[1][-1][0] == "stop_short" and c.told[-1][2] == 5, "… and the owner is told of the rest", (said(c), c.told))
    return entries_go(c)


def refused_with_exit():
    """The strategy's own exit is refused as well."""
    c, got, lift = shut("exit", n=2)
    c.set_target(0)
    rounds(c, 6)
    c.check(said(c)[0] == [FIRST] and c.held() == 7 + THEIRS, "one notice for both", (said(c), c.held()))
    lift()
    rounds(c, 6)
    c.check(sum(c.closes()) == 7 and c.held() == THEIRS and c.book() == 0, "together they close the 7 alone", (c.closes(), c.held(), c.book()))
    return entries_go(c)


def refused_past():
    """The price passes the stop while it is off for a smaller size, and the order in its place is refused."""
    c = ready("past-region", 0)
    c.state(depth={})
    c.set_target(7)
    got, lift = [], None
    put = c.order._put

    def late(*a, **k):
        nonlocal got, lift
        if lift is None:
            fall(c, trigger=False)
            got, lift = region(c, lambda b: b.get("reduceOnly") and not b.get("stop") and b["size"] != 3)
        return put(*a, **k)
    c.order._put = late
    c.settle(1)
    c.order._put = put
    c.check(c.closes() == [3] and c.stops() == [] and c.held() == 7 + THEIRS, "(the 3 are closed, no stop stands)", (c.closes(), c.stops(), c.held()))
    fake.update(c.sx, lambda st: st["log"].clear())
    rounds(c, 14)
    c.check(len(got) >= 14 and {b["size"] for b in got} == {7} and c.held() == 7 + THEIRS and said(c) == ([FIRST], []), "sent again each round, told once", (len(got), c.held(), said(c)))
    lift()
    rounds(c, 3)
    c.check(c.closes() == [7] and c.held() == THEIRS and said(c)[1] == [CLOSED], "then the 7 are closed", (c.closes(), c.held(), said(c)))
    return entries_go(c)


SCENARIOS = {"plain": lambda: beside("plain", 3, 0, [7]),
             "sold_all_left": lambda: beside("all", 3, 7, []),
             "sold_some": lambda: beside("some", 3, 4, [3]),
             "sold_before": lambda: beside("before", 0, 12, [], first=True),
             "sold_most_before": lambda: beside("most", 0, 8, [2], first=True), "sold_soon": sold_soon,
             "alone": lambda: beside("alone", 3, 4, [3], theirs=0),
             "price_passed": price_passed, "list_behind": list_behind,
             "reopens": lambda: moves("reopens", THEIRS), "reopens_alone": lambda: moves("reopens-alone", 0),
             "fills_behind": lambda: fills_behind("behind", 3), "fills_behind_beside": lambda: fills_behind("behind-beside", 3, theirs=THEIRS),
             "fills_behind_during": lambda: fills_behind("during", 3, ((2, -7), (4, 7))), "fills_unseen": lambda: fills_behind("unseen", 3600), "fills_unseen_beside": lambda: fills_behind("unseen-beside", 3600, theirs=THEIRS), "many_fills": many_fills, "slow_answers": slow_answers,
             "read_again": lambda: read_again(1, 40), "read_again_2": lambda: read_again(2, 60), "read_again_3": lambda: read_again(3, 80), "read_again_9": lambda: read_again(9, 220),
             "read_again_slow": lambda: read_again(3, 240, took=10.0), "never_read": never_read, "not_put": not_put, "region_unread": lambda: region_unread(False), "region_unread_other": lambda: region_unread(True), "refused_unread_other": lambda: region_unread(True, "300012"),
             "whole_sold": lambda: whole("whole-sold", 4, [3]),
             "bought_back": lambda: bought_back("back"), "bought_back_whole": lambda: bought_back("back-whole", whole=True), "bought_back_reopens": lambda: bought_back("back-reopens", reopens=True),
             "refused_reopens": lambda: refused(THEIRS, reopens=True), "refused_some_reopens": lambda: then_user("r-some-re", (-4,), [], 8, [LEFT], reopens=True),
             "refused_whole_bought": lambda: then_user("r-whole-back", (-7, 7), [], 7, [LEFT], theirs=0, whole=True),
             "refused": lambda: refused(THEIRS), "refused_alone": lambda: refused(0), "refused_days": refused_days,
             "refused_sold_all": lambda: then_user("r-all", (-7,), [], 5, []),
             "refused_sold_some": lambda: then_user("r-some", (-4,), [3], 5, [CLOSED], first=2),
             "refused_sold_twice": lambda: then_user("r-twice", (-2, -2), [3], 5, [CLOSED], apart=True, first=3),
             "refused_sold_before": refused_sold_before,
             "refused_bought": lambda: then_user("r-bought", (3,), [7], 8, [CLOSED]),
             "refused_sold_bought": lambda: then_user("r-back", (-7, 7), [], 12, [LEFT]),
             "refused_sold_bought_later": lambda: then_user("r-later", (-2, 2), [], 12, [LEFT], apart=True, first=2),
             "refused_alone_sold_all": lambda: then_user("r-alone-all", (-7,), [], 0, [], theirs=0),
             "refused_alone_bought": lambda: then_user("r-alone-back", (-7, 7), [], 7, [LEFT], theirs=0),
             "refused_alone_some_back": lambda: then_user("r-alone-some", (-4, 4), [], 7, [LEFT], theirs=0),
             "refused_whole_some_back": lambda: then_user("r-whole-some", (-4, 4), [], 7, [LEFT], theirs=0, whole=True),
             "refused_grown": refused_grown, "refused_unknown": lambda: refused_unknown("lost", THEIRS, [CLOSED]), "refused_never_there": lambda: refused_unknown("lost_before", 7 + THEIRS, [LEFT]),
             "refused_paused": refused_paused, "refused_other": refused_other, "refused_pieces": refused_pieces,
             "refused_with_exit": refused_with_exit, "refused_past": refused_past}

if __name__ == "__main__":
    sys.exit(main(__file__, SCENARIOS, limits=("fills_unseen_beside",)))
