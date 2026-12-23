"""A half line at the end of manager/orders.jsonl never takes the next fill with it (spec sec14-4-ledger §二). No network.

A write cut in the middle (disk full, power cut, a killed process) left a tail without its newline; the next fill was
glued to it, read as neither, and the reconciler bought it again (100 → 200) with nothing said.
  ① the append: a tail is ended first; a write that fails halfway is taken back, HALT as before
  ② a line that cannot be read, since this account's baseline: HALT once, said why; 啟動下單 is the answer, kept over a restart
  ③ not this book's, or from before its baseline: nothing
  ④ never over a HALT already on; a line still being written by another process is not a bad one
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

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
