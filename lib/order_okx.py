"""
OKX order execution library — USDT perpetual swap + spot.

Companion to lib/account_okx.py (equity/positions). Credentials: OKX_API_KEY,
OKX_SECRET_KEY, OKX_PASSPHRASE in .env. Set OKX_DEMO=true to route to OKX
demo trading (x-simulated-trading header, demo-mode keys).

Broker attribution (Blave) is the body field `"tag": "96ee7de3fd4bBCDE"` on
every order-creating/modifying POST — injected by the transport here, callers
never handle it.

Design rules (same contract as lib/order_bingx.py / order_binance.py):
FAIL LOUD / CONFIRMED-NOT-SENT / IDEMPOTENT (bounded: clOrdId dedup covers
only the un-filled window — a reused id is ACCEPTED once the original is
terminal, measured live 2026-08-05, same semantics as Binance. So an order POST
that may have reached OKX is never sent again: it raises OrderNotConfirmed,
which lib/unconfirmed parks and resolve_unknown_order looks up by clOrdId) /
HALTABLE+AUDITED via lib/guard / ATTRIBUTION on every order.

OKX quirks handled here (verified against ccxt's production okx parser +
official docs + live orders 2026-08-05):
- swap `sz` is CONTRACTS — base qty is converted via the instrument's ctVal
  (the units pitfall that 10×'d ETH orders elsewhere; callers always pass
  BASE units, conversion lives only in this file)
- the REAL error is data[].sCode/sMsg — the top-level code/msg often just
  says "Operation failed"; both layers are surfaced
- net mode supports reduceOnly natively; long_short (hedge) mode does NOT —
  there closing is expressed by posSide opposite to the order side
- spot market BUYs size in QUOTE currency (tgtCcy=quote_ccy, sz=USDT amount);
  spot SELLs size in base (tgtCcy=base_ccy)
- conditional (SL/TP) orders live on /api/v5/trade/order-algo with their own
  algoId + pending/cancel endpoints — regular order queries never see them
- a crossing post_only order is NEVER rejected at placement — OKX accepts it
  (sCode 0, ordId) and the engine auto-cancels it (cancelSource 31); the
  limit layer probes the order once after placement to surface the chase
  contract's {'status': 'post_only_rejected'}
- cancel failures 51400/51401/51402/51410 all mean "already gone" (does not
  exist / already canceled / already filled / already cancelling) — the
  idempotent-safe cancel returns a status for these instead of raising
"""

import base64
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN

import requests
from urllib3.exceptions import NewConnectionError

from lib import guard
try:
    from lib import reject_token
except ImportError:  # half-updated workspace (lib/reject_token.py not landed): orders work, messages go out untagged
    from types import SimpleNamespace as _NS
    reject_token = _NS(tag=lambda kind, msg: str(msg), from_code=lambda *a, **k: None, credential_codes=lambda v: frozenset(),
                       **{k: k.lower() for k in ("INSUFFICIENT_MARGIN", "BELOW_MIN_SIZE", "SYMBOL_UNAVAILABLE",
                                                 "KEY_PERMISSION", "REDUCE_ONLY_REJECTED", "PAPER_MARGIN")})

guard.mark_money_process()  # Stop in the chat never kills this process (lib/guard)

BASE_URL = "https://www.okx.com"
BROKER_TAG = "96ee7de3fd4bBCDE"  # Blave broker attribution — every order POST

_rules_cache = {}       # instId -> instrument rules (per-process)
_pos_mode_cache = {}    # api_key -> "net_mode" | "long_short_mode"


class OKXError(Exception):
    """Raised on any OKX error response or unexpected shape. code/msg carry
    the innermost (sCode/sMsg) detail when present."""

    def __init__(self, code, msg, path="", kind=None):
        self.code = code
        self.msg = msg
        kind = kind or reject_token.from_code(code, _REJECT_CODES, reject_token.credential_codes("okx"))
        text = f"OKX error {code}: {msg or '(empty msg)'} | {path}"
        if kind == _STOCK_AGREEMENT:
            text = f"OKX TradFi 永續聲明還沒接受。到 OKX 用這個帳戶試下單，接受聲明。之後約 1 小時內自動再下（{text}）"
        super().__init__(reject_token.tag(kind, text))


# lib/reject_token kinds: 51008 insufficient margin (measured live 2026-08, references/manager.md
# "Order-qty UNITS pitfall"), 51020 below the minimum (references/okx-skill.md). Rejected keys:
# account_okx._CREDENTIAL. 51169 "Order failed because you don't have any positions in this direction
# for this contract to reduce or close." and 51170 "Failed to place order. A reduce-only order can't be
# the same trading direction as your existing positions.": read on 2026-12-24 at
# https://www.okx.com/docs-v5/en/ › Error Code. 51001 "Instrument ID … doesn't exist": measured live
# on /market/ticker (XAUT-USDT-SWAP, 2026-11-12/21) — the price read comes before any rules read.
# 54092 (OKX API docs, not seen live): TradFi perpetuals — stocks, and gold too — need a statement accepted by
# placing one on the website or app, each account and sub-account on its own.
_STOCK_AGREEMENT = getattr(reject_token, "STOCK_AGREEMENT", "stock_agreement")
_REJECT_CODES = {"51008": reject_token.INSUFFICIENT_MARGIN, "51020": reject_token.BELOW_MIN_SIZE,
                 "51001": reject_token.SYMBOL_UNAVAILABLE, "54092": _STOCK_AGREEMENT,
                 "51169": reject_token.REDUCE_ONLY_REJECTED, "51170": reject_token.REDUCE_ONLY_REJECTED}


# Same pair as lib/account_okx.py — the token is what the desktop and web match on.
ACCOUNT_MODE_TOKEN = "okx_account_mode"
ACCOUNT_MODE_MSG = "OKX 帳戶模式不支援合約：到 OKX 設定 → 帳戶模式，改成合約模式或跨幣種保證金"
ACCOUNT_MODE_CODES = {"51010"}  # "Request unsupported under current account mode"


class AccountModeError(OKXError):
    """The account mode cannot trade swaps (acctLv 1 / code 51010). Nothing a
    retry fixes — the user changes the mode in OKX settings."""

    def __init__(self, code, msg, path=""):
        super().__init__(code, msg, path)
        self.args = (f"{ACCOUNT_MODE_MSG} [{ACCOUNT_MODE_TOKEN}] (OKX {code}: {msg} | {path})",)


def _okx_error(code, msg, path):
    cls = AccountModeError if str(code) in ACCOUNT_MODE_CODES else OKXError
    return cls(code, msg, path)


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
    """An order OKX took, or may have taken, whose outcome is not known: no answer
    to the POST, or no terminal state read before the confirm timeout. It may
    have filled — query it, never resubmit. A swap market order carries venue /
    venue_symbol (canonical) / order_id or client_order_id so lib/portfolio can
    park it, and so does a swap limit order (`limit`: it may rest); an algo order carries
    no venue (HALT). Spot:
    lib/venue_wiring._spot_unknown adds it."""


class _SendUnknown(Exception):
    """An order POST whose outcome is unknown; _request turns it into OrderNotConfirmed."""


class ProtectionFailed(Exception):
    """Position is OPEN but a protective (SL/TP) order could not be placed or
    verified. The position is NAKED — alert the user immediately."""


# ── transport ────────────────────────────────────────────────────────────────

TIMESTAMP_ERROR = "50102"  # "Timestamp request expired"
# An order POST answered with one of these may have executed (OKX v5 error codes): 50004 and
# 51149 say "does not mean that the request was successful or failed, please check the request
# result"; 50001 (service unavailable) and 50026 (system error) are documented with HTTP 503 /
# 500. Caught as the top-level code and as a row sCode — 51xxx normally ride a row under code 1.
SEND_UNKNOWN_CODES = {"50004", "51149", "50001", "50026"}
_time_offset = {"ms": 0}  # OKX's clock − ours, set by _sync_time


def _sync_time(env):
    """After a 50102 ("Timestamp request expired": OKX accepts ±30 s): offset
    against OKX's own clock (/api/v5/public/time), best-effort — a failed read
    keeps the old offset and the retry still goes out with a fresh timestamp."""
    headers = {"User-Agent": "Mozilla/5.0"}
    if str(env.get("OKX_DEMO", os.environ.get("OKX_DEMO", ""))).lower() == "true":
        headers["x-simulated-trading"] = "1"
    try:
        t0 = time.time()
        r = requests.get(f"{BASE_URL}/api/v5/public/time", headers=headers, timeout=5)
        t1 = time.time()
        server_ms = int(r.json()["data"][0]["ts"])
        _time_offset["ms"] = server_ms - int((t0 + t1) / 2 * 1000)
    except Exception:
        pass


def _timestamp():
    now = datetime.now(timezone.utc) + timedelta(milliseconds=_time_offset["ms"])
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


# Order-mutating endpoints and how to classify their intent for the guard.
_MUTATING_PATHS = {
    ("POST", "/api/v5/trade/order"): "place",
    ("POST", "/api/v5/trade/order-algo"): "place",
    ("POST", "/api/v5/trade/cancel-order"): "cancel",
    ("POST", "/api/v5/trade/cancel-algos"): "cancel",
    ("POST", "/api/v5/trade/close-position"): "reduce",
}

_AUDIT_PARAM_KEYS = ("instId", "tdMode", "side", "posSide", "ordType", "sz",
                     "px", "tgtCcy", "reduceOnly", "clOrdId", "algoId", "algoClOrdId",
                     "slTriggerPx", "tpTriggerPx")


def _order_intent(method, path, body):
    """'entry' | 'reduce' | 'protective' | 'cancel' | None. Same S1 rule as
    the other libs: a conditional TYPE alone is not protective — it must
    carry reduce semantics (reduceOnly / hedge opposite-posSide), otherwise
    it is an entry and HALT blocks it."""
    kind = _MUTATING_PATHS.get((method, path))
    if kind != "place":
        return kind
    p = body or {}
    if isinstance(p, list):  # batch bodies — classify by the strictest member
        intents = {_order_intent(method, path, row) for row in p}
        return "entry" if "entry" in intents else (intents.pop() if intents else None)
    is_reduce = str(p.get("reduceOnly", "")).lower() == "true"
    side, pos_side = p.get("side"), p.get("posSide")
    if (pos_side == "long" and side == "sell") or (pos_side == "short" and side == "buy"):
        is_reduce = True
    if p.get("tdMode") == "cash":
        # spot has no positions: BUY builds exposure, SELL liquidates inventory
        return "reduce" if side == "sell" else "entry"
    if path.endswith("order-algo"):
        return "protective" if is_reduce else "entry"
    return "reduce" if is_reduce else "entry"


def _request(method, path, env, body=None, params=None, retries=3):
    """Signed request with guard gate + audit on order-mutating calls, broker
    tag injection, and sCode/sMsg surfacing."""
    intent = _order_intent(method, path, body)
    if intent is not None:
        # broker attribution rides every order-creating POST body — list
        # bodies (batch endpoints) get it per row (audit L3: no batch caller
        # exists yet, but a silent per-row omission would be invisible)
        if isinstance(body, dict) and "tag" not in body:
            body = {**body, "tag": BROKER_TAG}
        elif isinstance(body, list):
            body = [({**row, "tag": BROKER_TAG} if isinstance(row, dict)
                     and "tag" not in row else row) for row in body]
        fields = {k: body[k] for k in _AUDIT_PARAM_KEYS
                  if isinstance(body, dict) and k in body}
        fields["intent"] = intent
        guard.check_restart_stop(intent, fields)
        guard.check_account("okx", env, intent, fields)
        if intent == "entry" and guard.entry_blocked():
            guard.audit("order_denied_halt", **fields)
            raise guard.Halted(
                f"state/HALT is set ({guard.halt_info()}) — entry order for "
                f"{fields.get('instId')} refused before reaching the exchange. "
                f"Trading is paused: only cancels go out. Only the user resumes trading "
                f"(啟動下單 on the 自動下單 page); never clear the halt for them. "
                f"The one exception is the user's own program: python3 -m lib.halt_release (AGENTS.md › Kill Switch)."
            )
        guard.audit("order_attempt", **fields)
        placing = _MUTATING_PATHS.get((method, path)) == "place"
        try:
            data = _send(method, path, env, body, params, retries, no_resend=placing)
        except _SendUnknown as e:
            p = body if isinstance(body, dict) else {}
            cid = p.get("clOrdId") or p.get("algoClOrdId")
            guard.audit("order_unknown", error=str(e), client_order_id=cid, **fields)
            # a swap market order is looked up again (resolve_unknown_order), a swap limit one once
            # place_limit_order gave it its venue; spot and algo orders raise without one = not parkable
            swap_market = (path == "/api/v5/trade/order" and p.get("tdMode") != "cash"
                           and p.get("ordType") == "market")
            inst = str(p.get("instId") or "")
            raise OrderNotConfirmed(
                f"order {cid} sent, no answer ({e}) — it may have filled; check the position, "
                f"do not resubmit", venue="okx" if swap_market else None,
                venue_symbol=inst.replace("-SWAP", "").replace("-", "") if swap_market else None,
                client_order_id=cid) from e
        except Exception as e:
            guard.audit("order_error", error=str(e), **fields)
            raise
        row = data[0] if isinstance(data, list) and data else {}
        guard.audit("order_ok", order_id=str(row.get("ordId") or row.get("algoId") or ""),
                    **fields)
        return data
    return _send(method, path, env, body, params, retries)


def _never_connected(e):
    """A connection refused or a DNS failure: requests wraps urllib3's NewConnectionError
    (NameResolutionError is a subclass) in MaxRetryError.reason — raised before any socket
    existed. An SSL error is not counted: it can also happen mid-transfer."""
    if not isinstance(e, requests.exceptions.ConnectionError):
        return False
    inner = e.args[0] if e.args else None
    return isinstance(getattr(inner, "reason", inner), NewConnectionError)


def _send(method, path, env, body=None, params=None, retries=3, no_resend=False):
    """no_resend (order POSTs): once the request may have reached OKX it is never sent again —
    a read timeout, a dropped connection, a 5xx, a 2xx that is not JSON or a SEND_UNKNOWN_CODES
    answer raises _SendUnknown. Only a connect timeout, a refused connection or a DNS failure
    (nothing sent) and 50102 (refused at authentication, re-signed) are retried."""
    api_key = env.get("OKX_API_KEY")
    secret = env.get("OKX_SECRET_KEY")
    passphrase = env.get("OKX_PASSPHRASE")
    if not api_key or not secret or not passphrase:
        raise ValueError("OKX_API_KEY / OKX_SECRET_KEY / OKX_PASSPHRASE missing from .env")

    qs = ""
    if params:
        qs = "?" + "&".join(f"{k}={v}" for k, v in params.items())
    body_str = "" if body is None else json.dumps(body)
    request_path = path + qs

    last_err = None
    resynced = False
    for attempt in range(retries):
        ts = _timestamp()
        prehash = ts + method.upper() + request_path + body_str
        sig = base64.b64encode(
            hmac.new(secret.encode(), prehash.encode(), hashlib.sha256).digest()
        ).decode()
        headers = {
            "OK-ACCESS-KEY": api_key,
            "OK-ACCESS-SIGN": sig,
            "OK-ACCESS-TIMESTAMP": ts,
            "OK-ACCESS-PASSPHRASE": passphrase,
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
        }
        if str(env.get("OKX_DEMO", os.environ.get("OKX_DEMO", ""))).lower() == "true":
            headers["x-simulated-trading"] = "1"
        try:
            if method == "POST":
                r = requests.post(f"{BASE_URL}{request_path}", data=body_str,
                                  headers=headers, timeout=10)
            else:
                r = requests.get(f"{BASE_URL}{request_path}", headers=headers, timeout=10)
        except requests.exceptions.ConnectTimeout as e:
            last_err = e  # no connection was made: nothing reached OKX
            if attempt == retries - 1:
                raise
            time.sleep(1 + attempt)
            continue
        except (requests.exceptions.InvalidURL, requests.exceptions.MissingSchema,
                requests.exceptions.InvalidSchema, requests.exceptions.InvalidHeader):
            raise  # refused before anything was sent
        except requests.exceptions.RequestException as e:
            if _never_connected(e):
                last_err = e  # refused / DNS failure: no socket, nothing reached OKX
                if attempt == retries - 1:
                    raise
                time.sleep(1 + attempt)
                continue
            # an order POST: anything after the connection was made may have reached OKX — a
            # reset, a read timeout (not a ConnectionError subclass), a body cut mid-transfer
            if no_resend:
                raise _SendUnknown(f"{type(e).__name__}: {str(e)[:120]}") from e
            if not isinstance(e, requests.exceptions.ConnectionError) \
                    or isinstance(e, requests.exceptions.Timeout):
                raise
            last_err = e
            if attempt == retries - 1:
                raise
            time.sleep(1 + attempt)
            continue
        if no_resend and r.status_code >= 500:
            raise _SendUnknown(f"HTTP {r.status_code}: {r.text[:120]}")
        try:
            data = r.json()
        except ValueError:
            if no_resend and 200 <= r.status_code < 300:
                raise _SendUnknown(f"HTTP {r.status_code} non-JSON ({r.text[:80]})")
            raise OKXError(r.status_code, f"non-JSON response ({r.text[:120]})", path)
        code = str(data.get("code", ""))
        rows = data.get("data") or []
        if code != "0":
            # top-level msg is often "Operation failed" — the truth is in
            # data[].sCode/sMsg (measured: OKX code=1 hides the real reason)
            row = rows[0] if rows else {}
            s_code = row.get("sCode") or code
            s_msg = row.get("sMsg") or data.get("msg") or ""
            if str(s_code) == TIMESTAMP_ERROR and not resynced and attempt < retries - 1:
                # refused at authentication — resending cannot double anything
                resynced = True
                _sync_time(env)
                last_err = OKXError(s_code, s_msg, path)
                continue
            if no_resend and str(s_code) in SEND_UNKNOWN_CODES:
                raise _SendUnknown(f"{s_code}: {s_msg}")
            raise _okx_error(s_code, s_msg, path)
        # code 0 can still carry per-row failures on order endpoints
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and row.get("sCode") not in (None, "0", ""):
                if no_resend and str(row.get("sCode")) in SEND_UNKNOWN_CODES:
                    raise _SendUnknown(f"{row.get('sCode')}: {row.get('sMsg')}")
                raise _okx_error(row.get("sCode"), row.get("sMsg") or "", path)
        return rows
    raise last_err


# ── symbols / rules ─────────────────────────────────────────────────────────

_OKX_CATEGORIES = {"1": "COIN", "3": "EQUITY", "4": "COMMODITY"}

# lib/data.fetch_okx_kline reads bars through the same two (lib/okx_inst)
from lib.okx_inst import swap_inst as _swap_inst, spot_inst as _spot_inst  # noqa: E402


def _instrument(env, inst_id, inst_type):
    if inst_id not in _rules_cache:
        rows = _send("GET", "/api/v5/public/instruments", env,
                     params={"instType": inst_type, "instId": inst_id})
        if not rows:
            raise OKXError("N/A", f"{inst_id} not found in instruments", "instruments", kind=reject_token.SYMBOL_UNAVAILABLE)
        r = rows[0]
        _rules_cache[inst_id] = {
            "ct_val": float(r.get("ctVal") or 1),   # base units per contract (swap)
            "lot_sz": str(r.get("lotSz") or "1"),   # sz step (contracts for swap, base for spot)
            "min_sz": float(r.get("minSz") or 0),   # min sz, same unit as lotSz
            "tick_sz": str(r.get("tickSz") or "0.01"),
            "active": r.get("state") == "live",
            # instCategory 3 = stocks; None when the reply has no category
            "equity": None if r.get("instCategory") is None else str(r["instCategory"]) == "3",
            # 1 crypto / 3 stocks / 4 commodities (XAU, CL — measured 2026-11-14); other values
            # (FX, bonds) are left to `equity` (lib/venue_wiring.instrument_gate)
            "category": _OKX_CATEGORIES.get(str(r.get("instCategory"))),
        }
    return _rules_cache[inst_id]


def get_contract_rules(env, symbol):
    """Cross-venue contract: {'step','min_qty','min_notional','contract_value'}
    with min_qty expressed in BASE units (min_sz × ctVal). step is the sz step
    in CONTRACTS — use format_qty, never do the conversion by hand."""
    r = _instrument(env, _swap_inst(symbol), "SWAP")
    return {
        "step": r["lot_sz"],
        "min_qty": r["min_sz"] * r["ct_val"],
        "min_notional": 0.0,  # OKX swaps gate on min_sz, not notional
        "contract_value": r["ct_val"],
        "price_tick": r["tick_sz"],
        "active": r["active"],
        "equity": r.get("equity"),
        "category": r.get("category"),
    }


def _floor_to_step(value, step_str):
    return Decimal(str(value)).quantize(Decimal(str(step_str)).normalize(),
                                        rounding=ROUND_DOWN)


def format_qty(env, symbol, qty, price=None):
    """BASE qty → CONTRACTS string floored to lotSz. Raises ValueError below
    minSz or on a suspended instrument. Callers use this ONLY as the min-size
    gate — never feed the return into place_market_order (it would re-convert
    contracts→contracts and oversize N× on ctVal≠1 — the manager.md pitfall)."""
    r = _instrument(env, _swap_inst(symbol), "SWAP")
    if not r["active"]:
        raise ValueError(reject_token.tag(reject_token.SYMBOL_UNAVAILABLE, f"{symbol} is not open for trading"))
    # Decimal all the way: float division under-sizes by a whole lot at exact
    # multiples (0.01/0.1 = 0.09999… → floors to 0.09 ct — measured live, the
    # entry filled 0.009 ETH instead of 0.01)
    contracts = _floor_to_step(Decimal(str(qty)) / Decimal(str(r["ct_val"])), r["lot_sz"])
    if float(contracts) < r["min_sz"] or float(contracts) <= 0:
        raise ValueError(reject_token.tag(reject_token.BELOW_MIN_SIZE,
            f"{symbol} qty {qty} = {contracts} contracts, below minimum {r['min_sz']}"
        ))
    return format(contracts, "f")


def format_price(env, symbol, price):
    r = _instrument(env, _swap_inst(symbol), "SWAP")
    return format(_floor_to_step(price, r["tick_sz"]), "f")


def format_spot_price(env, symbol, price):
    """Spot twin of format_price — spot instruments carry their own tickSz."""
    r = _instrument(env, _spot_inst(symbol), "SPOT")
    return format(_floor_to_step(price, r["tick_sz"]), "f")


# ── position mode ───────────────────────────────────────────────────────────

def get_position_mode(env):
    """'net_mode' | 'long_short_mode' (hedge). Cached per api key. Every swap
    order reads it first, so an account in Spot mode (acctLv 1) raises
    AccountModeError here — before any order goes out — and is not cached."""
    key = env.get("OKX_API_KEY", "")
    if key not in _pos_mode_cache:
        rows = _send("GET", "/api/v5/account/config", env)
        cfg = rows[0] if rows else {}
        if str(cfg.get("acctLv") or "") == "1":
            raise AccountModeError("acctLv=1", "Spot mode", "/api/v5/account/config")
        _pos_mode_cache[key] = cfg.get("posMode", "net_mode")
    return _pos_mode_cache[key]


# ── orders (swap) ───────────────────────────────────────────────────────────

def _acc_fill(o):
    # how much an ended order filled not given, or a filled one with 0, is no answer: read as nothing filled it is sent again
    said, state = o.get("accFillSz"), o.get("state")
    if state in TERMINAL_STATES and (said in (None, "") or state == "filled" and not float(said)):
        raise OKXError("N/A", f"order {state} without how much it filled ({said!r})", "trade/order")
    return float(said or 0)


def get_order(env, symbol, ord_id, client_order_id=None):
    """Swap order by ordId (or clOrdId when ord_id is None), normalized.
    orig_qty / executed_qty are BASE units
    (sz / accFillSz are contracts — converted here; partial-fill accounting
    needs the original size, chase contract). commission from the order's fee
    field (negative on OKX — abs'd), commission_asset = feeCcy."""
    inst = _swap_inst(symbol)
    if ord_id:
        params = {"instId": inst, "ordId": str(ord_id)}
    elif client_order_id:
        params = {"instId": inst, "clOrdId": str(client_order_id)}
    else:
        raise ValueError("ord_id or client_order_id required")
    rows = _send("GET", "/api/v5/trade/order", env, params=params)
    o = rows[0] if rows else {}
    if "state" not in o:
        raise OKXError("N/A", f"order query missing state: {list(o)}", "trade/order")
    ct_val = _instrument(env, inst, "SWAP")["ct_val"]
    filled_ct = _acc_fill(o)
    return {
        "order_id": str(o.get("ordId", "")),
        "status": o.get("state"),
        "avg_price": float(o.get("avgPx") or 0),
        "orig_qty": float(o.get("sz") or 0) * ct_val,
        "executed_qty": filled_ct * ct_val,
        "commission": abs(float(o.get("fee") or 0)),
        "commission_asset": o.get("feeCcy") or "",
        "client_order_id": o.get("clOrdId") or "",
        "raw": o,
    }


TERMINAL_STATES = {"filled", "canceled", "mmp_canceled"}


def _confirm(env, symbol, ord_id, getter, timeout=15, venue=None):
    """Poll a market order to a terminal state. `canceled` is terminal but not
    necessarily empty: OKX cancels the unfilled rest of a market order that runs
    into its price limit / 5% slippage guard (cancelSource 14 / 15 / 27), and
    accFillSz then carries what DID fill (docs: "accFillSz may be non-zero").
    That fill is real money on the account, so it is returned with
    'partial': True — raising would keep it out of the ledger and the next round
    would buy it again. Nothing filled → raise with the venue's own reason.
    No terminal state read before timeout → OrderNotConfirmed with the order id
    (venue set only by the swap market path: the parked order is looked up there)."""
    deadline = time.time() + timeout
    order = None
    last_err = None
    while time.time() < deadline:
        try:
            order = getter(env, symbol, ord_id)
        except Exception as e:
            # the id came from the placement response, so a read timeout, a dropped
            # connection, a 5xx or "does not exist" (the query side lagging the engine)
            # leaves the order's fate unknown, never rejected
            last_err = e
            time.sleep(1)
            continue
        if order["status"] == "filled":
            return order
        if order["status"] in TERMINAL_STATES:
            raw = order.get("raw") or {}
            order["cancel_source"] = str(raw.get("cancelSource") or "")
            order["cancel_reason"] = str(raw.get("cancelSourceReason") or "")
            if float(order.get("executed_qty") or 0) > 0:
                order["partial"] = True
                return order
            why = order["cancel_reason"] or "no reason given"
            raise OKXError("N/A", f"order {ord_id} ended {order['status']} with nothing filled "
                                  f"(cancelSource {order['cancel_source'] or '?'}: {why})",
                           "confirm")
        time.sleep(1)
    state = (order["status"] if order else
             f"not queryable ({type(last_err).__name__}: {str(last_err)[:80]})")
    raise OrderNotConfirmed(
        f"order {ord_id} accepted but {state} after {timeout}s — it may have filled; "
        f"check the position, do not resubmit",
        venue=venue, venue_symbol=symbol if venue else None, order_id=str(ord_id))


def place_market_order(env, symbol, direction, qty, client_order_id=None,
                       reduce_only=False, confirm_timeout=15):
    """Confirmed swap market order. qty is BASE units (converted to contracts
    internally). direction: 'long'|'short' = the position this order builds
    (when reduce_only, the position it reduces). Below min sz → False
    (intentional skip). Net mode sends native reduceOnly; hedge mode has none
    — closing is expressed by posSide opposite to the order side."""
    guard.arm_restore(symbol, direction, qty, reduce_only)  # HALT's one netted-restore pass
    inst = _swap_inst(symbol)
    mode = get_position_mode(env)
    try:
        sz = format_qty(env, symbol, qty)
    except ValueError as e:
        if "not open for trading" in str(e):
            raise
        return False
    if reduce_only:
        side = "sell" if direction == "long" else "buy"
    else:
        side = "buy" if direction == "long" else "sell"
    body = {
        "instId": inst,
        "tdMode": "cross",
        "side": side,
        "ordType": "market",
        "sz": sz,
    }
    if mode == "long_short_mode":
        body["posSide"] = direction  # open AND close address the position's side
    elif reduce_only:
        body["reduceOnly"] = "true"
    # always one: an order with no id cannot be looked up if its outcome is unknown (HALT)
    client_order_id = client_order_id or f"bl{int(time.time() * 1000):x}"
    body["clOrdId"] = client_order_id  # 1-32 alphanumeric
    try:
        rows = _request("POST", "/api/v5/trade/order", env, body)
        ord_id = (rows[0] if rows else {}).get("ordId")
        if not ord_id:
            # code 0 is OKX's success: the order may be in, only its id is missing
            raise OrderNotConfirmed(
                f"order {client_order_id} accepted without an ordId ({rows}) — it may have filled; "
                f"check the position, do not resubmit", venue="okx", venue_symbol=symbol,
                client_order_id=client_order_id)
        return _confirm(env, symbol, ord_id, get_order, timeout=confirm_timeout, venue="okx")
    except OrderNotConfirmed as e:
        # the canonical symbol: the parked order is queried with it through get_order
        # (_swap_inst cannot take an instId back)
        e.venue_symbol = symbol
        e.client_order_id = e.client_order_id or client_order_id
        raise


def resolve_unknown_order(env, symbol, order_id=None, client_order_id=None, parked_at=None,
                          now=None):
    """A parked swap market or limit order's outcome (lib/unconfirmed): (executed_qty, avg_price) in
    BASE units once it is terminal — qty 0 = it ended without a fill — None while unknown or still
    resting (the caller cancels a limit, then reads again).
    Read-only: Get order details by ordId, or clOrdId when only ours is known (rc… ids are
    unique, so "only the latest one will be returned" cannot pick another order). An order
    OKX cannot find stays unknown. Measured on demo 2026-10-30: a clOrdId that never arrived
    answers 51603 (HTTP 200, code 51603, no rows); a new market order is readable by ordId /
    clOrdId within 0.2 s; filled and canceled-unfilled orders are still readable at 75 min —
    how long after that is not measured, so a 51603 cannot yet tell "never arrived" from
    "aged out", and releasing a filled order would send it again."""
    try:
        order = get_order(env, symbol, order_id, client_order_id=client_order_id)
    except Exception:
        return None
    if order["status"] not in TERMINAL_STATES:
        return None
    qty, price = order["executed_qty"], order["avg_price"]
    return (qty, price) if qty <= 0 or price > 0 else None


# time_in_force → OKX ordType: OKX has no separate TIF field, the order type
# IS the TIF dialect (market/limit/post_only/fok/ioc — skill reference).
_TIF_TO_ORDTYPE = {"GTC": "limit", "IOC": "ioc", "FOK": "fok"}


def _post_only_probe(env, symbol, ord_id, getter):
    """OKX never rejects a crossing post_only order at placement — it is
    ACCEPTED (sCode 0, ordId) and the matching engine auto-cancels it,
    marking cancelSource 31 ("POST_ONLY would take liquidity",
    nautilus_trader-verified; ccxt/gocryptotrader confirm no placement sCode
    exists for this). One probe right after placement turns that into the
    chase contract's {'status': 'post_only_rejected'} — a same-instant cancel
    of a fresh post-only order has no other engine-side cause, and a wrong
    guess only costs the caller one re-post. Probe failure is NOT a placement
    failure: the order exists — return None and report it as resting."""
    try:
        o = getter(env, symbol, ord_id)
    except Exception:
        return None
    if o["status"] == "canceled":
        return {"status": "post_only_rejected", "order_id": str(ord_id),
                "cancel_source": o["raw"].get("cancelSource", ""), "raw": o["raw"]}
    return None


def place_limit_order(env, symbol, direction, qty, price, client_order_id=None,
                      reduce_only=False, time_in_force="GTC", post_only=False):
    """Swap limit order, UNCONFIRMED — it may rest; track via get_order and
    cancel via cancel_order, always by the returned order_id (chase contract).
    qty is BASE units (converted to contracts internally, same as
    place_market_order), price a raw float floored to the instrument tick
    here. post_only=True sends ordType=post_only and probes the accepted
    order once — see _post_only_probe. Below min sz → False (intentional
    skip). Guard classification rides reduceOnly/posSide exactly like the
    market path — ordType is not consulted."""
    inst = _swap_inst(symbol)
    mode = get_position_mode(env)
    try:
        sz = format_qty(env, symbol, qty)
    except ValueError as e:
        if "not open for trading" in str(e):
            raise
        return False
    if reduce_only:
        side = "sell" if direction == "long" else "buy"
    else:
        side = "buy" if direction == "long" else "sell"
    tif = str(time_in_force).upper()
    if not post_only and tif not in _TIF_TO_ORDTYPE:
        raise ValueError(f"unsupported time_in_force {time_in_force!r}")
    body = {
        "instId": inst,
        "tdMode": "cross",
        "side": side,
        "ordType": "post_only" if post_only else _TIF_TO_ORDTYPE[tif],
        "sz": sz,
        "px": format_price(env, symbol, price),
    }
    if mode == "long_short_mode":
        body["posSide"] = direction
    elif reduce_only:
        body["reduceOnly"] = "true"
    # always one: an order with no id cannot be looked up when its answer is lost. bl…, as
    # place_market_order — an rc… one would be cancelled by the startup sweep (guard.OWN_CID_RE)
    client_order_id = client_order_id or f"bl{int(time.time() * 1000):x}"
    body["clOrdId"] = client_order_id
    try:
        rows = _request("POST", "/api/v5/trade/order", env, body)
        ord_id = (rows[0] if rows else {}).get("ordId")
        if not ord_id:
            raise OrderNotConfirmed(f"limit order {client_order_id} accepted without an ordId ({rows}) — it "
                                    f"may rest or have filled; do not resubmit", client_order_id=client_order_id)
    except OrderNotConfirmed as e:
        # the canonical symbol: the parked order is queried and cancelled with it
        e.venue, e.venue_symbol, e.limit = "okx", symbol, True
        raise
    if post_only:
        rejected = _post_only_probe(env, symbol, ord_id, get_order)
        if rejected is not None:
            return rejected
    return {"order_id": str(ord_id), "status": "open",
            "client_order_id": client_order_id, "raw": rows[0]}


def get_mark_price(env, symbol):
    """Live swap price (public ticker last) — the cross-venue wiring contract
    for USD→qty conversion (lib/venue_wiring.py)."""
    rows = _send("GET", "/api/v5/market/ticker", env,
                 params={"instId": _swap_inst(symbol)})
    return float((rows[0] if rows else {})["last"])


def _bbo(env, inst, symbol):
    rows = _send("GET", "/api/v5/market/ticker", env, params={"instId": inst})
    t = rows[0] if rows else {}
    bid, ask = t.get("bidPx"), t.get("askPx")
    if not bid or not ask:
        raise OKXError("N/A", f"{symbol} ticker missing top-of-book "
                       f"(bid={bid!r} ask={ask!r})", "market/ticker")
    return {"bid": float(bid), "ask": float(ask)}


def get_bbo(env, symbol):
    """Real top-of-book {'bid','ask'} from the public ticker's bidPx/askPx
    (fields verified: ccxt parseTicker + live response samples) — never
    mark/last price (chase contract). Fails loud on an empty book side."""
    return _bbo(env, _swap_inst(symbol), symbol)


def close_position_partial(env, symbol, direction, qty, client_order_id=None):
    """Cross-venue reconciler contract name — reduce the position by a BASE
    qty, reduce-only semantics, works under HALT."""
    return place_market_order(env, symbol, direction, qty,
                              client_order_id=client_order_id, reduce_only=True)


def _annotate_open_rows(rows):
    """Cross-venue open-order row contract (venue_wiring.sweep_orphan_orders):
    every row carries canonical dashless 'symbol' + 'order_id' +
    'client_order_id' alongside OKX's raw fields — the reconciler sweeps
    orphaned rc*-prefixed orders by these keys after a restart."""
    for o in rows:
        o["symbol"] = (o.get("instId") or "").replace("-SWAP", "").replace("-", "")
        o["order_id"] = str(o.get("ordId", ""))
        o["client_order_id"] = o.get("clOrdId") or ""
    return rows


def get_open_orders(env, symbol=None):
    """Open swap orders (market/limit — conditionals live on the algo
    endpoints), rows annotated per _annotate_open_rows."""
    params = {"instType": "SWAP"}
    if symbol:
        params["instId"] = _swap_inst(symbol)
    return _annotate_open_rows(
        _send("GET", "/api/v5/trade/orders-pending", env, params=params) or [])


# Cancellation-failure sCodes that mean the order is already gone/terminal
# (ccxt + gocryptotrader both verify the meanings): 51400 does not exist,
# 51401 already canceled, 51402 already completed, 51410 already under
# cancelling. 51403 (type does not support cancellation) stays a raise — that
# is a caller bug, not a race.
_CANCEL_GONE_SCODES = {"51400", "51401", "51402", "51410"}


def _cancel(env, inst, order_id, client_order_id):
    body = {"instId": inst}
    if order_id:
        body["ordId"] = str(order_id)
    elif client_order_id:
        body["clOrdId"] = client_order_id
    else:
        raise ValueError("order_id or client_order_id required")
    try:
        return _request("POST", "/api/v5/trade/cancel-order", env, body)
    except OKXError as e:
        if str(e.code) in _CANCEL_GONE_SCODES:
            return {"status": "already_gone", "code": str(e.code),
                    "msg": e.msg, "order_id": str(order_id or client_order_id)}
        raise


def cancel_order(env, symbol, order_id=None, client_order_id=None):
    """Cancel one swap order by ordId (or clOrdId). Idempotent-safe (chase
    contract): an order that is already filled / canceled / unknown RETURNS
    {'status': 'already_gone', ...} instead of raising — the caller always
    re-reads fills afterwards. Other refusals raise."""
    return _cancel(env, _swap_inst(symbol), order_id, client_order_id)


# ── protective orders (swap) ────────────────────────────────────────────────

# Untriggered algo types a close must clear (orders-algo-pending takes one
# ordType per request apart from conditional+oco; one call per type here).
# iceberg/twap/chase are execution algos, not left-behind triggers — not queried.
# cancel-algos' own doc text sets no type limit and the old cancel-advance-algos
# endpoint is gone from the docs; only its SDK example comment still says
# "not including ... Trailing Stop". Not live-verified for move_order_stop —
# manager/close_symbol.py re-reads afterwards and fails loud if one survives.
CLOSE_ALGO_ORD_TYPES = ("conditional", "oco", "trigger", "move_order_stop")
PROTECTIVE_ALGO_ORD_TYPES = ("conditional", "oco")   # what place_protective_orders places


def get_open_algo_orders(env, symbol=None, ord_types=("conditional",)):
    rows = []
    for t in ord_types:
        params = {"ordType": t}
        if symbol:
            params["instId"] = _swap_inst(symbol)
        rows += _send("GET", "/api/v5/trade/orders-algo-pending", env, params=params) or []
    return rows


def cancel_algo_order(env, symbol, algo_id):
    return _request("POST", "/api/v5/trade/cancel-algos", env,
                    [{"instId": _swap_inst(symbol), "algoId": str(algo_id)}])


# pending-list reads (1 s apart) before an unanswered algo POST counts as absent; on demo
# (2026-10-30) a placed algo showed in orders-algo-pending, algoClOrdId echoed as sent, by 0.25 s
ALGO_LOOKUP_READS = 3


def _find_pending_algo(env, symbol, algo_cl_ord_id):
    """The pending algo row carrying our algoClOrdId, or None (a failed read counts as absent:
    the caller then reports the position as possibly unprotected, never as protected)."""
    for i in range(ALGO_LOOKUP_READS):
        try:
            for row in get_open_algo_orders(env, symbol, PROTECTIVE_ALGO_ORD_TYPES):
                if row.get("algoClOrdId") == algo_cl_ord_id:
                    return row
        except Exception:
            pass
        if i < ALGO_LOOKUP_READS - 1:
            time.sleep(1)
    return None


def place_protective_orders(env, symbol, direction, qty=None, sl_price=None,
                            tp_price=None, verify=True, _after_entry=False):
    """Reduce-only SL/TP for an EXISTING swap position via /api/v5/trade/order-algo, market
    execution on trigger (ordPx=-1). qty=None protects the whole position (closeFraction=1):
    there SL and TP together are ONE `oco` order — OKX allows a single whole-position TP/SL per
    position (51088, measured on demo 2026-10-30), and a `conditional` carrying both triggers runs
    only the stop-loss ("only stop-loss logic will be performed and take-profit logic will be
    ignored", OKX v5 Place algo order); the two entries of the result then share one algoId. With
    a qty, and for SL or TP alone, each is its own `conditional` order (cancelled on its own).
    Returns {'sl': ..., 'tp': ...} for what was asked. Verified in orders-algo-pending; raises
    ProtectionFailed otherwise."""
    inst = _swap_inst(symbol)
    mode = get_position_mode(env)
    close_side = "sell" if direction == "long" else "buy"
    wanted = [k for k, p in (("sl", sl_price), ("tp", tp_price)) if p is not None]
    legs = [wanted] if len(wanted) == 2 and qty is None else [[k] for k in wanted]
    placed = {}
    try:
        for leg in legs:
            label = "+".join(leg)
            body = {
                "instId": inst,
                "tdMode": "cross",
                "side": close_side,
                "ordType": "oco" if len(leg) == 2 else "conditional",
            }
            if "sl" in leg:
                body["slTriggerPx"] = format_price(env, symbol, sl_price)
                body["slOrdPx"] = "-1"  # market execution on trigger
            if "tp" in leg:
                body["tpTriggerPx"] = format_price(env, symbol, tp_price)
                body["tpOrdPx"] = "-1"
            if mode == "long_short_mode":
                body["posSide"] = direction
            else:
                body["reduceOnly"] = "true"
            if qty is None:
                body["closeFraction"] = "1"
            else:
                body["sz"] = format_qty(env, symbol, qty)
            # our id, so an algo POST whose outcome is unknown can be found in the pending list
            body["algoClOrdId"] = f"bl{label.replace('+', '')}{int(time.time() * 1000):x}"
            try:
                rows = _request("POST", "/api/v5/trade/order-algo", env, body)
                algo_id = (rows[0] if rows else {}).get("algoId")
            except OrderNotConfirmed:
                rows, algo_id = None, None
            if not algo_id:
                row = _find_pending_algo(env, symbol, body["algoClOrdId"])
                if row is None:
                    raise ProtectionFailed(
                        f"{symbol} {direction} position may have NO {label.upper()} — the {label} order "
                        f"(algoClOrdId {body['algoClOrdId']}) got no answer"
                        f"{f' ({rows})' if rows is not None else ''} and is not in OKX's pending algo "
                        f"orders. Tell the user now; read the pending algo orders again before placing "
                        f"it, it may still show up. Placed before it: {list(placed)}")
                algo_id, rows = row.get("algoId"), [row]
            for k in leg:
                placed[k] = {"algoId": str(algo_id), "raw": rows[0]}
    except ProtectionFailed:
        raise
    except guard.Halted as e:
        raise ProtectionFailed(
            guard.protection_halted_text(symbol, direction, wanted, placed, _after_entry) + f" {e}"
        ) from e
    except Exception as e:
        raise ProtectionFailed(
            f"{symbol} {direction} position may be NAKED — placing protective orders "
            f"failed after {list(placed)} succeeded: {e}"
        ) from e

    if verify and placed:
        open_ids = {str(o.get("algoId")) for o in get_open_algo_orders(env, symbol, PROTECTIVE_ALGO_ORD_TYPES)}
        missing = [k for k, o in placed.items() if o["algoId"] not in open_ids]
        if missing:
            raise ProtectionFailed(
                f"{symbol} {direction}: protective order(s) {missing} accepted but "
                f"NOT in pending algo orders — verify manually, position may be naked"
            )
    return placed


def open_position(env, symbol, direction, qty, sl_price=None, tp_price=None,
                  client_order_id=None, confirm_timeout=15):
    """Confirmed market entry, then protective orders (OKX's attachAlgoOrds
    exists but is deliberately not used yet — unverified; the two-step flow
    matches order_binance and raises ProtectionFailed on a naked position)."""
    entry = place_market_order(env, symbol, direction, qty,
                               client_order_id=client_order_id,
                               confirm_timeout=confirm_timeout)
    if entry is False:
        return False
    protection = {}
    if sl_price is not None or tp_price is not None:
        protection = place_protective_orders(env, symbol, direction, qty=None,
                                             sl_price=sl_price, tp_price=tp_price,
                                             _after_entry=True)
    return {"entry": entry, "protection": protection}


# ── spot execution (MARKET="spot" strategies) ───────────────────────────────

def get_spot_rules(env, symbol):
    """{'step','min_qty','min_notional','active'} — spot sz is BASE units;
    min buy notional on OKX spot is expressed by minSz at market price, there
    is no separate notional filter (min_notional kept 0 for the contract)."""
    r = _instrument(env, _spot_inst(symbol), "SPOT")
    return {"step": r["lot_sz"], "min_qty": r["min_sz"],
            "min_notional": 0.0, "active": r["active"]}


def format_spot_qty(env, symbol, qty):
    r = get_spot_rules(env, symbol)
    if not r["active"]:
        raise ValueError(reject_token.tag(reject_token.SYMBOL_UNAVAILABLE, f"{symbol} is not open for spot trading"))
    q = _floor_to_step(qty, r["step"])
    if float(q) < r["min_qty"] or float(q) <= 0:
        raise ValueError(reject_token.tag(reject_token.BELOW_MIN_SIZE,
            f"{symbol} spot qty {qty} floors to {q}, below minimum {r['min_qty']}"
        ))
    return format(q, "f")


def get_spot_order(env, symbol, ord_id=None, client_order_id=None):
    """Spot order by ordId, or by our clOrdId — accFillSz is BASE units on spot (no ctVal).
    orig_qty is the order's sz: BASE units for limit orders and market sells
    (the chase consumers); for a market BUY sized in quote (tgtCcy=quote_ccy)
    sz — and therefore orig_qty — is QUOTE units."""
    rows = _send("GET", "/api/v5/trade/order", env,
                 params={"instId": _spot_inst(symbol),
                         **({"ordId": str(ord_id)} if ord_id else {"clOrdId": str(client_order_id)})})
    o = rows[0] if rows else {}
    if "state" not in o:
        raise OKXError("N/A", f"spot order query missing state: {list(o)}", "trade/order")
    executed = _acc_fill(o)
    avg = float(o.get("avgPx") or 0)
    return {
        "order_id": str(o.get("ordId", "")),
        "status": o.get("state"),
        "avg_price": avg,
        "orig_qty": float(o.get("sz") or 0),
        "executed_qty": executed,
        "quote_qty": executed * avg,
        "commission": abs(float(o.get("fee") or 0)),
        "commission_asset": o.get("feeCcy") or "",
        "client_order_id": o.get("clOrdId") or "",
        "raw": o,
    }


def place_spot_market_order(env, symbol, side, base_qty=None, quote_qty=None,
                            client_order_id=None, confirm_timeout=15):
    """Confirmed spot market order. side: 'buy'|'sell'. BUYs size in QUOTE
    currency (tgtCcy=quote_ccy, sz=USDT amount — no price conversion on our
    side); SELLs in base qty floored to the spot step. Below min → False.
    Guard: buy=entry, sell=reduce — classified
    off tdMode=cash in _order_intent."""
    inst = _spot_inst(symbol)
    side = side.lower()
    if side not in ("buy", "sell"):
        raise ValueError(f"side must be buy|sell, got {side!r}")
    body = {"instId": inst, "tdMode": "cash", "side": side, "ordType": "market"}
    if side == "buy":
        if quote_qty is None:
            raise ValueError("spot buys are sized in quote currency — pass quote_qty")
        body["tgtCcy"] = "quote_ccy"
        body["sz"] = f"{float(quote_qty):.2f}"
    else:
        if base_qty is None:
            raise ValueError("spot sells are sized in base currency — pass base_qty")
        body["tgtCcy"] = "base_ccy"
        try:
            body["sz"] = format_spot_qty(env, symbol, base_qty)
        except ValueError as e:
            if "not open for spot trading" in str(e):
                raise
            return False
    if client_order_id:
        body["clOrdId"] = client_order_id
    try:
        rows = _request("POST", "/api/v5/trade/order", env, body)
    except OKXError as e:
        # 51020 = order amount below the minimum — the contract's skip
        if str(e.code) == "51020":
            return False
        raise
    ord_id = (rows[0] if rows else {}).get("ordId")
    if not ord_id:
        raise OrderNotConfirmed(f"spot order {client_order_id} accepted without an ordId ({rows}) — it may "
                                f"have filled; do not resubmit", client_order_id=client_order_id)
    return _confirm(env, symbol, ord_id, get_spot_order, timeout=confirm_timeout)


def place_spot_limit_order(env, symbol, side, base_qty, price, client_order_id=None,
                           post_only=False):
    """Spot limit order, UNCONFIRMED — it may rest; track via get_spot_order,
    cancel via cancel_spot_order (chase contract). sz is BASE units on BOTH
    sides for limit orders — tgtCcy only applies to spot MARKET orders, the
    quote-sized market-buy convention does NOT carry over (OKX docs +
    ccxt-verified: ccxt only branches on tgtCcy for market buys). price a raw
    float floored to the SPOT tick here. post_only=True sends
    ordType=post_only and probes the accepted order once — see
    _post_only_probe. Below min sz → False (intentional skip).
    Guard: buy=entry (halt blocks), sell=reduce — off tdMode=cash."""
    inst = _spot_inst(symbol)
    side = side.lower()
    if side not in ("buy", "sell"):
        raise ValueError(f"side must be buy|sell, got {side!r}")
    try:
        sz = format_spot_qty(env, symbol, base_qty)
    except ValueError as e:
        if "not open for spot trading" in str(e):
            raise
        return False
    body = {
        "instId": inst,
        "tdMode": "cash",
        "side": side,
        "ordType": "post_only" if post_only else "limit",
        "sz": sz,
        "px": format_spot_price(env, symbol, price),
    }
    if client_order_id:
        body["clOrdId"] = client_order_id
    try:
        rows = _request("POST", "/api/v5/trade/order", env, body)
    except OKXError as e:
        # 51020 = order amount below the minimum — the contract's skip
        if str(e.code) == "51020":
            return False
        raise
    ord_id = (rows[0] if rows else {}).get("ordId")
    if not ord_id:
        raise OrderNotConfirmed(f"spot limit order {client_order_id} accepted without an ordId ({rows}) — it "
                                f"may rest or have filled; do not resubmit", client_order_id=client_order_id)
    if post_only:
        rejected = _post_only_probe(env, symbol, ord_id, get_spot_order)
        if rejected is not None:
            return rejected
    return {"order_id": str(ord_id), "status": "open",
            "client_order_id": client_order_id or "", "raw": rows[0]}


def cancel_spot_order(env, symbol, order_id=None, client_order_id=None):
    """Spot twin of cancel_order — same idempotent-safe contract
    (already filled / canceled / unknown → {'status': 'already_gone'})."""
    return _cancel(env, _spot_inst(symbol), order_id, client_order_id)


def get_spot_bbo(env, symbol):
    """Spot twin of get_bbo — real top-of-book from the spot ticker's
    bidPx/askPx, never last price."""
    return _bbo(env, _spot_inst(symbol), symbol)


def get_spot_open_orders(env, symbol=None):
    """Open spot orders, rows annotated per _annotate_open_rows (spot instIds
    have no -SWAP suffix — the same strip is a no-op)."""
    params = {"instType": "SPOT"}
    if symbol:
        params["instId"] = _spot_inst(symbol)
    return _annotate_open_rows(
        _send("GET", "/api/v5/trade/orders-pending", env, params=params) or [])


def get_spot_balances(env):
    """{asset: available+frozen} in the TRADING account (OKX is unified —
    spot coins live there, not in a separate spot wallet)."""
    rows = _send("GET", "/api/v5/account/balance", env)
    out = {}
    for acct in rows:
        for d in acct.get("details", []):
            amt = float(d.get("eq", 0) or 0)
            if amt > 0:
                out[d.get("ccy")] = amt
    return out


def get_spot_price(env, symbol):
    rows = _send("GET", "/api/v5/market/ticker", env,
                 params={"instId": _spot_inst(symbol)})
    return float((rows[0] if rows else {})["last"])
