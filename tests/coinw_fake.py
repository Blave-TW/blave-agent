"""A stateful fake CoinW futures exchange at requests' adapter — offline tests only.

install(path) replaces requests.adapters.HTTPAdapter.send: every request to api.coinw.com is answered
from a JSON state file, so several processes (a killed child and the one that restarts) see one
exchange. Any other host, or a path it does not know, raises. The account is picked by the api_key
header, and every signed request's signature is recomputed.

The replies have the fields and types of the docs' samples (coinw.com/api-doc, read 2026-12-23), corrected by what a real
account answered in cross margin (December 2026: "measured"; isolated margin has not been). What it models: long and short legs of one
symbol side by side, an opposite order opening a second position, closes by position id only (9012 when
it is gone or `copy`), one leverage per contract (9081), market orders filled at the mark, PostOnly
cancelled when it crosses, a margin check at the order's leverage (`margin`, or at `lev_as`), a largest market order
(CAPS), resting limits filled by hand (fill()), orders/history with filled orders only
and paged by 10 unless asked, a cancelled one by cancelled_gone ("measured": in orders/deals as
cancelAll, by CoinW's id only; False: there as documented; True: in no list), whose rows have no tradePiece (DEALS) and
on a close the position's opening time as createdDate, its own as updatedDate (measured); a row's times in whole seconds (measured), positions/history whose total counts
positions, at most five partial SL/TP per position, the settlement refusal (`settling`).

Faults, consumed one per matching request: fault(path, method, api_path, mode), mode =
  lost         the exchange does it, the answer never comes
  lost_before  it does not, and the answer never comes either
  no_id        done, the reply has no order id
  [code]       refused with that code, nothing done     [code, "done"]  done, answered with that code
"""
import base64
import contextlib
import hashlib
import hmac
import json
import os
import threading
import time
from decimal import Decimal
from email.utils import formatdate
from urllib.parse import parse_qsl, urlsplit

import requests

try:
    import fcntl
except ImportError:  # no cross-process lock: one process only
    fcntl = None

HOST = "api.coinw.com"
LOTS = {"BTC": "0.001", "ETH": "0.01", "BTC_USDC": "0.001", "SOL": "0.1", "1000PEPE": "1000"}
DIGITS = {"1000PEPE": 6}   # decimals of a price, 1 for the rest
# the fields of an orders/deals row (docs: "Get Transaction Details", 3 days and 3 months, table and sample alike)
DEALS = set("""baseSize closePrice closedPiece contractType createdDate currentPiece direction fee feeRate fundingFee
fundingSettle hedgeId id indexPrice instrument isProfession leverage liquidateBy margin netProfit openId openPrice orderId
orderPrice orderStatus originalType positionMargin positionModel processStatus quantity quantityUnit settlementId source
status takerMaker thirdOrderId totalPiece triggerPrice triggerType updatedDate userId""".split())
CAPS = {"SOL": 2000}   # largest market order, in contracts (the unit is not documented)
_thread_lock = threading.Lock()


def new_state(path, marks=None, accounts=None):
    """accounts = {api_key: {'uid', 'secret', 'model' 0|1, 'layout' 0|1, 'available'}}."""
    accts = {k: {"uid": int(a["uid"]), "secret": a["secret"], "model": a.get("model", 1), "layout": a.get("layout", 0),
                 "available": float(a.get("available", 1000)), "legs": [], "orders": [], "events": [], "stops": []}
             for k, a in (accounts or {}).items()}
    st = {"marks": marks or {"BTC": 60000.0, "ETH": 3000.0, "BTC_USDC": 60000.0, "SOL": 58.0, "1000PEPE": 0.06}, "seq": 33308753605637070,
          "settledAt": int((time.time() + 4 * 3600) * 1000), "accounts": accts, "faults": [], "log": [], "reads": {},
          "settling": False, "margin": False, "drop_big_stops": False, "history_total": True,
          "lev_as": None, "no_cap": False, "counts": "as filled", "blank": {}, "lag_s": 0,
          # orders/history does not say which stop closed; a stop is neither cancelled nor changed by what is sent; not changed
          "no_maker": False, "stops_stay": False, "no_update": False,
          "limit_closes": False,
          # the cancel of a stop that has fired is taken all the same, instead of 9012: which of the two CoinW does is not measured
          "fired_cancel_ok": False,
          "cancelled_gone": {"0": False, "1": True}.get(os.environ.get("COINW_GONE"), "measured"),
          # what an unfilled entry is listed with: not a word the ended ones have; whether it carries thirdOrderId
          "rests_by": "plan", "rests_named": True}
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
    """fn(state) changes the exchange by hand (a test's own step)."""
    with _locked(path) as st:
        return fn(st)


def fault(path, method, api_path, mode):
    update(path, lambda st: st["faults"].append([method, api_path, mode]))


def sent(path, method=None, api_path=None):
    """The non-GET requests the exchange got: [{'method', 'path', 'body'}]."""
    return [r for r in read(path)["log"] if method in (None, r["method"]) and api_path in (None, r["path"])]


def _next(st):
    st["seq"] += 1
    return st["seq"]


SKEW_S = [0.0]   # CoinW's clock against this computer's


def _ms():
    return int((time.time() + SKEW_S[0]) * 1000)


def _event(acct, leg, oid, status, n, total, px, by="manual"):
    acct["events"].insert(0, {
        "avgOpenPrice": str(leg["open"]), "avgPrice": str(px), "base": leg["instrument"].lower(), "fee": "0.07",
        "direction": leg["direction"], "instrument": leg["instrument"], "leverage": str(leg["lev"]),
        "liquidateBy": by, "openId": str(leg["id"]), "orderId": str(oid), "orderStatus": "finish",
        "originalType": "execute", "positionModel": leg["model"], "status": status, "totalPiece": str(total),
        "tradePiece": str(n), "tradeStartDate": _ms(), **({"avgClosePrice": str(px)} if status == "close" else {})})


def _open_leg(st, acct, o, n, px):
    leg = next((lg for lg in acct["legs"] if lg["instrument"] == o["instrument"] and not lg["copy"]
                and lg["direction"] == o["direction"]), None) if not acct["layout"] else None
    if leg is None:
        leg = {"id": _next(st), "instrument": o["instrument"], "direction": o["direction"], "n": 0, "closed": 0,
               "open": px, "lev": o["leverage"], "model": o["positionModel"], "copy": False, "made": _ms()}
        acct["legs"].append(leg)
    leg["open"] = round((leg["open"] * leg["n"] + px * n) / (leg["n"] + n), 8)
    leg["n"] += n
    o["openId"], o["tradePiece"], o["avgPrice"] = leg["id"], o["tradePiece"] + n, str(px)
    o["filledAt"] = _ms()
    o["orderStatus"] = "finish" if o["tradePiece"] >= o["totalPiece"] else "part"
    _event(acct, leg, o["id"], "open", n, o["totalPiece"], px)


def _close_leg(st, acct, leg, n, px, source, by="manual", stop=None):
    leg["n"] -= n
    leg["closed"] += n
    oid = _next(st)
    if by != "manual":
        st.setdefault("traded", []).append([leg["instrument"], _ms(), float(px)])
    acct["orders"].append({"id": oid, "instrument": leg["instrument"], "direction": leg["direction"],
                           "totalPiece": n, "tradePiece": n, "avgPrice": str(px), "orderStatus": "finish",
                           "status": "close", "liquidateBy": by, "source": source, "createdDate": _ms(),
                           "openId": leg["id"], "leverage": leg["lev"], "positionModel": leg["model"],
                           "thirdOrderId": leg.get("third", ""), "posType": "execute", "orderPrice": 0,
                           "opened": leg.get("made") or _ms(), **({"fromOrderId": stop, "fromType": "stopProfitLoss"} if stop else {})})
    first = min(n, st.get("split_stop") or n) if stop else n
    if first < n:   # CoinW writes the close down in two rows, the second later (rest_of_close)
        acct["rest"] = [dict(leg), oid, n - first, n, px, by]
        if st.get("split_order"):
            acct["orders"][-1].update(tradePiece=first, orderStatus="part")
    _event(acct, leg, oid, "close", first, n, px, by)
    if leg["n"] <= 0:
        acct["legs"].remove(leg)
    for s in acct["stops"]:
        if s["openId"] == leg["id"] and s["triggerStatus"] == 0 \
                and (leg["n"] <= 0 or (st["drop_big_stops"] and s["closePiece"] > leg["n"])):
            s["triggerStatus"] = 2
    return oid


def rest_of_close(path, key):
    """The second row of a stop's close written down in two (split_stop)."""
    def fn(st):
        acct = st["accounts"][key]
        leg_, oid, n, total, px, by = acct.pop("rest")
        _event(acct, leg_, oid, "close", n, total, px, by)
        next(o for o in acct["orders"] if o["id"] == oid).update(tradePiece=total, orderStatus="finish")
    update(path, fn)


def leg(path, key, direction, sym="BTC"):
    """Contracts held on one side."""
    return sum(lg["n"] for lg in read(path)["accounts"][key]["legs"]
               if lg["instrument"] == sym and lg["direction"] == direction)


def manual(path, key, direction, n, sym="BTC", lev=10, copy=False, source_new=False):
    """The user opens (n > 0) or closes (n < 0) in the app."""
    def go(st):
        acct = st["accounts"][key]
        if n < 0:
            lg = next(x for x in acct["legs"] if x["instrument"] == sym and x["direction"] == direction)
            return _close_leg(st, acct, lg, -n, st["marks"][sym], "web")
        if copy or source_new:
            pid = _next(st)
            acct["legs"].append({"id": pid, "instrument": sym, "direction": direction, "n": n, "closed": 0,
                                 "open": st["marks"][sym], "lev": lev, "model": acct["model"], "copy": copy, "made": _ms()})
            return pid
        o = {"id": _next(st), "instrument": sym, "direction": direction, "totalPiece": n, "tradePiece": 0,
             "avgPrice": "0", "leverage": lev, "positionModel": acct["model"], "status": "open", "source": "web",
             "liquidateBy": "manual", "createdDate": _ms(), "thirdOrderId": "", "posType": "execute", "orderPrice": 0}
        acct["orders"].append(o)
        _open_leg(st, acct, o, n, st["marks"][sym])
        return o["openId"]
    return update(path, go)


def liquidate(path, key, direction, sym, word, n=None):
    """CoinW closes n contracts of one position itself, None = all of it. word = what its rows give as the reason."""
    def go(st):
        acct = st["accounts"][key]
        lg = next(x for x in acct["legs"] if x["instrument"] == sym and x["direction"] == direction)
        return _close_leg(st, acct, lg, n or lg["n"], st["marks"][sym], "", word)
    return update(path, go)


def manual_stop(path, key, pid, n, sl=None, tp=None, whole=False, last=False):
    """One the user sets. last: it goes by the last price and is listed as such (measured for one of the whole position), else just as Blave's are."""
    def go(st):
        sid = _next(st)
        st["accounts"][key]["stops"].append({**_stop(sid, pid, "BTC", n, sl, tp, 2 if whole else 1),
                                             **({"priceType": 2, "stopLossPriceType": 2, "stopProfitPriceType": 2} if last else {})})
        return sid
    return update(path, go)


def fill(path, key, n=None):
    """The resting orders fill at their price: n contracts of each, None = whole."""
    def go(st):
        for o in st["accounts"][key]["orders"]:
            if o["orderStatus"] in ("unFinish", "part"):
                left = o["totalPiece"] - o["tradePiece"]
                _open_leg(st, st["accounts"][key], o, min(left, n or left), float(o["orderPrice"]))
    update(path, go)


def stops(path, key):
    return [s for s in read(path)["accounts"][key]["stops"] if s["triggerStatus"] == 0]


def fire(path, key):
    """The long legs' stops at or over the mark trigger, and their take-profits at or under it; a short leg's the other way round."""
    def go(st):
        acct = st["accounts"][key]
        for s in acct["stops"]:
            lg = next((x for x in acct["legs"] if x["id"] == s["openId"]), None)
            mark = st["marks"][s["instrument"]]
            over, under = ("stopProfitPrice", "stopLossPrice") if lg and lg["direction"] == "short" else ("stopLossPrice", "stopProfitPrice")
            over, under = float(s[over] or 0) >= mark, 0 < float(s[under] or 0) <= mark
            sl, tp = (under, over) if lg and lg["direction"] == "short" else (over, under)
            if s["triggerStatus"] == 0 and lg and (sl or tp):
                s["triggerStatus"] = 1
                _close_leg(st, acct, lg, min(lg["n"], s["closePiece"]), mark, "api", "stopLoss" if sl else "stopProfit",
                           None if st["no_maker"] else s["id"])
    update(path, go)


def _stop(sid, pid, sym, n, sl, tp, kind):
    return {"id": sid, "openId": int(pid), "instrument": sym, "closePiece": n, "currentPiece": n, "priceType": 3,
            "stopLossPrice": sl, "stopProfitPrice": tp, "stopLossType": "execute", "stopProfitType": "execute",
            "stopType": kind, "triggerStatus": 0, "createdDate": _ms()}


def _ok(data=None, **kw):
    return {"code": 0, "data": data, "msg": "", **kw}


def _instrument(st, name):
    return {"base": name.split("_")[0].lower(), "name": name, "quote": "usdc" if "_" in name else "usdt",
            "oneLotSize": float(LOTS[name]), "minSize": 1, "pricePrecision": DIGITS.get(name, 1), "status": "online", "tradfiTag": "",
            "minLeverage": 1, "maxLeverage": 200, "orderMarketLimitAmount": CAPS.get(name, 120), "orderLimitMaxRate": 0.05,
            "orderLimitMinRate": 0.05, "settledAt": st["settledAt"], "settledPeriod": 8}


def _place(st, acct, b):
    sym, n = b["instrument"], int(b["quantity"])
    assert b["quantityUnit"] == 1 and b["direction"] in ("long", "short"), b
    if b["positionModel"] != acct["model"]:
        return {"code": 9050, "msg": "margin mode cannot be changed"}
    if n < 1:
        return {"code": 9999, "msg": "quantity"}
    if b["positionType"] == "execute" and sym in CAPS and n > CAPS[sym] and not st.get("no_cap"):
        return {"code": 9031, "msg": "too large"}
    if st["margin"] and n * float(LOTS[sym]) * st["marks"][sym] / (st.get("lev_as") or b["leverage"]) > acct["available"]:
        return {"code": 9008, "msg": "insufficient margin"}
    levs = {lg["lev"] for lg in acct["legs"] if lg["instrument"] == sym} | {
        o["leverage"] for o in acct["orders"] if o["instrument"] == sym and o["orderStatus"] in ("unFinish", "part")}
    if levs and levs != {b["leverage"]}:
        return {"code": 9081, "msg": "leverage cannot be adjusted"}
    o = {"id": _next(st), "instrument": sym, "direction": b["direction"], "totalPiece": n, "tradePiece": 0,
         "avgPrice": "0", "leverage": b["leverage"], "positionModel": b["positionModel"], "status": "open",
         "source": "api", "liquidateBy": "PostOnly" if b["positionType"] == "PostOnly" else "manual", "createdDate": _ms(), "thirdOrderId": b.get("thirdOrderId", ""),
         "posType": b["positionType"], "orderPrice": b.get("openPrice", 0), "orderStatus": "unFinish",
         "originalType": b["positionType"]}
    acct["orders"].append(o)
    mark, kind = st["marks"][sym], b["positionType"]
    if kind == "execute":
        _open_leg(st, acct, o, n, mark)
    else:
        crosses = o["orderPrice"] >= mark if o["direction"] == "long" else o["orderPrice"] <= mark
        if crosses and kind != "PostOnly":
            _open_leg(st, acct, o, n, mark)
        elif crosses or kind in ("IOC", "FOK"):
            o["orderStatus"], o["cancelledAt"] = "cancel", _ms()
    return _ok({"value": str(o["id"]), "ts": _ms()})


def _hist_row(o):
    return {**o, "id": str(o["id"]), "orderId": o["id"] % 10 ** 10, "totalPiece": str(o["totalPiece"]),
            "currentPiece": str(o["tradePiece"]), "cancelPiece": o["totalPiece"] - o["tradePiece"],
            "quantityUnit": 1, "contractType": 1, "updatedDate": max(o.get("cancelledAt", 0), o.get("filledAt", 0), o["createdDate"])}


def _deal_row(o):
    row = {**_hist_row(o), "closedPiece": 0, "currentPiece": 0, "status": o["status"],
           "orderId": o["id"], **({"createdDate": o["opened"]} if o.get("opened") else {})}
    return {k: v for k, v in row.items() if k in DEALS}


def _blank(st, what, row):
    """The row with `field` as st["blank"][what] = [field, value] says (put in when it has none); the value "missing"
    takes the field out."""
    if what not in st["blank"]:
        return row
    field, value = st["blank"][what]
    return {**{k: v for k, v in row.items() if k != field}, **({} if value == "missing" else {field: value})}


def _shown(st, rows):
    """A history list as `lag_s` and `counts` (what tradePiece reads as; "missing" = no such field) leave it."""
    out = []
    for r in rows:
        if _ms() - (r.get("filledAt") or r.get("tradeStartDate") or r["createdDate"]) < st["lag_s"] * 1000:
            continue
        r = {k: v for k, v in r.items() if k != "filledAt" and not (k == "tradePiece" and st["counts"] == "missing")}
        out.append(r if st["counts"] in ("as filled", "missing") else {**r, "tradePiece": st["counts"]})
    return out


def _page(st, rows, q):
    size, page = int(q.get("pageSize") or 10), int(q.get("page") or 1)
    out = {"nextId": 0, "prevId": 0, "rows": rows[(page - 1) * size:page * size]}
    if st["history_total"]:
        out["total"] = len(rows)
    return _ok(out)


def answer(st, method, path, q, acct):
    sym = str(q.get("instrument") or "").upper()
    if path == "/v1/perpum/instruments":
        names = [n for n in LOTS if n == str(q.get("name") or n).upper()]
        return _ok([_instrument(st, n) for n in names])
    if path in ("/v1/perpumPublic/tickers", "/v1/perpumPublic/ticker"):
        return _ok([{"name": f"{n}USDT" if "_" not in n else n, "fair_price": m, "last_price": round(m * st.get("last", 1), 4)}
                    for n, m in st["marks"].items() if not sym or n == sym])
    if path == "/v1/perpumPublic/klines":   # at the mark now all along, but for what stops closed at, `bars_late` s after
        name, out = str(q["currencyCode"]).upper(), []
        each = {0: 60000, 3: 3600000}[int(q["granularity"])]
        for m in range(_ms() // each - int(q["limit"]) + 1, _ms() // each + 1):
            px = [st["marks"][name], *(p for n, ms, p in st.get("traded", []) if n == name and ms // each == m and ms <= _ms() - st.get("bars_late", 0) * 1000)]
            out.append([m * each, px[0], max(px), min(px), px[0], 1.0])
        return _ok(out)
    if path == "/v1/perpumPublic/depth":
        name = str(q["base"]).upper()
        m, tick = st["marks"][name], 10 ** -DIGITS.get(name, 1)
        return _ok({"asks": [{"m": 1, "p": m + tick}, {"m": 2, "p": m + 10 * tick}],
                    "bids": [{"m": 1, "p": m - tick}, {"m": 2, "p": m - 10 * tick}], "n": name.lower()})
    if acct is None:
        return {"code": 6000, "msg": "invalid api key"}
    order = [o for o in acct["orders"] if not sym or o["instrument"] == sym]
    resting = [o for o in order if o["orderStatus"] in ("unFinish", "part")]
    newest = sorted(order, key=lambda o: -o["id"])
    if method == "GET":
        if path == "/v1/perpum/positions/type":
            return _ok({"positionModel": acct["model"], "layout": str(acct["layout"])})
        if path == "/v1/perpum/account/getUserAssets":
            return _ok({"alFreeze": 0, "alMargin": 10, "almightyGold": 4.6, "availableMargin": acct["available"],
                        "availableUsdt": acct["available"], "time": _ms(), "ts": _ms(), "userId": acct["uid"]})
        if path in ("/v1/perpum/positions", "/v1/perpum/positions/all"):
            return _ok([_blank(st, "position", {"id": lg["id"], "base": lg["instrument"].lower(), "instrument": lg["instrument"],
                         "baseSize": float(Decimal(LOTS[lg["instrument"]]) * lg["n"]), "currentPiece": lg["n"],
                         "closedPiece": lg["closed"], "totalPiece": lg["n"] + lg["closed"],
                         "direction": lg["direction"], "leverage": lg["lev"], "margin": 5, "openPrice": lg["open"],
                         "positionModel": lg["model"], "profitUnreal": 0.5, "source": "api", "status": "open"})
                        for lg in acct["legs"] if not sym or lg["instrument"] == sym])
        if path == "/v1/perpum/order":
            want = ("plan", "PostOnly") if q["positionType"] == "plan" else ("execute",)
            return _ok([_open_row(st, o) for o in resting if o["posType"] in want])
        if path == "/v1/perpum/orders/open":
            if q["positionType"] == "moveStopProfitLoss":
                return _ok(None)   # measured: this kind alone answers null when there is none
            if q["positionType"] != "plan":
                return _page(st, [], q)
            return _page(st, [{k: v for k, v in _open_row(st, o).items() if k != "thirdOrderId"} for o in resting], q)
        if path == "/v1/perpum/orders/history":
            return _page(st, _shown(st, [_hist_row(o) for o in newest if o["tradePiece"] and not o.get("deals_only") and not o.get("hidden")]), q)
        if path == "/v1/perpum/orders/deals":
            # its ids are another series than the order's, orderId is that one (measured)
            behind = lambda o: _ms() - o.get("filledAt", 0) < st["lag_s"] * 1000   # noqa: E731
            off = {"orderStatus": "cancelAll", "thirdOrderId": ""} if st["cancelled_gone"] == "measured" else {"status": "cancel"}
            rows = [{**_deal_row(o), "id": o["id"] % 10 ** 9, **(off if o["orderStatus"] == "cancel" else {})}
                    for o in newest
                    if not o.get("hidden") and o["orderStatus"] == "cancel" and (o["tradePiece"] or st["cancelled_gone"] is not True) or o["tradePiece"] and not behind(o) and not o.get("hidden")]
            return _page(st, [_blank(st, r["status"], r) for r in rows], q)
        if path == "/v1/perpum/positions/history":
            rows = _shown(st, [e for e in acct["events"] if not sym or e["instrument"] == sym])
            return _ok({"nextId": 0, "prevId": 0, "rows": rows, "total": len({e["openId"] for e in rows})})
        if path == "/v1/perpum/TPSL":
            return _ok([s for s in acct["stops"] if str(s["openId"]) == str(q["openId"]) and s["triggerStatus"] == 0])
    if method == "POST" and path in ("/v1/perpum/order", "/v1/perpum/addTpsl") or path == "/v1/perpum/positions":
        if st["settling"]:
            return {"code": 7777, "msg": "in settlement"}
    if (method, path) == ("POST", "/v1/perpum/order"):
        return _place(st, acct, q)
    if (method, path) == ("DELETE", "/v1/perpum/positions"):
        lg = next((x for x in acct["legs"] if str(x["id"]) == str(q["id"])), None)
        if lg is None or lg["copy"]:
            return {"code": 9012, "message": "Position not found", "retry": False, "success": False}
        n = int(q["closeNum"])
        if q["positionType"] == "plan":   # a resting limit close: taken, listed with limit_closes, never filled
            oid = _next(st)
            if st["limit_closes"]:
                acct["orders"].append({"id": oid, "instrument": lg["instrument"], "direction": lg["direction"], "totalPiece": n, "tradePiece": 0,
                                       "avgPrice": "0", "leverage": 5, "positionModel": 1, "status": "close", "source": "api", "liquidateBy": "manual",
                                       "createdDate": _ms(), "thirdOrderId": "", "posType": "plan", "orderPrice": q["orderPrice"],
                                       "orderStatus": "unFinish", "originalType": "plan"})
            return _ok({"value": oid, "ts": _ms()})
        assert 0 < n <= lg["n"], (q, lg)
        if n > lg["n"] - sum(o["totalPiece"] for o in resting if o["status"] == "close" and (o["instrument"], o["direction"]) == (lg["instrument"], lg["direction"])):
            return {"code": 9208, "msg": "Insufficient contract quantity for closing. You may cancel the current closing order before proceeding."}   # measured
        return _ok({"value": _close_leg(st, acct, lg, n, st["marks"][lg["instrument"]], "api"), "ts": _ms()})
    if (method, path) == ("DELETE", "/v1/perpum/order"):
        stop = next((s for s in acct["stops"] if str(s["id"]) == str(q["id"]) and s["triggerStatus"] == 0), None)
        if stop is None and st["fired_cancel_ok"] and any(str(s["id"]) == str(q["id"]) for s in acct["stops"]):
            return {"code": 0, "msg": "Success", "ts": _ms()}
        if stop:
            if not st["stops_stay"]:
                stop["triggerStatus"] = 2
            return {"code": 0, "msg": "Success", "ts": _ms()}
        o = next((x for x in resting if str(x["id"]) == str(q["id"])), None)
        if o is None:
            return {"code": 9012, "msg": "Position not found."}
        o["orderStatus"], o["cancelledAt"] = "cancel", _ms()
        return {"code": 0, "msg": "Success", "ts": _ms()}
    if st.get("last") and method == "POST" and path in ("/v1/perpum/addTpsl", "/v1/perpum/updateTpsl"):   # last = of the mark, the last trade's
        pid = q["id"] if path.endswith("addTpsl") else next((x["openId"] for x in acct["stops"] if str(x["id"]) == str(q["id"])), None)
        lg, last = next((x for x in acct["legs"] if x["id"] == pid), None), st["marks"][q["instrument"]] * st["last"]
        if lg and q.get("stopLossPrice") and (float(q["stopLossPrice"]) >= last if lg["direction"] == "long" else float(q["stopLossPrice"]) <= last):
            return {"code": 9028, "msg": "Invalid TP/SL settings. Please try again.", "ts": _ms()}   # and nothing is changed (measured)
    if (method, path) == ("POST", "/v1/perpum/addTpsl"):
        lg = next((x for x in acct["legs"] if x["id"] == q["id"]), None)
        if lg is None:
            return {"code": 9012, "msg": "Position not found."}
        live = [s for s in acct["stops"] if s["openId"] == lg["id"] and s["triggerStatus"] == 0 and s["stopType"] == 1]
        if len(live) >= 5 or q["closePiece"] > lg["n"]:
            return {"code": 9610, "msg": "exceeds"}
        acct["stops"].append(_stop(_next(st), lg["id"], lg["instrument"], q["closePiece"], q.get("stopLossPrice"),
                                   q.get("stopProfitPrice"), q["stopType"]))
        return {"code": 0, "msg": "Success", "ts": _ms()}
    if (method, path) == ("POST", "/v1/perpum/updateTpsl"):   # by the stop's id: the same row, changed (measured)
        for s in acct["stops"]:
            if str(s["id"]) == str(q["id"]) and s["triggerStatus"] == 0 and any(x["id"] == s["openId"] and q["closePiece"] > x["n"] for x in acct["legs"]):
                return {"code": 9620, "msg": "The closing amount exceeds the available position size.", "ts": _ms()}   # and nothing is changed (measured)
        for s in acct["stops"]:
            if not st["stops_stay"] and not st["no_update"] and str(s["id"]) == str(q["id"]) and s["triggerStatus"] == 0:
                s.update(closePiece=q["closePiece"], stopLossPrice=q.get("stopLossPrice"), stopProfitPrice=q.get("stopProfitPrice"))   # one not sent is off (measured)
                s["currentPiece"] = s["closePiece"]
        return {"code": 0, "msg": "Success", "ts": _ms()}
    if (method, path) == ("DELETE", "/v1/perpum/batchOrders"):   # takes no stop off (measured)
        return {"code": 0, "ts": _ms(), "msg": ""}
    raise RuntimeError(f"coinw_fake: no answer for {method} {path}")


def _open_row(st, o):
    """liquidateBy: planClose for a limit close (measured)."""
    return {**{k: v for k, v in o.items() if k not in ("tradePiece", "avgPrice") and (st["rests_named"] or k != "thirdOrderId")}, "currentPiece": o["totalPiece"],
            "quantityUnit": 1, "contractType": 1, "liquidateBy": "planClose" if o["status"] == "close" else st["rests_by"]}


def _whole_seconds(x):
    """What a list says, its rows' times rounded as CoinW does."""
    if isinstance(x, list):
        return [_whole_seconds(v) for v in x]
    if isinstance(x, dict):
        return {k: (v + 500) // 1000 * 1000 if k in ("createdDate", "updatedDate", "tradeStartDate") and isinstance(v, int) else _whole_seconds(v) for k, v in x.items()}
    return x


def make_send(path):
    def send(adapter, req, **kw):
        u = urlsplit(req.url)
        if u.hostname != HOST:
            raise RuntimeError(f"coinw_fake: {u.hostname} is not CoinW")
        q = dict(parse_qsl(u.query))
        raw = req.body.decode() if isinstance(req.body, bytes) else (req.body or "")
        if raw:
            q.update(json.loads(raw))
        h = req.headers or {}
        with _locked(path) as st:
            acct = st["accounts"].get(h.get("api_key") or "")
            if acct is not None:
                tail = raw if req.method != "GET" else (f"?{u.query}" if u.query else "")
                want = base64.b64encode(hmac.new(acct["secret"].encode(), (h["timestamp"] + req.method + u.path + tail)
                                                 .encode(), hashlib.sha256).digest()).decode()
                assert h["sign"] == want, f"coinw_fake: bad signature on {req.method} {u.path}"
            hit = next((f for f in st["faults"] if f[0] == req.method and f[1] == u.path), None)
            mode = hit[2] if hit else None
            if hit:
                st["faults"].remove(hit)
            if req.method != "GET":
                st["log"].append({"method": req.method, "path": u.path, "body": q})
            else:
                st["reads"][u.path] = st["reads"].get(u.path, 0) + 1
            if mode == "lost_before" or (isinstance(mode, list) and "done" not in mode):
                body = {"code": mode[0], "msg": "x"} if isinstance(mode, list) else None
            else:
                body = answer(st, req.method, u.path, q, acct)
                if isinstance(mode, list):
                    body = {"code": mode[0], "msg": "x"}
                elif mode == "no_id":
                    body = _ok({"ts": _ms()})
                elif mode == "null":
                    body = _ok(None)
        if mode in ("lost", "lost_before"):
            raise requests.exceptions.ReadTimeout("read timed out")
        r = requests.models.Response()
        r.status_code = 200
        r._content = json.dumps(_whole_seconds(body) if req.method == "GET" else body).encode()
        r.headers["Content-Type"] = "application/json"
        r.headers["Date"] = formatdate(_ms() / 1000, usegmt=True)
        r.url, r.request, r.encoding = req.url, req, "utf-8"
        return r
    return send


def install(path):
    requests.adapters.HTTPAdapter.send = make_send(path)


def speed_up(execute):
    """The executors on a test clock: the chase window is a few seconds."""
    execute._CHASE_TIMEOUT_S, execute._CHASE_POLL_S = 6.0, 0.2
