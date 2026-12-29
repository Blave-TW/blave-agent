"""
Bitunix account library — USDT-M perpetual (futures) account equity and positions, plus the
display-only spot holdings and on-chain deposit / withdrawal history.

Discovered by filename (lib.account_bitunix.get_equity / get_positions). Credentials:
BITUNIX_API_KEY / BITUNIX_SECRET_KEY in .env (the names a key bound through 其他交易所 already
gets). Companion to lib/order_bitunix.py, which signs through this file.

Reply shapes come from the official OpenAPI docs (bitunix.com/api-docs, read 2026-11-28) checked
against the official SDK (github.com/BitunixOfficial/open-api); where the two disagree the lib
accepts both and says so. Measured on a live key (tests/live_bitunix_verify.py R0–R10, one-way and
hedge, 2026-11-28/29) where a fact below says so. lib/venue_traits' bitunix row lists the verified
position modes (one_way, hedge); an empty row means this lib signs nothing. get_flows has not seen a
real deposit or withdrawal yet (the test account had none).

Broker attribution: none. Bitunix publishes no broker / channel / referral field for API
orders (docs and SDK, 2026-11-28), so nothing is sent.

Bitunix facts this lib relies on (docs):
- futures host fapi.bitunix.com, spot host openapi.bitunix.com; both sign the same way:
  digest = SHA256(nonce + timestamp + api-key + queryParams + body),
  sign = SHA256(digest + secret), hex. queryParams = the GET params sorted by key, each key
  immediately followed by its value ("marginCoinUSDT"); body = the JSON sent, no spaces.
  The timestamp (ms) must be within 60 s of the server's; there is no server-time endpoint.
- every error is HTTP 200 + {"code": <non-zero>, "msg"}: 10004 IP not in the key's whitelist,
  10007 signature, 403 permission, 10011 timestamp, 10005 / 10006 rate limit.
- the futures account answers one USDT row: available / frozen (open orders) / margin
  (positions) / crossUnrealizedPNL / isolationUnrealizedPNL / bonus. Docs: margin = "locked as
  margin for open positions", so an isolated position's margin is in it as well as a cross one's,
  and its unrealized PnL is in isolationUnrealizedPNL — equity counts both. Measured
  on an isolated pair (P1, 2026-12-02, one-way and hedge): the account row's margin held the
  isolated position's margin, counted once; on cross it matched the app (R2). The doc's example wraps
  it in a list, the SDK reads an object — both are taken.
- pending positions come back in BASE coin (qty), one row per leg, each with its positionId; the
  leg's side is LONG / SHORT in the docs and BUY / SELL on a live hedge account (measured) —
  position_side reads both. Without includeSubAccounts=false a main-account key also gets its
  sub-accounts' positions — this lib asks for false AND accepts only rows whose subAccountId is
  empty or this key's own uid (user/info); any other id raises (never dropped). Measured 2026-11-29 (Wei's main account, hedge): the
  main account's OWN position rows carry subAccountId = its uid, not null — a "drop any
  subAccountId" filter read every position as flat.
- spot wallet and fund history live on the spot host. Deposit and withdrawal history mix
  on-chain moves with transfers to another Bitunix user (inside_transfer_in / _out); only
  type deposit / withdraw are flows (venue-onboarding §3 ⑥). A withdrawal's amount is what
  the receiver got; its fee is a separate field.
"""

import hashlib
import json
import math
import time
import uuid
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests

try:
    from lib import venue_errors
except ImportError:  # a file-by-file update that skipped lib/venue_errors.py must not break reads
    venue_errors = None
try:
    from lib import reject_token
except ImportError:  # half-updated workspace (lib/reject_token.py not landed): messages go out untagged
    from types import SimpleNamespace as _NS
    reject_token = _NS(tag=lambda kind, msg: str(msg), from_code=lambda *a, **k: None,
                       **{k: k.lower() for k in ("INSUFFICIENT_MARGIN", "BELOW_MIN_SIZE", "SYMBOL_UNAVAILABLE",
                                                 "KEY_PERMISSION", "REDUCE_ONLY_REJECTED", "PAPER_MARGIN")})
try:
    from lib import venue_traits
except ImportError:  # half-updated workspace: no table → nothing verified → nothing signed
    venue_traits = None

FUTURES_HOST = "https://fapi.bitunix.com"
SPOT_HOST = "https://openapi.bitunix.com"
MARGIN_COIN = "USDT"
# THE gate (venue-onboarding §3): the position modes whose real-account run passed, read from
# lib/venue_traits' bitunix row. Empty = no private call of either lib is signed. An order on an
# account whose position mode is not in it is refused by lib/order_bitunix before it is signed.
# tests/live_bitunix_verify.py widens it for its own process only.
VERIFIED_MODES = frozenset(venue_traits.verified_modes("bitunix")) if venue_traits else frozenset()
UNVERIFIED = "unverified"
ONE_WAY, HEDGE = "one_way", "hedge"
_MODE_WORDS = {"ONE_WAY": ONE_WAY, "HEDGE": HEDGE}

TIMESTAMP_ERROR = "10011"
_time_offset = {"ms": 0}


class BitunixError(Exception):
    """code = Bitunix's error code (str), http_status = HTTP status — classify() and
    lib/order_bitunix read them."""

    def __init__(self, msg, code=None, http_status=None, kind=None):
        code = None if code is None else str(code)
        kind = kind or reject_token.from_code(code, REJECT_CODES, _CREDENTIAL)
        super().__init__(reject_token.tag(kind, msg))
        self.code = code
        self.http_status = http_status


# Error-code page (docs, 2026-11-28) — none measured.
REJECT_CODES = {"20003": reject_token.INSUFFICIENT_MARGIN, "20008": reject_token.INSUFFICIENT_MARGIN,
                "30016": reject_token.BELOW_MIN_SIZE, "30017": reject_token.BELOW_MIN_SIZE,
                "20001": reject_token.SYMBOL_UNAVAILABLE, "20012": reject_token.SYMBOL_UNAVAILABLE,
                "20015": reject_token.SYMBOL_UNAVAILABLE,
                "30018": reject_token.REDUCE_ONLY_REJECTED, "30019": reject_token.REDUCE_ONLY_REJECTED}
_TRANSIENT = {"10001", "10005", "10006", "10009"}
_CREDENTIAL = {"403", "10003", "10004", "10007"}
# UNVERIFIED (the gate, or a position mode not verified) is UNKNOWN, as Bitget's: nothing was
# sent or nothing may be traded, and a CREDENTIAL would HALT on the first read
_UNKNOWN = {TIMESTAMP_ERROR, UNVERIFIED}
_CREDENTIAL_HINT = {
    "10004": "the machine's IP is not on this key's IP whitelist",
    "10007": "signature rejected — the secret does not match the key",
    "403": "the key's permissions do not allow this call",
    # 2026-12-19 measured: a non-empty key returns 10003 "Token invalid" (_creds stops an empty one before the request)
    "10003": "Bitunix does not recognise this API key: check that it was pasted whole and has not been deleted",
}


def _creds(env):
    api_key = env.get("BITUNIX_API_KEY")
    secret = env.get("BITUNIX_SECRET_KEY")
    if not api_key or not secret:
        raise ValueError("BITUNIX_API_KEY / BITUNIX_SECRET_KEY missing from .env")
    return api_key, secret


def query_string(params):
    """The signed form of GET params: sorted by key, key then value, no separators."""
    return "".join(f"{k}{_wire(v)}" for k, v in sorted((params or {}).items()))


def _wire(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def body_string(body):
    """The JSON both signed and sent, no spaces (one string — never re-serialized by requests)."""
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False) if body else ""


def sign(secret, nonce, timestamp, api_key, query="", body=""):
    digest = hashlib.sha256(f"{nonce}{timestamp}{api_key}{query}{body}".encode()).hexdigest()
    return hashlib.sha256(f"{digest}{secret}".encode()).hexdigest()


def _now_ms():
    return int(time.time() * 1000) + _time_offset["ms"]


def _sync_from(r):
    """No server-time endpoint: the reply's Date header (1 s resolution) against our clock is
    enough for a 60 s window. A missing or bad header keeps the old offset."""
    try:
        server = parsedate_to_datetime(r.headers.get("Date")).timestamp()
        _time_offset["ms"] = int((server - time.time()) * 1000)
    except Exception:
        pass


def gate():
    """Raise unless some position mode is verified (lib/venue_traits)."""
    if not VERIFIED_MODES:
        raise BitunixError(
            "Bitunix is not supported yet: its libs have not passed a real-account run "
            "(lib/venue_traits bitunix verified_modes is empty) — nothing was sent",
            code=UNVERIFIED)


def headers(env, query="", body=""):
    api_key, secret = _creds(env)
    nonce = uuid.uuid4().hex
    ts = str(_now_ms())
    return {"api-key": api_key, "nonce": nonce, "timestamp": ts,
            "sign": sign(secret, nonce, ts, api_key, query, body),
            "language": "en-US", "Content-Type": "application/json"}


def _redact(env, msg):
    key = env.get("BITUNIX_API_KEY") or ""
    return msg.replace(key, "***") if key else msg


def error_of(env, r, path):
    """BitunixError for a failed reply, else None (the reply's data is then the caller's)."""
    try:
        body = r.json()
    except ValueError:
        if r.status_code >= 400:
            return BitunixError(f"bitunix {path}: HTTP {r.status_code} ({r.text[:120]})",
                                http_status=r.status_code)
        return BitunixError(f"bitunix {path}: non-JSON reply ({r.text[:120]})", http_status=r.status_code)
    if not isinstance(body, dict):
        return BitunixError(f"bitunix {path}: unexpected reply {str(body)[:120]}", http_status=r.status_code)
    code = body.get("code")
    if r.status_code < 400 and str(code) == "0":
        return None
    if code is None:
        code = r.status_code
    msg = _redact(env, str(body.get("msg") or ""))
    hint = _CREDENTIAL_HINT.get(str(code))
    return BitunixError(f"bitunix {path} code={code}: {msg}" + (f" ({hint})" if hint else ""),
                        code=code, http_status=r.status_code)


def send(env, method, path, params=None, host=FUTURES_HOST, timeout=10):
    """One signed request, the raw requests.Response. GET params go in the query, POST params
    as the JSON body; what is signed is what is sent, byte for byte."""
    gate()
    method = method.upper()
    if method == "GET":
        q = {k: v for k, v in (params or {}).items() if v is not None}
        hdr = headers(env, query=query_string(q))
        url = f"{host}{path}"
        if q:
            url += "?" + "&".join(f"{k}={quote(_wire(v), safe='')}" for k, v in sorted(q.items()))
        return requests.request("GET", url, headers=hdr, timeout=timeout)
    body = body_string(params or {})
    return requests.request(method, f"{host}{path}", headers=headers(env, body=body),
                            data=body.encode() if body else None, timeout=timeout)


def request(env, method, path, params=None, host=FUTURES_HOST, timeout=10, _resynced=False):
    """Signed request for READS: data on success, BitunixError otherwise; a timestamp refusal
    re-reads the clock and retries once."""
    r = send(env, method, path, params, host, timeout)
    err = error_of(env, r, path)
    if err is None:
        return r.json().get("data")
    if err.code == TIMESTAMP_ERROR and not _resynced:
        _sync_from(r)
        return request(env, method, path, params, host, timeout, _resynced=True)
    if venue_errors:
        venue_errors.tag(err, err.code, r.status_code)
    raise err


def _public(path, params=None, host=FUTURES_HOST):
    r = requests.get(f"{host}{path}", params=params, timeout=10)
    try:
        body = r.json()
    except ValueError:
        raise BitunixError(f"bitunix {path}: HTTP {r.status_code} non-JSON reply", http_status=r.status_code)
    if r.status_code >= 400 or str((body or {}).get("code")) != "0":
        raise BitunixError(f"bitunix {path} code={(body or {}).get('code')}: {(body or {}).get('msg')}",
                           code=(body or {}).get("code"), http_status=r.status_code)
    return body.get("data")


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _opt(v, positive=False):
    """A display-only detail as float or None (never 0 for unknown); never raises."""
    f = _num(v)
    if f is None or (positive and f <= 0):
        return None
    return f


# ── futures account ──────────────────────────────────────────────────────────

def account_row(env):
    """The USDT futures account row. The doc's example answers [row], the SDK reads row; a live
    key answered the object (Wei's read-only run R0–R8, 2026-11-28) — both are taken."""
    data = request(env, "GET", "/api/v1/futures/account", {"marginCoin": MARGIN_COIN})
    rows = data if isinstance(data, list) else [data]
    row = next((r for r in rows if isinstance(r, dict)
                and str(r.get("marginCoin") or MARGIN_COIN).upper() == MARGIN_COIN), None)
    if row is None:
        raise BitunixError(f"bitunix futures account: no {MARGIN_COIN} row ({str(data)[:160]})")
    return row


def position_mode(env):
    """'one_way' | 'hedge' — read every time, never cached (a stale mode sends the wrong side)."""
    data = request(env, "GET", "/api/v1/futures/account/position_mode")
    raw = str((data or {}).get("positionMode") or "").upper() if isinstance(data, dict) else ""
    if raw not in _MODE_WORDS:
        raw = str(account_row(env).get("positionMode") or "").upper()
    if raw not in _MODE_WORDS:
        raise BitunixError(f"bitunix: position mode unreadable ({str(data)[:120]})")
    return _MODE_WORDS[raw]


_MODE_NAMES = {ONE_WAY: "單向持倉", HEDGE: "雙向持倉"}


def require_mode(env):
    """The account's position mode, refused unless its real-account run passed — on every read
    as well as every order (Bitget's rule): an account in a mode no run verified is never read
    into the portfolio, bound or traded on the other mode's measurements."""
    mode = position_mode(env)
    if mode not in VERIFIED_MODES:
        ok = "、".join(_MODE_NAMES[m] for m in sorted(VERIFIED_MODES)) or "（還沒有）"
        e = BitunixError(
            f"這個 Bitunix 帳戶是{_MODE_NAMES[mode]}，Blave 還沒驗證過 Bitunix 的{_MODE_NAMES[mode]}"
            f"（目前只支援{ok}）：請在 Bitunix App 把持倉模式改成{ok}後再連接", code=UNVERIFIED,
            kind=reject_token.KEY_PERMISSION)
        e.wont_clear = "mode"   # lib/portfolio._wont_clear: not the key's fault
        raise e
    return mode


def _wallet(row):
    """available + frozen (orders) + margin (positions): the USDT the account holds before PnL.
    bonus (a trading coupon) is not the user's money and is left out."""
    parts = [_num(row.get(k)) for k in ("available", "frozen", "margin")]
    if parts[0] is None:
        raise BitunixError(f"bitunix futures account: no available field ({str(row)[:160]})")
    return sum(p or 0.0 for p in parts)


def get_equity(env: dict) -> dict:
    """Equity of the futures account (the one orders go to) = available + frozen + margin +
    crossUnrealizedPNL + isolationUnrealizedPNL. 'accounts' adds the spot wallet's USDT / USDC,
    best-effort (a key that cannot read spot keeps its futures number); spot coins are priced in
    get_holdings only — one public call per coin is too many for every equity read."""
    require_mode(env)
    row = account_row(env)
    equity = _wallet(row) + (_num(row.get("crossUnrealizedPNL")) or 0.0) \
        + (_num(row.get("isolationUnrealizedPNL")) or 0.0)
    accounts = {"futures": round(equity, 8)}
    try:
        spot = sum(h["usdt_value"] for h in _spot_holdings(env, price=False) if h["usdt_value"])
        accounts["spot"] = round(spot, 8)
    except Exception:
        pass
    return {"equity": equity, "currency": "USDT", "accounts": accounts}


def position_margin(env):
    """Margin the open positions hold, cross and isolated (measured on both); not what open orders hold (`frozen`). None = not
    in the reply. Asked when the position list is empty, to tell an empty account from an empty answer."""
    return _num(account_row(env).get("margin"))


def position_rows(env, symbol=None):
    """This account's pending position rows (never a sub-account's), raw. An empty account answers
    [] (measured, R3 2026-11-28); a reply with no data raises: read as flat it would re-buy on top
    of a live position (or strip its TP/SL)."""
    params = {"includeSubAccounts": False}
    if symbol:
        params["symbol"] = symbol
    data = request(env, "GET", "/api/v1/futures/position/get_pending_positions", params)
    if not isinstance(data, list):
        raise BitunixError(f"bitunix pending positions: expected a list, got {str(data)[:120]}")
    return own_rows(env, data)


_uid_cache = {}


def own_uid(env):
    """This key's uid (user/info), once per process per key."""
    key = env.get("BITUNIX_API_KEY") or ""
    if key not in _uid_cache:
        _uid_cache[key] = get_account_id(env)
    return _uid_cache[key]


def own_rows(env, rows):
    """The rows, checked to be this account's: subAccountId empty, or this key's own uid (the main
    account's own rows carry it — measured). A row naming any other id RAISES, never dropped: the
    request asked for no sub-accounts, so a foreign id means the reply is not what this lib
    understands (a sub-account key's own rows may carry its own id while user/info answers the
    master's) — dropping it once read a live position as flat. The uid is read only when some
    row names one; unreadable → raise."""
    rows = [r for r in rows if isinstance(r, dict)]
    if not any(r.get("subAccountId") not in (None, "", 0, "0") for r in rows):
        return rows
    uid = own_uid(env)
    foreign = sorted({str(r.get("subAccountId")) for r in rows
                      if r.get("subAccountId") not in (None, "", 0, "0") and str(r.get("subAccountId")) != uid})
    if foreign:
        raise BitunixError(f"bitunix: rows of account(s) {foreign} in a reply for uid {uid} (sub-accounts were not "
                           f"asked for) — not read; a sub-account key is not supported yet")
    return rows


# a pending position's `side`: the docs say LONG / SHORT, a live hedge long answered "BUY"
# (2026-11-29) — the leg's direction either way. This is the POSITION's side only: an order's or
# a fill's `side` is the trade direction (a hedge close of a long is BUY too) and never goes here.
_POSITION_SIDES = {"LONG": "long", "BUY": "long", "SHORT": "short", "SELL": "short"}


def position_side(p):
    """'long' | 'short' of one pending-position row; any other value raises."""
    side = _POSITION_SIDES.get(str(p.get("side") or "").strip().upper())
    if side is None:
        raise BitunixError(f"bitunix position {p.get('symbol')}: unknown side {p.get('side')!r}")
    return side


def mark_prices(symbols=None):
    """{symbol: markPrice} off the public tickers (one call)."""
    params = {"symbols": ",".join(sorted(symbols))} if symbols else None
    rows = _public("/api/v1/futures/market/tickers", params) or []
    out = {}
    for t in rows:
        px = _num(t.get("markPrice")) if isinstance(t, dict) else None
        if px and px > 0:
            out[str(t.get("symbol") or "").upper()] = px
    return out


def get_positions(env: dict) -> list:
    """Open positions, one row per leg (hedge: a symbol can hold LONG and SHORT at once —
    lib.venue_wiring nets them). Symbols are already canonical (BTCUSDT); sizes base coin.
    mark_price comes from the public tickers (position rows carry none)."""
    require_mode(env)
    rows = []
    for p in position_rows(env):
        qty = abs(_num(p.get("qty")) or 0.0)
        if qty == 0:
            continue
        rows.append((p, qty, position_side(p)))
    if not rows:
        return []
    marks = mark_prices({str(p.get("symbol") or "").upper() for p, _, _ in rows})
    out = []
    for p, qty, side in rows:
        sym = str(p.get("symbol") or "").upper()
        mark = marks.get(sym)
        # a non-zero position we cannot value must raise, never be skipped:
        # a dropped row reads as flat and the reconciler re-buys on top of it
        if not mark:
            raise BitunixError(f"bitunix position {sym}: no mark price on a non-zero position")
        out.append({
            "symbol": sym,
            "side": side,
            "size": qty,
            "mark_price": mark,
            "entry_price": _opt(p.get("avgOpenPrice"), positive=True),
            "unrealized_pnl": _opt(p.get("unrealizedPNL")),
            "margin": _opt(p.get("margin"), positive=True),
            "leverage": _opt(p.get("leverage"), positive=True),
        })
    return out


# ── spot wallet (display only) ───────────────────────────────────────────────

_STABLE = {"USDT": 1.0, "USDC": 1.0}
_PRICED_MAX = 40  # one public call per coin: past this, the rest are listed unpriced


def _spot_price(coin):
    try:
        px = _num(_public("/api/spot/v1/market/last_price", {"symbol": f"{coin}USDT"}, host=SPOT_HOST))
    except Exception:
        return None
    return px if px and px > 0 else None


def _spot_holdings(env, price=True):
    data = request(env, "GET", "/api/spot/v1/user/account", host=SPOT_HOST)
    if data is None:
        return []
    if not isinstance(data, list):
        raise BitunixError(f"bitunix spot account: expected a list, got {str(data)[:120]}")
    out, priced = [], 0
    for c in data:
        if not isinstance(c, dict):
            continue
        amount = (_num(c.get("balance")) or 0.0) + (_num(c.get("balanceLocked")) or 0.0)
        if amount == 0:
            continue
        asset = str(c.get("coin") or "").upper()
        if asset in _STABLE:
            value = amount * _STABLE[asset]
        elif price and priced < _PRICED_MAX:
            priced += 1
            px = _spot_price(asset)
            value = amount * px if px else None
        else:
            value = None
        out.append({"asset": asset, "amount": amount, "usdt_value": value, "wallet": "spot"})
    return out


def get_holdings(env: dict) -> list:
    """Coins held across the futures and spot wallets — DISPLAY ONLY, never positions. A coin
    with no live price is still LISTED (usdt_value None); dust under 0.1 USDT is dropped."""
    out = []
    wallet = _wallet(account_row(env))
    if wallet:
        out.append({"asset": MARGIN_COIN, "amount": wallet, "usdt_value": wallet, "wallet": "futures"})
    out += _spot_holdings(env)
    out = [h for h in out if h["usdt_value"] is None or h["usdt_value"] >= 0.1]
    out.sort(key=lambda h: (h["usdt_value"] is not None, h["usdt_value"] or 0), reverse=True)
    return out


# ── fund flows ───────────────────────────────────────────────────────────────

_FLOW_WINDOW_S = 30 * 24 * 3600
_FLOW_PAGE = 100
_FLOW_MAX_ROWS = 5000


def _flow_page(env, kind, body):
    """One history page — reads, though both are POSTs (the paths are literal for
    tests/check_restart_stop_order_gate.py's account-lib scan)."""
    if kind == "deposit":
        return request(env, "POST", "/api/spot/v1/deposit/page", body, host=SPOT_HOST)
    return request(env, "POST", "/api/spot/v1/withdraw_transfer/page", body, host=SPOT_HOST)


def _flow_rows(env, path, kind, start_ms, end_ms):
    """Rows of one type in [start_ms, end_ms], newest first. No cursor is documented: a full
    page moves the window's end to just before its oldest row."""
    seen = 0
    while end_ms >= start_ms:
        rows = _flow_page(env, kind, {"type": kind, "startTime": start_ms, "endTime": end_ms,
                                      "limit": _FLOW_PAGE}) or []
        if not isinstance(rows, list):
            raise BitunixError(f"bitunix {path}: expected a list, got {str(rows)[:120]}")
        for r in rows:
            yield r
        seen += len(rows)
        if len(rows) < _FLOW_PAGE or seen >= _FLOW_MAX_ROWS:
            return
        oldest = min(int(r.get("ctime") or end_ms) for r in rows)
        if oldest - 1 >= end_ms:
            return
        end_ms = oldest - 1


def get_flows(env: dict, since: int) -> list:
    """Completed ON-CHAIN deposits / withdrawals since `since` (epoch secs):
    [{'ts', 'direction' 'in'/'out', 'currency', 'amount' (positive), 'txid'}], ascending.

    Both history endpoints also list transfers to / from another Bitunix user
    (inside_transfer_in / inside_transfer_out); they are asked away by `type` and dropped again
    by each row's own type, so a reply that ignored the filter still cannot pass one through.
    Spot↔futures moves are not in either list. Status 'success' only.
    A withdrawal's `amount` is what the receiver got and `fee` is charged on top: the out leg
    reports amount + fee when the fee is in the same coin (docs, unmeasured). ctime is UTC ms."""
    now = int(time.time())
    since = max(int(since), now - 730 * 24 * 3600)
    flows, seen_ids = [], set()
    for path, kind, direction in (("/api/spot/v1/deposit/page", "deposit", "in"),
                                  ("/api/spot/v1/withdraw_transfer/page", "withdraw", "out")):
        start = since
        while start <= now:
            end = min(start + _FLOW_WINDOW_S, now)
            for r in _flow_rows(env, path, kind, start * 1000, end * 1000 + 999):
                if str(r.get("type") or "") != kind or str(r.get("status") or "").lower() != "success":
                    continue
                rid = (direction, str(r.get("id") or ""))
                if rid[1] and rid in seen_ids:
                    continue
                seen_ids.add(rid)
                coin = str(r.get("coin") or "").upper()
                amount = abs(_num(r.get("amount")) or 0.0)
                if direction == "out":
                    fee_coin = str(r.get("feeCoin") or coin).upper()
                    if fee_coin == coin:
                        amount += abs(_num(r.get("fee")) or 0.0)
                ts = int(_num(r.get("ctime")) or 0) // 1000
                if amount == 0 or ts == 0:
                    continue
                flows.append({"ts": ts, "direction": direction, "currency": coin, "amount": amount,
                              "txid": r.get("transactionHash") or str(r.get("id") or "")})
            start = end + 1
    flows.sort(key=lambda f: f["ts"])
    return flows


def get_account_id(env: dict) -> str:
    """The Bitunix uid behind the key (spot user/info). A sub-account key answers its master
    account's uid (docs), so a key swapped between a master and its sub-account is not seen."""
    data = request(env, "GET", "/api/spot/v1/user/info", host=SPOT_HOST)
    uid = (data or {}).get("uid") if isinstance(data, dict) else None
    if uid in (None, ""):
        raise BitunixError("bitunix user/info returned no uid")
    return str(uid)


def classify(exc) -> str:
    """lib.venue_errors TRANSIENT / CREDENTIAL / UNKNOWN for a failed read (this lib's errors
    and lib/order_bitunix's). The gate's own refusal is UNKNOWN: nothing was sent."""
    if venue_errors is None:
        return None
    return venue_errors.classify(exc, getattr(exc, "code", None), None,
                                 _TRANSIENT, _CREDENTIAL, _UNKNOWN)
