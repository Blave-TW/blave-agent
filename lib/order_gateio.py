"""
Gate.io order execution library — USDT perpetual futures + spot.

Companion to lib/account_gateio.py (equity/positions). Credentials:
GATEIO_API_KEY / GATEIO_SECRET_KEY in .env (web 下單設定 names;
GATE_API_KEY / GATE_SECRET_KEY accepted as a fallback). Set GATEIO_DEMO=true to route
every request to the Gate.io TestNet (api-testnet.gateapi.io, TestNet keys).

Broker attribution (Blave) is the header `X-Gate-Channel-Id: blave` on EVERY
request — injected by the transport here, callers never handle it.

Design rules (same contract as order_binance / order_bingx / order_okx):
FAIL LOUD / CONFIRMED-NOT-SENT / HALTABLE+AUDITED via lib/guard /
ATTRIBUTION on every request. Idempotency caveat: the `text` custom id is a
LABEL — Gate.io does NOT reject duplicate ids AT ALL (measured live
2026-08-05: two orders with the identical text both filled; there is not
even Binance/OKX's un-filled-window dedup), so an order POST that may have
reached Gate.io is never sent again: a futures market order whose outcome is
unknown raises a parkable OrderNotConfirmed (lib/unconfirmed) and is looked up
by resolve_unknown_order, never resubmitted.

Gate.io quirks handled here (SDK-cross-checked AND measured live 2026-08-05
on a real account, single and dual mode, futures + spot):
- futures `size` is signed CONTRACTS (positive=buy/long, negative=sell/
  short) — base qty is converted via the contract's quanto_multiplier
  (the OKX ctVal pitfall; callers always pass BASE units, conversion lives
  only in this file, Decimal end-to-end)
- market order = price "0" + tif "ioc"; whole-position close = size 0 +
  close true (single mode) / auto_size close_long|close_short (dual mode)
- dual (hedge) mode: reduce_only + order sign uniquely addresses the side
  (a reduce-only sell can only reduce the long side)
- conditional (SL/TP) orders live on /futures/usdt/price_orders with their
  own id namespace + open/cancel endpoints — regular order queries never
  see them
- spot market BUYs size in QUOTE currency (amount=USDT), SELLs in base —
  Gate.io's native semantics, exactly the cross-venue spot contract
- spot BUY fees are deducted from the RECEIVED BASE asset (measured: bought
  0.000093 BTC, fee 9.3e-8 BTC) — executed_qty is NOT what landed in the
  wallet; to sell inventory down, size from get_spot_balances, never from a
  buy's executed_qty (selling executed_qty raises BALANCE_NOT_ENOUGH)
- a futures account does not EXIST until the first transfer into it
  (USER_NOT_FOUND — handled as a state in lib/account_gateio, not a broken
  key); an untouched contract has no position record (POSITION_NOT_FOUND —
  get_leverage returns 0)
- errors are {"label", "message"} with 4xx/5xx — label is the machine-
  readable part and is surfaced first
- attribution lands verifiably: fills carry biz_info "ch:blave", price
  orders carry broker "blave" (measured on live orders)
- limit layer (chase executor contract): post_only maps to tif "poc"; a poc
  order that would cross the book is REJECTED with 4xx label
  POC_FILL_IMMEDIATELY / ORDER_POC_IMMEDIATE (live-verified) — surfaced as
  {'status': 'post_only_rejected'}, never an exception
"""

import hashlib
import hmac
import json
import os
import time
from decimal import Decimal, ROUND_DOWN

import requests

from lib import guard
try:
    from lib import reject_token
except ImportError:  # half-updated workspace (lib/reject_token.py not landed): orders work, messages go out untagged
    from types import SimpleNamespace as _NS
    reject_token = _NS(tag=lambda kind, msg: str(msg), from_code=lambda *a, **k: None, credential_codes=lambda v: frozenset(),
                       **{k: k.lower() for k in ("INSUFFICIENT_MARGIN", "BELOW_MIN_SIZE", "SYMBOL_UNAVAILABLE",
                                                 "KEY_PERMISSION", "REDUCE_ONLY_REJECTED", "PAPER_MARGIN")})

guard.mark_money_process()  # Stop in the chat never kills this process (lib/guard)

LIVE_HOST = "https://api.gateio.ws"
# TestNet (spot + futures on one host; keys are APIv4 keys created with account
# type "TestNet"). The older fx-api-testnet.gateio.ws answers 502.
DEMO_HOST = "https://api-testnet.gateapi.io"
PREFIX = "/api/v4"

_rules_cache = {}      # contract/pair -> rules (per-process)
_pos_mode_cache = {}   # api_key -> "single" | "dual"


class GateioError(Exception):
    """Raised on any Gate.io error response or unexpected shape. code carries
    the response's machine-readable `label` (HTTP status as fallback)."""

    def __init__(self, code, msg, path=""):
        self.code = code
        self.msg = msg
        kind = reject_token.from_code(code, _REJECT_CODES, reject_token.credential_codes("gateio"))
        super().__init__(reject_token.tag(kind, f"Gate.io error {code}: {msg or '(empty msg)'} | {path}"))


# lib/reject_token kinds: BALANCE_NOT_ENOUGH measured on a spot sell (lib/order_gateio.py module
# docstring, references/lib.md). INSUFFICIENT_AVAILABLE — "Balance is not enough" — read on
# 2026-11-16 at https://www.gate.com/docs/developers/apiv4/en/ › Error Handling › "Futures
# related label list" (label and meaning read verbatim from the rendered page). Rejected keys:
# account_gateio._CREDENTIAL. That table also lists SIZE_TOO_SMALL and POSITION_EMPTY, not
# classified here yet; ORDER_SIZE_TOO_SMALL and REDUCE_ONLY_FAIL from the order-copy spec are not
# on it. CONTRACT_NOT_FOUND: on that table, and measured 2026-11-21 on the public futures ticker
# and contract endpoints for a contract Gate.io does not list.
_REJECT_CODES = {"BALANCE_NOT_ENOUGH": reject_token.INSUFFICIENT_MARGIN,
                 "INSUFFICIENT_AVAILABLE": reject_token.INSUFFICIENT_MARGIN,
                 "CONTRACT_NOT_FOUND": reject_token.SYMBOL_UNAVAILABLE}


# A market order whose worst fill would land too far from the mark price is
# refused outright (MARKET_PRICE_TOO_DEVIATED — measured on the testnet: ask 4.7%
# over mark, order_price_deviate 0.02). Nothing filled; the book is thin or off
# the index for now. The token is what the desktop and web match on.
PRICE_DEVIATED_TOKEN = "gateio_price_deviated"
PRICE_DEVIATED_MSG = ("Gate.io 盤口偏離標記價太遠，市價單被交易所擋下（沒有成交）："
                      "多半是這個合約一時流動性不足，下一輪會自動再試")


class PriceDeviatedError(GateioError):
    """MARKET_PRICE_TOO_DEVIATED — refused before matching, nothing filled."""

    def __init__(self, code, msg, path=""):
        super().__init__(code, msg, path)
        self.args = (f"{PRICE_DEVIATED_MSG} [{PRICE_DEVIATED_TOKEN}] "
                     f"(Gate.io {code}: {msg} | {path})",)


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
    """An order Gate.io took, or may have taken, whose outcome is not known: no
    usable answer to the POST, or no terminal state read before the confirm
    timeout. It may have filled — query it, never resubmit (text ids do NOT
    dedup here). A futures market order carries venue / venue_symbol (canonical)
    / order_id or client_order_id (the full `t-` text) so lib/portfolio can park
    it, and so does a futures limit order (`limit`: it may rest). Spot: lib/venue_wiring._spot_unknown adds it."""


class _SendUnknown(Exception):
    """An order POST whose outcome is unknown; _request turns it into OrderNotConfirmed."""


class ProtectionFailed(Exception):
    """Position is OPEN but a protective (SL/TP) order could not be placed or
    verified. The position is NAKED — alert the user immediately."""


# ── transport ────────────────────────────────────────────────────────────────

TIMESTAMP_ERROR = "REQUEST_EXPIRED"
_time_offset = {"s": 0.0}  # Gate.io's clock − ours, set by _sync_time


def _demo(env):
    # GATE_* accepted like the key names (manager/close_symbol.py sets both)
    return any(str(env.get(k, os.environ.get(k, ""))).lower() == "true"
               for k in ("GATEIO_DEMO", "GATE_DEMO"))


def _host(env):
    return DEMO_HOST if _demo(env) else LIVE_HOST


def _sync_time(env):
    """After a REQUEST_EXPIRED (Gate.io accepts a Timestamp within 60 s of its
    clock): offset against Gate.io's own clock (/spot/time, public), best-effort —
    a failed read keeps the old offset and the retry still goes out."""
    try:
        t0 = time.time()
        r = requests.get(_host(env) + PREFIX + "/spot/time",
                         headers={"X-Gate-Channel-Id": "blave"}, timeout=5)
        t1 = time.time()
        server_ms = int(r.json()["server_time"])
        _time_offset["s"] = (server_ms - int((t0 + t1) / 2 * 1000)) / 1000.0
    except Exception:
        pass


def _creds(env):
    api_key = env.get("GATEIO_API_KEY") or env.get("GATE_API_KEY")
    secret = env.get("GATEIO_SECRET_KEY") or env.get("GATE_SECRET_KEY")
    if not api_key or not secret:
        raise ValueError("GATEIO_API_KEY / GATEIO_SECRET_KEY missing from .env")
    return api_key, secret


def _reduce_semantics(p):
    return (str(p.get("reduce_only", "")).lower() == "true"
            or p.get("reduce_only") is True
            or p.get("close") is True
            or str(p.get("close", "")).lower() == "true"
            or p.get("auto_size") in ("close_long", "close_short"))


def _order_intent(method, path, body):
    """'entry' | 'reduce' | 'protective' | 'cancel' | None. Same S1 rule as
    the other libs: a conditional TYPE alone is not protective — it must
    carry reduce semantics, otherwise it is an entry and HALT blocks it."""
    if method == "DELETE" and ("/orders" in path or "/price_orders" in path):
        return "cancel"
    if method != "POST":
        return None
    p = body or {}
    if path == "/futures/usdt/orders":
        return "reduce" if _reduce_semantics(p) else "entry"
    if path == "/futures/usdt/price_orders":
        return "protective" if _reduce_semantics(p.get("initial") or {}) else "entry"
    if path == "/spot/orders":
        # spot has no positions: BUY builds exposure, SELL liquidates inventory
        return "reduce" if p.get("side") == "sell" else "entry"
    return None


_AUDIT_PARAM_KEYS = ("contract", "currency_pair", "side", "size", "price",
                     "tif", "reduce_only", "close", "auto_size", "amount",
                     "type", "text")


def _audit_fields(body):
    p = body or {}
    fields = {k: p[k] for k in _AUDIT_PARAM_KEYS if k in p}
    init = p.get("initial") or {}
    fields.update({k: init[k] for k in _AUDIT_PARAM_KEYS if k in init})
    trig = p.get("trigger") or {}
    if "price" in trig:
        fields["trigger_price"] = trig["price"]
    return fields


def _request(method, path, env, body=None, query="", retries=3):
    """Signed request with guard gate + audit on order-mutating calls."""
    intent = _order_intent(method, path, body)
    if intent is not None:
        fields = _audit_fields(body)
        fields["intent"] = intent
        guard.check_restart_stop(intent, fields)
        guard.check_account("gateio", env, intent, fields)
        fields["demo"] = _demo(env)
        if intent == "entry" and guard.entry_blocked():
            guard.audit("order_denied_halt", **fields)
            raise guard.Halted(
                f"state/HALT is set ({guard.halt_info()}) — entry order for "
                f"{fields.get('contract') or fields.get('currency_pair')} refused "
                f"before reaching the exchange. Trading is paused: only cancels go "
                f"out. Only the user resumes trading "
                f"(啟動下單 on the 自動下單 page); never clear the halt for them. "
                f"The one exception is the user's own program: python3 -m lib.halt_release (AGENTS.md › Kill Switch)."
            )
        guard.audit("order_attempt", **fields)
        placing = method == "POST" and path in _PLACING_PATHS
        try:
            data = _send(method, path, env, body, query, retries, no_resend=placing)
        except _SendUnknown as e:
            p = body or {}
            cid = p.get("text")
            guard.audit("order_unknown", error=str(e), client_order_id=cid, **fields)
            # no venue = not parkable; the futures place_market_order / place_limit_order set it
            raise OrderNotConfirmed(
                f"order {cid} sent, no answer ({e}) — it may have filled; check the position, "
                f"do not resubmit", client_order_id=cid) from e
        except Exception as e:
            guard.audit("order_error", error=str(e), **fields)
            raise
        oid = data.get("id") if isinstance(data, dict) else ""
        guard.audit("order_ok", order_id=str(oid or ""), **fields)
        return data
    return _send(method, path, env, body, query, retries)


# order POSTs that are never resent once they may have reached Gate.io (price_orders: SL/TP
# keep the old transport)
_PLACING_PATHS = ("/futures/usdt/orders", "/spot/orders")
# Gate.io APIv4 error labels, "Server errors" section: INTERNAL / SERVER_ERROR "Internal server
# error", INTERNAL_SERVER_ERROR "Operation failed, please try again later", TOO_BUSY "Server is
# too busy at the moment" — an order POST answered with one may have executed, whatever its status
SEND_UNKNOWN_LABELS = {"INTERNAL", "SERVER_ERROR", "INTERNAL_SERVER_ERROR", "TOO_BUSY"}


def _never_sent(e):
    """A requests ConnectionError raised before any byte went out: the socket could not be
    opened (refused, unreachable, DNS — urllib3 NewConnectionError / NameResolutionError,
    wrapped in MaxRetryError). A TLS handshake timeout surfaces as ReadTimeout and cannot be
    told apart from a lost answer, so it stays unknown."""
    try:
        from urllib3.exceptions import NewConnectionError
    except ImportError:
        return False
    inner = e.args[0] if e.args else None
    return isinstance(getattr(inner, "reason", None), NewConnectionError) \
        or isinstance(inner, NewConnectionError)


def _send(method, path, env, body=None, query="", retries=3, no_resend=False):
    """no_resend (order POSTs): once the request may have reached Gate.io it is never sent
    again — `text` ids have ZERO dedup (measured: two identical-text orders both fill). A
    dropped connection, a read timeout, a body cut mid-transfer, a 5xx, or a 2xx that is
    empty or not JSON raises _SendUnknown. Only a connect timeout, a socket that never opened
    (refused, DNS) and REQUEST_EXPIRED (refused at authentication, re-signed) go out again."""
    api_key, secret = _creds(env)
    body_str = "" if body is None else json.dumps(body)
    last_err = None
    resynced = False
    for attempt in range(retries):
        ts = str(int(time.time() + _time_offset["s"]))
        payload_hash = hashlib.sha512(body_str.encode()).hexdigest()
        sign_str = "\n".join([method.upper(), PREFIX + path, query, payload_hash, ts])
        sig = hmac.new(secret.encode(), sign_str.encode(), hashlib.sha512).hexdigest()
        headers = {
            "KEY": api_key,
            "Timestamp": ts,
            "SIGN": sig,
            "Content-Type": "application/json",
            "X-Gate-Channel-Id": "blave",  # broker attribution — MANDATORY
        }
        url = _host(env) + PREFIX + path + ("?" + query if query else "")
        try:
            r = requests.request(method, url, headers=headers,
                                 data=body_str or None, timeout=10)
        except requests.exceptions.ConnectTimeout as e:
            last_err = e  # no connection was made: nothing reached Gate.io
            if attempt == retries - 1 or (method.upper() == "POST" and not no_resend):
                raise
            time.sleep(1 + attempt)
            continue
        except (requests.exceptions.InvalidURL, requests.exceptions.MissingSchema,
                requests.exceptions.InvalidSchema, requests.exceptions.InvalidHeader):
            raise  # refused before anything was sent
        except requests.exceptions.RequestException as e:
            if no_resend and _never_sent(e):
                last_err = e  # refused / DNS failure: no socket, nothing reached Gate.io
                if attempt == retries - 1:
                    raise
                time.sleep(1 + attempt)
                continue
            if no_resend:
                # a reset, a read timeout, a body cut mid-transfer: the order may be in
                raise _SendUnknown(f"{type(e).__name__}: {str(e)[:120]}") from e
            # other POSTs (leverage, SL/TP) fail loud; GET/DELETE retry a dropped connection
            if method.upper() == "POST" or not isinstance(e, requests.exceptions.ConnectionError):
                raise
            last_err = e
            if attempt == retries - 1:
                raise
            time.sleep(1 + attempt)
            continue
        if no_resend and r.status_code >= 500:
            raise _SendUnknown(f"HTTP {r.status_code}: {r.text[:120]}")
        if not r.ok:
            try:
                err = r.json()
            except ValueError:
                err = {}
            label = err.get("label", r.status_code)
            if label == TIMESTAMP_ERROR and not resynced and attempt < retries - 1:
                # refused at authentication — resending cannot double anything
                resynced = True
                _sync_time(env)
                last_err = GateioError(label, err.get("message", ""), path)
                continue
            if no_resend and label in SEND_UNKNOWN_LABELS:
                raise _SendUnknown(f"{label}: {err.get('message', '')}")
            cls = PriceDeviatedError if label == "MARKET_PRICE_TOO_DEVIATED" else GateioError
            ex = cls(label, err.get("message", r.text[:120]), path)
            ex.status = r.status_code
            raise ex
        if not r.text:
            if no_resend:
                raise _SendUnknown(f"HTTP {r.status_code} empty body")
            return {}  # DELETE endpoints return empty bodies
        try:
            data = r.json()
        except ValueError:
            if no_resend:
                raise _SendUnknown(f"HTTP {r.status_code} non-JSON ({r.text[:80]})")
            raise GateioError(r.status_code, f"non-JSON response ({r.text[:120]})", path)
        if no_resend and not isinstance(data, dict):
            raise _SendUnknown(f"HTTP {r.status_code} not an order ({r.text[:80]})")
        return data
    raise last_err


# ── symbols / rules ─────────────────────────────────────────────────────────

def _contract(sym):
    """Canonical dashless (BTCUSDT) → Gate.io contract (BTC_USDT)."""
    sym = (sym or "").replace("-", "").replace("_", "").upper()
    for quote in ("USDT", "USDC"):
        if sym.endswith(quote) and len(sym) > len(quote):
            return f"{sym[:-len(quote)]}_{quote}"
    raise ValueError(reject_token.tag(reject_token.SYMBOL_UNAVAILABLE, f"cannot derive Gate.io contract from {sym!r}"))


def _futures_rules(env, symbol):
    c = _contract(symbol)
    key = f"fut:{c}"
    if key not in _rules_cache:
        r = _send("GET", f"/futures/usdt/contracts/{c}", env)
        _rules_cache[key] = {
            "multiplier": str(r.get("quanto_multiplier") or "1"),  # base per contract
            "min_ct": int(r.get("order_size_min") or 1),           # contracts
            "tick": str(r.get("order_price_round") or "0.01"),
            "active": not r.get("in_delisting", False),
            "equity": None if r.get("contract_type") is None else r["contract_type"] == "stocks",
        }
    return _rules_cache[key]


def get_contract_rules(env, symbol):
    """Cross-venue contract: {'step','min_qty','min_notional','contract_value'}
    with min_qty in BASE units (min contracts × multiplier). step is the sz
    step in CONTRACTS (always 1 on Gate.io) — use format_qty, never convert
    by hand."""
    r = _futures_rules(env, symbol)
    return {
        "step": "1",
        "min_qty": r["min_ct"] * float(r["multiplier"]),
        "min_notional": 0.0,  # Gate.io futures gate on min contracts, not notional
        "contract_value": float(r["multiplier"]),
        "price_tick": r["tick"],
        "active": r["active"],
        "equity": r.get("equity"),
        # only a stock maps (venue_traits instrument_class "stock"): "metals" also files
        # PAXG_USDT, a coin on Binance
        "category": "EQUITY" if r.get("equity") else None,
    }


def format_qty(env, symbol, qty, price=None):
    """BASE qty → CONTRACTS string (integer) floored. Raises ValueError below
    the minimum or on a delisting contract. Callers use this ONLY as the
    min-size gate — never feed the return into place_market_order (it would
    re-convert contracts→contracts and oversize N× — the manager.md pitfall)."""
    r = _futures_rules(env, symbol)
    if not r["active"]:
        e = ValueError(reject_token.tag(reject_token.SYMBOL_UNAVAILABLE, f"{symbol} is not open for trading"))
        e.wont_clear = "symbol"   # lib/portfolio._wont_clear: in_delisting, Gate.io's own word
        raise e
    # Decimal all the way: float division under-sizes by a whole contract at
    # exact multiples (the OKX 0.01/0.1 lesson)
    contracts = int(Decimal(str(qty)) / Decimal(r["multiplier"]))
    if contracts < r["min_ct"] or contracts <= 0:
        raise ValueError(reject_token.tag(reject_token.BELOW_MIN_SIZE,
            f"{symbol} qty {qty} = {contracts} contracts, below minimum {r['min_ct']}"
        ))
    return str(contracts)


def format_price(env, symbol, price):
    r = _futures_rules(env, symbol)
    tick = Decimal(r["tick"]).normalize()
    return format(Decimal(str(price)).quantize(tick, rounding=ROUND_DOWN), "f")


def _cid():
    """Gate.io custom id: `t-` prefix, ≤28 bytes after it, [0-9A-Za-z_.-]."""
    return "t-rc" + time.strftime("%y%m%d%H%M%S") + f"{int(time.time() * 1000) % 1000:03d}"


def _text(client_order_id=None):
    if not client_order_id:
        return _cid()
    cid = str(client_order_id)
    out = cid if cid.startswith("t-") else f"t-{cid}"
    # over-long raises instead of truncating (order_binance.py convention):
    # a silently shortened id desyncs the caller's records from the audit log
    if len(out.encode()) > 30:  # "t-" + ≤28 bytes
        raise ValueError(f"client_order_id too long for Gate.io ({cid[:40]}...)")
    return out


# ── position mode ───────────────────────────────────────────────────────────

def get_position_mode(env):
    """'single' | 'dual' (hedge). Cached per api key per process."""
    key, _ = _creds(env)
    if key not in _pos_mode_cache:
        acct = _send("GET", "/futures/usdt/accounts", env)
        _pos_mode_cache[key] = "dual" if acct.get("in_dual_mode") else "single"
    return _pos_mode_cache[key]


# ── orders (futures) ────────────────────────────────────────────────────────

def get_order(env, symbol, order_id):
    """Futures order by id, normalized. executed_qty is BASE units (size/left
    are contracts — converted here). Order responses carry no fee; commission
    is fetched best-effort from my_trades. order_id may also be our `t-` text,
    for a limited time: the docs disagree ("within 60 seconds after the end of
    the order", SDK FuturesApi.md; "only for 30 minutes since creation", APIv4).
    Testnet 2026-10-30: a filled order was still found by text 1,883 s after it
    ended; zero-fill / cancelled orders and mainnet not measured."""
    o = _send("GET", f"/futures/usdt/orders/{order_id}", env)
    if "status" not in o:
        raise GateioError("N/A", f"order query missing status: {list(o)}", "orders")
    mult = float(_futures_rules(env, symbol)["multiplier"])
    size = float(o.get("size", 0) or 0)
    left = float(o.get("left", 0) or 0)
    filled_ct = abs(size - left)
    status = o.get("status")          # open | finished
    finish_as = o.get("finish_as")    # filled | cancelled | ioc | ...
    # how much an ended order filled not given, or a filled one with 0, is no answer: read as nothing filled it is sent again
    if status == "finished" and (None in (o.get("size"), o.get("left")) or "" in (o.get("size"), o.get("left"))
                                 or finish_as == "filled" and not filled_ct):
        raise GateioError("N/A", f"order finished ({finish_as}) without how much it filled "
                                 f"(size {o.get('size')!r}, left {o.get('left')!r})", "orders")
    if status == "finished":
        norm_status = "filled" if (finish_as == "filled" or filled_ct > 0) else "canceled"
    else:
        norm_status = "open"
    commission, commission_asset = 0.0, ""
    if status == "finished" and filled_ct > 0:
        try:  # best-effort — fee lives on trades, not the order
            trades = _send("GET", "/futures/usdt/my_trades", env,
                           query=f"contract={_contract(symbol)}&order={o.get('id', order_id)}")
            commission = sum(abs(float(t.get("fee", 0) or 0)) for t in trades)
            commission_asset = "USDT" if commission else ""
        except Exception:
            pass
    return {
        "order_id": str(o.get("id", "")),
        "status": norm_status,
        "avg_price": float(o.get("fill_price", 0) or 0),
        "executed_qty": filled_ct * mult,
        "orig_qty": abs(size) * mult,
        "commission": commission,
        "commission_asset": commission_asset,
        "client_order_id": o.get("text") or "",
        "raw": o,
    }


TERMINAL_STATUSES = {"filled", "canceled"}  # get_order / get_spot_order normalized


def _confirm(env, symbol, order_id, getter, timeout=15, venue=None):
    """Poll an accepted order to a terminal state. A read that fails (timeout, 5xx, not
    found — the query side lagging the engine) leaves its fate unknown, never rejected: the
    poll goes on, and no terminal state before timeout raises OrderNotConfirmed with the
    order id (venue set only by the futures market path: the parked order is looked up there)."""
    deadline = time.time() + timeout
    order = None
    last_err = None
    while time.time() < deadline:
        try:
            order = getter(env, symbol, order_id)
        except Exception as e:
            last_err = e
            time.sleep(1)
            continue
        if order["status"] == "filled":
            return order
        if order["status"] == "canceled":
            raise GateioError("N/A", f"order {order_id} ended canceled with zero fill",
                              "confirm")
        time.sleep(1)
    state = (order["status"] if order else
             f"not queryable ({type(last_err).__name__}: {str(last_err)[:80]})")
    raise OrderNotConfirmed(
        f"order {order_id} accepted but {state} after {timeout}s — it may have filled; "
        f"check the position, do not resubmit (text ids do not dedup)",
        venue=venue, venue_symbol=symbol if venue else None, order_id=str(order_id))


def place_market_order(env, symbol, direction, qty, client_order_id=None,
                       reduce_only=False, confirm_timeout=15):
    """Confirmed futures market order (price "0" + tif ioc). qty is BASE units
    (converted to signed contracts internally). direction: 'long'|'short' =
    the position this order builds (when reduce_only, the position it
    reduces). Below min contracts → False (intentional skip). Dual (hedge)
    mode needs no posSide field — reduce_only + the order's sign uniquely
    addresses the side (a reduce-only sell can only reduce the long side)."""
    guard.arm_restore(symbol, direction, qty, reduce_only)  # HALT's one netted-restore pass
    c = _contract(symbol)
    try:
        ct = int(format_qty(env, symbol, qty))
    except ValueError as e:
        if "not open for trading" in str(e):
            raise
        return False
    if reduce_only:
        signed = -ct if direction == "long" else ct   # sell closes long
    else:
        signed = ct if direction == "long" else -ct
    body = {
        "contract": c,
        "size": signed,
        "price": "0",
        "tif": "ioc",
        "text": _text(client_order_id),
    }
    if reduce_only:
        body["reduce_only"] = True
    text = body["text"]
    try:
        try:
            placed = _request("POST", "/futures/usdt/orders", env, body)
        except OrderNotConfirmed:
            order_id = _id_by_text(env, symbol, text)
            if not order_id:
                raise
            placed = {"id": order_id}
        order_id = placed.get("id") or _id_by_text(env, symbol, text)
        if not order_id:
            # a 2xx JSON answer is Gate.io's success: the order may be in, only its id is missing
            raise OrderNotConfirmed(
                f"order {text} accepted without an id ({str(placed)[:120]}) — it may have filled; "
                f"check the position, do not resubmit", venue="gateio", client_order_id=text)
        if (placed.get("status") == "finished" and "size" in placed and "left" in placed
                and placed.get("finish_as") != "filled" and not _filled_ct(placed)):
            # the POST answer itself says it ended with nothing filled (e.g. ioc on an empty
            # book): known, and polling it could read "not found" for the whole window
            raise GateioError("N/A", f"order {order_id} ended {placed.get('finish_as')} with "
                                     f"zero fill", "orders")
        return _confirm(env, symbol, order_id, get_order, timeout=confirm_timeout,
                        venue="gateio")
    except OrderNotConfirmed as e:
        # canonical dashless: the parked order is queried with it through get_order
        e.venue = "gateio"
        e.venue_symbol = c.replace("_", "")
        e.client_order_id = e.client_order_id or text
        raise


def _id_by_text(env, symbol, text):
    """A text lookup has a limited lifetime (get_order) and the next round is minutes
    away: read it now. None = not found / any error — still unknown (parked;
    resolve_unknown_order then matches fills by text)."""
    try:
        return get_order(env, symbol, text)["order_id"] or None
    except Exception:
        return None


def _by_text(getter, env, symbol, text):
    """Gate.io's own row of an order known only by our text, None when not found / any error."""
    try:
        o = getter(env, symbol, text)
        return o["raw"] if o["order_id"] and o["client_order_id"] == text else None
    except Exception:
        return None


def _resting_by_text(env, symbol, text):
    """Our order's row in the contract's open orders, None when they do not list it. Raises when they cannot be
    read, or fill a whole page (100): an order past it would read as ended."""
    rows = get_open_orders(env, symbol)
    hit = next((o for o in rows if o["client_order_id"] == text and o["order_id"]), None)
    if hit is None and len(rows) >= 100:
        raise GateioError("N/A", f"{symbol}: more open orders than one page", "orders")
    return hit


def _filled_ct(o):
    return abs(abs(float(o.get("size", 0) or 0)) - abs(float(o.get("left", 0) or 0)))


# fills are searched from PARK_TRADE_LOOKBACK_S before the park to PARK_TRADE_LOOKAHEAD_S after
# it — a market order fills before it is parked, so the window is fixed, never grows with the
# park's age (same as order_bingx)
PARK_TRADE_LOOKBACK_S = 300
PARK_TRADE_LOOKAHEAD_S = 600
_TRADES_PAGE = 100   # my_trades_timerange's documented default; its maximum is not documented
_TRADES_MAX_PAGES = 20


def resolve_unknown_order(env, symbol, order_id=None, client_order_id=None, parked_at=None,
                          now=None, limit=False):
    """A parked futures market order's outcome (lib/unconfirmed): (executed_qty, avg_price) in
    BASE units once it is terminal — qty 0 = it ended without a fill — None while unknown.
    Read-only. Query single order by id, or by our `t-` text when only that is known (Gate.io
    finds a text only for a limited time — see get_order); when that answers ORDER_NOT_FOUND, the
    account's fills on the contract around the park (my_trades_timerange — each row carries the
    order's text and order_id) matched on that id / text: any → those, at their VWAP. Nothing
    matched stays unknown however long ago it was parked: a zero-fill order is not retrievable
    10 minutes after it is cancelled (official API docs), so "not found, no fills" cannot tell
    "never arrived" from "aged out", and releasing an order that did fill sends it again (the
    way out is unconfirmed.resolve).
    limit: the order may still rest and fill later. Only ORDER_NOT_FOUND says it ended (an order in the
    book is always found by its id; by our text only for a while, so the open orders must not list it either —
    unreadable = unknown), and its fills are searched up to now."""
    ident = order_id or client_order_id
    if not ident:
        return None
    try:
        order = get_order(env, symbol, ident)
    except GateioError as e:
        # a text past its lookup window may answer another 4xx label than ORDER_NOT_FOUND
        by_text_4xx = not order_id and not limit and 400 <= (getattr(e, "status", None) or 0) < 500
        if e.code != "ORDER_NOT_FOUND" and not by_text_4xx:
            return None
        if limit and not order_id:
            try:
                if _resting_by_text(env, symbol, client_order_id):
                    return None
            except Exception:
                return None
        return _fills_of(env, symbol, order_id, client_order_id, parked_at,
                         until=(time.time() if now is None else now) if limit else None)
    except Exception:
        return None
    if order["status"] not in TERMINAL_STATUSES:
        return None
    qty, price = order["executed_qty"], order["avg_price"]
    return (qty, price) if qty <= 0 or price > 0 else None


def _fills_of(env, symbol, order_id, client_order_id, parked_at, until=None):
    if not parked_at:
        return None
    try:
        mult = Decimal(_futures_rules(env, symbol)["multiplier"])
        start = int(float(parked_at) - PARK_TRADE_LOOKBACK_S + _time_offset["s"])
        end = int(max(float(parked_at) + PARK_TRADE_LOOKAHEAD_S, until or 0) + _time_offset["s"])
        rows = {}   # by trade id: a fill landing between pages shifts the offsets
        for page in range(_TRADES_MAX_PAGES):
            got = _send("GET", "/futures/usdt/my_trades_timerange", env,
                        query=f"contract={_contract(symbol)}&from={start}&to={end}"
                              f"&limit={_TRADES_PAGE}&offset={page * _TRADES_PAGE}") or []
            for f in got:
                key = (f.get("trade_id") or f.get("id")) if isinstance(f, dict) else None
                rows[key if key is not None else ("row", page, len(rows))] = f
            if len(got) < _TRADES_PAGE:
                break
        else:
            return None  # more fills than the pages read: the order's could be past them
    except Exception:
        return None
    want_oid = str(order_id) if order_id else None
    want_text = str(client_order_id) if client_order_id else None
    mine = [f for f in rows.values() if isinstance(f, dict) and (
        (want_oid and str(f.get("order_id") or "") == want_oid)
        or (want_text and str(f.get("text") or "") == want_text))]
    ct = sum(abs(Decimal(str(f.get("size") or 0))) for f in mine)
    if ct <= 0:
        return None
    notional = sum(abs(Decimal(str(f.get("size") or 0))) * Decimal(str(f.get("price") or 0))
                   for f in mine)
    px = float(notional / ct)
    return (float(ct * mult), px) if px > 0 else None


def place_limit_order(env, symbol, direction, qty, price, client_order_id=None,
                      reduce_only=False, time_in_force="GTC", post_only=False):
    """Futures limit order, UNCONFIRMED — limit orders may rest; track via
    get_order and cancel via cancel_order, always by the returned order_id.
    qty is BASE units (signed contracts internally, same convention as
    place_market_order), price a raw float formatted to the contract tick
    here. post_only=True maps to tif "poc"; a poc order that would cross is
    rejected with label POC_FILL_IMMEDIATELY and returned as
    {'status': 'post_only_rejected'} instead of raising (chase contract —
    the executor re-reads the book and re-posts). Below min contracts →
    False (intentional skip)."""
    c = _contract(symbol)
    try:
        ct = int(format_qty(env, symbol, qty))
    except ValueError as e:
        if "not open for trading" in str(e):
            raise
        return False
    if reduce_only:
        signed = -ct if direction == "long" else ct   # sell closes long
    else:
        signed = ct if direction == "long" else -ct
    tif = "poc" if post_only else str(time_in_force).lower()
    if tif not in ("gtc", "ioc", "poc", "fok"):
        raise ValueError(f"unsupported time_in_force {time_in_force!r}")
    body = {
        "contract": c,
        "size": signed,
        "price": format_price(env, symbol, price),
        "tif": tif,
        "text": _text(client_order_id),
    }
    if reduce_only:
        body["reduce_only"] = True
    try:
        try:
            placed = _request("POST", "/futures/usdt/orders", env, body)
        except OrderNotConfirmed:
            # a text finds an order for a limited time only (get_order): looked up now, not next round
            placed = _by_text(get_order, env, symbol, body["text"])
            if not placed:
                raise
        if not placed.get("id"):
            placed = _by_text(get_order, env, symbol, body["text"]) or placed
        order_id = placed.get("id")
        if not order_id:
            raise OrderNotConfirmed(f"limit order {body['text']} accepted without an id ({str(placed)[:120]}) — it "
                                    f"may rest or have filled; do not resubmit")
    except OrderNotConfirmed as e:
        # canonical dashless: the parked order is queried and cancelled with it
        e.venue, e.venue_symbol, e.client_order_id = "gateio", c.replace("_", ""), body["text"]
        e.limit = True
        raise
    except GateioError as e:
        if e.code in ("POC_FILL_IMMEDIATELY", "ORDER_POC_IMMEDIATE"):
            # ORDER_POC_IMMEDIATE is what futures actually returns (live-verified
            # 2026-08); POC_FILL_IMMEDIATELY is the ccxt/docs spelling — keep both
            return {"status": "post_only_rejected"}
        raise
    if placed.get("status") == "finished":  # crossed and filled on arrival
        filled_ct = abs(float(placed.get("size", 0) or 0)) - abs(float(placed.get("left", 0) or 0))
        status = "filled" if (placed.get("finish_as") == "filled" or filled_ct > 0) else "canceled"
    else:
        status = "open"
    return {
        "order_id": str(order_id),
        "status": status,
        "client_order_id": placed.get("text") or "",
        "raw": placed,
    }


def get_bbo(env, symbol):
    """Real top-of-book {'bid','ask'} from the public futures ticker —
    highest_bid / lowest_ask (SDK FuturesTicker model + CCXT-verified).
    Fails loud when a book side is empty; never substitutes mark/last."""
    rows = _send("GET", "/futures/usdt/tickers", env,
                 query=f"contract={_contract(symbol)}")
    t = rows[0] if rows else {}
    bid, ask = t.get("highest_bid"), t.get("lowest_ask")
    if not bid or not ask:
        raise GateioError("N/A", f"{symbol} ticker missing top-of-book "
                          f"(bid={bid!r} ask={ask!r})", "tickers")
    return {"bid": float(bid), "ask": float(ask)}


def get_mark_price(env, symbol):
    """Live mark price (public futures ticker) — the cross-venue wiring
    contract for USD→qty conversion (lib/venue_wiring.py)."""
    rows = _send("GET", "/futures/usdt/tickers", env,
                 query=f"contract={_contract(symbol)}")
    t = rows[0] if rows else {}
    return float(t.get("mark_price") or t.get("last"))


def close_position(env, symbol, direction, qty, client_order_id=None):
    """Market-close (part of) an existing position, confirmed. direction is
    the POSITION being closed ('long'|'short')."""
    return place_market_order(env, symbol, direction, qty,
                              client_order_id=client_order_id, reduce_only=True)


def close_position_partial(env, symbol, direction, qty, client_order_id=None):
    """Cross-venue reconciler contract name — reduce the position by a BASE
    qty, reduce-only semantics; under HALT only inside a close pass."""
    return close_position(env, symbol, direction, qty,
                          client_order_id=client_order_id)


def get_open_orders(env, symbol=None):
    """Open futures orders — raw rows annotated with the cross-venue keys the
    reconciler's orphan sweep reads: symbol (canonical dashless), order_id
    (str), client_order_id (the full `text`, t- prefix preserved — the rc
    fingerprint match is a substring search)."""
    query = "status=open"
    if symbol:
        query += f"&contract={_contract(symbol)}"
    rows = _send("GET", "/futures/usdt/orders", env, query=query) or []
    for o in rows:
        o["symbol"] = (o.get("contract") or "").replace("_", "")
        o["order_id"] = str(o.get("id", ""))
        o["client_order_id"] = o.get("text") or ""
    return rows


def cancel_order(env, symbol, order_id=None, client_order_id=None):
    """Cancel a futures order by exchange id. By our text: found first and cancelled by its id, which comes
    back as found_order_id — a text finds an ended order for 60 s only (get_order), the id longer; not
    found, nor in the open orders, raises, since it may not be listed yet. Idempotent-safe (chase
    contract): already-finished / unknown ids — labels ORDER_NOT_FOUND /
    ORDER_FINISHED (CCXT-verified) — return {'status': <label>} instead of
    raising; the caller re-reads fills afterwards."""
    if not order_id:
        found = (_by_text(get_order, env, symbol, client_order_id)
                 or _resting_by_text(env, symbol, client_order_id))
        if not found:
            raise GateioError("N/A", f"order {client_order_id} not found by its text", "orders")
        res = cancel_order(env, symbol, found["id"])
        return {**(res if isinstance(res, dict) else {}), "found_order_id": str(found["id"])}
    try:
        return _request("DELETE", f"/futures/usdt/orders/{order_id}", env)
    except GateioError as e:
        if e.code in ("ORDER_NOT_FOUND", "ORDER_FINISHED"):
            return {"status": str(e.code).lower(), "order_id": str(order_id)}
        raise


def cancel_all_orders(env, symbol):
    """Cancel all open orders AND all open conditional (price-triggered)
    orders on the contract."""
    c = _contract(symbol)
    orders = _request("DELETE", "/futures/usdt/orders", env, query=f"contract={c}")
    algos = _request("DELETE", "/futures/usdt/price_orders", env, query=f"contract={c}")
    return {"orders": orders, "algo_orders": algos}


# ── protective orders (futures) ─────────────────────────────────────────────

def get_open_algo_orders(env, symbol=None):
    query = "status=open"
    if symbol:
        query += f"&contract={_contract(symbol)}"
    return _send("GET", "/futures/usdt/price_orders", env, query=query)


def cancel_algo_order(env, symbol, algo_id):
    return _request("DELETE", f"/futures/usdt/price_orders/{algo_id}", env)


def place_protective_orders(env, symbol, direction, qty=None, sl_price=None,
                            tp_price=None, verify=True, _after_entry=False):
    """Reduce-only conditional SL/TP for an EXISTING futures position via
    /futures/usdt/price_orders (market execution: initial price "0" + tif
    ioc; trigger on MARK price). direction is the POSITION's direction.
    qty=None protects the whole position (close=true / dual-mode auto_size —
    survives size changes). Verifies the orders exist in open price orders;
    raises ProtectionFailed otherwise — the caller MUST alert the user
    (naked position). Returned dicts carry id (str) — cancel via
    cancel_algo_order, not cancel_order."""
    c = _contract(symbol)
    mode = get_position_mode(env)
    placed = {}
    try:
        for kind, trigger in (("sl", sl_price), ("tp", tp_price)):
            if trigger is None:
                continue
            initial = {"contract": c, "price": "0", "tif": "ioc", "text": _cid()}
            if qty is None:
                initial["size"] = 0
                if mode == "dual":
                    initial["auto_size"] = ("close_long" if direction == "long"
                                            else "close_short")
                    initial["reduce_only"] = True
                else:
                    initial["close"] = True
            else:
                ct = int(format_qty(env, symbol, qty))
                initial["size"] = -ct if direction == "long" else ct
                initial["reduce_only"] = True
            # rule 1 = trigger when price >= , 2 = when price <=
            if direction == "long":
                rule = 2 if kind == "sl" else 1
            else:
                rule = 1 if kind == "sl" else 2
            body = {
                "initial": initial,
                "trigger": {
                    "strategy_type": 0,               # price-triggered
                    "price_type": 1,                  # mark price
                    "price": format_price(env, symbol, trigger),
                    "rule": rule,
                },
            }
            order = _request("POST", "/futures/usdt/price_orders", env, body)
            if not order.get("id"):
                raise GateioError("N/A", f"{kind} response missing id: {order}",
                                  "price_orders")
            placed[kind] = {"algoId": str(order["id"]), "raw": order}
    except guard.Halted as e:
        wanted = [k for k, p in (("sl", sl_price), ("tp", tp_price)) if p is not None]
        raise ProtectionFailed(
            guard.protection_halted_text(symbol, direction, wanted, placed, _after_entry) + f" {e}"
        ) from e
    except Exception as e:
        raise ProtectionFailed(
            f"{symbol} {direction} position may be NAKED — placing protective orders "
            f"failed after {list(placed)} succeeded: {e}"
        ) from e

    if verify and placed:
        open_ids = {str(o.get("id")) for o in get_open_algo_orders(env, symbol)}
        missing = [k for k, o in placed.items() if o["algoId"] not in open_ids]
        if missing:
            raise ProtectionFailed(
                f"{symbol} {direction}: protective order(s) {missing} accepted but "
                f"NOT in open price orders — verify manually, position may be naked"
            )
    return placed


def open_position(env, symbol, direction, qty, sl_price=None, tp_price=None,
                  client_order_id=None, confirm_timeout=15):
    """Confirmed market entry, then protective orders (two-step — same naked-
    window contract as order_binance/order_okx: as small as one round-trip,
    ProtectionFailed if protection isn't verified on the exchange)."""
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


# ── leverage ─────────────────────────────────────────────────────────────────

def set_leverage(env, symbol, leverage):
    """Set ISOLATED leverage. Cross mode (leverage 0 + cross_leverage_limit
    query param) is NOT wired here — unverified against a live account; add the
    param and verify before using. Never silently inherit: query first, set
    only on user instruction (references/manager.md confirmation rules)."""
    if hasattr(guard, "refuse_in_preview"):   # an older guard kept by an update has none
        guard.refuse_in_preview("leverage", {"symbol": symbol})
    return _send("POST", f"/futures/usdt/positions/{_contract(symbol)}/leverage",
                 env, query=f"leverage={int(leverage)}")


def get_leverage(env, symbol):
    try:
        p = _send("GET", f"/futures/usdt/positions/{_contract(symbol)}", env)
    except GateioError as e:
        # a contract never touched has no position record, and a futures
        # account not yet funded doesn't exist at all — both mean "no leverage
        # set", 0 = venue default (USER_NOT_FOUND-as-state matches account_gateio)
        if e.code in ("POSITION_NOT_FOUND", "USER_NOT_FOUND"):
            return 0
        raise
    return int(float(p.get("leverage", 0) or 0))


# ── spot execution (MARKET="spot" strategies) ───────────────────────────────

def _spot_pair(sym):
    """Canonical dashless (BTCUSDT) → Gate.io spot pair (BTC_USDT)."""
    return _contract(sym)


def _spot_rules(env, symbol):
    pair = _spot_pair(symbol)
    key = f"spot:{pair}"
    if key not in _rules_cache:
        r = _send("GET", f"/spot/currency_pairs/{pair}", env)
        _rules_cache[key] = {
            "amount_step": str(Decimal(1).scaleb(-int(r.get("amount_precision") or 0))
                               .normalize()),
            # `precision` is the PRICE scale, `amount_precision` the amount
            # scale (SDK CurrencyPair model + CCXT parseMarket, cross-checked)
            "price_step": str(Decimal(1).scaleb(-int(r.get("precision") or 0))
                              .normalize()),
            "min_base": float(r.get("min_base_amount") or 0),
            "min_quote": float(r.get("min_quote_amount") or 0),
            "active": r.get("trade_status") == "tradable",
        }
    return _rules_cache[key]


def get_spot_rules(env, symbol):
    """{'step','min_qty','min_notional','active'} — spot amounts are BASE
    units on sells; min_notional is Gate.io's min_quote_amount (market buys
    are quote-sized, checked against it directly)."""
    r = _spot_rules(env, symbol)
    return {"step": r["amount_step"], "min_qty": r["min_base"],
            "min_notional": r["min_quote"], "active": r["active"]}


def format_spot_qty(env, symbol, qty):
    r = _spot_rules(env, symbol)
    if not r["active"]:
        raise ValueError(reject_token.tag(reject_token.SYMBOL_UNAVAILABLE, f"{symbol} is not open for spot trading"))
    q = Decimal(str(qty)).quantize(Decimal(r["amount_step"]).normalize(),
                                   rounding=ROUND_DOWN)
    if float(q) < r["min_base"] or float(q) <= 0:
        raise ValueError(reject_token.tag(reject_token.BELOW_MIN_SIZE,
            f"{symbol} spot qty {qty} floors to {q}, below minimum {r['min_base']}"
        ))
    return format(q, "f")


def format_spot_price(env, symbol, price):
    r = _spot_rules(env, symbol)
    step = Decimal(r["price_step"]).normalize()
    return format(Decimal(str(price)).quantize(step, rounding=ROUND_DOWN), "f")


def get_spot_order(env, symbol, order_id):
    """Spot order by id — fee rides the order itself here (no trades call).
    executed_qty is BASE units (filled quote ÷ avg price)."""
    o = _send("GET", f"/spot/orders/{order_id}", env,
              query=f"currency_pair={_spot_pair(symbol)}")
    if "status" not in o:
        raise GateioError("N/A", f"spot order query missing status: {list(o)}", "orders")
    avg = float(o.get("avg_deal_price", 0) or 0)
    quote_filled = float(o.get("filled_total", 0) or 0)
    # how much an ended order filled not given, or a filled one with 0, is no answer: read as nothing filled it is sent again
    if o["status"] in ("closed", "cancelled") and (
            o.get("filled_total") in (None, "") or o["status"] == "closed" and not quote_filled):
        raise GateioError("N/A", f"spot order {order_id} {o['status']} without how much it filled "
                                 f"({o.get('filled_total')!r})", "orders")
    if quote_filled > 0 and avg <= 0:
        raise GateioError("N/A", f"spot order {order_id} filled {quote_filled} with no price yet", "orders")
    executed = quote_filled / avg if avg > 0 else 0.0
    amt = float(o.get("amount", 0) or 0)
    if o.get("type") == "market" and o.get("side") == "buy":
        # market-buy amount is the QUOTE spend — derive base when possible
        orig = amt / avg if avg > 0 else executed
    else:
        orig = amt  # limit orders (and market sells) size amount in BASE
    status = o.get("status")  # open | closed | cancelled
    if status == "closed":
        norm_status = "filled"
    elif status == "cancelled":
        # ioc market orders park the un-filled remainder as cancelled —
        # a partial fill is still a fill
        norm_status = "filled" if executed > 0 else "canceled"
    else:
        norm_status = "open"
    return {
        "order_id": str(o.get("id", "")),
        "status": norm_status,
        "avg_price": avg,
        "executed_qty": executed,
        "orig_qty": orig,
        "quote_qty": quote_filled,
        "commission": abs(float(o.get("fee", 0) or 0)),
        "commission_asset": o.get("fee_currency") or "",
        "client_order_id": o.get("text") or "",
        "raw": o,
    }


def place_spot_market_order(env, symbol, side, base_qty=None, quote_qty=None,
                            client_order_id=None, confirm_timeout=15):
    """Confirmed spot market order. side: 'buy'|'sell'. BUYs size in QUOTE
    currency (Gate.io native: market-buy amount IS the quote spend); SELLs
    in base qty floored to the pair's amount step. Below min → False.
    Guard: buy=entry, sell=reduce."""
    pair = _spot_pair(symbol)
    side = side.lower()
    if side not in ("buy", "sell"):
        raise ValueError(f"side must be buy|sell, got {side!r}")
    r = _spot_rules(env, symbol)
    if not r["active"]:
        raise ValueError(reject_token.tag(reject_token.SYMBOL_UNAVAILABLE, f"{symbol} is not open for spot trading"))
    body = {
        "currency_pair": pair,
        "side": side,
        "type": "market",
        "time_in_force": "ioc",
        "account": "spot",
        "text": _text(client_order_id),
    }
    if side == "buy":
        if quote_qty is None:
            raise ValueError("spot buys are sized in quote currency — pass quote_qty")
        if float(quote_qty) < r["min_quote"]:
            return False
        body["amount"] = f"{float(quote_qty):.2f}"
    else:
        if base_qty is None:
            raise ValueError("spot sells are sized in base currency — pass base_qty")
        try:
            body["amount"] = format_spot_qty(env, symbol, base_qty)
        except ValueError as e:
            if "not open for spot trading" in str(e):
                raise
            return False
    placed = _request("POST", "/spot/orders", env, body)
    order_id = placed.get("id")
    if not order_id:
        raise OrderNotConfirmed(f"spot order {body['text']} accepted without an id ({placed}) — it may "
                                f"have filled; do not resubmit", client_order_id=body["text"])
    return _confirm(env, symbol, order_id, get_spot_order, timeout=confirm_timeout)


def place_spot_limit_order(env, symbol, side, base_qty, price, client_order_id=None,
                           post_only=False):
    """Spot limit order, UNCONFIRMED — may rest; track via get_spot_order,
    cancel via cancel_spot_order. amount is BASE units on BOTH sides for
    limit orders (unlike market buys). tif "gtc", or "poc" when post_only —
    a crossing poc order is rejected with POC_FILL_IMMEDIATELY, returned as
    {'status': 'post_only_rejected'}. Below the pair minimums → False.
    Guard: buy=entry (halt blocks), sell=reduce."""
    pair = _spot_pair(symbol)
    side = side.lower()
    if side not in ("buy", "sell"):
        raise ValueError(f"side must be buy|sell, got {side!r}")
    try:
        amount = format_spot_qty(env, symbol, base_qty)
    except ValueError as e:
        if "not open for spot trading" in str(e):
            raise
        return False
    px = format_spot_price(env, symbol, price)
    if float(amount) * float(px) < _spot_rules(env, symbol)["min_quote"]:
        return False  # min_quote_amount gates limit notionals too
    body = {
        "currency_pair": pair,
        "side": side,
        "type": "limit",
        "amount": amount,
        "price": px,
        "time_in_force": "poc" if post_only else "gtc",
        "account": "spot",
        "text": _text(client_order_id),
    }
    try:
        placed = _request("POST", "/spot/orders", env, body)
    except GateioError as e:
        if e.code in ("POC_FILL_IMMEDIATELY", "ORDER_POC_IMMEDIATE"):
            # ORDER_POC_IMMEDIATE is what futures actually returns (live-verified
            # 2026-08); POC_FILL_IMMEDIATELY is the ccxt/docs spelling — keep both
            return {"status": "post_only_rejected"}
        raise
    if not placed.get("id"):
        placed = _by_text(get_spot_order, env, symbol, body["text"]) or placed
    order_id = placed.get("id")
    if not order_id:
        raise OrderNotConfirmed(f"spot limit order {body['text']} accepted without an id ({str(placed)[:120]}) "
                                f"— it may rest or have filled; do not resubmit", client_order_id=body["text"])
    return {
        "order_id": str(order_id),
        "status": {"closed": "filled", "cancelled": "canceled"}.get(
            placed.get("status"), "open"),
        "client_order_id": placed.get("text") or "",
        "raw": placed,
    }


def find_spot_limit(env, symbol, client_order_id):
    """get_spot_order's row for a limit order known only by our text, None when Gate.io does not know it
    (documented for a spot order: while it rests; once ended, by its id only). Other errors raise."""
    try:
        row = get_spot_order(env, symbol, client_order_id)
    except GateioError as e:
        if e.code == "ORDER_NOT_FOUND":
            return None
        raise
    return row if row["order_id"] and row["client_order_id"] == client_order_id else None


def cancel_spot_order(env, symbol, order_id):
    """Cancel a spot order by id (currency_pair is a required query param on
    Gate.io's DELETE). Idempotent-safe: already-closed / unknown ids — labels
    ORDER_NOT_FOUND / ORDER_CLOSED / ORDER_CANCELLED (CCXT-verified) — return
    {'status': <label>} instead of raising."""
    try:
        return _request("DELETE", f"/spot/orders/{order_id}", env,
                        query=f"currency_pair={_spot_pair(symbol)}")
    except GateioError as e:
        if e.code in ("ORDER_NOT_FOUND", "ORDER_CLOSED", "ORDER_CANCELLED"):
            return {"status": str(e.code).lower(), "order_id": str(order_id)}
        raise


def get_spot_bbo(env, symbol):
    """Real top-of-book {'bid','ask'} from the public spot ticker —
    highest_bid / lowest_ask (SDK Ticker model + CCXT-verified). Fails loud
    when a book side is empty; never substitutes last."""
    rows = _send("GET", "/spot/tickers", env,
                 query=f"currency_pair={_spot_pair(symbol)}")
    t = rows[0] if rows else {}
    bid, ask = t.get("highest_bid"), t.get("lowest_ask")
    if not bid or not ask:
        raise GateioError("N/A", f"{symbol} spot ticker missing top-of-book "
                          f"(bid={bid!r} ask={ask!r})", "tickers")
    return {"bid": float(bid), "ask": float(ask)}


def get_spot_open_orders(env, symbol=None):
    """Open spot orders across all pairs (or one pair), rows annotated with
    symbol (canonical dashless) / order_id (str) / client_order_id (full
    `text`) for the reconciler's orphan sweep. /spot/open_orders groups rows
    per pair — flattened here."""
    if symbol:
        rows = _send("GET", "/spot/orders", env,
                     query=f"currency_pair={_spot_pair(symbol)}&status=open") or []
    else:
        groups = _send("GET", "/spot/open_orders", env) or []
        rows = [o for g in groups for o in (g.get("orders") or [])]
    for o in rows:
        o["symbol"] = (o.get("currency_pair") or "").replace("_", "")
        o["order_id"] = str(o.get("id", ""))
        o["client_order_id"] = o.get("text") or ""
    return rows


def get_spot_balances(env):
    """{asset: available+locked} in the SPOT account."""
    rows = _send("GET", "/spot/accounts", env)
    out = {}
    for r in rows:
        amt = float(r.get("available", 0) or 0) + float(r.get("locked", 0) or 0)
        if amt > 0:
            out[r.get("currency")] = amt
    return out


def get_spot_price(env, symbol):
    rows = _send("GET", "/spot/tickers", env,
                 query=f"currency_pair={_spot_pair(symbol)}")
    return float((rows[0] if rows else {})["last"])
