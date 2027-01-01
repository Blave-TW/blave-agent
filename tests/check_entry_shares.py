"""Whose a position is soon after an entry, and when 全部平倉 is pressed before a change was read
(lib/portfolio._note_entries, follow_account, lost_at_close; manager/flatten._look_again, _still_there).

The world, the fake Binance and the round helpers are check_book_follows_account's; here the book's own timestamps are on the
fake clock too, as the waits after a fill are counted from them. No network."""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import warnings  # noqa: E402
warnings.filterwarnings("ignore", category=DeprecationWarning)
exec(open(os.path.join(HERE, "check_book_follows_account.py"), encoding="utf-8").read().split("\ngot = run(", 1)[0].split('"""', 2)[2])
from _flatten_world import errs, left, sent  # noqa: E402

HEAD += '''
class Clock(p.datetime):
    @classmethod
    def utcnow(cls): return cls.utcfromtimestamp(T[0])
p.datetime = Clock
LOG, one_round, logged = "manager/orders.jsonl", rounds, [None]
def rounds(n, dt=70):   # a fill is booked at the round's time
    for _ in range(n):
        one_round(1, dt)
        if os.path.exists(LOG) and os.path.getsize(LOG) != logged[0]:
            logged[0] = os.path.getsize(LOG); os.utime(LOG, (T[0], T[0]))
stale, true_read = [None], A.get_positions
def lagging(env, **k):   # the exchange still shows an older size
    return [{**r, "size": r["size"] if stale[0] is None else stale[0]} for r in true_read(env, **k)]
A.get_positions = lagging
unsure = lambda: [r['side'] for r in load('manager/order_errors.json', []) if r.get('kind') == 'ledger_short_unsure']
noted = lambda: (load('state/book_check.json') or {}).get('entry')
def enter():
    rounds(3); sig(0.0); rounds(2); sig(1.0); rounds(1)
'''
ENTER_S = 420   # what enter() takes on the fake clock


def flat_world(**kw):
    """Its baseline is old enough for the clock to start in the past."""
    ws, old = world(**kw), (datetime.utcnow() - timedelta(days=2)).isoformat()
    seed = get(ws, "manager/ledger_seed.json")
    seed["seeded_at"] = old
    for r in seed["symbols"].values():
        r["ts"] = old
    put(ws, "manager/ledger_seed.json", seed)
    return ws


def play(body, ws=None, env=None, **kw):
    return run(body + OUT, ws or flat_world(**kw), env)


# ── after an entry: one read that agrees is enough ──
for user, end in ((8.0, [8.0, 0.0]), (5.0, [5.0, 0.0]), (3.0, [3.0, 0.0])):
    got = play("enter(); a = now()[1:]; rounds(1, 11); b = noted(); move(-5); rounds(3); c = now()[1:]; sig(0.0); rounds(3); out = [a, b, c, acct(), unsure(), len(said())]", user=user)
    check(got == [[user + 5, 5.0], {}, end, user, [], 1], f"進場 11 秒後對上、之後少 5(用戶自己有 {user:g}):帳本扣到 0,出場不再送", got)
got = play("enter(); rounds(1, 11); guard.trip_halt('x', 'web'); move(-5); rounds(3); out = [now()[1:], unsure(), len(said())]")
check(got == [[5.0, 0.0], [], 1], "…暫停著也一樣", got)
got = play("enter(); rounds(1, 11); move(-2); rounds(3); a = now()[1:]; sig(0.0); rounds(2); out = [a, now()]")
check(isinstance(got, list) and got[0] == [8.0, 3.0] and got[1][0][-1] == -3.0 and got[1][1:] == [5.0, 0.0], "…只少 2:扣 2,出場平剩下的 3", got)
got = play("rounds(3); sig(2.0); rounds(1); a = now()[1:]; rounds(1, 11); move(-4); rounds(3); out = [a, now()[1:], len(said())]")
check(got == [[15.0, 10.0], [11.0, 6.0], 1], "加碼後少 4:從帳本扣 4", got)
got = play("rounds(3); sig(2.0); rounds(1); rounds(1, 11); sig(1.0); rounds(1); move(-5); rounds(3); out = [now()[1:], len(said())]")
check(got == [[5.0, 0.0], 1], "減碼後再少 5:帳本扣到 0", got)
got = play("enter(); out = [kicks[-1], noted()['BTCUSDT']['own']]")
check(got == [11, 5.0], "進場那一輪:記下用戶有多少,11 秒後再讀一次", got)

# ── what it had to be read twice for ──
got = play("enter(); move(-5); rounds(1, 11); a = [unsure(), held()]; rounds(1, 61); rounds(6); out = [a, held(), unsure(), said(), noted()]")
check(got == [[[], 5.0], 5.0, ["long"], [], {}], "還沒讀過就少 5:帳本不改,讀到兩次才說、只說一次", got)
got = play("enter(); move(-5); rounds(3, 20); a = unsure(); rounds(2, 20); out = [a, unsure(), held()]")
check(got == [[], ["long"], 5.0], "…兩次要隔滿 60 秒", got)
got = play("enter(); stale[0] = acct() - 5; rounds(1, 11); stale[0] = None; rounds(1, 61); a = unsure() + said(); move(-5); rounds(3); out = [a, now()[1:], unsure(), len(said())]")
check(got == [[], [5.0, 0.0], [], 1], "第一次讀到舊的、第二次對上:不說;之後少的照扣", got)
got = play("enter(); move(-5); rounds(1, 11); rounds(4, 61); out = [now()[1:], unsure(), len(said())]", user=3.0)
check(got == [[3.0, 3.0], [], 1], "帳戶比帳本少:只走原本的規則,只說「紀錄扣掉」那一則", got)
got = play("enter(); move(3); rounds(1, 11); rounds(3, 61); a = [held(), unsure(), said(), noted()]; move(-3); rounds(3); out = [a, held(), len(said())]")
check(got == [[5.0, [], [], {}], 2.0, 1], "用戶同時加碼:不說「變少」,之後照原本的規則認", got)
got = play("enter(); move(-5); rounds(1, 11); sig(2.0); rounds(1, 30); a = now()[1:]; rounds(1, 11); rounds(1, 40); b = unsure(); rounds(1, 30); out = [a, b, unsure(), held()]")
check(got == [[10.0, 10.0], [], ["long"], 10.0], "兩次讀數之間又進場:從新的那一筆重算", got)
got = play("rounds(3); sig(1.2); rounds(1); a = now()[1:]; move(-5); rounds(1, 11); rounds(1, 61); b = now()[1:] + [unsure()]; rounds(5); out = [a, b, now()[1:], unsure(), [r[:2] for r in said()]]")
check(got == [[11.0, 6.0], [6.0, 2.0, []], [6.0, 2.0], [], [[4.0, 2.0]]], "加碼 1、10 秒內少 5:剛加的只有 1,其餘 4 從帳本扣,說一次", got)
got = play("rounds(3); sig(1.2); rounds(1); move(-7); rounds(1, 11); rounds(5, 61); out = [now()[1:], unsure(), len(said())]")
check(got == [[4.0, 0.0], [], 2], "…少到比帳本還少:先扣 5,再兩次讀到還少,最後 1 也扣", got)
# (added, closed right after): the book then, the account after the exit, asked to look, told what came off. Only what went beyond the lots just added comes off
for (add, gone), want in {(1, 1): [6, 4, 1, 0], (1, 3): [4, 4, 0, 1], (1, 5): [2, 4, 0, 1], (1, 8): [0, 3, 0, 2],
                          (5, 1): [10, 4, 1, 0], (5, 3): [10, 2, 1, 0], (5, 5): [10, 0, 1, 0], (5, 8): [7, 0, 0, 1]}.items():
    for halted in (False, True):
        got = play(f"rounds(3); sig({1 + add / 5}); rounds(1); {'guard.trip_halt(chr(120), chr(119)); ' * halted}move(-{gone}); rounds(1, 11); rounds(5, 61); a = held(); {'guard.clear_halt(chr(119)); ' * halted}sig(0.0); rounds(3); "
                   "out = [a, acct(), len(unsure()), len(said())]")
        check(got == want, f"加碼 {add}、10 秒內{'暫停著' * halted}少 {gone}:超出剛加的才從帳本扣,帳本 {want[0]}", got)
# the same rule for an exit within _LEFT_READ_S of the add, running and paused: what went beyond the lots just added is left out of it, comes off the book, told once
for gone, first in ((3, [3, 1]), (5, [3, 3])):
    for halted in (False, True):
        got = play(f"rounds(3); sig(1.4); rounds(1); {'guard.trip_halt(chr(120), chr(119)); ' * halted}move(-{gone}); sig(0.0); rounds(1, 5); "
                   f"{'guard.clear_halt(chr(119)); rounds(1, 4); ' * halted}a = [acct(), held()]; rounds(4, 61); out = [a, acct(), held(), len(said()), len(unsure())]")
        check(got == [first, 3, 0, 1, 0], f"加碼 2、5 秒後出場、{'暫停著' * halted}少 {gone}:超出剛加的先不送、從帳本扣,說一次", got)
for user in (5.0, 2.0):
    got = play("rounds(3); sig(1.4); rounds(1); stale[0] = acct() - 2; sig(0.0); rounds(1, 5); out = [sent[-1], acct()]", user=user)
    check(got == [-7.0, user], f"剛加碼、還回報加碼前的量,這時出場(用戶 {user:g}):當輪全平", got)
got = play("enter(); stale[0] = acct() - 5; sig(0.0); rounds(1, 5); out = [sent[-1], acct()]", user=5.0)
check(got == [-5.0, 5.0], "剛進場、還回報舊的量,這時出場:當輪就平", got)
got = play("rounds(3); sig(0.0); rounds(2); stale[0] = 0.0; sig(1.0); rounds(1); stale[0] = None; rounds(1, 11); rounds(3, 61); out = [now()[1:], unsure(), said()]")
check(got == [[10.0, 5.0], [], []], "送單前讀成 0:對不上,不扣也不說", got)
got = play("rounds(3); move(-2); sig(0.0); rounds(4); a = now()[1:]; sig(1.0); rounds(1); rounds(1, 11); rounds(3); out = [a, now()[1:], unsure()]", user=5.0)
check(got == [[5.0, 0.0], [10.0, 5.0], []], "用戶先前平過、這次才進場:剛買的不扣", got)

# ── kept over a restart; a note that cannot be made does not stop an entry ──
ws = flat_world()
a = play("enter(); rounds(1, 11); out = held()", ws)
got = play("move(-5); rounds(3); out = [now()[1:], unsure()]", ws, {"LATER": "1000"})
check([a, got] == [5.0, [[5.0, 0.0], []]], "中間重開:記著的還在", [a, got])
got = play("real = getattr(p, '_note_entries', None)\ndef boom(*a): raise OSError('disk')\np._note_entries = boom; enter(); out = now()")
check(got == [[-5.0, 5.0], 10.0, 5.0], "記不下來:照樣進場、照樣入帳", got)

# ── not in slices, not where the other side is the user's ──
SLICED = '''
import lib.execute as E
real = p._note_entries
def in_slices(*a):
    was, E.resolve_execution = E.resolve_execution, lambda *x, **k: {"type": "twap"}
    try: return real(*a)
    finally: E.resolve_execution = was
p._note_entries = in_slices
'''
got = play(SLICED + "enter(); a = noted(); move(-5); rounds(1, 11); rounds(3, 61); out = [a, held(), unsure(), said()]")
check(got == [{}, 5.0, [], []], "分批的單不記:跟原本一樣,也不說", got)
got = play(SLICED + "rounds(3); sig(2.0); rounds(1); rounds(3); out = [held(), (load('state/book_check.json')['follow']['BTCUSDT'])['own']]")
check(got == [10.0, 5.0], "…用戶有多少不因為成交往上加", got)
HEDGE = "far = [4.0]; near = A.get_positions; A.get_positions = lambda env, **k: near(env, **k) + [{'symbol': 'BTCUSDT', 'side': 'short', 'size': far[0], 'mark_price': 100.0}]\n"
got = play(HEDGE + "enter(); a = noted()['BTCUSDT']['own']; rounds(1, 11); rounds(3, 61); out = [a, held(), unsure(), said()]", user=0.0)
check(got == [-4.0, 5.0, [], []], "用戶在另一邊有部位:帳本不動、不說", got)
got = play("rounds(3); a = len(kicks); move(3); rounds(1); b = len(kicks); rounds(6); out = [b - a, len(kicks) - a]")
check(got == [1, 1], "用戶自己加碼:只多讀一次,不會每輪都多", got)
got = play("rounds(8); out = [len(kicks), noted()]", user=0.0)
check(isinstance(got, list) and got[0] <= 1 and not got[1], "什麼都沒變:不多讀、不記", got)

UNIT = '''
w = {"entered": ["2026-12-28T00:00:00", False], "gross": 10.0}
b, n = {"side": "long", "qty": 5.0}, {"side": "long", "gross": 5.0, "own": 2.0}
own = lambda n=n, b=b, w=w: p._entry_own(n, b, w)
out = [own(), own(None), own(b=None), own(n={**n, "side": "short"}), own(n={**n, "gross": 10.0}), own(w={**w, "entered": ["2026-12-28T00:00:00", True]}),
       own(b={**b, "legacy": True}), own(b={**b, "netted": 1.0}), own(n={"side": "long", "gross": 5.0, "months": {"202701": 3}}, b={**b, "months": {"202701": 5.0}}),
       own(n={"side": "long", "gross": 5.0, "months": {"202702": 3}}, b={**b, "months": {"202701": 5.0}}),
       own(n={"side": "long", "gross": 5.0, "months": {}}, b={**b, "months": {"202701": 2.0, "202702": 3.0}})]
'''
got = play(UNIT)
check(got == [2.0, None, None, None, None, None, None, None, 3.0, 0.0, None], "哪些不作數:沒成交、換邊、分批、互抵、舊帳本、跨兩個月", got)

# ── 全部平倉 before a change was read ──
def budget(ws, seconds):
    """An agent's turn that has this much of its time left."""
    path = os.path.join(ws, "manager", "flatten.py")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    with open(path, "w", encoding="utf-8") as f:
        f.write(re.sub(r"(?m)^TURN_SETTLE_BUDGET_S = .*", f"TURN_SETTLE_BUDGET_S = {seconds}", text))


AGREED = "enter(); rounds(1, 11); "


def pressed(body, ago, ws=None, shown=None, reads=99, edit=None, start=0, started=None, turn=False, **kw):
    """`body` ends with its entry `ago` seconds before now; then the close-all, the AI's own in a real conversation with `turn`
    (tests/_real_turn.py). shown: the size the exchange still shows for
    the first `reads` reads of it, from the `start`-th on; "unread" = they fail. started: 啟動下單 is pressed as the read of that number is made. -> (what the account holds, the book, rows, reads, the result)"""
    ws = ws or flat_world(**kw)
    got = run(body + "\nout = 0" + OUT, ws, {"LATER": str(-ENTER_S - ago)})
    if got != 0:
        return [got]
    if edit:
        edit(ws)
    path = os.path.join(ws, "lib", "account_binance.py")
    with open(path, encoding="utf-8") as f:
        src = f.read()
    line = "    return [{\"symbol\": s"
    assert src.count(line) == 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(src.replace(line, f'''    n = int(open("sim/reads").read()) if os.path.exists("sim/reads") else 0
    open("sim/reads", "w").write(str(n + 1))
    if n == {started}:
        import subprocess, sys
        subprocess.run([sys.executable, "-c", "from lib import guard; guard.clear_halt('web')"], check=True, env={{**os.environ, "PYTHONPATH": "."}})
    if {shown!r} == "unread" and n >= {start}:
        raise RuntimeError("positions not read")
    if {shown!r} is not None and {start} <= n < {reads}:
        st["positions"]["BTCUSDT"]["size"] = {shown!r}
''' + line))
    press(ws, turn=turn)
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    book = run("out = held()" + OUT, ws)
    mine = [r for r in errs(ws) if str(r.get("error", "")).startswith("close-all:") or r.get("close_all")]
    return [left(ws, "binance"), book, mine, int(open(os.path.join(ws, "sim/reads")).read()), get(ws, "state/last_flatten.json")]


def short_rows(got):
    return [[r["qty"], r.get("rest"), r.get("close_all")] for r in got[2] if r.get("kind") == "ledger_short"] if len(got) > 1 else got


def lag_rows(got):
    return [[r["symbol"], r.get("symbols")] for r in got[2] if r.get("reason") == "snapshot_lag"] if len(got) > 1 else got


ws = flat_world()
got = pressed(AGREED + "move(-5)", 100, ws)
check(got[:2] == [5.0, 0.0] and short_rows(got) == [[5.0, "position", True]] and not lag_rows(got) and got[4]["ok"], "對上過、少了 5 還沒讀到就按:一口都不平,說一次、帶 close_all", got)
press(ws)
check(left(ws, "binance") == 5.0 and len([r for r in errs(ws) if r.get("kind") == "ledger_short"]) == 1, "…再按一次:不重複平、不重複說", errs(ws))
got = pressed(AGREED + "guard.trip_halt('x', 'web'); move(-2)", 100)
check(got[:2] == [5.0, 0.0] and short_rows(got) == [[2.0, "position", True]], "…只少 2、暫停著:平剩下的 3", got)
got = pressed(AGREED + "move(-5)", 40)
check(got[:2] == [5.0, 0.0] and not lag_rows(got), "…成交還不到 60 秒,但對上過:一樣", got)


def older(ws):
    doc = get(ws, "state/book_check.json")
    doc.pop("entry", None)
    for r in doc["follow"].values():
        r.pop("agreed", None)
    put(ws, "state/book_check.json", doc)


got = pressed(AGREED + "move(-5)", 100, edit=older)
check(got[:2] == [5.0, 0.0] and not lag_rows(got), "…更新前就有的列(沒有 agreed):已知用戶有多少,當作對上過", got)
base = pressed(AGREED, 100)
alone = pressed(AGREED, 100, user=0.0)
check(base[:2] == [5.0, 0.0] and base[2] == [] and alone[:2] == [0.0, 0.0] and base[3] == alone[3], "沒有變少:照平,不多讀、不多說", [base, alone])
got = pressed("enter(); move(-3)", 20, user=0.0)
check(got[:2] == [0.0, 0.0] and got[2] == [] and got[3] == base[3] + 1, "用戶自己沒有、剛進場、少 3:馬上平剩的 2,不等也不擋", got)
got = pressed("enter()", 20, shown=2.0, reads=1, user=0.0)
check(got[:2] == [3.0, 3.0] and [r.get("kind") for r in got[2]] == [None] and "未平完" in got[2][0]["error"] and not got[4]["ok"],
      "…少的只是還沒更新(顯示 2,其實 5):平 2,再讀到還有 3,帳本留 3、算沒平完", got)
got = pressed("enter()", 15, shown=5.0)
check(got[:2] == [10.0, 5.0] and lag_rows(got) == [["BTCUSDT", "BTCUSDT"]] and got[4]["closed"] == []
      and got[2][0]["error"].startswith("close-all: BTCUSDT 還沒讀到最新的部位，這次沒有平倉。先到 Binance app 核對部位。"), "用戶自己有、剛進場、一直回舊的量:不平,帳本留著,說這次沒有平", got)
got = pressed("enter()", 15, shown=5.0, reads=1)
check(got[:2] == [5.0, 0.0] and got[2] == [], "…第二次就讀到新的:照平,不說", got)
got = pressed("enter()", 100, shown=5.0, reads=1)
check(got[0] == 5.0 and not lag_rows(got), "…進場超過 60 秒:照原本的規則平", got)


def sliced(ws):
    with open(os.path.join(ws, "manager", "orders.jsonl"), encoding="utf-8") as f:
        rows = f.read().splitlines()
    rows[-1] = json.dumps({**json.loads(rows[-1]), "execution": {"type": "twap"}})
    with open(os.path.join(ws, "manager", "orders.jsonl"), "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")


got = pressed("enter(); move(-5)", 15, edit=sliced)
check(got[0] == 0.0 and not lag_rows(got) and got[3] == base[3], "分批的單剛跑完:照原本的規則,不等也不擋", got)
got = pressed("enter(); rounds(3); move(-5)", 230, edit=sliced)
check(got[:2] == [5.0, 0.0] and not lag_rows(got), "…之後照原本的規則重認過:只平剩下的", got)

# ── ten in question beside five that are not, in one press; an agent's turn with part of its time gone ──
def many(ws):
    seed, note, sim = get(ws, "manager/ledger_seed.json"), get(ws, "state/book_check.json"), get(ws, "sim/binance.json")
    row, old = note["follow"]["BTCUSDT"], next(iter(seed["symbols"].values()))
    for i in range(15):
        k = f"C{i}USDT"
        seed["symbols"][f"binance|{k}"] = {**old, "symbol": k}
        note["follow"][k] = dict(row)
        sim["positions"][k] = {"side": "long", "size": 5.0 if i < 10 else 10.0}   # the user holds 5 of each, the bot 5
    for name, doc in (("manager/ledger_seed.json", seed), ("state/book_check.json", note), ("sim/binance.json", sim)):
        put(ws, name, doc)


for turn in (False, True):
    ws = flat_world()
    if turn:
        budget(ws, 15)
    got = pressed("rounds(3)", 210, ws, edit=many, turn=turn)
    held = {k: r["size"] for k, r in get(ws, "sim/binance.json")["positions"].items()} if len(got) > 1 else got
    mine = run("out = {k: r['qty'] for k, r in p.ledger_positions().items() if r['qty']}" + OUT, ws)
    check(set(held.values()) == {5.0} and len(held) == 16 and mine == {} and sent(ws, "binance") == 6 and got[3] == base[3] + 1,
          f"十個有疑問、六個沒有{',AI 那一輪只剩 15 秒' * bool(turn)}:一起只多讀一次,每個都剩用戶的 5", [held, mine, sent(ws, "binance"), got])

# ── an entry that filled with its outcome not known: the account shows it before the book does ──
LOST = '''
from lib.unconfirmed import OrderOutcomeUnknown
plain, blind = O.place_market_order, [True]
def lost(env, s, direction, qty, client_order_id=None, reduce_only=False):
    r = plain(env, s, direction, qty, client_order_id, reduce_only)
    if reduce_only: return r
    raise OrderOutcomeUnknown("no answer", venue="binance", venue_symbol=s, client_order_id=str(client_order_id))
O.place_market_order, O.resolve_unknown_order = lost, lambda env, s, **k: None if blind[0] else (5.0, 100.0)
own = lambda: [(v or {}).get('own') for v in [(noted() or {}).get('BTCUSDT')]][0]
def found(): blind[0] = False; rounds(1, 30)
def unanswered():   # sent, and one round more that does not learn what became of it
    rounds(1); a = [own(), acct(), held()]; rounds(1, 40); return [a, [own(), acct(), held()]]
'''
ADD, NEW = LOST + "rounds(3); sig(2.0); ", LOST + "rounds(3); sig(0.0); rounds(2); sig(1.0); "
for why, body, took, user, was in (("加碼", ADD, 350, 5.0, 5.0), ("全新進場", NEW, 490, 5.0, 0.0), ("全新進場、用戶自己沒有", NEW, 490, 0.0, 0.0)):
    full = user + was + 5.0
    got = play(body + "a = unanswered(); found(); b = [acct(), held()]; rounds(1, 11); rounds(4, 61); out = [a, b, now()[1:], unsure(), said(), noted()]", user=user)
    check(got == [[[user, full, was]] * 2, [full, was + 5.0], [full, was + 5.0], [], [], {}], f"{why}、結果不明、多一輪才查到:記著的用戶那份沒變,入帳後不說", got)
    got = pressed(body + "unanswered(); found()", 20 + took - ENTER_S, user=user)
    check(got[:2] == [user, 0.0] and not lag_rows(got) and not short_rows(got) and got[4]["ok"], "…入帳後 20 秒全部平倉:平 Blave 的,用戶的還在", got)
    if user:
        got = play(body + "unanswered(); found(); rounds(1, 11); move(-5); rounds(3); a = now()[1:]; sig(0.0); rounds(3); out = [a, now()[1:], unsure(), len(said())]", user=user)
        check(got == [[was + 5.0, was], [5.0, 0.0], [], 1], "…入帳後用戶平掉 5:從 Blave 的扣,說一次,出場只賣剩下的", got)

import runpy  # noqa: E402
TW = runpy.run_path(os.path.join(HERE, "_flatten_tw_parked_book.py"), init_globals={"ONLY": None})
TW_LOST = '''
import os
importlib.import_module("lib.account_" + vid).get_query_started_at = lambda: T[0]
class Clock(p.datetime):
    @classmethod
    def utcnow(cls): return cls.utcfromtimestamp(T[0])
p.datetime = Clock
own = lambda: ((p._load_book_check().get("entry") or {}).get("TMF") or {}).get("own")
parks = lambda: len(rec._pending_sent(p._PENDING_SENT_PATHS[vid]))
said = lambda: [[r["kind"], r.get("qty"), r.get("left")] for r in json.load(open("manager/order_errors.json")) if str(r.get("kind")).startswith("ledger_")] if os.path.exists("manager/order_errors.json") else []
def idle():   # a round before the broker's report can be looked for
    T[0] += 40; p.time.time = lambda: T[0]
    p.reconcile(lambda: {"TMF": {"side": "long", "size": acct()}}, fill, threshold=1)
rounds(3); plan.append((5, False)); target[0] = 10; rounds(1)
a = [own(), acct(), held(), parks()]; idle(); b = [own(), acct(), held(), parks()]; rounds(1, 20); c = [acct(), held(), parks()]
'''
for vid in ("sinopac", "president", "capital", "fubon"):
    got = TW["play"](vid, TW_LOST + "rounds(6, 30); d = [held(), said()]; move(-5); rounds(5); print(json.dumps([a, b, c, d, said()]))", 10)[1]   # its strategy has no signal to wait for: it buys them again
    check(got == [[5.0, 15.0, 5.0, 1], [5.0, 15.0, 5.0, 1], [15.0, 10.0, 0], [10.0, []], [["ledger_short", 5.0, 5.0]]],
          f"{vid}:加碼 5 口成交了、回報還沒到:記著的用戶那份沒變,入帳後不說;之後用戶平掉 5 口從 Blave 的扣", got)

# a first entry: with none of the bot's in a month, the read leaves the user's lots there out and names their month (manager/reconciler, account_<broker>)
TW_FIRST = TW_LOST.split("rounds(3); plan.append")[0] + '''
MON = (Clock.utcfromtimestamp(T[0]) + __import__("datetime").timedelta(days=40)).strftime("%Y-%m")
importlib.import_module("lib.account_" + vid).contract_month = lambda c: MON
round1 = p.reconcile
def by_month(read, *a, **k):
    def rows():
        n = acct()
        if held(): p.note_manual_read(name, {}); return {"TMF": {"side": "long" if n > 0 else "short", "size": abs(n), "months": {MON: n}}} if n else {}
        p.note_manual_read(name, {"TMF": {MON: n}} if n else {}); return {}
    return round1(rows, *a, **k)
p.reconcile = by_month
target[0] = 0; rounds(3); target[0] = 5; rounds(1); a = [acct(), held()]
'''
for vid in ("sinopac", "president", "capital", "fubon"):
    got = TW["play"](vid, TW_FIRST + "move(-2); rounds(1, 20); rounds(5); b = [acct(), held(), said()]; target[0] = 0; rounds(3); print(json.dumps([a, b, acct(), held(), len(said())]))", 10)[1]
    check(got == [[10.0, 5.0], [8.0, 5.0, [["ledger_short_unsure", None, None]]], 3.0, 0.0, 1], f"{vid}:第一次進場、剛成交就少 2:紀錄不改,請用戶去看一次", got)
    got = TW["play"](vid, TW_FIRST + "rounds(1, 20); move(-2); rounds(5); b = [acct(), held(), said()]; target[0] = 0; rounds(3); print(json.dumps([a, b, acct(), held(), len(said())]))", 10)[1]
    check(got == [[10.0, 5.0], [10.0, 5.0, [["ledger_short", 2.0, 3.0]]], 5.0, 0.0, 1], f"{vid}:…讀到都在之後才少 2:從 Blave 的扣(沒有訊號可等,會補回),用戶的 5 口還在", got)

# every reason a symbol is passed over: the bot's 5 are on the account and not in the book, the user holds 5
WHY = '''
import lib.execute as E
own = lambda: p._load_book_check()['entry']['BTCUSDT']['own']
enter(); move(5); T[0] += 40; began = T[0]; actual = w.auto_get_positions(); b = p.ledger_positions()
of, E_was, tw_was, hand_was = getattr(p, '_not_booked', p._follow_busy), E.list_inflight, p._tw_parked_roots, p._load_hand_close
def ask(parked=(), pending=(), going=False, tw=False, line=False, watched=False):
    doc = p._load_book_check(); was, rows = json.loads(json.dumps(doc['entry'])), dict(doc['rows'])
    if line: doc['rows']['BTCUSDT'] = p._new_check_row('BTCUSDT', 0.0)
    if going: E.list_inflight = lambda: [{'key': 'BTCUSDT#1'}]
    if tw: p._tw_parked_roots = lambda v: {'BTCUSDT'}
    if watched: p._load_hand_close = lambda: ({'x': {'venue': 'binance', 'symbol': 'BTCUSDT', 'side': 'long'}}, [])
    p._note_entries(actual, b, [{'symbol': 'BTCUSDT', 'signed_diff': 500.0}], of(set(parked), set(pending), 'binance'), 'binance', began)
    r = own(); E.list_inflight, p._tw_parked_roots, p._load_hand_close = E_was, tw_was, hand_was
    doc = p._load_book_check(); doc['entry'], doc['rows'] = was, rows
    return r
K = {'BTCUSDT'}
one = {'結果不明': dict(parked=K), '券商還沒回報': dict(tw=True), '正在取基準': dict(pending=K), '單子在路上': dict(going=True), '紀錄有一行讀不懂': dict(line=True)}
out = [own(), {k: [ask(**v), ask(**v, watched=True)] for k, v in one.items()}, ask(), ask(watched=True)]
'''
got = play(WHY)
check(got == [5.0, {k: [5.0, 5.0] for k in ("結果不明", "券商還沒回報", "正在取基準", "單子在路上", "紀錄有一行讀不懂")}, 5.0, 10.0],
      "帳戶可能比帳本多 Blave 的成交:每一種都不重記,同時留著全部平倉的那列也一樣;只有那列才照這次讀到的", got)

# ── it was not closed: what the next press goes by ──
def again(ws, body="rounds(2)"):
    """Some rounds, still paused, then 全部平倉 once more. -> [the account, the book] before and after it."""
    a = run(body + "\nout = now()[1:]" + OUT, ws, {"LATER": "5"})
    press(ws)
    return [a, [left(ws, "binance"), run("out = held()" + OUT, ws)]]


def told(ws):
    """Every row that says the position got smaller or some is left, whoever wrote it; but for the first, which is of enter()'s own
    exit: the user's 5 stay."""
    got = [[r["kind"], r.get("qty"), r.get("left"), r.get("rest"), r.get("close_all")] for r in errs(ws) if r.get("kind") in ("ledger_short", "exit_leftover")]
    return got[1:] if got[:1] == [ENTERED] else ["no row of enter()", *got]


ENTERED = ["exit_leftover", None, None, "position", None]
ws = flat_world()
play("enter(); out = 0", ws)
check(told(ws) == [] and len(errs(ws)) == 1, "進場前那次出場,用戶的 5 還在:只有那一列", errs(ws))


def sim(ws, drop=(), **kw):
    put(ws, "sim/binance.json", {**{k: v for k, v in get(ws, "sim/binance.json").items() if k not in drop}, **kw})


ALL_GONE = [["ledger_short", 5.0, 0.0, "position", True]]

for why, more in (("讀不到", {"shown": "unread", "start": 1}), ("AI 那一輪沒有時間了", {"turn": True, "short": True})):
    ws = flat_world()
    if more.pop("short", None):
        budget(ws, 3)
    got = pressed(AGREED + "move(-5)", 100, ws, **more)
    check(got[:2] == [5.0, 5.0] and lag_rows(got) == [["BTCUSDT", "BTCUSDT"]] and not got[4]["ok"], f"對上過、少了 5、{why}:這次不平,說沒有平", got)
    got = again(ws)
    check(got == [[5.0, 0.0], [5.0, 0.0]], "…暫停著過兩輪、再按一次:用戶的 5 還在", got)
    check(told(ws) == ALL_GONE, "…扣掉帳本時說一次、帶 close_all,再按不重複說", told(ws))
ws = flat_world()
pressed(AGREED + "move(-5)", 100, ws, shown="unread", start=1)
got = again(ws, "")
check(got == [[5.0, 5.0], [5.0, 0.0]], "…一輪都沒過就再按:一樣", got)
check(told(ws) == ALL_GONE and get(ws, "state/last_flatten.json")["left"][0]["less"] == 5.0, "…這次說,一次、帶 close_all", told(ws))
again(ws)
check(told(ws) == ALL_GONE, "…之後過幾輪、第三次按:不重複說", told(ws))
for body, want, why in (("", [["ledger_short", 3.0, 0.0, "position", True]], "馬上再按:平剩下的 2"),
                        ("rounds(2)", [["ledger_short", 3.0, 2.0, "position", True]], "過兩輪先扣 3,帳本留 2,再按平掉")):
    ws = flat_world()
    pressed(AGREED + "move(-3)", 100, ws, shown="unread", start=1)
    got = again(ws, body)
    check(got == [[7.0, 2.0 if body else 5.0], [5.0, 0.0]] and told(ws) == want, f"少 3、這次沒平,{why},說一次", [got, told(ws)])
ws = flat_world()
pressed(AGREED + "move(-3)", 100, ws, shown="unread", start=1)
got = run("rounds(2); a = held(); move(-2); rounds(3); out = [a] + now()[1:]" + OUT, ws, {"LATER": "5"})
check(got == [2.0, 5.0, 0.0] and told(ws) == [["ledger_short", 3.0, 2.0, "position", True]], "…說過就請他自己平了:之後再少的 2 照扣,不再說", [got, told(ws)])
ws = flat_world()
pressed(AGREED + "move(-5)", 100, ws, shown="unread", start=1)
got = run("real = p._take_off_book\ndef no(*a, **k): raise OSError('disk full')\np._take_off_book = no; rounds(3); a = [held(), len(said())]\n"
          "p._take_off_book = real; rounds(2); out = [a, held(), len(said())]" + OUT, ws, {"LATER": "5"})
check(got == [[5.0, 0], 0.0, 1], "帳本還扣不成:先不說;扣成了才說一次", got)
ws = flat_world()
pressed(AGREED, 100, ws, shown="unread")
got = again(ws)
check(told(ws) == [] and got[1] == [5.0, 0.0], "沒有少、只是讀不到、再按:照平,不說變少", [got, told(ws)])
ws = flat_world()
got = pressed(AGREED + "move(-3)", 100, ws, shown=7.0, start=2)
check(got[:2] == [5.0, 3.0] and "未平完" in got[2][0]["error"] and not got[4]["ok"], "少 3、平掉 2 之後一直回舊的量:帳本留著,說沒平完", got)
got = run("rounds(4); out = now()[1:] + [guard.halted()]" + OUT, ws, {"LATER": "5"})
check(got == [5.0, 0.0, True], "…之後讀到對的,暫停著過幾輪:帳本歸零,用戶的 5 還在", got)
check(told(ws) == [["ledger_short", 3.0, 0.0, "position", True]], "…少的那 3 說一次、帶 close_all", told(ws))
for body, want, why in (("", [["ledger_short", 3.0, 0.0, "position", True]], "馬上再按"), ("rounds(2)", [["ledger_short", 3.0, 2.0, "position", True]], "過兩輪再按")):
    ws = flat_world()
    got = pressed(AGREED + "move(-3)", 100, ws, edit=lambda ws: sim(ws, mode="reject"))
    check(got[:2] == [7.0, 5.0] and sent(ws, "binance") == 1 and not told(ws) and not got[4]["ok"], "少 3、要平剩下的 2 被拒:帳本留著,算沒平", [got, told(ws)])
    sim(ws, ("mode",))
    got = again(ws, body)
    check(got == [[7.0, 2.0 if body else 5.0], [5.0, 0.0]] and told(ws) == want, f"…{why}:只送 2,用戶的 5 還在,少的 3 說一次", [got, told(ws)])


def fills_two(ws):   # two of what is asked for, and it says so
    path, line = os.path.join(ws, "lib", "order_binance.py"), 'st["positions"][symbol]["size"] -= float(qty)'
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert text.count(line) == 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace(line, 'st["positions"][symbol]["size"] -= 2.0 if mode == "part" else float(qty)'))
    sim(ws, mode="part")


for body, want, why in (("", [["ledger_short", 2.0, 0.0, "position", True]], "馬上再按"), ("rounds(2)", [["ledger_short", 2.0, 1.0, "position", True]], "過兩輪再按")):
    ws = flat_world()
    got = pressed(AGREED + "move(-2)", 100, ws, edit=fills_two)
    check(got[:2] == [6.0, 3.0] and "未平完" in got[2][0]["error"] and not told(ws) and not got[4]["ok"], "少 2、剩下的 3 只成交 2:成交的入帳,算沒平完", [got, told(ws)])
    sim(ws, ("mode",))
    got = again(ws, body)
    check(got == [[6.0, 1.0 if body else 3.0], [5.0, 0.0]] and told(ws) == want, f"…{why}:只送 1,用戶的 5 還在,少的 2 說一次", [got, told(ws)])
for filled in (True, False):
    ws = flat_world()
    got = pressed(AGREED + "move(-3)", 100, ws, edit=lambda ws: sim(ws, mode="unknown"))
    check(got[:2] == [5.0, 5.0] and not told(ws) and not got[4]["ok"], "少 3、剩下的 2 送了但結果不明:帳本留著,算沒平", [got, told(ws)])
    if filled:
        sim(ws, ("mode",))
    else:   # it did not fill, and the exchange says so when asked
        st = get(ws, "sim/binance.json")
        sim(ws, ("mode",), positions={"BTCUSDT": {"side": "long", "size": 7.0}}, orders={k: 0.0 for k in st["orders"]})
    got, there = again(ws, "rounds(4)"), 0.0 if filled else 2.0
    check(got == [[5.0 + there, there], [5.0, 0.0]] and told(ws) == [["ledger_short", 3.0, there, "position", True]],
          f"…查到{'有' if filled else '沒有'}成交,過幾輪再按:用戶的 5 還在,少的 3 說一次", [got, told(ws)])
ws = flat_world()
got = pressed("enter()", 15, ws, shown=5.0)
got = [got[0], run("rounds(3); a = [held(), unsure()]; out = a" + OUT, ws, {"LATER": "20"})]
check(got == [10.0, [5.0, []]], "剛進場、一直回舊的量、沒平:之後讀到對的,帳本照舊、不多說", got)
ws = flat_world(user=5.0)
got = pressed("enter(); move(-3)", 15, ws)[:2] + [run("rounds(3, 61); a = [held(), unsure(), said()]; move(-2); rounds(4, 61); b = [held(), len(said())]; guard.clear_halt('web'); sig(0.0); rounds(3); out = [a, b, now()[1:]]" + OUT, ws, {"LATER": "30"})]
check(got == [7.0, 5.0, [[5.0, ["long"], []], [3.0, 1], [2.0, 0.0]]], "剛進場少 3、按了沒平:還是不知道是誰的,說一次;之後再少 2 從帳本扣,出場只平 3", got)

# ── 啟動下單 pressed while it waits ──
ws = flat_world()
got = pressed(AGREED + "move(-5)", 100, ws, started=0)
check(got[:2] == [5.0, 5.0] and [r.get("reason") for r in got[2]] == ["resumed"] and "中途按了" in got[2][0]["error"] and got[4]["closed"] == [],
      "等的時候按了啟動下單:不送、帳本不清,說中途按了", got)
got = run("sig(0.0); rounds(4); out = now() + [guard.halted()]" + OUT, ws, {"LATER": "5"})
check(got == [[], 5.0, 0.0, False] and told(ws) == ALL_GONE, "…之後讀了兩次才扣掉帳本:不碰用戶的,說一次、帶 close_all", [got, told(ws)])
got = pressed(AGREED + "move(-3)", 100, shown=7.0, start=2, reads=3, started=2)
check(got[:2] == [5.0, 0.0] and not [r for r in got[2] if r.get("reason") or "未平完" in r["error"]] and got[4]["ok"], "…都平完了、收尾再讀時才按:那已經沒有單要送,不說沒平完", got)

# ── the one wait, for every symbol and exchange together ──
LOOK = '''
sys.argv = ["flatten.py"]
import flatten as fl
from types import SimpleNamespace as NS
naps, clock = [], [1000.0]
def nap(s): naps.append(s); clock[0] += s
fl._resumed = lambda: False   # paused all along
fl.time = NS(time=lambda: clock[0], monotonic=lambda: clock[0], sleep=nap)
def look(n, venues=("binance",), why="unread", size=5.0, end=None):
    naps.clear(); clock[0] = 1000.0; reads = {v: 0 for v in venues}
    def acct(v):
        def get(env, **k): reads[v] += 1; return [{"symbol": f"C{i}USDT", "side": "long", "size": size} for i in range(n)]
        return NS(get_positions=get)
    later = {}
    for v in venues:
        a = acct(v)
        for i in range(n):
            later[(v, f"C{i}USDT")] = {"side": "long", "why": why, "held": 5.0, "row": {"side": "long", "qty": 5.0}, "acct": a, "months": None, "of": (None, None), "at": None, "close": None}
    pf = NS(lost_at_close=lambda *a: why)
    got = [(k, how) for k, r, how, held, rows in fl._look_again(pf, {}, later, end)]
    return [len(got), sorted({h for _, h in got}), len(later), sum(naps), sorted(reads.values())]
out = [look(10), look(10, why="lost"), look(10, why="lost", size=4.0), look(3, why=None), look(2, ("binance", "okx")), look(10, end=1006.0), look(10, end=1003.0)]
'''
got = play(LOOK)
check(got == [[0, [], 10, 19.0, [3]], [10, ["lost"], 0, 5.0, [1]], [10, ["lost"], 0, 11.0, [2]], [3, ["as_is"], 0, 5.0, [1]],
              [0, [], 4, 19.0, [3, 3]], [0, [], 10, 5.0, [1]], [0, [], 10, 0, [0]]],
      "幾個標的、幾家都只等一次:最多 19 秒、每家最多三次;AI 那一輪只用剩下的時間", got)

# ── a TW broker's worker, on its own timing: it reads no sooner than 20 s after it is asked ──
WORKER = '''
import tempfile
sys.argv = ["flatten.py"]
import flatten as fl
from types import SimpleNamespace as NS
fl._resumed = lambda: False
W = importlib.import_module("lib.{vid}_worker")
W._log = lambda *a: None
clock = [1e9]
def nap(s): clock[0] += s
fl.time = W.time = NS(time=lambda: clock[0], monotonic=lambda: clock[0], sleep=nap)
flag = W.REFRESH_FLAG = os.path.join(tempfile.mkdtemp(), "flag")
def waits(slept):   # asked when the worker had slept that long
    t0 = clock[0] = 1e9 + 1000 * (slept + 1)
    open(flag, "w").close(); os.utime(flag, (t0, t0))
    clock[0] = t0 - slept
    W._sleep_until_refresh()
    began, ready = clock[0], clock[0] + 3   # a read takes some seconds
    clock[0] = t0
    asked = []
    fl._refresh_snapshot = lambda vid, close=False: asked.append(close)
    acct = NS(get_query_started_at=lambda: began if clock[0] >= ready else t0 - slept - 3, get_positions=lambda env, **k: [{{"symbol": "TMF", "side": "long", "size": 5.0}}])
    later = {{("{vid}", "TMF"): {{"side": "long", "why": "lost", "held": 5.0, "row": {{"side": "long", "qty": 5.0}}, "acct": acct, "months": None, "of": (None, None), "at": t0 - slept - 3}}}}
    got = [how for _, _, how, _, _ in fl._look_again(NS(lost_at_close=lambda *a: "lost"), {{}}, later, None)]
    return [got, asked, clock[0] - t0 <= min(30, ready - t0 + 2)]
out = [waits(s) for s in range(0, 60, 7)]
'''
for vid in ("capital", "president"):
    got = play(WORKER.format(vid=vid))
    check(isinstance(got, list) and all(r == [["lost"], [True], True] for r in got), f"{vid}:不管 worker 睡到哪,30 秒內等得到,一讀到就走", got)
got = play("""
sys.argv = ["flatten.py"]
import flatten as fl
from lib import order_sinopac as S, order_capital as C
S.REFRESH_FLAG = C._REFRESH_FLAG = "sim/flag"
out = []
for vid, close in (("sinopac", True), ("sinopac", False), ("capital", True)):
    fl._refresh_snapshot(vid, close=close); out.append(open("sim/flag").read()); os.remove("sim/flag")
""")
check(got == ["close", "", ""], "永豐的重讀當平倉的來要", got)
got = play("""
sys.argv = ["flatten.py"]
import flatten as fl
from types import SimpleNamespace as NS
now = [1000.0]
fl.time = NS(time=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
fl._settle_marker, fl._refresh_snapshot = (lambda vid: (20, lambda: 995.0)), lambda *a, **k: None
guard.trip_halt("x", "web"); fl._RATE_LIMIT.update(waited=False, resumed=False, pauses=fl._pauses())
fl._wait_snapshot_settled("capital", NS(get_query_started_at=lambda: now[0]))
a = fl._resumed(); guard.clear_halt("web")
out = [a, fl._resumed(), now[0]]
""")
check(got == [False, True, 1016.0], "等券商快照的時候按了啟動下單:之後不再送", got)

print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
