"""What the account loses by no order of the bot's comes off the bot's book, and is not bought again before a new signal
(lib/portfolio.follow_account; Wei 12-24).

The real portfolio.reconcile, venue_wiring and manager/flatten.py on a fake Binance (tests/_flatten_world.py), no network."""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, ROOT, get, make, press, put  # noqa: E402

fails = 0
CLOSE_ALL = ["long", 5.0, True]   # one reduce-only order for the whole book


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


HEAD = '''
import json, os, sys, time, importlib
sys.path[:0] = ['.', 'manager']
import lib.portfolio as p
from lib import guard, venue_wiring as w
simf, T, sent, kicks, told = f"sim/{os.environ.get('BLAVE_ACCOUNT') or 'binance'}.json", [time.time() + float(os.environ.get("LATER", 0))], [], [], []
O, A = importlib.import_module("lib.order_binance"), importlib.import_module("lib.account_binance")
def acct(): return float(json.load(open(simf))["positions"]["BTCUSDT"]["size"])
def move(d):
    s = json.load(open(simf)); s["positions"]["BTCUSDT"]["size"] = round(s["positions"]["BTCUSDT"]["size"] + d, 9); json.dump(s, open(simf, "w"))
O.get_mark_price = lambda env, s: 100.0
O.get_contract_rules = lambda env, s: {"step": 0.001, "contract_value": 1.0}
O.get_position_mode = lambda env: "oneway"
def place(env, s, direction, qty, client_order_id=None, reduce_only=False):
    q = min(qty, acct()) if reduce_only else qty
    d = -q if reduce_only or direction == "short" else q
    move(d); sent.append(round(d, 9))
    return {"executed_qty": q, "avg_price": 100.0, "status": "filled"}
O.place_market_order = place
w.instrument_gate = lambda *a, **k: None
again = p._follow_again
p._follow_again = lambda venue, read=True, wait=61: kicks.append(read if wait == 61 else wait)
def sig(v, *names, **more):
    for n in names or ("s1",):
        json.dump({"symbol": "BTCUSDT", "position": v, "updated_at": T[0], **more}, open(f"strategies/{n}/state.json", "w"))
def rounds(n, dt=70):
    for _ in range(n):
        T[0] += dt; p.time.time = lambda: T[0]
        try: p.reconcile(w.auto_get_positions, w.auto_place_order, threshold=10, send_telegram_fn=told.append)
        except RuntimeError as e: assert "unreadable" in str(e), e
def held(): return (p.ledger_positions().get("BTCUSDT") or {}).get("qty") or 0.0
def load(f, d=None):
    try: return json.load(open(f))
    except FileNotFoundError: return d
gate = lambda: load("state/signal_gate.json", {})
said = lambda: [[r["qty"], r["left"], r["mixed"], r["paused"], r["unit"]] for r in load("manager/order_errors.json", []) if r.get("kind") == "ledger_short"]
owns = lambda: [r.get('own') for r in load('manager/order_errors.json', []) if r.get('kind') == 'ledger_short']
checks = lambda: [r.get('check') for r in load('manager/order_errors.json', []) if r.get('kind') == 'ledger_short']
changes = lambda: [[c["symbol"], c["from"], c["to"]] for c in p._load_hand_close()[1]]
now = lambda: [sent[:], acct(), held()]
'''


def world(user=5.0, book=5.0, names=("s1",), signal=1.0, account=None):
    acct = account or "binance"
    ws = make([acct], seed={acct: book})
    seed = get(ws, "manager/ledger_seed.json")
    for r in seed["symbols"].values():
        r["ts"] = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    put(ws, "manager/ledger_seed.json", seed)
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {n: acct for n in names}, "amounts": {n: 500.0 / len(names) for n in names}})
    for n in names:
        put(ws, f"strategies/{n}/state.json", {"symbol": "BTCUSDT", "position": signal})
    put(ws, f"sim/{acct}.json", {"positions": {"BTCUSDT": {"side": "long", "size": book + user}}})
    return ws


def run(body, ws=None, env=None, **kw):
    ws = ws or world(**kw)
    r = subprocess.run([sys.executable, "-W", "ignore", "-c", HEAD + body], cwd=ws, env={**ENV, **(env or {}), "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]


OUT = "\nprint(json.dumps(out))"

got = run("rounds(5); out = now() + [gate(), said(), len(kicks)]" + OUT)
check(got == [[], 10.0, 5.0, {}, [], 1], "什麼都沒變:不動、不說;只在還不知道用戶有多少時多催一輪", got)

got = run("rounds(3); move(-5); rounds(1); a = now(); rounds(1); b = now(); rounds(20); c = now() + [gate(), said()]; sig(0.0); rounds(3); d = now()\n"
          "sig(1.0); rounds(3); out = [a, b, c, d, now(), gate(), len(said())]" + OUT)
check(got == [[[], 5.0, 5.0], [[], 5.0, 0.0], [[], 5.0, 0.0, {"s1": 1.0}, [[5.0, 0.0, True, False, "base"]]], [[], 5.0, 0.0], [[5.0], 10.0, 5.0], {}, 1],
      "平掉 5、用戶自己另有 5:讀到兩次才扣,不買回、說一次;出場不碰用戶的,新訊號照常進場", got)

got = run("rounds(3); move(-5); rounds(3, 25); a = held(); rounds(1, 25); out = [a, held()]" + OUT)
check(got == [5.0, 0.0], "兩次要隔滿 60 秒", got)

got = run("rounds(3); move(-3); rounds(3); a = now() + [gate(), said()]; sig(0.0); rounds(3); out = [a, now()]" + OUT)
check(got == [[[], 7.0, 2.0, {"s1": 1.0}, [[3.0, 2.0, True, False, "base"]]], [[-2.0], 5.0, 0.0]], "只少 3:扣 3、不補,出場只平剩下的 2", got)

got = run("rounds(3); move(-3); sig(0.0); rounds(1); a = now(); rounds(3); out = [a, now()]" + OUT)
check(got == [[[-2.0], 5.0, 3.0], [[-2.0], 5.0, 0.0]], "少 3 的同時出場:先平沒有疑問的 2,其餘確認後扣掉,不碰用戶的", got)

got = run("rounds(3); move(-3); sig(0.0); rounds(1); move(3); rounds(3); out = now() + [said()]" + OUT)
check(got == [[-2.0, -3.0], 5.0, 0.0, []], "…那 3 下一次又讀到了(交易所誤回):補平,不扣", got)

got = run("rounds(3); move(-5); sig(2.0); rounds(1); a = now(); rounds(5); out = [a, now()]" + OUT)
check(got == [[[], 5.0, 5.0], [[], 5.0, 0.0]], "少了的同時加碼:加碼先等,扣完也等新訊號", got)

got = run("rounds(3); move(-5); sig(-1.0); rounds(1); a = now()[1:]; rounds(1); b = [held(), gate()]; rounds(2); out = [a, b, sent[:]]" + OUT)
check(got == [[5.0, 5.0], [0.0, {}], [-5.0]], "少了的同時反手:那就是新訊號,扣完照開空單", got)

got = run("rounds(3); move(-3); rounds(1); move(-2); rounds(1); a = held(); rounds(3); out = [a, held(), said()]" + OUT)
check(got == [2.0, 0.0, [[3.0, 2.0, True, False, "base"], [2.0, 0.0, True, False, "base"]]], "兩次讀到的不一樣:先扣少的,其餘再讀兩次", got)

got = run("rounds(3); move(-5); rounds(1); move(5); rounds(1); move(-5); rounds(1); a = held(); move(5); rounds(3); out = [a, held(), said()]" + OUT)
check(got == [5.0, 5.0, []], "少一次、恢復、又少一次:不算連續", got)

got = run("rounds(3); s = json.load(open(simf)); json.dump({**s, 'mode': 'unread'}, open(simf, 'w')); rounds(5); json.dump(s, open(simf, 'w')); rounds(3); out = now() + [said()]" + OUT)
check(got == [[], 10.0, 5.0, []], "帳戶讀不到:不動", got)

got = run("own = lambda: {'BTCUSDT': {'side': 'long', 'size': acct() * 100.0}}; w.auto_get_positions = own; rounds(3); move(-5); rounds(5); out = now() + [said()]" + OUT)
check(got == [[], 5.0, 5.0, []], "手寫的 get_positions 沒給各方向的量:不動", got)

got = run("rounds(3); move(-0.02); rounds(5); out = [held(), said()]" + OUT)
check(got == [5.0, []], "只差 0.4%(有的交易所口數是用金額換算的):不動", got)

# the user's own trades that take nothing from the bot
got = run("rounds(3); move(3); rounds(5); a = held(); move(-3); rounds(3); out = [a, held(), said()]" + OUT)
check(got == [5.0, 2.0, [[3.0, 2.0, True, False, "base"]]], "用戶加碼不動;之後少掉的算 Blave 的(Wei 裁)", got)
got = run("rounds(3); move(3); rounds(1); move(-3); rounds(5); out = [held(), said()]" + OUT)
check(got == [5.0, []], "多出來的只讀到一次就回去:不算過,不扣", got)

HEDGE = "far = [0.0]; one = A.get_positions; A.get_positions = lambda env, **k: one(env, **k) + ([{'symbol': 'BTCUSDT', 'side': 'short', 'size': far[0], 'mark_price': 100.0}] if far[0] else [])\n"
got = run(HEDGE + "rounds(3); far[0] = 4.0; rounds(5); a = held(); far[0] = 0.0; rounds(5); b = held(); move(-5); rounds(3); out = [a, b, held()]" + OUT)
check(got == [5.0, 5.0, 0.0], "雙向持倉:用戶開、平另一邊都不扣,平同一邊才扣", got)

# the book alone goes up, or an order's fill is still to be booked
got = run("rounds(3); move(3); rounds(3); p._rebase_ledger_symbol('BTCUSDT', 'binance', None, qty=8.0, cost=800.0); sig(1.6); rounds(5); out = now() + [said()]" + OUT)
check(got == [[], 13.0, 8.0, []], "成交晚補進帳本:帳戶沒少,不扣", got)
got = run("rounds(3); real = p._settle_parked; p._settle_parked = lambda *a, **k: {'BTCUSDT': 0.0}; move(-3); rounds(5); a = held(); p._settle_parked = real; move(3); rounds(3); out = [a, held(), said()]" + OUT)
check(got == [5.0, 5.0, []], "結果不明的單還停著(可能就是它成交的):不動", got)
got = run("rounds(3); os.makedirs('state/execution/inflight', exist_ok=True); json.dump({'key': 'BTCUSDT#twap', 'style': 'twap', 'signed_diff': -1}, open('state/execution/inflight/x.json', 'w'))\n"
          "move(-3); rounds(5); a = held(); os.remove('state/execution/inflight/x.json'); move(3); rounds(3); out = [a, held(), said()]" + OUT)
check(got == [5.0, 5.0, []], "分批、追價還在跑:不動", got)
got = run("rounds(3); real = p.ledger_positions; p.ledger_positions = lambda *a, **k: {s: {**r, 'netted': 2.0} for s, r in real(*a, **k).items()}; rounds(1); move(-5); rounds(5); out = [held(), said(), kicks]" + OUT)
check(got == [5.0, [], [False]], "進場時跟用戶的反向部位互抵過:分不出來,不扣、不等、不一直催", got)
got = run("rounds(3); f = 'manager/orders.jsonl'; open(f, 'a').close(); os.utime(f, (T[0] + 500, T[0] + 500)); move(-5); rounds(5); out = [held(), said()]" + OUT)
check(got == [5.0, []], "讀帳戶之後才記進去的成交:那次不算數", got)

got = run("rounds(3); move(-10); rounds(4); sig(0.0); rounds(2); out = now() + [said()]" + OUT)
check(got == [[], 0.0, 0.0, [[5.0, 0.0, False, False, "base"]]], "帳戶全空(強平、停損觸發):最多扣到 0,帳戶裡沒有多的就不提自己那份", got)
got = run("rounds(4); out = now() + [said(), gate()]" + OUT, user=-2.0)
check(got == [[], 3.0, 3.0, [[2.0, 3.0, False, False, "base"]], {"s1": 1.0}], "更新前帳戶就比帳本少 2:一樣讀兩次再扣", got)

# a third kind of lots on the symbol — a Type B strategy's, the AI's, sent through an order lib by another process: whose went
# cannot be told, the book stays and the user is told
SIDE = """
import subprocess
def side(d, intent, symbol='BTC-USDT'):   # as an order lib does, right before its request
    subprocess.run([sys.executable, '-c', f"import sys; sys.path.insert(0, '.'); from lib import guard; "
                    f"guard.audit('order_attempt', symbol={symbol!r}, intent={intent!r})"], check=True)
    move(d)
unsure = lambda: [r['side'] for r in load('manager/order_errors.json', []) if r.get('kind') == 'ledger_short_unsure']
"""
got = run(SIDE + "rounds(3); side(3, 'entry'); rounds(3); a = unsure(); move(-3); rounds(1); b = now(); rounds(5); out = [a, b, now(), gate(), said(), unsure()]" + OUT)
check(got == [[], [[], 10.0, 5.0], [[], 10.0, 5.0], {}, [], ["long"]], "另一支程式買過這個標的,之後少了 3:帳本不動、組合照跑,只說一次", got)
got = run(SIDE + "side(3, 'entry'); rounds(3); move(-5); rounds(3); move(-1); rounds(3); a = [held(), len(unsure())]; sig(0.0); rounds(2); out = [a, now()]" + OUT)
check(got == [[5.0, 1], [[-5.0], 2.0, 0.0]], "…一天內又少:不再說;出場照舊平帳本那 5", got)
got = run(SIDE + "side(3, 'entry'); rounds(3); move(-5); rounds(3); move(-1); T[0] += 90000; p.time.time = lambda: T[0]; rounds(4); move(-1); rounds(4); out = [held(), len(unsure())]" + OUT)
check(got == [5.0, 2], "…隔一天再少:再說一次", got)
got = run(SIDE + "rounds(3); side(-5, 'reduce'); rounds(3); out = now() + [gate(), len(said())]" + OUT)
check(got == [[], 5.0, 0.0, {"s1": 1.0}, 1], "叫 AI 用下單程式平掉、沒有用它買過:照扣、等新訊號", got)
got = run(SIDE + "side(3, 'entry', 'ETH-USDT'); rounds(3); move(-3); rounds(3); out = [held(), unsure()]" + OUT)
check(got == [2.0, []], "…別的標的的單不算", got)
FULL = "rounds(3); f = 'state/side_orders.jsonl'; open(f, 'w').write({text!r}); os.chmod(f, {mode}); side(3, 'entry'); rounds(3); move(-3); rounds(4); out = [held(), unsure(), len(open(f).read().splitlines())]"
got = run(SIDE + FULL.format(text="", mode=0o444) + OUT)
check(got == [5.0, ["long"], 0], "…那筆記不進 side_orders.jsonl:照樣算分不出來,不扣", got)
got = run(SIDE + "rounds(3); f = 'state/side_orders.jsonl'; os.mkdir(f); move(-3); rounds(4); out = [held(), unsure()]" + OUT)
check(got == [5.0, ["long"]], "…那個檔讀不到:每個標的都算分不出來,只說不扣", got)
got = run(SIDE + FULL.format(text='{"symbol": "ETH', mode=0o644) + OUT)
check(got == [5.0, ["long"], 2], "…檔案停在寫到一半的一行:下一筆另起一行,不會跟著不見", got)
got = run(SIDE + "side(0, 'entry'); side(0, 'entry'); side(0, 'entry', 'ETHUSDT'); out = len(open('state/side_orders.jsonl').readlines())" + OUT)
check(got == 2, "一個標的只記一行", got)
AGE = "s = open('state/side_orders.jsonl').read(); d = json.loads(s.splitlines()[0])['day']; open('state/side_orders.jsonl', 'w').write(s.replace(d, '2026-01-02'))\n"
got = run(SIDE + "side(3, 'entry')\n" + AGE + "rounds(3); side(-3, 'reduce'); rounds(6); a = [held(), unsure()]; move(-2); rounds(3); out = [a, held(), len(said())]" + OUT, user=0.0)
check(got == [[5.0, ["long"]], 3.0, 1], "另一支程式平光、帳戶跟帳本一樣過一次:回到正常,之後少了照扣", got)
got = run(SIDE + "side(3, 'entry')\n" + AGE + "rounds(3); side(-3, 'reduce'); rounds(6); side(3, 'entry'); rounds(3); move(-3); rounds(4); out = [held(), len(said())]" + OUT, user=0.0)
check(got == [5.0, 0], "…它又買:又分不出來,不扣", got)
got = run(SIDE + "side(3, 'entry'); rounds(3); side(-3, 'reduce'); rounds(6); move(-2); rounds(3); out = [held(), len(said())]" + OUT, user=0.0)
check(got == [5.0, 0], "…它今天才送過單(可能還掛著):一樣也不算", got)
got = run("rounds(2); out = load('manager/last_reconcile.json')['ledger']['BTCUSDT']" + OUT)
check([got.get(i) for i in ("qty", "held")] == [5.0, 10.0], "對帳快照:帳本那列帶同一次讀到的帳戶數量", got)
got = run("rounds(3); sig(2.0); rounds(1); out = [sent[:], os.path.exists('state/side_orders.jsonl')]" + OUT)
check(got == [[5.0], False], "自動下單自己送的不記", got)
OLD = "guard.books_own_fills(); guard.audit('order_attempt', symbol='BTCUSDT', intent='entry')\n"   # sent before anyone noted whose
got = run(SIDE + OLD + "rounds(3); move(-3); rounds(3); a = [held(), unsure()]; move(-2); rounds(3); b = load('state/book_check.json')['unsure']; move(4); rounds(3); move(-4); rounds(3); out = [a, b, held(), len(said())]" + OUT)
check(got == [[5.0, ["long"]], [], 1.0, 1], "更新前就有、認不出是誰的:只說不扣;帳戶跟帳本一樣過一次之後就分得出來,照扣", got)
got = run(SIDE + OLD + "rounds(6); out = [held(), unsure()]" + OUT, user=-2.0)
check(got == [5.0, ["long"]], "…更新時帳戶就比帳本少:說一次、不扣", got)
got = run(SIDE + OLD + "rounds(3); move(-3); rounds(3); out = [held(), unsure()]" + OUT, user=0.0)
check(got == [2.0, []], "…更新時帳戶跟帳本一樣:分得出來,照扣", got)
got = run(SIDE + OLD + "rounds(3); p.reset_venue_book('binance', 'test'); rounds(5); a = held(); move(-3); rounds(3); out = [a, held(), unsure()]" + OUT, user=0.0)
check(got == [5.0, 2.0, []], "…之後帳本重置:不拿更新前的單再算一次", got)

# the name an order goes out under is not always the book's: US stock perps, StockCoin. Real order libs' conversions on the
# exchanges' real lists (tests/fixtures/stock_perps_lists.json)
NAMES = '''
from lib import account_bitget, account_bybit, order_bingx, stock_perps as sp
FX = json.load(open("lists.json"))
def binance(up=True): sp._binance.update(rows={s: (t, b) for s, t, b in FX["binance"]} if up else None, at=9e12, failed_at=9e12)
binance()
order_bingx._contracts.update(at=9e12, rows=[{"symbol": s, "asset": a, "displayName": d} for s, a, d, _ in FX["bingx"]])
account_bybit._linear_list.update(at=9e12, rows=[{"symbol": s, "symbolType": t, "underlyingTicker": u, "marketRegion": r} for s, t, u, r in FX["bybit"]])
account_bitget._instruments.update(at=9e12, rows=[{"symbol": "AMDSTOCKUSDT", "symbolType": "stock", "instrumentType": "stock", "baseCoin": "AMDSTOCK"}])
B = {"qty": 5.0, "side": "long", "size": 500.0, "netted": 0.0}
p.book_venue = lambda *a: VID
p.ledger_positions = lambda *a, **k: {NAME: B} if B["qty"] else {}
p._take_off_book = lambda s, v, b, left, **k: B.update(qty=left, size=left * 100.0)
def send(raw, noted=True):   # noted False: sent before anyone noted whose
    guard._books_fills = not noted
    guard.audit("order_attempt", symbol=raw, intent="entry")
def look(n, have):
    for _ in range(n):
        T[0] += 70; p.time.time = lambda: T[0]
        w.READ_SIDES.update(at=T[0], rows={NAME: {"long": have}})
        p.follow_account({NAME: {"side": "long", "size": have * 100.0}}, {}, set(), False, VID, T[0])
        p.tell_ledger_shorts(VID)
res = lambda: [B["qty"], unsure()]
'''


def named(vid, name, body):
    ws = world()
    for f in ("order_bybit.py", "account_bybit.py"):   # the world has its own in their place
        shutil.copy(os.path.join(ROOT, "lib", f), os.path.join(ws, "lib", f))
    shutil.copy(os.path.join(ROOT, "tests", "fixtures", "stock_perps_lists.json"), os.path.join(ws, "lists.json"))
    return run(f"VID, NAME = {vid!r}, {name!r}\n" + SIDE + NAMES + body + "\nout = res()" + OUT, ws)


NOT_TOLD, TAKEN = [5.0, ["long"]], [2.0, []]
for vid, name, raw, other in (("bingx", "NVDAUSDT", "NCSKNVDA2USD-USDT", "NCSKTSLA2USD-USDT"), ("bybit", "AMDUSDT", "AMDSTOCKUSDT", "NOKIAUSDT"),
                              ("bitget", "AMDUSDT", "AMDSTOCKUSDT", "BTCUSDT"), ("stockcoin", "BTCUSDT", "BTC-PERP-USDT", "ETH-PERP-USDT")):
    got = named(vid, name, f"look(3, 8); send({raw!r}); look(3, 11); look(3, 8)")
    check(got == NOT_TOLD, f"{vid} 上叫 {raw} 的 {name}:另一支程式買過就不扣", got)
    got = named(vid, name, f"send({raw!r}, noted=False); look(3, 8); look(3, 5)")
    check(got == NOT_TOLD, "…更新前就送的單也認得", got)
    got = named(vid, name, f"send({other!r}, noted=False); look(3, 8); send({other!r}); look(3, 5)")
    check(got == TAKEN, "…別檔的單不算它的:照扣", got)
for vid, name, raw in (("bingx", "NVDAUSDT", "NCSKNVDA2USD-USDT"), ("bybit", "AMDUSDT", "AMDSTOCKUSDT")):
    got = named(vid, name, f"look(3, 8); send({raw!r}); binance(False); look(3, 5)")
    check(got == NOT_TOLD, f"{vid} 的名字換算讀不到:當分不出來,不扣、說一次", got)
    got = named(vid, name, f"send({raw!r}, noted=False); binance(False); look(3, 8); binance(); look(3, 5)")
    check(got == NOT_TOLD, "…第一輪比對時讀不到:一樣", got)
FAIL = "asked = []\ndef no(env): asked.append(1); raise RuntimeError('busy')\norder_bingx._contract_rows = no\n"
got = named("bingx", "BTCUSDT", FAIL + "send('NCSKNVDA2USD-USDT'); send('NCSKTSLA2USD-USDT'); look(3, 8); look(3, 5)")
check(got == TAKEN, "…幣不會被改名:股票的名字讀不到,不影響 BTC,照扣", got)
got = named("bingx", "NVDAUSDT", FAIL + "send('BTC-USDT'); look(3, 8); look(3, 5)")
check(got == TAKEN, "…只下過幣:不用讀那份清單", got)
got = named("bingx", "NVDAUSDT", FAIL + "look(3, 8); send('NCSKNVDA2USD-USDT'); send('NCSKTSLA2USD-USDT'); look(1, 8); assert len(asked) == 1, asked; look(3, 5)")
check(got == NOT_TOLD, "…一輪只問一次,不一檔一檔等", got)

# what was bought since the last look is not what went (audit 029-book-follows M1)
got = run("guard.trip_halt('x', 'web'); rounds(3); move(-10); guard.clear_halt('web'); rounds(4); out = now() + [said()]" + OUT, user=10.0, book=0.0)
check(got == [[5.0], 5.0, 5.0, []], "帳本是 0、用戶平掉自己的 10,接著 Blave 買 5:不扣", got)
got = run("rounds(3); sig(0.0); rounds(1); move(-10); sig(1.0); rounds(5); out = now() + [said()]" + OUT, user=10.0)
check(got == [[-5.0, 5.0], 5.0, 5.0, []], "出場之後用戶平掉自己的,接著又進場:不拿出場前的帳本比", got)
got = run("rounds(3); p.reset_venue_book('binance', 'test'); move(-10); rounds(5); out = now() + [said()]" + OUT)
check(got == [[5.0], 5.0, 5.0, []], "帳本重置(換帳戶)後進場:不拿舊帳戶的比", got)

# the whole account reads empty
got = run("rounds(3); move(-10); rounds(3); a = held(); rounds(1); out = [a, held()]" + OUT)
check(got == [5.0, 0.0], "整個帳戶都空了:等三分鐘、至少三次才扣", got)
got = run("rounds(3); move(-10); rounds(2, 90); a = held(); rounds(1, 90); out = [a, held()]" + OUT)
check(got == [5.0, 0.0], "…三次、滿三分鐘:扣", got)
got = run("rounds(3); move(-10); rounds(2, 200); a = held(); rounds(1, 200); out = [a, held()]" + OUT)
check(got == [5.0, 0.0], "…只讀到兩次,隔再久也不扣", got)
got = run("rounds(3); move(-10); rounds(2); move(10); rounds(4); out = now() + [said()]" + OUT)
check(got == [[], 10.0, 5.0, []], "…兩分鐘後又讀得到:不扣", got)

# a side that reads 0 may be the read, not the account: an exit does not wait for it. It goes at the book's quantity, reduce-only, and the
# exchange fills it or has nothing to close. Entries wait all the same. Not at the TW brokers, which have no reduce-only order
# (check_capital_ledger_paths, check_flatten_tw_parked_book: they send nothing on such a read), nor spot, which this rule leaves alone
BLIND = """
blind, tries, answer = [False], [], ['ok']
real_get, real_place = A.get_positions, O.place_market_order
A.get_positions = lambda env, **k: [] if blind[0] else real_get(env, **k)
NONE_THERE = RuntimeError('[order_reject:reduce_only_rejected] Binance error -2022: ReduceOnly Order is rejected.')
def place(env, s, direction, qty, client_order_id=None, reduce_only=False):
    tries.append([direction, qty, reduce_only])
    if answer[0] != 'ok': raise answer[0]
    if reduce_only and not acct(): raise NONE_THERE
    return real_place(env, s, direction, qty, client_order_id, reduce_only)
O.place_market_order = place
CLOSE = ['long', 5.0, True]
rows = lambda: [r.get('kind') for r in load('manager/order_errors.json', [])]
bad = lambda: [m for m in told if m.startswith('⚠')]
"""
got = run(BLIND + "rounds(3); blind[0] = True; rounds(1); a = now(); sig(0.0); rounds(1); b = now(); rounds(5); blind[0] = False; rounds(3); out = [a, b, now(), tries == [CLOSE], rows()]" + OUT)
check(got == [[[], 10.0, 5.0], [[-5.0], 5.0, 0.0], [[-5.0], 5.0, 0.0], True, []], "整個帳戶誤讀成空的時候出場:平倉單照送、只減倉,成交記一次,之後不再扣", got)
got = run(BLIND + "rounds(3); blind[0] = True; rounds(3); a = held(); rounds(1); b = held(); sig(0.0); rounds(1); out = [a, b, now(), len(tries)]" + OUT, user=0.0)
check(got == [5.0, 0.0, [[], 5.0, 0.0], 0], "…誤讀滿三分鐘已經扣掉,之後才出場:帳本是 0,沒有單可送(扣帳的規則,不在這裡解)", got)
got = run(BLIND + "rounds(3); blind[0] = True; rounds(2, 95); sig(0.0); rounds(1, 95); out = now() + [tries == [CLOSE], rows()]" + OUT, user=0.0)
check(got == [[-5.0], 0.0, 0.0, True, []], "…誤讀已經超過三分鐘、該扣的那一輪才出場:先送平倉單,停損送得出去", got)
got = run(BLIND + "rounds(3); move(-5); rounds(2, 95); sig(0.0); rounds(1, 95); a = held(); rounds(1); out = [a, held(), len(tries), said(), rows(), bad()]" + OUT, user=0.0)
check(got == [5.0, 0.0, 1, [[5.0, 0.0, False, False, "base"]], ["ledger_short"], []], "…其實真的平光了:只多問那一次,下一輪照扣", got)
got = run(BLIND + "rounds(3); move(-5); sig(0.0); rounds(2, 20); a = [held(), len(tries)]; rounds(2); b = held(); rounds(1); c = [held(), len(tries), sent[:], said(), rows(), bad(), guard.halted()]\n"
          "rounds(5); out = [a, b, c, len(tries), len(rows()), len(p._RejectBackoff(False).legs)]" + OUT, user=0.0)
check(got == [[5.0, 1], 5.0, [0.0, 3, [], [[5.0, 0.0, False, False, "base"]], ["ledger_short"], [], False], 3, 1, 0],
      "用戶真的平光了又出場:隔一分鐘以上才再送,扣帳後不送;不算下單失敗、不通知、不暫停,三分鐘後照規則扣、說一次", got)
got = run(BLIND + "rounds(3); move(-5); answer[0] = RuntimeError('BingX error 1: no idea'); sig(0.0); rounds(3, 25); a = len(tries); rounds(6, 25); out = [a, len(tries), held(), rows(), bad()]" + OUT, user=0.0)
check(got == [1, 3, 0.0, ["ledger_short"], []], "…交易所回的拒絕認不出來:隔一分鐘以上才再送,一樣不通知,三分鐘後扣", got)
got = run(BLIND + "rounds(3); blind[0] = True; answer[0] = RuntimeError('busy'); sig(0.0); rounds(1); answer[0] = 'ok'; rounds(1); out = now() + [len(tries), rows()]" + OUT)
check(got == [[-5.0], 5.0, 0.0, 2, []], "…其實是誤讀、交易所一時忙:下一次送得出去", got)
got = run(BLIND + "part = [2.0]; whole = O.place_market_order; O.place_market_order = lambda env, s, d, qty, **k: whole(env, s, d, part.pop() if part else qty, **k)\n"
          "rounds(3); blind[0] = True; rounds(2); sig(0.0); rounds(1); a = now(); rounds(1); out = [a, now(), rows()]" + OUT, user=0.0)
check(got == [[[-2.0], 3.0, 3.0], [[-2.0, -3.0], 0.0, 0.0], []], "…只成交 2:部位明明在,前面讀到的 0 都不算數,其餘下一輪再送、不扣", got)
got = run(BLIND + "rounds(3); blind[0] = True; answer[0] = RuntimeError('[order_reject:key_permission] Binance error -2015'); sig(0.0); rounds(1); out = [held(), len(rows()), len(tries)]" + OUT)
check(got == [5.0, 1, 1], "…別種認得的拒絕(金鑰不行):照一般下單失敗記一列", got)
got = run(BLIND + "zero = lambda *a, **k: tries.append(1) or {'executed_qty': 0.0, 'avg_price': 0.0, 'status': 'canceled'}; O.place_market_order = zero\n"
          "rounds(3); move(-5); sig(0.0); rounds(2); a = [len(tries), len(load('manager/last_reconcile.json')['orders']), os.path.exists('manager/orders.jsonl')]; rounds(2); out = [a, len(tries), held(), rows()]" + OUT, user=0.0)
check(got == [[2, 1, False], 3, 0.0, ["ledger_short"]], "…收了單卻一口都沒成交:一樣隔一分鐘再送,不進交易紀錄、不通知", got)
got = run(BLIND + "rounds(3); blind[0] = True; answer[0] = NONE_THERE; sig(0.0); rounds(1); answer[0] = 'ok'; rounds(1); out = now() + [len(tries), rows(), bad()]" + OUT)
check(got == [[-5.0], 5.0, 0.0, 2, [], []], "…Binance -2022 也可能是跟掛單衝突、部位還在:一分鐘後再送,送得出去", got)
got = run(BLIND + "own = lambda: {}; rounds(3); blind[0] = True; answer[0] = RuntimeError('busy'); sig(0.0); rounds(1); a = [len(tries), len(rows())]\n"
          "A.get_positions = lambda env, **k: 1 / 0; w.auto_get_positions = own; rounds(10); b = [len(tries), len(rows()), held()]; rounds(7); out = [a, b, len(rows()) > 0, held(), len(bad())]" + OUT)
check(got == [[1, 0], [11, 0, 5.0], True, 5.0, 1], "讀空一次之後都讀不到:照送,最多安靜 15 分鐘,之後照一般下單失敗記、通知;帳本不扣", got)
got = run(BLIND + "part = lambda env, s, d, q, client_order_id=None, reduce_only=False: real_place(env, s, d, min(q, 2.0), client_order_id, reduce_only)\n"
          "rounds(3); blind[0] = True; O.place_market_order = part; sig(0.0); rounds(1); a = now(); O.place_market_order = place; move(-3); answer[0] = NONE_THERE; rounds(1); b = held(); rounds(3); out = [a, b, held(), said()]" + OUT, user=0.0)
check(got == [[[-2.0], 3.0, 3.0], 3.0, 0.0, [[3.0, 0.0, False, False, "base"]]], "平倉單只成交 2:記 2,之後只扣剩下的 3,不重複扣", got)
got = run(BLIND + "part = lambda env, s, d, q, client_order_id=None, reduce_only=False: real_place(env, s, d, min(q, 2.0), client_order_id, reduce_only)\n"
          "rounds(3); blind[0] = True; O.place_market_order = part; sig(0.0); rounds(1); a = now(); rounds(2); out = [a, now(), said()]" + OUT, user=0.0)
check(got == [[[-2.0], 3.0, 3.0], [[-2.0, -2.0, -1.0], 0.0, 0.0], []], "…其實還在:每輪接著平,平到沒有為止,一口都不從帳本扣掉", got)
got = run(BLIND + "rounds(3); move(-5); sig(0.0); rounds(1); move(5); rounds(1); blind[0] = True; rounds(1); out = [len(tries), sent[:], held()]" + OUT, user=0.0)
check(got == [2, [-5.0], 0.0], "被拒過一次、部位又讀得到:之後照常平", got)
got = run(BLIND + "from lib.unconfirmed import OrderOutcomeUnknown as U\nrounds(3); blind[0] = True; answer[0] = U('no answer', venue='binance', venue_symbol='BTCUSDT', client_order_id='x-1'); sig(0.0); rounds(1); from lib import unconfirmed as uc; parked = len(uc.load()); rounds(5); out = [parked, len(tries), held()]" + OUT)
check(got == [1, 1, 5.0], "…送出後結果不明:照樣停著等查,不再送,也不扣", got)
got = run(BLIND + "rounds(3); blind[0] = True; sig(-1.0); rounds(1); a = now(); blind[0] = False; rounds(2); out = [a, now()[1:], [t[2] for t in tries], [json.loads(x).get('failed') for x in open('manager/orders.jsonl')]]" + OUT, user=0.0)
check(got == [[[-5.0], 0.0, 0.0], [-5.0, 5.0], [True, False], [None, None]], "誤讀時反手:先平,反向的進場等下一輪,兩筆都不記成失敗", got)
# the same for one symbol the read leaves out while it has the others: two reads take that off the book, not three
ONE = BLIND + """
s = json.load(open(simf)); s["positions"]["ETHUSDT"] = {"side": "long", "size": 2.0}; json.dump(s, open(simf, "w"))
A.get_positions = lambda env, **k: [r for r in real_get(env, **k) if not (blind[0] and r["symbol"] == "BTCUSDT")]
"""
got = run(ONE + "rounds(3); blind[0] = True; sig(0.0); rounds(1); a = now(); rounds(3); out = [a, now(), tries == [CLOSE], said()]" + OUT)
check(got == [[[-5.0], 5.0, 0.0], [[-5.0], 5.0, 0.0], True, []], "只漏掉一個標的、別的都在:那個標的的出場一樣照送", got)
got = run(ONE + "rounds(3); blind[0] = True; rounds(1); a = held(); sig(0.0); rounds(1); out = [a, now(), said()]" + OUT, user=0.0)
check(got == [5.0, [[-5.0], 0.0, 0.0], []], "…第二次讀、該扣的那一輪才出場:先送單", got)
got = run(ONE + "rounds(3); move(-5); sig(0.0); rounds(1); a = [held(), len(tries)]; rounds(3); out = [a, held(), len(tries), rows(), bad()]" + OUT, user=0.0)
check(got == [[5.0, 1], 0.0, 1, ["ledger_short"], []], "…那個標的真的平光了:送一次被拒,第二次讀到就扣、說一次", got)
got = run(ONE + "rounds(3); blind[0] = True; sig(2.0); rounds(1); out = now() + [len(tries)]" + OUT)
check(got == [[], 10.0, 5.0, 0], "…加碼先等", got)
got = run(BLIND + "rounds(3); blind[0] = True; sig(2.0); rounds(2); out = now() + [len(tries)]" + OUT)
check(got == [[], 10.0, 5.0, 0], "…加碼一樣先等", got)
got = run(BLIND + "rounds(3); blind[0] = True; sig(0.0); T[0] += 70; p.time.time = lambda: T[0]\n"
          "p.reconcile(w.auto_get_positions, lambda s, d, spec=None: tries.append(['plain', d]), threshold=10); out = [tries, held()]" + OUT)
check(got == [[], 5.0], "自己寫的 place_order 不收 reduce_only:不送,可能會開成反向", got)
STYLE = """
from lib import execute as X
X._get_notify = lambda: told.append
def launched(*a, **k): told.append('thread'); return False
X._launch = launched
cfg = load('manager/portfolio_config.json'); json.dump({**cfg, 'execution_default': {'type': 'twap', 'duration_min': 10}}, open('manager/portfolio_config.json', 'w'))
def rounds(n, dt=70):
    for _ in range(n):
        T[0] += dt; p.time.time = lambda: T[0]
        p.reconcile(w.auto_get_positions, X.dispatch_order, threshold=10)
"""
got = run(BLIND + STYLE + "rounds(3); blind[0] = True; sig(0.0); rounds(1); out = now() + ['thread' in told]" + OUT)
check(got == [[-5.0], 5.0, 0.0, False], "下單方式是分批:誤讀時的平倉一張市價單送完,不起執行緒", got)
got = run(BLIND + STYLE + "rounds(3); sig(0.0); rounds(1); out = now() + ['thread' in told]" + OUT)
check(got == [[], 10.0, 5.0, True], "…讀得到部位時照樣分批", got)
got = run(BLIND + "rounds(3); move(-5); blind[0] = True; sig(0.0); rounds(1); blind[0] = False; rounds(3); out = now() + [said()]" + OUT)
check(got == [[-5.0], 0.0, 0.0, []], "(已知代價)用戶平掉 Blave 那份、自己那份還在、又剛好整個誤讀:會平到他自己的", got)

# an exchange whose margin field was checked is asked about it when the whole account reads empty (account_*.position_margin)
MARGIN = BLIND + """
m, asked = [0.0], []
def position_margin(env):
    asked.append(1)
    if isinstance(m[0], Exception): raise m[0]
    return m[0]
A.position_margin = position_margin
errs = lambda: [bool(r.get('silent')) for r in load('manager/order_errors.json', []) if r.get('unseen')]
state = lambda: load('state/book_check.json')['follow'].get('BTCUSDT') or {}
"""
got = run(MARGIN + "rounds(3); n = len(asked); move(-5); rounds(3); a = held(); rounds(1); out = [n, a, held(), said(), checks(), rows()]" + OUT, user=0.0)
check(got == [0, 5.0, 0.0, [[5.0, 0.0, False, False, "base"]], [None], ["ledger_short"]], "保證金是 0:照三次、約三分鐘扣;讀得到部位時不多問", got)
got = run(MARGIN + "rounds(3); move(-5); sig(0.0); rounds(3); a = [held(), len(tries)]; rounds(1); out = [a, held(), len(tries), errs(), bad(), checks()]" + OUT, user=0.0)
check(got == [[5.0, 3], 0.0, 3, [], [], [True]], "…出場送過、被拒:不算下單失敗,扣的那則請他核對", got)
got = run(MARGIN + "rounds(3); blind[0] = True; m[0] = 30.0; sig(0.0); rounds(1); out = now() + [tries == [CLOSE], errs()]" + OUT)
check(got == [[-5.0], 5.0, 0.0, True, []], "保證金大於 0(讀錯):出場照送、數量照帳本", got)
got = run(MARGIN + "rounds(3); blind[0] = True; m[0] = 30.0; answer[0] = NONE_THERE; sig(0.0); rounds(2); a = [errs(), bad()]; rounds(1); b = [errs(), len(bad())]; rounds(10); c = [held(), len(tries), errs(), len(bad())]\n"
          "rounds(1); out = [a, b, c, held(), len(tries), said(), checks(), guard.halted()]" + OUT)
check(got == [[[True], []], [[True, False], 1], [5.0, 13, [True, False], 1], 0.0, 13, [[5.0, 0.0, False, False, "base"]], [True], False],
      "…一直被拒:每分鐘照送,第 3 次通知一次、不暫停;滿 15 分鐘才扣,請他核對", got)
for bad_answer in ("None", "RuntimeError('busy')", "float('nan')"):
    got = run(MARGIN + f"rounds(3); blind[0] = True; m[0] = {bad_answer}; answer[0] = NONE_THERE; sig(0.0); rounds(13); a = [held(), len(tries), errs(), len(bad())]; rounds(1); b = [held(), checks()]\n"
              "blind[0] = False; answer[0] = 'ok'; sig(1.0); rounds(3); out = [a, b, held()]" + OUT)
    check(got == [[5.0, 6, [True, False], 1], [0.0, [True]], 5.0], f"保證金不知道({bad_answer}):前三次隔一分鐘、之後三分鐘;滿 15 分鐘扣,新訊號照進場", got)
got = run(MARGIN + "rounds(3); blind[0] = True; m[0] = None; rounds(5); a = held(); m[0] = 0.0; rounds(1); out = [a, held(), checks()]" + OUT)
check(got == [5.0, 0.0, [None]], "…不知道之後問到 0:不從頭等", got)
got = run(MARGIN + "rounds(3); blind[0] = True; m[0] = 30.0; rounds(3); m[0] = 0.0; rounds(2); a = held(); rounds(1); out = [a, held()]" + OUT)
check(got == [5.0, 0.0], "…大於 0 之後問到 0:從那時起重新數三次", got)
got = run(MARGIN + "rounds(3); blind[0] = True; m[0] = None; answer[0] = NONE_THERE; sig(0.0); rounds(5); a = len(tries); m[0] = 30.0; rounds(3); out = [a, len(tries)]" + OUT)
check(got == [3, 6], "…不知道變成大於 0:馬上回到一分鐘一次", got)
got = run(MARGIN + "rounds(3); blind[0] = True; m[0] = 30.0; rounds(6); blind[0] = False; rounds(1); a = [i for i in ('gone', 'margin', 'short', 'exit', 'tries') if i in state()]; blind[0] = True; m[0] = 0.0; rounds(3); out = [a, held(), rows()]" + OUT)
check(got == [[], 5.0, []], "…中途讀到部位:整段作廢,從頭數", got)
got = run(MARGIN + "rounds(3); blind[0] = True; m[0] = 30.0; answer[0] = NONE_THERE; sig(0.0); rounds(14); a = len(bad()); blind[0] = False; answer[0] = 'ok'; sig(1.0); rounds(3); b = held()\n"
          "blind[0] = True; answer[0] = NONE_THERE; sig(0.0); rounds(2); c = len(bad()); rounds(1); out = [a, b, c, len(bad())]" + OUT)
check(got == [1, 5.0, 1, 2], "扣帳之後失敗次數歸零:同一天、同一個理由再連續三次,會再通知", got)
got = run(MARGIN + "O.place_market_order = lambda env, s, d, q, client_order_id=None, reduce_only=False: [tries.append(1)] and False\n"
          "rounds(3); blind[0] = True; m[0] = None; sig(0.0); rounds(3); out = [held(), len(tries), errs(), len(bad())]" + OUT)
check(got == [5.0, 3, [True, False], 1], "下單程式自己讀到 0 而沒送:一樣算沒成交,第 3 次通知", got)
got = run(BLIND + "O.place_market_order = lambda env, s, d, q, client_order_id=None, reduce_only=False: [tries.append(1)] and False\n"
          "rounds(3); blind[0] = True; sig(0.0); rounds(3); out = [held(), len(tries), rows(), bad()]" + OUT)
check(got == [5.0, 3, [], []], "…沒有量過保證金的交易所:照舊,不通知", got)
got = run(MARGIN + ONE[len(BLIND):] + "rounds(3); blind[0] = True; m[0] = 30.0; rounds(2); out = [held(), len(asked)]" + OUT)
check(got == [0.0, 0], "只漏掉一個標的:不問保證金,兩次就扣", got)
got = run(MARGIN + "vals = []\nfor v in (0.0, 0, 5.0, None, float('inf'), RuntimeError('x')):\n    m[0] = v; vals.append(w.position_margin('binance'))\ndel A.position_margin; vals.append(w.position_margin('binance')); out = vals" + OUT)
check(got == ["none", "none", "some", "unknown", "unknown", "unknown", None], "保證金的四種答案;沒有那個函式就不問", got)

# two ways round the reads of this rule: an execution already running, and a symbol whose lots cannot be told apart
SLICE = """
import threading
from lib import execute as X
def slice_():
    stop, why, seen = threading.Event(), {}, {'id': 'binance'}
    try: X._make_slice_fn('BTCUSDT', None, True, 'binance', 'sell', stop, seen, why)('BTCUSDT', 'sell', 100.0)
    except Exception as e: return [stop.is_set(), why.get('stop'), seen.get('writeoff'), bool(getattr(e, 'none_there', False))]
    return 'filled'
"""
got = run(BLIND + SLICE + "rounds(3); blind[0] = True; answer[0] = NONE_THERE; a = slice_(); T[0] += 10; b = slice_(); T[0] += 10; c = slice_(); out = [a, b, c, len(tries), held(), rows()]" + OUT)
check(got == [[True, "none_there", None, True]] * 3 + [3, 5.0, []], "分批跑到一半誤讀成空:那一片照送,被拒就停、不出聲;讀幾次都不自己註銷", got)
got = run(BLIND + SLICE + "rounds(3); blind[0] = True; answer[0] = RuntimeError('[order_reject:key_permission] -2015'); a = slice_(); answer[0] = 'ok'; out = [a, slice_()]" + OUT)
check(got == [[False, None, None, False], "filled"], "…金鑰不行照一般失敗;其實還在就成交", got)
CHASE = """
import threading
from lib import execute as X
X._get_notify = lambda: told.append
X._ZERO_AGAIN_S = 0.0
limits, limit = [], ['ok']
def place_limit(env, s, direction, qty, price, client_order_id=None, reduce_only=False, post_only=True):
    limits.append([direction, round(qty, 9), reduce_only])
    if limit[0] is False: return False
    if limit[0] != 'ok': raise limit[0]
    return {'order_id': str(len(limits))}
O.place_limit_order, O.get_bbo = place_limit, lambda env, s: {'bid': 99.9, 'ask': 100.0}
O.get_order = lambda env, s, order_id=None, client_order_id=None: {'status': 'open'}
O.cancel_order = lambda env, s, order_id=None, client_order_id=None: {'status': 'canceled'}
def chase(window=45.0):
    X._CHASE_TIMEOUT_S, stop, kick = window, threading.Event(), os.path.exists(X._KICK_PATH) and os.remove(X._KICK_PATH)
    X._chase_thread('BTCUSDT', -500.0, None, True, 'binance', [], w.auto_limit_toolkit('BTCUSDT', reduce_only=True), stop)
    return [stop.is_set(), os.path.exists(X._KICK_PATH), told[:], rows(), held()]
"""
QUIET = [True, True, [], [], 5.0]
for word, reply in (("被拒", "NONE_THERE"), ("下單程式自己讀到 0 而沒送", "False")):
    got = run(BLIND + CHASE + f"rounds(3); blind[0] = True; limit[0] = {reply}; a = chase(); T[0] += 10; b = chase(); out = [a, b, limits, tries]" + OUT)
    check(got == [QUIET, QUIET, [CLOSE_ALL, CLOSE_ALL], []], f"追價跑到一半誤讀成空、限價單{word}:停、不出聲、不改送市價,馬上再對帳一輪;隔 10 秒再讀到也不註銷", got)
got = run(BLIND + CHASE + "rounds(3); blind[0] = True; answer[0] = NONE_THERE; a = chase(0.0); T[0] += 10; b = chase(0.0); out = [a, b, limits, tries]" + OUT)
check(got == [QUIET, QUIET, [], [CLOSE_ALL, CLOSE_ALL]], "…時間到、剩下的改市價被拒:一樣停、不出聲、不註銷", got)
got = run(BLIND + CHASE + "rounds(3); blind[0] = True; O.place_market_order = lambda *a, **k: [tries.append(1)] and False; a = chase(0.0); out = [a, tries]" + OUT)
check(got == [QUIET, [1]], "…市價那張下單程式沒送:同上", got)
got = run(BLIND + CHASE + "rounds(3); blind[0] = True; limit[0] = NONE_THERE; chase(); sig(0.0); rounds(1); out = now() + [tries]" + OUT)
check(got == [[-5.0], 5.0, 0.0, [CLOSE_ALL]], "…下一輪接手:一張只減倉市價單,部位其實還在就平掉", got)
PART = """
def part(env, s, order_id=None, client_order_id=None):   # the first order fills 2; from then on the account reads empty
    if not sent: move(-2); sent.append(-2.0)
    blind[0], limit[0] = True, NONE_THERE
    return {'status': 'filled', 'executed_qty': 2.0, 'avg_price': 100.0}
O.get_order = part
"""
got = run(BLIND + CHASE + PART + "rounds(3); out = chase() + [limits, len(told)]" + OUT)
check(got[:2] == [True, True] and got[3:6] == [[], 3.0, [CLOSE_ALL, ["long", 3.0, True]]] and got[6] == 0, "…先成交 2、之後才誤讀:那 2 記進帳本,剩 3 留著", got)
# a close the key keeps from going out does not clear by itself: its row is there and told as the chase ends, and once (lib/portfolio._told_at).
# While the account shows none of it nobody can say the position is still there: at the third, and the row says so
SPEAK = "[t.join(10) for t in threading.enumerate() if t.name == 'order-notice']; "
for blind, first in (("False", False), ("True", True)):
    got = run(BLIND + CHASE + f"rounds(3); blind[0] = {blind}; answer[0] = limit[0] = RuntimeError('[order_reject:key_permission] -2015'); chase(); " + SPEAK + "sig(0.0)\n"
              "errs = lambda: [[r.get('count') or 1, r.get('silent') is True, r.get('unseen') is True, r.get('wont_clear')] for r in load('manager/order_errors.json', []) if 'key_permission' in str(r.get('error'))]\n"
              "out = [[limits, len(tries), errs(), len(told), held()]]\nfor _ in range(3): rounds(1); out.append([len(tries), errs(), len(told), held()])" + OUT)
    row = lambda n, quiet: [n, quiet, first, "key"]   # noqa: E731, B023
    want = [[[CLOSE_ALL], 0, [row(1, True)], 0, 5.0], [1, [row(2, True)], 0, 5.0], [2, [row(2, True), row(3, False)], 1, 5.0], [3, [row(2, True), row(4, False)], 1, 5.0]] if first else \
        [[[CLOSE_ALL], 0, [row(1, False)], 1, 5.0], [1, [row(2, False)], 1, 5.0], [2, [row(3, False)], 1, 5.0], [3, [row(4, False)], 1, 5.0]]
    check(got == want, f"…金鑰不行,帳戶{'讀不到' if first else '讀得到'}這個部位:{'第三次才通知' if first else '第一次就記一列、通知一次'},帳本留著;每輪照送,不再通知", got)
# the stop at the exchange fills between the round's read and the close: refused, and nothing is left. One refusal is not told, and the
# reads after it take it off the book (lib/portfolio._told_at)
RACE = """
race, real_market, real_limit = [True], O.place_market_order, O.place_limit_order
def first(real):
    def go(env, s, *a, **k):
        if race[0] and k.get('reduce_only'): race[0] = False; move(-5)
        if k.get('reduce_only') and not acct(): tries.append('none'); raise NONE_THERE
        return real(env, s, *a, **k)
    return go
O.place_market_order, O.place_limit_order = first(real_market), first(real_limit)
X._CHASE_TIMEOUT_S, X._CHASE_POLL_S, X._HALT_POLL_S = 0.0, 0.0, 0.001
twap = X.run_twap
X.run_twap = lambda sym, side, qty, dur, n, *a, **k: twap(sym, side, qty, 0, n, *a, **k)
os.makedirs('manager/executors', exist_ok=True); open('manager/executors/mine.py', 'w').write('def execute(symbol, side, usd, ctx): ctx.place_slice(usd)\\n')
c = json.load(open('manager/portfolio_config.json')); c['execution_default'] = STYLE; json.dump(c, open('manager/portfolio_config.json', 'w'))
def go(n, dt=70):
    for _ in range(n):
        T[0] += dt; p.time.time = lambda: T[0]
        p.reconcile(w.auto_get_positions, X.dispatch_order, threshold=10, send_telegram_fn=told.append)
        [t.join(20) for t in threading.enumerate() if t.name.startswith('exec-') or t.name == 'order-notice']
"""
for style in ({"type": "market"}, {"type": "chase"}, {"type": "twap", "duration_min": 2}, {"type": "custom", "module": "mine"}):
    got = run(BLIND + CHASE + RACE.replace("STYLE", json.dumps(style)) + "go(3); sig(0.0); go(8); out = [race[0], held(), acct(), told, [r for r in load('manager/order_errors.json', []) if r.get('wont_clear') or not r.get('silent') and not r.get('kind')], len(tries)]" + OUT, user=0.0)
    check(got[:5] == [False, 0.0, 0.0, [], []], f"停損剛好先成交、平倉才被拒({style['type']}):不通知,之後的讀數把它從帳本拿掉", got)
    got = run(BLIND + CHASE + RACE.replace("STYLE", json.dumps(style)) + "race[0] = False; answer[0] = limit[0] = RuntimeError('busy'); go(3); sig(0.0); go(2); race[0], answer[0], limit[0] = True, 'ok', 'ok'; go(8)\n"
              "out = [race[0], held(), acct(), [r for r in load('manager/order_errors.json', []) if r.get('wont_clear')]]" + OUT, user=0.0)
    check(got == [False, 0.0, 0.0, []], "…前兩次是別的原因失敗、第三次才碰上:一樣不說部位還在", got)
    got = run(BLIND + CHASE + RACE.replace("STYLE", json.dumps(style)) + "go(3); sig(0.0); go(8); a = held(); sig(1.0); go(3); b = held(); race[0] = True; sig(0.0); go(8)\n"
              "out = [a, b, race[0], held(), acct(), told, [r for r in load('manager/order_errors.json', []) if r.get('wont_clear')]]" + OUT, user=0.0)
    check(got == [0.0, 5.0, False, 0.0, 0.0, [], []], "…再進場之後又碰上一次:是另一個部位,不算連續", got)
SKIPS = "rounds(3); limit[0] = False; O.place_market_order = lambda *a, **k: False; out = chase()"
got = run(BLIND + CHASE + SKIPS + OUT)
check(got == [False, False, [], [None], 5.0], "…讀得到部位、下單程式說太小,金額卻遠超過最小量:留在帳本,頁面馬上有一列,還不通知", got)
got = run(BLIND + CHASE + "rules = O.get_contract_rules; O.get_contract_rules = lambda *a: {**rules(*a), 'min_qty': 6.0}; " + SKIPS + OUT)
check(got == [False, False, [], ['exit_leftover'], 0.0], "…讀得到部位、只是不到最小量:照舊當成平不掉的零頭註銷,用戶知道帳戶還有剩", got)

got = run(BLIND + SIDE + "rounds(3); side(3, 'entry'); rounds(3); blind[0] = True; answer[0] = NONE_THERE; sig(0.0); rounds(13, 70); a = [held(), len(tries), len(bad()), len(unsure())]; rounds(1); b = [held(), len(tries)]; rounds(1); c = [now()[2], said(), checks(), owns()]; rounds(4); out = [a, b, c, len(said())]" + OUT)
check(got == [[5.0, 13, 1, 1], [0.0, 13], [0.0, [[5.0, 0.0, False, False, "base"]], [True], ["yes"]], 1],
      "分不出是誰的標的出場、讀成 0:每分鐘照送,第 3 次通知;讀滿 15 分鐘都是 0 才註銷,說一次、請他核對", got)
got = run(BLIND + SIDE + "rounds(3); side(3, 'entry'); rounds(3); blind[0] = True; sig(0.0); rounds(1); out = [held(), len(tries), bad()]" + OUT)
check(got == [0.0, 1, []], "…其實還在:第一張就平掉", got)
got = run(BLIND + SIDE + "rounds(3); side(3, 'entry'); rounds(3); blind[0] = True; answer[0] = NONE_THERE; sig(-1.0); rounds(6); out = [held(), sum(not t[2] for t in tries)]" + OUT)
check(got == [5.0, 0], "…反手:平掉之前不開反向的", got)

# it fails itself: what may be gone stays out
got = run("rounds(3); move(-3); rounds(1); real = p.follow_account; p.follow_account = lambda *a: 1 / 0; sig(0.0); rounds(2); a = now(); p.follow_account = real; rounds(3); out = [a, now()]" + OUT)
check(got == [[[-2.0], 5.0, 3.0], [[-2.0], 5.0, 0.0]], "比對那段自己出錯:可能不見的那份一樣先不平", got)

# what is left on the account once a strategy is out
LEFT = """
rest = lambda: [[r['side'], r['rest']] for r in load('manager/order_errors.json', []) if r.get('kind') == 'exit_leftover']
rests = lambda: [r.get('rest') for r in load('manager/order_errors.json', []) if r.get('kind') == 'ledger_short']
algo = []
def algos(env, symbol=None):
    if algo == ['fail']: raise RuntimeError('busy')
    return [{'clientAlgoId': c, 'side': s} for c, s in algo]
O.get_open_algo_orders, O.BROKER_PREFIX = algos, 'x-YyrV4Thn'
OURS, THEIRS = ('x-YyrV4Thn19b4d2f3a11', 'SELL'), ('web_abc', 'SELL')
"""
got = run(LEFT + "rounds(3); sig(0.0); rounds(1); a = rest(); rounds(1); b = rest(); sig(1.0); rounds(2); sig(0.0); rounds(3); c = rest(); move(-5); rounds(1); move(3); sig(1.0); rounds(2); sig(0.0); rounds(2); out = [a, b, c, rest()]" + OUT)
check(got == [[], [["long", "position"]], [["long", "position"]], [["long", "position"]] * 2], "出場後帳戶還有用戶的 5:說一次;沒了再有才再說", got)
LAG = "rounds(3); lag = [0.0]; now_there = A.get_positions; A.get_positions = lambda env, **k: [dict(r, size=r['size'] + lag[0]) for r in now_there(env, **k)] or ([{'symbol': 'BTCUSDT', 'side': 'long', 'size': lag[0], 'mark_price': 100.0}] if lag[0] else [])\nsig(0.0); rounds(1); f = 'manager/orders.jsonl'; os.utime(f, (T[0], T[0]))\n"
got = run(LEFT + LAG + "lag[0] = 5.0; rounds(2, 4); a = rest(); lag[0] = 0.0; rounds(3); out = [a, rest(), acct()]" + OUT, user=0.0)
check(got == [[], [], 0.0], "…剛平掉的幾秒內,交易所還回舊的部位:不說", got)
got = run(LEFT + LAG + "rounds(2, 4); a = rest(); rounds(1, 4); out = [a, rest()]" + OUT)
check(got == [[], [["long", "position"]]], "…真的還有:成交滿 10 秒後讀到就說", got)
got = run(LEFT + LAG + "rounds(1, 4); a = kicks.count(11); rounds(1, 11); rounds(3); out = [a, kicks.count(11), rest()]" + OUT)
check(got == [1, 1, [["long", "position"]]], "…跳過的那輪排 11 秒後再看一次,看過就不再排", got)
got = run(LEFT + LAG + "rounds(1, 4); guard.trip_halt('x', 'web'); rounds(1, 4); a = rest(); rounds(1, 11); b = rest(); rounds(3); guard.clear_halt('web'); rounds(3); out = [a, b, rest()]" + OUT)
check(got == [[], [["long", "position"]], [["long", "position"]]], "…跳過、按暫停、再一輪:仍說一次", got)
got = run(LEFT + LAG + "real = p._follow_busy; p._follow_busy = lambda *a: {'BTCUSDT'}; rounds(1, 20); guard.trip_halt('x', 'web'); p._follow_busy = real; rounds(2); out = rest()" + OUT)
check(got == [["long", "position"]], "…第一次看時那個標的還有單沒結果,之後才暫停:照說", got)
got = run(LEFT + LAG + "guard.trip_halt('x', 'web'); rounds(1, 4); rounds(3); out = [kicks.count(11), rest(), load('state/book_check.json')['ran']]" + OUT)
check(got == [0, [], []], "…出場後第一次看就已經停著:不說,也不催", got)
got = run(LEFT + LAG + "rounds(1, 4); a = load('state/book_check.json')['ran']; sig(1.0); rounds(2, 4); b = load('state/book_check.json')['ran']; guard.trip_halt('x', 'web'); p.apply_ledger_writeoff('BTCUSDT', 'x'); rounds(3); out = [a, b, rest()]" + OUT)
check(got == [["BTCUSDT long"], [], []], "…又進場就重新記:之後停著時沒了,不說", got)
got = run(LEFT + LAG + "stuck = T[0] + 3; real = p._account_side; p._account_side = lambda *a: (real(*a)[0], stuck); rounds(12, 11); out = [kicks.count(11), rest()]" + OUT)
check(got == [5, []], "…讀到的一直是同一份舊的:一分鐘後不再催", got)
got = run("made = []\nclass Clock:\n    def __init__(self, s, f, a): made.append(s)\n    def start(self): pass\n    def is_alive(self): return True\n"
          "p.threading = type('t', (), {'Timer': Clock}); again('binance'); again('binance', wait=11); again('binance', wait=11); again('binance'); out = made" + OUT)
check(got == [61, 11], "61 秒的在等,11 秒的照排;同一種只排一個", got)
got = run(LEFT + "algo.append(OURS); rounds(3); sig(0.0); rounds(3); out = rest()" + OUT)
check(got == [["long", "both"]], "…還有 Blave 掛的停損:一起說", got)
got = run(LEFT + "algo.append(THEIRS); algo.append((OURS[0], 'BUY')); rounds(3); sig(0.0); rounds(3); out = rest()" + OUT)
check(got == [["long", "position"]], "…用戶掛的、另一邊的停損不算", got)
got = run(LEFT + "algo.append(OURS); rounds(3); sig(0.0); rounds(3); out = [acct(), rest()]" + OUT, user=0.0)
check(got == [0.0, [["long", "stops"]]], "…部位沒了、停損單還在", got)
got = run(LEFT + "rounds(3); sig(0.0); rounds(3); out = [acct(), rest()]" + OUT, user=0.0)
check(got == [0.0, []], "…都沒了:不說", got)
got = run(LEFT + "rounds(3); sig(0.0); rounds(3); out = [acct(), rest()]" + OUT, user=0.05)
check(got == [0.05, []], "…剩不到 10 美元:不說", got)
got = run(LEFT + "algo.append('fail'); rounds(3); sig(0.0); rounds(3); out = [rest(), sum('own_stops_unread' in x for x in open('state/audit.jsonl'))]" + OUT)
check(got == [[["long", "position"]], 1], "…停損讀不到:只講部位,留一筆紀錄", got)
got = run(LEFT + "algo.append(OURS); rounds(3); move(-5); rounds(5); a = [rests(), rest()]; sig(0.0); rounds(2); out = [a, rests(), rest()]" + OUT)
check(got == [[["both"], []], ["both"], []], "紀錄扣到 0 的那次:寫在同一則,不另外說", got)
got = run(LEFT + "rounds(3); move(-2); rounds(5); out = rests()" + OUT)
check(got == [None], "…只扣一部分:不說還有剩", got)
got = run(LEFT + "rounds(3); p._tell_left_open('BTCUSDT', 'binance'); sig(0.0); rounds(3); out = rest()" + OUT)
check(got == [], "…同一份已經用 position_left_open 說過:不再說", got)
got = run(LEFT + "rounds(3); p.reset_venue_book('binance', 'test'); sig(0.0); rounds(3); out = [acct(), rest()]" + OUT)
check(got == [10.0, []], "…帳本重置(換帳戶):不是策略出場,不說", got)
got = run(LEFT + "rounds(3); p.apply_ledger_writeoff('BTCUSDT', 'x'); guard.trip_halt('x', 'web'); rounds(3); out = rest()" + OUT)
check(got == [], "…停著(用戶按了全部平倉):不說", got)
for other in ("side(3, 'entry')", OLD.strip()):
    got = run(SIDE + LEFT + other + "\nrounds(3); sig(0.0); rounds(3); out = [held(), rest()]" + OUT)
    check(got == [0.0, []], "…分不出剩下的是誰的(可能是 Type B 還在跑的):不說", got)
for zero in ("apply_ledger_writeoff('BTCUSDT', 'x')", "_rebase_ledger_symbol('BTCUSDT', 'binance', {})"):
    got = run(LEFT + f"rounds(3); sig(0.0); p.{zero}; rounds(3); out = [acct(), rest()]" + OUT)
    check(got == [10.0, []], "…不是成交賣掉的(到期結算、殘量註銷、手動平倉結算):不說", got)
got = run(LEFT + "rounds(3); move(-7); sig(0.0); p._append_reconciler_log({'action': 'SELL', 'symbol': 'BTCUSDT', 'signed_diff': -500.0, 'exchange': 'binance', 'legs': ["
          "{'signed_diff': -500.0, 'signed_qty': -5.0, 'executed_qty': 7.0, 'reduce_only': True, 'exchange': 'binance', 'by_user': True}]}); rounds(3); out = [acct(), held(), rest()]" + OUT)
check(got == [3.0, 0.0, []], "…用戶在 Blave 按單一標的平倉、沒平完:不是策略出場,不說", got)
got = run(LEFT + "rounds(3); move(-3); p._append_reconciler_log({'action': 'SELL', 'symbol': 'BTCUSDT', 'signed_diff': -300.0, 'exchange': 'binance', 'legs': ["
          "{'signed_diff': -300.0, 'signed_qty': -3.0, 'executed_qty': 3.0, 'reduce_only': True, 'exchange': 'binance', 'by_user': True}]}); rounds(2); sig(0.0); rounds(3); out = [sent[-1], acct(), held(), rest()]" + OUT)
check(got == [-5.0, 5.0, 0.0, [["long", "position"]]], "…他只平了一部分,其餘是策略出場平的:照說", got)
PARKED = "rounds(3); move(-7); sig(0.0); p.book_unconfirmed('BTCUSDT', {{'venue': 'binance', 'signed_diff': -1000.0, 'sign': -1, 'reduce_only': True, 'parked_at': T[0]{cap}}}, {qty}, 100.0, 'venue', pid='x'); rounds(3); out = [acct(), held(), rest()]"
got = run(LEFT + PARKED.format(cap=", 'book_cap': 5.0", qty=7.0) + OUT)
check(got == [3.0, 0.0, []], "…那筆平倉的結果晚一點才查到:一樣不說", got)
got = run(LEFT + PARKED.format(cap="", qty=5.0) + OUT)
check(got == [3.0, 0.0, [["long", "position"]]], "…策略自己的平倉晚查到:照說", got)
got = run(LEFT + "p.tell_exits_left = lambda *a: 1 / 0; rounds(3); move(-5); rounds(5); out = [held(), len(said())]" + OUT)
check(got == [0.0, 1], "查還剩什麼那段自己出錯:扣帳那則照發", got)

# trading paused
got = run("rounds(3); guard.trip_halt('x', 'web'); move(-5); rounds(3); out = [held(), changes(), gate(), said()]" + OUT)
check(got == [0.0, [["BTCUSDT", 5.0, 0.0]], {}, [[5.0, 0.0, True, True, "base"]]], "停住時:扣帳、啟動框那列、通知不說不補回;等不等由用戶啟動時選", got)
got = run("rounds(3); guard.trip_halt('x', 'web'); move(-5); rounds(1); guard.clear_halt('web'); rounds(1); a = now() + [gate()]; rounds(1); out = [a, now(), [r[3] for r in said()]]" + OUT)
check(got == [[[], 5.0, 0.0, {}], [[5.0], 10.0, 5.0], [True]], "停住時就少了、確認前按了補齊部位:照他選的補", got)

# who waits
got = run("rounds(3); move(-5); rounds(3); a = gate(); sig(0.0, 's1'); rounds(3); out = [a, now(), gate()]" + OUT, names=("s1", "s2"))
check(got == [{"s1": 1.0, "s2": 1.0}, [[], 5.0, 0.0], {"s2": 1.0}], "兩支同標的都等,一支出場不影響另一支", got)
got = run("sig(0, 's1', weights={'BTCUSDT': 1.0}, rebalance_at=T[0] - 50); rounds(3); move(-5); rounds(5); a = now() + [gate() == {'s1': json.load(open('strategies/s1/state.json'))['rebalance_at']}]\n"
          "sig(0, 's1', weights={'BTCUSDT': 1.0}, rebalance_at=T[0]); rounds(2); out = [a, now()]" + OUT)
check(got == [[[], 5.0, 0.0, True], [[5.0], 10.0, 5.0]], "投資組合:等下一次換倉", got)

# what cannot be written: the wait first, then the book, then the word to the user
got = run("rounds(3); move(-5); os.makedirs('state/signal_gate.json.tmp'); rounds(4); a = now() + [said()]; os.rmdir('state/signal_gate.json.tmp'); rounds(1); out = [a, now(), gate(), len(said())]" + OUT)
check(got == [[[], 5.0, 5.0, []], [[], 5.0, 0.0], {"s1": 1.0}, 1], "等新訊號寫不進去:帳不扣、不買;寫得進去就扣", got)
got = run("rounds(3); move(-5); real = p._save_ledger_seed\ndef full(*a): raise OSError(28, 'full')\np._save_ledger_seed = full; sig(0.0); rounds(4); a = now() + [said()]; p._save_ledger_seed = real; rounds(2); out = [a, now(), len(said())]" + OUT)
check(got == [[[], 5.0, 5.0, []], [[], 5.0, 0.0], 1], "帳本寫不進去:出場先不送(那 5 是用戶的),寫得進去就扣", got)
ws = world()
got = run("rounds(3); move(-5); rounds(1); p._take_off_book = lambda *a, **k: sys.exit(print(json.dumps(1)))\nrounds(1)", ws)
got = [got, run("a = said(); rounds(1); out = [a, held(), len(said())]" + OUT, ws, {"LATER": "400"})]
check(got == [1, [[], 0.0, 1]], "帳還沒扣就當掉:重開後扣,只說一次", got)
ws = world()
got = run("rounds(3); move(-5); rounds(1); p._tell_ledger_short = lambda *a, **k: a[1].get('tell') and a[1].get('short') is None and sys.exit(print(json.dumps(held())))\nrounds(1)", ws)
got = [got, run("a = said(); rounds(2); out = [a, now(), said()]" + OUT, ws, {"LATER": "400"})]
check(got == [0.0, [[], [[], 5.0, 0.0], [[5.0, 0.0, True, False, "base"]]]], "扣完還沒說就當掉:重開後補說", got)

# 全部平倉 pressed before it is settled
ws = world()
run("rounds(3); move(-3); rounds(1); out = 0" + OUT, ws)
press(ws)
got = get(ws, "sim/binance.json")["positions"]["BTCUSDT"]["size"]
check(got == 5.0, "少 3 還沒確認就按全部平倉:只平剩下的 2", got)


def pressed(body, ws=None, **kw):
    """The account after the close-all, its result, and the rows of the loss: right after it, and some rounds later."""
    ws = ws or world(**kw)
    out = run(body + "; out = 0" + OUT, ws)
    if out != 0:
        return out
    press(ws)
    last = get(ws, "state/last_flatten.json")
    tell = LEFT + "a = [[r['qty'], r['mixed'], r.get('rest'), '要自己處理' in r['error']] for r in load('manager/order_errors.json', []) if r.get('kind') == 'ledger_short']; "
    a = run(tell + "out = a" + OUT, ws)
    b = run(tell + "sig(0.0); rounds(4); guard.clear_halt('web'); rounds(4); out = [len(said()), rest(), held(), len(a)]" + OUT, ws, {"LATER": "400"}) if a else None
    return [get(ws, "sim/binance.json")["positions"]["BTCUSDT"]["size"], last["ok"], last["closed"], last.get("left"), a, b]


KEPT = {"key": "BTCUSDT", "venue": "binance", "side": "long"}
got = pressed("rounds(3); move(-1); rounds(1)", user=1.0)
check(got == [1.0, True, ["BTCUSDT"], [{**KEPT, "qty": 1.0, "less": 1.0}], [[1.0, True, "position", True]], [1, [], 0.0, 1]],
      "用戶平掉自己那 1、還沒確認就按全部平倉:平 4 剩 1,說一次「帳戶裡還有部位」,結果帶剩 1", got)
got = pressed("rounds(3); move(-5); rounds(1)")
check(got == [5.0, True, ["BTCUSDT"], [{**KEPT, "qty": 5.0, "less": 5.0}], [[5.0, True, "position", True]], [1, [], 0.0, 1]], "…少的跟帳本一樣多:什麼都不平,照說剩 5", got)
got = pressed("rounds(3)", user=1.0)
check(got == [1.0, True, ["BTCUSDT"], None, [], None], "帳戶沒少過:平掉 Blave 的,用戶自己那 1 不說", got)
got = pressed("rounds(3); move(-1); rounds(1)", user=0.0)
check(got == [0.0, True, ["BTCUSDT"], None, [], None], "用戶沒有自己的、少 1:平完帳戶是空的,不說", got)
got = pressed("rounds(3); move(-1.05); rounds(1)", user=1.05, book=5.0)
check(isinstance(got, list) and got[3] == [{**KEPT, "qty": 1.05, "less": 1.05}], "…剩幾口照帳戶的數字", got)
got = pressed("rounds(3); move(-1); rounds(1)", user=0.05)
check(isinstance(got, list) and abs(got[0] - 0.05) < 1e-9 and got[3] is None and got[4] == [], "剩下的不到 10 美元(平不掉):不說", got)

# an account added to the machine keeps its own
ws = world(account="binance__a2")
put(ws, "manager/accounts.json", {"v": 1, "next_seq": 3, "accounts": {"binance": {"venue": "binance", "name": "A"}, "binance__a2": {"venue": "binance", "name": "B"}}})
put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {"s1": "binance"}, "amounts": {"s1": 0}, "allocations": {"s1": {"binance__a2": 500.0}}})
got = run("rounds(3); move(-5); rounds(3); out = now() + [os.path.exists('state/book_check.json'), os.path.exists('state/signal_gate.json'), [r.get('account') for r in load('manager/order_errors.json')]]" + OUT, ws, {"BLAVE_ACCOUNT": "binance__a2"})
check(got == [[], 5.0, 0.0, False, False, ["binance__a2"]], "多帳戶:只動那個帳戶自己的帳本與紀錄", got)

# a TW broker: lots, by its worker's snapshot, in the months the book holds
# off the book without being sure, with Blave's stops still there: check, close, and only then cancel them — the other way
# round the position may be open with no stop
SAY = "words = lambda: [r['error'] for r in load('manager/order_errors.json', []) if r.get('kind') == 'ledger_short']\n"
for lang, steps in (("zh", ["帳戶裡讀不到 BTCUSDT 多單，Blave 的紀錄扣掉 5 BTC。部位可能還在", "核對", "先平掉", "取消"]),
                    ("cn", ["账户里读不到 BTCUSDT 多单，Blave 的记录扣掉 5 BTC。部位可能还在", "核对", "先平掉", "取消"]),
                    ("en", ["The account doesn’t show your BTCUSDT long, so Blave took 5 BTC off its record. The position may still be open.", "Check the exchange", "close it first", "then cancel Blave’s stop-loss / take-profit."])):
    got = run(MARGIN + LEFT + SAY + f"p._machine_lang = lambda: {lang!r}\nrounds(3); algo.append(OURS); move(-5); m[0] = None; rounds(14); out = [rests(), checks(), words()]" + OUT, user=0.0)
    at = [got[2][0].find(x) for x in steps] if isinstance(got, list) and got[2] else [-1]
    check(got[:2] == [["stops"], [True]] and at[0] == 0 and -1 not in at and at == sorted(at) and got[2][0].endswith(("停損停利單。", "止损止盈单。", "take-profit."))
          and got[2][0].count("取消") + got[2][0].count("cancel") == 1, f"停損單還掛著({lang}):先核對、還在先平掉,最後才取消;整句沒被切掉", got)
got = run(MARGIN + LEFT + SAY + "p._machine_lang = lambda: 'zh'\nrounds(3); move(-5); m[0] = None; rounds(14); out = [rests(), checks(), words()[0]]" + OUT, user=0.0)
check(got[:2] == [[None], [True]] and got[2] == "帳戶裡讀不到 BTCUSDT 多單，Blave 的紀錄扣掉 5 BTC。部位可能還在，請到交易所核對，還在就自己平掉。", "…沒有停損單:核對,還在就自己平掉", got)

# …and on a venue that is not asked for its margin: a stop still there with no position to it, or an exit that did not fill
got = run(LEFT + SAY + "p._machine_lang = lambda: 'zh'\nrounds(3); algo.append(OURS); move(-5); rounds(5); out = [held(), rests(), checks(), words()]" + OUT, user=0.0)
check(got == [0.0, ["stops"], [True], ["帳戶裡讀不到 BTCUSDT 多單，Blave 的紀錄扣掉 5 BTC。部位可能還在，請到交易所核對。還在就先平掉，再取消 Blave 掛的停損停利單。"]],
      "不問保證金的交易所、停損單還在:也先核對,不是只叫他取消", got)
for stops in (True, False):
    got = run(BLIND + LEFT + "p._machine_lang = lambda: 'zh'\n" + SAY + f"rounds(3); {'algo.append(OURS); ' if stops else ''}blind[0] = True; answer[0] = NONE_THERE; sig(0.0); rounds(6); out = [acct(), held(), rests(), checks(), len(words())]" + OUT, user=0.0)
    check(got == [5.0, 0.0, ["stops" if stops else None], [True], 1], f"…出場單被拒過才扣、部位其實還在(停損單{'還在' if stops else '沒有'}):請他核對", got)
got = run(LEFT + "rounds(3); move(-5); rounds(5); out = [rests(), checks()]" + OUT, user=0.0)
check(got == [[None], [None]], "…沒送過、也沒有停損單:照舊,不叫他核對", got)
# what to close, when the account may still hold it: whether the user had their own there when it last read (None = not known)
OWN = "p._machine_lang = lambda: {lang!r}\nrounds({n}); {stops}blind[0] = True; answer[0] = NONE_THERE; sig(0.0); rounds(7); out = [held(), owns(), checks(), words()]"
for lang, n, user, stops, own, tail in (
        ("zh", 3, 5.0, 0, "yes", "部位可能還在，請到交易所核對，還在就只平 Blave 的 5 BTC。"), ("zh", 3, 5.0, 1, "yes", "部位可能還在，請到交易所核對。還在就先平 Blave 的 5 BTC，再取消 Blave 掛的停損停利單。"),
        ("cn", 3, 5.0, 0, "yes", "部位可能还在，请到交易所核对，还在就只平 Blave 的 5 BTC。"), ("cn", 3, 5.0, 1, "yes", "部位可能还在，请到交易所核对。还在就先平 Blave 的 5 BTC，再取消 Blave 挂的止损止盈单。"),
        ("en", 3, 5.0, 0, "yes", " It may still be open. Check the exchange, and if it is, close only Blave’s 5 BTC."),
        ("en", 3, 5.0, 1, "yes", " The position may still be open. Check the exchange: if it is, first close only Blave’s 5 BTC, then cancel Blave’s stop-loss / take-profit."),
        ("zh", 0, 5.0, 0, "unknown", "部位可能還在，請到交易所核對，還在就平到只剩你自己的。"), ("zh", 0, 5.0, 1, "unknown", "部位可能還在，請到交易所核對。還在就先平到只剩你自己的，再取消 Blave 掛的停損停利單。"),
        ("cn", 0, 5.0, 1, "unknown", "部位可能还在，请到交易所核对。还在就先平到只剩你自己的，再取消 Blave 挂的止损止盈单。"),
        ("en", 0, 5.0, 0, "unknown", " It may still be open. Check the exchange, and if it is, close down to just your own part."),
        ("en", 0, 5.0, 1, "unknown", " The position may still be open. Check the exchange: if it is, first close down to just your own part, then cancel Blave’s stop-loss / take-profit."),
        ("zh", 3, 0.0, 0, "no", "部位可能還在，請到交易所核對，還在就自己平掉。")):
    got = run(BLIND + LEFT + SAY + OWN.format(lang=lang, n=n, stops="algo.append(OURS); " if stops else "") + OUT, user=user)
    check(isinstance(got, list) and got[:3] == [0.0, [own], [True]] and got[3][0].endswith(tail), f"核對那句照他自己有沒有部位({lang} {own}{' 停損單還在' if stops else ''})", got)
got = run(LEFT + "rounds(3); move(-3); rounds(5); out = [owns(), checks()]" + OUT)
check(got == [[None], [None]], "…不用核對的那則不帶", got)
# `check` says the account does not show the position: never where it does
got = run(LEFT + SAY + "p._machine_lang = lambda: 'zh'\nrounds(3); algo.append(OURS); move(-4.95); rounds(5); out = [acct(), held(), rests(), checks(), '讀不到' in words()[0]]" + OUT, user=0.0)
check(got[1:] == [0.05, [None], [None], False], "帳戶還讀得到一點(不到最小量):照實扣到那麼多,不說讀不到", got)
got = run(LEFT + SAY + "p._machine_lang = lambda: 'zh'\nrounds(3); algo.append(OURS); move(-5); tell = p.tell_exits_left; p.tell_exits_left = lambda *a: None; ts = p.tell_ledger_shorts; p.tell_ledger_shorts = lambda *a: None; rounds(4)\n"
          "p.tell_exits_left, p.tell_ledger_shorts = tell, ts; move(0.05); rounds(1); out = [held(), rests(), checks(), '讀不到' in words()[0]]" + OUT, user=0.0)
check(got == [0.0, ["stops"], [None], False], "…扣完還沒說、又讀到一點部位,停損單還在:走舊句,不說讀不到", got)
got = run(BLIND + LEFT + "rounds(3); blind[0] = True; answer[0] = NONE_THERE; sig(0.0); tell, ts = p.tell_exits_left, p.tell_ledger_shorts; p.tell_exits_left = p.tell_ledger_shorts = lambda *a: None; rounds(6)\n"
          "a = load('state/book_check.json')['follow']['BTCUSDT']['tell'].get('check'); p.tell_exits_left, p.tell_ledger_shorts = tell, ts; blind[0] = False; rounds(1); out = [a, held(), rests(), checks()]" + OUT, user=0.0)
check(got == [True, 0.0, ["position"], [None]], "…沒把握才扣的、說之前又讀到部位:照「帳戶裡還有部位」說,不帶核對", got)
got = run(BLIND + LEFT + SAY + "p._machine_lang = lambda: 'zh'\nrounds(3); blind[0] = True; answer[0] = NONE_THERE; sig(0.0); rounds(1); blind[0] = False; move(-4); sig(0.0); rounds(4); out = [len(tries) > 1, held(), checks(), [('讀不到' in w) for w in words()]]" + OUT, user=0.0)
check(got[0] is True and True not in got[2] and True not in got[3], "出場單被拒、之後部位又讀得到但變少:照一般的句子,不帶核對", got)

TW = '''
from lib import account_president as P
at, nodata, B = [0.0], [False], {"qty": 3.0, "side": "long", "size": 3.0, "months": {"2027-06": 3.0}, "netted": 0.0}
P.get_query_started_at, P.positions_from_no_data = (lambda: at[0]), (lambda: nodata[0])
p.book_venue = lambda *a: "president"
p.ledger_positions = lambda *a, **k: {"TMF": B} if B["qty"] else {}
p._tw_parked_roots = lambda v: set()
p._take_off_book = lambda s, v, b, left, **k: B.update(qty=left, size=left, months={m: left for m in B["months"]})
def look(n, lots, step=70, busy=(), snap=True):
    for _ in range(n):
        T[0] += step; p.time.time = lambda: T[0]
        if snap: at[0] = T[0]
        r = p.follow_account({"TMF": {"side": "long", "size": lots}} if lots else {}, {}, set(busy), False, "president", T[0])
        p.tell_ledger_shorts("president")
    return r
'''
got = run(TW + "look(3, 5); a = look(1, 4); b = B['qty']; look(1, 4); out = [a, b, B['qty'], said()]" + OUT)
check(got == [{"TMF": 1.0}, 3.0, 2.0, [[1.0, 2.0, True, False, "lots"]]], "台灣券商:少 1 口、隔一份快照再讀一次才扣", got)
got = run(TW + "look(3, 3); a = look(1, 0); out = [a, B['qty']]" + OUT)
check(got == [{"TMF": 3.0}, 3.0], "…讀到 0 口、策略也出場了:這幾口先不送(沒有只減倉的單,送了會開成反向)", got)
got = run(TW + "look(3, 5); at[0] = T[0]; look(1, 4); look(5, 4, snap=False); out = [B['qty'], said()]" + OUT)
check(got == [3.0, []], "…同一份快照讀幾次都算一次", got)
got = run(TW + "look(3, 3); nodata[0] = True; look(5, 0); a = B['qty']; nodata[0] = False; look(4, 0); out = [a, B['qty']]" + OUT)
check(got == [3.0, 0.0], "…回「查無資料」不算讀到", got)
got = run(TW + "look(3, 5); B['months'] = {'2027-07': 3.0}; look(5, 3); a = B['qty']; look(2, 2); out = [a, B['qty']]" + OUT)
check(got == [3.0, 2.0], "…轉倉到用戶沒有的月份:不是少了", got)
got = run(TW + "B['months'] = {'2020-06': 3.0}; look(3, 5); look(5, 2); out = [B['qty'], said()]" + OUT)
check(got == [3.0, []], "…到期的月份交給結算那條", got)
got = run(TW + "B['months'] = {'2027-06': 2.0, '2027-07': 1.0}; look(3, 5); a = look(5, 4); b = B['qty']; look(4, 0); out = [a, b, B['qty']]" + OUT)
check(got == [{}, 3.0, 0.0], "…帳本有兩個月份只少一部分:分不出來,不扣也不等;全沒了才扣", got)

print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
