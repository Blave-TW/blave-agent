"""
CoinW order execution — USDT-margined perpetuals.

Companion to lib/account_coinw.py (credentials, signing, error table, the gate, contract sizes). NEVER
hand-write CoinW order calls; import from here.

LAYERS SHIPPED HERE: the reconciler's four fixed names, get_mark_price, get_position_mode,
resolve_unknown_order (parked orders); the limit layer for ENTRIES (place_limit_order / get_bbo /
get_order / cancel_order / get_open_orders); fixed-quantity SL/TP (place_protective_orders /
open_position / cancel_protective_orders / resize_protective_orders, sweep_orphan_stops);
settle_hold_until (the funding settlement window). Not here: spot, USDC contracts, limit closes.

Orders, closes and stops have been sent on a real account since 2026-12-25 (tests/live_coinw_verify.py).
What that showed says "measured" below; every other statement about CoinW is its docs' (read 2026-12-23),
and one that a step there still decides names the step.

Broker attribution: none (lib/account_coinw).

What is unlike the other venues here:
- An order the other way does NOT close: it opens a second, opposite position. A close is its own
  endpoint, DELETE /v1/perpum/positions, by position id. It takes no client order id and has no
  post-only, so: closes are always market orders, and a close whose answer is lost has no id to be
  looked up by. Every close therefore gets an id of our own before it is sent —
  cwclose.<position id>.<contracts>.<ms>, never sent to CoinW — and what the position looked like
  is written to state/coinw_closes/ first (not written → not sent). resolve_unknown_order reads it back.
- Every entry carries a leverage, and no endpoint says what the user set in the app: LEVERAGE unless
  the contract already has a position or an order, whose leverage is then used (CoinW refuses another).
- Around each funding settlement (every settledPeriod hours, on the hour a 4 h or 8 h bar closes) CoinW
  takes neither entries nor closes for 30–40 s. This lib waits it out before it sends; the reconciler
  and lib/execute hold earlier, so that nothing sleeps in here while the user pauses (settle_hold_until).
- An order id in the reply means accepted, not filled: the fill is read from orders/history. That list has
  filled orders only; one cancelled with nothing filled is in orders/deals as `cancelAll`, by CoinW's id and without a
  filled count (measured), or in no list: the position and the filled lists have to bear it out (_gone_unfilled, _nothing_filled).
- `code` 1 and 500 are system errors after which the order may have gone through: outcome unknown, as is
  a lost answer, a 429 and any code this lib does not list (REFUSED). Never sent again: parked.
- thirdOrderId (ours on entries) is not documented as unique and is copied onto the rows of the
  position's stop: only an opening row answers for an entry.
- SL/TP: up to five fixed-quantity ones per position (stopType 1), shared with the user. The reply has no
  id: ours is the one new row with the price and quantity sent. Records: state/coinw_tpsl/<position id>.json.
"""

import json
import logging
import os
import re
import time
from contextlib import contextmanager
from decimal import ROUND_DOWN, ROUND_UP, Decimal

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

guard.mark_money_process()  # Stop in the chat never kills this process (lib/guard)

from lib import account_coinw as acct  # noqa: E402
from lib.account_coinw import CoinwError, dec  # noqa: E402

try:
    from lib import reject_token
except ImportError:  # half-updated workspace (lib/reject_token.py not landed): orders work, messages go out untagged
    reject_token = acct.reject_token
try:
    from lib.winreplace import atomic_replace, load_json
except ImportError:  # half-updated workspace
    atomic_replace = os.replace

    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)

ORDER = "/v1/perpum/order"            # POST opens, DELETE cancels one, GET lists the unfilled
POSITIONS = "/v1/perpum/positions"    # DELETE closes
BATCH_CANCEL = "/v1/perpum/batchOrders"
TPSL_ADD = "/v1/perpum/addTpsl"
TPSL_UPDATE = "/v1/perpum/updateTpsl"

LEVERAGE = 5        # an entry on a contract with no position and no order (Wei 2026-12-23)
MAX_LEVERAGE = 20   # a contract the user already has above this takes no new entry; its closes go
CONFIRM_TRIES = 10
CONFIRM_GAP_S = 1.0
SEND_TRIES = 3

# Refused for certain: nothing was done. 9028: a stop's price CoinW does not take, one on the wrong side of the price, the mark or the last trade: not told
# apart (measured on a change of a stop, 2026-12-27: the one that stood was as before). Every other code may have executed. C8 / C12 add the
# minimum-size and settlement ones; the margin one is ENTRY_REFUSED.
REFUSED = {"402", "5004", "6000", "6001", "6003", "9001", acct.NOT_FOUND, "9028", "9031", "9042", "9050", "9081", "9111", "9610",
           acct.RATE_LIMITED}
# … because of the order itself: not the key, the contract being closed, or too many calls
STOP_REFUSED = REFUSED - {acct.RATE_LIMITED, *acct._CREDENTIAL, *acct.REJECT_CODES}
# … of a close alone: another order that closes this position is resting and holds its contracts (measured 2026-12-27, a limit close of 1
# beside a market close of 2 of 2). Kept out of REFUSED: STOP_REFUSED is made of that, and what this code says of a stop is not known
CLOSE_REFUSED = {"9208"}
# … of an entry alone: the free balance does not pay for it (measured 2026-12-28, cross margin, nothing was opened). What it says of a close or a
# stop is not known
ENTRY_REFUSED = {"9008"}
_TERMS_CODES = {"9042", "9050", "9081"}   # leverage / margin mode does not match what the contract has
ORDER_NOT_FOUND = "order_not_found"
ORDER_ENDED = "order_ended"   # on a list as ended; how much of it filled is not known (yet)

# orderMarketLimitAmount's unit is not documented (BTC 120): "contracts" or "coin" once C12 tells.
# None = no local cap; CoinW refuses an order over it (9031) and nothing is done.
MARKET_CAP_UNIT = None

# An order whose outcome is unknown, judged by reading (resolve_unknown_order). Measured on a real account in cross margin
# (tests/live_coinw_verify.py C5, C6): closedPiece moves with every close, and one whose answer was lost is told from one the
# user closed in the app. Off = the close stays parked for the user.
JUDGE_NOT_FILLED = True
JUDGE_FILLED = True
UNKNOWN_MIN_AGE_S = 120   # no order is called "never arrived" sooner after its send
TWO_READS_S = 20          # … nor on one read: the same answer twice, this far apart (a round)
FILL_READ_S = TWO_READS_S + 5   # lib/execute's chase waits this long for what a cancelled entry filled

ENTRY_LEAD_S, CLOSE_LEAD_S, SETTLE_S = 15, 3, 60
BUSY = set(acct._TRANSIENT)
NOT_AT_THIS_PRICE = "9028"   # … of a stop: once the market has moved away from it CoinW takes it, so it is asked for again every round
TOO_LARGE = "9620"   # a stop changed to more than the position has: nothing is changed (measured)
SETTLING_CODES = frozenset()   # what CoinW answers while it settles: C8
SETTLE_EXTEND_S = 20

TPSL_SLOTS = 5
TOLD_AGAIN_S = 6 * 3600   # the quantity of a stop that may be the user's is told again at the earliest
SENDS_IN_DOUBT = 3     # a stop sent this many times on end, none of them known to be there or not, is not sent again: the user looks
LOST_KEEP_S = 3600     # a stop sent again: the first one of it is looked for in CoinW's list this long
LOST_NEAR_S = 60       # … by when it was made: the computer's clock, and CoinW's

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
    """An order CoinW took, or may have taken, whose outcome is not known. It may have filled (a limit: may be
    resting) — query it, never resubmit. sent_qty = what it was for, in coin: the most the book may take from it."""

    def __init__(self, msg, symbol, order_id=None, client_order_id=None, sent_qty=None):
        super().__init__(msg, venue="coinw", venue_symbol=symbol, order_id=order_id, client_order_id=client_order_id)
        self.sent_qty = sent_qty


class _SendUnknown(Exception):
    """A request that may have executed; code = CoinW's, None when no usable answer came."""

    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


class ProtectionFailed(Exception):
    """The position is OPEN but its stop-loss / take-profit could not be placed or verified —
    it may be NAKED. Alert the user."""

    why = None   # for the notice, when it is known: 'refused' = CoinW does not take the new price, 'slots' = every place for a stop is taken

    def because(self, e):
        self.why = "refused" if getattr(e, "refused", None) else getattr(e, "why", None)
        return self


class StopUnrecognised(ProtectionFailed):
    """A SL/TP was sent and cannot be told in CoinW's list: not sent again until it is known not to be there
    (_never_came), or until the user has looked (stop_not_there / stop_is_there)."""

    unseen = True


class StopStays(ProtectionFailed):
    """A SL/TP of Blave's that has to go is still in CoinW's list after its cancel. Nothing is placed on top of it: each
    closes its own quantity, so both would fire. Tried again every round; stuck_state says what its owner hears."""

    stays = True


# ── symbols and contracts ────────────────────────────────────────────────────

def venue_symbol(symbol):
    """BTCUSDT → BTC. Anything not quoted in USDT is refused."""
    s = str(symbol or "").upper().replace("-", "").replace("_", "").replace("/", "")
    if not s.endswith("USDT") or len(s) <= 4:
        raise ValueError(reject_token.tag(reject_token.SYMBOL_UNAVAILABLE,
                                          f"cannot derive a CoinW USDT perpetual from {symbol!r}"))
    return s[:-4]


def get_contract_rules(env, symbol):
    """{'step','min_qty','min_notional','contract_value','tick'} — step / min_qty are one contract, in coin;
    contract_value 1, as step is not in contracts (lib/venue_wiring._lot_base multiplies the two). Public data only. A contract that is not online raises symbol_unavailable."""
    vsym = venue_symbol(symbol)
    row = acct.instrument(vsym)
    if str(row.get("quote") or "").lower() != "usdt":
        raise CoinwError(f"coinw {vsym}: not a USDT contract", kind=reject_token.SYMBOL_UNAVAILABLE)
    status = str(row.get("status") or "").lower()
    if status not in ("online", "settlement"):
        raise CoinwError(f"coinw {vsym}: contract status {status or '?'} — not tradable now",
                         kind=reject_token.SYMBOL_UNAVAILABLE)
    lot = acct.lot(vsym)
    try:
        tick = Decimal(1).scaleb(-int(row["pricePrecision"]))
    except (KeyError, TypeError, ValueError) as e:
        raise CoinwError(f"coinw {vsym}: price precision unreadable ({e})")
    cap = dec(row.get("orderMarketLimitAmount"))
    return {"step": format(lot, "f"), "min_qty": float(lot), "min_notional": 0.0, "contract_value": 1.0,
            "tick": format(tick, "f"),
            "min_leverage": int(dec(row.get("minLeverage")) or 1), "max_leverage": int(dec(row.get("maxLeverage"))),
            "max_market": int(cap if MARKET_CAP_UNIT == "contracts" else cap / lot) if MARKET_CAP_UNIT and cap else None,
            "up": acct._opt(row.get("orderLimitMaxRate"), True), "down": acct._opt(row.get("orderLimitMinRate"), True)}


def _contracts(vsym, qty):
    """Whole contracts in a coin quantity, rounded down."""
    return int((dec(abs(float(qty))) / acct.lot(vsym)).to_integral_value(rounding=ROUND_DOWN))


def _coin(vsym, n):
    return float(n * acct.lot(vsym))


def format_qty(env, symbol, qty, price=None):
    """The contracts in a BASE qty, as text. Raises ValueError below one contract.
    MIN-SIZE GATE ONLY — place_market_order takes the base qty itself."""
    get_contract_rules(env, symbol)
    n = _contracts(venue_symbol(symbol), qty)
    if n < 1:
        raise ValueError(reject_token.tag(reject_token.BELOW_MIN_SIZE,
                                          f"{symbol} qty {qty} is below one CoinW contract "
                                          f"({acct.lot(venue_symbol(symbol))})"))
    return str(n)


def format_price(env, symbol, price, buy=True):
    """Price at the contract's precision. Buys round down and sells up, so a passive price never rounds into the book."""
    tick = Decimal(get_contract_rules(env, symbol)["tick"])
    out = (Decimal(str(price)) / tick).to_integral_value(rounding=ROUND_DOWN if buy else ROUND_UP) * tick
    if out <= 0:
        raise ValueError(f"{symbol}: price {price} formats to {out}")
    return format(out.normalize(), "f")


# ── market data ──────────────────────────────────────────────────────────────

def get_mark_price(env, symbol):
    """The ticker's fair_price (USD→qty conversion, execute._venue_min_slice_usd): about the last trade, not the mark price stops trigger
    on, which CoinW gives by websocket only. Never to tell whether a stop fired."""
    vsym = venue_symbol(symbol)
    rows = acct._public("/v1/perpumPublic/ticker", {"instrument": vsym}) or []
    row = next((r for r in rows if isinstance(r, dict) and str(r.get("name") or "").upper() == f"{vsym}USDT"), {})
    px = acct._opt(row.get("fair_price"), True) or acct._opt(row.get("last_price"), True)
    if not px:
        raise CoinwError(f"coinw {vsym}: ticker has no price")
    return px


BBO_TTL_S = 0.5
_bbo_cache = {}


def get_bbo(env, symbol):
    """Top of the real book {'bid', 'ask'} off the public depth, at most BBO_TTL_S old: the endpoint allows this
    machine's IP 10 calls in 2 s, shared by every chase."""
    vsym = venue_symbol(symbol)
    hit = _bbo_cache.get(vsym)
    if hit and time.monotonic() - hit[0] < BBO_TTL_S:
        return dict(hit[1])
    book = acct._public("/v1/perpumPublic/depth", {"base": vsym}) or {}
    try:
        bid = max(float(r["p"]) for r in book["bids"])
        ask = min(float(r["p"]) for r in book["asks"])
    except (ValueError, TypeError, KeyError):
        raise CoinwError(f"coinw {vsym}: depth has no usable top of book ({str(book)[:120]})")
    if bid <= 0 or ask <= 0 or bid >= ask:
        raise CoinwError(f"coinw {vsym}: depth top crossed or empty (bid {bid}, ask {ask})")
    _bbo_cache[vsym] = (time.monotonic(), {"bid": bid, "ask": ask})
    return {"bid": bid, "ask": ask}


# ── the settlement window ────────────────────────────────────────────────────

_extended = {"until": 0.0, "for": None}   # one push of the window per settlement, for the whole process


def _last_settlement(vsym, at):
    """Epoch of the latest settlement at or before `at`. settledAt is the NEXT one when it was read; taken modulo the
    period it stays right however old the cached row is. No period on the row: every full hour, which only waits more."""
    row = acct.instrument(vsym)
    period = float(dec(row.get("settledPeriod")) or 1) * 3600
    anchor = float(dec(row.get("settledAt"))) / 1000
    return anchor + ((at - anchor) // period) * period


def settle_hold_until(symbol, reduce_only=False, now=None):
    """Epoch this contract takes orders again, None when it does now. An entry is held from ENTRY_LEAD_S before the
    settlement (its stop must still go out after it fills), a close from CLOSE_LEAD_S before."""
    now = time.time() if now is None else now
    at = _last_settlement(venue_symbol(symbol), now + (CLOSE_LEAD_S if reduce_only else ENTRY_LEAD_S))
    until = max(at + SETTLE_S, _extended["until"])
    return until if now < until else None


def last_settled(symbol):
    """Epoch the last settlement's window was over, or the one it is in will be."""
    return max(_last_settlement(venue_symbol(symbol), time.time()) + SETTLE_S, _extended["until"])


def _wait_settled(symbol, reduce_only):
    """The last net: a caller that did not hold waits here, before anything of the order is read. The guard is asked
    again by _request, right before the send."""
    waited = False
    while True:
        until = settle_hold_until(symbol, reduce_only)
        if until is None:
            return waited
        waited = True
        time.sleep(min(max(until - time.time(), 0.05), 5))


def _settling(symbol):
    """CoinW said it is settling outside the window known here: the window grows once by SETTLE_EXTEND_S.
    False = it already did for this settlement."""
    at = _last_settlement(venue_symbol(symbol), time.time())
    if _extended["for"] == at:
        return False
    _extended.update({"for": at, "until": time.time() + SETTLE_EXTEND_S})
    logging.warning(f"coinw {symbol}: still settling — orders wait {SETTLE_EXTEND_S}s more")
    return True


# ── transport ────────────────────────────────────────────────────────────────

def _order_intent(method, path, params):
    """'entry' | 'reduce' | 'protective' | 'cancel' | None. CoinW closes and opens on different endpoints: every POST of
    an order builds exposure, whatever its direction."""
    return {("POST", ORDER): "entry", ("DELETE", POSITIONS): "reduce", ("POST", TPSL_ADD): "protective",
            ("POST", TPSL_UPDATE): "protective",
            ("DELETE", ORDER): "cancel", ("DELETE", BATCH_CANCEL): "cancel"}.get((method.upper(), path))


_AUDIT_KEYS = ("instrument", "direction", "leverage", "quantity", "positionType", "positionModel", "openPrice", "id",
               "closeNum", "closePiece", "stopLossPrice", "stopProfitPrice", "sourceIds")


def _request(method, path, env, params=None, symbol=None, client_order_id=None, ask=False):
    """Signed request with the guard gate + audit on order-mutating calls. client_order_id: ours, on the audit row of
    an entry and of a close (manager/flatten marks a close by it before it leaves). ask: nothing is sent, it only raises
    when the gate would refuse it."""
    intent = _order_intent(method, path, params)
    if intent is None:
        return acct.request(env, path, params)
    fields = {k: params[k] for k in _AUDIT_KEYS if k in (params or {})}
    fields.update({"intent": intent, **({"symbol": symbol} if symbol else {}),
                   **({"client_order_id": client_order_id} if client_order_id else {})})
    guard.check_restart_stop(intent, fields)
    guard.check_account("coinw", env, intent, fields)
    if intent == "entry" and guard.entry_blocked():
        guard.audit("order_denied_halt", **fields)
        raise guard.Halted(
            f"state/HALT is set ({guard.halt_info()}) — entry order for "
            f"{fields.get('symbol')} refused before reaching the exchange. "
            f"Closes and cancels still work. Only the user resumes trading "
            f"(啟動下單 on the 自動下單 page); never clear the halt for them. "
            f"The one exception is the user's own program: python3 -m lib.halt_release (AGENTS.md › Kill Switch)."
        )
    if ask:
        return None
    guard.audit("order_attempt", **fields)
    try:
        body = _send(method, path, env, params)
    except _SendUnknown as e:
        guard.audit("order_unknown", error=str(e), code=e.code, **fields)
        raise
    except Exception as e:
        guard.audit("order_error", error=str(e), **fields)
        raise
    data = body.get("data")
    oid = data.get("value") if isinstance(data, dict) else data
    oid = str(oid) if str(oid or "").isdigit() else None   # "null" is an answer too (measured, of a trigger order)
    guard.audit("order_ok", order_id=oid or "", **fields)
    return oid


def _never_sent(e):
    """No byte reached CoinW: a connect timeout, or a socket that never opened. A TLS or read timeout cannot be told
    apart from a lost answer, so it does not count."""
    if isinstance(e, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(e, requests.exceptions.ConnectionError):
        return False
    inner = e.args[0] if e.args else None
    return isinstance(getattr(inner, "reason", inner), NewConnectionError)


def _send(method, path, env, params):
    """The body of an accepted mutating request. Goes out again only when it certainly was not taken: a connection that
    never opened, or the per-user rate limit. CoinwError = refused, _SendUnknown = it may have executed."""
    for attempt in range(SEND_TRIES):
        last = attempt == SEND_TRIES - 1
        try:
            r = acct.send(env, method, path, params, timeout=15)
        except requests.exceptions.RequestException as e:
            if not _never_sent(e):
                raise _SendUnknown(f"{type(e).__name__}: {str(e)[:160]}") from e
            if last:
                raise
            time.sleep(1 + attempt)
            continue
        err = acct.error_of(env, r, path)
        if err is None:
            return r.json()
        if err.code == acct.RATE_LIMITED and not last:
            time.sleep(1 + attempt)
            continue
        if err.code in REFUSED or err.code in SETTLING_CODES or path == POSITIONS and err.code in CLOSE_REFUSED \
                or (method, path) == ("POST", ORDER) and err.code in ENTRY_REFUSED:
            raise err
        logging.error(f"coinw {method} {path}: answer {err.code!r} (HTTP {r.status_code}) is not a refusal this lib "
                      f"knows — outcome unknown: {err}")
        raise _SendUnknown(str(err)[:200], err.code)


# ── small state files ────────────────────────────────────────────────────────
# coinw_closes/<position id>.json — every close Blave sent on that position, written before it leaves
# coinw_sent/<client id>.json     — an entry's position size right before it left; under CoinW's id once it has one
# coinw_tpsl/<position id>.json   — the SL/TP Blave placed on that position
# coinw_away/<position id>.json   — those taken off because the position read as over, and one sent and never recognised, in case it is listed again
# coinw_fired/<contract>-<side>.json — what those closed when they fired, which no fill of Blave's book says
# coinw_not_fired/<contract>-<side>.json — what the user has said none of them closed: that much less of the position is theirs

CLOSES_DIR, SENT_DIR, TPSL_DIR = p("state/coinw_closes"), p("state/coinw_sent"), p("state/coinw_tpsl")
FIRED_DIR, AWAY_DIR, NOT_FIRED_DIR = p("state/coinw_fired"), p("state/coinw_away"), p("state/coinw_not_fired")
LOCK_WAIT_S = 30
KEEP_S = 8 * 86400   # orders/history goes back 7 days: past that nothing can be read about them anyway
_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _path(folder, name):
    if not _NAME_RE.fullmatch(str(name)):
        raise ValueError(f"coinw: {str(name)[:40]!r} is not a usable id")
    return os.path.join(folder, f"{name}.json")


def _load(folder, name):
    """{} when there is none. A file that is there and cannot be read raises."""
    try:
        doc = load_json(_path(folder, name))
    except FileNotFoundError:
        return {}
    return doc if isinstance(doc, dict) else {}


def _save(folder, name, doc):
    path = _path(folder, name)
    if not doc:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(folder, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f)
    atomic_replace(tmp, path)


@contextmanager
def _locked(folder):
    """One writer of a folder at a time, across processes."""
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "lock"), "a+") as fh:
        deadline = time.time() + LOCK_WAIT_S
        while not guard._try_lock(fh.fileno()):
            if time.time() >= deadline:
                raise TimeoutError(f"{folder} held by another process past {LOCK_WAIT_S}s")
            time.sleep(0.1)
        yield


def _names(folder):
    return [n[:-5] for n in (os.listdir(folder) if os.path.isdir(folder) else ()) if n.endswith(".json")]


def _prune(folder):
    for n in _names(folder):
        try:
            if time.time() - os.path.getmtime(_path(folder, n)) > KEEP_S:
                os.remove(_path(folder, n))
        except (OSError, ValueError):
            pass


# ── positions ────────────────────────────────────────────────────────────────

def get_position_mode(env):
    """Always 'hedge': a long and a short of one symbol are separate positions, and an order never nets into the other.
    CoinW documents no readable one-way setting (C1); if it ever opens one, this and the close path need another look."""
    return "hedge"


def check_entry(env):
    """What refuses every entry on this account now (lib/execute asks before it starts a TWAP or a chase)."""
    acct.gate()
    acct.require_mode(env)


_copied = set()   # position ids CoinW would not close for the API (copy trade, strategy square): tried last


def _pieces(row):
    return int(dec(row.get("currentPiece")))


def _legs(env, vsym, direction=None):
    """The contract's position rows on one side: the largest first, the ones CoinW refused to close last."""
    rows = [r for r in acct.position_rows(env, vsym) if direction in (None, str(r["direction"]).lower())]
    return sorted(rows, key=lambda r: (str(r["id"]) in _copied, -_pieces(r), str(r["id"])))


def _opened(rows, direction):
    """{position id: contracts ever opened on it} of one side, None where the row does not say. Closing leaves it as it is
    (measured: totalPiece = currentPiece + closedPiece), so an entry's fill shows even when as much was closed since."""
    return {str(r["id"]): None if _closed(r) is None else _pieces(r) + _closed(r)
            for r in rows if str(r["direction"]).lower() == direction}


def _too_high(vsym, lev):
    """Why no entry goes above MAX_LEVERAGE, in the machine's reply language."""
    try:
        from lib.portfolio import _machine_lang
        lang = _machine_lang()
    except Exception:  # noqa: BLE001 — an entry is refused all the same
        lang = "zh"
    if lang == "en":
        return (f"{vsym}USDT is at {lev}x leverage, and Blave opens nothing new above {MAX_LEVERAGE}x. "
                f"Lower it on CoinW first. Exits still run")
    return f"CoinW 的 {vsym} 目前是 {lev} 倍槓桿，超過 {MAX_LEVERAGE} 倍 Blave 不開新倉：請先在 CoinW 調低。平倉照常"


def _entry_terms(env, vsym, rules):
    """(leverage, positionModel, {direction: _opened}) for a new entry. Raises when CoinW would refuse it, or when it
    would join a position the user runs above MAX_LEVERAGE."""
    model = acct.require_mode(env)
    rows = acct.position_rows(env, vsym)
    pending = [o for kind in ("plan", "planTrigger", "moveStopProfitLoss") for o in _pages(
        env, "/v1/perpum/orders/open", vsym, positionType=kind)[0]]
    levs = {dec(r.get("leverage")) for r in rows + pending}
    if len(levs) > 1:
        raise CoinwError(f"CoinW 的 {vsym} 已有不同槓桿的部位或掛單（{'、'.join(f'{x}x' for x in sorted(levs))}），"
                         f"Blave 不挑一個來開倉：請先在 CoinW 把槓桿統一")
    if levs:
        lev = levs.pop()
        if lev < 1 or lev != int(lev):
            raise CoinwError(f"coinw {vsym}: the leverage of its position or order is unreadable ({lev})")
        if lev > MAX_LEVERAGE:
            raise CoinwError(_too_high(vsym, int(lev)))
    else:
        lev = max(rules["min_leverage"], min(LEVERAGE, rules["max_leverage"] or LEVERAGE))
    return int(lev), 1 if model == acct.CROSS else 0, {d: _opened(rows, d) for d in ("long", "short")}


# ── reading orders ───────────────────────────────────────────────────────────

MAX_PAGES = 20
_began = time.time()
_sent = {}           # order id → what SENT_DIR has of it, `cid` = our id: this process's entries
_part_seen = set()   # orders seen partly filled: a cancelled row alone never says nothing of them filled
_ended_seen = {}     # order → time.monotonic() when this process first read it as cancelled


def _ms(row):
    """The row's time in ms. A row without one raises: read as 0 it would pass for older than anything."""
    at = int(acct._num(row.get("createdDate") or row.get("tradeStartDate")) or 0)   # dec's 12 digits would round it to 10 ms
    if at <= 0:
        raise CoinwError(f"coinw: a history row without a time ({str(row)[:120]})")
    return at


def _total(data):
    """How many rows the list has in all, None when the reply does not say (never read as 0 = "that was all")."""
    n = acct._num(data.get("total"))
    return None if n is None or n < 0 else int(n)


def _last_ms(row):
    """The latest time on a row, ms. In orders/deals a close's createdDate is when its position was opened, updatedDate the close (measured)."""
    return max(_ms(row), int(acct._num(row.get("updatedDate")) or 0))


def _pages(env, path, vsym, since_ms=None, stop=None, **q):
    """(rows, whole): the list paged back to since_ms, or to its end; stop(row) true ends it at that page.
    whole False = it stopped before either."""
    rows = []
    for page in range(1, MAX_PAGES + 1):
        data = _request("GET", path, env, {"instrument": vsym, **q, "page": page, "pageSize": 100})
        if data is None and page == 1 and q.get("positionType") == "moveStopProfitLoss":
            # How CoinW says "none" for trailing stops, and for them only (measured 24 of 24; the other kinds answer
            # rows: [], and so does a kind it does not know). What a standing one looks like is not measured.
            return rows, True
        got = (data or {}).get("rows") if isinstance(data, dict) else None
        if not isinstance(got, list):
            raise CoinwError(f"coinw {path}: no rows in the reply ({str(data)[:120]})")
        rows += got
        total = _total(data)
        if not got or (total is not None and len(rows) >= total) or (since_ms and min(map(_last_ms, got)) < since_ms):
            return rows, True
        if stop and any(map(stop, got)):
            break
    return rows, False


def _rows(data, what):
    """The reply's list. Anything else raises, null too: no unfilled orders is [] (measured; an empty TP/SL list is not,
    C9 tells), and null read as "none" would call a resting order gone."""
    if not isinstance(data, list) or any(not isinstance(r, dict) for r in data):
        raise CoinwError(f"coinw {what}: expected a list, got {str(data)[:120]}")
    return data


def _open_lists(env, vsym=None):
    """The unfilled orders, list by list. The first two carry thirdOrderId and need no symbol; the other two need one,
    and only they have trigger orders."""
    for kind in ("plan", "execute"):
        yield _rows(_request("GET", ORDER, env, {"positionType": kind, **({"instrument": vsym} if vsym else {})}),
                    "open orders")
    for kind in ("plan", "planTrigger") if vsym else ():
        yield _pages(env, "/v1/perpum/orders/open", vsym, positionType=kind)[0]


def _resting(env, vsym=None):
    rows = {}
    for got in _open_lists(env, vsym):
        for r in got:
            rows.setdefault(str(r.get("id")), r)
    return [r for r in rows.values() if vsym is None or str(r.get("instrument") or "").upper() == vsym]


_CANCELLED = ("cancel", "cancelall")   # documented; what orders/deals says (measured)


def _status(row):
    return str(row.get("orderStatus") or "").lower()


def _over(row):
    return _status(row) in ("finish", *_CANCELLED)


def _is(row, oid, cid):
    """This row is the order: by CoinW's id, or by ours on an opening row. Both are asked: an order's
    id is `id` in orders/history and `orderId` in orders/deals (measured). liquidateBy only rules out a stop: on an opening row it is the
    kind of the order (PostOnly, measured of one that rests and of one that filled)."""
    if oid and str(oid) in (str(row.get("id")), str(row.get("orderId"))):
        return True
    if not cid or str(row.get("thirdOrderId") or "") != str(cid) or str(row.get("status")).lower() == "close":
        return False
    return not _by_stop(row)


def _filled(row):
    """Contracts an ended history row says were filled. No count, or 0 on a row that says it finished, raises: what
    filled is then not known, never 0."""
    n = acct._num(row.get("tradePiece"))
    if n is None or n < 0 or n != int(n) or (n == 0 and _status(row) == "finish"):
        raise CoinwError(f"coinw: a history row does not say how much was filled ({str(row)[:160]})", code=ORDER_ENDED)
    return int(n)


def _held_by_user(env, vsym, direction):
    """A closing order of the user's rests on this side: Blave's own closes go at market and never rest, and its stops hold no contracts (measured
    2026-12-27: a stop of 2 stood while all 3 were closed). False = none is listed, None = that cannot be read."""
    try:
        return any(str(r.get("status")).lower() == "close" and str(r.get("direction")).lower() == direction and str(r.get("posType")).lower() != "execute"
                   and not _by_stop(r) for r in _resting(env, vsym))
    except Exception as e:
        logging.warning(f"coinw {vsym}: open orders not read, whose order holds the contracts is not known ({e})")
        return None


def _nothing_filled(env, vsym, rows, rec, oid):
    """A cancelled entry whose rows show no fill had none: nothing was opened on its side since the send (`rec`), or others
    account for all of it (_opened_by_none). When something was, or that is not known, the list of the filled ones may be
    behind: then only a cancel known for UNKNOWN_MIN_AGE_S counts. Rows without the field (orders/deals, measured) say nothing
    themselves: nothing may have been opened, TWO_READS_S after the cancel (UNKNOWN_MIN_AGE_S when a position held then is
    gone), however long it takes. Raises while that does not hold, and for a count that is there but blank or not 0 (code
    ORDER_ENDED: it is over all the same).
    The waits run from this process's first look at the cancelled row, never from CoinW's time of the cancel: the
    computer's clock may be off by more than they are long."""
    now = time.monotonic()
    age = now - _ended_seen.setdefault(str(rows[0].get("thirdOrderId") or rows[0].get("id")), now)
    counts = [r["tradePiece"] for r in rows if "tradePiece" in r]
    if any(acct._num(n) != 0 for n in counts):
        raise CoinwError(f"coinw {vsym}: order {rows[0].get('id')} is listed as cancelled, its filled count reads "
                         f"{str(counts)[:60]}", code=ORDER_ENDED)
    said = len(counts) == len(rows)
    none, there = _opened_by_none(env, vsym, rec, oid) if rec else (False, True)
    if not (none and (said and there or age >= (TWO_READS_S if there else UNKNOWN_MIN_AGE_S)) or said and age >= UNKNOWN_MIN_AGE_S):
        raise CoinwError(f"coinw {vsym}: order {rows[0].get('id')} is listed as cancelled"
                         f"{' with no fill' if said else ', not how much it filled'}, and the position does not bear "
                         f"out yet that nothing did", code=ORDER_ENDED)


def _norm(vsym, row, status, n):
    px = acct._opt(row.get("avgPrice"), True) or 0.0
    return {"order_id": str(row.get("id") or ""), "client_order_id": str(row.get("thirdOrderId") or ""),
            "status": status, "raw_status": _status(row), "avg_price": px, "executed_qty": _coin(vsym, n),
            "orig_qty": _coin(vsym, int(dec(row.get("totalPiece")))), "reduce_only": False}


def _find(env, vsym, oid=None, cid=None, since_ms=None, resting=True, rec=None):
    """(the order normalized, or None; whole). whole = every list was read back past since_ms, so None means CoinW does
    not list it. A cancelled order counts as "nothing filled" only when it is not in the filled list either, read after, and
    the position agrees (_nothing_filled; rec = what was noted before the send)."""
    partly = False
    sent = _sent_as(oid)
    if sent:   # our id and when, so no list is read further back
        cid, since_ms, rec = cid or sent["cid"], since_ms or _since(sent["sent_ms"]), rec or sent
    if resting:
        row = next((r for rows in _open_lists(env, vsym) for r in rows if _is(r, oid, cid)), None)
        if row is not None:
            if _status(row) != "part":
                return _norm(vsym, row, "open", 0), True
            partly, oid = True, str(row.get("id"))
            _part_seen.add(oid)
    def mine(r):
        return _is(r, oid, cid)
    hist, whole = _pages(env, "/v1/perpum/orders/history", vsym, since_ms, stop=mine)
    row = next(filter(mine, hist), None)
    if row is not None:
        if not _over(row):
            _part_seen.add(str(row.get("id")))
            return _norm(vsym, row, "open", int(acct._num(row.get("tradePiece")) or 0)), True
        n = _filled(row)
        if n == 0:
            _nothing_filled(env, vsym, [row], rec, oid)
        return _norm(vsym, row, "filled" if n else "canceled", n), True
    deals, whole2 = _pages(env, "/v1/perpum/orders/deals", vsym, since_ms)
    ended = list(filter(mine, deals))
    if ended and all(_status(r) in _CANCELLED for r in ended):
        again, whole3 = _pages(env, "/v1/perpum/orders/history", vsym, since_ms, stop=mine)
        ids = {str(r.get("id")) for r in ended} | {str(oid)}
        if whole and whole2 and whole3 and not any(map(mine, again)) and not ids & _part_seen:
            _nothing_filled(env, vsym, ended, rec, oid)
            return {**_norm(vsym, ended[0], "canceled", 0), **({"order_id": str(oid)} if oid else {})}, True
    whole = whole and whole2 and not ended and not partly
    if whole and resting and oid and str(oid) not in _part_seen and _gone_unfilled(env, vsym, oid):
        return {"order_id": str(oid), "client_order_id": str(cid or ""), "status": "canceled", "raw_status": "unlisted",
                "avg_price": 0.0, "executed_qty": 0.0, "orig_qty": _coin(vsym, _load(SENT_DIR, oid)["n"]),
                "reduce_only": False}, True
    return None, whole


def _note_cancel(oid, taken):
    """What CoinW answered the cancel of an entry with: taken, or 9012. 9012 is also its answer for an order that never was
    (measured), so it only counts when it comes again UNKNOWN_MIN_AGE_S later; no answer is noted as nothing."""
    try:
        rec = _load(SENT_DIR, oid) if _NAME_RE.fullmatch(str(oid)) else {}
        if rec.get("cid"):
            now = time.time()
            rec.update({"taken": rec.get("taken") or now} if taken else {"refused": [(rec.get("refused") or [now])[0], now]})
            _save(SENT_DIR, oid, rec)
    except (OSError, ValueError) as e:   # it stays unknown for longer, nothing else
        logging.warning(f"coinw: the cancel of {oid} not noted ({e})")


def _gone_unfilled(env, vsym, oid):
    """An entry on none of the lists, all read whole just now: True once it is known that it ended with nothing filled. CoinW
    lists one it did not take nowhere, and a cancelled one in orders/deals only (measured; _nothing_filled). Both must hold:
    - it is over: CoinW took the cancel, or answered 9012 to two of them UNKNOWN_MIN_AGE_S apart;
    - nothing of it was opened (_none_opened), read twice TWO_READS_S apart."""
    rec, now = _load(SENT_DIR, oid), time.time()
    first, last = rec.get("refused") or (0, 0)
    if not rec.get("taken") and last - first < UNKNOWN_MIN_AGE_S:
        return False
    known = _none_opened(env, vsym, rec, oid, now)
    _save(SENT_DIR, oid, rec)
    if known:
        guard.audit("coinw_entry_gone_unfilled", instrument=vsym, order_id=str(oid), taken=bool(rec.get("taken")))
    return known


def _none_opened(env, vsym, rec, oid, now):
    """Nothing was opened on the side since the entry `rec` was sent, or other listed orders account for all of it (only when
    its own id is known: a row without our id could be its own): read so for TWO_READS_S (UNKNOWN_MIN_AGE_S when a position
    held then is gone). Anything else opened may be this entry's or the user's, nothing tells which: False, however long."""
    none, there = _opened_by_none(env, vsym, rec, oid)
    if not none:
        rec.pop("absent_since", None)
        return False
    rec["absent_since"] = rec.get("absent_since") or now
    return now - rec["absent_since"] >= (TWO_READS_S if there else UNKNOWN_MIN_AGE_S)


def _opened_by_none(env, vsym, rec, oid):
    """(nothing was opened on the side since the send but what the other listed orders account for, every position held then
    is still there), as read now."""
    was, side = rec.get("opened"), rec["direction"]
    legs = _opened(_legs(env, vsym), side)
    if was is None or None in (*was.values(), *legs.values()):
        return False, True
    more = [n - was.get(k, 0) for k, n in legs.items()]
    return (min(more, default=0) >= 0 and sum(more) == (sum(more) and oid and _others_opened(env, vsym, rec, oid)),
            set(was) <= set(legs))


def _alike_rests(env, vsym, rec):
    """The unfilled entry that names nobody's id and has the side, size and price of `rec`, placed since, or None: it may be the one whose
    answer was lost. The user's own looks the same, so it is not cancelled for that, only never taken for one that did not arrive."""
    if rec.get("price") is None:
        return None
    for r in _resting(env, vsym):
        if (str(r.get("status")).lower() == "close" or _by_stop(r) or r.get("posType") == "planTrigger" or r.get("thirdOrderId")
                or str(r.get("direction") or rec["direction"]).lower() != rec["direction"] or _sent_as(r.get("id"))):
            continue
        n, px, at = (acct._num(r.get(k)) for k in ("totalPiece", "orderPrice", "createdDate"))
        if n in (None, rec["n"]) and (px is None or abs(px - rec["price"]) <= 1e-9 * rec["price"]) and (at is None or at >= _since(rec["at"])):
            return r
    return None


def still_rests(env, symbol, order_id=None, client_order_id=None):
    """lib/unconfirmed.resolve: what CoinW still lists of a parked entry, {'side','contracts','price','order_id'}, or None: itself, or
    one just like it that names no id. Raises when the lists cannot be read."""
    vsym = venue_symbol(symbol)
    rec = _sent_as(order_id) or (_load(SENT_DIR, client_order_id) if client_order_id and _NAME_RE.fullmatch(str(client_order_id)) else {})
    row = next((r for r in _resting(env, vsym) if _is(r, order_id, client_order_id or rec.get("cid"))), None) or _alike_rests(env, vsym, rec)
    return row and {"side": str(row.get("direction") or "").lower(), "contracts": _pieces({"currentPiece": row.get("totalPiece")}),
                    "price": acct._num(row.get("orderPrice")), "order_id": str(row.get("id") or "")}


def _others_opened(env, vsym, rec, oid):
    """Contracts the listed orders other than `oid` opened on the side since the entry was sent; None = not to be told: a
    page not read, or an order of about the same time or older that has filled since."""
    n, near = 0, 3000
    rows, whole = _pages(env, "/v1/perpum/orders/history", vsym, _since(rec["sent_ms"]))
    for r in rows:
        if str(r.get("status")).lower() != "open" or str(r.get("direction")).lower() != rec["direction"] or _is(r, oid, rec.get("cid")):
            continue
        if _last_ms(r) < rec["at"] - near:
            continue
        done = acct._num(r.get("tradePiece"))
        if _ms(r) <= rec["at"] + near or done is None:
            return None
        n += int(done)
    return n if whole else None


def _sent_as(oid):
    """What was noted when CoinW took the order (from its file in another process), or None."""
    if not oid or str(oid) in _sent:
        return _sent.get(str(oid))
    rec = _load(SENT_DIR, oid) if _NAME_RE.fullmatch(str(oid)) else {}
    return rec if rec.get("cid") else None


def _since(sent_ms):
    return int(sent_ms) - 60_000


def get_order(env, symbol, order_id=None, client_order_id=None):
    """One order, normalized: {'order_id','status' (open|filled|canceled),'avg_price','executed_qty','orig_qty'} in
    BASE coin. One CoinW does not list raises (code order_not_found) — never read as cancelled."""
    if not order_id and not client_order_id:
        raise ValueError("get_order needs order_id or client_order_id")
    vsym = venue_symbol(symbol)
    o, _ = _find(env, vsym, order_id, client_order_id)
    if o is None:
        raise CoinwError(f"coinw {vsym}: order {order_id or client_order_id} is in none of the order lists",
                         code=ORDER_NOT_FOUND)
    return o


# ── entries ──────────────────────────────────────────────────────────────────

_CID_RE = re.compile(r"[A-Za-z0-9_-]{1,50}")


def _cid(client_order_id=None):
    if not client_order_id:
        return "rc" + time.strftime("%y%m%d%H%M%S", time.gmtime()) + f"{int(time.time() * 1e6) % 1000000:06d}"
    cid = str(client_order_id)
    if not _CID_RE.fullmatch(cid):
        raise ValueError(f"client_order_id {cid[:40]!r}: CoinW takes 1-50 of [A-Za-z0-9_-]")
    return cid


def _left_behind(env, vsym, symbol, direction):
    """A limit entry was sent by a process that ended before its answer was known, so nobody parked it, and CoinW lists an unfilled one just
    like it: raised as that order's unknown outcome, which parks it (booked once it fills, let go once it is off). Another entry beside it would double it."""
    from lib import unconfirmed
    old = {cid: rec for cid in _names(SENT_DIR) if (rec := _load(SENT_DIR, cid)).get("instrument") == vsym and rec.get("price") and not rec.get("cid")
           and rec["sent_ms"] < _began * 1000}
    if not old:
        return
    # that process may be parking it now; no longer than that when this computer's clock was set back
    time.sleep(min(SEND_ENDS_S, max(0.0, max(r["sent_ms"] for r in old.values()) / 1000 + SEND_ENDS_S - time.time())))
    parked = {str(r.get("client_order_id")) for r in unconfirmed.load().values()}
    for cid, rec in old.items():
        if cid in parked or not _load(SENT_DIR, cid) or not _alike_rests(env, vsym, rec):
            continue
        if rec["direction"] != direction:
            raise CoinwError(f"coinw {vsym}: an unfilled {rec['direction']} order just like one Blave sent before it restarted is still listed — entry not sent")
        e = OrderNotConfirmed(f"coinw {vsym} entry {cid} was sent before a restart, no answer known, and one just like it is resting — "
                              f"check the open orders, do not resubmit", symbol, client_order_id=cid, sent_qty=_coin(vsym, rec["n"]))
        e.limit = True
        raise e


def _open(env, symbol, direction, qty, kind, price=None, client_order_id=None):
    """Send one entry. (order id, client id, contracts), or False below one contract."""
    vsym = venue_symbol(symbol)
    acct.gate()   # first: an unverified venue sends nothing, public reads included
    rules = get_contract_rules(env, symbol)
    n = _contracts(vsym, qty)
    if n < 1:
        return False
    if kind == "execute" and rules["max_market"] and n > rules["max_market"]:
        raise CoinwError(f"coinw {vsym}: {n} contracts is over CoinW's largest market order ({rules['max_market']}) "
                         f"— refused before sending")
    _wait_settled(symbol, False)
    if _old_stops(env, symbol, direction):
        raise CoinwError(f"coinw {vsym}: an earlier stop-loss / take-profit of Blave's is gone from CoinW's list and it is not known yet "
                         f"whether it fired — entry not sent, tried again once that is known")
    _left_behind(env, vsym, symbol, direction)
    lev, model, opened = _entry_terms(env, vsym, rules)
    cid = _cid(client_order_id)
    body = {"instrument": vsym, "direction": direction, "leverage": lev, "quantityUnit": 1, "quantity": str(n),
            "positionModel": model, "positionType": kind, "thirdOrderId": cid}
    if price is not None:
        body["openPrice"] = float(price)
    sent_ms = int(time.time() * 1000)
    rec = {"instrument": vsym, "direction": direction, "n": n, "sent_ms": sent_ms, "opened": opened[direction],
           "at": sent_ms + int(acct.clock_ahead() * 1000),   # by CoinW's clock
           "price": body.get("openPrice")}
    _save(SENT_DIR, cid, rec)
    try:
        oid = _request("POST", "/v1/perpum/order", env, body, symbol=symbol, client_order_id=cid)
    except _SendUnknown as e:
        oid = None
        try:
            found, _ = _find(env, vsym, None, cid, _since(sent_ms), resting=kind != "execute")
            oid = found and found["order_id"]
        except Exception as e2:
            logging.warning(f"coinw {vsym}: entry {cid} not looked up after a lost answer ({e2})")
        if not oid:
            raise OrderNotConfirmed(f"coinw {vsym} entry {cid} sent, no usable answer ({e}) and not listed yet — it may "
                                    f"have filled or be resting; check the position and open orders, do not resubmit",
                                    symbol, client_order_id=cid, sent_qty=_coin(vsym, n)) from e
    except CoinwError as e:
        _save(SENT_DIR, cid, None)
        if e.code in _TERMS_CODES:
            raise CoinwError(f"CoinW 拒絕 {vsym} 的進場：這個標的已有不同槓桿或保證金模式的部位或掛單。"
                             f"請先在 CoinW 處理，Blave 不改你的設定（{e}）", code=e.code) from e
        if e.code in SETTLING_CODES:
            _settling(symbol)
        raise
    except Exception:
        _save(SENT_DIR, cid, None)   # refused here, or it never left
        raise
    if not oid:
        raise OrderNotConfirmed(f"coinw {vsym}: entry {cid} accepted without an order id — it may have filled; check "
                                f"the position, do not resubmit", symbol, client_order_id=cid, sent_qty=_coin(vsym, n))
    _sent[str(oid)] = {**rec, "cid": cid}
    try:   # found by CoinW's id from here on, by a process that starts later too
        _save(SENT_DIR, oid, _sent[str(oid)])
        _save(SENT_DIR, cid, None)
    except (OSError, ValueError) as e:   # CoinW has the order: nothing here may look like it was not sent
        logging.warning(f"coinw {vsym}: order {oid} not noted ({e})")
    return oid, cid, n


def _forget(*names):
    """Drop the note of an entry whose end is known. A file left behind goes with _prune."""
    for name in names:
        try:
            _save(SENT_DIR, name, None)
        except (OSError, ValueError):
            pass


def _confirm(read, symbol, order_id, client_order_id, sent_qty):
    """read() once a second until the order's end and its price are known."""
    state = "not listed yet"
    for _ in range(CONFIRM_TRIES):
        time.sleep(CONFIRM_GAP_S)
        try:
            o = read()
        except Exception as e:   # the id came from the answer: a failed read leaves the order's fate unknown
            state = f"not readable ({type(e).__name__}: {str(e)[:80]})"
            continue
        if o and o["status"] != "open" and (o["status"] == "canceled" or o["avg_price"] > 0):
            return o
        if o:
            state = f"still {o['raw_status']}"
    raise OrderNotConfirmed(f"coinw {symbol} order {order_id} accepted but {state} after {CONFIRM_TRIES}s — it may have "
                            f"filled; check the position, do not resubmit", symbol, order_id=str(order_id),
                            client_order_id=client_order_id, sent_qty=sent_qty)


def _fee(env, vsym, order_id):
    try:
        row = next(r for r in _position_events(env, vsym)[0] if str(r.get("orderId")) == str(order_id))
        return abs(acct._num(row.get("fee")))
    except Exception:
        return None


def place_market_order(env, symbol, direction, qty, client_order_id=None, reduce_only=False):
    """Confirmed market order. qty is BASE coin; direction is the position's ('long'|'short'), with reduce_only the
    position being closed — capped at its size. Below one contract, or nothing to close → False. Returns
    {'avg_price','executed_qty','commission','order_id'} as CoinW reports them."""
    if direction not in ("long", "short"):
        raise ValueError(f"direction must be 'long' or 'short', got {direction!r}")
    if reduce_only:
        return _close(env, symbol, direction, qty)
    guard.arm_restore(symbol, direction, qty, reduce_only)
    sent_ms = int(time.time() * 1000)
    sent = _open(env, symbol, direction, qty, "execute", client_order_id=client_order_id)
    if sent is False:
        return False
    oid, cid, n = sent
    vsym = venue_symbol(symbol)
    o = _confirm(lambda: _find(env, vsym, oid, cid, _since(sent_ms), resting=False)[0], symbol, oid, cid,
                 _coin(vsym, n))
    _forget(oid)
    if o["executed_qty"] <= 0:
        raise CoinwError(f"coinw {vsym} market order {oid} ended {o['raw_status']} with nothing filled")
    return {"avg_price": o["avg_price"], "executed_qty": o["executed_qty"], "commission": _fee(env, vsym, oid),
            "order_id": oid}


# ── closes ───────────────────────────────────────────────────────────────────

_CLOSE_CID_RE = re.compile(r"cwclose\.([A-Za-z0-9_-]{1,64})\.(\d{1,12})\.(\d{13})")


def _position_events(env, vsym):
    """(rows, whole) of positions/history: opening and closing events, newest first. It takes no page, and `total` there
    counts positions, not rows (docs' sample: two rows, total 1)."""
    data = _request("GET", "/v1/perpum/positions/history", env, {"instrument": vsym})
    rows = (data or {}).get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise CoinwError(f"coinw positions/history: no rows in the reply ({str(data)[:120]})")
    total = _total(data)
    return rows, total is not None and len({str(r.get("openId")) for r in rows}) >= total


def _closing(rows, pid):
    return [r for r in rows if str(r.get("status")).lower() == "close" and str(r.get("openId")) == str(pid)]


def _close_row(vsym, r):
    done = _over(r)
    n = _filled(r) if done else int(acct._num(r.get("tradePiece")) or 0)
    px = acct._opt(r.get("avgClosePrice"), True) or acct._opt(r.get("avgPrice"), True) or 0.0
    status = "open" if not done else "filled" if n else "canceled"
    return {"status": status, "raw_status": _status(r), "avg_price": px, "n": n, "executed_qty": _coin(vsym, n),
            "fee": acct._num(r.get("fee"))}


def _read_close(env, vsym, order_id, since_ms):
    """A close by the id CoinW answered with (C5: on which list, and under which column, it is found)."""
    for r in _position_events(env, vsym)[0]:
        if str(r.get("orderId")) == str(order_id):
            return _close_row(vsym, r)
    for r in _pages(env, "/v1/perpum/orders/history", vsym, since_ms)[0]:
        if str(r.get("id")) == str(order_id):
            return _close_row(vsym, r)
    return None


def _note_close(pid, cid, **fields):
    """Update a close's record. Failing to is logged: only its first write, before the send, must hold."""
    try:
        with _locked(CLOSES_DIR):
            doc = _load(CLOSES_DIR, pid)
            doc.setdefault("closes", {}).setdefault(cid, {}).update(fields)
            _save(CLOSES_DIR, pid, doc)
    except Exception as e:
        logging.error(f"coinw: close {cid} not recorded as {fields} ({type(e).__name__}: {e})")


def _record_close(env, vsym, direction, leg, n):
    """Write what the position looks like, then return the id of the close about to be sent. Raises when it cannot be
    written: a close whose answer is then lost could never be told from the user's own."""
    pid, now = str(leg["id"]), int(time.time() * 1000)
    try:
        ids = [str(r.get("orderId")) for r in _closing(_position_events(env, vsym)[0], pid)]
    except Exception as e:
        logging.warning(f"coinw {vsym}: earlier closes unread ({e}) — if this one's answer is lost, only the user can tell")
        ids = None
    with _locked(CLOSES_DIR):
        doc = _load(CLOSES_DIR, pid)
        closes = doc.setdefault("closes", {})
        while f"cwclose.{pid}.{n}.{now}" in closes:
            now += 1
        cid = f"cwclose.{pid}.{n}.{now}"
        closes[cid] = {"n": n, "sent_ms": now, "current": _pieces(leg), "closed": _closed(leg),
                       "ids": ids, "state": "sent"}
        doc.update({"instrument": vsym, "direction": direction})
        _save(CLOSES_DIR, pid, doc)
    return cid


def _closed(leg):
    """Contracts of the position closed so far; None = the row does not say, never 0."""
    n = acct._num(leg.get("closedPiece"))
    return None if n is None else int(n)


def _as_before(legs, pid, was, took=0):
    """The position is as it was in `was` ({current, closed}), but for `took` contracts closed since."""
    leg = next((r for r in legs if str(r["id"]) == str(pid)), None)
    return (leg is not None and None not in (was["closed"], _closed(leg))
            and (_pieces(leg), _closed(leg)) == (was["current"] - took, was["closed"] + took))


def _took(closes, cid, sent_ms):
    """Contracts Blave's other closes of the position took since."""
    return sum(int(r.get("filled") or 0) for k, r in closes.items()
               if k != cid and r.get("state") == "done" and r["sent_ms"] >= sent_ms)


def _close(env, symbol, direction, qty):
    """_send_close. Nothing closed for certain = the stops taken off for it stand again (put_back_unclosed)."""
    try:
        return _send_close(env, symbol, direction, qty)
    except OrderNotConfirmed:
        raise
    except Exception:
        put_back_unclosed(env, symbol, direction)
        raise


def _send_close(env, symbol, direction, qty):
    """Close up to `qty` coin of the position: ONE order a call. More than one order can take (the split layout, the
    largest market order) is left for the next call. A position id CoinW refuses with 9012 while it is still listed is
    not the API's to close (copy trade): the next one takes the same quantity."""
    vsym = venue_symbol(symbol)
    acct.gate()
    rules = get_contract_rules(env, symbol)
    want = _contracts(vsym, qty)
    if want < 1:
        return False
    _wait_settled(symbol, True)
    if rules["max_market"]:
        want = min(want, rules["max_market"])
    refused, retried, (there, unread, began) = [], False, _there.pop((vsym, direction), (set(), set(), 0))
    if time.time() - began > THERE_S:
        there = unread = set()
    while True:
        legs = acct.until_not_short(_legs(env, vsym, direction), lambda rows: sum(map(_pieces, rows)) < want,
                                    lambda: _legs(env, vsym, direction))
        ids = {str(r["id"]) for r in legs}
        if lost := there - ids or (not legs or unread - ids) and _stops_say(env, vsym, direction) - ids:
            raise _not_there_now(vsym, direction, lost)
        if not legs:
            if acct.still_open(env, vsym, direction):   # raised, so that the user hears of it
                raise CoinwError(f"coinw {vsym}: no {direction} position is listed, and what was opened on it has not all been closed — nothing closed, read again next time")
            return False
        if back := unread & {str(r["id"]) for r in legs}:   # what its stops did was not looked at
            raise CoinwError(f"coinw {vsym}: {direction} position {', '.join(sorted(back))} was not listed when this close began and is now — "
                             f"nothing closed, read again next time")
        leg = next((r for r in legs if str(r["id"]) not in refused), None)
        if leg is None:
            raise CoinwError(f"coinw {vsym}: every {direction} position ({', '.join(refused)}) is one the API may not "
                             f"close (copy trade or strategy square) — nothing was closed", code=acct.NOT_FOUND)
        pid, n = str(leg["id"]), min(want, _pieces(leg))
        if n < 1:
            return False
        stops = _standing(env, pid)
        cid = _record_close(env, vsym, direction, leg, n)
        try:
            oid = _request("DELETE", "/v1/perpum/positions", env,
                           {"id": pid, "positionType": "execute", "closeNum": n}, symbol=symbol, client_order_id=cid)
        except _SendUnknown as e:
            _note_close(pid, cid, state="unknown")
            raise OrderNotConfirmed(f"coinw {vsym}: a close of {n} contracts got no usable answer ({e}) — it may have "
                                    f"filled; check the position, do not resubmit", symbol, client_order_id=cid,
                                    sent_qty=_coin(vsym, n)) from e
        except CoinwError as e:
            _note_close(pid, cid, state="refused", said=e.code)
            if e.code == acct.NOT_FOUND:
                if pid not in {str(r["id"]) for r in _legs(env, vsym, direction)}:
                    return False   # closed meanwhile, by a stop or by the user
                _copied.add(pid)
                refused.append(pid)
                logging.warning(f"coinw {vsym}: position {pid} is listed but not the API's to close — trying another")
                continue
            if e.code in SETTLING_CODES and not retried and _settling(symbol):
                retried = True
                _wait_settled(symbol, True)
                continue
            if e.code in CLOSE_REFUSED:
                refused = CoinwError(f"coinw {vsym}: another order closing this {direction} position is resting and holds its contracts — nothing closed. "
                                     f"The user has to cancel it in the CoinW app ({e})", code=e.code, http_status=e.http_status,
                                     kind=reject_token.REDUCE_ONLY_REJECTED)
                refused.occupied = _held_by_user(env, vsym, direction)
                raise refused from e
            raise
        except Exception:
            _note_close(pid, cid, state="refused")   # stopped here by the guard, or it never left
            raise
        if not oid:
            _note_close(pid, cid, state="unknown")
            raise OrderNotConfirmed(f"coinw {vsym}: a close of {n} contracts was accepted without an order id — it may "
                                    f"have filled; check the position, do not resubmit", symbol, client_order_id=cid,
                                    sent_qty=_coin(vsym, n))
        _note_close(pid, cid, order_id=oid)
        o = _confirm(lambda: _read_close(env, vsym, oid, _since(int(cid.rsplit(".", 1)[1]))), symbol, oid, cid,
                     _coin(vsym, n))
        if o["n"] <= 0:
            try:
                same = _as_before(_legs(env, vsym, direction), pid, {"current": _pieces(leg), "closed": _closed(leg)})
            except Exception as e:
                logging.warning(f"coinw {vsym}: position not read after close {oid} ({e})")
                same = False
            if not same:
                raise OrderNotConfirmed(f"coinw {vsym}: close {oid} is listed with nothing filled, but the position moved "
                                        f"or cannot be read — do not resubmit", symbol, order_id=oid, client_order_id=cid,
                                        sent_qty=_coin(vsym, n))
        _note_close(pid, cid, state="done", filled=o["n"])
        if o["n"] <= 0:
            raise CoinwError(f"coinw {vsym} close {oid} ended {o['raw_status']} with nothing filled")
        _restore_stops(env, symbol, direction, pid, stops, _pieces(leg) - o["n"], int(cid.rsplit(".", 1)[1]))
        return {"avg_price": o["avg_price"], "executed_qty": o["executed_qty"], "order_id": oid,
                "commission": abs(o["fee"]) if o["fee"] is not None else None}


def close_position_partial(env, symbol, direction, qty, client_order_id=None):
    """Reduce the `direction` position by a BASE qty. Under HALT only as the user's explicit close (lib.guard halt close
    pass). client_order_id is not used: CoinW's close takes none (the header)."""
    return place_market_order(env, symbol, direction, qty, reduce_only=True)


# ── orders of unknown outcome ────────────────────────────────────────────────

def _twice(doc, key, now):
    """True once the same reading was made TWO_READS_S ago or more, with no other in between (`doc` keeps since when)."""
    doc[key] = doc.get(key) or now
    return now - doc[key] >= TWO_READS_S


def resolve_unknown_order(env, symbol, order_id=None, client_order_id=None, parked_at=None, now=None):
    """A parked order's outcome (lib/unconfirmed): (executed_qty, avg_price) in BASE coin once known — qty 0 = it filled
    nothing — None while it is not. Read-only. "CoinW does not list it" alone never means it did not fill."""
    now = time.time() if now is None else now
    try:
        vsym = venue_symbol(symbol)
        m = _STOP_CID_RE.fullmatch(str(client_order_id or ""))
        if m:
            return _resolve_stop(env, vsym, m.group(1), m.group(2), now)
        m = _CLOSE_CID_RE.fullmatch(str(client_order_id or ""))
        if m:
            return _resolve_close(env, vsym, str(client_order_id), m.group(1), int(m.group(2)), int(m.group(3)),
                                  order_id, now)
        return _resolve_entry(env, vsym, order_id, client_order_id, parked_at, now)
    except Exception as e:
        logging.info(f"coinw: parked order {order_id or client_order_id} not answered yet ({type(e).__name__}: {e})")
        return None


def _resolve_entry(env, vsym, order_id, cid, parked_at, now):
    rec = _load(SENT_DIR, cid) if cid and _NAME_RE.fullmatch(str(cid)) else {}
    sent_ms = rec.get("sent_ms") or int((float(parked_at or now) - 300) * 1000)
    if order_id and rec and not _load(SENT_DIR, order_id):
        _save(SENT_DIR, order_id, {**rec, "cid": cid})   # its id came with the cancel: what is known goes with it
    o, whole = _find(env, vsym, order_id, cid, _since(sent_ms), rec=rec or None)
    if o is not None:
        if o["status"] == "open" or (o["executed_qty"] > 0 and not o["avg_price"]):
            return None
        _forget(*filter(None, (cid, order_id)))
        return o["executed_qty"], o["avg_price"]
    if order_id or not rec:
        return None   # CoinW took it, or nothing says what the position was before it
    # it never got an id: no list has it and nothing of it was opened
    old = whole and now * 1000 - sent_ms >= UNKNOWN_MIN_AGE_S * 1000
    if not old:
        rec.pop("absent_since", None)
    if old and _alike_rests(env, vsym, rec):   # asked before the position: one that fills in between shows there
        rec.pop("absent_since", None)
        old = False
    if not (old and _none_opened(env, vsym, rec, None, now)):
        _save(SENT_DIR, cid, rec)
        return None
    _save(SENT_DIR, cid, None)
    guard.audit("coinw_entry_never_arrived", instrument=vsym, client_order_id=cid)
    return 0.0, 0.0


def _resolve_close(env, vsym, cid, pid, n, sent_ms, order_id, now):
    doc = _load(CLOSES_DIR, pid)
    rec = (doc.get("closes") or {}).get(cid) or {}
    order_id = order_id or rec.get("order_id")
    if order_id:
        try:
            o = _read_close(env, vsym, order_id, _since(sent_ms))
        except CoinwError as e:   # its row does not say how much: the side being gone may still tell
            if e.code != ORDER_ENDED:
                raise
            o = None
        if o and o["n"] <= 0 and o["status"] != "open" and "current" in rec:
            took = _took(doc.get("closes") or {}, cid, sent_ms)
            if not _as_before(_legs(env, vsym, doc.get("direction")), pid, rec, took):
                o = None   # the row says nothing filled, the position says otherwise
        if o and o["status"] != "open" and (o["n"] <= 0 or o["avg_price"] > 0):
            _note_close(pid, cid, state="done", filled=o["n"])
            return o["executed_qty"], o["avg_price"]
    legs = _legs(env, vsym, doc.get("direction"))
    leg = next((r for r in legs if str(r["id"]) == pid), None)
    if not legs:
        # the whole side is gone, whoever closed it: Blave's part went with it
        if not _twice(rec, "gone_since", now):
            _note_close(pid, cid, gone_since=rec["gone_since"])
            return None
        px = _exit_price(env, vsym, pid, sent_ms)
        _note_close(pid, cid, state="done", filled=n)
        return _coin(vsym, n), px
    filled = None if order_id or leg is None else _judge(env, vsym, doc, cid, rec, pid, n, sent_ms, leg, now)
    if filled is None:
        if rec.pop("gone_since", None):
            _note_close(pid, cid, gone_since=None)
        return None
    _note_close(pid, cid, state="done", filled=filled[0], **({"order_id": filled[2]} if filled[2] else {}))
    guard.audit("coinw_close_judged", instrument=vsym, client_order_id=cid, contracts=filled[0])
    return _coin(vsym, filled[0]), filled[1]


def _exit_price(env, vsym, pid, sent_ms):
    """What the position's closes since the send paid on average, else the price now (said in the log)."""
    try:
        rows = [_close_row(vsym, r) for r in _closing(_position_events(env, vsym)[0], pid) if _ms(r) >= sent_ms - 5000]
        n = sum(r["n"] for r in rows)
        if n and all(r["avg_price"] for r in rows if r["n"]):
            return sum(r["n"] * r["avg_price"] for r in rows) / n
    except Exception as e:
        logging.warning(f"coinw {vsym}: close history unread ({e})")
    px = get_mark_price(env, f"{vsym}USDT")
    logging.warning(f"coinw {vsym}: position {pid} is gone and its closes are not listed — booked at the price now, {px:g}")
    guard.audit("coinw_close_priced_at_mark", instrument=vsym, position_id=pid, price=px)
    return px


def _judge(env, vsym, doc, cid, rec, pid, n, sent_ms, leg, now):
    """(contracts, price, its id | None) of a close CoinW gave no id for, None = not known. Every condition must hold; anything
    unexplained since the send — another close, a changed size, a page not read — leaves it to the user."""
    others = {k: r for k, r in (doc.get("closes") or {}).items() if k != cid}
    if not (JUDGE_FILLED or JUDGE_NOT_FILLED) or rec.get("ids") is None or "current" not in rec:
        return None
    if any(r.get("state") in ("sent", "unknown") for r in others.values()):
        return None   # two unknown closes on one position: neither can be told from the other
    since = _since(sent_ms)
    events, whole = _position_events(env, vsym)
    whole = whole or min(map(_ms, events), default=now * 1000) < since   # default: an empty list proves nothing
    orders, whole2 = _pages(env, "/v1/perpum/orders/history", vsym, since)
    deals, whole3 = _pages(env, "/v1/perpum/orders/deals", vsym, since)
    if not (whole and whole2 and whole3):
        return None
    own = [r for r in others.values() if r.get("state") == "done" and r["sent_ms"] >= sent_ms]
    known = set(rec["ids"]) | {str(r["order_id"]) for r in others.values() if r.get("order_id")}
    new = {str(r.get("orderId")): r for r in _closing(events, pid) if str(r.get("orderId")) not in known}
    new2 = {str(r.get("id")): r for r in _closing(orders, pid)
            if str(r.get("id")) not in known and _ms(r) >= sent_ms - 5000}
    took = _took(doc.get("closes") or {}, cid, sent_ms)
    dealt = {str(r.get("orderId")) for r in _closing(deals, pid) if _status(r) not in _CANCELLED and _last_ms(r) >= sent_ms - 5000}
    current = _pieces(leg)
    if not new and not new2:
        quiet = (JUDGE_NOT_FILLED and now * 1000 - sent_ms >= UNKNOWN_MIN_AGE_S * 1000
                 and _as_before([leg], pid, rec, took)
                 and len(dealt) <= len(own)   # counted: one of a stop of Blave's may be there as well
                 and not [r for r in _resting(env, vsym) if str(r.get("openId")) == pid])
        if not quiet:
            if rec.pop("quiet_since", None):
                _note_close(pid, cid, quiet_since=None)
            return None
        if not _twice(rec, "quiet_since", now):
            _note_close(pid, cid, quiet_since=rec["quiet_since"])
            return None
        return 0, 0.0, None
    if not JUDGE_FILLED or len(new) != 1 or set(new) != set(new2):
        return None
    oid = next(iter(new))
    a, b = _close_row(vsym, new[oid]), new2[oid]
    ours = (_status(new[oid]) == _status(b) == "finish" and a["n"] == n == int(dec(b.get("tradePiece")))
            and int(dec(new[oid].get("totalPiece"))) == n and a["avg_price"] > 0
            and str(b.get("source")).lower() == "api"
            and {str(x.get("liquidateBy")).lower() for x in (new[oid], b)} == {"manual"})
    return (n, a["avg_price"], oid) if ours and rec["current"] - current - took == n else None


# ── cancels ──────────────────────────────────────────────────────────────────

def cancel_order(env, symbol, order_id=None, client_order_id=None):
    """Cancel one unfilled entry, by CoinW's id or ours (looked up among the open orders first, then returned as
    found_order_id). The reply proves nothing, so the order is read back: 'canceled' / 'order_finished' when it is
    terminal, 'order_closed' when it is but how much it filled is not known yet (get_order raises until it is),
    'order_not_found', else 'cancel_accepted' (the caller confirms with get_order)."""
    vsym = venue_symbol(symbol)
    found = {}
    if not order_id:
        if not client_order_id:
            raise ValueError("cancel_order needs order_id or client_order_id")
        o, _ = _find(env, vsym, None, client_order_id)
        if o is None:
            return {"status": "order_not_found", "order_id": None}
        order_id = o["order_id"]
        found = {"found_order_id": order_id}
        rec = _load(SENT_DIR, client_order_id) if _NAME_RE.fullmatch(str(client_order_id)) else {}
        if rec and _NAME_RE.fullmatch(order_id) and not _load(SENT_DIR, order_id):
            _save(SENT_DIR, order_id, {**rec, "cid": client_order_id})
    refused = False
    try:
        _request("DELETE", "/v1/perpum/order", env, {"id": str(order_id)}, symbol=symbol)
        _note_cancel(order_id, True)
    except _SendUnknown as e:
        logging.warning(f"coinw {vsym}: cancel of {order_id} got no usable answer ({e}) — read back")
    except CoinwError as e:
        if e.code != acct.NOT_FOUND:
            raise
        refused = True
        _note_cancel(order_id, False)
    try:
        o = get_order(env, symbol, order_id)
    except Exception as e:
        code = getattr(e, "code", None)
        status = ("order_closed" if code == ORDER_ENDED else "order_not_found" if refused and code == ORDER_NOT_FOUND
                  else "cancel_accepted")
        return {"status": status, "order_id": str(order_id), **found}
    status = ("cancel_accepted" if o["status"] == "open" else "order_finished" if o["raw_status"] == "finish"
              else "canceled")
    return {"status": status, "order_id": str(order_id), **found}


def get_open_orders(env, symbol=None):
    """Unfilled orders (orphan sweep, close_symbol), trigger orders too when a symbol is given. SL/TP are a separate
    list (get_open_algo_orders)."""
    return [{
        "order_id": str(o.get("id") or ""),
        "client_order_id": str(o.get("thirdOrderId") or (_sent_as(o.get("id")) or {}).get("cid") or ""),   # or as noted when it was sent
        "symbol": acct.canonical(o.get("instrument")),
        "side": str(o.get("direction") or "").lower(),
        "type": o.get("posType") or o.get("originalType"),
        "price": acct._num(o.get("orderPrice")) or 0.0,
        "reduce_only": str(o.get("status")).lower() == "close" or o.get("liquidateBy") == "planClose",
    } for o in _resting(env, venue_symbol(symbol) if symbol else None)]


def cancel_all_orders(env, symbol):
    """Cancel Blave's SL/TP and every unfilled order on the symbol, trigger orders included (close_symbol: only when the
    position is being closed too; a SL/TP the user set goes with the position). orders_left = the ids still open after
    ([] = none), None when they could not be read."""
    vsym = venue_symbol(symbol)
    algo = cancel_protective_orders(env, symbol)
    done, left = [], None
    for o in _resting(env, vsym):
        done.append(cancel_order(env, symbol, order_id=str(o.get("id"))))
    for _ in range(2):
        try:
            left = [str(o.get("id")) for o in _resting(env, vsym)]
        except Exception:
            left = None
        if left == []:
            break
        time.sleep(1.5)
    return {"orders": done, "orders_left": left, "algo_orders": algo}


# ── limit layer (entries only) ───────────────────────────────────────────────

_TIF = {"GTC": "plan", "IOC": "IOC", "FOK": "FOK"}


def place_limit_order(env, symbol, direction, qty, price, client_order_id=None, reduce_only=False,
                      time_in_force="GTC", post_only=False):
    """Limit ENTRY, UNCONFIRMED (it may rest): {'order_id', 'client_order_id', 'status'}. qty is BASE coin. post_only
    → one CoinW cancels for crossing comes back as {'status': 'post_only_rejected'}. Below one contract → False.
    reduce_only raises: CoinW's close has no post-only and no id of ours, so a resting one could not be found again
    after a restart. Close with close_position_partial."""
    if reduce_only:
        raise NotImplementedError("CoinW closes at market only (close_position_partial): its close takes no post-only "
                                  "and no client order id")
    if direction not in ("long", "short"):
        raise ValueError(f"direction must be 'long' or 'short', got {direction!r}")
    rules = get_contract_rules(env, symbol)
    buy = direction == "long"
    mark = get_mark_price(env, symbol)
    if (buy and rules["up"] and float(price) > mark * (1 + rules["up"])) \
            or (not buy and rules["down"] and float(price) < mark * (1 - rules["down"])):
        raise CoinwError(f"coinw {symbol}: limit {direction} at {price} is outside CoinW's price band around {mark:g} — "
                         f"refused before sending")
    try:
        sent = _open(env, symbol, direction, qty, "PostOnly" if post_only else _TIF[str(time_in_force or "GTC").upper()],
                     price=format_price(env, symbol, price, buy), client_order_id=client_order_id)
    except OrderNotConfirmed as e:
        e.limit = True   # it may rest: cancelled each round it reads unfinished (lib/portfolio.park_or_halt)
        raise
    if sent is False:
        return False
    out = {"order_id": sent[0], "client_order_id": sent[1], "status": "open"}
    if post_only:
        try:
            if get_order(env, symbol, sent[0])["status"] == "canceled":
                return {**out, "status": "post_only_rejected"}
        except Exception:
            pass
    return out


# ── stop-loss / take-profit (fixed quantity) ─────────────────────────────────
# Two kinds of Blave's own, by who sizes them: "book" follows the quantity the book holds on that side
# (lib.venue_wiring.follow_book_stops), "fixed" keeps what the caller gave and only shrinks to the position.

BOOK, FIXED = "book", "fixed"
_ENDED = ("1", "2")   # triggerStatus: triggered, cancelled. Anything else reads as standing
_STOP_CID_RE = re.compile(r"cwstop\.([A-Za-z0-9_-]{1,64})\.([A-Za-z0-9_-]{1,64})")


_absent = {}   # position id: when the SL/TP in doubt was sent, since when each read of the list is without it (_never_came)


def _set_elsewhere(o):
    """A listed SL/TP that looks set in the app: Blave's are listed with the mark price as priceType and no type for each side, the
    app's one with the last price and both types (measured in cross margin only). So it decides only that a send whose answer was lost is
    not taken for this one (_find_sent): the user is asked then. Not that Blave's is missing, which would place another."""
    return str(o.get("priceType") or 3) != "3" or any(o.get(k) for k in ("stopLossPriceType", "stopProfitPriceType"))


def _tpsl_rows(env, pid):
    try:
        data = _rows(_request("GET", "/v1/perpum/TPSL", env, {"openId": pid, "stopFrom": 2}), "TP/SL")
    except Exception as e:
        e.list_unread = True   # for lib.venue_wiring: it cannot be said which of them stand
        _absent.pop(str(pid), None)
        raise
    return [{
        "order_id": str(o.get("id") or ""),
        "position_id": str(o.get("openId") or ""),
        "symbol": acct.canonical(o.get("instrument")),
        "stop_order_type": "TPSL",
        "sl_price": acct._opt(o.get("stopLossPrice"), True),
        "tp_price": acct._opt(o.get("stopProfitPrice"), True),
        "contracts": int(dec(o.get("closePiece"))),
        "whole": str(o.get("stopType")) == "2",
        "foreign": _set_elsewhere(o),
        "made": int(o["createdDate"]) if str(o.get("createdDate") or "").isdigit() else None,   # ms
    } for o in data if str(o.get("openId")) == str(pid) and str(o.get("triggerStatus")) not in _ENDED]


def get_open_algo_orders(env, symbol=None):
    """Open SL/TP on this account's positions (this lib's and any the user placed)."""
    rows = acct.position_rows(env, venue_symbol(symbol) if symbol else None)
    return [o for r in rows for o in _tpsl_rows(env, str(r["id"]))]


def _same(row, stop):
    """By price and size. Not by stopType: the list's docs give its values another meaning than the order's (C9)."""
    return (dec(row["sl_price"]) == dec(stop.get("sl")) and dec(row["tp_price"]) == dec(stop.get("tp"))
            and row["contracts"] == stop["n"])


# of doc["sent"] alone. before: the ids listed ahead of the send. resize: a stop had to follow the position's size. told:
# when the owner was told there may be two. seen: the user says it is there. kept: said again not to be, not cleared.
# asked: the contracts the user has been told to set, last one last. due: [contracts, since] to be told next (left_state).
# noticed: they were told to change this very one, not the earlier one. base: the position when nothing had closed on it but
# what is accounted for, settled: contracts closed since that the user has answered for (_unaccounted), taken: that are off
# the book as closed by their hand (taken_by_hand), takes: [when (ms), how many] of each, based: no base was read at the send (_never_came), ahead: how far CoinW's clock was ahead of this computer's (ms),
# tries: which send on end this is (SENDS_IN_DOUBT), aside: when it was put among the lost ones (_set_aside)
_SENT_ONLY = ("before", "resize", "told", "seen", "kept", "asked", "due", "noticed", "base", "settled", "taken", "takes", "based", "lost_since", "ahead", "tries", "aside", "gave_up_told", "answered")


# One that may be Blave's or the user's (`guess`: since when): made at another time than the send it is like (`of`, ms), or beside
# another one it may as well be. It counts as Blave's stop, also when it fires; Blave neither changes nor cancels it, whatever its
# owner has been told. need: the contracts a fixed one is for, since need_at (ms), more: what open_position bought there since. told: they were asked to leave one of the same.


def _guesses(doc, kind=None):
    return [s for s in doc.get("stops") or [] if s.get("guess") and kind in (None, s["kind"])]


def _told_as_one(said):
    """Of the `maybe_yours` among what is to be told, those of the same price and quantity as one: `count`, and `ids` of all."""
    out = []
    for s in said:
        same = next((o for o in out if s.get("maybe_yours") and o.get("maybe_yours") and all(o[k] == s[k] for k in ("price", "kind", "stop_qty"))), None)
        if same:
            same["ids"].append(s["id"])
            same.update(count=len(same["ids"]), told=min(same.get("told") or 0, s.get("told") or 0))
        else:
            out.append({**s, "ids": [s["id"]]})
    return out


def _done_with(pid, s):
    """What a fixed `guess` was for is closed: by Blave's closes of the position since, and other stops of that kind that fired;
    what a strategy has opened since (`more`) counts as closed last."""
    if s["kind"] != FIXED:
        return False
    fired = [r["n"] for n in _names(FIRED_DIR) for r in _load(FIRED_DIR, n).get("rows") or []
             if r.get("kind") == FIXED and str(r.get("stop")).split(".")[0] == pid and str(r.get("stop")) != f"{pid}.{s['id']}" and r["at"] >= s["need_at"]]
    return _unbooked(pid, s["need_at"]) + sum(fired) >= s["need"] + s.get("more", 0)


def _as_gone(s, **kw):
    """The record of a stop that is not listed any more. One that was being changed in place (`to`) fired at either
    quantity: the larger is what may be gone; and at either price (`or_at`)."""
    n, to = (s.get("to") or s)["n"], {k: (s.get("to") or s).get(k) for k in ("sl", "tp")}
    return {**{k: v for k, v in s.items() if k not in ("to", "less", "stays")}, **({"or_at": to} if to != {k: s.get(k) for k in to} else {}), **({"n": max(n, s["n"]), "sizes": [s["n"], n]} if n != s["n"] else {}),
            "gone_at": time.time(), **kw}


_seen = {}   # (position, stop) → when CoinW last listed it, epoch: this process's own reads; none = from when it was placed


def _note_unlisted(doc, gone, rows, at, either=()):
    """doc["unlisted"]: {id: the record as it was} of the stops that are not listed any more and are not known to be off: the list may answer without one that stands. One stays
    there until CoinW says so (it closed something: _settle_gone; its cancel finds none: _off_unlisted) or the position is over. `none`: [first, last, how many] of the reads
    in a row that listed no stop at all (portfolio._zero_reads); a list with others on it does read. `theirs`: Blave cancels it only once it is listed again as its own: they
    changed it, or it may be the user's (`either`)."""
    from lib import portfolio
    theirs = {*(doc.get("theirs") or ()), *either}
    for s in gone:
        doc["unlisted"] = {**(doc.get("unlisted") or {}), s["id"]: {**s, "went": at, **({"theirs": True} if s["id"] in theirs else {})}}
    for s in (doc.get("unlisted") or {}).values():
        if rows:
            s.pop("none", None)
        else:
            s["none"] = portfolio._zero_reads(s.get("none"), at)


def _list_waits(doc, s):
    """That this one is not listed does not say yet that it is off: the list answers with none at all, as it might by mistake, and has not for as long, and as often, as an
    account that shows nothing is waited for (portfolio._reads_wait). Not one another is owed for: that asks CoinW first (_add_stop); nor one its owner was asked to take off (`left`)."""
    from lib import portfolio
    if _owed_to(doc, s) or s.get("left"):
        return False
    none = ((doc.get("unlisted") or {}).get(s["id"]) or {}).get("none")
    return bool(none) and portfolio._reads_wait({}, none[0], none[1], none[2], True)


def _listed_again(doc, ids):
    """One that was not listed is: it was there all along, as it was."""
    for sid in [i for i in doc.get("unlisted") or {} if i in ids]:
        s = _known_off(doc, sid)
        for k in ("none", "theirs", "went"):
            s.pop(k, None)
        doc["stops"] = sorted([*(doc.get("stops") or []), s], key=lambda x: x.get("at", 0))
        doc["owed"] = [o for o in doc.get("owed") or [] if o["id"] != sid or not _alike(s, o) or o["n"] != s["n"]]
        bare = doc.get("bare") or {}
        if bare.get("id") == sid and (bare.get("said") or {}).get("lacks"):   # they were told that it is off: "restored" follows (_missing_over)
            doc["missing_told"] = time.time()
        guard.audit("coinw_stop_listed_again", instrument=doc.get("instrument"), order_id=sid, contracts=s["n"])


def _known_off(doc, sid):
    """Nothing is to be found out about this one any more. Its record, None = it was not among the unlisted."""
    for k in ("gone", "quiet"):
        if k in doc:
            doc[k] = [s for s in doc[k] or [] if s["id"] != sid]
    left = {**(doc.get("unlisted") or {})}
    s = left.pop(sid, None)
    doc.pop("unlisted", None)
    if left:
        doc["unlisted"] = left
    return s


def _off_unlisted(env, vsym, pid, doc, closing=None, owe=True, ids=None):
    """Blave's stops that are not listed and not known to be off go by their id before anything counts on that: one that stands closes the user's after an exit, and beside
    another one. CoinW's answer says which it is (_off_for_close): 0 = it stood, so it had not fired, and is off; NOT_FOUND = it was not there, and what became of it is found
    out as ever. ids: which, None = those that follow the book. owe: one that stood is owed until another is in its place, or the close it went for has left (`closing`). Raises without an answer: nothing is sent on. True = one stood."""
    stood = False
    if _left(doc):
        return stood
    for sid, s in list((doc.get("unlisted") or {}).items()):
        if (s["kind"] != BOOK if ids is None else sid not in ids) or s.get("guess") or s.get("theirs"):
            continue
        for wait in (1, 2, None):
            try:
                _send_stop_cancel(env, vsym, sid)
            except (_SendUnknown, CoinwError) as e:
                code = getattr(e, "code", None)
                if code == acct.NOT_FOUND:
                    left = {k: v for k, v in doc["unlisted"].items() if k != sid}
                    doc.pop("unlisted")
                    if left:
                        doc["unlisted"] = left
                    if s.get("asked_off") and owe and not _owed_to(doc, s):   # an earlier cancel of it that got no answer may be why: put back once it is known not to have fired
                        _owe(doc, s, {k: s[k] for k in ("kind", "n", "sl", "tp")})
                    guard.audit("coinw_stop_not_there", instrument=vsym, position_id=pid, order_id=sid, contracts=s["n"])
                elif isinstance(e, _SendUnknown) or code in BUSY:
                    s["asked_off"] = True
                    if wait is not None:
                        time.sleep(wait)
                        continue
                    _save(TPSL_DIR, pid, doc)
                    raise CoinwError(f"coinw {vsym}: whether SL/TP {sid}, which is not in CoinW's list, stands is not known, CoinW did not answer its cancel ({e}) — "
                                     f"nothing sent, tried again") from e
                else:   # an answer that says neither
                    logging.warning(f"coinw {vsym}: SL/TP {sid} is not in CoinW's list, and its cancel was refused ({e})")
            else:
                stood = True
                _known_off(doc, sid)
                _lately(doc, [_as_gone(s)])
                doc["blind"] = time.time()
                if owe and not s.get("drop"):
                    due = _owed_to(doc, s) or s
                    _owe(doc, s, {**{k: due[k] for k in ("kind", "n", "sl", "tp")}, **({"closing": {**closing, "n": s["n"]}} if closing else {})})
                logging.warning(f"coinw {vsym}: SL/TP {sid} was not in CoinW's list and stood all the same — taken off by its id")
                guard.audit("coinw_stop_stood_unlisted", instrument=vsym, position_id=pid, order_id=sid, contracts=s["n"])
            break
    _save(TPSL_DIR, pid, doc)
    return stood


def _own(env, pid, doc=None):
    """Blave's stops still standing on a position as Blave left them, or as it last asked CoinW to change them (`to`,
    _change_in_place): [record]. One the user changed in the app is Blave's still when it has the contracts Blave wants there
    or told them to set (_edited), and theirs from then on at any other. A row that shows up late is that send's when it is the
    only one like it made when that was sent; any other one like it may be it or the user's: `guess`, on record but not among the
    ones returned. One that is not listed any more goes to doc["gone"] until it is known whether it fired
    (_settle_gone)."""
    doc = _load(TPSL_DIR, pid) if doc is None else doc
    if not doc:
        return [], []
    asked_at = time.time()
    rows = _tpsl_rows(env, pid)
    doc.pop("unread", None)
    by_id = {r["order_id"]: r for r in rows}
    _listed_again(doc, by_id)
    stops = doc.get("stops") or []
    _seen.update({(pid, s["id"]): asked_at for s in stops if s["id"] in by_id})
    gone = [s for s in stops if s["id"] not in by_id]
    two = {s["kind"] for s in stops if s.get("guess")}
    either = [s["id"] for s in gone if s["kind"] in two or s.get("at", 0) < doc.get("alike_told", 0) * 1000]   # one of two: theirs to take off
    _note_unlisted(doc, [s for s in gone if not (s.get("off") and s.get("closing"))], rows, asked_at, either)   # not one CoinW took the cancel of
    if gone:
        asked = _left(doc) and doc["sent"].get("replaces")
        for s in gone:
            if not s.get("off") and s["id"] in either:
                s["left"] = True
        doc["gone"] = [*(doc.get("gone") or []),
                       *(_as_gone(s, seen=_seen.pop((pid, s["id"]), s.get("at", 0) / 1000), **({"left": True} if s["id"] == asked or s.get("stuck") or s.get("off") or s.get("behind") and s.get("stuck_told") else {})) for s in gone)]
        doc["stops"] = stops = [s for s in stops if s["id"] in by_id]
        for s in gone:   # a cancel of Blave's took effect after all: another is to stand there
            if s.get("off") and not s.get("drop") and not _owed_to(doc, s):
                _owe(doc, s, {k: s[k] for k in ("kind", "n", "sl", "tp", "closing") if k in s})
    for s in stops:
        if s.get("guess"):
            r = by_id[s["id"]]
            s.update({k: r[f"{k}_price"] or None for k in ("sl", "tp") if dec(r[f"{k}_price"]) != dec(s.get(k))}, n=r["contracts"] or s["n"])
        elif s.get("to") and _same(by_id[s["id"]], s["to"]):
            to = s.pop("to")
            less = to.pop("less", None)
            s.update(to)
            _as_wanted(s)
            if less:   # made smaller for a close (_smaller_for_close): to be what it was again unless that close is done
                s.update(less=less, behind=time.time())
        elif not _same(by_id[s["id"]], s) and not _left(doc) and s["id"] not in _changing:
            _edited(doc, s, by_id[s["id"]])
    _find_sent(doc, pid, rows)
    stops = doc.get("stops") or []
    own = [s for s in stops if not s.get("guess") and _same(by_id[s["id"]], s)]
    if rows:
        doc.pop("blind", None)
    # `theirs`: the ids the user changed, still listed, also once none of doc["stops"] is that one (_cancel_own)
    theirs = {s["id"] for s in stops if s["kind"] == BOOK} | set(doc.pop("theirs", ())) & set(by_id)
    if theirs := sorted(theirs - {s["id"] for s in own}):
        doc["theirs"] = theirs
    if doc.get("bare") and any(s["sl"] for s in [*own, *_guesses(doc)]):
        doc.pop("bare")
    return own, rows


def _find_sent(doc, pid, rows):
    """Which of the rows are the sends whose answer was lost: the lost ones first, then the one in doubt."""
    known = {s["id"] for k in ("stops", "gone") for s in doc.get(k) or []}
    new = lambda s: [r for r in rows if r["order_id"] not in known | set(s["before"]) and not r.get("foreign")]   # noqa: E731
    at_its_time = lambda s: [r for r in new(s) if _is_lost(r, s)]   # noqa: E731
    found, late = [], doc.get("sent")

    def takes(s, r, **kw):
        known.add(r["order_id"])
        found.append({**{k: v for k, v in s.items() if k not in _SENT_ONLY}, "id": r["order_id"],
                      "as_sent": {k: s[k] for k in ("n", "sl", "tp", "at", "before", "ahead") if k in s}, **kw})
        doc["stops"] = [*(doc.get("stops") or []), found[-1]]
    for s in list(doc.get("lost") or []):
        hit = at_its_time(s)
        if len(hit) == 1:
            doc["lost"].remove(s)
            not_it = {x["id"] for x in _guesses(doc) if x["of"] == s["at"] and not x.get("told")}   # the user's then, unless another one's
            known -= not_it
            doc["stops"] = [x for x in doc.get("stops") or [] if x["id"] not in not_it]
            doc["theirs"] = [i for i in doc.get("theirs") or [] if i not in not_it]
            takes(s, hit[0], spare=True)
    if late:
        hit = at_its_time(late)
        there = next((s for s in found if s["kind"] == late["kind"] and (s["kind"] == BOOK or s["n"] == late["n"] and _alike(s, late))), None)
        if len(hit) == 1:
            takes(late, hit[0])
            _no_doubt(doc)
            doc.pop("resent", None)
        elif there or any(_same(r, late) for r in new(late)):
            _set_aside(doc, there or next((s for s in doc.get("stops") or [] if s["id"] == late.get("replaces")), None))
            doc.pop("resent", None)

    def guess(s, r):
        known.add(r["order_id"])
        doc["stops"] = [*(doc.get("stops") or []), {
            **{k: s[k] for k in ("kind", "n", "sl", "tp", "closed") if k in s}, "id": r["order_id"], "at": min(s["at"], r["made"] or s["at"]),
            "guess": time.time(), "of": s["at"], "need": s["n"], "need_at": s["at"]}]
        guard.audit("coinw_stop_may_be_theirs", instrument=doc["instrument"], position_id=pid, order_id=r["order_id"], contracts=s["n"])
    for s in [s for s in doc.get("stops") or [] if s.get("as_sent")]:
        sent = s["as_sent"]
        if time.time() - sent["at"] / 1000 >= LOST_KEEP_S:
            s.pop("as_sent")
        elif two := at_its_time(sent):   # a second one: which of them was sent is not known any more
            for r in two:
                guess({**s, **sent}, r)
            if not any(s.get(k) for k in ("off", "drop", "to")):
                s.pop("as_sent")
                _as_wanted(s)
                s.update({"guess": time.time(), "of": sent["at"], "need": s["n"], "need_at": sent["at"]})
                doc["owed"] = [o for o in doc.get("owed") or [] if o["id"] != s["id"]]
    for s in list(doc.get("lost") or []):
        for r in new(s) if s.get("sl") or s.get("tp") else ():
            if _same(r, s):
                guess(s, r)
        if time.time() - s.get("aside", s["at"] / 1000) >= LOST_KEEP_S:
            doc["lost"].remove(s)
    for k in ("lost", "theirs"):
        if not doc.get(k):
            doc.pop(k, None)


_changing = set()   # ids Blave is changing right now: what the list shows of them is CoinW's doing (_edited)


def _note_bare(doc, s, change, n, since=None):
    """Blave's part may have no stop-loss since the user took this one off or set it to another quantity, `n`: changed_state says.
    since = of this change, None = now; said = what changed_state has found of it, or the user has been told."""
    if s["kind"] == BOOK and s["sl"]:
        was = doc.get("bare") or {}
        doc["bare"] = {**(was if (was.get("change"), was.get("n")) == (change, n) else {**was, "since": since or time.time()}),
                       "id": s["id"], "change": change, "n": n, **{k: s[k] for k in ("sl", "tp")}}


def _edited(doc, s, row):
    """The user has changed this one in the app: to the contracts Blave wants it at, or told them to set (`told_n`), it is
    Blave's as it stands, and a price they changed is owed again. Anything else is left alone."""
    due = _owed_to(doc, s) or s
    ns = {s["n"], due["n"], (s.get("to") or s)["n"], s.get("want"), s.get("told_n")}
    if row["whole"] or not row["contracts"]:
        return
    if row["contracts"] not in ns:
        try:
            from lib import venue_wiring
            qty = s["kind"] == BOOK and venue_wiring.book_stop_qty(f"{doc['instrument']}USDT", doc.get("direction"))
        except Exception as e:
            logging.warning(f"coinw {doc['instrument']}: Blave's part for a changed SL/TP not read ({e})")
            return
        if not qty or row["contracts"] != _contracts(doc["instrument"], qty):
            if qty or qty is None:
                _note_bare(doc, s, *(("resized", row["contracts"]) if row["sl_price"] else ("cancelled", s["n"])))   # its price is gone: no stop-loss
            return   # known again once it is Blave's part, or the user has put it back
    want = {"kind": s["kind"], "n": row["contracts"], "sl": due["sl"], "tp": due["tp"]}
    s.pop("to", None)
    s["n"] = row["contracts"]
    theirs = [k for k in ("sl", "tp") if dec(row[f"{k}_price"]) != dec(s.get(k))]
    for k in theirs:
        s[k] = row[f"{k}_price"] or None
    if not _alike(s, want):
        _owe(doc, s, want)
        if theirs:
            doc["edited"] = {"since": time.time(), "told": (doc.get("edited") or {}).get("told") or 0,
                             "was": {k: s[k] for k in ("sl", "tp")}, **{k: want[k] for k in ("sl", "tp")}}
    logging.info(f"coinw {doc['instrument']}: SL/TP {s['id']} was changed in the app to {_said(s)}: still Blave's")


def _as_wanted(s):
    """It is to stand as it does. A cancel that was sent for it may still take effect: `off` stays (_own)."""
    for k in ("want", "stuck", "stuck_told", "stuck_said", "behind", "drop", "less", "stays"):
        s.pop(k, None)


def _less(s):
    """What one made smaller for a close was (_smaller_for_close), also while it is not known yet whether CoinW made it so."""
    return s.get("less") or (s.get("to") or {}).get("less")


def _left(doc):
    """The user has answered for the one in doubt and Blave does not change this position's SL/TP any more: they have been
    asked to change or take off the earlier one themselves."""
    late = doc.get("sent") or {}
    return bool(late.get("seen") or late.get("kept"))


def _note_size(doc, n):
    """Contracts the position has while these stand: what _taken_off compares with, should one go."""
    for s in doc.get("stops") or []:
        s.update(size=n, size_at=int(time.time() * 1000))


def _in_doubt(vsym, late):
    return StopUnrecognised(f"{vsym}: the last SL/TP Blave sent (SL {late['sl']}, TP {late['tp']}, {late['n']} contracts) is "
                            f"not recognised in CoinW's list — not sent again until it is known not to be there; check in the app whether it is")


def _late(doc):
    """The one sent whose end is not known: in doubt, else the last of those sent again (doc["lost"]), which may stand yet."""
    return doc.get("sent") or next(iter((doc.get("lost") or [])[::-1]), {})


def _no_doubt(doc):
    """The one in doubt is not any more. What the position lost since is then reckoned from the one before it, if that was sent
    again: with what has been settled meanwhile."""
    late, doc["sent"] = doc.get("sent") or {}, None
    if doc.get("lost") and late.get("base"):
        for k in ("base", "settled", "taken"):
            doc["lost"][-1].pop(k, None)
            if k in late:
                doc["lost"][-1][k] = late[k]


def _set_aside(doc, stands):
    """The one in doubt holds nothing up any more: it is, or may be, there. Kept among the lost ones: listed after all, one is too
    many (_one_each). stands: Blave's that is to have its price, None = there is none."""
    late = doc["sent"]
    doc["sent"] = None
    doc["lost"] = [*(doc.get("lost") or []), {**{k: v for k, v in late.items() if k not in ("resize", "lost_since")}, "aside": time.time()}]
    if stands and not _alike(stands, late):
        _owe(doc, stands, {k: late[k] for k in ("kind", "n", "sl", "tp")})


def _forget_late(doc):
    """What _late says has fired."""
    if doc.get("sent"):
        _no_doubt(doc)
    elif doc.get("lost"):
        doc["lost"].pop()


def _is_lost(r, s):
    """This row is that send: its price and quantity, and made when it was sent. One the user set later, or CoinW made much
    later, is not told apart from theirs."""
    return _same(r, s) and _then(r, s)


def _then(r, s):
    return r["made"] is not None and abs(r["made"] - s["at"] - s.get("ahead", 0)) <= LOST_NEAR_S * 1000


def _add_stop(env, vsym, pid, doc, own, rows, kind, n, sl, tp, replaces=None):
    """Place one, find its id, write it down. StopUnrecognised when it cannot be told which row is ours — and from then
    on for this position, until that row is recognised, it is known not to be there (_never_came), the user says there is none (stop_not_there) or the position is
    gone: sent again, it could stand twice. replaces = the id of the one to go once this stands (_retire)."""
    if doc.get("sent"):
        raise _in_doubt(vsym, doc["sent"])
    stuck = [s for s in own if s.get("stuck")]
    if stuck:
        _take_off(env, vsym, pid, doc, stuck)
        own, rows = _own(env, pid, doc)
    if len(rows) >= TPSL_SLOTS:
        full = ProtectionFailed(f"{vsym}: this position already has CoinW's {TPSL_SLOTS} partial SL/TP — remove one in the "
                                f"app first; Blave does not touch the user's")
        full.why = "slots"
        raise full
    if off := [i for i, s in (doc.get("unlisted") or {}).items() if s["kind"] == kind and (kind == BOOK or _owed_to(doc, s))]:
        _request("POST", "/v1/perpum/addTpsl", env, {"instrument": vsym}, symbol=f"{vsym}USDT", ask=True)   # none goes for one that may not be sent
        if _off_unlisted(env, vsym, pid, doc, ids=off):
            replaces = replaces or off[-1]
    leg = next((r for r in _legs(env, vsym) if str(r["id"]) == str(pid)), None)
    stop = {"kind": kind, "n": n, "sl": sl, "tp": tp, "at": int(time.time() * 1000), **_fast(),
            "closed": leg and _closed(leg), **({"replaces": replaces} if replaces else {})}
    before = [r["order_id"] for r in rows]
    own = [*own, *_guesses(doc)]
    doc.update({"instrument": vsym, "stops": own, "sent": {**stop, "before": before, "ahead": int(acct.clock_ahead() * 1000), "tries": doc.pop("tries", 0) + 1}})
    if leg:
        _note_size(doc, _pieces(leg))
        doc["sent"]["base"] = _base(leg, stop["at"])
    if was := (doc.get("lost") or [None])[-1]:   # sent again, or beside one that was
        doc["sent"].update({k: was[k] for k in ("base", "settled", "taken", "told") if k in was and (k != "told" or was["kind"] == kind)})
    _save(TPSL_DIR, pid, doc)
    body = {"id": int(pid), "instrument": vsym, "priceType": 3, "stopFrom": 2, "stopType": 1, "closePiece": n, **_prices(sl, tp)}
    lost = None
    try:
        _request("POST", "/v1/perpum/addTpsl", env, body, symbol=f"{vsym}USDT")
    except _SendUnknown as e:
        lost = e
    except Exception as e:
        e.refused = isinstance(e, CoinwError) and e.code in STOP_REFUSED
        doc.pop("sent")
        _save(TPSL_DIR, pid, doc)
        raise
    hits = []
    for i in range(3):
        time.sleep(0.3 + i * 0.5)
        try:
            hits = [r["order_id"] for r in _tpsl_rows(env, pid) if r["order_id"] not in before and _same(r, stop)
                    and not any(_is_lost(r, s) for s in doc.get("lost") or [])]
        except Exception as e:
            logging.warning(f"coinw {vsym}: SL/TP not read back ({e})")
            continue
        if hits:
            break
    if len(hits) != 1:
        raise StopUnrecognised(
            f"{vsym}: the SL/TP of {n} contracts (SL {sl}, TP {tp}) " + (
                f"cannot be told from others with the same price and quantity: {', '.join(hits)} — check them in the app, "
                f"Blave cancels none of them" if hits else
                f"is not in the list after it was sent{f' ({lost})' if lost else ''} — "
                + (f"the earlier one {replaces} still stands" if replaces in before else "the position may be NAKED")))
    stop["id"] = hits[0]
    doc.pop("sent")
    doc.pop("resent", None)
    doc["stops"] = [*own, stop]
    if off:
        doc["owed"] = [o for o in doc.get("owed") or [] if o["id"] not in off]
        if replaces in off:
            stop.pop("replaces")
    _save(TPSL_DIR, pid, doc)
    return stop


def _send_stop_cancel(env, vsym, sid):
    """The one place that says how a SL/TP is taken off: as an order, one id at a time. The documented one (batchOrders,
    posType stopProfitLoss) answers code 0 and leaves it standing (measured), so no answer is proof: read the list."""
    _request("DELETE", "/v1/perpum/order", env, {"id": str(sid)}, symbol=f"{vsym}USDT")


def _mark_off(env, vsym, pid, doc, stops):
    """Written down before a cancel leaves: `off`, what the position was while the stop still stood (its row is read first,
    the list after it). Should the stop not be listed any more, _not_fired tells by it that nothing but Blave took it off. It
    stays as long as the stop is listed; `drop`: that one is not wanted any more, else another takes its place (_own).
    False = the position is not listed: nothing is written down."""
    at = int(time.time() * 1000)
    try:
        leg = next((r for r in _legs(env, vsym) if str(r["id"]) == str(pid)), None)
    except Exception as e:
        logging.warning(f"coinw {vsym}: position {pid} not read before a cancel ({e})")
        for s in stops:
            s.setdefault("off", {"at": at, "closed": None})
        _save(TPSL_DIR, pid, doc)
        return
    if leg is None:
        return False
    listed = {r["order_id"] for r in _tpsl_rows(env, pid)}
    for s in stops:
        if s["id"] in listed:
            s["off"] = _base(leg, at)
    _save(TPSL_DIR, pid, doc)


def _not_fired(env, vsym, pid, s, events, fired):
    """One whose cancel was sent, not listed any more: it did not fire. No stop's closing row that is not accounted for since
    the cancel, and by both of its counters the position lost nothing Blave did not close itself. fired = coinw_fired's rows.
    Its row is read now: the list was read before it."""
    off = s.get("off")
    if not off or off["closed"] is None:
        return False
    used = {str(r["id"]) for r in fired}
    if any(_by_stop(r) and str(r.get("orderId")) not in used and r.get("made_by") in (None, s["id"]) and _ms(r) >= off["at"] - 5000
           for r in _closing(events, pid)):
        return False
    leg = next((r for r in _legs(env, vsym) if str(r["id"]) == str(pid)), None)
    return leg is not None and _closed(leg) is not None and _went(pid, off, leg, fired) <= 0


SEND_ENDS_S = 60    # a send without an answer has been looked up and parked by then
TOGETHER_S = 60     # stops at one price fire within this
LATE_ROWS_S = 300   # one judged taken off is still looked for among what closed: CoinW lists that late
LATE_WAIT_S = 5     # … and an exit due sooner after it than this waits until then
# Beside the user's own contracts: how long one that was listed and is gone, CoinW not saying why, holds back the close of
# what it may have closed (Wei 2026-12-28); one that was sent and never listed: until the user has said. After that it is taken as not fired when what closed and the position's own count were both read
# and say so, and the price was not near its own since it was last listed (_never_near: both may be late); else the user is asked. How late CoinW lists what a stop closed is measured on a few only.
UNSAID_HOLDS_S = UNKNOWN_MIN_AGE_S
EVIDENCE_S = 10     # its closing row is listed by then (within 0.9 s, 48 of 48 closes on 2026-12-28, a quiet market): an exit looks again before the user is asked


def _lately(doc, stops):
    """These were judged taken off, not fired. Kept under `lately`: _settle_gone writes one down when its row shows up after all."""
    doc["lately"] = [*(doc.get("lately") or []), *stops]


def _late_hits(events, pid, s, used, ended):
    """_hits for one of `lately`: by name, else only what closed about when it went. Another at its size may fire later."""
    at = _hits(events, pid, s, used, ended=ended)
    return _hits(events, pid, s, used, named=True) or {i: ms for i, ms in at.items() if (s.get("off") or {}).get("at", s["gone_at"] * 1000) - 5000 <= ms
                                                       <= s["gone_at"] * 1000 + 5000}


def _cancel_stops(env, vsym, pid, doc, stops):
    """Cancel SL/TP of ours and read back until none is listed, a few seconds at most; raises when the last of those reads
    fails. The ids still standing, marked `stuck` (the record's to save). One that may have fired before the cancel reached
    it goes to doc["gone"]."""
    ids = [s["id"] for s in stops]
    _mark_off(env, vsym, pid, doc, stops)
    for sid in ids:
        try:
            _send_stop_cancel(env, vsym, sid)
        except _SendUnknown as e:
            logging.warning(f"coinw {vsym}: cancel of SL/TP {sid} got no usable answer ({e}) — read back")
        except CoinwError as e:
            if e.code != acct.NOT_FOUND:
                logging.error(f"coinw {vsym}: cancel of SL/TP {sid} refused ({e}) — read back")
    for wait in (0.5, 1, 2, 0):
        try:
            left = [r["order_id"] for r in _tpsl_rows(env, pid) if r["order_id"] in ids]
        except Exception as e:
            if not wait:
                raise
            logging.warning(f"coinw {vsym}: SL/TP not read back after a cancel ({e})")
            left = None
        if left == []:
            break
        time.sleep(wait)
    if left:
        logging.error(f"coinw {vsym}: SL/TP {', '.join(left)} still listed after the cancel")
        for s in stops:
            if s["id"] in left:
                s.setdefault("stuck", time.time())
        leg = next((r for r in _legs(env, vsym) if str(r["id"]) == str(pid)), None)
        if leg:
            _note_size(doc, _pieces(leg))
    off = [_as_gone(s) for s in stops if s["id"] not in left]
    try:
        events = _stop_events(env, vsym)[0] if off else []
        fired = _load(FIRED_DIR, _fired_name(vsym, doc.get("direction"))).get("rows") or []
        over = off and not any(str(r["id"]) == str(pid) for r in _legs(env, vsym))   # sweep_orphan_stops' to say
        was = off
        off = [s for s in off if (_hits(events, pid, s, {str(r["id"]) for r in fired}, ended=over) if over or (s.get("off") or {}).get("closed") is None
                                  else not _not_fired(env, vsym, pid, s, events, fired))]
        _lately(doc, [s for s in was if s not in off])
    except Exception as e:
        logging.warning(f"coinw {vsym}: closing history not read after a cancel ({e})")
    if off:
        doc["gone"] = [*(doc.get("gone") or []), *off]
    return left


def _take_off(env, vsym, pid, doc, stops):
    """Off they go and off the record, or StopStays."""
    left = _cancel_stops(env, vsym, pid, doc, stops)
    doc["stops"] = [s for s in doc.get("stops") or [] if s["id"] in left or s["id"] not in {x["id"] for x in stops}]
    _save(TPSL_DIR, pid, doc)
    if left:
        raise StopStays(f"{vsym}: SL/TP {', '.join(left)} is still in CoinW's list after it was cancelled — no other one is "
                        f"placed while it stands, both would fire; take it off in the app")


# ── stops that fired ─────────────────────────────────────────────────────────
# Blave's stop closes Blave's share and no fill of its book says so: the book keeps it until the strategy's next exit, as
# on every venue (nothing is bought back while the signal stands). On those the account is then short of the book; here
# the user's own part can hide that, so what fired is counted from CoinW's closing rows and taken off what may be closed.

def _fired_name(vsym, direction):
    return f"{vsym}-{direction}"


def _fired_ids(vsym, direction):
    return {str(r["id"]) for r in _load(FIRED_DIR, _fired_name(vsym, direction)).get("rows") or []}


_made_by = {}         # a closing order's id → (the id of the stop that made it, None = its row does not say; contracts it closed)
MADE_BY_KEEP_S = 6 * 86400   # orders/history holds 7 days


COUNT_WAIT_S = 600   # its count is asked again until the order is over, this long


def _by_stop(r):
    return str(r.get("liquidateBy")).lower() in ("stoploss", "stopprofit")


def _whole(o):
    """Contracts that order closed in all; None = not over yet, or its row does not say."""
    try:
        return _filled(o) if _over(o) else None
    except CoinwError:
        return None


def _stop_events(env, vsym):
    """_position_events, a stop's closing rows with `made_by`: the id of that stop, which only orders/history gives
    (fromOrderId; its `id` is the orderId here), and `whole`: how many that order closed. Without them they are told by size
    and time (_hits)."""
    events, whole = _position_events(env, vsym)
    ask = [r for r in events if _by_stop(r) and time.time() * 1000 - _ms(r) < 1000 * (
        MADE_BY_KEEP_S if str(r.get("orderId")) not in _made_by else COUNT_WAIT_S if _made_by[str(r.get("orderId"))][1] is None else 0)]
    if ask:
        try:
            for o in _pages(env, "/v1/perpum/orders/history", vsym, min(map(_ms, ask)) - 5000)[0]:
                if _by_stop(o):
                    _made_by[str(o.get("id"))] = str(o.get("fromOrderId") or "") or None, _whole(o)
        except Exception as e:
            logging.warning(f"coinw {vsym}: which stop closed is not read ({e})")
    return [{**r, **dict(zip(("made_by", "whole"), _made_by.get(str(r.get("orderId")), (None, None))))} if _by_stop(r) else r
            for r in events], whole


FAST_MIN_MS = 5000   # what the comparisons of a stop's time with CoinW's rows allow for by themselves


def _fast():
    """{"fast": ms this computer's clock was ahead of CoinW's} for the record of a stop placed now, past FAST_MIN_MS; {} = it
    is not, or not known. `at` stays this computer's. A stop's rows are looked for from that much earlier (_hits), and one
    that fired is written down that much later, with `fast` (_settle_gone): no earlier than the stop was placed by the clock
    its book goes by. Both read this one field, so a row found by it is never one the book takes for an earlier position's."""
    ms = -int(acct.clock_ahead() * 1000)
    return {"fast": ms} if ms > FAST_MIN_MS else {}


def _cw(row):
    """A fired row's time by CoinW's clock: what is compared with a time taken from CoinW, or up to one."""
    return row["at"] - row.get("fast", 0)


def _hits(events, pid, stop, used, named=False, ended=False):
    """{order id: when, ms} of the closing rows this stop can be: made by a stop, its size (`sizes`: or one of these), since it
    was placed; never one that another stop made. A stop larger than the position closes what there is: less than its size is
    this one as well where the row says so, or where it was the last to close a position that is over (`ended`). One order may
    be listed in several rows, one after another: not before they add up to what it closed (`whole`). named: only those that say
    it was this one."""
    size, at, its, whole, last = {}, {}, set(), {}, max(map(_ms, _closing(events, pid)), default=0) if ended else None
    for r in _closing(events, pid):
        by, sid = r.get("made_by"), stop.get("id") if stop.get("id") != "sent" else None
        if by and (by != sid if sid else by in (stop.get("before") or ())) or named and not (by and sid):
            continue
        if _by_stop(r) and str(r.get("orderId")) not in used:
            oid = str(r.get("orderId"))
            size[oid], at[oid], whole[oid] = size.get(oid, 0) + _filled(r), _ms(r), r.get("whole")
            if by and sid:
                its.add(oid)
    sizes = (stop["n"], *(stop.get("sizes") or ()))
    return {i: at[i] for i in size if at[i] >= stop.get("at", 0) - stop.get("fast", 0) - 5000
            and (size[i] in sizes and whole[i] in (None, size[i]) or 0 < size[i] < max(sizes) and (i in its and whole[i] == size[i] or at[i] == last))}


def _since_sent(hits, s, leg, closing):
    """Those of `hits` (_hits) that can be the stop sent as `s`, by what the position has closed since it was read for that send: at least
    as much as that order, less what other rows made after it closed. No clock tells one that fired just before. Not when the position
    is over."""
    if not (hits and leg) or None in (s.get("closed"), _closed(leg)):
        return hits
    since, after = _closed(leg) - s["closed"], s["at"] + s.get("ahead", 0)
    return {oid: at for oid, at in hits.items()
            if since >= sum(_filled(r) for r in closing if str(r.get("orderId")) == oid or _ms(r) >= after)}


def _taken_off(pid, s, leg, closing, covers, used):
    """One the user was asked to take off (_left) did not fire: since it was last seen standing nothing has closed a
    contract but Blave itself (its own closes, a stop of its known to have fired), and the position has all the rest. Any
    other closing row leaves it unknown, whatever made it: how CoinW lists a stop's close is not verified (C5)."""
    at = s.get("size_at")
    if not at or not covers(at):
        return False
    own = {str(r.get("order_id")): r for r in (_load(CLOSES_DIR, pid).get("closes") or {}).values() if r.get("state") == "done"}
    since = [r for r in closing if _ms(r) >= at - 5000]
    if any(str(r.get("orderId")) not in own and str(r.get("orderId")) not in used for r in since):
        return False
    took = _unbooked(pid, at) + sum(_filled(r) for r in since if str(r.get("orderId")) in used and _ms(r) >= at)
    return _pieces(leg) + took >= s["size"]


def _base(leg, at):
    return {"at": at, "closed": _closed(leg), "n": _pieces(leg)}


def _went(pid, base, leg, fired):
    """Contracts the position lost since `base` and Blave cannot account for: neither its own closes nor its stops known to
    have fired (`fired`: rows of coinw_fired). By `closedPiece`, which an entry does not hide, or by the size."""
    lost = [base["n"] - _pieces(leg)]
    if None not in (base["closed"], _closed(leg)):
        lost.append(_closed(leg) - base["closed"])
    return max(lost) - _unbooked(pid, base["at"]) - sum(
        r["n"] for r in fired if r["at"] >= base["at"] and str(r.get("stop")).split(".")[0] == pid and not str(r["id"]).startswith("user "))


def _new_base(pid, late, leg, fired, at):
    """`base` anew once a day while nothing unaccounted for has closed: Blave's own closes are on record for 8 (KEEP_S)."""
    base, closes = late.get("base"), (_load(CLOSES_DIR, pid).get("closes") or {}).values()
    if not base:
        late["based"] = at   # what closed between the send and now is not in it (_never_came)
    if not base or at - base["at"] > 86400_000 and _went(pid, base, leg, fired) == late.get("settled", 0) + late.get("taken", 0) and not any(
            r.get("state") in ("sent", "unknown") and r["sent_ms"] >= base["at"] for r in closes):
        late["base"] = _base(leg, at)
        late.pop("settled", None)
        late.pop("taken", None)


def _rebase(pid, late, leg, at, fired):
    """`base` anew: what closed until now is no part of what Blave's book will hold next. When some of it is not accounted
    for, that may have been the one in doubt (`based`: _never_came)."""
    if not late.get("base") or _went(pid, late["base"], leg, fired) > late.get("settled", 0) + late.get("taken", 0):
        late["based"] = at
    late["base"] = _base(leg, at)
    late.pop("settled", None)
    late.pop("taken", None)


def _unaccounted(pid, doc, leg, closing, fired, waiting):
    """One Blave sent is not recognised (doc["sent"]), and by now the user may have changed it, or another here (_left), to a
    quantity Blave does not know: what closed on the position and is not Blave's may be such a stop. Not told apart from
    the user's own closes: it goes to doc["gone"], as `odd` contracts of one that is gone too, else as one `apart`, and the
    next exit asks (stop_unknown). One they are being asked about gets no more: the answer is to what it said then.
    Held back while a close of Blave's that is under way, or parked (`waiting`: ids), may be what it was."""
    late, now = _late(doc), time.time()
    base = late.get("base")
    if late["kind"] != BOOK or not base:
        return
    closes = (_load(CLOSES_DIR, pid).get("closes") or {})
    own = {str(r.get("order_id")) for r in closes.values()} | {str(r["id"]) for r in fired}
    rows = [r for r in closing if _ms(r) >= base["at"] - 5000 and str(r.get("orderId")) not in own]
    blank = False
    listed = 0
    for r in rows:
        try:
            listed += _filled(r)
        except CoinwError:   # it closed something: how much is for the user to say
            blank = True
    known = sum(s["n"] if s.get("send") else s.get("odd", 0) for s in doc["gone"]) + late.get("settled", 0) + late.get("taken", 0)
    n = max(_went(pid, base, leg, fired), listed) - known
    if n < 1 and blank and not known:
        n = late["n"]
    unsure = sum(r["n"] for cid, r in closes.items() if r.get("state") in ("sent", "unknown") and r["sent_ms"] >= base["at"]
                 and (cid in waiting or now - r["sent_ms"] / 1000 < UNKNOWN_MIN_AGE_S))
    if n < 1 or n <= unsure:
        return
    within = [base["at"], int(now * 1000)]
    old = next((s for s in doc["gone"] if s["kind"] == BOOK and "odd" not in s and not s.get("asked") and not s.get("send")), None)
    if old:   # to be asked about anyway: once is enough
        old.update(odd=n, within=within)
    else:
        doc["gone"].append({**{k: late[k] for k in ("kind", "sl", "tp", "at")}, "id": f"odd{int(now * 1000)}", "n": n, "odd": n,
                            "within": within, "apart": True, "gone_at": now})
    guard.audit("coinw_close_unaccounted", instrument=doc["instrument"], direction=doc.get("direction"), position_id=pid, contracts=n)


def _counted_already(doc, left, row, own):
    """`row`: a stop now known to have fired (`own`: the odd contracts it had itself, gone with it). What it closed was `odd` contracts until then, of one still in question or of
    one the user has answered for (doc["said"]): counted once. Only what closed while those were counted (`within`)."""
    def its(x):
        return x["within"][0] <= row["at"] and _cw(row) <= x["within"][1] + 5000
    rest = max(0, row["n"] - own)
    odd = sorted((s for s in left if "odd" in s and its(s)), key=lambda s: (s["odd"] != rest, not s.get("apart")))
    if not (odd and odd[0]["odd"] == rest):
        for x in [x for x in doc.get("said") or [] if its(x)]:
            took = min(rest, x["n"])
            x["n"] -= took
            rest -= took
            row["n"] -= took
    for s in odd:
        took = min(rest, s["odd"])
        if not took:
            break
        rest -= took
        s["odd"] -= took
        row.setdefault("also", []).append(s["id"])   # what the user was asked about this one: a stop did fire
        if s.get("asked"):
            s["less"] = s.get("less", 0) + took   # and their answer will have it in
        if s.get("apart"):
            s["n"] = s["odd"]
        if not s["odd"]:
            s.pop("odd")
            if s.get("apart"):
                left.remove(s)


def _blaves_left(vsym, direction, pid, busy=False, off=0):
    """Contracts of Blave's book on that side not known to have closed, less its closes of this position whose end is not
    known (parked, or about to be: they come off the book by themselves) and what went with another position, not written
    down yet. None = not to be said now: an execution is under way (busy: said all the same), or the book cannot be read.
    off = the answer with self_ledger off."""
    from lib import venue_wiring
    sym = f"{vsym}USDT"
    try:
        if not busy and venue_wiring._executing(sym):
            return None
        qty = venue_wiring.book_stop_qty(sym, direction, unknown=False)
        others = [s for s in _unknown_stops(vsym, direction, venue_wiring._book_since(sym, direction))
                  if s["id"] == "over" and s["pid"] != pid]
    except Exception as e:
        logging.warning(f"coinw {vsym}: Blave's part of the position that is over not read ({type(e).__name__}: {e})")
        return None
    if qty is None:   # self_ledger is off: nothing is counted apart
        return off
    return max(0, _contracts(vsym, qty) - sum(r["n"] for r in (_load(CLOSES_DIR, pid).get("closes") or {}).values()
                                              if r.get("state") in ("sent", "unknown"))
               - sum(_contracts(vsym, s["qty"]) for s in others))


def _part_before(vsym, side, row, s, used):
    """The most of Blave's that `s` can have closed when it fired (`row`): what its book has now, less what others that fired took
    (`used`), or had right before it bought again (`part`, _note_part). None = not known: an entry of which not all is in the
    book is under way."""
    from lib import venue_wiring
    sym = f"{vsym}USDT"
    if "part" in s and (str(row["id"]).startswith("user ") or _cw(row) <= s["part_at"] * 1000 + 5000):   # two clocks
        return max(0, s["part"] - used)
    if any((float(m.get("signed_diff") or 0) < 0) == (side == "short") for m in venue_wiring._executions(sym)):
        return None
    qty = venue_wiring.book_stop_qty(sym, side, unknown=False)
    return None if qty is None else max(0, _contracts(vsym, qty) - used)


def _note_part(env, vsym, direction):
    """Right before Blave adds to what it holds: how much that is, on its stops that are gone and of unknown end. One of them that
    fired closed no more of Blave's than this, however late its row comes. Never raises: without it all of it counts as Blave's."""
    from lib import venue_wiring
    try:
        with _locked(TPSL_DIR):
            for pid in _names(TPSL_DIR):
                doc = _load(TPSL_DIR, pid)
                if doc.get("instrument") != vsym or doc.get("direction") != direction or doc.get("over") or not any(
                        s["kind"] == BOOK for k in ("stops", "gone", "lately") for s in doc.get(k) or []):
                    continue
                _own(env, pid, doc)
                qty = venue_wiring.book_stop_qty(f"{vsym}USDT", direction, unknown=False)
                for s in [*(doc.get("gone") or []), *(doc.get("lately") or [])] if qty is not None else ():
                    if s["kind"] == BOOK and "part" not in s:
                        s.update(part=_contracts(vsym, qty), part_at=time.time() + acct.clock_ahead())
                _save(TPSL_DIR, pid, doc)
    except Exception as e:
        logging.warning(f"coinw {vsym}: Blave's part before an entry not noted ({type(e).__name__}: {e})")


def _like(s):
    return [s["n"], *(_figure(s[k]) if s.get(k) else None for k in ("sl", "tp"))]


def _mark_yours(vsym, side, pid, fired):
    """fired = [(row, stop)] about to be written down: what one closed beyond Blave's part was the user's, and they are to hear of
    it (_tell_went); no more than Blave's part comes off its book (`ours`, fired_qty). One that closed less, and was its stop-
    loss: what is left of Blave's has none, and no other one is placed (`short`, told there as well). Not said where Blave's part
    at the time is not known. One that fired before Blave was last flat closed Blave's own, and an exit Blave sent after it as
    much of the user's; no such exit = the book was brought down for what the stop closed, and what is on record of that says how much (`takes`). One that was gone before Blave's book
    began (`past`) and fired while it was flat: all the user's. Fixed ones that are the same fire together, and CoinW may list what the second
    closed rounds later: reckoned with those of that moment (TOGETHER_S), each contract of the user's once (`theirs`)."""
    from lib import venue_wiring
    left = _blaves_left(vsym, side, pid, busy=True, off=None)
    if left is None:
        return
    flat, used = venue_wiring._last_flat(f"{vsym}USDT") * 1000, 0
    before = _load(FIRED_DIR, _fired_name(vsym, side)).get("rows") or []
    for row, s in fired:
        if row["kind"] != BOOK:
            row["spare"] = bool(s.get("again") or s.get("guess"))
            same = [r for r in {r["id"]: r for r in [*before, *(r for r, _ in fired)]}.values()
                    if r["kind"] == FIXED and r.get("like") == row["like"] and str(r["stop"]).split(".")[0] == pid and abs(_cw(r) - _cw(row)) <= TOGETHER_S * 1000]
            kin = [r["n"] - r.get("theirs", 0) for r in same]
            sure = sum(o["n"] for _, o in fired if o["kind"] == FIXED and not o.get("guess") and not o.get("again"))
            if s.get("guess"):   # Blave's part is what the certain ones that fired with it are for, else what this one is
                over = sum(r["n"] - r.get("theirs", 0) for r, o in fired if o["kind"] == FIXED) - sure if sure else sum(kin) - (0 if _done_with(pid, s) else s["need"])
            else:
                over = sum(kin) - s["n"] if any(r.get("spare") for r in same) else 0
            if (theirs := min(row["n"], over)) > 0:
                row["theirs"] = theirs
                row["yours"] = _took_yours(vsym, s, row["n"], theirs)
            continue
        if s.get("past") or row["at"] < flat:
            since = sum(n for at, n in s.get("takes") or [] if at >= _cw(row))   # off the book since for what this one closed: that much was Blave's
            theirs = row["n"] if row["at"] >= flat else max(0, row["n"] - since) if since else min(row["n"], _unbooked(pid, _cw(row) - 5000))
            if theirs:
                row["yours"] = _took_yours(vsym, s, row["n"], theirs)
            continue
        part = _part_before(vsym, side, row, s, used)
        if part is not None and part < row["n"]:
            row["ours"] = part
        used += row.get("ours", row["n"])
        n = min(left, row.get("ours", row["n"]) if "part" in s else row["n"])
        if row["n"] > n:
            row["yours"] = _took_yours(vsym, s, row["n"], row["n"] - n)
        left -= n
        if left and s.get("sl"):
            row["short"] = _took_yours(vsym, s, row["n"], left)


def _left_bare(env, vsym, side, pid):
    """Contracts of Blave's on that position with no stop-loss of its own, after one of its stops fired: 0 = none, or another
    stands or is on its way. None = not to be said now: an order is under way or of unknown outcome, what another stop did is
    not known, or the position cannot be read."""
    from lib import venue_wiring
    sym = f"{vsym}USDT"
    try:
        left = None if venue_wiring._executing(sym) or venue_wiring._parked(sym) else _blaves_left(vsym, side, pid)
        doc = _load(TPSL_DIR, pid)
        if left is None or doc.get("sent") or any(g["kind"] == BOOK and g.get("sl") for g in doc.get("gone") or []):
            return None
        size = {str(r["id"]): _pieces(r) for r in _legs(env, vsym, side)}.get(pid, 0)
    except Exception as e:
        logging.warning(f"coinw {vsym}: what is left of position {pid} not read ({type(e).__name__}: {e})")
        return None
    if any(s["kind"] == BOOK and s.get("sl") and not _did_fire(doc, pid, s["id"]) for s in [*(doc.get("stops") or []), *(doc.get("owed") or [])]):
        return 0
    return min(left, size)


def _beside(vsym, side, pid, leg):
    """The position holds contracts that are not Blave's: a close of more than Blave has left would take them. Not read = it may."""
    n = _blaves_left(vsym, side, pid, busy=True, off=-1)
    if n == -1:   # self_ledger is off: all of it is Blave's
        return False
    if n is None:
        return True
    from lib import venue_wiring
    since = venue_wiring.unbooked_since(f"{vsym}USDT")
    return _pieces(leg) > max(0, n - (_unbooked(pid, since * 1000) if since else 0))


def _unsaid(s, now=None):
    """Beside the user's contracts, one CoinW's lists say nothing of. Not one Blave took off itself, or asked the user to. now: … and that is not
    long enough ago for them to say that it did not fire (UNSAID_HOLDS_S)."""
    return s["kind"] == BOOK and not s.get("off") and not s.get("left") and (now is None or now - s.get("gone_at", 0) < UNSAID_HOLDS_S)


def _stops_say(env, vsym, direction):
    """Positions on that side with a stop of Blave's CoinW still lists. Raises when they cannot be read."""
    return {pid for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym and d.get("direction") == direction
            and not d.get("over") and _own(env, pid, d)[0]}


def _not_there_now(vsym, direction, pids):
    """One read listed the position and the next one does not: that is not known to be the end of it."""
    return CoinwError(f"coinw {vsym}: {direction} position {', '.join(sorted(pids))} was listed when this close began and is not now — "
                      f"nothing closed, read again next time")


def _this_process():
    return f"{os.getpid()}:{guard._proc_started(os.getpid()) or ''}"


def _off_for_close(env, vsym, pid, doc, size, but=None):
    """A close beside the user's contracts is about to leave: Blave's stops for its part come off first, and CoinW's answer says
    whether they still stood; its lists may be behind. One it does not know has fired, or the user took it off: doc["gone"]. One it took
    off is put back at what the close leaves (_restore_stops; `owed` till then: `closing` = when, the position's size, how many it was for, the process closing). but = one that stays. Raises without an answer: nothing is closed.
    CoinW taking the cancel (0) means that it stood and is off: one that has fired is answered 9012 (2026-12-28: 9 of 9 that had, the first 0.01 s before its close, in a
    quiet market; 0 for the 10 that had not). So the close goes also when no list can be read after it. True = they are off by that alone."""
    by = _this_process()
    if waits := [c for s in [*(doc.get("owed") or []), *(doc.get("stops") or [])] if (c := s.get("closing") or _less(s))]:   # since an earlier close: this one's to put back now
        for c in waits:
            c["by"] = by
            c.pop("none_sent", None)
        _save(TPSL_DIR, pid, doc)
    mine = [] if _left(doc) else [s for s in _own(env, pid, doc)[0] if s["kind"] == BOOK and s["id"] != but]
    if not mine:
        return False
    if _mark_off(env, vsym, pid, doc, mine) is False:
        raise _not_there_now(vsym, doc.get("direction"), {pid})
    off, at = set(), int(time.time() * 1000)
    for s in mine:
        for wait in (1, 2, None):
            try:
                _send_stop_cancel(env, vsym, s["id"])
                off.add(s["id"])
                for r in (s, _owed_to(doc, s)):   # also where it is to become another one
                    if r:
                        r["closing"] = {"at": at, "size": size, "n": s["n"], "by": by}
                break
            except (_SendUnknown, CoinwError) as e:
                if getattr(e, "code", None) == acct.NOT_FOUND:
                    s.pop("off", None)
                    doc["stops"] = [x for x in doc["stops"] if x["id"] != s["id"]]
                    doc["gone"] = [*(doc.get("gone") or []), _as_gone(s)]
                    guard.audit("coinw_stop_not_there", instrument=vsym, position_id=pid, order_id=s["id"], contracts=s["n"])
                    break
                if wait is None:
                    _save(TPSL_DIR, pid, doc)
                    raise CoinwError(f"coinw {vsym}: whether SL/TP {s['id']} has fired is not known, CoinW did not answer its cancel ({e}) — "
                                     f"nothing closed, tried again") from e
                time.sleep(wait)
    _save(TPSL_DIR, pid, doc)
    for wait in (0.5, 1, 2):
        if not off:
            return False
        time.sleep(wait)
        try:
            if not off & {s["id"] for s in _own(env, pid, doc)[0]}:
                return False
        except Exception as e:   # not the end of it: put back and taken off again it would be every round
            unread = e
        else:
            unread = None
    if unread:
        logging.warning(f"coinw {vsym}: CoinW took the cancel of SL/TP {', '.join(sorted(off))}, its list is not read after it ({unread})")
    return unread is not None


def _smaller_for_close(env, vsym, pid, doc, n, size):
    """A close beside the user's contracts is about to leave and Blave keeps `n` after it: its stop is made one of no more than that first, by its
    own id, and stands all along; whichever of the two closes first, both together take no more than Blave has. False = it is not at that size and
    still listed: it has to come off (_off_for_close). Raises when the list cannot be read: nothing is closed. Until the book says that close is
    done it is owed at what it was (`less`: as `closing` of _off_for_close, on record before the change is sent; put_back_unclosed), and at a new
    price it is still to get. One that an earlier close made smaller is owed at what it was before that. `stays`: no more than Blave keeps, so nothing
    but its price or the user takes it off (_restore_stops).
    Of more than one the last placed stays, as in _one_each."""
    mine = sorted((s for s in _own(env, pid, doc)[0] if s["kind"] == BOOK and not s.get("drop")), key=lambda s: s.get("at", 0))
    if not mine or doc.get("sent") or _guesses(doc) or mine[-1].get("off"):
        return False
    s, owed = mine[-1], list(doc.get("owed") or [])
    less = {**(_less(s) or {"at": int(time.time() * 1000), "size": size, "n": s["n"]}), "by": _this_process()}
    less.pop("none_sent", None)

    def alone():
        s["stays"] = True
        for o in mine[:-1]:
            o["drop"] = True
        _off_for_close(env, vsym, pid, doc, size, but=s["id"])
        return True
    if s["n"] <= n:
        return alone()
    _changing.add(s["id"])
    try:
        if not _change_in_place(env, vsym, pid, doc, s, {"kind": BOOK, "n": n, "sl": s["sl"], "tp": s["tp"]}, less):
            return False
    except ProtectionFailed as e:
        if any(x["id"] == s["id"] for x in doc.get("stops") or []):
            raise CoinwError(f"coinw {vsym}: nothing closed, tried again ({e})") from e
        for g in doc["gone"]:   # fired, or the user took it off: as when its cancel finds nothing (_off_for_close)
            if g["id"] == s["id"]:
                g.pop("left", None)
        doc["owed"] = owed
        _save(TPSL_DIR, pid, doc)
        return False   # any other comes off
    finally:
        _changing.discard(s["id"])
    due = next((o for o in owed if o["id"] == s["id"]), s)
    _behind(pid, doc, s, {k: due[k] for k in ("kind", "sl", "tp")} | {"n": less["n"]}, "")
    guard.audit("coinw_stop_smaller", instrument=vsym, position_id=pid, order_id=s["id"], contracts=n)
    return alone()


def _hold_unsaid(doc, now):
    """An exit is due beside the user's contracts: what CoinW's lists say nothing of joins doc["gone"], where the exit asks (stop_unknown).
    The one sent and never listed is there under an id of its own (`send`: when it was sent) and stays doc["sent"] too. Not one sent again
    since: that it never came is known by more than the list (_never_came), or one like it stands. Nor one that went UNSAID_HOLDS_S ago or longer
    and by what CoinW says now did not fire (`clean`), the price not having been near it since it was last listed (_never_near): it is still looked for (_settle_gone). One that was never listed may stand all the same: asked, however long ago."""
    known = [s for s in doc.get("quiet") or [] if s.get("clean") and not _unsaid(s, now) and (not _unsaid(s) or _never_near(doc, s, now))]
    doc["gone"] = [*(doc.get("gone") or []), *(s for s in doc.pop("quiet", []) if s not in known)]
    if known:
        doc["quiet"] = known
    for s in doc["gone"]:
        if _unsaid(s):
            s["held"] = True   # till its end is known, not till it is quiet
    late = doc.get("sent") or {}
    if late.get("kind") != BOOK or _left(doc) or late.get("answered") or any("odd" in s or s.get("send") for s in doc["gone"]):
        return
    one = {**{k: late[k] for k in ("kind", "n", "sl", "tp", "at", "closed") if k in late}, "id": f"send{late['at']}", "send": late["at"], "gone_at": late["at"] / 1000}
    doc["gone"].append(one)


def _took_yours(vsym, s, n, theirs):
    return {"price": "/".join(_figure(p) for p in (s.get("sl"), s.get("tp")) if p), "stop_qty": _figure(_coin(vsym, n), vsym),
            "qty": _figure(_coin(vsym, theirs), vsym), "kind": "both" if s.get("sl") and s.get("tp") else "tp" if s.get("tp") else "sl"}


def _fired_on(pid, rows):
    return sum(r["n"] for r in rows if str(r.get("stop")).split(".")[0] == pid)


def _ended_left(pid, doc, rows):
    """Contracts of Blave's that went with a position that is over, and that nothing accounts for yet."""
    e = doc["ended"]
    return max(0, e["n"] - (_fired_on(pid, rows) - e["fired"]))


def _is_there(doc):
    """The position is listed: a read without it was wrong, and what that began ends here. True = something had begun."""
    began = [doc.pop(k, None) for k in ("ended", "away")]
    back = [s for s in doc.get("gone") or [] if s["id"] == "sent" and not s.get("asked") and not doc.get("sent")][:1]
    for s in back:
        doc["gone"].remove(s)
        doc["sent"] = {k: v for k, v in s.items() if k not in ("id", "gone_at")}
    return any(began) or bool(back)


def _not_over(live):
    """A position listed again was never over (its id does not come back): what _went_with_it wrote down for it is taken
    back, and its stops are known about as before. live: ids of positions."""
    for name in _names(FIRED_DIR):
        ids = {f"over{pid}" for pid in live}
        if not any(str(r["id"]) in ids for r in _load(FIRED_DIR, name).get("rows") or []):
            continue
        with _locked(TPSL_DIR):
            rows = _load(FIRED_DIR, name).get("rows") or []
            for r in [r for r in rows if str(r["id"]) in ids]:
                rows.remove(r)
                pid, doc = str(r["id"])[4:], r["doc"]
                _is_there(doc)
                if not _load(TPSL_DIR, pid):
                    _save(TPSL_DIR, pid, doc)
                logging.warning(f"coinw {name}: position {pid} is listed again — not over after all, {r['n']} contracts of Blave's are there")
                guard.audit("coinw_position_back", instrument=name.rsplit("-", 1)[0], position_id=pid, contracts=r["n"])
            _save(FIRED_DIR, name, {"rows": rows} if rows else None)


def _put_away(pid, doc, stops):
    """The position reads as over and its stops are about to be taken off: kept, should it be listed again (_take_back).
    One that Blave's own close ended is over. So is the one it sent and never recognised (doc["sent"]): it may still stand."""
    sent = doc.get("sent") or next((s for s in doc.get("gone") or [] if s["id"] == "sent" and not s.get("asked")), None)
    if doc.get("over") or not (stops or sent):
        return
    was = _load(AWAY_DIR, pid)
    ids = {s["id"] for s in stops}
    if sent:
        was["sent"] = {k: v for k, v in sent.items() if k not in ("id", "gone_at")}
    _save(AWAY_DIR, pid, {**was, **{k: doc[k] for k in ("instrument", "direction", "missing_told", "lost", "alike_told") if doc.get(k)}, "at": time.time(),
                          "stops": [*(s for s in was.get("stops") or [] if s["id"] not in ids), *stops]})


def _take_back(env, live):
    """A position listed again: what _put_away kept of it is owed (_put_back_owed; told when it cannot be put back). Not
    one that has fired; one that may have (as much has closed since it was placed) waits UNKNOWN_MIN_AGE_S for its row.
    The one never recognised is in doubt again, as it was.
    live: {id: row} of positions."""
    for pid in _names(AWAY_DIR):
        if pid not in live:
            continue
        try:
            with _locked(TPSL_DIR):
                was, doc = _load(AWAY_DIR, pid), _load(TPSL_DIR, pid)
                vsym, now, closed = was["instrument"], time.time(), _closed(live[pid])
                rows = _load(FIRED_DIR, _fired_name(vsym, was.get("direction"))).get("rows") or []
                if sent := was.pop("sent", None):
                    if not doc.get("sent") and not any(g["id"] == "sent" for g in doc.get("gone") or []) and not any(
                            r["stop"] == f"{pid}.sent" and r["at"] >= sent["at"] for r in rows):
                        doc = {**{k: was[k] for k in ("instrument", "direction", "lost") if k in was}, "stops": [], "gone": [], **doc, "sent": sent}
                        _save(TPSL_DIR, pid, doc)
                    _save(AWAY_DIR, pid, was if was["stops"] else None)
                try:
                    events = _stop_events(env, vsym)[0]
                except Exception:
                    if now - was["at"] < UNKNOWN_MIN_AGE_S:
                        raise
                    events = []   # not without a stop for as long as that
                used = _fired_ids(vsym, was.get("direction"))
                known = {f"{pid}.{s['id']}" for s in doc.get("owed") or []} | {str(r["stop"]) for r in rows}
                back, wait, gone = [], [], doc.get("gone") or []
                for s in was["stops"]:
                    if f"{pid}.{s['id']}" in known:
                        continue
                    if _hits(events, pid, s, used):   # it fired: _settle_gone writes it down
                        gone = [*(g for g in gone if g["id"] != s["id"]), {**s, "gone_at": now}]
                    elif now - was["at"] < UNKNOWN_MIN_AGE_S and (None in (closed, s.get("closed")) or closed - s["closed"] >= s["n"]):
                        wait.append(s)
                    else:   # taken off by Blave, not fired
                        gone = [g for g in gone if g["id"] != s["id"]]
                        back.append({"since": now, **s})
                if back or gone != (doc.get("gone") or []):
                    _save(TPSL_DIR, pid, {**{k: v for k, v in was.items() if k not in ("stops", "at")}, **doc, "gone": gone,
                                          "owed": [*(doc.get("owed") or []), *back]})
                if back:
                    logging.warning(f"coinw {vsym}: position {pid} is listed again — {len(back)} SL/TP to be put back")
                    guard.audit("coinw_stops_owed", instrument=vsym, position_id=pid, stops=len(back))
                _save(AWAY_DIR, pid, {**was, "stops": wait} if wait else None)
        except Exception as e:
            logging.error(f"coinw: position {pid} is listed again and its SL/TP are not put back ({e})")


def _forget_away(vsym, direction, kinds):
    """Taken off, or replaced, on purpose: not to be put back."""
    for pid in _names(AWAY_DIR):
        was = _load(AWAY_DIR, pid)
        if was.get("instrument") == vsym and direction in (None, was.get("direction")):
            stops = [s for s in was["stops"] if s["kind"] not in kinds]
            _save(AWAY_DIR, pid, {**was, "stops": stops} if stops or was.get("sent") else None)


def _went_with_it(pid, doc, over, rows, by_hand, whole=False):
    """The position has been over for UNKNOWN_MIN_AGE_S and `over` stops of it never showed what became of them. Blave's
    part cannot be there any more, whatever closed it: written down as closed by them, or the book has contracts of the
    user's next position to sell. by_hand: contracts its rows say the user closed, None = something else closed too, or
    no row says. whole: its rows are all there. False = not to be said now."""
    from lib import venue_wiring
    vsym, side, at = doc["instrument"], doc.get("direction"), doc["ended"]["at"]
    left = _blaves_left(vsym, side, pid)
    if left is None:
        return False
    n = min(left, _ended_left(pid, doc, rows))
    if n > 0 and any(s["kind"] == BOOK for s in over) and venue_wiring._book_since(f"{vsym}USDT", side) <= at:
        rows.append({"id": f"over{pid}", "n": n, "at": int(at * 1000), "kind": BOOK, "stop": f"{pid}.over",
                     "also": [] if (by_hand or 0) >= n else [s["id"] for s in over], "tell": left - n,
                     **({"hand": True} if whole and doc["ended"].get("paused") and (by_hand or 0) >= n == left else {}),
                     "doc": {**doc, "gone": [dict(s) for s in doc["gone"]]}})
        guard.audit("coinw_position_over", instrument=vsym, direction=side, position_id=pid, contracts=n)
    return True


def _tell_went(env):
    """The owner's one line about it, and about what a stop closed of theirs, or left of Blave's (_mark_yours): until it is
    written down, tried again every round."""
    for name in _names(FIRED_DIR):
        if not any(k in r for k in ("tell", "yours", "short") for r in _load(FIRED_DIR, name).get("rows") or []):
            continue
        with _locked(TPSL_DIR):
            rows = _load(FIRED_DIR, name).get("rows") or []
            for r in rows:
                if "tell" in r:
                    from lib import portfolio, venue_wiring
                    vsym, side = name.rsplit("-", 1)
                    if portfolio.tell_book_short(f"{vsym}USDT", venue_wiring.detect_venue(venue_wiring.read_env()) or "coinw",
                                                 side, _coin(vsym, r["n"]), _coin(vsym, r["tell"]) if r["tell"] else 0.0):
                        r.pop("tell")
                if "yours" in r and _tell(f"{name.rsplit('-', 1)[0]}USDT", name.rsplit("-", 1)[1], "took_yours", stop=r["yours"]):
                    r.pop("yours")
                if "short" in r:
                    vsym, side = name.rsplit("-", 1)
                    n = _left_bare(env, vsym, side, str(r["stop"]).split(".")[0])
                    if n is not None:
                        stop = {**r["short"], "qty": _figure(_coin(vsym, n), vsym), "contracts": n}
                        if not n or _tell(f"{vsym}USDT", side, "stop_short", stop=stop, change="fired"):
                            r.pop("short")
            _save(FIRED_DIR, name, {"rows": rows})


def _fired_unread(env, vsym, pid, late, lost, rows):
    """Did the one Blave sent and never recognised fire: its size at least is gone (`lost`), not closed by the user's
    hand, and either one order CoinW does not call manual closed exactly that much, or the user said a stop closed some.
    None = that much is gone and no row says by what: they come late (UNKNOWN_MIN_AGE_S)."""
    base, own = late["base"], {str(c.get("order_id")) for c in (_load(CLOSES_DIR, pid).get("closes") or {}).values()}
    own |= {str(r["id"]) for r in rows}
    by_hand, others = 0, {}
    for r in _closing(_position_events(env, vsym)[0], pid):
        oid, by = str(r.get("orderId")), str(r.get("liquidateBy") or "").lower()
        if _ms(r) < base["at"] or oid in own:
            continue
        try:
            n = _filled(r)
        except CoinwError:   # a row without its count: it may be all of it
            return None
        if by == "manual":
            by_hand += n
        elif by:
            others[oid] = others.get(oid, 0) + n
    if lost - by_hand < late["n"]:
        return False
    said = any(r["at"] >= base["at"] and str(r.get("stop")).split(".")[0] == pid and str(r["id"]).startswith("user ") for r in rows)
    return True if said or late["n"] in others.values() else None


def _any_left(doc):
    return any(doc.get(k) for k in ("stops", "owed", "sent", "lost", "gone", "lately", "quiet", "theirs", "unlisted"))


def book_is_flat(env, symbol, direction):
    """Every round while Blave holds nothing on that side: what closes there from now on is no part of what its book holds
    next. One Blave sent and never recognised is let go once it is known to have fired (_fired_unread): it would keep the
    next stop from being placed. In doubt it stays, and the user is asked to look (protect_missing)."""
    vsym, took = venue_symbol(symbol), False
    if any((d := _load(TPSL_DIR, pid)).get("instrument") == vsym and d.get("direction") == direction and any(g["kind"] == BOOK and not g.get("asked") for g in d.get("gone") or [])
           for pid in _names(TPSL_DIR)):   # it closed the user's, if it fired: they are to hear of it, paused or not
        stopped_out(env, symbol, direction, time.time() - KEEP_S)
        _tell_went(env)
    with _locked(TPSL_DIR):
        docs = {pid: d for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym
                and d.get("direction") == direction and not d.get("over") and _late(d).get("kind") == BOOK}
        legs = {str(r["id"]): r for r in _legs(env, vsym, direction)} if docs else {}
        for pid, doc in docs.items():
            leg, late, now = legs.get(pid), _late(doc), time.time()
            if not leg:
                continue
            rows = _load(FIRED_DIR, _fired_name(vsym, direction)).get("rows") or []
            if late.get("base"):
                lost = _went(pid, late["base"], leg, rows) - late.get("settled", 0) + sum(x["n"] for x in doc.get("said") or [])
                fired = lost >= late["n"] and _fired_unread(env, vsym, pid, late, lost, rows)
                if fired:
                    _forget_late(doc)
                    if not any(str(r["id"]).startswith("user ") and str(r.get("stop")).split(".")[0] == pid and r["at"] >= late["base"]["at"] for r in rows):
                        # Blave holds nothing there, and what its known stops closed is not in `lost` (_went). n=0: no part of any book
                        took = {"id": f"let{pid}.{late['at']}", "n": 0, "at": int(now * 1000), "kind": "let", "stop": f"{pid}.let",
                                "yours": _took_yours(vsym, late, late["n"], late["n"])}
                        rows = [*(r for r in rows if r["id"] != took["id"]), took]
                        _save(FIRED_DIR, _fired_name(vsym, direction), {"rows": rows})
                    guard.audit("coinw_stop_let_go", instrument=vsym, direction=direction, position_id=pid, contracts=late["n"])
                elif fired is None and now - late.setdefault("lost_since", now) < UNKNOWN_MIN_AGE_S:
                    _save(TPSL_DIR, pid, doc)
                    continue
            if late := _late(doc):
                _rebase(pid, late, leg, int(now * 1000), rows)
                late.pop("lost_since", None)
            doc.pop("said", None)
            doc["gone"] = [{k: v for k, v in s.items() if k not in ("odd", "within", "less")}
                           for s in doc.get("gone") or [] if not s.get("apart")]
            _save(TPSL_DIR, pid, doc if _any_left(doc) else None)
    if took:
        _tell_went(env)


def fires_unwritten(env, symbol, direction, since):
    """CoinW says a stop closed something of a position Blave has stops on, on that side since `since` (epoch), and that is not in coinw_fired. Writes nothing;
    raises when it cannot be read."""
    vsym = venue_symbol(symbol)
    pids = {pid for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym and d.get("direction") == direction}
    if not pids:
        return False
    known, events = _fired_ids(vsym, direction), _position_events(env, vsym)[0]
    return any(_by_stop(r) and _ms(r) >= since * 1000 and str(r.get("orderId")) not in known for pid in pids for r in _closing(events, pid))


def taken_by_hand(symbol, direction, qty, since):
    """lib/portfolio took `qty` coin off the book as closed by the user's hand after `since` (epoch): an exit is not to ask
    about it again. Which of several positions it went from is not known, or it may have gone before `base`: then it asks."""
    vsym = venue_symbol(symbol)
    try:
        with _locked(TPSL_DIR):
            of = [(pid, d) for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym
                  and d.get("direction") == direction and _late(d).get("base") and not d.get("over")]
            if len(of) == 1 and _late(of[0][1])["base"]["at"] <= since * 1000:
                pid, doc = of[0]
                n = int(_contracts(vsym, qty))
                _late(doc)["taken"] = _late(doc).get("taken", 0) + n
                _late(doc)["takes"] = [*(_late(doc).get("takes") or []), [int(time.time() * 1000), n]]
                _save(TPSL_DIR, pid, doc)
    except Exception as e:
        logging.warning(f"coinw {vsym}: what was closed by hand not noted ({type(e).__name__}: {e}) — the next exit may ask about it")


def _unlisted_waits(pid, ended, events, now):
    """The position is not listed, but more was opened on it than has closed: that may be the read. As if it were over after portfolio._UNLISTED_S on end; a read of the
    positions that failed in between begins that time anew (portfolio.note_read_failed)."""
    from lib import portfolio
    try:
        rows = [r for r in events if str(r.get("openId")) == str(pid)]
        still = sum(_filled(r) if str(r.get("status")).lower() == "open" else -_filled(r) for r in rows) > 0
    except CoinwError:   # a row without its count
        still = True
    return still and now - max(ended["at"], portfolio.read_failed_at()) < portfolio._UNLISTED_S


def _settle_gone(env, pid, doc, leg, now, waiting=None, others=False):
    """What became of the stops that are not listed any more. Fired (as many closing rows of that size as stops):
    written to coinw_fired. Taken off by hand: every contract the position closed since is on a listed row that a known stop or a
    hand made (for one they were asked to take off: _taken_off), read twice.
    The rest stays in doc["gone"]. leg = the position now, None = it is over: doc["ended"] (_went_with_it). waiting (an exit is due) = the parked orders'
    ids: _unaccounted is looked at too. others: the list shows another position on that side, so it does read (_unlisted_waits)."""
    if leg:
        _is_there(doc)
    vsym, side = doc["instrument"], doc.get("direction")
    sent = doc.get("sent")
    events, whole = _stop_events(env, vsym)
    closing, left = _closing(events, pid), []
    book = _load(FIRED_DIR, _fired_name(vsym, side))
    rows, used, owns = list(book.get("rows") or []), _fired_ids(vsym, side), []

    def fired(stop, oid, at):
        n = sum(_filled(r) for r in closing if str(r.get("orderId")) == oid)   # not stop["n"] when it was being changed
        fast = {"fast": stop["fast"]} if stop.get("fast") else {}
        rows.append({"id": oid, "n": n, "at": at + stop.get("fast", 0), **fast, "kind": stop["kind"], "stop": f"{pid}.{stop.get('id') or 'sent'}",
                     **({"past": stop["past"]} if stop.get("past") else {}), **({"like": _like(stop)} if stop["kind"] == FIXED else {})})
        used.add(oid)
        owns.append(stop)
        if stop.get("id") in (doc.get("unlisted") or {}):
            _known_off(doc, stop["id"])
        guard.audit("coinw_stop_fired", instrument=vsym, direction=side, position_id=pid, contracts=n, order_id=oid)
    covers = lambda at: whole or min(map(_ms, events), default=now * 1000) < at - 5000   # noqa: E731
    over = []
    if not leg and "ended" not in doc and (n := _blaves_left(vsym, side, pid)) is not None:
        doc["ended"] = {"at": now, "n": n, "fired": _fired_on(pid, rows), **({"paused": True} if guard.halted() else {})}
    ended = doc.get("ended")
    aged = bool(ended) and (now - ended["at"] >= UNKNOWN_MIN_AGE_S and (others or not _unlisted_waits(pid, ended, events, now)) or bool(doc.get("over")) and ended["n"] < 1)
    groups = {}
    beside = bool(leg) and _beside(vsym, side, pid, leg)

    def clean(s):
        """What closed since it was placed is all listed and adds up to the position's own count, and none of it is a stop's that is not known."""
        took = {sum(_filled(r) for r in closing if _ms(r) >= s.get("at", 0) + d) for d in (-5000, 0, 5000)}
        return bool(JUDGE_NOT_FILLED and covers(s.get("at", 0)) and None not in (s.get("closed"), _closed(leg))
                    and _closed(leg) - s["closed"] in took and all(str(r.get("orderId")) in used or str(r.get("liquidateBy")).lower() == "manual"
                                                                   for r in closing if _ms(r) >= s.get("at", 0) - 5000))
    for s in doc.get("quiet") or []:
        if hits := _late_hits(events, pid, s, used, aged):
            fired(s, *next(iter(hits.items())))
            s["done"] = True
        elif beside:
            s["clean"] = clean(s)
    if doc.get("quiet"):
        doc["quiet"] = [s for s in doc["quiet"] if beside and not s.pop("done", None) and _unsaid(s)]
    for s in doc.get("gone") or []:
        if s.get("send"):   # listed after all, fired, or known not to have come: looked at as that one
            if beside and sent and s["send"] == sent["at"] and _unsaid(s):
                left.append(s)
            continue
        # one the user was asked to change is at what they were told, as well
        asked = (sent or {}).get("asked") or [] if s.get("left") else []
        said = {} if s.get("apart") else _hits(events, pid, {**s, "sizes": [*(s.get("sizes") or []), *asked]}, used, named=True)
        if s.get("apart") and leg:
            left.append(s)   # the user's to say
        elif said:
            fired(s, *next(iter(said.items())))
        elif leg and s.get("off") and _not_fired(env, vsym, pid, s, events, rows):
            guard.audit("coinw_stop_was_taken_off", instrument=vsym, position_id=pid, order_id=s["id"], contracts=s["n"])
            _lately(doc, [s])
        else:
            groups.setdefault((s["n"], bool(s.get("apart"))), []).append(s)
    for group in groups.values():
        first = min(group, key=lambda s: s.get("at", 0))
        hits = {} if first.get("apart") else _hits(events, pid, first, used, ended=aged)
        for _ in [r for r in rows if r.get("size") == first["n"] and r["at"] >= first.get("at", 0)]:
            if hits:   # one the user has already answered for
                hits.pop(min(hits, key=hits.get))
        if len(hits) >= len(group):
            for s, (oid, at) in zip(group, sorted(hits.items(), key=lambda x: x[1])):
                fired(s, oid, at)
            continue
        for s in group:
            if hits:
                left.append(s)   # some of these fired: not known which
            elif leg is None:
                (over if aged else left).append(s)   # its last rows may still be on their way
            else:
                if not (s.get("left") and _taken_off(pid, s, leg, closing, covers,
                                                       used | set(_since_sent(_hits(events, pid, sent, used), sent, leg, closing) if sent else ()))
                        or clean(s)):
                    s.pop("quiet_since", None)
                    left.append(s)
                elif not _twice(s, "quiet_since", now) or _list_waits(doc, s) or beside and (s.get("asked") or s.get("held")) and (_unsaid(s, now) or _unsaid(s) and not _never_near(doc, s, now)):
                    left.append(s)
                elif not s.get("off"):
                    _note_bare(doc, s, "cancelled", s["n"], s.get("gone_at"))
                    if beside and _unsaid(s):
                        doc["quiet"] = [*(doc.get("quiet") or []), {**s, "clean": True}]
    for s in list(doc.get("lately") or []):
        hits = _late_hits(events, pid, s, used, aged)
        if hits:
            fired(s, *next(iter(hits.items())))
        if hits or now - s["gone_at"] >= LATE_ROWS_S:
            doc["lately"].remove(s)
    if sent:
        hits = _since_sent(_hits(events, pid, sent, used, ended=aged), sent, leg, closing)
        if hits:   # never recognised in the list, and it fired
            fired(sent, *next(iter(hits.items())))
            _no_doubt(doc)
    for s in list(doc.get("lost") or []):   # only a row that names its stop: Blave's others are the same price and size
        others = {*s["before"], *(o["id"] for k in ("stops", "gone", "lately") for o in doc.get(k) or []), *(str(r.get("stop")).split(".")[-1] for r in rows)}
        hits = _hits([r for r in events if r.get("made_by")], pid, {**s, "before": others}, used, ended=aged)
        hits = _since_sent(hits, s, leg, closing)
        if hits:
            fired({**{k: v for k, v in s.items() if k != "id"}, "again": True}, *next(iter(hits.items())))   # it was sent again since
            doc["lost"].remove(s)
    left = [s for s in left if not s.get("send") or doc.get("sent")]
    for row, stop in zip(rows[len(book.get("rows") or []):], owns):
        _counted_already(doc, left, row, stop.get("odd", 0))
    if owns:
        _mark_yours(vsym, side, pid, list(zip(rows[len(book.get("rows") or []):], owns)))
    own = {str(r.get("order_id")) for r in (_load(CLOSES_DIR, pid).get("closes") or {}).values()} | used if over else ()
    others = [r for r in closing if str(r.get("orderId")) not in own] if over else []
    try:
        by_hand = sum(map(_filled, others)) if all(str(r.get("liquidateBy")).lower() == "manual" for r in others) else None
    except CoinwError:   # a row without its count
        by_hand = None
    try:   # one that is missing may be the stop's: what closed has to be all that was ever opened
        opened = sum(_filled(r) for r in events if str(r.get("status")).lower() == "open" and str(r.get("openId")) == str(pid)) if by_hand and JUDGE_NOT_FILLED else 0
        all_there = bool(opened) and opened == sum(map(_filled, closing))
    except CoinwError:
        all_there = False
    if over and not _went_with_it(pid, doc, over, rows, by_hand, all_there):
        left += over
    if len(rows) > len(book.get("rows") or []):
        _save(FIRED_DIR, _fired_name(vsym, side), {"rows": rows})
    doc["gone"] = left
    if waiting is not None and leg and _late(doc):
        _unaccounted(pid, doc, leg, closing, rows, waiting)


def _prices(sl, tp):
    return {**({"stopLossPrice": float(sl)} if sl else {}), **({"stopProfitPrice": float(tp)} if tp else {})}


def _kept(vsym, pid, s, c, n, leg, sid=None):
    """The stop `s` a close took off, or made smaller (`c`: `closing` or `less`; sid: that one, still standing), goes on again while trading is paused too
    (guard.kept_stop), as Wei decided on 2026-12-28: when what Blave's closes took since is known for certain, the position is still listed (`leg`), at the prices it had
    and for what is left of it. Known = each one sent since was refused, never left, or has its fill; none sent = the close that took it off
    said so when it was over (`none_sent`, _over_here). A process that died in between, a close whose end is not known: refused by the guard like any stop, owed, and
    its owner is told."""
    since = [r for r in (_load(CLOSES_DIR, pid).get("closes") or {}).values() if r["sent_ms"] >= c["at"]]
    known = all(r.get("state") in ("refused", "done") for r in since) if since else c.get("none_sent")
    took = _took_since(pid, c["at"])
    if not (known and leg and (n <= c["n"] - took if took else n == c["n"]) and n <= _pieces(leg)):
        n = 0
    return guard.kept_stop(f"{vsym}USDT", n, c["n"], {"id": int(sid or pid), "closePiece": n, "stopLossPrice": None, "stopProfitPrice": None, **_prices(s["sl"], s["tp"])},
                           "order_coinw")


def _no_more_than_left(vsym, side, pid, s, n, took):
    """`n`, once Blave's closes took a part: no more than it has left (the stop may have been for more)."""
    left = _book_left(vsym, side, pid, int(time.time() * 1000)) if took and s["kind"] == BOOK else None
    return n if left is None else min(n, left)


def _over_here(pid, doc):
    """This process's close is over: on record when it sent none, for whoever looks later (_kept)."""
    by = _this_process()
    if by.endswith(":"):   # when this one began cannot be read: another one may have had its number
        return
    sent = [r["sent_ms"] for r in (_load(CLOSES_DIR, pid).get("closes") or {}).values()]
    new = [c for s in [*(doc.get("owed") or []), *(doc.get("stops") or [])] if (c := s.get("closing") or _less(s)) and c.get("by") == by and not c.get("none_sent")
           and not any(at >= c["at"] for at in sent)]
    for c in new:
        c["none_sent"] = True
    if new:
        _save(TPSL_DIR, pid, doc)


NEAR_STOP = 0.02      # trades and the mark price were 0.05% apart at most (35 quiet minutes; a wild market is not measured)
UNLISTED_LOOKED_S = 3600   # how long each round looks whether one that the empty list says is off is listed again. Its id is known for as long as the position is there: an exit, or another in its place, cancels it by that
SEEN_LATE_S = 300     # CoinW's list of stops may show one this long after it fired: not measured, a guess on the side of asking (Wei's rule of 2026-12-28: asked where it cannot be told)
BARS_MOST = 500       # of one reply
BARS_SEEN_S = 5       # a trade is in its 1-minute bar by then, and a new bar is listed: 3 s at most, measured over the same minutes
LISTED_BY_S = 30      # what a stop closed shows in the position by then: within 1.0 s, 48 of 48 closes on 2026-12-28, all in a quiet market: how late in a fast one is not known
CLOSE_RUNS_S = 900    # a close that long under way in another process: the owner of what it left without a stop is told all the same


def _closed_elsewhere(s):
    """The close `s` was taken off, or made smaller, for is still another process's to send (a close-all, manager/close_symbol). When that one
    began cannot be read: taken to be running for CLOSE_RUNS_S."""
    c = s.get("closing") or _less(s) or {}
    by = str(c.get("by") or "")
    pid, _, stamp = by.partition(":")
    if not pid or pid == str(os.getpid()) or guard._process_gone(by):
        return False
    return bool(stamp) and guard._proc_started(int(pid)) == stamp or time.time() * 1000 - c["at"] <= CLOSE_RUNS_S * 1000


def still_closing(pid):
    """A stop of this position was taken off, or made smaller, for a close that is not over, in another process. No network."""
    doc = _load(TPSL_DIR, pid)
    return any(_closed_elsewhere(s) for s in [*(doc.get("owed") or []), *(doc.get("stops") or [])])


def _took_since(pid, at):
    """Contracts Blave's own closes of a position took, or may have, since `at` (ms)."""
    return sum(int(r.get("filled") or 0) if r.get("state") == "done" else r["n"] for r in (_load(CLOSES_DIR, pid).get("closes") or {}).values()
               if r.get("state") != "refused" and r["sent_ms"] >= at)


def _far_from(vsym, side, s, at):
    """No trade came near a price it triggers at, or beyond it, from UNKNOWN_MIN_AGE_S before its cancel (`at`, ms) until now, by every
    1-minute bar of that time. They are of trades: CoinW has no past mark prices. False = one came near, which does not say that it fired,
    or a bar is missing, or they cannot be read."""
    time.sleep(max(0.0, min(BARS_SEEN_S, at / 1000 + BARS_SEEN_S - time.time())))
    return _none_near(vsym, side, [s], at / 1000 - UNKNOWN_MIN_AGE_S, time.time())


def _none_near(vsym, side, stops, begin, end):
    """_far_from's reading, `begin` to `end` (epoch), for each of `stops`. Past BARS_MOST minutes: by the hour."""
    try:
        ahead = acct.clock_ahead()
        code, each = (0, 60) if end - begin < (BARS_MOST - 2) * 60 else (3, 3600)
        spans = range(int(begin + ahead) // each, int(end + ahead) // each + 1)
        rows = acct._public("/v1/perpumPublic/klines", {"currencyCode": vsym, "granularity": code, "klineType": 0, "limit": min(BARS_MOST, int(time.time() + ahead) // each + 1 - spans[0])})
        bars = {int(r[0]) // (each * 1000): [float(p) for p in r[1:5]] for r in rows}   # [ms, open, high, low, close, volume]
        low, high = min(min(bars[m]) for m in spans), max(max(bars[m]) for m in spans)
    except Exception as e:
        logging.warning(f"coinw {vsym}: past prices not read ({type(e).__name__}: {e})")
        return False
    ends = [(s.get("sl"), s.get("tp")) if side == "long" else (s.get("tp"), s.get("sl")) for s in stops]
    return all((not under or low >= float(under) * (1 + NEAR_STOP)) and (not over or high <= float(over) * (1 - NEAR_STOP)) for under, over in ends)


def _never_near(doc, s, now):
    """One that is gone, and by CoinW's lists did not fire: nor did a trade come within NEAR_STOP of a price of it since SEEN_LATE_S before it was last listed (or since it
    was placed). What closed, the position's count and the list of stops may all be late, and then they say nothing; the bars are not. Asked only when a close is to leave on the answer. `near`: it stays so."""
    if s.get("near"):
        return False
    far = _none_near(doc["instrument"], doc.get("direction"), [s, s.get("or_at") or {}], max(s.get("at", 0) / 1000, s.get("seen", 0) - SEEN_LATE_S), now - BARS_SEEN_S)
    if not far:
        s["near"] = True   # or not read: for the user to say
    return far


def _may_have_fired_as(env, vsym, pid, doc, s, leg):
    """CoinW took the cancel of an owed one (`closing`) that may have fired just before it, and its position and what closed on it are listed
    seconds later: another one would stand over the user's (`near`: held back for that). Soon after the cancel the prices around it tell, from LISTED_BY_S on what is listed by
    then. True = not known that it did not: later. Raises when that cannot be read."""
    c, side = s["closing"], doc.get("direction")
    if time.time() * 1000 - c["at"] < LISTED_BY_S * 1000:
        if _far_from(vsym, side, {**s, **(s.get("was") or {})}, c["at"]):
            return False
        c["near"] = True   # the record's to save
        return True
    if leg and time.time() * 1000 - c["at"] < UNKNOWN_MIN_AGE_S * 1000 and _pieces(leg) < c["size"] - _took_since(pid, c["at"]):
        return True
    return bool(_hits(_stop_events(env, vsym)[0], pid, {**s, "sizes": [c["n"]]}, _fired_ids(vsym, side)))


def _put_on_again(env, vsym, pid, doc, own, rows, s, n, leg):
    """One a close took off, for `n` and at the price it had; the new price it was waiting for it goes on waiting for."""
    was = {**s, **(s.get("was") or {})}
    with _kept(vsym, pid, was, s.get("closing") or {"at": 0, "n": 0}, n, leg):
        new = _add_stop(env, vsym, pid, doc, own, rows, s["kind"], n, was["sl"], was["tp"])
    doc["owed"] = [o for o in doc.get("owed") or [] if o["id"] != s["id"]]
    if s.get("was"):
        _behind(pid, doc, new, {k: s[k] for k in ("kind", "n", "sl", "tp")} | {"n": n}, "")
    _save(TPSL_DIR, pid, doc)
    guard.audit("coinw_stop_put_back", instrument=vsym, position_id=pid, contracts=n)


def put_back_unclosed(env, symbol=None, direction=None):
    """A close is over that did not take all it was to, or none: a stop taken off for it (_off_for_close) and not standing yet goes on again
    at its price, for its quantity less what Blave closed since, and one made smaller for it (_smaller_for_close) is that size again. Also when the position is not listed just now: it was. While trading is paused: _kept says which. One that
    cannot be, or may have fired (_may_have_fired_as), stays owed (_put_back_owed, tell_missing_stops). None given =
    on every position. Never raises."""
    want = symbol and venue_symbol(symbol)
    for pid in _names(TPSL_DIR):
        try:
            doc = _load(TPSL_DIR, pid)
            vsym, side = doc.get("instrument"), doc.get("direction")
            if doc.get("over") or want and (vsym, side) != (want, direction) or not any(
                    s.get("closing") or _less(s) for s in [*(doc.get("owed") or []), *(doc.get("stops") or [])]):
                continue
            with _locked(TPSL_DIR):
                doc = _load(TPSL_DIR, pid)
                _over_here(pid, doc)   # before a read that may fail
                leg = next((r for r in _legs(env, vsym, side) if str(r["id"]) == pid), None)
                own, rows = _own(env, pid, doc)
                for s in [s for s in doc.get("owed") or [] if s.get("closing") and not _closed_elsewhere(s)]:
                    took = _took_since(pid, s["closing"]["at"])
                    n = _no_more_than_left(vsym, side, pid, s, min(min(s["n"], s["closing"]["n"]) - took, _pieces(leg) if leg else s["closing"]["size"]), took)
                    if leg and any(g["id"] == s["id"] for g in doc.get("gone") or []):
                        _settle_gone(env, pid, doc, leg, time.time())
                        _save(TPSL_DIR, pid, doc)
                    if leg and _pieces(leg) < s["closing"]["size"] - took:
                        continue   # something else closed too (the stop itself?): not to stand on what is the user's
                    if n < 1 or doc.get("sent") or any(g["id"] == s["id"] for g in doc.get("gone") or []) or _did_fire(doc, pid, s["id"]) \
                            or _stands(doc, s, own, rows):
                        continue
                    if _may_have_fired_as(env, vsym, pid, doc, s, leg):
                        _save(TPSL_DIR, pid, doc)
                        continue
                    _put_on_again(env, vsym, pid, doc, own, rows, s, n, leg)
                    own, rows = _own(env, pid, doc)
                for s in [s for s in own if _less(s) and not _closed_elsewhere(s)]:
                    if not s.get("less"):   # CoinW has it as it was
                        if time.time() * 1000 - _less(s)["at"] >= UNKNOWN_MIN_AGE_S * 1000:
                            s.pop("to")
                            _save(TPSL_DIR, pid, doc)
                        continue
                    was, took = s["less"], _took_since(pid, s["less"]["at"])
                    n = _no_more_than_left(vsym, side, pid, s, was["n"] - took, took)
                    if leg and _pieces(leg) >= was["size"] - took and n > s["n"] and not doc.get("sent"):
                        _bigger_again(env, vsym, pid, doc, s, n, leg)
        except Exception as e:
            logging.error(f"coinw: a SL/TP of position {pid} taken off or made smaller for a close is not put back yet ({type(e).__name__}: {e})")


def _bigger_again(env, vsym, pid, doc, s, n, leg):
    """One made smaller for a close (_smaller_for_close) that did not take it all: `n` contracts, at the price it stands at. While trading is paused: _kept says when."""
    _changing.add(s["id"])
    due = _owed_to(doc, s) or s
    try:
        with _kept(vsym, pid, s, s["less"], n, leg, s["id"]):
            done = _change_in_place(env, vsym, pid, doc, s, {"kind": s["kind"], "n": n, "sl": s["sl"], "tp": s["tp"]})
        if done:
            if not _alike(s, due):
                _behind(pid, doc, s, {k: due[k] for k in ("kind", "sl", "tp")} | {"n": n}, "")
            guard.audit("coinw_stop_put_back", instrument=vsym, position_id=pid, contracts=n)
            return
    except guard.Halted:
        pass
    finally:
        _changing.discard(s["id"])
    _behind(pid, doc, s, {k: due[k] for k in ("kind", "sl", "tp")} | {"n": n}, "")   # every round, and told


# (contract, side) → its positions when the close under way began: (listed, beside the user's contracts; on record and not listed; when)
_there = {}
THERE_S = 600        # a close that long after is another one
OFF_LISTED_S = 600   # one a close took off and that is listed still is spoken of as gone this long


def stopped_out(env, symbol, direction, since=0, wait=False, closing=False, taking=None):
    """_stopped_out. A close that does not come to leave leaves the stops as they were (put_back_unclosed)."""
    try:
        return _stopped_out(env, symbol, direction, since, wait, closing, taking)
    except Exception:
        if closing:
            put_back_unclosed(env, symbol, direction)
        raise


def _stopped_out(env, symbol, direction, since=0, wait=False, closing=False, taking=None, there=()):
    """(coin, unknown): what Blave's book-sized stops on that side closed since `since` (epoch: when its book last
    began), and those it is not known of whether they fired: [{pid, id, qty, asked}]; asked = parked already.
    wait: a close is due — one the user was asked to take off and that by one reading did not fire gets its second here,
    up to TWO_READS_S later, instead of holding the close. closing: that close leaves as soon as this says how much of it may
    (_off_for_close, _hold_unsaid): the coin due, or True (not known). None comes off when all that is due is in question.
    taking: the coin that close takes when it is not all of Blave's: its stop becomes one for the rest (_smaller_for_close).
    there = positions the read before this one listed: raises when one is not any more."""
    vsym = venue_symbol(symbol)
    if closing:
        _there.pop((vsym, direction), None)
        _wait_settled(symbol, True)   # not off through a settlement the close would wait for
    if went_over(symbol, direction):   # a position written down as over is looked for once more: listed, it is not
        _not_over({str(r["id"]) for r in _legs(env, vsym, direction)})
    unparked, waiting = _unparked(vsym, direction), _waiting(vsym, direction)
    with _locked(TPSL_DIR):
        docs = {pid: d for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym
                and d.get("direction") == direction and not d.get("over")
                and (any(d.get(k) for k in ("stops", "gone", "sent", "lately", "quiet", "lost", "unlisted")) or closing and any(s.get("closing") for s in d.get("owed") or []))}
        legs = {str(r["id"]): r for r in _legs(env, vsym, direction)} if docs else {}
        if lost := {pid for pid in there if pid in docs and pid not in legs}:
            raise _not_there_now(vsym, direction, lost)
        if closing:
            _there[vsym, direction] = set(), set(docs) - set(legs), time.time()

        def look(off):
            """What became of them, written down; off: Blave's come off first. When it is worth asking again, or None."""
            again = None
            for pid, doc in docs.items():
                was, beside = json.dumps(doc, sort_keys=True), closing and pid in legs and _beside(vsym, direction, pid, legs[pid])
                unread = False
                if beside:
                    _there[vsym, direction][0].add(pid)
                    if off and not (rest >= 1 and len(legs) == 1 and _smaller_for_close(env, vsym, pid, doc, rest, _pieces(legs[pid]))):
                        unread = _off_for_close(env, vsym, pid, doc, _pieces(legs[pid]))
                try:
                    _own(env, pid, doc)
                except Exception:
                    if not unread:
                        raise
                if beside:
                    _off_unlisted(env, vsym, pid, doc, {"at": int(time.time() * 1000), "size": _pieces(legs[pid]), "by": _this_process()})
                for s in doc.get("gone") or []:
                    if f"cwstop.{pid}.{s['id']}" in (waiting or ()):
                        s["asked"] = True
                if any(doc.get(k) for k in ("gone", "sent", "lately", "lost", "quiet")):   # a lost one may fire without ever being listed
                    _settle_gone(env, pid, doc, legs.get(pid), time.time(), waiting)
                if beside:
                    _hold_unsaid(doc, time.time())
                    for s in doc["gone"]:
                        if not s.get("asked") and _unsaid(s, time.time()):
                            again = max(again or 0, s["gone_at"] + EVIDENCE_S)
                for s in doc.get("lately") or []:
                    again = max(again or 0, s["gone_at"] + LATE_WAIT_S)
                for s in doc.get("gone") or []:
                    if (pid, s["id"]) in unparked:
                        s.pop("asked", None)   # its park is gone without an answer (stop_answered takes those): asked again
                    if (s.get("left") or _unsaid(s) and not s.get("asked") and not _unsaid(s, time.time())) and s.get("quiet_since"):   # one more read says it
                        again = max(again or 0, s["quiet_since"] + TWO_READS_S)
                if json.dumps(doc, sort_keys=True) != was:
                    _save(TPSL_DIR, pid, doc)
            return again

        rest = 0   # contracts Blave has after the close
        again, kept = look(closing is True), False
        if closing and closing is not True:   # nothing may leave until the user has answered: then they stay on
            asked = _unknown_stops(vsym, direction, since)
            left = round(closing - fired_qty(symbol, direction, since) - sum(s["qty"] for s in asked), 12)
            takes = None if taking is None else _contracts(vsym, taking)   # as _send_close counts them
            rest = _contracts(vsym, max(0.0, left)) - takes if takes is not None else 0
            # one sent and never listed may stand too: beside it another would close more than Blave has
            kept = asked and not any(str(s["id"]).startswith("send") for s in asked) and left < _coin(vsym, 1) * (1 - 1e-6)
            again = again if kept or takes == 0 else look(True)   # 0: under a contract, nothing leaves
        name = _fired_name(vsym, direction)
        rows = _load(FIRED_DIR, name).get("rows") or []
        keep = [r for r in rows if r["at"] >= since * 1000 or time.time() * 1000 - r["at"] < KEEP_S * 1000]
        if len(keep) < len(rows):
            _save(FIRED_DIR, name, {"rows": keep} if keep else None)
    if wait and again and again > time.time() and not (kept and wait == "again"):
        time.sleep(min(TWO_READS_S, max(0.0, again - time.time())) + 0.1)
        there = _there[vsym, direction][0] if closing else ()
        return _stopped_out(env, symbol, direction, since, wait="again" if kept else False, closing=closing if kept else False, taking=taking, there=there)
    unknown = _unknown_stops(vsym, direction, since) if legs else []   # nothing on that side: nothing a close could take
    return fired_qty(symbol, direction, since), unknown


def _unknown_stops(vsym, direction, since):
    """One gone before the book last began has no part in it. `ask`: what the question to the user is made of (stop_unknown)."""
    def ask(doc, s):
        of = [s, *([doc["sent"]] if "odd" in s and doc.get("sent") else [])]   # what closed may be either's
        sl, tp = (any(x.get(k) for x in of) for k in ("sl", "tp"))
        return {"stop_case": "shrunk" if "odd" in s else "gone", "stop_kind": "both" if sl and tp else "tp" if tp else "sl",
                "side": direction, "qty": _figure(_coin(vsym, s.get("odd") or s["n"]), vsym)}
    out, rows = [], _load(FIRED_DIR, _fired_name(vsym, direction)).get("rows") or []
    for pid in _names(TPSL_DIR):
        d = _load(TPSL_DIR, pid)
        if d.get("instrument") != vsym or d.get("direction") != direction:
            continue
        gone = [s for s in d.get("gone") or [] if s["kind"] == BOOK and s.get("gone_at", 0) >= since and (d.get("ended") or not s.get("past"))]
        if gone and d.get("ended"):   # how much is known, so nothing is asked: it is written down shortly
            n = _ended_left(pid, d, rows)
            out += [{"pid": pid, "id": "over", "qty": _coin(vsym, n), "asked": True, "apart": False, "ask": None}] if n else []
            continue
        out += [{"pid": pid, "id": s["id"], "qty": _coin(vsym, s.get("odd") or s["n"]), "asked": bool(s.get("asked")), "gone_at": s.get("gone_at", 0),
                 "apart": bool(s.get("apart")), "ask": ask(d, s)} for s in gone]
    return out


def _closed_by(by):
    """row → had it closed by then: fired_qty's `by`."""
    return lambda r: (str(r["stop"]).split(".")[-1] in by[1] if str(r["id"]).startswith("user ") else _cw(r) <= by[0] * 1000 + 5000)


def took_theirs(symbol, direction, since, by):
    """Coin of the user's its stops have closed there after `by` (fired_qty's). No network."""
    vsym, then = venue_symbol(symbol), _closed_by(by)
    n = sum(r["n"] - r["ours"] for r in _load(FIRED_DIR, _fired_name(vsym, direction)).get("rows") or []
            if r["kind"] == BOOK and "ours" in r and r["at"] >= since * 1000 and not r.get("past") and not then(r))
    return _coin(vsym, n) if n else 0.0


def fired_qty(symbol, direction, since=0, unknown=False, by=None):
    """Coin of Blave's book on that side its stops have closed (`unknown`: or may have). No network. by = (epoch, ids): of the position,
    what had closed by then: an answer is written down later, and is about then when it is about one of `ids`."""
    vsym = venue_symbol(symbol)
    then = _closed_by(by) if by else lambda r: True
    n = sum(r.get("ours", r["n"]) if by is None else r["n"] for r in _load(FIRED_DIR, _fired_name(vsym, direction)).get("rows") or []
            if r["kind"] == BOOK and r["at"] >= since * 1000 and then(r) and not (r.get("past") and (by is None or r["past"] <= by[0])))
    return (_coin(vsym, n) if n else 0.0) + (sum(s["qty"] for s in _unknown_stops(vsym, direction, since)) if unknown else 0.0)


_begun = {}   # (contract, side) → the executions (by when they began) whose first entry has left: _old_stops was through
_old_held = {}    # contract → when an entry held for them looks again
_old_unread = {}  # contract → {symbol, since, asked}: an entry waits because what they did cannot be read
OLD_STOPS_EVERY_S = 10
UNREAD_ASKED_S = 300


def _between_books(vsym, direction):
    """Blave holds nothing on that side, and stops of an earlier position of its are on record there: (one may still stand or be in
    question). None = there are none, or its book has begun: also while an execution's first fills are not in it yet. No
    network."""
    docs = [pid for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym and d.get("direction") == direction
            and not d.get("over") and any(s.get("kind") == BOOK and not s.get("past") for s in [*(d.get("stops") or []), *(d.get("gone") or []), *(d.get("lately") or []), _late(d)])]
    if not docs and not any(r["kind"] == BOOK and not r.get("past") for r in _load(FIRED_DIR, _fired_name(vsym, direction)).get("rows") or []):
        return None
    from lib import venue_wiring
    sym = f"{vsym}USDT"
    if venue_wiring.book_has(sym, direction) is not False or venue_wiring._parked(sym):
        return None
    if _begun.get((vsym, direction), set()) & {m["started_ts"] for m in venue_wiring._executions(sym)}:
        return None
    return docs


def _begin(vsym, direction):
    from lib import venue_wiring
    _begun[vsym, direction] = {m["started_ts"] for m in venue_wiring._executions(f"{vsym}USDT")}


def entry_hold_until(symbol):
    """When to ask again whether an entry on that contract may go, None = it may. It waits until it is known what became of the
    stops an earlier position of Blave's left there (_old_stops). Not readable = held."""
    vsym, direction = venue_symbol(symbol), None
    if vsym in _old_unread:
        _old_unread[vsym]["asked"] = time.time()
    if _old_held.get(vsym, 0) > time.time():
        return _old_held[vsym]
    try:
        held = False
        for direction in ("long", "short"):
            if _between_books(vsym, direction):
                from lib import venue_wiring
                held = _old_stops(venue_wiring.read_env(), symbol, direction, begin=False) or held
        _old_unread.pop(vsym, None)
    except Exception as e:
        _old_unread.setdefault(vsym, {"symbol": symbol, "since": time.time(), "asked": time.time()})
        if getattr(e, "list_unread", None):
            note_unread(symbol, direction)
        logging.warning(f"coinw {vsym}: entries wait — what an earlier SL/TP of Blave's did is not read ({type(e).__name__}: {e})")
        held = True
    if not held:
        _old_held.pop(vsym, None)
        return None
    _old_held[vsym] = time.time() + OLD_STOPS_EVERY_S
    return _old_held[vsym]


def entries_unread():
    """[{symbol, since}] of the entries that wait because the stops cannot be read; one not asked for again is no longer wanted.
    since = when the list stopped reading, if that is what it is: from before a restart too."""
    for vsym in [k for k, r in _old_unread.items() if time.time() - r["asked"] > UNREAD_ASKED_S]:
        _old_unread.pop(vsym)
    lists = unread_lists() if _old_unread else []
    return [{"symbol": r["symbol"], "since": min([r["since"], *(u["since"] for u in lists if u["symbol"] == f"{vsym}USDT")])}
            for vsym, r in _old_unread.items()]


def _old_stops(env, symbol, direction, begin=True):
    """Right before an entry while Blave holds nothing on that side: what its earlier stops did there is read and written down
    first, and is no part of what its book holds next (`past`): what one closed after the exit was the user's (_mark_yours).
    True = one is gone and it is not known yet whether it fired: the entry waits, UNKNOWN_MIN_AGE_S at most. begin: the
    entry is about to leave. Raises when it cannot be read."""
    vsym = venue_symbol(symbol)
    docs = _between_books(vsym, direction)
    if docs is None:
        if begin:   # what is on record from here on is this book's: a stop of its own may go in before its fills are in the book
            from lib import venue_wiring
            if not _begun.get((vsym, direction), set()) & {m["started_ts"] for m in venue_wiring._executions(f"{vsym}USDT")}:
                _note_part(env, vsym, direction)
            _begin(vsym, direction)
        return False
    if docs:
        stopped_out(env, symbol, direction)
        book_is_flat(env, symbol, direction)
    now = time.time()
    with _locked(TPSL_DIR):
        found = {pid: d for pid in docs if (d := _load(TPSL_DIR, pid))}
        if any(now - s.get("gone_at", 0) < UNKNOWN_MIN_AGE_S for d in found.values() for s in d.get("gone") or [] if s["kind"] == BOOK) \
                or any(now - _late(d).get("lost_since", 0) < UNKNOWN_MIN_AGE_S for d in found.values()):
            return True
        if not begin:
            return False
        for pid, doc in found.items():
            if old := [s for s in [*(doc.get("gone") or []), *(doc.get("lately") or [])] if s["kind"] == BOOK and not s.get("past")]:
                for s in old:
                    s["past"] = now
                _save(TPSL_DIR, pid, doc)
        name = _fired_name(vsym, direction)
        rows = _load(FIRED_DIR, name).get("rows") or []
        if old := [r for r in rows if r["kind"] == BOOK and not r.get("past")]:
            for r in old:
                r["past"] = now
            _save(FIRED_DIR, name, {"rows": rows})
    _begin(vsym, direction)
    return False


def ending(symbol, direction, since=0):
    """A position on that side is over with stops of Blave's whose end no row says: how much went with it is written down
    within minutes (_went_with_it), nobody is asked. No network."""
    return any(s["ask"] is None for s in _unknown_stops(venue_symbol(symbol), direction, since))


def went_over(symbol, direction, since=0):
    """Blave's part is written down as gone with a position that is over, and it is not listed again. No network."""
    return any(str(r["id"]).startswith("over") and r["at"] >= since * 1000
               for r in _load(FIRED_DIR, _fired_name(venue_symbol(symbol), direction)).get("rows") or [])


def closed_by_hand(symbol, direction, since):
    """Coin of Blave's part when the user closed all of the position by hand while trading was paused, and that is all its book has lost on
    that side: 0 = no, or not to be told from a stop's doing. No network."""
    vsym = venue_symbol(symbol)
    rows = [r for r in _load(FIRED_DIR, _fired_name(vsym, direction)).get("rows") or [] if r["kind"] == BOOK and r["at"] >= since * 1000 and not r.get("past")]
    return _coin(vsym, rows[0]["n"]) if len(rows) == 1 and rows[0].get("hand") else 0.0


def gone_ids(symbol, direction, since):
    """The ids of the stops that are gone and whose end is not known. No network."""
    return [str(s["id"]) for s in _unknown_stops(venue_symbol(symbol), direction, since)]


def unanswered(symbol, direction, since):
    """What a stop of Blave's closed is in question and nobody has said: the next exit asks. No network."""
    return any(s["ask"] is not None for s in _unknown_stops(venue_symbol(symbol), direction, since))


def in_doubt(symbol, direction, since=0):
    """Whose the coin is that closes on that side is not to be told by the position's size: a stop of Blave's is gone and its
    end not known, the position is over and not written down yet, one put away with a position that read as over may have
    fired since (_take_back), or one it sent is not recognised or is the user's to look after. The exit asks, or
    _went_with_it writes it down. No network."""
    vsym = venue_symbol(symbol)
    return bool(_unknown_stops(vsym, direction, since)) or doubt_from(symbol, direction) is not None


def doubt_from(symbol, direction):
    """Of in_doubt, what fired_qty's `unknown` has no quantity for: when the oldest such stop was sent (epoch), 0 = not known;
    None = there is none. No network."""
    vsym = venue_symbol(symbol)
    docs = [d for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym
            and d.get("direction") == direction and not d.get("over")]
    if any(d.get("ended") and d.get("gone") for d in docs) or any(
            d.get("instrument") == vsym and d.get("direction") == direction and time.time() - d["at"] < UNKNOWN_MIN_AGE_S
            and any(s["kind"] == BOOK for s in d["stops"]) for d in (_load(AWAY_DIR, pid) for pid in _names(AWAY_DIR)) if d):
        return 0
    return min((s.get("at", 0) / 1000 for d in docs if _late(d).get("kind") == BOOK
                for s in [d.get("sent") or {}, *(d.get("lost") or [])] if s.get("kind") == BOOK), default=None)


def not_fired(symbol, direction, after):
    """(coin, when): what the user has said since `after` (epoch) no stop of Blave's closed, and when last. No network."""
    vsym = venue_symbol(symbol)
    rows = [r for r in _load(NOT_FIRED_DIR, _fired_name(vsym, direction)).get("rows") or [] if r["at"] > after * 1000]
    return (_coin(vsym, sum(r["n"] for r in rows)), max(r["at"] for r in rows) / 1000) if rows else (0.0, after)


def stop_unknown(symbol, stop, held):
    """The exception that parks a stop of unknown end (lib/unconfirmed), as a close of its size. Its `ask` goes along to
    everything written about it: there is no order in doubt, the user is asked what a stop closed. held = the coin that is
    not sold until they answer: less than the stop's when the book or the account has less."""
    what = (f"{stop['qty']:g} of the position closed, not by Blave, and it is not known whether that was the stop-loss / "
            f"take-profit Blave cannot read" if stop.get("apart") else
            f"Blave's stop-loss / take-profit of {stop['qty']:g} is gone from CoinW's list and it is not known whether it fired")
    e = OrderNotConfirmed(f"coinw {venue_symbol(symbol)}: {what} — nothing closed; check the order "
                          f"history in the app", symbol, client_order_id=f"cwstop.{stop['pid']}.{stop['id']}",
                          sent_qty=stop["qty"])
    e.ask = {**stop["ask"], "held": _figure(held, venue_symbol(symbol))}
    return e


def _unparked(vsym, direction):
    """{(pid, stop id)} asked about, and parked no more. Read before TPSL_DIR's lock is taken: a close-all holds the park
    file's while it waits for that one."""
    asked = {(pid, s["id"]) for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym
             and d.get("direction") == direction for s in d.get("gone") or [] if s.get("asked")}
    if not asked:
        return asked
    from lib import unconfirmed
    parked = {r.get("client_order_id") for r in unconfirmed.load().values()}
    return {(pid, sid) for pid, sid in asked if f"cwstop.{pid}.{sid}" not in parked}


def _waiting(vsym, direction):
    """The parked orders' ids, read ahead of TPSL_DIR's lock like _unparked's; None = no position here has one in doubt."""
    if not any(_late(d) for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym
               and d.get("direction") == direction):
        return None
    from lib import unconfirmed
    return {str(r.get("client_order_id")) for r in unconfirmed.load().values()}


def stop_fired(client_order_id):
    """The parked order was a stop of Blave's, and it fired (read off CoinW, or said by the user)."""
    m = _STOP_CID_RE.fullmatch(str(client_order_id or ""))   # its position's own record may be gone by now
    return bool(m) and any(str(r.get("stop")).split(".")[0] == m[1] and m[2] in (str(r["stop"]).split(".")[-1], *r.get("also", ())) for name in _names(FIRED_DIR)
                           for r in _load(FIRED_DIR, name).get("rows") or [])


def stop_answered(client_order_id, qty):
    """lib/unconfirmed.resolve: the user has read off the app what a parked stop closed (coin, 0 = nothing). Written where a
    fired one is, never booked as a fill: a book below its target would be bought back. False = not a stop's park."""
    m = _STOP_CID_RE.fullmatch(str(client_order_id or ""))
    if not m:
        return False
    pid, sid = m.groups()
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        s = next((x for x in doc.get("gone") or [] if x["id"] == sid), None)
        if s is None:
            return True   # its end was read meanwhile
        less = s.get("less", 0)
        n = max(0, min(max(s["n"], s.get("odd", 0) + less), int(_contracts(doc["instrument"], qty))) - less) if qty > 0 else 0
        if n:
            name = _fired_name(doc["instrument"], doc["direction"])
            rows = _load(FIRED_DIR, name).get("rows") or []
            row = {"id": f"user {sid}", "n": n, "at": int(time.time() * 1000), "kind": s["kind"], "size": s["n"],
                   "stop": f"{pid}.{sid}"}
            _mark_yours(doc["instrument"], doc["direction"], pid, [(row, s)])
            _save(FIRED_DIR, name, {"rows": [*rows, row]})
        if s["kind"] == BOOK and (rest := (s.get("odd") or s["n"]) - n) > 0:
            name = _fired_name(doc["instrument"], doc["direction"])
            rows = _load(NOT_FIRED_DIR, name).get("rows") or []
            _save(NOT_FIRED_DIR, name, {"rows": [*(r for r in rows if time.time() * 1000 - r["at"] < KEEP_S * 1000),
                                                 {"at": int(time.time() * 1000), "n": rest}]})
        doc["gone"] = [x for x in doc["gone"] if x["id"] != sid]
        if n and s.get("odd"):
            doc["said"] = [*(doc.get("said") or []), {"n": min(n, s["odd"]), "within": s["within"]}]
        if s.get("send"):   # it fired, or they looked and it had not: not asked again
            if (doc.get("sent") or {}).get("at") == s["send"]:
                if n:
                    _no_doubt(doc)
                else:
                    doc["sent"]["answered"] = time.time()
        elif n and (s.get("apart") or s.get("odd") and n > s["n"]):
            _forget_late(doc)   # it fired
        elif s.get("odd") and _late(doc):
            _late(doc)["settled"] = _late(doc).get("settled", 0) + s["odd"]
        _save(TPSL_DIR, pid, doc)
    guard.audit("coinw_stop_answered", instrument=doc["instrument"], position_id=pid, contracts=n)
    return True


def _resolve_stop(env, vsym, pid, sid, now):
    """A parked stop: (0, 0) once its end is known — what it closed is then in coinw_fired, never booked as a fill — None
    until then."""
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        if not any(s["id"] == sid for s in doc.get("gone") or []):
            return 0.0, 0.0
        leg = next((r for r in _legs(env, vsym, doc.get("direction")) if str(r["id"]) == pid), None)
        _own(env, pid, doc)
        for s in doc["gone"]:
            if s["id"] == sid:
                s["asked"] = True
        _settle_gone(env, pid, doc, leg, now)
        still = any(s["id"] == sid for s in doc["gone"])
        _save(TPSL_DIR, pid, doc)
    return None if still else (0.0, 0.0)


def _swap(env, vsym, pid, doc, old, n, size, sl=None, tp=None):
    """A stop of ours at another size or price. The whole position (`size`) Blave's: the new one first, then the old one
    off, so there is no moment without. Part of it the user's: two at once would close some of that, so it is changed in
    place, and only when CoinW's list does not show that done, _swap_off_first."""
    own, rows = _own(env, pid, doc)
    base = _owed_to(doc, old) or old   # a new price it did not get yet
    want = {"kind": old["kind"], "n": n, "sl": sl or base["sl"], "tp": tp or base["tp"]}
    # one a cut-short swap already placed: only the old one is still to go
    new = next((s for s in own if s["id"] != old["id"] and {**s, **want} == s), None)
    if new is None and size > n:
        if doc.get("sent"):
            raise _in_doubt(vsym, doc["sent"])
        _changing.add(old["id"])
        try:
            if _change_in_place(env, vsym, pid, doc, old, want):
                return old
            return _swap_off_first(env, vsym, pid, doc, own, old, want, size)
        except NotAtThisPrice as e:
            _price_waits(env, vsym, pid, doc, old, want, size, e)
        finally:
            _changing.discard(old["id"])
    try:
        new = new or _add_stop(env, vsym, pid, doc, own, rows, **want, replaces=old["id"])
    except StopStays:
        _owe(doc, old, want)
        _save(TPSL_DIR, pid, doc)
        raise
    except (StopUnrecognised, guard.Halted):
        raise
    except Exception as e:
        if getattr(e, "code", None) == NOT_AT_THIS_PRICE:
            _price_waits(env, vsym, pid, doc, old, want, size, _not_at_this_price(vsym, old, e))
        if getattr(e, "refused", None):   # else a price it is still to get is tried again
            doc["owed"] = [s for s in doc.get("owed") or [] if s["id"] != old["id"]]
            _save(TPSL_DIR, pid, doc)
        text = f"{vsym}: the new SL/TP ({_said(want)}) was not placed ({e}) — the earlier one still stands ({_said(old)})"
        raise (ProtectionFailed(text).because(e) if n == old["n"] or getattr(e, "refused", None) else _behind(pid, doc, old, want, text)) from e
    doc["stops"] = [*own, *_guesses(doc)] if new in own else doc["stops"]
    doc["owed"] = [s for s in doc.get("owed") or [] if s["id"] != old["id"]]
    _retire(env, vsym, pid, doc, new, old)
    return new


class NotAtThisPrice(ProtectionFailed):
    """CoinW does not take a stop at this price now (NOT_AT_THIS_PRICE); the one that is to get it stands as it was."""


def _not_at_this_price(vsym, old, e):
    return NotAtThisPrice(f"{vsym}: CoinW does not take the new SL/TP price now ({e}) — the one that stood is unchanged ({_said(old)}), changed "
                          f"in the next round").because(e)


def _price_waits(env, vsym, pid, doc, old, want, size, e):
    """`old` cannot have want's price yet: it gets the size at the price it has, and stays owed the price until CoinW takes it or
    another is asked for (_behind). Always raises."""
    if want["n"] != old["n"] and not _alike(old, want):
        doc["owed"] = [s for s in doc.get("owed") or [] if s["id"] != old["id"]]
        try:
            old = _swap(env, vsym, pid, doc, old, want["n"], size, old["sl"], old["tp"])
        except Exception as e2:
            if not any(s["id"] == old["id"] for s in doc.get("stops") or []):
                _owe_then(doc, old["id"], want)
                _save(TPSL_DIR, pid, doc)
                raise
            raise _behind(pid, doc, old, want, f"{e}; nor its size ({e2})") from e2
    raise _behind(pid, doc, old, want, str(e)) from e


def _owe_then(doc, sid, want):
    """What is owed for `sid` goes on at the price it had; the stop placed for it is to have want's (_put_back_owed)."""
    o = next((o for o in doc.get("owed") or [] if o["id"] == sid), None)
    if o and not _alike(o, want):
        o["then"] = {k: want[k] for k in ("sl", "tp")}


def _said(s):
    return f"SL {s['sl']}, TP {s['tp']}, {s['n']} contracts"


def _owe(doc, old, want):
    """`old` is to become `want` and does not yet: tried every round until it is, in place while it stands
    (resize_protective_orders), by another one once it is gone (_put_back_owed)."""
    doc["owed"] = [*(s for s in doc.get("owed") or [] if s["id"] != old["id"]),
                   {**want, "id": old["id"], "at": old.get("at", 0), "since": time.time(),
                    **({} if _alike(old, want) else {"was": {k: old[k] for k in ("sl", "tp")}})}]


def _behind(pid, doc, old, want, text):
    """`old` stands as it was and is to be `want`: tried every round, and its owner hears of it once that has not worked for a
    while (`behind`: since when; lib.venue_wiring._tell_stuck). What to raise."""
    _owe(doc, old, want)
    old.setdefault("behind", time.time())
    _save(TPSL_DIR, pid, doc)
    e = ProtectionFailed(text)
    e.behind = True
    return e


def _owe_added(vsym, pid, doc, kind, n, px, e, beside):
    """One more, in no other's place, waits for one that does not go: owed under an id of its own (`added`). beside: it joins
    those of its kind, else it is the only one. What to raise."""
    now = int(time.time() * 1000)
    one = {"kind": kind, "n": n, "sl": px.get("sl"), "tp": px.get("tp"), "id": f"add{now}", "at": now, "since": time.time(), "added": True}
    doc["owed"] = [*(s for s in doc.get("owed") or [] if beside or s["kind"] != kind), one]
    _save(TPSL_DIR, pid, doc)
    return StopStays(f"{e}. The one asked for ({n} contracts, SL {one['sl']}, TP {one['tp']}) is not on the position yet; it is placed by "
                     f"itself once that one is off")


def _owed_to(doc, s):
    return next((o for o in doc.get("owed") or [] if o["id"] == s["id"]), None)


def _change_in_place(env, vsym, pid, doc, old, want, less=None):
    """updateTpsl by the stop's id. True = CoinW's list has it at the new quantity and prices. False = it stands and is not
    that: it is to be replaced. Raises when the old one still stands as it was and the new price is what CoinW refuses, when
    the list cannot be read (one of the two stands, the next round reads which), and when it is not listed any more: it
    fired, or was taken off, and is owed until that is known.
    No usable answer (busy, a gateway's page, a timeout) and the list has it as it was: one that is to grow stays for the next
    round (_behind); one that is to shrink would close the user's, and is replaced. less = what it was, when that is to be known afterwards
    (_smaller_for_close)."""
    old["want"], old["to"] = want["n"], {**{k: want[k] for k in ("n", "sl", "tp")}, **({"less": less} if less else {})}
    _save(TPSL_DIR, pid, doc)
    body = {"id": int(old["id"]), "instrument": vsym, "priceType": 3, "stopFrom": 2, "stopType": 1, "closePiece": want["n"],
            **({"stopLossPrice": float(want["sl"])} if want["sl"] else {}), **({"stopProfitPrice": float(want["tp"])} if want["tp"] else {})}
    refused = unsaid = None
    try:
        _request("POST", "/v1/perpum/updateTpsl", env, body, symbol=f"{vsym}USDT")
    except _SendUnknown as e:
        refused, unsaid = (e, None) if e.code == TOO_LARGE else (None, e)
        logging.warning(f"coinw {vsym}: change of SL/TP {old['id']} got no usable answer ({e}) — read back")
    except CoinwError as e:
        refused, unsaid = (None, e) if e.code in BUSY else (e, None)
    except Exception as e:   # not sent
        old.pop("to")
        _save(TPSL_DIR, pid, doc)
        if isinstance(e, requests.exceptions.RequestException):
            raise _behind(pid, doc, old, want, f"{vsym}: CoinW cannot be reached ({type(e).__name__}), the SL/TP was not changed — the one that "
                          f"stood is unchanged ({_said(old)}), changed in the next round") from e
        raise
    read = None
    for wait in (0.3, 0.7, 1, 2):
        time.sleep(wait)
        try:
            read = _own(env, pid, doc)
        except Exception as e:
            read = None   # one read before it says nothing about now: not cancelled by that
            logging.warning(f"coinw {vsym}: SL/TP not read back after a change ({e})")
            continue
        if "to" not in old or refused or not any(r["order_id"] == old["id"] for r in read[1]):
            break
    stands = read and any(r["order_id"] == old["id"] for r in read[1])
    if stands and "to" not in old:
        doc["owed"] = [s for s in doc.get("owed") or [] if s["id"] != old["id"]]
        _save(TPSL_DIR, pid, doc)
        return True
    if not stands:
        _owe(doc, old, want)
    if read and not stands:
        next(s for s in doc["gone"] if s["id"] == old["id"])["left"] = True
    if refused:
        old.pop("to", None)
    _save(TPSL_DIR, pid, doc)
    if not read:   # nor is it cancelled then: it could not be told afterwards whether it had fired (_mark_off)
        raise _behind(pid, doc, old, want, f"{vsym}: SL/TP {old['id']} was to be changed to {want['n']} contracts (SL {want['sl']}, TP "
                      f"{want['tp']}) and CoinW's list cannot be read — one stop stands, as it was or as asked; read again in the next round")
    if not stands:
        raise ProtectionFailed(f"{vsym}: SL/TP {old['id']} is not in CoinW's list any more, it may have fired — another one is placed "
                               f"once that is known")
    if refused and refused.code == TOO_LARGE:   # the position is smaller than it was read: the old one stands until it is read again
        raise _behind(pid, doc, old, want, f"{vsym}: the position has less than the {want['n']} contracts the SL/TP was to close ({refused}) — "
                      f"the one that stood is unchanged ({_said(old)}), changed in the next round")
    if unsaid and old in read[0] and want["n"] >= old["n"]:   # a new one would meet the same after the old is off. `to` stays: it may be changed yet
        raise _behind(pid, doc, old, want, f"{vsym}: the SL/TP was not changed ({unsaid}) — the one that stood is unchanged "
                      f"({_said(old)}), changed in the next round")
    if refused and refused.code == NOT_AT_THIS_PRICE and old in read[0] and (want["n"] >= old["n"] or not _alike(old, want)):
        raise _not_at_this_price(vsym, old, refused)
    if refused and old in read[0] and old["n"] == want["n"]:
        doc["owed"] = [s for s in doc.get("owed") or [] if s["id"] != old["id"]]
        if refused.code not in STOP_REFUSED:
            _owe(doc, old, want)
        _save(TPSL_DIR, pid, doc)
        refused.refused = refused.code in STOP_REFUSED
        raise ProtectionFailed(f"{vsym}: CoinW refused the new SL/TP price ({refused}) — the one that stood is unchanged ({_said(old)})").because(refused)
    logging.warning(f"coinw {vsym}: SL/TP {old['id']} is not as asked after a change{f' ({refused})' if refused else ''} — replaced")
    return False


def _swap_off_first(env, vsym, pid, doc, own, old, want, size):
    """What cannot be changed in place, beside a part of the user's: the old one goes, is read to be gone, and then the new
    one is placed. Not begun when that could not be sent. Until it stands it is owed (_put_back_owed, tell_missing_stops):
    a crash in between, a cancel that takes effect late. Refused by CoinW for what it is, the old price is owed instead and
    tried at once; anything else leaves the new one owed."""
    _request("POST", "/v1/perpum/addTpsl", env, {"instrument": vsym}, symbol=f"{vsym}USDT", ask=True)
    old["want"] = want["n"]
    _owe(doc, old, want)
    _save(TPSL_DIR, pid, doc)
    _take_off(env, vsym, pid, doc, [old])
    leg = next((r for r in _legs(env, vsym, doc.get("direction")) if str(r["id"]) == str(pid)), None)
    gone = any(s["id"] == old["id"] for s in doc.get("gone") or [])
    if gone or leg is None or _pieces(leg) < size:
        if not gone:
            doc["gone"] = [*(doc.get("gone") or []), _as_gone(old, left=True)]
            _save(TPSL_DIR, pid, doc)
        raise ProtectionFailed(f"{vsym}: the old SL/TP is off and the position changed meanwhile, it may have fired — the new "
                               f"one is placed once that is known")
    try:
        new = _add_stop(env, vsym, pid, doc, *_own(env, pid, doc), **want, replaces=old["id"])
    except StopUnrecognised:
        raise
    except Exception as e:
        back = getattr(e, "refused", None) and _as_it_was(doc, old["id"], e)
        if back:
            _save(TPSL_DIR, pid, doc)
            _put_back_owed(env, vsym, pid, doc, leg, want["n"])
        now = _owed_to(doc, old)
        raise ProtectionFailed(f"{vsym}: the old SL/TP is off and the new one ({_said(want)}) was not placed ({e}) — " + (
            f"none stands now, tried again every round (SL {now['sl']}, TP {now['tp']})" if now else
            f"one at the old price stands again (SL {old['sl']}, TP {old['tp']}, {want['n']} contracts)")).because(e) from e
    new.pop("replaces")
    doc["owed"] = [s for s in doc["owed"] if s["id"] != old["id"]]
    _save(TPSL_DIR, pid, doc)
    return new


def _as_it_was(doc, sid, e):
    """An owed one whose new price was refused goes back to the price that stood. False = it has no other. A price CoinW may take
    later is asked for again once that one stands (`then`)."""
    s = next(s for s in doc["owed"] if s["id"] == sid)
    was, asked = s.pop("was", None), dict(s)
    s.update(was or {})
    if was and getattr(e, "code", None) == NOT_AT_THIS_PRICE:
        _owe_then(doc, sid, asked)
    return bool(was)


def _retire(env, vsym, pid, doc, new, old):
    """`new` stands in the place of `old`, which goes."""
    old.update(want=new["n"], drop=True)
    _take_off(env, vsym, pid, doc, [old])
    new.pop("replaces", None)
    _save(TPSL_DIR, pid, doc)


def _one_each(env, vsym, pid, doc, own):
    """An earlier swap left the old one standing: that goes before anything else is placed (StopStays when it does not).
    One that follows the book is alone on its position. Blave's stops that are left."""
    pairs = [(new, old) for new in own for old in own if old["id"] == new.get("replaces")]
    book = sorted((s for s in own if s["kind"] == BOOK), key=lambda s: s.get("at", 0))
    pairs += [(book[-1], s) for s in book[:-1] if not any(s is old for _, old in pairs)]
    for s in [s for s in own if s["kind"] == FIXED and s.get("spare")]:   # sent again since, and both are there
        again = next((o for o in own if o["kind"] == FIXED and _alike(o, s) and o.get("at", 0) > s["at"]), None)
        if again and not any(s is old for _, old in pairs):
            pairs.append((again, s))
    for new, old in pairs:
        _retire(env, vsym, pid, doc, new, old)
    away = [s for s in own if s.get("drop") and not any(s is old for _, old in pairs)]   # its cancel did nothing: again
    if away:
        _take_off(env, vsym, pid, doc, away)
    return [s for s in own if not any(s is x for x in (*away, *(old for _, old in pairs)))]


def _not_over_share(env, vsym, pid, doc, n):
    """What follows the book closes no more than Blave's `n`, by what CoinW lists after a change."""
    book = sorted((s for s in _own(env, pid, doc)[0] if s["kind"] == BOOK), key=lambda s: s.get("at", 0))
    if sum(s["n"] for s in book) > n:
        for s in book[:-1]:
            s.setdefault("stuck", time.time())
        _save(TPSL_DIR, pid, doc)
        raise StopStays(f"{vsym}: Blave's SL/TP close {sum(s['n'] for s in book)} contracts and its part of the position is {n}")


def _not_known_yet(symbol, direction):
    return CoinwError(f"{symbol} {direction}: whether the stop that is gone closed Blave's part is not known yet, nothing was sent — "
                      f"call the same again in a minute, never with qty: such a stop does not follow the position")


def _unlisted_first(env, symbol, direction):
    """Before a stop is sized by Blave's part, which leaves out what one that is gone may have closed: one that only the list went without is taken off by its id, and has closed
    nothing. The new one takes its place, or, when that is not placed, the next round puts it back. One CoinW does not find is looked into as ever, in its time. Never raises."""
    from lib import venue_wiring
    vsym, gone = venue_symbol(symbol), False
    try:
        with _locked(TPSL_DIR):
            for pid in _names(TPSL_DIR):
                doc = _load(TPSL_DIR, pid)
                if doc.get("instrument") != vsym or doc.get("direction") != direction or doc.get("over") or not any(s["kind"] == BOOK for s in [*(doc.get("stops") or []), *(doc.get("unlisted") or {}).values()]):
                    continue
                _own(env, pid, doc)
                if doc.get("unlisted"):
                    _request("POST", "/v1/perpum/addTpsl", env, {"instrument": vsym}, symbol=f"{vsym}USDT", ask=True)   # none goes for one that may not be sent
                    was = set(doc["unlisted"])
                    _off_unlisted(env, vsym, pid, doc)
                    gone = gone or bool({s["id"] for s in doc.get("gone") or []} & was - set(doc.get("unlisted") or {}))
                _save(TPSL_DIR, pid, doc)
        if gone:   # it is off: known by now, had the list been taken at its word
            stopped_out(env, symbol, direction, venue_wiring._book_since(f"{vsym}USDT", direction))
    except Exception as e:
        logging.warning(f"coinw {symbol} {direction}: a SL/TP that is not listed not looked into before another is placed ({type(e).__name__}: {e})")


def _look_first(env, symbol, direction):
    """Before a stop is sized by Blave's part: one of its stops there that is gone and nobody has looked into may just have
    closed it, and the next would stand over the user's. Looked into now, and what one look does not tell once more TWO_READS_S
    later: one the user took off is known by then. Never raises: what is not known after it is refused where the stop is placed."""
    from lib import venue_wiring
    try:
        since = venue_wiring._book_since(f"{venue_symbol(symbol)}USDT", direction)
        if any(not s["asked"] for s in stopped_out(env, symbol, direction, since)[1]):
            time.sleep(TWO_READS_S + 0.1)
            stopped_out(env, symbol, direction, since)
    except Exception as e:
        logging.warning(f"coinw {symbol} {direction}: what became of its stops not read before another is placed ({type(e).__name__}: {e})")


def place_protective_orders(env, symbol, direction, sl_price=None, tp_price=None, qty=None, _add=False,
                            _after_entry=False):
    """Stop-loss / take-profit for an EXISTING position, triggered on the mark price. It closes a fixed quantity:
    - qty=None: what Blave's own book holds on that side (raises when the book has none, or that is not known yet), kept in step with the book
      by the reconciler afterwards. self_ledger off: the whole position.
    - qty given (BASE coin; a strategy that trades by itself, whose position is not in the book): that quantity, never
      changed later except down to the position's size. Such a strategy calls this again after its own reduce.
    Called again it replaces Blave's own stop of the same kind; a price left None is carried over. The user's SL/TP are
    never touched. Returns {'sl'|'tp': {'algoId'}}."""
    wanted = {k: v for k, v in (("sl", sl_price), ("tp", tp_price)) if v is not None}
    if not wanted:
        return {}
    vsym = venue_symbol(symbol)
    kind, part = BOOK if qty is None else FIXED, None
    try:
        acct.gate()
        if qty is None:
            from lib.venue_wiring import book_stop_qty
            look = book_stop_qty(f"{vsym}USDT", direction)   # before the next line takes note of one that is gone
            _unlisted_first(env, symbol, direction)
            if look:
                _look_first(env, symbol, direction)
            qty = part = book_stop_qty(f"{vsym}USDT", direction)
            if qty == 0 and book_stop_qty(f"{vsym}USDT", direction, unknown=False):
                raise _not_known_yet(symbol, direction)
            if qty == 0:
                raise CoinwError(f"{symbol} {direction}: Blave's book holds none of it — qty is only for a strategy that opens "
                                 f"positions by itself, outside the book")
        _wait_settled(symbol, True)
        legs = _legs(env, vsym, direction)
        if not legs:
            raise CoinwError(f"coinw {vsym}: no {direction} position to protect")
        leg = legs[0]
        pid = str(leg["id"])
        n = _pieces(leg) if qty is None else min(_contracts(vsym, qty), sum(map(_pieces, legs)))
        if n < 1:
            raise CoinwError(f"coinw {vsym}: {qty} is below one contract")
        if n > _pieces(leg):
            raise CoinwError(f"coinw {vsym}: the {direction} side is split over {len(legs)} positions and no single one "
                             f"covers {n} contracts")
        buys = direction == "short"
        px = {k: format_price(env, symbol, v, buys) for k, v in wanted.items()}
        with _locked(TPSL_DIR):
            doc = _load(TPSL_DIR, pid)
            doc["direction"], known = direction, {s["id"] for s in doc.get("gone") or []}
            own, rows = _own(env, pid, doc)
            if part is not None and any(s["kind"] == BOOK and s["id"] not in known for s in doc.get("gone") or []):   # since `part` was read
                _save(TPSL_DIR, pid, doc)
                raise _not_known_yet(symbol, direction)
            if not _add:   # a price it was to get and did not yet is carried over like one that stands
                standing = [s for s in own if s["kind"] == kind]
                due = next((o for s in standing if (o := _owed_to(doc, s))), None) or next(
                    (o for o in doc.get("owed") or [] if o["kind"] == kind == BOOK and not standing), {})
                px = {**{k: due[k] for k in ("sl", "tp") if due.get(k)}, **px}
            try:
                if _one_each(env, vsym, pid, doc, own) != own:
                    own, rows = _own(env, pid, doc)
            except StopStays as e:
                last = None if _add else max((s for s in doc["stops"] if s["kind"] == kind and not s.get("stuck") and not s.get("guess")), key=lambda s: s.get("at", 0), default=None)
                if not last:
                    raise _owe_added(vsym, pid, doc, kind, n, px, e, _add) from e
                _owe(doc, last, {"kind": kind, "n": n, "sl": px.get("sl") or last["sl"], "tp": px.get("tp") or last["tp"]})
                _save(TPSL_DIR, pid, doc)
                raise
            if not _add:
                owed = [s for s in doc.get("owed") or [] if s["kind"] == kind]
                doc["owed"] = [s for s in doc.get("owed") or [] if s["kind"] != kind]   # this call replaces it, once the new one stands
                _forget_away(vsym, direction, (kind,))
            old = [] if _add else [s for s in own if s["kind"] == kind]
            maybe = None if _add or old else next((s for s in _guesses(doc, kind) if all(dec(s.get(k)) == dec(v) for k, v in px.items())), None)
            for s in _guesses(doc, kind) if not _add else ():   # n is all there is for it to close, whatever its own price
                s.update(need=n, need_at=int(time.time() * 1000), more=0, **({"due": [n, time.time()]} if s["need"] != n else {}))   # looked at soon
            try:
                if old and old[0]["n"] == n and all(old[0][k] == v for k, v in px.items()):
                    new = old[0]
                    _as_wanted(new)
                    if (doc.get("sent") or {}).get("replaces") == new["id"]:
                        raise _in_doubt(vsym, doc["sent"])   # recognised later it would take this one's place
                elif old:
                    new = _swap(env, vsym, pid, doc, old[0], n, _pieces(leg), px.get("sl"), px.get("tp"))
                if old:
                    new.pop("replaces", None)
                    others = [s for s in old if s["id"] != new["id"] and s["id"] in {o["id"] for o in doc["stops"]}]
                    if others:
                        for s in others:
                            s["drop"] = True
                        _take_off(env, vsym, pid, doc, others)
                    if kind == BOOK:
                        _not_over_share(env, vsym, pid, doc, n)
                elif maybe:   # a second one would close the user's
                    new = maybe
                    _save(TPSL_DIR, pid, doc)
                else:
                    try:
                        new = _add_stop(env, vsym, pid, doc, own, rows, kind, n, px.get("sl"), px.get("tp"))
                    except StopStays as e:
                        raise _owe_added(vsym, pid, doc, kind, n, px, e, _add) from e
            except Exception as e:
                now = [s for s in doc.get("stops") or [] if s["kind"] == kind and not s.get("drop")]
                if not _add and not isinstance(e, StopUnrecognised) and not any(s["kind"] == kind for s in doc.get("owed") or []) \
                        and not any(s["n"] == n and all(s[k] == v for k, v in px.items()) for s in now):   # the new one stands, or may
                    # nor one beside another that stands now: both would fire
                    doc["owed"] = [*(doc.get("owed") or []), *(o for o in owed if all(s["id"] == o["id"] for s in now))]
                    _save(TPSL_DIR, pid, doc)
                raise
            back = _missing_over(doc)
            if back or not _add:
                _save(TPSL_DIR, pid, doc)
        if back:
            _tell(symbol, direction, "restored")
    except ProtectionFailed:
        raise
    except guard.Halted as e:
        raise ProtectionFailed(f"{guard.protection_halted_text(symbol, direction, list(wanted), {}, _after_entry)} {e}") \
            from e
    except Exception as e:
        was = _on_record(vsym, direction, kind)
        raise ProtectionFailed(f"{symbol} {direction}: its SL/TP was not placed ({e}) — " + (
            f"the earlier one was not touched and stands as far as is known ({_said(was)})" if was else "the position may be NAKED")) from e
    return {k: {"algoId": new["id"]} for k in ("sl", "tp") if new[k]}


def _on_record(vsym, direction, kind):
    """Blave's last one of that kind there that stood when the list was last read, None = there is none. No network."""
    return next((s for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym and d.get("direction") == direction and not d.get("over")
                 for s in (d.get("stops") or [])[::-1] if s["kind"] == kind and not s.get("off") and not s.get("guess")), None)


def cancel_protective_orders(env, symbol):
    """Cancel the SL/TP Blave placed on the symbol — never one the user set or changed. Returns the cancel results."""
    return _cancel_own(env, venue_symbol(symbol), None, (BOOK, FIXED))


def own_stops_standing(env, symbol, side):
    """Does a SL/TP Blave placed still stand on that side (lib.venue_wiring.own_stops_standing)? By CoinW's list of them, which reads also for a position that is not listed. One that
    cannot be read, or shows none where one stood, does not say that it does not, unless the position is known to be over; nor does one that was sent and is not in it yet.
    One taken off for a close (`owed`, `closing`) once the book holds none of that side goes on again nowhere: it stands only when it is in that list."""
    from lib import venue_wiring
    vsym = venue_symbol(symbol)
    try:
        out = venue_wiring.book_has(symbol, side) is False
    except Exception as e:
        logging.warning(f"coinw {vsym}: whether the book holds any of the {side} side not read ({e})")
        out = False
    for pid in _names(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        ids = {s["id"] for s in [*(doc.get("stops") or []), *(doc.get("unlisted") or {}).values()] if not s.get("guess")}
        off = {s["id"] for s in doc.get("owed") or [] if out and s.get("closing")}
        due = doc.get("sent") or any(s["id"] not in off for s in doc.get("owed") or [])   # sent and not recognised, or about to be put back
        if doc.get("instrument") != vsym or doc.get("direction") != side or doc.get("over") or not (ids or due or off):
            continue
        try:
            rows = {r["order_id"] for r in _tpsl_rows(env, pid)}
        except Exception as e:
            logging.warning(f"coinw {vsym}: SL/TP of position {pid} not read ({e})")
            rows, due = set(), True
        if (ids | off) & rows:
            return True
        if due or ids and not rows:
            live = {str(r["id"]): r for r in _legs(env, vsym)}
            if pid in live or _may_be_there(env, pid, doc, live):
                return True
    return False


def cancel_book_stops(env, symbol, direction):
    """Cancel Blave's book-sized SL/TP on one side: its book holds none of it any more (lib.venue_wiring). Whether an
    earlier one fired does not matter from then on."""
    return _cancel_own(env, venue_symbol(symbol), direction, (BOOK,), forget=True)


def _cancel_own(env, vsym, direction, kinds, forget=False):
    out = []
    with _locked(TPSL_DIR):
        _forget_away(vsym, direction, kinds)
        for pid in _names(TPSL_DIR):
            doc = _load(TPSL_DIR, pid)
            if doc.get("instrument") != vsym or direction not in (None, doc.get("direction")):
                continue
            own, rows = _own(env, pid, doc)
            unread = None
            try:
                had = {i for i, s in (doc.get("unlisted") or {}).items() if s["kind"] in kinds}
                _off_unlisted(env, vsym, pid, doc, owe=False, ids=had)
                out += [{"order_id": i, "status": "canceled"} for i in had - set(doc.get("unlisted") or {})]
            except CoinwError as e:   # those that are listed go all the same
                unread = e
            if forget and _left(doc):   # changed by the user as they were asked to: still the one Blave placed
                own = own + [s for s in doc["stops"] if s not in own and s["id"] == doc["sent"].get("replaces")
                             and _as_asked(doc["sent"], rows)]
            mine = [s for s in own if s["kind"] in kinds]
            ids = [s["id"] for s in mine]
            theirs = _theirs_left(env, vsym, pid, doc, rows, ids) if forget else []
            for s in mine:
                s["drop"] = True
            left = _cancel_stops(env, vsym, pid, doc, mine) if mine else []
            out += [{"order_id": i, "status": "cancel_accepted" if i in left else "canceled"} for i in ids]
            over = {s["id"] for s in _guesses(doc) if forget and s["kind"] in kinds}   # theirs from now on: not taken for a late one again
            for s in doc.get("lost") or []:
                s["before"] = [*s["before"], *over]
            keep = [s for s in [*own, *_guesses(doc)] if s["id"] not in {*ids, *over} or s["id"] in left]
            if over and theirs is None:   # told in a later round
                doc["maybe"] = sorted({*(doc.get("maybe") or []), *over})
            open_ = [] if forget else _may_have_fired(doc)   # if it did not, Blave's part is there and has no stop
            owed = [s for s in doc.get("owed") or [] if s["kind"] not in kinds or s in open_]
            doc = {**doc, "stops": keep, "owed": owed}
            _missing_over(doc)   # taken off on purpose: nothing came back
            doc.pop("bare", None)
            for s in doc.get("gone") or []:
                if s["id"] in had and s["id"] not in (doc.get("unlisted") or {}) or s["id"] in ids and not s.get("off"):   # taken off by Blave: not to be said to be the user's doing
                    s["off"] = s.get("off") or {"at": int(time.time() * 1000), "closed": None}
            if forget:
                # "sent" may still stand, should the position be listed again; one gone just now may have fired: they are to hear of it. No entry waits for it that long (_old_stops)
                doc["gone"] = [s for s in doc.get("gone") or [] if s["kind"] not in kinds or not s.get("asked") and (
                    s["id"] == "sent" or time.time() - s.get("gone_at", 0) < LATE_ROWS_S)]
            late = doc.get("sent") or {}
            if forget and late.get("kept") and not late.get("seen") and late.get("replaces") in set(ids) - set(left):
                _no_doubt(doc)   # the user has looked twice and it was not there, and the one before it is off now
            if late := _late(doc):
                logging.warning(f"coinw {vsym}: a SL/TP sent earlier is not recognised in the list — not cancelled")
                if forget:   # what closed until now is no part of what Blave's book will hold next
                    at = int(time.time() * 1000)
                    leg = next((r for r in _legs(env, vsym, direction) if str(r["id"]) == pid), None)
                    if leg:
                        _rebase(pid, late, leg, at, _load(FIRED_DIR, _fired_name(vsym, direction)).get("rows") or [])
            if forget and theirs is not None:
                unsaid = {i for said in theirs if not _tell(f"{vsym}USDT", doc["direction"], "left_to_user", stop=said, change="closed")
                          for i in said.get("ids") or [said["id"]]}   # told in a later round
                doc.update(theirs=sorted(unsaid), maybe=sorted(unsaid & {*(doc.get("maybe") or ()), *over}))
                for k in [k for k in ("theirs", "maybe") if not doc[k]]:
                    doc.pop(k)
            _save(TPSL_DIR, pid, doc if _any_left(doc) else None)
            if unread:
                raise unread
    return out


def _theirs_left(env, vsym, pid, doc, rows, off):
    """What to tell of the stops the user changed in the app, now that Blave's part is closed: they stay, and what they would
    close is the user's own. Nothing when the position is over: they go with it. None = the positions cannot be read: told in a
    later round, and what Blave takes off (`off`, ids) does not wait for it. The one it asked them to change is left_state's."""
    maybe = {*(doc.get("maybe") or []), *(s["id"] for s in _guesses(doc))}
    ids = set(doc.get("theirs") or ()) - set(off) - ({doc["sent"].get("replaces")} if _left(doc) else set())
    found = [r for r in rows if r["order_id"] in ids and (r["sl_price"] or r["tp_price"])]
    try:
        size = found and next((_pieces(r) for r in _legs(env, vsym, doc["direction"]) if str(r["id"]) == str(pid)), 0)
    except Exception as e:
        logging.warning(f"coinw {vsym}: whether a SL/TP the user changed closes theirs is not known yet ({e})")
        return None
    return _told_as_one([{"id": r["order_id"], **_shown(vsym, r["sl_price"], r["tp_price"], size if r["whole"] else r["contracts"], 0),
                          **({"maybe_yours": True} if r["order_id"] in maybe else {})} for r in found]) if size else []


def _as_asked(late, rows):
    """The earlier one is at a quantity Blave placed or named to the user."""
    row = next((r for r in rows if r["order_id"] == late.get("replaces")), None)
    return bool(row) and not row["whole"] and row["contracts"] in (late["n"], *(late.get("asked") or []))


def own_stop_legs():
    """{(symbol, direction): has a book-sized one} of the SL/TP on record: what every round looks at. One that only the empty list says is off: for UNLISTED_LOOKED_S. No network."""
    out = {}
    for pid in _names(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        off = [s for s in (doc.get("unlisted") or {}).values() if s.get("none") and time.time() - s["went"] < UNLISTED_LOOKED_S]
        if not doc.get("over") and (off or any(doc.get(k) for k in ("stops", "sent", "lost", "owed", "gone", "quiet", "theirs"))):
            key = (f"{doc['instrument']}USDT", doc.get("direction"))
            kinds = [s["kind"] for s in [*(doc.get("stops") or []), *(doc.get("owed") or []), *(doc.get("gone") or []),
                                         *(doc.get("quiet") or []), *off, _late(doc)] if s]
            out[key] = out.get(key, False) or BOOK in kinds or bool(doc.get("theirs"))
    return out


def _landed(pid, current):
    """Contracts of closes of unknown outcome the position already seems to be short by: the book still has them."""
    out = 0
    closes = (_load(CLOSES_DIR, pid).get("closes") or {}).values()
    for r in closes:
        if r.get("state") in ("sent", "unknown") and "current" in r:
            took = sum(int(x.get("filled") or 0) for x in closes if x.get("state") == "done" and x["sent_ms"] >= r["sent_ms"])
            if r["current"] - current - took >= r["n"]:
                out += r["n"]
    return out


def _missing_over(doc):
    """No stop-loss is owed any more on a position whose owner was told it had none (nor one they were promised to hear
    of): True once (the record's to save)."""
    stand = {s["id"] for s in doc.get("stops") or [] if not s.get("stuck")}   # to be changed, not gone
    return not any((s["sl"] or s.get("promised")) and s["id"] not in stand for s in doc.get("owed") or []) and doc.pop("missing_told", None) is not None


def _alike(a, b):
    return all(a.get(k) == b[k] for k in ("kind", "sl", "tp"))


def _covered(late, s):
    """The unrecognised one is this owed stop, or was sent to take its place."""
    return _alike(late, s) and not s.get("added") or s["id"] == late.get("replaces")


def _stands(doc, s, own, rows):
    """The owed stop is on the exchange after all: under its old id, its lost answer's row was found, or the user says so."""
    late = doc.get("sent") or {}
    return (s["id"] in {r["order_id"] for r in rows} or not s.get("added") and any(o["kind"] == s["kind"] and all(dec(o.get(k)) == dec(s.get(k)) for k in ("sl", "tp")) for o in _guesses(doc))
            or any(_alike(o, s) and not s.get("added") or o.get("replaces") == s["id"] for o in own)
            or bool(late.get("seen")) and _covered(late, s))


def _did_fire(doc, pid, sid):
    rows = _load(FIRED_DIR, _fired_name(doc["instrument"], doc["direction"])).get("rows") or []
    return any(r["stop"] == f"{pid}.{sid}" for r in rows)


def _may_have_fired(doc):
    """The owed whose old one went after a cancel that did nothing, and CoinW's lists do not say how: not put back."""
    gone = {g["id"] for g in doc.get("gone") or []}
    return [s for s in doc.get("owed") or [] if s["id"] in gone]


def _put_back_owed(env, vsym, pid, doc, leg, book_n):
    """The stops _restore_stops could not put back, tried again every round until they stand; one that fails stays on
    the list (lib.venue_wiring.tell_missing_stops tells). book_n: the most a book-sized one may cover — None or under 1
    leaves it on the list (the rest of the position is the user's); cancel_book_stops takes it off. True = the
    stop-loss is back and its owner had been told there was none."""
    current, fired = _pieces(leg), False
    for s in list(doc.get("owed") or []):
        n = min(s["n"], current) if s["kind"] == FIXED else min(book_n or 0, current)
        if n < 1:
            continue
        try:
            own, rows = _own(env, pid, doc)
            old = next((o for o in own if o["id"] == s["id"]), None)
            if old and (old.get("stuck") or not _alike(old, s) or s["kind"] == FIXED and old["n"] != n):
                continue   # its cancel may still take effect; it is to be changed (resize_protective_orders)
            if any(g["id"] == s["id"] for g in doc.get("gone") or []):
                _settle_gone(env, pid, doc, leg, time.time())
                _save(TPSL_DIR, pid, doc)
                if any(g["id"] == s["id"] for g in doc["gone"]):
                    continue   # it may have fired: another would close the user's part
            if _did_fire(doc, pid, s["id"]):
                fired = True
            elif s.get("closing") and not _stands(doc, s, own, rows) and (_closed_elsewhere(s) or _may_have_fired_as(env, vsym, pid, doc, s, leg)):
                _save(TPSL_DIR, pid, doc)
                continue
            elif not _stands(doc, s, own, rows):
                _add_stop(env, vsym, pid, doc, own, rows, s["kind"], n, s["sl"], s["tp"], **({"replaces": s["id"]} if s.get("added") else {}))
        except Exception as e:
            if getattr(e, "refused", None) and _as_it_was(doc, s["id"], e):
                _save(TPSL_DIR, pid, doc)
                return _put_back_owed(env, vsym, pid, doc, leg, book_n)
            logging.error(f"coinw {vsym}: SL/TP {s['id']} still not put back ({type(e).__name__}: {e})")
            continue
        doc["owed"] = [o for o in doc["owed"] if o is not s]
        now = s.get("then") and next((o for o in doc.get("stops") or [] if _alike(o, s) and not o.get("stuck") and not o.get("guess")), None)
        if now:
            _behind(pid, doc, now, {**now, **s["then"]}, "")
        for o in doc.get("stops") or []:
            if o.get("replaces") == s["id"] and s.get("added"):
                o.pop("replaces")
        _save(TPSL_DIR, pid, doc)
    back = _missing_over(doc)
    if back:
        _save(TPSL_DIR, pid, doc)
    return back and not (fired and not any(s["sl"] for s in doc.get("stops") or []))   # it fired: _tell_went says what is left


def _standing_ids(doc):
    """Those on record that stand as far as is known: no cancel left for them, or it did nothing (`stuck`)."""
    return {s["id"] for s in doc.get("stops") or [] if s.get("stuck") or not s.get("off")}


def _gave_up(doc):
    """The last SL/TP sent is not recognised and not sent again any more: {since: when it was sent, told: when its owner heard that, kind}."""
    late = doc.get("sent") or {}
    return {"since": late["at"] / 1000, "told": late.get("gave_up_told") or 0, "kind": "both" if late["sl"] and late["tp"] else "sl" if late["sl"] else "tp"} if late.get("tries", 1) >= SENDS_IN_DOUBT and not _left(doc) else None


def note_gave_up_told(pid):
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        if doc.get("sent"):
            _save(TPSL_DIR, pid, {**doc, "sent": {**doc["sent"], "gave_up_told": time.time()}})


def owed_stops(closing=False):
    """The positions with a stop still to be put back (_restore_stops): [{pid, symbol, direction, since, told, gave_up, closing, looked}], seconds;
    told = when their owner was last told there is no stop-loss; closing = a close took one off; looked = when it is known whether that had fired. Not one whose old one still stands (its cancel did nothing, or was
    never sent): owed from when that was seen to be gone. closing: also those a close took off and the list, behind, showed still.
    No network."""
    out = []
    for pid in _names(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        stand = _standing_ids(doc)
        gone = {g["id"]: g["gone_at"] for g in doc.get("gone") or [] if g.get("gone_at")}
        closed = [s["closing"] for s in [*(doc.get("owed") or []), *(doc.get("stops") or [])] if s.get("closing")]
        since = [max(s["since"], gone.get(s["id"], 0)) for s in doc.get("owed") or [] if s["id"] not in stand]
        since += [at for s in doc.get("stops") or [] if closing and s.get("closing") and time.time() - (at := s["closing"]["at"] / 1000) < OFF_LISTED_S]
        if since:
            out.append({"pid": pid, "symbol": f"{doc['instrument']}USDT", "direction": doc.get("direction"),
                        "since": min(since), "told": doc.get("missing_told"), "gave_up": _gave_up(doc),
                        "closing": bool(closed), "looked": max((c["at"] / 1000 + LISTED_BY_S for c in closed if c.get("near")), default=0)})
    return out


def missing_state(env, pid, book_qty, unbooked_since=None):
    """What a position with an owed stop looks like NOW: None = nothing to say, else (reason, unsure). 'missing' = no
    stop-loss covers it — unsure when CoinW's list or positions cannot be read, one sent is not recognised, or the one
    before may have fired (_may_have_fired): nothing is put back until the user has looked.
    'failed' = only a take-profit is gone, or the other stop-losses on it cover all of it. book_qty = book_stop_qty's
    (None: the whole position is Blave's); a book-sized stop counts only while Blave's book holds a contract, less the
    closes since `unbooked_since` (epoch), which may not be in the book yet."""
    doc = _load(TPSL_DIR, pid)
    if not doc.get("owed"):
        return None
    vsym, unsure = doc["instrument"], False
    try:
        current = {str(r["id"]): _pieces(r) for r in _legs(env, vsym, doc["direction"])}.get(pid, 0)
        if current < 1:
            return None
    except Exception as e:
        logging.warning(f"coinw {vsym}: position {pid} not read ({e})")
        current, unsure = None, True
    book_n = 1
    if book_qty is not None:
        book_n = _contracts(vsym, book_qty) - (_landed(pid, current) if current is not None else 0) - (
            _unbooked(pid, unbooked_since * 1000) if unbooked_since is not None else 0)
    owed, rows = doc["owed"], []
    try:
        own, rows = _own(env, pid, doc)
        owed = [s for s in owed if not _stands(doc, s, own, rows)]
    except Exception as e:
        logging.warning(f"coinw {vsym}: SL/TP of position {pid} not read ({e})")
        unsure = True
    open_ = _may_have_fired(doc)   # book_qty leaves out what that one may have closed
    owed = [s for s in owed if s["kind"] == FIXED or book_n >= 1 or s in open_]
    # what is to be told of those that stand, and of one that waits for them: _tell_stuck's
    stuck = any(s.get("stuck") for s in doc.get("stops") or [])
    owed = [s for s in owed if s["id"] not in _standing_ids(doc) and not _did_fire(doc, pid, s["id"]) and not (stuck and s.get("added"))]
    if not owed:
        return None
    covered = sum(r["contracts"] or (current or 0 if r["whole"] else 0) for r in rows if r["sl_price"])
    if not any(s["sl"] for s in owed) or (current and covered >= current):
        return "failed", False
    return "missing", unsure or bool(doc.get("sent")) or any(s in owed for s in open_)


def stuck_stops():
    """The SL/TP of Blave's that did not go when they were cancelled, or could not be brought to size (`behind`):
    [{pid, id, symbol, direction, since, told, less}], seconds; less = made smaller for a close that did not take it all (_smaller_for_close);
    told, said = when their owner last heard of it, and which `change`. No network."""
    return [{"pid": pid, "id": s["id"], "symbol": f"{doc['instrument']}USDT", "direction": doc.get("direction"),
             "since": s.get("stuck") or s.get("behind") or _less(s)["at"] / 1000, "told": s.get("stuck_told"), "said": s.get("stuck_said"),
             "less": bool((c := _less(s)) and c["n"] - _took_since(pid, c["at"]) > (s if s.get("less") else s["to"])["n"])}
            for pid in _names(TPSL_DIR) if (doc := _load(TPSL_DIR, pid)) and not doc.get("over")
            for s in doc.get("stops") or [] if s.get("stuck") or s.get("behind") or _less(s)]


def note_unread(symbol, direction):
    """The list of the SL/TP on that side could not be read just now: since when (doc["unread"]) is kept until one read
    (_own) or forget_unread, and returned. Never raises: it comes on top of a failure, and the next one notes it."""
    since = time.time()
    try:
        with _locked(TPSL_DIR):
            for pid in _names(TPSL_DIR):
                doc = _load(TPSL_DIR, pid)
                if doc.get("instrument") == venue_symbol(symbol) and doc.get("direction") == direction and not doc.get("over"):
                    since = min(since, doc.get("unread") or since)
                    if not doc.get("unread"):
                        _save(TPSL_DIR, pid, {**doc, "unread": time.time()})
    except Exception as e:
        logging.warning(f"coinw {symbol} {direction}: when the SL/TP list stopped reading is not written down ({e})")
    return since


def forget_unread(pid):
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        if doc.pop("unread", None):
            _save(TPSL_DIR, pid, doc)


def unread_lists():
    """[{pid, symbol, direction, since, told}] of the positions whose SL/TP list could not be read last time; told = when the
    owner last heard of each of the stops that may stand there (unread_stops), 0 = never. No network."""
    return [{"pid": pid, "symbol": f"{doc['instrument']}USDT", "direction": doc.get("direction"), "since": doc["unread"],
             "told": [s.get("unread_told") or 0 for s in _maybe_standing(doc)]}
            for pid in _names(TPSL_DIR) if (doc := _load(TPSL_DIR, pid)).get("unread") and not doc.get("over")]


def _maybe_standing(doc):
    """Blave's book-sized stops that stood when last seen. None where one is owed or was sent and not recognised, nor one the user
    was asked to take off: their owner hears of those already."""
    return [] if doc.get("sent") or doc.get("owed") else [s for s in doc.get("stops") or [] if s["kind"] == BOOK and not s.get("stuck_told")]


def unread_stops(env, pid):
    """What to tell of the stops of one of them NOW: [{ids, told, price, kind, stop_qty, maybe_yours, count}], [] when the position is over or none
    is on record. None = the list reads. Raises when the positions cannot be read."""
    doc = _load(TPSL_DIR, pid)
    if not doc:
        return None
    try:
        _tpsl_rows(env, pid)
    except Exception:
        vsym = doc["instrument"]
        if pid not in {str(r["id"]) for r in _legs(env, vsym, doc.get("direction"))}:
            return []
        return _told_as_one([{"id": s["id"], "told": s.get("unread_told") or 0, **{k: x for k, x in _took_yours(vsym, s, s["n"], 0).items() if k != "qty"},
                              **({"maybe_yours": True} if s.get("guess") else {})} for s in _maybe_standing(doc)])
    return None


def over_part(symbol, direction, book_qty):
    """One of Blave's stops there was larger than its part (`book_qty`, coin) when last seen. No network."""
    vsym = venue_symbol(symbol)
    n = _contracts(vsym, book_qty)
    return n >= 1 and any(s["kind"] == BOOK and s["n"] > n for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)).get("instrument") == vsym
                          and d.get("direction") == direction and not d.get("over") for s in d.get("stops") or [])


def unread_over(env, pid, book_qty):
    """What to tell NOW of Blave's stops there that were larger than its part when last seen, the rest of the position being the
    user's: [{ids, told, said, contracts: Blave's part, price, kind, stop_qty, qty, why}], [] = nothing. None = the list reads.
    A `guess` has `maybe_yours` for `why`: Blave does not try it again once the list reads. Raises when the positions cannot be read."""
    doc = _load(TPSL_DIR, pid)
    if not doc:
        return None
    try:
        _tpsl_rows(env, pid)
        return None
    except Exception as e:
        logging.warning(f"coinw {doc['instrument']}: SL/TP of position {pid} not read ({e})")
    size = {str(r["id"]): _pieces(r) for r in _legs(env, doc["instrument"], doc.get("direction"))}.get(pid, 0)
    part = _wanted(doc["instrument"], pid, {"kind": BOOK}, size, book_qty) if size else 0
    if not 0 < part < size or doc.get("sent"):
        return []
    return _told_as_one([
        {"id": s["id"], **({"maybe_yours": True, "said": (s.get("asked") or [None])[-1]} if s.get("guess")
                           else {"told": s.get("over_told") or 0, "said": s.get("told_n"), "why": "unread"}),
         **_shown(doc["instrument"], s["sl"], s["tp"], s["n"], part)}
        for s in doc.get("stops") or [] if s["kind"] == BOOK and s["n"] > part and not s.get("stuck_told")
        and not (s.get("guess") and time.time() - s.get("size_told", 0) < TOLD_AGAIN_S)])


def note_over_told(pid, sid, n):
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        for s in doc.get("stops") or []:
            if s["id"] == sid:
                s.update(over_told=time.time(), told_n=n)
                _save(TPSL_DIR, pid, doc)


def note_unread_told(pid, sid):
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        for s in doc.get("stops") or []:
            if s["id"] == sid:
                s["unread_told"] = time.time()
                _save(TPSL_DIR, pid, doc)


def stuck_state(env, pid, sid, book_qty):
    """What to tell of one of them NOW, None = nothing (gone, or it does no harm): {reason, change, price, kind, stop_qty: what
    it closes, qty, alone: none stands in its place yet}. The first of these that is so, qty = the most Blave's stops there would
    close of the user's part, but where it says else:
    stop_stuck 'closed'  Blave's part is closed.
               'moved'   the rest is the user's and another is to take its place.
               'both'    the position is all Blave's and the one in its place stands at another price.
    stop_short 'stuck'   Blave's stop-losses there close less than its part: qty = its part.
    stop_stuck 'price'   it covers that, at the price it was to leave.
    failed     None      the same two of a take-profit alone: no stop-loss is missing. And the price of one that is `behind`.
                         why 'price' = only its price is the old one: `price`, `kind` of what is to change; 'tp_short' = it closes
                         less than Blave's part, qty.
    One only `behind` closes nothing of theirs while the whole position is Blave's: larger than its part then, it does no harm.
    Not while one that was sent is not recognised: there the user is asked to take none off (unseen_state), or changes them by
    left_state. Raises when CoinW's lists cannot be read. book_qty = book_stop_qty's."""
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        vsym = doc.get("instrument")
        size = {str(r["id"]): _pieces(r) for r in _legs(env, vsym, doc["direction"])}.get(pid, 0) if vsym else 0
        if not size:
            return None
        was = json.dumps(doc, sort_keys=True)
        own, rows = _own(env, pid, doc)
        _note_size(doc, size)
        if json.dumps(doc, sort_keys=True) != was:
            _save(TPSL_DIR, pid, doc)
        s = next((s for s in doc.get("stops") or [] if s["id"] == sid), None)
        if s is None:
            return None
        part = _wanted(vsym, pid, s, size, book_qty) if s["kind"] == BOOK else min(size, s.get("want") or s["n"])
        if doc.get("sent") and (part or not _left(doc)):
            return None
        if s not in own and not (_left(doc) and _as_asked(doc["sent"], rows)):
            return None   # changed by the user: theirs
        has = next(r["contracts"] for r in rows if r["order_id"] == sid)
        kin = [o for o in own if o["kind"] == s["kind"] and o is not s]
        # what waits for this one to go is Blave's part as well
        part = min(size, part + sum(o["n"] for o in doc.get("owed") or [] if o.get("added") and o["kind"] == s["kind"])) if s["kind"] == FIXED else part
        theirs, due = min(has + sum(o["n"] for o in kin), size) - part, _owed_to(doc, s)
        reason, change, n = "stop_stuck", None, max(theirs, 0)
        if theirs > 0:
            change = "moved" if part else "closed"
        elif any(not all(o[k] == s[k] for k in ("sl", "tp")) for o in kin):
            change = "both"
        elif theirs < 0 and s["sl"]:
            reason, change, n = "stop_short", "stuck", part
        elif s["sl"] and due and any(s[k] and s[k] != due[k] for k in ("sl", "tp")):
            change = "price"
        elif theirs < 0 or due and not _alike(s, due):
            reason = "failed"
        else:
            return None
        if not s.get("stuck"):   # no cancel of it was sent
            if change == "closed":
                return None   # cancel_book_stops is about to
            reason, change = ("failed", None) if change == "price" else (reason, change)
        old = {k: s[k] for k in ("sl", "tp") if s[k] and due and s[k] != due[k]}   # at a price that is another by now
        why = reason == "failed" and ("tp_short" if theirs < 0 else old and "price")
        return {"reason": reason, "change": change, "alone": not kin, **_took_yours(vsym, old if why == "price" else s, has, part if why else n),
                **({"why": why} if why else {"contracts": n} if change == "stuck" else {})}


def note_stuck_told(pid, sid, change=None, n=None):
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        for s in doc.get("stops") or []:
            if s["id"] == sid:
                s.update(stuck_told=time.time(), stuck_said=change, **({"told_n": n} if n else {}))
                _save(TPSL_DIR, pid, doc)


def note_missing_told(pid):
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        if doc.get("owed") or doc.get("sent") or doc.get("gone"):
            _save(TPSL_DIR, pid, {**doc, "missing_told": time.time()})


def unseen_stops():
    """The positions with a SL/TP that was sent and is not recognised: [{pid, symbol, direction, since, told, gave_up}], seconds;
    told = when their owner last heard of it. Not one whose stops are the user's to change by now (_left), nor one a stop-loss is owed on (owed_stops
    tells). No network."""
    out = []
    for pid in _names(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        late = doc.get("sent")
        if late and not _left(doc) and not doc.get("over") and not any(s["sl"] and s["id"] not in _standing_ids(doc) for s in doc.get("owed") or []):
            out.append({"pid": pid, "symbol": f"{doc['instrument']}USDT", "direction": doc.get("direction"),
                        "since": late["at"] / 1000, "told": {"missing": doc.get("missing_told"), "resize_unseen": late.get("told")}, "gave_up": _gave_up(doc)})
    return out


def alike_stops():
    """The positions with a SL/TP that may be Blave's or the user's (`guess`), beside another one: [{pid, symbol, direction, since, told}],
    seconds; since when there is one they have not been told of, told = when they last were, 0 = never. No network."""
    return [{"pid": pid, "symbol": f"{d['instrument']}USDT", "direction": d.get("direction"), "since": min(new), "told": d.get("alike_told") or 0}
            for pid in _names(TPSL_DIR) if not (d := _load(TPSL_DIR, pid)).get("over")
            and (new := [s["guess"] for s in _guesses(d) if not s.get("told") and sum(o["kind"] == s["kind"] for o in d["stops"]) > 1])]


def alike_state(env, pid, book_qty):
    """What to tell of them NOW: {price, kind, stop_qty, contracts: what each closes, count: how many are the same, Blave's counted in}.
    None = nothing: one is left, Blave's is another by now, or together they close none of the user's part. Raises when CoinW's lists
    cannot be read. book_qty = book_stop_qty's."""
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        vsym = doc["instrument"]
        size = {str(r["id"]): _pieces(r) for r in _legs(env, vsym, doc["direction"])}.get(pid, 0)
        was = json.dumps(doc, sort_keys=True)
        own = _own(env, pid, doc)[0]
        _note_size(doc, size)
        if json.dumps(doc, sort_keys=True) != was:
            _save(TPSL_DIR, pid, doc)
    for s in _guesses(doc):
        ours, k = [o for o in own if o["kind"] == s["kind"]], "sl" if s["sl"] else "tp"
        kin = [*ours, *_guesses(doc, s["kind"])]
        same = [o for o in kin if o["n"] == s["n"] and all(dec(o.get(x)) == dec(s.get(x)) for x in ("sl", "tp"))]
        # a fixed one is for what its strategy opened, which no book has
        part = (_wanted(vsym, pid, {"kind": BOOK}, size, book_qty) if s["kind"] == BOOK
                else min(size, sum(o["n"] for o in ours) or sum({o["of"]: o["need"] for o in kin}.values())))
        if s["n"] != (part if s["kind"] == BOOK else s["need"]):
            continue   # left_state's: it says how many there are as well
        if len(same) > 1 and part >= 1 and min(size, sum(o["n"] for o in kin if o[k])) > part:
            shown = _shown(vsym, s["sl"], s["tp"], s["n"], s["n"])
            return {**{f: shown[f] for f in ("price", "kind", "stop_qty", "contracts")}, "count": len(same)}
    return None


def note_alike_told(pid):
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        for s in _guesses(doc):
            s["told"] = doc["alike_told"] = time.time()
        if _guesses(doc):
            _save(TPSL_DIR, pid, doc)


def left_stops():
    """The positions with SL/TP Blave does not change: the user's to change (stop_not_there 'kept', stop_is_there), or a `guess`:
    [{pid, symbol, direction, due}]; due = left_state has read another quantity once. Not one a stop-loss is owed on (owed_stops tells). No network."""
    return [{"pid": pid, "symbol": f"{d['instrument']}USDT", "direction": d.get("direction"),
             "due": any(s.get("due") for s in [d.get("sent") or {}, *_guesses(d)]) or any((s.get("asked") or [None])[-1] != 0 and _done_with(pid, s) for s in _guesses(d))}
            for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)) and (_left(d) or _guesses(d)) and not d.get("over")
            and not any(s["sl"] for s in d.get("owed") or [])]


def _wanted(vsym, pid, late, size, book_qty):
    """Contracts the SL/TP should have: Blave's part of the position (book_qty None: all of it), a fixed one's own."""
    if late["kind"] == FIXED:
        return min(late["n"], size)
    return size if book_qty is None else max(0, min(_contracts(vsym, book_qty) - _landed(pid, size), size))


def _figure(x, unit=""):
    return f"{dec(x).normalize():,f}{unit and ' ' + unit}"


def left_state(env, pid, book_qty):
    """What to tell the owner of a stop Blave does not change NOW, None = nothing: {n, change, price, stop_qty,
    qty, kind, unsure} — it is not at the quantity it should have, `n` contracts, on two readings TWO_READS_S apart, and they
    have not been told that number last. Of a `guess` {ids, maybe_yours, count: how many are the same} as well, each at most
    once in TOLD_AGAIN_S; `all` = all of the position is Blave's, and they close less than that. change: 'up' | 'down' (the rest of the position is theirs) | 'down_all' (Blave's
    is all of it) | 'closed' (Blave's is closed, what is left is theirs). unsure: the stop is not in CoinW's list, price
    and stop_qty are what it was sent with. book_qty = book_stop_qty's."""
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        if not _left(doc) and not _guesses(doc):
            return None
        vsym, was, now = doc["instrument"], json.dumps(doc, sort_keys=True), time.time()
        size = {str(r["id"]): _pieces(r) for r in _legs(env, vsym, doc["direction"])}.get(pid, 0)
        own, rows = _own(env, pid, doc)
        late, said = doc.get("sent"), None
        if _left(doc) and size:
            _note_size(doc, size)
            want = _wanted(vsym, pid, late, size, book_qty)
            if want or not any(s["id"] == late.get("replaces") and s.get("stuck") for s in doc.get("stops") or []):   # else stuck_state's
                said = _left_state(vsym, late, next((r for r in rows if r["order_id"] == late.get("replaces")), None), size, want, now,
                                   UNKNOWN_MIN_AGE_S if not want and _as_asked(late, rows) else TWO_READS_S)
        maybe = _guesses(doc) if size and not said and (not doc.get("sent") or _gave_up(doc)) else []   # known soon, unless Blave stopped sending
        if any(s["kind"] == BOOK for s in maybe):   # the most Blave's part can be: one that is gone may not have fired
            from lib import venue_wiring
            most = venue_wiring.book_stop_qty(f"{vsym}USDT", doc["direction"], unknown=False)
        for s in maybe:
            sure = any(o["kind"] == s["kind"] for o in own)
            want = _wanted(vsym, pid, {**s, "n": s["need"]}, size, most if s["kind"] == BOOK else None)
            if not sure and _done_with(pid, s):
                want = 0
            row = next(r for r in rows if r["order_id"] == s["id"])
            has = size if row["whole"] else row["contracts"]
            if s["kind"] == BOOK and (not want or want > row["contracts"] and most != book_qty) or sure and not want < min(row["contracts"], size):
                s.pop("due", None)   # _cancel_own tells; or Blave's own is at its part, and this one closes none of theirs
            elif want == size and (sum(r["contracts"] if not r["whole"] else size for g in maybe for r in rows if r["order_id"] == g["id"] and bool(g["sl"]) == bool(s["sl"])) >= want or now - s.get("short_told", 0) < TOLD_AGAIN_S) or 0 < want < size and now - s.get("size_told", 0) < TOLD_AGAIN_S:
                s.pop("due", None)   # all of it is Blave's: it closes none of theirs
            elif said := _left_state(vsym, s, row, size, want, now, UNKNOWN_MIN_AGE_S if want == size else TWO_READS_S):
                said["all"] = want == size
                alike = [r for g in maybe for r in rows if r["order_id"] == g["id"] and (r["contracts"], r["whole"], dec(r["sl_price"]), dec(r["tp_price"]))
                         == (row["contracts"], row["whole"], dec(row["sl_price"]), dec(row["tp_price"]))]
                said.update(ids=[r["order_id"] for r in alike], maybe_yours=True, **({"count": len(alike)} if len(alike) > 1 else {}))
                break
        if json.dumps(doc, sort_keys=True) != was:
            _save(TPSL_DIR, pid, doc)
    return said


def _shown(vsym, sl, tp, has, want):
    """A stop as its owner is told of it: `has` contracts, for `want` of Blave's. `contracts` = `qty` in the unit CoinW's app takes."""
    return {"price": "/".join(_figure(p) for p in (sl, tp) if p), "kind": "both" if sl and tp else "sl" if sl else "tp",
            "stop_qty": _figure(has * acct.lot(vsym), vsym), "qty": _figure(want * acct.lot(vsym), vsym), "contracts": want}


def _left_state(vsym, late, row, size, want, now, wait):
    has = late["n"] if row is None else size if row["whole"] else row["contracts"]
    told = None if late.get("guess") and want == size else (late.get("asked") or [None])[-1]
    if want in (told, has if row or not late.get("noticed") else None):
        late.pop("due", None)
        return None
    if (late.get("due") or [None])[0] != want:
        late["due"] = [want, now]
    if now - late["due"][1] < wait:   # longer for one Blave takes off itself (cancel_book_stops)
        return None
    sl, tp = (late["sl"], late["tp"]) if row is None else (row["sl_price"], row["tp_price"])
    before = has if row or told is None else told
    return {"n": want, "change": "closed" if not want else "up" if want > before else "down" if size > want else "down_all",
            **_shown(vsym, sl, tp, has, want), "unsure": row is None}


def note_left_told(pid, said):
    """said = left_state's. unsure: what they were told of is the unrecognised one."""
    with _locked(TPSL_DIR):
        doc, now = _load(TPSL_DIR, pid), time.time()
        for late in [s for s in _guesses(doc) if s["id"] in said["ids"]] if said.get("ids") else [doc["sent"]] if doc.get("sent") else []:
            late.pop("due", None)
            if said.get("all"):
                late["short_told"] = now
            else:
                late.update(asked=[*(late.get("asked") or []), said["n"]], **({"noticed": True} if said["unsure"] else {}), **({"size_told": now} if said["n"] else {}))
            _save(TPSL_DIR, pid, doc)


def changed_stops():
    """The positions where the user took a stop of Blave's off or changed it in the app: [{pid, symbol, direction, due}]; due = it has not
    been looked at since, or its price is not said to be back. No network."""
    out = []
    for pid in _names(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        bare, edited = doc.get("bare") or {}, doc.get("edited") or {}
        if (bare or edited.get("was")) and not doc.get("over"):
            out.append({"pid": pid, "symbol": f"{doc['instrument']}USDT", "direction": doc.get("direction"),
                        "due": bool(edited.get("was")) or any((bare.get("said") or {}).get(k) != bare[k] for k in ("change", "n"))})
    return out


def changed_state(env, pid, book_qty):
    """What to tell of them NOW: [{reason, change, price, kind, stop_qty, qty, contracts}]. book_qty = book_stop_qty's.
    'no_stop_by_user'  'cancelled' | 'resized': Blave's part, qty, is not covered by the stop they changed (`lacks` contracts; one that is
                       the user's own does not count, unless all of them cover the whole position), and none is placed for it. stop_qty = what
                       the stop was, or is now. Said again when it is taken off as well, or lacks more than they were told; covered = begun anew.
    'larger_by_user'   'down': the stop they set to more than Blave's part had (stop_qty) stands beside the user's own, and Blave's part, qty, has got
                       smaller since: it closes some of theirs. Once in the life of a stop; not when they set it, nor once Blave's part is
                       closed (_theirs_left).
    'price_put_back'   a price they changed, `user_price`, is the strategy's again: price. Once in TOLD_AGAIN_S.
    Raises when CoinW's lists cannot be read."""
    with _locked(TPSL_DIR):
        doc, now, out = _load(TPSL_DIR, pid), time.time(), []
        vsym, was = doc["instrument"], json.dumps(doc, sort_keys=True)
        size = {str(r["id"]): _pieces(r) for r in _legs(env, vsym, doc["direction"])}.get(pid, 0)
        own, rows = _own(env, pid, doc)
        part = _wanted(vsym, pid, {"kind": BOOK}, size, book_qty)
        bare, edited = doc.get("bare"), doc.get("edited") or {}
        if bare and part < 1:
            doc.pop("bare")
        elif bare and not any(doc.get(k) for k in ("sent", "owed", "gone")):
            closes = {r["order_id"]: size if r["whole"] else r["contracts"] for r in rows if r["sl_price"]}
            has, said = closes.get(bare.get("id"), 0), bare.get("said") or {}
            lacks = 0 if sum(closes.values()) >= size else max(0, part - has)
            if bare["change"] == "resized" and all(r["order_id"] != bare.get("id") for r in rows):
                doc.pop("bare")   # it fired: what is left of Blave's part is said with that
            elif not lacks:
                bare["said"] = {"change": bare["change"], "n": bare["n"], "lacks": 0}
                stop, row = (next((s for s in l if s[i] == bare["id"]), None) for l, i in ((doc.get("stops") or [], "id"), (rows, "order_id")))
                if stop and row and not row["whole"] and has > stop["n"]:   # more than Blave had it at
                    bare["top"] = top = max(part, bare.get("top") or stop["n"])   # the most Blave's part has been beside it
                    if part < min(top, has) and part < size and not stop.get("larger_told") and now - bare["since"] >= UNKNOWN_MIN_AGE_S:
                        out.append({"reason": "larger_by_user", "change": "down", **_shown(vsym, row["sl_price"], row["tp_price"], has, part)})
            elif lacks > (said.get("lacks", 0) if said.get("change") == bare["change"] else 0) and now - bare["since"] >= UNKNOWN_MIN_AGE_S:
                shown = next((r for r in rows if r["order_id"] == bare.get("id") and r["sl_price"]), {"sl_price": bare["sl"], "tp_price": bare["tp"]})
                out.append({"reason": "no_stop_by_user", "change": bare["change"], "lacks": lacks,
                            **_shown(vsym, shown["sl_price"], shown["tp_price"], has or bare["n"], part)})
        if edited.get("was"):
            back = next((s for s in own if all(s[k] == edited[k] for k in ("sl", "tp"))), None)
            if back and now - edited["told"] >= TOLD_AGAIN_S:
                out.append({"reason": "price_put_back", "change": None, "user_price": "/".join(_figure(p) for p in edited["was"].values() if p),
                            **_shown(vsym, back["sl"], back["tp"], back["n"], back["n"])})
            elif back or not own and not doc.get("owed"):
                edited.pop("was")
        if json.dumps(doc, sort_keys=True) != was:
            _save(TPSL_DIR, pid, doc)
    return out


def note_changed_told(pid, said):
    """said = changed_state's."""
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        if said["reason"] == "price_put_back":
            doc["edited"] = {"told": time.time()}
        elif said["reason"] == "larger_by_user":
            for s in doc.get("stops") or []:
                if s["id"] == (doc.get("bare") or {}).get("id"):
                    s["larger_told"] = time.time()
        elif doc.get("bare"):
            doc["bare"]["said"] = {"change": said["change"], "n": doc["bare"]["n"], "lacks": said["lacks"]}
        _save(TPSL_DIR, pid, doc)


def larger_stops():
    """The positions with a book-sized stop Blave would bring to size, which it does not while orders are held: [{pid, symbol, direction, stops: [(coins it closes, Blave's part when
    their owner was last told so by note_larger_told, or None)]}]. Not one they set to more themselves ('larger_by_user'). No network."""
    out = []
    for pid in _names(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        if stops := [] if doc.get("over") else _book_sized(doc):
            out.append({"pid": pid, "symbol": f"{doc['instrument']}USDT", "direction": doc.get("direction"),
                        "stops": [(_coin(doc["instrument"], s["n"]), s.get("larger_paused") and _coin(doc["instrument"], s["larger_paused"])) for s in stops]})
    return out


def _book_sized(doc):
    return [s for s in _maybe_standing(doc) if not s.get("guess") and not s.get("stuck") and s["id"] != (doc.get("bare") or {}).get("id")]


def larger_state(env, pid, book_qty):
    """Which of them close more than Blave's part NOW, beside a part of the user's own: [{ids, price, kind, stop_qty, qty, contracts, unsure}], not one told at this size of Blave's part.
    unsure: CoinW's list cannot be read, stop_qty is what it was placed with. Raises when the positions cannot be read. book_qty = book_stop_qty's."""
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        vsym, was = doc["instrument"], json.dumps(doc, sort_keys=True)
        size = {str(r["id"]): _pieces(r) for r in _legs(env, vsym, doc["direction"])}.get(pid, 0)
        part = _wanted(vsym, pid, {"kind": BOOK}, size, book_qty)
        if not 0 < part < size:
            return []
        try:
            rows = {r["order_id"]: r for r in _own(env, pid, doc)[1]}
        except Exception as e:
            logging.warning(f"coinw {vsym}: SL/TP of position {pid} not read ({e})")
            doc, rows = json.loads(was), None
        out = []
        for s in _book_sized(doc):
            row = None if rows is None else rows.get(s["id"])
            if rows is not None and row is None:
                continue
            has = s["n"] if row is None else size if row["whole"] else row["contracts"]
            if has > part and s.get("larger_paused") != part:
                out.append({"ids": [s["id"]], **_shown(vsym, *((s["sl"], s["tp"]) if row is None else (row["sl_price"], row["tp_price"])), has, part), "unsure": row is None})
        if json.dumps(doc, sort_keys=True) != was:
            _save(TPSL_DIR, pid, doc)
    return out


def note_larger_told(pid, said=None):
    """said = one of larger_state's; None: Blave's part covers them again, the next time is another."""
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        for s in doc.get("stops") or []:
            if said is None:
                s.pop("larger_paused", None)
            elif s["id"] in said["ids"]:
                s["larger_paused"] = said["contracts"]
        _save(TPSL_DIR, pid, doc)


def stops_in_doubt():
    """What to ask the user about: [{symbol, direction, sl, tp, qty, sent_at}] of every SL/TP that was sent and is not
    recognised, one they have already looked at included. No network."""
    return [{"symbol": f"{d['instrument']}USDT", "direction": d.get("direction"), "sl": s["sl"], "tp": s["tp"],
             "qty": _coin(d["instrument"], s["n"]), "sent_at": s["at"] / 1000}
            for pid in _names(TPSL_DIR) if (d := _load(TPSL_DIR, pid)) and not d.get("over")
            for s in ([d["sent"]] if d.get("sent") else _may_have_fired(d))]


def _earlier(own, late):
    """What Blave sent `late` in the place of still stands: None = nothing does, 'no_stop_loss' = it has none and `late`
    did, else 'stands'."""
    old = next((s for s in own if s["id"] == late.get("replaces")), None)
    return old and ("no_stop_loss" if late["sl"] and not old["sl"] else "stands")


def unseen_state(env, pid, book_qty, gave_up=None):
    """What to tell of an unrecognised SL/TP NOW: None = nothing, 'missing' = the position may have no stop-loss,
    'resize_unseen' = the one before it still stands, so there may be two (only when the size had to follow: whoever asked
    for another price has the exception), 'failed' = it was a take-profit alone; these two also once it is not sent again any more (gave_up). book_qty = book_stop_qty's."""
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        vsym = doc.get("instrument")
        if not doc.get("sent"):
            return None
        own = doc.get("stops") or []
        try:
            if not any(str(r["id"]) == pid for r in _legs(env, vsym, doc["direction"])):
                return None
            was = json.dumps(doc, sort_keys=True)
            own = _own(env, pid, doc)[0]
            if json.dumps(doc, sort_keys=True) != was:
                _save(TPSL_DIR, pid, doc)
        except Exception as e:
            logging.warning(f"coinw {vsym}: SL/TP of position {pid} not read ({e})")
    late = doc.get("sent")
    if not late or late["kind"] == BOOK and book_qty is not None and _contracts(vsym, book_qty) < 1:
        return None
    if _earlier(own, late) == "stands":
        return "resize_unseen" if late.get("resize") or gave_up else None
    return "missing" if late["sl"] else "failed" if gave_up else None


def note_unseen_told(pid):
    with _locked(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        if doc.get("sent"):
            _save(TPSL_DIR, pid, {**doc, "sent": {**doc["sent"], "told": time.time()}})


def stop_not_there(env, symbol, direction):
    """The user has looked at the position in the CoinW app and says the SL/TP Blave sent last is not on it — only on
    their word: one that does stand would then stand twice. Sends nothing. Read once more first: recognised or fired after
    all, that is what it was; one like it that may as well be the user's is 'seen' ('cleared' with an earlier one of Blave's
    beside it); a send under two minutes old raises and leaves it in doubt. Returns [{sl, tp, qty, result, standing, now}], sl / tp / qty of the one asked about, standing =
    Blave's SL/TP that are on the position [{sl, tp, qty}], now = the quantity one should have ('kept' and 'seen' only):
    'found' | 'fired' |
    'put_back': the reconciler places it in its next round, not while orders are held |
    'cleared': the earlier one still stands and follows the size again; for another price call place_protective_orders |
    'no_stop_loss': only a take-profit stands and nothing is placed by itself: place_protective_orders, if they want one |
    'kept': the earlier one still stands, and this is the second time in a row on this position — not sent again: Blave does
    not change it any more, the user does.
    [] = nothing was in doubt."""
    return _answered(env, symbol, direction, False)


def stop_is_there(env, symbol, direction):
    """The user has looked and says it IS on the position: no more notices that it may be missing, nothing sent. Blave
    still cannot change or cancel it: that is the user's from here on, the earlier one's too. Returned like stop_not_there's: 'seen', or 'found' | 'fired' when Blave can tell by now."""
    return _answered(env, symbol, direction, True)


def _answered(env, symbol, direction, there):
    vsym, out = venue_symbol(symbol), []
    with _locked(TPSL_DIR):
        legs = {str(r["id"]): r for r in _legs(env, vsym, direction)}
        for pid in _names(TPSL_DIR):
            doc = _load(TPSL_DIR, pid)
            late = doc.get("sent")
            if doc.get("instrument") != vsym or doc.get("direction") != direction or pid not in legs:
                continue
            if not late:
                out += [] if there else _said_off(env, vsym, pid, doc, legs[pid])
                continue
            own, rows = _own(env, pid, doc)
            now, maybe = None, [s for s in _guesses(doc) if s["of"] == late["at"]]
            result = None if doc.get("sent") else "found"
            if maybe:   # one is listed that may be it: Blave changes its own that stands, if there is one, and never that one
                result = "cleared" if any(s["kind"] == late["kind"] for s in own) else "seen"
                now = _now_wanted(vsym, direction, pid, late, _pieces(legs[pid])) if result == "seen" else None
                for s in maybe if now is not None else ():
                    s["asked"] = [*(s.get("asked") or []), now]   # the caller tells them this number now
            if not result:
                _settle_gone(env, pid, doc, legs[pid], time.time())
                result = None if doc.get("sent") else "fired"
            _save(TPSL_DIR, pid, doc)   # what _settle_gone found to have fired is written down already
            if not result:
                if there:
                    result = "seen"
                    late["seen"] = True
                    doc["owed"] = [s for s in doc.get("owed") or [] if not _covered(late, s)]
                    _missing_over(doc)
                    for s in doc.get("gone") or []:
                        if s["id"] == late.get("replaces"):
                            s["left"] = True
                else:
                    result = _not_there(vsym, doc, own, late)
                if _left(doc):
                    now = _now_wanted(vsym, direction, pid, late, _pieces(legs[pid]))
                    if now is not None and any(r["order_id"] == late.get("replaces") for r in rows):
                        late["asked"] = [*(late.get("asked") or []), now]   # the caller tells them this number now
                _save(TPSL_DIR, pid, doc)
                guard.audit("coinw_stop_answered_for", instrument=vsym, position_id=pid, contracts=late["n"], result=result)
            out.append({"sl": late["sl"], "tp": late["tp"], "qty": _coin(vsym, late["n"]), "result": result,
                        **({"now": _coin(vsym, now)} if now is not None else {}),
                        "standing": [{"sl": s["sl"], "tp": s["tp"], "qty": _coin(vsym, s["n"])} for s in own]})
    return out


def _said_off(env, vsym, pid, doc, leg):
    """The user says there is no stop on the position, and the last one of Blave's went without a word of how: with no
    stop's close listed that is not accounted for, it was taken off, and the owed one is put back."""
    asked = _may_have_fired(doc)
    if not asked:
        return []
    own = _own(env, pid, doc)[0]
    _settle_gone(env, pid, doc, leg, time.time())
    _save(TPSL_DIR, pid, doc)
    used = _fired_ids(vsym, doc["direction"])
    for s in _may_have_fired(doc):
        if any(_by_stop(r) and str(r.get("orderId")) not in used and _ms(r) >= s.get("at", 0) - 5000
               for r in _closing(_stop_events(env, vsym)[0], pid)):
            raise CoinwError(f"coinw {vsym}: a stop closed part of this position and CoinW does not say which one — nothing "
                             f"changed, ask again in a minute")
        doc["gone"] = [g for g in doc["gone"] if g["id"] != s["id"]]
    _save(TPSL_DIR, pid, doc)
    out = [{"sl": s["sl"], "tp": s["tp"], "qty": _coin(vsym, s["n"]), "result": "fired" if _did_fire(doc, pid, s["id"]) else "put_back",
            "standing": [{"sl": o["sl"], "tp": o["tp"], "qty": _coin(vsym, o["n"])} for o in own]} for s in asked]
    guard.audit("coinw_stop_answered_for", instrument=vsym, position_id=pid, result=",".join(o["result"] for o in out))
    return out


def _now_wanted(vsym, direction, pid, late, size):
    """Contracts the one in doubt should have now. That an exit asks about this very one does not make Blave's part smaller."""
    from lib import venue_wiring
    sym = f"{vsym}USDT"
    try:
        qty = venue_wiring.book_stop_qty(sym, direction, unknown=False)
        if qty is not None:
            qty = max(0.0, qty - sum(s["qty"] for s in _unknown_stops(vsym, direction, venue_wiring._book_since(sym, direction)) if s["id"] != f"send{late['at']}"))
        return _wanted(vsym, pid, late, size, qty)
    except Exception as e:
        logging.warning(f"coinw {vsym}: Blave's part of position {pid} not read ({e})")
        return None


def _not_there(vsym, doc, own, late):
    if time.time() - late["at"] / 1000 < UNKNOWN_MIN_AGE_S:
        raise CoinwError(f"coinw {vsym}: that SL/TP was sent less than {UNKNOWN_MIN_AGE_S} s ago — nothing changed, look "
                         f"again after that")
    earlier = _earlier(own, late)
    if earlier == "stands" and doc.get("resent"):
        late["kept"] = True
        return "kept"
    _no_doubt(doc)
    if earlier == "stands":
        doc["resent"] = True
        return "cleared"
    if earlier:
        if "missing_told" in doc:
            doc["missing_told"] = 0
        return earlier
    _owe_late(doc, late)
    doc["owed"] = [{**s, "promised": True} if _alike(late, s) else s for s in doc["owed"]]
    doc["missing_told"] = 0   # told that it stands once it does; and at once, not in 6 hours, when it fails again
    return "put_back"


def _owe_late(doc, late):
    owed = [s for s in doc.get("owed") or [] if s["id"] != late.get("replaces")]
    if not any(_alike(late, s) for s in owed):
        owed = [*owed, {**{k: late[k] for k in ("kind", "n", "sl", "tp")}, "id": f"sent{late['at']}", "since": time.time()}]
    doc["owed"] = owed


def _never_came(env, vsym, pid, doc, now):
    """The SL/TP in doubt is known not to be there, nor to have fired: UNKNOWN_MIN_AGE_S after its send, CoinW's list read
    twice on end (TWO_READS_S apart) without one of its price and quantity, or one made when it was sent; no close by a stop
    listed since the send but by one of the user's; and all that the position lost since is Blave's or closed by them on a
    listed row. Anything of that not read = it waits, and an unread list begins the two anew."""
    late = doc["sent"]
    try:
        rows = _own(env, pid, doc)[1]
    except Exception as e:
        logging.warning(f"coinw {vsym}: whether the last SL/TP is there is not read ({e})")
        return False
    if doc.get("sent") is not late or _left(doc) or doc.get("blind"):   # blind: the list went without one that stood, and has shown none since
        return False
    known = {s["id"] for k in ("stops", "gone") for s in doc.get(k) or []} | set(late["before"])
    if any(r["order_id"] not in known and (_same(r, late) or r["made"] is None or _then(r, late)) for r in rows):   # listed with another price: may be it
        _absent.pop(str(pid), None)
        return False
    if _absent.get(str(pid), (0,))[0] != late["at"]:
        _absent[str(pid)] = late["at"], now
    if now - _absent[str(pid)][1] < TWO_READS_S or now - late["at"] / 1000 < UNKNOWN_MIN_AGE_S:
        return False
    base = late.get("base")
    if not base or late.get("based"):
        return False
    try:
        events, whole = _stop_events(env, vsym)
        leg = next((r for r in _legs(env, vsym, doc["direction"]) if str(r["id"]) == str(pid)), None)
        since = min(late["at"], base["at"]) - 5000
        if not leg or None in (base["closed"], _closed(leg)) or not (whole or min(map(_ms, events), default=now * 1000) < since):
            return False
        fired = _load(FIRED_DIR, _fired_name(vsym, doc["direction"])).get("rows") or []
        closes = (_load(CLOSES_DIR, pid).get("closes") or {}).values()
        if any(r.get("state") in ("sent", "unknown") and r["sent_ms"] >= since for r in closes):
            return False
        own = {str(r.get("order_id")) for r in closes} | {str(r["id"]) for r in fired}
        rest = [r for r in _closing(events, pid) if _ms(r) >= since and str(r.get("orderId")) not in own]
        others = set(late["before"]) - {s["id"] for k in ("stops", "gone", "lately") for s in doc.get(k) or []}   # the user's own
        if any(str(r.get("liquidateBy")).lower() != "manual" and r.get("made_by") not in others for r in rest):
            return False
        by_hand = sum(_filled(r) for r in rest if _ms(r) >= base["at"] - 5000)
        return _went(pid, base, leg, fired) <= max(by_hand, late.get("settled", 0) + late.get("taken", 0))
    except Exception as e:
        logging.warning(f"coinw {vsym}: whether the last SL/TP fired is not read ({e})")
        return False


def _send_again(vsym, pid, doc):
    """The one in doubt never came: owed, so this round places it again. Its first send is kept in mind (doc["lost"])."""
    late, own = doc["sent"], doc.get("stops") or []
    old = next((s for s in own if s["id"] == late.get("replaces")), None)
    doc["sent"], doc["tries"] = None, late.get("tries", 1)
    doc["lost"] = [*(doc.get("lost") or []), {k: v for k, v in late.items() if k not in ("resize", "lost_since")}]
    if old:
        _owe(doc, old, {k: late[k] for k in ("kind", "n", "sl", "tp")})
    else:
        _owe_late(doc, late)
    _save(TPSL_DIR, pid, doc)
    guard.audit("coinw_stop_sent_again", instrument=vsym, direction=doc.get("direction"), position_id=pid, contracts=late["n"])


def resize_protective_orders(env, symbol, direction, book_qty=None, at_most=None):
    """Bring Blave's SL/TP on one side to size: book-sized ones to min(book_qty, the position) — book_qty None leaves
    them — fixed ones down to the position when they are over it. at_most = Blave's coin there when book_qty is 0 because all of
    it may have closed: one larger than that would close the user's, and comes down to it. Returns [(old id, new id)]."""
    vsym = venue_symbol(symbol)
    out = []
    at = int(time.time() * 1000)
    legs = {str(r["id"]): r for r in _legs(env, vsym, direction)}
    size = {i: _pieces(r) for i, r in legs.items()}
    with _locked(TPSL_DIR):
        for pid in _names(TPSL_DIR):
            doc = _load(TPSL_DIR, pid)
            if doc.get("instrument") != vsym or doc.get("direction") != direction or pid not in size:
                continue
            book_n = None if book_qty is None else _contracts(vsym, book_qty) - _landed(pid, size[pid])
            if doc.get("sent") and (doc["sent"]["kind"] == FIXED or (book_n or 0) >= 1):
                if doc["sent"].get("tries", 1) < SENDS_IN_DOUBT and _never_came(env, vsym, pid, doc, time.time()):
                    _send_again(vsym, pid, doc)
                else:
                    _save(TPSL_DIR, pid, doc)
            if doc.get("owed") and _put_back_owed(env, vsym, pid, doc, legs[pid], book_n):
                _tell(symbol, direction, "restored")
            was = json.dumps(doc, sort_keys=True)
            own = _own(env, pid, doc)[0]
            if doc.get("sent") or _guesses(doc) or any(s.get("stuck") or s.get("off") or s.get("behind") for s in own):
                _note_size(doc, size[pid])
            for s in doc.get("stops") or []:
                if s.get("off"):   # still listed, and its position was read before the list
                    s["off"] = _base(legs[pid], at)
            if _late(doc):
                if not any("odd" in s for s in doc.get("gone") or []):
                    _new_base(pid, _late(doc), legs[pid], _load(FIRED_DIR, _fired_name(vsym, direction)).get("rows") or [], at)
            if json.dumps(doc, sort_keys=True) != was:
                _save(TPSL_DIR, pid, doc)
            own = _one_each(env, vsym, pid, doc, own)   # recognised late, or a cut-short swap's
            late = doc.get("sent") or {}
            for s in own:
                due = _owed_to(doc, s)
                want = min((due or s)["n"], size[pid])
                if s["kind"] == BOOK:
                    if book_n is None:
                        continue
                    want = min(book_n, size[pid])
                    if book_n < 1 and at_most:
                        due, want = None, min(s["n"], size[pid], max(0, _contracts(vsym, at_most) - _landed(pid, size[pid])))
                if want < 1 or want == s["n"] and (due is None or _alike(s, due)):
                    if want >= 1 and (s.get("stuck") or s.get("behind")):   # Blave's part is back at what it is for
                        _as_wanted(s)
                        doc["owed"] = [o for o in doc.get("owed") or [] if o["id"] != s["id"]]
                        _save(TPSL_DIR, pid, doc)
                    continue   # none left in the book: cancel_book_stops, once it reads so twice
                if _left(doc):
                    continue   # theirs to change in the app
                try:
                    out.append((s["id"], _swap(env, vsym, pid, doc, s, want, size[pid])["id"]))
                    if s["kind"] == BOOK:
                        _not_over_share(env, vsym, pid, doc, want)
                except StopUnrecognised:
                    if not doc["sent"].get("resize"):
                        doc["sent"]["resize"] = True
                        _save(TPSL_DIR, pid, doc)
                    raise
            if any(s.get("added") for s in doc.get("owed") or []) and _put_back_owed(env, vsym, pid, doc, legs[pid], book_n):
                _tell(symbol, direction, "restored")   # what it waited for may just have gone
            # told that it may have none (one sent was not recognised): it is, or the user has said, and one stands
            if not doc.get("sent") and any(s["sl"] for s in doc.get("stops") or []) and _missing_over(doc):
                _save(TPSL_DIR, pid, doc)
                _tell(symbol, direction, "restored")
    return out


def _standing(env, pid):
    """Blave's stops on a position right before a close of it, or what may be one where none is: that it stands for Blave's part
    is what counts. [] when it placed none or they cannot be read."""
    try:
        doc = _load(TPSL_DIR, pid)
        own = _own(env, pid, doc)[0]
        return [*own, *(o for o in doc.get("owed") or [] if o.get("closing") and o["id"] not in {s["id"] for s in own}), *({k: s["need" if k == "n" else k] for k in ("id", "kind", "n", "sl", "tp", "at")}
                        for s in _guesses(doc) if not any(o["kind"] == s["kind"] for o in own))]
    except Exception as e:
        logging.warning(f"coinw: SL/TP of position {pid} not read before a close ({e})")
        return []


def _unbooked(pid, since_ms):
    """Contracts Blave's own closes of a position took since."""
    return sum(int(r.get("filled") or 0) for r in (_load(CLOSES_DIR, pid).get("closes") or {}).values()
               if r.get("state") == "done" and r["sent_ms"] >= since_ms)


def _book_left(vsym, direction, pid, sent_ms):
    """Contracts of the position that are Blave's after the close sent at sent_ms, which its book does not have yet; nor
    the earlier ones of an execution still running. None = self_ledger is off: all of them."""
    from lib import venue_wiring
    qty = venue_wiring.book_stop_qty(f"{vsym}USDT", direction)
    if qty is None:
        return None
    since = venue_wiring.unbooked_since(f"{vsym}USDT")
    return _contracts(vsym, qty) - _unbooked(pid, min(sent_ms, since * 1000 if since else sent_ms))


def _restore_stops(env, symbol, direction, pid, before, left, sent_ms):
    """CoinW takes off orders that would close more than the position holds; a stop may be among them. One of Blave's
    that stood before this close and is gone after it is put back at what is left — a book-sized one at what is left of
    Blave's. One that cannot be is written down as
    owed: tried again every round (_put_back_owed), told by lib.venue_wiring.tell_missing_stops. Not one that this close left standing beside
    the user's contracts (`stays`, _smaller_for_close): CoinW has no reason to take that off, so it fired or the user did. doc["gone"], until that is
    known. Never raises: the close is done."""
    before = [s for s in before if not (s.get("stays") and not s.get("closing") and s["n"] <= left)] if left >= 1 else before
    if not before:
        return
    vsym = venue_symbol(symbol)
    if left < 1:   # Blave's own close ended the position: none of them fired (sweep_orphan_stops takes them off)
        with _locked(TPSL_DIR):
            _save(TPSL_DIR, pid, {**_load(TPSL_DIR, pid), "over": True})
        return
    gone = before   # until the list is read

    def owe(doc, stops):
        ids = {s["id"] for s in stops}   # taken off, not fired: the position is what this close left
        doc.update(instrument=vsym, direction=direction, owed=[*(doc.get("owed") or []), *({**s, "since": time.time()} for s in stops)],
                   **{k: [s for s in doc.get(k) or [] if s["id"] not in ids] for k in ("stops", "gone")})
    try:
        with _locked(TPSL_DIR):
            leg = next((r for r in _legs(env, vsym, direction) if str(r["id"]) == pid), None)
            if not leg or _pieces(leg) < left:
                return   # something else closed too (the stop itself?): not this close's doing
            doc = _load(TPSL_DIR, pid)
            own, rows = _own(env, pid, doc)
            off = [s for s in before if s["id"] not in {r["order_id"] for r in rows}]
            ids = {s["id"] for s in off}
            doc["gone"] = [s for s in doc.get("gone") or [] if s["id"] not in ids]
            # as it was to become, not one that was to go anyway
            gone = [{**s, **{k: v for k, v in (_owed_to(doc, s) or {}).items() if k in ("n", "sl", "tp", "was")}} for s in off if not s.get("drop")]
            doc["owed"] = [s for s in doc.get("owed") or [] if s["id"] not in ids]
            book_n = _book_left(vsym, direction, pid, sent_ms) if any(s["kind"] == BOOK for s in gone) else None
            for s in list(gone):
                n = min(s["n"], left, book_n) if s["kind"] == BOOK and book_n is not None else min(s["n"], left)
                if n < 1 or s.get("closing") and _may_have_fired_as(env, vsym, pid, doc, s, leg):   # the rest is the user's (cancel_book_stops takes it off once the book says so too), or may be
                    owe(doc, [s])
                    _save(TPSL_DIR, pid, doc)
                    gone.remove(s)
                    continue
                _put_on_again(env, vsym, pid, doc, own, rows, s, n, leg)
                gone.remove(s)
                own, rows = _own(env, pid, doc)
    except Exception as e:
        logging.error(f"coinw {vsym}: SL/TP gone after a close and not put back ({type(e).__name__}: {e})")
        try:
            with _locked(TPSL_DIR):
                doc = _load(TPSL_DIR, pid)
                owe(doc, gone)
                _save(TPSL_DIR, pid, doc)
        except Exception as e2:
            logging.error(f"coinw {vsym}: … and not written down to try again ({e2})")
            if any(s["sl"] for s in gone):
                _tell(symbol, direction, "missing", e, unsure=True)   # the one line that promises no retry


def _tell(symbol, direction, reason, err=None, unsure=None, stop=None, change=None):
    """False = nobody was told."""
    try:
        from lib import venue_wiring
        vid = venue_wiring.detect_venue(venue_wiring.read_env()) or "coinw"
        return venue_wiring.sent_alert(vid, symbol, direction, reason, change, err, unsure=unsure, stop=stop,
                                       paused=reason == "missing" and venue_wiring.orders_paused(vid) or None)
    except Exception as e:
        logging.warning(f"coinw {symbol}: SL/TP notice not sent ({e})")
        return False


def _note_more(symbol, direction, qty):
    """Another lot on a position with a fixed `guess` (_done_with). Never raises: the entry is filled, its stop comes next."""
    try:
        vsym = venue_symbol(symbol)
        with _locked(TPSL_DIR):
            for pid in _names(TPSL_DIR):
                doc = _load(TPSL_DIR, pid)
                if doc.get("instrument") == vsym and doc.get("direction") == direction and _guesses(doc, FIXED):
                    for s in _guesses(doc, FIXED):
                        s["more"] = s.get("more", 0) + int(_contracts(vsym, qty))
                    _save(TPSL_DIR, pid, doc)
    except Exception as e:
        logging.warning(f"coinw {symbol}: another lot not noted ({type(e).__name__}: {e})")


def open_position(env, symbol, direction, qty, sl_price=None, tp_price=None, client_order_id=None):
    """Confirmed market entry, then a stop-loss / take-profit of exactly what filled (two steps: a naked window of one
    round trip; ProtectionFailed if they don't verify). Added beside any earlier one on the position."""
    entry = place_market_order(env, symbol, direction, qty, client_order_id=client_order_id)
    if entry is False:
        return False
    _note_more(symbol, direction, entry["executed_qty"])
    protection = {}
    if sl_price is not None or tp_price is not None:
        protection = place_protective_orders(env, symbol, direction, sl_price=sl_price, tp_price=tp_price,
                                             qty=entry["executed_qty"], _add=True, _after_entry=True)
    return {"entry": entry, "protection": protection}


def _may_be_there(env, pid, doc, live):
    """Not listed twice over, and no other position on that side is (that list reads: this one is over): more was opened on it than closed, or the history does not read, or
    knows nothing of it. Its stops stay until Blave's part is off the book, which follows after portfolio._UNLISTED_S and which its owner is told: a position that is over
    needs none taken off, and one that is there would have none."""
    if _beside_listed(doc, live):
        return False
    try:
        rows = [r for r in _position_events(env, doc["instrument"])[0] if str(r.get("openId")) == str(pid)]
        if rows and not _unlisted_waits(pid, {"at": time.time()}, rows, time.time()):
            return False
    except Exception as e:
        logging.warning(f"coinw: whether position {pid} is over is not known ({type(e).__name__}: {e}) — its SL/TP stay")
    return _blaves_left(doc["instrument"], doc.get("direction"), pid, busy=True, off=1) != 0


def _beside_listed(doc, live):
    return any(str(r.get("instrument")).upper() == doc["instrument"] and str(r.get("direction")).lower() == doc.get("direction") for r in live.values())


def gone_stops():
    """The positions with a stop-loss that is not listed any more, or was sent while the list showed none (`blind`), and of which it is not known yet what became: [{pid, symbol, direction, since, told}], seconds; told = when
    their owner last heard that there may be none. No network."""
    out = []
    for pid in _names(TPSL_DIR):
        doc = _load(TPSL_DIR, pid)
        since = [s["gone_at"] for s in doc.get("gone") or [] if s["kind"] == BOOK and s.get("sl") and s.get("gone_at") and not s.get("past") and not s.get("asked")]
        if doc.get("blind") and (doc.get("sent") or {}).get("sl") and doc["sent"]["kind"] == BOOK:   # sent while the list showed none at all: it may stand
            since.append(doc["sent"]["at"] / 1000)
        if since and not doc.get("over"):
            out.append({"pid": pid, "symbol": f"{doc['instrument']}USDT", "direction": doc.get("direction"), "since": min(since), "told": doc.get("missing_told") or 0})
    return out


def _tell_unknown_end(pid, now):
    """A position is not listed, whether it is over cannot be read, and its stop-loss has not been listed for as long as an unlisted one is waited for: it may stand without
    one, and only the user can see it. Never raises."""
    from lib import portfolio, venue_wiring
    try:
        doc = _load(TPSL_DIR, pid)
        since = [s["gone_at"] for s in doc.get("gone") or [] if s.get("sl") and s.get("gone_at") and not s.get("past")]
        if doc.get("over") or any(s.get("sl") for s in doc.get("stops") or []) or not since or now - min(since) < portfolio._UNLISTED_S \
                or now - (doc.get("missing_told") or 0) < venue_wiring.PROTECT_ALERT_EVERY_S:
            return
        if _tell(f"{doc['instrument']}USDT", doc.get("direction"), "missing", unsure=True):
            note_missing_told(pid)
    except Exception as e:
        logging.warning(f"coinw: a position without a stop-loss that is not listed not told of ({e})")


def sweep_orphan_stops(env, positions=None):
    """Every reconcile round (lib.venue_wiring): take off Blave's SL/TP whose position id is gone (two reads apart, and over by the history: _may_be_there; unless
    Blave closed it itself), owe them again when it is listed after all, and drop old records.
    Never raises. Returns the order ids swept."""
    swept = []
    try:
        for folder in (CLOSES_DIR, SENT_DIR, AWAY_DIR, NOT_FIRED_DIR):
            _prune(folder)
        pids = _names(TPSL_DIR)
        wrote = any(str(r["id"]).startswith("over") for n in _names(FIRED_DIR) for r in _load(FIRED_DIR, n).get("rows") or [])
        if not pids and not wrote and (positions == [] or not _names(AWAY_DIR)):   # flat: none of those is back
            _tell_went(env)
            return []
        live = {str(r["id"]): r for r in acct.position_rows(env)}
        if wrote:
            _not_over(live)
        _take_back(env, live)
    except Exception as e:
        logging.warning(f"coinw: SL/TP sweep skipped ({e})")
        return []
    for pid in pids:
        try:
            with _locked(TPSL_DIR):
                doc = _load(TPSL_DIR, pid)
                if pid in live:
                    back = _is_there(doc)
                    # a fixed one is on no round of its own (_follow_book_stops): what one closed beyond its strategy's part, or a `guess` is left for
                    # (_done_with), is said from here. One of two sent is looked for as long as it is kept, one that is gone for an hour
                    fixed = lambda k: [s for s in doc.get(k) or [] if s["kind"] == FIXED]   # noqa: E731
                    if due := (doc.get("lately") or fixed("lost") or any(time.time() - s.get("gone_at", 0) < LOST_KEEP_S for s in fixed("gone"))
                               or doc.get("gone") and any(s.get("guess") for s in [*fixed("stops"), *fixed("gone")])):
                        _settle_gone(env, pid, doc, live[pid], time.time())
                    if back or due or "lately" in doc:
                        _save(TPSL_DIR, pid, doc if _any_left(doc) else None)
                    continue
                own = _own(env, pid, doc)[0]
                # one read without the position: its stops stay until another says so, but an exit is to ask already
                keep = (own or doc.get("unlisted")) and not doc.get("over") and (not _twice(doc, "away", time.time()) or _may_be_there(env, pid, doc, live))
                if not keep:
                    _put_away(pid, doc, [*own, *(s for s in doc.get("owed") or [] if s["id"] not in {o["id"] for o in own})])
                    keep = own and _cancel_stops(env, doc["instrument"], pid, doc, own)
                if not keep:
                    swept += [s["id"] for s in own]
                    doc["stops"], doc["owed"] = _guesses(doc), []   # still listed: the position was not read
                if doc.get("lost") and not (own or doc.get("sent") or doc.get("gone")):   # not sent again yet, or that one is off
                    doc["sent"] = doc["lost"].pop()
                if doc.get("sent"):
                    doc["gone"] = [*(doc.get("gone") or []), {**doc.pop("sent"), "id": "sent", "gone_at": time.time()}]
                if doc.get("gone") or doc.get("lately"):
                    _save(TPSL_DIR, pid, doc)   # since when they are gone, should the history not be read
                    _settle_gone(env, pid, doc, None, time.time(), others=_beside_listed(doc, live))
                _save(TPSL_DIR, pid, doc if doc.get("gone") or doc.get("lately") or keep or doc.get("stops") else None)
        except Exception as e:
            logging.warning(f"coinw: SL/TP of the gone position {pid} not cleared ({e})")
            if pid not in live:
                _tell_unknown_end(pid, time.time())
    try:
        _tell_went(env)
    except Exception as e:
        logging.warning(f"coinw: what closed with a position not told yet ({e})")
    if swept:
        guard.audit("stops_cancelled_on_flat", order_ids=swept)
    return swept
