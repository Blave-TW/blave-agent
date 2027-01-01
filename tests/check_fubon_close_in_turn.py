"""富邦期貨: 暫停並關閉部位 from an agent's turn (tests/_real_turn.py: a real one is open), on tests/_fubon_world.py. The turn's 25 s of
waiting (manager/flatten.TURN_SETTLE_BUDGET_S) must be enough for the snapshot to catch up with an order just sent, and must not cut a close
short; whatever is not closed stays on the book, is told, and is in what the command prints and records.

  filled        closed; right after an entry as well: the read waits for it
  parts         12 lots, two orders of over 25 s each: all closed
  part_lost     … the line goes at the second: 10 booked, 2 may be open, told
  no_report     nothing comes back in time: not said as closed, no second order; the late fill is booked
  lost          the line goes as it is sent, filled or not: the same
  no_line       no login goes through: nothing sent, told
  shut          after the day session 富邦 refuses it: not closed, told, the lot is Blave's

Run: cd blave-agent && .venv/bin/python tests/check_fubon_close_in_turn.py [scenario …]"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _real_turn  # noqa: E402
from _fubon_world import main, no  # noqa: E402
from check_fubon_whole_path import all_of, holding, words  # noqa: E402

AT_MOST_S = 480 - 15 - 180   # the command's time in runtime/agent_turn.parallel_rule, less the waits for another turn (90 s) and orders on their way (90 s)


def press(w, check):
    """w.press() as the tool of a turn that is open; w.out: what it printed, w.took: how long it was."""
    turn, seen, hold = json.loads(os.environ["CHECK_TURN"]), [], w.guard.hold_turn_money
    w.guard.hold_turn_money = lambda *a, **k: (seen.append(w.guard.in_turn()), hold(*a, **k))[1]
    size, at = os.path.getsize("log.txt"), time.time()
    os.environ.update(turn)
    try:
        return w.press()
    finally:
        for k in turn:
            os.environ.pop(k, None)
        w.guard.hold_turn_money = hold
        w.took = time.time() - at
        with open("log.txt", encoding="utf-8") as f:
            f.seek(size)
            w.out = "\n".join(x for x in f.read().splitlines() if "[worker]" not in x)
        assert seen and all(seen), "not in a turn"
        check(w.took < AT_MOST_S, f"(over in {w.took:.0f} s, within the command's time)", w.took)


def not_known(w, check, done, msg):
    check(done is False and w.last["ok"] is False and w.last["unconfirmed"] == ["TMF"] and not w.last["closed"], msg + ": the record has it as not known, not as closed", (done, w.last))
    check(len(w.errors()) == 1 and any("ERROR" in x and "TMF" in x for x in w.out.splitlines()), "…told once, and printed", (w.errors(), w.out[-700:]))


def filled(world, check):
    w = holding(world)
    done = press(w, check)
    check(done is True and w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0 and not w.errors() and w.last["closed"] == ["TMF"], "one close, flat", (done, all_of(w)))
    for ago in (0, 1, 7, 15):
        w.signal(0)
        w.resume()
        w.go(200)
        w.signal(1)
        while w.net() == 0:
            w.go(1)
        w.x.sent.clear()
        time.sleep(ago)
        done = press(w, check)
        check(done is True and w.sent() == [("Close", w.near, -1)] and w.net() == w.book() == 0 and not w.errors(), f"{ago} s after an entry's round: closed in one press", (done, all_of(w), w.took))


def slow(w):
    """An answer: the fill is reported 28 s later."""
    return lambda x, o, r: w.clock.when.append((time.time() + 28, lambda: x.fill(r, o.lot)))


def parts(world, check):
    w = big(world)
    w.x.answers += [slow(w), slow(w)]
    done = press(w, check)
    check(done is True and [q for *_, q in w.sent()] == [-10, -2] and w.net() == w.book() == 0 and not w.errors() and w.took > 50, "10, then 2: flat", (done, all_of(w), w.took))


def big(world):
    w = world(lots=12)
    w.go(120)
    w.signal(1)
    w.go(400)
    assert w.net() == w.book() == 12, all_of(w)
    w.x.sent.clear()
    return w


def part_lost(world, check):
    w = big(world)
    w.x.answers += [slow(w), w.lost_as_sent("untaken")]
    done = press(w, check)
    not_known(w, check, done, "the line goes at the second order")
    check(w.book() == w.net() == 2 and w.parked() and "平掉 10 口" in words(w) and "2 口可能還在" in words(w), "…10 off the book, 2 on it, and the user is told both", all_of(w))
    w.go(700)
    check(not w.parked() and w.net() == w.book() == 2, "…known: 2 are open and Blave's", all_of(w))
    w.write("manager/order_errors.json", [])
    check(press(w, check) is True and [q for *_, q in w.sent()] == [-10, -2, -2] and w.net() == w.book() == 0, "…closed again: those 2", all_of(w))


def no_report(world, check):
    w = holding(world)

    def silent(x, o, r):
        w.clock.when.append((time.time() + 200, lambda: x.fill(r, o.lot)))
    w.x.answers.append(silent)
    done = press(w, check)
    not_known(w, check, done, "no report in time")
    check(len(w.sent()) == 1 and w.book() == 1 and w.parked(), "…the lot stays on the book until it is known", all_of(w))
    check(press(w, check) is False and len(w.sent()) == 1, "…asked again at once: no second order", all_of(w))
    w.go(900)
    check(len(w.sent()) == 1 and w.net() == w.book() == 0 and not w.parked(), "…it fills later: booked, once", all_of(w))


def lost(world, check):
    for how in ("filled", "unfilled", "untaken"):
        w = holding(world) if how == "filled" else w
        w.x.answers.append(w.lost_as_sent(how))
        done = press(w, check)
        not_known(w, check, done, f"the line goes, {how}")
        check(len(w.sent()) == 1 and w.book() == 1 and press(w, check) is False and len(w.sent()) == 1, "…asked again at once: no second order", all_of(w))
        w.go(700)
        left = int(how != "filled")
        check(w.net() == w.book() == left and not w.parked(), f"…known: {left} on the book", all_of(w))
        check(press(w, check) is True and len(w.sent()) == 1 + left and w.net() == w.book() == 0, "…closed again: only what is left", all_of(w))
        w.signal(0)
        w.resume()
        w.go(300)
        w.signal(1)
        w.go(300)
        w.x.sent.clear()
        w.write("manager/order_errors.json", [])


def no_line(world, check):
    w = holding(world)
    w.line_lost(3000)
    w.go(200)
    done = press(w, check)
    check(done is False and not w.sent() and w.book() == w.net() == 1 and w.last["ok"] is False and not w.last["closed"] and w.errors() and "ERROR" in w.out,
          "nothing sent, told, printed, the lot is Blave's", (done, all_of(w), w.last, w.out[-700:]))


def shut(world, check):
    w = holding(world, at=(2027, 1, 4, 13, 35))
    w.go(900)
    asked = []

    def refuse(x, o, r):
        asked.append(o.lot)
        r.status, r.error_message, r.order_no = 90, "非交易時段[8481001]", ""   # its code for a shut market
        return no(r.error_message)
    w.x.answers.append(refuse)
    done = press(w, check)
    check(done is False and asked == [1] and w.net() == w.book() == 1 and not w.parked() and "ERROR" in w.out
          and [(u["key"], u["why"]) for u in w.last["unclosed"]] == [("TMF", "market_closed")] and not w.last["closed"],
          "refused as shut: not closed, the lot is Blave's, nothing is left unknown", (done, asked, all_of(w), w.last, w.out[-700:]))
    check(len(w.errors()) == 1 and "休市中沒有平倉，部位還在" in words(w), "…told so", w.errors())


SCENARIOS = {f.__name__: f for f in (filled, parts, part_lost, no_report, lost, no_line, shut)}
if __name__ == "__main__":
    if "--child" in sys.argv:
        main(os.path.abspath(__file__), SCENARIOS)
    with tempfile.TemporaryDirectory(prefix="fubon-turn-") as d:
        env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}
        live = _real_turn.Live(d, {**env, "BLAVE_AGENT_HOME": d, "BLAVECLAW_HOME": d, "https_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9"})
        os.environ["CHECK_TURN"] = json.dumps(live.env)
        try:
            main(os.path.abspath(__file__), SCENARIOS)
        finally:
            live.end()
