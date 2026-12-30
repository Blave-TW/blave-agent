"""The user held the other side and the bot's entry offset it (one-way account). When the bot's exit is done and the account
no longer holds what the book says, no order gives the user's part back: they are told once that their own position is smaller
by it (lib/portfolio.tells_netted_left; Wei 12-24). An account that shows neither side is read three times over some
three minutes first, as any that reads empty is.

  L  the strategy exits: only reduce-only orders, one row with the user's side and size, never again
  K  nobody is told: the account held all of it, nothing was noted as offset, the strategy still wants it, a read only once
  D  what is left is too little to send: only the part the account does not hold counts
  S  the user's position is the larger one: the exit is the plain order it was, and no row
  X  the same from an execution's slices (lib/execute)
  A  the row cannot be written: said by a later round
  C  close-all and manager/close_symbol: the same
  E  the account reads empty and the position is there: it is closed once it reads again, whatever became of the first order
  F  the signal turns over: the entry goes at once where the exchange reported the close as filling all there was, else after
     the three reads
  N  the read just before an entry fails, or shows nothing of what the round showed of the user's: the entry waits
  Z  the whole account reads empty and showed the user's side before: an entry against it waits for the three reads, an exit
     does not. An account that never showed one is as it was
  M  what is left cost less than the threshold: taken off where the account shows neither side, given back where it is worth
     an order at the price now

The real portfolio.reconcile, venue_wiring, manager/flatten.py and close_symbol.py on a fake exchange (tests/_flatten_world.py),
no network. Run: cd blave-agent && .venv/bin/python tests/check_netted_left.py"""
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, ROOT, errs, get, make, press, put  # noqa: E402

fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


# the fake exchange nets: one position a symbol, a reduce-only order never past flat
NET = '''
def get_mark_price(env, symbol):
    return 100.0
def get_contract_rules(env, symbol):
    return {"step": 0.00001, "contract_value": 1.0, "min_notional": 10.0}
def get_position_mode(env):
    return "oneway"
def get_open_orders(env, symbol=None):
    return []
def get_open_algo_orders(env, symbol=None):
    return []
def cancel_all_orders(env, symbol):
    return True
def _fill(symbol, d, reduce_only):
    st = _st()
    r = st["positions"][symbol]
    net = r["size"] * (1 if r["side"] == "long" else -1)
    if reduce_only:
        d = max(-abs(net), min(abs(net), d)) if net * d < 0 else 0.0
    if abs(d) * 100.0 < 10:
        return False
    net = round(net + d, 9)
    st["positions"][symbol] = {"side": "long" if net >= 0 else "short", "size": abs(net)}
    st.setdefault("orders_sent", []).append([round(d, 9), reduce_only])
    _save(st)
    return {"executed_qty": abs(d), "avg_price": 100.0, "status": "filled"}
def place_market_order(env, symbol, direction, qty, client_order_id=None, reduce_only=False):
    from lib import guard
    guard.arm_restore(symbol, direction, qty, reduce_only)
    return _fill(symbol, float(qty) * (1 if (direction == "long") != bool(reduce_only) else -1), reduce_only)
def close_position_partial(env, symbol, direction, qty, client_order_id=None, book_months=None):
    return _fill(symbol, float(qty) * (-1 if direction == "long" else 1), True)
'''


def world(user, bot, position=0.0, netted=None, account=None, cost=100.0):
    """The user is short `user`, the bot bought `bot` at `cost`: the account shows the difference (or `account`)."""
    ws = make(["binance"], seed={"binance": 0})
    shutil.copy(os.path.join(ROOT, "manager", "close_symbol.py"), os.path.join(ws, "manager"))
    with open(os.path.join(ws, "lib", "order_binance.py"), "a") as f:
        f.write(NET)
    put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {}})
    with open(os.path.join(ws, "manager", "orders.jsonl"), "w") as f:
        f.write(json.dumps({"ts": "2026-12-01T00:00:00", "symbol": "BTCUSDT", "exchange": "binance", "legs": [
            {"signed_diff": bot * cost, "signed_qty": bot, "netted_qty": min(user, bot) if netted is None else netted, "fill_price": cost,
             "executed_qty": bot}]}) + "\n")
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {"s1": "binance"}, "amounts": {"s1": bot * 100.0}})
    put(ws, "strategies/s1/state.json", {"symbol": "BTCUSDT", "position": position})
    net = round(bot - user if account is None else account, 9)
    put(ws, "sim/binance.json", {"positions": {"BTCUSDT": {"side": "long" if net >= 0 else "short", "size": abs(net)}}})
    return ws


HEAD = '''
import json, os, sys, time
sys.path[:0] = ['.', 'manager']
import lib.portfolio as p
from lib import venue_wiring as w
w.instrument_gate = lambda *a, **k: None
T = [time.time()]
def rounds(n):
    for _ in range(n):
        T[0] += 70; p.time.time = lambda: T[0]
        p.reconcile(w.auto_get_positions, w.auto_place_order, threshold=10)
def held(): return (p.ledger_positions().get("BTCUSDT") or {}).get("qty") or 0.0
'''


def run(ws, body):
    r = subprocess.run([sys.executable, "-W", "ignore", "-c", HEAD + body + "\nprint(json.dumps(held()))"], cwd=ws,
                       env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]


def seen(ws):
    """(orders sent as [signed qty, reduce-only], what the account nets to, [[side, qty, min], …] told, other rows)."""
    st = get(ws, "sim/binance.json")
    r = st["positions"]["BTCUSDT"]
    off = [e for e in errs(ws) if e.get("kind") == "netted_writeoff"]
    return [st.get("orders_sent", []), r["size"] * (1 if r["side"] == "long" else -1), [[e["side"], e["qty"], e.get("min")] for e in off],
            len(errs(ws)) - len(off)]


# ── L ──
ws = world(user=1.0, bot=3.0)
one = run(ws, "rounds(1)")
check(one == 1.0 and seen(ws) == [[[-2.0, True]], 0.0, [], 0], "L the exit closes the 2 the account holds; one read is not enough for the rest", (one, seen(ws)))
got = run(ws, "rounds(2)")   # a new process: its first round does not know yet that the strategy is out
check(got == 0 and seen(ws) == [[[-2.0, True]], 0.0, [["short", 1.0, None]], 0], "L no order gives the user's 1 back; they are told their short is 1 smaller", (got, seen(ws)))
SAY = ("你自己的 BTCUSDT 空單少了 1 BTC。這份被 Blave 的多單抵銷，不會補回。", "你自己的 BTCUSDT 空单少了 1 BTC。这份被 Blave 的多单抵销，不会补回。",
       "Your own BTCUSDT short is 1 BTC smaller. Blave’s long offset it, and it won’t be added back.")
check(errs(ws) and errs(ws)[0]["error"] in SAY and "min" not in errs(ws)[0], "L the sentence names no minimum", errs(ws))
check(run(ws, "rounds(5)") == 0 and len(errs(ws)) == 1 and len(seen(ws)[0]) == 1, "L never sent or said again", seen(ws))
ws = world(user=1.0, bot=1.0)
got = run(ws, "rounds(6)")
check(got == 0 and seen(ws) == [[], 0.0, [["short", 1.0, None]], 0], "L the two are the same size: the account is flat, the same", (got, seen(ws)))
ws = world(user=1.0, bot=3.0, account=2.5)
got = run(ws, "rounds(7)")
check(got == 0 and seen(ws) == [[[-2.5, True]], 0.0, [["short", 0.5, None]], 0], "L the user closed 0.5 of theirs before: only the other 0.5", (got, seen(ws)))

# ── K ──
ws = world(user=1.0, bot=3.0, account=3.0)
got = run(ws, "rounds(4)")
check(got == 0 and seen(ws) == [[[-3.0, True]], 0.0, [], 0], "K the user had closed theirs: all 3 were there, nobody is told", (got, seen(ws)))
ws = world(user=1.0, bot=3.0, netted=0.0)
got = run(ws, "rounds(1); T[0] += 200; rounds(6)")
check(seen(ws)[2] == [] and seen(ws)[0] == [[-2.0, True]], "K nothing noted as offset: not this", (got, seen(ws)))
ws = world(user=1.0, bot=3.0, position=1.0)
got = run(ws, "rounds(5)")
check(got == 3.0 and seen(ws) == [[], 2.0, [], 0], "K the strategy is still in: nothing sent, nobody told", (got, seen(ws)))

# ── D ──
def rest(ws): return [(e["side"], e["rest"]) for e in errs(ws) if e.get("kind") == "exit_leftover"] == [("long", "position")]


ws = world(user=1.0, bot=1.0005)
got = run(ws, "rounds(4)")
check(got == 0 and seen(ws) == [[], 0.0005, [["short", 1.0, None]], 0], "D the account holds 0.0005 of the bot's, too little to send: the user's 1 is told, five cents are not", (got, seen(ws)))
ws = world(user=1.0, bot=0.08, account=4.0, cost=150.0)
got = run(ws, "rounds(4)")
check(got == 0 and seen(ws) == [[], 4.0, [], 1] and rest(ws), "D the user is long by now and the bot's 0.08 is there: nothing is missing, it is told as left", (got, seen(ws)))

ws = world(user=1.0, bot=3.0, account=2.0)   # the round read 2.0; the slices since then closed 1.95, the last 0.05 is under the minimum
got = run(ws, """from lib import execute as ex
T[0] += 70; p.time.time = lambda: T[0]
w.auto_get_positions()
s = json.load(open('sim/binance.json')); s['positions']['BTCUSDT']['size'] = 0.05; json.dump(s, open('sim/binance.json', 'w'))
ex._finish("BTCUSDT", -300.0, None, True, "binance", [], "twap", 195.0, 100.0, False, filled_base=1.95, writeoff="below the venue minimum")
""")
check(got == 0 and seen(ws)[2:] == [[["short", 1.0, None]], 0], "D after an exit in slices the account is read anew, not as the round found it", (got, seen(ws), errs(ws)))
ws = world(user=1.0, bot=3.0, account=1.0)
got = run(ws, "rounds(7)")
check(got == 0 and seen(ws) == [[[-1.0, True]], 0.0, [["short", 1.0, None]], 1] and [[e["side"], e["qty"]] for e in errs(ws) if e.get("kind") == "ledger_short"] == [["long", 1.0]],
      "D 2 are missing, 1 of them offset the user's: 1 is told as theirs, the other as the bot's", (got, seen(ws), errs(ws)))
ws = world(user=1.0, bot=3.0, account=1.99)
got = run(ws, "rounds(7)")
check(got == 0 and seen(ws) == [[[-1.99, True]], 0.0, [["short", 1.0, None]], 0], "D the other is 0.01 of 3, what a read can be wrong by: not told", (got, seen(ws)))

# ── S ──
ws = world(user=3.0, bot=1.0)
got = run(ws, "rounds(4)")
check(got == 0 and seen(ws) == [[[-1.0, False]], -3.0, [], 0], "S the user's is larger: the exit is one plain order of the bot's 1, no row", (got, seen(ws)))

# ── R ── the user trades their own side again after the entry crossed to the bot's: what shows there is theirs, nothing goes out
LEDGER = lambda qty, paused=False: ["ledger_short", "long", qty, None, False, paused]
THEIRS = lambda qty: ["netted_writeoff", "short", qty, None, None, None]
R = (("3", -1.0, [LEDGER(3.0)]), ("2.5", -0.5, [LEDGER(2.5), THEIRS(0.5)]), ("5", -3.0, [LEDGER(3.0)]))


def told(ws):
    return [[r.get("kind"), r.get("side"), r.get("qty"), r.get("min"), r.get("mixed"), r.get("paused")] for r in errs(ws)]


for sold, account, rows in R:
    ws = world(user=1.0, bot=3.0, account=account)
    got = run(ws, "rounds(6)")
    check(got == 0 and seen(ws)[:2] == [[], account] and told(ws) == rows, f"R the user sold {sold} more: no order, and what is said adds up to the 3", (got, seen(ws), told(ws)))
    ws = world(user=1.0, bot=3.0, position=1.0, account=account)
    press(ws)
    got = run(ws, "")
    check(got == 0 and seen(ws)[:2] == [[], account] and told(ws) == [[*r[:5], True] if r[0] == "ledger_short" else r for r in rows], f"R …{sold}, close-all: the same", (got, seen(ws), told(ws)))
ws = world(user=1.0, bot=3.0, account=-1.0)
got = run(ws, "p._machine_lang = lambda: 'zh'\nrounds(6)")
check([e["error"] for e in errs(ws)] == ["BTCUSDT 多單變少，Blave 的紀錄扣掉 3 BTC。不會補回，有新訊號才再進場。"], "R the words: the bot's record, never the user's short", errs(ws))
ws = world(user=1.0, bot=3.0, account=-0.5)
got = run(ws, "real = p._record_order_error\np._record_order_error = lambda *a, **k: False if 'netted' in str(k) and T[0] < STOP else real(*a, **k)\nSTOP = T[0] + 300\nrounds(4); a = len(json.load(open('manager/order_errors.json'))); rounds(4); print(a, file=sys.stderr)")
check(got == 0 and told(ws) == R[1][2], "R the second row could not be written: said later, once", (got, told(ws)))
ws = world(user=1.0, bot=3.0, account=0.0)
got = run(ws, "real = w._held_base\nw._held_base = lambda e, v, s, d: None if d == 'short' else real(e, v, s, d)\nrounds(6)")
check(got == 0 and seen(ws)[0] == [] and told(ws) == [LEDGER(3.0)], "R the user's side does not read: nothing is said of their position", (got, seen(ws), told(ws)))


def legs(ws, *rows):
    """More fills after world()'s first: (signed qty, {extra})."""
    with open(os.path.join(ws, "manager", "orders.jsonl"), "a") as f:
        for i, (q, more) in enumerate(rows):
            f.write(json.dumps({"ts": f"2026-12-02T00:00:0{i}", "symbol": "BTCUSDT", "exchange": "binance", "legs": [
                {"signed_diff": q * 100.0, "signed_qty": q, "fill_price": 100.0, "executed_qty": abs(q), "reduce_only": q < 0, **more}]}) + "\n")
    return ws


owed = "\nb = p.ledger_positions()['BTCUSDT']\nheld = lambda: [round(b['qty'], 9), round(b['netted'], 9), round(b['owed'], 9)]"
for label, first, more, want in (
        ("wholly offset", (3.0, 1.0), (), [1.0, 1.0, 1.0]),
        ("offset less than itself", (1.0, 3.0), (), [3.0, 1.0, 0.0]),
        ("wholly, then one that crossed", (3.0, 1.0), ((4.0, {"netted_qty": 2.0}),), [5.0, 3.0, 0.0]),
        ("crossed, then one wholly offset again", (1.0, 3.0), ((1.0, {"netted_qty": 1.0}),), [4.0, 2.0, 1.0]),
        ("an ordinary close filled", (3.0, 3.0), ((-1.0, {}),), [2.0, 2.0, 0.0]),
        ("a part was given back", (3.0, 3.0), ((-1.0, {"netted_exit": True, "reduce_only": False}),), [2.0, 2.0, 2.0]),
        ("crossed, one wholly offset again, and that one given back", (1.0, 3.0), ((1.0, {"netted_qty": 1.0}), (-1.0, {"netted_exit": True, "reduce_only": False})), [3.0, 1.0, 0.0]),
        ("the next entry says nothing: not known", (3.0, 1.0), ((1.0, {}),), [2.0, 1.0, 1.0])):
    got = run(legs(world(user=first[0], bot=first[1]), *more), owed)
    check(got == want, f"R the book, {label}: [held, offset, still to give back]", got)
ws = world(user=1.0, bot=1.0, account=-1.0)   # cannot be told from row S: the entry was the user's size exactly
got = run(ws, "rounds(4)")
check(got == 0 and seen(ws) == [[[-1.0, False]], -2.0, [], 0], "R the entry was exactly the user's size: sent, as in S", (got, seen(ws)))
ws = world(user=3.0, bot=1.0)   # a slice gave half back: the other half is still theirs
got = run(ws, """from lib import execute as ex
ex._finish("BTCUSDT", -100.0, None, True, "binance", [], "twap", 50.0, 100.0, True, filled_base=0.5, netted_exit=True)
s = json.load(open('sim/binance.json')); s['positions']['BTCUSDT']['size'] = 2.5; json.dump(s, open('sim/binance.json', 'w'))
rounds(4)""")
check(got == 0 and seen(ws)[:2] == [[[-0.5, False]], -3.0], "S an exit in slices stopped half way: the other half goes back too", (got, seen(ws)))
for name, twap in (("slices", True), ("one order", False)):
    ws = world(user=3.0, bot=1.0)
    got = run(ws, "rounds(1)" + ("""
import threading
from lib import execute as ex
seen_ = {'id': 'binance'}
T[0] += 70; p.time.time = lambda: T[0]
ex._make_slice_fn('BTCUSDT', None, True, 'binance', 'sell', threading.Event(), seen_, {})('BTCUSDT', 'sell', 50.0)
assert seen_.get('netted_exit') is True, seen_
""" if twap else "; rounds(1)"))
    check(got == (1.0 if twap else 0) and seen(ws)[0] == [[-0.5 if twap else -1.0, False]], f"S {name}: noted as given back", (got, seen(ws)))

# ── X ──
ws = world(user=1.0, bot=3.0, account=0.0)
got = run(ws, """import threading
from lib import execute as ex
fn = ex._make_slice_fn("BTCUSDT", None, True, "binance", "sell", threading.Event(), {"id": "binance"}, {})
w._account_short = lambda *a: True
ex._finish("BTCUSDT", -300.0, None, True, "binance", [], "twap", 200.0, 100.0, False, filled_base=2.0, writeoff="account held less than the book")
""")
check(got == 0 and seen(ws)[2:] == [[["short", 1.0, None]], 0], "X the last slice is in the log first: only the 1 that is left is told", (got, seen(ws), errs(ws)))

# ── A ──
ws = world(user=1.0, bot=3.0)
got = run(ws, "real = p._record_order_error\np._record_order_error = lambda *a, **k: None\nrounds(7)")
check(got == 0 and seen(ws)[2] == [], "A the book went, the row could not be written", (got, seen(ws)))
got = run(ws, "rounds(2)")
check(got == 0 and seen(ws)[2] == [["short", 1.0, None]], "A …said by the next rounds, once", seen(ws))
ws = world(user=1.0, bot=3.0)
got = run(ws, "real = p._save_book_check\np._save_book_check = lambda *a: real(*a) if sys._getframe(1).f_code.co_name != 'tells_netted_left' else (_ for _ in ()).throw(OSError('disk full'))\nrounds(7)")
check(got == 0 and seen(ws)[0] == [[-2.0, True]], "A that it cannot be noted never keeps the row on the book", (got, seen(ws)))
ws = world(user=1.0, bot=3.0)
os.makedirs(os.path.join(ws, "state", "book_check.json"))   # nothing can be saved there
got = run(ws, "rounds(7)")
check(got == 0 and seen(ws)[0] == [[-2.0, True]], "A …nor does a disk that takes none of it", (got, seen(ws)))

# ── E ── the bot's 2 are there all along
SHOW = "def show(q):\n    s = json.load(open('sim/binance.json')); s['positions']['BTCUSDT'] = {'side': 'long', 'size': q}; json.dump(s, open('sim/binance.json', 'w'))\n"
EMPTY = "\n_g0 = get_positions\ndef get_positions(env, book_months=None):\n    return [] if os.path.exists('empty') else _g0(env)\n"
REFUSED = '''
_f0 = _fill
def _fill(symbol, d, reduce_only):
    open('asked', 'a').write('x')
    if os.path.exists('empty'):
        raise RuntimeError("the exchange is busy")
    return _f0(symbol, d, reduce_only)
'''
NOT_SENT = '''
_f0 = _fill
def _fill(symbol, d, reduce_only):
    open('asked', 'a').write('x')
    return False if os.path.exists('empty') else _f0(symbol, d, reduce_only)
'''


def mids_(ws):
    return json.load(open(os.path.join(ws, "mid"))) if os.path.exists(os.path.join(ws, "mid")) else None


def empty_world(how, **kw):
    ws = world(**{"user": 1.0, "bot": 3.0, **kw})
    for name, more in (("order", how), ("account", EMPTY)):
        with open(os.path.join(ws, "lib", f"{name}_binance.py"), "a") as f:
            f.write(more)
    return ws


for label, how in (("the exchange refuses the close", REFUSED), ("the order lib reads 0 and sends nothing", NOT_SENT)):
    for gap in (6, 300):
        ws = empty_world(how)
        got = run(ws, f"open('empty', 'w')\nrounds(1); T[0] += {gap} - 70; rounds(1); a = [held(), len(open('asked').read())]\n"
                      "os.remove('empty'); rounds(1); b = json.load(open('sim/binance.json'))['positions']['BTCUSDT']['size']; rounds(7)\nprint(a, b, file=open('mid', 'w'))")
        mid = open(os.path.join(ws, "mid")).read().strip()
        check(got == 0 and mid == "[3.0, 2] 0.0" and seen(ws)[:2] == [[[-2.0, True]], 0.0]
              and [t for t in told(ws) if t[0] in ("ledger_short", "netted_writeoff")] == [THEIRS(1.0)],
              f"E {label}, two empty reads {gap} s apart: the book stands, and the 2 are closed the round it reads again", (got, mid, seen(ws), errs(ws)))
    ws = empty_world(how)
    got = run(ws, "open('empty', 'w')\nrounds(8)\nprint(len(open('asked').read()), file=open('mid', 'w'))")
    asked = int(open(os.path.join(ws, "mid")).read())
    check(got == 0 and asked >= 4 and [(e["kind"], e["qty"], e.get("check")) for e in errs(ws) if e.get("kind") in ("ledger_short", "netted_writeoff")]
          == [("ledger_short", 2.0, True), ("netted_writeoff", 1.0, None)],
          f"E {label}, it stays empty: asked for once a minute, then off the book, and they are told to check", (got, asked, errs(ws)))
ws = empty_world(REFUSED.replace("'empty'", "'refuse'"))
got = run(ws, "open('refuse', 'w'); open('empty', 'w')\nrounds(3)\nos.remove('empty'); rounds(1); open('empty', 'w'); rounds(3)")
check(got == 3.0 and not [t for t in told(ws) if t[0] in ("ledger_short", "netted_writeoff")] and seen(ws)[0] == [],
      "E a read that shows it starts the count over", (got, seen(ws), told(ws)))
FAILS = "\n_g2 = get_positions\ndef get_positions(env, book_months=None):\n    if os.path.exists('fails'):\n        raise RuntimeError('timeout')\n    return _g2(env)\n"
SEQ = """
def seq(what):
    out = []
    for x in what.split():
        for name in ('fails', 'empty'):
            if os.path.exists(name): os.remove(name)
        if x[0] in 'fe': open({'f': 'fails', 'e': 'empty'}[x[0]], 'w')
        T[0] += int(x[1:]) - 70
        try: rounds(1)
        except RuntimeError: pass
        out.append(held())
    return out
"""
for user, position, label in ((1.0, 0.0, "offset, the strategy is out"), (0.0, 1.0, "nothing offset, the strategy is in")):
    for what, want, name in (("e20 f70 f70 e20 f70 e70 e70", [3.0] * 7, "failed reads in between: not three in a row"),
                             ("e20 f70 e20 e70 e70 e70 e70", [3.0] * 5 + [None, 0.0], "three in a row after the failed one: off the book"),
                             ("e20 e70 e70 e70 e70", [3.0, 3.0, 3.0, None, 0.0], "none failed: as it was")):
        ws = empty_world(REFUSED, user=user, position=position)
        with open(os.path.join(ws, "lib", "account_binance.py"), "a") as f:
            f.write(FAILS)
        got = run(ws, SEQ + f"json.dump(seq({what!r}), open('mid', 'w'))")
        mid = json.load(open(os.path.join(ws, "mid"))) if os.path.exists(os.path.join(ws, "mid")) else None
        check(mid and len(mid) == len(want) and all(w is None or m == w for m, w in zip(mid, want)), f"E {label}; {name}", (got, mid, told(ws)))
for x, want in (("e", 0.0), ("f", 3.0)):
    ws = empty_world(REFUSED, user=0.0, position=1.0)
    with open(os.path.join(ws, "lib", "account_binance.py"), "a") as f:
        f.write(FAILS)
    got = run(ws, SEQ + f"w.position_margin = lambda v: 'unknown'\njson.dump(seq('e20 e300 e300 {x}70 e300'), open('mid', 'w'))")
    mid = json.load(open(os.path.join(ws, "mid"))) if os.path.exists(os.path.join(ws, "mid")) else [None]
    check(mid[-1] == want, f"E the margin cannot be read, a quarter of an hour of nothing{'' if x == 'e' else ', one read failed'}: {want:g} in the book", (got, mid, told(ws)))
# …off the book by reads of nothing, and the account shows it again: told once, to check. It may be the user's own by now
BACK = "[[r['side'], r.get('rest')] for r in json.load(open('manager/order_errors.json')) if r.get('kind') == 'ledger_back']"
WIPE = SEQ + SHOW + "seq('g20 g70 g70'); a = [seq('e70 e70 e70 e70')[-1]]\n"


def wiped(body, user=0.0):
    ws = empty_world(REFUSED, user=0.0, position=1.0, account=3.0 + user)
    got = run(ws, WIPE + body + f"\njson.dump([a, {BACK}, p._load_book_check()['wiped']], open('mid', 'w'))")
    return ws, got, json.load(open(os.path.join(ws, "mid"))) if os.path.exists(os.path.join(ws, "mid")) else None


ONE = [["long", None]]
for back, user, rows, label in ((3.0, 0.0, ONE, "the bot's 3 show again"), (4.0, 1.0, ONE, "the user's 1 beside them do too"),
                                (1.0, 1.0, [], "only the user's 1 shows"), (3.0, 1.0, [], "less than the two together shows")):
    ws, got, mid = wiped(f"show({back}); seq('g70 g70 g70')", user)
    check(mid == [[0.0], rows, {}] and len(errs(ws)) == 1 + len(rows), f"E off the book by reads of nothing, then {label}: {'told once' if rows else 'nothing told'}", (got, mid, told(ws)))
ws, got, mid = wiped("show(3.0); seq('g70 e70 e70 e70 g70 g70')")
again = run(ws, f"rounds(3); json.dump({BACK}, open('mid', 'w'))")
check(mid == [[0.0], ONE, {}] and mids_(ws) == ONE, "E …it goes and shows once more, and another process looks: still the one", (got, mid, again, mids_(ws)))
ws, got, mid = wiped(f"import os\nreal = p._look_at_wiped\ndef die(*a):\n    real(*a)\n    if {BACK}: os._exit(1)\np._look_at_wiped = die\nshow(3.0); seq('g70 g70')")
again = run(ws, f"rounds(3); json.dump({BACK}, open('mid', 'w'))")
check(mid is None and mids_(ws) == ONE, "E …the process ends right after saying it: the next one does not say it again", (got, mid, again, mids_(ws)))
check(all(w not in errs(ws)[-1]["error"] for w in ("讀錯", "读错", "misread", "wrong")) and any(w in errs(ws)[-1]["error"] for w in ("可能", "may have")),
      "E …it says the position may have been there, not that a read was wrong", errs(ws)[-1])
ws, got, mid = wiped("os.remove('empty'); show(0.0); seq('g70 g70'); T[0] += 3600; show(3.0); seq('g70 g70')")
check(mid == [[0.0], ONE, {}], "E it was gone, and an hour later the user opened as much: the same words, once", (got, mid))
ws, got, mid = wiped("os.remove('empty'); show(0.0); seq('g70 g70'); T[0] += 90000; show(3.0); seq('g70 g70')")
check(mid == [[0.0], [], {}], "E …more than a day later: nothing", (got, mid))
ws, got, mid = wiped("json.dump({'symbol': 'BTCUSDT', 'position': 0.0}, open('strategies/s1/state.json', 'w')); os.remove('empty'); show(0.0); seq('g70')\n"
                     "json.dump({'symbol': 'BTCUSDT', 'position': 1.0}, open('strategies/s1/state.json', 'w')); seq('g70 g70'); a.append(held())")
check(mid == [[0.0, 3.0], [], {}], "E …the strategy bought again and that is what shows: nothing", (got, mid))
ws, got, mid = wiped("real = p._record_order_error\np._record_order_error = lambda *a, **k: None\nshow(3.0); seq('g70')\np._record_order_error = real; seq('g70 g70')")
check(mid == [[0.0], ONE, {}], "E …the row could not be written: said by the next round", (got, mid))
# the account shows another position all along, and none of this one
OTHER = ("def other(q):\n    s = json.load(open('sim/binance.json')); s['positions'] = {'BTCUSDT': {'side': 'long', 'size': q}, 'ETHUSDT': {'side': 'long', 'size': 2.0}}\n"
         "    json.dump(s, open('sim/binance.json', 'w'))\n")
ws, got, mid = wiped(OTHER + "other(0.0); seq('g70 g70'); other(3.0); seq('g70 g70')")
check(mid == [[0.0], ONE, {}], "E …it reads 0 beside another position for a few minutes, and shows again: told once", (got, mid))
ws, got, mid = wiped(OTHER + "other(0.0); seq('g70'); T[0] += 900; seq('g70'); b = dict(p._load_book_check()['wiped']); other(3.0); seq('g70 g70'); a.append(len(b))")
check(mid == [[0.0, 0], [], {}], "E …a quarter of an hour later it still reads 0 beside it: gone, and nothing is told of what shows after", (got, mid))
# 全部平倉 while the account reads as if it held none of it: the book is emptied, and it shows again
PRESS = "import subprocess\ndef press():\n    e = {k: v for k, v in os.environ.items()}\n    subprocess.run([sys.executable, 'manager/flatten.py', '--close-id', 'ca1'], env=e, capture_output=True)\n"
for label, gone, back, user, rows in (("the whole account reads empty", "open('empty', 'w')", "os.remove('empty')", 0.0, ONE),
                                      ("the user's own 1 went with it and only that shows", "open('empty', 'w')", "os.remove('empty'); show(1.0)", 1.0, []),
                                      ("…and less than the two together shows", "open('empty', 'w')", "os.remove('empty'); show(3.0)", 1.0, []),
                                      ("…and all of it shows", "open('empty', 'w')", "os.remove('empty')", 1.0, ONE),
                                      ("another position still shows", "other(0.0)", "other(3.0)", 0.0, ONE)):
    ws = empty_world(REFUSED, user=0.0, position=1.0, account=3.0 + user)
    got = run(ws, SEQ + SHOW + OTHER + PRESS + f"seq('g20 g70 g70'); {gone}; a = [held()]; press(); a.append(held()); {back}\nrounds(3); json.dump([a, {BACK} if os.path.exists('manager/order_errors.json') else []], open('mid', 'w'))")
    last = get(ws, "state/last_flatten.json", {})
    check(mids_(ws) == [[3.0, 0.0], rows] and last.get("ok") is True and "left" not in last and seen(ws)[0] == [],
          f"E 全部平倉, {label}: {'told once' if rows else 'nothing told'}, nothing sent", (got, mids_(ws), last, errs(ws)))
# …the first read of it shows the position, the ones after nothing, and the exchange takes no close
ONCE = "\nimport sys\n_g3 = get_positions\ndef get_positions(env, book_months=None):\n    r = _g3(env)\n    if os.path.exists('once') and 'flatten' in sys.argv[0]:\n        open('empty', 'w').close()\n    return r\n"
for label, back, user, rows in (("and it shows again", "show(3.0)", 0.0, ONE), ("and only the user's own 1 shows", "show(1.0)", 1.0, []), ("and it was closed", "show(0.0)", 0.0, [])):
    ws = empty_world(REFUSED, user=0.0, position=1.0, account=3.0 + user)
    with open(os.path.join(ws, "lib", "account_binance.py"), "a") as f:
        f.write(ONCE)
    with open(os.path.join(ws, "lib", "order_binance.py"), "a") as f:
        f.write("\n_c3 = close_position_partial\ndef close_position_partial(*a, **k):\n    return False if os.path.exists('empty') else _c3(*a, **k)\n")
    got = run(ws, SEQ + SHOW + PRESS + f"seq('g20 g70 g70'); open('once', 'w'); a = [held()]; press(); a += [held(), os.path.exists('empty')]; os.remove('once'); os.remove('empty'); {back}\nrounds(3); json.dump([a, {BACK} if os.path.exists('manager/order_errors.json') else []], open('mid', 'w'))")
    check(mids_(ws) == [[3.0, 0.0, True], rows] and seen(ws)[0] == [], f"E 全部平倉, gone from the second read on, {label}: {'told once' if rows else 'nothing told'}", (got, mids_(ws), errs(ws), seen(ws)))
ws = empty_world(REFUSED, user=0.0, position=1.0, account=3.0)
got = run(ws, SEQ + PRESS + "seq('g20 g70 g70'); open('empty', 'w'); a = []\ndef margin(venue):\n    if not a: press(); a.append(held())\n    return 'none'\n"
              f"p._margin_left = margin; rounds(1); p._margin_left = lambda v: 'none'; os.remove('empty'); rounds(3); json.dump([a, {BACK} if os.path.exists('manager/order_errors.json') else []], open('mid', 'w'))")
check(mids_(ws) == [[0.0], ONE], "E 全部平倉 …pressed while the reconciler asks for the margin, in the middle of its round: told once", (got, mids_(ws), errs(ws)))
ws = empty_world(REFUSED, user=0.0, position=1.0, account=3.0)
got = run(ws, SEQ + "seq('g20 g70 g70'); open('empty', 'w')")
press(ws)
got = run(ws, f"os.remove('empty'); rounds(3); json.dump({BACK}, open('mid', 'w'))")
check(mids_(ws) == ONE, "E 全部平倉 …and the reconciler starts anew before it shows: told once", (got, mids_(ws)))
ws = empty_world(REFUSED, user=0.0, position=1.0, account=3.0)
got = run(ws, SEQ + "seq('g20 g70 g70')")
press(ws)
check(get(ws, "state/book_check.json", {}).get("wiped", {}) == {}, "E 全部平倉 that closes what the account shows notes nothing", get(ws, "state/book_check.json"))
for standing, rest in ((True, "stops"), (False, None)):
    ws, got, mid = wiped(f"w.own_stops_standing = lambda *a: {standing}\nshow(3.0); seq('g70 g70')")
    check(mid == [[0.0], [["long", rest]], {}] and (errs(ws)[-1]["error"].endswith(("平掉後，再取消 Blave 掛的停損停利單。", "平掉后，再取消 Blave 挂的止损止盈单。", "take-profit too.")) is standing),
          f"E …a stop of Blave's {'still there: cancel it after' if standing else 'not there: no word of one'}", (got, mid, errs(ws)[-1:]))
# the user paused and closed everything in between; or their close-all is what took it off
ws, got, mid = wiped("")
press(ws)
halted = os.path.exists(os.path.join(ws, "state", "HALT"))
got = run(ws, SHOW + f"if os.path.exists('empty'): os.remove('empty')\nshow(3.0); rounds(3); json.dump({BACK}, open('mid', 'w'))")
check(halted and mids_(ws) == ONE and seen(ws)[1] == 3.0, "E the user paused and closed all in between, and it shows: told once, nothing is sent", (got, mids_(ws), seen(ws)))
ws = empty_world(REFUSED, user=0.0, position=1.0, account=3.0)
got = run(ws, SEQ + "seq('g20 g70 e70')\np.apply_ledger_writeoff('BTCUSDT', 'account holds none of it'); a = held()\n" + SHOW +
          f"os.remove('empty'); show(3.0); open('state/HALT', 'w').write('{{}}'); rounds(3); json.dump([a, {BACK}], open('mid', 'w'))")
check(mids_(ws) == [0.0, ONE], "E an order's own read of nothing took it off: the same", (got, mids_(ws), told(ws)))
ws = world(user=1.0, bot=1.0, position=1.0)
got = run(ws, "rounds(6)")
check(got == 1.0 and seen(ws) == [[], 0.0, [], 0], "E the strategy is in and the two are the same size: an account at 0 is as it should be", (got, seen(ws)))
for label, body in (("its strategy cannot be read", "open('strategies/s1/state.json', 'w').write('{')"), ("the amounts are gone", "os.remove('manager/portfolio_config.json')")):
    ws = world(user=1.0, bot=1.0, position=1.0)
    got = run(ws, f"rounds(2)\n{body}\nrounds(8)")
    check(got == 1.0 and seen(ws)[0] == [] and seen(ws)[2] == [], f"E …and {label}: the same", (got, seen(ws)))

# ── F ── the signal turns over: the entry waits for the old side to leave the book. The exchange's report that the close filled
# all the account showed settles that; without it the three reads do
FILLS = "import json; f = open('mid', 'w')\nfor i in range(7):\n    rounds(1); print(len(json.load(open('sim/binance.json')).get('orders_sent') or []), file=f, flush=True)"
def turns(ws, body=""):
    got = run(ws, body + FILLS)
    return got, [int(x) for x in open(os.path.join(ws, "mid")).read().split()]


def says(what):
    """The exchange fills the close, and answers `what`."""
    ws = world(user=1.0, bot=3.0, position=-1.0)
    with open(os.path.join(ws, "lib", "order_binance.py"), "a") as f:
        f.write("_whole = place_market_order\ndef place_market_order(env, symbol, direction, qty, client_order_id=None, reduce_only=False):\n"
                f"    r = _whole(env, symbol, direction, qty, client_order_id, reduce_only)\n    return {what} if reduce_only and r else r\n")
    return ws


ws = world(user=1.0, bot=3.0, position=-1.0)
got, n = turns(ws)
check(got == 3.0 and n[:3] == [1, 1, 2] and n[-1] == 2 and seen(ws)[0] == [[-2.0, True], [-3.0, False]] and told(ws) == [THEIRS(1.0)],
      "F the close filled all the account showed, by the exchange's report: one read of nothing, and the entry goes", (got, n, seen(ws), told(ws)))
for label, what, closed in (("does not say how much", "{**r, 'executed_qty': 0.0}", 2.0), ("says a part", "{**r, 'executed_qty': 1.0}", 2.0)):
    ws = says(what)
    got, n = turns(ws)
    check(n[:4] == [1, 1, 1, 1] and seen(ws)[0][0] == [-closed, True], f"F the exchange {label}: the entry waits for the three reads", (got, n, seen(ws), told(ws)))
ws = says("(_ for _ in ()).throw(__import__('lib.unconfirmed', fromlist=['x']).OrderOutcomeUnknown('no answer', venue='binance', venue_symbol=symbol, client_order_id=client_order_id))")
got, n = turns(ws, "rounds(1)\npid, e = next(iter(p._unconfirmed.load().items()))\np.book_unconfirmed(e['key'], e, 2.0, 100.0, 'test', pid=pid)\np._unconfirmed.release(pid)\n")
check(n[:3] == [1, 1, 1] and n[-1] == 2, "F no answer, and the fill found later: waits too", (got, n, seen(ws), told(ws)))
ws = world(user=1.0, bot=1.0, position=-1.0)
got, n = turns(ws)
check(n[:3] == [0, 0, 0] and n[-1] == 1, "F the two are the same size, so nothing was closed: a read of nothing is only a read", (got, n, seen(ws)))
for wait, want, label in ((2, [1, 2], "for a moment after the fill the exchange shows what it closed: the report still counts"),
                          (30, [1, 1], "half a minute later the position shows: the report no longer counts")):
    ws = world(user=1.0, bot=3.0, position=-1.0)
    got = run(ws, SHOW + f"rounds(1)\nos.utime('manager/orders.jsonl', (T[0], T[0])); show(2.0)\nT[0] += {wait} - 70\n"
                  "real = w.auto_place_order\nw.auto_place_order = lambda *a, **k: False\nrounds(1)\nw.auto_place_order = real; show(0.0)\n"
                  "a = []\nfor i in range(2):\n    rounds(1); a.append(len(json.load(open('sim/binance.json')).get('orders_sent') or []))\nprint(a, file=open('mid', 'w'))")
    check(json.loads(open(os.path.join(ws, "mid")).read()) == want, f"F {label}", (got, open(os.path.join(ws, "mid")).read(), seen(ws), told(ws)))

# ── N ── the read just before an entry fails, or shows nothing of what the round's own read showed of the user's
UNREAD = """
_g1 = get_positions
def get_positions(env, book_months=None):
    f = sys._getframe()
    while f and f.f_code.co_name != "_netted_room":
        f = f.f_back
    if f and os.path.exists("late"):
        raise RuntimeError("timeout")
    return [] if f and os.path.exists("none") else _g1(env)
import sys
"""
GOES = "def one():\n    rounds(1); return [(json.load(open('sim/binance.json')).get('orders_sent') or []), held()]\n"


def fresh(user, position=0.5, side="short", mode="oneway"):
    """Nothing of the bot's yet; the user holds `user` on `side`. The strategy's whole amount is 3."""
    ws = world(user=0.0, bot=3.0, position=position)
    open(os.path.join(ws, "manager", "orders.jsonl"), "w").close()
    put(ws, "sim/binance.json", {"positions": {"BTCUSDT": {"side": side, "size": user}}})
    for name, more in (("account", UNREAD), ("order", f"def get_position_mode(env):\n    return '{mode}'\n")):
        with open(os.path.join(ws, "lib", f"{name}_binance.py"), "a") as f:
            f.write(more)
    return ws


def p_netted(ws):
    """What the last entry says it offset."""
    return json.loads(open(os.path.join(ws, "manager", "orders.jsonl")).read().splitlines()[-1])["legs"][-1].get("netted_qty")


def mids(ws):
    p = os.path.join(ws, "mid")
    return json.loads(open(p).read()) if os.path.exists(p) else [None, None]   # the run ended before it: `got` says why


for flag, label in (("late", "fails"), ("none", "shows nothing of the user's")):
    for user in (4.0, 1.0):
        ws = fresh(user)
        got = run(ws, GOES + f"open('{flag}', 'w'); a = [one(), one()]; os.remove('{flag}'); a.append(one())\n"
                      "open('strategies/s1/state.json', 'w').write(json.dumps({'symbol': 'BTCUSDT', 'position': 0.0})); rounds(8)\njson.dump(a, open('mid', 'w'))")
        a, want = mids(ws), -4.0 if user == 4.0 else 0.0
        theirs = [] if user == 4.0 else [THEIRS(1.0)]
        check(a == [[[], 0.0], [[], 0.0], [[[1.5, False]], 1.5]] and got == 0 and seen(ws)[1] == want and told(ws) == theirs,
              f"N the user is short {user:g} and the read before the entry {label}: nothing goes out until it reads, and what was offset is known at the exit",
              (got, a, seen(ws), told(ws)))
ws = fresh(0.0)
got = run(ws, GOES + "open('none', 'w'); json.dump(one(), open('mid', 'w'))")
check(mids(ws) == [[[1.5, False]], 1.5], "N the user holds nothing and it shows nothing: the entry goes", (got, mids(ws)))
ws = fresh(4.0, mode="hedge")
got = run(ws, GOES + "open('late', 'w'); json.dump(one(), open('mid', 'w'))")
check(mids(ws)[0] == [[1.5, False]], "N the account keeps both sides: nothing is offset, the entry goes", (got, mids(ws)))
ws = world(user=0.0, bot=3.0, position=-1.0)
got = run(ws, GOES + "json.dump(one(), open('mid', 'w'))")
check(mids(ws) == [[[-3.0, True], [-3.0, False]], 3.0], "N a turn-over with nothing of the user's: what the round showed was the bot's own, the entry goes in the same round", (got, mids(ws)))
ws = fresh(4.0, position=-1.0, side="long")
legs(ws, (3.0, {}))
got = run(ws, GOES + "open('none', 'w'); a = [one()]; os.remove('none'); a.append(one()); json.dump(a, open('mid', 'w'))")
check(mids(ws) == [[[[-3.0, True]], 0.0], [[[-3.0, True], [-3.0, False]], 3.0]] and p_netted(ws) == 1.0,
      "N a turn-over beside the user's own 1: the round showed 4, the bot's 3 of them; the entry waits for the read of their 1", (got, mids(ws), p_netted(ws)))
SLICES = """import threading
from lib import execute as ex
rows = []
ex._finish = lambda *a, **k: rows.append([a[6], round(a[7], 2), k.get('below_min', False), k.get('halted', False), k.get('netted_qty', 0.0)])
ex._touch_kick = lambda: rows.append('kick')
sent = lambda: json.load(open('sim/binance.json')).get('orders_sent') or []
"""
ws = fresh(1.0, position=0.0)
got = run(ws, SLICES + """rounds(1)
s, why = {'id': 'binance'}, {}
fn = ex._make_slice_fn('BTCUSDT', None, False, 'binance', 'buy', threading.Event(), s, why)
for i in range(3): fn('BTCUSDT', 'buy', 50.0)
json.dump([sent(), s.get('netted'), why], open('mid', 'w'))""")
check(mids(ws) == [[[0.5, False]] * 3, 1.0, {}], "N slices that use up the user's side and go past it: every one goes", (got, mids(ws)))
ws = fresh(4.0, position=0.0)
got = run(ws, SLICES + """rounds(1)
def twap(symbol, side, total, duration_min, n, fn, *a, **k):
    fn(symbol, side, 50.0); open('late', 'w')
    try: fn(symbol, side, 50.0)
    except RuntimeError: os.remove('late')
    return {'total_filled': 50.0, 'vwap': 100.0, 'aborted': True}
ex.run_twap = twap
ex._twap_thread('BTCUSDT', 300.0, None, False, 'binance', [], 10, 6, threading.Event())
json.dump([sent(), rows, len(p.json.load(open('manager/order_errors.json'))) if os.path.exists('manager/order_errors.json') else 0], open('mid', 'w'))""")
check(mids(ws) == [[[0.5, False]], [["twap:10m", 50.0, False, "the user's side of the account did not read", 0.5], "kick"], 0],
      "N slices, one of them on a read that fails: the rest is not sent in one market order; what filled is booked and a round takes up the rest", (got, mids(ws)))
ws = fresh(4.0, position=0.0)
with open(os.path.join(ws, "lib", "order_binance.py"), "a") as f:
    f.write("def get_bbo(env, s):\n    return {'bid': 100.0, 'ask': 100.1}\ndef get_order(env, s, o):\n    return {}\ndef cancel_order(env, s, order_id=None, client_order_id=None):\n    return {}\n"
            "def place_limit_order(env, s, d, qty, px, client_order_id=None, reduce_only=False, post_only=True):\n    open('limit', 'w').write('x')\n    return False\n")
got = run(ws, SLICES + """rounds(1); open('late', 'w')
tools = w.auto_limit_toolkit('BTCUSDT')
ex._chase_thread('BTCUSDT', 150.0, None, False, 'binance', [], tools, threading.Event())
a = [os.path.exists('limit'), sent(), list(rows), os.path.exists('manager/order_errors.json')]
del rows[:]; os.remove('late'); ex._chase_thread('BTCUSDT', 150.0, None, False, 'binance', [], tools, threading.Event())
json.dump([a, os.path.exists('limit'), rows], open('mid', 'w'))""")
check(mids(ws)[0] == [False, [], [["chase", 0.0, True, False, 0.0]], False] and mids(ws)[1] is True,
      "N a chase: neither a limit nor a market order goes out, no failed order is told; it reads, and the limit goes", (got, mids(ws)))

# …the position is there and the exchange's position mode does not read
for user, want in ((4.0, 1.5), (1.0, 1.0)):
    ws = fresh(user)
    with open(os.path.join(ws, "lib", "order_binance.py"), "a") as f:
        f.write("import os\ndef get_position_mode(env):\n    if os.path.exists('nomode'):\n        raise RuntimeError('timeout')\n    return 'oneway'\n")
    got = run(ws, GOES + "open('nomode', 'w'); a = [one(), one()]; os.remove('nomode'); a.append(one()); json.dump(a, open('mid', 'w'))")
    check(mids(ws) == [[[], 0.0], [[], 0.0], [[[1.5, False]], 1.5]] and p_netted(ws) == want and errs(ws) == [],
          f"N the user is short {user:g} and the position mode does not read: nothing goes out until it does, and what is offset is on record", (got, mids(ws), errs(ws)))
ws = fresh(4.0)
got = run(ws, GOES + "import lib.order_binance as o\ndel o.get_position_mode; json.dump(one(), open('mid', 'w'))")
check(mids(ws) == [[[1.5, False]], 1.5] and not p_netted(ws), "N an order lib that has no position mode to read: the entry goes, as it did", (got, mids(ws)))

# ── Z ── `blank`: every read shows nothing; `down`: every read fails
BLANK = """
_g2 = get_positions
def get_positions(env, book_months=None):
    if os.path.exists("down"):
        raise RuntimeError("timeout")
    return [] if os.path.exists("blank") else _g2(env)
"""
SIG = """def sig(x): json.dump({'symbol': 'BTCUSDT', 'position': x}, open('strategies/s1/state.json', 'w'))
def sent(): return json.load(open('sim/binance.json')).get('orders_sent') or []
def acct(q, **more):
    s = json.load(open('sim/binance.json')); s['positions'] = {'BTCUSDT': {'side': 'long' if q > 0 else 'short', 'size': abs(q)}, **more}
    json.dump(s, open('sim/binance.json', 'w'))
def blank(on): open('blank', 'w') if on else os.remove('blank')
def fails():
    open('down', 'w')
    try: rounds(1)
    except RuntimeError: pass
    os.remove('down')
def go(n):
    out = []
    for _ in range(n):
        rounds(1); out.append(len(sent()))
    return out
"""


def zero(body, user=4.0, side="short", mode="oneway", position=0.0, before=None):
    ws = fresh(user, position=position, side=side, mode=mode)
    with open(os.path.join(ws, "lib", "account_binance.py"), "a") as f:
        f.write(BLANK)
    if before:
        before(ws)
    return ws, run(ws, SIG + body)


ws, got = zero("rounds(1); blank(1); sig(0.5); a = go(2); blank(0); a += go(1); json.dump(a, open('mid', 'w')); sig(0.0); rounds(6)")
check(mids(ws) == [0, 0, 1] and got == 0 and seen(ws)[1] == -4.0 and errs(ws) == [],
      "Z the user is short 4, the account reads empty twice and an entry is due: it waits, and the exit gives all of it back", (got, mids(ws), seen(ws), errs(ws)))
ws, got = zero("rounds(1); blank(1); sig(0.5); a = go(2); blank(0); a += go(1); json.dump(a, open('mid', 'w')); sig(0.0); rounds(8)", user=1.0)
check(mids(ws) == [0, 0, 1] and got == 0 and told(ws) == [THEIRS(1.0)], "Z the user is short 1: the same, and at the exit they are told of the 1", (got, mids(ws), told(ws)))
ws, got = zero("rounds(1); acct(0.0); sig(0.5); json.dump(go(5), open('mid', 'w'))")
check(mids(ws) == [0, 0, 0, 1, 1] and got == 1.5 and errs(ws) == [], "Z the user closed it: the entry goes once three minutes of reads have said so", (got, mids(ws), errs(ws)))
ws, got = zero("rounds(1); acct(0.0); go(4); sig(0.5); json.dump(go(1), open('mid', 'w'))")
check(mids(ws) == [1], "Z …they had said so before the signal: it goes at once", (got, mids(ws)))
ws, got = zero("rounds(1); acct(0.0); sig(0.5); a = go(3); fails(); a += go(5); json.dump(a, open('mid', 'w'))")
check(mids(ws) == [0, 0, 0, 0, 0, 0, 1, 1], "Z a read that fails in between: the three start over", (got, mids(ws)))
ws, got = zero("rounds(1); acct(0.0); sig(0.5); a = go(2); T[0] += 1000; a += go(4); json.dump(a, open('mid', 'w'))")
check(mids(ws) == [0, 0, 0, 0, 0, 1], "Z a quarter of an hour without a read in between: they start over", (got, mids(ws)))
ws, got = zero("rounds(1); acct(0.0); rounds(2); acct(-4.0); rounds(1); acct(0.0); sig(0.5); json.dump(go(5), open('mid', 'w'))")
check(mids(ws) == [0, 0, 0, 1, 1], "Z a read that shows it again in between: they start over", (got, mids(ws)))
ws, got = zero("rounds(1); acct(0.0); sig(0.5); rounds(2); open('clock', 'w').write(str(T[0]))")
again = run(ws, SIG + "T[0] = float(open('clock').read()); json.dump(go(3), open('mid', 'w'))")
check(got == 0 and mids(ws) == [0, 1, 1], "Z another process goes on from what the one before saw", (got, again, mids(ws)))
ws, got = zero("rounds(1); acct(0.0); sig(0.5); a = go(1); T[0] += 230; a += go(1); T[0] += 230; a += go(1); json.dump(a, open('mid', 'w'))")
check(mids(ws) == [0, 0, 1], "Z two reads five minutes apart are two: it takes a third", (got, mids(ws)))
# who never showed one is as before
ws, got = zero("rounds(1); blank(1); sig(0.5); json.dump(go(1), open('mid', 'w'))", user=0.0)
check(mids(ws) == [1], "Z the account never showed anything: the entry goes in that round", (got, mids(ws)))
ws, got = zero("rounds(1); acct(0.0); sig(0.5); json.dump(go(1), open('mid', 'w'))", side="long")
check(mids(ws) == [1], "Z what the user had was on the entry's own side: it goes", (got, mids(ws)))
ws, got = zero("rounds(1); acct(0.0); sig(0.5); json.dump(go(1), open('mid', 'w'))", mode="hedge")
check(mids(ws) == [1], "Z the account keeps both sides: it goes", (got, mids(ws)))
ws, got = zero("acct(0.0, ETHUSDT={'side': 'short', 'size': 2.0}); rounds(1); acct(0.0); sig(0.5); json.dump(go(1), open('mid', 'w'))", user=0.0)
check(mids(ws) == [1], "Z it was in another symbol: it goes", (got, mids(ws)))
ws, got = zero("acct(-4.0, ETHUSDT={'side': 'short', 'size': 2.0}); rounds(1); acct(0.0, ETHUSDT={'side': 'short', 'size': 2.0}); sig(0.5); json.dump(go(1), open('mid', 'w'))", user=0.0)
check(mids(ws) == [1], "Z this one went and another symbol still shows: the account reads, it goes", (got, mids(ws)))
ws, got = zero("rounds(1); sig(0.5); rounds(2); acct(1.5); sig(1.0); json.dump(go(1), open('mid', 'w'))")
check(mids(ws) == [2], "Z the user's went and the bot's own still shows: the account reads, it goes", (got, mids(ws)))
ws, got = zero("sig(-0.5); rounds(2); acct(0.0); sig(0.5); a = go(6); json.dump(sent(), open('mid', 'w'))", user=0.0)
check([q for q, ro in mids(ws) if not ro] == [-1.5, 1.5] and "entry_waits_other_side_unread" not in open(os.path.join(ws, "state", "audit.jsonl")).read(),
      "Z what was there was the bot's own: a turn-over waits for nothing of this", (got, mids(ws)))
def unknown(ws):
    with open(os.path.join(ws, "lib", "order_binance.py"), "a") as f:
        f.write("_known = place_market_order\ndef place_market_order(env, symbol, direction, qty, client_order_id=None, reduce_only=False):\n"
                "    r = _known(env, symbol, direction, qty, client_order_id, reduce_only)\n    if not os.path.exists('unknown'):\n        return r\n"
                "    raise __import__('lib.unconfirmed', fromlist=['x']).OrderOutcomeUnknown('no answer', venue='binance', venue_symbol=symbol, client_order_id=client_order_id)\nimport os\n")


ws, got = zero("rounds(1); open('unknown', 'w'); sig(0.5); rounds(3); a = [held(), sent()]; os.remove('unknown'); p._unconfirmed.release(next(iter(p._unconfirmed.load())))\n"
               "acct(0.0); sig(-0.5); json.dump([a, go(1)], open('mid', 'w'))", user=0.0, before=unknown)
check(mids(ws) == [[0.0, [[1.5, False]]], [2]], "Z what showed was an order of the bot's the book did not have yet: not taken for the user's, the next entry goes", (got, mids(ws)))
ws, got = zero("rounds(1); open('unknown', 'w'); sig(0.5); rounds(1); real = p._settle_parked; p._settle_parked = lambda: None; rounds(2); p._settle_parked = real; a = [held(), sent()]\n"
               "os.remove('unknown'); p._unconfirmed.release(next(iter(p._unconfirmed.load()))); acct(0.0); sig(-0.5); json.dump([a, go(1)], open('mid', 'w'))", user=0.0, before=unknown)
check(mids(ws) == [[0.0, [[1.5, False]]], [2]], "Z …nor while which orders those are cannot be read", (got, mids(ws)))
# what an entry of ours offset is not missing
ws, got = zero("rounds(1); sig(1/3); rounds(1); a = [acct_now()]; sig(1.0); a += go(1) + [acct_now()]; json.dump(a, open('mid', 'w'))".replace("acct_now()", "json.load(open('sim/binance.json'))['positions']['BTCUSDT']['size']"), user=1.0)
check(mids(ws) == [0.0, 2, 2.0], "Z the bot's entry was as large as the user's short, so the account is empty: adding to it does not wait", (got, mids(ws)))
ws, got = zero("rounds(1); sig(1/3); rounds(1); sig(0.0); rounds(6); sig(0.5); n = len(sent()); json.dump([held(), go(1)[0] - n], open('mid', 'w'))", user=1.0)
check(mids(ws) == [0, 1] and told(ws) == [THEIRS(1.0)], "Z …nor does the next entry, once that is settled and told", (got, mids(ws), told(ws)))
# exits go
ws, got = zero("rounds(1); blank(1); sig(0.0); json.dump(go(1), open('mid', 'w'))", user=2.0, side="long", position=0.5)
check(mids(ws) == [2] and seen(ws)[0] == [[1.5, False], [-1.5, True]], "Z an exit goes in the first round that reads empty", (got, mids(ws), seen(ws)))
ws, got = zero("rounds(1); blank(1); sig(-0.5); a = go(2); blank(0); a += go(1); json.dump([a, sent()], open('mid', 'w'))", user=2.0, side="long", position=0.5)
check(mids(ws)[0][:2] == [2, 2] and mids(ws)[1] == [[1.5, False], [-1.5, True], [-1.5, False]] and p_netted(ws) == 1.5,
      "Z a turn-over beside the user's own long 2: the exit goes, the entry waits until their 2 shows", (got, mids(ws), p_netted(ws)))

# ── M ── the book's 0.18 cost 9 and is worth 18 now
ws = world(user=0.18, bot=1.0, cost=50.0)
got = run(ws, "rounds(8)")
check(got == 0 and seen(ws) == [[[-0.82, True]], 0.0, [["short", 0.18, None]], 0], "M neither side is there: the 0.18 comes off, told once", (got, seen(ws)))
ws = world(user=0.09, bot=1.0)
got = run(ws, "rounds(8)")
check(got == 0 and seen(ws) == [[[-0.91, True]], 0.0, [["short", 0.09, None]], 0], "M …worth 9 now: the same", (got, seen(ws)))
ws = world(user=3.0, bot=0.18, cost=50.0)
got = run(ws, "rounds(6)")
check(got == 0 and seen(ws) == [[[-0.18, False]], -3.0, [], 0], "M the user's short is there and the 0.18 is worth 18: given back by one order, no row", (got, seen(ws)))
ws = world(user=3.0, bot=0.18, cost=50.0)
got = run(ws, "open('state/HALT', 'w').write('{}')\nrounds(6)")
check(got == 0.18 and seen(ws)[0] == [], "M …while trading is paused: nothing goes", (got, seen(ws)))
ws = world(user=3.0, bot=0.09)
got = run(ws, "rounds(6)")
check(got == 0.09 and seen(ws) == [[], -2.91, [], 0], "M …worth 9 now, on an exchange that takes nothing off for it: the row stands", (got, seen(ws)))
MIN_QTY = "\ndef get_contract_rules(env, symbol):\n    return {'step': 0.001, 'contract_value': 1.0, 'min_notional': 0.0, 'min_qty': %s}\n"
for least, want in ((0.3, [0.18, [[], -2.82, [], 0]]), (0.18, [0, [[[-0.18, False]], -3.0, [], 0]])):
    ws = world(user=3.0, bot=0.18, cost=50.0)
    with open(os.path.join(ws, "lib", "order_binance.py"), "a") as f:
        f.write(MIN_QTY % least)
    got = run(ws, "rounds(6)")
    check([got, seen(ws)] == want, f"M an exchange whose minimum is a quantity ({least}): that decides", (got, seen(ws)))

# …two reads in a row, not one before and one after a read that shows the bot's
ws = world(user=1.0, bot=3.0, account=-1.0, cost=3.0)
got = run(ws, "acct = lambda q: json.dump({**json.load(open('sim/binance.json')), 'positions': {'BTCUSDT': {'side': 'long' if q > 0 else 'short', 'size': abs(q)}}}, open('sim/binance.json', 'w'))\n"
              "rounds(1); acct(2.0); rounds(1); acct(-1.0); rounds(1); print(held(), file=open('mid', 'w')); rounds(1)")
check(open(os.path.join(ws, "mid")).read().strip() == "1.0" and got == 0, "M the other side, the bot's (the 2 there are closed), the other side: not two in a row", (got, open(os.path.join(ws, "mid")).read(), errs(ws)))

# what is missing is told however often the bot traded this symbol before
ws = world(user=1.0, bot=3.0, account=1.0)
rows = open(os.path.join(ws, "manager", "orders.jsonl")).read()
with open(os.path.join(ws, "manager", "orders.jsonl"), "w") as f:
    for i in range(200):
        q = 3.0 if i % 2 == 0 else -3.0
        f.write(json.dumps({"ts": f"2026-11-02T00:{i // 60:02d}:{i % 60:02d}", "symbol": "BTCUSDT", "exchange": "binance", "legs": [
            {"signed_diff": q * 100.0, "signed_qty": q, "fill_price": 100.0, "executed_qty": 3.0, "reduce_only": q < 0}]}) + "\n")
    f.write(rows)
got = run(ws, "rounds(7)")
check(got == 0 and sorted(t[:3] for t in told(ws)) == [["ledger_short", "long", 1.0], ["netted_writeoff", "short", 1.0]], "D …after 100 round trips too", (got, told(ws)))

# ── C ──
ws = world(user=1.0, bot=3.0, position=1.0)
out = press(ws).out
got = run(ws, "")
check(got == 0 and seen(ws) == [[[-2.0, True]], 0.0, [["short", 1.0, None]], 0], "C close-all closes the 2, gives nothing back, says so", (got, seen(ws), out[-500:]))
ws = world(user=3.0, bot=1.0, position=1.0)
press(ws)
got = run(ws, "")
check(got == 0 and seen(ws) == [[[-1.0, False]], -3.0, [], 0], "C close-all, the user's is larger: as before, no row", (got, seen(ws)))
for label, kw, sent, off in (("closes the 2, gives nothing back, says so", {}, -2.0, [["short", 1.0, None]]),
                              ("the account held all 3: no row", {"account": 3.0}, -3.0, [])):
    ws = world(user=1.0, bot=3.0, position=1.0, **kw)
    shutil.rmtree(os.path.join(ws, "strategies"))   # it refuses while a strategy trades the symbol
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}, "amounts": {}})
    r = subprocess.run([sys.executable, "manager/close_symbol.py", "--venue", "binance", "--symbol", "BTCUSDT", "--side", "long",
                        "--key-name", "BINANCE_API_KEY", "--secret-name", "BINANCE_SECRET_KEY", "--share", "all"], cwd=ws,
                       env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    got = run(ws, "")
    check(got == 0 and seen(ws) == [[[sent, True]], 0.0, off, 0], f"C close_symbol {label}", (got, seen(ws), errs(ws), r.stdout[-500:], r.stderr[-300:]))

# row R in close_symbol: only the user's short shows, so there is no long to close
ws = world(user=1.0, bot=3.0, position=1.0, account=-1.0)
shutil.rmtree(os.path.join(ws, "strategies"))
put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}, "amounts": {}})
r = subprocess.run([sys.executable, "manager/close_symbol.py", "--venue", "binance", "--symbol", "BTCUSDT", "--side", "long",
                    "--key-name", "BINANCE_API_KEY", "--secret-name", "BINANCE_SECRET_KEY", "--share", "all"], cwd=ws,
                   env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
check("REFUSED" in r.stdout + r.stderr and run(ws, "") == 3.0 and seen(ws) == [[], -1.0, [], 0], "C close_symbol, only the user's side is there: refused, nothing sent, the book as it was",
      (r.returncode, seen(ws), r.stdout[-300:], r.stderr[-300:]))
got = run(ws, "rounds(6)")
check(got == 0 and seen(ws)[:2] == [[], -1.0] and [[e["kind"], e["side"], e["qty"]] for e in errs(ws)] == [["ledger_short", "long", 3.0]],
      "C …and the next rounds take it off, told once", (got, seen(ws), errs(ws)))

# …and closing the user's own side there: the bot's long stays on its book, the next rounds settle it and say so once.
# What they closed of theirs was there: no part of what is told as offset
for user, bot, account, cid, want in ((1.0, 3.0, -1.0, "all", [LEDGER(3.0)]), (1.0, 3.0, -0.5, "all", [LEDGER(2.5), THEIRS(0.5)]),
                                      (1.0, 3.0, -3.0, "all", [LEDGER(3.0)]), (1.0, 3.0, -1.0, "half", [LEDGER(3.0)]),
                                      (3.0, 1.0, -2.0, "all", [THEIRS(1.0)])):
    ws = world(user=user, bot=bot, position=1.0, account=account)
    shutil.rmtree(os.path.join(ws, "strategies"))
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}, "amounts": {}})
    if cid == "half":   # cancelled with half of it filled
        with open(os.path.join(ws, "lib", "order_binance.py"), "a") as f:
            f.write("_whole = close_position_partial\ndef close_position_partial(env, symbol, direction, qty, **k):\n    return _whole(env, symbol, direction, float(qty) / 2, **k)\n")
    r = subprocess.run([sys.executable, "manager/close_symbol.py", "--venue", "binance", "--symbol", "BTCUSDT", "--side", "short",
                        "--key-name", "BINANCE_API_KEY", "--secret-name", "BINANCE_SECRET_KEY", "--share", "all"], cwd=ws,
                       env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    sent = -account / (2 if cid == "half" else 1)
    label = f"C close_symbol of the user's own short ({user:g} / {bot:g}, {-account:g} there, {cid})"
    before = [e for e in errs(ws) if e.get("kind")]
    check(run(ws, "") == bot and seen(ws)[0] == [[sent, True]] and not before, f"{label}: closed, the bot's long as it was", (r.returncode, run(ws, ""), seen(ws), errs(ws), r.stdout[-400:], r.stderr[-300:]))
    got = run(ws, "rounds(6)")
    check(got == 0 and [t for t in told(ws) if t[0] in ("ledger_short", "netted_writeoff")] == want and seen(ws)[0] == [[sent, True]], f"{label}: …then off the book, said once, nothing more sent", (got, told(ws), seen(ws)[0]))



def close_side(ws, side, body=""):
    """manager/close_symbol.py --side `side`, with `body` run in it first."""
    shutil.rmtree(os.path.join(ws, "strategies"))
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}, "amounts": {}})
    return subprocess.run([sys.executable, "-c", "import os, sys\nsys.path[:0] = ['.', 'manager']\nimport close_symbol as c\n" + body + f"""
sys.exit(c.main(['--venue', 'binance', '--symbol', 'BTCUSDT', '--side', {side!r}, '--key-name', 'BINANCE_API_KEY', '--secret-name', 'BINANCE_SECRET_KEY', '--share', 'all']))"""],
                          cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)


# the book does not read while the user's own side is closed: whose it was is not known, so nothing comes off it
UNREAD = """import time
time.sleep = lambda s: None
real, n = c._own_book, [0]
def _own_book(ctx):
    n[0] += 'orders_sent' in open('sim/binance.json').read()   # once the close is out: before it, nothing is sent
    if 0 < n[0] <= %d:
        raise OSError('locked')
    return real(ctx)
c._own_book = _own_book
"""
for side, account in (("short", -1.0), ("long", 2.0)):
    ws = world(user=1.0, bot=3.0, position=1.0, account=account)
    r = close_side(ws, side, UNREAD % 99)
    check(r.returncode != 0 and run(ws, "") == 3.0 and seen(ws)[:2] == [[[-account, True]], 0.0] and "book cannot be read" in str(errs(ws)),
          f"C close_symbol of the {side}, the book does not read: closed, nothing off the book, said so", (r.returncode, run(ws, ""), seen(ws), errs(ws), r.stdout[-300:], r.stderr[-300:]))
    got = run(ws, "rounds(7)")
    check(got == 0 and seen(ws)[0] == [[-account, True]], "C …and the next rounds take it off", (got, seen(ws), told(ws)))
ws = world(user=1.0, bot=3.0, position=1.0, account=-1.0)
r = close_side(ws, "short", UNREAD % 1)
check(r.returncode == 0 and run(ws, "") == 3.0 and not errs(ws), "C …it reads at the second try: as if nothing had been", (r.returncode, run(ws, ""), errs(ws), r.stdout[-300:]))

# the close's outcome is not known until later: whose it was is noted then
ws = world(user=1.0, bot=3.0, position=1.0, account=-1.0)
with open(os.path.join(ws, "lib", "order_binance.py"), "a") as f:
    f.write('''
_whole = close_position_partial
def close_position_partial(env, symbol, direction, qty, client_order_id=None, **k):
    from lib.unconfirmed import OrderOutcomeUnknown
    _whole(env, symbol, direction, qty)
    raise OrderOutcomeUnknown("no answer", venue="binance", venue_symbol=symbol, order_id="1", client_order_id=client_order_id)
''')
r = close_side(ws, "short")
late = "rows = p._unconfirmed.load()\npid, e = next(iter(rows.items()))\np.book_unconfirmed(e['key'], e, 1.0, 100.0, 'test', pid=pid)\np.book_unconfirmed(e['key'], e, 1.0, 100.0, 'test', pid=pid)\np._unconfirmed.release(pid)\n"
got = run(ws, late + "rounds(7)")
check(got == 0 and [t for t in told(ws) if t[0] in ("ledger_short", "netted_writeoff")] == [LEDGER(3.0)],
      "C close_symbol of the user's short, its fill known later: 3 off the book, none of it told as theirs", (got, told(ws), r.stdout[-300:], r.stderr[-500:]))

# close-all took it off the book and ended before it was said: the process that has the file in memory says it
ws = world(user=1.0, bot=3.0, position=1.0)
got = run(ws, "rounds(1)\nd = json.load(open('state/book_check.json'))\nd['follow']['BTCUSDT'] = {'side': 'long', 'months': [], 'own': None, 'held': None, 'book': 0.0, "
              "'tell': {'side': 'long', 'qty': 1.0, 'left': 0.0, 'unit': 'base', 'min': None}}\n"
              "json.dump({'symbols': {'binance|BTCUSDT': {'size': 0.0, 'qty': 0.0, 'ts': '2026-12-20T00:00:00', 'venue': 'binance', 'symbol': 'BTCUSDT'}}}, open('manager/ledger_seed.json', 'w'))\n"
              "json.dump(d, open('state/book_check.json', 'w')); json.dump({'symbol': 'BTCUSDT', 'position': 0.0}, open('strategies/s1/state.json', 'w'))\nrounds(2)")
check(got == 0 and seen(ws)[2] == [["short", 1.0, None]], "C what another process took off and had not said is said here, once", (got, seen(ws)))
ws = world(user=0.0, bot=3.0, position=1.0, account=3.0)
got = run(ws, "rounds(1)\nd = json.load(open('state/book_check.json'))\nd['follow']['BTCUSDT'] = {'side': 'long', 'months': [], 'own': None, 'held': None, 'book': 0.0, "
              "'tell': {'side': 'long', 'qty': 3.0, 'left': 0.0, 'unit': 'base', 'mixed': False, 'paused': False}}\nd['wiped'] = {'BTCUSDT long': [3.0, 0.0, T[0]]}\n"
              "json.dump({'symbols': {'binance|BTCUSDT': {'size': 0.0, 'qty': 0.0, 'ts': '2026-12-20T00:00:00', 'venue': 'binance', 'symbol': 'BTCUSDT'}}}, open('manager/ledger_seed.json', 'w'))\n"
              f"json.dump(d, open('state/book_check.json', 'w')); json.dump({{'symbol': 'BTCUSDT', 'position': 0.0}}, open('strategies/s1/state.json', 'w'))\nrounds(3); json.dump({BACK}, open('mid', 'w'))")
check(got == 0 and mids(ws) == ONE, "C …and that it shows on the account again: told here, once", (got, mids(ws), told(ws)))

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
