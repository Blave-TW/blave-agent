"""A half line at the end of manager/orders.jsonl never takes the next fill with it (spec sec14-4-ledger §二). No network.

A write cut in the middle (disk full, power cut, a killed process) left a tail without its newline; the next fill was
glued to it, read as neither, and the reconciler bought it again (100 → 200) with nothing said.
  ① the append: a tail is ended first; a write that fails halfway is taken back, HALT as before
  ② a line that cannot be read, since this account's baseline: HALT once, said why; 啟動下單 is the answer, kept over a restart
  ③ not this book's, or from before its baseline: nothing
  ④ never over a HALT already on; a line still being written by another process is not a bad one
  ⑤ the fill it was is taken from the account after 啟動下單: an entry is not bought twice, an exit not sold twice
  ⑥ not told apart from the user's own: that symbol's entries wait, said once
Run: .venv/bin/python tests/check_order_log_torn.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _ledger_world as w  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def log(ws, text, mode="ab"):
    with open(os.path.join(ws, w.LOG), mode) as f:
        f.write(text if isinstance(text, bytes) else text.encode())


def rows(ws):
    good = bad = 0
    for ln in w.raw(ws, w.LOG).decode("utf-8", "replace").split("\n"):
        if ln.strip():
            try:
                good += isinstance(json.loads(ln), dict)
            except ValueError:
                bad += 1
    return good, bad


def audits(ws):
    return [x for x in (w.raw(ws, "state/audit.jsonl") or b"").decode().splitlines() if "order_log_unreadable" in x]


ONE = "binance",
HALF = '{"ts":"2026-12-23T00:00:00","action":"BUY","sym'
FILL = ("pf._append_reconciler_log({'action': 'BUY', 'symbol': 'BTCUSDT', 'signed_diff': 100, 'exchange': 'binance', "
        "'contributors': [{'strategy': 'x' * 200}], 'legs': [{'signed_diff': 100.0, 'signed_qty': 0.001, "
        "'executed_qty': 0.001, 'fill_price': 1e5}]})\n")

# ── ① the append ──
ws = w.make(accounts=ONE)
if hasattr(os, "fork"):  # RLIMIT_FSIZE: a file that cannot grow stands for a full disk
    r = w.run(ws, None, "import resource\n" + FILL + "n = os.path.getsize('manager/orders.jsonl')\n"
              "resource.setrlimit(resource.RLIMIT_FSIZE, (n + 120, resource.RLIM_INFINITY))\n" + FILL
              + "m = os.path.getsize('manager/orders.jsonl')\nhalted = guard.halted()\n"
              "resource.setrlimit(resource.RLIMIT_FSIZE, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))\n" + FILL
              + "result = [m - n, halted]")
    check(r["result"] == [0, True], "① half written: taken back, HALT", r)
    check(rows(ws) == (2, 0), "① the fill after it reads back", rows(ws))
    check(r["book"] == {"BTCUSDT": 200.0}, "① and is in the book", r)
for name, tail, want in (("cut in the middle", HALF, (1, 1)), ("only its newline missing", '{"ts":"2026-12-23T00:00:00"}', (2, 0)),
                         ("zeros (power cut)", b"\0" * 64, (1, 1)), ("bytes that are no text", b'{"ts": "\xff\xfe', (1, 1)),
                         ("whole", '{"ts":"2026-12-23T00:00:00"}\n', (2, 0)), ("empty file", "", (1, 0))):
    ws = w.make(accounts=ONE)
    log(ws, tail)
    r = w.run(ws, None, FILL)
    check(rows(ws) == want and r["book"] == {"BTCUSDT": 100.0} and w.raw(ws, w.LOG).endswith(b"}\n"),
          f"① tail {name}: the next fill is a line of its own", (rows(ws), r))

# ── ② HALT once ──
for accounts, me in ((ONE, None), (("binance", "binance__a2"), "binance"), (("binance", "binance__a2"), "binance__a2")):
    ws = w.make(accounts=accounts)
    want = 300.0 if me == "binance__a2" else 100.0
    log(ws, HALF)
    r = w.rounds(ws, me, 2)
    check(r["sent"] == [] and not any(r["result"]) and "讀不懂" in str(r["halt"]) and "啟動下單" in r["halt"],
          f"② {me}: a half line — nothing sent, HALT says why", r)
    check(len(audits(ws)) == 1, "② one audit line", audits(ws))
    r = w.run(ws, me, "resume()\nresult = rounds(3)")
    check(r["sent"] == [want] and r["book"] == {"BTCUSDT": want} and not r["halt"],
          f"② {me}: 啟動下單 — trades, one order, its fill is in the book, not stopped again", r)
    r = w.rounds(ws, me, 2)
    check(r["sent"] == [] and not r["halt"], f"② {me}: nor after a restart", r)
    log(ws, '{"another": \n')
    r = w.rounds(ws, me, 1)
    check("讀不懂" in str(r["halt"]), f"② {me}: a new one stops again", r)
    r = w.run(ws, me, "resume()\nresult = rounds(2)")
    check(not r["halt"], f"② {me}: once", r)
# an older version's glued line: half a row and a whole fill in one
ws = w.make(accounts=ONE)
log(ws, HALF + '{"ts": "2026-12-23T00:00:01", "symbol": "BTCUSDT", "exchange": "binance", "legs": []}\n')
r = w.rounds(ws, None, 1)
check("讀不懂" in str(r["halt"]), "② a line glued by an older version since the baseline: stops once", r)
# the memory of it cannot be saved: not every round again
ws = w.make(accounts=ONE)
log(ws, HALF)
r = w.run(ws, None, "def no(known): raise OSError(28, 'full')\npf._write_bad_lines = no\na = rounds(1)\nresume()\nresult = a + rounds(2)")
check(r["sent"] == [100.0] and not r["halt"], "② its record not saved: still once in this process", r)

# ── ③ not this book's ──
NEXT = '{"ts": "2026-11-02T00:00:00", "symbol": "ETHUSDT", "exchange": "binance", "legs": []}\n'
OTHER = '{"ts": "2026-12-23T00:00:00", "action": "BUY", "symbol": "BTCUSDT", "exchange": '
for name, text, stops in (
        ("dated before the baseline", '{"ts": "2026-11-01T00:00:00", "sym\n', False),
        ("no date, a row from before the baseline after it", '{"ac\n' + NEXT, False),
        ("another exchange's", OTHER + '"okx", "legs": [{\n', False),
        ("this exchange's", OTHER + '"binance", "legs": [{\n', True),
        ("no date, nothing after it", "{\n", True),
        ("valid JSON, not a row", "[1]\n", True)):
    ws = w.make(accounts=ONE)
    log(ws, text)
    r = w.rounds(ws, None, 2)
    check(bool(r["halt"]) is stops and r["sent"] == ([] if stops else [100.0]), f"③ {name}: {'stops' if stops else 'trades on'}", r)
ws = w.make()
log(ws, OTHER + '"binance", "legs": [], "account": "binance__a2"\n')
a, b = w.rounds(ws, "binance", 1), w.rounds(ws, "binance__a2", 1)
check(not a["halt"] and a["sent"] == [100.0] and "讀不懂" in str(b["halt"]), "③ another account's line stops that account only", (a, b))
ws = w.make(accounts=ONE)
log(ws, OTHER + '"binance", "legs": [{\n')
w.run(ws, None, "pf.zero_ledger_symbols({'BTCUSDT'})")
check(not w.rounds(ws, None, 1)["halt"], "③ its symbol's book restarted since: nothing left to miss")
ws = w.make(accounts=ONE, seed=None)
w.put(ws, "manager/portfolio_config.json", {"amounts": {"good": 100}, "exchanges": {"good": "binance"}, "self_ledger": False})
log(ws, HALF)
check(not w.rounds(ws, None, 1)["halt"], "③ a machine that reads the whole account keeps no book from this file")

# ── ④ ──
ws = w.make(accounts=ONE)
log(ws, HALF)
r = w.run(ws, None, "guard.trip_halt('mine', 'user')\na = rounds(2)\nb = guard.halt_info()['reason']\nresume()\nresult = [a, b, rounds(1)]")
check(r["result"][1] == "mine" and "讀不懂" in str(r["halt"]) and r["sent"] == [], "④ the user's own HALT is left as it is; asked after it", r)
ws = w.make(accounts=ONE)
WRITER = ("import threading, time\nline = '{\"ts\": \"2026-12-23T00:00:00\", \"symbol\": \"ETHUSDT\", \"exchange\": \"okx\", \"legs\": []}\\n'\n"
          "held = threading.Event()\n"
          "def write():\n"
          "    with pf._orders_log_lock(), open('manager/orders.jsonl', 'a') as f:\n"
          "        f.write(line[:30]); f.flush(); held.set(); time.sleep(0.6); f.write(line[30:])\n"
          "t = threading.Thread(target=write); t.start(); held.wait(5)\nresult = pf._bad_order_lines()\nt.join()\n"
          "result = [result, pf._bad_order_lines()]")
r = w.run(ws, None, WRITER)
check(r["result"] == [[], []], "④ a line another process is still writing is waited for", r)

# ── ⑤ the line was a fill of the bot's: after 啟動下單 the book takes it from the account, nothing is sent twice ──
WIRED = """import lib.venue_wiring as vw, lib.account_binance as ab
ab.get_positions = lambda env, **k: [{"symbol": "BTC-USDT", "side": "long" if acct() > 0 else "short", "size": abs(acct()) / PX, "mark_price": PX}] if acct() else []
def rounds(n, dt=0):
    for _ in range(n): later(dt); pf.reconcile(vw.auto_get_positions, place)
"""


def missed(steps, own=0, two=False, pause="", start="rounds(3, 10)", keep=True, cut=45, restart=True, wired=False, find="rounds(2, 60)", refused=None):
    """`steps` = the positions (or [good, two]) the rounds before saw; the last one's fill is cut. Then the stop, `pause`,
    啟動下單, `start`. `wired`: the position read of a real exchange (lib/venue_wiring).
    `refused`: the disk takes that many characters and no more.
    Returns what was sent after the cut, the account, the book, the stop's reason, the workspace."""
    ws = w.make(accounts=ONE)
    if two:
        w.put(ws, "manager/portfolio_config.json", {"amounts": {"good": 100, "two": 60}, "exchanges": {"good": "binance", "two": "binance"}, "asset_specs": {}})
    w.put(ws, "acct_binance.json", own)
    code = "def pos(v):\n    for n, x in zip(('good', 'two'), v if isinstance(v, list) else [v]):\n        os.makedirs(f'strategies/{n}', exist_ok=True); json.dump({'symbol': 'BTCUSDT', 'position': x}, open(f'strategies/{n}/state.json', 'w'))\n"
    head = WIRED if wired else ""
    code = head + code
    code += "".join(f"pos({s!r}); rounds(2)\n" for s in steps[:-1]) + f"pos({steps[-1]!r}); real = pf._append_reconciler_log; torn({cut}); rounds(1); pf._append_reconciler_log = real\n"
    if refused:
        code = code.replace(f"torn({cut})", f"refuse({refused})").replace("pf._append_reconciler_log = real", "pf.open = open")
    after = f"{find}\nreason = (guard.halt_info() or {{}}).get('reason')\n{pause}\n"
    go = f"resume()\n{start}\n"
    if not restart:
        r = w.run(ws, None, code + "sent.clear()\n" + after + go + "result = reason")
        return r["sent"], r["acct"], r["book"], r["result"], ws
    w.run(ws, None, code)
    if not keep:   # an update: this version has not noted a round yet
        try:
            os.remove(os.path.join(ws, "state/book_check.json"))
        except FileNotFoundError:
            pass
    a = w.run(ws, None, head + after + "result = reason")
    r = w.run(ws, None, head + go)
    return a["sent"] + r["sent"], r["acct"], r["book"], a["result"], ws


FLAT = "rounds(3, 10); json.dump({'symbol': 'BTCUSDT', 'position': 0}, open('strategies/good/state.json', 'w')); rounds(2)"
BACK = FLAT + "; json.dump({'symbol': 'BTCUSDT', 'position': 1}, open('strategies/good/state.json', 'w')); rounds(2)"
for restart in (True, False):
    for own in (0, 300):
        who = f"{'restarted' if restart else 'same process'}, the user's own {own}"
        got = missed([1], own, restart=restart)
        check(got[:3] == ([], own + 100, {"BTCUSDT": 100.0}) and "讀不懂" in str(got[3]), f"⑤ entry not in the log ({who}): not bought again, in the book", got)
        got = missed([1], own, restart=restart, start=FLAT)
        check(got[:3] == ([-100.0], own, {}), f"⑤ … its exit sells the bot's part only ({who})", got)
        got = missed([1, 0], own, restart=restart)
        check(got[:3] == ([], own, {}) and "讀不懂" in str(got[3]), f"⑤ exit not in the log ({who}): not sold again, off the book", got)
        got = missed([1, 0], own, restart=restart, start=BACK)
        check(got[:3] == ([100.0], own + 100, {"BTCUSDT": 100.0}), f"⑤ … the next signal is bought in full ({who})", got)
got = missed([1], 300, cut=110)
check(got[:3] == ([], 400, {"BTCUSDT": 100.0}), "⑤ the line still names its symbol: the same", got)
for steps, own, book in (([1], 300, 100.0), ([1, 0], 300, None)):
    got = missed(steps, own, wired=True)
    check(got[:3] == ([], own + (book or 0), {"BTCUSDT": book} if book else {}), f"⑤ {steps} through the real exchange read (value × mark, a dashed symbol): the same", got)
# the account answers "no position" by mistake while it is stopped
got = missed([1], 0, find="v = acct(); move(-v); rounds(2, 20); move(v); rounds(2, 60)")
check(got[:3] == ([], 100, {"BTCUSDT": 100.0}), "⑤ two empty reads by mistake as the line is found: the entry is not taken for never filled", got)
# …with the user's own 300, and the exit missed: the empty read fits nothing, and is no answer either (audit B2)
got = missed([1, 0], 300, find="v = acct(); move(-v); rounds(1, 60); move(v); rounds(2, 60)")
check(got[:3] == ([], 300, {}), "⑤ one empty read by mistake as the line is found: the exit is still found, the user's lots stay", got)
# pressed at once: nothing is said before two reads
got = missed([1, 0], 300, find="rounds(1, 60)", start="rounds(1, 1)")
check(got[:3] == ([], 300, {"BTCUSDT": 100.0}), "⑤ 啟動下單 at once after the stop: the first round only reads", got)
# a full disk while the book is put right (audit A1)
FULL = "seed = pf._save_ledger_seed\ndef full(*a, **k): raise OSError(28, 'full')\npf._save_ledger_seed = full; rounds(20, 60)"
got = missed([1, 0], 300, start=FULL)
check(got[:3] == ([], 300, {"BTCUSDT": 100.0}), "⑤ the book refuses the write: its exit is not sent a second time", got)
got = missed([1, 0], 300, start=FULL + "; pf._save_ledger_seed = seed; rounds(2, 60)")
check(got[:3] == ([], 300, {}), "⑤ … and is put right once it can be written", got)
# the machine was off for a night: what the account held before is no longer known (audit: a time on it)
got = missed([1], 300, find="later(8 * 3600); rounds(2, 60)")
check(got[:3] == ([], 400, {}), "⑤ noted 8 hours ago: not used, no entry", got)
got = missed([1], 300, find="later(3600); rounds(2, 60)")
check(got[:3] == ([], 400, {"BTCUSDT": 100.0}), "⑤ … an hour ago: used", got)
# the user's own known, the line's order not what moved the account: lots gone are the bot's (Wei 12-23; audit B3)
got = missed([1], 300, pause="move(-160)", start="rounds(4, 10)", find="move(-160); rounds(3, 60); move(160)")
check(got[:3] in (([100.0], 340, {"BTCUSDT": 100.0}),), "⑤ the user closed 160 while it was stopped, the bot's 100 among them: bought once", got)

# ── ⑤b a fill the disk refused leaves no line (audit A3): the same ──
for steps, own, book in (([1], 300, 100.0), ([1, 0], 300, None), ([1], 0, 100.0)):
    for where in ("0", "60"):
        got = missed(steps, own, refused=where)
        check(got[:3] == ([], own + (book or 0), {"BTCUSDT": book} if book else {}) and "write failed" in str(got[3]),
              f"⑤b {steps}, {where} characters written and taken back, the user's own {own}: nothing sent, the book follows the account", got)

# two strategies on one symbol
for steps, book, name in (([[1, 1]], 160.0, "both enter"), ([[1, 0], [1, 1]], 160.0, "the second enters"), ([[1, 1], [1, 0]], 100.0, "one exits, the other stays"),
                          ([[1, 1], [0, 0]], None, "both exit"), ([[1, 0], [-1, 0]], -100.0, "a flip")):
    got = missed(steps, 300, two=True)
    check(got[:3] == ([], 300 + (book or 0), {"BTCUSDT": book} if book else {}), f"⑤ two strategies, {name}: nothing sent, the book follows the account", got)
# the user traded while it was stopped
QUICK = "rounds(3, 10)"
got = missed([1], 300, pause="move(-100)", start="rounds(1, 10)")
check(got[:3] == ([], 300, {}), "⑤ the user closed those lots meanwhile: the first round after the start only reads", got)
got = missed([1], 300, pause="move(-100)", start=QUICK)
check(got[:3] == ([100.0], 400, {"BTCUSDT": 100.0}), "⑤ … read twice: they are gone, the signal is bought once", got)
got = missed([1], 300, pause="move(50)", start=QUICK)
check(got[:3] == ([], 450, {"BTCUSDT": 100.0}), "⑤ the user bought 50 more meanwhile: theirs, the bot has 100", got)
got = missed([1], 300, pause="json.dump({'symbol': 'BTCUSDT', 'position': 0}, open('strategies/good/state.json', 'w')); rounds(2)")
check(got[:3] == ([-100.0], 300, {}), "⑤ entry missed, the signal went out while stopped: the bot's 100 are sold after the start, not left behind", got)
got = missed([1, 0], 300, pause="move(100)", start=QUICK)
check(got[:3] == ([], 400, {}), "⑤ exit missed, the user bought as much back: the book looks right and is not — still off it", got)

# ── ⑥ whose it is cannot be told: no entry, said once, closes as before ──


def said(ws):
    """Its rows: of their own kind (the pages print them as they are, not as an order that failed), nothing sent for them,
    and no word that says everything of the bot's is closed."""
    rows_ = json.loads(w.raw(ws, "manager/order_errors.json") or b"[]")
    return [r["symbol"] for r in rows_ if "暫時不開新倉" in r["error"] and r.get("kind") == "book_unclear"
            and r.get("silent") is True and "平倉照送" not in r["error"] and r["error"].endswith("可能漏記一筆。")]


def left(ws):
    """The symbols told of as maybe left open after the exit: a P1 (no `silent`)."""
    return [r["symbol"] for r in json.loads(w.raw(ws, "manager/order_errors.json") or b"[]") if r.get("kind") == "position_left_open"
            and "silent" not in r and r["error"].startswith(r["symbol"] + " 的訊號出場了")]


got = missed([1], 300, keep=False, start="rounds(4)")
check(got[:3] == ([], 400, {}) and said(got[4]) == ["BTCUSDT"] and left(got[4]) == [], "⑥ nothing noted before the line (an update), the account holds more than the book: no entry, one row", (got, said(got[4])))
OUT = "json.dump({'symbol': 'BTCUSDT', 'position': 0}, open('strategies/good/state.json', 'w'))"
got = missed([1], 300, keep=False, start=f"rounds(4); {OUT}; rounds(6, 60)")
check(got[:3] == ([], 400, {}) and left(got[4]) == ["BTCUSDT"], "⑥ … the signal went out and the lots are still there: said once, nothing sold", (got, left(got[4])))
got = missed([1], 300, keep=False, start=f"rounds(4); move(-400); {OUT}; rounds(6, 60)")
check(got[:3] == ([], 0, {}) and left(got[4]) == [], "⑥ … nothing left on the account by then: not said", (got, left(got[4])))
got = missed([1], 300, keep=False, start=f"{OUT}; rounds(6, 60)")
check(left(got[4]) == [], "⑥ … out before any entry was held, the user's own not known: not said (they looked before the start)", (got, left(got[4])))
got = missed([1], 300, keep=False, start=BACK)
check(got[:3] == ([100.0], 500, {"BTCUSDT": 100.0}), "⑥ … the signal went out and came back: trades again", got)
FLIP = "rounds(4); json.dump({'symbol': 'BTCUSDT', 'position': -1}, open('strategies/good/state.json', 'w')); rounds(4)"
got = missed([1], 300, keep=False, start=FLIP)
check(got[:3] == ([-100.0], 300, {"BTCUSDT": -100.0}), "⑥ … the signal flips: the new side goes out once at its own size, the missed lots are no part of it", got)
got = missed([1], 300, keep=False, start=FLIP + "; json.dump({'symbol': 'BTCUSDT', 'position': 0}, open('strategies/good/state.json', 'w')); rounds(4)")
check(got[:3] == ([-100.0, 100.0], 400, {}), "⑥ … and its exit: as much as it opened, what was missed is still there", got)
got = missed([1], 300, keep=False, start="rounds(2); move(-400); rounds(2)")
check(got[:3] == ([100.0], 100, {"BTCUSDT": 100.0}), "⑥ … or the user closed it all: bought", got)
ws = w.make(accounts=ONE)
w.put(ws, "acct_binance.json", 300)
w.run(ws, None, "rounds(2)")
os.remove(os.path.join(ws, "state/book_check.json"))
log(ws, HALF)
w.rounds(ws, None, 1)
r = w.run(ws, None, "resume()\nrounds(2)\n" + BACK.split("; ", 1)[1])
check(r["sent"] == [-100.0, 100.0] and r["acct"] == 400 and said(ws) == left(ws) == [], "⑥ a book that is right: its exit and the next entry go out, nothing said", (r, said(ws), left(ws)))
ws = w.make(accounts=ONE)
w.put(ws, "acct_binance.json", 300)
w.run(ws, None, "rounds(2)")
log(ws, '{"ts": "2026-12-23T00:00:00", "action": "BUY", "symbol": "ETHUSDT", "signed')
w.run(ws, None, "rounds(1); move(70)")
r = w.run(ws, None, "resume()\nrounds(2)")
check(r["sent"] == [] and r["book"] == {"BTCUSDT": 100.0}, "⑥ the line names another symbol: this one's book is left as it is", r)
# a line that names nothing, not of the round's own order (another process wrote it): the account no longer adds up
ws = w.make(accounts=ONE)
w.put(ws, "acct_binance.json", 300)
w.run(ws, None, "rounds(3)")
w.put(ws, "manager/portfolio_config.json", {"amounts": {"good": 200}, "exchanges": {"good": "binance"}, "asset_specs": {}})
w.run(ws, None, "move(80)\nopen('manager/orders.jsonl', 'ab').write(b'\\0' * 40)\nrounds(1)")
r = w.run(ws, None, "resume()\nrounds(3, 10)")
check(r["sent"] == [] and said(ws) == ["BTCUSDT"], "⑥ a line of zeros, 80 more on the account than before: no entry, one row", (r, said(ws)))
r = w.run(ws, None, f"{OUT}; rounds(6, 60)")
check(r["sent"] == [-100.0] and r["acct"] == 380 and left(ws) == ["BTCUSDT"], "⑥ … its exit closes the book's 100, the 80 stay: said once", (r, left(ws)))
# the signal went out while it was stopped, before anything was held: the user's own is known, so what is left over is too
ws = w.make(accounts=ONE)
w.put(ws, "acct_binance.json", 300)
w.run(ws, None, "rounds(3)")
w.run(ws, None, f"move(80)\nopen('manager/orders.jsonl', 'ab').write(b'\\0' * 40)\nrounds(1); {OUT}; rounds(2)")
r = w.run(ws, None, "resume()\nrounds(6, 60)")
check(r["sent"] == [-100.0] and r["acct"] == 380 and left(ws) == ["BTCUSDT"], "⑥ … out while it was stopped: the same", (r, left(ws)))
# …the user's own is known and the account now holds less than theirs and the book: what is gone is the bot's (audit B3)
ZEROS = "open('manager/orders.jsonl', 'ab').write(b'\\0' * 40)\nmove(-160)\nrounds(3, 60)"
ws = w.make(accounts=ONE)
w.put(ws, "acct_binance.json", 300)
w.run(ws, None, "rounds(3)\n" + ZEROS)
r = w.run(ws, None, f"resume()\n{OUT}; rounds(4, 10)")
check(r["sent"] == [] and r["acct"] == 240 and r["book"] == {}, "⑥ the user closed 160 while it was stopped, then the exit: the user's 240 stay", r)
# the price moved 10% before the start: the whole order is in the book at what it cost, no order for the difference (audit B8)
UP = "real = positions\npositions = rounds.__globals__['positions'] = lambda: {k: dict(v, size=v['size'] * 1.1) for k, v in real().items()}\n"
got = missed([1], 0, find=UP + "rounds(3, 60)", restart=False)
check(got[:3] == ([], 100, {"BTCUSDT": 100.0}), "⑤ the price 10% up by then: the book has what the order cost", got)
# state/book_check.json broken between the stop and the start: the stop's own record says asked, not put right (audit B6)
got = missed([1], 300, pause="open('state/book_check.json', 'w').write('{')", start="rounds(4, 10)")
check(got[:3] == ([], 400, {}) and said(got[4]) == ["BTCUSDT"], "⑤ book_check.json broken before the start: not bought again, one row", (got, said(got[4])))
# …there and not to be read: no reason to stop closes (audit B7)
ws = w.make(accounts=ONE)
w.run(ws, None, "rounds(2)")
os.chmod(os.path.join(ws, "state/book_check.json"), 0)
r = w.run(ws, None, f"{OUT}; result = rounds(2)")
check(r["sent"] == [-100.0] and r["result"] == [None, None], "⑤ book_check.json cannot be read: the exit goes out", r)
# a fill another process of the account could not write is picked up from the file
ws = w.make(accounts=ONE)
r = w.run(ws, None, "rounds(2); f = 'state/book_check.json'; d = json.load(open(f)); d['rows']['ETHUSDT'] = pf._new_check_row('ETHUSDT', -5.0)\n"
          "json.dump(d, open(f + '.x', 'w')); os.replace(f + '.x', f); result = sorted(pf._load_book_check()['rows'])")
check(r["result"] == ["ETHUSDT"], "⑤b a row 全部平倉 or close_symbol added while the reconciler runs: taken in", r)
for lang, word, held in (("cn", "读不懂", "可能漏记一笔。"), ("en", "can't be read", "a fill may be missing.")):
    ws = w.make(accounts=ONE)
    w.put(ws, "state/reply_lang", lang)
    w.put(ws, "acct_binance.json", 300)
    log(ws, HALF)
    check(word in str(w.rounds(ws, None, 1)["halt"]), f"② {lang}: it stops there too", lang)
    w.run(ws, None, "resume(); rounds(4)")
    errors = [r["error"] for r in json.loads(w.raw(ws, "manager/order_errors.json") or b"[]") if r.get("kind") == "book_unclear"]
    check(len(errors) == 1 and errors[0].endswith(held), f"⑥ {lang}: the held entry's row is whole (the file keeps 200 characters)", errors)

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
