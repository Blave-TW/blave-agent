"""A close-all an exchange refused, the user told to close it there: what the account loses comes off the bot's book, up to
all of it (lib/portfolio.settle_hand_closes; Wei 12-23). The TW brokers are in _flatten_tw_parked_book.

The real manager/flatten.py, portfolio.reconcile and venue_wiring on a fake Binance (tests/_flatten_world.py), no network."""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, ROOT, errs, get, make, press, put  # noqa: E402

fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


HEAD = '''
import json, sys, time, importlib
sys.path[:0] = ['.', 'manager']
import lib.portfolio as p
from lib import guard, venue_wiring as w
simf, T, sent = "sim/binance.json", [time.time()], []
O, A = importlib.import_module("lib.order_binance"), importlib.import_module("lib.account_binance")
def acct(): return float(json.load(open(simf))["positions"]["BTCUSDT"]["size"])
def move(d):
    s = json.load(open(simf)); s["positions"]["BTCUSDT"]["size"] = round(s["positions"]["BTCUSDT"]["size"] + d, 9); json.dump(s, open(simf, "w"))
O.get_mark_price = lambda env, s: 100.0
O.get_contract_rules = lambda env, s: {"step": 0.001, "contract_value": 1.0}
O.get_position_mode = lambda env: "oneway"
def place(env, s, direction, qty, client_order_id=None, reduce_only=False):
    q = min(qty, acct()) if reduce_only else qty
    d = -q if reduce_only else q
    move(d); sent.append(round(d, 9))
    return {"executed_qty": q, "avg_price": 100.0, "status": "filled"}
O.place_market_order = place
w.instrument_gate = lambda *a, **k: None
target = [5]
p.aggregate_portfolio = lambda *a, **k: {"BTCUSDT": {"side": "long", "size": target[0] * 100.0, "exchange": "binance", "contributors": []}} if target[0] else {}
def rounds(n, dt=60):
    for _ in range(n):
        T[0] += dt; p.time.time = lambda: T[0]
        p.reconcile(lambda: {"BTCUSDT": {"side": "long", "size": acct() * 100.0}} if acct() else {}, w.auto_place_order, threshold=10)
def held(): return (p.ledger_positions("binance").get("BTCUSDT") or {}).get("qty") or 0.0
def start(): guard.clear_halt("web")
changes = lambda: [[c["symbol"], c["from"], c["to"], c["side"], c["unit"], c["why"]] for c in p._load_hand_close()[1]]
'''


def failed(body, user=5.003, mode="reject", again=False):
    ws = make(["binance"], seed={"binance": 5})
    seed = get(ws, "manager/ledger_seed.json")
    for r in seed["symbols"].values():
        r["ts"] = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    put(ws, "manager/ledger_seed.json", seed)
    put(ws, "sim/binance.json", {"positions": {"BTCUSDT": {"side": "long", "size": 5 + user}}, "mode": mode})
    press(ws)
    put(ws, "sim/binance.json", {k: v for k, v in get(ws, "sim/binance.json").items() if k != "mode"})
    r = subprocess.run([sys.executable, "-c", HEAD + body], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    out = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]
    if again:
        press(ws)
    return ws, out


ROW = ["BTCUSDT", 5.0, 0.0, "long", "base", "closed_by_hand"]
for mode in ("reject", "unread"):
    _, got = failed("rounds(1); move(-5); rounds(1); a = held(); rounds(1); b = [held(), changes()]; start(); target[0] = 0; rounds(3)\n"
                    "print(json.dumps([a, b, sent, acct(), held(), changes()]))", mode=mode)
    check(got == [5.0, [0.0, [ROW]], [], 5.003, 0.0, []], f"平倉{'被拒' if mode == 'reject' else '整家讀不到'},用戶自己平掉 5:讀到兩次才扣,啟動後不動用戶的", got)
# a part of it (Wei 12-23: the book follows what the account really lost)
PART = ["BTCUSDT", 5.0, 2.0, "long", "base", "closed_by_hand"]
_, got = failed("rounds(1); move(-3); rounds(1); a = held(); rounds(1); b = [held(), changes(), round(p.ledger_positions('binance')['BTCUSDT']['size'], 6)]\n"
                "start(); target[0] = 0; rounds(2); print(json.dumps([a, b, sent, acct(), held()]))")
check(got == [5.0, [2.0, [PART], 200.0], [-2.0], 5.003, 0.0], "用戶只平掉 3:讀到兩次照扣 3、成本照比例,啟動後只平剩下的 2", got)
_, got = failed("move(-4.999); rounds(4); print(json.dumps([held(), changes()]))")
check(got == [0.001, [[*PART[:2], 0.001, *PART[3:]]]], "平到只剩 0.001:剩多少記多少", got)
_, got = failed("move(-3); rounds(3); a = held(); move(-2); rounds(2); print(json.dumps([a, held(), changes()]))")
check(got == [2.0, 0.0, [ROW]], "平兩次(3、2):各扣一次,啟動框那列從 5 到 0", got)
_, got = failed("move(-3); rounds(1); move(-2); rounds(1); a = held(); rounds(2); print(json.dumps([a, held()]))")
check(got == [2.0, 0.0], "兩次讀到的不一樣:先扣兩次都少的那 3,再少的要再讀兩次", got)
_, got = failed("move(-0.02); rounds(4); print(json.dumps([held(), changes()]))")
check(got == [5.0, []], "只少 0.4%(有的交易所口數是用金額換算的):不動", got)
_, got = failed("move(-3); start(); target[0] = 0; rounds(1); a = list(sent); rounds(1); print(json.dumps([a, sent, acct(), held()]))")
check(got == [[], [-2.0], 5.003, 0.0], "平掉 3 就馬上按啟動:第一次讀到先不送,第二次扣帳後只平 2", got)
_, got = failed("move(-8); rounds(4); start(); target[0] = 0; rounds(2); print(json.dumps([held(), changes(), sent, acct()]))")
check(got == [0.0, [], [], 2.003], "用戶連自己的也平掉 3:最多扣到 0", got)

# an exchange that answers "no positions" by mistake while paused
EMPTY = ("real, kicks = A.get_positions, []\nkick = p._kick_again; p._kick_again = lambda *a, **k: kicks.append(1) or kick(*a, **k)\n"
         "rounds(1); A.get_positions = lambda env, **k: []; rounds(2, 20); A.get_positions = real; rounds(2)\n")
_, got = failed(EMPTY + "a = [held(), changes(), len(kicks)]; start(); rounds(2); print(json.dumps([a, sent, acct()]))")
check(got == [[5.0, [], 0], [], 10.003], "停住時交易所連兩次誤回沒有部位(隔 20 秒)又恢復:帳本不動、不催下一輪,啟動後不多買", got)
_, got = failed("real = A.get_positions\nfor n in range(3):\n    A.get_positions = lambda env, **k: []\n    rounds(1); A.get_positions = real; rounds(1)\nprint(json.dumps([held(), changes()]))")
check(got == [5.0, []], "誤回一次、恢復、又誤回:不算連續,不動", got)

# started before it is settled: an add waits too, or the next read takes it for the bot's lots
_, got = failed("move(-5); start(); target[0] = 8; rounds(1); a = list(sent); rounds(2); target[0] = 0; rounds(2); print(json.dumps([a, sent, acct(), held()]))")
check(got == [[], [8.0, -8.0], 5.003, 0.0], "平掉就馬上按啟動、同時目標變大:加碼先等,扣完帳才買,出場不動用戶的", got)
_, got = failed("start(); target[0] = 8; rounds(1); print(json.dumps(sent))")
check(got == [3.0], "用戶沒去平:啟動後第一輪照加碼", got)
_, got = failed("move(-5); start(); target[0] = 0; rounds(1); a = list(sent); rounds(2); print(json.dumps([a, sent, acct(), held()]))")
check(got == [[], [], 5.003, 0.0], "平掉就馬上按啟動:第一次讀到先不送,第二次扣帳", got)
_, got = failed("start(); target[0] = 0; rounds(1); print(json.dumps([sent, held()]))")
check(got == [[-5.0], 0.0], "用戶沒去平:啟動後第一輪照平", got)
_, got = failed("move(-10.003); rounds(3); print(json.dumps([held(), changes()]))")
check(got == [0.0, [ROW]], "帳戶全空(強平也長這樣):帳本 0", got)
_, got = failed("move(-5); A.get_positions = lambda env, **k: (_ for _ in ()).throw(RuntimeError('down')); rounds(4); print(json.dumps([held(), changes()]))")
check(got == [5.0, []], "讀不到:不動", got)
_, got = failed("move(-5); rounds(4); print(json.dumps([held(), changes()]))", user=0)
check(got == [0.0, [ROW]], "用戶沒有自己的部位:一樣扣", got)
BOTH = "short = [4.0]; real = A.get_positions; A.get_positions = lambda env, **k: real(env) + [{'symbol': 'BTCUSDT', 'side': 'short', 'size': short[0], 'mark_price': 100.0}]\n"
_, got = failed(BOTH + "rounds(1); short[0] = 0.0; rounds(4); a = held(); move(-5); rounds(3); print(json.dumps([a, held()]))")
check(got == [5.0, 0.0], "雙向持倉:平掉另一邊不扣,平掉同一邊才扣", got)
_, got = failed("s = json.load(open(simf)); s['positions']['BTCUSDT'] = {'side': 'short', 'size': 2.0}; json.dump(s, open(simf, 'w')); print(json.dumps(p._load_hand_close()[0]))", user=-2)
check(got == {}, "單向帳戶跟用戶反向的部位互抵過(帳戶比帳本少):不記、不扣", got)
ws, got = failed("rounds(1); move(-3); print(json.dumps(acct()))", again=True)
check(abs(get(ws, "sim/binance.json")["positions"]["BTCUSDT"]["size"] - 5.003) < 1e-9 and get(ws, "sim/binance.json").get("sent", 0) == 2
      and all(not v["qty"] for v in get(ws, "manager/ledger_seed.json")["symbols"].values()), "平掉 3 後又按平倉:只平剩下的 2,帳本 0", (get(ws, "sim/binance.json"), get(ws, "manager/ledger_seed.json")))
check(not [r for r in errs(ws) if r.get("kind") == "ledger_short"] and "left" not in get(ws, "state/last_flatten.json"), "…剩的不再說一次:上一次就請他自己平了", errs(ws))
ws, got = failed("rounds(1); move(-5); print(json.dumps(acct()))", again=True)
check(get(ws, "sim/binance.json")["positions"]["BTCUSDT"]["size"] == 5.003 and get(ws, "sim/binance.json").get("sent", 0) == 1
      and all(not v["qty"] for v in get(ws, "manager/ledger_seed.json")["symbols"].values()), "平掉後又按平倉:不送,帳本 0", (get(ws, "sim/binance.json"), get(ws, "manager/ledger_seed.json")))

# the note comes before the book, and both writers of the file keep each other's rows
_, got = failed("import os\nreal = p.zero_ledger_symbols\ndef die(*a, **k):\n    real(*a, **k); print(json.dumps([held(), changes()]), flush=True); os._exit(0)\n"
                "p.zero_ledger_symbols = die\nrounds(1); move(-5); rounds(4)")
check(got == [0.0, [ROW]], "扣完帳就當掉:啟動框那列已經寫好", got)
_, got = failed("real = p.zero_ledger_symbols\ndef no(*a, **k): raise OSError('disk full')\np.zero_ledger_symbols = no; move(-5); rounds(3); a = held()\n"
                "p.zero_ledger_symbols = real; rounds(1); print(json.dumps([a, held(), changes()]))")
check(got == [5.0, 0.0, [ROW]], "寫好那列、帳還沒扣成:下一輪補扣,仍是一列 5 到 0", got)
_, got = failed("p._save_hand_close({}, [{'venue': 'binance', 'symbol': 'BTCUSDT', 'side': 'long', 'from': 5.0, 'to': 0.0, 'unit': 'base', 'at': 1, 'why': 'closed_by_hand'}])\n"
                "rounds(1); print(json.dumps([held(), changes()]))")
check(got == [5.0, []], "寫好那列就當掉、帳本其實沒動:那列拿掉", got)
for body, want, who in (("{'ETHUSDT': ('long', 1.0)}", ["binance|BTCUSDT", "binance|ETHUSDT"], "多記一列"), ("{}, ['BTCUSDT']", [], "平掉了、拿掉那列")):
    _, got = failed("real = A.get_positions\ndef read(env, **k):\n    p.watch_hand_closes('binance', %s); return real(env)\n"
                    "rounds(1); move(-5); A.get_positions = read; rounds(1); print(json.dumps(sorted(p._load_hand_close()[0])))" % body)
    check(got == want, f"對帳器讀帳戶時,平倉那支{who}:不被蓋掉", got)
_, got = failed("p._HAND_CLOSE_LOCK_WAIT_S = 0.1\nwith p._hand_close_edit():\n    p.note_book_change('binance', 'BTCUSDT', 'long', 5.0, 0.0, 'closed_by_hand')\nprint(json.dumps(changes()))")
check(got == [], "檔案被另一支鎖住:等不到就不寫,不丟例外", got)

# state/hand_close.json there and not to be read, or broken (audit C2)
READ = ("import os\nload, f = p.load_json, p._HAND_CLOSE_PATH\ndef locked(path, **k):\n    if path == f: raise PermissionError(13, 'locked')\n    return load(path, **k)\n"
        "text = lambda: open(f).read()\n")
_, got = failed(READ + "move(-5); a = text(); start(); target[0] = 0; p.load_json = locked; rounds(3); b = [list(sent), text() == a]; p.load_json = load; rounds(3)\n"
                "print(json.dumps([b, sent, held(), acct()]))")
check(got == [[[], True], [], 0.0, 5.003], "紀錄讀不到:整輪不送、檔案不動,讀得到了就扣掉", got)
SAID = "said = lambda kind: [[r['symbol'], r['error'][:12], r.get('silent'), r.get('released')] for r in json.load(open('manager/order_errors.json')) if r.get('kind') == kind] if os.path.exists('manager/order_errors.json') else []\n"
NONE = "讀不到下單紀錄，什麼單都"
_, got = failed(READ + SAID + "start(); p.load_json = locked; rounds(1); a = said('order_records_unread'); rounds(1); b = said('order_records_unread'); rounds(3); c = len(said('order_records_unread'))\n"
                "rounds(1, 7200); d = len(said('order_records_unread')); p.load_json = load; rounds(1); print(json.dumps([a, b, c, d, said('order_records_unread')]))")
check(got == [[], [["*", NONE, None, None]], 1, 2, [["*", NONE, None, True]] * 2], "…寫一列給用戶看:第二輪才寫,兩小時再說一次,讀得到就收掉", got)
for venue in ("paper", "paper__a5"):
    _, got = failed(READ + SAID + f"p.book_venue = lambda: '{venue}'\np._note_unread('order_records_unread', True, repeat=True); p._note_unread('order_records_unread', True, repeat=True)\n"
                    "print(json.dumps([r['error'] for r in json.load(open('manager/order_errors.json')) if r.get('kind') == 'order_records_unread']))")
    check(got == ["讀不到下單紀錄，模擬帳戶什麼單都先不送，平倉與停損也不送。沒恢復就寫信到 info@blave.org。"], f"…{venue}:不叫人去交易所或券商", got)
_, got = failed(READ + SAID + "p.load_json = locked; rounds(4); print(json.dumps(said('order_records_unread')))")
check(got == [], "…暫停中不寫", got)
PARKED = "U = p._unconfirmed; load, busy = U.load, [None]\ndef down(*a, **k): raise busy[0]('locked')\nstart(); U.load = down\n"
_, got = failed("import os\n" + SAID + PARKED + "busy[0] = U.ParkBusy; rounds(4); a = said('order_records_unread'); busy[0] = U.ParkUnreadable; rounds(2); b = len(said('order_records_unread'))\n"
                "U.load = load; rounds(1); print(json.dumps([a, b, [r[3] for r in said('order_records_unread')]]))")
check(got == [[], 1, [True]], "結果不明的單讀不到:同一列;只是被全部平倉鎖住時不寫", got)
_, got = failed(READ + "start(); target[0] = 0; open(f, 'w').write('{'); rounds(1)\n"
                "print(json.dumps([sent, [open('state/' + n).read() for n in os.listdir('state') if n.startswith('hand_close.json.corrupt')]]))")
check(got == [[-5.0], ["{"]], "紀錄壞掉:壞檔留底,當成沒記過,平倉照送", got)
_, got = failed(READ + SAID + "start(); open(f, 'w').write('{'); rounds(3); a = said('hand_close_broken'); open(f, 'w').write('{'); rounds(1)\nprint(json.dumps([a, len(said('hand_close_broken'))]))")
check(got == [[["*", "你自己平掉的紀錄壞了，帳", None, None]], 2], "…帳本裡有部位:寫一列,每個壞檔一次", got)
_, got = failed(READ + SAID + "start(); target[0] = 0; rounds(1); open(f, 'w').write('{'); rounds(1); target[0] = 5; rounds(3); print(json.dumps([held(), said('hand_close_broken')]))")
check(got == [5.0, []], "…帳本是空的:不寫,之後買進了也不補寫", got)
ws, got = failed("import os\nmove(-5); a = open(p._HAND_CLOSE_PATH).read(); os.chmod(p._HAND_CLOSE_PATH, 0); print(json.dumps(a))", again=True)
os.chmod(os.path.join(ws, "state/hand_close.json"), 0o600)
check(get(ws, "sim/binance.json")["positions"]["BTCUSDT"]["size"] == 5.003 and get(ws, "state/hand_close.json") == json.loads(got)
      and errs(ws)[-1]["error"].startswith("close-all: 這個標的沒有平倉：讀不到先前的平倉紀錄。") and errs(ws)[-1].get("kind") == "close_book_unclear",
      "…讀不到時再按全部平倉:那個標的不送,寫一列,檔案不動", errs(ws))

# a full disk: what is known in memory still holds the symbol (audit fix-028-hand-close-ledger-seed A1)
# …with the symbols it had known (Wei 12-24): after 2 minutes the others' closes go; entries and the listed ones still wait. BTC is on
# the list (the close-all left it open), ETH is not
TWO = READ + SAID + """
p._rebase_ledger_symbol('ETHUSDT', 'binance', None, qty=2.0, cost=200.0)
s = json.load(open(simf)); s['positions']['ETHUSDT'] = {'side': 'long', 'size': 3.0}; json.dump(s, open(simf, 'w'))
size = lambda sym: float(json.load(open(simf))['positions'][sym]['size'])
def place(env, sym, direction, qty, client_order_id=None, reduce_only=False):
    s = json.load(open(simf)); q = min(qty, s['positions'][sym]['size']) if reduce_only else qty
    s['positions'][sym]['size'] = round(s['positions'][sym]['size'] + (-q if reduce_only else q), 9); json.dump(s, open(simf, 'w'))
    sent.append([sym[:3], round(-q if reduce_only else q, 9)]); return {'executed_qty': q, 'avg_price': 100.0, 'status': 'filled'}
O.place_market_order = place
want = {'BTCUSDT': 5, 'ETHUSDT': 2}
p.aggregate_portfolio = lambda *a, **k: {k: {'side': 'long', 'size': v * 100.0, 'exchange': 'binance', 'contributors': []} for k, v in want.items() if v}
kicks = []; p._kick_again = lambda *a, **k: kicks.append(1)
def rounds(n, dt=30):
    for _ in range(n):
        T[0] += dt; p.time.time = lambda: T[0]
        p.reconcile(lambda: {k: {'side': 'long', 'size': size(k) * 100.0} for k in want}, w.auto_place_order, threshold=10)
def out(**new): want.update(new)
kinds = lambda: [[r['kind'], r.get('symbols'), r.get('released')] for r in json.load(open('manager/order_errors.json')) if r.get('kind') in ('order_records_unread', 'hand_close_unread')] if os.path.exists('manager/order_errors.json') else []
"""
KEEP = "rounds(1); start(); p.load_json = locked; "   # a round under the pause: it was read
_, got = failed(TWO + KEEP + "out(BTCUSDT=0, ETHUSDT=0); rounds(4); a = [list(sent), kinds(), len(kicks) > 0]; rounds(1); b = [list(sent), kinds()]; rounds(20); c = [list(sent), kinds()]\n"
                "p.load_json = load; rounds(6); print(json.dumps([a, b, c, sent, kinds(), size('BTCUSDT'), size('ETHUSDT')]))")
check(got == [[[], [], True], [[["ETH", -2.0]], [["hand_close_unread", "BTCUSDT", None]]], [[["ETH", -2.0]], [["hand_close_unread", "BTCUSDT", None]]],
              [["ETH", -2.0], ["BTC", -5.0]], [["hand_close_unread", "BTCUSDT", True]], 5.003, 1.0],
      "讀不到、上次讀到過名單:2 分鐘內都不送也不寫列;之後名單外的平倉照送、名單內的不送,寫一列;讀得到就全部恢復、那列收掉", got)
_, got = failed(TWO + KEEP + "out(ETHUSDT=4); rounds(20); a = list(sent); out(ETHUSDT=1); rounds(1); p.load_json = load; b = list(sent); rounds(1); print(json.dumps([a, b, size('ETHUSDT')]))")
check(got == [[], [["ETH", -1.0]], 2.0], "…加碼一直不送,減倉照送", got)
_, got = failed(TWO + KEEP + "out(ETHUSDT=0); rounds(2); p.load_json = load; out(ETHUSDT=2); rounds(1); p.load_json = locked; out(ETHUSDT=0); rounds(4); a = list(sent); rounds(1); print(json.dumps([a, sent]))")
check(got == [[], [["ETH", -2.0]]], "…中間讀到過就重算 2 分鐘", got)
_, got = failed(TWO + "start(); p.load_json = locked; out(ETHUSDT=0); rounds(20); print(json.dumps([sent, kinds()]))")
check(got == [[], [["order_records_unread", None, None]]], "…全部平倉之後沒有一輪讀到過:不知道有哪些標的,都不送,照舊寫讀不到紀錄", got)
_, got = failed(TWO + KEEP + "rounds(1); os.utime('state/last_flatten.json', ns=(1, 1)); out(ETHUSDT=0); rounds(20); print(json.dumps([sent, kinds()]))")
check(got == [[], [["order_records_unread", None, None]]], "…讀不到的時候又按過全部平倉:它沒平成的記不進名單,都不送", got)
_, got = failed(TWO + KEEP + "rounds(1); s = open(f).read(); open(f, 'w').write(s + ' '); out(ETHUSDT=0); rounds(20); print(json.dumps([sent, kinds()]))")
check(got == [[], [["order_records_unread", None, None]]], "…讀不到之後又被改寫過:上次的名單不算數,都不送", got)
_, got = failed(TWO + "rounds(1); p.watch_hand_closes('binance', {}, ['BTCUSDT']); rounds(1); start(); p.load_json = locked; out(BTCUSDT=0, ETHUSDT=5); rounds(20); print(json.dumps([sent, kinds(), [r['error'] for r in json.load(open('manager/order_errors.json'))][-1][:9]]))")
check(got == [[["BTC", -5.0]], [["hand_close_unread", None, None]], "新倉先停，平倉照送"], "…名單是空的:平倉都照送,只停新倉,那列不帶標的", got)


def restarted(first, then, broke=""):
    """`first`, then a new process that never read the file."""
    ws, _ = failed(TWO + KEEP + first + "\nprint(json.dumps(T[0]))")
    r = subprocess.run([sys.executable, "-c", HEAD + TWO.replace("p._rebase_ledger_symbol(", "(lambda *a, **k: 0)(").replace("s['positions']['ETHUSDT'] = {'side': 'long', 'size': 3.0}", "0")
                        + f"T[0] = {_ if isinstance(_, float) else 0}; p.load_json = locked\n" + broke + then], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]


SHOW = "\nprint(json.dumps([a, sent, kinds()]))"
got = restarted("rounds(3)", "out(BTCUSDT=0, ETHUSDT=0); rounds(1); a = list(sent); rounds(3)" + SHOW)
check(got == [[], [["ETH", -2.0]], [["hand_close_unread", "BTCUSDT", None]]], "…重開後照上次的名單,2 分鐘從第一次讀不到算起、不重算", got)
got = restarted("rounds(3)", "out(ETHUSDT=0); rounds(20); a = 0" + SHOW, "os.remove(p._HAND_CLOSE_LAST_PATH)\n")
check(got == [0, [], [["order_records_unread", None, None]]], "…重開後兩份都讀不到:都不送,照舊寫讀不到紀錄", got)
FIVE, LONG = "['A@spot', 'A', 'B', 'C', 'D', 'E']", "['1000000MOGUSDT%d' % i for i in range(12)]"
for lang, names, words in (("zh", FIVE, "分不出 A、B、C 等 5 個你平掉了沒。"), ("cn", FIVE, "分不出 A、B、C 等 5 个你平掉了没。"), ("en", FIVE, "you closed A, B and 3 more. If not"),
                           ("zh", "['BTCUSDT', 'ETHUSDT']", "分不出 BTCUSDT、ETHUSDT 你平掉了沒。"), ("en", LONG, "you closed 1000000MOGUSDT0 and 11 more. If not"),
                           ("zh", LONG, "分不出 1000000MOGUSDT0、1000000MOGUSDT1、1000000MOGUSDT2 等 12 個你平掉了沒。")):
    _, got = failed(f"open('state/reply_lang', 'w').write('{lang}'); print(json.dumps([p._hand_unread_words({names}, x) for x in (False, True)]))")
    check(isinstance(got, list) and words in got[0] and all(len(x) <= 200 and "{" not in x and x.rstrip(".。").endswith("info@blave.org") for x in got)
          and "app" in got[0] and "app" not in got[1], f"…{lang} 的句子:點名中文最多三個、英文兩個,放不下再少一個,句尾完整;模擬帳戶不叫人去交易所", got)
NOSAVE = "def full(*a, **k): raise OSError(28, 'full')\nreal, seed = p._save_hand_close, p._save_ledger_seed\n"
_, got = failed(NOSAVE + "move(-5); p._save_hand_close = full; start(); target[0] = 0; rounds(1); a = list(sent); rounds(3)\nprint(json.dumps([a, sent, held(), acct()]))")
check(got == [[], [], 0.0, 5.003], "進度存不了檔,平掉就按啟動:第一輪不送平倉,讀到兩次照扣,不動用戶的", got)
_, got = failed(NOSAVE + "p._save_hand_close = full; start(); target[0] = 8; rounds(2)\nprint(json.dumps([sent, held()]))")
check(got == [[3.0], 8.0], "…用戶沒去平:照送,不會一直等", got)
_, got = failed(NOSAVE + "move(-5); p._save_hand_close = p._save_ledger_seed = full; start(); target[0] = 0; rounds(20); a = [list(sent), held()]\n"
                "p._save_hand_close, p._save_ledger_seed = real, seed; rounds(3); print(json.dumps([a, sent, held(), acct()]))")
check(got == [[[], 5.0], [], 0.0, 5.003], "帳本也存不了:扣成之前那個標的都不送,存得了就扣掉", got)
_, got = failed(NOSAVE + "p._save_hand_close = full; move(-5); rounds(3); a = held(); p._save_hand_close = real; rounds(2); print(json.dumps([a, held(), changes()]))")
check(got == [5.0, 0.0, [ROW]], "停住時記不了啟動框那列:帳先不扣,記得了才扣", got)

# the row of an order left out of a close-all says whether it was a close
ws, _ = failed("print(1)", mode="unknown")
rows = [r.get("reduce_only") for r in errs(ws) if r.get("close_all")]
check(rows == [True], "結果不明的平倉單:close_all 那列 reduce_only true", errs(ws))
REL = "move(10.003 - acct()); pid = [r['park_id'] for r in json.load(open('manager/order_errors.json')) if r.get('close_all')][0]\n%s; p.mark_park_released(pid, %s)\nprint(json.dumps([[r['filled'], r.get('still_open')] for r in json.load(open('manager/order_errors.json')) if r.get('close_all')]))"
for body, filled, want, who in (("1", False, [[False, True]], "還停著、部位還在:still_open"), ("start()", False, [[False, None]], "已啟動:不帶"),
                                ("move(-5)", False, [[False, None]], "用戶已自己平掉:不帶"), ("1", True, [[True, None]], "有成交:不帶"),
                                ("A.get_positions = lambda env, **k: 1 / 0", False, [[False, None]], "讀不到:不帶")):
    _, got = failed(REL % (body, filled), mode="unknown")
    check(got == want, f"…查到結果,{who}", got)
ws = make(["binance"], seed={"binance": 5})
put(ws, "state/order_unconfirmed.json", {"e1": {"key": "BTCUSDT", "venue": "binance", "reduce_only": False, "signed_diff": 100.0, "client_order_id": "x-e1", "venue_symbol": "BTCUSDT", "at": 1}})
press(ws)
check([r.get("reduce_only") for r in errs(ws) if r.get("close_all")] == [False], "結果不明的開倉單:false", errs(ws))

# 全部平倉 while a fill is missing from the book (tests/check_order_log_torn.py ⑤; audit A2): by what the account says, before
# any 啟動下單 put it right
CUTS = """
def cut(want):
    real = p._append_reconciler_log
    def half(order, strict=False):
        with open("manager/orders.jsonl", "a") as f: f.write('{"ts": "2027')
    target[0] = want; p._append_reconciler_log = half; rounds(1); p._append_reconciler_log = real
rounds(1)
"""


def missed(body, user=5.003, noted=True):
    ws = make(["binance"], seed={"binance": 5})
    seed = get(ws, "manager/ledger_seed.json")
    for r in seed["symbols"].values():
        r["ts"] = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    put(ws, "manager/ledger_seed.json", seed)
    put(ws, "sim/binance.json", {"positions": {"BTCUSDT": {"side": "long", "size": 5 + user}}})
    r = subprocess.run([sys.executable, "-c", HEAD.replace('"size": acct() * 100.0}', '"size": acct() * 100.0, "qty": acct()}') + CUTS + body], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    if r.returncode:
        return r.stderr[-900:]
    if not noted and os.path.exists(os.path.join(ws, "state/book_check.json")):
        os.remove(os.path.join(ws, "state/book_check.json"))
    press(ws)
    b = subprocess.run([sys.executable, "-c", HEAD + "print(json.dumps(held()))"], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    said = [e["symbol"] for e in errs(ws) if "帳本可能少記一筆" in e["error"] and e.get("kind") == "close_book_unclear" and e["error"].startswith("close-all: 這個標的沒有平倉：")]
    return [round(get(ws, "sim/binance.json")["positions"]["BTCUSDT"]["size"], 9), json.loads(b.stdout), said]


for body, user, noted, want, who in (
        ("cut(0); rounds(3)", 5.003, True, [5.003, 0.0, []], "出場 5 沒記到:不再送,用戶的還在"),
        ("cut(0)", 5.003, True, [5.003, 0.0, []], "…還沒有任何一輪找到那行就按:一樣"),
        ("cut(8); rounds(3)", 5.003, True, [5.003, 0.0, []], "加碼 3 沒記到:平 8,不留 3"),
        ("cut(8); rounds(3); move(-2)", 5.003, True, [5.003, 0.0, []], "…用戶停住中平掉 2:平剩的 6"),
        ("cut(8); rounds(3); move(4)", 5.003, True, [9.003, 0.0, []], "…用戶停住中自己買 4:只平 8"),
        ("cut(0)", 7.003, False, [7.003, 5.0, ["BTCUSDT"]], "不知道用戶有多少、帳戶比帳本多:不送,寫一列"),
        ("cut(8)", 0, False, [8.0, 5.0, ["BTCUSDT"]], "…加碼沒記到也一樣"),
        ("rounds(1); open('manager/orders.jsonl', 'a').write('{')", 0, False, [0.0, 0.0, []], "…帳戶剛好等於帳本:照平")):
    got = missed(body, user, noted)
    check(got == want, f"成交少記一筆時按全部平倉,{who}", got)

# every sentence whole in the three languages: the file cuts at 200 characters, the close-all prefix among them
ws = make(["binance"], seed={"binance": 5})
shutil.copy(os.path.join(ROOT, "manager", "reconciler.py"), os.path.join(ws, "manager"))
out = subprocess.run([sys.executable, "-c", "import json, sys\nsys.path[:0] = ['.', 'manager']\nimport flatten as f, reconciler as rec, lib.portfolio as p\n"
                      "close = {'x': {'legs': [{'queued_until': 1}]}}\nsay = {k: {l: 'close-all: ' + t for l, t in v.items()} for k, v in f._CLOSE_SAY.items()}\nsay.update(p._ACCOUNT_SAY)\nsay.update({k + ' paper': v for k, v in p._PAPER_SAY.items()})\n"
                      "for v in ('capital', 'president', 'sinopac', 'fubon'):\n    say[v] = {}\n    for lang in ('zh', 'cn', 'en'):\n        p._machine_lang = lambda: lang\n        say[v][lang] = rec._hold_words(v, close)\n"
                      "print(json.dumps(say))"], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
say = json.loads(out.stdout.strip().splitlines()[-1]) if out.returncode == 0 else {}
check(len(say) == 15 and all(set(v) == {"zh", "cn", "en"} and len(set(v.values())) == 3 and max(map(len, v.values())) <= 200 for v in say.values()),
      "帳本這幾句三種語言都有、都在 200 字元內", out.stderr[-500:] or {k: {l: len(t) for l, t in v.items()} for k, v in say.items()})

# …not to be told apart, and the signal flips: the new side nets into the missed lots on a one-way account. By the book from
# there: one close, one entry, and an exit that never closes more than there is
FLIP = """
def signed(env, s, direction, qty, client_order_id=None, reduce_only=False):
    if reduce_only and direction == "short" and acct() >= 0: raise RuntimeError("reduce-only refused: no short")
    d = qty * (1 if direction == "long" else -1) * (-1 if reduce_only else 1)
    move(d); sent.append(round(d, 9)); return {"executed_qty": qty, "avg_price": 100.0, "status": "filled"}
O.place_market_order = signed
p.aggregate_portfolio = lambda *a, **k: {"BTCUSDT": {"side": "long" if target[0] > 0 else "short", "size": abs(target[0]) * 100.0, "exchange": "binance", "contributors": []}} if target[0] else {}
p._beside_of = lambda symbol, diff=0.0: {"own": None, "diff": diff}
cut(8); rounds(3); start(); guard.release_memory_halt(); rounds(4); a = [list(sent), acct()]
target[0] = -3; rounds(3); b = [list(sent), acct(), held()]
target[0] = 0; rounds(4); print(json.dumps([a, b, sent, acct(), held()]))
"""
for user, out, end in ((5.003, [3.0], 8.003), (0, [], 0.0)):
    ws = make(["binance"], seed={"binance": 5})
    seed = get(ws, "manager/ledger_seed.json")
    for r in seed["symbols"].values():
        r["ts"] = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    put(ws, "manager/ledger_seed.json", seed)
    put(ws, "sim/binance.json", {"positions": {"BTCUSDT": {"side": "long", "size": 5 + user}}})
    r = subprocess.run([sys.executable, "-c", HEAD.replace('"size": acct() * 100.0}', '"size": acct() * 100.0, "qty": acct()}') + CUTS + FLIP], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    got = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]
    check(got == [[[3.0], 8 + user], [[3.0, -5.0, -3.0], user, 3.0], [3.0, -5.0, -3.0, *out], end, 0.0],
          f"加碼 3 沒記到又分不出來、用戶自己有 {user},訊號反手:平帳本的 5、開反向 3 各一次,出場不多平", got)

# who waits for a new signal is the reconciler's: the user's own 全部平倉 goes out whatever state/signal_gate.json is
ws = make(["binance"], seed={"binance": 5})
put(ws, "sim/binance.json", {"positions": {"BTCUSDT": {"side": "long", "size": 10.003}}})
with open(os.path.join(ws, "state/signal_gate.json"), "w") as f:
    f.write("{")
press(ws)
check(abs(get(ws, "sim/binance.json")["positions"]["BTCUSDT"]["size"] - 5.003) < 1e-9, "等新訊號的紀錄壞掉:用戶按的全部平倉照送", get(ws, "sim/binance.json"))

# what the pages get
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runtime"))
import portfolio_reporter as pr  # noqa: E402
pr.WORKSPACE_STATE = os.path.join(ws, "state")
row = {"venue": "binance", "symbol": "BTCUSDT", "side": "long", "from": 5.0, "to": 0.0, "unit": "base", "at": 9.0, "why": "closed_by_hand"}
put(ws, "state/hand_close.json", {"watch": {}, "changes": [row, {"venue": "binance"}, "x"]})
put(ws, "state/accounts/okx__a2/hand_close.json", {"changes": [{**row, "venue": "okx__a2"}]})
put(ws, "state/HALT", {"ts": "t"})
put(ws, "state/accounts/okx__a2/HALT", {"ts": "t"})
mine = {**row, "venue": "okx", "account": "okx__a2"}
check(pr.halt_state()["book_changes"] == [row, mine] and pr._account_halt("okx__a2", True)["book_changes"] == [mine], "回報:整台停時列出每個帳戶的,單一帳戶停時只列它的", (pr.halt_state(), pr._account_halt("okx__a2", True)))
os.remove(os.path.join(ws, "state/HALT"))
check("book_changes" not in pr.halt_state(), "沒停就不回報", pr.halt_state())

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
