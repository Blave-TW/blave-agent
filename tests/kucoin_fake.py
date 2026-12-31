"""A stateful fake KuCoin (classic account, USDT perpetuals) at requests' adapter — offline tests only.

install(path) replaces requests.adapters.HTTPAdapter.send: every request to KuCoin's two hosts is answered from a JSON
state file, so several processes see one exchange. Any other host, a path on the wrong host, or one it does not know,
raises. The account is picked by KC-API-KEY; every signed request's signature, passphrase, timestamp and the four
attribution headers are recomputed.

The replies have the fields and types of the docs' samples (kucoin.com/docs-new, read 2026-12-29). What a real account
did (one-way, cross) is the default; the state picks another behaviour:
  over         a reduce-only order over the position: "cancel" (whole; measured of a stop at its trigger), "shrink" (to it), "reverse"
  stops_count  untriggered stops count into the sum of closing orders (measured: they do not), and the worse-priced ones are cancelled
  crossing     the next so many post-only orders would cross: taken, and KuCoin takes them off itself (measured)
  post_only_s  … and reads open this much longer
  last_first   of the stops one price sets off, the one placed last goes to the book first
  depth        {contract: [n, …]} what the next market orders fill at most, then the rest is cancelled
  refresh_s    a taken order is found, and moves the position list, this much later
  list_s       … the position list alone (measured: 1.0 to 1.7 s after the order left, found by its id after 0.8 to 1.2)
  unsigned     a hedge account's short is listed with a positive quantity
  no_order     what an unknown order id is answered with
A resting limit close larger than what is left of the position stays open with cancelExist true (measured); that only the
part over it is cancelled is KuCoin's docs.

Faults, consumed one per matching request: fault(path, method, api_path, mode), mode =
  lost         the exchange does it, the answer never comes
  lost_before  it does not, and the answer never comes either
  down         the socket never opens
  html         a gateway's page, HTTP 403, nothing done
  no_id        done, the reply has no order id
  [code, msg]  refused with that code, nothing done     [code, msg, "done"]  done, answered with that code
api_path may end in * (a prefix).
"""
import base64
import contextlib
import hashlib
import hmac
import json
import os
import threading
import time
from urllib.parse import parse_qsl, urlsplit

import requests
from urllib3.exceptions import NewConnectionError

try:
    import fcntl
except ImportError:  # no cross-process lock: one process only
    fcntl = None

FUTURES, MAIN = "api-futures.kucoin.com", "api.kucoin.com"
PARTNER = {FUTURES: ("blaveFutures", "520815df-b324-4494-9bc8-b1015732b902"),
           MAIN: ("blave", "1c10e0c0-bc3e-4a18-ad53-e41e6df5f757")}
CONTRACTS = {   # multiplier, tick, largest market order, largest order, max leverage, class, stage, status
    "XBTUSDTM": (0.001, 0.1, 1000000, 1000000, 125, "CRYPTO", "NORMAL", "Open"),
    "ETHUSDTM": (0.01, 0.01, 1000000, 1000000, 100, "CRYPTO", "NORMAL", "Open"),
    "SOLUSDTM": (0.1, 0.001, 50, 1000, 75, "CRYPTO", "NORMAL", "Open"),
    "PEPEUSDTM": (10000, 1e-10, 1000000, 1000000, 75, "CRYPTO", "NORMAL", "Open"),
    "LOWUSDTM": (1, 0.001, 1000, 1000, 3, "CRYPTO", "NORMAL", "Open"),
    "TSLAUSDTM": (0.01, 0.01, 1000, 1000, 20, "STOCK", "NORMAL", "Open"),
    "OPENAIUSDTM": (0.01, 0.01, 1000, 1000, 5, "STOCK", "PRE_MARKET", "Open"),
    "GONEUSDTM": (1, 0.01, 1000, 1000, 20, "CRYPTO", "NORMAL", "Closed"),
    "ARBUSDTM": (1, 0.00001, 1000000, 1000000, 75, "CRYPTO", "NORMAL", "Open"),
    "GRAMUSDTM": (1, 0.0001, 100000, 100000, 75, "CRYPTO", "NORMAL", "Open"),
}
MARKS = {"XBTUSDTM": 60000.0, "ETHUSDTM": 3000.0, "SOLUSDTM": 58.0, "PEPEUSDTM": 0.00001, "LOWUSDTM": 2.0, "TSLAUSDTM": 400.0,
         "OPENAIUSDTM": 700.0, "GONEUSDTM": 1.0, "ARBUSDTM": 0.099, "GRAMUSDTM": 0.7}
NOT_EXIST = ["100001", "error.getOrder.orderNotExist"]
SKEW_S = [0.0]   # KuCoin's clock against this computer's
_thread_lock = threading.Lock()


def new_state(path, accounts):
    """accounts = {api_key: {'uid', 'secret', 'passphrase', 'hedge', 'mode', 'margin', 'lev', 'cross_lev', 'equity', 'key'}}."""
    accts = {k: {"uid": a["uid"], "secret": a["secret"], "passphrase": a["passphrase"], "hedge": a.get("hedge", 0),
                 "mode": a.get("mode", "CLASSIC"), "margin": a.get("margin", {}), "lev": a.get("lev", {}),
                 "cross_lev": a.get("cross_lev", 5), "equity": float(a.get("equity", 1000)), "key": a.get("key", {}),
                 "positions": [], "orders": [], "fills": [], "ledger": [], "wallets": []}
             for k, a in accounts.items()}
    st = {"marks": dict(MARKS), "seq": 236655147005071361, "accounts": accts, "faults": [], "log": [], "reads": {},
          "over": "cancel", "stops_count": os.environ.get("KUCOIN_FAKE_STOPS_COUNT") == "1", "depth": {}, "last_first": False, "crossing": 0, "post_only_s": 0.3, "refresh_s": 0, "list_s": 0, "no_order": NOT_EXIST, "settling": False, "reopens": False, "fills_s": 0,
          "signed": 0, "blank": {}, "unsigned": False}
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
                with open(path + ".tmp", "w") as f:
                    json.dump(st, f)
                os.replace(path + ".tmp", path)
            finally:
                if fcntl:
                    fcntl.flock(lk, fcntl.LOCK_UN)


def read(path):
    with _locked(path) as st:
        return json.loads(json.dumps(st))


def update(path, fn):
    """fn(state) changes the exchange by hand (a test's own step)."""
    with _locked(path) as st:
        return fn(st)


def fault(path, method, api_path, mode):
    update(path, lambda st: st["faults"].append([method, api_path, mode]))


def sent(path, method=None, api_path=None):
    """The non-GET requests the exchange got: [{'method', 'path', 'body'}]."""
    return [r for r in read(path)["log"] if method in (None, r["method"]) and (api_path is None or r["path"].startswith(api_path))]


def _ms():
    return int((time.time() + SKEW_S[0]) * 1000)


def _next(st):
    st["seq"] += 1
    return str(st["seq"])


class Refused(Exception):
    pass


def _refuse(code, msg="refused"):
    raise Refused(code, msg)


# ── the matching ─────────────────────────────────────────────────────────────

def _leg(acct, sym, side):
    """The position an order of `side` (BOTH in one-way mode) works on."""
    return next((x for x in acct["positions"] if x["symbol"] == sym and x["side"] == side), None)


def _reducible(acct, o):
    leg = _leg(acct, o["symbol"], o["positionSide"])
    qty = leg["qty"] if leg else 0
    return max(0, qty if o["side"] == "sell" else -qty)


def _move(st, acct, o, n, px):
    """n contracts of the order fill."""
    sym, side = o["symbol"], o["positionSide"]
    leg = _leg(acct, sym, side)
    if leg is None:
        leg = {"id": _next(st), "symbol": sym, "side": side, "qty": 0, "entry": px, "lev": o.get("leverage") or acct["cross_lev"]}
        acct["positions"].append(leg)
    before = leg["qty"]
    if not before:
        leg.update(opened=_ms(), lev=o.get("leverage") or acct["cross_lev"])
    elif st.get("reopens") and o["side"] == ("sell" if before > 0 else "buy"):   # its opening time moves whenever it gets smaller (the lib takes it that it does not)
        leg["opened"] = _ms() - 20   # before that order ends
    leg["qty"] += n if o["side"] == "buy" else -n
    if before and abs(leg["qty"]) > abs(before) and o.get("leverage"):   # its initial margin is that of every fill
        leg["lev"] = abs(leg["qty"]) / (abs(before) / float(leg["lev"]) + n / float(o["leverage"]))
    if abs(leg["qty"]) > abs(before):
        leg["entry"] = px
    leg["moved"] = [*leg.get("moved", []), [before, _ms()]][-20:]
    acct["fills"].append({"symbol": sym, "tradeId": _next(st), "orderId": o["id"], "side": o["side"], "positionSide": side, "price": str(px), "size": n,
                          "value": str(px * n * CONTRACTS[sym][0]), "fee": str(round(px * n * CONTRACTS[sym][0] * 0.0006, 8)),
                          "feeCurrency": "USDT", "createdAt": _ms()})
    o["filledValue"] += px * n * CONTRACTS[sym][0]
    o["filledSize"] += n
    if leg["qty"] == 0:   # KuCoin takes the leg's stops off itself (documented)
        for x in acct["orders"]:
            if x["symbol"] == sym and x["positionSide"] == side and x["reduceOnly"] and x["status"] == "open" and x["id"] != o["id"]:
                _end(x, gone=True)


def _end(o, gone=False):
    o.update(status="done", cancelExist=gone, endAt=_ms())


def _squeeze(st, acct, o):
    """The closing orders of a leg add up to no more than it (documented): the worse-priced go."""
    if not o["reduceOnly"]:
        return
    room = _reducible(acct, o)
    mine = [x for x in acct["orders"] if x["status"] == "open" and x["reduceOnly"] and x["symbol"] == o["symbol"]
            and x["positionSide"] == o["positionSide"] and x["side"] == o["side"] and (st["stops_count"] or not x["stop"])]
    for x in sorted(mine, key=lambda x: (x["id"] != o["id"], int(x["id"]))):
        left = _left(x)
        if left <= room:
            room -= left
        elif room and x["type"] == "limit" and not x["stop"]:
            x.update(cancelExist=True, cut=x.get("cut", 0) + left - room)
            room = 0
        else:
            _end(x, gone=True)


def _left(o):
    return o["size"] - o["filledSize"] - o.get("cut", 0)


def _match(st, acct, o):
    """An order that goes to the book: a market one fills at the mark now, a limit one when it crosses."""
    sym, px = o["symbol"], st["marks"][o["symbol"]]
    want = o["size"]
    if o["reduceOnly"]:
        room = _reducible(acct, o)
        if want > room and st["over"] == "cancel":
            return _end(o, gone=True)
        if want > room and st["over"] == "shrink":
            want = room
    if o["type"] == "limit":
        limit = float(o["price"])
        if o["postOnly"] and st["crossing"]:
            st["crossing"] -= 1
            limit = px
        if not (limit >= px if o["side"] == "buy" else limit <= px):
            return None
        if o["postOnly"]:
            o["reads_open"] = _ms() + st["post_only_s"] * 1000
            return _end(o, gone=True)
    caps = st["depth"].get(sym)
    n = min(want, caps.pop(0)) if caps else want
    if n:
        _move(st, acct, o, n, px)
        _squeeze(st, acct, {**o, "id": "0"})
    return _end(o, gone=n < o["size"])


def _place(st, acct, b):
    sym = b.get("symbol")
    if sym not in CONTRACTS:
        _refuse("200003", "The symbol parameter is invalid.")
    mult, tick, cap, most, max_lev, _, _, status = CONTRACTS[sym]
    assert isinstance(b["size"], int) and b["size"] >= 1 and b["side"] in ("buy", "sell") and b["type"] in ("market", "limit"), b
    assert isinstance(b["clientOid"], str) and 0 < len(b["clientOid"]) <= 40, b
    if st["settling"]:
        _refuse("300015", "The Contract/Funding is undergoing the settlement process.")
    if b["size"] > (cap if b["type"] == "market" else most):
        _refuse("100001", "quantity over the maximum")
    if b.get("marginMode", "ISOLATED") != acct["margin"].get(sym, "ISOLATED"):
        _refuse("330005", "Please switch your margin mode to cross margin mode and try again")
    side = b.get("positionSide", "BOTH")
    if (side == "BOTH") == bool(acct["hedge"]):
        _refuse("330011", "position mode")
    reduce = b.get("reduceOnly") is True
    if not reduce and status != "Open":
        _refuse("300002", "Order placement/cancellation suspended")
    if not reduce and b.get("marginMode", "ISOLATED") == "ISOLATED":
        assert isinstance(b.get("leverage"), int), f"isolated entry without leverage: {b}"
        if b["leverage"] > max_lev:
            _refuse("300016", "leverage")
    if not reduce and b["size"] * mult * st["marks"][sym] / (b.get("leverage") or acct["cross_lev"]) > acct["equity"]:
        _refuse("300003", "Balance not enough, please first deposit at least 2 USDT before you go to battle")
    if b["type"] == "limit":
        assert isinstance(b["price"], str) and abs(round(float(b["price"]) / tick) * tick - float(b["price"])) < tick / 1e6, b
    o = {"id": _next(st), "clientOid": b["clientOid"], "symbol": sym, "type": b["type"], "side": b["side"], "size": b["size"],
         "price": b.get("price"), "stop": b.get("stop", ""), "stopPrice": b.get("stopPrice"), "stopPriceType": b.get("stopPriceType", ""),
         "stopTriggered": False, "reduceOnly": reduce, "postOnly": bool(b.get("postOnly")), "timeInForce": b.get("timeInForce", "GTC"),
         "marginMode": b.get("marginMode", "ISOLATED"), "positionSide": side, "leverage": b.get("leverage"), "filledSize": 0,
         "filledValue": 0.0, "status": "open", "cancelExist": False, "createdAt": _ms(), "endAt": None, "tags": "blaveFutures"}
    if reduce and not _reducible(acct, o):
        _refuse("300009", "No open positions to close.")
    acct["orders"].append(o)
    _squeeze(st, acct, o)
    if o["status"] == "open" and not o["stop"]:
        _match(st, acct, o)
    _reached(st, acct, [o])   # one the price is past already is taken, and goes at once (measured)
    return {"orderId": o["id"], "clientOid": o["clientOid"]}


def _reached(st, acct, orders):
    for o in orders[::-1] if st["last_first"] else orders:
        if o["status"] == "open" and o["stop"] and not o["stopTriggered"]:
            mark, at = st["marks"][o["symbol"]], float(o["stopPrice"])
            if mark <= at if o["stop"] == "down" else mark >= at:
                o["stopTriggered"] = True
                _match(st, acct, o)


def trigger(path, key):
    """The stops the mark has reached go to the book."""
    update(path, lambda st: _reached(st, st["accounts"][key], st["accounts"][key]["orders"]))


def fill(path, key, n=None):
    """The resting limit orders fill at their price: n contracts of each, None = whole."""
    def go(st):
        for o in st["accounts"][key]["orders"]:
            if o["status"] == "open" and o["type"] == "limit" and not o["stop"]:
                left = _left(o)
                take = min(left, n or left)
                _move(st, st["accounts"][key], o, take, float(o["price"]))
                if take == left:
                    _end(o, gone=o["cancelExist"])
    update(path, go)


def manual(path, key, sym, n, side="BOTH", lev=10):
    """The user trades in the app: n contracts, negative = sold."""
    def go(st):
        acct = st["accounts"][key]
        o = {"id": _next(st), "clientOid": "", "symbol": sym, "side": "buy" if n > 0 else "sell", "positionSide": side,
             "leverage": lev, "filledSize": 0, "filledValue": 0.0}
        _move(st, acct, o, abs(n), st["marks"][sym])
    update(path, go)


def held(path, key, sym, side="BOTH"):
    """Contracts of one position, signed."""
    leg = _leg(read(path)["accounts"][key], sym, side)
    return leg["qty"] if leg else 0


# ── the answers ──────────────────────────────────────────────────────────────

def _s(v):
    return None if v is None else format(v, ".12g") if isinstance(v, float) else str(v)


def _order_row(st, o):
    avg = o["filledValue"] / (o["filledSize"] * CONTRACTS[o["symbol"]][0]) if o["filledSize"] else 0.0
    row = {**o, "price": o["price"] or "0", "value": "0", "dealValue": _s(o["filledValue"]), "dealSize": o["filledSize"],
           "filledValue": _s(o["filledValue"]), "avgDealPrice": _s(avg), "leverage": _s(o["leverage"]), "stp": "", "hidden": False,
           "isActive": o["status"] == "open", "remark": None, "settleCurrency": "USDT"}
    if row.pop("reads_open", 0) > _ms():
        row.update(status="open", cancelExist=False, endAt=None, isActive=True)
    if st["blank"].get("order"):
        field, value = st["blank"]["order"]
        row = {k: v for k, v in row.items() if k != field} if value == "missing" else {**row, field: value}
    return row


def _visible(st, o):
    return _ms() - o["createdAt"] >= st["refresh_s"] * 1000


def _positions(st, acct, sym=None):
    out = []
    for x in acct["positions"]:
        qty = x["qty"]
        qty = next((was for was, at in x.get("moved", []) if _ms() - at < max(st["refresh_s"], st["list_s"]) * 1000), qty)
        if qty and sym in (None, x["symbol"]):
            mark, mult = st["marks"][x["symbol"]], CONTRACTS[x["symbol"]][0]
            mode = acct["margin"].get(x["symbol"], "ISOLATED")
            cost, pnl = x["entry"] * qty * mult, (mark - x["entry"]) * qty * mult
            init = abs(cost) / float(x["lev"])
            real = round(mark * abs(qty) * mult / max(init + pnl, 1e-9), 2)   # the real leverage, KuCoin's help centre
            out.append({"id": x["id"], "symbol": x["symbol"], "crossMode": mode == "CROSS", "currentQty": abs(qty) if st["unsigned"] else qty, "markPrice": mark,
                        "avgEntryPrice": x["entry"], "unrealisedPnl": round(pnl, 8), "posCost": cost, "posInit": init, "posMargin": init,
                        "isOpen": True, "settleCurrency": "USDT", "marginMode": mode, "positionSide": x["side"], "leverage": x["lev"] if mode == "CROSS" else real,
                        "openingTimestamp": x.get("opened")})
    return out


def _paged(rows, q):
    size, page = int(q.get("pageSize") or 50), int(q.get("currentPage") or 1)
    return {"currentPage": page, "pageSize": size, "totalNum": len(rows), "totalPage": -(-len(rows) // size),
            "items": rows[(page - 1) * size:page * size]}


def _contract(st, sym):
    mult, tick, cap, most, lev, klass, stage, status = CONTRACTS[sym]
    return {"symbol": sym, "rootSymbol": "USDT", "type": "FFWCSX", "baseCurrency": sym[:-5], "quoteCurrency": "USDT",
            "settleCurrency": "USDT", "maxOrderQty": most, "marketMaxOrderQty": cap, "lotSize": 1, "tickSize": tick,
            "multiplier": mult, "isInverse": False, "status": status, "maxLeverage": lev, "assetClass": klass, "marketStage": stage,
            "markPrice": st["marks"][sym], "nextFundingRateDateTime": st.get("settles_at") or _ms() + 4 * 3600 * 1000,
            "currentFundingRateGranularity": 28800000, "orderPriceRange": 0.05}


def answer(st, host, method, path, q, acct):
    if host == FUTURES and method == "GET":
        if path == "/api/v1/timestamp":
            return _ms()
        if path == "/api/v1/status":
            return {"status": "open", "msg": ""}
        if path == "/api/v1/contracts/active":
            others = [{**_contract(st, "XBTUSDTM"), "symbol": "XBTUSDM", "quoteCurrency": "USD", "settleCurrency": "XBT", "isInverse": True},
                      {**_contract(st, "XBTUSDTM"), "symbol": "XBTUSDCM", "quoteCurrency": "USDC", "settleCurrency": "USDC"}]
            others += [{**_contract(st, "XBTUSDTM"), "symbol": f"ODD{k}", k: v} for k, v in   # each off by one field alone
                       (("quoteCurrency", "USD"), ("settleCurrency", "XBT"), ("type", "FFICSX"), ("multiplier", -1.0))]
            return others + [_contract(st, s) for s, c in CONTRACTS.items() if c[7] == "Open"]
        if path.startswith("/api/v1/contracts/"):
            sym = path.rsplit("/", 1)[1]
            return _contract(st, sym) if sym in CONTRACTS else _refuse("200003", "The symbol parameter is invalid.")
        if path.startswith("/api/v1/mark-price/"):
            sym = path.split("/")[4]
            return {"symbol": sym, "value": st["marks"][sym], "indexPrice": st["marks"][sym]}
        if path == "/api/v1/ticker":
            m, tick = st["marks"][q["symbol"]], CONTRACTS[q["symbol"]][1]
            return {"symbol": q["symbol"], "price": _s(m), "bestBidPrice": _s(m - tick), "bestAskPrice": _s(m + tick)}
    if acct is None:
        _refuse("400003", "KC-API-KEY not exists")
    if host == MAIN and method == "GET":
        if path == "/api/v1/user/api-key":
            return {"remark": "x", "apiKey": "***", "apiVersion": 3, "permission": "General,Futures", "createdAt": 1758765668000,
                    "uid": acct["uid"], "isMaster": True, "region": "TW", "kycStatus": 1, "siteType": "global", **acct["key"]}
        if path == "/api/ua/v2/account/mode":
            return {"selfAccountMode": acct["mode"]}
        if path in ("/api/v1/deposits", "/api/v1/withdrawals"):
            return _paged([], q)
        if path == "/api/v1/accounts":
            return acct["wallets"]
    if host == FUTURES and method == "GET":
        if path == "/api/v1/account-overview":
            assert q.get("currency") == "USDT", q
            return {"accountEquity": acct["equity"], "marginBalance": acct["equity"], "unrealisedPNL": 0, "availableBalance": acct["equity"],
                    "currency": "USDT"}
        if path == "/api/v1/positions":
            return _positions(st, acct)
        if path == "/api/v2/position":
            return _positions(st, acct, q["symbol"])
        if path == "/api/v2/position/getPositionMode":
            return {"positionMode": acct["hedge"]}
        if path == "/api/v2/position/getMarginMode":
            return {"symbol": q["symbol"], "marginMode": acct["margin"].get(q["symbol"], "ISOLATED")}
        if path == "/api/v2/getCrossUserLeverage":
            return {"symbol": q["symbol"], "leverage": str(acct["cross_lev"])}
        if path == "/api/v1/transaction-history":
            assert int(q["endAt"]) - int(q["startAt"]) <= 86400000, q
            rows = [r for r in acct["ledger"] if r["type"] == q["type"] and int(q["startAt"]) <= r["time"] <= int(q["endAt"])]
            return {"hasMore": False, "dataList": rows}
        if path == "/api/v1/fills":
            return _paged([f for f in acct["fills"] if q.get("orderId") in (None, f["orderId"])], q)
        if path == "/api/v1/recentFills":
            return [f for f in acct["fills"] if q.get("symbol") in (None, f["symbol"]) and _ms() - f["createdAt"] >= st["fills_s"] * 1000][::-1][:1000]
        if path == "/api/v1/recentDoneOrders":   # those of 24 hours, a bare list (docs)
            return [_order_row(st, o) for o in acct["orders"] if o["status"] == "done" and q.get("symbol") in (None, o["symbol"])][::-1]
        if path == "/api/v1/orders":
            assert q["status"] == "active", q
            return _paged([_order_row(st, o) for o in acct["orders"] if o["status"] == "open" and (not o["stop"] or o["stopTriggered"])
                           and q.get("symbol") in (None, o["symbol"])], q)
        if path == "/api/v1/stopOrders":
            return _paged([_order_row(st, o) for o in acct["orders"] if o["status"] == "open" and o["stop"] and not o["stopTriggered"]
                           and q.get("symbol") in (None, o["symbol"])], q)
        if path.startswith("/api/v1/orders/"):
            name = path.rsplit("/", 1)[1]
            hit = [o for o in acct["orders"] if (o["clientOid"] == q["clientOid"] if name == "byClientOid" else o["id"] == name)]
            if not hit or not _visible(st, hit[0]):
                _refuse(*st["no_order"])
            return _order_row(st, hit[0])
    if host == FUTURES and method == "DELETE" and path.startswith("/api/v1/orders/"):
        if st["settling"]:
            _refuse("300015", "settlement")
        name = path.rsplit("/", 1)[1]
        by_cid = "/client-order/" in path
        assert not by_cid or q.get("symbol"), q
        o = next((o for o in acct["orders"] if o["clientOid" if by_cid else "id"] == name), None)
        if o is None or o["status"] != "open":
            _refuse("100004", "The order cannot be canceled.")
        _end(o, gone=True)
        return {"clientOid": name} if by_cid else {"cancelledOrderIds": [name]}
    if (host, method, path) == (FUTURES, "POST", "/api/v1/orders"):
        return _place(st, acct, q)
    raise RuntimeError(f"kucoin_fake: no answer for {method} https://{host}{path}")


def _b64(key, text):
    return base64.b64encode(hmac.new(key.encode(), text.encode(), hashlib.sha256).digest()).decode()


def _check(st, h, method, full, raw, host, acct):
    """What KuCoin refuses before it looks at the request. A wrong signature is this repo's bug, so it asserts."""
    ts = h["KC-API-TIMESTAMP"]
    if abs(_ms() - int(ts)) > 5000:
        return "400002", "Invalid KC-API-TIMESTAMP."
    if acct is None:
        return None
    st["signed"] += 1
    assert h["KC-API-SIGN"] == _b64(acct["secret"], ts + method + full + raw), f"kucoin_fake: bad signature on {method} {full}"
    assert h["KC-API-PASSPHRASE"] == _b64(acct["secret"], acct["passphrase"]) and h["KC-API-KEY-VERSION"] == "3"
    if any(k.startswith(("KC-API-PARTNER", "KC-BROKER")) for k in h):
        name, key = PARTNER[host]
        got = [h.get(k) for k in ("KC-BROKER-NAME", "KC-API-PARTNER", "KC-API-PARTNER-VERIFY", "KC-API-PARTNER-SIGN")]
        assert got == [name, name, "true", _b64(key, ts + name + h["KC-API-KEY"])], f"kucoin_fake: attribution {got}"
        st.setdefault("partnered", []).append(True)
        if st.get("partner_down"):
            return "400201", "KC-API-PARTNER-SIGN error"
    else:
        st.setdefault("partnered", []).append(False)
    return None


def make_send(path):
    def send(adapter, req, **kw):
        u = urlsplit(req.url)
        if u.hostname not in (FUTURES, MAIN):
            raise RuntimeError(f"kucoin_fake: {u.hostname} is not KuCoin")
        q = dict(parse_qsl(u.query))
        raw = req.body.decode() if isinstance(req.body, bytes) else (req.body or "")
        if raw:
            q.update(json.loads(raw))
        h = {k: v for k, v in (req.headers or {}).items()}
        status, body = 200, None
        with _locked(path) as st:
            hit = next((f for f in st["faults"] if f[0] == req.method
                        and (u.path.startswith(f[1][:-1]) if f[1].endswith("*") else f[1] == u.path)), None)
            mode = hit[2] if hit else None
            if hit:
                st["faults"].remove(hit)
            if mode != "down":
                if req.method != "GET":
                    st["log"].append({"method": req.method, "path": u.path, "body": q})
                else:
                    st["reads"][u.path] = st["reads"].get(u.path, 0) + 1
                acct = st["accounts"].get(h.get("KC-API-KEY") or "")
                no = _check(st, h, req.method, u.path + (f"?{u.query}" if u.query else ""), raw, u.hostname, acct) if "KC-API-KEY" in h else None
                if no is None and isinstance(mode, list) and "done" not in mode:
                    no = mode
                if no is None and mode not in ("lost_before", "html"):
                    try:
                        body = {"code": "200000", "data": answer(st, u.hostname, req.method, u.path, q, acct)}
                        if mode == "no_id":
                            body["data"] = {}
                    except Refused as e:
                        no = e.args
                    if isinstance(mode, list) and "done" in mode:
                        no = mode
                if no is not None:
                    status, body = 429 if no[0] == "429000" else 400 if no[0].startswith("4") else 200, {"code": no[0], "msg": no[1]}   # measured
        if mode == "down":
            raise requests.exceptions.ConnectionError(NewConnectionError(None, "refused"))
        if mode in ("lost", "lost_before"):
            raise requests.exceptions.ReadTimeout("read timed out")
        r = requests.models.Response()
        r.status_code, r._content = (403, b"<html>blocked</html>") if mode == "html" else (status, json.dumps(body).encode())
        r.url, r.request, r.encoding = req.url, req, "utf-8"
        return r
    return send


def install(path):
    requests.adapters.HTTPAdapter.send = make_send(path)
