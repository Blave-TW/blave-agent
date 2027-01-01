"""Close all from an agent's turn on KuCoin, which fills a close in several orders: the closes may take longer than the turn's
25 s of waiting (manager/flatten.TURN_SETTLE_BUDGET_S), and that must not count as waiting. A real turn is open meanwhile (tests/_real_turn.py).

  whole     one order fills it: closed, no failure told
  slow      ten orders in 90 s: all of it is closed
  time_up   KuCoin's own 2 minutes are up after 3 of 10: what is left keeps its book and stop, the row, the record and the output say so
  refused   the second order is refused: the same
  settles   KuCoin settles until its time is up: the same, and that is why
  late      the user had closed 4 of Blave's 10; the list still shows the last order for 2 s, 30 s into the run: not told as left open
  look      30 s went on another symbol: one that the user closed some of is still read again, and closed
  symbol_*  one symbol instead (manager/close_symbol.py): slow, time_up and refused
  brokers   … : a Taiwan broker after it still gets its 25 s, and two of them share it

Run: cd blave-agent && .venv/bin/python tests/check_kucoin_close_in_turn.py [scenario]
"""
import json
import logging
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _real_turn  # noqa: E402
import check_kucoin_close_parts as parts  # noqa: E402
from kucoin_chain import K, fake, main  # noqa: E402


class Said(logging.Handler):
    """What the command prints: flatten speaks through logging."""

    def __init__(self):
        super().__init__(logging.INFO)
        self.lines = []

    def emit(self, r):
        self.lines.append(f"{r.levelname} {r.getMessage()}")


def press(c, hook=lambda fl: None, how="flatten"):
    """Close all (or one symbol: Blave's part), as the tool of a turn that is open. -> its exit code; c.log what it printed, c.last close all's record."""
    turn, seen = json.loads(os.environ["CHECK_TURN"]), []
    c.hook = lambda fl: (seen.append(fl._in_turn()), hook(fl))
    said = Said()
    logging.getLogger().addHandler(said)
    logging.getLogger().setLevel(logging.INFO)
    os.environ.update(turn)
    try:
        got = parts.press(c, how)
    finally:
        for k in turn:
            os.environ.pop(k, None)
        logging.getLogger().removeHandler(said)
    assert seen == [True], "not in a turn"
    c.log, c.last = "\n".join(said.lines), json.load(open("state/last_flatten.json")) if how == "flatten" else None
    return got


def takes(c, seconds):
    """Every close takes this long to be known."""
    real = c.order._request

    def request(method, path, *a, **k):
        got = real(method, path, *a, **k)
        body = a[1] if len(a) > 1 else None
        if method == "POST" and path == parts.ORDERS and isinstance(body, dict) and body.get("reduceOnly") and not body.get("stop"):
            c.off += seconds
        return got
    c.order._request = request


def left_open(c, got, left, why):
    """`left` of the 10 are open and Blave's still, and everything that speaks says it."""
    un = [(u["key"], u["why"]) for u in c.last["unclosed"]]
    c.check(got == 1 and c.book() == left and c.held() == 10 + left and c.stops() == [left] and not c.un.load(),
            f"{10 - left} closed and booked, {left} left with their stop", (got, c.book(), c.held(), c.stops(), c.un.load()))
    c.check(c.last["ok"] is False and un == [("ETHUSDT", why)] and "ETHUSDT" not in c.last["closed"], "  the record names it as not closed", c.last)
    c.check(len(c.errors()) == 1 and "ETHUSDT" in str(c.errors()[0]), "  one row for the user", c.errors())
    c.check(any(x.startswith("ERROR") and "ETHUSDT" in x for x in c.log.splitlines()), "  the output says it", c.log[-900:])


def whole():
    c = parts.ready("turn-whole", depth=())
    got = press(c)
    parts.done(c, "flatten", [10])
    c.check(got == 0 and c.last["ok"] is True and c.last["closed"] == ["ETHUSDT"] and not c.errors(), "  said as closed", (got, c.last, c.errors()))
    return c.out, c.ws


def slow():
    c = parts.ready("turn-slow", depth=(1,) * 9)
    takes(c, 9)
    at = time.time()
    got = press(c)
    c.check(time.time() - at > 80, "(it takes over 80 s)", time.time() - at)
    parts.done(c, "flatten", list(range(10, 0, -1)))
    c.check(got == 0 and c.last["ok"] is True and not c.errors(), "  said as closed", (got, c.last, c.errors()))
    return c.out, c.ws


def time_up():
    c = parts.ready("turn-time-up", depth=(1,) * 9)
    parts.nth_post(c, 3, after=lambda: setattr(c, "off", c.off + 125))
    left_open(c, press(c), 7, "partial")
    c.check(len(c.closes()) == 3 and "未平完(成交 0.03 / 0.1)" in str(c.errors()), "  and how much of it", c.errors())
    c.check("0.03 of 0.1" in c.log, "  the output too", c.log[-900:])
    return c.out, c.ws


def refused():
    c = parts.ready("turn-refused")
    parts.nth_post(c, 2, before=lambda: fake.fault(c.sx, "POST", parts.ORDERS, ["300000", "no"]))
    left_open(c, press(c), 6, "partial")
    c.check("0.04 of 0.1" in c.log, "  and how much of it", c.log[-900:])
    return c.out, c.ws


def settles():
    c = parts.ready("turn-settles")
    parts.nth_post(c, 1, after=lambda: c.state(settling=True))
    c.at_sleep = lambda: c.at_beat()
    got = press(c)
    c.at_sleep = None
    c.check(got == 1 and c.book() == 6 and c.held() == 16 and c.last["ok"] is False and [u["key"] for u in c.last["unclosed"]] == ["ETHUSDT"],
            "4 closed and booked, 6 left, not said as closed", (got, c.book(), c.held(), c.last))
    c.check("正在結算，暫時不收單" in str(c.errors()[-1]), "  the user is told why", c.errors())
    return c.out, c.ws


def late():
    c = parts.ready("turn-late", theirs=0, stop=False)
    fake.manual(c.sx, K, c.v, -4)
    c.state(depth={})
    takes(c, 30)
    real, before = c.acct.get_positions, []

    def rows(env):
        now = real(env)
        if c.closes():
            if not before:
                before.append((time.time() + 2, shown))
            if time.time() < before[0][0]:
                return [dict(r) for r in before[0][1]]
        else:
            shown[:] = now
        return now
    shown, c.acct.get_positions = [], rows
    got = press(c)
    c.acct.get_positions = real
    c.check(before and c.closes() == [6] and c.held() == 0, "(6 sent, none is there)", (before, c.closes(), c.held()))
    c.check(got == 0 and c.book() == 0 and c.last["ok"] is True and "未平完" not in str(c.errors()), "said as closed, the book is empty", (got, c.book(), c.last, c.errors()))
    fake.manual(c.sx, K, c.v, 5)
    c.set_target(0, listed=False)
    c.guard.clear_halt("web")
    for _ in range(4):
        c.off += 65
        c.settle(1)
    c.check(c.closes() == [6] and c.held() == 5, "  the user buys 5 and trading is started: nothing of theirs is closed", (c.closes(), c.held(), c.book(), c.errors()))
    return c.out, c.ws


def symbol(kind):
    """One symbol: manager/close_symbol.py, Blave's part. It has none of the 25 s."""
    c = parts.ready(f"turn-symbol-{kind}", depth=(1,) * 9)
    if kind == "slow":
        takes(c, 9)
        got = press(c, how="blave")
        parts.done(c, "blave", list(range(10, 0, -1)))
        c.check(got == 0 and "SAY zh" in c.said and not c.errors(), "  said as closed", (got, c.said[-600:], c.errors()))
        return c.out, c.ws
    if kind == "time_up":
        parts.nth_post(c, 3, after=lambda: setattr(c, "off", c.off + 125))
    else:
        parts.nth_post(c, 4, before=lambda: fake.fault(c.sx, "POST", parts.ORDERS, ["300000", "no"]))
    got = press(c, how="blave")
    c.check(got == 1 and c.book() == 7 and c.held() == 17 and c.stops() == [7] and not c.un.load(), "3 closed and booked, 7 left with their stop", (got, c.book(), c.held(), c.stops(), c.un.load()))
    c.check("0.07" in c.said or "0.03" in c.said, "  the output says how much", c.said[-900:])
    return c.out, c.ws


def two(name):
    """Blave's 10 of ETH beside the user's 10 (agreed on), Blave's 30 of SOL, whose close takes 30 s."""
    c = parts.ready(name, stop=False, SOLUSDT=174.0)
    c.state(depth={})
    takes(c, 30)
    return c


def look():
    c = two("turn-look")
    for _ in range(3):   # what the user holds is agreed on
        c.off += 65
        c.settle(1)
    fake.manual(c.sx, K, c.v, -4)
    reads, real = [], c.acct.get_positions
    c.acct.get_positions = lambda env: (reads.append(len(c.closes())), real(env))[1]
    got = press(c)
    c.acct.get_positions = real
    c.check(reads[0] == 0 and reads.count(1) >= 2, "(some of it is missing: read twice more after SOL is closed)", (reads, got, c.errors()))
    c.check(c.closes() == [30, 6] and c.held() == 10 and c.book() == 0, "SOL, then the 6 left of Blave's ETH: the user's 10 stay",
            (c.closes(), c.held(), c.book(), c.errors()))
    c.check("snapshot_lag" not in str(c.errors()), "  not said as not read", (got, c.errors(), c.last))
    return c.out, c.ws


def brokers():
    c = two("turn-brokers")
    waits = []

    def hook(fl):
        real, venues = fl._wait_snapshot_settled, fl._venues

        def wait(vid, acct, wait_s=None, **k):
            if vid == "kucoin":
                return real(vid, acct, wait_s, **k)
            waits.append(wait_s)
            time.sleep(min(10.0, wait_s))
            raise fl._SnapshotLag("not yet")
        fl._wait_snapshot_settled, fl._venues = wait, lambda env: venues(env) + ["sinopac", "president", "capital"]
    press(c, hook)
    c.check(sorted(c.closes()) == [10, 30], "(both of KuCoin's are closed, in 60 s)", c.closes())
    c.check([round(w) for w in waits] == [25, 15, 5], "the first has 25 s, each one after it what is left", waits)
    return c.out, c.ws


SCENARIOS = dict(whole=whole, slow=slow, time_up=time_up, refused=refused, settles=settles, late=late, look=look, brokers=brokers,
                 **{f"symbol_{k}": (lambda k=k: symbol(k)) for k in ("slow", "time_up", "refused")})

if __name__ == "__main__":
    if "--scenario" not in sys.argv:
        with tempfile.TemporaryDirectory(prefix="kucoin-turn-") as d:
            env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}
            live = _real_turn.Live(d, {**env, "BLAVE_AGENT_HOME": d, "BLAVECLAW_HOME": d, "https_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9"})
            os.environ["CHECK_TURN"] = json.dumps(live.env)
            try:
                code = main(__file__, SCENARIOS)
            finally:
                live.end()
        sys.exit(code)
    sys.exit(main(__file__, SCENARIOS))
