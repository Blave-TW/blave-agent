"""KuCoin takes no order for the region (40010). A close and a stop-loss: told the first time, and a close goes on being sent. An entry: told once,
and no entry of any symbol goes out until the wait is over, the settings are saved or trading is started again."""
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kucoin_fake as fake  # noqa: E402
from check_kucoin_close_parts import press, ready  # noqa: E402
from check_kucoin_settling import STYLES, Waits  # noqa: E402
from kucoin_chain import K, ORDERS, STRATEGY, Chain, main  # noqa: E402

OTHER = "SOLUSDT"


REGION = ("40010", "Unavailable to proceed (offline)")


class Refusal:
    status_code, text = 200, ""

    def __init__(self, answer):
        self.answer = answer

    def json(self):
        return dict(zip(("code", "msg"), self.answer))


def region(c, what=lambda body: True, answer=REGION):
    """From here on KuCoin takes no order `what` says yes to. Returns (the refused orders, how to lift it)."""
    real, got = c.acct.send, []

    def send(env, method, path, params=None, body=None, **k):
        if method == "POST" and path.startswith(ORDERS) and what(body or {}):
            got.append(dict(body or {}))
            return Refusal(answer)
        return real(env, method, path, params=params, body=body, **k)
    c.acct.send = send
    return got, lambda: setattr(c.acct, "send", real)


def chain(name, style):
    c = Chain(name)
    os.makedirs("manager/executors", exist_ok=True)
    with open("manager/executors/mine.py", "w") as f:
        f.write("def execute(symbol, side, usd, ctx):\n    ctx.place_slice(usd)\n")
    Waits.chain, threading.Event = c, Waits
    return c, {**STYLES[style]}


def told(c):
    return [r for r in c.errors() if not r.get("silent")]


def rounds(c, seconds):
    for _ in range(seconds // 300):
        c.off += 299
        c.settle(1)


def entry(style):
    c, how = chain(f"region-entry-{style}", style)
    got, lift = region(c)
    both = lambda: c.set_target(10, style=how, **{OTHER: 400})   # noqa: E731
    both()
    c.settle(1)
    c.settle(1)
    first, rows = len(got), told(c)
    c.check(1 <= first <= 2 and c.held() == 0 and not c.un.load() and not c.guard.halted(), "refused: not sent on, nothing parked, trading not paused", (first, c.un.load(), c.guard.halted()))
    c.check(len(rows) == 1 and rows[0].get("entries_held") == "region" and rows[0].get("leg") == "entry" and rows[0].get("next_retry_at") and "wont_clear" not in rows[0]
            and rows[0]["error"].startswith("[order_reject:region_blocked]"), "told once, the first time, for every symbol", c.errors())
    waits = json.load(open(c.pf.REJECT_BACKOFF_PATH))["legs"]["kucoin|*|entry"]
    c.check(waits.get("streak") == 1 and waits["next_retry_at"] - waits["last_at"] <= 301, "  the first wait is 5 minutes, two symbols of the same moment or one", waits)
    rounds(c, 3600)
    c.check(len(got) - first <= 4 and len(told(c)) == 1, "an hour on: tried twice, an execution of both symbols at most, and nobody is told again", (first, len(got), c.errors()))
    c.check(c.pf._RejectBackoff(False).hold("kucoin", "NEWUSDT", 1), "a restarted reconciler goes on waiting, a new symbol too")
    n = len(got)
    c.off += 1
    both()
    os.utime("manager/portfolio_config.json", (c.off, c.off))
    c.settle(1)
    c.check(n < len(got) <= n + 2, "the settings are saved: tried again", (n, len(got)))
    n = len(got)
    c.settle(1)
    c.check(len(got) == n, "  and held again", (n, len(got)))
    c.guard.trip_halt("t", "test")
    c.settle(1)
    c.guard.clear_halt("local")
    lift()
    for _ in range(30):
        if c.held() == c.book() and abs(c.held() - 10) <= 1:
            break
        fake.fill(c.sx, K)
        c.settle(1)
        c.off += 60
    c.check(abs(c.held() - 10) <= 1 and c.held() == c.book() and len(told(c)) == 1, "trading is started again and it takes them: in", (c.held(), c.book(), c.errors()))
    legs = json.load(open(c.pf.REJECT_BACKOFF_PATH))["legs"]
    c.check(not [k for k, e in legs.items() if k.endswith("|*|entry") and ("next_retry_at" in e or e["count"])], "  nothing waits any more", legs)
    return c.out, c.ws


def late():
    """Refused for long, then taken again: a signal of another symbol after that goes out within the hour."""
    c = Chain("region-late")
    got, lift = region(c)
    c.set_target(10, **{OTHER: 0})   # the settings stay as they are from here on: saving them ends the wait
    signal = lambda name, sym, side: c.ex.save_state(name, {"symbol": sym, "position": side, "market": "swap", "updated_at": int(time.time())})   # noqa: E731
    for _ in range(86):
        c.off += 59
        c.settle(1)
    c.check(len(got) == 4 and c.held() == 0, "(refused for 86 minutes, tried 4 times)", len(got))
    lift()
    signal(STRATEGY, c.sym, 0)
    signal(f"{STRATEGY}_{OTHER.lower()}", OTHER, 1)
    at = c.off
    while not fake.held(c.sx, K, OTHER + "M") and c.off - at < 8 * 3600:
        c.off += 59
        c.settle(1)
    c.check(0 < c.off - at <= 3700, "another symbol's signal is in within the hour", (c.off - at) / 60)
    return c.out, c.ws


def in_turns():
    """Refused, taken, refused: told once; told again when it had taken orders for over an hour."""
    c, shut = Chain("region-turns"), [True]
    region(c, lambda b: shut[0] and not b.get("reduceOnly"))
    e = c.acct.KucoinError("kucoin /x code=40010: Unavailable to proceed (offline)", code="40010")
    legs = lambda: json.load(open(c.pf.REJECT_BACKOFF_PATH))["legs"].get("kucoin|*|entry") or {}   # noqa: E731
    waits = lambda: c.pf._RejectBackoff(False).hold("kucoin", c.sym, 1)   # noqa: E731

    def refused():
        c.pf._book_rejection(None, c.sym, "kucoin", e, 400, False, [STRATEGY], exec_style="chase", exec_filled=False)

    def real(n):
        """An entry refused, then filled."""
        shut[0] = True
        c.set_target(n)
        c.settle(1)
        was = legs()
        shut[0] = False
        c.off += 301
        c.settle(1)
        c.check(was.get("next_retry_at") and c.held() == c.book() == n and "next_retry_at" not in legs() and not waits(), "(refused, waits; filled, no wait left)", (was, legs(), c.held(), c.book()))
    said, record = [], c.pf._record_order_error

    def count(sym, ex, err, extra=None, repeat=False):
        if (extra or {}).get("entries_held") and not repeat:
            said.append(c.off)
        return record(sym, ex, err, extra=extra, repeat=repeat)
    c.pf._record_order_error = count
    for n in (10, 20, 30, 40):
        real(n)
    c.check(len(said) == 1, "refused and filled in turns: told once", said)

    def turn(done):
        """The same at the counter alone, 6 minutes: `done` = a market order filled, or an execution did."""
        refused()
        c.off += 360
        done(c.pf._RejectBackoff(False))("kucoin", c.sym, "entry")
    for n in range(60):
        turn((lambda b: b.went_through) if n % 2 else (lambda b: b.filled))
    c.check(len(said) == 1 and not waits(), "  6 hours of it too", said)
    c.off += 3500
    refused()
    c.check(len(said) == 1 and waits(), "  refused within the hour: not told, waits", (said, waits()))
    c.pf._RejectBackoff(False).went_through("kucoin", c.sym, "entry")
    for _ in range(10):   # orders go on filling: the hour is from the first of them
        c.off += 370
        c.pf._RejectBackoff(False).went_through("kucoin", c.sym, "entry")
    refused()
    c.check(len(said) == 2, "it took orders for over an hour, then refused: told", said)
    for _ in range((86400 - 720) // 360):
        turn(lambda b: b.went_through)
    c.check(len(said) == 2, "in turns for the rest of the day: not told", said)
    for _ in range(4):
        turn(lambda b: b.went_through)
    c.check(len(said) == 3, "  a day after the last time: told once more", said)
    refused()
    for _ in range(26):
        c.off += 3600
        refused()
    row = c.errors()[-1]
    c.check(len(said) == 4 and row.get("reminder") is not None and c.off - said[-1] < 3 * 3600, "refused for a day without a break: the reminder", (said, c.off, c.errors()))
    return c.out, c.ws


def close(style, what):
    c, how = chain(f"region-{what}-{style}", style)
    c.set_target(20)
    c.settle(3)
    c.check((c.held(), c.book()) == (20, 20), "(holds 20)", (c.held(), c.book()))
    got, lift = region(c, lambda b: b.get("reduceOnly") and not b.get("stop"))
    want = {"close": 0, "part": 10}[what]
    c.set_target(want, style=how)
    c.settle(1)
    rows = told(c)
    row = rows[0] if rows else {}
    c.check(len(rows) == 1 and row.get("wont_clear") == "region" and row.get("closes") == ("all" if what == "close" else "part") and row.get("leg") == "reduce"
            and "entries_held" not in row and len(got) == (3 if style == "twap" else 1), "refused, a TWAP three slices in a row: told once, and that it does not clear by itself", (len(got), c.errors()))
    n = len(got)
    rounds(c, 3600)
    c.check(len(got) - n >= 10 and len(told(c)) == 1 and c.held() == c.book() == 20 and not c.un.load() and not c.guard.halted(),
            "sent again every round, not told again", (n, len(got), c.errors(), c.held(), c.book()))
    lift()
    for _ in range(30):
        if c.held() == c.book() and abs(c.held() - want) <= 1:
            break
        fake.fill(c.sx, K)
        c.settle(1)
        c.off += 60
    c.check(abs(c.held() - want) <= 1 and c.held() == c.book(), "it takes them: closed", (c.held(), c.book()))
    return c.out, c.ws


def once_in_twap():
    """A TWAP close meets it once on the way: that slice is left out, the others go. An entry ends there."""
    c, how = chain("region-twap-once", "twap")
    c.set_target(20)
    c.settle(3)
    sent = []
    got, _ = region(c, lambda b: not b.get("stop") and (sent.append(b["size"]) or len(sent) == 3))
    c.set_target(0, style=how)
    c.settle(1)
    n = len(sent)
    c.check(len(got) == 1 and n >= 15 and 0 < c.held() == c.book() <= 2, "refused once: the slices after it go, that one is left (sizes are rounded)", (sent, len(got), c.held(), c.book()))
    c.settle(3)
    c.check(c.held() == c.book() == 0, "  and it goes the next round", (c.held(), c.book()))
    sent.clear()
    c.set_target(20, style=how)
    c.settle(1)
    c.check(len(sent) == 3, "an entry stops there", sent)
    return c.out, c.ws


def pressed(how):
    c = ready(f"region-pressed-{how}")
    region(c, lambda b: b.get("reduceOnly"))
    got, row = press(c, how), c.errors()[-1]
    zh = "KuCoin 因地區限制不收單，部位還在。請自己到 KuCoin app 平倉" + ("。" if how == "all" else "，只平掉 Blave 那一份。")
    en = "KuCoin isn’t taking orders because of a region restriction, so the position is still open. Close it yourself in the KuCoin app" + ("." if how == "all" else ", Blave’s part only.")
    c.check(got == 1 and c.held() == 20 and c.book() == 10 and row.get("still_booked") == "region" and row.get("whole", False) is (how == "all") and row["error"].endswith(": " + zh),
            "a close the user asked for: the row says so", (got, c.held(), c.book(), row))
    if how != "flatten":
        c.check(f"SAY zh: {zh}\nSAY en: {en}\n" in c.said, "  to the user too", c.said)
    say = {}
    for lang in ("zh", "cn", "en"):
        c.pf._machine_lang = lambda lang=lang: lang
        say[lang] = [sys.modules["flatten" if how != "flatten" else "manager.flatten"].settling_row("kucoin", RuntimeError("[order_reject:region_blocked] x"), whole=w)[0] for w in (False, True)]
    c.check(say["zh"] == ["KuCoin 因地區限制不收單，部位還在。請自己到 KuCoin app 平倉，只平掉 Blave 那一份。", "KuCoin 因地區限制不收單，部位還在。請自己到 KuCoin app 平倉。"]
            and say["cn"] == ["KuCoin 因地区限制不收单，仓位还在。请自己到 KuCoin app 平仓，只平掉 Blave 那一份。", "KuCoin 因地区限制不收单，仓位还在。请自己到 KuCoin app 平仓。"]
            and en in say["en"], "  in each language, all of it or Blave's part", say)
    return c.out, c.ws


def second(how):
    c, sent = ready(f"region-second-{how}"), []
    region(c, lambda b: b.get("reduceOnly") and not b.get("stop") and (sent.append(1) or len(sent) > 1))
    got = press(c, how)
    rows = [r for r in c.errors() if r.get("still_booked") == "region"]
    c.check(got == 1 and c.held() == 16 and c.book() == 6 and len(rows) == 1 and not [r for r in c.errors() if "未平完" in str(r.get("error"))],
            "refused after 4 of it went: booked, and one row says why", (got, c.held(), c.book(), c.errors()))
    return c.out, c.ws


OWN = 7   # the user's own contracts beside Blave's


def orders(c):
    """The orders KuCoin got since, a stop apart."""
    return [(r["body"]["side"], r["body"]["size"]) for r in fake.sent(c.sx, "POST", ORDERS) if not r["body"].get("stop")]


def after_hand(c, own, got, lift, soon):
    """The user closed Blave's part in the app. soon: orders are taken again the same moment, else ten minutes on. From here to
    an hour on nothing is sent, refused ones too, the user's own stays, Blave's book is empty."""
    fake.update(c.sx, lambda st: st["log"].clear())
    got.clear()
    if not soon:
        rounds(c, 600)
    lift()
    c.settle(2)
    rounds(c, 3600)
    c.check(not orders(c) and not got and c.held() == own and c.book() == 0 and not c.un.load() and not c.guard.halted(),
            "closed by hand, then it takes orders again: nothing more is sent, the user's own is as it was", (orders(c), len(got), c.held(), c.book(), c.un.load(), c.guard.halted(), c.errors()[-3:]))


def by_hand(style, own, soon):
    c, how = chain(f"region-hand-{style}", style)
    c.set_target(20)
    c.settle(3)
    if own:
        fake.manual(c.sx, K, c.v, own)
        rounds(c, 600)
    c.check((c.held(), c.book()) == (20 + own, 20), "(Blave holds 20)", (c.held(), c.book()))
    got, lift = region(c, lambda b: b.get("reduceOnly") and not b.get("stop"))
    c.set_target(0, style=how)
    c.settle(1)
    rounds(c, 600)
    c.check(len(got) >= 2 and c.held() == 20 + own and c.book() == 20, "(the close is refused, round after round)", (len(got), c.held(), c.book()))
    fake.manual(c.sx, K, c.v, -20)
    after_hand(c, own, got, lift, soon)
    return c.out, c.ws


def stop_by_hand(own, soon):
    """The strategy still wants the position: not opened again on that signal."""
    c = Chain("region-stop-hand")
    c.set_target(10)
    c.settle(2)
    if own:
        fake.manual(c.sx, K, c.v, own)
        rounds(c, 600)
    got, lift = region(c, lambda b: b.get("stop"))
    try:
        c.order.place_protective_orders(c.env, c.sym, "long", sl_price=fake.MARKS[c.v] * 0.96)
    except Exception as e:
        c.check("40010" in str(e), "(the stop is refused)", e)
    rounds(c, 600)
    c.check((c.held(), c.book(), c.stops()) == (10 + own, 10, []), "(Blave holds 10, no stop)", (c.held(), c.book(), c.stops()))
    fake.manual(c.sx, K, c.v, -10)
    after_hand(c, own, got, lift, soon)
    c.vw.resize_protection()
    c.check(not c.stops(), "  and no stop is left there", c.stops())
    return c.out, c.ws


def stop():
    c = Chain("region-stop")
    c.set_target(10)
    c.settle(2)
    alerts, c.vw.sent_alert = [], lambda vid, sym, side, reason, change, *a, **k: alerts.append((reason, k.get("why"), k.get("unsure"))) or True
    _, lift = region(c, lambda b: b.get("stop"))
    try:
        c.order.place_protective_orders(c.env, c.sym, "long", sl_price=fake.MARKS[c.v] * 0.96)
    except Exception as e:
        c.check("40010" in str(e), "(the stop is refused)", e)
    for _ in range(3):
        c.off += 65
        c.settle(1)
        c.vw.resize_protection()
        c.vw.tell_missing_stops()
    c.check(alerts == [("missing", "region", None)], "told once that there is no stop, and why", alerts)
    words = c.vw._protect_words("kucoin", c.sym, "long", "missing", None, why="region")
    c.check(words.startswith("🚨") and "因地區限制不收停損單" in words and "請自己到 KuCoin app 平倉，只平掉 Blave 那一份。" in words, "  the machine's own line too", words)
    lift()
    _, lift = region(c, lambda b: b.get("stop"), ("300003", "Balance insufficient!"))
    c.off += 65
    c.settle(1)
    c.vw.resize_protection()
    c.check(c.order.owed_why(c.order._pid(c.v, "long")) is None and not c.stops(), "refused for something else since: the region is not said any more", c.stops())
    lift()
    for _ in range(3):
        c.off += 65
        c.settle(1)
        c.vw.resize_protection()
    c.check(c.stops() == [10] and c.order.owed_why(c.order._pid(c.v, "long")) is None, "it takes them: the stop is there", (c.stops(), alerts))
    return c.out, c.ws


SCENARIOS = {f"entry_{s}": (lambda s=s: entry(s)) for s in STYLES}
SCENARIOS.update({f"{w}_{s}": (lambda s=s, w=w: close(s, w)) for s in STYLES for w in ("close", "part")})
SCENARIOS.update({f"pressed_{h}": (lambda h=h: pressed(h)) for h in ("flatten", "blave", "all")}, second_blave=lambda: second("blave"), second_all=lambda: second("all"), stop=stop, late=late, in_turns=in_turns, once_in_twap=once_in_twap)
for own in (0, OWN):
    for soon in (True, False):
        tail = ("own" if own else "none") + ("_soon" if soon else "")
        SCENARIOS.update({f"hand_{s}_{tail}": (lambda s=s, own=own, soon=soon: by_hand(s, own, soon)) for s in STYLES})
        SCENARIOS[f"hand_stop_{tail}"] = lambda own=own, soon=soon: stop_by_hand(own, soon)

if __name__ == "__main__":
    sys.exit(main(__file__, SCENARIOS))
