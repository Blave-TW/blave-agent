"""tests/live_kucoin_verify.py rehearsed offline on tests/kucoin_fake.py, before anyone gives it a key: what its transport
refuses, every step with the app's part played here, and that each way it can end leaves the account flat.

Run: cd blave-agent && .venv/bin/python tests/check_kucoin_live_script.py
"""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
BASE = os.path.realpath(tempfile.mkdtemp(prefix="kucoin-live-script-"))
os.environ["KUCOIN_VERIFY_HOME"] = os.path.join(BASE, "home")
os.makedirs(os.environ["KUCOIN_VERIFY_HOME"])

import kucoin_fake as fake  # noqa: E402
import live_kucoin_verify as live  # noqa: E402
import lib.account_kucoin as _acct  # noqa: E402

KEY, V = "offline-fake-key-live", "ARBUSDTM"
ACCOUNT = {"uid": 7, "secret": "offline-fake-secret-live", "passphrase": "offline-fake-phrase", "equity": 60}
SX, ENV = os.path.join(BASE, "exchange.json"), os.path.join(BASE, "kucoin.env")
with open(ENV, "w") as f:
    f.write(f"KUCOIN_API_KEY={KEY}\nKUCOIN_SECRET_KEY={ACCOUNT['secret']}\nKUCOIN_PASSPHRASE={ACCOUNT['passphrase']}\n")
os.chmod(ENV, 0o600)
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {str(detail)[:900]}"), flush=True)
    fails += 0 if cond else 1


# ── its windows, answered here: none is ever shown ───────────────────────────
shown, answers = [], {}


class Shown:
    def __init__(self, text, *buttons, default=None, cancel=None):
        self.text, self.buttons, self.default, self.cancel, self.closed = text, buttons, default, cancel, 0
        shown.append(self)
        self.got = answers.get(buttons[0], live.SEND if live.SEND in buttons else None)
        if self.got == "none":
            raise live.NoWindow("no screen")

    def poll(self):
        return self.got() if callable(self.got) else self.got

    def close(self):
        self.closed += 1


live.Run.window = live.Window = Shown
live.OSASCRIPT = os.path.join(BASE, "none")


def last_window():
    return shown[-1].text if shown and shown[-1].buttons == ("好",) else ""


# ── what the fake lacks for this script ──────────────────────────────────────
_answer, _check_sig = fake.answer, fake._check


def answer(st, host, method, path, q, acct):
    if (host, method, path) == (fake.FUTURES, "POST", live.ORDERS):   # what the lib never sends, and the steps ask about (codes: a guess)
        if q["size"] < 1 or q.get("marginMode") == "ISOLATED" and not q.get("reduceOnly") and "leverage" not in q:
            fake._refuse("100001", "There are invalid parameters")
    if (host, method, path) != (fake.FUTURES, "POST", live.ST_ORDERS):
        return _answer(st, host, method, path, q, acct)
    down, up = q.pop("triggerStopDownPrice"), q.pop("triggerStopUpPrice")
    if st.get("st_now"):   # the reading that has it go to the book at once
        return fake._place(st, acct, {k: v for k, v in q.items() if k != "stopPriceType"})
    long_ = q["side"] == "sell"
    got = fake._place(st, acct, {**q, "stop": "down" if long_ else "up", "stopPrice": down if long_ else up})
    return got


def check_sig(st, h, method, full, raw, host, acct):
    try:
        return _check_sig(st, h, method, full, raw, host, acct)
    except AssertionError:
        return "400005", "Invalid KC-API-SIGN"


def patched():
    fake.answer, fake._check = answer, check_sig


patched()
real_time, nap, off, naps, due = time.time, time.sleep, [0.0], [0], [0.0]


def moving():
    time.time = time.monotonic = lambda: real_time() + off[0]

    def sleep(s):
        off[0] += max(0.0, s)
        naps[0] += 1
        st = fake.read(SX)
        near = [o for o in st["accounts"][KEY]["orders"] if o["status"] == "open" and o["stop"] and not o["stopTriggered"] and o["reduceOnly"]
                and abs(float(o["stopPrice"]) / st["marks"][V] - 1) < 0.02]
        if near and naps[0] % 6 == 0:
            if near[0]["stop"] == "down" and float(near[0]["stopPrice"]) < st["marks"][V]:
                fake.update(SX, lambda s: s["marks"].update({V: float(near[0]["stopPrice"])}))
            fake.trigger(SX, KEY)
        if due[0]:
            fake.update(SX, lambda s: s.update(settling=due[0] <= time.time() < due[0] + 40))
    time.sleep = sleep


def world(**kw):
    due[0] = 0.0
    fake.new_state(SX, {KEY: {**ACCOUNT, **kw}})
    fake.install(SX)


def done(*names):
    path = os.path.join(live.HOME, "done.json")
    if os.path.exists(path):
        os.remove(path)
    if names:
        live.memory("done", {n: "x" for n in names})


def run(steps, *more, app=()):
    """(exit code, the log) of one run in this process."""
    send = _acct.send   # --no-partner replaces it
    todo, was = list(app), live.Run.app

    def play(self, text, seen, *a):
        if todo:
            todo.pop(0)()
        return was(self, text, seen, *a)
    live.Run.app = play
    a = live_args(steps, *more)
    log = os.path.join(BASE, f"run-{time.time():.6f}.log")
    try:
        return live.trade(a, steps, log), open(log, encoding="utf-8").read()
    finally:
        live.Run.app, _acct.send = was, send


def live_args(steps, *more):
    import argparse
    a = argparse.Namespace(env=ENV, confirm="", trade=not set(steps) <= set(live.READS), symbol="ARBUSDT", expect="", expect_side="", no_partner=False)
    for name in more:
        k, _, v = name.partition("=")
        setattr(a, k, v or True)
    return a


def acct():
    return fake.read(SX)["accounts"][KEY]


def held():
    return sum(x["qty"] for x in acct()["positions"])


def open_orders():
    return [o for o in acct()["orders"] if o["status"] == "open"]


def flat():
    return held() == 0 and not open_orders()


def facts(text):
    return json.loads(re.findall(r"\[FACTS\] (.*)", text)[-1])


def tail(text):
    return text[-700:]


# ── what may leave ───────────────────────────────────────────────────────────
F, M = "https://api-futures.kucoin.com", "https://api.kucoin.com"
buy = {"clientOid": "kcv1", "symbol": V, "side": "buy", "type": "market", "size": 10}
sell = {**buy, "side": "sell", "reduceOnly": True}


def no(method, url, body=None, one=0.1, **kw):
    return live.refusal(method, url, body or {}, one, V, **kw)


check(not no("GET", F + "/x") and not no("POST", F + live.ORDERS, buy) and not no("POST", F + live.ORDERS, sell)
      and not no("DELETE", f"{F}{live.ORDERS}/236655147005071361") and not no("DELETE", f"{F}{live.ORDERS}/client-order/kcv123"), "its own orders and cancels go")
for name, args, kw in (
        ("another host", ("GET", "https://example.com/x"), {}), ("http", ("GET", "http://api.kucoin.com/x"), {}),
        ("a write on the main host", ("POST", M + live.ORDERS, buy), {}), ("a transfer", ("POST", M + "/api/v3/accounts/universal-transfer", {}), {}),
        ("every order at once", ("DELETE", F + live.ORDERS), {}), ("every stop at once", ("DELETE", F + live.STOPS), {}),
        ("a cancel without an id", ("DELETE", F + live.ORDERS + "/client-order"), {}), ("a longer path", ("DELETE", F + live.ORDERS + "/a1b2c/d"), {}),
        ("the test endpoint", ("POST", F + live.ORDERS + "/test", buy), {}), ("st-orders outside K15", ("POST", F + live.ST_ORDERS, sell), {}),
        ("a leverage change", ("POST", F + "/api/v2/changeCrossUserLeverage", {}), {}),
        ("closeOrder", ("POST", F + live.ORDERS, {**sell, "closeOrder": True}), {}), ("closeOrder false", ("POST", F + live.ORDERS, {**sell, "closeOrder": False}), {}),
        ("another contract", ("POST", F + live.ORDERS, {**buy, "symbol": "XBTUSDTM"}), {}), ("no id", ("POST", F + live.ORDERS, {**buy, "clientOid": ""}), {}),
        ("a size in coin", ("POST", F + live.ORDERS, {**buy, "qty": "1"}), {}), ("a size that is no number of contracts", ("POST", F + live.ORDERS, {**buy, "size": "10"}), {}),
        ("over the cap", ("POST", F + live.ORDERS, {**buy, "size": 301}), {}), ("reduceOnly not true", ("POST", F + live.ORDERS, {**buy, "size": 301, "reduceOnly": "true"}), {}),
        ("no price known", ("POST", F + live.ORDERS, buy, None), {}), ("without --trade", ("POST", F + live.ORDERS, buy), {"trade": False}),
        ("a cancel without --trade", ("DELETE", f"{F}{live.ORDERS}/2366551470"), {"trade": False})):
    check(no(*args, **kw), f"refused: {name}", args)
check(not no("POST", F + live.ST_ORDERS, sell, st_orders=True), "st-orders in K15")

# ── nothing without 「送出」 ───────────────────────────────────────────────────
a, b = live_args(["K4"]), live_args(["K4"], "symbol=GRAMUSDT")
check(live.code_for(a, ["K4"]) != live.code_for(a, ["K5"]) and live.code_for(a, ["K4"]) != live.code_for(b, ["K4"]), "a code is for one run only")
world()
check(live.main(["--env", ENV, "--trade", "--only", "K4", "--confirm", "2020-01-01-abcdef"]) == 3 and fake.sent(SX) == [], "another run's code: nothing")
moving()
for got, why in ((live.KEEP, "你按了「不送」"), ("", "你按了「不送」"), (None, "1 分鐘沒按"), ("none", "視窗跳不出來"), ("送出 ", "你按了「不送」")):
    world()
    answers[live.KEEP], shown[:] = got, []
    t = time.time()
    code, text = run(["K4", "K5"], "no_partner")
    check(code == 3 and fake.sent(SX) == [] and why in last_window() and "沒有送任何單" in last_window() and time.time() - t < live.ASK_S + 30, f"answered {got!r}: nothing sent, and said", tail(text))
answers.clear()
ask = shown[0]
check(ask.buttons == (live.KEEP, live.SEND) and ask.default == ask.cancel == live.KEEP, "Return and Esc are 「不送」")
check(all(x in ask.text for x in ("K4、K5", "最多送 9 張進場單，一張最多 1 張合約，同時最多持有 8 張", "最多送 3 張進場單", "不帶 broker 標記", "1 分鐘沒按就不送")), "the window says what is sent, how many at most, without the headers", ask.text)
world()
shown[:] = []
run(["K10"])
check("每個請求都帶 broker 標記" in shown[0].text if shown and live.SEND in shown[0].buttons else live.memory("done") == {}, "… or with them")

# ── every step ───────────────────────────────────────────────────────────────
world()
code, text = run(["K1", "K2", "K3"])
check(code == 0 and fake.sent(SX) == [] and "沒做完" not in text, "K1–K3 read only", tail(text))
check(not any(v in text for v in (KEY, ACCOUNT["secret"], ACCOUNT["passphrase"])), "the key is not in the log")

done()
world()
code, text = run(["K8"])
check(code == 3 and fake.sent(SX) == [], "nothing after K7 before K6 and K7 came to a result", tail(text))
for over in ("cancel", "shrink", "reverse"):
    for counts in (True, False):
        world()
        fake.update(SX, lambda st: st.update(over=over, stops_count=counts))
        code, text = run(["K4", "K5", "K6", "K7"])
        check(code == 0 and flat() and "沒做完" not in text, f"K4–K7, a close over the position: {over}, stops counted: {counts}", tail(text))
        got = facts(text)
        check(got["從送出算起的秒數"]["結束"] is not None and got["同一個編號再送一次（已成交）"]["部位變了"] == 1
              and any(k.startswith("停損比部位大（") or k.startswith("停損 3 張、部位 2 張") for k in got), "… measured", got)
check({"K6", "K7"} <= set(live.memory("done")), "… and that opens the rest")

world()
SELL = lambda stop, px: lambda: fake.update(SX, lambda st: app_order(st, stop, px))   # noqa: E731


def app_order(st, stop, px, n=10):
    a = st["accounts"][KEY]
    a["orders"].append({"id": fake._next(st), "clientOid": "", "symbol": V, "type": "market" if stop else "limit", "side": "sell", "size": n,
                        "price": None if stop else str(px), "stop": "down" if stop else "", "stopPrice": str(px) if stop else None, "stopPriceType": "MP",
                        "stopTriggered": False, "reduceOnly": True, "postOnly": False, "timeInForce": "GTC", "marginMode": "ISOLATED", "positionSide": "BOTH",
                        "leverage": None, "filledSize": 0, "filledValue": 0.0, "status": "open", "cancelExist": False, "createdAt": fake._ms(), "endAt": None, "tags": ""})


def edit():
    fake.update(SX, lambda st: [o.update(stopPrice="0.08") for o in st["accounts"][KEY]["orders"] if o["status"] == "open" and o["stop"]])


fake.update(SX, lambda st: st.update(stops_count=False))
code, text = run(["K7A"], app=(SELL(False, 0.104), SELL(True, 0.091)))
check(code == 0 and flat() and text.count("看到了") == 2, "K7A: the orders placed in the app are seen, and taken off", tail(text))
asks = [w for w in shown if w.buttons == (live.SKIP,)][-2:]
check(len(asks) == 2 and all("在 KuCoin App 做" in w.text and w.closed for w in asks), "… asked for in windows that go when it is seen")
answers[live.SKIP] = "none"
world()
code, text = run(["K7A"])
check(code == 0 and flat() and text.count("[跳過]") == 2, "… no window: left out", tail(text))
answers.clear()
world()
code, text = run(["K7A"])
check(code == 0 and flat() and text.count("[跳過] 沒看到") == 2, "… not placed in time: left out, still flat", tail(text))
world()
code, text = run(["K8", "K10", "K12"], app=(edit,))
check(code == 0 and flat() and "沒做完" not in text and "在 App 改價之後" in facts(text), "K8, K10, K12", tail(text))
for hedge in (0, 1):
    for margin in ("ISOLATED", "CROSS"):
        world(hedge=hedge, margin={V: margin})
        code, text = run(["K11"], f"expect={margin.lower()}", f"expect_side={'hedge' if hedge else 'oneway'}")
        check(code == 0 and flat() and "沒做完" not in text, f"K11 hedge={hedge} {margin}", tail(text))
        apart = "多空各用各的槓桿" in last_window()
        check(apart == bool(hedge and margin == "ISOLATED") and ("槓桿可能被這次改過" in last_window()) == (margin == "ISOLATED"), "… and what it says of the leverages", last_window())
moved = fake._move


def one_for_both(st, a, o, n, px):
    moved(st, a, o, n, px)
    for x in a["positions"]:
        x["lev"] = o.get("leverage") or x["lev"]


fake._move = one_for_both
world(hedge=1)
code, text = run(["K11"], "expect_side=hedge")
check(code == 0 and flat() and "多空共用一個槓桿，現在的寫法不能開放" in last_window(), "K11: one leverage for both sides is told apart", (last_window(), tail(text)))
fake._move = moved
world(hedge=1)
code, text = run(["K11"], "expect_side=oneway")
check(code == 3 and fake.sent(SX) == [], "an account in another mode than asked for: nothing sent", tail(text))
for now in (True, False):
    world()
    fake.update(SX, lambda st: st.update(st_now=now))
    code, text = run(["K15"])
    check(code == 0 and flat() and "沒做完" not in text, f"K15, it goes to the book at once: {now}", tail(text))

world()
code, text = run(["K8W"])
check(code == 0 and len(open_orders()) == 1 and held() == 0, "K8W leaves its one order", tail(text))
fake.install(SX)   # the next run is another process
code, text = run(["K10"])
check(code == 0 and len(open_orders()) == 1, "… the others go on beside it", tail(text))
fake.install(SX)
code, text = run(["K8X"])
check(code == 0 and flat() and not live.memory("week").get("cid"), "K8X takes it off", tail(text))

# … in the order it says: without the attribution, all that switches the app's modes before K8W, the rest beside it
done()
world()
codes = [run(["K4", "K5", "K6", "K7"], "no_partner")]
for hedge, margin in ((0, "ISOLATED"), (0, "CROSS"), (1, "CROSS"), (1, "ISOLATED"), (0, "ISOLATED")):
    fake.update(SX, lambda st: st["accounts"][KEY].update(hedge=hedge, margin={V: margin}))
    fake.install(SX)
    steps = ["K8W"] if len(codes) == 6 else ["K11"]
    if hedge and margin == "CROSS":
        codes.append(run(["K5"], "no_partner", "expect_side=hedge"))
        fake.install(SX)
    codes.append(run(steps, "no_partner", f"expect={margin.lower()}", f"expect_side={'hedge' if hedge else 'oneway'}"))
week = open_orders()[0]["clientOid"]
fake.install(SX)
codes.append(run(["K8", "K10", "K12"], "no_partner"))
check([c for c, _ in codes] == [0] * 8 and not any("沒做完" in t for _, t in codes) and held() == 0
      and [o["clientOid"] for o in open_orders()] == [week] == [live.memory("week")["cid"]] and "留 8 天的那張買單還掛著" in last_window(),
      "K4–K7, K11 in all four modes, K8W, then K8, K10 and K12 leave its order there", [(c, tail(t)) for c, t in codes])
off[0] += 8 * 86400
fake.install(SX)
code, text = run(["K8X"], "no_partner")
check(code == 0 and flat() and facts(text)["掛了幾天"] == 8.0 and facts(text)["撤之前查"]["data"]["clientOid"] == week, "… 8 days later a run of its own finds it by its id and takes it off", tail(text))
check(not any(fake.read(SX)["partnered"]), "… no request of all these carried the attribution")
world()
code, text = run(["K4"])
check(code == 0 and all(fake.read(SX)["partnered"]) and facts(text)["tags"] == "blaveFutures", "K4 once more with it: every request does, and `tags` shows", tail(text))

world()
due[0] = time.time() + 3600
fake.update(SX, lambda st: st.update(settles_at=int(due[0] * 1000)))
code, text = run(["K9"])
check(code == 0 and flat() and "沒做完" not in text and facts(text)["300015 從第幾秒到第幾秒"] != "沒有遇到", "K9 waits for the settlement and measures it", tail(text))
world()
fake.update(SX, lambda st: st.update(settles_at=int((time.time() + 240) * 1000)))
code, text = run(["K5"])
check(code == 3 and fake.sent(SX) == [], "no step that could still run at a settlement", tail(text))

# ── somebody else's ──────────────────────────────────────────────────────────
world()
fake.manual(SX, KEY, V, 3)
code, text = run(["K5"])
check(code == 4 and held() == 3 and fake.sent(SX) == [], "a position on the account: nothing sent, exit 4", tail(text))
world()
fake.update(SX, lambda st: app_order(st, True, 0.05))
code, text = run(["K5"])
check(code == 4 and len(open_orders()) == 1 and fake.sent(SX) == [], "… a stop alone too", tail(text))
world()
was = live.Run.k5


def beside(self):
    self.enter(4)
    fake.manual(SX, KEY, V, 6)
    raise RuntimeError("cut here")


live.Run.k5 = beside
code, text = run(["K5"])
check(code == 4 and held() == 6 and "部位 6 張，其中 0 張是腳本的" in last_window() and "收掉了" in last_window(), "yours that came meanwhile stays: only its own 4 are closed", (code, held(), last_window()))


# ── every way to end ─────────────────────────────────────────────────────────
def cut(how):
    def step(self):
        self.enter(4)
        self.stop(4)
        self.post("掛著的限價單", self.body("long", 1, type="limit", price=self.px(self.mark() * 0.97), timeInForce="GTC"))
        how(self)
    return step


def lost(self):
    self.off(self.recs[-1])
    fake.fault(SX, "POST", live.ORDERS, "lost")
    self.enter(1)


def settles(self):
    due[0] = time.time()
    raise RuntimeError("cut here")


def too_many(self):
    self.sends = 0
    self.enter(5)


for name, how, codes in (("an error", lambda self: 1 / 0, (6,)), ("Ctrl-C", lambda self: signal.raise_signal(signal.SIGINT), (6,)),
                         ("out of time", lambda self: signal.raise_signal(signal.SIGALRM), (6,)), ("a lost answer", lost, (0, 6)),
                         ("KuCoin settling right then", settles, (6,)), ("more than the step said", too_many, (6,))):
    world()
    live.Run.k5 = cut(how)
    code, text = run(["K5"])
    check(code in codes and flat() and "這支開的都收掉了" in last_window(), f"ends flat after {name}, and the last window says so", (code, held(), len(open_orders()), tail(text)))
check(sum(b["body"]["size"] for b in fake.sent(SX, "POST", live.ORDERS) if not b["body"].get("reduceOnly") and b["body"]["type"] == "market") == 4,
      "… and what was too much was never sent")
world()
live.Run.k5 = cut(lambda self: fake.fault(SX, "POST", live.ORDERS, ["300000", "no"]) or 1 / 0)
code, text = run(["K5"])
check(code == 6 and flat(), "a refused close is sent again", tail(text))

# ── it cannot close ──────────────────────────────────────────────────────────
raw, cut_off = live.Run.raw, [False]
live.Run.raw = lambda self, *x, **kw: {"http": None, "code": None, "msg": "offline", "data": None, "s": 0} if cut_off[0] else raw(self, *x, **kw)


def offline(self):
    self.held()
    self.standing()
    cut_off[0] = True
    1 / 0


def back():
    cut_off[0] = False
    return live.AGAIN


for name, got, code_is in (("you take it over", live.MINE, 5), ("nobody answers until it is back", iter([None] * 400), 6), ("it is back", back, 6), ("no window either", "none", 5)):
    world()
    shown[:] = []
    answers[live.MINE] = (lambda it: lambda: next(it, None) or (back() if len([w for w in shown if live.MINE in w.buttons]) > 2 else None))(got) if name.startswith("nobody") else got
    live.Run.k5 = cut(offline)
    code, text = run(["K5"])
    here = [w for w in shown if live.MINE in w.buttons]
    check(code == code_is and flat() == (code == 6), f"offline, {name}: {code_is}", (code, tail(text)))
    check(len(here) == {live.MINE: 1, back: 1, "none": 5}.get(got if name[0] != "n" or got == "none" else 0, len(here)) and all(w.default == live.AGAIN and "部位 多單 4 張（" in w.text and "掛單和停損 2 張（" in w.text
          and w.text.index("先按「我在 App 收」") < w.text.index("到 KuCoin App 的合約") < w.text.index("沒按之前不要在 App 平") for w in here), "… the button before the app, and what was seen last", [w.text for w in here][:1])
    check(("還沒確定收乾淨，這支不會再動" in last_window() and "多單 4 張（" in last_window()) == (code == 5), "… the last window as well", last_window())
    cut_off[0] = False
    answers.clear()
live.Run.raw = raw

# … a stop right as the last step ended, and a last look that fails
end = live.Run.end


def late(self):
    signal.raise_signal(signal.SIGINT)
    end(self)


def held_on(self):
    self.enter(4)
    raise live.Enough("cut here")


live.Run.k5, live.Run.end = held_on, late
world()
code, text = run(["K5"])
check(code == 3 and flat(), "Ctrl-C as the closing begins: it closes all the same", (code, held(), tail(text)))
live.Run.end = end
standing, collect, over_ = live.Run.standing, live.Run.collect, [False]


def unread(self):
    return None if over_[0] else standing(self)


def collected(self):
    over_[0], left = False, collect(self)
    over_[0] = True
    return left


live.Run.standing, live.Run.collect = unread, collected
live.Run.k5 = lambda self: self.enter(4)
world()
code, text = run(["K5"])
check(flat() and "最後沒讀到" in last_window() and "帳戶是空的" not in text.split("[END]")[1], "the orders cannot be read at the very end: it does not say the account is empty", (code, tail(text)))
live.Run.standing, live.Run.collect = standing, collect
live.Run.k5 = was
for sig in live.SIGNALS:
    signal.signal(sig, signal.SIG_DFL)

# ── the command in front goes away ───────────────────────────────────────────
DRIVER = """
import sys, time
sys.path[:0] = [{root!r}, {tests!r}]
import kucoin_fake as fake, live_kucoin_verify as live
live.OSASCRIPT = "/nonexistent"
fake.install({sx!r})
def k5(self):
    self.enter(4)
    self.stop(4)
    print("HOLDING", flush=True)
    time.sleep(60)
live.Run.k5 = k5
sys.exit(live.main({argv!r}))
"""
for how in ("its stdin closes", "SIGINT"):
    world()
    a = live_args(["K5"])
    argv = ["--env", ENV, "--trade", "--only", "K5", "--confirm", live.code_for(a, ["K5"]), "--worker"]
    p = subprocess.Popen([sys.executable, "-u", "-c", DRIVER.format(root=ROOT, tests=os.path.join(ROOT, "tests"), sx=SX, argv=argv)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    said = b""
    for line in p.stdout:
        said += line
        if b"HOLDING" in line:
            p.stdin.close() if how != "SIGINT" else p.send_signal(signal.SIGINT)
    check(p.wait() == 6 and flat() and b"HOLDING" in said, f"the trading process closes everything when {how}", said.decode()[-700:])

# ── pasted into a chat: no terminal, nothing to read from; the real Window on a stand-in for osascript ──
FRONT, OSA, SAID, ANSWER = (os.path.join(BASE, n) for n in ("front.py", "osa.sh", "windows.txt", "answer"))
with open(OSA, "w", encoding="utf-8") as f:
    f.write(f"""#!/bin/sh
for x; do file=$last; last=$x; done
cat "$file" >>'{SAID}'; echo >>'{SAID}'
grep -q '按「送出」' "$file" || exit 0
case "$(cat '{ANSWER}')" in
  none) echo 'execution error: No user interaction allowed. (-1713)' >&2; exit 1;;
  cancel) echo 'execution error: User canceled. (-128)' >&2; exit 1;;
  wait) exec sleep 30;;
  *) cat '{ANSWER}';;
esac
""")
os.chmod(OSA, 0o700)
with open(FRONT, "w", encoding="utf-8") as f:
    f.write(f"""import sys, time
sys.path[:0] = [{ROOT!r}, {os.path.join(ROOT, "tests")!r}]
import kucoin_fake as fake, live_kucoin_verify as live
live.__file__, live.OSASCRIPT, live.ASK_S = {FRONT!r}, {OSA!r}, 2
fake.install({SX!r})
def k5(self):
    self.enter(4)
    self.stop(4)
    self.say("HOLDING", "")
    time.sleep(100)
live.Run.k5 = k5
sys.exit(live.main())
""")


def pasted(answer, *args):
    """(exit code of what was pasted, what it printed, was the run still to come?)"""
    for path, text in ((SAID, ""), (ANSWER, answer)):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    live.memory("run", {})
    p = subprocess.run([sys.executable, "-B", FRONT, "--env", ENV, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       start_new_session=True, timeout=60)
    return p.returncode, p.stdout.decode(), "ended" not in live.memory("run")


def until(fn, secs=90):
    end = time.monotonic() + secs
    while not (got := fn()) and time.monotonic() < end:
        nap(0.2)
    return got


def said():
    with open(SAID, encoding="utf-8") as f:
        return f.read()


def finished():
    return "ended" in live.memory("run") and "紀錄：" in said()


def log():
    path = live.memory("run").get("log")
    return open(path, encoding="utf-8").read() if path and os.path.exists(path) else ""


for step, left in (("K8W", 1), ("K8X", 0)):
    if step == "K8W":
        world()
    code, out, early = pasted("送出", "--trade", "--no-partner", "--only", step)
    ended = until(finished)
    check(code == 0 and early and ended and "--confirm" not in out and "還沒有送任何單" in out, f"{step} pasted once: the command is back while the run goes on", (code, out[-500:]))
    check("[EXIT] 0" in log() and len(open_orders()) == left and held() == 0 and "按「送出」" in said() and f"{step} 跑完了" in said(), "… 「送出」 sends it, and the end is a window", said()[-600:])
for answer in ("cancel", "wait", "none", "不送"):
    world()
    pasted(answer, "--trade", "--no-partner", "--only", "K5")
    until(finished)
    check("[EXIT] 3" in log() and fake.sent(SX) == [] and "沒有送任何單" in said(), f"… its window answered {answer}: nothing sent", (log()[-400:], said()[-300:]))
for how in ("--stop", "the one that watches is gone", "the one that trades is gone"):
    world()
    pasted("送出", "--trade", "--no-partner", "--only", "K5")
    until(lambda: "[HOLDING]" in log())
    pid = live.memory("run")["pid"]
    was_held = held()
    if how == "--stop":
        subprocess.run([sys.executable, "-B", FRONT, "--stop"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=90)
    elif "watches" in how:
        os.kill(int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout), signal.SIGKILL)
    else:
        os.kill(pid, signal.SIGKILL)
        until(lambda: "程式中途斷了" in said())
        check(was_held == 4 and held() == 4 and "先撤停損" in said() and "收掉了" not in said(), f"{how}: a window says to look in the app", said()[-300:])
        continue
    until(finished)
    check(was_held == 4 and flat() and "被停掉了" in said() and "這支開的都收掉了" in said(), f"{how}: what it opened is closed, and a window says so", (held(), said()[-300:]))
world()
fake.manual(SX, KEY, V, 4)
with open(os.path.join(live.HOME, "run.json"), "w", encoding="utf-8") as f:
    json.dump({"pid": 1, "log": "x", "sent": True}, f)
r, w = os.pipe()   # the one that started it, still there: a stdin that ends stops the run
os.dup2(r, 0)
check(live.main(["--env", ENV, "--trade", "--only", "K5", "--worker", "--confirm", live.code_for(live_args(["K5"]), ["K5"])]) == 4
      and "上一次中途斷了，可能是它留下的" in log(), "… and the next run knows what that may have left", tail(log()))

print(f"\n{'ALL PASS' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
