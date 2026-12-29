"""A close-all that left the bot's coins open told the user to sell them. What they sold is not sold again out of their own: by
the next press, an unbind, or the strategy's exit (lib/portfolio.bots_coins, state/hand_close.json). Not touched, the bot's
still go. The perp side is check_hand_close_crypto.

The real manager/flatten.py, portfolio.reconcile and venue_wiring on a fake Binance (tests/_flatten_world.py), no network."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, errs, get, make, press, put  # noqa: E402

KEY = "ETHUSDT@spot"
SPOT = '''
import json, os
def _spotf():
    return f"sim/spot-{os.environ.get('BLAVE_ACCOUNT') or 'binance'}.json"
def _spot():
    return json.load(open(_spotf()))
def get_spot_balances(env):
    s = _spot()
    if s.get("mode") == "unread":
        raise RuntimeError("timeout")
    return {"ETH": s["wallet"]} if s["wallet"] else {}
def get_spot_price(env, symbol):
    return 100.0
def get_spot_bbo(env, symbol):
    return {"bid": 100.0, "ask": 100.0}
def get_spot_rules(env, symbol):
    return {"step": "0.0001", "min_qty": 0.0001, "min_notional": 5.0}
def place_spot_limit_order(env, symbol, side, base_qty, price, client_order_id=None, post_only=False):
    return {"order_id": "1", "qty": base_qty}
cancel_spot_order = get_spot_order = None
def place_spot_market_order(env, symbol, side, base_qty=None, quote_qty=None, client_order_id=None):
    s = _spot()
    if s.get("mode") == "false":
        return False
    if s.get("mode") == "error":
        raise RuntimeError("refused")
    if side == "sell" and base_qty * 100 < 5:
        if s.get("mode") == "strict":
            raise RuntimeError("order value too small")
        return False
    q = min(base_qty, 2.0) if s.get("mode") == "part" else base_qty if side == "sell" else quote_qty / 100.0
    s["wallet"] = round(s["wallet"] - (q if side == "sell" else -q * 0.998), 9)   # a buy's fee comes out of the coin
    s["sent"] = s.get("sent", []) + [q if side == "sell" else -q]
    json.dump(s, open(_spotf(), "w"))
    if side == "buy":
        return {"avg_price": 100.0, "executed_qty": q, "status": "filled", "commissions": {"ETH": q * 0.002}}
    return {"avg_price": 100.0, "executed_qty": q, "status": "filled"}
'''
HEAD = '''
import json, sys, time, importlib
sys.path[:0] = ['.', 'manager']
import lib.portfolio as p
from lib import guard, venue_wiring as w
K, T = "ETHUSDT@spot", [time.time()]
O = importlib.import_module("lib.order_binance")
O.get_mark_price = lambda env, s: 100.0
w.instrument_gate = lambda *a, **k: None
target = [5]
p.aggregate_portfolio = lambda *a, **k: {K: {"side": "long", "size": target[0] * 100.0, "exchange": "binance", "contributors": []}} if target[0] else {}
def wallet(): return O._spot()["wallet"]
def sent(): return O._spot().get("sent", [])
def move(d):
    s = O._spot(); s["wallet"] = round(s["wallet"] + d, 9); json.dump(s, open(O._spotf(), "w"))
def rounds(n, dt=60):
    for _ in range(n):
        T[0] += dt; p.time.time = lambda: T[0]
        p.reconcile(lambda: {K: {"side": "long", "size": wallet() * 100.0}} if wallet() else {}, w.auto_place_order, threshold=10)
def held(): return (p.ledger_positions("binance").get(K) or {}).get("qty") or 0.0
def start(): guard.clear_halt("web")
def own(): return (p._load_hand_close()[0].get("binance|" + K) or {}).get("own")
changes = lambda: [[c["symbol"], c["from"], c["to"], c["why"]] for c in p._load_hand_close()[1]]
'''
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:1500]}"))
    fails += 0 if ok else 1


def world(mode, user=3.0, accounts=("binance",), before="", perp=None):
    """The bot has 5, the user `user`; the first press ends as `mode` says, and the exchange works again after it. `before`: run
    ahead of that press; `perp`: how the exchange behaves for a BTCUSDT position of the bot's."""
    ws = make(list(accounts), modes={a: {"positions": {"BTCUSDT": {"side": "long", "size": 5}} if perp else {}, "mode": perp} for a in accounts})
    with open(os.path.join(ws, "lib", "order_binance.py"), "a") as f:
        f.write(SPOT)
    ts = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    put(ws, "manager/ledger_seed.json", {"seeded_at": ts, "own_only_basis": 1, "symbols": {
        **{f"{a}|{KEY}": {"size": 500.0, "qty": 5.0, "venue": a, "symbol": KEY, "ts": ts} for a in accounts},
        **({"binance|BTCUSDT": {"size": 500.0, "qty": 5.0, "venue": "binance", "symbol": "BTCUSDT", "ts": ts}} if perp else {})}})
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "amounts": {}, "exchanges": {}})
    for a in accounts:
        put(ws, f"sim/spot-{a}.json", {"wallet": 5 + user})
    put(ws, "manager/spot_scope.json", ["ETHUSDT"])
    if before:
        got = run(ws, before + "\nprint(1)")
        assert got == 1, got
    for a in accounts:
        put(ws, f"sim/spot-{a}.json", {"wallet": 5 + user, "mode": mode})
    if mode:
        press(ws)
        for a in accounts:
            s = get(ws, f"sim/spot-{a}.json")
            put(ws, f"sim/spot-{a}.json", {"wallet": s["wallet"]})
    return ws


def run(ws, body):
    r = subprocess.run([sys.executable, "-c", HEAD + body], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-1500:]


def book(ws, a="binance"):
    return (get(ws, "manager/ledger_seed.json")["symbols"].get(f"{a}|{KEY}") or {}).get("qty")


def sold(ws, d, a="binance"):
    s = get(ws, f"sim/spot-{a}.json")
    put(ws, f"sim/spot-{a}.json", {**s, "wallet": round(s["wallet"] + d, 9)})


def spot(ws, a="binance"):
    s = get(ws, f"sim/spot-{a}.json")
    return s.get("sent", []), s["wallet"]


def SHORT(ws):
    """What is said of coins not sold; every such row has `unread` when, and only when, its sentence is the one for it."""
    rows = [r for r in errs(ws) if r.get("kind") == "ledger_short"]
    check(all(r.get("unread", False) is ("先前讀不到錢包" in r["error"]) for r in rows), "the row says whether the wallet had not read", rows) if rows else None
    return [r["error"] for r in rows]


SAID = lambda n: f"錢包裡的 ETH 變少過，Blave 少賣了 {n} ETH。剩下的 Blave 不會賣，要賣就自己賣。"  # noqa: E731
SAID_UNREAD = lambda n: f"Blave 的 {n} ETH 沒有賣：先前讀不到錢包，分不出還在不在。要賣就自己到交易所賣。"  # noqa: E731
UNBIND = ("--venues", "binance", "--request-id", "r1")
for mode, left in (("false", 5.0), ("error", 5.0), ("part", 3.0)):
    for name, argv in (("press", ()), ("unbind", UNBIND)):
        ws = world(mode)
        sold(ws, -left)
        press(ws, *argv)
        last = get(ws, "state/last_flatten.json")
        noted = [(c["symbol"], c["from"], c["to"]) for c in get(ws, "state/hand_close.json")["changes"]]
        check((spot(ws), book(ws), last["ok"], last["unclosed"], SHORT(ws), noted) == (([], 3.0), 0.0, left > 3, [], [SAID(f"{left:g}")], [(KEY, left, 0.0)]),
              f"{mode}, the user sold the bot's: {name} sells nothing, the book goes too and it says so; no success when they had as many themselves", (spot(ws), book(ws), last, noted))
        ws = world(mode)
        press(ws, *argv)
        check((spot(ws), get(ws, "state/last_flatten.json")["ok"], SHORT(ws)) == (([left], 3.0), True, []), f"{mode}, nobody sold any: {name} sells the bot's {left:g}",
              (spot(ws), get(ws, "state/last_flatten.json")))
    ws = world(mode)
    got = run(ws, f"rounds(1); move(-{left}); rounds(3); a = [held(), changes()]; start(); target[0] = 0; rounds(3); print(json.dumps([a, sent(), wallet(), held()]))")
    check(got == [[left, []], [], 3.0, 0.0], f"{mode}, sold while paused: the book waits, the exit sells nothing and the book goes", got)
    ws = world(mode)
    got = run(ws, f"target[0] = {left}; start(); rounds(2); move(-{left}); rounds(3); a = [held(), sent()]; target[0] = 0; rounds(3); print(json.dumps([a, sent(), wallet(), held(), own()]))")
    check(got == [[left, []], [], 3.0, 0.0, None], f"{mode}, sold after the start: not bought back, the exit sells nothing and the book goes", got)
    ws = world(mode)
    got = run(ws, f"move(-{left}); start(); target[0] = 0; rounds(3); print(json.dumps([sent(), wallet(), held()]))")
    check(got == [[], 3.0, 0.0], f"{mode}, sold and started at once: the exit sells nothing", got)
    ws = world(mode)
    got = run(ws, "start(); target[0] = 0; rounds(2); print(json.dumps([sent(), wallet(), held()]))")
    check(got == [[left], 3.0, 0.0], f"{mode}, nobody sold any: the exit sells the bot's {left:g}", got)

# some of it, and the user's own trades besides: never more than the wallet less what was theirs
ws = world("false")
sold(ws, -2)
press(ws)
check(spot(ws) == ([3.0], 3.0) and book(ws) == 0 and SHORT(ws) == [SAID(2)],
      "the user sold 2 of the 5: the press sells 3, and says so", (spot(ws), SHORT(ws)))
row = next(r for r in errs(ws) if r.get("kind") == "ledger_short")
check({i: row.get(i) for i in ("symbol", "qty", "unit", "coin", "mixed", "rest")} == {"symbol": KEY, "qty": 2.0, "unit": "base", "coin": "ETH", "mixed": False, "rest": None},
      "…the row says how much of which coin, and nothing of a position", row)
ws = world("false")
got = run(ws, "start(); rounds(1); move(-2); rounds(1); target[0] = 0; rounds(4); print(json.dumps([sent(), wallet(), held()]))")
check(got == [[3.0], 3.0, 0.0] and SHORT(ws) == [SAID(2)], "…the exit too", (got, SHORT(ws)))
ws = world("false")
got = run(ws, "start(); rounds(1); move(2); rounds(1); a = own(); move(-5); rounds(1); target[0] = 0; rounds(3); print(json.dumps([a, sent(), wallet(), held()]))")
check(got == [5.0, [], 5.0, 0.0], "they buy 2, then sell the bot's 5: the 5 left are theirs", got)
ws = world("false")
got = run(ws, "rounds(1); move(2); rounds(1); a = own(); move(-5); rounds(3); print(json.dumps([a, held()]))")
check(got == [5.0, 5.0], "…while paused", got)
press(ws)
check(spot(ws) == ([], 5.0), "…and the press after it", spot(ws))
ws = world("false")
got = run(ws, "start(); rounds(1); target[0] = 8; rounds(2); a = [held(), own()]; target[0] = 0; rounds(2); print(json.dumps([a, sent(), wallet(), held(), p._load_hand_close()[0]]))")
check(got == [[7.994, 3.0], [-3.0, 7.994], 3.0, 0.0, {}], "Blave buys 3 more: theirs stays 3, all of the bot's are sold, and the record ends with the book", got)

ws = world("false")
got = run(ws, "start(); f = w.auto_limit_toolkit(K, reduce_only=True)['place']; g = lambda: f(500.0, 100.0, 'c', False); a = g(); move(-2); b = g(); move(-3); print(json.dumps([a and a['qty'], b and b['qty'], g()]))")
check(got == [5.0, 3.0, False], "an exit by limit orders is capped the same", got)

# they buy some again after it, paused or started: that is theirs, whoever sells
for go in ("", "start(); "):
    for n in (2, 5, 9):
        ws = world("false")
        got = run(ws, f"{go}rounds(1); move(-5); rounds(2); move({n}); rounds(1); start(); target[0] = 0; rounds(3); print(json.dumps([sent(), wallet(), held()]))")
        check(got == [[], 3.0 + n, 0.0] and len(SHORT(ws)) == 1, f"{'started' if go else 'paused'}: they sell the 5, then buy {n}: the exit sells none and says so once", (got, SHORT(ws)))
ws = world("false")
run(ws, "rounds(1); move(-5); rounds(2); move(4); rounds(1); print(1)")
press(ws)
check(spot(ws) == ([], 7.0) and book(ws) == 0 and len(SHORT(ws)) == 1, "…the press the same", (spot(ws), SHORT(ws)))
ws = world("false")
got = run(ws, "start(); rounds(1); move(-5); rounds(1); move(5); rounds(1); target[0] = 0; rounds(2); print(json.dumps([sent(), wallet()]))")
check(got == [[5.0], 3.0], "one read short, the next whole again: a read that was wrong, the bot's are sold", got)
for moves, left in (("move(-4); rounds(2); move(3)", []), ("move(3)", [4.0])):
    ws = world(None, user=0)
    put(ws, "sim/spot-binance.json", {"wallet": 4.0, "mode": "false"})   # short of the book before any press
    press(ws)
    put(ws, "sim/spot-binance.json", {"wallet": 4.0})
    got = run(ws, f"{moves}; rounds(1); start(); target[0] = 0; rounds(3); print(json.dumps([sent(), wallet(), held()]))")
    check(got == [left, 3.0, 0.0], f"the wallet had less than the book, {moves}: the 3 they bought are theirs", got)

# an old record without a quantity
ws = world(None)
seed = get(ws, "manager/ledger_seed.json")
seed["symbols"][f"binance|{KEY}"]["qty"] = None
put(ws, "manager/ledger_seed.json", seed)
press(ws)
rows = [{i: r.get(i) for i in ("kind", "reason", "coin", "symbol", "error")} for r in errs(ws)]
check(spot(ws) == ([], 8.0) and [u["key"] for u in get(ws, "state/last_flatten.json")["unclosed"]] == [KEY] and rows == [
    {"kind": "close_book_unclear", "reason": "no_quantity", "coin": "ETH", "symbol": KEY,
     "error": "close-all: ETH 沒有賣：紀錄裡沒有數量，分不出哪些是 Blave 的。要賣就自己到交易所賣。"}], "no quantity on record: not sold, and it says so", (spot(ws), rows))

# they left a little of it, or took a little more
for d in (-4.9996, -4.98, -5.0004):
    ws = world("false")
    sold(ws, d)
    press(ws)
    check(spot(ws) == ([], round(8 + d, 9)) and get(ws, "state/last_flatten.json")["ok"] and book(ws) == 0 and SHORT(ws) == [SAID(5)], f"they sold {-d}: the press is done", (spot(ws), errs(ws)))
    ws = world("false")
    got = run(ws, f"start(); move({d}); target[0] = 0; rounds(4); print(json.dumps([sent(), wallet(), held()]))")
    check(got == [[], round(8 + d, 9), 0.0] and SHORT(ws) == [SAID(5)], "…the exit too", (got, errs(ws)))
ws = world(None, user=0)
put(ws, "sim/spot-binance.json", {"wallet": 4.99, "mode": "false"})
press(ws)
put(ws, "sim/spot-binance.json", {"wallet": 4.99})
got = run(ws, "rounds(4); print(json.dumps([held(), changes()]))")
press(ws)
check(got == [5.0, []] and spot(ws) == ([4.99], 0.0) and book(ws) == 0, "a wallet a little short of the book: no change noted, all of it sold", (got, spot(ws)))

ws = world("false")
put(ws, "sim/spot-binance.json", {"wallet": 3.0004, "mode": "strict"})
press(ws)
check(get(ws, "state/last_flatten.json")["ok"] and book(ws) == 0 and spot(ws) == ([], 3.0004), "…on an exchange that refuses it with an error: done as well", errs(ws))

# the wallet did not read at the press: what the last round saw of the user's stands; none seen = not known, none sold
for seen in (True, False):
    for user in (3.0, 10.0):
        for gone in (5, 0):
            for how in ("press", "exit"):
                ws = world("unread", user, before="p.reconcile(w.auto_get_positions, w.auto_place_order, threshold=10)" if seen else "")
                sold(ws, -gone)
                if how == "press":
                    press(ws)
                    kept = book(ws)
                else:
                    kept = run(ws, "start(); target[0] = 0; rounds(4); print(held())")
                sells = seen and not gone
                ok = get(ws, "state/last_flatten.json")["ok"]
                check(spot(ws) == ([5.0] if sells else [], user + (0 if sells else 5 - gone)) and kept == 0 and SHORT(ws) == ([] if sells else [(SAID if seen else SAID_UNREAD)(5)])
                      and (how == "exit" or ok is (sells or seen and user < 5)),
                      f"not read at the press, {'seen' if seen else 'not seen'} before; the user has {user:g} and sold {gone}, {how}: "
                      + ("the bot's 5 are sold" if sells else "none sold, and it says so"), (spot(ws), kept, SHORT(ws), ok))

for age, sells in ((600, [5.0]), (1200, [])):
    ws = world(None, before="p.reconcile(w.auto_get_positions, w.auto_place_order, threshold=10)")
    doc = get(ws, "state/book_check.json")
    doc["beside_at"] -= age
    for seen in doc["beside"].values():
        seen["at"] -= age
    put(ws, "state/book_check.json", doc)
    put(ws, "sim/spot-binance.json", {"wallet": 8.0, "mode": "unread"})
    press(ws)
    put(ws, "sim/spot-binance.json", {"wallet": 8.0})
    press(ws)
    check(spot(ws)[0] == sells and book(ws) == 0 and SHORT(ws) == ([] if sells else [SAID_UNREAD(5)]), f"seen {age // 60} minutes before the press that did not read: {'sold' if sells else 'too old, none sold and it says so'}",
          (spot(ws), SHORT(ws)))

# a sale of unknown outcome was out at the press
PARK = """
from lib.unconfirmed import OrderOutcomeUnknown, resolve
e = OrderOutcomeUnknown("no answer", venue="binance", venue_symbol="ETHUSDT", order_id="77"); e.spot = True
p.park_or_halt(K, "binance", e, -%s, True, sign=-1)
"""
for part, filled, moves, sells, rest in ((500.0, 0, -5, [], 10.0), (500.0, 0, 0, [5.0], 10.0), (500.0, 5, 0, [], 15.0), (500.0, 2, 0, [3.0], 12.0),
                                         (200.0, 0, 0, [3.0, 2.0], 10.0), (200.0, 0, -2, [3.0], 10.0)):
    ws = world(None, 10.0)
    run(ws, PARK % part + "print(1)")
    press(ws)
    got = run(ws, f"from lib.unconfirmed import resolve\nresolve(K, {filled}, 100.0); start(); move({moves}); target[0] = 0; T[0] += 60; rounds(5); print(json.dumps([sent(), wallet(), held()]))")
    check(got == [sells, rest, 0.0], f"{part / 100:g} of the 5 in an order of unknown outcome at the press, {filled} filled, the user sells {-moves}: the exit sells the bot's rest", (got, SHORT(ws)))
    if moves == -5:
        check(SHORT(ws) == [SAID(5)], "…and says so", SHORT(ws))
ws = world(None, 10.0)
run(ws, PARK % 500.0 + "print(1)")
press(ws)
sold(ws, -5)
press(ws)
check(spot(ws) == ([], 10.0), "…a second press while it is not known: none sold", spot(ws))

ws = world(None, 10.0)
run(ws, PARK % 200.0 + "print(1)")
put(ws, "sim/spot-binance.json", {"wallet": 15.0, "mode": "false"})
press(ws)
put(ws, "sim/spot-binance.json", {"wallet": 14.0})
press(ws)
check(spot(ws) == ([2.0], 12.0), "2 of the 5 in it, the other 3 not sold, the user sells 1: the next press sells 2, the 2 may still go", spot(ws))

# …and they buy 4 before the next press, which is before any round: theirs too, with the order known by then or not
for known in (True, False):
    ws = world(None, 10.0)
    run(ws, PARK % 200.0 + "print(1)")
    press(ws)
    resolve = "from lib.unconfirmed import resolve\nresolve(K, 0, 100.0); print(1)"
    if known:
        run(ws, resolve)
    put(ws, "sim/spot-binance.json", {"wallet": 16.0, "mode": "false"})
    press(ws)
    if not known:
        run(ws, resolve)
    put(ws, "sim/spot-binance.json", {"wallet": 14.0})   # they sold the bot's last 2
    press(ws)
    check(spot(ws) == ([], 14.0) and book(ws) == 0, f"they buy 4 with the order {'known' if known else 'not known'} to have filled none, then sell the bot's 2: the next press sells none of theirs", (spot(ws), book(ws)))

# the process ends before the close-all does: the row that says to sell is out, so theirs is noted by then
ws = world("false", perp="filled_then_died")
check(any("到 Binance app 平掉" in r["error"] for r in errs(ws)) and get(ws, "state/last_flatten.json")["done_at"] is None, "it died with the row out", errs(ws))
put(ws, "sim/binance.json", {"positions": {}})
sold(ws, -5)
press(ws)
check(spot(ws) == ([], 3.0) and book(ws) == 0, "…they sell the bot's: the next press sells none of theirs", (spot(ws), errs(ws)))

for name in ("the wallet", "the positions", "the order lib"):   # what did not read or load
    ws = world(None, accounts=("binance", "okx"))
    lib = os.path.join(ws, "lib", "order_binance.py")
    with open(lib) as f:
        text = f.read()
    if name == "the wallet":
        put(ws, "sim/spot-binance.json", {"wallet": 8.0, "mode": "unread"})
    elif name == "the positions":
        put(ws, "sim/binance.json", {"positions": {}, "mode": "unread"})
    else:
        with open(lib, "w") as f:
            f.write("raise RuntimeError('no')")
    put(ws, "sim/okx.json", {"positions": {}, "mode": "die"})
    press(ws)
    check([r["symbol"] for r in errs(ws)] == ["*"] and get(ws, "state/last_flatten.json")["done_at"] is None, f"{name} did not read, and it died on the next exchange", errs(ws))
    with open(lib, "w") as f:
        f.write(text)
    put(ws, "sim/spot-binance.json", {"wallet": 3.0})   # they sold the bot's
    for a in ("binance", "okx"):
        put(ws, f"sim/{a}.json", {"positions": {}})
    press(ws)
    check(spot(ws) == ([], 3.0) and book(ws) == 0, "…the next press sells none of theirs", (spot(ws), errs(ws)))

# they trade their own: whose went cannot be told. Not sold, said once, no success
for user, moves in ((3.0, (5, -5)), (10.0, (-5,)), (3.0, (-5, 5))):
    ws = world("false", user)
    body = "start(); rounds(1); " + "".join(f"move({m}); rounds(2); " for m in moves)
    got = run(ws, body + "target[0] = 0; rounds(4); a = len(json.load(open('manager/order_errors.json'))); rounds(5); "
                  "print(json.dumps([sent(), wallet(), held(), len(json.load(open('manager/order_errors.json'))) - a]))")
    check(got == [[], 5 + user + sum(moves), 0.0, 0] and SHORT(ws) == [SAID(5)], f"they have {user:g} and trade {moves}: the exit sells none, one row, none more in 5 rounds", (got, SHORT(ws)))
    ws = world("false", user)
    run(ws, body.replace("start(); ", "") + "print(1)")
    press(ws)
    last = get(ws, "state/last_flatten.json")
    check(spot(ws)[0] == [] and last["ok"] is False and last["msg"] == SAID(5) and last["only_sold_less"] is True and SHORT(ws) == [SAID(5)]
          and last["left"] == [{"key": KEY, "venue": "binance", "side": "long", "qty": 5 + user + sum(moves), "less": 5.0, "unread": False}],
          "…the press the same, and is no success", (last, SHORT(ws)))
    got = run(ws, "rounds(5); print(1)")
    check(SHORT(ws) == [SAID(5)], "…one row, none more in 5 rounds", SHORT(ws))
ws = world("false", 10.0)
run(ws, "rounds(1); move(-12); rounds(2); print(1)")
press(ws)
check(spot(ws) == ([], 3.0) and get(ws, "state/last_flatten.json")["ok"] is False and SHORT(ws) == [SAID(5)], "they had 10 and 12 went: the 3 left may be the bot's, no success", (spot(ws), SHORT(ws)))
# the result tells a run that only sold less from one with something else wrong, also when no symbol is named for that
for what in ("unbind", "a round between", "sold some", "a position not closed", "another exchange", "two accounts", "one of two died"):
    two = what in ("two accounts", "one of two died")
    ws = world("unread" if what == "a round between" else "false", 10.0, perp="reject" if what == "a position not closed" else None,
               accounts=("binance", "binance__a2") if two else ("binance",))
    if what == "a round between":
        run(ws, "rounds(1); print(1)")
    if what == "another exchange":
        with open(os.path.join(ws, ".env"), "a") as f:
            f.write("OKX_API_KEY=fake-okx\nOKX_SECRET_KEY=fake-okx\n")
        put(ws, "sim/okx.json", {"positions": {}})
        with open(os.path.join(ws, "lib", "order_okx.py"), "w") as f:
            f.write("raise RuntimeError('no')")
    if what == "one of two died":
        put(ws, "sim/binance__a2.json", {"positions": {}, "mode": "die"})
    for a in ("binance", "binance__a2") if two else ("binance",):
        sold(ws, -2 if what == "sold some" else -5, a)
    had = len(errs(ws))
    press(ws, *(UNBIND if what == "unbind" else ()))
    last, new = get(ws, "state/last_flatten.json"), errs(ws)[had:]
    only = what in ("unbind", "a round between", "sold some", "two accounts")
    row = {"key": KEY, "venue": "binance", "side": "long", "qty": 10.0, "less": 2.0 if what == "sold some" else 5.0, "unread": what == "a round between"}
    want = [row, {**row, "venue": "binance__a2"}] if what == "two accounts" else [row]
    say = [SAID_UNREAD(5) if what == "a round between" else SAID(f"{row['less']:g}")] * len(want)
    check(SHORT(ws) == say and (not only or last["msg"] == say[0]), f"sold less, {what}: the row and the result say the same", (SHORT(ws), last["msg"]))
    check(last["ok"] is False and last.get("only_sold_less", False) is only and last["left"] == want and (not only or not last["unclosed"] and not last["unconfirmed"]),
          f"sold less, {what}: {'only that' if only else 'not only that'}", last)
    if what == "another exchange":
        check(last["unclosed"] == last["unconfirmed"] == [], "…with nothing named", last)
    if two:
        check([r["symbol"] for r in new].count("*") == (what != "two accounts") and [(last["accounts"][a] or {}).get("only_sold_less") for a in ("binance", "binance__a2")]
              == [True, None if what != "two accounts" else True], "…each account's part says it, and no row that an account was not closed for it", (new, last))
# the wallet did not read, an exit by a strategy: the same sentence on its row, in each language
for lang, want in (("zh-TW", SAID_UNREAD(5)), ("zh-CN", "Blave 的 5 ETH 没有卖：先前读不到钱包，分不出还在不在。要卖就自己到交易所卖。"),
                   ("en", "Blave’s 5 ETH wasn’t sold. It couldn’t read your wallet earlier, so it can’t tell if the coins are still there. To sell them, use the exchange.")):
    ws = world("unread")
    got = run(ws, f"p._machine_lang = lambda: {dict([('zh-TW', 'zh'), ('zh-CN', 'cn'), ('en', 'en')])[lang]!r}\nstart(); rounds(1); target[0] = 0; rounds(4); print(json.dumps([sent(), held()]))")
    rows = [(r["error"], r.get("unread"), r["qty"], r["coin"]) for r in errs(ws) if r.get("kind") == "ledger_short"]
    check(got == [[], 0.0] and rows == [(want, True, 5.0, "ETH")], f"not read at the press, then an exit: said so, {lang}", (got, rows))
# the notice cannot be kept: the result still names the coin
ws = world("false", 10.0)
sold(ws, -5)
with open(os.path.join(ws, "lib", "portfolio.py"), "a") as f:
    f.write("\ndef tell_close_left(*a, **k):\n    raise OSError('full')\n")
press(ws)
last = get(ws, "state/last_flatten.json")
check(last["only_sold_less"] is True and [(x["key"], x["less"]) for x in last.get("left") or []] == [(KEY, 5.0)], "the user cannot be told: the result still has what was not sold", last)
# this manager on a lib from before the sentence: sells what it did, says what it did
OLDER = """
del _SPOT_UNREAD
_words, _left = spot_less_words, tell_close_left
def spot_less_words(symbol, less, *a):
    if any(a): raise TypeError('unread')
    return _words(symbol, less)
def tell_close_left(venue, symbol, side, lost, worth):
    return _left(venue, symbol, side, lost, worth)
"""
ws = world("unread", 10.0, perp="reject")
with open(os.path.join(ws, "lib", "portfolio.py"), "a") as f:
    f.write(OLDER)
put(ws, "sim/binance.json", {"positions": {"BTCUSDT": {"side": "long", "size": 5}}})
press(ws)
last = get(ws, "state/last_flatten.json")
check(last["ok"] is False and last.get("only_sold_less") is True and set(last["closed"]) == {KEY, "BTCUSDT"} and last["msg"] == SAID(5) and SHORT(ws) == [SAID(5)]
      and [(x["key"], x["unread"]) for x in last["left"]] == [(KEY, True)], "an older lib: the rest is closed, the row is the one it had, the result the same", (last, SHORT(ws)))
ws = world("false")
press(ws)
check(get(ws, "state/last_flatten.json")["ok"] is True and "only_sold_less" not in get(ws, "state/last_flatten.json"), "a close that went well does not say it", get(ws, "state/last_flatten.json"))
# they sold all of the bot's and 2 of their 3, then Blave buys 3: what is said is what is not sold
ws = world("false")
got = run(ws, "start(); rounds(1); move(-7); rounds(2); a = own(); target[0] = 8; rounds(2); target[0] = 0; rounds(3); print(json.dumps([a, sent(), wallet(), held()]))")
check(got == [1.0, [-3.0, 2.994], 1.0, 0.0] and SHORT(ws) == [SAID(5)], "they sold the bot's 5 and 2 of theirs: Blave's next 3 are sold, 5 less is said", (got, SHORT(ws)))

# the wallet
ws = world(None)
put(ws, "sim/spot-binance.json", {"wallet": 0.0})
press(ws)
last = get(ws, "state/last_flatten.json")
check(last["ok"] is True and last["closed"] == [KEY] and book(ws) == 0 and spot(ws)[0] == [], "an empty wallet: closed, and the book with it", (last, book(ws)))
ws = world(None)
press(ws)
check(spot(ws) == ([5.0], 3.0) and get(ws, "state/last_flatten.json")["ok"] and not errs(ws), "all of the bot's sold, the user's 3 there: nothing said", errs(ws))
ws = world("false")
got = run(ws, "O.get_spot_balances = lambda env: 1 / 0\nmove(-5); rounds(4); print(json.dumps([held(), changes()]))")
check(got == [5.0, []], "the wallet does not read: the book stays", got)
ws = world("false")
sold(ws, -5)
os.chmod(os.path.join(ws, "state/hand_close.json"), 0)
press(ws)
os.chmod(os.path.join(ws, "state/hand_close.json"), 0o600)
check(spot(ws) == ([], 3.0) and [r["symbol"] for r in errs(ws) if r.get("kind") == "close_book_unclear"] == [KEY], "the record does not read: not sold, and it says so", (spot(ws), errs(ws)))

ws = world("false", accounts=("binance", "binance__a2"))
sold(ws, -5)
press(ws)
check(spot(ws) == ([], 3.0) and spot(ws, "binance__a2") == ([5.0], 3.0) and book(ws) == book(ws, "binance__a2") == 0, "two accounts: sold by hand on one, the other's are still sold",
      (spot(ws), spot(ws, "binance__a2")))

print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
