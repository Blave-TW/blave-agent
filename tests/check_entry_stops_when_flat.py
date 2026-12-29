"""An entry still running when nothing wants it any more stops: what it bought is booked once and closed. One whose strategy
cannot be read goes on. Bitunix's fake and the real chain of tests/check_order_twice.py, one process per scenario.

Run: cd blave-agent && .venv/bin/python tests/check_entry_stops_when_flat.py [scenario …]
"""
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bitunix_fake as fake  # noqa: E402
import check_order_twice as chain  # noqa: E402

SYM, A, B, D = chain.SYM, chain.STRATEGY, "other_b", "other_d"
CUSTOM, CHASE, TWAP = chain.CUSTOM, chain.CHASE, {"type": "twap", "duration_min": 30}
STYLES = {"custom": CUSTOM, "chase": CHASE, "twap": TWAP}
PART = 0.003   # of 0.01, for the styles whose part the test sets


def until(cond, timeout=30):
    end = time.perf_counter() + timeout
    while not cond() and time.perf_counter() < end:
        time.sleep(0.02)
    return cond()


def swap(pos, sym=SYM):
    return {"symbol": sym, "position": pos, "market": "swap"}


def folio(**weights):
    return {"weights": weights, "market": "swap", "rebalance_at": 1}


def plan(c, style=CUSTOM, amounts=None, routes=None, **states):
    """The settings and every strategy's state: a dict, the text of the file, or None = no file."""
    names = list(states)
    amounts = {n: 600 for n in names} if amounts is None else amounts
    json.dump({"amounts": amounts, "exchanges": {n: "bitunix" for n in names} if routes is None else routes,
               "execution_default": style}, open("manager/portfolio_config.json", "w"))
    for n, st in states.items():
        os.makedirs(f"strategies/{n}", exist_ok=True)
        path = f"strategies/{n}/state.json"
        if st is None:
            if os.path.exists(path):
                os.remove(path)
        elif isinstance(st, str):
            open(path, "w").write(st)
        else:
            c.ex.save_state(n, {**st, "updated_at": int(time.time())})
    c.rec._min_order_gate.clear()


def new(**kw):
    c = chain.Chain(**kw)
    c.failed = []
    tell, count = c.ex._tell_failed, c.ex._queue_result
    c.ex._tell_failed = lambda *a, **k: (c.failed.append(str(a[2])), tell(*a, **k))
    c.ex._queue_result = lambda s, v, error, *a, **k: (error and c.failed.append(str(error)), count(s, v, error, *a, **k))
    return c


def part_fill(st, qty):
    """The resting order fills `qty` more and rests on."""
    acct = st["accounts"][chain.KEY]
    o = [x for x in acct["orders"].values() if x["status"] == "NEW_"][-1]
    got = fake._fill(st, acct, o["symbol"], o["side"], qty, False, o["tradeSide"], None, float(o["price"]))
    o["tradeQty"] = str(fake._d(o["tradeQty"]) + got)
    acct["trades"].append({"orderId": o["orderId"], "qty": str(got), "price": o["price"], "fee": "0"})


def resting(st):
    return [x for x in st["accounts"][chain.KEY]["orders"].values() if x["status"] == "NEW_"]


def orders(c, key=chain.KEY):
    return len(fake.read(c.sx)["accounts"][key]["orders"])


def under_way(c, style, usd=600, base=0.0, then=420, **states):
    """An entry of `usd` that has filled a part of it; → what the account holds then."""
    sign = 1 if usd > 0 else -1
    if style == CUSTOM:
        c.fills(180, then)
    if style == CHASE:
        c.ex._CHASE_TIMEOUT_S = 12.0
        fake.update(c.sx, lambda st: st.update(limit_fill_reads=None))
    if states:
        plan(c, style, **states)
    else:
        c.set_target(usd, style)
    c.round()
    if style == CHASE:
        until(lambda: resting(fake.read(c.sx)))
        fake.update(c.sx, lambda st: part_fill(st, PART))
    ok = until(lambda: (c.net() - base) * sign > 0)
    c.check(ok and c.running() and abs(c.net() - base) < 0.01, "(a part of it filled, the rest is still to go)", (c.net(), c.notes[-4:]))
    return c.net()


def told(c):
    return c.ex._inflight.get(SYM, {}).get("stop") is not None and c.ex._inflight[SYM]["stop"].is_set()


def stopped(c):
    c.check(told(c) or not c.running(), "it is told to stop")


def end(c, style):
    if style == CUSTOM:
        c.let_go()
    c.wait()


def at_once(c):
    """The executions after this one fill what they are asked, and end."""
    c.fills(0, 6000)
    open("state/ot_go", "w").close()


def rows(c):
    try:
        return [r for r in map(json.loads, open("manager/orders.jsonl")) if r.get("execution")]
    except FileNotFoundError:
        return []


def flat(style, sign, how="signal"):
    """The signal goes flat (or the strategy leaves the settings, or its amount is 0) in the middle of the entry."""
    def go():
        c = new()
        under_way(c, style, 600 * sign)
        if how == "signal":
            c.set_target(0, style)
        elif how == "removed":
            plan(c, style, amounts={}, routes={}, **{A: swap(sign)})
        else:
            plan(c, style, amounts={A: 0}, **{A: swap(sign)})
        c.round()
        c.check(told(c) or not c.running(), "it is told to stop")
        end(c, style)
        got = c.net()
        c.check(0 < got * sign < 0.01, "nothing more is bought", got)
        c.check(c.book() == got and len(rows(c)) == 1, "what it filled is booked, once", (c.book(), rows(c)))
        at_once(c)
        c.settle()
        c.check((c.net(), c.book()) == (0.0, 0.0), "and closed", (c.net(), c.book(), c.notes[-4:]))
        c.check(not c.failed, "no failed order of it", c.failed)
        return c.out, c.ws
    return go


def nothing_yet(style):
    """Not one fill when the signal goes flat: nothing is left of it, a failed order neither."""
    def go():
        c = new()
        c.fills(0, 600)
        if style == TWAP:
            # the execution alone waits, before its first slice
            hold = c.ex.settle_hold_until
            c.ex.settle_hold_until = lambda *a, **k: time.time() + 60 if threading.current_thread().name.startswith("exec-") else None
        fake.update(c.sx, lambda st: st.update(limit_fill_reads=None))
        c.set_target(600, style)
        c.round()
        c.check(c.running(), "(it runs)")
        if style == CHASE:
            until(lambda: resting(fake.read(c.sx)))
        c.set_target(0, style)
        c.round()
        if style == TWAP:
            c.wait(20)
            c.ex.settle_hold_until = hold
        end(c, style) if style != TWAP else None
        sent = orders(c)
        c.settle()
        c.check((c.net(), c.book(), rows(c)) == (0.0, 0.0, []), "nothing is held, nothing is booked", (c.net(), c.book()))
        c.check(orders(c) == sent, "no close is sent", (sent, orders(c)))
        c.check(not c.failed, "no failed order of it", c.failed)
        return c.out, c.ws
    return go


def a_lot():
    """6 USDT of it filled: under every minimum, and closed all the same."""
    c = new()
    c.fills(6, 594)
    c.set_target(600, CUSTOM)
    c.round()
    until(lambda: c.net() > 0)
    c.set_target(0, CUSTOM)
    c.round()
    c.let_go()
    c.check((c.net(), c.book()) == (0.0001, 0.0001), "one lot booked", (c.net(), c.book()))
    at_once(c)
    c.settle()
    c.check((c.net(), c.book()) == (0.0, 0.0), "and closed", (c.net(), c.book()))
    return c.out, c.ws


def adding():
    """Long 0.01, on its way to 0.02: all of it leaves."""
    c = new()
    c.set_target(600)
    c.settle(2)
    under_way(c, CUSTOM, 1200, base=0.01)
    c.set_target(0, CUSTOM)
    c.round()
    c.let_go()
    at_once(c)
    c.settle()
    c.check((c.net(), c.book()) == (0.0, 0.0), "the 0.01 and what was added are closed", (c.net(), c.book()))
    return c.out, c.ws


# ── who still wants it ──

def judged(*steps):
    """One entry of A (or of `first`) that fills nothing; each step = (what, change, stops). The last one stops it."""
    def go():
        c = new()
        first, steps_ = (steps[0], steps[1:]) if callable(steps[0]) else (lambda c: plan(c, **{A: swap(1)}), steps)
        c.fills(0, 0)
        first(c)
        c.round()
        c.check(c.running() and not told(c), "(it runs)", c.notes[-4:])
        for what, change, stops in steps_:
            change(c)
            c.off += 60
            try:
                c.round()
            except Exception as e:   # the settings do not read: the round ends there
                c.notes.append(repr(e))
            c.check(told(c) == stops, what, (told(c), c.notes[-3:]))
        c.let_go()
        return c.out, c.ws
    return go


def put(**kw):
    return lambda c: plan(c, **kw)


def on(module, name, value):
    """Set lib.<module>.<name> for the step; `None` module value = put back."""
    def change(c):
        m = getattr(c, module)
        c.was = getattr(c, "was", {})
        c.was.setdefault((module, name), getattr(m, name))
        setattr(m, name, value if value is not BACK else c.was[(module, name)])
    return change


def both(*changes):
    return lambda c: [x(c) for x in changes]


def gate(names):
    def change(c):
        json.dump(names, open("state/signal_gate.json", "w"))
    return change


def write(path, text):
    return lambda c: open(path, "w").write(text)


BACK = object()
BTC2 = put(**{A: swap(1), B: swap(1)})
NONE = float("nan")
WHO = {
    "state_unreadable": judged(("its state is half written: it goes on", put(**{A: '{"symbol": "BTCU'}), False),
                               ("it reads again, flat: stopped", put(**{A: swap(0)}), True)),
    "state_missing": judged(("its state is not there: it goes on", put(**{A: None}), False),
                            ("it is back, flat: stopped", put(**{A: swap(0)}), True)),
    "state_not_a_number": judged(("its signal is not a number: it goes on", put(**{A: swap(NONE)}), False),
                                 ("a number, 0: stopped", put(**{A: swap(0)}), True)),
    "amount_not_a_number": judged(("its amount is not a number: it goes on", put(amounts={A: "x"}, **{A: swap(0)}), False),
                                  ("a number: stopped", put(**{A: swap(0)}), True)),
    "one_of_two_flat": judged(BTC2, ("one flat, one not: it goes on", put(**{A: swap(0), B: swap(1)}), False),
                              ("both flat: stopped", put(**{A: swap(0), B: swap(0)}), True)),
    "one_of_two_unread": judged(BTC2, ("one flat, one does not read: it goes on", put(**{A: swap(0), B: "{"}), False),
                                ("both flat: stopped", put(**{A: swap(0), B: swap(0)}), True)),
    "none_flat_but_nothing": judged(
        put(amounts={A: 600.3, B: 0}, **{A: swap(1), B: swap(-1), D: swap(-1)}),
        ("some of it is left: it goes on", put(amounts={A: 600.3, B: 300.1}, **{A: swap(1), B: swap(-1)}), False),
        ("they cancel out, but for what adding fractions leaves: stopped",
         put(amounts={A: 600.3, B: 300.1, D: 300.2}, **{A: swap(1), B: swap(-1), D: swap(-1)}), True)),
    "joined_the_other_way": judged(("a second one, small and the other way: it goes on", put(amounts={A: 600, B: 100}, **{A: swap(1), B: swap(-1)}), False),
                                   ("a larger one, too little for an order: stopped", put(amounts={A: 600, B: 605}, **{A: swap(1), B: swap(-1)}), True)),
    "neighbour_unread": judged(put(amounts={A: 600, B: 100}, **{A: swap(1), B: swap(0)}),
                               ("one on the same symbol does not read: it goes on", put(**{A: swap(0), B: "{"}), False),
                               ("it reads: stopped", put(**{A: swap(0), B: swap(0)}), True)),
    "neighbour_elsewhere": judged(put(amounts={A: 600, B: 100}, **{A: swap(1), B: swap(0, "ETHUSDT")}),
                                  ("one that trades another symbol does not read: stopped", put(**{A: swap(0), B: "{"}), True)),
    "neighbour_unknown": judged(("one nobody knows the symbol of does not read: it goes on", put(**{A: swap(0), B: "{"}), False),
                                ("it is out of the settings: stopped", put(**{A: swap(0)}), True)),
    "neighbour_missing": judged(("one without a state: it goes on", put(**{A: swap(0), B: None}), False),
                                ("not funded: stopped", put(amounts={A: 600, B: 0}, **{A: swap(0), B: None}), True)),
    "neighbour_not_run_yet": judged(("one that has not run yet says it trades this symbol: it goes on",
                                     both(put(**{A: swap(0), B: None}), write(f"strategies/{B}/strategy.py", 'SYMBOL = "BTCUSDT"\n')), False),
                                    ("…another one: stopped", write(f"strategies/{B}/strategy.py", 'SYMBOL = "ETHUSDT"\n'), True)),
    "portfolio": judged(put(**{A: folio(BTCUSDT=1.0, ETHUSDT=0)}),
                        ("a weight is not a number: it goes on", put(**{A: folio(BTCUSDT=0, ETHUSDT=NONE)}), False),
                        ("…is text: it goes on", put(**{A: folio(BTCUSDT=0, ETHUSDT="1")}), False),
                        ("…is infinite: it goes on", put(**{A: folio(ETHUSDT=float("inf"))}), False),
                        ("the weight is 0: stopped", put(**{A: folio(BTCUSDT=0, ETHUSDT=0)}), True)),
    "portfolio_dropped": judged(put(**{A: folio(BTCUSDT=1.0, ETHUSDT=0)}),
                                ("the symbol is not in it any more: stopped", put(**{A: folio(ETHUSDT=0)}), True)),
    "portfolio_neighbour": judged(put(amounts={A: 600, B: 100}, **{A: swap(1), B: folio(BTCUSDT=0)}),
                                  ("a neighbour's weight of it is not a number: it goes on", put(**{A: swap(0), B: folio(BTCUSDT=NONE)}), False),
                                  ("…of another symbol beside it: it goes on", put(**{A: swap(0), B: folio(BTCUSDT=0, ETHUSDT=NONE)}), False),
                                  ("only of another symbol: stopped", put(**{A: swap(0), B: folio(ETHUSDT=NONE)}), True)),
    "waits_for_a_signal": judged(("it waits for a new signal: it goes on", both(put(**{A: swap(0)}), gate({A: 0})), False),
                                 ("nobody waits: stopped", gate({}), True)),
    "who_waits_unread": judged(("who waits does not read: it goes on", both(put(**{A: swap(0)}), write("state/signal_gate.json", "{")), False),
                               ("nobody waits: stopped", gate({}), True)),
    "settings_unread": judged(("the settings do not read: it goes on", both(put(**{A: swap(0)}), write("manager/portfolio_config.json", "{")), False),
                              ("they read: stopped", put(**{A: swap(0)}), True)),
    "never_saved": judged(("read-only: it goes on", both(put(**{A: swap(0)}), on("pf", "portfolio_configured", lambda: False)), False),
                          ("saved: stopped", on("pf", "portfolio_configured", BACK), True)),
    "no_book": judged(("the book is not there yet: it goes on",
                       both(put(**{A: swap(0)}), on("pf", "book_ready", lambda *a: False), on("pf", "_auto_baseline", lambda *a, **k: {"reason": "read"}),
                            on("pf", "_baseline_stuck", lambda *a: False)), False),
                      ("it is: stopped", both(on("pf", "book_ready", BACK), on("pf", "_auto_baseline", BACK)), True)),
    "venue_not_told": judged(("which exchange is not known: it goes on",
                              both(put(**{A: swap(0)}), on("pf", "_route_doubts", lambda cfg: ([], ["bitunix", "okx"], False))), False),
                             ("it is: stopped", on("pf", "_route_doubts", BACK), True)),
    "old_target": judged(("its target is an old one: it goes on", both(put(**{A: swap(0)}), on("pf", "_stale_target_age", lambda n: 9999.0)), False),
                         ("a new one: stopped", on("pf", "_stale_target_age", BACK), True)),
    "just_woke": judged(("not computed since the computer woke: it goes on", both(put(**{A: swap(0)}), on("pf", "_wake_held", lambda names, stale: {A})), False),
                        ("computed: stopped", on("pf", "_wake_held", BACK), True)),
    "nobody_named": judged(("it does not say for whom it runs: it goes on",
                            both(put(**{A: swap(0)}), lambda c: c.ex._inflight[SYM].update(strategies=(), was=c.ex._inflight[SYM]["strategies"])), False),
                           ("it does: stopped", lambda c: c.ex._inflight[SYM].update(strategies=c.ex._inflight[SYM]["was"]), True)),
    "judging_fails": judged(("the judging breaks: it goes on", both(put(**{A: swap(0)}), on("pf", "_entry_over", lambda *a, **k: 1 / 0)), False),
                            ("it works: stopped", on("pf", "_entry_over", BACK), True)),
}


def rule():
    """_entry_over by itself: every reason to let the entry go on, against the same round without it."""
    c = new()
    pf = c.pf
    for n, sym in ((B, "ETHUSDT"), (D, SYM)):   # not run yet: a source, no state
        os.makedirs(f"strategies/{n}", exist_ok=True)
        open(f"strategies/{n}/strategy.py", "w").write(f'SYMBOL = "{sym}"\n')
    two = lambda n: {"amounts": {A: 600.0, n: 600.0}, "exchanges": {A: "bitunix", n: "bitunix"}}

    def over(row=None, sym=SYM, sign=1, names=(A,), venue="bitunix", pending=(), others=None, cs=None, **read):
        r = {"amounts": {A: 600.0}, "exchanges": {A: "bitunix"}, "states": {A: swap(0)}, "unreadable": {}, "keys": {}, "no_entry": False, **read}
        target = {} if row is None else {sym: {"side": None, "size": 0.0, "contributors": cs or [{"strategy": A, "amount": 600.0, "position": 0.0}], **row}}
        return pf._entry_over(sym, sign, names, venue, r, {**target, **(others or {})}, pending)

    for name, kw in {"flat": {"row": {}}, "not in the targets": {}, "a cent's fraction": {"row": {"side": "long", "size": 0.004}},
                     "the other way": {"row": {"side": "short", "size": 5.0}},
                     "a short, the other way": {"row": {"side": "long", "size": 5.0}, "sign": -1},
                     "gone from the settings": {"amounts": {}, "exchanges": {}, "states": {}},
                     "0 in the settings, its state unread": {"amounts": {A: 0}, "states": {}, "unreadable": {A: "x"}},
                     "moved to another exchange, which wants it": {"exchanges": {A: "okx"}, "row": {"side": "long", "size": 600.0},
                                                                    "cs": [{"strategy": A, "amount": 600.0, "position": 1.0}]},
                     "…with one that stays, flat": {"exchanges": {A: "okx", B: "bitunix"}, "names": (A, B), "amounts": {A: 600.0, B: 600.0},
                                                    "states": {A: swap(1), B: swap(0)}, "row": {"side": "long", "size": 600.0},
                                                    "cs": [{"strategy": A, "amount": 600.0, "position": 1.0}, {"strategy": B, "amount": 600.0, "position": 0.0}]},
                     "spot, more sold than bought": {"sym": SYM + "@spot", "row": {}},
                     "another one's symbol": {"amounts": {A: 600.0, B: 600.0}, "exchanges": {A: "bitunix", B: "bitunix"}, "unreadable": {B: "x"}, "keys": {B: ["ETHUSDT"]}},
                     "one not run yet, on another symbol": two(B),
                     "one that does not read, on another exchange": {"amounts": {A: 600.0, B: 600.0}, "exchanges": {A: "bitunix", B: "okx"}, "unreadable": {B: "x"}},
                     }.items():
        c.check(over(**kw), f"stops: {name}")
    for name, kw in {"wanted": {"row": {"side": "long", "size": 600.0}}, "a short wanted": {"row": {"side": "short", "size": 600.0}, "sign": -1},
                     "a cent and more": {"row": {"side": "long", "size": 0.02}},
                     **{f: {"row": {f: v}} for f, v in {"gated": True, "wait_reduce": True, "awaiting": {B: 1}, "unrouted": [B],
                                                        "stale_target": [B], "no_entry": True}.items()},
                     "its strategy's target is old, on another symbol": {"others": {"ETHUSDT": {"stale_target": [A]}}},
                     "the symbol waits on the book": {"pending": {SYM}}, "who waits is not known": {"no_entry": True},
                     "no exchange named": {"venue": None}, "nobody named": {"names": ()}, "a name missing": {"names": (A, None)},
                     "no exchange routed": {"exchanges": {A: ""}}, "no state": {"states": {}}, "unreadable": {"unreadable": {A: "x"}},
                     "text for a signal": {"states": {A: swap("0")}}, "no symbol": {"states": {A: {"position": 0}}},
                     "one not run yet, on this symbol": two(D), "one not run yet that does not say": two("other_e"),
                     "a neighbour on it does not read": {"amounts": {A: 600.0, B: 600.0}, "exchanges": {A: "bitunix", B: "bitunix"}, "unreadable": {B: "x"}, "keys": {B: [SYM]}},
                     "…its amount not a number, on this symbol": {"amounts": {A: 600.0, B: float("nan")}, "exchanges": {A: "bitunix", B: "bitunix"},
                                                                   "states": {A: swap(0), B: swap(0)}, "unreadable": {B: "amount"}},
                     }.items():
        c.check(not over(**kw), f"goes on: {name}")
    return c.out, c.ws


# ── what goes on ──

def smaller():
    """1000 → 300 in the middle: bought whole, then reduced."""
    c = new()
    under_way(c, CUSTOM)
    c.set_target(300, CUSTOM)
    c.round()
    c.check(not told(c), "it goes on")
    c.let_go()
    c.check(c.net() == 0.01, "it is bought whole", c.net())
    at_once(c)
    c.settle()
    c.check((c.net(), c.book()) == (0.005, 0.005), "then reduced", (c.net(), c.book()))
    return c.out, c.ws


def a_close():
    """Half of it is on its way out when the signal goes flat: a close is not stopped, the rest follows it."""
    c = new()
    c.set_target(600)
    c.settle(2)
    c.fills(120, 180)
    c.set_target(300, CUSTOM)
    c.round()
    until(lambda: c.net() < 0.01)
    c.set_target(0, CUSTOM)
    c.round()
    c.round()
    c.check(c.running() and not told(c), "it goes on")
    c.let_go()
    c.check(c.net() == 0.005, "to its end", c.net())
    at_once(c)
    c.settle()
    c.check((c.net(), c.book()) == (0.0, 0.0), "closed", (c.net(), c.book()))
    return c.out, c.ws


def one_judged():
    """Judging one symbol breaks: the other's entry stops all the same."""
    c = new(symbols=(SYM, "ETHUSDT"))
    c.fills(0, 0)
    c.set_target(600, CUSTOM)
    c.round()
    over = c.pf._entry_over
    c.pf._entry_over = lambda sym, *a: 1 / 0 if sym == SYM else over(sym, *a)
    c.set_target(0, CUSTOM)
    c.round()
    c.check([c.ex._inflight[x]["stop"].is_set() for x in (SYM, "ETHUSDT")] == [False, True], "the other one is stopped")
    c.let_go()
    return c.out, c.ws


# ── while it stops ──

def filled_as_cancelled():
    """The chase's order fills whole while its cancel is on the way: booked, and nothing bought on top."""
    c = new()
    under_way(c, CHASE)
    answer = fake.answer

    def first(st, method, path, q, key):
        if path.endswith("/cancel_orders") and resting(st):
            o = resting(st)[-1]
            part_fill(st, fake._d(o["qty"]) - fake._d(o["tradeQty"]))
            o["status"] = "FILLED"
        return answer(st, method, path, q, key)
    fake.answer = first
    c.set_target(0, CHASE)
    c.round()
    stopped(c)
    c.wait()
    fake.answer = answer
    c.check((c.net(), c.book()) == (0.01, 0.01), "0.01, all of it on the book", (c.net(), c.book()))
    fake.update(c.sx, lambda st: st.update(limit_fill_reads=1))
    c.settle()
    c.check((c.net(), c.book()) == (0.0, 0.0), "and closed", (c.net(), c.book()))
    return c.out, c.ws


def deaf_to(c, paths, gate_=None):
    """The exchange does what it is asked, its answer is lost. → a switch"""
    import requests
    send, on_ = requests.adapters.HTTPAdapter.send, [True]

    def answers(adapter, req, **kw):
        lost = on_[0] and any(p in req.url for p in paths)
        if lost and gate_:
            gate_[0].set()
            gate_[1].wait(60)
        r = send(adapter, req, **kw)
        if lost:
            raise requests.ConnectionError("no answer")
        return r
    requests.adapters.HTTPAdapter.send = answers
    return on_


def cancel_unanswered():
    """The chase's cancel is not confirmed: parked, and closed once what it filled is known."""
    c = new()
    part = under_way(c, CHASE)
    deaf = deaf_to(c, ("/trade/cancel_orders", "/trade/get_"))
    c.set_target(0, CHASE)
    c.round()
    stopped(c)
    c.wait(90)
    c.check(not c.running() and c.net() == part, "it ends, nothing more is bought", c.net())
    c.round()
    c.check(c.net() == part, "nothing is sent while its order is not known", c.net())
    deaf[0] = False
    fake.update(c.sx, lambda st: st.update(limit_fill_reads=1))
    c.settle(5)
    c.check((c.net(), c.book()) == (0.0, 0.0), "then what it filled is booked and closed, once", (c.net(), c.book(), c.notes[-4:]))
    return c.out, c.ws


def slice_unanswered():
    """The slice on its way as it is told to stop fills, and nobody says so."""
    c = new()
    going, go_on = threading.Event(), threading.Event()
    c.fills(300, 300)
    deaf = deaf_to(c, ("/trade/place_order",), (going, go_on))
    c.set_target(600, CUSTOM)
    c.round()
    c.check(going.wait(30), "(its first slice is on its way)")
    c.set_target(0, CUSTOM)
    c.round()
    c.check(told(c), "it is told to stop")
    open("state/ot_go", "w").close()
    go_on.set()
    c.wait(90)
    deaf[0] = False
    c.check(c.net() == 0.005, "that slice, and no more", c.net())
    c.settle(5)
    c.check((c.net(), c.book()) == (0.0, 0.0), "booked once it is known, then closed once", (c.net(), c.book(), c.notes[-4:]))
    return c.out, c.ws


def signal_back():
    """The signal is back before it ended: the rest is bought after it, by one execution."""
    c = new()
    part = under_way(c, CUSTOM)
    c.set_target(0, CUSTOM)
    c.round()
    c.set_target(600, CUSTOM)
    c.round()
    c.let_go()
    c.check(c.net() == part, "the one that was stopped buys nothing more", c.net())
    at_once(c)
    c.settle()
    c.check((c.net(), c.book()) == (0.01, 0.01), "0.01, never more", (c.net(), c.book()))
    return c.out, c.ws


def paused():
    """The user pauses as it is told to stop: nothing goes out until they start it again."""
    c = new()
    part = under_way(c, CUSTOM)
    c.set_target(0, CUSTOM)
    c.round()
    stopped(c)
    from lib import guard
    guard.trip_halt("the user paused", "web")
    c.round()
    c.let_go()
    sent = orders(c)
    c.settle(2)
    at_once(c)
    c.check((c.net(), c.book(), orders(c)) == (part, part, sent), "what it filled is booked, nothing is sent", (c.net(), c.book(), orders(c), sent))
    guard.clear_halt("web")
    c.settle(4)
    c.check((c.net(), c.book()) == (0.0, 0.0), "started again: closed", (c.net(), c.book()))
    return c.out, c.ws


def ends_inside():
    """It ends after the round read the book: the close is the next round's, and goes once."""
    c = new()
    part = under_way(c, CUSTOM)
    diff = c.pf.compute_diff

    def then(*a, **k):
        out = diff(*a, **k)
        c.pf.compute_diff = diff
        c.let_go()
        return out
    c.set_target(0, CUSTOM)
    c.round()
    stopped(c)
    c.pf.compute_diff = then
    c.round()
    c.check((c.net(), c.book()) == (part, part), "the round sends nothing for it", (c.net(), c.book()))
    sent = orders(c)
    at_once(c)
    c.settle()
    c.check((c.net(), c.book(), orders(c)) == (0.0, 0.0, sent + 1), "the next closes it, one order", (c.net(), c.book(), orders(c) - sent))
    return c.out, c.ws


def last_shot(held=0.0):
    """Its slice was under the exchange's minimum and the rest was to go as one market order: not any more. `held` = what Blave
    had before: its close waited for this one to end, and goes at once."""
    c = new()
    if held:
        c.set_target(600)
        c.settle(2)
        c.check(c.net() == held, "(long already)", c.net())
    sent = orders(c)
    from lib import venue_wiring
    going, go_on, place = threading.Event(), threading.Event(), venue_wiring.auto_place_order

    def small(*a, **k):
        if going.is_set():
            return place(*a, **k)
        going.set()
        go_on.wait(60)
        return False
    venue_wiring.auto_place_order = small
    c.set_target(1200 if held else 600, TWAP)
    c.round()
    c.check(going.wait(30), "(its slice is on its way)")
    c.set_target(0, TWAP)
    c.round()
    c.kicked()
    go_on.set()
    c.wait()
    c.check((c.net(), orders(c)) == (held, sent), "no market order for the rest", (c.net(), orders(c)))
    c.check(c.kicked(), "the next round is asked for")
    c.set_target(0)
    c.round()
    c.check((c.net(), c.book()) == (0.0, 0.0), "nothing is left after it", (c.net(), c.book()))
    return c.out, c.ws


def moved(c, style):
    """The settings as they are saved for a strategy that now trades on the second account alone."""
    plan(c, style, **{A: swap(1)})
    cfg = json.load(open("manager/portfolio_config.json"))
    json.dump({**cfg, "amounts": {A: 0}, "allocations": {A: {chain.ACCT2: 600}}}, open("manager/portfolio_config.json", "w"))


def on_the_second(ws, what=None):
    if what:
        return print("RESULT " + json.dumps(on_the_added(ws, what)))
    c = chain.Chain(join=ws)
    moved(c, {"type": "market"})
    c.settle(2)
    print(c.net(), c.book())


def another_account():
    """The strategy moves to another account of the exchange: this one's entry stops, and what it bought is closed. (This one is
    the account from before there were several: the strategy stays in its settings, at 0. For the others it is gone: `rule`.)"""
    c = new(two=True)
    under_way(c, CUSTOM)
    moved(c, CUSTOM)
    c.round()
    c.check(told(c), "it is told to stop")
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--second", c.ws], capture_output=True, text=True, timeout=120)
    c.check(r.stdout.split() == ["0.01", "0.01"], "the other account buys its own", (r.stdout + r.stderr)[-800:])
    moved(c, CUSTOM)
    c.let_go()
    at_once(c)
    c.settle()
    c.check((c.net(), c.book()) == (0.0, 0.0), "nothing is left here", (c.net(), c.book()))
    c.check(c.net(key=chain.KEY2) == 0.01, "the other account's stays", c.net(key=chain.KEY2))
    return c.out, c.ws


def on_the_added(ws, what):
    c = chain.Chain(join=ws)
    under_way(c, CUSTOM)
    here = what == "here"
    if here:   # the money is on this account alone, and the original one's route names another exchange
        plan(c, CUSTOM, amounts={A: 0}, routes={A: "okx"}, **{A: swap(1)})
    else:   # …on the original one alone, and the signal does not read: only the settings say it is gone from here
        plan(c, CUSTOM, **{A: "{"})
    cfg = json.load(open("manager/portfolio_config.json"))
    json.dump({**cfg, "allocations": {A: {chain.ACCT2 if here else "bitunix": 600}}}, open("manager/portfolio_config.json", "w"))
    c.round()
    c.check(told(c) != here, "it goes on" if here else "it is told to stop")
    c.let_go()
    c.check((c.net() == 0.01) == here, "and buys the whole" if here else "and buys no more", c.net())
    return c.out


def added_account(what):
    """The process of an added account judges its entry by that account's money and route, not by the original one's."""
    def go():
        c = new(two=True)
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--second", c.ws, what], capture_output=True, text=True, timeout=120)
        got = [json.loads(x[7:]) for x in r.stdout.splitlines() if x.startswith("RESULT ")]
        c.check(got, "(its process ran)", (r.stdout + r.stderr)[-800:])
        return c.out + (got[0] if got else []), c.ws
    return go


def users_own():
    """The user closes a position of their own while the entry runs; then the signal goes flat: only Blave's part is sold."""
    c = new(theirs=0.02)
    under_way(c, TWAP, base=0.02)
    fake.manual(c.sx, chain.KEY, "SELL", 0.02)
    c.set_target(0, TWAP)
    c.round()
    stopped(c)
    c.wait()
    c.settle(5)
    c.check((c.net(), c.book()) == (0.0, 0.0), "Blave's part is sold, and no more", (c.net(), c.book(), c.notes[-4:]))
    return c.out, c.ws


def older_execute():
    """Beside a lib/execute.py from before it (files reach a machine one at a time) the round trades as it did."""
    c = new()
    for f in ("stop_entries", "stop_overdue"):
        if hasattr(c.ex, f):
            delattr(c.ex, f)
    c.set_target(600)
    c.settle(2)
    c.check((c.net(), c.book()) == (0.01, 0.01), "bought", (c.net(), c.book()))
    c.set_target(0)
    c.settle(2)
    c.check((c.net(), c.book()) == (0.0, 0.0), "closed", (c.net(), c.book()))
    return c.out, c.ws


# ── past its deadline ──

def overdue(how="flat"):
    def go():
        c = new()
        from lib import events
        said = []
        events._appender = lambda ev, payload=None, ts=None: (said.append((ev, (payload or {}).get("kind"))), 1)[1]
        stuck = lambda: [k for ev, k in said if ev == "execution_stuck"]
        part = under_way(c, CUSTOM)
        if how != "order_first":
            c.set_target(0, CUSTOM)
        if how == "paused":
            from lib import guard
            guard.trip_halt("the user paused", "web")
        elif how == "read_only":
            c.pf.portfolio_configured = lambda: False
        elif how == "settings_unread":
            c.pf.load_portfolio_config = lambda: 1 / 0
        c.off += 24 * 3600
        for _ in range(2):   # past the deadline, not the grace
            try:
                c.round()
            except ZeroDivisionError:
                pass
        c.check(stuck() == [], "not said within the grace", stuck())
        c.off += c.ex._OVERDUE_GRACE_S + 60
        if how == "order_first":
            c.ex.dispatch_order(SYM, 600.0, None, exchange="bitunix")
            c.check(stuck() == ["overdue"], "said as an order meets it", stuck())
        for _ in range(3):
            try:
                c.round()
            except ZeroDivisionError:
                pass
        c.check(stuck() == ["overdue"], "said once", stuck())
        c.check(told(c), "and told to stop")
        c.ex.dispatch_order(SYM, 600.0, None, exchange="bitunix")
        c.check(stuck() == ["overdue"], "an order that meets it says nothing more", stuck())
        c.check((c.net(), c.book()) == (part, 0.0), "what it filled is on the book only as it ends", (c.net(), c.book()))
        c.let_go()
        c.check((c.net(), c.book()) == (part, part), "then it is", (c.net(), c.book()))
        return c.out, c.ws
    return go


def full_hour():
    """An exchange that takes orders around its funding settlements: a chase rests on through one, and no round is asked for because of it."""
    c = new()
    from lib import order_bitunix as lib   # were it asked, it would always be in one
    lib.settle_hold_until, lib.last_settled, lib.own_stop_legs = lambda *a, **k: time.time() + 60, lambda s: time.time() - 1, lambda: {(SYM, "long"): True}
    c.ex._CHASE_TIMEOUT_S = 10 ** 6
    fake.update(c.sx, lambda st: st.update(limit_fill_reads=None))
    c.off += (28780 - time.time()) % 28800   # 8 h apart
    c.set_target(600, CHASE)
    c.round()   # 6 s on
    c.check(until(lambda: resting(fake.read(c.sx))), "(it rests)")
    fake.update(c.sx, lambda st: part_fill(st, PART))
    n, wake = orders(c), c.rec._entry_wake_at
    c.kicked()
    for left in (8, -2, -65):   # before it, in it, after it
        c.off += (28800 - left - time.time()) % 28800
        time.sleep(1)
        c.check(c.running() and not told(c) and orders(c) == n and len(resting(fake.read(c.sx))) == 1, f"it rests on {left} s before the settlement",
                (c.running(), orders(c), c.notes[-3:]))
        c.rec._after_settlement(False)
        c.check(not c.kicked() and c.rec._entry_wake_at == wake and not c.rec._stops_first(SYM) and not c.ex.ended_for_settlement(),
                "no round for it, nothing waits", (c.rec._entry_wake_at, wake))

    def whole(st):
        o = resting(st)[-1]
        part_fill(st, 0.01 - PART)
        o["status"] = "FILLED"
    fake.update(c.sx, whole)
    c.wait()
    c.settle()
    c.check((c.net(), c.book(), orders(c)) == (0.01, 0.01, n) and not c.failed, "bought whole with that one order, booked once", (c.net(), c.book(), orders(c), c.failed))
    return c.out, c.ws


chain.SCENARIOS = {**{f"flat_{n}_{w}": flat(s, k) for n, s in STYLES.items() for w, k in (("long", 1), ("short", -1))},
                   **{f"nothing_yet_{n}": nothing_yet(s) for n, s in STYLES.items()},
                   "removed": flat(CUSTOM, 1, "removed"), "amount_0": flat(CUSTOM, 1, "amount"),
                   "a_lot": a_lot, "adding": adding, "rule": rule, **WHO, "smaller": smaller, "a_close": a_close, "one_judged": one_judged,
                   "filled_as_cancelled": filled_as_cancelled, "cancel_unanswered": cancel_unanswered, "slice_unanswered": slice_unanswered,
                   "signal_back": signal_back, "paused": paused, "ends_inside": ends_inside, "last_shot": last_shot, "last_shot_adding": lambda: last_shot(0.01),
                   "another_account": another_account, "full_hour": full_hour, "added_account_here": added_account("here"), "added_account_gone": added_account("gone"),
                   "users_own": users_own, "older_execute": older_execute,
                   **{f"overdue_{h}": overdue(h) for h in ("flat", "paused", "read_only", "settings_unread", "order_first")}}
chain.second = on_the_second
if __name__ == "__main__":
    sys.exit(chain.main())
