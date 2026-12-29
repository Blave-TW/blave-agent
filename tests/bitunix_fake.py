"""A stateful fake Bitunix futures exchange at requests' adapter — offline tests only.

install(path) replaces requests.adapters.HTTPAdapter.send: every request to fapi / openapi.bitunix.com
is answered from a JSON state file, so several processes (a killed child and the one that restarts)
see one exchange. Any other host, or a path it does not know, raises. The account is picked by the
api-key header, so swapping the key in .env is swapping the account.

What it models (and nothing more): one-way and hedge positions (pending-position rows with
positionId, side BUY / SELL), market orders filled at the mark with avgPrice null and the price in
the trade rows (what a live key answered), post-only limits rejected when they cross and filled at
their price once their detail has been read `limit_fill_reads` times (None: they rest), GTC limits
away from the book resting, cancels, flash close, a position read that lags fills by
`position_lag_reads` reads, user/info's uid, the futures and spot wallets, deposit / withdrawal
history pages, and (ghost_fill = n) a broken venue whose position grows n × more than each market order
says. `symbols` (a list) trades more than BTCUSDT, all at one mark; `base_dp` lists another lot. TP/SL: an empty list. Every number is made up.
"""
import contextlib
import json
import os
import threading
from decimal import Decimal
from email.utils import formatdate
from urllib.parse import parse_qsl, urlsplit

import requests

try:
    import fcntl
except ImportError:  # no cross-process lock: one process only
    fcntl = None

HOSTS = {"fapi.bitunix.com", "openapi.bitunix.com"}
SYMBOL = "BTCUSDT"
MIN_QTY = Decimal("0.0001")
_thread_lock = threading.Lock()


def new_state(path, mark=60000.0, accounts=None, limit_fill_reads=3, position_lag_reads=0):
    """Write a fresh exchange. accounts = {api_key: {'uid', 'mode' ONE_WAY|HEDGE, 'available'}}."""
    accts = {}
    for key, a in (accounts or {}).items():
        accts[key] = {"uid": str(a["uid"]), "mode": a.get("mode", "ONE_WAY"),
                      "available": float(a.get("available", 1000)), "legs": [], "orders": {},
                      "trades": [], "flows": {"deposit": [], "withdraw": []},
                      "spot": a.get("spot", []), "lag": {"left": 0, "rows": []}}
    st = {"mark": mark, "bid": mark - 0.1, "ask": mark + 0.1, "limit_fill_reads": limit_fill_reads,
          "position_lag_reads": position_lag_reads, "seq": 1000, "accounts": accts, "log": []}
    with open(path, "w") as f:
        json.dump(st, f)


@contextlib.contextmanager
def _locked(path):
    with _thread_lock:
        with open(path + ".lock", "a") as lk:
            if fcntl:
                fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                with open(path) as f:
                    st = json.load(f)
                yield st
                tmp = path + ".tmp"
                with open(tmp, "w") as f:
                    json.dump(st, f)
                os.replace(tmp, path)
            finally:
                if fcntl:
                    fcntl.flock(lk, fcntl.LOCK_UN)


def read(path):
    with _locked(path) as st:
        return json.loads(json.dumps(st))


def update(path, fn):
    """fn(state) changes the exchange by hand (a test's own step: the market moves, a setting)."""
    with _locked(path) as st:
        return fn(st)


def _next(st):
    st["seq"] += 1
    return str(st["seq"])


def _d(x):
    return Decimal(str(x))


def _legs(acct, sym=SYMBOL):
    return [lg for lg in acct["legs"] if lg["symbol"] == sym and _d(lg["qty"]) > 0]


def _fill(st, acct, sym, side, qty, reduce_only, trade_side, position_id, price):
    """Apply one fill to the account's legs; the base qty actually filled (a close is capped)."""
    qty = _d(qty)
    before = json.loads(json.dumps(acct["legs"]))
    if acct["mode"] == "HEDGE":
        leg_side = side  # hedge: side names the leg, OPEN or CLOSE
        if trade_side == "CLOSE":
            leg = next((lg for lg in _legs(acct, sym) if lg["positionId"] == str(position_id)
                        and lg["side"] == leg_side), None)
            if leg is None:
                return Decimal(0)
            qty = min(qty, _d(leg["qty"]))
            leg["qty"] = str(_d(leg["qty"]) - qty)
        else:
            leg = next((lg for lg in _legs(acct, sym) if lg["side"] == leg_side), None)
            if leg is None:
                acct["legs"].append({"positionId": _next(st), "symbol": sym, "side": leg_side, "qty": str(qty),
                                     "avgOpenPrice": str(price)})
            else:
                leg["qty"] = str(_d(leg["qty"]) + qty)
    else:
        cur = _legs(acct, sym)
        net = (_d(cur[0]["qty"]) * (1 if cur[0]["side"] == "BUY" else -1)) if cur else Decimal(0)
        signed = qty if side == "BUY" else -qty
        if reduce_only:
            if net == 0 or (net > 0) == (signed > 0):
                return Decimal(0)
            qty = min(qty, abs(net))
            signed = qty if side == "BUY" else -qty
        new = net + signed
        pid = cur[0]["positionId"] if cur and (new > 0) == (net > 0) and new != 0 else _next(st)
        acct["legs"] = [lg for lg in acct["legs"] if lg["symbol"] != sym]
        if new != 0:
            acct["legs"].append({"positionId": pid, "symbol": sym, "side": "BUY" if new > 0 else "SELL",
                                 "qty": str(abs(new)), "avgOpenPrice": str(price)})
    acct["legs"] = [lg for lg in acct["legs"] if _d(lg["qty"]) > 0]
    if st.get("position_lag_reads"):
        acct["lag"] = {"left": int(st["position_lag_reads"]), "rows": before}
    return qty


def manual(path, key, side, qty, sym=SYMBOL):
    """A user's own market order in the app: no clientId Blave knows. side BUY / SELL (one-way: the
    trade side; hedge: the leg it opens)."""
    def go(st):
        acct = st["accounts"][key]
        _fill(st, acct, sym, side, qty, False, "OPEN", None, st["mark"])
        acct["lag"] = {"left": 0, "rows": []}
    update(path, go)


def close_all(path, key, sym=SYMBOL):
    """The user flattens the symbol in the app."""
    def go(st):
        acct = st["accounts"][key]
        acct["legs"] = [lg for lg in acct["legs"] if lg["symbol"] != sym]
        acct["lag"] = {"left": 0, "rows": []}
    update(path, go)


def net_qty(path, key, sym=SYMBOL):
    acct = read(path)["accounts"][key]
    return float(sum(_d(lg["qty"]) * (1 if lg["side"] == "BUY" else -1) for lg in _legs(acct, sym)))


def legs(path, key, sym=SYMBOL):
    return {lg["side"]: float(lg["qty"]) for lg in _legs(read(path)["accounts"][key], sym)}


def resting(path, key):
    return [o for o in read(path)["accounts"][key]["orders"].values() if o["status"] in ("NEW_", "INIT")]


def _ok(data):
    return {"code": 0, "data": data, "msg": "Success"}


def _err(code, msg="x"):
    return {"code": int(code), "msg": msg}


PAIR = {"symbol": SYMBOL, "base": "BTC", "quote": "USDT", "minTradeVolume": str(MIN_QTY), "minBuyPriceOffset": "-0.8",
        "maxSellPriceOffset": "2", "maxLimitOrderVolume": "1200", "maxMarketOrderVolume": "120",
        "basePrecision": 4, "quotePrecision": 1, "maxLeverage": 200, "minLeverage": 1, "defaultLeverage": 10,
        "defaultMarginMode": "2", "priceProtectScope": "0.01", "symbolStatus": "OPEN", "isApiSupported": True}


def _order_row(o):
    return dict(o)


def _place(st, acct, b):
    sym, side = b.get("symbol"), b.get("side")
    qty = _d(b.get("qty") or 0)
    ts = b.get("tradeSide") or "OPEN"
    reduce_only = bool(b.get("reduceOnly")) or ts == "CLOSE"
    if qty <= 0 or (not reduce_only and qty < MIN_QTY):
        return _err(30016, "below minimum")
    if acct["mode"] == "HEDGE" and "tradeSide" not in b:
        return _err(30001, "hedge needs tradeSide")
    oid = _next(st)
    o = {"orderId": oid, "clientId": b.get("clientId") or "", "symbol": sym, "side": side, "tradeSide": ts,
         "reduceOnly": bool(b.get("reduceOnly")), "positionId": b.get("positionId"), "orderType": b.get("orderType"),
         "effect": b.get("effect"), "price": b.get("price"), "qty": str(qty), "tradeQty": "0", "avgPrice": None,
         "status": "NEW_", "fee": None, "reads": 0, "ctime": int(st["seq"])}
    acct["orders"][oid] = o
    if o["orderType"] == "MARKET":
        got = _fill(st, acct, sym, side, qty, reduce_only, ts, b.get("positionId"), st["mark"])
        if not reduce_only and st.get("ghost_fill"):  # a broken venue: the position grows by more than it says
            _fill(st, acct, sym, side, qty * int(st["ghost_fill"]), False, ts, None, st["mark"])
        _done(acct, o, got, st["mark"])
    else:
        px = float(o["price"])
        buy = side == "BUY" if (acct["mode"] != "HEDGE" or ts == "OPEN") else side != "BUY"
        if o["effect"] == "POST_ONLY" and ((buy and px >= st["ask"]) or (not buy and px <= st["bid"])):
            o["status"], o["effect"] = "CANCELED", "IOC"
    return _ok({"orderId": oid, "clientId": o["clientId"]})


def _done(acct, o, got, price):
    o["tradeQty"] = str(got)
    o["status"] = "FILLED" if got > 0 else "CANCELED"
    if got > 0:
        fee = got * _d(price) * _d("0.0006")
        o["fee"] = str(fee)
        acct["trades"].append({"orderId": o["orderId"], "qty": str(got), "price": str(price), "fee": str(fee)})


def _maybe_fill_limit(st, acct, o):
    """A resting post-only at the top of the book fills once read `limit_fill_reads` times."""
    if o["status"] != "NEW_" or o["orderType"] != "LIMIT":
        return
    o["reads"] += 1
    n = st.get("limit_fill_reads")
    near = abs(float(o["price"]) - st["mark"]) <= st["mark"] * 0.001
    if n is not None and near and o["reads"] >= n:
        got = _fill(st, acct, o["symbol"], o["side"], _d(o["qty"]), o["reduceOnly"] or o["tradeSide"] == "CLOSE",
                    o["tradeSide"], o.get("positionId"), float(o["price"]))
        _done(acct, o, got, float(o["price"]))


def _find(acct, q):
    if q.get("orderId"):
        return acct["orders"].get(str(q["orderId"]))
    if q.get("clientId"):
        hits = [o for o in acct["orders"].values() if o["clientId"] == q["clientId"]]
        return hits[-1] if hits else None
    return None


def _cancel(acct, o):
    if o and o["status"] in ("NEW_", "INIT"):
        o["status"] = "CANCELED" if _d(o["tradeQty"]) == 0 else "PART_FILLED_CANCELED"


def _position_rows(acct, sym):
    if acct["lag"]["left"] > 0:
        acct["lag"]["left"] -= 1
        rows = acct["lag"]["rows"]
    else:
        rows = acct["legs"]
    out = [{"positionId": lg["positionId"], "symbol": lg["symbol"], "side": lg["side"], "qty": lg["qty"],
            "marginMode": "CROSS", "margin": "1", "avgOpenPrice": lg.get("avgOpenPrice"), "unrealizedPNL": "0",
            "leverage": 20, "subAccountId": None}
           for lg in rows if _d(lg["qty"]) > 0]
    return [r for r in out if not sym or r["symbol"] == sym]


def answer(st, method, path, q, key):
    """(body) for one request."""
    if path == "/api/v1/futures/market/trading_pairs":
        return _ok([{**PAIR, "symbol": x, "base": x[:-4], "basePrecision": st.get("base_dp", PAIR["basePrecision"])} for x in st.get("symbols") or [SYMBOL]])
    if path == "/api/v1/futures/market/tickers":
        return _ok([{"symbol": x, "markPrice": str(st["mark"]), "lastPrice": str(st["mark"])}
                    for x in st.get("symbols") or [SYMBOL]])
    if path == "/api/v1/futures/market/depth":
        return _ok({"bids": [[str(st["bid"]), "1"]], "asks": [[str(st["ask"]), "1"]]})
    acct = st["accounts"].get(key or "")
    if acct is None:
        return _err(10007, "signature error")
    sym = q.get("symbol")
    if path == "/api/v1/futures/account/position_mode":
        return _ok({"positionMode": acct["mode"]})
    if path == "/api/v1/futures/account":
        return _ok([{"marginCoin": "USDT", "available": str(acct["available"]), "frozen": "0",
                     "margin": "1" if any(_d(lg["qty"]) > 0 for lg in acct["legs"]) else "0",
                     "transfer": str(acct["available"]), "positionMode": acct["mode"], "crossUnrealizedPNL": "0",
                     "isolationUnrealizedPNL": "0", "bonus": "0"}])
    if path == "/api/v1/futures/account/get_leverage_margin_mode":
        return _ok({"symbol": sym, "marginCoin": "USDT", "marginMode": "CROSS", "leverage": 20,
                    "longLeverage": 20, "shortLeverage": 20})
    if path == "/api/spot/v1/user/info":
        return _ok({"uid": acct["uid"]})
    if path == "/api/spot/v1/user/account":
        return _ok(acct["spot"])
    if path == "/api/v1/futures/position/get_pending_positions":
        return _ok(_position_rows(acct, sym))
    if path == "/api/v1/futures/trade/place_order":
        return _place(st, acct, q)
    if path == "/api/v1/futures/trade/get_order_detail":
        o = _find(acct, q)
        if o is None:
            return _err(20007, "order not found")
        _maybe_fill_limit(st, acct, o)
        return _ok(_order_row(o))
    if path == "/api/v1/futures/trade/get_pending_orders":
        rows = [o for o in acct["orders"].values() if o["status"] in ("NEW_", "INIT")
                and (not sym or o["symbol"] == sym) and (not q.get("clientId") or o["clientId"] == q["clientId"])]
        return _ok({"orderList": rows, "total": len(rows)})
    if path == "/api/v1/futures/trade/cancel_orders":
        ok = []
        for ident in q.get("orderList") or []:
            o = _find(acct, ident)
            _cancel(acct, o)
            ok.append({"orderId": (o or {}).get("orderId") or ident.get("orderId"),
                       "clientId": (o or {}).get("clientId") or ident.get("clientId")})
        return _ok({"successList": ok, "failureList": []})
    if path == "/api/v1/futures/trade/cancel_all_orders":
        for o in acct["orders"].values():
            if o["symbol"] == sym:
                _cancel(acct, o)
        return _ok({"successList": [], "failureList": []})
    if path == "/api/v1/futures/trade/flash_close_position":
        leg = next((lg for lg in acct["legs"] if lg["positionId"] == str(q.get("positionId"))), None)
        if leg is None:
            return _err(20007, "position not found")
        acct["legs"].remove(leg)
        acct["lag"] = {"left": 0, "rows": []}
        return _ok({"positionId": q.get("positionId")})
    if path == "/api/v1/futures/trade/get_history_trades":
        rows = [t for t in acct["trades"] if not q.get("orderId") or t["orderId"] == str(q["orderId"])]
        return _ok({"tradeList": rows})
    if path == "/api/v1/futures/trade/get_history_orders":
        rows = [o for o in acct["orders"].values() if o["status"] not in ("NEW_", "INIT")]
        return _ok({"orderList": rows})
    if path == "/api/v1/futures/tpsl/get_pending_orders":
        return _ok({"orderList": []})
    if path in ("/api/v1/futures/tpsl/cancel_order", "/api/v1/futures/tpsl/position/place_order"):
        return _err(20007, "no TP/SL in this fake")
    if path in ("/api/spot/v1/deposit/page", "/api/spot/v1/withdraw_transfer/page"):
        kind = "deposit" if "deposit" in path else "withdraw"
        rows = [r for r in acct["flows"][kind] if not q.get("type") or r.get("type") == q["type"]]
        lo, hi = int(q.get("startTime") or 0), int(q.get("endTime") or 1 << 62)
        return _ok([r for r in rows if lo <= int(r.get("ctime") or 0) <= hi])
    raise RuntimeError(f"bitunix_fake: no answer for {method} {path}")


def make_send(path):
    def send(adapter, req, **kw):
        u = urlsplit(req.url)
        if u.hostname not in HOSTS:
            raise RuntimeError(f"bitunix_fake: {u.hostname} is not Bitunix")
        q = dict(parse_qsl(u.query))
        if req.method != "GET" and req.body:
            q.update(json.loads(req.body))
        key = (req.headers or {}).get("api-key")
        with _locked(path) as st:
            body = answer(st, req.method, u.path, q, key)
            if req.method != "GET":
                st["log"].append({"path": u.path, "body": {k: v for k, v in q.items()}, "key": key})
        r = requests.models.Response()
        r.status_code = 200
        r._content = json.dumps(body).encode()
        r.headers["Date"] = formatdate(usegmt=True)
        r.headers["Content-Type"] = "application/json"
        r.url, r.request, r.encoding = req.url, req, "utf-8"
        return r
    return send


def install(path):
    requests.adapters.HTTPAdapter.send = make_send(path)


def speed_up(execute):
    """The executors on a test clock: TWAP minutes become seconds, the chase window a few seconds."""
    real = execute.run_twap
    execute.run_twap = lambda sym, side, qty, dur, n, *a, **k: real(sym, side, qty, n * 0.5 / 60.0, n, *a, **k)
    execute._CHASE_TIMEOUT_S, execute._CHASE_POLL_S = 6.0, 0.2
