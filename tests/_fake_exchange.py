"""A stand-in account + order lib of one crypto exchange (workspace lib/account_<venue>.py and order_<venue>.py): every order is
written down by the key it was sent with, state/exchange_orders.jsonl. VENUE is replaced by whoever copies it."""
import json, os
V = "VENUE"
def _key(env): return env.get(V.upper() + "_API_KEY")
def _book(env):
    try:
        with open(f"state/exchange_{_key(env)}.json") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
def get_positions(env, **k):
    return [{"symbol": s, "side": "long" if q > 0 else "short", "size": abs(q), "mark_price": 100.0} for s, q in _book(env).items() if q]
def get_account_id(env): return "uid-" + _key(env)
def get_equity(env): return {"equity": 1e6}
def format_qty(env, sym, qty): return f"{float(qty):.8f}"
def last_order_at(): return 0.0
def get_mark_price(env, sym): return 100.0
def get_contract_rules(env, sym): return {"active": True, "step": "0.001", "min_qty": 0.001, "min_notional": 0}
def place_market_order(env, sym, direction, qty, client_order_id=None, reduce_only=False, **k):
    q = float(qty) * (1 if direction == "long" else -1) * (-1 if reduce_only else 1)
    book = _book(env)
    book[sym] = book.get(sym, 0.0) + q
    with open(f"state/exchange_{_key(env)}.json", "w") as f:
        json.dump(book, f)
    with open("state/exchange_orders.jsonl", "a") as f:
        f.write(json.dumps({"key": _key(env), "sym": sym, "qty": q}) + "\n")
    return {"status": "filled", "executed_qty": float(qty), "avg_price": 100.0}
def close_position_partial(env, sym, side, size, client_order_id=None, **k):
    return place_market_order(env, sym, side, size, reduce_only=True)
