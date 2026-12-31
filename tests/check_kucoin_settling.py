"""KuCoin takes no order until a funding settlement is over (300015): a strategy's order is not refused then, so nobody is told, nothing is held back or
parked, and it goes out once that is over. One scenario per way of ordering × what leaves: an entry, a close, both of a flip.
A close is sent again within the minute, an entry with the next round; a close still not taken after ten minutes is one that failed."""
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kucoin_fake as fake  # noqa: E402
from kucoin_chain import K, Chain, main  # noqa: E402

STYLES = {"market": {"type": "market"}, "chase": {"type": "chase"}, "twap": {"type": "twap", "duration_min": 60}, "custom": {"type": "custom", "module": "mine"}}
SHORT = {"twap": {"duration_min": 2}}   # three slices not taken end one: minutes, not a quarter of an hour


class Waits(threading.Event):
    """A wait with an end to it is the test's clock moving."""
    chain = None

    def wait(self, timeout=None):
        if timeout is None or self.is_set():
            return super().wait(timeout)
        self.chain.off += timeout
        return self.is_set()


def run(style, what):
    c = Chain(f"settling-{style}-{what}")
    os.makedirs("manager/executors", exist_ok=True)
    with open("manager/executors/mine.py", "w") as f:
        f.write("def execute(symbol, side, usd, ctx):\n    ctx.place_slice(usd)\n")
    Waits.chain, threading.Event = c, Waits
    how, was = {**STYLES[style], **SHORT.get(style, {})}, 0 if what == "entry" else 10
    if was:
        c.set_target(was)
        c.settle()
        c.order.place_protective_orders(c.env, c.sym, "long", sl_price=fake.MARKS[c.v] * 0.96)
        c.settle(2)
    c.check((c.held(), c.book(), c.stops()) == (was, was, [was] * bool(was)), f"(holds {was})", (c.held(), c.book(), c.stops()))
    c.notes.clear()
    c.state(settling=True)
    n = len(fake.sent(c.sx))
    want = {"entry": 10, "close": 0, "flip": -10}[what]
    c.set_target(want, style=how)
    till = time.time() + 300
    while time.time() < till:
        c.settle(1)
        c.off += 60
    backoff = json.load(open(c.pf.REJECT_BACKOFF_PATH)) if os.path.exists(c.pf.REJECT_BACKOFF_PATH) else {}
    c.check((c.held(), c.book()) == (was, was) and len(fake.sent(c.sx)) > n, "it was tried, and nothing changed", (c.held(), c.book(), c.stops()))
    c.check(not c.errors() and not backoff.get("legs") and not backoff.get("told") and not c.un.load() and not c.guard.halted() and not c.notes,
            "  no failed order, nothing held back, nothing parked, nobody told", (c.errors(), backoff, c.un.load(), c.guard.halted(), c.notes))
    c.state(settling=False)
    near = 1 if style == "twap" and want else 0   # its slices are rounded one by one
    for _ in range(30):
        if c.book() == c.held() and abs(c.held() - want) <= near:
            break
        fake.fill(c.sx, K)   # what a chase rests
        c.settle(1)
        c.off += 20
    c.check(c.held() == c.book() and abs(c.held() - want) <= near and not c.errors(), "over: it goes out", (c.held(), c.book(), c.errors()))
    return c.out, c.ws


def midway(style):
    """It begins while an execution is under way: what filled is booked, once, and the rest goes out after it. A resting order that cannot be taken
    off then is waited for like any whose end is not known."""
    c = Chain(f"settling-midway-{style}")
    Waits.chain, threading.Event = c, Waits
    real, seen = c.order._request, []

    def request(method, path, *a, **k):
        got = real(method, path, *a, **k)
        if method == "POST" and path == "/api/v1/orders" and not seen:
            seen.append(1)
            c.state(settling=True)
            fake.fill(c.sx, K, 4)   # 4 of what rests
            fake.update(c.sx, lambda st: st["marks"].update({c.v: st["marks"][c.v] * 1.001}))
        return got
    c.order._request = request
    c.set_target(10, style=STYLES[style])
    c.settle(2)
    part = c.held()
    c.check(0 < part < 10 and c.book() in (0, part) and {e.get("kind") for e in c.errors()} == ({"order_unconfirmed"} if style == "chase" else set()) and not c.guard.halted(), "(part of it filled, then it settles)", (part, c.book(), c.errors(), c.un.load()))
    c.off += 180
    c.settle(2)
    c.check(c.held() == part, "nothing more while it lasts", c.held())
    c.state(settling=False)
    for _ in range(40):
        if c.book() == c.held() and abs(c.held() - 10) <= 1 and not c.un.load():
            break
        fake.fill(c.sx, K)
        c.settle(1)
        c.off += 30
    c.check(c.held() == c.book() and abs(c.held() - 10) <= 1 and not c.un.load() and not [e for e in c.errors() if not e.get("kind")] and not c.guard.halted(), "over: the rest of it, once",
            (c.held(), c.book(), c.un.load(), c.errors()))
    return c.out, c.ws


class Later:
    """threading.Timer, let off by daemon()."""
    on = []

    def __init__(self, wait, fn, args=()):
        self.at, self.fire, self.args = Waits.chain.now() + wait, fn, args

    def start(self):
        self.on.append(self)

    def is_alive(self):
        return self in self.on


def daemon(c, seconds):
    """The reconciler's own loop for `seconds`: a round when it is kicked, else every 5 minutes. When each round was, from now."""
    kick, begun, rounds = c.ex._KICK_PATH, c.now(), []
    last = begun
    while last < begun + seconds:
        if os.path.exists(kick):
            os.remove(kick)
            c.off += 5
        else:
            due = min([last + 300] + [t.at for t in Later.on])
            c.off += max(0.0, due - c.now())
            for t in [t for t in Later.on if t.at <= c.now()]:
                Later.on.remove(t)
                t.fire(*t.args)
            if os.path.exists(kick) or due < last + 300:
                continue
        last = c.now()
        rounds.append(round(last - begun))
        c.settle(1)
    return rounds


def lasting(style, what, crossed=False):
    """It does not end: a close is tried every half minute, ten minutes on it failed; an entry is tried with the rounds and nobody is told.
    crossed: a chase whose every limit would cross, which goes market."""
    c = Chain(f"settling-lasting-{style}-{what}{'-crossed' * crossed}")
    c.now, Later.on = time.time, []
    os.makedirs("manager/executors", exist_ok=True)
    with open("manager/executors/mine.py", "w") as f:
        f.write("def execute(symbol, side, usd, ctx):\n    ctx.place_slice(usd)\n")
    Waits.chain, threading.Event, threading.Timer = c, Waits, Later
    how, was, want = {**STYLES[style], **SHORT.get(style, {})}, 0 if what == "entry" else 20, {"entry": 20, "close": 0, "part": 10}[what]
    if was:
        c.set_target(was)
        c.settle(3)
    c.check((c.held(), c.book()) == (was, was), f"(holds {was})", (c.held(), c.book()))
    if crossed:
        c.order.place_limit_order = lambda *a, **k: {"status": "post_only_rejected"}
    c.state(settling=True)
    c.set_target(want, style=how)
    if os.path.exists(c.ex._KICK_PATH):
        os.remove(c.ex._KICK_PATH)
    n, began = len(fake.sent(c.sx, "POST")), c.now()
    c.settle(1)
    quick = daemon(c, 350)
    sent = len(fake.sent(c.sx, "POST")) - n
    c.check(not c.errors() and not c.notes, "under ten minutes: nobody is told", (c.errors(), c.notes))
    if what == "entry":
        c.check(len(quick) <= 3 and all(b - a >= 200 for a, b in zip(quick, quick[1:])), "an entry waits for the next round", quick)
        daemon(c, 3600)
        c.check(not c.errors() and not c.notes, "  however long it lasts", (c.errors(), c.notes))
        c.state(settling=False)
        return c.out, c.ws
    c.check(len(quick) >= 4 and all(20 <= b - a <= 200 for a, b in zip(quick, quick[1:])) and 4 <= sent <= 40, "a close is tried again within the minute, not every few seconds", (quick, sent))
    while not c.errors() and c.now() < began + 3000:
        daemon(c, 60)
    rows, took = c.errors(), c.now() - began
    row = rows[0] if rows else {}
    c.check(len(rows) == 1 and row.get("wont_clear") == "symbol" and row.get("closes") == ("all" if what == "close" else "part") and not row.get("silent") and row.get("since")
            and row.get("still_booked") is None and 600 <= took <= 1000, "ten minutes on: one row, a close the exchange takes no order on the symbol for, told", (took, rows))
    c.check(row.get("exec_filled") is (None if style == "market" else False), "  no fill of it is claimed", row)
    slow = daemon(c, 3600)
    c.check(len(slow) <= 14 and len(c.errors()) == 1 and c.held() == was, "  after that every round, and not told again", (slow, c.errors()))
    c.state(settling=False)
    daemon(c, 900)
    for _ in range(20):
        if c.book() == c.held() == want:
            break
        fake.fill(c.sx, K)
        daemon(c, 60)
    c.check(abs(c.held() - want) <= 1 and c.held() == c.book(), "over: it goes out", (c.held(), c.book()))
    if style == "market" and what == "part":   # the next settlement, hours later
        c.off += 4 * 3600
        c.state(settling=True)
        c.set_target(0, style=how)
        os.path.exists("manager/order_errors.json") and os.remove("manager/order_errors.json")
        c.settle(1)
        daemon(c, 300)
        c.check(not c.errors(), "the next settlement counts from its own start", c.errors())
    return c.out, c.ws


def unknown():
    """The order's answer is lost and what looks it up meets the settlement: its outcome is not known."""
    c = Chain("settling-unknown")
    e = c.acct.KucoinError("x", code="300015")
    try:
        raise c.un.OrderOutcomeUnknown("lost") from e
    except c.un.OrderOutcomeUnknown as u:
        c.check(c.ex._settings_unread(e) and not c.ex._settings_unread(u), "the settlement's own refusal alone is one that nothing was sent for")
    return c.out, c.ws


SCENARIOS = {f"{s}_{w}": (lambda s=s, w=w: run(s, w)) for s in STYLES for w in ("entry", "close", "flip")}
SCENARIOS.update({f"lasting_{s}_{w}": (lambda s=s, w=w: lasting(s, w)) for s in STYLES for w in ("entry", "close", "part")})
SCENARIOS.update({f"lasting_crossed_{w}": (lambda w=w: lasting("chase", w, True)) for w in ("entry", "close")})
SCENARIOS.update(unknown=unknown, midway_chase=lambda: midway("chase"), midway_twap=lambda: midway("twap"))

if __name__ == "__main__":
    sys.exit(main(__file__, SCENARIOS))
