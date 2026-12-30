"""
StockCoin order execution — USDT perpetual futures (crypto, US / KR stocks,
ETFs, commodities, pre-IPO), BlueHelix (BHEX) Broker OpenAPI white label.

Companion to lib/account_stockcoin.py. Credentials: STOCKCOIN_API_KEY /
STOCKCOIN_SECRET_KEY in .env. The key must be a FUTURES-type key
(account_type 3) — any other type answers -1005 NO_PERMISSION on every call.

LAYERS SHIPPED HERE: the reconciler's four fixed names, get_mark_price,
get_position_mode; the limit layer (place_limit_order / get_bbo / get_order /
cancel_order / get_open_orders); SL/TP as STOP orders (place_protective_orders /
open_position / cancel_protective_orders). Not here: spot (the venue has no
spot API).

Measured on a live key (tests/live_stockcoin_verify.py --probe-all): a
one-contract market open + close fills on 31 of the 36 listed contracts; the
other five (BTC, ETH, XRP, SAMSUNG, SKHYNIX) answer -1157 "not available for
api trading" and are refused with the symbol_unavailable token below. Which
contracts are open is the venue's call, so it is read off the reply, not a
list kept here.

No broker attribution: StockCoin has no broker / referral id (Wei 2026-10-14),
so no attribution field is sent.

StockCoin facts:
- symbols are {BASE}-PERP-USDT; the platform canonical is BASEUSDT
  (NVDAUSDT, BTCUSDT) — converted only inside this lib.
- size is CONTRACTS (张). The multiplier is not published by any endpoint
  (brokerInfo is closed); from public 24h volume vs turnover every listed
  symbol reads 0.0001 base per contract. get_contract_rules re-derives it from
  the public ticker and refuses the symbol when the table disagrees — a wrong
  multiplier is an N-times order.
- hedge mode only: the side carries open/close (BUY_OPEN / SELL_CLOSE = long
  leg, SELL_OPEN / BUY_CLOSE = short leg), so a reduce can never open the
  opposite leg.
- market order = orderType LIMIT + priceType MARKET + price "0".
- clientOrderId is mandatory; a reused one answers -1141 DUPLICATED_ORDER
  (whether that holds after the order is filled is not measured, so nothing
  relies on it). A market order POST that may have reached StockCoin is never
  sent again: it is looked up once by clientOrderId, else raises
  OrderNotConfirmed, which lib/unconfirmed parks and resolve_unknown_order
  looks up.
- signature = HMAC-SHA256 over the alphabetically sorted query string followed
  directly (no separator) by the sorted form body; POST bodies are form-data.
  Measured: a wrong secret answers -1022, a wrong key -1002.
- errors are HTTP 400 + {"code": <negative>, "msg"} — an unauthorized key is
  400 / -1002, not 401.
- limit layer, measured (live T7): post-only = timeInForce LIMIT_MAKER (the
  doc lists GTC / IOC / FOK only); a LIMIT_MAKER that would cross answers -1158
  "create limit maker order failed". No tick size is published: too many price
  decimals answers -1134 "Order price decimal too long" — the decimals are read
  off the public depth and stepped down once on -1134. A cancel's reply is the
  order as it was BEFORE the cancel (NEW), and cancelling a cancelled order
  answers that order again (CANCELED), not an error.
- STOP orders, measured (live T8): orderType STOP + triggerPrice + priceType
  MARKET + a *_CLOSE side; one under and one over the price both rest (the
  venue picks the direction), they do not lock `available`, their status words
  are ORDER_NEW / ORDER_CANCELED, they list and cancel with orderType=STOP.
  They are NOT cancelled when the position closes (live T10) — a leftover
  stop would close the next position on that leg. This lib cancels them: a
  close that leaves the leg at zero (get_order on the closing order), and every
  reconcile round for a leg holding nothing (sweep_orphan_stops — also a
  take-profit left behind after its stop-loss fired). A size change leaves
  them at their placed size: resize_protective_orders re-places this lib's
  own, run by the reconciler after a round (lib.venue_wiring.resize_protection,
  venue_traits fixed_qty_stops).
"""

import hashlib
import hmac
import json
import logging
import os
import re
import time
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal
from urllib.parse import urlencode

import requests
from urllib3.exceptions import NewConnectionError

from lib import guard

# half-updated workspace: an older lib/guard.py (the update keeps one the user edited) has no p() —
# one exchange account per machine then; an account's process does not run
def _one_account_path(path, account=None):
    if account or os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/guard.py predates exchange accounts: this account's process cannot run on it")
    return path


p = getattr(guard, "p", None) or _one_account_path
from lib.account_stockcoin import multiplier
try:
    from lib.winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace
try:
    from lib.winreplace import load_json
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)
try:
    from lib import reject_token
except ImportError:  # half-updated workspace (lib/reject_token.py not landed): orders work, messages go out untagged
    from types import SimpleNamespace as _NS
    reject_token = _NS(tag=lambda kind, msg: str(msg), from_code=lambda *a, **k: None, credential_codes=lambda v: frozenset(),
                       **{k: k.lower() for k in ("INSUFFICIENT_MARGIN", "BELOW_MIN_SIZE", "SYMBOL_UNAVAILABLE",
                                                 "KEY_PERMISSION", "REDUCE_ONLY_REJECTED", "PAPER_MARGIN")})

guard.mark_money_process()  # Stop in the chat never kills this process (lib/guard)

LIVE_HOST = "https://api.stockcoin.ai"
PREFIX = "/openapi/v1"
ORDER_PATH = "/futures/order"

# implied 24h VWAP (turnover / (contracts × multiplier)) may sit this far
# outside the 24h low-high range before the multiplier is called wrong — a
# wrong multiplier is off by 10× or more, rounding noise is well under this
MULTIPLIER_BAND = 0.03
RULES_TTL_S = 3600

TIMESTAMP_ERROR = "-1021"
RATE_LIMITED = "-1003"
DUPLICATED_ORDER = "-1141"
# A market order POST answered with one of these may have executed. Venue doc §6.1:
# -1006 UNEXPECTED_RESP "后端返回异常响应", -1007 TIMEOUT "请求超时", -1000 UNKNOWN,
# -1001 DISCONNECTED — the same codes and names as Binance's, where they are "execution
# status unknown" (lib/order_binance SEND_UNKNOWN_CODES). A false unknown only parks the order until it is looked up or the user
# resolves it; a false rejection sends it again.
SEND_UNKNOWN_CODES = {"-1000", "-1001", "-1006", "-1007"}
NO_SUCH_ORDER = "-2013"
# cancel of an order that is gone (filled / cancelled) or never existed. -1150
# CANCEL_ORDER_FAILED is not in it: the order may still rest, so the caller
# re-reads it (cancel_accepted) instead of treating it as dead
_CANCEL_GONE = {"-2013", "-1142"}
CANCEL_FAILED = "-1150"
POST_ONLY_CROSS = "-1158"
PRICE_DECIMALS = "-1134"

_time_offset = {"ms": 0}
_rules_cache = {}

_FILLED = {"FILLED"}
_GONE = {"CANCELED", "CANCELLED", "REJECTED"}
_CID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class StockcoinError(Exception):
    """code = the venue's error code (str), http_status = HTTP status —
    lib/account_stockcoin.classify reads them."""

    def __init__(self, msg, code=None, http_status=None, kind=None):
        code = None if code is None else str(code)
        kind = kind or reject_token.from_code(code, _REJECT_CODES,
                                              reject_token.credential_codes("stockcoin"))
        super().__init__(reject_token.tag(kind, msg))
        self.code = code
        self.http_status = http_status


class MultiplierMismatch(StockcoinError):
    """An order reply's contractMultiplier is not the one this lib sized with — every
    further order on the symbol would be wrong-sized. In the confirm poll it becomes an
    OrderNotConfirmed that cannot be parked (the order was accepted): HALT, never resent."""


# lib/reject_token kinds, from the venue doc §6.3 plus two codes the doc does
# not list, both measured live: -1157 on every refused contract of the probe,
# -1131 "Balance insufficient" on an order sized past the margin (T11). -1149
# CREATE_ORDER_FAILED stays untagged: no live reply has shown what it means.
API_CLOSED = "-1157"
_REJECT_CODES = {"-1136": reject_token.BELOW_MIN_SIZE, "-1200": reject_token.BELOW_MIN_SIZE,
                 "-1121": reject_token.SYMBOL_UNAVAILABLE, API_CLOSED: reject_token.SYMBOL_UNAVAILABLE,
                 "-1131": reject_token.INSUFFICIENT_MARGIN}


try:
    from lib.unconfirmed import OrderOutcomeUnknown as _OutcomeUnknown
except ImportError:  # half-updated workspace: not parkable, reported as an order failure
    class _OutcomeUnknown(Exception):
        def __init__(self, msg, venue=None, venue_symbol=None, order_id=None, client_order_id=None):
            super().__init__(msg)
            self.venue, self.venue_symbol, self.order_id = venue, venue_symbol, order_id
            self.client_order_id = client_order_id

        def parkable(self):
            return False


class OrderNotConfirmed(_OutcomeUnknown):
    """An order StockCoin took, or may have taken, whose outcome is not known: the POST
    got no usable answer and its clientOrderId could not be found right away, or no
    terminal state was read before the confirm timeout. It may have filled — query it,
    never resubmit. Raised by market orders only, carrying venue / venue_symbol (canonical)
    / order_id or client_order_id so lib/portfolio can park it; a limit or STOP POST with no
    answer still raises its own error after the clientOrderId lookup."""


class _SendUnknown(Exception):
    """A market order POST whose outcome is unknown; _request turns it into OrderNotConfirmed."""


def _creds(env):
    api_key = env.get("STOCKCOIN_API_KEY")
    secret = env.get("STOCKCOIN_SECRET_KEY")
    if not api_key or not secret:
        raise ValueError("STOCKCOIN_API_KEY / STOCKCOIN_SECRET_KEY missing from .env")
    return api_key, secret


def _now_ms():
    return int(time.time() * 1000) + _time_offset["ms"]


def _sync_time(env):
    """After a -1021: offset our clock against the venue's (public
    /openapi/v1/time). A failed read keeps the old offset."""
    try:
        t0 = time.time()
        r = requests.get(f"{LIVE_HOST}{PREFIX}/time", timeout=5)
        t1 = time.time()
        _time_offset["ms"] = int(r.json()["serverTime"]) - int((t0 + t1) / 2 * 1000)
    except Exception:
        pass


def sign_request(secret, query, body=None):
    """(query string with signature appended, form body string). The strings
    signed are the strings sent, byte for byte: both sides are serialized
    here, sorted, and never re-encoded by requests."""
    qs = urlencode(sorted((k, str(v)) for k, v in query.items()))
    bs = urlencode(sorted((k, str(v)) for k, v in (body or {}).items()))
    sig = hmac.new(secret.encode(), (qs + bs).encode(), hashlib.sha256).hexdigest()
    return f"{qs}&signature={sig}", bs


# ── symbols ──────────────────────────────────────────────────────────────────

def venue_symbol(symbol):
    """Canonical BASEUSDT (or the venue's own form) → BASE-PERP-USDT."""
    s = str(symbol or "").upper().replace("-PERP-", "").replace("-", "").replace("_", "").replace("/", "")
    if not s.endswith("USDT") or len(s) <= 4:
        raise ValueError(reject_token.tag(reject_token.SYMBOL_UNAVAILABLE,
                                          f"cannot derive a StockCoin contract from {symbol!r}"))
    return f"{s[:-4]}-PERP-USDT"


def canonical_symbol(vsym):
    """BASE-PERP-USDT → BASEUSDT."""
    return str(vsym or "").upper().replace("-PERP-", "").replace("-", "")


# ── transport ────────────────────────────────────────────────────────────────

def _order_intent(method, path, params):
    """'entry' | 'reduce' | 'protective' | 'cancel' | None, from the BODY's
    side: *_OPEN builds exposure, *_CLOSE reduces it. A STOP order is
    protective only when it closes; a STOP that opens is an entry."""
    if method == "DELETE" and (path == ORDER_PATH or path.startswith("/futures/cancel")):
        return "cancel"
    if method != "POST" or path != ORDER_PATH:
        return None
    side = str((params or {}).get("side", "")).upper()
    closes = side.endswith("_CLOSE")
    if str((params or {}).get("orderType", "")).upper() == "STOP":
        return "protective" if closes else "entry"
    return "reduce" if closes else "entry"


_AUDIT_KEYS = ("symbol", "side", "orderType", "priceType", "quantity", "price",
               "triggerPrice", "timeInForce", "clientOrderId")


def _parks(method, path, params):
    """A market or limit order POST (both orderType LIMIT): one whose answer is lost is parked. Not STOP."""
    return (method.upper() == "POST" and path == ORDER_PATH
            and str((params or {}).get("orderType") or "").upper() == "LIMIT")


def _request(method, path, env, params=None, retries=3):
    """Signed request with the guard gate + audit on order-mutating calls."""
    intent = _order_intent(method, path, params)
    if intent is None:
        return _send(method, path, env, params, retries)
    fields = {k: params[k] for k in _AUDIT_KEYS if k in (params or {})}
    fields["intent"] = intent
    guard.check_restart_stop(intent, fields)
    guard.check_account("stockcoin", env, intent, fields)
    if intent == "entry" and guard.entry_blocked():
        guard.audit("order_denied_halt", **fields)
        raise guard.Halted(
            f"state/HALT is set ({guard.halt_info()}) — entry order for "
            f"{fields.get('symbol')} refused before reaching the exchange. "
            f"Closes and cancels still work. Only the user resumes trading "
            f"(啟動下單 on the 自動下單 page); never clear the halt for them. "
            f"The one exception is the user's own program: python3 -m lib.halt_release (AGENTS.md › Kill Switch)."
        )
    guard.audit("order_attempt", **fields)
    parks = _parks(method, path, params)
    try:
        data = _send(method, path, env, params, retries, no_resend=parks)
    except _SendUnknown as e:
        cid = (params or {}).get("clientOrderId")
        guard.audit("order_unknown", error=str(e), client_order_id=cid, **fields)
        raise OrderNotConfirmed(
            f"stockcoin order {cid} sent, no answer ({e}) and not found by its clientOrderId yet — "
            f"it may have filled or be resting; check the position, do not resubmit", venue="stockcoin",
            venue_symbol=canonical_symbol((params or {}).get("symbol")), client_order_id=cid) from e
    except Exception as e:
        guard.audit("order_error", error=str(e), **fields)
        raise
    oid = data.get("orderId") if isinstance(data, dict) else ""
    guard.audit("order_ok", order_id=str(oid or ""), **fields)
    return data


def _error_of(r):
    """(code, msg) when the reply is an error, else None. Errors are HTTP 4xx
    with {"code": <negative>}; some success replies carry {"code": 200}."""
    try:
        body = r.json()
    except ValueError:
        return (r.status_code, r.text[:160]) if r.status_code >= 400 else None
    if not isinstance(body, dict):
        return (r.status_code, r.text[:160]) if r.status_code >= 400 else None
    code, msg = body.get("code"), str(body.get("msg") or "")
    if r.status_code >= 400:
        return (code if code is not None else r.status_code), msg
    if code is not None and str(code).lstrip("-").isdigit() and int(code) < 0:
        return code, msg
    return None


def _never_sent(e):
    """No byte reached StockCoin: a connect timeout, or a socket that never opened (refused,
    DNS — urllib3 NewConnectionError / NameResolutionError inside MaxRetryError.reason). A TLS
    or read timeout cannot be told apart from a lost answer, so it does not count."""
    if isinstance(e, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(e, requests.exceptions.ConnectionError):
        return False
    inner = e.args[0] if e.args else None
    return isinstance(getattr(inner, "reason", inner), NewConnectionError)


def _send(method, path, env, params=None, retries=3, no_resend=False):
    """no_resend (market and limit order POSTs): once the request may have reached StockCoin it is
    never sent again. A dropped connection, a read timeout, a body cut mid-transfer, a 5xx,
    a 408, a 2xx that is not JSON, -1141 or a SEND_UNKNOWN_CODES answer is looked up once by its
    clientOrderId; found → that order, else _SendUnknown (the query side may lag the
    engine — lib/unconfirmed keeps looking). Only a request that never left (_never_sent),
    -1021 (refused at authentication, re-signed) and -1003 / 429 (rate limited) go out again.
    A STOP POST is looked up the same way and raises its own error."""
    api_key, secret = _creds(env)
    method = method.upper()
    params = dict(params or {})
    last_err = None
    resynced = False
    order_post = method == "POST" and path == ORDER_PATH

    def landed_or(err):
        found = _lookup_cid(env, params) if order_post else None
        if found:
            return found
        if no_resend:
            raise _SendUnknown(str(err)[:200]) from (err if isinstance(err, BaseException) else None)
        if isinstance(err, BaseException):
            raise err
        raise StockcoinError(str(err))

    for attempt in range(retries):
        if method == "POST":
            query, body = {"timestamp": _now_ms()}, params
        else:
            query, body = {**params, "timestamp": _now_ms()}, None
        qs, bs = sign_request(secret, query, body)
        headers = {"X-BH-APIKEY": api_key}
        if bs:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        url = f"{LIVE_HOST}{PREFIX}{path}?{qs}"
        try:
            r = requests.request(method, url, headers=headers, data=bs or None, timeout=15)
        except (requests.exceptions.InvalidURL, requests.exceptions.MissingSchema,
                requests.exceptions.InvalidSchema, requests.exceptions.InvalidHeader):
            raise  # refused before anything was sent
        except requests.exceptions.RequestException as e:
            if method == "POST" and not _never_sent(e):
                return landed_or(e)
            if not (_never_sent(e) or isinstance(e, (requests.exceptions.ConnectionError,
                                                     requests.exceptions.Timeout))):
                raise
            last_err = e
            if attempt == retries - 1:
                raise
            time.sleep(1 + attempt)
            continue
        err = _error_of(r)
        if err is None:
            if not r.text:
                return {}
            try:
                return r.json()
            except ValueError:
                if no_resend:
                    return landed_or(f"HTTP {r.status_code} non-JSON ({r.text[:80]})")
                raise StockcoinError(f"stockcoin {path}: non-JSON reply ({r.text[:120]})",
                                     http_status=r.status_code)
        code, msg = str(err[0]), err[1]
        if api_key in msg:
            msg = msg.replace(api_key, "***")
        text = f"stockcoin {path} code={code}: {msg}"
        if code == API_CLOSED:
            # the reply is English and names no symbol; the notice and the
            # order_errors row (200 chars) are read by the user
            text = (f"StockCoin 不開放 {canonical_symbol(params.get('symbol'))} 用 API 下單，只能在 "
                    f"StockCoin App 手動交易；請把策略換到別的交易所，或換成 StockCoin 開放 API 的商品"
                    f"（{text}）")
        e = StockcoinError(text, code=code, http_status=r.status_code)
        if code == TIMESTAMP_ERROR and not resynced and attempt < retries - 1:
            # refused at authentication — resending cannot double anything
            resynced = True
            _sync_time(env)
            last_err = e
            continue
        # a 429 is a rate limit only when it says so (-1003) or carries no venue code; a 429
        # carrying another code (-1007…) is classified by that code
        retryable = (code == RATE_LIMITED or (r.status_code == 429 and code == "429")
                     or (method != "POST" and r.status_code >= 500))
        if retryable and attempt < retries - 1:
            time.sleep(1 + attempt * 2)
            last_err = e
            continue
        # 408: the gateway gave up waiting on the backend, which may still have taken it
        if order_post and (r.status_code >= 500 or code == DUPLICATED_ORDER
                           or (no_resend and (code in SEND_UNKNOWN_CODES or r.status_code == 408))):
            return landed_or(e)
        raise e
    raise last_err


def _lookup_cid(env, params):
    """The order a clientOrderId already names, or None."""
    cid, sym = (params or {}).get("clientOrderId"), (params or {}).get("symbol")
    if not cid or not sym:
        return None
    try:
        q = {"symbol": sym, "clientOrderId": cid}
        if str((params or {}).get("orderType") or "").upper() == "STOP":
            q["orderType"] = "STOP"  # STOP orders live in their own list
        row = _send("GET", ORDER_PATH, env, q, retries=1)
    except Exception:
        return None
    return row if isinstance(row, dict) and row.get("orderId") else None


def _public(path, params=None):
    r = requests.get(f"{LIVE_HOST}{path}", params=params, timeout=10)
    err = _error_of(r)
    if err is not None:
        raise StockcoinError(f"stockcoin {path} code={err[0]}: {err[1]}", code=err[0],
                             http_status=r.status_code)
    return r.json()


def _ticker(vsym):
    rows = _public("/openapi/quote/v1/contract/ticker/24hr", {"symbol": vsym})
    row = rows[0] if isinstance(rows, list) and rows else rows
    if not isinstance(row, dict) or row.get("symbol") != vsym:
        raise StockcoinError(f"stockcoin: no ticker for {vsym}",
                             kind=reject_token.SYMBOL_UNAVAILABLE)
    return row


# ── contract rules ───────────────────────────────────────────────────────────

def _check_multiplier(vsym, mult, ticker):
    """Raise when the 24h turnover says the multiplier is wrong: turnover ÷
    (contracts × multiplier) is the 24h VWAP and must sit inside the 24h
    low-high range. A symbol with no 24h volume cannot be checked."""
    try:
        vol = Decimal(str(ticker.get("volume") or 0))
        quote = Decimal(str(ticker.get("quoteVolume") or 0))
        hi = Decimal(str(ticker.get("highPrice") or 0))
        lo = Decimal(str(ticker.get("lowPrice") or 0))
    except Exception:
        return
    if vol <= 0 or quote <= 0 or hi <= 0 or lo <= 0:
        return
    vwap = quote / (vol * mult)
    band = Decimal(str(MULTIPLIER_BAND))
    if not (lo * (1 - band) <= vwap <= hi * (1 + band)):
        raise StockcoinError(
            f"stockcoin {vsym}: contract multiplier {mult} disagrees with the market "
            f"(implied 24h VWAP {vwap:.6g} outside {lo}-{hi}) — refusing to size orders "
            f"until lib/account_stockcoin.MULTIPLIERS is corrected",
            kind=reject_token.SYMBOL_UNAVAILABLE)


def get_contract_rules(env, symbol):
    """Cross-venue contract: {'step','min_qty','min_notional','contract_value'}
    with min_qty in BASE units and step in CONTRACTS — use format_qty, never
    convert by hand. Public data only (the reconciler calls this every round)."""
    vsym = venue_symbol(symbol)
    hit = _rules_cache.get(vsym)
    if hit and time.time() - hit[0] < RULES_TTL_S:
        return hit[1]
    mult = multiplier(vsym)
    _check_multiplier(vsym, mult, _ticker(vsym))
    rules = {
        "step": "1",
        "min_qty": float(mult),        # one contract (filled live)
        "min_notional": 0.0,
        "contract_value": float(mult),
    }
    _rules_cache[vsym] = (time.time(), rules)
    return rules


def _to_contracts(qty, mult):
    """BASE qty → whole contracts, floored. A qty that is a whole number of
    contracts up to float noise (0.0060999999999999995 for 61 contracts) counts
    as that number — flooring it would drop a contract."""
    c = Decimal(str(abs(float(qty)))) / mult
    n = c.to_integral_value(rounding=ROUND_HALF_UP)
    if abs(c - n) <= Decimal("1e-6"):
        return int(n)
    return int(c.to_integral_value(rounding=ROUND_DOWN))


def format_qty(env, symbol, qty, price=None):
    """BASE qty → CONTRACTS string. Raises ValueError below one contract.
    MIN-SIZE GATE ONLY — never feed the return into place_market_order (it
    would be read as base units and the order would be 10,000× too big)."""
    rules = get_contract_rules(env, symbol)
    n = _to_contracts(qty, Decimal(str(rules["contract_value"])))
    if n < 1:
        raise ValueError(reject_token.tag(reject_token.BELOW_MIN_SIZE,
                                          f"{symbol} qty {qty} is {n} contracts, below 1"))
    return str(n)


# ── positions ────────────────────────────────────────────────────────────────

def get_position_mode(env):
    """Always 'hedge' — StockCoin has no one-way mode (the side names the leg)."""
    return "hedge"


def _available(env, vsym, direction):
    """Contracts of that leg not locked by open orders (positions.available)."""
    rows = _request("GET", "/futures/positions", env,
                    {"symbol": vsym, "side": "LONG" if direction == "long" else "SHORT"})
    want = "LONG" if direction == "long" else "SHORT"
    total = Decimal(0)
    for p in rows or []:
        if p.get("symbol") == vsym and str(p.get("side", "")).upper() == want:
            total += abs(Decimal(str(p.get("available") or 0)))
    return int(total)


def get_mark_price(env, symbol):
    """Last trade price off the public ticker — the venue publishes no mark
    price. Used for USD→qty conversion and execute._venue_min_slice_usd."""
    px = float(_ticker(venue_symbol(symbol)).get("lastPrice") or 0)
    if px <= 0:
        raise StockcoinError(f"stockcoin {symbol}: ticker has no last price")
    return px


# ── orders ───────────────────────────────────────────────────────────────────

def _side(direction, reduce_only):
    if reduce_only:
        return "SELL_CLOSE" if direction == "long" else "BUY_CLOSE"
    return "BUY_OPEN" if direction == "long" else "SELL_OPEN"


def _cid(client_order_id=None):
    if not client_order_id:
        return "rc" + time.strftime("%y%m%d%H%M%S", time.gmtime()) + f"{int(time.time() * 1e6) % 1000000:06d}"
    cid = str(client_order_id)
    if not _CID_RE.match(cid):
        raise ValueError(f"client_order_id {cid[:40]!r} has characters StockCoin may not accept")
    return cid


def _norm(symbol, o, mult):
    if not isinstance(o, dict) or "status" not in o:
        raise StockcoinError(f"stockcoin {symbol}: order reply has no status ({str(o)[:160]})")
    raw = str(o.get("status") or "").upper()
    # how much an ended order filled not given, or a filled one with 0, is no answer: read as nothing filled it is sent again
    said = next((o[k] for k in ("executedQty", "executeQty") if o.get(k) not in (None, "")), None)
    if raw in _FILLED | _GONE - {"REJECTED"} and (said is None or raw in _FILLED and not Decimal(str(said))):
        raise StockcoinError(f"stockcoin {symbol}: order {o.get('orderId')} {raw} without how much it filled")
    executed = Decimal(str(said or 0))
    if raw in _FILLED:
        status = "filled"
    elif raw in _GONE:
        # a market order's unfilled rest is cancelled: terminal, maybe not empty
        status = "filled" if executed > 0 else "canceled"
    else:
        status = "open"
    reply_mult = o.get("contractMultiplier")
    if reply_mult not in (None, "") and Decimal(str(reply_mult)) != mult:
        raise MultiplierMismatch(
            f"stockcoin {symbol}: order {o.get('orderId')} reports contractMultiplier "
            f"{reply_mult}, this lib sized with {mult} — fix "
            f"account_stockcoin.MULTIPLIERS before any further order")
    avg = o.get("avgPrice")
    return {
        "order_id": str(o.get("orderId") or ""),
        "client_order_id": o.get("clientOrderId") or "",
        "status": status,
        "raw_status": raw,
        "avg_price": float(avg) if avg not in (None, "") else 0.0,
        "executed_qty": float(executed * mult),
        "orig_qty": float(Decimal(str(o.get("origQty") or 0)) * mult),
        "reduce_only": bool(o.get("isClose")),
    }


def _commission(env, vsym, order_id, since_ms, attempts=3):
    """Fees live on the trade rows, not the order. They may land after the
    order reads FILLED (the live probe's HYUNDAI close found none on its one
    read), so a miss is re-read briefly. Best-effort: None when they still
    cannot be read (never a made-up 0)."""
    for i in range(attempts):
        if i:
            time.sleep(0.5 * i)
        try:
            rows = _request("GET", "/futures/trades", env,
                            {"symbol": vsym, "startTime": since_ms, "limit": 500})
        except Exception:
            continue
        fees = [abs(float(t.get("fee") or 0)) for t in rows or []
                if str(t.get("orderId")) == str(order_id)]
        if fees:
            return sum(fees)
    return None


def _read_order(env, symbol, order_id=None, client_order_id=None):
    """(normalized order, raw row) — a read only, no stop cancelling."""
    q = {"symbol": venue_symbol(symbol)}
    if order_id:
        q["orderId"] = order_id
    elif client_order_id:
        q["clientOrderId"] = client_order_id
    else:
        raise ValueError("get_order needs order_id or client_order_id")
    mult = Decimal(str(get_contract_rules(env, symbol)["contract_value"]))
    raw = _request("GET", ORDER_PATH, env, q)
    return _norm(symbol, raw, mult), raw


def get_order(env, symbol, order_id=None, client_order_id=None):
    """One order, normalized: {'order_id','status' (open|filled|canceled),
    'avg_price','executed_qty','orig_qty'} with quantities in BASE units."""
    o, raw = _read_order(env, symbol, order_id, client_order_id)
    side = str((raw or {}).get("side") or "").upper()
    if side.endswith("_CLOSE") and o["status"] != "open" and o["executed_qty"] > 0:
        res = _stops_after_close(env, symbol, o["order_id"], "long" if side == "SELL_CLOSE" else "short")
        if res is not None:
            o["stops_cancel"] = res
    return o


# closing order id → reads so far. get_order is polled, and the position read
# can lag the fill: an order is retried until its leg reads zero (or still
# open after STOPS_CHECK_TRIES reads); the reconciler's per-round
# sweep_orphan_stops catches anything left after that.
STOPS_CHECK_TRIES = 3
_STOPS_CHECKED_MAX = 500
_stops_checked = {}


def _stops_after_close(env, symbol, order_id, direction):
    n = _stops_checked.get(order_id, 0)
    if n < 0 or n >= STOPS_CHECK_TRIES:
        return None
    res = _cancel_stops_if_flat(env, symbol, direction)
    done = res != "held" and not (isinstance(res, dict) and res.get("error"))
    _stops_checked[order_id] = -1 if done else n + 1
    while len(_stops_checked) > _STOPS_CHECKED_MAX:
        del _stops_checked[next(iter(_stops_checked))]
    return None if res == "held" else res


def _leg_held(env, vsym, direction):
    want = "LONG" if direction == "long" else "SHORT"
    rows = _request("GET", "/futures/positions", env, {"symbol": vsym, "side": want})
    if not isinstance(rows, list):
        raise StockcoinError(f"stockcoin {vsym}: positions unreadable ({str(rows)[:120]})")
    return sum(abs(Decimal(str(p.get("position") or 0))) for p in rows
               if p.get("symbol") == vsym and str(p.get("side", "")).upper() == want)


def _report_stops_failure(symbol, direction, err):
    """A leg is closed but its stops are still on the venue: they would close
    the next position on that leg. Logged + audited always; the user is told
    through the order-failure path (order_errors row, platform P1), else by the
    machine's notifier, once per cooldown for the same reason."""
    vsym = venue_symbol(symbol)
    sym = canonical_symbol(vsym)
    msg = (f"{sym} {'多單' if direction == 'long' else '空單'}已平倉，但 StockCoin 上的停損停利單撤不掉。"
           f"之後同方向再開倉，可能被它平掉。Blave 每輪會再撤，一直撤不掉請 agent 查（stockcoin {vsym}: {err}）")
    logging.error(msg)
    try:
        guard.audit("stops_cancel_failed", symbol=vsym, direction=direction, error=str(err)[:200])
    except Exception:
        pass
    try:
        from lib import portfolio
        fresh = portfolio._order_error_fresh(sym, msg, "protective")
        written = portfolio._record_order_error(sym, "stockcoin", msg, repeat=not fresh)
        tells = getattr(portfolio, "platform_tells", None)   # an older lib/portfolio has none: sent from here
        if fresh and not (tells and tells(written)):
            from lib import notify
            notify.send_text(f"⚠️ {msg}")
    except Exception as e:
        logging.error(f"stockcoin {vsym}: stop-cancel failure could not be reported ({e})")
    return {"error": msg}


def _cancel_stops_if_flat(env, symbol, direction, stops=None):
    """When the `direction` leg reads zero twice, cancel the STOP orders that
    close it (the venue keeps them after the position is gone). Never raises.
    Returns 'held' (leg still open), None (nothing to cancel), the cancel
    results, or {'error': text} (reported via _report_stops_failure)."""
    vsym = venue_symbol(symbol)
    try:
        if _leg_held(env, vsym, direction) > 0:
            return "held"
        side = _side(direction, True)
        if stops is None:
            stops = get_open_algo_orders(env, symbol)
        stops = [x for x in stops if x.get("symbol") == canonical_symbol(vsym)
                 and str(x.get("side")).upper() == side]
        if not stops:
            return None
        # a position read that blinked to [] must not strip a live leg's stops
        if _leg_held(env, vsym, direction) > 0:
            return "held"
        out = [cancel_algo_order(env, symbol, x["order_id"]) for x in stops]
        left = [x for x, r in zip(stops, out) if r.get("status") not in ("canceled", "order_not_found")]
        guard.audit("stops_cancelled_on_flat", symbol=vsym, direction=direction,
                    order_ids=[x["order_id"] for x in stops])
        if left:
            open_ids = {x["order_id"] for x in get_open_algo_orders(env, symbol)}
            still = [x["order_id"] for x in left if x["order_id"] in open_ids]
            if still:
                return _report_stops_failure(symbol, direction, f"STOP {still} still open after cancel")
        return out
    except Exception as e:
        return _report_stops_failure(symbol, direction, e)


def sweep_orphan_stops(env, positions=None):
    """Every reconcile round (lib.venue_wiring.auto_get_positions): cancel the
    STOP orders of any leg that holds nothing — the venue keeps a leg's stops
    when the position goes away, including when one of a stop-loss /
    take-profit pair fires and the other is left behind. `positions` = the
    round's account_stockcoin.get_positions rows; each candidate leg is
    re-read before anything is cancelled. Never raises. Returns the legs swept."""
    try:
        stops = get_open_algo_orders(env)
    except Exception as e:
        logging.warning(f"stockcoin: open STOP list unreadable, orphan sweep skipped ({e})")
        return []
    held = {(p.get("symbol"), p.get("side")) for p in positions or [] if float(p.get("size") or 0) > 0}
    legs = set()
    for x in stops:
        side = str(x.get("side") or "").upper()
        d = "long" if side in ("SELL_CLOSE", "BUY_OPEN") else "short"
        if (x.get("symbol"), d) not in held:
            legs.add((x.get("symbol"), d))
    swept = []
    for sym, d in sorted(legs):
        res = _cancel_stops_if_flat(env, sym, d, stops)
        if isinstance(res, list):
            swept.append((sym, d))
    return swept


def _confirm(env, symbol, order_id, timeout=20):
    deadline = time.time() + timeout
    delay = 0.4
    o = None
    last_err = None
    while time.time() < deadline:
        try:
            o = get_order(env, symbol, order_id)
        except MultiplierMismatch as e:
            # StockCoin took the order (it may have filled) with another multiplier than the
            # book's: booking it would be wrong-sized and a rejection would send it again
            # next round — not parkable, so lib/portfolio parks it as manual and HALTs
            raise OrderNotConfirmed(
                f"{e} — order {order_id} was accepted and may have filled; check the position "
                f"on StockCoin, do not resubmit", order_id=str(order_id)) from e
        except Exception as e:
            # the id came from the placement answer: a read timeout, a 5xx or -2013 (the
            # query side not caught up yet) leave the order's fate unknown, not rejected
            last_err = e
            time.sleep(delay)
            delay = min(delay * 1.6, 2.0)
            continue
        if o["status"] != "open":
            return o
        time.sleep(delay)
        delay = min(delay * 1.6, 2.0)
    state = (f"still {o['raw_status']}" if o else
             f"not queryable ({type(last_err).__name__}: {str(last_err)[:80]})")
    err = OrderNotConfirmed(
        f"stockcoin {symbol} order {order_id} accepted but {state} after {timeout}s — it may "
        f"have filled; check the position, do not resubmit",
        venue="stockcoin", venue_symbol=symbol, order_id=str(order_id))
    err.last_status = o["raw_status"] if o else None  # None: never read (query side down)
    raise err


def place_market_order(env, symbol, direction, qty, client_order_id=None,
                       reduce_only=False):
    """Confirmed market order. qty is BASE units (converted to contracts
    here). direction is the position's direction ('long'|'short'); with
    reduce_only, the leg being closed — capped at that leg's available
    contracts. Below one contract (or nothing to close) → False. Returns
    {'avg_price','executed_qty','commission','order_id'} as the venue reports."""
    guard.arm_restore(symbol, direction, qty, reduce_only)  # HALT's one netted-restore pass
    if direction not in ("long", "short"):
        raise ValueError(f"direction must be 'long' or 'short', got {direction!r}")
    vsym = venue_symbol(symbol)
    rules = get_contract_rules(env, symbol)
    mult = Decimal(str(rules["contract_value"]))
    n = _to_contracts(qty, mult)
    if reduce_only and n >= 1:
        n = min(n, _available(env, vsym, direction))
    if n < 1:
        return False
    params = {
        "symbol": vsym,
        "side": _side(direction, reduce_only),
        "orderType": "LIMIT",
        "priceType": "MARKET",
        "price": "0",
        "quantity": str(n),
        "clientOrderId": _cid(client_order_id),
    }
    started = _now_ms() - 5000
    try:
        placed = _request("POST", "/futures/order", env, params)
        oid = placed.get("orderId") if isinstance(placed, dict) else None
        if not oid:
            # a success answer: the order may be in, only its id is missing
            raise OrderNotConfirmed(
                f"stockcoin {vsym}: order {params['clientOrderId']} accepted without an orderId "
                f"({str(placed)[:160]}) — it may have filled; check the position, do not resubmit",
                venue="stockcoin", client_order_id=params["clientOrderId"])
        o = _confirm(env, canonical_symbol(vsym), oid)
    except OrderNotConfirmed as e:
        # canonical, so the park is queried through this lib's own get_order
        e.venue_symbol = canonical_symbol(vsym)
        e.client_order_id = e.client_order_id or params["clientOrderId"]
        raise
    if o["status"] != "filled":
        raise StockcoinError(f"stockcoin {vsym} market order {oid} ended {o['raw_status']} "
                             f"with nothing filled")
    out = {
        "avg_price": o["avg_price"],
        "executed_qty": o["executed_qty"],
        "commission": _commission(env, vsym, oid, started),
        "order_id": o["order_id"],
    }
    if o.get("stops_cancel") is not None:
        out["stops_cancel"] = o["stops_cancel"]
    return out


# a parked order whose query answers -2013 is searched in order history / fills from
# PARK_LOOKBACK_S before the park to PARK_LOOKAHEAD_S after it — a market order ends before it
# is parked, so the window is fixed and never grows with the park's age
PARK_LOOKBACK_S = 300
PARK_LOOKAHEAD_S = 600


def resolve_unknown_order(env, symbol, order_id=None, client_order_id=None, parked_at=None,
                          now=None):
    """A parked market order's outcome (lib/unconfirmed): (executed_qty, avg_price) in BASE
    units once it is terminal — qty 0 = it ended without a fill — None while unknown.
    Read-only: Query Order by orderId, else by clientOrderId (venue doc §4.4 takes either);
    a closing order read here does not cancel the leg's stops (sweep_orphan_stops does, each
    round). -2013 NO_SUCH_ORDER also means "fully filled or cancelled" (doc §6.3), so it is
    never read as "never arrived": the order history around the park is searched for the
    order (§4.7 rows carry orderId and clientOrderId), then, with an orderId, its fills
    (§4.8 rows carry orderId only). An order none of them shows stays unknown — releasing one
    that did fill sends it again (the way out is unconfirmed.resolve)."""
    try:
        o, _ = _read_order(env, symbol, order_id, client_order_id)
    except StockcoinError as e:
        if e.code != NO_SUCH_ORDER:
            return None
        return _parked_from_history(env, symbol, order_id, client_order_id, parked_at)
    except Exception:
        return None
    return _outcome(o)


def _outcome(o):
    if o["status"] == "open":
        return None
    qty, price = o["executed_qty"], o["avg_price"]
    return (qty, price) if qty <= 0 or price > 0 else None


def _parked_from_history(env, symbol, order_id, client_order_id, parked_at):
    if not parked_at:
        return None
    try:
        vsym = venue_symbol(symbol)
        mult = Decimal(str(get_contract_rules(env, symbol)["contract_value"]))
        offset = int(_time_offset["ms"])
        window = {"symbol": vsym, "limit": 500,
                  "startTime": int((float(parked_at) - PARK_LOOKBACK_S) * 1000) + offset,
                  "endTime": int((float(parked_at) + PARK_LOOKAHEAD_S) * 1000) + offset}
        rows = _request("GET", "/futures/orders/history", env, window) or []
        for row in rows:
            if (order_id and str(row.get("orderId") or "") == str(order_id)) or \
                    (client_order_id and str(row.get("clientOrderId") or "") == str(client_order_id)):
                return _outcome(_norm(symbol, row, mult))
        if not order_id:
            return None
        fills = [t for t in _request("GET", "/futures/trades", env, window) or []
                 if str(t.get("orderId") or "") == str(order_id)]
    except Exception:
        return None
    contracts = sum(abs(Decimal(str(t.get("quantity") or 0))) for t in fills)
    if contracts <= 0:
        return None
    px = sum(abs(Decimal(str(t.get("quantity") or 0))) * Decimal(str(t.get("price") or 0))
             for t in fills) / contracts
    return (float(contracts * mult), float(px)) if px > 0 else None


def close_position_partial(env, symbol, direction, qty, client_order_id=None):
    """Reduce the `direction` leg by a BASE qty. Under HALT only as the
    user's explicit close (lib.guard halt close pass). A close that leaves
    the leg at zero also cancels its STOP orders (reported as stops_cancel)."""
    return place_market_order(env, symbol, direction, qty,
                              client_order_id=client_order_id, reduce_only=True)


def cancel_order(env, symbol, order_id=None, client_order_id=None):
    """Cancel one LIMIT order. The reply is the order as it stood before the
    cancel, so only a terminal status in it is 'canceled' / 'order_finished';
    anything else is 'cancel_accepted' and the caller confirms with get_order.
    Unknown → 'order_not_found', never an exception."""
    q = {"symbol": venue_symbol(symbol)}
    if order_id:
        q["orderId"] = order_id
    elif client_order_id:
        q["clientOrderId"] = client_order_id
    else:
        raise ValueError("cancel_order needs order_id or client_order_id")
    try:
        res = _request("DELETE", "/futures/order", env, q)
    except StockcoinError as e:
        if e.code in _CANCEL_GONE:
            return {"status": "order_not_found", "order_id": order_id}
        if e.code == CANCEL_FAILED:
            return {"status": "cancel_accepted", "order_id": order_id}
        raise
    raw = str((res or {}).get("status") or "").upper()
    status = ("canceled" if raw in _GONE else "order_finished" if raw in _FILLED
              else "cancel_accepted")
    return {"status": status, "order_id": str((res or {}).get("orderId") or order_id)}


def _cancel_stop(env, symbol, order_id):
    """Cancel one STOP order (its own list: orderType=STOP)."""
    try:
        res = _request("DELETE", "/futures/order", env,
                       {"symbol": venue_symbol(symbol), "orderId": order_id, "orderType": "STOP"})
    except StockcoinError as e:
        if e.code in _CANCEL_GONE:
            return {"status": "order_not_found", "order_id": str(order_id)}
        if e.code == CANCEL_FAILED:
            return {"status": "cancel_accepted", "order_id": str(order_id)}
        raise
    # like cancel_order: the reply is the order before the cancel (ORDER_NEW)
    raw = str((res or {}).get("status") or "").upper()
    return {"status": "canceled" if raw == "ORDER_CANCELED" else "cancel_accepted",
            "order_id": str(order_id)}


# resize_protective_orders replaces a stop with one under a new orderId; a strategy or monitor
# holding the old id cancels it to move its stop. {old id: new id}, so that cancel takes the stop
# that stands in for it too (and its own successor, after a second resize). While the reconciler
# runs only it writes it (_note_successor, prune_successors); a strategy process only reads, so two
# writers never overwrite each other's update. (A Type B script running without the reconciler
# writes it through its own resize_protective_orders call.)
SUCCESSORS_PATH = p("state/stockcoin_stop_successors.json")
SUCCESSORS_MAX = 500
# Every stop of ours, one JSON file per orderId (any process adds one without rewriting another's),
# until it is seen to have ended. kind 'whole' follows the leg, 'part' covers `want` contracts,
# None = placed before the record existed (sorted by its count). above = it rests over the price.
# A stop for more contracts than the leg's `available` is taken when placed and ends ORDER_REJECTED
# with nothing executed when it triggers (live 2026-12-01, over available by a lock and over the position itself; one at
# exactly available filled) — it just leaves the open list, so
# rejected_stops asks how each missing one ended.
STOP_RECORDS_DIR = p("state/stockcoin_stops")
# A stop refused at its trigger whose leg is still held, until it is put back or the position goes.
REJECTED_DIR = p("state/stockcoin_rejected")
REJECT_READS_MAX = 20   # ended stops read per pass
REJECT_READ_TRIES = 3   # explicit "no such order" answers (a failed read is none), and
REJECT_READ_MS = 1800 * 1000   # how long they went on, before a record goes: the query side can lag
FLAT_PASSES = 2         # passes a leg must read zero: one empty read of the positions is not a close
REJECT_TRIES = 3        # refusals of one stop before it is no longer put back
REJECT_WINDOW_MS = 24 * 3600 * 1000   # a refusal this long after the last one starts over
# the open STOP list's page size (_open_rows limit): a reply this long may be cut off
OPEN_LIST_LIMIT = 500


def _write_stop(where, order_id, content):
    try:
        os.makedirs(where, exist_ok=True)
        tmp = f"{where}.{order_id}.{os.getpid()}.tmp"   # beside the directory: a listing never shows it
        with open(tmp, "w") as f:
            json.dump(content, f)
        atomic_replace(tmp, os.path.join(where, str(order_id)))
        return True
    except OSError as e:
        logging.warning(f"stockcoin: stop {order_id} not recorded in {where} ({e})")
        return False


def _drop_stop(where, order_id):
    try:
        os.remove(os.path.join(where, str(order_id)))
    except OSError:
        pass


def _stop_ids(where):
    try:
        return set(os.listdir(where))
    except FileNotFoundError:
        return set()
    except OSError as e:
        logging.error(f"stockcoin: {where} unreadable ({e}) — stops there matched by count only")
        return set()


def _stop_rec(order_id, where=STOP_RECORDS_DIR):
    try:
        rec = load_json(os.path.join(where, str(order_id)))
        return rec if isinstance(rec, dict) else None
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        logging.error(f"stockcoin: {where}/{order_id} unreadable ({e})")
        return None


def _acct(env):
    """Which key a record belongs to: a stop recorded under another account is not put back here."""
    return hashlib.sha256(_creds(env)[0].encode()).hexdigest()[:12]


def _record_stop(env, order_id, vsym, direction, trigger, above, kind, qty, want=None, like=None, leg=None, **extra):
    """like = the record of the stop this one replaces: when it was born, its refusals, what the user
    was told. leg = {'held', 't'}: the leg's contracts at a read begun at t (venue ms), what its fills
    are counted from."""
    like = like or {}
    _write_stop(STOP_RECORDS_DIR, order_id, {
        "symbol": vsym, "direction": direction, "trigger": str(trigger), "above": above, "kind": kind,
        "qty": int(qty), "want": None if want is None else int(want), "acct": _acct(env), "leg": leg,
        "born": like.get("born") or _now_ms(), "tries": like.get("tries") or 0,
        "last_reject": like.get("last_reject"), "told": like.get("told") or [], **extra})


def _successors():
    try:
        got = load_json(SUCCESSORS_PATH)
        return got if isinstance(got, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        logging.error(f"stockcoin: {SUCCESSORS_PATH} unreadable ({e}) — replaced stop ids not followed")
        return {}


def _save_successors(succ):
    while len(succ) > SUCCESSORS_MAX:
        del succ[next(iter(succ))]
    os.makedirs(os.path.dirname(SUCCESSORS_PATH), exist_ok=True)
    tmp = f"{SUCCESSORS_PATH}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(succ, f)
    atomic_replace(tmp, SUCCESSORS_PATH)


def _note_successor(old_id, new_id):
    succ = _successors()
    succ.pop(str(old_id), None)
    succ[str(old_id)] = str(new_id)
    _save_successors(succ)


def _chain(succ, order_id):
    chain, cur = [], str(order_id)
    while cur in succ and len(chain) < 20:
        cur = succ[cur]
        chain.append(cur)
    return chain


def _owner_cancel(env, symbol, order_id):
    """Cancelled by its owner: its record goes once the stop is gone, not before (a cancel that fails
    leaves a stop that must keep its kind); while the venue only accepted the cancel it is marked, so
    a refusal in between is not put back. One refused at its trigger is no longer put back."""
    _drop_stop(REJECTED_DIR, order_id)
    res = _cancel_stop(env, symbol, order_id)
    if res["status"] == "cancel_accepted":
        rec = _stop_rec(order_id)
        if rec:
            _write_stop(STOP_RECORDS_DIR, order_id, {**rec, "owner_cancel": True})
    else:
        _drop_stop(STOP_RECORDS_DIR, order_id)
    return res


def cancel_algo_order(env, symbol, order_id):
    """Cancel one STOP order, and the stops resize_protective_orders put in its place (each
    under 'successors'). Reads the successor record only; prune_successors drops the chain later."""
    chain = _chain(_successors(), order_id)
    out = _owner_cancel(env, symbol, order_id)
    if chain:
        out["successors"] = [_owner_cancel(env, symbol, oid) for oid in chain]
    return out


def prune_successors(env):
    """The reconciler, once a pass: drop every successor chain whose last stop is no longer open
    (cancelled or fired) — following it can cancel nothing. A read that fails, comes back empty (a
    venue answering nothing would wipe every chain) or fills a whole page (may be cut off) leaves
    the record as it is. Returns the entries dropped."""
    succ = _successors()
    if not succ:
        return 0
    rows = _open_rows(env, None, "STOP")
    if not isinstance(rows, list) or not rows or len(rows) >= OPEN_LIST_LIMIT:
        return 0
    live = {str(o.get("orderId") or "") for o in rows} | _stop_ids(REJECTED_DIR)
    ends = {k: (_chain(succ, k) or [k])[-1] for k in succ}
    keep = {k: v for k, v in succ.items() if ends[k] in live}
    if len(keep) != len(succ):
        _save_successors(keep)
    return len(succ) - len(keep)


def cancel_protective_orders(env, symbol):
    """Cancel every STOP order on the symbol. Returns the cancel results."""
    for oid in _stop_ids(REJECTED_DIR):
        if (_stop_rec(oid, REJECTED_DIR) or {}).get("symbol") == venue_symbol(symbol):
            _drop_stop(REJECTED_DIR, oid)
    for oid in _stop_ids(STOP_RECORDS_DIR):   # one refused before this, not seen yet
        rec = _stop_rec(oid) or {}
        if rec.get("symbol") == venue_symbol(symbol):
            _write_stop(STOP_RECORDS_DIR, oid, {**rec, "owner_cancel": True})
    return [cancel_algo_order(env, symbol, o["order_id"])
            for o in get_open_algo_orders(env, symbol)]


def cancel_all_orders(env, symbol):
    """Cancel every LIMIT and STOP order on the symbol (close_symbol: only
    when the position is being closed too)."""
    return {"orders": [cancel_order(env, symbol, order_id=o["order_id"])
                       for o in get_open_orders(env, symbol)],
            "algo_orders": cancel_protective_orders(env, symbol)}


# ── limit layer ──────────────────────────────────────────────────────────────

_PRICE_DECIMALS_TTL_S = 3600
_price_decimals = {}


def _decimals_of(px):
    s = str(px)
    return len(s.split(".", 1)[1].rstrip("0")) if "." in s else 0


def _book(vsym):
    rows = _public("/openapi/quote/v1/contract/depth", {"symbol": vsym, "limit": 20})
    bids, asks = (rows or {}).get("bids") or [], (rows or {}).get("asks") or []
    if not bids or not asks:
        raise StockcoinError(f"stockcoin {vsym}: empty depth ({str(rows)[:120]})")
    return bids, asks


def _decimals(vsym):
    """Price decimals the venue accepts: the most any of 40 book levels uses
    (no endpoint publishes a tick). Cached; _place_limit steps it down on -1134."""
    hit = _price_decimals.get(vsym)
    if hit and time.time() - hit[0] < _PRICE_DECIMALS_TTL_S:
        return hit[1]
    bids, asks = _book(vsym)
    n = max(_decimals_of(r[0]) for r in bids + asks)
    _price_decimals[vsym] = (time.time(), n)
    return n


def format_price(env, symbol, price, side="BUY"):
    """Price string at the venue's decimals. Buys round down and sells up, so
    a passive price never rounds into the book."""
    q = Decimal(1).scaleb(-_decimals(venue_symbol(symbol)))
    rounding = ROUND_DOWN if str(side).upper().startswith("BUY") else ROUND_UP
    out = Decimal(str(price)).quantize(q, rounding=rounding)
    if out <= 0:
        raise ValueError(f"{symbol}: price {price} formats to {out}")
    return format(out, "f")


def get_bbo(env, symbol):
    """Top of the real book {'bid', 'ask'} off the public depth — never last."""
    bids, asks = _book(venue_symbol(symbol))
    return {"bid": max(float(r[0]) for r in bids), "ask": min(float(r[0]) for r in asks)}


def place_limit_order(env, symbol, direction, qty, price, client_order_id=None,
                      reduce_only=False, time_in_force="GTC", post_only=False):
    """Limit order, UNCONFIRMED (it may rest): the venue's order row plus
    order_id. qty is BASE units; direction is the position's ('long'|'short'),
    with reduce_only the leg being closed (capped at its available contracts).
    post_only=True → timeInForce LIMIT_MAKER; one that would cross returns
    {'status': 'post_only_rejected'}. Below one contract → False."""
    if direction not in ("long", "short"):
        raise ValueError(f"direction must be 'long' or 'short', got {direction!r}")
    vsym = venue_symbol(symbol)
    mult = Decimal(str(get_contract_rules(env, symbol)["contract_value"]))
    n = _to_contracts(qty, mult)
    if reduce_only and n >= 1:
        n = min(n, _available(env, vsym, direction))
    if n < 1:
        return False
    side = _side(direction, reduce_only)
    params = {
        "symbol": vsym, "side": side, "orderType": "LIMIT", "priceType": "INPUT",
        "price": format_price(env, symbol, price, side), "quantity": str(n),
        "timeInForce": "LIMIT_MAKER" if post_only else time_in_force,
        "clientOrderId": _cid(client_order_id),
    }
    for attempt in range(2):
        try:
            placed = _request("POST", "/futures/order", env, params)
            if not (placed or {}).get("orderId"):
                raise OrderNotConfirmed(
                    f"stockcoin {vsym}: limit order {params['clientOrderId']} accepted without an orderId "
                    f"({str(placed)[:160]}) — it may rest or have filled; do not resubmit", venue="stockcoin",
                    venue_symbol=canonical_symbol(vsym), client_order_id=params["clientOrderId"])
            break
        except OrderNotConfirmed as e:
            e.limit = True  # may rest: cancelled each round it reads unfinished (lib/portfolio.park_or_halt)
            raise
        except StockcoinError as e:
            if post_only and e.code == POST_ONLY_CROSS:
                return {"status": "post_only_rejected"}
            if e.code != PRICE_DECIMALS or attempt:
                raise
            # refused at validation, nothing rests: one decimal fewer, once
            d = max(_decimals(vsym) - 1, 0)
            _price_decimals[vsym] = (time.time(), d)
            params["price"] = format_price(env, symbol, price, side)
    return {**placed, "order_id": str(placed["orderId"])}


# ── protective orders (STOP) ─────────────────────────────────────────────────

class ProtectionFailed(Exception):
    """The position is OPEN but a stop-loss / take-profit could not be placed
    or verified — it may be NAKED. Alert the user."""


def place_protective_orders(env, symbol, direction, qty=None, sl_price=None,
                            tp_price=None, verify=True, _after_entry=False):
    """Stop-loss / take-profit for an EXISTING position: one STOP order each,
    *_CLOSE side, market execution at the trigger. qty=None = the leg's
    contracts NOW (the venue has no close-the-whole-position flag, so a later
    size change does not follow — re-place after one). Verified in the open
    STOP list; raises ProtectionFailed otherwise. Returns {'sl'|'tp':
    {'algoId', 'raw'}}; cancel with cancel_algo_order / cancel_protective_orders."""
    vsym = venue_symbol(symbol)
    placed = {}
    try:
        leg = None
        if qty is None:
            t = _now_ms()
            held, n, _ = _leg_row(env, vsym, direction)
            leg = {"held": int(held), "t": t, "t2": _now_ms()}
        else:
            n = _to_contracts(qty, Decimal(str(get_contract_rules(env, symbol)["contract_value"])))
        if n < 1:
            raise StockcoinError(f"stockcoin {vsym}: no {direction} contracts to protect")
        side = _side(direction, True)
        for kind, trigger in (("sl", sl_price), ("tp", tp_price)):
            if trigger is None:
                continue
            o = _request("POST", "/futures/order", env, {
                "symbol": vsym, "side": side, "orderType": "STOP", "priceType": "MARKET",
                "price": "0", "triggerPrice": format_price(env, symbol, trigger, side),
                "quantity": str(n), "clientOrderId": _cid()})
            if not (o or {}).get("orderId"):
                raise StockcoinError(f"stockcoin {vsym}: {kind} reply has no orderId ({str(o)[:160]})")
            placed[kind] = {"algoId": str(o["orderId"]), "raw": o}
            _record_stop(env, o["orderId"], vsym, direction, trigger, (kind == "tp") == (direction == "long"),
                         "whole" if qty is None else "part", n, None if qty is None else n, leg=leg)
    except guard.Halted as e:
        wanted = [k for k, p in (("sl", sl_price), ("tp", tp_price)) if p is not None]
        raise ProtectionFailed(
            guard.protection_halted_text(symbol, direction, wanted, placed, _after_entry) + f" {e}") from e
    except Exception as e:
        raise ProtectionFailed(f"{symbol} {direction} position may be NAKED — placing protective "
                               f"orders failed after {list(placed)} succeeded: {e}") from e
    if verify and placed:
        open_ids = {o["order_id"] for o in get_open_algo_orders(env, symbol)}
        missing = [k for k, o in placed.items() if o["algoId"] not in open_ids]
        if missing:
            raise ProtectionFailed(f"{symbol} {direction}: protective order(s) {missing} accepted "
                                   f"but NOT in the open STOP list — position may be naked")
    return placed


def _own_stops(env, vsym, side):
    """Open STOP rows this lib placed on the leg (clientOrderId = guard.OWN_CID_RE whole: this
    venue takes no prefix). A stop the user placed in the app is not among them. The open list's
    clientOrderId / origQty (contracts) fields: venue doc §4.6, not yet read off a live key."""
    return [o for o in _open_rows(env, vsym, "STOP")
            if o.get("symbol") == vsym and str(o.get("side") or "").upper() == side
            and guard.OWN_CID_RE.fullmatch(str(o.get("clientOrderId") or ""))]


def own_stop_ids(env, symbol, side):
    return [str(o.get("orderId") or "") for o in _own_stops(env, venue_symbol(symbol), _side(side, True))]


def own_stops_standing(env, symbol, side):
    """Is a STOP Blave placed still open on this leg (venue_traits: stop_ids)?"""
    return bool(own_stop_ids(env, symbol, side))


# every status word seen on a STOP row (live); ORDER_NEW = still open
_STOP_ENDS = {"ORDER_FILLED": "filled", "ORDER_REJECTED": "rejected", "ORDER_CANCELED": "canceled"}


def _stop_end(env, vsym, order_id):
    """(how a STOP no longer in the open list ended, its row): 'filled' | 'rejected' (it triggered
    and the venue refused the close, nothing executed) | 'canceled' | 'missing' (the venue says it
    has no such order); None = still open, or unreadable. The row has no updateTime, no
    executedQty and no reject reason (live). One that fires also leaves a MARKET order under the same
    clientOrderId in the plain order history."""
    try:
        raw = _request("GET", ORDER_PATH, env, {"symbol": vsym, "orderId": order_id, "orderType": "STOP"}) or {}
    except StockcoinError as e:
        if e.code in _CANCEL_GONE:
            return ("missing" if e.code == NO_SUCH_ORDER else "canceled"), {}
        logging.warning(f"stockcoin: stop {order_id} gone, its end unreadable ({e})")
        return None, {}
    except Exception as e:
        logging.warning(f"stockcoin: stop {order_id} gone, its end unreadable ({e})")
        return None, {}
    return _STOP_ENDS.get(str(raw.get("status") or "").upper()), raw


def _reject_text(raw):
    return str(raw.get("status") or "REJECTED")


def _leg_row(env, vsym, direction):
    """(contracts held, contracts available, last price) of one leg, off one read."""
    want = "LONG" if direction == "long" else "SHORT"
    rows = _request("GET", "/futures/positions", env, {"symbol": vsym, "side": want})
    if not isinstance(rows, list):
        raise StockcoinError(f"stockcoin {vsym}: positions unreadable ({str(rows)[:120]})")
    held = avail = Decimal(0)
    last = None
    for p in rows:
        if p.get("symbol") == vsym and str(p.get("side", "")).upper() == want:
            held += abs(Decimal(str(p.get("position") or 0)))
            avail += abs(Decimal(str(p["available"])))
            last = Decimal(str(p.get("lastPrice"))) if p.get("lastPrice") else last
    return held, int(avail), last


def _reads_flat(where, order_id, rec):
    """The leg read zero for this record: True once that was so FLAT_PASSES passes in a row (noted in it)."""
    n = (rec.get("zero") or 0) + 1
    if n < FLAT_PASSES:
        _write_stop(where, order_id, {**rec, "zero": n})
        return False
    return True


def stop_alignment(env):
    """{(symbol, direction): {'held', 'available', 'off', 'short'}} (contracts) for every leg with a
    stop of ours. off = a stop the venue would refuse (more contracts than available), or one cut
    earlier that can have its count back; short = what a stop is meant to cover is more than
    available. A leg whose available is not given is left out. One read of the positions, one of
    the open STOP list. Every record of an open stop gets the leg's count and time (leg); a stop of
    ours without one gets one: the whole leg when its count is the leg's, else part-covering (the
    safe reading: it is told about, not grown)."""
    legs, unread, t, acct = {}, set(), _now_ms(), _acct(env)
    for p in _request("GET", "/futures/positions", env, {}) or []:
        key = (p.get("symbol"), "long" if str(p.get("side", "")).upper() == "LONG" else "short")
        if p.get("available") in (None, ""):
            unread.add(key)
            continue
        held, avail, _ = legs.get(key, (Decimal(0), 0, None))
        legs[key] = (held + abs(Decimal(str(p.get("position") or 0))),
                     avail + int(abs(Decimal(str(p["available"])))), p.get("lastPrice"))
    out, t2 = {}, _now_ms()
    for o in _open_rows(env, None, "STOP"):
        side, oid = str(o.get("side") or "").upper(), str(o.get("orderId") or "")
        key = (o.get("symbol"), "long" if side == "SELL_CLOSE" else "short")
        if side not in ("SELL_CLOSE", "BUY_CLOSE") or not guard.OWN_CID_RE.fullmatch(str(o.get("clientOrderId") or "")):
            continue
        if key in unread:
            continue
        held, n, last = legs.get(key, (Decimal(0), 0, None))
        qty, rec = Decimal(str(o.get("origQty") or 0)), _stop_rec(oid)
        if held < 1:   # sweep_orphan_stops cancels it; one it cannot must not grow with the next position
            if rec and rec.get("kind") == "whole" and _reads_flat(STOP_RECORDS_DIR, oid, rec):
                _write_stop(STOP_RECORDS_DIR, oid, {**rec, "kind": "part", "want": int(qty)})
            continue
        if rec is None:
            whole = qty == held
            _record_stop(env, oid, key[0], key[1], o.get("triggerPrice"),
                         Decimal(str(o.get("triggerPrice"))) > Decimal(str(last)) if last else None,
                         "whole" if whole else "part", qty, None if whole else min(qty, held),
                         like={"born": int(o.get("time") or 0) or 1}, backfilled=True)
            rec = _stop_rec(oid) or {"kind": "whole" if whole else "part", "want": int(min(qty, held))}
        _write_stop(STOP_RECORDS_DIR, oid, {**rec, "acct": acct, "zero": 0, "leg": {"held": int(held), "t": t, "t2": t2}})
        kind = rec.get("kind")
        cover = held if kind == "whole" else min(Decimal(rec["want"]) if kind == "part" else qty, held)
        leg = out.setdefault((canonical_symbol(key[0]), key[1]),
                             {"held": int(held), "available": n, "off": False, "short": False})
        leg["off"] = leg["off"] or qty > n or (kind is not None and qty < min(cover, n))
        leg["short"] = leg["short"] or cover > n
    return out


def rejected_stops(env, on_each=None):
    """Our stops refused at their trigger and not settled yet (REJECTED_DIR), [(order id, record)].
    First every recorded stop that left the open list is asked how it ended: refused with the leg
    still held → written there before its record goes, so a crash or a failed read loses nothing;
    filled, cancelled (or refused after its owner cancelled it), or the leg flat → the record goes;
    unreadable → asked again, the longest-unasked first; only REJECT_READ_TRIES explicit "no such
    order" answers over REJECT_READ_MS end it. Records and entries of another key go,
    silently. on_each() runs before every venue call."""
    tick = on_each if callable(on_each) else (lambda: None)
    ids, acct = _stop_ids(STOP_RECORDS_DIR), _acct(env)
    for oid in _stop_ids(REJECTED_DIR):   # before anything is read or said: it may be another account's
        if (_stop_rec(oid, REJECTED_DIR) or {"acct": acct}).get("acct") != acct:
            settle_rejected(oid)
    if ids:
        tick()
        live = {str(o.get("orderId") or "") for o in _open_rows(env, None, "STOP")}
        missing = sorted(((_stop_rec(i) or {}).get("asked") or 0, i) for i in ids - live)
        for _, oid in missing[:REJECT_READS_MAX]:
            rec = _stop_rec(oid)
            if not rec or not rec.get("symbol") or not rec.get("direction") or rec.get("acct") != acct:
                _drop_stop(STOP_RECORDS_DIR, oid)
                continue
            _write_stop(STOP_RECORDS_DIR, oid, {**rec, "asked": _now_ms()})
            try:
                tick()
                end, raw = _stop_end(env, rec["symbol"], oid)
                held = 0
                if end == "rejected" and not rec.get("owner_cancel"):
                    tick()
                    held = _leg_held(env, rec["symbol"], rec["direction"])
            except Exception as e:
                logging.warning(f"stockcoin: ended stop {oid} not settled ({e})")
                continue
            if end is None:
                continue
            if end == "missing":
                n, t0 = (rec.get("missed") or 0) + 1, rec.get("missed_since") or _now_ms()
                if n < REJECT_READ_TRIES or _now_ms() - t0 < REJECT_READ_MS:
                    _write_stop(STOP_RECORDS_DIR, oid, {**rec, "asked": _now_ms(), "missed": n, "missed_since": t0})
                    continue
                guard.audit("stop_end_missing", symbol=rec["symbol"], order_id=oid)
            if end == "rejected" and not rec.get("owner_cancel") and held < 1 \
                    and not _reads_flat(STOP_RECORDS_DIR, oid, {**rec, "asked": _now_ms()}):
                continue
            if held > 0:
                guard.audit("stop_rejected", symbol=rec["symbol"], direction=rec["direction"], order_id=oid,
                            raw=str(raw)[:400])
                at = int(raw.get("time") or 0) or None   # a STOP row's time is when its status last changed (live)
                again = at and rec.get("last_reject") and at - rec["last_reject"] <= REJECT_WINDOW_MS
                if not _write_stop(REJECTED_DIR, oid, {
                        **rec, "zero": 0, "at": at, "last_reject": at, "error": _reject_text(raw),
                        "tries": (rec.get("tries") or 0) + 1 if again else 1,
                        "told": rec.get("told") or [] if again else []}):
                    continue
            _drop_stop(STOP_RECORDS_DIR, oid)
    out = []
    for oid in sorted(_stop_ids(REJECTED_DIR)):
        rec = _stop_rec(oid, REJECTED_DIR)
        if rec:
            out.append((oid, rec))
    return out


def _flat_since(env, rec, held):
    """Was the leg ever at zero since rec's leg count was read, by its fills (§4.8)? None = cannot
    tell: no count, a full page, or fills that do not add up to what is held now (late, a side word
    not known here)."""
    leg = rec.get("leg")
    if not leg:
        return None
    t, t2 = int(leg["t"]), int(leg.get("t2") or leg["t"])
    rows = _request("GET", "/futures/trades", env, {"symbol": rec["symbol"], "startTime": t, "limit": 500})
    if not isinstance(rows, list) or len(rows) >= 500:
        return None
    grow, cut = ("BUY_OPEN", "SELL_CLOSE") if rec["direction"] == "long" else ("SELL_OPEN", "BUY_CLOSE")
    back, flat = held, False
    for f in sorted((f for f in rows if int(f.get("time") or 0) >= t), key=lambda f: int(f["time"]), reverse=True):
        # newest first: undo each. Those between t and t2 fell while the count was being read: it may
        # hold them or not, so it adds up with any of the older ones left out
        if int(f["time"]) <= t2 and back == leg["held"]:
            break
        side, qty = str(f.get("side") or "").upper(), abs(Decimal(str(f.get("quantity") or 0)))
        back += qty if side == cut else -qty if side == grow else 0
        flat = flat or back <= 0
    return flat if back == leg["held"] else None


def _put_back_cid(order_id):
    """The clientOrderId of the stop put back for a refused one: the same every try, so a reply that
    was lost, or a process killed after it was sent, is found instead of sent twice."""
    return f"rc{int(hashlib.sha256(str(order_id).encode()).hexdigest(), 16) % 10 ** 18:018d}"


def _newer_on_side(stops, rec, last, but=None):
    """A stop of ours placed after the refusal rests on the refused one's side of the price."""
    for x in stops:
        oid = str(x.get("orderId"))
        other = _stop_rec(oid) or {}
        above = other["above"] if other.get("above") is not None else Decimal(str(x.get("triggerPrice"))) > last
        if oid != but and above == rec["above"] and int(other.get("born") or x.get("time") or 0) > int(rec["at"]):
            return True
    return False


def replace_rejected_stop(env, order_id, rec, on_each=None):
    """('replaced' | 'gone' | 'gave_up' | 'pending' | 'wait', why not) for one rejected_stops entry.
    gone = nothing to put back: the leg is or was flat since, its owner cancelled it, or placed a
    newer stop on its side of the price. pending: 'crossed' (the price is past the trigger: the venue
    picks the direction from the side the trigger is on, so put back it would wait for the price to
    come back), 'no_available', 'refused' (the placement failed, tried again), 'no_price' (price,
    position, side or fills not readable, or not adding up). gave_up = refused REJECT_TRIES times:
    for good. wait = the leg read zero for the first time."""
    tick = on_each if callable(on_each) else (lambda: None)
    vsym, direction, side = rec["symbol"], rec["direction"], _side(rec["direction"], True)
    symbol, trigger, cid = canonical_symbol(vsym), Decimal(str(rec["trigger"])), _put_back_cid(order_id)
    told, tries = sorted({*(rec.get("told") or []), "replaced"} - {"missing"}), rec["tries"]
    try:
        tick()
        t = _now_ms()
        held, n, last = _leg_row(env, vsym, direction)
        t2 = _now_ms()
        if held < 1:
            return ("gone" if _reads_flat(REJECTED_DIR, order_id, rec) else "wait"), None
        if rec.get("zero"):
            settle_rejected(order_id, zero=0)
        tick()
        stops = _own_stops(env, vsym, side)
        back = next((x for x in stops if x.get("clientOrderId") == cid), None)
        if back is not None:   # sent by an earlier try that never saw its reply
            return _put_back_done(env, order_id, rec, back["orderId"], int(back.get("origQty") or 0), held, (t, t2), tries, told)
        if tries >= REJECT_TRIES:
            return "gave_up", None
        if not rec.get("at") or rec.get("above") is None or not last:
            return "pending", "no_price"
        tick()
        flat = _flat_since(env, rec, held)
        if flat is None:
            return "pending", "no_price"
        if flat or _newer_on_side(stops, rec, last):
            return "gone", None
        tick()
        trigger_s = format_price(env, symbol, str(trigger), side)
    except Exception as e:
        logging.warning(f"stockcoin: refused stop {order_id} not checked ({e})")
        return "pending", "no_price"
    if last == trigger or (last < trigger) != rec["above"]:
        return "pending", "crossed"
    if n < 1:
        return "pending", "no_available"
    if order_id not in _stop_ids(REJECTED_DIR):
        return "gone", None   # its owner cancelled it meanwhile (cancel_algo_order)
    want = {"whole": n, "part": rec.get("want")}.get(rec.get("kind")) or rec["qty"]
    count = min(int(want), n)
    try:
        tick()
        new_id = _post_stop(env, vsym, direction, trigger_s, count, cid)
    except Exception as e:
        logging.error(f"stockcoin: refused stop {order_id} not put back ({e})")
        return "pending", "refused"
    res = _put_back_done(env, order_id, rec, new_id, count, held, (t, t2), tries, told)
    try:   # its owner may have cancelled it, or placed another, while this one was on its way
        tick()
        late = order_id not in _stop_ids(REJECTED_DIR) or _newer_on_side(_own_stops(env, vsym, side), rec, last, but=new_id)
        if late:
            tick()
            _owner_cancel(env, symbol, new_id)
            return "gone", None
    except Exception as e:
        logging.warning(f"stockcoin: {new_id} put back for {order_id}, not checked again ({e})")
    return res


def _put_back_done(env, order_id, rec, new_id, qty, held, t, tries, told):
    _record_stop(env, new_id, rec["symbol"], rec["direction"], rec["trigger"], rec["above"], rec.get("kind"), qty,
                 rec.get("want"), {**rec, "tries": tries, "told": told}, {"held": int(held), "t": t[0], "t2": t[1]})
    try:
        _note_successor(order_id, new_id)
    except OSError as e:
        logging.error(f"stockcoin: {order_id} → {new_id} not recorded ({e})")
    return "replaced", None


def settle_rejected(order_id, told=None, **changes):
    """Note that the user was told none stands ('missing'), or a change; nothing given: the entry goes."""
    if told is None and not changes:
        _drop_stop(REJECTED_DIR, order_id)
        return
    rec = _stop_rec(order_id, REJECTED_DIR)
    if rec:
        _write_stop(REJECTED_DIR, order_id, {**rec, **changes,
                                             "told": sorted({*(rec.get("told") or []), *([told] if told else [])})})


def _post_stop(env, vsym, direction, trigger_s, qty, cid=None):
    """One re-placed STOP; its id."""
    placed = _request("POST", "/futures/order", env, {
        "symbol": vsym, "side": _side(direction, True), "orderType": "STOP", "priceType": "MARKET",
        "price": "0", "triggerPrice": trigger_s, "quantity": str(int(qty)), "clientOrderId": cid or _cid()})
    if not (placed or {}).get("orderId"):
        raise StockcoinError(f"stockcoin {vsym}: STOP reply has no orderId ({str(placed)[:160]})")
    return str(placed["orderId"])


def _at(o, trigger, n):
    return Decimal(str(o.get("triggerPrice"))) == trigger and Decimal(str(o.get("origQty") or 0)) == n


def resize_protective_orders(env, symbol, direction, was_qty=None, on_each=None):
    """lib.venue_wiring.resize_protection, after the leg's size changed: each whole-leg stop this
    lib placed there (origQty = the contracts of `was_qty`, the leg's size BASE units when the
    stops last matched it; None = every own stop) is re-placed at its trigger for the leg's
    available contracts — the count place_protective_orders uses. The new one goes first (its
    trigger through format_price), its id is noted as the old one's successor
    (cancel_algo_order follows it) and as a whole-leg stop, then the old one is cancelled; a
    *_CLOSE side only closes this leg, so the two resting together cannot open the other one, and
    a failed placement leaves the old stop standing. Whole-leg = recorded as one (STOP_RECORDS_DIR:
    a re-placed stop left behind by a cancel that failed is re-sized with the rest, not taken for a
    part-covering one), else — a stop without a record — at was_qty. Gone
    before that cancel: cancelled by its owner → the new one is cancelled too; it triggered (filled,
    or refused) → the new one stays. A stop already at its count is kept. A part-covering stop for
    more contracts than the leg has available would be refused at its trigger, so it is cut to
    available and recorded with the contracts it is meant to cover: contracts a
    LIMIT close locked come back when the lock goes, a smaller leg is for good. Any other own stop
    covers part of the leg on purpose and is left as it is (returned under 'partial').
    None = nothing to do (no own stop, or the leg is flat: sweep_orphan_stops). Else
    {'contracts', 'aligned' (the contracts in BASE units — the was_qty of the next call),
    'replaced': [(old id, new id)], 'partial': [ids]}, read back;
    ProtectionFailed when a step fails or a re-placed trigger is not at the count afterwards.
    on_each() runs before every venue call (the reconciler's progress stamp)."""
    tick = on_each if callable(on_each) else (lambda: None)
    vsym = venue_symbol(symbol)
    side = _side(direction, True)
    n, replaced = None, []
    try:
        tick()
        stops = _own_stops(env, vsym, side)
        if not stops:
            return None
        tick()
        t = _now_ms()
        held, n, last = _leg_row(env, vsym, direction)
        t2 = _now_ms()
        if held < 1:
            return None
        if n < 1:
            raise StockcoinError(f"stockcoin {vsym}: every {direction} contract is locked by open orders")
        was = None if was_qty is None else _to_contracts(was_qty, multiplier(vsym))
        goal, partial, recs, made = {}, [], {}, {}   # goal: order id -> (contracts, kind, what a part stop is meant to cover)
        for o in stops:
            oid, qty = str(o["orderId"]), Decimal(str(o.get("origQty") or 0))
            rec = recs[oid] = _stop_rec(oid) or {}
            kind = rec.get("kind")
            if kind == "part":
                cover = min(Decimal(rec["want"]), held)   # a smaller leg is for good (W1), a lock is not
                if cover < rec["want"]:
                    rec["want"] = int(cover)
                    _write_stop(STOP_RECORDS_DIR, oid, rec)
                if qty == min(cover, n):
                    partial.append(oid)
                else:
                    goal[oid] = (min(cover, n), "part", cover)
            elif kind == "whole" or was is None or qty == was or qty == n:
                goal[oid] = (n, "whole", None)
            elif qty > n:   # a part-covering stop over what the venue will execute
                goal[oid] = (min(qty, n), "part", min(qty, held))
            else:
                partial.append(oid)
        want = {}                # order id -> (trigger, contracts) to read back
        for o in stops:
            oid = str(o["orderId"])
            if oid in partial:
                continue
            count, kind, cover = goal[oid]
            if Decimal(str(o.get("origQty") or 0)) == count:
                want[oid] = (Decimal(str(o.get("triggerPrice"))), count)
                continue
            tick()
            trigger_s = format_price(env, symbol, str(o.get("triggerPrice")), side)
            trigger = Decimal(trigger_s)
            want[oid] = (trigger, count)
            tick()
            # one an earlier try of this, or another of these this pass, already put there — never an
            # unrelated stop of ours that happens to sit at the same trigger and count
            mine, chain = [], _chain(_successors(), oid)
            for x in _own_stops(env, vsym, side):
                xid = str(x["orderId"])
                other = _stop_rec(xid)
                if _at(x, trigger, count) and xid != oid and (made.get(xid) == kind or xid in chain or other is None
                                                              or other.get("backfilled")):
                    mine.append(xid)
            rec = recs[oid]   # the side it rests on is the old one's: the price may have just crossed
            if mine:
                new_id = mine[0]
            else:
                tick()
                new_id = _post_stop(env, vsym, direction, trigger_s, count)
            made[new_id] = kind
            _record_stop(env, new_id, vsym, direction, trigger_s, rec["above"] if "above" in rec else
                         (trigger > last if last else None), kind, count, cover, rec, {"held": int(held), "t": t, "t2": t2})
            _note_successor(oid, new_id)
            tick()
            if _cancel_stop(env, symbol, oid)["status"] == "order_not_found":
                tick()
                end, _ = _stop_end(env, vsym, oid)
                if end in (None, "missing"):   # not known to be the owner's cancel: the new one stays
                    raise StockcoinError(f"stockcoin {vsym}: old stop {oid} is gone, how it ended is not readable")
                want.pop(oid)
                if end in ("filled", "rejected"):   # it triggered: the rest of the leg keeps the new one
                    guard.audit("stop_resize_old_fired", symbol=vsym, direction=direction, order_id=oid,
                                successor=new_id, end=end)
                    continue
                tick()
                _cancel_stop(env, symbol, new_id)
                guard.audit("stop_resize_dropped", symbol=vsym, direction=direction, order_id=oid,
                            successor=new_id)
                continue
            replaced.append((oid, new_id))
        tick()
        after = _own_stops(env, vsym, side)
    except guard.Halted as e:
        raise ProtectionFailed(f"{symbol} {direction}: re-sizing its stops was refused ({e})") from e
    except Exception as e:
        raise ProtectionFailed(f"{symbol} {direction}: re-sizing its stops to {n} contracts failed "
                               f"after {len(replaced)} done: {e}") from e
    old = {a for a, _ in replaced}
    left = [str(x["orderId"]) for x in after if str(x["orderId"]) in old]
    wrong = [f"{t} not at {c}" for t, c in want.values() if not any(_at(x, t, c) for x in after)]
    if left or wrong:
        raise ProtectionFailed(f"{symbol} {direction}: after re-sizing to {n} contracts, old stop(s) "
                               f"{left} still open, trigger(s) {wrong}")
    if replaced:
        guard.audit("stops_resized", symbol=vsym, direction=direction, contracts=n, replaced=replaced)
    return {"contracts": n, "aligned": float(Decimal(n) * multiplier(vsym)), "replaced": replaced, "partial": partial}


def open_position(env, symbol, direction, qty, sl_price=None, tp_price=None,
                  client_order_id=None):
    """Confirmed market entry, then its stop-loss / take-profit (two steps: a
    naked window of one round trip; ProtectionFailed if they don't verify)."""
    entry = place_market_order(env, symbol, direction, qty, client_order_id=client_order_id)
    if entry is False:
        return False
    protection = {}
    if sl_price is not None or tp_price is not None:
        protection = place_protective_orders(env, symbol, direction, sl_price=sl_price,
                                             tp_price=tp_price, _after_entry=True)
    return {"entry": entry, "protection": protection}


def _open_rows(env, symbol, order_type):
    q = {"orderType": order_type, "limit": OPEN_LIST_LIMIT}
    if symbol:
        q["symbol"] = venue_symbol(symbol)
    return _request("GET", "/futures/orders/open", env, q) or []


def get_open_orders(env, symbol=None):
    """Open LIMIT orders (orphan sweep, close_symbol). STOP orders are a
    separate list on this venue — see get_open_algo_orders."""
    return [{
        "order_id": str(o.get("orderId") or ""),
        "client_order_id": o.get("clientOrderId") or "",
        "symbol": canonical_symbol(o.get("symbol")),
        "side": o.get("side"),
        "type": o.get("orderType"),
        "price": float(o.get("price") or 0),
        "reduce_only": bool(o.get("isClose")),
    } for o in _open_rows(env, symbol, "LIMIT")]


def get_open_algo_orders(env, symbol=None):
    """Open STOP (conditional) orders: this lib's stop-loss / take-profit and
    any the user placed."""
    return [{
        "order_id": str(o.get("orderId") or ""),
        "symbol": canonical_symbol(o.get("symbol")),
        "side": o.get("side"),
        "stop_order_type": "STOP",
        "trigger_price": float(o.get("triggerPrice") or 0),
    } for o in _open_rows(env, symbol, "STOP")]
