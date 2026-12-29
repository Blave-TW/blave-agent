"""
CoinW account library — USDT-margined perpetual (futures) equity and positions, plus the
display-only spot holdings and on-chain deposit / withdrawal history.

Discovered by filename (lib.account_coinw.get_equity / get_positions). Credentials:
COINW_API_KEY / COINW_SECRET_KEY in .env (the names a key bound through 其他交易所 already
gets). Companion to lib/order_coinw.py, which signs through this file.

Sources: the official docs (coinw.com/api-doc, read 2026-12-23), the public endpoints, measured the
same day, and signed calls on a real account since 2026-12-25 (tests/live_coinw_verify.py). A statement
says "measured" where one of the two showed it; every other one is the docs'. The split layout has not
been tried. While lib/venue_traits' coinw row lists no verified margin mode this lib signs nothing.

Broker attribution: none. The order field thirdAppId is for CoinW's brokers only and Blave has none,
so it is not sent.

CoinW facts this lib relies on:
- one host. Futures: header sign = base64(HMAC_SHA256(secret, timestamp_ms + METHOD + path + x)),
  x = "?k=v&…" for a GET with params, the JSON body otherwise; the signed text must be the sent bytes.
- spot and fund history are POST /api/v1/private?command=X, signed another way: HMAC_SHA256 hex,
  upper case, over the sorted "k=v&…" of the params, api_key, timestamp, nonce and command, all sent in
  the query (docs' sample; an SDK signs MD5 with the secret appended instead — C1 tells which).
- most errors are HTTP 200 + a non-zero code (spot: anything but "200"); the text is in `msg` or `message`.
- instruments are named BTC / 1000PEPE / BTC_USDC. The `base` of BTC and BTC_USDC is the same "btc",
  so a contract is looked up by name, never by base (measured).
- quantities are contracts: oneLotSize coins each, whole numbers (minSize 1 on all 355, measured).
- a position row's id is the position id. Merged layout = one row per symbol and side; split layout =
  one per order. Copy-trade and strategy-square positions are in the list too, and the API cannot close
  them. No field is known to mark them.
- the funding wallet has no balance endpoint: Blave cannot see it.
"""

import base64
import hashlib
import hmac
import json
import math
import re
import threading
import time
import uuid
from decimal import Decimal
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

HOST = "https://api.coinw.com"
# THE gate (venue-onboarding §3): the MARGIN modes whose real-account run passed, read from
# lib/venue_traits' coinw row. Empty = no private call of either lib is signed. An account in another
# mode is refused at the connect and on every entry; its closes always go.
# tests/live_coinw_verify.py widens it for its own process only.
VERIFIED_MODES = frozenset(venue_traits.verified_modes("coinw")) if venue_traits else frozenset()
UNVERIFIED = "unverified"
SPLIT = "split_layout"
SPLIT_TAG = f"[coinw_{SPLIT}]"   # what the pages know this refusal by (never by the words), as [bitget_copy_trading_key]
ISOLATED, CROSS = "isolated", "cross"
_MODELS = {"0": ISOLATED, "1": CROSS}
_MODE_NAMES = {ISOLATED: "逐倉", CROSS: "全倉"}

RATE_LIMITED = "29001"   # refused before it was taken; "429" is CoinW's gateway and says nothing either way
NOT_FOUND = "9012"
# Docs' error page, and 9008: an entry of more than the free balance pays for (measured 2026-12-28, cross margin); below the minimum and the
# settlement refusal are not known (C8, C12)
REJECT_CODES = {"9008": reject_token.INSUFFICIENT_MARGIN, "9111": reject_token.SYMBOL_UNAVAILABLE, "5004": reject_token.SYMBOL_UNAVAILABLE}
_TRANSIENT = {"1", "500", "429", RATE_LIMITED}
_CREDENTIAL = {"6000", "6001", "6003"}
_UNKNOWN = {UNVERIFIED}
_CREDENTIAL_HINT = {
    "6000": "the API key is not accepted",
    "6001": "signature rejected — the secret does not match the key",
    "6003": "the key's permissions do not allow this call (futures trading is a separate permission)",
}


class CoinwError(Exception):
    """code = CoinW's code (str), http_status = HTTP status — classify() and lib/order_coinw read them."""

    def __init__(self, msg, code=None, http_status=None, kind=None):
        code = None if code is None else str(code)
        kind = kind or reject_token.from_code(code, REJECT_CODES, _CREDENTIAL)
        super().__init__(reject_token.tag(kind, msg))
        self.code = code
        self.http_status = http_status


def _creds(env):
    api_key, secret = env.get("COINW_API_KEY"), env.get("COINW_SECRET_KEY")
    if not api_key or not secret:
        raise ValueError("COINW_API_KEY / COINW_SECRET_KEY missing from .env")
    return api_key, secret


# ── pacing ───────────────────────────────────────────────────────────────────

# Seconds between two calls of one endpoint in this process, from each endpoint's documented limit.
# Over the limit costs more than the wait: 60 errors in 10 s slow the whole account down, then ban it.
_GAP_S = {"/v1/perpum/orders/history": 0.4, "/v1/perpumPublic/depth": 0.2, "/v1/perpum/TPSL": 0.2,
          "/v1/perpum/addTpsl": 0.2, "/v1/perpum/positions/type": 0.2, "/v1/perpum/account/getUserAssets": 0.4,
          "/v1/perpum/instruments": 0.2, "/v1/perpumPublic/tickers": 0.2, "/v1/perpumPublic/ticker": 0.2,
          "/v1/perpumPublic/klines": 0.2,
          "/api/v1/private": 0.4}
_DEFAULT_GAP_S = 0.1
_next_at = {}
_pace_lock = threading.RLock()   # a signal between taking it and using it leaves it taken: its own thread still gets in


def _pace(path):
    gap = _GAP_S.get(path, _DEFAULT_GAP_S)
    with _pace_lock:
        now = time.monotonic()
        at = max(now, _next_at.get(path, 0.0))
        _next_at[path] = at + gap
    if at > now:
        time.sleep(at - now)


# ── signing and transport ────────────────────────────────────────────────────

def gate():
    """Raise unless some margin mode is verified (lib/venue_traits)."""
    if not VERIFIED_MODES:
        raise CoinwError("CoinW is not supported yet: its libs have not passed a real-account run "
                         "(lib/venue_traits coinw verified_modes is empty) — nothing was sent", code=UNVERIFIED)


def _wire(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def query_string(params):
    """The GET query, as signed and as sent."""
    return "&".join(f"{k}={quote(_wire(v), safe=',_-')}" for k, v in (params or {}).items() if v is not None)


def body_string(params):
    return json.dumps(params or {}, separators=(",", ":"), ensure_ascii=False)


def sign(secret, timestamp, method, path, tail=""):
    return base64.b64encode(hmac.new(secret.encode(), f"{timestamp}{method}{path}{tail}".encode(),
                                     hashlib.sha256).digest()).decode()


def sign_spot(secret, params):
    text = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest().upper()


def _redact(env, msg):
    for name in ("COINW_API_KEY", "COINW_SECRET_KEY"):
        if env.get(name):
            msg = msg.replace(env[name], "***")
    return msg


def error_of(env, r, path, ok="0"):
    """CoinwError for a failed reply, else None (the reply's data is then the caller's)."""
    try:
        body = r.json()
    except ValueError:
        return CoinwError(f"coinw {path}: HTTP {r.status_code}, not JSON ({_redact(env, r.text[:400])[:120]})", http_status=r.status_code)
    if not isinstance(body, dict):
        return CoinwError(f"coinw {path}: unexpected reply {str(body)[:120]}", http_status=r.status_code)
    code = body.get("code")
    if r.status_code < 400 and str(code) == ok:
        return None
    msg = _redact(env, str(body.get("msg") or body.get("message") or ""))
    hint = _CREDENTIAL_HINT.get(str(code))
    return CoinwError(f"coinw {path} code={code}: {msg}" + (f" ({hint})" if hint else ""),
                      code=code, http_status=r.status_code)


def send(env, method, path, params=None, timeout=10):
    """One signed futures request, the raw requests.Response."""
    gate()
    api_key, secret = _creds(env)
    method = method.upper()
    ts = str(int(time.time() * 1000))
    url, data = f"{HOST}{path}", None
    if method == "GET":
        q = query_string(params)
        tail = f"?{q}" if q else ""
        url += tail
    else:
        tail = body_string(params)
        data = tail.encode()
    headers = {"sign": sign(secret, ts, method, path, tail), "api_key": api_key, "timestamp": ts,
               "Content-type": "application/json"}
    _pace(path)
    t0 = time.time()
    r = requests.request(method, url, headers=headers, data=data, timeout=timeout)
    _note_clock(r, t0, time.time())
    return r


_clock = {"ahead": 0.0}


def _note_clock(r, t0, t1):
    try:
        if t1 - t0 < 3:   # the header has whole seconds
            _clock["ahead"] = parsedate_to_datetime(r.headers["Date"]).timestamp() + 0.5 - (t0 + t1) / 2
    except Exception:
        pass


def clock_ahead():
    """Seconds CoinW's clock is ahead of this computer's by its last signed reply, to about a second. 0.0 = not known."""
    return _clock["ahead"]


READ_TRIES = 3


def _read(env, path, go, ok="0"):
    """A read's data; the rate limit and a dropped connection are tried again, READ_TRIES in all."""
    for attempt in range(READ_TRIES):
        last = attempt == READ_TRIES - 1
        try:
            r = go()
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            if last:
                raise
            time.sleep(1 + attempt)
            continue
        err = error_of(env, r, path, ok)
        if err is None:
            return r.json().get("data")
        if last or not (err.code == RATE_LIMITED or r.status_code >= 500):
            if venue_errors:
                venue_errors.tag(err, err.code, r.status_code)
            raise err
        time.sleep(1 + attempt)


def request(env, path, params=None, timeout=10):
    """Signed futures READ: data on success, CoinwError otherwise."""
    return _read(env, path, lambda: send(env, "GET", path, params, timeout))


def spot_request(env, command, params=None):
    """Signed READ on the spot side (`command` names it; a POST by CoinW's convention)."""
    return _spot("POST", "/api/v1/private", env, command, params)


def _spot(method, path, env, command, params):
    """The key and its signature travel in the URL there, so an error from requests (which quotes the URL) is raised
    again without it."""
    gate()
    api_key, secret = _creds(env)

    def go():
        q = {**(params or {}), "api_key": api_key, "timestamp": str(int(time.time() * 1000)),
             "nonce": str(uuid.uuid4())}
        q["sign"] = sign_spot(secret, {**q, "command": command})
        url = f"{HOST}{path}?command={command}&" + "&".join(f"{k}={quote(str(v), safe='')}" for k, v in q.items())
        _pace(path)
        try:
            return requests.request(method, url, headers={"Content-type": "application/json"}, timeout=10)
        except requests.exceptions.Timeout:
            raise requests.exceptions.Timeout(f"coinw {command}: timed out") from None
        except requests.exceptions.RequestException as e:
            raise requests.exceptions.ConnectionError(f"coinw {command}: {type(e).__name__}") from None
    return _read(env, f"{path} {command}", go, ok="200")


def _public(path, params=None):
    def go():
        _pace(path)
        return requests.get(f"{HOST}{path}", params=params, timeout=10)
    return _read({}, path, go)


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _opt(v, positive=False):
    """A display-only detail as float or None (never 0 for unknown); never raises."""
    f = _num(v)
    return None if f is None or (positive and f <= 0) else f


def dec(v):
    """Decimal of a venue number, 0 for none; the 12 digits drop a float's own noise."""
    f = _num(v)
    return Decimal(f"{f:.12g}") if f else Decimal(0)


# ── contracts ────────────────────────────────────────────────────────────────

INSTRUMENT_TTL_S = 3600
_instruments = {}   # name → (read at, row)


def instrument(name):
    """The contract's row by its own name (BTC, BTC_USDC), cached. Raises symbol_unavailable when there is none."""
    name = str(name).upper()
    hit = _instruments.get(name)
    if hit and time.time() - hit[0] < INSTRUMENT_TTL_S:
        return hit[1]
    rows = _public("/v1/perpum/instruments", {"name": name}) or []
    row = next((r for r in rows if isinstance(r, dict) and str(r.get("name") or "").upper() == name), None)
    if row is None:
        raise CoinwError(f"coinw: no contract {name}", kind=reject_token.SYMBOL_UNAVAILABLE)
    if not dec(row.get("oneLotSize")) > 0:
        raise CoinwError(f"coinw {name}: contract size unreadable ({row.get('oneLotSize')!r})")
    _instruments[name] = (time.time(), row)
    return row


def lot(name):
    return dec(instrument(name)["oneLotSize"])


def canonical(name):
    """BTC → BTCUSDT, BTC_USDC → BTCUSDC."""
    name = str(name or "").upper()
    return name.replace("_", "") if "_" in name else f"{name}USDT"


def fair_prices():
    """{canonical symbol: price} off the public tickers (one call): fair_price — the last trade or one a few seconds
    before it, not the mark price — else the last trade."""
    out = {}
    for t in _public("/v1/perpumPublic/tickers") or []:
        px = _opt(t.get("fair_price"), True) or _opt(t.get("last_price"), True) if isinstance(t, dict) else None
        if px:
            out[str(t.get("name") or "").upper().replace("_", "")] = px
    return out


# ── futures account ──────────────────────────────────────────────────────────

def account_mode(env):
    """(margin mode 'isolated' | 'cross', split) — read every time: the user can change both in the app."""
    data = request(env, "/v1/perpum/positions/type")
    model = _MODELS.get(str((data or {}).get("positionModel"))) if isinstance(data, dict) else None
    layout = str(data.get("layout")) if isinstance(data, dict) else ""
    if model is None or layout not in ("0", "1"):
        raise CoinwError(f"coinw: margin mode unreadable ({str(data)[:120]})")
    return model, layout == "1"


def require_mode(env):
    """account_mode, refused for a new position (and at the connect) in a mode no real-account run verified and
    in the split layout, where one symbol and side is several positions. The key is fine and the exchange refused
    nothing: no key_permission tag, and a refused entry is tried again every few minutes, so the change in CoinW is enough."""
    model, split = account_mode(env)
    if split:
        e = CoinwError(f"這個 CoinW 帳戶是分倉模式 {SPLIT_TAG}，Blave 不支援：到 CoinW 把倉位模式改成合倉"
                       " (this CoinW account is in Split position mode: set it to Merge on CoinW)", code=UNVERIFIED)
        # on its order_errors row (lib.portfolio._book_rejection): only entries are held, by Blave
        e.route_held, e.route_held_why = "entry", SPLIT
    elif model not in VERIFIED_MODES:
        ok = sorted(VERIFIED_MODES)
        e = CoinwError(f"這個 CoinW 帳戶是{_MODE_NAMES[model]}，Blave 目前支援{'、'.join(_MODE_NAMES[m] for m in ok)}：到 CoinW 改保證金模式"
                       f" (this CoinW account is on {model} margin, Blave supports {' and '.join(ok)}: change it on CoinW)",
                       code=UNVERIFIED)
    else:
        return model
    e.no_backoff = True   # lib/portfolio._RejectBackoff: tried again every few minutes, never less often
    raise e


def check_bind(env):
    """What the first connect of an account must pass besides a readable equity (runtime/command_listener
    _local_real_key_gate, _cloud_key_check). Not asked when a connected account's key is replaced: without the new key
    Blave could not close what it holds there, and every entry asks require_mode anyway."""
    require_mode(env)


def _assets(env):
    data = request(env, "/v1/perpum/account/getUserAssets", {"quote": "usdt"})
    if not isinstance(data, dict) or _num(data.get("availableUsdt")) is None:
        raise CoinwError(f"coinw futures account: no availableUsdt ({str(data)[:160]})")
    return data


def _wallet(env, rows=None):
    """USDT in the futures account before unrealised PnL. almightyGold (a trading coupon) is not the user's money.
    Cross: availableUsdt is the whole of it, what positions use included (measured: 100 less the fee, to the last digit, with
    alMargin 1.23 beside it; that alFreeze is inside too is inferred). Isolated: the docs' fields added up, not measured."""
    row = _assets(env)
    parts = [_num(row.get(k)) for k in ("availableUsdt", "alMargin", "alFreeze")]
    if None in parts:
        raise CoinwError(f"coinw futures account: a part of the balance is unreadable ({str(row)[:160]})")
    if not (parts[1] or parts[2]):
        return parts[0]
    rows = position_rows(env) if rows is None else rows
    modes = {_MODELS.get(str(r.get("positionModel"))) for r in rows if "_" not in str(r["instrument"])} or {account_mode(env)[0]}
    if modes == {CROSS}:
        return parts[0]
    if modes != {ISOLATED}:
        raise CoinwError("coinw futures account: positions of both margin modes, or of one this lib cannot read — balance not known")
    return sum(parts)


def get_equity(env: dict) -> dict:
    """Equity of the futures account (the one orders go to) = _wallet + unrealised PnL. 'accounts' adds the spot
    wallet's stablecoins, best-effort. The funding wallet has no endpoint and is not listed, rather than shown as 0."""
    pnl, rows = 0.0, position_rows(env)
    for r in rows:
        if "_" in str(r.get("instrument") or ""):
            continue   # a USDC contract's PnL is not in this USDT account
        v = _num(r.get("profitUnreal"))
        if v is None:
            raise CoinwError(f"coinw position {r.get('instrument')}: no profitUnreal — equity not known")
        pnl += v
    equity = _wallet(env, rows) + pnl
    out = {"equity": equity, "currency": "USDT", "accounts": {"futures": round(equity, 8)}}
    try:
        out["accounts"]["spot"] = round(sum(h["usdt_value"] or 0.0 for h in _spot_holdings(env, {})), 8)
    except Exception:
        out["accounts_partial"] = True   # the total is futures only this read, not the whole account
    return out


def position_rows(env, name=None):
    """Open position rows, raw. A reply with no list raises: read as flat it would re-buy on top of a live position."""
    data = (request(env, "/v1/perpum/positions", {"instrument": name}) if name
            else request(env, "/v1/perpum/positions/all"))
    if not isinstance(data, list):
        raise CoinwError(f"coinw positions: expected a list, got {str(data)[:120]}")
    out = []
    for r in data:
        if not isinstance(r, dict) or _num(r.get("currentPiece")) is None or not r.get("instrument") \
                or r.get("id") in (None, "") or str(r.get("direction")).lower() not in ("long", "short"):
            raise CoinwError(f"coinw positions: a row this lib cannot read ({str(r)[:160]})")
        if dec(r["currentPiece"]) > 0 and (name is None or str(r["instrument"]).upper() == name):
            out.append(r)
    return out


SHORT_READS, SHORT_GAP_S = 5, 1.0


def until_not_short(rows, short, read):
    """`rows` as read, or while `short(rows)` read again, SHORT_READS times at most, SHORT_GAP_S apart: CoinW's list may be
    behind (an entry showed in it after 0.7 s, measured once), and what a close is sized by is then left on the account. Still
    short after that = the account does hold less, as far as anything here can tell."""
    for _ in range(SHORT_READS):
        if not short(rows):
            break
        time.sleep(SHORT_GAP_S)
        rows = read()
    return rows


def short_of(rows, need):
    """Do get_positions' rows show less than `need` ({(symbol, side): coin})?"""
    held = {}
    for r in rows or []:
        held[r["symbol"], r["side"]] = held.get((r["symbol"], r["side"]), 0.0) + r["size"]
    return any(held.get(k, 0.0) < n * (1 - 1e-9) for k, n in need.items())


def positions_for_close(env, rows, need):
    """`rows` (get_positions), read again while they show less than `need` (until_not_short)."""
    return until_not_short(rows, lambda now: short_of(now, need), lambda: get_positions(env))


def still_open(env, symbol, side):
    """The list shows no position on that side: more was opened than closed on one all the same, by positions/history. Of 19 that ended on
    2026-12-28 the two were equal in all, 0.8 s at most after the position left the list. Raises when that cannot be read."""
    data = request(env, "/v1/perpum/positions/history", {"instrument": str(symbol).upper().removesuffix("USDT")})
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise CoinwError(f"coinw positions/history: no rows in the reply ({str(data)[:120]})")
    left = {}
    for r in rows:
        if str(r.get("direction")).lower() == side:
            n, pid = _num(r.get("tradePiece")), str(r.get("openId"))
            left[pid] = None if n is None or left.get(pid, 0) is None else left.get(pid, 0) + (n if str(r.get("status")).lower() == "open" else -n)
    return any(n and n > 0 for n in left.values())


def get_positions(env: dict) -> list:
    """Open positions, sizes in coin, ONE row per symbol and side: the split layout and copy trading give several,
    and manager/flatten closes the book's quantity once per row. USDC contracts are listed (BTCUSDC) to be seen;
    lib/order_coinw trades USDT ones only."""
    legs = {}
    for r in position_rows(env):
        name = str(r["instrument"]).upper()
        legs.setdefault((name, str(r["direction"]).lower()), []).append(r)
    if not legs:
        return []
    marks = fair_prices()
    out = []
    for (name, side), rows in legs.items():
        sym = canonical(name)
        mark = marks.get(sym)
        # a position we cannot value must raise, never be skipped: a dropped row reads as flat
        if not mark:
            raise CoinwError(f"coinw position {sym}: no price on a non-zero position")
        pieces = sum(dec(r["currentPiece"]) for r in rows)
        entries = [(_opt(r.get("openPrice"), True), dec(r["currentPiece"])) for r in rows]
        levs = {_opt(r.get("leverage"), True) for r in rows}
        pnl, margin = ([_opt(r.get(k)) for r in rows] for k in ("profitUnreal", "margin"))
        out.append({
            "symbol": sym,
            "side": side,
            "size": float(pieces * lot(name)),
            "mark_price": mark,
            "entry_price": (sum(px * float(n) for px, n in entries) / float(pieces)
                            if all(px for px, _ in entries) else None),
            "unrealized_pnl": None if None in pnl else sum(pnl),
            "margin": None if None in margin else sum(margin) or None,
            "leverage": levs.pop() if len(levs) == 1 else None,
        })
    return out


# ── spot wallet (display only) ───────────────────────────────────────────────

_STABLE = {"USDT": 1.0, "USDC": 1.0}
_COIN_RE = re.compile(r"[A-Z0-9]{1,20}")


def _spot_holdings(env, prices):
    data = spot_request(env, "returnCompleteBalances")
    if not isinstance(data, dict):
        raise CoinwError(f"coinw spot balances: expected an object, got {str(data)[:120]}")
    out = []
    for coin, row in data.items():
        coin = str(coin).upper()
        amount = sum(_num((row or {}).get(k)) or 0.0 for k in ("available", "onOrders")) if isinstance(row, dict) else 0
        if amount and _COIN_RE.fullmatch(coin):
            px = _STABLE.get(coin) or prices.get(f"{coin}USDT")
            out.append({"asset": coin, "amount": amount, "usdt_value": amount * px if px else None, "wallet": "spot"})
    return out


def get_holdings(env: dict) -> list:
    """Coins held across the futures and spot wallets — DISPLAY ONLY, never positions. Spot coins are priced at the
    perpetual of the same name; one without is still LISTED (usdt_value None). Dust under 0.1 USDT is dropped."""
    out = []
    wallet = _wallet(env)
    if wallet:
        out.append({"asset": "USDT", "amount": wallet, "usdt_value": wallet, "wallet": "futures"})
    try:
        prices = fair_prices()
    except Exception:
        prices = {}
    out += _spot_holdings(env, prices)
    out = [h for h in out if h["usdt_value"] is None or h["usdt_value"] >= 0.1]
    out.sort(key=lambda h: (h["usdt_value"] is not None, h["usdt_value"] or 0), reverse=True)
    return out


# ── fund flows ───────────────────────────────────────────────────────────────

FLOW_COINS = "USDT,USDC,BTC,ETH"
# The docs list withdrawal states only ("3: Withdrawal successful") while their own sample shows 4 on a deposit:
# which numbers mean completed is C3's to fill, as {"in": {...}, "out": {...}}. Until then _get_flows keeps its
# underscore: runtime/account_reader takes a lib without get_flows as "no flows sent".
FLOW_DONE = {}


def _get_flows(env: dict, since: int) -> list:
    """Completed ON-CHAIN deposits / withdrawals of FLOW_COINS since `since` (epoch secs), ascending:
    [{'ts', 'direction' 'in'/'out', 'currency', 'amount' (positive), 'txid'}]. Transfers to another CoinW user
    (dest internal_transfer) are not flows."""
    rows = spot_request(env, "returnDepositsWithdrawals", {"symbol": FLOW_COINS})
    if not isinstance(rows, list):
        raise CoinwError(f"coinw fund history: expected a list, got {str(rows)[:120]}")
    flows = {}
    for r in rows:
        direction = {"1": "in", "2": "out"}.get(str(r.get("side")))
        ts = int(_num(r.get("time")) or 0) // 1000
        amount = abs(_num(r.get("amount")) or 0.0)
        if (direction is None or str(r.get("dest")) != "on_chain" or ts < int(since) or not amount
                or str(r.get("status")) not in FLOW_DONE.get(direction, ())):
            continue
        rid = str(r.get("txid") or r.get("depositNumber") or f"{ts}:{amount}")
        flows[(direction, rid, ts)] = {"ts": ts, "direction": direction, "amount": amount, "txid": rid,
                                       "currency": str(r.get("currency") or "").upper()}
    return sorted(flows.values(), key=lambda f: f["ts"])


def get_account_id(env: dict) -> str:
    """The futures account's userId behind the key."""
    uid = _assets(env).get("userId")
    if uid in (None, "", 0):
        raise CoinwError("coinw futures account: no userId")
    return str(uid)


def classify(exc) -> str:
    """lib.venue_errors TRANSIENT / CREDENTIAL / UNKNOWN for a failed read. The gate's own refusal is UNKNOWN:
    nothing was sent."""
    if venue_errors is None:
        return None
    return venue_errors.classify(exc, getattr(exc, "code", None), None, _TRANSIENT, _CREDENTIAL, _UNKNOWN)
