"""state/book_check.json and state/ledger_account_short.json are about one book: the exchange account's
(lib/portfolio._if_this_book). The original account keeps one path whatever exchange it is bound to, so what was noted on one
exchange is not read for the next.

  S  another exchange, after a restart and in the running process: its book stands, and what the user holds there is not the bot's
  K  the same exchange after a restart: what was noted still counts, by its id given or not
  O  a file from before the book was noted: this exchange's
  P  another process's file about another exchange is not added to what this one holds
  M  a read that showed too little, on another exchange, is not the first of the two that take a position off the book

The real portfolio.reconcile and venue_wiring on two fake exchanges (tests/_flatten_world.py), no network.
Run: cd blave-agent && .venv/bin/python tests/check_book_check_one_book.py"""
import json
import os
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, get, make, put  # noqa: E402

fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


HEAD = '''
import importlib, json, os, sys, time
sys.path[:0] = ['.', 'manager']
import lib.portfolio as p
from lib import venue_wiring as w
w.instrument_gate = lambda *a, **k: None
p._follow_again = lambda *a, **k: None
T, sent = [time.time() + float(os.environ.get("LATER", 0))], []
def venue(v):
    open('.env', 'w').write('blave_api_key=x\\n' + ''.join(f'{v.upper()}_{k}=fake-{v}\\n' for k in ('API_KEY', 'SECRET_KEY')))
    c = json.load(open('manager/portfolio_config.json')); c['exchanges'] = {'s1': v}; json.dump(c, open('manager/portfolio_config.json', 'w'))
def fake(v):
    O, f = importlib.import_module('lib.order_' + v), f'sim/{v}.json'
    def place(env, s, direction, qty, client_order_id=None, reduce_only=False):
        d = json.load(open(f)); r = d['positions'][s]
        q = min(qty, r['size']) if reduce_only else qty
        r['size'] = round(r['size'] + (-q if reduce_only else q), 9); json.dump(d, open(f, 'w')); sent.append([v, round(-q if reduce_only else q, 9)])
        return {'executed_qty': q, 'avg_price': 100.0, 'status': 'filled'}
    O.get_mark_price = lambda env, s: 100.0
    O.get_contract_rules = lambda env, s: {'step': 0.001, 'contract_value': 1.0}
    O.get_position_mode = lambda env: 'oneway'
    O.place_market_order = place
fake('binance'), fake('okx')
def size(v, n):
    d = json.load(open(f'sim/{v}.json')); d['positions']['BTCUSDT']['size'] = n; json.dump(d, open(f'sim/{v}.json', 'w'))
def rounds(n):
    for _ in range(n):
        T[0] += 70; p.time.time = lambda: T[0]
        p.reconcile(w.auto_get_positions, w.auto_place_order, threshold=10)
def held(): return (p.ledger_positions().get('BTCUSDT') or {}).get('qty') or 0.0
def follow(): return json.load(open('state/book_check.json')).get('follow', {}).get('BTCUSDT') or {}
'''


def world(position=1.0, okx_book=2.0):
    """The bot has 2 on Binance beside the user's 3; on OKX `okx_book`, and nothing of the user's."""
    ws = make(["binance", "okx"], seed={"binance": 2.0, "okx": okx_book})
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {"s1": "binance"}, "amounts": {"s1": 200.0}})
    put(ws, "strategies/s1/state.json", {"symbol": "BTCUSDT", "position": position})
    put(ws, "sim/okx.json", {"positions": {"BTCUSDT": {"side": "long", "size": 2.0}}})
    return ws


def run(ws, body, later=0, account=None):
    env = {**ENV, "BLAVE_AGENT_WORKSPACE": ws, "LATER": str(later), **({"BLAVE_ACCOUNT": account} if account else {})}
    r = subprocess.run([sys.executable, "-W", "ignore", "-c", HEAD + body + "\nprint(json.dumps(out))"], cwd=ws, env=env, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]


ON_A = "venue('binance'); rounds(3); a = [held(), follow().get('own')]\n"
ON_B = "venue('okx'); rounds(5); out = [held(), sent, follow().get('own')]"

# ── S ──
ws = world()
a = run(ws, ON_A + "out = a")
check(a == [2.0, 3.0], "S on Binance: 2 in the book, 3 noted as the user's", a)
b = run(ws, ON_B, 300)
check(b == [2.0, [], 0.0], "S on OKX after a restart: the book there stands, nothing is sent, nothing is noted as the user's", b)
ws = world()
b = run(ws, ON_A + ON_B)
check(b == [2.0, [], 0.0], "S the running process: the same", b)


def missed(ws, book):
    """A fill the book may miss, noted while the machine was on `book`: the bot has 2, the user nothing."""
    put(ws, "state/book_check.json", {"beside": {}, "beside_at": 0, "lines": [], **({"book": book} if book else {}), "rows": {"BTCUSDT": {
        "own": 0.0, "left": 2.0, "px": 100.0, "at": datetime.utcnow().isoformat(), "found": datetime.now().timestamp()}}})


BOUGHT = "venue('okx'); size('okx', 5.0); rounds(5); out = [held(), sent]"
ws = world(position=0.0, okx_book=0.0)
missed(ws, "binance")
got = run(ws, BOUGHT)
check(got == [0.0, []], "S a fill missed on Binance is not looked for among the user's 5 on OKX", got)

# ── K ──
ws = world(position=0.0, okx_book=0.0)
missed(ws, "okx")
got = run(ws, BOUGHT)
check(got == [0.0, [["okx", -2.0]]], "K noted on OKX: the bot's 2 are found and closed, the user's 3 stay", got)
for account in (None, "binance"):
    ws = world()
    a = run(ws, ON_A + "out = a")
    b = run(ws, "size('binance', 4.0); rounds(4); out = [held(), sent]", 300, account)
    check(a == [2.0, 3.0] and b == [1.0, []], f"K a restart ({'--account binance' if account else 'no account given'}): 1 of the 5 went, and comes off the book", (a, b))
check(get(ws, "state/book_check.json")["book"] == "binance", "K the file says whose it is")

# ── O ──
ws = world(position=0.0, okx_book=0.0)
missed(ws, None)
got = run(ws, BOUGHT)
check(got == [0.0, [["okx", -2.0]]] and get(ws, "state/book_check.json").get("book") == "okx", "O no book in the file: taken as this exchange's, and noted", got)

# ── P ──
ws = world()
got = run(ws, ON_A + """doc = json.load(open('state/book_check.json'))
row = {'own': 0.0, 'left': 9.0, 'px': 1.0, 'at': '2026-12-01T00:00:00', 'found': 1.0}
def other(book, symbol):
    json.dump({**doc, 'book': book, 'rows': {symbol: row}}, open('state/x', 'w')); os.replace('state/x', 'state/book_check.json')
    return sorted(p._load_book_check()['rows'])
out = [other('okx', 'ETHUSDT'), other('binance', 'SOLUSDT')]""")
check(got == [[], ["SOLUSDT"]], "P another process's rows are added only when they are about this book", got)

# ── M ──
SHORT = "note = lambda s=True: p.note_account_short('BTCUSDT', s)\n"
for book, want, label in (("binance", [False, False, "okx"], "one read on Binance, one on OKX: not two of OKX"),
                          ("okx", [True, True, "okx"], "both on OKX: confirmed"),
                          (None, [True, True, "okx"], "no book in the file: this exchange's")):
    ws = world()
    put(ws, "state/ledger_account_short.json", {"BTCUSDT": {"first": datetime.now().timestamp() - 60, "last": datetime.now().timestamp() - 10},
                                                **({"book": book} if book else {})})
    got = run(ws, SHORT + "venue('okx'); out = [p.account_short_pending('BTCUSDT'), note(), json.load(open('state/ledger_account_short.json')).get('book')]")
    check(got == want, f"M {label}", got)
got = run(world(), SHORT + "real = p.book_venue; p.book_venue = lambda: None; a = note(); p.book_venue = real; venue('okx'); T[0] += 6; p.time.time = lambda: T[0]\nout = [a, p.account_short_pending('BTCUSDT'), note()]")
check(got == [False, False, False], "M one read while the exchange is not known, one on OKX: not two of OKX", got)
for ago, want, label in ((30, [False, False], "the book was reset since (another key of OKX): the read before it does not count"),
                         (90, [True, True], "reset before both: confirmed")):
    ws, now = world(), datetime.now().timestamp()
    put(ws, "state/ledger_account_short.json", {"BTCUSDT": {"first": now - 60, "last": now - 10}, "book": "okx"})
    seed = get(ws, "manager/ledger_seed.json")
    put(ws, "manager/ledger_seed.json", {**seed, "venue_reset": {"okx": datetime.utcfromtimestamp(now - ago).isoformat()}})
    got = run(ws, SHORT + "venue('okx'); out = [p.account_short_pending('BTCUSDT'), note()]")
    check(got == want, f"M {label}", got)
got = run(world(), SHORT + "venue('okx'); a = note(); T[0] += 6; p.time.time = lambda: T[0]; b = note(); note(False); out = [a, b, p.account_short_pending('BTCUSDT'), p._load_account_short()]")
check(got == [False, True, False, {}], "M two reads of one exchange still confirm, one that shows it clears", got)

print("all ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
