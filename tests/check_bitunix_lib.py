"""lib/order_bitunix.py + lib/account_bitunix.py + lib.data.fetch_bitunix_kline against the
venue's docs — no network.

Replies are Bitunix's OpenAPI doc examples (bitunix.com/api-docs, read 2026-11-28) and, where
the official SDK or the ccxt pull request's fixtures differ (account as an object, depth
levels as strings), both forms; values ours. NONE of them is a reply a real key gave:
tests/live_bitunix_verify.py measures those. requests is replaced for the whole run and any
unmocked call fails the test.

Asserts: the signature is the docs' two-step SHA-256 over nonce + timestamp + key + sorted
query + body, recomputed from what was actually sent; the gate (empty verified_modes) sends
nothing; a position mode outside verified_modes refuses orders; equity = available + frozen +
margin + both unrealized PnLs, from the list and the object reply; sub-account rows are asked
away and dropped; positions take the ticker's mark; rules, the min-size gate and closed
contracts; THE SIDE TABLE for both modes, a hedge close carrying the positionId of the leg it
closes and capped at its size, no leg = False and nothing sent; HALT; a dropped market POST is
looked up by clientId and never resent; 30042; the fill price from trade rows when the order
has no avgPrice; the best bid / ask from the depth, never the ticker; post-only read back;
cancels read back; position TP/SL on the leg's positionId changed in place with both prices,
never over the user's, never re-placed for a size change, the orphan sweep of Blave's only; flows keep on-chain rows only and add the withdrawal fee; error classes and the
timestamp retry; a parked order found in history; K lines paged back by endTime, a hole asked
for again, a hole that stays raises (allow_gaps lets it through).

Run: cd blave-agent && .venv/bin/python tests/check_bitunix_lib.py
"""
import ast
import hashlib
import json
from decimal import Decimal
import os
import sys
import tempfile
from urllib.parse import parse_qsl, unquote, urlsplit

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="bitunix-lib-"))  # guard's state/ lands here
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = os.getcwd()

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


class Resp:
    def __init__(self, body, status=200, date="Sat, 28 Nov 2026 08:00:00 GMT"):
        self.status_code = status
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.headers = {"Date": date}

    def json(self):
        return json.loads(self.text)


def ok(data):
    return Resp({"code": 0, "data": data, "msg": "Success"})


def err(code, msg="x"):
    return Resp({"code": code, "msg": msg})


CALLS = []
ROUTES = []  # (method, path, responder(params) -> Resp | Exception)


def route(method, path, fn):
    ROUTES.insert(0, (method, path, fn))


def fake_request(method, url, headers=None, data=None, timeout=None, params=None):
    u = urlsplit(url)
    q = {k: v for k, v in parse_qsl(u.query)}
    q.update({k: str(v) for k, v in (params or {}).items()})
    raw = data.decode() if isinstance(data, bytes) else (data or "")
    body = json.loads(raw) if raw else {}
    CALLS.append({"method": method.upper(), "host": u.netloc, "path": u.path, "query": q, "body": body,
                  "raw_query": u.query, "raw_body": raw, "headers": headers or {}})
    for m, path, fn in ROUTES:
        if m == method.upper() and u.path == path:
            out = fn({**q, **body})
            if isinstance(out, Exception):
                raise out
            return out
    raise AssertionError(f"unmocked {method} {u.netloc}{u.path}")


requests.request = fake_request
requests.get = lambda url, params=None, headers=None, timeout=None: fake_request("GET", url, headers, None, timeout, params)

from lib import account_bitunix as acct, guard, order_bitunix as order, venue_traits  # noqa: E402
from lib import data as libdata  # noqa: E402

ENV = {"BITUNIX_API_KEY": "not-a-real-key", "BITUNIX_SECRET_KEY": "not-a-real-secret"}
order.time.sleep = lambda s: None
acct.time.sleep = lambda s: None


def posts(path=None):
    return [c for c in CALLS if c["method"] == "POST" and (path is None or c["path"] == path)]


# ── the gate ─────────────────────────────────────────────────────────────────
check(venue_traits.verified_modes("bitunix") == ("one_way", "hedge") and "bitunix" not in venue_traits.unverified(),
      "lib/venue_traits: bitunix ships with both position modes verified (P1–P7, T1–T13)")
check(acct.VERIFIED_MODES == frozenset({acct.ONE_WAY, acct.HEDGE}), "account_bitunix.VERIFIED_MODES follows the row")
acct.VERIFIED_MODES = frozenset()  # the gate itself, as an empty row would leave it
for label, fn in (("get_equity", lambda: acct.get_equity(ENV)),
                  ("place_market_order", lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.01))):
    del CALLS[:]
    try:
        fn()
        check(False, f"gate shut: {label} raises")
    except Exception as e:
        check(getattr(e, "code", None) == acct.UNVERIFIED and not [c for c in CALLS if c["headers"].get("sign")],
              f"gate shut: {label} refused, nothing signed", (e, CALLS))

acct.VERIFIED_MODES = frozenset({acct.ONE_WAY, acct.HEDGE})  # this process only

# ── signature ────────────────────────────────────────────────────────────────
doc_body = '{"uid":"2899","arr":[{"id":1,"name":"maple"},{"id":2,"name":"lily"}]}'
want = hashlib.sha256((hashlib.sha256(("123456" + "20241120123045" + "yourApiKey" + "id1uid200" + doc_body)
                                      .encode()).hexdigest() + "yourSecretKey").encode()).hexdigest()
check(acct.sign("yourSecretKey", "123456", "20241120123045", "yourApiKey", "id1uid200", doc_body) == want,
      "sign = SHA256(SHA256(nonce+timestamp+key+query+body) + secret) (docs' example inputs)")
check(acct.query_string({"uid": 200, "id": 1}) == "id1uid200" and
      acct.query_string({"includeSubAccounts": False, "symbol": "BTCUSDT"}) == "includeSubAccountsfalsesymbolBTCUSDT",
      "query string: sorted by key, key then value, booleans lower-case")
check(acct.body_string({"a": 1, "b": [1, 2]}) == '{"a":1,"b":[1,2]}', "body: compact JSON, no spaces")


def resign(c):
    """Recompute the signature from the request as it went out."""
    h = c["headers"]
    q = "".join(f"{k}{unquote(v)}" for k, v in sorted(parse_qsl(c["raw_query"])))
    return acct.sign(ENV["BITUNIX_SECRET_KEY"], h["nonce"], h["timestamp"], h["api-key"], q, c["raw_body"])


# ── account ──────────────────────────────────────────────────────────────────
MODE = {"m": "HEDGE"}
route("GET", "/api/v1/futures/account/position_mode", lambda p: ok({"positionMode": MODE["m"]}))
ACCOUNT_DOC = [{"marginCoin": "USDT", "available": "1000", "frozen": "0", "margin": "10", "transfer": "1000",
                "positionMode": "HEDGE", "crossUnrealizedPNL": "2", "isolationUnrealizedPNL": "0", "bonus": "5"}]
FUT = "/api/v1/futures/account"
route("GET", FUT, lambda p: ok(ACCOUNT_DOC))
route("GET", "/api/spot/v1/user/account", lambda p: ok([{"coin": "USDT", "balance": "20", "balanceLocked": "0"},
                                                        {"coin": "ETH", "balance": "0.5", "balanceLocked": "0.5"},
                                                        {"coin": "DEAD", "balance": "3", "balanceLocked": "0"}]))
route("GET", "/api/spot/v1/market/last_price", lambda p: ok("2000") if p["symbol"] == "ETHUSDT" else err(2, "no pair"))
del CALLS[:]
eq = acct.get_equity(ENV)
check(eq["equity"] == 1012.0 and eq["currency"] == "USDT",
      "equity = available + frozen + margin + cross + isolated uPnL (bonus left out)", eq)
check(eq["accounts"] == {"futures": 1012.0, "spot": 20.0} and not [c for c in CALLS if c["path"].endswith("last_price")],
      "accounts: futures + the spot wallet's stablecoins, no per-coin price call on an equity read", eq)
c = next(c for c in CALLS if c["path"] == FUT)
check(c["host"] == "fapi.bitunix.com" and c["query"] == {"marginCoin": "USDT"} and c["headers"]["sign"] == resign(c)
      and len(c["headers"]["nonce"]) == 32 and c["headers"]["api-key"] == ENV["BITUNIX_API_KEY"],
      "a signed GET: what is signed is what is sent (query, nonce, key)")
route("GET", FUT, lambda p: ok(ACCOUNT_DOC[0]))
check(acct.get_equity(ENV)["equity"] == 1012.0, "the SDK's object form of the account reply reads the same")
real_row, got = acct.account_row, []
for v in ("0", "12.5", "", None, "n/a"):
    acct.account_row = lambda env, v=v: {"available": "1", "frozen": "3", "margin": v}
    got.append(acct.position_margin(ENV))
acct.account_row = lambda env: {"available": "1"}
got.append(acct.position_margin(ENV))
acct.account_row = real_row
check(got == [0.0, 12.5, None, None, None, None], "position_margin: the margin field alone; blank or missing is not known, never 0", got)
h = acct.get_holdings(ENV)
check([(x["asset"], x["wallet"], x["usdt_value"]) for x in h] ==
      [("ETH", "spot", 2000.0), ("USDT", "futures", 1010.0), ("USDT", "spot", 20.0), ("DEAD", "spot", None)],
      "holdings: futures USDT + spot coins, an unpriceable coin listed with value None", h)

# ── errors ───────────────────────────────────────────────────────────────────
for code, kind in (("10004", "credential"), ("10007", "credential"), ("403", "credential"),
                   ("10005", "transient"), ("10006", "transient"), ("10011", "unknown")):
    route("GET", FUT, lambda p, code=code: err(int(code)))
    try:
        acct.account_row(ENV)
        check(False, f"{code} raises")
    except Exception as e:
        check(acct.classify(e) == kind, f"{code} is {kind.upper()}", acct.classify(e))
check(acct.classify(requests.exceptions.ConnectionError()) == "transient", "a connection error is TRANSIENT")
skew = {"n": 0}


def skewed(p):
    skew["n"] += 1
    return err(10011) if skew["n"] == 1 else ok(ACCOUNT_DOC)


route("GET", FUT, skewed)
check(acct.account_row(ENV)["available"] == "1000" and skew["n"] == 2,
      "10011 re-reads the clock off the Date header and retries once")
route("GET", FUT, lambda p: Resp({"code": 10007, "msg": f"bad sign for {ENV['BITUNIX_API_KEY']}"}))
try:
    acct.account_row(ENV)
except Exception as e:
    check(ENV["BITUNIX_API_KEY"] not in str(e) and "secret does not match" in str(e),
          "an error message never carries the key, and says what the code means")
route("GET", FUT, lambda p: ok(ACCOUNT_DOC))

# ── positions ────────────────────────────────────────────────────────────────
POS = "/api/v1/futures/position/get_pending_positions"
POS_DOC = {"positionId": "12345678", "symbol": "BTCUSDT", "qty": "0.5", "entryValue": "30000", "side": "LONG",
           "positionMode": "HEDGE", "marginMode": "ISOLATION", "leverage": 100, "fee": "0.1", "funding": "-0.2",
           "realizedPNL": "102.9", "margin": "300", "unrealizedPNL": "1.5", "liqPrice": "22209",
           "marginRate": "0.01", "avgOpenPrice": "60000", "ctime": 1691382137448, "mtime": 1691382137448}
LEGS = {"rows": [POS_DOC]}


def positions(p):
    rows = [r for r in LEGS["rows"] if not p.get("symbol") or r["symbol"] == p["symbol"]]
    return ok(rows)


route("GET", POS, positions)
TICKERS = [{"symbol": "BTCUSDT", "markPrice": "60010", "lastPrice": "60011", "open": "1", "last": "1",
            "quoteVol": "0", "baseVol": "0", "high": "1", "low": "1"},
           {"symbol": "ETHUSDT", "markPrice": "2000", "lastPrice": "2001", "open": "1", "last": "1",
            "quoteVol": "0", "baseVol": "0", "high": "1", "low": "1"}]
route("GET", "/api/v1/futures/market/tickers", lambda p: ok(TICKERS))
OWN_UID = "545613171"
route("GET", "/api/spot/v1/user/info", lambda p: Resp({"code": "0", "msg": "result.success", "data": {"uid": int(OWN_UID)},
                                                       "success": True}))
# a live main-account key's own position row (Wei's run, 2026-11-29): subAccountId = its own uid
LIVE_ROW = {"positionId": "5544198495029867633", "symbol": "BTCUSDT", "qty": "0.0002", "entryValue": "11.86736",
            "side": "BUY", "positionMode": "HEDGE", "marginMode": "CROSS", "leverage": 50, "fee": "0.007",
            "funding": "0", "realizedPNL": "0", "margin": "0.2373", "unrealizedPNL": "0.001", "liqPrice": "0",
            "marginRate": "0", "avgOpenPrice": "59336.8", "ctime": 1795921048557, "mtime": 1795921049000,
            "subAccountId": OWN_UID}
LEGS["rows"] = [LIVE_ROW]
lp = acct.get_positions(ENV)
check([(p["symbol"], p["side"], p["size"], p["leverage"]) for p in lp] == [("BTCUSDT", "long", 0.0002, 50.0)],
      "the main account's own row (subAccountId = its uid, side BUY — both measured) is read as a long", lp)
for raw_side, want in (("BUY", "long"), ("SELL", "short"), ("Long", "long"), ("short", "short")):
    check(acct.position_side({"side": raw_side}) == want, f"position side {raw_side!r} → {want}")
for bad in ("OPEN", "", None):
    try:
        acct.position_side({"side": bad, "symbol": "BTCUSDT"})
        check(False, f"position side {bad!r} raises")
    except acct.BitunixError:
        check(True, f"position side {bad!r} raises (never guessed)")
LEGS["rows"] = [LIVE_ROW, {**LIVE_ROW, "positionId": "S77", "side": "SELL", "qty": "0.0003"}]
check(order._leg(ENV, "BTCUSDT", "long")[0] == "5544198495029867633" and order._leg(ENV, "BTCUSDT", "short")[0] == "S77",
      "a hedge close finds its leg's positionId on a BUY / SELL row (the live shape)")
LEGS["rows"] = [POS_DOC, {**POS_DOC, "positionId": "999", "symbol": "ETHUSDT", "subAccountId": 4242}]
try:
    acct.get_positions(ENV)
    check(False, "a row of another account raises")
except acct.BitunixError as e:
    check("4242" in str(e), "a row naming another account's id raises — never dropped (dropping once read a live leg as flat)")
LEGS["rows"] = [POS_DOC]
del CALLS[:]
ps = acct.get_positions(ENV)
check(ps == [{"symbol": "BTCUSDT", "side": "long", "size": 0.5, "mark_price": 60010.0, "entry_price": 60000.0,
              "unrealized_pnl": 1.5, "margin": 300.0, "leverage": 100.0}],
      "positions: base qty, canonical symbol, the ticker's mark", ps)
check(next(c for c in CALLS if c["path"] == POS)["query"].get("includeSubAccounts") == "false",
      "positions are asked for without sub-accounts")
TICKERS_NO_BTC = [TICKERS[1]]
route("GET", "/api/v1/futures/market/tickers", lambda p: ok(TICKERS_NO_BTC))
try:
    acct.get_positions(ENV)
    check(False, "a position with no mark raises")
except Exception:
    check(True, "a non-zero position with no mark price raises (never read as flat)")
route("GET", "/api/v1/futures/market/tickers", lambda p: ok(TICKERS))
route("GET", POS, lambda p: ok(None))
try:
    acct.get_positions(ENV)
    check(False, "a positions reply with no data raises")
except Exception:
    check(True, "a positions reply with no data raises (never read as flat)")
route("GET", POS, positions)

# ── rules ────────────────────────────────────────────────────────────────────
PAIR = {"symbol": "BTCUSDT", "base": "BTC", "quote": "USDT", "minTradeVolume": "0.0001", "minBuyPriceOffset": "-0.95",
        "maxSellPriceOffset": "100", "maxLimitOrderVolume": "100000", "maxMarketOrderVolume": "50000",
        "basePrecision": 4, "quotePrecision": 1, "minLeverage": 1, "maxLeverage": 125, "defaultLeverage": 20,
        "defaultMarginMode": 1, "priceProtectScope": "0.02", "symbolStatus": "OPEN", "isApiSupported": True,
        "maxFundingRate": "0.3", "minFundingRate": "-0.3"}
PAIRS = {"BTCUSDT": PAIR}
route("GET", "/api/v1/futures/market/trading_pairs", lambda p: ok([PAIRS[p["symbols"]]] if p["symbols"] in PAIRS else []))
r = order.get_contract_rules(ENV, "BTCUSDT")
check(r == {"step": "0.0001", "min_qty": 0.0001, "min_notional": 0.0, "contract_value": 1.0, "tick": "0.1",
           "max_market_qty": 50000.0, "max_limit_qty": 100000.0, "price_protect": 0.02},
      "rules: step and tick from the precisions, min in base coin, the per-order maxima and the price band", r)
check(order.format_qty(ENV, "BTCUSDT", 0.12349) == "0.1234", "format_qty floors to the step")
try:
    order.format_qty(ENV, "BTCUSDT", 0.00009)
    check(False, "below the minimum raises")
except ValueError as e:
    check("below_min_size" in str(e), "below minTradeVolume raises with the below-min token")
for label, patch in (("isApiSupported false", {"isApiSupported": False}),
                     ("symbolStatus CANCEL_ONLY", {"symbolStatus": "CANCEL_ONLY"})):
    PAIRS["XUSDT"] = {**PAIR, "symbol": "XUSDT", **patch}
    try:
        order.get_contract_rules(ENV, "XUSDT")
        check(False, f"{label} refused")
    except Exception as e:
        check("symbol_unavailable" in str(e), f"{label}: symbol_unavailable")
    order._rules_cache.pop("XUSDT", None)
check(order.venue_symbol("btc-usdt") == "BTCUSDT" and libdata.normalize_symbol("BTCUSDT") == "BTCUSDT",
      "symbols: Bitunix's name is the canonical one, lib.data.normalize_symbol leaves it")

# ── THE SIDE TABLE ───────────────────────────────────────────────────────────
PLACE = "/api/v1/futures/trade/place_order"
DETAIL = "/api/v1/futures/trade/get_order_detail"
ORDERS = {}
placed_n = {"n": 0}


def place(p):
    placed_n["n"] += 1
    oid = f"o{placed_n['n']}"
    ORDERS[oid] = {"orderId": oid, "clientId": p.get("clientId"), "symbol": p["symbol"], "qty": p["qty"],
                   "tradeQty": p["qty"], "status": "FILLED", "fee": "0.03", "avgPrice": "60000",
                   "reduceOnly": bool(p.get("reduceOnly")), "side": p["side"]}
    return ok({"orderId": oid, "clientId": p.get("clientId")})


def detail(p):
    if p.get("orderId") in ORDERS:
        return ok(ORDERS[p["orderId"]])
    hit = [o for o in ORDERS.values() if p.get("clientId") and o["clientId"] == p.get("clientId")]
    return ok(hit[0]) if hit else err(20007, "Order not found")


route("POST", PLACE, place)
route("GET", DETAIL, detail)
LONG = {**POS_DOC, "positionId": "L1", "qty": "0.5", "side": "LONG"}
SHORT = {**POS_DOC, "positionId": "S1", "qty": "0.3", "side": "SHORT"}
LEGS["rows"] = [LONG, SHORT]


def last_body():
    return posts(PLACE)[-1]["body"]


def side_fields(b):
    return {k: b[k] for k in ("side", "tradeSide", "positionId", "reduceOnly", "qty") if k in b}


del CALLS[:]
order.place_market_order(ENV, "BTCUSDT", "long", 0.01)
check(side_fields(last_body()) == {"side": "BUY", "tradeSide": "OPEN", "qty": "0.01"}, "hedge open long: BUY + OPEN",
      side_fields(last_body()))
order.place_market_order(ENV, "BTCUSDT", "short", 0.01)
check(side_fields(last_body()) == {"side": "SELL", "tradeSide": "OPEN", "qty": "0.01"}, "hedge open short: SELL + OPEN")
order.close_position_partial(ENV, "BTCUSDT", "long", 0.2)
check(side_fields(last_body()) == {"side": "BUY", "tradeSide": "CLOSE", "positionId": "L1", "qty": "0.2"},
      "hedge close long: BUY + CLOSE + the LONG leg's positionId", side_fields(last_body()))
order.close_position_partial(ENV, "BTCUSDT", "short", 5)
check(side_fields(last_body()) == {"side": "SELL", "tradeSide": "CLOSE", "positionId": "S1", "qty": "0.3"},
      "hedge close short: SELL + CLOSE + the SHORT leg's positionId, capped at the leg's 0.3",
      side_fields(last_body()))
check(all(c["headers"]["sign"] == resign(c) and c["raw_body"] == acct.body_string(c["body"]) for c in posts(PLACE)),
      "a signed POST: the body signed is the body sent, compact")
LEGS["rows"] = [SHORT]
del CALLS[:]
check(order.close_position_partial(ENV, "BTCUSDT", "long", 0.2) is False and not posts(),
      "hedge close of a leg that is not there: False, nothing sent")
LEGS["rows"] = [LONG, {**LONG, "positionId": "L2"}]
try:
    order.close_position_partial(ENV, "BTCUSDT", "long", 0.1)
    check(False, "two rows for one leg refused")
except Exception as e:
    check("refusing to pick" in str(e) and not posts(), "two positions on one leg: refused, nothing sent")
MODE["m"] = "ONE_WAY"
LEGS["rows"] = [{**LONG, "positionMode": "ONE_WAY"}]
order.close_position_partial(ENV, "BTCUSDT", "long", 0.2)
check(side_fields(last_body()) == {"side": "SELL", "reduceOnly": True, "qty": "0.2"},
      "one-way close long: SELL + reduceOnly, no tradeSide / positionId", side_fields(last_body()))
order.place_market_order(ENV, "BTCUSDT", "short", 0.02)
check(side_fields(last_body()) == {"side": "SELL", "qty": "0.02"}, "one-way open short: SELL, nothing else")
LEGS["rows"] = [{**SHORT, "positionMode": "ONE_WAY"}]
order.close_position_partial(ENV, "BTCUSDT", "short", 0.1)
check(side_fields(last_body()) == {"side": "BUY", "reduceOnly": True, "qty": "0.1"}, "one-way close short: BUY + reduceOnly")
check(order.get_position_mode(ENV) == "oneway", "get_position_mode: 'oneway' (venue_wiring's spelling)")
for b, want in (({"tradeSide": "CLOSE"}, "reduce"), ({"reduceOnly": True}, "reduce"), ({"tradeSide": "OPEN"}, "entry"),
                ({}, "entry")):
    check(order._order_intent("POST", PLACE, b) == want, f"guard intent of {b or 'a bare order'}: {want}")

# the position-mode gate: only verified modes trade
acct.VERIFIED_MODES = frozenset({acct.ONE_WAY})
MODE["m"] = "HEDGE"
LEGS["rows"] = [LONG]
del CALLS[:]
try:
    order.place_market_order(ENV, "BTCUSDT", "long", 0.01)
    check(False, "an unverified position mode refuses orders")
except Exception as e:
    check(getattr(e, "code", None) == acct.UNVERIFIED and not posts(),
          "hedge not verified: the order is refused, nothing sent")
for label, fn in (("get_equity", lambda: acct.get_equity(ENV)), ("get_positions", lambda: acct.get_positions(ENV))):
    try:
        fn()
        check(False, f"hedge not verified: {label} refused")
    except Exception as e:
        check(getattr(e, "code", None) == acct.UNVERIFIED and acct.classify(e) == "unknown" and "雙向持倉" in str(e)
              and "單向持倉" in str(e), f"hedge not verified: {label} refused on the read (UNKNOWN, says which mode)")
TPSL_ROUTE_HITS = []
route("GET", "/api/v1/futures/tpsl/get_pending_orders", lambda p: TPSL_ROUTE_HITS.append(1) or ok([]))
del CALLS[:]
try:
    order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=1)
    check(False, "hedge not verified: TP/SL refused")
except order.ProtectionFailed:
    check(not posts() and not TPSL_ROUTE_HITS, "hedge not verified: TP/SL refused before any TP/SL call")
check(order.sweep_orphan_stops(ENV) == [] and not TPSL_ROUTE_HITS and not posts(),
      "hedge not verified: the orphan sweep reads and cancels nothing")
acct.VERIFIED_MODES = frozenset({acct.ONE_WAY, acct.HEDGE})

# minTradeVolume binds entries only; the per-order maximum
PAIRS["ETHUSDT"] = {**PAIR, "symbol": "ETHUSDT", "minTradeVolume": "0.001", "maxMarketOrderVolume": "2",
                    "maxLimitOrderVolume": "3"}
LEGS["rows"] = [{**LONG, "symbol": "ETHUSDT", "positionId": "E1", "qty": "0.0005"}]
del CALLS[:]
check(order.place_market_order(ENV, "ETHUSDT", "long", 0.0005) is False and not posts(),
      "an entry under minTradeVolume: False, nothing sent")
order.close_position_partial(ENV, "ETHUSDT", "long", 0.0005)
check(side_fields(last_body()) == {"side": "BUY", "tradeSide": "CLOSE", "positionId": "E1", "qty": "0.0005"},
      "a close under minTradeVolume still goes out (it is the minimum OPENING amount)", side_fields(last_body()))
del CALLS[:]
try:
    order.place_market_order(ENV, "ETHUSDT", "long", 2.5)
    check(False, "an entry over maxMarketOrderVolume raises")
except Exception as e:
    check("largest order" in str(e) and not posts(), "an entry over maxMarketOrderVolume: refused, nothing sent")
LEGS["rows"] = [{**LONG, "symbol": "ETHUSDT", "positionId": "E1", "qty": "5"}]
order.close_position_partial(ENV, "ETHUSDT", "long", 5)
check(last_body()["qty"] == "2", "a close over maxMarketOrderVolume goes out at the maximum")
LEGS["rows"] = [LONG]

# ── fills ────────────────────────────────────────────────────────────────────
TRADES = "/api/v1/futures/trade/get_history_trades"
res = order.place_market_order(ENV, "BTCUSDT", "long", 0.01)
check(res == {"avg_price": 60000.0, "executed_qty": 0.01, "commission": 0.03, "order_id": res["order_id"]},
      "market order: what Bitunix reports (avgPrice, tradeQty, fee)", res)


def place_no_avg(p):
    out = place(p)
    o = ORDERS[f"o{placed_n['n']}"]
    o.pop("avgPrice")
    o.pop("fee")
    return out


route("POST", PLACE, place_no_avg)
route("GET", TRADES, lambda p: ok({"tradeList": [
    {"tradeId": "1", "orderId": p["orderId"], "qty": "0.004", "price": "60000", "fee": "0.01"},
    {"tradeId": "2", "orderId": p["orderId"], "qty": "0.006", "price": "60100", "fee": "0.02"}], "total": 2}))
res = order.place_market_order(ENV, "BTCUSDT", "long", 0.01)
check(abs(res["avg_price"] - 60060.0) < 1e-6 and abs(res["commission"] - 0.03) < 1e-9,
      "no avgPrice on the order (docs' examples): price and fee from its trade rows", res)
route("POST", PLACE, place)

# a dropped POST is looked up by clientId, never resent
drop = {"n": 0}


def dropped(p):
    drop["n"] += 1
    place(p)
    return requests.exceptions.ReadTimeout("read timed out")


route("POST", PLACE, dropped)
res = order.place_market_order(ENV, "BTCUSDT", "long", 0.01, client_order_id="rc1")
check(drop["n"] == 1 and res["executed_qty"] == 0.01, "a POST whose answer was lost is found by its clientId, sent once")
route("POST", PLACE, lambda p: (drop.__setitem__("n", drop["n"] + 1), requests.exceptions.ReadTimeout("t"))[1])
drop["n"] = 0
try:
    order.place_market_order(ENV, "BTCUSDT", "long", 0.01, client_order_id="rc2")
    check(False, "an unfound dropped POST raises")
except order.OrderNotConfirmed as e:
    check(drop["n"] == 1 and e.parkable() and e.client_order_id == "rc2" and e.venue_symbol == "BTCUSDT",
          "not found: OrderNotConfirmed, parkable, the POST sent once")
# a refused POST is resent only after its clientId is looked up, and under a NEW clientId: Bitunix
# fills a reused clientId again (measured T2 2026-11-29)
first = {"n": 0}
SENT_CIDS = []


def limited_once(p):
    SENT_CIDS.append(p["clientId"])
    first["n"] += 1
    return err(10005, "Too many requests") if first["n"] == 1 else place(p)


route("POST", PLACE, limited_once)
res = order.place_market_order(ENV, "BTCUSDT", "long", 0.01, client_order_id="rcR1")
check(len(SENT_CIDS) == 2 and SENT_CIDS[0] == "rcR1" and SENT_CIDS[1] != "rcR1" and res["executed_qty"] == 0.01,
      "a rate-limited order POST is resent under a new clientId, after looking the first one up", SENT_CIDS)
del SENT_CIDS[:]
first["n"] = 0
three = {"n": 0}


def limited_twice(p):
    SENT_CIDS.append(p["clientId"])
    three["n"] += 1
    return err(10005, "Too many requests") if three["n"] < 3 else place(p)


route("POST", PLACE, limited_twice)
res = order.place_market_order(ENV, "BTCUSDT", "long", 0.01)
check(len(SENT_CIDS) == 3 and len(set(SENT_CIDS)) == 3 and all(guard.OWN_CID_RE.fullmatch(c) for c in SENT_CIDS)
      and res["executed_qty"] == 0.01,
      "a resent Blave order keeps Blave's clientId form (rc + 18 digits), a new one each time: the orphan sweep "
      "still knows it", SENT_CIDS)
del SENT_CIDS[:]
first["n"] = 0


def limited_but_landed(p):
    SENT_CIDS.append(p["clientId"])
    first["n"] += 1
    if first["n"] == 1:
        place(p)  # Bitunix took it although it answered 10005
        return err(10005, "Too many requests")
    return place(p)


route("POST", PLACE, limited_but_landed)
res = order.place_market_order(ENV, "BTCUSDT", "long", 0.01, client_order_id="rcR2")
check(SENT_CIDS == ["rcR2"] and res["executed_qty"] == 0.01,
      "an order the lookup finds after a refusal is not sent again", SENT_CIDS)
# a POST refused twice whose FIRST clientId lands late: the second lookup asks every clientId used
SENT_CIDS.clear()
late = {"n": 0, "first": None}


def lands_late(p):
    SENT_CIDS.append(p["clientId"])
    late["n"] += 1
    if late["n"] == 1:
        late["first"] = p
    elif late["n"] == 2:
        place(late["first"])  # the first one shows up only now
    return err(10005, "Too many requests")


route("POST", PLACE, lands_late)
try:
    res = order.place_market_order(ENV, "BTCUSDT", "long", 0.01, client_order_id="rcLate")
except Exception as e:
    res = {"error": str(e)}
check(len(SENT_CIDS) == 2 and res.get("executed_qty") == 0.01,
      "before a third send every clientId already used is looked up — the late first order is found, nothing more sent",
      SENT_CIDS)
# 10009 on an order: looked up and parked, never resent
busy_n = {"n": 0}
route("POST", PLACE, lambda p: (busy_n.__setitem__("n", busy_n["n"] + 1), err(10009, "Another order operation"))[1])
try:
    order.place_market_order(ENV, "BTCUSDT", "long", 0.01, client_order_id="rcBusy")
    check(False, "10009 raises")
except order.OrderNotConfirmed as e:
    check(busy_n["n"] == 1 and e.parkable(), "10009 on an order POST: looked up, parked, sent once")
except Exception as e:
    check(False, "10009 on an order POST: looked up, parked, sent once", (busy_n, e))
route("POST", PLACE, lambda p: err(30042, "Client ID duplicate"))
res = order.place_market_order(ENV, "BTCUSDT", "long", 0.01, client_order_id="rc1")
check(res["order_id"] == next(o for o in ORDERS.values() if o["clientId"] == "rc1")["orderId"],
      "30042 (duplicate clientId) resolves to the order that id names")
route("POST", PLACE, place)

# HALT freeze
guard.trip_halt("test", "user")
del CALLS[:]
for label, fn in (("an entry", lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.01)),
                  ("a bare close", lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.01))):
    try:
        fn()
        check(False, f"HALT refuses {label}")
    except guard.Halted:
        check(not posts(), f"HALT refuses {label} before the transport")
with guard.halt_close_pass("BTCUSDT", "test"):
    order.close_position_partial(ENV, "BTCUSDT", "long", 0.01)
check(bool(posts(PLACE)), "HALT lets the user's explicit close (halt_close_pass) through")
guard.clear_halt("test")

# ── best bid / ask from the depth ────────────────────────────────────────────
DEPTH = {"b": {"asks": [[0.1001, 0.1], [0.1002, 10]], "bids": [[0.1, 1], [0.0999, 10.23]]}}
route("GET", "/api/v1/futures/market/depth", lambda p: ok(DEPTH["b"]))
del CALLS[:]
bbo = order.get_bbo(ENV, "BTCUSDT")
check(bbo == {"bid": 0.1, "ask": 0.1001} and not [c for c in CALLS if c["path"].endswith("/tickers")],
      "get_bbo: the depth's top (docs' numbers), the ticker never read", bbo)
DEPTH["b"] = {"asks": [["60100.5", "2.5"], ["60101", "1"]], "bids": [["60100", "3"], ["60099.5", "4"]]}
check(order.get_bbo(ENV, "BTCUSDT") == {"bid": 60100.0, "ask": 60100.5}, "get_bbo: string levels (ccxt fixture) too")
DEPTH["b"] = {"asks": [], "bids": [["60100", "3"]]}
try:
    order.get_bbo(ENV, "BTCUSDT")
    check(False, "an empty side raises")
except Exception:
    check(True, "an empty book side raises — mark or last is never a stand-in")
check(order.get_mark_price(ENV, "BTCUSDT") == 60010.0, "mark price = the ticker's markPrice")

# ── limit layer ──────────────────────────────────────────────────────────────
MODE["m"] = "HEDGE"
LEGS["rows"] = [LONG]


def place_resting(p, end="NEW"):
    out = place(p)
    o = ORDERS[f"o{placed_n['n']}"]
    o.update({"status": end, "tradeQty": "0"})
    return out


route("POST", PLACE, place_resting)
lo = order.place_limit_order(ENV, "BTCUSDT", "long", 0.01, 59999.97, post_only=True, client_order_id="rcL1")
b = last_body()
check(lo["status"] == "open" and b["effect"] == "POST_ONLY" and b["orderType"] == "LIMIT" and b["price"] == "59999.9",
      "post-only limit: effect POST_ONLY, a buy's price rounded down to the tick", (lo, b))
route("POST", PLACE, lambda p: place_resting(p, "CANCELED"))
check(order.place_limit_order(ENV, "BTCUSDT", "long", 0.01, 60200, post_only=True)["status"] == "post_only_rejected",
      "a post-only Bitunix cancelled at once with nothing filled is post_only_rejected")
CANCEL = "/api/v1/futures/trade/cancel_orders"
route("POST", CANCEL, lambda p: ok({"successList": [{"orderId": p["orderList"][0].get("orderId")}], "failureList": []}))
ORDERS[lo["order_id"]]["status"] = "CANCELED"
check(order.cancel_order(ENV, "BTCUSDT", lo["order_id"])["status"] == "canceled",
      "cancel: read back CANCELED → canceled")
ORDERS[lo["order_id"]].update({"status": "FILLED", "tradeQty": "0.01"})
check(order.cancel_order(ENV, "BTCUSDT", lo["order_id"])["status"] == "order_finished",
      "cancel of a filled order: order_finished")
PENDING_ROWS = []
route("GET", "/api/v1/futures/trade/get_pending_orders", lambda p: ok({"orderList": list(PENDING_ROWS), "total": 0}))
# measured R9 2026-11-29: cancelling an order that never existed answers code 0, its id in successList
check(order.cancel_order(ENV, "BTCUSDT", "nope")["status"] == "order_not_found",
      "cancel of an unknown order (Bitunix still says success): not in the detail nor the open orders → order_not_found")
PENDING_ROWS.append({"orderId": "lagging", "clientId": "rcLag", "symbol": "BTCUSDT", "status": "NEW"})
check(order.cancel_order(ENV, "BTCUSDT", "lagging")["status"] == "cancel_accepted",
      "the detail does not know it yet but it rests in the open orders → cancel_accepted, never 'gone'")
del PENDING_ROWS[:]
ORDERS[lo["order_id"]].update({"status": "NEW", "tradeQty": "0"})
check(order.cancel_order(ENV, "BTCUSDT", lo["order_id"])["status"] == "cancel_accepted",
      "cancel taken but the order still reads open: cancel_accepted (the caller confirms)")
route("GET", "/api/v1/futures/trade/get_pending_orders", lambda p: ok({"orderList": [
    {"orderId": "11111", "qty": "1", "tradeQty": "0", "price": "60000", "symbol": "BTCUSDT", "status": "NEW",
     "type": "LIMIT", "side": "BUY", "effect": "GTC", "reduceOnly": False, "clientId": "rc2611280000001"}], "total": 1}))
check(order.get_open_orders(ENV) == [{"order_id": "11111", "client_order_id": "rc2611280000001", "symbol": "BTCUSDT",
                                      "side": "BUY", "type": "LIMIT", "price": 60000.0, "reduce_only": False}],
      "get_open_orders carries order_id and client_order_id (the orphan sweep's fingerprint)")
del CALLS[:]
try:
    order.place_limit_order(ENV, "BTCUSDT", "long", 0.01, 60010 * 1.03)
    check(False, "a buy above the price band raises")
except Exception as e:
    check("price band" in str(e) and not posts(PLACE), "a limit buy above mark × (1 + priceProtectScope): refused, not sent")
lost = {"n": 0, "rest": False}


def lost_limit(p):
    lost["n"] += 1
    if lost["rest"]:
        RESTING.append({"orderId": "rest1", "clientId": p["clientId"], "symbol": p["symbol"], "status": "NEW"})
    return requests.exceptions.ReadTimeout("read timed out")


RESTING = []
route("GET", "/api/v1/futures/trade/get_pending_orders", lambda p: ok({"orderList": [
    r for r in RESTING if not p.get("clientId") or r["clientId"] == p["clientId"]], "total": len(RESTING)}))
route("POST", PLACE, lost_limit)
lost["rest"] = True
got = order.place_limit_order(ENV, "BTCUSDT", "long", 0.01, 59000, post_only=False, client_order_id="rcLost1")
check(got["order_id"] == "rest1" and lost["n"] == 1,
      "a limit POST whose answer was lost is found in the open orders by its clientId, sent once", got)
lost.update(n=0, rest=False)
try:
    order.place_limit_order(ENV, "BTCUSDT", "long", 0.01, 59000, client_order_id="rcLost2")
    check(False, "an unfound lost limit POST raises")
except order.OrderNotConfirmed as e:
    check(lost["n"] == 1 and e.parkable() and e.client_order_id == "rcLost2" and e.venue_symbol == "BTCUSDT",
          "not found: OrderNotConfirmed (the chase parks it, never posts over it), sent once")
route("POST", PLACE, place)

# ── position TP/SL ───────────────────────────────────────────────────────────
# The fake venue behaves as measured (P6 / P7, 2026-12-01): one TP/SL per position; a POST on a
# position that has one rewrites it in place (same id, orderId null, the price not sent cleared, the
# listed quantity unchanged); a stop on the wrong side of the mark is refused (30023 / 30022) and the
# old one stands.
TPSL = {"rows": []}
VENUE_TPSL = {"next": 1, "fault": None, "after": None}
route("GET", "/api/v1/futures/tpsl/get_pending_orders", lambda p: ok([dict(r) for r in TPSL["rows"]]))


def tpsl_cancel(p):
    if not any(r["id"] == p["orderId"] for r in TPSL["rows"]):
        return err(20007, "Order not found. It may have been filled or canceled")
    TPSL["rows"] = [r for r in TPSL["rows"] if r["id"] != p["orderId"]]
    return ok({"orderId": p["orderId"], "clientId": None})


def tpsl_place(p):
    if VENUE_TPSL["fault"]:
        out = VENUE_TPSL["fault"](p)
        if out is not None:
            return out
    leg = next(r for r in LEGS["rows"] if r["positionId"] == p["positionId"])
    long_ = acct.position_side(leg) == "long"
    if p.get("slPrice") and (float(p["slPrice"]) > 60010) == long_:
        return err(30023 if long_ else 30022, "Trigger price for SL should be on the other side of mark price")
    on = [r for r in TPSL["rows"] if r["positionId"] == p["positionId"]]
    if on:
        on[0].update({"slPrice": p.get("slPrice"), "tpPrice": p.get("tpPrice")})
        res = ok({"orderId": None, "clientId": None})
    else:
        oid = f"T{VENUE_TPSL['next']}"
        VENUE_TPSL["next"] += 1
        TPSL["rows"].append({"id": oid, "positionId": p["positionId"], "symbol": p["symbol"],
                             "slPrice": p.get("slPrice"), "tpPrice": p.get("tpPrice"),
                             "slQty": leg["qty"], "tpQty": leg["qty"]})
        res = ok({"orderId": oid, "clientId": None})
    if VENUE_TPSL["after"]:
        VENUE_TPSL["after"]()
    return res


route("POST", "/api/v1/futures/tpsl/cancel_order", tpsl_cancel)
route("POST", "/api/v1/futures/tpsl/position/place_order", tpsl_place)
TP_PLACE, TP_CANCEL = "/api/v1/futures/tpsl/position/place_order", "/api/v1/futures/tpsl/cancel_order"
order.TPSL_DIR = os.path.join(os.getcwd(), "state", "bitunix_tpsl")


LONG_X = {**LONG, "marginMode": "CROSS"}


def tpsl_reset(*legs):
    LEGS["rows"] = list(legs) or [LONG_X]
    TPSL["rows"] = []
    VENUE_TPSL.update(fault=None, after=None, next=1)
    import shutil
    shutil.rmtree(order.TPSL_DIR, ignore_errors=True)
    del CALLS[:]


def listed():
    return [(r["id"], r["slPrice"], r["tpPrice"], r["slQty"]) for r in TPSL["rows"]]


def place_fails(**kw):
    try:
        order.place_protective_orders(ENV, "BTCUSDT", "long", **kw)
    except order.ProtectionFailed as e:
        return str(e)
    return None


check(not hasattr(order, "resize_protective_orders") and not venue_traits.has("bitunix", "fixed_qty_stops"),
      "Bitunix is not re-sized: no fixed_qty_stops, no resize_protective_orders (it fires on the position of the moment)")
tpsl_reset()
prot = order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000.04, tp_price=65000.06)
b = posts(TP_PLACE)[-1]["body"]
check(prot == {"sl": {"algoId": "T1"}, "tp": {"algoId": "T1"}} and b["positionId"] == "L1"
      and b["slStopType"] == "MARK_PRICE" and b["tpStopType"] == "MARK_PRICE" and listed() == [("T1", "55000.1", "65000.1", "0.5")],
      "first TP/SL: one POST on the leg's positionId, both prices, both on the mark price", (prot, b, listed()))
del CALLS[:]
prot = order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=54000)
b = posts(TP_PLACE)[-1]["body"]
check(len(posts(TP_PLACE)) == 1 and not posts(TP_CANCEL) and b.get("tpPrice") == "65000.1"
      and listed() == [("T1", "54000", "65000.1", "0.5")] and prot == {"sl": {"algoId": "T1"}, "tp": {"algoId": "T1", "kept": True}},
      "only a new stop-loss: changed in place in one POST, nothing cancelled, the take-profit sent along and kept", (b, listed(), prot))
order.place_protective_orders(ENV, "BTCUSDT", "long", tp_price=66000)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=53000)
check(listed() == [("T1", "53000", "66000", "0.5")] and not posts(TP_CANCEL),
      "stop-loss only, take-profit only, stop-loss only: both stay, each at its last price", listed())
# a size change re-places nothing: the listed quantity is display only (P7)
LEGS["rows"] = [{**LONG_X, "qty": "0.9"}]
del CALLS[:]
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=53500)
check(not posts(TP_CANCEL) and listed() == [("T1", "53500", "66000", "0.5")],
      "after the position grew, a new price is set in place; its listed quantity is not a reason to re-place", listed())
check(not posts(TP_CANCEL) and "may be NAKED" not in str(place_fails(sl_price=53400)),
      "a quantity that stays at the placing size is not read as a failure")

# the user's own TP/SL on the position, or Blave's that the user changed in the app: nothing sent
for label, setup in (("set by the user", lambda: TPSL["rows"].append(
                         {"id": "U1", "positionId": "L1", "symbol": "BTCUSDT", "slPrice": "50000", "tpPrice": "70000",
                          "slQty": "0.5", "tpQty": "0.5"})),
                     ("Blave's, price changed in the app", lambda: (order.place_protective_orders(
                         ENV, "BTCUSDT", "long", sl_price=55000, tp_price=65000), TPSL["rows"][0].update(slPrice="51000"))),
                     ("Blave's, quantity changed in the app", lambda: (order.place_protective_orders(
                         ENV, "BTCUSDT", "long", sl_price=55000, tp_price=65000), TPSL["rows"][0].update(slQty="0.2")))):
    tpsl_reset()
    setup()
    before = listed()
    del CALLS[:]
    e = place_fails(sl_price=54000)
    check(e and not posts() and listed() == before and "Nothing was sent" in e and "still stands" in e,
          f"a TP/SL {label}: nothing sent, it stands as it was, the error says so", (e, listed()))
check("changed in the Bitunix app" in e and "record was lost" in e, "the error says Blave's was changed in the app", e)
del CALLS[:]
try:
    order.cancel_algo_order(ENV, "BTCUSDT", TPSL["rows"][0]["id"])
    check(False, "cancel_algo_order refuses one the user changed")
except acct.BitunixError:
    check(not posts(TP_CANCEL), "cancel_algo_order refuses one the user changed, nothing sent")
check(order.cancel_protective_orders(ENV, "BTCUSDT") == [] and not posts(TP_CANCEL) and len(TPSL["rows"]) == 1,
      "cancel_protective_orders leaves one the user changed")
tpsl_reset()
TPSL["rows"].append({"id": "U1", "positionId": "L1", "symbol": "BTCUSDT", "slPrice": "50000", "tpPrice": None,
                     "slQty": "0.5", "tpQty": None})
check(order.cancel_protective_orders(ENV, "BTCUSDT") == [] and not posts(TP_CANCEL),
      "cancel_protective_orders never cancels the user's own")
TPSL["rows"] = []
from lib import venue_wiring  # noqa: E402
venue_wiring.read_env = lambda *a, **k: ENV
before = venue_wiring.own_stops_standing("BTCUSDT", "long", "bitunix")
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, tp_price=65000)
check((before, venue_wiring.own_stops_standing("BTCUSDT", "long", "bitunix")) == (False, True), "own_stops_standing: Blave's TP/SL")
del CALLS[:]
check([r["status"] for r in order.cancel_protective_orders(ENV, "BTCUSDT")] == ["canceled"] and not TPSL["rows"],
      "cancel_protective_orders cancels Blave's")

# refusals and unknown outcomes
tpsl_reset()
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, tp_price=65000)
del CALLS[:]
e = place_fails(sl_price=60500)
check("30023" in e and "still stands" in e and "NAKED" not in e and listed() == [("T1", "55000", "65000", "0.5")]
      and len(posts(TP_PLACE)) == 1, "a stop on the wrong side of the mark: refused, the old one still stands and the error says so", e)
check(order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=54000)["sl"]["algoId"] == "T1",
      "after a refusal the TP/SL is still Blave's (the record went back)")
VENUE_TPSL["fault"] = lambda p: err(1, "A system error occurred.")
del CALLS[:]
e = place_fails(sl_price=53000)
check(e and len(posts(TP_PLACE)) == 1 and listed() == [("T1", "54000", "65000", "0.5")],
      "code 1 is not a refusal: an unknown outcome, sent once, the list read", e)
VENUE_TPSL["fault"] = None
TPSL["rows"][0].update(slPrice="53000")  # it had landed after all
check(order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=52000)["sl"]["algoId"] == "T1",
      "a code-1 POST that landed later is still Blave's (its prices were recorded as sent)")
VENUE_TPSL["fault"] = lambda p: (TPSL["rows"][0].update(slPrice=p.get("slPrice"), tpPrice=p.get("tpPrice")),
                                 requests.exceptions.ReadTimeout("read timed out"))[1]
del CALLS[:]
prot = order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=51000)
check(prot["sl"]["algoId"] == "T1" and len(posts(TP_PLACE)) == 1 and listed()[0][1] == "51000",
      "a timed-out POST that applied: read off the list, never sent again", (prot, listed()))
VENUE_TPSL["fault"] = lambda p: err(10009, "another operation in progress")
del CALLS[:]
place_fails(sl_price=50500)
check(len(posts(TP_PLACE)) == 1, "10009 on a TP/SL POST: not sent again")
VENUE_TPSL["fault"] = None
# HALT: nothing sent, the TP/SL as it was
guard.trip_halt("test", "user")
del CALLS[:]
e = place_fails(sl_price=50000)
guard.clear_halt("test")
check(e and not posts(TP_PLACE) and "still stands" in e, "HALT: nothing sent, the old TP/SL still stands", e)
# a read-back at other prices
VENUE_TPSL["after"] = lambda: TPSL["rows"][0].update(slPrice="1")
e = place_fails(sl_price=50000)
VENUE_TPSL["after"] = None
check(e and "reads SL 1" in e, "a read-back at other prices: ProtectionFailed", e)

# races between the read and the POST
tpsl_reset()
VENUE_TPSL["fault"] = lambda p: (TPSL["rows"].append({"id": "U9", "positionId": "L1", "symbol": "BTCUSDT",
                                                      "slPrice": "1", "tpPrice": None, "slQty": "0.5", "tpQty": None})
                                 if not TPSL["rows"] else None, None)[1]
e = place_fails(sl_price=55000, tp_price=65000)
VENUE_TPSL["fault"] = None
check(e and "rewrote that one" in e and not os.path.exists(order._record_path("L1")) and not posts(TP_CANCEL),
      "the user set one just before the first POST (orderId null on an empty position): reported, not taken as Blave's", e)
tpsl_reset()
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, tp_price=65000)
VENUE_TPSL["fault"] = lambda p: (TPSL["rows"].clear(), None)[1]
del CALLS[:]
e = place_fails(sl_price=54000)
VENUE_TPSL["fault"] = None
check(e and [c["body"]["orderId"] for c in posts(TP_CANCEL)] == ["T2"] and not TPSL["rows"],
      "Blave's removed just before a price change: the POST made a new one, that one (only) is taken back", (e, listed()))

# lock: another process placing keeps this one out
import subprocess  # noqa: E402
holder = subprocess.Popen([sys.executable, "-c", (
    "import sys,time,os; sys.path.insert(0, %r); os.chdir(%r)\n"
    "from lib import guard; os.makedirs(%r, exist_ok=True); fh=open(os.path.join(%r,'lock'),'a+')\n"
    "assert guard._try_lock(fh.fileno()); print('held', flush=True); time.sleep(5)")
    % (ROOT, os.getcwd(), order.TPSL_DIR, order.TPSL_DIR)], stdout=subprocess.PIPE, text=True)
holder.stdout.readline()
order.TPSL_LOCK_WAIT_S, wait_was = 0.5, order.TPSL_LOCK_WAIT_S
del CALLS[:]
e = place_fails(sl_price=54000)
holder.kill()
holder.wait()
order.TPSL_LOCK_WAIT_S = wait_was
check(e and "another process" in e and not posts(TP_PLACE), "another process placing: this one waits, then sends nothing", e)

# orphan sweep: only Blave's whose position is gone
tpsl_reset(LONG_X)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, tp_price=65000)
TPSL["rows"] += [{"id": "ghost", "positionId": "GONE", "symbol": "BTCUSDT", "slPrice": "1", "tpPrice": None,
                  "slQty": "1", "tpQty": None}]
order._write_record("GONE", {"id": "ghost", "sl": "1", "tp": None})
TPSL["rows"] += [{"id": "users-gone", "positionId": "GONE2", "symbol": "BTCUSDT", "slPrice": "1", "tpPrice": None,
                  "slQty": "1", "tpQty": None}]
swept = order.sweep_orphan_stops(ENV)
check(swept == ["ghost"] and {r["id"] for r in TPSL["rows"]} == {"T1", "users-gone"},
      "orphan sweep cancels only Blave's TP/SL whose position is gone", (swept, listed()))
check(order.cancel_algo_order(ENV, "BTCUSDT", "missing") == {"status": "order_not_found", "order_id": "missing"},
      "cancelling a TP/SL Bitunix no longer has (20007): order_not_found, no error")
route("GET", POS, lambda p: ok(None))
del CALLS[:]
check(order.sweep_orphan_stops(ENV) == [] and not posts(TP_CANCEL), "a positions reply with no data: the sweep cancels nothing")
route("GET", POS, positions)
TPSL["rows"] = [{"id": "sub", "positionId": "SUB1", "symbol": "BTCUSDT", "slPrice": "1", "subAccountId": 77}]
try:
    order.get_open_algo_orders(ENV)
    check(False, "a TP/SL of another account raises")
except acct.BitunixError:
    check(order.sweep_orphan_stops(ENV) == [] and not posts(TP_CANCEL),
          "a TP/SL naming another account raises, and the sweep then cancels nothing")
TPSL["rows"] = [{"id": "own", "positionId": "L1", "symbol": "BTCUSDT", "slPrice": "1", "subAccountId": OWN_UID}]
check([o["order_id"] for o in order.get_open_algo_orders(ENV)] == ["own"],
      "a TP/SL carrying this account's own uid is listed (same rule as the positions)")
tpsl_reset()
LEGS["rows"] = []
check("no long position" in str(place_fails(sl_price=1)), "no leg to protect: ProtectionFailed")
LEGS["rows"] = [LONG]

# an isolated position is protected like a cross one (the TP/SL is per position); the lib never
# touches the margin mode
tpsl_reset({**LONG, "marginMode": "ISOLATION"})
prot = order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, tp_price=65000)
check(prot["sl"]["algoId"] == "T1" and listed() == [("T1", "55000", "65000", "0.5")]
      and not [c for c in CALLS if "margin_mode" in c["path"] or "leverage" in c["path"]],
      "an isolated position: TP/SL placed like on cross, nothing sent to change the margin mode or leverage", listed())
# a refusal on an empty position leaves no record: the user's later order at the same prices stays theirs (N1)
tpsl_reset()
VENUE_TPSL["fault"] = lambda p: err(30023, "Trigger price for SL should be lower than mark price")
place_fails(sl_price=55000, tp_price=65000)
VENUE_TPSL["fault"] = None
check(not os.path.exists(order._record_path("L1")), "a refused first POST leaves no record behind")
TPSL["rows"].append({"id": "U5", "positionId": "L1", "symbol": "BTCUSDT", "slPrice": "55000", "tpPrice": "65000",
                     "slQty": "0.5", "tpQty": "0.5"})
del CALLS[:]
e = place_fails(sl_price=54000)
check(e and not posts(TP_PLACE) and listed() == [("U5", "55000", "65000", "0.5")],
      "the user's order at the very prices of that refused POST is theirs: nothing sent", e)
# an unreadable record raises everywhere: never read as "no record" (N1)
tpsl_reset()
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, tp_price=65000)
open(order._record_path("L1"), "w").write("{not json")
del CALLS[:]
e = place_fails(sl_price=54000)
check(e and not posts() and "Expecting" in e and "user" not in e.split("(")[1],
      "an unreadable record: nothing sent, the error is about the record, not about a user's order", e)
for label, fn in (("cancel_protective_orders", lambda: order.cancel_protective_orders(ENV, "BTCUSDT")),
                  ("cancel_algo_order", lambda: order.cancel_algo_order(ENV, "BTCUSDT", "T1"))):
    try:
        fn()
        check(False, f"{label} with an unreadable record raises")
    except ValueError:
        check(not posts(TP_CANCEL), f"{label} with an unreadable record raises, nothing cancelled")
tpsl_reset()

# ── flows ────────────────────────────────────────────────────────────────────
DEPOSITS = [
    {"id": "d1", "transactionHash": "0xaa", "coin": "USDT", "type": "deposit", "amount": "100", "status": "success",
     "ctime": 1764300000000},
    {"id": "d2", "transactionHash": None, "coin": "USDT", "type": "inside_transfer_in", "amount": "10",
     "status": "success", "ctime": 1764300000000},
    {"id": "d3", "transactionHash": "0xbb", "coin": "USDT", "type": "deposit", "amount": "5", "status": "pending",
     "ctime": 1764300000000}]
WITHDRAWS = [
    {"id": "w1", "type": "withdraw", "coin": "USDT", "amount": "19", "fee": "1", "feeCoin": "USDT", "status": "success",
     "ctime": 1764303600000, "transactionHash": "0xcc"},
    {"id": "w2", "type": "inside_transfer_out", "coin": "USDT", "amount": "7", "status": "success",
     "ctime": 1764303600000}]
route("POST", "/api/spot/v1/deposit/page", lambda p: ok(DEPOSITS))
route("POST", "/api/spot/v1/withdraw_transfer/page", lambda p: ok(WITHDRAWS))
acct.time.time = lambda: 1764400000.0
del CALLS[:]
fl = acct.get_flows(ENV, 1764200000)
check(fl == [{"ts": 1764300000, "direction": "in", "currency": "USDT", "amount": 100.0, "txid": "0xaa"},
             {"ts": 1764303600, "direction": "out", "currency": "USDT", "amount": 20.0, "txid": "0xcc"}],
      "flows: completed on-chain rows only (transfers to other users dropped), withdrawal + its fee", fl)
check({c["body"]["type"] for c in posts()} == {"deposit", "withdraw"} and all(c["host"] == "openapi.bitunix.com"
                                                                               for c in posts()),
      "flows ask the spot host for type deposit / withdraw")
route("GET", "/api/spot/v1/user/info", lambda p: Resp({"code": "0", "msg": "result.success", "data": {"uid": 681979174},
                                                       "success": True}))
check(acct.get_account_id(ENV) == "681979174", "account id = user/info uid (string code \"0\" is success)")

# ── parked order ─────────────────────────────────────────────────────────────
route("GET", "/api/v1/futures/trade/get_history_orders", lambda p: ok({"orderList": [
    {"orderId": "h1", "clientId": "rcP", "qty": "0.01", "tradeQty": "0.01", "status": "FILLED", "avgPrice": "61000",
     "symbol": "BTCUSDT"}], "total": 1}))
check(order.resolve_unknown_order(ENV, "BTCUSDT", client_order_id="rcP", parked_at=1764300000) == (0.01, 61000.0),
      "a parked order the detail endpoint no longer finds is read from history")
check(order.resolve_unknown_order(ENV, "BTCUSDT", client_order_id="rcQ", parked_at=1764300000) is None,
      "not in history either: still unknown (None), never released")

# ── K lines: paged back by endTime, holes asked for again ────────────────────
STEP = 3600_000
T0 = 1764288000000  # 2025-11-28 00:00 UTC
SERIES = {t: {"open": "1", "high": "2", "low": "0.5", "close": "1.5", "time": t, "quoteVol": "10", "baseVol": "7",
              "type": "LAST_PRICE"} for t in range(T0, T0 + 48 * STEP, STEP)}
SKIP_ONCE = {T0 + 30 * STEP}
NEVER = set()
KCALLS = []


def kline_get(url, params=None, timeout=None, **kw):
    KCALLS.append(dict(params))
    end, limit = int(params["endTime"]), int(params["limit"])
    rows = [SERIES[t] for t in sorted(SERIES, reverse=True) if t < end][:limit]
    if len(KCALLS) == 1:
        rows = [r for r in rows if r["time"] not in SKIP_ONCE]
    rows = [r for r in rows if r["time"] not in NEVER]
    return Resp({"code": 0, "data": rows, "msg": "Success"})


libdata._retry_get = kline_get
libdata._BITUNIX_PAGE = 20
df = libdata._fetch_bitunix_kline_raw("BTCUSDT", "1h", "2025-11-28", "2025-11-30")
check(len(df) == 48 and df.index[0].value // 1_000_000 == T0 and float(df["Volume"].iloc[0]) == 7.0,
      "48 hourly bars, volume = baseVol", (len(df), df.index[:2]))
check(all("startTime" not in p and p["interval"] == "1h" for p in KCALLS) and int(KCALLS[0]["endTime"]) == T0 + 48 * STEP
      and int(KCALLS[1]["endTime"]) == min(int(r["time"]) for r in [SERIES[t] for t in SERIES
                                                                     if T0 + 28 * STEP <= t < T0 + 48 * STEP]),
      "paged back from endTime (exclusive) with limit, never startTime", KCALLS[:3])
check(any(int(p["endTime"]) == T0 + 31 * STEP and int(p["limit"]) == 2 for p in KCALLS),
      "the bar Bitunix skipped is asked for once more (endTime = the bar after the hole)")
CACHED = []


def fake_cache(prefix, params, fn, start, end, **kw):
    df = fn(start, end)  # the real cache writes what this returns
    CACHED.append(len(df))
    return df


libdata._extend_cache_monthly = fake_cache
del KCALLS[:]
NEVER.add(T0 + 10 * STEP)
try:
    libdata.fetch_bitunix_kline("BTCUSDT", "1h", "2025-11-28", "2025-11-30")
    check(False, "a hole that stays raises")
except RuntimeError as e:
    check("1 bar(s) missing" in str(e) and "allow_gaps" in str(e) and CACHED == [],
          "a hole that stays after the re-ask raises before the cache writes anything", (e, CACHED))
del KCALLS[:]
got = libdata.fetch_bitunix_kline("BTCUSDT", "1h", "2025-11-28", "2025-11-30", allow_gaps=True)
check(len(got) == 47 and CACHED == [], "allow_gaps=True returns the series with its hole and never caches it")
NEVER.clear()
check(len(libdata.fetch_bitunix_kline("BTCUSDT", "1h", "2025-11-28", "2025-11-30")) == 48 and CACHED == [48],
      "once Bitunix has the bar, the strict call fills and caches the whole series")
route("GET", "/api/v1/futures/market/kline", lambda p: AssertionError("data.py uses _retry_get"))
try:
    libdata.fetch_bitunix_kline("BTCUSDT", "3min", "2025-11-28", "2025-11-30")
    check(False, "3min refused")
except ValueError:
    check(True, "an interval Bitunix does not have (3min) is refused")
check(venue_traits.get("bitunix", "native_kline") == "fetch_bitunix_kline" and hasattr(libdata, "fetch_bitunix_kline"),
      "venue_traits names the fetcher lib.data ships")

# ── order status words ───────────────────────────────────────────────────────
# measured T6 2026-11-29: a resting limit's detail answered status "NEW_"
check(order._norm({"orderId": "1", "status": "NEW_", "qty": "0.0001", "tradeQty": "0"})["status"] == "open",
      "status NEW_ (a live resting limit) reads as open")
for bad in ("NEW__", "PENDING", "PART_FILLED_"):
    try:
        order._norm({"orderId": "1", "status": bad, "qty": "1", "tradeQty": "0"})
        check(False, f"status {bad} raises")
    except acct.BitunixError:
        check(True, f"status {bad!r} still raises (only measured / documented words are read)")

# ── the real-account script's own safety (tests/live_bitunix_verify.py) ──────
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("live_bitunix_verify", os.path.join(ROOT, "tests", "live_bitunix_verify.py"))
live = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(live)
mark = lambda s: 60000.0  # noqa: E731
P = "/api/v1/futures/trade/place_order"
check(live.order_refusal(P, {"clientId": "bxv1", "qty": "0.0004", "symbol": "BTCUSDT"}, mark) is None,
      "live script: a prefixed order under the cap goes out")
check("over" in (live.order_refusal(P, {"clientId": "bxv1", "qty": "0.001", "symbol": "BTCUSDT"}, mark) or ""),
      "live script: 0.001 BTC ≈ 60 USDT is refused in the transport (raw T2 / T3 included)")
check("prefix" in (live.order_refusal(P, {"clientId": "rc1", "qty": "0.0001", "symbol": "BTCUSDT"}, mark) or ""),
      "live script: an order without the prefix is refused")
check(live.order_refusal("/api/v1/futures/trade/flash_close_position", {"positionId": "1"}, mark) is None,
      "live script: a flash close is not an order POST the cap reads")
check(live.t3_verdict(Decimal("0.01"), [("LONG", "0.01", "L1")]) is None
      and "SHORT" in live.t3_verdict(Decimal("0.01"), [("LONG", "0.01", "L1"), ("SHORT", "0.0001", "S1")])
      and "grew" in live.t3_verdict(Decimal("0.01"), [("LONG", "0.0201", "L1")]),
      "live script T3: a new SHORT leg or a bigger LONG both stop the run")
reads = {"n": 0}
flashed = []


def stuck_legs():
    reads["n"] += 1
    return [("LONG", "0.00005", "L9")]


left = live.flatten(stuck_legs, flashed.append, lambda: None)
check(left == [("LONG", "0.00005", "L9")] and len(flashed) == live.FLATTEN_TRIES and reads["n"] == live.FLATTEN_TRIES + 1,
      "live script cleanup: a leg that will not close stops after FLATTEN_TRIES rounds, re-read each time")
seq = iter([[("LONG", "1", "L1"), ("SHORT", "1", "S1")], [], []])
flashed.clear()
check(live.flatten(lambda: next(seq), flashed.append, lambda: None) == [] and flashed == ["L1", "S1"],
      "live script cleanup: every leg closed by its positionId (no side table)")
pauses = []
seq = iter([[], [("LONG", "0.01", "L7")], [], []])
flashed.clear()
check(live.flatten(lambda: next(seq), flashed.append, lambda: pauses.append(1)) == [] and flashed == ["L7"],
      "live script cleanup: a first empty read with the leg showing on the second is still closed")
seq = iter([[], [("LONG", "0.01", "L7")]])
check(live.settled_legs(lambda: next(seq), lambda: None) == [("LONG", "0.01", "L7")],
      "live script END: empty once then a leg → not flat (two reads apart must both be empty)")
seq = iter([[], []])
pauses.clear()
check(live.settled_legs(lambda: next(seq), lambda: pauses.append(1)) == [] and pauses == [1],
      "live script END: flat only after two empty reads with a pause between")
sent = []


class _Req:
    def __init__(self, method, url, body=None):
        self.method, self.url, self.body = method, url, json.dumps(body).encode() if body is not None else None


gs = live.make_guarded_send(lambda self, req, **kw: sent.append(req.url) or "sent", mark)
F = "https://fapi.bitunix.com"
for label, req, ok_ in (
        ("a prefixed small order", _Req("POST", F + P, {"clientId": "bxv1", "qty": "0.0001", "symbol": "BTCUSDT"}), True),
        ("an order over the cap", _Req("POST", F + P, {"clientId": "bxv1", "qty": "0.01", "symbol": "BTCUSDT"}), False),
        ("a leverage change", _Req("POST", F + "/api/v1/futures/account/change_leverage", {"leverage": 5}), False),
        ("a spot↔futures transfer", _Req("POST", "https://openapi.bitunix.com/api/spot/v1/funds_transfer", {}), False),
        ("a withdrawal", _Req("POST", "https://openapi.bitunix.com/api/spot/v1/withdraw", {}), False),
        ("a flash close", _Req("POST", F + "/api/v1/futures/trade/flash_close_position", {"positionId": "1"}), True),
        ("a deposit-history page", _Req("POST", "https://openapi.bitunix.com/api/spot/v1/deposit/page", {}), True),
        ("a GET", _Req("GET", F + "/api/v1/futures/account?marginCoin=USDT"), True),
        ("another host", _Req("GET", "https://api.binance.com/x"), False)):
    del sent[:]
    try:
        gs(None, req)
        passed = bool(sent)
    except RuntimeError:
        passed = False
    check(passed == ok_ and (ok_ or not sent),
          f"live script transport: {label} {'goes out' if ok_ else 'is refused before sending'}")
LIVE_BODY = {"code": 0, "data": [{"positionId": "5544198495029867633", "symbol": "BTCUSDT", "qty": "0.0002",
                                  "side": "BUY", "subAccountId": "545613171"}], "msg": "Success"}
check(live.raw_legs(LIVE_BODY) == [("BUY", "0.0002", "5544198495029867633")] and live.raw_legs(
      {"code": 0, "data": [], "msg": "Success"}) == [],
      "live script: raw legs straight off the reply, no subAccountId filter, the side left as Bitunix wrote it")
ODD = {"code": 0, "data": [{"positionId": "P1", "symbol": "BTCUSDT", "qty": "0.0001", "side": "WEIRD"}]}
seq = iter([live.raw_legs(ODD), [], []])
flashed.clear()
check(live.raw_legs(ODD) == [("WEIRD", "0.0001", "P1")]
      and live.flatten(lambda: next(seq), flashed.append, lambda: None) == [] and flashed == ["P1"],
      "live script cleanup: a leg with a side nobody knows is still flash-closed by its positionId")
check("unknown side" in (live.t3_verdict(Decimal("0.0001"), live.raw_legs(ODD)) or ""),
      "live script T3: a side the script cannot read stops the run (exit 4)")
check("unknown side" in (live.positions_disagree(live.raw_legs(ODD), [{"side": "long", "size": 0.0001}]) or ""),
      "live script T2 / T5: a side the script cannot read is a disagreement (exit 5)")
check(live.norm_side("BUY") == "LONG" and live.norm_side("sell") == "SHORT" and live.norm_side("Long") == "LONG"
      and live.norm_side("x") is None, "live script: its own side table (BUY / LONG, SELL / SHORT)")
check(live.plan_leverage({"leverage": 50, "longLeverage": 50, "shortLeverage": 20}) == 20.0
      and live.plan_leverage({"leverage": 10}) == 10 and live.plan_leverage({}) is None,
      "live script: the margin check uses the smaller of long / short leverage (measured 50 / 20)")
src = open(os.path.join(ROOT, "tests", "live_bitunix_verify.py"), encoding="utf-8").read()
_main = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "main")
_steps = [n for n in ast.walk(_main) if isinstance(n, ast.Try) and n.finalbody
          and "T1 open long" in ast.unparse(n.body)]
_crash = [h for t in _steps for h in t.handlers
          if isinstance(h.type, ast.Name) and h.type.id == "BaseException" and "CRASH" in ast.unparse(h)]
_fin = ast.unparse(_steps[0].finalbody) if _steps else ""
check(len(_steps) == 1 and _crash and "say('END'" in _fin and "say('EXIT'" in _fin and "flatten(" in _fin,
      "live script: the order steps sit in one try whose except BaseException writes CRASH and whose finally "
      "flattens and writes END and EXIT (a crash mid-run still cleans up)")
check(live.CRASH_CODE not in (0, 3, 4, 5), "live script: a crash has its own exit code")
check(live.pick_symbols("") == ["BTCUSDT", "ETHUSDT", "SOLUSDT"] and live.pick_symbols("ethusdt") == ["ETHUSDT"],
      "live script --symbol: one of the candidates, any case; none = all in order")
try:
    live.pick_symbols("DOGEUSDT")
    check(False, "--symbol outside the candidates exits")
except SystemExit:
    check(True, "live script --symbol: anything outside BTC / ETH / SOL is refused")
check(live.legs_match([], {}) is None and live.legs_match([("BUY", "0.003", "p")], {"LONG": 0.003}) is None
      and live.legs_match([("SELL", "0.003", "p")], {"SHORT": 0.003}) is None
      and live.legs_match([("BUY", "0.003", "p")], {}) is not None
      and live.legs_match([("SELL", "0.003", "p")], {"LONG": 0.003}) is not None
      and "unknown side" in (live.legs_match([("X", "1", "p")], {}) or ""),
      "live script T11: each step's raw legs against what it expects (flat, a short), unknown side fails")
check(live.tpsl_qty({"code": 0, "data": [{"tpQty": "0.0001", "slQty": "0.0001"}]}) == [("0.0001", "0.0001")]
      and live.tpsl_qty({"code": 0, "data": {"orderList": [{"tpQty": "0.0002", "slQty": None}]}}) == [("0.0002", None)],
      "live script T12: tpQty / slQty read off either TP/SL list shape")
state_b = {"reads": [[("SELL", "0.0001", "S1")], [], []], "flashed": [], "cancelled": 0}
left_b = live.between_steps(lambda: state_b["reads"].pop(0) if state_b["reads"] else [],
                            state_b["flashed"].append,
                            lambda: state_b.__setitem__("cancelled", state_b["cancelled"] + 1), lambda: None)
check(left_b == [] and state_b["flashed"] == ["S1"] and state_b["cancelled"] == 1,
      "live script between steps: the leftover short (T11's) is flash-closed and what rests cancelled")
stuck_b = live.between_steps(lambda: [("SELL", "0.0001", "S1")], lambda pid: None, lambda: None, lambda: None)
check(stuck_b == [("SELL", "0.0001", "S1")], "live script between steps: a leg that will not go is returned (stop 5)")
_tree_live = ast.parse(src)
_main_src = ast.unparse(next(n for n in _tree_live.body if isinstance(n, ast.FunctionDef) and n.name == "main"))
check(all(f"between('before {t}')" in _main_src for t in ("T5", "T6", "T9", "T11", "T12", "T7")),
      "live script: every step after the first starts from a flat, re-read account")
check(live.tpsl_follows([("0.0001", "0.0001")], [("BUY", "0.0001", "p")]) == "shrank"
      and live.tpsl_follows([("0.0002", "0.0002")], [("BUY", "0.0001", "p")]) == "stayed larger"
      and live.tpsl_follows([], [("BUY", "0.0001", "p")]) == "no TP/SL"
      and live.tpsl_follows([("0.0002", "0.0002")], []) == "flat",
      "live script T13: whether the TP/SL quantity followed a partial close is recorded, never triggered")
check("between('before T13')" in _main_src and "if want('T13')" in _main_src,
      "live script: T13 runs alone with --only and starts from a flat account")
check("T11" in src and "T12" in src and "pick_symbols(a.symbol)" in src and "if mode != acct.ONE_WAY" in src,
      "live script: T11 runs only on a one-way account, T12 everywhere, the symbol comes from --symbol")
check("position_side" not in src, "live script: never imports the lib's side reading (the lib is what it verifies)")
for bad in ({"code": 0, "data": None}, {"code": 10005, "msg": "x"}, None):
    try:
        live.raw_legs(bad)
        check(False, f"live script: {bad} cannot prove flat")
    except RuntimeError:
        check(True, f"live script: a positions reply {str(bad)[:30]} raises (cannot prove flat)")
check(live.positions_disagree(live.raw_legs(LIVE_BODY), []) is not None
      and live.positions_disagree(live.raw_legs(LIVE_BODY), [{"side": "long", "size": 0.0002}]) is None,
      "live script T2: raw 0.0002 LONG vs get_positions [] is a disagreement (the run that left a leg)")
check(live.margin_check(6.0, 50, 5.29) is None and live.margin_check(6.0, 2, 5.29) is not None
      and live.margin_check(6.0, None, 5.29) is not None,
      "live script: margin read at the account's actual leverage (50× fits 5.29 USDT, 2× does not, unread refuses)")
check(live.end_code({"legs": [], "open": [], "tpsl": [], "raw_all_symbols": [("LONG", "0.0002", "x")]}) == 5,
      "live script: END exits 5 when the unfiltered raw list still holds a leg")
EMPTY = {"code": 0, "data": [], "msg": "Success"}
check(live.not_bare(EMPTY, {"code": 0, "data": {"orderList": []}}, {"code": 0, "data": {"orderList": []}}) == {}
      and set(live.not_bare(EMPTY, {"code": 0, "data": {"orderList": []}},
                            {"code": 0, "data": {"orderList": [{"id": "t"}]}})) == {"tpsl"},
      "live script start: the TP/SL list read as a list or as {orderList} (the lib takes both)")
check(live.reject_code({"http": 200, "body": {"code": 30018, "msg": "x"}}) == "30018"
      and live.reject_code({"http": 200, "body": {"code": 0, "data": {}}}) is None
      and live.reject_code({"error": "timeout"}) == "timeout",
      "live script T3: a refusal's code is read off the raw reply (and written down)")
check(live.t4_verdict([]) is None and live.t4_verdict([("LONG", "0.0001", "L1")]) is not None,
      "live script T4: a leg left after the close stops the run (exit 4)")
check(live.not_bare(EMPTY, {"code": 0, "data": {"orderList": [], "total": 0}}, EMPTY) == {},
      "live script start: bare = the raw position, open-order and TP/SL lists all empty")
check(set(live.not_bare(LIVE_BODY, {"code": 0, "data": {"orderList": [{"orderId": "1"}]}},
                        {"code": 0, "data": [{"id": "t"}]})) == {"positions", "orders", "tpsl"},
      "live script start: a raw row in any list (the main account's own leg included) stops the run")
try:
    live.not_bare({"code": 10005}, EMPTY, EMPTY)
    check(False, "an unreadable list stops the run")
except RuntimeError:
    check(True, "live script start: an unreadable list is not 'bare'")
check(live.end_code({"legs": [], "open": [], "tpsl": []}) == 0
      and live.end_code({"legs": [], "open": [], "tpsl": [{"order_id": "x"}]}) == 5,
      "live script: an END that is not flat (a TP/SL left too) exits 5")
# ── close_symbol believes what still rests, not the cancel-all reply ─────────
from manager import close_symbol  # noqa: E402

_real_cancel_all = order.cancel_all_orders
order.cancel_all_orders = lambda env, sym: {"orders": {"successList": [{"orderId": "x"}]}, "orders_left": ["x"]}
try:
    close_symbol._cancel(order, ENV, "BTCUSDT", [], [])
    check(False, "close_symbol: orders left after cancel-all raises")
except RuntimeError as e:
    check("still open" in str(e), "close_symbol: orders still resting after cancel-all is an error, not a success")
order.cancel_all_orders = lambda env, sym: {"orders": {}, "orders_left": []}
check(close_symbol._cancel(order, ENV, "BTCUSDT", [], []) is True, "close_symbol: nothing left → cancelled")
order.cancel_all_orders = lambda env, sym: {"orders": {}, "orders_left": None}
try:
    close_symbol._cancel(order, ENV, "BTCUSDT", [], [])
    check(False, "close_symbol: an unread orders_left raises")
except RuntimeError as e:
    check("could not be read" in str(e), "close_symbol: orders_left None (read-back failed) is an error too")
order.cancel_all_orders = _real_cancel_all

# cancel_all_orders: TP/SL first, then the book, then the open orders read back (twice at most)
tpsl_reset()
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, tp_price=65000)
route("POST", "/api/v1/futures/trade/cancel_all_orders", lambda p: ok({"successList": [], "failureList": []}))
reads_ca = {"n": 0}


def pending_then_empty(p):
    reads_ca["n"] += 1
    return ok({"orderList": [{"orderId": "slow", "clientId": "c"}] if reads_ca["n"] == 1 else [], "total": 0})


route("GET", "/api/v1/futures/trade/get_pending_orders", pending_then_empty)
del CALLS[:]
ca = order.cancel_all_orders(ENV, "BTCUSDT")
paths = [c["path"] for c in posts()]
check(paths.index("/api/v1/futures/tpsl/cancel_order") < paths.index("/api/v1/futures/trade/cancel_all_orders"),
      "cancel_all_orders cancels the TP/SL before the book", paths)
check(ca["orders_left"] == [] and reads_ca["n"] == 2,
      "an order still listed on the first read-back is read again and found gone", (ca, reads_ca))
route("GET", "/api/v1/futures/trade/get_pending_orders", lambda p: err(10005, "Too many requests"))
check(order.cancel_all_orders(ENV, "BTCUSDT")["orders_left"] is None,
      "open orders unreadable after cancel-all: orders_left None (not [])")
route("GET", "/api/v1/futures/trade/get_pending_orders", lambda p: ok({"orderList": [{"orderId": "stuck"}], "total": 1}))
check(order.cancel_all_orders(ENV, "BTCUSDT")["orders_left"] == ["stuck"],
      "an order still resting after both read-backs is reported in orders_left")

# ── desktop: the same gate opens the app's bind ──────────────────────────────
import types  # noqa: E402

src = open(os.path.join(ROOT, "runtime", "local_daemon.py"), encoding="utf-8").read()
stmt = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Assign) and len(n.targets) == 1
            and ast.unparse(n.targets[0]) == "cl.LOCAL_OPEN_VENUES")


def open_list(modes):
    stub = types.SimpleNamespace(LOCAL_OPEN_VENUES=frozenset({"PAPER"}), venue_traits=types.SimpleNamespace(
        SINOPAC="sinopac", FUBON="fubon", verified_modes=lambda v: tuple(modes) if v == "bitunix" else (),
        readable=lambda v: False))
    exec(ast.get_source_segment(src, stmt), {"cl": stub})
    return stub.LOCAL_OPEN_VENUES


check("BITUNIX" not in open_list(()) and "BITUNIX" in open_list(("one_way",)),
      "runtime/local_daemon: an empty gate keeps BITUNIX off the desktop bind, one verified mode opens it")
cl_src = ast.parse(open(os.path.join(ROOT, "runtime", "command_listener.py"), encoding="utf-8").read())
checks = next(ast.literal_eval(n.value) for n in ast.walk(cl_src) if isinstance(n, ast.Assign)
              and len(n.targets) == 1 and ast.unparse(n.targets[0]) == "_LOCAL_KEY_CHECKS")
check(checks.get("BITUNIX") == ("BITUNIX_API_KEY", "BITUNIX_SECRET_KEY"),
      "runtime/command_listener: the desktop bind checks the BITUNIX_* pair with a signed read")

said = str(acct.error_of({"BITUNIX_API_KEY": "k"}, Resp({"code": 10003, "msg": "Token invalid"}), "/x"))
check("empty" not in said and "does not recognise" in said, "10003 answers a key that was sent: never called empty", said)

print("all passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
