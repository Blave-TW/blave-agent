"""
KuCoin account library — USDT-margined perpetual (futures) equity and positions of a CLASSIC account, plus the
display-only wallets; also the signed transport lib/order_kucoin.py sends through.

Discovered by filename (lib.account_kucoin.get_equity / get_positions). Credentials: KUCOIN_API_KEY /
KUCOIN_SECRET_KEY / KUCOIN_PASSPHRASE in .env (what the web form has always written; the public skill's own names
are another program's and are not read).

Sources: the official docs (kucoin.com/docs-new, read 2026-12-29), the public endpoints, and a real account
(tests/live_kucoin_verify.py, 2026-12-30). While lib/venue_traits' kucoin row lists no verified margin mode this lib
signs nothing.

KuCoin facts this lib relies on:
- two hosts. Futures orders, positions and the futures account: api-futures.kucoin.com. The key's own record, the
  account type and the other wallets: api.kucoin.com.
- KC-API-SIGN = base64(HMAC_SHA256(secret, timestamp_ms + METHOD + path?query + body)); the passphrase is sent as
  base64(HMAC_SHA256(secret, passphrase)). A timestamp more than 5 s off is refused (400002) before anything is done.
- success is code "200000"; an error is an HTTP 4xx with {"code", "msg"} (measured).
- a contract is <base>USDTM, bitcoin's base being XBT; quantities are whole contracts of `multiplier` coins each
  (`lotSize` is 1 everywhere and is not the coin size; measured).
- one-way or hedge is one setting of the account, cross or isolated one of each contract.
- broker attribution: four headers on every signed request, another pair of values for each host.
"""

import base64
import hashlib
import hmac
import json
import logging
import math
import time
from decimal import Decimal
from urllib.parse import urlencode

import requests

from lib import guard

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
                                                 "KEY_PERMISSION", "REDUCE_ONLY_REJECTED")})
try:
    from lib import venue_traits
except ImportError:  # half-updated workspace: no table → nothing verified → nothing signed
    venue_traits = None

FUTURES, MAIN = "https://api-futures.kucoin.com", "https://api.kucoin.com"
_MAIN_PATHS = ("/api/v1/user/", "/api/ua/", "/api/v1/accounts", "/api/v1/deposits", "/api/v1/withdrawals")
KEY_VERSION = "3"
# {host: (partner, its key)} — Blave's broker attribution (references/exchange-connect.md)
_PARTNER = {FUTURES: ("blaveFutures", "520815df-b324-4494-9bc8-b1015732b902"),
            MAIN: ("blave", "1c10e0c0-bc3e-4a18-ad53-e41e6df5f757")}
# THE gate (venue-onboarding §3): the MARGIN modes whose real-account run passed, read from lib/venue_traits' kucoin
# row. Empty = no private call of either lib is signed. tests/live_kucoin_verify.py widens it for its own process only.
VERIFIED_MODES = frozenset(venue_traits.verified_modes("kucoin")) if venue_traits else frozenset()
UNVERIFIED = "unverified"
MODE_UNSUPPORTED = "mode_unsupported"   # ours: an account or a key of a kind this lib does not trade
CLASSIC, UNIFIED = "classic", "unified"
# what the pages know a refused account or key by, never by the words
MODE_TAG = f"[kucoin_account_mode:{UNIFIED}]"
SITE_TAG, APP_TAG, EXPIRED_TAG, FUTURES_TAG, OLD_TAG, NEWER_TAG = (
    f"[kucoin_key_{k}]" for k in ("site", "third_party", "expired", "no_futures", "old", "newer"))

OK = "200000"
BAD_TIMESTAMP = "400002"
PARTNER_CODES = {"400200", "400201", "400202"}   # one of the four headers: nothing was done
RATE_LIMITED = {"429000", "200002"}
_TRANSIENT = RATE_LIMITED | {"300015", "300014", "300002", "1015", "500000"}
# missing header, key, passphrase, signature, IP, permission, frozen account (docs' error page)
_CREDENTIAL = {"400001", "400003", "400004", "400005", "400006", "400007", "411100"}
_UNKNOWN = {BAD_TIMESTAMP, UNVERIFIED, MODE_UNSUPPORTED} | PARTNER_CODES
# docs' error page, none measured
REJECT_CODES = {"300003": reject_token.INSUFFICIENT_MARGIN, "200003": reject_token.SYMBOL_UNAVAILABLE,
                "300009": reject_token.REDUCE_ONLY_REJECTED,
                "40010": getattr(reject_token, "REGION_BLOCKED", None)}   # identity, IP or phone of a region it takes no order from


class KucoinError(Exception):
    """code = KuCoin's code (str), http_status = HTTP status — classify() and lib/order_kucoin read them."""

    def __init__(self, msg, code=None, http_status=None, kind=None):
        code = None if code is None else str(code)
        kind = kind or reject_token.from_code(code, REJECT_CODES, _CREDENTIAL)
        if code == "400100" and "insufficient balance" in str(msg).lower():   # the one code says this and a bad parameter
            kind = kind or reject_token.INSUFFICIENT_MARGIN
        super().__init__(reject_token.tag(kind, msg))
        self.code = code
        self.http_status = http_status
        self.no_backoff = region_blocked(self)   # a TWAP ends at the first; how long entries wait is lib/portfolio's
        self.settling = code == "300015"   # nothing is taken until its settlement ends: lib/portfolio, lib/execute, manager/flatten, manager/close_symbol


def region_blocked(e):
    """KuCoin refused it for the region: the one place that says so."""
    return getattr(e, "code", None) == "40010"


def _creds(env):
    got = tuple(env.get(f"KUCOIN_{k}") for k in ("API_KEY", "SECRET_KEY", "PASSPHRASE"))
    if not all(got):
        raise ValueError("KUCOIN_API_KEY / KUCOIN_SECRET_KEY / KUCOIN_PASSPHRASE missing from .env")
    return got


# ── clock ────────────────────────────────────────────────────────────────────

SYNC_EVERY_S, SYNC_RETRY_S = 1800, 60
_clock = {"ms": 0, "next": 0.0}   # KuCoin's clock less this computer's; when it is asked again (monotonic)


def _now_ms():
    return int(time.time() * 1000) + _clock["ms"]


def sync_time():
    """Read KuCoin's clock. A failed read keeps the offset there was. True = read."""
    try:
        t0 = time.time()
        r = requests.get(f"{FUTURES}/api/v1/timestamp", timeout=5)
        t1 = time.time()
        _clock["ms"] = int(r.json()["data"]) - int((t0 + t1) / 2 * 1000)
    except Exception as e:
        logging.warning(f"kucoin: its clock could not be read ({type(e).__name__})")
        _clock["next"] = time.monotonic() + SYNC_RETRY_S
        return False
    _clock["next"] = time.monotonic() + SYNC_EVERY_S
    return True


# ── signing and transport ────────────────────────────────────────────────────

def gate():
    """Raise unless some margin mode is verified (lib/venue_traits)."""
    if not VERIFIED_MODES:
        raise KucoinError("KuCoin is not supported here yet (lib/venue_traits kucoin verified_modes is empty) — nothing "
                          "was sent", code=UNVERIFIED)


def host_of(path):
    return MAIN if path.startswith(_MAIN_PATHS) else FUTURES


def _b64(secret, text):
    return base64.b64encode(hmac.new(secret.encode(), text.encode(), hashlib.sha256).digest()).decode()


def request_path(path, params=None):
    """path?query exactly as signed and sent."""
    q = urlencode([(k, str(v)) for k, v in (params or {}).items() if v is not None])
    return f"{path}?{q}" if q else path


def headers(env, method, full_path, body="", partner=True):
    """The signed headers. partner=False leaves Blave's attribution out (PARTNER_CODES)."""
    gate()
    api_key, secret, passphrase = _creds(env)
    if time.monotonic() >= _clock["next"]:
        sync_time()
    ts = str(_now_ms())
    h = {"KC-API-KEY": api_key,
         "KC-API-SIGN": _b64(secret, f"{ts}{method.upper()}{full_path}{body}"),
         "KC-API-TIMESTAMP": ts,
         "KC-API-PASSPHRASE": _b64(secret, passphrase),
         "KC-API-KEY-VERSION": KEY_VERSION,
         "Content-Type": "application/json"}
    if partner:
        name, key = _PARTNER[host_of(full_path)]
        h.update({"KC-BROKER-NAME": name, "KC-API-PARTNER": name, "KC-API-PARTNER-VERIFY": "true",
                  "KC-API-PARTNER-SIGN": _b64(key, f"{ts}{name}{api_key}")})
    return h


def _redact(env, msg):
    for name in ("KUCOIN_API_KEY", "KUCOIN_SECRET_KEY", "KUCOIN_PASSPHRASE"):
        if env.get(name):
            msg = msg.replace(env[name], "***")
    return msg


def error_of(env, r, path):
    """KucoinError for a failed reply, else None. code None = the reply is not KuCoin's JSON (a gateway's page)."""
    try:
        body = r.json()
    except ValueError:
        return KucoinError(f"kucoin {path}: HTTP {r.status_code}, not JSON ({_redact(env, r.text[:400])[:120]})",
                           http_status=r.status_code)
    if not isinstance(body, dict) or body.get("code") is None:
        return KucoinError(f"kucoin {path}: unexpected reply {_redact(env, str(body))[:120]}", http_status=r.status_code)
    code = str(body["code"])
    if code == OK and r.status_code < 400:
        return None
    return KucoinError(f"kucoin {path} code={code}: {_redact(env, str(body.get('msg') or ''))}", code=code,
                       http_status=r.status_code)


def send(env, method, path, params=None, body=None, timeout=10, partner=True):
    """One signed request, no retry: the raw requests.Response. params go in the query, body (a dict) as JSON."""
    method = method.upper()
    full = request_path(path, params)
    data = json.dumps(body, separators=(",", ":")) if body is not None else ""
    return requests.request(method, f"{host_of(path)}{full}", headers=headers(env, method, full, data, partner),
                            data=data.encode() if data else None, timeout=timeout)


READ_TRIES = 3


def _busy(err):
    """KuCoin is asked again in a moment. 403 without a code of its own is its gateway's, for too many requests too (docs)."""
    return err.code in RATE_LIMITED or err.http_status == 429 or (err.http_status or 0) >= 500 or err.code is None and err.http_status == 403


def request(env, path, params=None, timeout=10, tries=READ_TRIES):
    """Signed READ: `data` on success, KucoinError otherwise. A dropped connection, the rate limit and a busy server are
    tried again, `tries` in all; a clock KuCoin calls wrong and a refused attribution once each on top."""
    partner, synced, attempt = True, False, 0
    while True:
        attempt += 1
        last = attempt >= tries
        try:
            r = send(env, "GET", path, params, timeout=timeout, partner=partner)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            if last:
                raise
            time.sleep(attempt)
            continue
        err = error_of(env, r, path)
        if err is None:
            return r.json().get("data")
        if err.code == BAD_TIMESTAMP and not synced:
            synced, attempt = True, attempt - 1
            sync_time()
            continue
        if err.code in PARTNER_CODES and partner:
            partner, attempt = False, attempt - 1
            guard.audit("partner_refused", venue="kucoin", path=path, code=err.code)
            continue
        if last or not _busy(err):
            raise err
        time.sleep(attempt)


def public(path, params=None):
    """Unsigned READ on the futures host."""
    for attempt in range(READ_TRIES):
        last = attempt == READ_TRIES - 1
        try:
            r = requests.get(f"{FUTURES}{request_path(path, params)}", timeout=10)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            if last:
                raise
            time.sleep(1 + attempt)
            continue
        err = error_of({}, r, path)
        if err is None:
            return r.json().get("data")
        if last or not _busy(err):
            raise err
        time.sleep(1 + attempt)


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

CONTRACTS_TTL_S = 3600
_contracts = {"at": 0.0, "rows": {}}
_BASE = {"XBT": "BTC"}   # KuCoin's name → everyone's


def _tradable(r):
    return (r.get("quoteCurrency") == "USDT" and r.get("settleCurrency") == "USDT" and r.get("type") == "FFWCSX"
            and dec(r.get("multiplier")) > 0)


def contracts(refresh=False):
    """{KuCoin's name: row} of every open USDT perpetual, read once an hour."""
    if refresh or not _contracts["rows"] or time.time() - _contracts["at"] >= CONTRACTS_TTL_S:
        rows = public("/api/v1/contracts/active")
        if not isinstance(rows, list):
            raise KucoinError(f"kucoin contracts: expected a list, got {str(rows)[:120]}")
        _contracts.update(at=time.time(), rows={str(r.get("symbol")): r for r in rows if isinstance(r, dict) and _tradable(r)})
    return _contracts["rows"]


def contract(vsym):
    """The row of one contract by KuCoin's name, one that is not open any more too (a position on it can still be closed).
    Raises symbol_unavailable when KuCoin has none, or it is not a USDT perpetual."""
    row = contracts().get(vsym)
    if row is None:
        try:
            row = public(f"/api/v1/contracts/{vsym}")
        except KucoinError as e:
            if e.code is None or e.code in _TRANSIENT or (e.http_status or 0) >= 500:
                raise
            row = None
        if not isinstance(row, dict) or not _tradable(row):
            raise KucoinError(f"kucoin: no USDT perpetual {vsym}", kind=reject_token.SYMBOL_UNAVAILABLE)
        _contracts["rows"][vsym] = row
    return row


def lot(vsym):
    """Coins in one contract."""
    return dec(contract(vsym)["multiplier"])


def canonical(vsym):
    """XBTUSDTM → BTCUSDT, ETHUSDTM → ETHUSDT."""
    row = _contracts["rows"].get(vsym)
    base = str((row or {}).get("baseCurrency") or str(vsym).removesuffix("USDTM")).upper()
    return f"{_BASE.get(base, base)}USDT"


# ── the account's own settings ───────────────────────────────────────────────

MODE_TTL_S = 3600
_mode = {"key": None, "mode": None, "at": 0.0}


def account_mode(env, refresh=False):
    """'classic' | 'unified'. Read when this process starts, once an hour, and again when lib/order_kucoin meets a code it
    does not know (forget_mode): the user can switch in the app, with no position and no order left."""
    key = env.get("KUCOIN_API_KEY")
    if refresh or _mode["mode"] is None or _mode["key"] != key or time.time() - _mode["at"] >= MODE_TTL_S:
        data = request(env, "/api/ua/v2/account/mode")
        mode = str((data or {}).get("selfAccountMode") or "").lower() if isinstance(data, dict) else ""
        if mode not in (CLASSIC, UNIFIED):
            raise KucoinError(f"kucoin: account type unreadable ({str(data)[:120]})")
        _mode.update(key=key, mode=mode, at=time.time())
    return _mode["mode"]


def forget_mode():
    _mode["mode"] = None


def _unsupported(tag, why):
    e = KucoinError(f"KuCoin {tag} {why}", code=MODE_UNSUPPORTED)
    e.no_backoff = True   # lib/portfolio._RejectBackoff: the user changes it on KuCoin and the next try goes through
    return e


def require_mode(env):
    """account_mode, refused for a new position and at the connect unless it is a classic one. Closes always go."""
    mode = account_mode(env)
    if mode != CLASSIC:
        raise _unsupported(MODE_TAG, "this account is a unified account; Blave trades classic accounts only. "
                                     "Switch it back to classic on KuCoin")
    return mode


EXPIRES_SOON_S = 14 * 86400


def key_info(env):
    data = request(env, "/api/v1/user/api-key")
    if not isinstance(data, dict) or data.get("uid") in (None, "", 0):
        raise KucoinError(f"kucoin api-key: no uid in the reply ({_redact(env, str(data))[:120]})")
    return data


def check_bind(env):
    """What the first connect of an account must pass besides a readable equity (runtime/command_listener
    _local_real_key_gate, _cloud_key_check). Not asked when a connected account's key is replaced: without the new key
    Blave could not close what it holds there."""
    info = key_info(env)
    if str(info.get("siteType") or "").lower() != "global":
        raise _unsupported(SITE_TAG, f"the key is from KuCoin's {info.get('siteType') or 'unnamed'} site; only the global site is supported")
    if info.get("thirdPartyApp"):
        raise _unsupported(APP_TAG, "the key was made for a third-party app and works from that app's IPs only; make one for API trading")
    left = _num(info.get("expiredAt"))
    if left is not None:
        left = left / 1000 - _now_ms() / 1000
        if left <= 0:
            raise _unsupported(EXPIRED_TAG, "the key has expired")
        if left < EXPIRES_SOON_S:
            logging.warning(f"kucoin: this key expires in {left / 86400:.0f} days")
    if "futures" not in {x.strip().lower() for x in str(info.get("permission") or "").split(",")}:
        raise _unsupported(FUTURES_TAG, "the key has no futures permission")
    version = info.get("apiVersion")
    if str(version) != KEY_VERSION:   # one that cannot be read: KuCoin answers otherwise than this lib knows, a newer one may
        old = _num(version) is not None and _num(version) < int(KEY_VERSION)
        raise _unsupported(OLD_TAG if old else NEWER_TAG, f"the key is of API version {version}, this lib signs version {KEY_VERSION}")
    require_mode(env)


def get_account_id(env: dict) -> str:
    """The UID behind the key (a sub-account has its own)."""
    return str(key_info(env)["uid"])


# ── futures account ──────────────────────────────────────────────────────────

_STABLE = {"USDT": 1.0, "USDC": 1.0}


def _overview(env):
    data = request(env, "/api/v1/account-overview", {"currency": "USDT"})   # without it KuCoin answers for bitcoin's
    if not isinstance(data, dict) or str(data.get("currency") or "").upper() != "USDT":
        raise KucoinError(f"kucoin futures account: not the USDT one ({str(data)[:160]})")
    return data


_WALLET = {"main": "funding", "trade": "spot"}   # KuCoin's name -> the one the pages know (docs: funding account, spot account)


def _wallets(env):
    """[(coin, amount, wallet)] outside the futures account."""
    rows = request(env, "/api/v1/accounts")
    if not isinstance(rows, list):
        raise KucoinError(f"kucoin accounts: expected a list, got {str(rows)[:120]}")
    out = []
    for r in rows:
        amount = _num(r.get("balance"))
        if amount and amount > 0:
            kind = str(r.get("type") or "main")
            out.append((str(r.get("currency") or "").upper(), amount, _WALLET.get(kind, kind)))
    return out


def get_equity(env: dict) -> dict:
    """Equity of the futures account's USDT (accountEquity: margin balance + unrealised PnL). 'accounts' adds the other
    wallets' stablecoins, best-effort: orders cannot use them."""
    row = _overview(env)
    equity = _num(row.get("accountEquity"))
    if equity is None:
        raise KucoinError(f"kucoin futures account: no accountEquity ({str(row)[:160]})")
    out = {"equity": equity, "currency": "USDT", "accounts": {"futures": round(equity, 8)}}
    try:
        for coin, amount, wallet in _wallets(env):
            if coin in _STABLE and wallet != "futures":
                out["accounts"][wallet] = round(out["accounts"].get(wallet, 0.0) + amount, 8)
    except Exception:
        out["accounts_partial"] = True
    return out


def position_rows(env, vsym=None):
    """Open positions on USDT perpetuals, KuCoin's own rows, `currentQty` a whole number of contracts (negative = short).
    A reply with no list raises: read as flat it would re-buy on top of a live position."""
    data = (request(env, "/api/v2/position", {"symbol": vsym}) if vsym
            else request(env, "/api/v1/positions", {"currency": "USDT"}))
    if not isinstance(data, list):
        raise KucoinError(f"kucoin positions: expected a list, got {str(data)[:120]}")
    out = []
    for r in data:
        qty = _num(r.get("currentQty")) if isinstance(r, dict) else None
        if qty is None or not r.get("symbol") or qty != int(qty):
            raise KucoinError(f"kucoin positions: a row this lib cannot read ({str(r)[:160]})")
        if qty and (vsym is None or r["symbol"] == vsym):
            out.append(r)
    return out


def side_of(row):
    """'long' | 'short'. A hedge account names it; the sign says it in one-way mode."""
    named = {"LONG": "long", "SHORT": "short"}.get(str(row.get("positionSide") or "").upper())
    return named or ("long" if float(row["currentQty"]) > 0 else "short")


SHORT_READS, SHORT_GAP_S = 5, 1.0


def until_not_short(rows, short, read):
    """`rows` as read, or while `short(rows)` read again, SHORT_READS times at most, SHORT_GAP_S apart: KuCoin's
    list shows an order 1.0 to 1.7 s after it left (measured), and what a close is sized by would then be left on the account."""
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


def still_open(env, symbol, side):
    """The list shows no position on that side: the contract's own page of positions does all the same."""
    rows = contracts()
    vsym = next((v for v in rows if canonical(v) == str(symbol).upper()), None)
    return vsym is not None and any(side_of(r) == side for r in position_rows(env, vsym))


def positions_for_close(env, rows, need):
    """`rows` (get_positions), read again while they show less than `need` (until_not_short)."""
    return until_not_short(rows, lambda now: short_of(now, need), lambda: get_positions(env))


def get_positions(env: dict) -> list:
    """Open positions, sizes in coin; in hedge mode a contract can have a long and a short row."""
    rows = position_rows(env)
    if rows:
        contracts()   # the names (canonical)
    out = []
    for r in rows:
        vsym = str(r["symbol"])
        mark = _opt(r.get("markPrice"), True)
        # a position we cannot value must raise, never be skipped: a dropped row reads as flat
        if not mark:
            raise KucoinError(f"kucoin position {vsym}: no markPrice on a non-zero position")
        out.append({
            "symbol": canonical(vsym),
            "side": side_of(r),
            "size": float(abs(dec(r["currentQty"])) * lot(vsym)),
            "mark_price": mark,
            "entry_price": _opt(r.get("avgEntryPrice"), True),
            "unrealized_pnl": _opt(r.get("unrealisedPnl")),
            "margin": _opt(r.get("posMargin"), True),
            "leverage": _opt(r.get("leverage"), True),
        })
    return out


def get_holdings(env: dict) -> list:
    """Coins held in the futures account and the other wallets — DISPLAY ONLY, never positions. Coins are priced at the
    perpetual of the same name; one without is still LISTED (usdt_value None). Dust under 0.1 USDT is dropped."""
    out = []
    wallet = _num(_overview(env).get("marginBalance"))
    if wallet:
        out.append({"asset": "USDT", "amount": wallet, "usdt_value": wallet, "wallet": "futures"})
    rows, prices = [r for r in _wallets(env) if r[2] != "futures"], {}
    if any(coin not in _STABLE for coin, _, _ in rows):
        try:
            prices = {str(r.get("baseCurrency") or "").upper(): _opt(r.get("markPrice"), True) for r in contracts(True).values()}
            prices["BTC"] = prices.get("XBT")
        except Exception:
            prices = {}
    for coin, amount, name in rows:
        px = _STABLE.get(coin) or prices.get(coin)
        out.append({"asset": coin, "amount": amount, "usdt_value": amount * px if px else None, "wallet": name})
    out = [h for h in out if h["usdt_value"] is None or h["usdt_value"] >= 0.1]
    out.sort(key=lambda h: (h["usdt_value"] is not None, h["usdt_value"] or 0), reverse=True)
    return out


# ── fund flows ───────────────────────────────────────────────────────────────

DAY_MS = 86400 * 1000


def _get_flows(env: dict, since: int) -> list:
    """What went into and out of the futures account's USDT since `since` (epoch secs), ascending: [{'ts', 'direction'
    'in'/'out', 'currency', 'amount' (positive), 'txid'}]. The equity is that account's alone, so a transfer from another
    wallet of the user's counts, and a deposit into one does not. Whether this record or the deposits' is the one that adds
    up is measured first (K3): until then the name keeps its underscore, which runtime/account_reader takes as "no flows"."""
    out, start, now = {}, int(since) * 1000, _now_ms()
    while start < now:
        end = min(start + DAY_MS, now)   # a day at a time is the most KuCoin answers for
        for kind, direction in (("Transferin", "in"), ("TransferOut", "out")):
            offset = None
            while True:
                data = request(env, "/api/v1/transaction-history", {
                    "currency": "USDT", "type": kind, "startAt": start, "endAt": end, "maxCount": 50, "offset": offset})
                rows = data.get("dataList") if isinstance(data, dict) else None
                if not isinstance(rows, list):
                    raise KucoinError(f"kucoin ledger: no dataList in the reply ({str(data)[:120]})")
                for r in rows:
                    amount, ts = abs(_num(r.get("amount")) or 0.0), int(_num(r.get("time")) or 0) // 1000
                    if amount and ts >= int(since) and str(r.get("status") or "Completed") == "Completed":
                        rid = str(r.get("offset") or f"{ts}:{amount}")
                        out[direction, rid] = {"ts": ts, "direction": direction, "amount": amount, "currency": "USDT", "txid": rid}
                last = rows[-1].get("offset") if rows else None
                if not data.get("hasMore") or last in (None, offset):
                    break
                offset = last
        start = end
    return sorted(out.values(), key=lambda f: f["ts"])


def classify(exc) -> str:
    """lib.venue_errors TRANSIENT / CREDENTIAL / UNKNOWN for a failed read. The gate's own refusal is UNKNOWN: nothing was
    sent."""
    if venue_errors is None:
        return None
    return venue_errors.classify(exc, getattr(exc, "code", None), None, _TRANSIENT, _CREDENTIAL, _UNKNOWN)
