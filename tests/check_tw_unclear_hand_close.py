"""A symbol whose lots cannot be told apart (lib/portfolio._not_told_apart: ordered before the update with the user's own beside it,
or another program bought it today) at the four TW brokers: what goes while trading is paused, or before the first read after a start,
is what the user closed, and comes off the book as anywhere else. Not paused: the book stays and the user is told, as before. The bot
holds 5 lots, the user 5, on the main loop and read cadence of tests/_flatten_tw_parked_book.py (REAL). Self-contained, no network.
One broker: check_tw_unclear_hand_close.py <broker>"""
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
g = runpy.run_path(os.path.join(HERE, "_flatten_tw_parked_book.py"), init_globals={"ONLY": None})
play, check, REAL = g["play"], g["check"], g["REAL"]
NAME = {"sinopac": "TMF", "president": "TMF", "fubon": "TMF", "capital": "TM0000"}   # what each order lib logs
SETUP = """
import os
from datetime import datetime, timezone
guard._now = lambda: datetime.fromtimestamp(T[0], timezone.utc).isoformat()
mine = {"account": name} if name != vid else {}
def pause(): guard.trip_halt("user request", "web", **mine)
def start(goal, **k):
    T[0] += 1   # never the very instant of a read
    guard.clear_halt("web", **(k or mine)); loop["force"] = True; target[0] = goal
def close(n, after=0): late.append((T[0] + after, -n))
def other(n):   # another program of the user's buys `n` through the order lib today
    guard._note_side_order({"symbol": RAW, "intent": "entry"}); late.append((T[0], n))
def rows(kind): return len([r for r in json.load(open("manager/order_errors.json")) if r.get("kind") == kind]) if os.path.exists("manager/order_errors.json") else 0
def end(): print(json.dumps([sent, held(), acct(), rows("ledger_short_unsure"), guard.halted()]))
"""
OLD = """os.makedirs("state", exist_ok=True)
with open(guard.AUDIT_PATH, "a") as f: f.write(json.dumps({"ts": "2026-11-20T00:00:00+00:00", "event": "order_attempt", "symbol": RAW, "intent": "entry"}) + "\\n")
real(1000)
"""
# {what the symbol went through: (before, what another program holds there)}
WAS = {"更新前下過單": (OLD, 0), "別的程式今天買過 3 口": ("real(1000); other(3); real(1000)\n", 3), "正常比對過": ("real(1000)\n", 0)}
for vid in sys.argv[1:] or ("sinopac", "capital", "president", "fubon"):
    for was, (before, more) in WAS.items():
        for added in (False, True):
            who = f"{vid}{'(加開的帳戶)' if added else ''}:{was},"
            run = lambda body: play(vid, REAL + SETUP + f"RAW = {NAME[vid]!r}\n" + before + body + "\nend()", 10, added=added)[1]  # noqa: E731
            left = 5.0 + more
            got = run("pause(); real(30); close(5); real(5); start(0); real(1200)")
            check(got == [[], 0.0, left, 0, False], who + "停著時自己平掉 5 口、啟動後訊號要平:不再平", got)
            got = run("pause(); real(30); close(5); real(1200); a = held(); start(0); real(600); sent.append(a)")
            check(got == [[0.0], 0.0, left, 0, False], who + "…停久一點:停著時就從帳本扣掉", got)
            got = run("pause(); real(30); close(2); real(5); start(0); real(1200)")
            check(got == [[-3], 0.0, left, 0, False], who + "停著時只平 2 口:只送剩下的 3 口", got)
            got = run("pause(); real(30); start(0); close(5, 5); real(1200)")
            check(got == [[], 0.0, left, 0, False], who + "一啟動就自己平掉、還沒有新的讀取:不再平", got)
            got = run("pause(); real(30); start(0); real(1200)")
            check(got == [[-5], 0.0, left, 0, False], who + "停過、沒有自己平:照平", got)
            # not paused, or a start long read past: as before this rule. 群益's own orders from before the update are not held against it
            told = was != "正常比對過" and not (vid == "capital" and was == "更新前下過單")
            got = run("pause(); real(30); start(5); real(1000); close(5); real(1000); target[0] = 0; real(600)")
            check(got == ([[-5], 0.0, left - 5, 1, False] if told else [[5, -5], 0.0, left, 0, False]),
                  who + ("沒暫停就平掉:帳本不動、通知一次" if told else "沒暫停就平掉:從帳本扣掉"), got)
            if not added:
                continue
            got = run("guard.clear_halt('web', account='binance__a9'); close(5); real(1000); target[0] = 0; real(600)")
            check(got == ([[-5], 0.0, left - 5, 1, False] if told else [[5, -5], 0.0, left, 0, False]), who + "啟動的是別的帳戶:不算", got)
            got = run("open(guard.HALT_PATH, 'w').write('{}'); real(30); a = guard.halted(); close(5); real(5); start(0, account=None); real(1200); sent.append(a)")
            check(got == [[True], 0.0, left, 0, False], who + "停的、啟動的是整台:一樣不再平", got)

# 群益's own names of what another program bought: one it does not know had the book lose what that program closed
if not sys.argv[1:] or "capital" in sys.argv[1:]:
    got = play("capital", REAL + SETUP + "print(json.dumps([p._plain_symbol(x, 'capital') for x in ('TX00', 'MTX00', 'TM0000', 'TM2701', 'TX00001')]))", 10)[1]
    check(got == ["TXF", "MXF", "TMF", "TMF", "TX00001"], "capital:下單用的近月代號認得出是哪個商品", got)
    got = play("capital", REAL + SETUP + "RAW = 'TM0000'\nreal(1000); other(3); real(1000); close(3); real(1000); end()", 10)[1]
    check(got == [[], 5.0, 10.0, 1, False], "capital:別的程式買 3 口、自己平掉:帳本不動、不多買,通知一次", got)
    # when trading was last started: read back over blocks, no further than asked
    got = play("capital", REAL + SETUP + """
iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()
def log(*rows, pad=0):
    with open(guard.AUDIT_PATH, "w") as f:
        for t, more in rows: f.write(json.dumps({"ts": iso(t), "event": "halt_cleared", **more}) + "\\n")
        for i in range(pad): f.write(json.dumps({"ts": iso(500), "event": "x", "text": "y" * 300}) + "\\n")
        f.write('{"ts": "20')
out = []
for rows, pad, at in (([(100, {})], 0, 50), ([(100, {})], 0, 150), ([(100, {})], 3000, 50), ([(100, {})], 3000, 150), ([(100, {"scope": "s"})], 0, 50),
                      ([(100, {"account": "capital__a9"})], 0, 50), ([(100, {"source": "account_promoted"})], 0, 50), ([(100, {}), (200, {"scope": "s"})], 0, 50)):
    log(*rows, pad=pad); out.append(p._started_since(at))
os.remove(guard.AUDIT_PATH); out.append(p._started_since(0)); os.makedirs(guard.AUDIT_PATH); out.append(p._started_since(0)); print(json.dumps(out))""", 10)[1]
    check(got == [True, False, True, False, False, False, False, True, False, False], "capital:最近一次啟動:不管後面寫了多少紀錄都找得到,別的帳戶、只恢復某支策略的不算;沒有紀錄檔、讀不到都當成沒啟動", got)
fails = check.__globals__["fails"]
print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
