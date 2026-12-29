"""暫停並關閉部位, spot: an order lib that did not send the sale says False. Too small to sell (as reconcile judges it, twice the
exchange's minimum) is dust: closed, nothing told. Anything else is still held: not flat, the book kept, one row and the result
say so. The minimum or the price not read: still held. A sale refused with an error is still held too, in the error's words.
The real flatten.py, one process per account, on fake exchanges (tests/_flatten_world.py). No network.
Run: .venv/bin/python tests/check_flatten_spot_left.py"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _flatten_world as w  # noqa: E402

KEY = "ETHUSDT@spot"
SPOT = '''
def _spot():
    return json.load(open("sim/spot.json"))[os.environ.get("BLAVE_ACCOUNT") or "{vid}"]
def get_spot_balances(env):
    return {{"ETH": _spot()["wallet"]}}
def get_spot_price(env, symbol):
    if _spot().get("price") == "unread":
        raise RuntimeError("timeout")
    return 100.0
{rules}
def place_spot_market_order(env, symbol, side, base_qty=None, quote_qty=None, client_order_id=None):
    open("sim/sold", "a").write(f"{{os.environ.get('BLAVE_ACCOUNT') or '{vid}'}} {{side}} {{base_qty}}\\n")
    if _spot().get("error"):
        raise RuntimeError(_spot()["error"])
    if _spot().get("part"):
        return {{"avg_price": 100.0, "executed_qty": _spot()["part"]}}
    return {{"avg_price": 100.0, "executed_qty": base_qty}} if _spot().get("sells") else False
'''
RULES = '''def get_spot_rules(env, symbol):
    if _spot().get("rules") == "unread":
        raise RuntimeError("timeout")
    return {{"step": "0.0001", "min_qty": 0.0001, "min_amt": _spot().get("min", 5.0)}}
'''
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"\n       {detail}"))
    fails += 0 if ok else 1


def close(sims, patch=None, own=True, argv=()):
    """The press on a machine with these accounts, {account: {"book": the bot's ETH, "wallet": all of it, …}}; ETH is at 100."""
    ws = w.make(list(sims), modes={a: {"positions": {}} for a in sims}, patch=patch)
    for vid in {a.split("__")[0] for a in sims}:
        with open(os.path.join(ws, "lib", f"order_{vid}.py"), "a") as f:
            f.write("\nimport json, os\n" + SPOT.format(vid=vid, rules="" if vid == "paper" else RULES.format()))
    w.put(ws, "sim/spot.json", {a: {"wallet": s["book"], **s} for a, s in sims.items()})
    w.put(ws, "manager/portfolio_config.json", {"self_ledger": own, "amounts": {}, "exchanges": {}})
    w.put(ws, "manager/spot_scope.json", ["ETHUSDT"])   # what self_ledger off sells
    w.put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {
        f"{a}|{KEY}": {"size": s["book"] * 100.0, "qty": s["book"], "venue": a, "symbol": KEY, "ts": "2026-11-01T00:00:00"} for a, s in sims.items()}})
    p = w.press(ws, *argv)
    seed = w.get(ws, "manager/ledger_seed.json")["symbols"]
    with open(os.path.join(ws, "sim", "sold")) as f:
        sold = f.read().split("\n")[:-1]
    last = w.get(ws, "state/last_flatten.json", {})
    return {"rc": p.returncode, "sold": sold, "last": last, "rows": [(e["symbol"], e.get("account") or e["exchange"], e["error"]) for e in w.errs(ws)],
            "book": {a: (seed.get(f"{a}|{KEY}") or {}).get("qty") or 0 for a in sims}, "out": p.out[-2500:]}


def said(name):
    return f"close-all: {name} 這筆平倉沒有成交，部位還在。到 {name} app 平掉。"


def dust(r, a="okx"):
    return r["rc"] == 0 and r["last"]["ok"] is True and not r["rows"] and r["book"][a] == 0 and KEY in r["last"]["closed"] and not r["last"]["unclosed"]


def held(r, qty, text, a="okx", why="no_fill"):
    un = [(u["key"], u["venue"], u["why"], u["msg"]) for u in r["last"]["unclosed"]]
    return (r["rc"] != 0 and r["last"]["ok"] is False and r["rows"] == [(KEY, a, text)] and r["book"][a] == qty
            and un == [(KEY, a, why, text[len("close-all: "):])])


OKX = said("OKX")
r = close({"okx": {"book": 0.5, "sells": True}})
check(dust(r) and r["sold"] == ["okx sell 0.5"], "sold: closed", r)
r = close({"okx": {"book": 0.09}})
check(dust(r) and r["sold"] == ["okx sell 0.09"], "$9, the minimum is $5: dust, closed, nothing told", r)
r = close({"okx": {"book": 0.39, "min": 20.0}})
check(dust(r), "$39, the minimum is $20: dust", r)
r = close({"okx": {"book": 0.41, "min": 20.0}})
check(held(r, 0.41, OKX), "$41, the minimum is $20: still held, book kept, told", r)
r = close({"okx": {"book": 5.0, "wallet": 8.0}})
check(held(r, 5.0, OKX) and r["sold"] == ["okx sell 5.0"], "$500: still held, book kept, told; the user's own 3 are not touched", r)
r = close({"okx": {"book": 5.0}}, argv=("--request-id", "r1"))
check(held(r, 5.0, OKX) and r["last"]["request_id"] == "r1", "a close an unbind waits on: the same, so the keys stay", r)
r = close({"okx": {"book": 0.09, "rules": "unread"}})
check(held(r, 0.09, OKX), "the minimum does not read: still held", r)
r = close({"okx": {"book": 0.09, "price": "unread"}})
check(held(r, 0.09, OKX), "the price does not read: still held", r)
r = close({"okx": {"book": 0.09}}, patch=[("lib/venue_wiring.py", "def _too_small(", "def _another_name(")])
check(held(r, 0.09, OKX), "a lib without the check: still held", r)
r = close({"okx": {"book": 5.0}}, own=False)
check(r["rc"] != 0 and r["rows"] == [(KEY, "okx", OKX)] and [u["key"] for u in r["last"]["unclosed"]] == [KEY], "self_ledger off: told the same", r)
r = close({"okx": {"book": 0.39, "min": 20.0}}, own=False)
check(r["rc"] == 0 and not r["rows"] and r["sold"] == ["okx sell 0.39"], "self_ledger off, $39, the minimum is $20: dust", r)

r = close({"okx": {"book": 0.09}, "okx__a2": {"book": 5.0}, "binance": {"book": 5.0, "sells": True}})
check(sorted(x.split()[0] for x in r["sold"]) == ["binance", "okx", "okx__a2"] and r["rc"] != 0 and r["last"]["ok"] is False
      and r["book"] == {"okx": 0, "okx__a2": 5.0, "binance": 0} and r["rows"] == [(KEY, "okx__a2", OKX)]
      and [(u["key"], u["venue"], u["why"]) for u in r["last"]["unclosed"]] == [(KEY, "okx__a2", "no_fill")],
      "three accounts: only the one still holding keeps its book and is told", r)

r = close({"okx": {"book": 5.0, "error": "refused"}})
check(held(r, 5.0, "close-all: refused", why="error") and "ETHUSDT" not in r["last"]["closed"], "refused with an error: still held, book kept, told", r)
r = close({"okx": {"book": 5.0, "error": "[order_reject:insufficient_margin] refused"}})
check(r["rows"] == [(KEY, "okx", "[order_reject:insufficient_margin] close-all: refused")] and [u["key"] for u in r["last"]["unclosed"]] == [KEY],
      "refused for a known reason: the reason comes first, as on a contract's row", r)
r = close({"okx": {"book": 5.0, "part": 2.0}})
said_part = "close-all: ETHUSDT 未平完(成交 2 / 5),剩下的仍是 Blave 的"
check(r["rc"] != 0 and r["rows"] == [(KEY, "okx", said_part)] and [(u["key"], u["why"]) for u in r["last"]["unclosed"]] == [(KEY, "partial")]
      and not r["last"]["closed"], "sold in part: told as a close not done, under its own key", r)
r = close({"okx": {"book": 5.12345678, "part": 5.1234}})
check(dust(r), "sold but for what the exchange rounds off: closed, nothing told", r)
r = close({"okx": {"book": 5.12345678, "part": 5.1234}}, argv=("--request-id", "r1"))
check(dust(r), "…and an unbind that waits on it goes on", r)
r = close({"okx": {"book": 5.0, "part": 4.59, "min": 20.0}})
check(r["last"]["ok"] is False and [u["why"] for u in r["last"]["unclosed"]] == ["partial"], "$41 left, the minimum is $20: sold in part", r)
r = close({"okx": {"book": 5.12345678, "part": 5.1234, "rules": "unread"}})
check(r["last"]["ok"] is False and [u["why"] for u in r["last"]["unclosed"]] == ["partial"], "the minimum does not read: sold in part", r)
r = close({"okx": {"book": 0.09, "sells": True}, "okx__a2": {"book": 5.0, "error": "refused"}})
check(r["book"] == {"okx": 0, "okx__a2": 5.0} and r["rows"] == [(KEY, "okx__a2", "close-all: refused")]
      and [(u["key"], u["venue"]) for u in r["last"]["unclosed"]] == [(KEY, "okx__a2")], "two accounts, one refused: only its book and row", r)

r = close({"paper": {"book": 5.0}})
check(held(r, 5.0, "close-all: 這筆平倉沒有成交，部位還在。跟 agent 說要平倉。", "paper"), "paper, by its own lib's rules: still held, ask the agent", r)
r = close({"paper": {"book": 0.09}})
check(dust(r, "paper"), "paper, $9: dust", r)

print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
