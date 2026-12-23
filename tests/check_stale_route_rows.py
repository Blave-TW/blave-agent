"""A route a rebind left behind says `paper` while the order goes to the venue bound now (lib/venue_wiring.auto_place_order):
what is written about that order must name the venue it went to. The platform and the pages tell a paper row with less
urgency (audit paper-notify-level-a8643439-2026-12-23 P2-1). No network: the fake venues of _flatten_world.

Run: .venv/bin/python tests/check_stale_route_rows.py
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, make  # noqa: E402

fails = 0


def check(ok, msg, detail=""):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


HEAD = '''
import json, sys, time, importlib
sys.path[:0] = ['.', 'manager']
import lib.portfolio as p
from lib import guard, unconfirmed, venue_wiring as w
O = importlib.import_module("lib.order_binance")
O.get_mark_price = lambda env, s: 100.0
O.get_contract_rules = lambda env, s: {"step": 0.001, "contract_value": 1.0}
O.get_position_mode = lambda env: "oneway"
w.instrument_gate = lambda *a, **k: None
T, sent, held, target, reply = [time.time()], [], [0], [5], [None]
def place(env, s, direction, qty, client_order_id=None, reduce_only=False):
    sent.append([direction, reduce_only])
    if isinstance(reply[0], dict):
        return reply[0]
    raise reply[0]
O.place_market_order = place
p.aggregate_portfolio = lambda *a, **k: {"BTCUSDT": {"side": "long", "size": target[0] * 100.0, "exchange": "paper", "contributors": []}}
def rounds(n):
    for _ in range(n):
        T[0] += 7200; p.time.time = lambda: T[0]
        p.reconcile(lambda: {"BTCUSDT": {"side": "long", "size": held[0] * 100.0, "exchange": "paper"}} if held[0] else {}, w.auto_place_order, threshold=10)
def rows():
    try: return [[r["exchange"], r.get("kind")] for r in json.load(open("manager/order_errors.json"))]
    except FileNotFoundError: return []
unknown = lambda venue: unconfirmed.OrderOutcomeUnknown("sent, no answer", venue=venue, venue_symbol="BTCUSDT", order_id="X1")
json.dump({"self_ledger": True, "amounts": {"s": 1}, "exchanges": {"s": "paper"}}, open("manager/portfolio_config.json", "w"))
'''


def run(body, bound="binance"):
    ws = make([bound], seed={bound: 5} if "held[0] = 5" in body else None)
    r = subprocess.run([sys.executable, "-c", HEAD + body], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]


# a buy never goes out on such a route (lib/venue_wiring.route_gate): nothing to park, and its own row names the venue too
for say, r in (("結果不明", "unknown('binance')"), ("被拒", "RuntimeError('insufficient margin')")):
    got = run(f"reply[0] = {r}; rounds(3); print(json.dumps([sent, rows(), len(unconfirmed.load())]))")
    check(got == [[], [["binance", None]], 0], f"買進({say}):設定還指到模擬就不送、不停放,那列寫 binance", got)
setup = "held[0] = 5; target[0] = 0; "
got = run(setup + "reply[0] = unknown('binance'); rounds(1); print(json.dumps([sent, rows(), [r['venue'] for r in unconfirmed.load().values()]]))")
check(got == [[["long", True]], [["binance", "order_unconfirmed"]], ["binance"]], "平倉結果不明:真的送到 Binance,那列寫 binance、不寫 paper", got)
got = run(setup + "reply[0] = {'executed_qty': float('nan'), 'avg_price': 100.0, 'status': 'filled'}; rounds(1)\n"
          "print(json.dumps([sent, rows(), [r['venue'] for r in unconfirmed.load().values()]]))")
check(got == [[["long", True]], [["binance", "order_unconfirmed"]], ["binance"]], "平倉成交數字讀不懂(錯誤不帶交易所):那列與停放紀錄都寫 binance", got)
got = run(setup + "reply[0] = RuntimeError('insufficient margin'); rounds(3); print(json.dumps([len(sent), rows()]))")
check(isinstance(got, list) and got[0] >= 1 and got[1] and all(r == ["binance", None] for r in got[1]), "平倉被拒:每一列都寫 binance", got)
SAY = "p._record_order_error('BTCUSDT', 'paper', 'twap: no slices filled'); "
check(run(SAY + "print(json.dumps(rows()))") == [["binance", None]], "TWAP／追價直接寫的列也一樣(lib/execute)")
check(run(SAY + "print(json.dumps(rows()))", bound="paper") == [["paper", None]], "真的綁模擬:照寫 paper")
got = run("p._record_order_error('2330@spot', 'paper', 'x'); p._record_order_error('*', '*', 'x'); p._record_order_error('BTCUSDT', 'okx__a2', 'x')\nprint(json.dumps(rows()))")
check(got == [["paper", None], ["*", None], ["okx__a2", None]], "台股現貨(只有模擬)、整台、加開帳戶的列不動", got)
got = run("def locked(*a, **k): raise PermissionError(13, 'locked')\nw.read_env = locked\n" + SAY + "print(json.dumps(rows()))")
check(got == [[None, None]], ".env 讀不到、分不出綁哪家:不寫 paper", got)
got = run("p.venue_of = None\np.park_or_halt('BTCUSDT', 'paper', unknown(None), 500, False); print(json.dumps(len(unconfirmed.load())))")
check(got == 1, "交易所問不出來也照樣停放,不丟例外", got)
got = run("print(json.dumps([p.order_venue(x) for x in ('mybroker', 'okx', 'capital', 'okx__a2', None)]))")
check(got == ["mybroker", "binance", "capital", "okx__a2", None], "自建交易所、台灣券商、加開帳戶照原本的寫;舊的官方交易所寫現在綁的", got)
got = run("import os; os.remove('.env'); open('.env', 'w').close(); " + SAY + "print(json.dumps(rows()))")
check(got == [["paper", None]], "什麼都沒綁(沒有真錢):照寫 paper", got)

print("ALL PASS" if not fails else f"{fails} FAIL")
sys.exit(1 if fails else 0)
