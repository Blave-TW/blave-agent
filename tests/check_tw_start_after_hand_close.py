"""Trading is paused, the user closes the bot's lots at the broker by hand, starts trading again, and the signal is out too: the first
close after a start waits for an account read begun since (manager/reconciler._start_close_held), or it would go by a read that still
shows the bot's lots and sell the user's own. All four TW brokers, on the main loop and read cadence of tests/_flatten_tw_parked_book.py
(REAL): the bot holds 5 lots. Self-contained, no network."""
import os
import runpy
import sys

g = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_flatten_tw_parked_book.py"), init_globals={"ONLY": None})
play, check, REAL, failed = g["play"], g["check"], g["REAL"], g["failed"]
START = """
from datetime import datetime, timezone
guard._now = lambda: datetime.fromtimestamp(T[0], timezone.utc).isoformat()
def pause(s, hand, seen_after, before):   # paused `s` seconds in; closed by hand `before` seconds before the start, on the account `seen_after` later
    guard.trip_halt("user request", "web", **({"account": name} if name != vid else {})); real(s)
    late.append((T[0] + seen_after, hand)); real(before)
def go(goal):
    global went
    guard.clear_halt("web", **({"account": name} if name != vid else {})); loop["force"] = True; target[0] = goal; went = T[0]; sent_at.clear()
sent_at, send1 = [], O.place_futures_market_order
def send2(*a, **k):
    sent_at.append(int(T[0] - went)); return send1(*a, **k)
O.place_futures_market_order = send2
real(1000)
"""
SAY = "print(json.dumps([sent, sent_at, held(), acct(), low[0], guard.halted()]))"
for vid in ("sinopac", "capital", "president", "fubon"):
    run = lambda body, lots=10, **k: play(vid, REAL + START + body, lots, **k)[1]  # noqa: E731
    bad = []
    for s, seen_after, before in ((5, 0, 5), (30, 10, 1), (30, 0, 250), (200, 10, 5)):
        got = run(f"pause({s}, -5, {seen_after}, {before}); go(0); real(600); " + SAY)
        bad += [] if got == [[], [], 0.0, 5.0, 5.0, False] else [(s, seen_after, before, got)]
    check(not bad, f"{vid}:停著時自己平掉 5 口再啟動、訊號也要平:等啟動後的讀取,不再平,用戶的 5 口還在", bad)
    got = run("pause(30, -5, 10, 1); go(0); real(1500); " + SAY, 5)
    check(got == [[], [], 0.0, 0.0, 0.0, False], f"{vid}:…用戶自己沒有部位:不會變成反向", got)
    got = run("pause(30, -2, 0, 5); go(0); real(600); " + SAY)
    check(isinstance(got, list) and [got[0], *got[2:]] == [[-3], 0.0, 5.0, 5.0, False], f"{vid}:…只自己平 2 口:只送剩下的 3 口", got)
    got = run("pause(30, -5, 10, 1); go(0); real(600); " + SAY, added=True)
    check(got == [[], [], 0.0, 5.0, 5.0, False], f"{vid}:…停的是一個帳戶、只啟動它:一樣", got)
    got = run("pause(30, 0, 0, 5); go(0); real(600); " + SAY)
    check(isinstance(got, list) and got[0] == [-5] and 20 <= got[1][0] <= 100 and got[2:] == [0.0, 5.0, 5.0, False], f"{vid}:沒有自己平:啟動後 100 秒內照平", got)
    got = run("pause(30, 0, 0, 5); go(8); real(20); " + SAY)
    check(isinstance(got, list) and got[0] == [3] and got[1][0] <= 10, f"{vid}:進場不等", got)
    got = run("pause(30, 0, 0, 5); worker = lambda: None; go(0); real(600); " + SAY)
    check(isinstance(got, list) and got[0] == [-5] and 180 <= got[1][0] <= 190, f"{vid}:讀取一直沒來:最多等 3 分鐘就照手上的讀取平,停損不會一直卡住", got)
    got = run("pause(30, 0, 0, 5); go(5); real(700); target[0] = 0; at = T[0]; real(60); print(json.dumps([sent, sent_at[0] - int(at - went)]))")
    check(isinstance(got, list) and got[0] == [-5] and got[1] <= 10, f"{vid}:啟動很久以後、已經讀過新的:平倉不等", got)
    # the signal is still in at the start and goes out later, with no read since if nobody asked for one (永豐 past 700 and 900 queries)
    LATE = "print(json.dumps([sent, [t - at for t in sent_at], low[0], guard.halted()]))"
    bad = []
    for used in (0, 750, 920) if vid == "sinopac" else (0,):
        for before in (5, 250):
            for after in (100, 175, 185, 400, 1200):
                late = f"used[0] = {used}; pause(30, %d, 0, {before}); go(5); real({after}); target[0] = 0; at = int(T[0] - went); real(600); " + LATE
                got = run(late % -5)   # the signal still in may buy them back first: then it is those that go
                bad += [] if isinstance(got, list) and sum(got[0]) == 0 and got[2:] == [5.0, False] else [(used, before, after, got)]
                got = run(late % 0)
                bad += [] if isinstance(got, list) and got[0] == [-5] and got[1][0] <= 100 and got[2:] == [5.0, False] else [(used, before, after, "not closed", got)]
    check(not bad, f"{vid}:停著時自己平掉、啟動時訊號還在、100 到 1200 秒後才出場:用戶的 5 口還在;沒自己平的 100 秒內平掉", bad)
    # the 3 minutes are this close's own: from the round it was first held, not from the start, nor from a close before it
    NONE = "worker = lambda: None; pause(30, 0, 0, 5); go(5); real(400); target[0] = 0; at = int(T[0] - went); "
    got = run(NONE + "real(300); " + LATE)
    check(isinstance(got, list) and got[0] == [-5] and 180 <= got[1][0] <= 195, f"{vid}:啟動 400 秒後才出場、讀取一直沒來:從這時起算 3 分鐘", got)
    got = run(NONE + "real(150); target[0] = 5; real(20); target[0] = 0; at = int(T[0] - went); real(300); " + LATE)
    check(isinstance(got, list) and got[0] == [-5] and 180 <= got[1][0] <= 195, f"{vid}:…等的時候訊號回來、之後又出場:重新起算 3 分鐘", got)
    # a skipped round (its read failed) takes the wake with it: the heartbeat is next, and the close goes then
    got = run(NONE + "claimed = claim\ndef claim():\n    if not 40 < T[0] - went - at < 170: return claimed()\n    rec._round_no += 1; return False\n"
              "real(700); " + LATE)
    check(isinstance(got, list) and got[0] == [-5] and 180 <= got[1][0] <= 350, f"{vid}:…中間有一輪沒跑完:不重新起算,下一輪跑得完就平", got)
    # a read that lands while the round is on is not what the round goes by: get_positions keeps when its own began
    got = run("pause(30, 0, 0, 5); go(0); old = read['at']; T[0] += 60\n"
              "rec._hand_wired_routed = lambda *a, **k: vid\n"
              "rec._hand_wired_impl = lambda v: (lambda **k: read.update(at=T[0]) or {}, None)\n"
              "place = lambda: bool(getattr(rec, f'_{vid}_place_order')('TMF', -5.0, reduce_only=True))\n"
              "rec.get_positions(); a = [rec._round_began == old, place(), list(sent)]\n"
              "rec.get_positions(); print(json.dumps([a, rec._round_began == T[0], place(), sent]))")
    check(got == [[True, False, []], True, True, [-5]], f"{vid}:讀到一半才換新的讀取:這一輪還是等,下一輪照平", got)
    # 全部平倉 closed nothing, then closed by hand: two reads show it gone, and past 900 queries 永豐 has none that nobody asks for
    # with `close`. `cost`: 0 or 5 lots closed, the reads of the 20 minutes after the start
    bad, cost = [], {}
    for before in (0, 750, 920) if vid == "sinopac" else (0,):
        for added in (False, True):
            for wait in (5, 60):
                for hand in (-5, 0):
                    got = failed(vid, REAL + START + f"used[0] = {before}; late.append((T[0], {hand})); real({wait}); go(0); n = used[0]; real(1200); "
                                 "print(json.dumps([sent, held(), acct(), low[0], guard.halted(), used[0] - n]))", added=added)[1]
                    cost[before, added, wait, hand] = got[-1]
                    bad += [] if got[:5] == [[] if hand else [-5], 0.0, 5.0, 5.0, False] else [(before, added, wait, hand, got)]
    check(not bad, f"{vid}:全部平倉沒平成、自己平掉 5 口再啟動、訊號也要平:不再平,用戶的 5 口還在;沒自己平的照平", bad)
    if vid == "sinopac":
        got = failed(vid, REAL + START + "used[0] = 920; late.append((T[0], -2)); real(5); go(0); late.append((T[0] + 15, -3)); n = used[0]; real(1200); "
                     "print(json.dumps([sent, held(), acct(), low[0], guard.halted(), used[0] - n]))")[1]
        cost[920, "two goes"] = got[-1]
        check(got[:5] == [[], 0.0, 5.0, 5.0, False], "sinopac:…今天查滿 900 次、啟動前後分兩次平掉 2 口與 3 口:多的那 3 口再讀一次,不再平", got)
        got = run("asked = []\ndef older(): asked.append(1)\nO._request_snapshot_refresh = older; p._kick_again(name, close=True); p._kick_again(name); print(json.dumps(asked))")
        check(got == [1, 1], "sinopac:更新時留下的舊 order_sinopac 不認得 close:照舊要一次讀取,不是不要", got)
        most = max(n for k, n in cost.items() if k[0] == 920)
        check(most <= 3, "sinopac:…今天查滿 900 次:整件事最多多查 3 次", cost)
    if vid == "sinopac":
        got = run("used[0] = 920; ask0 = O._request_snapshot_refresh\ndef slow(close=False): ask0(close); read['due'] = T[0] + 12\nO._request_snapshot_refresh = slow\n"
                  "pause(30, 0, 0, 5); go(5); real(1200); target[0] = 0; at = int(T[0] - went); real(300); " + LATE)
        check(isinstance(got, list) and got[0] == [-5] and got[1][0] <= 40, "sinopac:啟動很久以後才出場、要的讀取晚十幾秒才到:到了就平,不等滿 3 分鐘", got)
        bad = []
        for seen_after, before, after in ((10, 5, 3), (10, 20, 10), (0, 40, 3), (10, 1, 60)):   # closed about midnight, started after it
            got = run(f"used[0] = 999; mid[0] = T[0] + 200; real(60); pause(100, -5, {seen_after}, {before}); real(max(0, mid[0] - T[0]) + {after} // 5 * 5); go(0); real(600); " + SAY)
            bad += [] if got == [[], [], 0.0, 5.0, 5.0, False] else [(seen_after, before, after, got)]
        check(not bad, "sinopac:…今天查滿 1,000 次、停著跨過 0 點才啟動:一樣不再平", bad)
        # the park file stops reading after a close with no result, on a day whose 1,000 queries are used up: what is only in memory waits
        # past midnight as a parked one does (reconciler._quota_unread)
        bad = []
        for shown in (1790, 1805, 1815, None):
            got = play(vid, REAL + "target[0] = 0; odd.append([-5, 0, None]); spoil[0] = True; used[0] = 999; mid[0] = t0 + 1800; "
                       + (f"late.append((t0 + {shown}, -5)); " if shown else "") + "real(2700); print(json.dumps([sent, acct(), low[0]]))", 10)[1]
            bad += [] if got == ([[-5], 5.0, 5.0] if shown else [[-5, -5], 5.0, 5.0]) else [(shown, got)]
        check(not bad, "sinopac:平倉沒結果、停放檔又讀不到、今天查滿 1,000 次:0 點前後才看到他平掉的不再送;沒有平的 0 點後照送", bad)

import ast  # noqa: E402
tree = ast.parse(open(os.path.join(g["ROOT"], "manager", "reconciler.py"), encoding="utf-8").read())
after = [ast.unparse(b) for t in ast.walk(tree) if isinstance(t, ast.Try) for a, b in zip(t.body, t.body[1:]) if ast.unparse(a).startswith("orders = reconcile(")]
check(after == ["_start_waits_over()"], "主迴圈:一輪跑完才收掉不再要平的等待,跳過的那輪不收", after)
fails = check.__globals__["fails"]
print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
