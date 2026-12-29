"""The bot's position had offset the user's opposite one and is worth less than the exchange takes in one order: it comes off
the book and the user is told once (lib/portfolio.write_off_netted; Wei 12-24). Only when that is known to be the reason.

  R  the strategy exits: nothing sent, the book flat, one row saying how much smaller the user's own position stays
  O  only on Hyperliquid (venue_traits netted_writeoff): elsewhere the row stays
  K  the book stays, nobody is told: the price does not read, the exchange said no for another reason, the user's side is
     smaller than the share, only one read so far, the row cannot be written
  S  worth enough: the plain order goes out as before, no row
  T  the row costs less than the reconcile threshold, so no close is sent: the same once the strategy is out; a small row that
     the strategy still wants stays; worth enough by now, it is given back as in S; where the account shows the bot's side, or
     nothing was offset, its close is asked for, and refused it is off the book; under $10 on the account is not told
  P  the entry went past the user's position and they opened their own side again: what is left of the bot's costs that little
     too, so it is taken off the book and told once, in the sentence for what the bot lost
  F  close-all: the same, no zero-fill trade in the log; not known → still open, said once
  X  the same from an execution's slice (lib/execute)
  A  the row is said after a crash between the book and the row; rows of other symbols do not push it out

The real portfolio.reconcile, venue_wiring and manager/flatten.py on a fake exchange (tests/_flatten_world.py), no network.
Run: cd blave-agent && .venv/bin/python tests/check_netted_writeoff.py"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ACCOUNT, ENV, ORDER, errs, get, make, press, put  # noqa: E402

fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


EXTRA = '''def get_mark_price(env, symbol):
    return float(_st()["mark"])          # None = it does not read
def get_contract_rules(env, symbol):
    return {"step": 0.00001, "contract_value": 1.0, "min_notional": 10.0}
def get_position_mode(env):
    return "oneway"
def place_market_order(env, symbol, direction, qty, client_order_id=None, reduce_only=False):
    from lib import guard
    guard.arm_restore(symbol, direction, qty, reduce_only)
    guard.check_restart_stop("entry", {"symbol": symbol})
    st = _st()
    st.setdefault("asked", []).append([direction, qty, reduce_only])
    if st.get("refuse") or float(qty) * (st["mark"] or 0) < 10:
        _save(st)
        return False
    st["positions"][symbol]["size"] = round(st["positions"][symbol]["size"] + float(qty), 9)
    st.setdefault("plain", []).append(qty)
    _save(st)
    return {"executed_qty": float(qty), "avg_price": st["mark"], "status": "filled"}
'''


def world(mark=100.0, user=1.0, share=0.08, cost=150.0, netted=None, position=0.0, amount=500.0, venue="hyperliquid", **sim):
    """The user is short `user`; the bot bought `share` at `cost` on a one-way account, so the account shows the difference."""
    ws = make(["binance"], seed={"binance": 0})
    for kind, text in (("account", ACCOUNT), ("order", ORDER)):
        with open(os.path.join(ws, "lib", f"{kind}_{venue}.py"), "w") as f:
            f.write(text.format(vid=venue) + (EXTRA if kind == "order" else ""))
    with open(os.path.join(ws, ".env"), "w") as f:   # a Hyperliquid key as its connect leaves it: the marker, never the key
        f.write("blave_api_key=x\n" + (f"HYPERLIQUID_API_KEY=0x{'a' * 40}\nHYPERLIQUID_SECRET_KEY=vault:0x{'b' * 40}\n"
                                       if venue == "hyperliquid" else f"{venue.upper()}_API_KEY=x\n{venue.upper()}_SECRET_KEY=x\n"))
    put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {}})
    with open(os.path.join(ws, "manager", "orders.jsonl"), "w") as f:
        f.write(json.dumps({"ts": "2026-12-01T00:00:00", "symbol": "BTCUSDT", "exchange": venue, "legs": [
            {"signed_diff": share * cost, "signed_qty": share, "netted_qty": share if netted is None else netted, "fill_price": cost,
             "executed_qty": share}]}) + "\n")
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {"s1": venue}, "amounts": {"s1": amount}})
    put(ws, "strategies/s1/state.json", {"symbol": "BTCUSDT", "position": position})
    put(ws, f"sim/{venue}.json", {"positions": {"BTCUSDT": {"side": "short", "size": round(user - share, 9)}}, "mark": mark, **sim})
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


def told(ws):
    return [r for r in errs(ws) if r.get("kind") == "netted_writeoff"]


def trades(ws):
    with open(os.path.join(ws, "manager", "orders.jsonl")) as f:
        return [json.loads(line) for line in f]


def sim(ws):
    return get(ws, "sim/hyperliquid.json") or get(ws, "sim/binance.json")


# ── R ──
ws = world()
one = run(ws, "rounds(1)")
check(one == 0.08 and not told(ws), "R one read is not enough: the book stays", (one, errs(ws)))
got = run(ws, "rounds(2)")
rows = told(ws)
check(got == 0 and sim(ws)["positions"]["BTCUSDT"]["size"] == 0.92 and "plain" not in sim(ws),
      "R off the book, nothing traded: the user's short stays 0.92", (got, sim(ws)))
check(len(errs(ws)) == 1 and len(rows) == 1 and {k: rows[0].get(k) for k in ("symbol", "exchange", "side", "qty", "unit", "min")}
      == {"symbol": "BTCUSDT", "exchange": "hyperliquid", "side": "short", "qty": 0.08, "unit": "base", "min": 10.0},
      "R one row with the fields the pages and the platform write their own words from", errs(ws))
SAY = {"zh": "你自己的 BTCUSDT 空單少了 0.08 BTC。這份被 Blave 的多單抵銷，不到最低下單金額 10 美元，補不回去。",
       "en": "Your own BTCUSDT short is 0.08 BTC smaller. Blave’s long offset it, and that’s too small to add back ($10 order minimum)."}
check(rows and rows[0]["error"] in SAY.values(), "R the designer's sentence, its own side for the user and the other for Blave", rows)
check(len(trades(ws)) == 1, "R no trade was logged", trades(ws))
n = len(sim(ws).get("asked", []))
check(run(ws, "rounds(4)") == 0 and len(errs(ws)) == 1 and len(sim(ws).get("asked", [])) == n, "R never sent or said again", errs(ws))

ws = world(share=0.00009, user=0.001, cost=120000.0, mark=100000.0)
got = run(ws, "rounds(3)")
check(got == 0 and [("0.00009 BTC" in r["error"], "e-" in r["error"]) for r in told(ws)] == [(True, False)],
      "R a size under 0.0001 is written out, not as 9e-05", (got, errs(ws)))
r = subprocess.run([sys.executable, "-W", "ignore", "-c", HEAD + "print(json.dumps([p._plain(x) for x in (0.00009, 1e-08, 0.1, 5.0, 1234567.1, 12e9)]))"],
                   cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
check(r.returncode == 0 and json.loads(r.stdout.strip().splitlines()[-1]) == ["0.00009", "0.00000001", "0.1", "5", "1,234,567.1", "12,000,000,000"],
      "R …nor any other size", r.stdout + r.stderr[-300:])

# ── O ──  another exchange with a minimum of its own
for label, kw in (("sent and refused", {}), ("too small to be sent", {"cost": 90.0})):
    ws = world(venue="binance", **kw)
    got = run(ws, "rounds(4)")
    check(got == 0.08 and not told(ws) and bool(sim(ws).get("asked")) == (not kw), f"O Binance, {label}: the row stays, as before", (got, errs(ws)))
ws = world(venue="binance")
press(ws)
check(run(ws, "") == 0.08 and not told(ws) and any("0/0.08" in e["error"] for e in errs(ws)), "O Binance, close-all: still open and said so", errs(ws))

# ── K ──
for label, kw in (("the exchange said no, but it is worth 16 dollars", {"mark": 200.0, "refuse": True}),
                  ("the user's short is smaller than the share", {"user": 0.13})):
    ws = world(**kw)
    got = run(ws, "rounds(4)")
    check(got == 0.08 and not errs(ws) and sim(ws).get("asked"), f"K {label}: the book stays, no row", (got, errs(ws), sim(ws)))
ws = world(mark=None)
got = run(ws, "rounds(4)")
check(got == 0.08 and not told(ws) and sim(ws).get("asked"), "K the price does not read: the book stays, no row", (got, errs(ws)))
ws = world()
got = run(ws, "p._take_off_book = lambda *a, **k: (_ for _ in ()).throw(OSError('disk full'))\nrounds(4)")
check(got == 0.08 and not told(ws), "K the book cannot be written: it stays, and the user is not told it went", (got, errs(ws)))

# ── S ──
ws = world(mark=200.0)
got = run(ws, "rounds(3)")
check(got == 0 and sim(ws).get("plain") == [0.08] and sim(ws)["positions"]["BTCUSDT"]["size"] == 1.0 and not errs(ws),
      "S worth 16 dollars: given back by a plain order as before", (got, sim(ws), errs(ws)))

# ── T ──  the book's cost is under the reconcile threshold: no close is ever sent for it
ws = world(cost=90.0)
one = run(ws, "rounds(1)")
got = run(ws, "rounds(2)")
check(one == 0.08 and got == 0 and len(told(ws)) == 1 and len(errs(ws)) == 1 and told(ws)[0]["qty"] == 0.08 and "asked" not in sim(ws)
      and len(trades(ws)) == 1, "T cost 7.2 dollars: off the book after two reads, said once, nothing sent or logged", (one, got, errs(ws), sim(ws)))
check(run(ws, "rounds(4)") == 0 and len(errs(ws)) == 1, "T never said again", errs(ws))
OWN = {"BTCUSDT": {"side": "long", "size": 0.08}}   # the account holds the bot's own: nothing offset, or not any more
for label, kw in (("a small remainder that offset nothing", {"cost": 90.0, "netted": 0.0, "positions": OWN}),
                  ("the account shows the bot's side", {"cost": 90.0, "positions": OWN}),
                  ("the entry went past the user's position", {"cost": 90.0, "netted": 0.05, "positions": OWN})):
    ws = world(**kw)
    got = run(ws, "rounds(4)")
    check(got == 0 and not errs(ws) and sim(ws).get("asked") == [["long", 0.08, True]],
          f"T {label}: its close is asked for once, refused, and off the book; 8 dollars on the account are not told", (got, errs(ws), sim(ws)))
for label, kw in (("the strategy still wants it", {"cost": 90.0, "position": 1.0, "amount": 7.2}),
                  ("the strategy wants a little less of it", {"cost": 90.0, "position": 1.0, "amount": 4.0}),
                  ("the price does not read", {"cost": 90.0, "mark": None}),
                  ("the user's short is smaller than the share", {"cost": 90.0, "user": 0.13})):
    ws = world(**kw)
    got = run(ws, "rounds(4)")
    check(got == 0.08 and not told(ws) and "asked" not in sim(ws), f"T {label}: the book stays, nobody is told", (got, errs(ws), sim(ws)))
for venue in ("hyperliquid", "binance"):   # what it is worth now decides, not what it cost (Wei 12-24)
    ws = world(cost=90.0, mark=150.0, venue=venue)
    one, got = run(ws, "rounds(1)"), run(ws, "rounds(6)")
    check(one == 0.08 and got == 0 and not errs(ws) and sim(ws).get("plain") == [0.08] and len(trades(ws)) == 2,
          f"T worth 12 dollars now, {venue}: given back by one plain order after two reads, nobody is told", (one, got, errs(ws), sim(ws)))
# the entry went past the user's position (0.05), and they opened their own side again: the bot's 0.08 are gone, none of it is
# given back, and no close is sent for so little. Off the book, said once as the bigger one is (check_netted_left R)
PAST = {"cost": 90.0, "netted": 0.05}
SHORT = [["ledger_short", "long", 0.08, None]]
said = lambda ws: [[r["kind"], r["side"], r["qty"], r.get("min")] for r in errs(ws)]
ws = world(**PAST)
one = run(ws, "rounds(1)")
got = run(ws, "rounds(2)")
check(one == 0.08 and got == 0 and said(ws) == SHORT and "asked" not in sim(ws) and len(trades(ws)) == 1 and sim(ws)["positions"]["BTCUSDT"]["size"] == 0.92,
      "P past the user's position: off the book after two reads, one row, nothing sent", (one, got, errs(ws), sim(ws)))
check(run(ws, "rounds(5)") == 0 and said(ws) == SHORT, "P never said again", errs(ws))
ws = world(cost=150.0, netted=0.05)
got = run(ws, "rounds(6)")
check(got == 0 and said(ws) == SHORT and "plain" not in sim(ws), "P its cost over the threshold, worth 8 dollars: the exit's own rule, one row as well", (got, errs(ws), sim(ws)))
ws = world(**{**PAST, "mark": None})
got = run(ws, "rounds(4)")
check(got == 0.08 and not errs(ws), "P the price does not read: the book stays", (got, errs(ws)))
s = sim(ws)
put(ws, "sim/hyperliquid.json", {**s, "mark": 100.0})
got = run(ws, "rounds(3)")
check(got == 0 and said(ws) == SHORT, "P …until it does", (got, errs(ws)))
for venue in ("hyperliquid", "binance"):   # worth an order: none is sent for it either, whatever the exchange (Wei 12-24)
    ws = world(**{**PAST, "mark": 150.0, "venue": venue})
    one, got = run(ws, "rounds(1)"), run(ws, "rounds(6)")
    check(one == 0.08 and got == 0 and said(ws) == SHORT and "asked" not in sim(ws) and len(trades(ws)) == 1,
          f"P its cost under the threshold, worth 12 dollars now, {venue}: off after two reads, said once, nothing sent", (one, got, errs(ws), sim(ws)))
for label, kw, body in (("the strategy still wants it", {"position": 1.0, "amount": 7.2}, ""),
                        ("the user's side does not read", {}, "real = w._held_base\nw._held_base = lambda e, v, s, d: None if d == 'short' else real(e, v, s, d)\n"),
                        ("the bot's side does not read", {}, "real = w._held_base\nw._held_base = lambda e, v, s, d: None if d == 'long' else real(e, v, s, d)\n"),
                        ("a hedge-mode account", {}, "import lib.order_hyperliquid as O\nO.get_position_mode = lambda env: 'hedge'\n"),
                        ("worth 8 dollars and not on Hyperliquid", {"venue": "binance"}, ""),
                        ("worth 12 dollars, one-way not known", {"mark": 150.0}, "import lib.order_hyperliquid as O\nO.get_position_mode = lambda env: 1 / 0\n")):
    ws = world(**{**PAST, **kw})
    got = run(ws, body + "rounds(4)")
    check(got == 0.08 and not errs(ws), f"P {label}: the book stays, nobody is told", (got, errs(ws)))
ws = world(**PAST)
press(ws)
got = run(ws, "rounds(3)")
check(got == 0 and said(ws) == SHORT and "plain" not in sim(ws), "P close-all: the same, one row", (got, errs(ws)))
ws = world(cost=90.0, netted=0.0)
run(ws, "rounds(4)")
check(not told(ws), "T the account shows the user's side but the book has nothing noted as offset: not this rule's", errs(ws))
for label, body in (("a hedge-mode account", "import lib.order_hyperliquid as O\nO.get_position_mode = lambda env: 'hedge'\n"),
                    ("the rules do not read", "import lib.order_hyperliquid as O\nO.get_contract_rules = lambda *a: 1 / 0\n"),
                    ("trading is paused", "from lib import guard\nguard.trip_halt('x', 'web')\n"),
                    ("an execution of it is running", "import lib.execute as ex\nex.list_inflight = lambda: [{'key': 'BTCUSDT#market'}]\n"),
                    ("an unconfirmed account", "from lib import guard\nguard.account_held = lambda *a, **k: True\n")):
    ws = world(cost=90.0)
    got = run(ws, body + "rounds(4)")
    check(got == 0.08 and not told(ws), f"T {label}: the book stays, nobody is told", (got, errs(ws)))

# ── F ──
ws = world()
out = press(ws).out
got = run(ws, "")
check(got == 0 and len(told(ws)) == 1 and len(errs(ws)) == 1 and "plain" not in sim(ws), "F close-all: off the book, said once", (got, errs(ws), out[-600:]))
check(not any(not leg.get("executed_qty") for t in trades(ws) for leg in t["legs"]), "F no zero-fill trade in the log", trades(ws))
ws2 = world(mark=200.0, refuse=True)
press(ws2)
kept = run(ws2, "")
check(kept == 0.08 and not told(ws2) and len(errs(ws2)) == 1 and "0/0.08" in errs(ws2)[0]["error"] and len(trades(ws2)) == 1,
      "F not known to be the minimum: still open and said so, no zero-fill trade either", (kept, errs(ws2), trades(ws2)))
ws = world()
with open(os.path.join(ws, "lib", "account_hyperliquid.py"), "a") as f:   # the read after the refused order does not answer
    f.write("""
_first = get_positions
def get_positions(env, book_months=None):
    if _st().get("asked"):
        raise RuntimeError("unreadable")
    return _first(env)
""")
press(ws)
with open(os.path.join(ws, "manager", "orders.jsonl")) as f:
    log = f.read()
check(not told(ws) and get(ws, "manager/ledger_seed.json")["symbols"] == {} and "0.08" in log and any("0/0.08" in e["error"] for e in errs(ws)),
      "F the second read of the account does not answer: the book stays and it is said to be open", errs(ws))

# ── X ──
ws = world()
got = run(ws, """import threading
from lib import execute as ex
for _ in range(2):   # an execution a round: the second read confirms the first
    T[0] += 70; p.time.time = lambda: T[0]
    why = {}
    fn = ex._make_slice_fn("BTCUSDT", None, True, "hyperliquid", "sell", threading.Event(), {"id": "hyperliquid"}, why)
    try: fn("BTCUSDT", "sell", 12.0)
    except RuntimeError: pass
    assert why.get("stop") == "below_min", why
    ex._finish("BTCUSDT", -12.0, None, True, "hyperliquid", [], "twap", 0.0, 0.0, True, below_min=True)
""")
check(got == 0 and len(told(ws)) == 1 and len(errs(ws)) == 1 and len(trades(ws)) == 1,
      "X an exit sent in slices: off the book, said once, no zero-fill trade", (got, errs(ws), trades(ws)))

# ── A ──
ws = world()
got = run(ws, "real = p._record_order_error\np._record_order_error = lambda *a, **k: None\nrounds(2)")
check(got == 0 and not told(ws), "A the book went, the row could not be written", (got, errs(ws)))
got = run(ws, "rounds(2)")
check(got == 0 and len(told(ws)) == 1, "A …said by the next rounds, once", errs(ws))
got = run(ws, "for i in range(12): p._record_order_error(f'X{i}USDT', 'hyperliquid', f'x{i}')")
check(len(told(ws)) == 1, "A other rows do not push it out while it is new", errs(ws))

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
