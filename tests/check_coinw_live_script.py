"""tests/live_coinw_verify.py rehearsed offline on tests/coinw_fake.py, before anyone gives it a key: what its transport
refuses, how it judges C5, a whole run with the app's part played here, a stop in the middle, a crash — each ends flat.

Run: cd blave-agent && .venv/bin/python tests/check_coinw_live_script.py [scenario]
"""
import builtins
import contextlib
import io
import json
import os
import re
import signal
import sys
import tempfile
import time
from datetime import datetime, timezone

import coinw_fake as fake
import live_coinw_verify as live
from coinw_chain import main

KEY, SECRET = "offline-fake-key-live", "offline-fake-secret-live"
out = []


def check(cond, msg, detail=None):
    out.append((bool(cond), msg, None if cond else repr(detail)[:900]))


def world(answers=None, hours=6):
    """A bare account, a clock that sleeps by moving, a price that sinks into the stops, a settlement when it is due."""
    ws = os.path.realpath(tempfile.mkdtemp(prefix="coinw-live-script-"))
    for k in ("BLAVE_AGENT_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
        os.environ[k] = ws
    sx, env, log = (os.path.join(ws, n) for n in ("exchange.json", "coinw.env", "run.log"))
    with open(env, "w") as f:
        f.write(f"COINW_API_KEY={KEY}\nCOINW_SECRET_KEY={SECRET}\n")
    os.chmod(env, 0o600)
    fake.new_state(sx, accounts={KEY: {"uid": 7, "secret": SECRET, "available": 100}})
    due = time.time() + hours * 3600
    fake.update(sx, lambda st: st.update(settledAt=int(due * 1000), margin=True, limit_closes=True))
    fake.install(sx)
    off, real, nap, n = [0.0], time.time, time.sleep, [0]
    time.time = time.monotonic = lambda: real() + off[0]

    def sleep(s):
        off[0] += max(0.0, s)
        n[0] += 1
        nap(0)
        if n[0] % 8 == 0 and [x for x in fake.stops(sx, KEY) if float(x["stopLossPrice"] or 0) > fake.read(sx)["marks"]["SOL"] * 0.997]:
            fake.update(sx, lambda st: st["marks"].update(SOL=round(st["marks"]["SOL"] * 0.999, 3)))
            fake.fire(sx, KEY)
        settling = due <= time.time() < due + 38
        if fake.read(sx)["settling"] != settling:
            fake.update(sx, lambda st: st.update(settling=settling))
    time.sleep = sleep
    app = {"c9-app": lambda: (yours(sx), "both there")[1], "orders": lambda: "y", "equity": lambda: "100", "c5-app": lambda: fake.manual(sx, KEY, "long", -1, "SOL"),
           "c9-edit": lambda: (fake.update(sx, lambda st: max((s for s in st["accounts"][KEY]["stops"] if not s["triggerStatus"] and s["stopLossPrice"]),
                                                             key=lambda s: float(s["stopLossPrice"])).update(closePiece=3)), "coin, yes")[1],
           "c6-app-1": lambda: fake.manual(sx, KEY, "long", -1, "SOL"), "c6-app-2": lambda: fake.manual(sx, KEY, "long", -2, "SOL"),
           "c12-move": lambda: fake.update(sx, lambda st: st["accounts"][KEY].update(available=4)),
           "c12": lambda: fake.update(sx, lambda st: st["accounts"][KEY].update(available=100)),
           "c11-split": lambda: fake.update(sx, lambda st: st["accounts"][KEY].update(layout=1)),
           "c11-merge": lambda: fake.update(sx, lambda st: st["accounts"][KEY].update(layout=0)), **(answers or {})}
    asked = []

    def answer(prompt=""):
        tag = re.search(r"\(([\w-]+)\)", prompt).group(1)
        asked.append(tag)
        got = app.get(tag, lambda: "")()
        return got if isinstance(got, str) else ""
    builtins.input = answer
    today = f"{datetime.now(timezone.utc):%Y-%m-%d}"

    def run(*args):
        code = live.main(["--env", env, "--log", log, *args])
        return code, open(log, encoding="utf-8").read()
    return ws, sx, run, ["--trade", "--confirm", today], asked


def yours(sx):
    """A stop on the whole position, 15% away, that the user adds in the app."""
    leg = next(x for x in fake.read(sx)["accounts"][KEY]["legs"])
    fake.manual_stop(sx, KEY, leg["id"], leg["n"], sl=round(fake.read(sx)["marks"]["SOL"] * 0.85, 1), whole=True)
    fake.update(sx, lambda st: st["accounts"][KEY]["stops"][-1].update(instrument="SOL"))


def peaks(asked):
    """{step: [most contracts held at once, most orders and stops standing at once]} as the exchange has it, while a run goes on."""
    real, out = fake.answer, {}

    def answer(st, method, path, q, acct):
        got = real(st, method, path, q, acct)
        step = next((t for t in reversed(asked) if re.fullmatch(r"C\d+", t)), None)
        now = [sum(x["n"] for x in acct["legs"]), len([o for o in acct["orders"] if o["orderStatus"] == "unFinish"])
               + len([s for s in acct["stops"] if not s["triggerStatus"]])] if acct else [0, 0]
        out[step] = [max(a, b) for a, b in zip(out.get(step, [0, 0]), now)]
        return got
    fake.answer = answer
    return out


def wrote(sx):
    """What it sent that changes something: the spot side's reads are POSTs too."""
    return [s for s in fake.sent(sx) if s["path"] != "/api/v1/private"]


def held(sx):
    return fake.leg(sx, KEY, "long", "SOL") + fake.leg(sx, KEY, "short", "SOL")


def facts(text):
    return json.loads(re.findall(r"\[FACTS\] (.*)", text)[-1])


def gate():
    O, at = f"https://{live.HOST}{live.ORDER}", lambda sym, n: n * 5.8
    ok = {"instrument": "SOL", "quantityUnit": 1, "quantity": "2", "leverage": 5, "thirdOrderId": "cwv1"}
    r = live.refusal
    check(r("POST", O, ok, at) is None and r("GET", O, {}, at) is None, "an entry of this script's own size goes")
    for name, args in {
            "another host": ("GET", "https://example.com/x", {}, at),
            "over the size cap": ("POST", O, {**ok, "quantity": "3"}, at),
            "without its own id": ("POST", O, {**ok, "thirdOrderId": "rc1"}, at),
            "another contract": ("POST", O, {**ok, "instrument": "BTC"}, at),
            "not in contracts": ("POST", O, {**ok, "quantityUnit": 0}, at),
            "a size it cannot read": ("POST", O, {**ok, "quantity": "x"}, at),
            "a path it does not use": ("POST", f"https://{live.HOST}/v1/perpum/positions/reverse", {}, at),
            "the same path, another method": ("POST", f"https://{live.HOST}{live.POSITIONS}", {}, at),
            "a spot command it does not use": ("POST", f"https://{live.HOST}/api/v1/private?command=doTrade", {}, at)}.items():
        check(r(*args), f"refused: {name}", args)
    B = f"https://{live.HOST}"
    check(all(r(m, B + path, ok, at, False) for m, path in live.WRITES) and r("GET", B + live.POSITIONS, {}, at, False) is None
          and r("POST", f"{B}/api/v1/private?command=returnCompleteBalances", {}, at, False) is None
          and r("POST", f"{B}/api/v1/private?command=doTrade", {}, at, False), "without --trade every write is refused, whichever step asks")
    check(all(r("POST", O, {**ok, "quantity": "2001", "leverage": 1, **kw}, at) for kw in (
        {}, {"positionType": "PostOnly", "direction": "long", "openPrice": 1.0})), "no step may send a big one, whatever its price")

    def one(how, oid, src, by, **kw):
        return {"how": how, "id": oid if how == "api" else None, "moved": True, "events": [{"orderId": oid, "liquidateBy": by}],
                "orders": [{"id": oid, "source": src, "liquidateBy": by}], **kw}
    good = [one("api", "1", "api", "manual"), one("app", "2", "web", "manual"), one("stop", "3", "web", "stopLoss")]
    check(live.c5_verdict(good) == (True, True, []), "C5: all three told apart → both judgements", live.c5_verdict(good))
    for name, closes, want in (
            ("only two kinds seen", good[:2], (False, False)), ("nothing seen", [], (False, False)),
            ("closedPiece still for one", [good[0], {**good[1], "moved": False}, good[2]], (False, False)),
            ("the position gone, so nobody knows", [good[0], good[1], {**good[2], "moved": None}], (False, False)),
            ("the answered id is not the listed one", [{**good[0], "id": "9"}, *good[1:]], (True, False)),
            ("the app's close listed as api", [good[0], one("app", "2", "api", "manual"), good[2]], (True, False)),
            ("a stop listed as manual", [*good[:2], one("stop", "3", "web", "manual")], (True, False)),
            ("two stops fired where one was meant to", [*good[:2], {**good[2], "events": [{"orderId": i, "liquidateBy": "stopLoss"} for i in "34"],
                                                                    "orders": [{"id": i, "source": "api", "liquidateBy": "stopLoss"} for i in "34"]}], (True, False)),
            ("two rows for one close", [{**good[0], "events": good[0]["events"] + good[1]["events"]}, *good[1:]], (True, False))):
        got = live.c5_verdict(closes)
        check(got[:2] == want and got[2], f"C5, {name}: {want}", got)
    row = lambda a, b: [{"id": 1, "currentPiece": a, "closedPiece": b}]   # noqa: E731
    check(live.moved(row(5, 0), row(3, 2), 1, 2) is True and live.moved(row(5, 0), row(3, 0), 1, 2) is False
          and live.moved(row(2, 0), [], 1, 2) is None, "a position's counters: moved, did not, gone")
    return out, tempfile.mkdtemp()


def whole():
    ws, sx, run, trade, asked = world(hours=0.6)   # the settlement comes 1–30 minutes after C7
    fake.SKEW_S[0], most = -2.0, peaks(asked)
    code, text = run(*trade)
    fake.SKEW_S[0] = 0.0
    f = facts(text)
    check(code == 0 and held(sx) == 0 and "flat, nothing resting" in text, "C1–C12 run through and end flat", (code, text[-900:]))
    check("DID NOT FINISH" not in text and "CRASH" not in text, "every step finishes", re.findall(r".*DID NOT FINISH.*|.*CRASH.*", text))
    check([t for t in asked if re.fullmatch(r"C\d+", t)] == list(live.READS + live.TRADES), "each one asked for first", asked)
    check(f["C5 JUDGE_NOT_FILLED"] is True and f["C6 JUDGE_FILLED"] is True, "C5 and C6 conclude on an exchange built as the docs say", f)
    check(set(f["C8 SETTLING_CODES"]) == {"7777"} and f["C8 refused from / to (s from T)"][1] < 45, "C8 names the settlement's code and length", f)
    check(f["C12 no money"] == "9008" and "C12 zero contracts" in f and "C12 20% above" in f, "C12 lists the refusals", f)
    check(set(f["C4 listed after (s)"]) == {"positions/all", "orders/history", "orders/deals"} and f["C5 a stop's close, as listed"]["events"][0]["liquidateBy"] == "stopLoss",
          "how soon an entry is listed, and what a stop's close looks like, are in the facts", f)
    edit = f.get("C9 that stop before / after, as listed (same id?)") or [[], []]
    check(f.get("C9 the app: unit of a stop's quantity, and can it be changed in place") == "coin, yes" and edit[0] != edit[1]
          and "C9 a close leaves it larger than the position: is it still listed?" in f, "C9 asks what the app can do with a stop's quantity", f)
    skew = f["C4 this computer's clock minus CoinW's (s, give or take)"]
    check(all(isinstance(x, (int, float)) for x in f["C4 a fill is in the position / in the filled list, s after the send"])
          and f["C4 TWO_READS_S is long enough"] is True and abs(skew[0] - 2) < 1 and "C4 CLOCK" not in text, "  how soon a fill shows, and how far apart the clocks are", (f, skew))
    check(KEY not in text and SECRET not in text, "no key in the log")
    entries = [s["body"] for s in fake.sent(sx, "POST", live.ORDER)]
    check(all(b["thirdOrderId"].startswith("cwv") for b in entries)
          and all(int(b["quantity"]) * 5.8 <= 15 for b in entries), "every entry its own, and small", len(entries))
    step, sent, told = None, {}, []
    for tag, line in re.findall(r"\[([^\]]+)\] (.*)", text):
        if re.fullmatch(r"you, C\d+", tag):
            step = tag[5:]
        if tag in ("送出", "故意不送出"):
            told.append(line)
            if "開" in line and "張" in line:
                sent.setdefault(step, []).append(int(re.search(r"(\d+) 張", line).group(1)))
    over = {k: (len(v), max(v), live.SENDS[k][:2]) for k, v in sent.items() if len(v) > live.SENDS[k][0] or max(v) > live.SENDS[k][1]}
    check(set(sent) == set(live.TRADES) and not over, "no step sends more, or bigger, than it said before the Enter", (over, {k: (len(v), max(v)) for k, v in sent.items()}))
    over = {k: (most[k], live.SENDS[k][2:4]) for k in live.TRADES if most[k][0] > live.SENDS[k].held or most[k][1] > live.SENDS[k].rests}
    check(not over, "  nor holds more, or has more orders and stops standing", (over, most))
    check(all(f"[{k} 會自己送的單]" in text for k in live.TRADES), "each step says so in Chinese first")
    check(len(told) >= len(wrote(sx)), "every write has its line on the screen, the clean-up's too", (len(told), len(wrote(sx))))
    return out, ws


def second_run(tpsl_null=False):
    """The second run of the rehearsal: it begins at C4, asks nothing of C1–C3 again. tpsl_null: no stops comes as null
    (CoinW answered [] on 2026-12-25): the lib places none then, so the run ends in C9."""
    ws, sx, run, trade, asked = world()
    real = fake.answer

    def answer(st, method, path, q, acct):
        got = real(st, method, path, q, acct)
        return {**got, "data": None} if tpsl_null and (method, path) == ("GET", "/v1/perpum/TPSL") and got["data"] == [] else got
    fake.answer = answer
    only = ["C4", "C14", "C5", "C9", "C6", "C7", "C10", "C11"]
    code, text = run(*trade, "--margin", "cross", "--only", ",".join(only))
    f = facts(text)
    if tpsl_null:
        check(code == 3 and held(sx) == 0 and "Blave 改停損沒有成功" in text and asked[-1] == "C9", "it ends in C9, flat, and says why", (code, asked, text[-600:]))
    else:
        check(code == 0 and held(sx) == 0 and "DID NOT FINISH" not in text and "CRASH" not in text, "C4–C11 run through and end flat",
              (code, re.findall(r".*DID NOT FINISH.*|.*CRASH.*", text), text[-600:]))
        check([t for t in asked if re.fullmatch(r"C\d+", t)] == only, "in that order", asked)
        check(f["C9 the lib changes price, up and down in place (same id)"] is True
              and f["C9 a changed stop fires at its new size"] == {"asked for": 2, "closed": 2, "the position moved by 2": True, "fromOrderId is the stop's": True},
              "C9: changed in place, and the changed one fires at its new size", f)
        only_sl = f["C9 only the stop-loss sent: code, stop-loss changed, take-profit after it"]
        check(only_sl[:2] == ["0", True] and f["C9 a stop changed to 4 on a position of 3: code, closePiece, currentPiece"][0] is not None,
              "  what became of the take-profit, and of a stop larger than the position, is in the facts", f)
    check(not {"c2-move", "c2-fund", "c3"} & set(asked), "nothing of C1–C3 is asked", asked)
    check(("null" in facts(text)["TPSL when empty"]) == tpsl_null, "  and what an empty TPSL list looks like is in the facts", facts(text))
    return out, ws


def stays(st, method, path, q, acct, real):
    """CoinW takes the cancel of a stop and the stop stays (2026-12-25)."""
    if (method, path) == ("DELETE", live.BATCH):
        return {"code": 0, "msg": ""}
    if (method, path) == ("DELETE", live.ORDER) and any(str(s["id"]) == str(q["id"]) for s in acct["stops"]):
        return {"code": 9012, "msg": "Position not found."}
    return real(st, method, path, q, acct)


def stop_stays():
    """Nothing takes a stop off: each way is tried once, on one stop, the answers and lists are in the log, and the run ends."""
    ws, sx, run, trade, asked = world()
    real = fake.answer
    fake.answer = lambda st, method, path, q, acct: stays(st, method, path, q, acct, real)
    code, text = run(*trade, "--only", "C14,C5")
    puts = [r for r in fake.sent(sx, "POST", live.ADD_TPSL)]
    check(asked.count("c14-app") == 1 and facts(text)["C14 the app takes it off"] is False, "asked to do it in the app; the list still has it", (asked, facts(text)))
    check(code == 3 and held(sx) == 0 and "C5" not in asked and len(puts) == 1, "one stop placed, C5 not begun, flat", (code, asked, len(puts), text[-900:]))
    check(facts(text)["C14 what takes a stop off"].startswith("NOTHING") and text.count("the list after it, ") == 3 and "9012" in text, "  every answer and the list after it are written down", facts(text))
    check("這就是這次要量的，不是當機。部位已經平掉" in text and "[END] flat" in text and "撤掉掛單" not in text, "  the end says it is no crash, and what was cancelled is called a stop", text[-900:])
    return out, ws


def lists(change):
    """The list of stops as change(rows, the account, how often it was asked) makes it; ended ones are among the rows."""
    real, n = fake.answer, []

    def answer(st, method, path, q, acct):
        got = real(st, method, path, q, acct)
        if (method, path) != ("GET", "/v1/perpum/TPSL"):
            return got
        n.append(1)
        return change([dict(s) for s in acct["stops"] if str(s["openId"]) == str(q["openId"])], acct, len(n)) or got
    fake.answer = answer


def cancelled_still_listed():
    """A stop that was taken off stays in the list as triggerStatus 2: it is off, and the row is in the log as it came."""
    ws, sx, run, trade, asked = world()
    lists(lambda rows, acct, n: {"code": 0, "data": rows, "msg": ""})
    code, text = run(*trade, "--only", "C14,C5")
    f = facts(text)
    check(code == 0 and held(sx) == 0 and "C5" in asked and "c14-app" not in asked and f["C14 what takes a stop off"].startswith("DELETE order")
          and f["C14 what takes a stop off"].endswith("listed as triggerStatus 2") and f["C14 updateTpsl changes it in place, by"] == "the stop's id", "off by the first way, C5 goes on", (code, asked, f))
    check(re.search(r"C14: the list after it, .*'?\"triggerStatus\": 2", text) and "[END] flat" in text, "  its row is written down", text[-900:])
    return out, ws


def list_unread(ever):
    """The list of stops cannot be read half-way through C14: nothing is concluded, C5 is not begun."""
    ws, sx, run, trade, asked = world()
    lists(lambda rows, acct, n: {"code": 429, "msg": "busy"} if n >= 4 and (not ever or acct["legs"]) else None)
    code, text = run(*trade, "--only", "C14,C5")
    check(held(sx) == 0 and "C5" not in asked and "這次沒有量出來" in text, "C5 not begun, flat, said", (code, asked, text[-900:]))
    check((code == 3 and "[END] flat" in text) if ever else (code == 5 and "停損查不到" in text and "[END] flat" not in text), "  readable at the end or not: said", (code, text[-900:]))
    return out, ws


def list_unread_once():
    return list_unread(True)


def list_unread_to_the_end():
    return list_unread(False)


def listed_late():
    """A stop that is listed only 20 s after it was placed: never a second one, in C14 or in C5."""
    for step, want in (("C14", 3), ("C5", 6)):
        ws, sx, run, trade, asked = world()
        real_fire, fake.fire = fake.fire, lambda *a: None
        lists(lambda rows, acct, n: {"code": 0, "data": [s for s in rows if time.time() * 1000 - s["createdDate"] > 20000 and not s["triggerStatus"]], "msg": ""})
        try:
            code, text = run(*trade, "--only", step)
        finally:
            fake.fire = real_fire
        puts = [r for r in fake.sent(sx, "POST", live.ADD_TPSL)]
        check(len(puts) == 1 and code == want and held(sx) == 0 and "[[]]" not in text, f"{step}: one stop, then it ends, flat", (len(puts), code, held(sx), text[-900:]))
    return out, ws


def list_busy():
    """One 429 is asked again and changes nothing."""
    ws, sx, run, trade, asked = world()
    lists(lambda rows, acct, n: {"code": 429, "msg": "busy"} if n in (2, 5, 9) else None)
    code, text = run(*trade, "--only", "C14,C5")
    check(code == 0 and "C5" in asked and held(sx) == 0 and "DID NOT FINISH" not in text, "C14 and C5 are done", (code, asked, text[-900:]))
    return out, ws


def stop_outlives():
    """The position is closed and its stop is still listed: said in words, not called empty."""
    ws, sx, run, trade, asked = world()
    real = fake.answer
    fake.answer = lambda st, method, path, q, acct: stays(st, method, path, q, acct, real)
    lists(lambda rows, acct, n: {"code": 0, "data": [{**s, "triggerStatus": 0} for s in rows], "msg": ""})
    code, text = run(*trade, "--only", "C14,C5")
    check(code == 5 and held(sx) == 0 and "停損還留著 1 張，腳本撤不掉，請到 CoinW App 的止盈止損撤掉" in text and "[END] flat" not in text and "這就是這次要量的" in text,
          "one left: said, exit 5", (code, text[-900:]))
    return out, ws


def app_takes_it_off():
    """The API does not, the app does: written down, C5 is not begun all the same. Not asked when the API does (`whole`)."""
    ws, sx, run, trade, asked = world({"c14-app": lambda: fake.update(sx, lambda st: [s.update(triggerStatus=2) for s in st["accounts"][KEY]["stops"]])})
    real = fake.answer
    fake.answer = lambda st, method, path, q, acct: stays(st, method, path, q, acct, real)
    code, text = run(*trade, "--only", "C14,C5")
    check(code == 3 and held(sx) == 0 and "C5" not in asked and facts(text)["C14 the app takes it off"] is True, "the app takes it off, flat", (code, asked, facts(text)))
    return out, ws


def second_one_stays():
    """The first stop comes off and the next one does not: that is not written down as a way that works."""
    ws, sx, run, trade, asked = world()
    real, n = fake.answer, []

    def once(st, method, path, q, acct):
        if (method, path) == ("DELETE", live.ORDER):
            n.append(1)
        return stays(st, method, path, q, acct, real) if len(n) > 1 else real(st, method, path, q, acct)
    fake.answer = once
    code, text = run(*trade, "--only", "C14,C5")
    check(code == 3 and held(sx) == 0 and "C5" not in asked and facts(text)["C14 what takes a stop off"].startswith("NOT SURE"),
          "not sure, C5 not begun, flat", (code, asked, facts(text)))
    return out, ws


def one_stop_at_a_time():
    """C5's stop does not fire and does not come off: no second one is placed."""
    ws, sx, run, trade, asked = world()
    real, fire = fake.answer, fake.fire
    fake.answer = lambda st, method, path, q, acct: stays(st, method, path, q, acct, real)
    fake.fire = lambda *a: None
    try:
        code, text = run(*trade, "--only", "C5,C6")
    finally:
        fake.fire = fire
    puts = [r for r in fake.sent(sx, "POST", live.ADD_TPSL)]
    check(len(puts) == 1 and held(sx) == 0 and "C5 DID NOT FINISH" in text and "[C6] not run" in text, "one stop in all, the step ends, flat", (len(puts), held(sx), text[-900:]))
    return out, ws


def earlier_log():
    """The closes by the API and in the app come from an earlier run's log: only the stop's is made, nothing to do in the app."""
    ws, sx, run, trade, asked = world()
    run(*trade, "--only", "C5")
    old = os.path.join(ws, "old.log")
    with open(os.path.join(ws, "run.log"), encoding="utf-8") as a, open(old, "w", encoding="utf-8") as b:
        b.writelines(x for x in a if "[C5 stop]" not in x)
    asked.clear()
    lists(lambda rows, acct, n: {"code": 0, "data": rows, "msg": ""} if not acct["legs"] else None)
    n = len(fake.sent(sx, "POST", live.ORDER))
    code, text = run(*trade, "--c5-log", old, "--only", "C14,C5")
    new = fake.sent(sx, "POST", live.ORDER)[n:]
    f = facts(text)
    check(code == 0 and held(sx) == 0 and "c5-app" not in asked and [r["body"]["quantity"] for r in new] == ["2", "2"], "4 contracts bought in all, nothing asked of the app", (code, asked, new))
    said = re.search(r"\[stops of the earlier run's position \d+: id, triggerStatus\] (.*)", text)
    check(said and json.loads(said[1])[0][1] == 1 and text.index(said[0]) < text.rindex("[PLAN]"), "  the earlier run's stops are read before any order", said and said[0])
    check("進場：市價買 2 張。最多 1 張進場單，單筆最大 2 張" in text.split("[C5 會自己送的單]")[-1][:80], "  and that is what it says before", text.split("[C5 會自己送的單]")[-1][:200])
    check(f["C5 JUDGE_NOT_FILLED"] is True and f["C5 JUDGE_FILLED (C6 must agree)"] is True and f["C5 the stop's close names the stop (fromOrderId)"] is True,
          "  and C5 is conclusive", f)
    return out, ws


def logs_of(ws, sx, run, trade, *kinds):
    """The log of a run of C5, cut into one file per group of kinds of close."""
    run(*trade, "--only", "C5")
    out = []
    with open(os.path.join(ws, "run.log"), encoding="utf-8") as f:
        lines = f.readlines()
    for i, keep in enumerate(kinds):
        out.append(os.path.join(ws, f"old{i}.log"))
        with open(out[-1], "w", encoding="utf-8") as f:
            f.writelines(x for x in lines if not (m := re.search(r"\[C5 (api|app|stop)\]", x)) or m[1] in keep)
    return out


def two_logs():
    """C5's three closes come from two earlier logs: it is not run again, and what needs it runs."""
    ws, sx, run, trade, asked = world()
    a, b = logs_of(ws, sx, run, trade, ("api", "app"), ("stop",))
    asked.clear()
    n = len(fake.sent(sx, "POST", live.ORDER))
    code, text = run(*trade, "--c5-log", a, "--c5-log", b, "--only", "C6,C7")
    f, last = facts(text), text.split("[C5 VERDICT, from the earlier logs]")[-1]
    check(code == 0 and held(sx) == 0 and "C5" not in asked and [t for t in asked if re.fullmatch(r"C\d+", t)] == ["C6", "C7"], "C5 is not run, C6 and C7 are", (code, asked))
    check(f["C5 JUDGE_NOT_FILLED"] is True and f["C6 JUDGE_FILLED"] is True and '"why not": []' in last[:120], "  its verdict is from the logs, and C6 agrees", f)
    n = len(fake.sent(sx, "POST", live.ORDER))
    asked.clear()
    code, text = run(*trade, "--c5-log", a, "--only", "C6,C7")
    check(code == 3 and not asked and len(fake.sent(sx, "POST", live.ORDER)) == n and "不夠判斷 C5" in text, "one kind missing: nothing is sent", (code, asked, text[-500:]))
    with open(b, encoding="utf-8") as g:
        told = g.read().replace('"liquidateBy": "stopLoss"', '"liquidateBy": "manual"')
    with open(b, "w", encoding="utf-8") as g:
        g.write(told)
    code, text = run(*trade, "--c5-log", a, "--c5-log", b, "--only", "C7")
    check(code == 0 and "C7" in asked, "a stop listed as a manual close: JUDGE_NOT_FILLED stands", (code, asked))
    check(facts(text)["C5 JUDGE_FILLED (C6 must agree)"] is False, "  and JUDGE_FILLED does not", facts(text))
    return out, ws


def c9_ends(change, why, code=3, entries=2, **kw):
    """C9 alone on an exchange where `change` answers in place of the fake; it ends flat after `entries` orders."""
    ws, sx, run, trade, asked = world(**kw)
    live.AFTER_C5 = ()
    real = fake.answer
    fake.answer = lambda st, method, path, q, acct: change(st, method, path, q, acct, real)
    got, text = run(*trade, "--only", "C9,C7")
    n = len(fake.sent(sx, "POST", live.ORDER))
    check(got == code and held(sx) == 0 and n == entries and why in text and "C7" not in asked, "it ends there, flat, and says why", (got, held(sx), n, asked, text[-1500:]))
    return ws, sx, text


def change_not_done():
    """CoinW takes the change to a stop just under the price and the list still has the old quantity: not tried another way."""
    def change(st, method, path, q, acct, real):
        near = path == live.UPDATE_TPSL and float(q["stopLossPrice"]) > st["marks"]["SOL"] * 0.99
        return real(st, method, path, {**q, "closePiece": 1} if near else q, acct)
    ws, sx, text = c9_ends(change, "改完停損，清單上不是改成的樣子")
    check("C9 a changed stop fires at its new size" not in facts(text), "  nothing is said of what fires", facts(text))
    return out, ws


def change_undone():
    """The lib saw its change in the list; a moment later the old quantity is back there."""
    since = [None]

    def change(st, method, path, q, acct, real):
        got = real(st, method, path, q, acct)
        if path == live.UPDATE_TPSL:
            since[0] = 0 if int(q["closePiece"]) == 2 else None
        elif path == "/v1/perpum/TPSL" and since[0] is not None and acct["legs"]:
            since[0] += 1
            if since[0] > 1:
                got = {**got, "data": [{**x, "closePiece": 1} for x in got["data"]]}
        return got
    ws, sx, text = c9_ends(change, "改完停損，清單上不是改成的樣子")
    check("in place (same id)" not in json.dumps(facts(text)), "  it is not said that the lib can change it", facts(text))
    return out, ws


def change_unread():
    """The list cannot be read after a change: nothing is taken off or placed on a guess."""
    done = []

    def change(st, method, path, q, acct, real):
        if path == live.UPDATE_TPSL:
            done.append(1)
        return {"code": 429, "msg": "busy"} if done and path == "/v1/perpum/TPSL" and acct["legs"] else real(st, method, path, q, acct)
    ws, sx, text = c9_ends(change, "Blave 改停損沒有成功")
    check(len(done) == 1 and len(fake.sent(sx, "POST", live.ADD_TPSL)) == 1, "  one stop, one change", (len(done), len(fake.sent(sx, "POST", live.ADD_TPSL))))
    return out, ws


def changed_fires_at_the_old_size():
    """The list says 2, the stop closes 1: that ends the run."""
    real_fire = fake.fire

    def small(sx, key):
        fake.update(sx, lambda st: [s.update(closePiece=1) for s in st["accounts"][key]["stops"] if not s["triggerStatus"]])
        return real_fire(sx, key)
    fake.fire = small
    try:
        ws, sx, text = c9_ends(lambda st, m, p, q, acct, real: real(st, m, p, q, acct), "平掉的張數不是改成的張數")
    finally:
        fake.fire = real_fire
    check(facts(text)["C9 a changed stop fires at its new size"]["closed"] == 1, "  how many it closed is in the facts", facts(text))
    return out, ws


def before_a_settlement():
    """A funding settlement inside the time asked for: nothing is asked or sent."""
    ws, sx, run, trade, asked = world(hours=0.3)
    live.AFTER_C5 = ()
    code, text = run(*trade, "--only", "C9,C7")
    check(code == 3 and not asked and not fake.sent(sx, "POST", live.ORDER) and "會撞到" in text, "26 minutes asked for, 18 left: nothing sent", (code, asked, text[-500:]))
    return out, ws


def before_a_settlement_late():
    """You took your time to answer: C9 would now run into the settlement, so it is not begun."""
    late = {"orders": lambda: (time.sleep(0.25 * 3600), "y")[1]}
    ws, sx, run, trade, asked = world(late, hours=0.6)
    live.AFTER_C5 = ()
    code, text = run(*trade, "--only", "C9,C7")
    check(code == 3 and not fake.sent(sx, "POST", live.ORDER) and "會撞到" in text and "orders" in asked, "answered too late: C9 is not begun", (code, asked, text[-500:]))
    return out, ws


def out_of_time():
    """A step past its time is stopped like Ctrl-C, by itself: closed, its stops off, no crash."""
    left = []

    def late():
        left.append(signal.getitimer(signal.ITIMER_REAL)[0])
        os.kill(os.getpid(), signal.SIGALRM)
        time.sleep(1)
        return ""
    ws, sx, run, trade, asked = world({"c9-app": late})
    live.AFTER_C5 = ()
    code, text = run(*trade, "--only", "C9,C7")
    check(code == 3 and held(sx) == 0 and not fake.stops(sx, KEY) and "超過說好的時間" in text and "CRASH" not in text and "[END] flat" in text and "C7" not in asked,
          "stopped, closed, nothing left", (code, held(sx), fake.stops(sx, KEY), text[-900:]))
    check(left and 0 < left[0] <= live.SENDS["C9"].minutes * 60, "  the alarm is the step's own time", left)
    check(signal.getitimer(signal.ITIMER_REAL)[0] == 0, "  and is off afterwards")
    return out, ws


def out_of_time_while_switched():
    """The time runs out after you switched to the split layout: you are asked to switch it back."""
    ws, sx, run, trade, asked = world({"c11-merge": lambda: (os.kill(os.getpid(), signal.SIGALRM), time.sleep(1), "")[2]})
    live.AFTER_C5 = ()
    code, text = run(*trade, "--only", "C11")
    check(code == 3 and held(sx) == 0 and "[你現在要做] CoinW 現在是全倉、分倉，這一段要用全倉、合併。到 CoinW App 改回來" in text, "said at the end", (code, held(sx), text[-900:]))
    return out, ws


def stops_stay_up(real, comes_off):
    """The stops stay listed as standing after the position is closed; a cancel takes them off, or not."""
    off = set()

    def answer(st, method, path, q, acct):
        if (method, path) == ("DELETE", live.ORDER) and any(str(s["id"]) == str(q["id"]) for s in acct["stops"]):
            if not comes_off:
                return {"code": 9012, "msg": "x"}
            off.add(str(q["id"]))
            return {"code": 0, "msg": "Success"}
        if (method, path) == ("GET", "/v1/perpum/TPSL"):
            return {"code": 0, "msg": "", "data": [{**s, "triggerStatus": 0} for s in acct["stops"]
                                                  if str(s["openId"]) == str(q["openId"]) and str(s["id"]) not in off]}
        return real(st, method, path, q, acct)
    return answer


def cut_with_stops_up():
    """Stopped in the middle with a stop up that outlives the position: taken off by the way that works; one that stays is named."""
    for comes_off in (True, False):
        def cut():
            raise KeyboardInterrupt("signal 2")
        ws, sx, run, trade, asked = world({"c9-app": cut})
        live.AFTER_C5 = ()
        real = fake.answer
        run_c9 = live.Run.c9_changed
        live.Run.c9_changed = lambda self: None   # what is rehearsed is the end
        fake.answer = stops_stay_up(real, comes_off)
        try:
            code, text = run(*trade, "--only", "C9")
        finally:
            fake.answer, live.Run.c9_changed = real, run_c9
        cancels = [r for r in fake.sent(sx, "DELETE", live.ORDER)]
        check(held(sx) == 0 and len(cancels) >= 1, f"closed, and its stop asked off (it does come off: {comes_off})", (held(sx), cancels))
        if comes_off:
            check(code == 6 and "[END] flat" in text, "  and the account is empty", (code, text[-900:]))
        else:
            check(code == 5 and "請到 CoinW App 的止盈止損撤掉" in text and "[END] flat" not in text, "  it stays: you are asked to take it off in the app", (code, text[-900:]))
    return out, ws


def c6_not_released():
    """The first lost answer does not resolve itself: the verdict is no, and the two rounds with you in the app are not begun."""
    ws, sx, run, trade, asked = world()
    live.AFTER_C5, watch = (), live.Run.watch_unknown
    live.Run.watch_unknown = lambda *a, **k: None
    try:
        code, text = run(*trade, "--only", "C6")
    finally:
        live.Run.watch_unknown = watch
    check(held(sx) == 0 and "c6-app-1" not in asked and not facts(text)["C6 JUDGE_FILLED"], "it ends there, flat", (held(sx), asked, facts(text)))
    return out, ws


def more_than_said():
    """A step that would send more entries than it said, or a larger one: refused before it goes."""
    for said in (live.Step(1, 2, 5, 0, 5, "x", "y"), live.Step(9, 2, 1, 0, 5, "x", "y")):
        ws, sx, run, trade, asked = world()
        live.AFTER_C5, was = (), live.SENDS["C9"]
        live.SENDS["C9"] = said
        try:
            code, text = run(*trade, "--only", "C9")
        finally:
            live.SENDS["C9"] = was
        n = len(fake.sent(sx, "POST", live.ORDER))
        check(held(sx) == 0 and n == (1 if said.entries == 1 else 0) and code != 0 and "C9 DID NOT FINISH" in text, "no more than was said", (code, n, text[-600:]))
    return out, ws


def second_run_tpsl_null():
    return second_run(True)


def reads():
    ws, sx, run, _, asked = world()
    screen = io.StringIO()
    with contextlib.redirect_stdout(screen):
        code, text = run()
    check("kill the reconciler" not in screen.getvalue(), "C13's list is not shown without --trade", screen.getvalue()[-600:])
    check(code == 0 and not wrote(sx) and "orders" not in asked, "without --trade nothing is written", wrote(sx))
    try:
        run("--trade", "--confirm", "2020-01-01")
        check(False, "another day's date is refused")
    except SystemExit as e:
        check("--confirm" in str(e) and not wrote(sx), "another day's date is refused", e)
    return out, ws


def not_bare():
    ws, sx, run, trade, _ = world()
    fake.manual(sx, KEY, "long", 3, "SOL")
    code, text = run(*trade, "--only", "C4")
    check(code == 3 and held(sx) == 3 and not wrote(sx), "an account with a position in it: nothing sent, nothing closed", (code, held(sx)))
    return out, ws


def readonly_key():
    ws, sx, run, _, _ = world()
    env2 = os.path.join(ws, "readonly.env")
    with open(env2, "w") as f:
        f.write(f"COINW_API_KEY={KEY}\nCOINW_SECRET_KEY={SECRET}\n")
    os.chmod(env2, 0o600)
    code, text = run("--readonly-env", env2)
    check(code == 0 and "C1 a key without futures trading: read" in text and not wrote(sx), "a second key without --trade: read only", wrote(sx))
    return out, ws


def poor(**kw):
    ws, sx, run, trade, asked = world({"c12-move": lambda: fake.update(sx, lambda st: (st["accounts"][KEY].update(available=4), st.update(**kw)))})
    live.AFTER_C5 = ()   # C5 is not what is rehearsed here
    return ws, sx, run, trade, asked


def no_money_taken():
    """C12 on an exchange that takes the order after all: one contract, closed."""
    ws, sx, run, trade, asked = poor(lev_as=5000)
    code, text = run(*trade, "--only", "C12")
    sizes = [int(s["body"]["quantity"]) for s in fake.sent(sx, "POST", live.ORDER)]
    check(max(sizes) == 1 and facts(text)["C12 no money"] == "0" and held(sx) == 0 and code == 0, "one contract at most, closed", (sizes, code, held(sx), text[-600:]))
    return out, ws


def still_rich():
    """The money was not moved out: the order for "no money" is not sent."""
    ws, sx, run, trade, asked = world({"c12-move": lambda: None})
    live.AFTER_C5 = ()
    code, text = run(*trade, "--only", "C12")
    check("NOT sent: 100" in text and all(s["body"]["positionType"] != "execute" or s["body"]["quantity"] == "0" for s in fake.sent(sx, "POST", live.ORDER)), "checked before it is sent", text[-600:])
    return out, ws


def settle_at():
    ws, sx, run, trade, _ = world()
    live.AFTER_C5 = ()
    soon = datetime.fromtimestamp((time.time() // 60 + 6) * 60, timezone.utc)
    code, text = run(*trade, "--only", "C8", "--settle-at", f"{soon:%H:%M}")
    check(f"{soon:%H:%M}:00" in text and "[C8 T+0s]" in text and code == 0, "C8 at a time of the user's choosing", text[-900:])
    return out, ws


def order_of_steps():
    ws, sx, run, trade, _ = world()
    code, text = run(*trade, "--only", "C6,C7")
    check(code == 0 and "C5 must be conclusive" in text and not fake.sent(sx, "POST", live.ORDER), "C6 on without C5: not run", text[-600:])
    return out, ws


def quit_midway():
    ws, sx, run, trade, _ = world({"c5-app": lambda: "q"})
    code, text = run(*trade, "--only", "C5,C7")
    check(code == 0 and held(sx) == 0 and "you stopped at c5-app" in text and "[C7" not in text, "q in the middle of a step: closed, flat", (code, held(sx), text[-600:]))
    return out, ws


def crash():
    def boom():
        raise KeyboardInterrupt("signal 15")
    ws, sx, run, trade, _ = world({"c5-app": boom})
    code, text = run(*trade, "--only", "C5")
    check(code == 6 and held(sx) == 0 and "CRASH" in text, "killed in the middle of a step: closed, exit 6", (code, held(sx), text[-600:]))
    return out, ws


def unreadable():
    ws, sx, run, trade, _ = world()
    real = fake.answer
    fake.answer = lambda st, method, path, q, acct: {"code": 500, "msg": "x"} if path == "/v1/perpum/positions/all" and acct and acct["orders"] \
        else real(st, method, path, q, acct)
    code, text = run(*trade, "--only", "C4")
    check(code == 5, "the positions cannot be read at the end: never called flat", (code, text[-600:]))
    return out, ws


def read_fails_once():
    """Stopped in the middle, and the first read of the clean-up is refused."""
    def stop():
        fake.fault(sx, "GET", "/v1/perpum/positions/all", [29001])
        raise KeyboardInterrupt("signal 2")
    ws, sx, run, trade, _ = world({"c5-app": stop})
    code, text = run(*trade, "--only", "C5")
    check(code == 6 and held(sx) == 0 and "positions not read, trying again" in text, "read again, closed", (code, held(sx), text[-900:]))
    return out, ws


def never_read():
    """… and they are refused from there on: what was last seen is closed by its id."""
    def stop():
        real = fake.answer
        fake.answer = lambda st, method, path, q, acct: {"code": 29001, "msg": "x"} if path == "/v1/perpum/positions/all" \
            else real(st, method, path, q, acct)
        raise KeyboardInterrupt("signal 2")
    ws, sx, run, trade, _ = world({"c5-app": stop})
    code, text = run(*trade, "--only", "C5")
    check(code == 5 and held(sx) == 0, "closed all the same, and not called flat", (code, held(sx), text[-900:]))
    return out, ws


def interrupted_again():
    """A second real signal while it closes."""
    ws, sx, run, trade, _ = world({"c5-app": lambda: os.kill(os.getpid(), signal.SIGINT)})
    real, hit = live.Run.flat, []

    def flat(self, label):
        if label == "END" and not hit:
            hit.append(1)
            for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                os.kill(os.getpid(), sig)
            time.sleep(0)
        return real(self, label)
    live.Run.flat = flat
    signal.signal(signal.SIGINT, signal.default_int_handler)
    code, text = run(*trade, "--only", "C5")
    check(hit and code == 6 and held(sx) == 0 and "[END] flat" in text, "it goes on closing", (code, held(sx), text[-600:]))
    return out, ws


def theirs_added():
    """The user adds to the same position in the middle of a step: only this script's contracts are closed."""
    ws, sx, run, trade, _ = world({"c5-app": lambda: fake.manual(sx, KEY, "long", 3, "SOL", lev=5)})
    code, text = run(*trade, "--only", "C5,C7")
    check(code == 4 and held(sx) == 3, "this script's 3 are closed, the user's 3 stay", (code, held(sx), text[-900:]))
    check("不是這支腳本開的" in text and "left alone" in text and "[C5 stop" not in text and "[C7" not in text, "it stops and says so", text[-900:])
    return out, ws


def theirs_elsewhere():
    """A position on another contract."""
    def go():
        fake.manual(sx, KEY, "long", -1, "SOL")
        fake.manual(sx, KEY, "short", 2, "BTC")
    ws, sx, run, trade, _ = world({"c5-app": go})
    code, text = run(*trade, "--only", "C5,C7")
    check(code == 4 and held(sx) == 0 and fake.leg(sx, KEY, "short", "BTC") == 2 and "BTC short 2" in text, "stopped, left alone", (code, held(sx), text[-600:]))
    return out, ws


def theirs_resting():
    """The user puts a resting order on the same contract."""
    oid = 33300000000000001

    def go():
        fake.manual(sx, KEY, "long", -1, "SOL")
        fake.update(sx, lambda st: st["accounts"][KEY]["orders"].append({
            "id": oid, "instrument": "SOL", "direction": "long", "totalPiece": 2, "tradePiece": 0, "avgPrice": "0", "leverage": 5,
            "positionModel": 1, "status": "open", "source": "web", "liquidateBy": "manual", "createdDate": int(time.time() * 1000), "thirdOrderId": "",
            "posType": "plan", "orderPrice": 40.0, "orderStatus": "unFinish", "originalType": "plan"}))
    ws, sx, run, trade, _ = world({"c5-app": go})
    code, text = run(*trade, "--only", "C5,C7")
    left = [o["id"] for o in fake.read(sx)["accounts"][KEY]["orders"] if o["orderStatus"] == "unFinish"]
    check(code == 4 and left == [oid] and held(sx) == 0 and not fake.sent(sx, "DELETE", live.ORDER), "never cancelled; the next step does not begin",
          (code, left, text[-600:]))
    return out, ws


def theirs_at_a_crash(blind=False):
    """They add right before it is stopped (blind: and the positions cannot be read from there on)."""
    def stop():
        fake.manual(sx, KEY, "long", 4, "SOL", lev=5)
        if blind:
            real = fake.answer
            fake.answer = lambda st, method, path, q, acct: {"code": 29001, "msg": "x"} if path == "/v1/perpum/positions/all" \
                else real(st, method, path, q, acct)
        raise KeyboardInterrupt("signal 2")
    ws, sx, run, trade, _ = world({"c5-app": stop})
    code, text = run(*trade, "--only", "C5")
    check(held(sx) == 4 and code == (5 if blind else 6), "the user's 4 stay, this script's 3 go", (code, held(sx), text[-900:]))
    return out, ws


def theirs_at_a_crash_blind():
    return theirs_at_a_crash(True)


def own_resting_fills():
    """Its own resting order fills in the middle of a step: its own to close."""
    ws, sx, run, trade, _ = world(hours=0.2)
    live.AFTER_C5 = ()
    real, done = fake.answer, []

    def answer(st, method, path, q, acct):
        got = real(st, method, path, q, acct)
        if not done and (method, path) == ("POST", live.ADD_TPSL):
            for o in acct["orders"]:
                if o["orderStatus"] == "unFinish":
                    done.append(fake._open_leg(st, acct, o, 1, float(o["orderPrice"])))
        return got
    fake.answer = answer
    code, text = run(*trade, "--only", "C8")
    check(len(done) == 2 and code == 0 and held(sx) == 0, "counted as its own, closed", (len(done), code, held(sx), text[-900:]))
    return out, ws


def no_list():
    """code 0 without data, as CoinW answers a parameter it does not know: not "no orders"."""
    ws, sx, run, trade, _ = world({"c5-app": lambda: "q"})
    real = fake.answer
    fake.answer = lambda st, method, path, q, acct: {"code": 0, "msg": ""} if path == "/v1/perpum/orders/open" and acct["orders"] else real(st, method, path, q, acct)
    code, text = run(*trade, "--only", "C5")
    check(code == 5 and held(sx) == 0 and "[END] flat" not in text, "closed, and not called flat", (code, held(sx), text[-600:]))
    return out, ws


def closed_once():
    """The list goes on showing what was there before the close: what was closed is not closed again, out of the user's."""
    def stop():
        fake.manual(sx, KEY, "long", 4, "SOL", lev=5)
        real, old = fake.answer, []

        def answer(st, method, path, q, acct):
            got = real(st, method, path, q, acct)
            if path == "/v1/perpum/positions/all":
                old.append(got) if len(old) < 5 else None
                return old[0] if len(old) < 5 else got
            return got
        fake.answer = answer
        raise KeyboardInterrupt("signal 2")
    ws, sx, run, trade, _ = world({"c5-app": stop})
    code, text = run(*trade, "--only", "C5")
    check(held(sx) == 4 and code == 6, "the user's 4 stay, this script's 3 go", (code, held(sx), text[-900:]))
    return out, ws


def close_unsure():
    """The clean-up's close gets no answer and did not reach CoinW: it is sent again, once a later read shows it did not happen."""
    def stop():
        real, n = fake.answer, []

        def answer(st, method, path, q, acct):
            if (method, path) == ("DELETE", live.POSITIONS) and not n:
                n.append(1)
                return {"code": 500, "msg": "x"}
            return real(st, method, path, q, acct)
        fake.answer = answer
        raise KeyboardInterrupt("signal 2")
    ws, sx, run, trade, _ = world({"c5-app": stop})
    code, text = run(*trade, "--only", "C5")
    check(held(sx) == 0 and code == 6 and "[END] flat" in text, "closed", (code, held(sx), text[-900:]))
    return out, ws


def close_unsure_done():
    """That close did go through, and the list is still the old one: not sent a second time, out of the user's."""
    def stop():
        fake.manual(sx, KEY, "long", 4, "SOL", lev=5)
        real, n, old = fake.answer, [], []

        def answer(st, method, path, q, acct):
            got = real(st, method, path, q, acct)
            if (method, path) == ("DELETE", live.POSITIONS) and not n:
                n.append(1)
                return {"code": 500, "msg": "x"}
            if path == "/v1/perpum/positions/all":
                old.append(got) if len(old) < 5 else None
                return old[0] if len(old) < 5 else got
            return got
        fake.answer = answer
        raise KeyboardInterrupt("signal 2")
    ws, sx, run, trade, _ = world({"c5-app": stop})
    code, text = run(*trade, "--only", "C5")
    check(held(sx) == 4 and code == 6, "the user's 4 stay", (code, held(sx), text[-900:]))
    return out, ws


def margin():
    ws, sx, run, trade, _ = world()
    code, text = run(*trade, "--only", "C4", "--margin", "isolated")
    check(code == 3 and "要用逐倉" in text and not wrote(sx), "the other margin mode: stops before any order", (code, text[-400:]))
    code, text = run(*trade, "--only", "C4", "--margin", "cross")
    check(code == 0 and wrote(sx), "the one asked for: goes on", (code, text[-400:]))
    return out, ws


def fifty():
    """50 USDT in the futures wallet are enough for every step."""
    ws, sx, run, trade, _ = world()
    fake.update(sx, lambda st: st["accounts"][KEY].update(available=50))
    code, text = run(*trade)
    check(code == 0 and "DID NOT FINISH" not in text, "C1–C12 on 50", (code, text[-900:]))
    return out, ws


def on_the_wire(which=1, lag=0, real_signal=False):
    """Ctrl-C while an entry is on its way; CoinW has it, and lists it `lag` seconds later."""
    import requests
    ws, sx, run, trade, _ = world()
    base, n, at, answer = requests.adapters.HTTPAdapter.send, [0], [], fake.answer

    def send(adapter, req, **kw):
        got = base(adapter, req, **kw)
        if (req.method, req.path_url) == ("POST", live.ORDER):
            n[0] += 1
            if n[0] == which:
                at.append(time.time())
                if not real_signal:
                    raise KeyboardInterrupt("signal 2")
                os.kill(os.getpid(), signal.SIGINT)
                time.sleep(0)
        return got
    requests.adapters.HTTPAdapter.send = send
    fake.answer = lambda st, method, path, q, acct: {"code": 0, "data": []} if at and time.time() - at[0] < lag and path == "/v1/perpum/positions/all" \
        else answer(st, method, path, q, acct)
    code, text = run(*trade, "--only", "C5")
    check(at and code == 6 and held(sx) == 0 and "left alone" not in text and "[END] flat" in text, f"entry {which}, listed {lag} s later: its own, closed", (code, held(sx), text[-900:]))
    check(len(fake.sent(sx, "POST", live.ORDER)) == which, "and no further order", fake.sent(sx, "POST", live.ORDER))
    return out, ws


def on_the_wire_second():
    return on_the_wire(2)


def on_the_wire_signal():
    return on_the_wire(1, 0, True)


def on_the_wire_3s():
    return on_the_wire(1, 3)


def on_the_wire_8s():
    return on_the_wire(1, 8)


def on_the_wire_25s():
    return on_the_wire(2, 25, True)


def on_the_wire_writing_down():
    """The signal comes while the entry is being written down as its own."""
    ws, sx, run, trade, _ = world()
    real, hit = live.Run.sent, []

    def sent(self, method, path, body, answer):
        if (method, path) == ("POST", live.ORDER) and not hit:
            hit.append(1)
            os.kill(os.getpid(), signal.SIGINT)
            for _ in range(3):
                time.sleep(0)
        return real(self, method, path, body, answer)
    live.Run.sent = sent
    code, text = run(*trade, "--only", "C5")
    check(hit and code == 6 and held(sx) == 0 and "[END] flat" in text, "written down first, then stopped and closed", (code, held(sx), text[-900:]))
    check(len(fake.sent(sx, "POST", live.ORDER)) == 1, "and no further order", fake.sent(sx, "POST", live.ORDER))
    return out, ws


def never_listed():
    """… and it is not listed at all: not called flat."""
    ws, sx, run, trade, _ = world()
    real = fake.answer
    fake.answer = lambda st, method, path, q, acct: {"code": 0, "data": []} if path == "/v1/perpum/positions/all" else real(st, method, path, q, acct)
    live.Run.c4 = lambda self: (self.entry("one", self.body("long", 1)), (_ for _ in ()).throw(KeyboardInterrupt("signal 2")))
    code, text = run(*trade, "--only", "C4")
    check(code == 5 and "[END] flat" not in text and "你現在要做" in text and "never seen" in text, "exit 5, and what to do in the app", (code, text[-900:]))
    return out, ws


def other_ids():
    """Resting orders are listed under another id than the one answered, without this script's own id on them."""
    ws, sx, run, trade, _ = world()
    live.AFTER_C5 = ()
    real = fake.answer

    def answer(st, method, path, q, acct):
        got = real(st, method, path, q, acct)
        if (method, path) == ("POST", live.ORDER) and str(got.get("code")) == "0" and q["positionType"] != "execute":
            got = {**got, "data": {**got["data"], "value": "7" + str(got["data"]["value"])}}
        if (method, path) == ("GET", live.ORDER) and isinstance(got.get("data"), list):
            got = {**got, "data": [{**o, "thirdOrderId": ""} for o in got["data"]]}
        return got
    fake.answer = answer
    code, text = run(*trade, "--only", "C10")
    left = [o["id"] for o in fake.read(sx)["accounts"][KEY]["orders"] if o["orderStatus"] == "unFinish"]
    check(code == 0 and not left and held(sx) == 0 and "left alone" not in text, "still its own, cancelled", (code, left, text[-900:]))
    check(facts(text).get("a resting order is listed under the id it was answered with") is False, "and the facts say so", facts(text))
    return out, ws


def on_the_wire_timeout():
    """Ctrl-C while an entry is on its way, and that one then times out (CoinW has it)."""
    import requests
    ws, sx, run, trade, _ = world()
    base, hit = requests.adapters.HTTPAdapter.send, []

    def send(adapter, req, **kw):
        got = base(adapter, req, **kw)
        if (req.method, req.path_url) == ("POST", live.ORDER) and not hit:
            hit.append(1)
            os.kill(os.getpid(), signal.SIGINT)
            for _ in range(3):
                time.sleep(0)
            raise requests.exceptions.ReadTimeout("no answer")
        return got
    requests.adapters.HTTPAdapter.send = send
    code, text = run(*trade, "--only", "C5")
    check(code == 6 and held(sx) == 0 and "[END] flat" in text and len(fake.sent(sx, "POST", live.ORDER)) == 1, "stopped there, closed", (code, held(sx), text[-900:]))
    return out, ws


def lost_limit_fills():
    """A resting entry whose answer was lost, filled before any list showed it."""
    ws, sx, run, trade, _ = world()

    def c4(self):
        self.drop = (("POST", live.ORDER), "after")
        try:
            self.resting_entry("one", self.body("long", 1, "PostOnly", float(self.px(self.mark() * 0.97))))
        except Exception:
            pass
        fake.update(sx, lambda st: st["accounts"][KEY]["orders"].clear())
        fake.manual(sx, KEY, "long", 1, "SOL", lev=5)
    live.Run.c4 = c4
    code, text = run(*trade, "--only", "C4")
    check(code == 0 and held(sx) == 0 and "left alone" not in text, "its own, closed", (code, held(sx), text[-900:]))
    return out, ws


def never_seen_goes_on():
    """An order answered 500 that is never seen: no later step sends anything, and it is not called flat."""
    ws, sx, run, trade, _ = world()
    real = fake.answer
    fake.answer = lambda st, method, path, q, acct: {"code": 500, "msg": "x"} if (method, path) == ("POST", live.ORDER) else real(st, method, path, q, acct)
    live.Run.c4 = lambda self: self.entry("one", self.body("long", 1))
    code, text = run(*trade, "--only", "C4,C5")
    check(code == 5 and "[you, C5]" not in text and "[END] flat" not in text, "stops, exit 5", (code, text[-900:]))
    return out, ws


def other_price():
    """Listed under another id and at a price written differently, but with this script's own id on it."""
    ws, sx, run, trade, _ = world()
    live.AFTER_C5 = ()
    real = fake.answer

    def answer(st, method, path, q, acct):
        got = real(st, method, path, q, acct)
        if (method, path) == ("POST", live.ORDER) and str(got.get("code")) == "0" and q["positionType"] != "execute":
            got = {**got, "data": {**got["data"], "value": "7" + str(got["data"]["value"])}}
        if method == "GET" and path in (live.ORDER, "/v1/perpum/orders/open"):
            rows = got["data"] if path == live.ORDER else got["data"]["rows"]
            rows = [{**o, "orderPrice": float(o["orderPrice"]) + 0.0001} for o in rows]
            got = {**got, "data": rows if path == live.ORDER else {**got["data"], "rows": rows}}
        return got
    fake.answer = answer
    code, text = run(*trade, "--only", "C10")
    left = [o["id"] for o in fake.read(sx)["accounts"][KEY]["orders"] if o["orderStatus"] == "unFinish"]
    check(not left and held(sx) == 0 and "left alone" not in text, "known by its own id, cancelled", (code, left, text[-900:]))
    return out, ws


def theirs_other_contract():
    """A resting order of the user's on another contract: seen before the first order goes."""
    ws, sx, run, trade, _ = world()
    fake.update(sx, lambda st: st["accounts"][KEY]["orders"].append({
        "id": 33300000000000001, "instrument": "BTC", "direction": "long", "totalPiece": 2, "tradePiece": 0, "avgPrice": "0", "leverage": 5,
        "positionModel": 1, "status": "open", "source": "web", "liquidateBy": "manual", "createdDate": int(time.time() * 1000), "thirdOrderId": "",
        "posType": "plan", "orderPrice": 40.0, "orderStatus": "unFinish", "originalType": "plan"}))
    code, text = run(*trade, "--only", "C4")
    check(code == 4 and not wrote(sx) and "BTC order" in text and "[END] flat" not in text and "你現在要做" in text, "nothing sent, named, not called flat", (code, text[-900:]))
    return out, ws


def locks(c11_cancel=True):
    """Your limit close of 1 in the app keeps that one from any other close: C11 asks you to cancel it before it closes, and goes on
    only from flat. Not cancelled, nothing more is opened."""
    ws, sx, run, trade, asked = world({"c11-limit": lambda: locked.append(1), "c11-cancel": lambda: c11_cancel and locked.clear()})
    locked, real, top = [], fake.answer, peaks(asked)
    seen = fake.answer

    def answer(st, method, path, q, acct):
        if locked and (method, path) == ("DELETE", live.POSITIONS):
            leg = next((x for x in acct["legs"] if str(x["id"]) == str(q["id"])), None)
            if leg and int(q["closeNum"]) > leg["n"] - 1:
                return {"code": 9610, "msg": "locked by an order"}
        return seen(st, method, path, q, acct)
    fake.answer, live.AFTER_C5 = answer, ()
    code, text = run(*trade, "--only", "C11")
    fake.answer = real
    check(top["C11"][0] <= live.SENDS["C11"].held, "never more held than it said", (top, code))
    if c11_cancel:
        check(code == 0 and held(sx) == 0 and asked.index("c11-cancel") < asked.index("c11-split") and "[C11 two position ids?]" in text, "cancelled first, then it runs through", (code, asked, text[-900:]))
    else:
        check("c11-split" not in asked and "raw entry" not in text and code == 5, "still locked: it ends there, said", (code, asked, text[-900:]))
    return out, ws


def locks_still():
    return locks(False)


def held_cap(step):
    """Closes are refused all along: whatever a step sends by itself, no more is held than it said."""
    fills = {"c12-move": lambda: fake.update(sx, lambda st: (st["accounts"][KEY].update(available=4), st.update(margin=False)))}   # C12's first one
    ws, sx, run, trade, asked = world(fills, hours=0.3 if step == "C8" else 6)
    live.AFTER_C5, real = (), fake.answer
    top = peaks(asked)
    seen = fake.answer
    fake.answer = lambda st, m, p, q, a: {"code": 9610, "msg": "refused"} if (m, p) == ("DELETE", live.POSITIONS) else seen(st, m, p, q, a)
    code, text = run(*trade, "--only", step)
    fake.answer = real
    check(0 < top[step][0] <= live.SENDS[step].held and code, f"{step}: at most {live.SENDS[step].held}", (top, code, text[-300:]))
    return out, ws


def lib_entry_without_room():
    """An entry whose room was not looked at does not leave, from the lib or from here."""
    ws, sx, run, trade, asked = world({"c11-limit": lambda: None})
    live.AFTER_C5, c11 = (), live.Run.c11
    live.Run.c11 = lambda self: self.raw("POST", live.ORDER, self.body("long", 1)) and self.say("answer", self.raw("POST", live.ORDER, self.body("long", 1)))
    try:
        code, text = run(*trade, "--only", "C11")
    finally:
        live.Run.c11 = c11
    check(not fake.sent(sx, "POST", live.ORDER) and "refused before sending" in text and held(sx) == 0, "refused before sending", (code, text[-600:]))
    return out, ws


def theirs_with_a_stop():
    """The user adds 3 of their own and a stop on them in the middle of a step: only this script's stop goes."""
    ids = []

    def go():
        fake.manual(sx, KEY, "long", 3, "SOL", lev=5)
        leg = fake.read(sx)["accounts"][KEY]["legs"][0]["id"]
        ids.append(fake.manual_stop(sx, KEY, leg, 3, sl=50.0))
        fake.update(sx, lambda st: st["accounts"][KEY]["stops"][-1].update(instrument="SOL"))
    ws, sx, run, trade, asked = world({"c9-app": go})
    live.AFTER_C5, run_c9 = (), live.Run.c9_changed
    live.Run.c9_changed = lambda self: None
    try:
        code, text = run(*trade, "--only", "C9")
    finally:
        live.Run.c9_changed = run_c9
    left = [s["id"] for s in fake.stops(sx, KEY)]
    check(code in (3, 4) and held(sx) == 3 and left == ids, "the user's 3 and their stop stay, this script's stop is off", (code, held(sx), left, ids, text[-900:]))
    check("腳本撤不掉" not in text, "  and it is not called one that would not go", text[-900:])
    return out, ws


def logs_against():
    """An earlier log with a close closedPiece did not move with, or one cut in the middle of a line: said, nothing is sent."""
    ws, sx, run, trade, asked = world()
    a, b = logs_of(ws, sx, run, trade, ("api", "app"), ("stop",))
    with open(b, encoding="utf-8") as f:
        good = f.read()
    line = next(x for x in good.splitlines() if "[C5 stop] {" in x)
    for name, text, want in (("moved: false", good.replace('"moved": true', '"moved": false'), "張數沒有跟著"),
                             ("and a good one after it", good.replace('"moved": true', '"moved": false') + line + "\n", "張數沒有跟著"),
                             ("cut at a brace", good.replace(line, line[:line.index("}") + 1]), "不完整"),
                             ("cut before one", good.replace(line, line[:line.index("}")]), "不完整")):
        with open(b, "w", encoding="utf-8") as f:
            f.write(text)
        n = len(wrote(sx))
        asked.clear()
        code, got = run(*trade, "--c5-log", a, "--c5-log", b, "--only", "C6,C7")
        check(code == 3 and len(wrote(sx)) == n and not asked and want in got.split("[STOP]")[-1], f"{name}: nothing is sent, said", (code, asked, got[-500:]))
    return out, ws


def mode_unread_at_the_end():
    """The mode cannot be read when the run ends: you are asked to look, not told that it is wrong."""
    ws, sx, run, trade, asked = world()
    live.AFTER_C5, real, on = (), live.Run.end, []

    def end(self):
        def no(*a):
            raise RuntimeError("busy")
        self.acct.account_mode = no
        return real(self)
    live.Run.end = end
    try:
        code, text = run(*trade, "--only", "C4")
    finally:
        live.Run.end = real
    check("到 CoinW App 看是不是全倉、合併，不是就改回來" in text and "到 CoinW App 改回來" not in text, "asked to look", text[-600:])
    return out, ws


def limit_close(case):
    """What a stop does beside the far limit close: seen when that one is listed, under whatever id; not placed, or never listed:
    not known, and so written down."""
    ws, sx, run, trade, asked = world()
    live.AFTER_C5, real = (), fake.answer
    run_c9 = live.Run.c9_changed, live.Run.c9_app
    live.Run.c9_changed = live.Run.c9_app = lambda self: None

    def answer(st, m, p, q, a):
        plan = (m, p) == ("DELETE", live.POSITIONS) and q["positionType"] == "plan"
        if plan and case == "refused":
            return {"code": 9610, "msg": "x"}
        got = real(st, m, p, q, a)
        if plan and case == "other_id":
            got = {**got, "data": {**got["data"], "value": "7" + str(got["data"]["value"])}}
        return got
    fake.update(sx, lambda st: st.update(limit_closes=case != "unlisted"))
    fake.answer = answer
    try:
        code, text = run(*trade, "--only", "C9")
    finally:
        fake.answer = real
        live.Run.c9_changed, live.Run.c9_app = run_c9
    got = next((v for k, v in facts(text).items() if "locked by a limit close" in k), None)
    want = {"refused": "NOT KNOWN: the limit close was not placed", "unlisted": "NOT KNOWN: the limit close was not seen listed; left 0"}.get(case)
    check(code == 0 and held(sx) == 0 and (str(got).startswith(want) if want else got == 0), str(want or "a number"), (code, got, text[-600:]))
    check(case in ("refused", "unlisted") or "the limit close as it is listed]" in text, "  its row is in the log")
    return out, ws


def larger(case):
    """C15, a stop of 3 with 2 left. stale: the position read after the close is still the one before it, a few times; stale_later:
    again once 2 were read; late: the mark gets under the stop in the last seconds and CoinW closes 6 s after; not_there: it never
    does; stays: it does and nothing closes; gone: the stop goes with the close; refused: CoinW does not take the first stop."""
    ws, sx, run, trade, asked = world()
    live.AFTER_C5, real, fire, mark = (), fake.answer, fake.fire, live.Run.mark
    old, seen, at, under, no = [], [0], [None], [None], [case == "refused"]

    def answer(st, m, p, q, a):
        if (m, p) == ("POST", live.ADD_TPSL) and no[0]:
            no[0] = False
            return {"code": 9610, "msg": "refused"}
        if (m, p) == ("GET", "/v1/perpum/positions/all"):
            seen[0] += at[0] is not None
            if case == "stale_later" and seen[0] == 4:
                old.append(at[1])
            if old:
                legs, a["legs"] = a["legs"], old.pop()
                try:
                    return real(st, m, p, q, a)
                finally:
                    a["legs"] = legs
        before = json.loads(json.dumps(a["legs"])) if a else []
        got = real(st, m, p, q, a)
        if (m, p) == ("DELETE", live.POSITIONS) and q["closeNum"] == 1 and len(at) == 1:
            at[:] = [time.time(), before]
            old.extend([before] * 3 if case == "stale" else [])
            for x in a["stops"] if case == "gone" else ():
                x["triggerStatus"] = 2
        return got

    def quote(self):
        if case == "not_there" or at[0] is None or case == "late" and time.time() < at[0] + 117:
            return 60.0
        under[0] = under[0] or time.time()
        return 59.0
    fake.answer = answer
    if case not in ("stale", "stale_later", "refused"):   # else the world's price sinks into the stop by itself
        live.Run.mark, fake.fire = quote, lambda path, key: None
    nap = time.sleep

    def sleep(s):
        nap(s)
        if case == "late" and under[0] and time.time() >= under[0] + 6 and fake.stops(sx, KEY):
            fake.update(sx, lambda st: st["marks"].update(SOL=50.0))
            fire(sx, KEY)
    time.sleep = sleep
    try:
        code, text = run(*trade, "--only", "C15")
    finally:
        fake.answer, fake.fire, live.Run.mark, time.sleep = real, fire, mark, nap
    got, n = facts(text).get("C15 a stop of 3 on the 2 left"), len(fake.sent(sx, "POST", live.ORDER))
    check(code == 0 and held(sx) == 0 and not fake.stops(sx, KEY) and "DID NOT FINISH" not in text, "through, flat", (code, held(sx), text[-900:]))
    if case == "not_there":
        check(str(got).startswith("NOT KNOWN: the mark did not get under") and n == 4, "  not known, after two times", (got, n))
        return out, ws
    left, state = {"stays": (2, 0), "gone": (2, "not listed")}.get(case, (0, "not listed"))
    check(isinstance(got, dict) and (got["left"], got["its triggerStatus"]) == (left, state) and n == (4 if case == "refused" else 2), f"  {left} left, the stop's state {state}", (got, n))
    check(left == 0 and ["stopLoss", "2"] in [[r[0], str(r[2])] for r in got["closes"]] or left == 2 and 20 <= got["s watched since"] <= 40 and not got["closes"],
          "  its close is in the facts" if left == 0 else "  watched for long enough, and nothing closed", got)
    return out, ws


def larger_over_time():
    """C7, C11 and C15: C15 is the last one, so running out of time there costs the others nothing."""
    ws, sx, run, trade, asked = world()
    live.AFTER_C5, c15 = (), live.Run.c15
    live.Run.c15 = lambda self: (self.enter(1), os.kill(os.getpid(), signal.SIGALRM), time.sleep(1))
    try:
        code, text = run(*trade, "--only", "C7,C11,C15")
    finally:
        live.Run.c15 = c15
    check(code == 3 and held(sx) == 0 and [t for t in asked if re.fullmatch(r"C\d+", t)] == ["C7", "C11", "C15"] and "C11 mode and layout" in text,
          "C7 and C11 were run, flat", (code, held(sx), asked, text[-600:]))
    return out, ws


def stages():
    """2b, 2c and 2d as they are started, with C5 out of two earlier logs: each runs through, flat, and no entry goes unlooked at."""
    ws, sx, run, trade, asked = world()
    a, b = logs_of(ws, sx, run, trade, ("api", "app"), ("stop",))
    for only in ("C9", "C6,C10", "C7,C11,C15"):
        code, text = run(*trade, "--c5-log", a, "--c5-log", b, "--only", only)
        check(code == 0 and held(sx) == 0 and not fake.stops(sx, KEY) and "[END] flat" in text and "refused before sending" not in text, f"{only}: through, flat", (code, text[-900:]))
    c11, live.Run.c11 = live.Run.c11, lambda self: self.say("answer", self.raw("POST", live.ORDER, self.body("long", 1)))
    n = len(fake.sent(sx, "POST", live.ORDER))
    try:
        code, text = run(*trade, "--c5-log", a, "--c5-log", b, "--only", "C11")
    finally:
        live.Run.c11 = c11
    check(len(fake.sent(sx, "POST", live.ORDER)) == n and "was not looked at first" in text, "one that was not looked at does not leave", (code, text[-600:]))
    return out, ws


def typed_no():
    ws, sx, run, trade, _ = world({"C4": lambda: "no", "C5": lambda: "ok"})
    code, text = run(*trade, "--only", "C4,C5")
    check(code == 0 and not wrote(sx), "only a bare Enter sends", (code, wrote(sx)))
    return out, ws


def typed_no_midway():
    ws, sx, run, trade, _ = world({"c5-app": lambda: "no"})
    code, text = run(*trade, "--only", "C5,C7")
    n = len(fake.sent(sx, "POST", live.ORDER))
    check(code == 6 and held(sx) == 0 and n == 3 and "[C5 stop" not in text, "typed in the middle of a step: that step ends, closed", (code, held(sx), n, text[-600:]))
    return out, ws


def answered_then_no():
    """C4 and C9 ask what you see in the app and then send more: the answer itself is no yes."""
    for tag, before, want in (("c4-go", 1, 6), ("c9-app-go", 3, 3), ("c9-edit-go", 4, 3)):   # C9 half done ends the run
        ws, sx, run, trade, _ = world({tag: lambda: "no"})
        live.AFTER_C5 = ()
        code, text = run(*trade, "--only", tag[:2].upper())
        n = len(fake.sent(sx, "POST", live.ORDER))
        check(code == want and held(sx) == 0 and n == before, f"{tag}: nothing more is opened", (code, held(sx), n, text[-600:]))
    return out, ws


def mode_not_back():
    """C7 has you switch the margin mode; left switched, no later step sends anything."""
    ws, sx, run, trade, asked = world({"c7-switch": lambda: (fake.update(sx, lambda st: st["accounts"][KEY].update(model=0)), "switched")[1]})
    code, text = run(*trade, "--only", "C5,C7,C10")
    check(code == 3 and asked.count("c7-back") == 3 and "[C10" not in text and "逐倉" in text and held(sx) == 0, "asked to put it back, then stopped", (code, asked, text[-900:]))
    return out, ws


if __name__ == "__main__":
    sys.exit(main(__file__, {**{f.__name__: f for f in (gate, whole, second_run, second_run_tpsl_null, stop_stays, cancelled_still_listed, list_unread_once, list_unread_to_the_end, listed_late, list_busy, stop_outlives, app_takes_it_off, second_one_stays, one_stop_at_a_time, earlier_log, two_logs, change_not_done, change_undone, change_unread, changed_fires_at_the_old_size, before_a_settlement, before_a_settlement_late, out_of_time, out_of_time_while_switched, cut_with_stops_up, c6_not_released, more_than_said, reads, not_bare, order_of_steps, quit_midway, crash, unreadable, readonly_key,
                                                     no_money_taken, still_rich, settle_at, read_fails_once, never_read, interrupted_again, theirs_added,
                                                     theirs_elsewhere, theirs_resting, theirs_at_a_crash, theirs_at_a_crash_blind,
                                                     own_resting_fills, no_list, closed_once, close_unsure, close_unsure_done, margin, fifty,
                                                     on_the_wire, on_the_wire_second, on_the_wire_signal, on_the_wire_3s, on_the_wire_8s, on_the_wire_25s,
                                                     on_the_wire_writing_down, on_the_wire_timeout, lost_limit_fills, never_seen_goes_on, other_price,
                                                     never_listed, other_ids, locks, locks_still, lib_entry_without_room, theirs_with_a_stop, logs_against, mode_unread_at_the_end, theirs_other_contract, typed_no, typed_no_midway, answered_then_no, mode_not_back)},
                             "stages": stages, **{f"limit_close_{k}": lambda k=k: limit_close(k) for k in ("listed", "other_id", "unlisted", "refused")},
                             **{f"larger_{k}": lambda k=k: larger(k) for k in ("stale", "stale_later", "late", "not_there", "stays", "gone", "refused")}, "larger_over_time": larger_over_time,
                             **{f"held_cap_{k}": lambda k=k: held_cap(k) for k in ("C4", "C7", "C8", "C10", "C11", "C12")}}))
