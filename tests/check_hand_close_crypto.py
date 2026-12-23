"""A close-all an exchange refused, the user told to close it there: what the account loses comes off the bot's book once
it is all of the bot's (lib/portfolio.settle_hand_closes; Wei 12-23). The TW brokers are in check_flatten_tw_parked_book.

The real manager/flatten.py, portfolio.reconcile and venue_wiring on a fake Binance (tests/_flatten_world.py), no network."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, errs, get, make, press, put  # noqa: E402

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
def rounds(n):
    for _ in range(n):
        T[0] += 60; p.time.time = lambda: T[0]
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
_, got = failed("move(-4.999); rounds(4); a = [held(), changes()]; start(); target[0] = 0; rounds(1); print(json.dumps([a, sent]))")
check(got == [[5.0, []], [-5.0]], "少平一點點(不夠 Blave 那筆):不動", got)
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
ws, got = failed("rounds(1); move(-5); print(json.dumps(acct()))", again=True)
check(get(ws, "sim/binance.json")["positions"]["BTCUSDT"]["size"] == 5.003 and get(ws, "sim/binance.json").get("sent", 0) == 1
      and all(not v["qty"] for v in get(ws, "manager/ledger_seed.json")["symbols"].values()), "平掉後又按平倉:不送,帳本 0", (get(ws, "sim/binance.json"), get(ws, "manager/ledger_seed.json")))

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
