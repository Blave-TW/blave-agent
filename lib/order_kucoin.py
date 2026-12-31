"""
KuCoin order execution — USDT-margined perpetuals of a CLASSIC account.

Companion to lib/account_kucoin.py (credentials, signing, contract list, error codes). NEVER hand-write KuCoin order
calls; import from here. Quantities are BASE coin in and out; what goes to KuCoin is a whole number of contracts.

LAYERS SHIPPED HERE: the reconciler's fixed names, get_mark_price, get_position_mode, session_open,
resolve_unknown_order (parked orders); the limit layer (place_limit_order / get_bbo / get_order / cancel_order /
get_open_orders); the stop layer (place_protective_orders / resize_protective_orders / stopped_out / …, STOPS below).
Not here: spot, take-profits (nor by the order that carries both prices, not /api/v1/st-orders: sent with a position and
reduceOnly it closes at once, and neither a stop nor a take-profit is left standing (measured)).

What a real account was seen to do is marked "measured", the docs' word "documented". While lib/venue_traits' kucoin row
lists no verified margin mode nothing here signs or sends.

What it relies on (documented, unless it says measured):
- one endpoint, POST /api/v1/orders, opens, closes and places stops: only the body says which. An order builds
  exposure unless `reduceOnly` is true.
- the answer to it only means KuCoin has the order; what filled is read afterwards. A market order can end partly
  filled: the rest was past the contract's price band.
- our own id (clientOid) finds an order for 7 days. It does NOT stop a second one: an order sent again with the id of one
  that filled is taken and fills too (measured, against the docs' 300018). So an order that may have been taken is looked
  for, never sent again; one is found by its id 0.8 to 1.2 s after it left, in the positions after 1.0 to 1.7 s (measured twice).
- a reduce-only order over the position is cancelled whole, not cut to it: a close is never larger than what is held.
- quantity, price and margin mode of a resting order cannot be changed.

ONE CALL SENDS AT MOST ONE ORDER THAT FILLS, and answers with what that one filled. Over the contract's largest market
order it sends that much; the rest is the next round's, or for a close the user asked for, the caller's next call.
"""

import json
import logging
import os
import re
import time
from contextlib import contextmanager
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_UP, Decimal

import requests
from urllib3.exceptions import NewConnectionError

from lib import guard


def _one_account_path(path):
    """A half-updated workspace, before lib/guard knew of more than one account."""
    return path


p = getattr(guard, "p", None) or _one_account_path

guard.mark_money_process()  # Stop in the chat never kills this process (lib/guard)

from lib import account_kucoin as acct  # noqa: E402
from lib.account_kucoin import KucoinError, dec  # noqa: E402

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

ORDERS = "/api/v1/orders"

LEVERAGE = 5        # an isolated entry on a contract with no position
MAX_LEVERAGE = 20   # a contract the user runs above this takes no new entry; its closes go
CONFIRM_S = 20
SEND_TRIES = 3
LOOK_TRIES, LOOK_GAP_S = 3, 1.0
LOST_GAP_S = 2.5          # … for an order whose answer was lost: the last look comes 5 s after it, three times what KuCoin took to show one
UNSEEN_S = 10             # an order KuCoin took and does not find yet is not gone
UNKNOWN_MIN_AGE_S = 120   # "there is no such order" counts at the second time, this long after the first
FOUND_FOR_S = 6 * 86400   # an ended order is found by our id for 7 days: after that "no such order" says nothing
USER_CLOSE_WAIT_S = 120   # a close the user asked for waits this long in all for a settlement to end (a guess: documented, none met over one settlement, K9)
USER_CLOSE_GAP_S = 5
SETTLE_AGAIN_S = 60       # a stop a settlement kept off is tried again this much later (put_back_unclosed)
USER_CLOSE_TRIES = 3      # … and goes out this often when nothing of it filled

SETTLING, DUPLICATE, CLOSE_FAILED, NO_POSITION = "300015", "300018", "300010", "300009"
NO_CONTRA = {"300008", "300013"}
NO_FILL = "no_fill"   # ours: KuCoin took the order and it ended with nothing filled
NOT_CANCELABLE = "100004"
# Not taken, for certain (documented): refused, or to be sent later. Every other answer may stand for an order that is there.
REFUSED = (acct._CREDENTIAL | acct.PARTNER_CODES | NO_CONTRA
           | {acct.BAD_TIMESTAMP, SETTLING, NO_POSITION, NOT_CANCELABLE, "200002", "1015", "300002", "300014",
              "300000", "300001", "300003", "300004", "300005", "300006", "300007", "300011", "300012", "300016", "300017",
              "100001", "100003", "200003", "330005", "330011", "40010", "400100", "404000", "415000"})
_KNOWN = REFUSED | {DUPLICATE, CLOSE_FAILED, "429000", "500000", None}

_CID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
STOP_CID = "blsl"   # what a stop's id begins with: never "rc", which the sweep of leftover orders cancels

SENT_DIR = p("state/kucoin_sent")   # an order from right before it leaves until its end is known
SENT_KEEP_S = 8 * 86400

STOPS_DIR = p("state/kucoin_stops")   # Blave's stops, one file for each contract and side (STOPS below)
LOCK_WAIT_S = 30
ENDED_KEEP_S = 90 * 86400   # KuCoin finds an order by its id for 3 months (documented)
STAY_TRIES, STAY_GAP_S = 3, 3.0   # a stop that does not go when it is cancelled: tried again within one close (a guess until K10)
STAY_ROUNDS, STAY_ROUND_S = 3, 60   # … and then for that many rounds, at least that far apart, before the close goes out beside it
SENDS_IN_DOUBT = 3   # a stop sent this many times, none of them known to be there or not, is not sent again: the user looks
LIST_LAGS_S = 2.0    # the list of positions shows an order this much later at the most (measured: 1.7 s after it left)
UNLISTED_READS_S = 20   # a position is gone when two reads this far apart do not show it
BESIDE_S = 600
CLOSE_RUNS_S = 900
SHRINK_TRIES, SHRINK_GAP_S = 3, 3.0   # a smaller stop that does not go on while orders are held (shrink_paused): this many times, then its owner is told
UNREAD_ASKED_S = 300
STOPS_MOST = 20      # stops of one kind on one side at the most (a guess: KuCoin takes 200 on a contract, the user's among them)
CHANGES_MOST, TURNS_MOST, TURN_GAP_S = 10, 12, 0.25   # stops placed or cancelled under the lock at a time, how often it is taken for one job, free in between
FILL_READ_S = 25     # lib/execute's chase waits this long for what a cancelled order filled
RECENT_FILLS_S = 86000   # recentFills goes back 24 hours (KuCoin's docs), so does recentDoneOrders
FILLS_MOST = 1000    # … and this many at the most
STEADY_S = 6         # the position is looked at this long, once a second, right before what a stop left is closed (a guess, until it is measured how late a fill is listed)
FILLS_LAG_S = 600    # … and may list one this much later (a guess, wide: seen twice does no harm): the next look starts that much before the last
CUT_BEFORE_S, CUT_AFTER_S = 2, 10   # a closing order of the user's that KuCoin took off for a stop of Blave's ended that close to it (a guess until measured)
CUT_LOOKS = 3   # … and is looked for in this many rounds while KuCoin does not say
BEFORE_CLOSE = {"timeout": 3, "tries": 1}   # the read of the user's orders right before a close: the close does not wait for it
GOOD_WAIT_S = 600    # what a stop did not close is Blave's to close at the market this long; then its owner is told that it is there
READ_AGAIN_S = 10    # KuCoin was not read for it: looked at again after this long
WHOSE_WAIT_S = 180    # … this long of it at the most until it is known whose part of the position is gone (_make_good)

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
    """An order KuCoin took, or may have taken, whose outcome is not known. It may have filled (a limit: may be
    resting) — query it, never resubmit. sent_qty = what it was for, in coin: the most the book may take from it."""

    def __init__(self, msg, symbol, order_id=None, client_order_id=None, sent_qty=None):
        super().__init__(msg, venue="kucoin", venue_symbol=symbol, order_id=order_id, client_order_id=client_order_id)
        self.sent_qty = sent_qty


class ProtectionFailed(Exception):
    """The position is OPEN but its stop-loss could not be placed or verified — it may be NAKED. Alert the user."""

    why = None


class StopUnrecognised(ProtectionFailed):
    """A stop was sent and it is not known whether KuCoin has it."""

    unseen = True


class StopStays(ProtectionFailed):
    """A stop of Blave's that has to go still stands after its cancel. Nothing is placed on top of it."""

    stays = True


class StopFiring(ProtectionFailed):
    """A stop of Blave's has triggered and is being filled: nothing is sent until its end is known."""


class _More(Exception):
    """The lock was held for CHANGES_MOST changes and there are more to make: what is done is written down, the caller goes on (_in_turns)."""

    def __init__(self, out):
        super().__init__("more to change")
        self.out = out


class PricePassed(ProtectionFailed):
    """The mark price is past the stop: KuCoin would trigger it at once, or refuse it."""


class _SendUnknown(Exception):
    """A request that may have been carried out. code = KuCoin's, None when no usable answer came; none = KuCoin says
    there is no order of that id."""

    none = False

    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


# ── symbols and contracts ────────────────────────────────────────────────────

def venue_symbol(symbol):
    """BTCUSDT → XBTUSDTM, ETHUSDT → ETHUSDTM, by KuCoin's own list. Anything not quoted in USDT is refused."""
    s = str(symbol or "").upper().replace("-", "").replace("_", "").replace("/", "")
    if not s.endswith("USDT") or len(s) <= 4:
        raise ValueError(reject_token.tag(reject_token.SYMBOL_UNAVAILABLE,
                                          f"cannot derive a KuCoin USDT perpetual from {symbol!r}"))
    hit = next((v for v in acct.contracts() if acct.canonical(v) == s), None)
    if hit is None:   # not open any more: a position on it can still be closed, by the name it had
        hit = f"{s}M"
        acct.contract(hit)
    return hit


def get_contract_rules(env, symbol):
    """{'step','min_qty','min_notional','contract_value','tick','equity','category','status',…} — step / min_qty are one
    contract, in coin; contract_value 1, as step is not in contracts (lib/venue_wiring._lot_base multiplies the two).
    Public data only. Raises symbol_unavailable for a contract KuCoin does not have."""
    row = acct.contract(venue_symbol(symbol))
    lot, tick = dec(row["multiplier"]), dec(row.get("tickSize"))
    if tick <= 0:
        raise KucoinError(f"kucoin {row.get('symbol')}: tick size unreadable ({row.get('tickSize')!r})")
    stock = str(row.get("assetClass") or "").upper() == "STOCK"
    status = str(row.get("status") or "")
    stage = str(row.get("marketStage") or "NORMAL").upper()
    return {"step": format(lot, "f"), "min_qty": float(lot), "min_notional": 0.0, "contract_value": 1.0,
            "tick": format(tick, "f"), "equity": stock, "category": "EQUITY" if stock else None,
            "status": status if stage == "NORMAL" else stage, "max_leverage": int(dec(row.get("maxLeverage"))),
            "max_market": int(dec(row.get("marketMaxOrderQty")) or dec(row.get("maxOrderQty"))),
            "max_limit": int(dec(row.get("maxOrderQty")))}


def _contracts(vsym, qty):
    """Whole contracts in a coin quantity, rounded down."""
    return int((dec(abs(float(qty))) / acct.lot(vsym)).to_integral_value(rounding=ROUND_DOWN))


def _coin(vsym, n):
    return float(n * acct.lot(vsym))


def format_qty(env, symbol, qty, price=None):
    """The contracts in a BASE qty, as text. Raises ValueError below one contract.
    MIN-SIZE GATE ONLY — place_market_order takes the base qty itself."""
    vsym = venue_symbol(symbol)
    n = _contracts(vsym, qty)
    if n < 1:
        raise ValueError(reject_token.tag(reject_token.BELOW_MIN_SIZE,
                                          f"{symbol} qty {qty} is below one KuCoin contract ({acct.lot(vsym)})"))
    return str(n)


def format_price(env, symbol, price, buy=True):
    """Price on the tick. Buys round down and sells up, so a passive price never rounds into the book."""
    tick = Decimal(get_contract_rules(env, symbol)["tick"])
    out = (Decimal(str(price)) / tick).to_integral_value(rounding=ROUND_DOWN if buy else ROUND_UP) * tick
    if out <= 0:
        raise ValueError(f"{symbol}: price {price} formats to {out}")
    return format(out.quantize(tick), "f")


def session_open(env, symbol):
    """False while the contract takes no entry (paused, being settled, before its market opens):
    lib.venue_wiring.paused_symbols holds entries; reduces still go out."""
    return get_contract_rules(env, symbol)["status"] == "Open"


# ── market data ──────────────────────────────────────────────────────────────

def get_mark_price(env, symbol):
    """The mark price stops trigger on."""
    vsym = venue_symbol(symbol)
    data = acct.public(f"/api/v1/mark-price/{vsym}/current")
    px = acct._opt(data.get("value"), True) if isinstance(data, dict) else None
    if not px:
        raise KucoinError(f"kucoin {vsym}: no mark price ({str(data)[:120]})")
    return px


def get_bbo(env, symbol):
    """Top of the real book {'bid', 'ask'} — never mark or last."""
    vsym = venue_symbol(symbol)
    t = acct.public("/api/v1/ticker", {"symbol": vsym})
    bid, ask = (acct._opt(t.get(k), True) if isinstance(t, dict) else None for k in ("bestBidPrice", "bestAskPrice"))
    if not bid or not ask or bid >= ask:
        raise KucoinError(f"kucoin {vsym}: ticker has no usable bid / ask ({str(t)[:160]})")
    return {"bid": bid, "ask": ask}


# ── transport ────────────────────────────────────────────────────────────────

def _order_intent(method, path, body):
    """'entry' | 'reduce' | 'protective' | 'cancel' | None, from the BODY: the path is one and the same. Whatever does
    not say reduceOnly true builds exposure, a stop too."""
    method = method.upper()
    if method == "DELETE" and path.startswith(ORDERS + "/"):
        return "cancel"
    if method != "POST" or path != ORDERS:
        return None
    if (body or {}).get("reduceOnly") is not True:
        return "entry"
    return "protective" if body.get("stop") else "reduce"


_AUDIT_KEYS = ("side", "positionSide", "marginMode", "leverage", "type", "size", "price", "timeInForce", "postOnly",
               "reduceOnly", "stop", "stopPrice", "stopPriceType", "clientOid")


_refused = {"at": 0.0}   # when a close or a stop was last not taken: each round sends it again (_look_again_soon)


def _request(method, path, env, params=None, symbol=None, **read):
    """Signed request with the guard gate + audit on whatever changes an order. params = the query (GET, DELETE) or
    the JSON body (POST); read = a GET's timeout and tries. An order whose answer is lost is looked for by our id before it counts as unknown."""
    method = method.upper()
    if method == "GET":
        return acct.request(env, path, params, **read)
    intent = _order_intent(method, path, params)
    if intent is None:
        raise ValueError(f"lib/order_kucoin does not send {method} {path}")
    acct.gate()
    fields = {k: params[k] for k in _AUDIT_KEYS if k in (params or {})}
    if intent == "cancel":
        fields["order"] = path.rsplit("/", 1)[1]
    fields.update({"venue": "kucoin", "intent": intent, "contract": (params or {}).get("symbol"),
                   **({"symbol": symbol} if symbol else {})})
    guard.check_restart_stop(intent, fields)
    guard.check_account("kucoin", env, intent, fields)
    if intent == "entry" and guard.entry_blocked():
        guard.audit("order_denied_halt", **fields)
        raise guard.Halted(
            f"state/HALT is set ({guard.halt_info()}) — entry order for "
            f"{symbol or fields['contract']} refused before reaching the exchange. "
            f"Closes and cancels still work. Only the user resumes trading "
            f"(啟動下單 on the 自動下單 page); never clear the halt for them. "
            f"The one exception is the user's own program: python3 -m lib.halt_release (AGENTS.md › Kill Switch)."
        )
    guard.audit("order_attempt", **fields)
    try:
        data = _send(method, path, env, params, intent)
    except _SendUnknown as e:
        row = _look(env, params["clientOid"]) if intent != "cancel" else None
        if not row:
            e.none = row is False
            guard.audit("order_unknown", error=str(e), code=e.code, **fields)
            raise
        data = {"orderId": row["order_id"]}
    except Exception as e:
        if intent not in ("entry", "cancel"):
            _refused["at"] = time.time()
        guard.audit("order_error", error=str(e), **fields)
        raise
    guard.audit("order_ok", order_id=str(data.get("orderId") or "") if isinstance(data, dict) else "", **fields)
    return data


def _never_sent(e):
    """No byte reached KuCoin: a connect timeout, or a socket that never opened. A TLS or read timeout cannot be told
    apart from a lost answer, so it does not count."""
    if isinstance(e, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(e, requests.exceptions.ConnectionError):
        return False
    inner = e.args[0] if e.args else None
    return isinstance(getattr(inner, "reason", inner), NewConnectionError)


def _send(method, path, env, params, intent):
    """`data` of an accepted request. KucoinError = not taken, _SendUnknown = it may have been. It goes out again, with
    the same id, only when it certainly was not taken: a connection that never opened, a clock KuCoin calls wrong (once),
    and a refused attribution (once, without it; an entry is refused instead). That an order refused for its attribution is not
    there is KuCoin's word and not measured, so it is looked for first."""
    partner, synced, attempt = True, False, 0
    while True:
        try:
            r = acct.send(env, method, path, params=params if method == "DELETE" else None,
                          body=params if method == "POST" else None, timeout=15, partner=partner)
        except (requests.exceptions.InvalidURL, requests.exceptions.MissingSchema, requests.exceptions.InvalidSchema,
                requests.exceptions.InvalidHeader):
            raise  # refused before anything was sent
        except requests.exceptions.RequestException as e:
            if not _never_sent(e):
                raise _SendUnknown(f"{type(e).__name__}: {str(e)[:160]}") from e
            attempt += 1
            if attempt >= SEND_TRIES:
                raise
            time.sleep(attempt)
            continue
        err = acct.error_of(env, r, path)
        if err is None:
            return r.json().get("data")
        if err.code == acct.BAD_TIMESTAMP and not synced:
            synced = True
            acct.sync_time()
            continue
        if err.code in acct.PARTNER_CODES and partner and intent != "entry":
            partner = False
            guard.audit("partner_refused", venue="kucoin", intent=intent, code=err.code)
            row = _look(env, params["clientOid"]) if method == "POST" else False
            if row is None:
                raise _SendUnknown(f"HTTP {r.status_code}: {err}", err.code) from err
            if row:
                return {"orderId": row["order_id"]}
            continue
        if err.code in REFUSED:
            raise err
        if err.code not in _KNOWN:
            acct.forget_mode()   # a unified account answers this API with codes nobody has seen yet
        raise _SendUnknown(f"HTTP {r.status_code}: {err}", err.code) from err


# ── the note of an order sent ────────────────────────────────────────────────

def _sent_path(cid):
    return os.path.join(SENT_DIR, f"{cid}.json")


def _note_sent(cid, rec):
    """Kept until the order's end is known: `before` is what tells an order that never arrived from one that filled.
    Without it such an order stays parked for the user, so a disk that takes nothing holds no order back."""
    try:
        os.makedirs(SENT_DIR, exist_ok=True)
        tmp = f"{_sent_path(cid)}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        atomic_replace(tmp, _sent_path(cid))
    except OSError as e:
        logging.warning(f"kucoin: order {cid} not noted ({e})")


def _noted(cid):
    try:
        rec = load_json(_sent_path(cid))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def _forget_sent(cid):
    try:
        os.remove(_sent_path(cid))
    except OSError:
        pass


def _prune_sent():
    try:
        for name in os.listdir(SENT_DIR):
            path = os.path.join(SENT_DIR, name)
            if time.time() - os.path.getmtime(path) > SENT_KEEP_S:
                os.remove(path)
    except OSError:
        pass


# ── positions and terms ──────────────────────────────────────────────────────

def get_position_mode(env):
    """'oneway' | 'hedge' — one setting of the whole account."""
    data = _request("GET", "/api/v2/position/getPositionMode", env)
    mode = {"0": "oneway", "1": "hedge"}.get(str(data.get("positionMode"))) if isinstance(data, dict) else None
    if mode is None:
        raise KucoinError(f"kucoin: position mode unreadable ({str(data)[:120]})")
    return mode


def _margin_mode(env, vsym):
    data = _request("GET", "/api/v2/position/getMarginMode", env, {"symbol": vsym})
    mode = str(data.get("marginMode") or "").upper() if isinstance(data, dict) else ""
    if mode not in ("ISOLATED", "CROSS"):
        raise KucoinError(f"kucoin {vsym}: margin mode unreadable ({str(data)[:120]})")
    return mode


def _held(rows, direction):
    """Contracts on that side."""
    return sum(abs(int(float(r["currentQty"]))) for r in rows if acct.side_of(r) == direction)


def check_entry(env):
    """What refuses every entry on this account now (lib/execute asks before it starts a TWAP or a chase)."""
    acct.gate()
    acct.require_mode(env)


def _too_high(symbol, lev):
    """Why no entry goes above MAX_LEVERAGE, in the machine's reply language."""
    try:
        from lib.portfolio import _machine_lang
        lang = _machine_lang()
    except Exception:  # noqa: BLE001 — an entry is refused all the same
        lang = "zh"
    if lang == "en":
        return (f"{symbol} is at {lev:g}x leverage, and Blave opens nothing new above {MAX_LEVERAGE}x. "
                f"Lower it on KuCoin first. Exits still run")
    return f"{symbol} 目前是 {lev:g} 倍槓桿，超過 {MAX_LEVERAGE} 倍 Blave 不開新倉。請先在 KuCoin 調低，平倉照常"


def _opened_at(row):
    """The leverage an isolated position was opened at: its value then over the initial margin of its fills. The row's own
    `leverage` is the real one, which rises while the position loses (KuCoin's help centre). None = not to be read."""
    cost, init = acct._num(row.get("posCost")), acct._num(row.get("posInit"))
    return abs(cost / init) if cost and init else None


def _entry_terms(env, vsym, rules, rows, direction):
    """The fields of a new entry the account's own settings decide. In hedge mode a long and a short are two positions, each
    with a leverage of its own (K11): the other side's has no say. Nothing is switched for the user: a mode that was not verified, a leverage above MAX_LEVERAGE and one that cannot be read take no entry."""
    acct.require_mode(env)
    if rules["status"] != "Open":
        raise KucoinError(f"kucoin {vsym}: contract status {rules['status'] or '?'} — takes no new position now",
                          kind=reject_token.SYMBOL_UNAVAILABLE)
    mode = _margin_mode(env, vsym)
    if mode.lower() not in acct.VERIFIED_MODES:
        raise acct._unsupported(f"[kucoin_margin_mode:{mode.lower()}]", f"{vsym} is on {mode} margin, which is not verified")
    hedge = get_position_mode(env) == "hedge"
    if mode == "CROSS":
        data = _request("GET", "/api/v2/getCrossUserLeverage", env, {"symbol": vsym})
        levs = [data.get("leverage") if isinstance(data, dict) else None]
    else:
        levs = [_opened_at(r) for r in rows if not hedge or acct.side_of(r) == direction] or [min(LEVERAGE, rules["max_leverage"] or LEVERAGE)]
    levs = [acct._num(x) for x in levs]
    if any(x is None or x < 0.95 for x in levs):   # 1x worked out of rounded figures may read a little less
        raise KucoinError(f"kucoin {vsym}: its leverage is unreadable ({levs})")
    lev = max(1, int(max(levs) + 0.05))   # KuCoin takes a whole one: never more than the position was opened at
    if max(levs) > MAX_LEVERAGE + 0.05:
        raise KucoinError(_too_high(acct.canonical(vsym), max(levs)))
    return {"marginMode": mode, "hedge": hedge, **({"leverage": lev} if mode == "ISOLATED" else {})}


def _close_terms(env, vsym, rows, direction):
    """… of a close: the position's own."""
    row = next(r for r in rows if acct.side_of(r) == direction)
    mode, side = (str(row.get(k) or "").upper() for k in ("marginMode", "positionSide"))
    return {"marginMode": mode if mode in ("ISOLATED", "CROSS") else _margin_mode(env, vsym),
            "hedge": side != "BOTH" if side in ("BOTH", "LONG", "SHORT") else get_position_mode(env) == "hedge"}


def _body(vsym, direction, n, reduce_only, terms, cid, **more):
    buys = (direction == "long") != bool(reduce_only)
    return {"clientOid": cid, "symbol": vsym, "side": "buy" if buys else "sell", "size": n,
            **{k: v for k, v in terms.items() if k != "hedge"},
            "positionSide": direction.upper() if terms["hedge"] else "BOTH",
            **({"reduceOnly": True} if reduce_only else {}), **more}


# ── reading orders ───────────────────────────────────────────────────────────

def _no_such_order(e):
    """KuCoin says there is no order of that id (measured). Any other answer leaves the order unknown."""
    return e.code == "100001" and "ordernotexist" in str(e).lower().replace(" ", "")


def _norm(o):
    """One of KuCoin's order rows → {'order_id','client_order_id','status' (open|filled|canceled),'raw_status','avg_price',
    'executed_qty','orig_qty','commission','reduce_only','cancel_reason'}, coin quantities; `n` = contracts filled.
    'filled' = it ended and something filled, the whole of it or not."""
    raw = str(o.get("status") or "").lower() if isinstance(o, dict) else ""
    if raw not in ("open", "done") or not o.get("symbol"):
        raise KucoinError(f"kucoin: an order row this lib cannot read ({str(o)[:160]})")
    n, size, gone = acct._num(o.get("filledSize")), acct._num(o.get("size")), bool(o.get("cancelExist"))
    # how much an ended order filled not given, or one that was not cancelled with less than its size, is no answer yet:
    # KuCoin settles a row some milliseconds after the order left the book (documented)
    if raw == "done" and (n is None or not gone and (size is None or n < size)):
        raise KucoinError(f"kucoin: order {o.get('id')} ended without how much it filled ({o.get('filledSize')!r})")
    n, lot = int(n or 0), acct.lot(str(o["symbol"]))
    px = acct._opt(o.get("avgDealPrice"), True)
    if px is None and n and acct._opt(o.get("filledValue"), True):
        px = float(o["filledValue"]) / float(n * lot)
    return {"order_id": str(o.get("id") or ""), "client_order_id": str(o.get("clientOid") or ""),
            "status": "open" if raw == "open" else "filled" if n else "canceled",
            "raw_status": raw + ("/cancelled" if gone else ""), "avg_price": px or 0.0, "executed_qty": float(n * lot),
            "orig_qty": float(int(size or 0) * lot), "commission": None, "reduce_only": o.get("reduceOnly") is True,
            "cancel_reason": "", "n": n, "triggered": o.get("stopTriggered") is True, "ended_ms": acct._num(o.get("endAt"))}


def get_order(env, symbol, order_id=None, client_order_id=None):
    """One order, normalized (_norm), by KuCoin's id or by ours."""
    if order_id:
        return _norm(_request("GET", f"{ORDERS}/{order_id}", env))
    if not client_order_id:
        raise ValueError("get_order needs order_id or client_order_id")
    return _norm(_request("GET", f"{ORDERS}/byClientOid", env, {"clientOid": client_order_id}))


def _look(env, cid):
    """The order our id names, right after its answer was lost: its row, False when KuCoin says there is none, None when
    it cannot be told."""
    none = False
    for i in range(LOOK_TRIES):
        if i:
            time.sleep(LOST_GAP_S)
        try:
            return get_order(env, None, client_order_id=cid)
        except Exception as e:
            none = isinstance(e, KucoinError) and _no_such_order(e)
    if none:
        _said_none(cid, time.time())
    return False if none else None


def _said_none(cid, now):
    """Note that KuCoin has no such order; when it first said so."""
    rec = _noted(cid) or {}
    if rec and not rec.get("none_at"):
        _note_sent(cid, {**rec, "none_at": now})
    return float(rec.get("none_at") or now)


def _confirm(env, symbol, order_id, cid, sent_qty):
    """The order's end, with its price. It was taken, so a read that fails leaves its fate unknown, never refused. Ended with nothing filled
    counts once two reads say so: what it filled may show later than its end."""
    until, delay, state, none = time.monotonic() + CONFIRM_S, 0.4, "not read", 0
    while time.monotonic() < until:
        try:
            o = get_order(env, symbol, order_id=order_id)
            none = none + 1 if o["status"] == "canceled" else 0
            if none == 2 or o["status"] == "filled" and o["avg_price"] > 0:
                return o
            state = f"still {o['raw_status']}"
        except Exception as e:
            state = f"not readable ({type(e).__name__}: {str(e)[:80]})"
        time.sleep(delay)
        delay = min(delay * 1.6, 2.0)
    raise OrderNotConfirmed(f"kucoin {symbol} order {order_id} accepted but {state} after {CONFIRM_S}s — it may have "
                            f"filled; check the position, do not resubmit", symbol, order_id=order_id,
                            client_order_id=cid, sent_qty=sent_qty)


def _fee(env, order_id, n):
    """USDT paid for an order of n contracts filled, None = not known."""
    try:
        rows = _request("GET", "/api/v1/fills", env, {"orderId": order_id, "pageSize": 1000})["items"]
        if sum(int(r["size"]) for r in rows) != n or any(str(r.get("feeCurrency") or "USDT") != "USDT" for r in rows):
            return None
        return abs(sum(float(r["fee"]) for r in rows))
    except Exception as e:
        logging.info(f"kucoin: fee of order {order_id} not read ({type(e).__name__})")
        return None


# ── orders ───────────────────────────────────────────────────────────────────

def _cid(client_order_id=None):
    if not client_order_id:
        return "rc" + time.strftime("%y%m%d%H%M%S", time.gmtime()) + f"{int(time.time() * 1e6) % 1000000:06d}"
    cid = str(client_order_id)
    if not _CID_RE.match(cid):
        raise ValueError(f"client_order_id {cid[:48]!r}: use 1-40 of [A-Za-z0-9_-]")
    return cid


def _place(env, symbol, vsym, direction, n, reduce_only, terms, held, cid, **more):
    """Send one order → KuCoin's id of it. Raises KucoinError when it was not taken, OrderNotConfirmed when that is not
    known."""
    limit = more["type"] == "limit"
    _prune_sent()
    _note_sent(cid, {"contract": vsym, "direction": direction, "before": held, "at": time.time()})
    if reduce_only:
        _note_close(vsym, direction, cid, n)

    def lost(why):
        e = OrderNotConfirmed(f"kucoin {vsym} order {cid} sent, {why} — it may have filled{' or be resting' if limit else ''}; "
                              f"check the position, do not resubmit", symbol, client_order_id=cid, sent_qty=_coin(vsym, n))
        if limit:
            e.limit = True
        return e
    try:
        data = _request("POST", "/api/v1/orders", env, _body(vsym, direction, n, reduce_only, terms, cid, **more), symbol=symbol)
    except _SendUnknown as e:
        if e.code == CLOSE_FAILED and e.none and _same(env, vsym, direction, held):
            _forget_sent(cid)
            _note_close(vsym, direction, cid, filled=0)
            raise KucoinError(str(e), code=e.code) from e
        raise lost(f"no usable answer ({e})") from e
    except Exception:
        _forget_sent(cid)   # refused, stopped here by the guard, or it never left
        _note_close(vsym, direction, cid, filled=0)
        raise
    oid = data.get("orderId") if isinstance(data, dict) else None
    if not oid:
        row = _look(env, cid)
        if not row:
            raise lost("accepted without an order id")
        oid = row["order_id"]
    return str(oid)


def _same(env, vsym, direction, before):
    """That side holds what it did before the order was sent. Unreadable = not known, so no."""
    try:
        return _held(acct.position_rows(env, vsym), direction) == before
    except Exception as e:
        logging.warning(f"kucoin {vsym}: position not read ({type(e).__name__})")
        return False


def _ready(env, symbol, direction, qty, reduce_only, cap):
    """What an order of `qty` coin goes out with: (contract, contracts, terms, held), None = nothing to send. A close is
    held to the position, less what is the user's when it goes out beside a stop that stays (_beside), both to the
    contract's largest order. Blave's stops there are made to leave room for it first (_make_room)."""
    if direction not in ("long", "short"):
        raise ValueError(f"direction must be 'long' or 'short', got {direction!r}")
    acct.gate()   # first: an unverified venue sends nothing, public reads included
    vsym = venue_symbol(symbol)
    rules = get_contract_rules(env, symbol)
    n = _contracts(vsym, qty)
    if n < 1:
        return None
    rows = acct.position_rows(env, vsym)
    if reduce_only:
        rows = acct.until_not_short(rows, lambda now: _held(now, direction) < n, lambda: acct.position_rows(env, vsym))
        n = min(n, _held(rows, direction) - _beside(vsym, direction))
        if n < 1:
            return None
    n = min(n, rules[cap] or n)
    _make_room(env, vsym, direction, rows, n if reduce_only else 0)
    terms = _close_terms(env, vsym, rows, direction) if reduce_only else _entry_terms(env, vsym, rules, rows, direction)
    return vsym, n, terms, _held(rows, direction)


def place_market_order(env, symbol, direction, qty, client_order_id=None, reduce_only=False):
    """Confirmed market order. qty is BASE coin; direction is the position's ('long'|'short'), with reduce_only the
    position being closed — capped at its size. Below one contract, or nothing to close → False. Returns
    {'avg_price','executed_qty','commission','order_id'}: what ONE order filled, which can be less than qty (the header).
    After a close, Blave's stop there is one for what the close left (put_back_unclosed)."""
    try:
        return _market(env, symbol, direction, qty, client_order_id, reduce_only)
    finally:
        if reduce_only:
            put_back_unclosed(env, symbol, direction)




def _users_close(o, direction):
    """One of KuCoin's order rows is an order of the user's own that closes that side."""
    return o.get("reduceOnly") is True and o.get("side") == ("sell" if direction == "long" else "buy") \
        and o.get("positionSide") in (None, "", "BOTH", direction.upper()) and not str(o.get("clientOid") or "").startswith(("rc", STOP_CID))


def _users_closing(env, vsym, direction, **read):
    """{id: whether KuCoin took some off} of the user's resting orders that close that side. None = not read. Never raises."""
    try:
        return {str(o["id"]): bool(o.get("cancelExist")) for o in _pages(env, ORDERS, {"status": "active", "symbol": vsym}, **read) if _users_close(o, direction)}
    except Exception as e:
        logging.info(f"kucoin {vsym}: the user's closing orders not read ({type(e).__name__})")
        return None


def _say_cut(vsym, gone, less=False):
    """Closing orders of the user's that KuCoin took off whole (`gone`, ids): they are told, once for each, whichever program saw it. One made
    smaller (`less`), or partly filled before that, is in the list of events only. None is placed for them."""
    def first(oid):
        try:
            os.makedirs(SENT_DIR, exist_ok=True)
            os.close(os.open(_sent_path("cut-" + re.sub(r"\W", "", oid)), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            return False
        except OSError as e:
            logging.warning(f"kucoin: that the user is told of {oid} is not noted ({e})")
        return True
    new = [oid for oid in gone if first(oid)]
    if new or less:
        from lib.events import emit
        emit("close_order_cut", venue="kucoin", symbol=acct.canonical(vsym), gone=bool(new) or None, order=new[0] if new else None)


def _tell_cut(env, vsym, direction, before):
    """After a close of Blave's: closing orders add up to no more than the position, so KuCoin takes off, or makes smaller, one of the user's (_say_cut).
    Not when the position is over. Never raises."""
    now = _users_closing(env, vsym, direction) if before else None
    if now is None:
        return
    try:
        gone, less = [], any(now[oid] and not was for oid, was in before.items() if oid in now)   # its size stays as it was (measured)
        for oid, was in before.items():
            if oid not in now:
                o = get_order(env, acct.canonical(vsym), order_id=oid)
                if o["status"] != "open" and o["raw_status"].endswith("/cancelled"):
                    if o["n"]:   # filled as far as it was left, or not: its row reads the same
                        less = less or not was
                    else:
                        gone.append(oid)
        _say_cut(vsym, gone, less)
    except Exception as e:
        logging.info(f"kucoin {vsym}: what became of the user's closing orders not read ({type(e).__name__})")


def _market(env, symbol, direction, qty, client_order_id=None, reduce_only=False):
    guard.arm_restore(symbol, direction, qty, reduce_only)  # HALT's one netted-restore pass
    ready = _ready(env, symbol, direction, qty, reduce_only, "max_market")
    if ready is None:
        return False
    vsym, n, terms, held = ready
    cid = _cid(client_order_id)
    theirs = _users_closing(env, vsym, direction, **BEFORE_CLOSE) if reduce_only and held > n else None   # the position over, their order goes with it
    try:
        oid = _place(env, symbol, vsym, direction, n, reduce_only, terms, held, cid, type="market")
    except KucoinError as e:
        if e.code == NO_POSITION:   # the list may still show it
            def read():
                return acct.position_rows(env, vsym)
            if not _held(acct.until_not_short(read(), lambda now: _held(now, direction) > 0, read), direction):
                return False   # closed meanwhile, by a stop or by the user
        raise
    o = _confirm(env, symbol, oid, cid, _coin(vsym, n))
    _forget_sent(cid)
    if reduce_only:
        _note_close(vsym, direction, cid, filled=o["n"])
        _tell_cut(env, vsym, direction, theirs)
    if not o["n"]:
        raise KucoinError(f"kucoin {vsym} market order {oid} ended {o['raw_status']} with nothing filled", code=NO_FILL)
    return {"avg_price": o["avg_price"], "executed_qty": o["executed_qty"], "commission": _fee(env, oid, o["n"]),
            "order_id": oid}


_user_until = [float("-inf")]   # when the closing under way stops waiting, whatever else its reads and sends take (monotonic)


def _closing_ends():
    """When the time of the user's closing under way is up: one USER_CLOSE_WAIT_S from the first that asks, for taking the
    stops off and sending, over all its contracts. Asked that long after it was up, it is another closing's."""
    now = time.monotonic()
    if now >= _user_until[0] + USER_CLOSE_WAIT_S:
        _user_until[0] = now + USER_CLOSE_WAIT_S
    return _user_until[0]


def may_close_more():
    """Is there time for one more order of the closing under way (manager/flatten.close_in_parts)?"""
    return time.monotonic() < _closing_ends()


def _wait_a_little():
    """The user's close meets a settlement: wait and answer True, False when the closing's time is up."""
    if time.monotonic() + USER_CLOSE_GAP_S > _closing_ends():
        return False
    time.sleep(USER_CLOSE_GAP_S)
    return True


def close_position_partial(env, symbol, direction, qty, client_order_id=None, user_close=False):
    """Reduce the `direction` position by a BASE qty. Under HALT only as the user's explicit close (lib.guard halt close
    pass). user_close: no next round comes back for it, so it waits for a settlement to end and goes out again, under
    another id, when nothing of it filled. What did fill is answered at once: the rest is the caller's next call, and so are
    the stops taken off for it (stopped_out, put_back_unclosed)."""
    if not user_close:
        return place_market_order(env, symbol, direction, qty, client_order_id=client_order_id, reduce_only=True)
    empty, cid = 0, client_order_id
    while True:
        try:
            return _market(env, symbol, direction, qty, cid, reduce_only=True)
        except KucoinError as e:
            if e.code in NO_CONTRA or e.code == NO_FILL:
                empty += 1
                if empty >= USER_CLOSE_TRIES:
                    raise
                cid = f"{str(client_order_id)[:36]}-r{empty}" if client_order_id else None
            elif e.code != SETTLING or not _wait_a_little():
                raise


# ── orders of unknown outcome ────────────────────────────────────────────────

def resolve_unknown_order(env, symbol, order_id=None, client_order_id=None, parked_at=None, now=None, limit=False):
    """A parked order's outcome (lib/unconfirmed): (executed_qty, avg_price) in coin once it is known, 0 = nothing filled,
    None while it is not. Read-only: one look by id. When KuCoin says there is no such order, that counts at the second
    time, UNKNOWN_MIN_AGE_S after the first, and only while the position is what it was before the order was sent. One
    without a note, or sent longer ago than KuCoin finds an order by our id, stays unknown (lib/unconfirmed.resolve). A
    stop's park (stop_unknown): (0, 0) once its end is known; what it closed is on the stops' own record, never a fill of the book."""
    now = time.time() if now is None else now
    stop = STOP_PARK_RE.fullmatch(str(client_order_id or ""))
    if stop:
        return _resolve_stop(env, *stop.groups())
    try:
        o = get_order(env, symbol, order_id=order_id, client_order_id=client_order_id)
    except KucoinError as e:
        rec = _noted(client_order_id) if client_order_id and not order_id and _no_such_order(e) else None
        if rec is None or now - float(rec["at"]) > FOUND_FOR_S or now - _said_none(client_order_id, now) < UNKNOWN_MIN_AGE_S \
                or not _same(env, rec["contract"], rec["direction"], rec["before"]):
            return None
        _forget_sent(client_order_id)
        return 0.0, 0.0
    if o["status"] == "open" or o["n"] and o["avg_price"] <= 0:
        return None
    if client_order_id:
        _forget_sent(client_order_id)
    return o["executed_qty"], o["avg_price"]


def cancel_order(env, symbol, order_id=None, client_order_id=None):
    """Cancel one order, by KuCoin's id or by ours. KuCoin's yes only means it has the request, so that is
    'cancel_accepted' (get_order says when it ended); an order that ended or never was is 'order_not_found'."""
    if not order_id and not client_order_id:
        raise ValueError("cancel_order needs order_id or client_order_id")
    try:
        if order_id:
            _request("DELETE", f"/api/v1/orders/{order_id}", env, symbol=symbol)
        else:
            _request("DELETE", f"/api/v1/orders/client-order/{client_order_id}", env, {"symbol": venue_symbol(symbol)},
                     symbol=symbol)
    except (KucoinError, _SendUnknown) as e:
        if isinstance(e, KucoinError) and e.code not in (NOT_CANCELABLE, "100001", "404000"):
            raise
        # neither tells an order that ended from one that is not there or one still resting: the order itself does
        try:
            o = get_order(env, symbol, order_id=order_id, client_order_id=client_order_id)
        except KucoinError as e2:
            if _no_such_order(e2):
                return {"status": "order_not_found", "order_id": order_id}
            raise
        if o["status"] == "open":
            raise KucoinError(f"kucoin {symbol}: order {order_id or client_order_id} still open after its cancel ({e})",
                              code=e.code) from e
        return {"status": "order_not_found", "order_id": o["order_id"]}
    return {"status": "cancel_accepted", "order_id": str(order_id) if order_id else None}


# ── limit layer ──────────────────────────────────────────────────────────────

def place_limit_order(env, symbol, direction, qty, price, client_order_id=None, reduce_only=False,
                      time_in_force="GTC", post_only=False):
    """Limit order, UNCONFIRMED (it may rest): {'order_id','client_order_id','status'}. qty is BASE coin; direction is the
    position's, with reduce_only the one being closed (capped at what it holds). post_only: one KuCoin ended instead of
    resting (it would have crossed) returns {'status': 'post_only_rejected'}, or 'open' when it does not read as ended yet: get_order
    says so then. Below one contract → False."""
    ready = _ready(env, symbol, direction, qty, reduce_only, "max_limit")
    if ready is None:
        return False
    vsym, n, terms, held = ready
    cid = _cid(client_order_id)
    buy = (direction == "long") != bool(reduce_only)
    theirs = _users_closing(env, vsym, direction, **BEFORE_CLOSE) if reduce_only and held > n else None
    oid = _place(env, symbol, vsym, direction, n, reduce_only, terms, held, cid, type="limit",
                 price=format_price(env, symbol, price, buy=buy), timeInForce=str(time_in_force).upper(),
                 **({"postOnly": True} if post_only else {}))
    _forget_sent(cid)   # found by KuCoin's id from here on
    _tell_cut(env, vsym, direction, theirs)
    if post_only:
        try:
            ended = get_order(env, symbol, order_id=oid)["status"] == "canceled"
        except Exception:   # it is tracked by its id
            ended = False
        if ended:
            return {"status": "post_only_rejected", "order_id": oid}
    return {"order_id": oid, "client_order_id": cid, "status": "open"}


MAX_PAGES = 20


def _pages(env, path, query, **read):
    """Every row of a paged list. One that does not end raises: a part of it would read as the whole."""
    out = []
    for page in range(1, MAX_PAGES + 1):
        data = _request("GET", path, env, {**query, "currentPage": page, "pageSize": 100}, **read)
        rows, pages = (data.get("items"), acct._num(data.get("totalPage"))) if isinstance(data, dict) else (None, None)
        if not isinstance(rows, list) or pages is None:
            raise KucoinError(f"kucoin {path}: no list in the reply ({str(data)[:120]})")
        out += rows
        if page >= pages:
            return out
    raise KucoinError(f"kucoin {path}: more than {MAX_PAGES} pages")


def get_open_orders(env, symbol=None):
    """Open regular orders (orphan sweep, close_symbol). Stops are another list, and one that triggered and is filling is
    left out too: whoever cancels what is here must not take a stop off."""
    vsym = venue_symbol(symbol) if symbol else None
    known, out = acct.contracts(), []
    for o in _pages(env, ORDERS, {"status": "active", "symbol": vsym}):
        if o.get("stop") or str(o.get("clientOid") or "").startswith(STOP_CID) or o.get("symbol") not in {vsym, *known}:
            continue
        n = _norm(o)
        out.append({"order_id": n["order_id"], "client_order_id": n["client_order_id"],
                    "symbol": acct.canonical(o["symbol"]), "side": o.get("side"),
                    "pos_side": str(o.get("positionSide") or "").lower() or None, "type": o.get("type"),
                    "qty": n["orig_qty"], "price": float(o.get("price") or 0), "reduce_only": n["reduce_only"]})
    return out


# ── STOPS ────────────────────────────────────────────────────────────────────
#
# A stop is an order with our own id, so what became of one is read off that order, never guessed. One file for each
# (contract, side), `pid` = "<contract>.<long|short>":
#   stops    those that stand, or whose end is not known: {cid, id, n, px, kind, at, state: sent | on | firing, …}
#              off      Blave asked KuCoin to cancel it          stuck    … and it still stood
#              unread   KuCoin did not say what became of it     none_at  KuCoin said it had no such order, first then
#              gone_at  nobody can say what became of it: the exit asks its owner (stop_unknown)
#              answered its owner said what it closed: no longer in question, still looked for
#              market   Blave's own market order for what a stop left (_make_good), counted like a stop
#              began    when the book it was placed for began (_began); kept on its row in `ended`
#   ended    {cid, id, n, px, kind, at, filled, how: fired | off | user | over, ours, …}; yours, short (Blave has some left there), good (a market one closed something) = to be told
#            yet; made = Blave has sent an order for what it left, no other goes; cuts = it is still to be looked whether KuCoin took off
#            a closing order of the user's for it (_tell_cut_by_stops); region = KuCoin refused that order for the region: another goes each round
#            (_make_good), sent = contracts of those that did go, looked = [until when, which sides the others' fills until then were]
#   came_off the cid of the last one Blave took off, until what is owed stands again
#   owed     {kind: {n, px, since, tries, passed}}: one that has to stand and does not
#   closing  {left, px, at, by, orders}: a close under way, for which the stop came off or was made smaller
#   shrink   {at, by, failed, told}: that close is none, the stop is made smaller while orders are held (shrink_paused)
#   moves    {px}: the price they were to have as orders were held: when trading is started, while they are made smaller at the one they have
#   bare     the one its owner took off: none is placed for it
# `kind`: BOOK follows Blave's book, FIXED is for a quantity its caller named (a strategy that trades outside the book).
# A kind is one stop, or several that add up when one would be over the contract's largest market order: KuCoin refuses that
# (measured). `owed` is there until those that stand at its price add up to its n (_covered).
# Contracts everywhere; coin only where lib/venue_wiring, lib/portfolio and manager/flatten ask. What a stop closed stays in
# the book until the exit (venue_traits stops_follow_book); fired_qty says how much that is.

BOOK, FIXED = "book", "fixed"
STOP_PARK_RE = re.compile(r"kcstop\.([A-Z0-9]+)\.(long|short)\.([A-Za-z0-9_-]+)")


def _pid(vsym, direction):
    return f"{vsym}.{direction}"


def _stop_path(pid):
    return os.path.join(STOPS_DIR, f"{pid}.json")


def _load(pid):
    """{} when there is none. A file that is there and cannot be read raises."""
    try:
        doc = load_json(_stop_path(pid))
    except FileNotFoundError:
        return {}
    return doc if isinstance(doc, dict) else {}


def _save(doc):
    path = _stop_path(_pid(doc["vsym"], doc["direction"]))
    for k in [k for k in ("stops", "ended", "owed", "closing", "bare", "beside", "unbooked") if not doc.get(k)]:
        doc.pop(k, None)
    if not doc.get("closing") and not doc.get("owed"):
        doc.pop("shrink", None)
        if not _stops(doc, BOOK):
            doc.pop("moves", None)
    if not any(doc.get(k) for k in ("stops", "ended", "owed", "closing", "bare", "said")):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(STOPS_DIR, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    atomic_replace(tmp, path)


@contextmanager
def _locked():
    """One writer at a time, across processes. Not taken twice by one: whoever holds it calls only the _names below."""
    os.makedirs(STOPS_DIR, exist_ok=True)
    with open(os.path.join(STOPS_DIR, "lock"), "a+") as fh:
        deadline = time.time() + LOCK_WAIT_S
        while not guard._try_lock(fh.fileno()):
            if time.time() >= deadline:
                raise TimeoutError(f"{STOPS_DIR} held by another process past {LOCK_WAIT_S}s")
            time.sleep(0.1)
        yield


def _in_turns(turn):
    """turn(i, bounded) until it has no more to do, each under the lock and reading everything again: other programs' closes get in between. The last is not bounded."""
    out = []
    for i in range(TURNS_MOST):
        try:
            return out + (turn(i, i < TURNS_MOST - 1) or [])
        except _More as e:
            out += e.out
        time.sleep(TURN_GAP_S)


def _pids():
    return sorted(n[:-5] for n in (os.listdir(STOPS_DIR) if os.path.isdir(STOPS_DIR) else ()) if n.endswith(".json"))


def _docs():
    return [(pid, d) for pid in _pids() if (d := _load(pid))]


def _of(symbol, direction):
    """(pid, record) of one side by the canonical name, (None, {}) = there is none. No network."""
    name = str(symbol or "").upper().replace("-", "").replace("_", "").replace("/", "")
    return next(((pid, d) for pid, d in _docs() if d["symbol"] == name and d["direction"] == direction), (None, {}))


def _new(vsym, direction):
    return {"vsym": vsym, "direction": direction, "symbol": acct.canonical(vsym), "lot": format(acct.lot(vsym), "f")}


def _in_coin(doc, n):
    return float(n * dec(doc["lot"]))


def _in_contracts(doc, qty):
    return int((dec(abs(float(qty))) / dec(doc["lot"])).to_integral_value(rounding=ROUND_DOWN))


def _began(doc, kind):
    """{"began": when Blave's book on that side began, as it reads now} for the record of a book-sized stop; {} = none, or not read."""
    from lib import venue_wiring
    try:
        at = venue_wiring._book_since(doc["symbol"], doc["direction"]) if kind == BOOK else 0
    except Exception as e:
        logging.warning(f"kucoin {doc['symbol']} {doc['direction']}: when Blave's book began not noted on its stop ({type(e).__name__}: {e})")
        at = 0
    return {"began": at} if at else {}


def _of_book(r, since):
    """An ended stop is of the book that began at `since` (epoch, 0 = any): it ended later, or was placed for that very book."""
    return r["at"] >= since or r.get("began") == since


def _as_ended(s):
    return {k: s[k] for k in ("cid", "id", "n", "px", "kind", "began") if k in s}


def _stops(doc, kind=None):
    return [s for s in doc.get("stops") or [] if kind in (None, s["kind"])]


def _known(doc, kind=None):
    """Not those KuCoin says it does not have."""
    return [s for s in _stops(doc, kind) if not s.get("gone_at")]


def _standing(doc, kind=None):
    return [s for s in _known(doc, kind) if s["state"] == "on"]


def _sum(stops):
    return sum(s["n"] for s in stops)


def _covered(doc, kind):
    """What is owed of that kind stands."""
    owe = (doc.get("owed") or {}).get(kind)
    return owe is None or _sum(s for s in _standing(doc, kind) if dec(s["px"]) == dec(owe["px"])) >= owe["n"]


def _arrived(doc, kind):
    """One that was sent is there: no longer owed when nothing lacks, else the next one is sent as if for the first time."""
    if _covered(doc, kind):
        (doc.get("owed") or {}).pop(kind, None)
        if kind == BOOK:
            doc.pop("came_off", None)
    else:
        for k in ("tries", "sent_at", "gave_up_told"):
            doc["owed"][kind].pop(k, None)


def _in_transit(doc, kind=None):
    """Sent, and it is not known whether they arrived."""
    return [s for s in _stops(doc, kind) if s["state"] == "sent" and not s.get("answered")]


_me = {}


def _this_process():
    """The same for as long as it lives: a machine under load does not say every time when it began."""
    pid = os.getpid()
    if pid not in _me:
        _me[pid] = f"{pid}:{guard._proc_started(pid) or ''}"
    return _me[pid]


def _closed_elsewhere(doc):
    """The close its stop came off for is still another process's to send. When that one began cannot be read: taken to
    be running for CLOSE_RUNS_S."""
    c = doc.get("closing") or {}
    by = str(c.get("by") or "")
    pid, _, stamp = by.partition(":")
    if not pid or pid == str(os.getpid()) or guard._process_gone(by):
        return False
    return bool(stamp) and guard._proc_started(int(pid)) == stamp or time.time() - c["at"] <= CLOSE_RUNS_S


def _given_up(doc):
    """Orders are held, a stop was being made smaller (shrink_paused), and what came off did not go on again, or the program that did it is gone:
    none is placed for it until trading is started. A close that began since is another matter."""
    s, c = doc.get("shrink"), doc.get("closing")
    if not s or c and c["at"] != s["at"] or _may_place():
        return False
    return bool(s.get("failed")) or s["by"] != _this_process() and not _closed_elsewhere({"closing": s})


def _figure(doc, n):
    return f"{(n * dec(doc['lot'])).normalize():,f} {doc['symbol'].removesuffix('USDT')}"


def _shown(doc, px, has, want):
    """A stop as its owner is told of it: `has` contracts, for `want` of Blave's. `contracts` = `qty` in the unit the app takes."""
    return {"price": f"{dec(px).normalize():,f}", "kind": "sl", "stop_qty": _figure(doc, has), "qty": _figure(doc, want), "contracts": want}


def _many(stops, part, one, more):
    """The words for several of them are others (`more` in place of `one`, {field: value}): no single one is to be set to `part`.
    count = how many add up to stop_qty, each_over = every one of them alone is more than `part`."""
    return one if len(stops) < 2 else {**more, "count": len(stops), "each_over": min(s["n"] for s in stops) > part}


def _tell(doc, reason, stop=None, change=None, **more):
    """False = nobody was told."""
    try:
        from lib import venue_wiring
        return venue_wiring.sent_alert(venue_wiring.detect_venue(venue_wiring.read_env()) or "kucoin", doc["symbol"],
                                       doc["direction"], reason, change, None, stop=stop, **more)
    except Exception as e:
        logging.warning(f"kucoin {doc['symbol']}: stop notice not sent ({type(e).__name__}: {e})")
        return False


# ── what became of them ──────────────────────────────────────────────────────

def _leg(env, vsym, direction):
    """(rows, contracts held on that side, when that position was opened (epoch, 0 = not said))."""
    rows = acct.position_rows(env, vsym)
    row = next((r for r in rows if acct.side_of(r) == direction), {})
    return rows, _held(rows, direction), _here(row.get("openingTimestamp"))


def _until_listed(at):
    """Wait until the list of positions shows what ended at `at` (epoch)."""
    time.sleep(min(LIST_LAGS_S, max(0.0, at + LIST_LAGS_S - time.time())))


def _here(ms):
    """A time of KuCoin's by this computer's clock (epoch)."""
    ms = acct._num(ms)
    return (ms - acct._clock["ms"]) / 1000 if ms else 0.0


def _see(env, doc, s, held, opened):
    """One look at a stop by its id: `state` brought up to date, or moved to `ended`. held / opened: the position's, read
    BEFORE this. Raises when KuCoin does not say."""
    now = time.time()
    try:
        try:
            o = get_order(env, doc["symbol"], order_id=s.get("id"), client_order_id=s["cid"])
        except KucoinError as e:
            if not s.get("id") or not _no_such_order(e):
                raise
            o = get_order(env, doc["symbol"], client_order_id=s["cid"])   # its own id kept through the trigger (measured)
    except (KucoinError, requests.exceptions.RequestException) as e:
        if not (isinstance(e, KucoinError) and _no_such_order(e)):
            s.setdefault("unread", now)
            raise
        s.pop("unread", None)
        if s.get("id") and now - s["at"] < UNSEEN_S:
            raise
        if s.get("id"):
            s.setdefault("gone_at", now)   # it had it once
        elif s["at"] < now - FOUND_FOR_S:
            s.setdefault("gone_at", now)   # not found by our id any more, whatever became of it
        elif now - s.setdefault("none_at", now) >= UNKNOWN_MIN_AGE_S:
            doc["stops"].remove(s)         # said twice, that far apart: it never arrived
        return
    for k in ("unread", "none_at", "gone_at", "answered"):
        s.pop(k, None)
    s["id"] = o["order_id"]
    if s["state"] == "sent":   # it had arrived
        s["state"] = "on"
        _arrived(doc, s["kind"])
    if o["status"] == "open":
        s["state"] = "firing" if o["triggered"] or s.get("market") else "on"
        return
    at = _here(o["ended_ms"]) or now
    fired = bool(o["n"] or o["triggered"] or s.get("market"))
    # a funding settlement takes none off (measured once, K9): one that went around it is the user's too
    how = "fired" if fired else "off" if s.get("off") else "over" if not held or opened > at else "user"
    row = {**_as_ended(s), "at": at, "filled": o["n"], "how": how}
    if s.get("market"):
        row.update(market=True, good=bool(o["n"]))   # good: not told yet
    elif fired and not s.get("off") and s["kind"] == BOOK:
        row["short"] = True
    if fired and o["n"]:
        row["cuts"] = CUT_LOOKS
    doc["stops"].remove(s)
    doc.setdefault("ended", []).append(row)
    if s["kind"] == BOOK and how == "off":
        doc["came_off"] = s["cid"]
    elif s["kind"] == BOOK and how == "user":
        doc.pop("came_off", None)
    if how == "user" and s["kind"] == BOOK:
        doc["bare"] = {"cid": s["cid"], "n": s["n"] + ((doc.get("bare") or {}).get("n") or 0), "px": s["px"], "since": now, "at": at}
    guard.audit("kucoin_stop_ended", contract=doc["vsym"], direction=doc["direction"], order_id=s["id"], how=how,
                contracts=s["n"], filled=o["n"])


def _look_over(env, doc, held, opened, but=()):
    """Every stop on record looked at; those KuCoin did not say anything about (`unread`) are returned, but not one its owner has
    answered for. Saved."""
    unread = []
    for s in list(_stops(doc)):
        if s["cid"] in but:
            continue
        try:
            _see(env, doc, s, held, opened)
        except (KucoinError, requests.exceptions.RequestException) as e:
            if isinstance(e, KucoinError) and e.code == acct.UNVERIFIED:
                raise
            logging.warning(f"kucoin {doc['symbol']} {doc['direction']}: stop {s['cid']} not read ({type(e).__name__}: {str(e)[:120]})")
            if not s.get("answered"):
                unread.append(s)
    if not unread:
        doc.pop("unread", None)
    _save(doc)
    return unread


def _unread_error(doc):
    e = KucoinError(f"kucoin {doc['symbol']} {doc['direction']}: what became of Blave's stop cannot be read now")
    e.list_unread = True
    return e


def _fired(doc, since=0):
    return [r for r in doc.get("ended") or [] if r["kind"] == BOOK and r["filled"] and _of_book(r, since)]


def _fired_n(doc, since=0):
    return sum(r.get("ours", r["filled"]) for r in _fired(doc, since))


def _mark_ours(doc, part=None, since=None):
    """How much of what a stop closed was Blave's: no more than its book had (`part`, contracts; None = what the book says,
    left for later while an execution is under way: its fills are not in the book). The rest was the user's: they are told."""
    rows = [r for r in _fired(doc) if "ours" not in r]
    if not rows:
        return
    if part is None:
        from lib import venue_wiring
        try:
            if venue_wiring._executing(doc["symbol"]):
                return
            row = venue_wiring._book_row(doc["symbol"], -1.0 if doc["direction"] == "long" else 1.0)
        except Exception as e:
            logging.warning(f"kucoin {doc['symbol']}: whose a stop's fill was is not known yet ({type(e).__name__}: {e})")
            return
        if row is not None and row["legacy"]:
            return
        part = None if row is None else _in_contracts(doc, row["owned"])
        since = venue_wiring._epoch(row.get("since")) if row else 0
    for r in sorted(rows, key=lambda r: r["at"]):
        if part is None or not _of_book(r, since or 0):   # the whole position is Blave's; or of a book that is over
            r["ours"] = r["filled"]
            continue
        left = max(0, part - sum(x["ours"] for x in _fired(doc, since or 0) if "ours" in x))
        r["ours"] = min(r["filled"], left)
        if r["ours"] < r["filled"]:
            r["yours"] = r["filled"] - r["ours"]
    _save(doc)


def _part(doc):
    """Contracts of Blave's on that side less what its stops closed; None = the whole position, or not to be read (raises)."""
    from lib import venue_wiring
    qty = venue_wiring.book_stop_qty(doc["symbol"], doc["direction"])
    return None if qty is None else _in_contracts(doc, qty)


def _due(doc):
    """Those that fired and did not close their own contracts, which Blave is to close at the market (_make_good). Not when orders are
    held, nor GOOD_WAIT_S after its end: then their owner is told instead, and may close it themselves, so it is not Blave's any more. While
    KuCoin refuses it for the region it is, however long: that is what the owner was told, as for any close."""
    rows = [r for r in doc.get("ended") or [] if r.get("short") and r["filled"] < r["n"] and not r.get("made") and (r.get("region") or time.time() - r["at"] < GOOD_WAIT_S)]
    return rows if rows and _may_place() else []


def _untold(doc):
    """A stop that ended of which it is not worked out yet whose it closed, or not said."""
    return any("ours" not in r or r.get("yours") for r in _fired(doc)) or any(r.get("short") or r.get("good") or r.get("cuts") for r in doc.get("ended") or [])


def _tell_ended(doc, held):
    """What a stop closed of the user's, what Blave closed in place of one, one that fired and left some of Blave's part, and that one stands again where its owner
    was told of none: once each, tried again until it is out."""
    if doc.get("missing_told") is not None and not doc.get("owed") and _standing(doc) and _tell(doc, "restored"):
        doc.pop("missing_told")
    rows = [r for r in doc.get("ended") or [] if r.get("yours")]
    if rows and _tell(doc, "took_yours", stop=_shown(doc, rows[0]["px"], sum(r["filled"] for r in rows), sum(r["yours"] for r in rows))):
        for r in rows:
            r.pop("yours")
    if any(s["state"] == "firing" for s in _stops(doc, BOOK)):
        return   # the others at that price, or Blave's order for the rest, are still being filled
    rows = [r for r in doc.get("ended") or [] if r.get("good")]
    if rows and _tell(doc, "closed_by_blave", stop=_shown(doc, rows[0]["px"], sum(r["filled"] for r in rows), sum(r["filled"] for r in rows))):
        for r in rows:
            r.pop("good")
    rows = [r for r in doc.get("ended") or [] if r.get("short")]
    if not rows:
        return
    try:
        part = _part(doc)
    except Exception:
        return
    left = min(held, held if part is None else part)
    if left >= 1 and _due(doc):
        return
    # 'unfilled': it did not close its own quantity; 'fired': it did, and had not followed the book up yet
    if left < 1 or _standing(doc, BOOK) or _tell(doc, "stop_short", stop=_shown(doc, rows[0]["px"], sum(r["filled"] for r in rows), left),
                                                 change="unfilled" if any(r["filled"] < r["n"] for r in rows) else "fired"):
        for r in rows:
            r.pop("short")


def _tell_cut_by_stops(env, doc, held, opened):
    """The same as _tell_cut after a stop of Blave's, or its order for what one left, closed something. Nothing was read before it went, so
    those that KuCoin took off are looked for among the orders that ended around then: one its owner took off in those seconds reads the same,
    and one made smaller is not seen; a stop of theirs that did not trigger is none of it. held / opened: the position's, read once the list shows that close. Never raises."""
    rows = [r for r in doc.get("ended") or [] if r.get("cuts")]
    if not rows or time.time() - max(r["at"] for r in rows) < LIST_LAGS_S:
        return   # the next round
    try:
        ends = [r["at"] for r in rows if held and r["at"] >= opened and time.time() - r["at"] < RECENT_FILLS_S]
        done = _request("GET", "/api/v1/recentDoneOrders", env, {"symbol": doc["vsym"]}) if ends else []
        _say_cut(doc["vsym"], [str(o["id"]) for o in done if o.get("cancelExist") is True and not acct._num(o.get("filledSize")) and _users_close(o, doc["direction"])
                               and (not o.get("stop") or o.get("stopTriggered") is True)
                               and any(-CUT_BEFORE_S <= _here(o["endAt"]) - at <= CUT_AFTER_S for at in ends)])
    except Exception as e:
        logging.info(f"kucoin {doc['symbol']}: what became of the user's closing orders at a stop not read ({type(e).__name__})")
        for r in rows:
            r["cuts"] -= 1
        return
    for r in rows:
        r.pop("cuts")


# ── taking them off, putting them on ─────────────────────────────────────────

def _none_goes():
    """Not even a smaller one, or one in place of what a close took off, goes on (guard.kept_stop): trading was not started since a restart, or the account is held."""
    return guard.restart_stopped() or guard.account_held("kucoin")


def _leave(doc):
    """Blave's stops stand for as much as they are to, or more, and none could go on in their place: they stay as they are, until trading is started."""
    for s in _standing(doc, BOOK):
        for k in ("stuck", "off"):
            s.pop(k, None)
    (doc.get("owed") or {}).pop(BOOK, None)


def _may_place():
    """A stop taken off now could be put back: not while orders are held. A cancel would still pass."""
    return not (guard.halted() or guard.restart_stopped() or guard.account_held("kucoin"))


def _take_off(env, doc, stops, held, opened):
    """Cancel Blave's `stops` and read each to its end. What one of them filled is in `ended` then. Raises StopFiring,
    StopStays, KuCoin's own refusal (300015: it is settling), or that it cannot be read; what went is written down either way."""
    refused = None
    for s in stops:
        if s["state"] == "firing":
            continue
        s["off"] = time.time()
        _save(doc)   # before it leaves: one gone without a note reads as the user's doing
        try:
            if s.get("id"):
                _request("DELETE", f"/api/v1/orders/{s['id']}", env, symbol=doc["symbol"])
            else:
                _request("DELETE", f"/api/v1/orders/client-order/{s['cid']}", env, {"symbol": doc["vsym"]}, symbol=doc["symbol"])
        except _SendUnknown:
            pass
        except KucoinError as e:
            if e.code not in (NOT_CANCELABLE, "100001", "404000"):
                s.pop("off")
                refused = refused or e
        except Exception:
            s.pop("off")
            _save(doc)
            raise
    unread = []
    for i in range(LOOK_TRIES):
        time.sleep(LOOK_GAP_S if i else 0)
        here = [s for s in stops if s in _stops(doc)]
        if not here:
            break
        unread = [s for s in _look_over(env, doc, held, opened, but={s["cid"] for s in _stops(doc)} - {s["cid"] for s in here}) if s in here]
        if not unread and all(s["state"] != "on" or not s.get("off") for s in here if s in _stops(doc)):
            break
    here = [s for s in stops if s in _known(doc)]
    for s in here:
        if s["state"] == "on" and s.get("off") and not s.get("unread"):   # not one KuCoin takes no cancel for now
            s.setdefault("stuck", time.time())
    _save(doc)
    if any(s["state"] == "firing" for s in here):
        raise StopFiring(f"kucoin {doc['symbol']} {doc['direction']}: Blave's stop has triggered and is being filled — nothing is sent beside it")
    if refused:
        raise refused
    if unread:
        raise _unread_error(doc)
    if any(s["state"] == "on" for s in here):
        raise StopStays(f"kucoin {doc['symbol']} {doc['direction']}: Blave's stop still stands after its cancel")


def _stop_cid():
    return STOP_CID + time.strftime("%y%m%d%H%M%S", time.gmtime()) + f"{int(time.time() * 1e6) % 1000000:06d}"


def _is_past(direction, mark, px):
    return mark <= float(px) if direction == "long" else mark >= float(px)


def _may_put(env, doc, kind, px):
    """Raises when one is not placed now: not when the price is past it, nor beside one that is not known to have arrived, nor
    when SENDS_IN_DOUBT in a row left it unknown whether they stand. Asked before one comes off for it, too."""
    owe = doc["owed"][kind]
    owe.pop("region", None)
    if _in_transit(doc, kind):
        raise StopUnrecognised(f"kucoin {doc['symbol']} {doc['direction']}: whether the last stop sent stands is not known yet — none is placed beside it")
    if owe.get("tries", 0) >= SENDS_IN_DOUBT:
        raise StopUnrecognised(f"kucoin {doc['symbol']} {doc['direction']}: {SENDS_IN_DOUBT} stops were sent and it was never known "
                               f"whether they stand — no more are; look in the KuCoin app")
    try:
        mark = get_mark_price(env, doc["symbol"])
    except Exception as e:   # KuCoin says itself what it thinks of the price
        logging.warning(f"kucoin {doc['symbol']}: mark price not read before a stop ({type(e).__name__})")
        mark = None
    if mark is not None and _is_past(doc["direction"], mark, px):
        owe["passed"] = True
        _save(doc)
        raise PricePassed(f"kucoin {doc['symbol']} {doc['direction']}: the mark price {mark:g} is past the stop {px}, so it is not placed")
    owe.pop("passed", None)


def _put(env, doc, kind, n, px, rows, was=None):
    """One stop of `n` contracts, on the mark price. Written down before it leaves. was = the contracts of those a close took
    off, less what is back: that much may go back while trading is paused (guard.kept_stop). Whatever fails, it stays owed."""
    _may_put(env, doc, kind, px)
    owe, cid = doc["owed"][kind], _stop_cid()
    body = _body(doc["vsym"], doc["direction"], n, True, _close_terms(env, doc["vsym"], rows, doc["direction"]), cid, type="market",
                 stop="down" if doc["direction"] == "long" else "up", stopPrice=px, stopPriceType="MP")
    s = {"cid": cid, "id": None, "n": n, "px": px, "kind": kind, "at": time.time(), "state": "sent", **_began(doc, kind)}
    doc.setdefault("stops", []).append(s)
    _save(doc)
    try:
        if was:
            with guard.kept_stop(doc["symbol"], n, was, {k: body[k] for k in _AUDIT_KEYS if k in body}, "kucoin_put_back"):
                data = _request("POST", "/api/v1/orders", env, body, symbol=doc["symbol"])
        else:
            data = _request("POST", "/api/v1/orders", env, body, symbol=doc["symbol"])
    except _SendUnknown as e:
        owe.update(tries=owe.get("tries", 0) + 1, sent_at=time.time())
        _save(doc)
        raise StopUnrecognised(f"kucoin {doc['symbol']} {doc['direction']}: a stop was sent and it is not known whether it stands ({e})") from e
    except Exception as e:
        doc["stops"].remove(s)
        if acct.region_blocked(e):
            owe["region"] = True
        _save(doc)
        raise
    s.update(id=str(data.get("orderId") or "") or None if isinstance(data, dict) else None, state="on")
    _arrived(doc, kind)
    if kind == BOOK:
        doc.pop("bare", None)
        doc.pop("stays", None)
    _save(doc)
    try:
        _see(env, doc, s, _held(rows, doc["direction"]), 0.0)   # it may have triggered, or KuCoin ended it, right away
        _save(doc)
    except Exception as e:
        logging.warning(f"kucoin {doc['symbol']}: a stop just placed not read back ({type(e).__name__})")


def _pieces(n, cap):
    return [cap] * (n // cap) + ([n % cap] if n % cap else [])


def _plan(have, want, cap, alone):
    """(those of `have` that stay, the sizes to add) for `want` contracts, in stops of `cap` at most and STOPS_MOST of them. More
    is wanted: they stay and the difference is added. Less: as many as fit stay. alone (nothing of the user's beside them):
    what one stop can cover is one stop."""
    have = sorted((s for s in have if s["n"] <= cap), key=lambda s: -s["n"])
    if want < 1:
        return [], []
    if _sum(have) == want and len(have) <= STOPS_MOST:
        return have, []
    if alone and want <= cap:
        keep = [s for s in have if s["n"] == want][:1]
        return keep, [] if keep else [want]
    keep = []
    for s in have:
        if _sum(keep) + s["n"] <= want:
            keep.append(s)
    add = _pieces(want - _sum(keep), cap)
    if len(keep) + len(add) > STOPS_MOST:   # many small ones: made into large ones
        keep = [s for s in keep if s["n"] == cap][:STOPS_MOST]
        add = _pieces(want - _sum(keep), cap)[:STOPS_MOST - len(keep)]
    return keep, add


def _confirm_stops(env, doc, stops, held, opened):
    """After one was placed beside others each is read, before an old one goes. Raises when KuCoin does not say."""
    for s in stops:
        for i in range(LOOK_TRIES):
            time.sleep(LOOK_GAP_S if i else 0)
            try:
                _see(env, doc, s, held, opened)
                break
            except (KucoinError, requests.exceptions.RequestException) as e:
                logging.info(f"kucoin {doc['symbol']}: a stop just placed not read back ({type(e).__name__})")
        else:
            _save(doc)
            raise _unread_error(doc)
    _save(doc)


def _placing(e):
    e.placing = True
    return e


def _shape(env, doc, kind, want, px, rows, opened, was=None, part=None, bounded=False):
    """Blave's stops of that kind become `want` contracts at `px`, less what they close meanwhile: the new ones are placed and
    read back, then the old ones go. Beside a part of the user's the two together would close some of theirs, so there they
    never add up to more than `part` (Blave's there now; `want` when not given): an old one goes first where a new one would make it so.
    One step at a time, each planned from what stands. Without `was` nothing is placed or taken off that could not be put
    back. want < 1: only off. bounded: raises _More after CHANGES_MOST, never between one taken off and the one in its place. Returns the ids taken off. What is raised for one that could not be placed has `placing`."""
    held, out = _held(rows, doc["direction"]), []
    before, placed, unread, lost = {r["cid"] for r in doc.get("ended") or []}, False, False, 0   # unread: placed, and not read since
    changes, open_, new = 0, False, []   # open_: one came off for the next to go on; new: the ids of those placed
    part = want if part is None else part
    alone = held - _sum(s for s in _known(doc) if s["kind"] != kind) <= part
    apart = bool(((doc.get("owed") or {}).get(kind) or {}).get("apart"))   # an earlier turn saw it (_More)
    rules = get_contract_rules(env, doc["symbol"]) if want >= 1 else {}
    cap = min([n for n in (rules.get("max_market"), rules.get("max_limit")) if n] or [max(want, 1)])

    def go(stops):
        nonlocal changes
        changes += len(stops)
        try:
            _take_off(env, doc, stops, held, opened)
        finally:
            here = {s["cid"] for s in _stops(doc)}
            out.extend(s["cid"] for s in stops if s["cid"] not in here)

    for _ in range(4 * STOPS_MOST):
        ended = [r for r in doc.get("ended") or [] if r["cid"] not in before and r["kind"] == kind]
        gone, mine = sum(r["filled"] for r in ended), _known(doc, kind)
        goal = want - gone
        went = {r["cid"] for r in ended if not r["filled"]} - set(out) if placed else ()   # as these came: KuCoin's doing, not its owner's
        if (doc.get("bare") or {}).get("cid") in went:
            doc.pop("bare")
        keep, add = _plan([s for s in mine if s["state"] == "on" and dec(s["px"]) == dec(px)] if goal >= 1 else [], goal, cap, alone)
        drop = [s for s in mine if s not in keep]
        if goal >= 1 and (add or drop) and was is None and not _may_place():
            raise guard.Halted(f"{doc['symbol']} {doc['direction']}: orders are held, Blave's stop is left as it is")
        if add and any(s["state"] == "firing" for s in mine):
            raise StopFiring(f"kucoin {doc['symbol']} {doc['direction']}: Blave's stop has triggered and is being filled — nothing is sent beside it")
        if goal >= 1 and (add or _sum(keep) < goal):
            doc.setdefault("owed", {}).setdefault(kind, {"since": time.time()}).update(n=goal, px=px)
            if kind == BOOK and (doc.get("moves") or {}).get("px") == px:
                doc.pop("moves")
        if add and len(went) > lost:   # once more, not beside the old ones
            if lost:
                _save(doc)
                raise _placing(KucoinError(f"kucoin {doc['symbol']} {doc['direction']}: a stop ended right after it was placed"))
            lost = len(went)
            doc["owed"][kind]["apart"] = apart = True
        if bounded and changes >= CHANGES_MOST and (add or drop) and not open_:
            if unread:
                _confirm_stops(env, doc, [s for s in mine if s["cid"] in new], held, opened)
                unread = False
                continue
            _save(doc)
            raise _More(out)
        if add:
            over = _sum(mine) + add[0] - (part - gone) if apart or not alone else 0
            try:
                if over > 0 and drop:
                    _may_put(env, doc, kind, px)
                    if _none_goes():
                        raise guard.Halted(f"{doc['symbol']} {doc['direction']}: Blave's stop is left as it is, the one in its place could not go on")
                else:
                    _put(env, doc, kind, add[0], px, rows, was and max(0, was - _sum(keep)))
                    placed, unread, open_ = True, True, False
                    new.append(_stops(doc)[-1]["cid"] if _stops(doc) else None)
                    changes += 1
                    continue
            except Exception as e:
                _save(doc)
                raise _placing(e)
            go([min((s for s in drop if s["n"] >= over), key=lambda s: s["n"], default=max(drop, key=lambda s: s["n"]))])
            open_ = True
        elif unread and len(mine) > 1:
            _confirm_stops(env, doc, mine, held, opened)
            unread = False   # one of them may be gone again: planned anew
        elif drop:
            go(drop[:CHANGES_MOST] if bounded else drop)
        else:
            break
    for s in keep:
        for k in ("stuck", "off"):
            s.pop(k, None)
    if goal < 1 or _sum(keep) >= goal:
        (doc.get("owed") or {}).pop(kind, None)
        if kind == BOOK and goal >= 1:   # off for a close, it may have to go back
            doc.pop("came_off", None)
    else:
        logging.error(f"kucoin {doc['symbol']} {doc['direction']}: stops for {_sum(keep)} of {goal} contracts, the rest has none")
    _save(doc)
    return out


def _fewer(env, doc, most, held, opened):
    """The book's stops add up to no more than `most`: whole ones go, none is placed."""
    over = sorted(_known(doc, BOOK), key=lambda s: s["n"])
    while over and _sum(over) > max(0, most):
        _take_off(env, doc, [over.pop()], held, opened)


def _price(doc, kind):
    """The price its stop has, or is to have."""
    return next((x["px"] for x in (kind == BOOK and _may_place() and doc.get("moves"), (doc.get("owed") or {}).get(kind), *_stops(doc, kind)[::-1], kind == BOOK and doc.get("closing"),
                             *(_due(doc) if kind == BOOK else ())) if x), None)


def _fixed_n(doc):
    return sum(s["n"] for s in _known(doc, FIXED))


# ── a close and the stops beside it ──────────────────────────────────────────

_unnoted = {}   # pid → contracts of the orders of a close that could not be written down: taken to have filled


def _note_close(vsym, direction, cid, n=None, filled=None):
    """An order of a close this process took a stop off for (doc["closing"]): sent (n), or what it filled."""
    pid = _pid(vsym, direction)
    try:
        if (_load(pid).get("closing") or {}).get("by") != _this_process():
            return
        with _locked():
            doc = _load(pid)
            orders = (doc.get("closing") or {}).setdefault("orders", [])
            if n is not None:
                orders.append({"cid": cid, "n": n, "filled": None})
            for o in orders:
                if o["cid"] == cid and filled is not None:
                    o["filled"] = filled
            _save(doc)
    except Exception as e:   # the order itself is not held back
        _unnoted[pid] = _unnoted.get(pid, 0) + (n or 0)
        logging.warning(f"kucoin {vsym}: an order of a close not noted ({type(e).__name__}: {e})")


def _beside(vsym, direction):
    """Contracts of the user's a close leaves alone, while it goes out beside a stop of Blave's that does not go (stopped_out)."""
    b = _load(_pid(vsym, direction)).get("beside") or {}
    return b["n"] if b.get("by") == _this_process() and time.time() - b["at"] < BESIDE_S else 0


def _make_room(env, vsym, direction, rows, n):
    """Right before an order: Blave's stops there and this close (n contracts, 0 = an entry) are no more than the position.
    KuCoin cancels a stop larger than the position at its trigger, and nothing is closed (measured). stopped_out has seen to it for a close the book sized: then
    nothing is asked here. An entry does not go when that fails; a close does."""
    pid, held = _pid(vsym, direction), _held(rows, direction)
    fits = lambda d: sum(s["n"] for s in _stops(d) if not s.get("stuck") and not s.get("gone_at")) + n <= held   # noqa: E731
    if fits(_load(pid)) or not held:
        return
    try:
        with _locked():
            doc = _load(pid)
            _look_over(env, doc, held, 0.0)
            _mark_ours(doc)
            if fits(doc):
                return
            fixed, book = _fixed_n(doc), sum(s["n"] for s in _known(doc, BOOK))
            if n and book and not doc.get("closing"):
                doc["closing"] = {"left": book, "was": book, "px": _price(doc, BOOK), "at": time.time(), "by": _this_process(), "orders": []}
            if fixed > held - n:
                _shape(env, doc, FIXED, held - n, _price(doc, FIXED), rows, 0.0, was=fixed if n else None)
            if book:
                _shape(env, doc, BOOK, max(0, min(book, held - n - _fixed_n(doc))), _price(doc, BOOK), rows, 0.0, was=book if n else None, part=book)
    except Exception as e:
        if not n and not isinstance(e, PricePassed):
            raise
        logging.warning(f"kucoin {vsym} {direction}: Blave's stop not made to fit beside a close ({type(e).__name__}: {e})")


def stopped_out(env, symbol, direction, since=0, wait=False, closing=False, taking=None, user_close=False):
    """(coin, unknown): what Blave's stops on that side closed since `since` (epoch: when its book last began), and those
    nobody can say the end of: [{pid, id, qty, asked, gone_at, apart, ask}]; asked = parked already.
    closing: a close is about to leave for what is left of that much coin (the book's, less what this execution sold). Its
    stop is one for the rest first: off for a close of all, for `closing` less what it closed less `taking` otherwise. That
    goes back up when the close takes less (put_back_unclosed). user_close: the user asked for it, no round comes back for it:
    what passes by itself is waited for here. Raises when that close is not to go now."""
    pid, doc = _of(symbol, direction)
    if pid is None:
        return 0.0, []
    if not closing:
        return _looked(env, pid, since)
    try:
        return _cleared(env, pid, since, closing, taking, user_close)
    except Exception:
        put_back_unclosed(env, symbol, direction)
        raise


def _parked_ids(doc):
    """The client ids of the parked orders, read ahead of the lock: a close-all holds the park file's while it waits for
    this one. Only asked for when a stop's end is not known."""
    if not any(s.get("gone_at") or s.get("unread") or s.get("asked") for s in _stops(doc)):
        return None
    from lib import unconfirmed
    return {str(r.get("client_order_id")) for r in unconfirmed.load().values()}


def _park_cid(pid, s):
    return f"kcstop.{pid}.{s['cid']}"


def _note_parked(pid, doc, parked):
    for s in _stops(doc) if parked is not None else ():
        if _park_cid(pid, s) in parked:
            s["asked"] = True
        else:
            s.pop("asked", None)


def _unknown(pid, doc):
    return [{"pid": pid, "id": s["cid"], "qty": _in_coin(doc, s["n"]), "asked": bool(s.get("asked")), "gone_at": s["gone_at"], "apart": False,
             "ask": {"stop_case": "gone", "stop_kind": "sl", "side": doc["direction"], "qty": _figure(doc, s["n"])}}
            for s in _stops(doc, BOOK) if s.get("gone_at") and not s.get("answered")]


def _looked(env, pid, since):
    doc = _load(pid)
    if not doc.get("stops") and not _untold(doc):
        return _in_coin(doc, _fired_n(doc, since)), []
    parked = _parked_ids(doc)
    with _locked():
        doc = _load(pid)
        _, held, opened = _leg(env, doc["vsym"], doc["direction"])
        unread = _look_over(env, doc, held, opened)
        _mark_ours(doc)
        _note_parked(pid, doc, parked)
        _tell_ended(doc, held)
        _save(doc)
    if any(not s.get("gone_at") for s in unread):
        raise _unread_error(doc)
    return _in_coin(doc, _fired_n(doc, since)), _unknown(pid, doc) if held else []


def _cleared(env, pid, since, closing, taking, user_close):
    stays = unread = 0
    doc = _load(pid)
    parked, row = _parked_ids(doc), _book_row(doc["symbol"], doc["direction"])   # ahead of the lock
    while True:
        try:
            return _clear(env, pid, since, closing, taking, parked, row, user_close, go=stays >= STAY_TRIES, sure=unread >= LOOK_TRIES - 1)
        except StopStays:
            stays += 1
            if stays > STAY_TRIES:
                raise
            time.sleep(STAY_GAP_S)
        except (StopFiring, KucoinError) as e:
            if getattr(e, "list_unread", None) and unread < LOOK_TRIES:
                unread += 1
                time.sleep(LOOK_GAP_S)
            elif not user_close or not (isinstance(e, StopFiring) or e.code == SETTLING) or not _wait_a_little():
                raise


def _clear(env, pid, since, closing, taking, parked, row, user_close, go, sure):
    """One try of _cleared. row: _book_row. go: a stop that stands after STAY_TRIES cancels holds the close back no more than its rules say.
    sure: one that cannot be read by now is put in question, and the close goes on for what surely is Blave's."""
    with _locked():
        doc = _load(pid)
        doc.pop("beside", None)
        rows, held, opened = _leg(env, doc["vsym"], doc["direction"])   # before the stops: one that fires after this is seen below
        unread = [s for s in _look_over(env, doc, held, opened) if s["kind"] == BOOK]
        if unread and not sure:
            raise _unread_error(doc)
        for s in unread:
            s.setdefault("gone_at", time.time())
        _note_parked(pid, doc, parked)
        mine = _stops(doc, BOOK)
        whole = sum(s["n"] for s in mine) + _fired_n(doc, since) if closing is True else _in_contracts(doc, closing)
        _mark_ours(doc, whole, since)
        _save(doc)
        answer = lambda: (_in_coin(doc, _fired_n(doc, since)), _unknown(pid, doc) if held else [])   # noqa: E731
        asked = sum(s["n"] for s in mine if s.get("gone_at") and not s.get("answered"))
        left = whole - _fired_n(doc, since) - asked
        takes = left if taking is None else min(left, _in_contracts(doc, taking))
        if left < 1 or takes < 1 or not held:   # nothing of it leaves
            return answer()
        off = [s for s in mine if not s.get("gone_at") and not s.get("answered")]
        n_was, px = _sum(off), _price(doc, BOOK)
        rest = max(0, min(left - takes, held - takes - _fixed_n(doc)))
        was = n_was or ((doc.get("owed") or {}).get(BOOK) or {}).get("n") or (doc.get("closing") or {}).get("was") or 0
        if px is not None:
            if doc.get("closing"):   # an earlier part of this close: what it took is not in the book yet
                _took(env, doc)
                _note_unbooked(doc)
            doc["closing"] = {"left": left, "was": was, "px": px, "at": time.time(), "by": _this_process(), "orders": [], "row": row}
            _unnoted.pop(pid, None)
            _save(doc)
        fixed = _fixed_n(doc)
        try:
            if fixed > held - takes:
                _shape(env, doc, FIXED, held - takes, _price(doc, FIXED), rows, opened, was=fixed)
            if px is not None:
                try:
                    _shape(env, doc, BOOK, rest, px, rows, opened, was=was, part=left)
                except Exception as e:   # owed: the close itself does not wait for the smaller stop
                    if not getattr(e, "placing", False):
                        raise
                    logging.warning(f"kucoin {doc['symbol']} {doc['direction']}: the smaller stop for a part close not placed ({type(e).__name__}: {e})")
                    if held > left:   # those that stand would close some of the user's once this close is through
                        _fewer(env, doc, whole - _fired_n(doc, since) - asked - takes, held, opened)
        except StopStays:
            _mark_ours(doc, whole, since)
            left = whole - _fired_n(doc, since) - asked
            if held > left:   # some of it is the user's: that stop may close theirs once this close is through
                if not go:
                    raise
                rounds, last = doc.get("stays") or (0, 0.0)
                if time.time() - last > CLOSE_RUNS_S:
                    rounds = 0   # of an exit that was called off
                if not user_close:
                    if time.time() - last >= STAY_ROUND_S:
                        rounds, last = rounds + 1, time.time()
                        doc["stays"] = [rounds, last]
                        _save(doc)
                    if rounds < STAY_ROUNDS:
                        raise
                doc["beside"] = {"n": held - left, "at": time.time(), "by": _this_process()}
            _save(doc)
            return answer()
        doc.pop("stays", None)
        _mark_ours(doc, whole, since)
        _save(doc)
        return answer()


def _took(env, doc):
    """Contracts the close under way took, or may have."""
    n = _unnoted.get(_pid(doc["vsym"], doc["direction"]), 0)
    for o in doc["closing"]["orders"]:
        if o["filled"] is None:
            try:
                got = get_order(env, doc["symbol"], client_order_id=o["cid"])
                if got["status"] != "open":
                    o["filled"] = got["n"]
            except Exception as e:
                logging.info(f"kucoin {doc['symbol']}: order {o['cid']} of a close not read ({type(e).__name__})")
        n += o["n"] if o["filled"] is None else o["filled"]
    return n


def _unresolved(env, doc):
    """What an order of the close did is not known. One KuCoin still has no order of after UNKNOWN_MIN_AGE_S never arrived."""
    _took(env, doc)
    if time.time() - doc["closing"]["at"] >= UNKNOWN_MIN_AGE_S:
        for o in doc["closing"]["orders"]:
            try:
                if o["filled"] is None:
                    get_order(env, doc["symbol"], client_order_id=o["cid"])
            except Exception as e:
                if isinstance(e, KucoinError) and _no_such_order(e):
                    o["filled"] = 0
    return any(o["filled"] is None for o in doc["closing"]["orders"])


def _book_row(symbol, direction):
    """[qty, cost] of that side in Blave's book as it is written, None = none, False = not read."""
    try:
        from lib import portfolio, venue_wiring
        for key, r in portfolio.ledger_book().items():
            sym, market = venue_wiring.split_key(key)
            if market != "spot" and sym.replace("-", "").upper() == symbol and (r["cost"] > 0) == (direction == "long"):
                return [r["qty"], r["cost"]]
    except Exception as e:
        logging.warning(f"kucoin {symbol}: Blave's book not read ({type(e).__name__})")
        return False
    return None


def _same_row(a, b):
    """Two readings of the book (_book_row) with nothing booked in between, as far as is known."""
    return a is not None and b is not None and (a is False or b is False or a == b)


def _note_unbooked(doc):
    """What the close under way took, for as long as the book does not have it: its row is the one from before the close."""
    c, was = doc["closing"], doc.get("unbooked")
    took = sum(o["filled"] or 0 for o in c["orders"])
    if took and c.get("row") is not None:
        left = c["left"] - took - sum(r["filled"] for r in _fired(doc, c["at"]))
        same = bool(was) and _same_row(was["row"], c["row"])
        doc["unbooked"] = {"row": c["row"] or same and was["row"], "left": min(left, was["left"]) if same else left, "at": time.time()}


def _less_unbooked(doc, row):
    """Contracts Blave's part is at most, where the book does not have a close yet; None = it has them all."""
    u = doc.get("unbooked")
    if u and not _same_row(u["row"], row):
        doc.pop("unbooked")
        return None
    if u and row and not u["row"]:
        u["row"] = row   # not readable as it closed: whether or not this one has it, `left` is what Blave has
    return u and max(0, u["left"] - sum(r["filled"] for r in _fired(doc, u["at"])))


def _put_back(env, pid, at, i, bounded):
    """One turn of put_back_unclosed for one side. at: when the close it is for began; another one since is not its own to end."""
    with _locked():
        doc = _load(pid)
        if _closed_elsewhere(doc) or _given_up(doc) or i and (doc.get("closing") or {}).get("at") != at:
            return
        doc.pop("beside", None)
        rows, held, opened = _leg(env, doc["vsym"], doc["direction"])
        c = doc.get("closing")
        if c is None:
            for kind in {s["kind"] for s in _stops(doc) if s.get("stuck")}:
                owe = (doc.get("owed") or {}).get(kind)
                if owe is None:
                    _take_off(env, doc, [s for s in _stops(doc, kind) if s.get("stuck")], held, opened)
                elif _may_place():   # else the old one is better than none
                    _shape(env, doc, kind, min(owe["n"], held), owe["px"], rows, opened, bounded=bounded)
            return
        if _look_over(env, doc, held, opened) and i:
            raise _unread_error(doc)
        fired = sum(r["filled"] for r in _fired(doc, c["at"]))
        want = min(c["left"] - _took(env, doc) - fired, held - _fixed_n(doc))
        sure = not _unnoted.get(pid) and all(o["filled"] is not None for o in c["orders"])
        _note_unbooked(doc)
        if want >= 1 and _none_goes() and _sum(_standing(doc, BOOK)) >= want:
            _leave(doc)
        elif want >= 1:
            try:
                _shape(env, doc, BOOK, min(want, c["was"] or want), c["px"], rows, opened, was=c["was"] or None, bounded=bounded)
            except PricePassed as e:   # owed: told, and it goes on when the price is back
                logging.warning(str(e))
        else:
            (doc.get("owed") or {}).pop(BOOK, None)
            if any(s.get("stuck") for s in _stops(doc, BOOK)):
                if sure:
                    doc.pop("closing")
                _take_off(env, doc, _stops(doc, BOOK), held, opened)
        if sure:   # else resize_protective_orders finds out what it did, with the price from here
            doc.pop("closing", None)
        _mark_ours(doc)
        _tell_ended(doc, held)
        _save(doc)


def put_back_unclosed(env, symbol=None, direction=None):
    """A close is over that did not take all it was to, or none: Blave's stop is one for what is left again, at its price;
    while trading is paused too, for no more than it had (guard.kept_stop). One that did not go when it was cancelled is
    cancelled again. While none can go on at all (_none_goes) one that stands stays. What cannot be done stays owed (tell_missing_stops). None given = every side. Never raises."""
    name = symbol and str(symbol).upper().replace("-", "")
    try:
        docs = _docs()
    except Exception as e:
        logging.error(f"kucoin: stops to put back not read ({type(e).__name__}: {e})")
        return
    for pid, doc in docs:
        if name and (doc["symbol"], doc["direction"]) != (name, direction) or not (doc.get("closing") or any(s.get("stuck") for s in _stops(doc))):
            continue
        at = (doc.get("closing") or {}).get("at")
        try:
            _in_turns(lambda i, bounded: _put_back(env, pid, at, i, bounded))
        except Exception as e:
            logging.error(f"kucoin {pid}: the stop a close took off is not put back yet ({type(e).__name__}: {e})")
            if getattr(e, "settling", False):
                _again_later(pid)


def _again_later(pid):
    """KuCoin is settling: the stop goes back once that is over, so its owner is not told yet that it does not."""
    try:
        with _locked():
            doc = _load(pid)
            if doc.get("closing"):
                doc["closing"]["again"] = time.time() + SETTLE_AGAIN_S
                _save(doc)
    except Exception as e:
        logging.warning(f"kucoin {pid}: when to put its stop back not noted ({type(e).__name__}: {e})")


# ── the reconciler's rounds ──────────────────────────────────────────────────

def own_stop_legs():
    """{(symbol, direction): has a book-sized one}: what every round looks at. No network."""
    return {(d["symbol"], d["direction"]): bool(_stops(d, BOOK) or BOOK in (d.get("owed") or {}) or d.get("closing") or d.get("bare") or _due(d))
            for _, d in _docs() if d.get("stops") or d.get("owed") or d.get("closing") or d.get("bare") or _due(d)}


def resize_protective_orders(env, symbol, direction, book_qty=None, at_most=None):
    """Bring Blave's stops on one side to size: the book-sized one to min(book_qty, the position less a fixed one) — book_qty
    None leaves it — a fixed one down to the position when it is over it; and what is owed is put on. at_most = Blave's coin
    there when book_qty is 0 because all of it may have closed: one larger comes down to that. Returns the ids replaced."""
    pid, _ = _of(symbol, direction)
    if pid is None:
        return []
    return _in_turns(lambda i, bounded: _resize(env, pid, book_qty, at_most, i, bounded))


def _resize(env, pid, book_qty, at_most, i, bounded):
    """One turn of resize_protective_orders. A close that began since the last one has the stops now, and the rest is owed: the next round's."""
    doc, out, failed, row = _load(pid), [], None, None
    if not doc:
        return []
    direction = doc["direction"]
    if i and book_qty:
        now = _part(doc)
        book_qty = book_qty if now is None else min(book_qty, _in_coin(doc, now))
    if doc.get("closing") or doc.get("unbooked"):
        row = _book_row(doc["symbol"], direction)   # ahead of the lock
    busy = _under_way(doc["symbol"])   # so is this
    with _locked():
        doc = _load(pid)
        if _closed_elsewhere(doc) or i and (busy or doc.get("closing")):
            return []
        rows, held, opened = _leg(env, doc["vsym"], direction)
        before = {r["cid"] for r in doc.get("ended") or []}
        unread = _look_over(env, doc, held, opened)
        _mark_ours(doc)
        _tell_ended(doc, held)
        c = doc.get("closing")   # of a close that is over: the only note of the price
        if c and (doc.get("bare") or book_qty is not None and _in_contracts(doc, book_qty) < 1 and not at_most):
            c = doc.pop("closing") and None   # its owner took that stop off, or nothing of Blave's is left
        _save(doc)
        if unread:
            raise _unread_error(doc)
        if not held or any(s["state"] == "firing" or s.get("gone_at") and not s.get("answered") for s in _stops(doc)):
            return []
        for kind in (FIXED, BOOK):
            px, now = _price(doc, kind), sum(s["n"] for s in _known(doc, kind))
            due = (doc.get("owed") or {}).get(kind)
            if px is None or kind == BOOK and book_qty is None:
                continue
            if kind == FIXED:
                want = min(due["n"] if due else now, held)
            else:
                fired = sum(r["filled"] for r in _fired(doc) if r["cid"] not in before)   # since book_qty was read
                want = min(_in_contracts(doc, book_qty) - fired, held - _fixed_n(doc))
                if doc.get("bare"):   # its owner took one of them off: none is placed for it
                    want = min(want, now)
                if _in_contracts(doc, book_qty) < 1 and at_most:
                    want = min(now, held, _in_contracts(doc, at_most) - fired)
            if kind == BOOK and c:
                if _unresolved(env, doc):   # what the position still has may be the user's alone
                    if time.time() - c["at"] >= UNKNOWN_MIN_AGE_S and want >= 1 and not _standing(doc, BOOK):
                        doc.setdefault("owed", {}).setdefault(BOOK, {"n": want, "px": px, "since": c["at"]})   # told
                    continue
                _note_unbooked(doc)
            cap = _less_unbooked(doc, row) if kind == BOOK else None
            if cap is not None:
                want = min(want, cap)
                if want < 1:   # the price stays noted until the book has it
                    (doc.get("owed") or {}).pop(BOOK, None)
            if want < 1 or _in_transit(doc, kind):   # one is not known to stand yet; or
                continue   # none left in the book: cancel_book_stops, once it reads so twice
            if kind == BOOK and c:   # owed from here on: put back, or told
                if not _standing(doc, BOOK):
                    doc.setdefault("owed", {}).setdefault(BOOK, {"n": want, "px": px, "since": time.time()})
                doc.pop("closing")
                _save(doc)
            try:
                if kind == BOOK and (left := _due(doc)):
                    held = held if busy else _make_good(env, doc, want, left)
                    continue
                out += [(i, None) for i in _shape(env, doc, kind, want, px, rows, opened, bounded=bounded)]
            except _More as e:
                e.out = out + [(x, None) for x in e.out]
                raise
            except PricePassed as e:   # owed; its owner is told by tell_missing_stops, and it goes on when the price is back
                logging.warning(str(e))
                try:
                    if kind == BOOK and _goes_past(doc) and not busy:
                        held = _make_good(env, doc, want, [r for r in doc["ended"] if r["cid"] == doc["came_off"]], want)
                except Exception as e:
                    failed = failed or e
            except Exception as e:
                failed = failed or e
                if kind == BOOK and not getattr(e, "unseen", None):
                    _look_again_soon(doc)
        _tell_ended(doc, held)
        _save(doc)
    if failed:
        raise failed
    return out


def _look_again_soon(doc):
    """KuCoin was not read, so what a stop left is not closed yet: a round within seconds, not at the heartbeat. For as long as Blave is to
    close it (_due). Not while KuCoin refuses a close or a stop, this one's for the region or any other's: the round would send that again."""
    from lib import portfolio
    due = _due(doc)
    if due and not any(r.get("region") for r in due) and time.time() - _refused["at"] > GOOD_WAIT_S:
        portfolio._follow_again("kucoin", read=False, wait=READ_AGAIN_S)


def _under_way(symbol):
    """An order on the symbol is under way or of unknown outcome, or that cannot be read: the book may have more than Blave holds."""
    from lib import venue_wiring
    try:
        return venue_wiring._executing(symbol) or venue_wiring._parked(symbol)
    except Exception as e:
        logging.warning(f"kucoin {symbol}: orders under way not read ({type(e).__name__}: {e})")
        return True


def _goes_past(doc):
    """The price has passed the stop that is owed while an earlier one was off, by Blave's hand: Blave closes that part
    at the market. Not once its owner was told that none stands: they may have closed it. Nor a first stop (place_protective_orders raises)."""
    owe, off = (doc.get("owed") or {}).get(BOOK) or {}, [r for r in doc.get("ended") or [] if r["cid"] == doc.get("came_off")]
    return bool(owe.get("passed") and off and not doc.get("missing_told") and (off[0].get("region") or time.time() - owe["since"] < GOOD_WAIT_S) and _may_place())


def _fills_since(env, doc, at):
    """The fills of that side since `at` (epoch), None = not all of them: longer ago than KuCoin lists, or as many as it lists at the most."""
    if at < time.time() - RECENT_FILLS_S:
        return None
    rows = _request("GET", "/api/v1/recentFills", env, {"symbol": doc["vsym"]})   # /fills lags (KuCoin's docs)
    return None if len(rows) >= FILLS_MOST else [r for r in rows if _here(r["createdAt"]) >= at and r.get("positionSide") in (None, "BOTH", doc["direction"].upper())]


def _steady(env, doc, rows):
    """The position stays as it is in `rows` for STEADY_S. A fill is listed a moment later: the fills read after this have what was traded before it,
    and what is traded meanwhile shows here. Raises when the answers take too long: the lock is held."""
    start = time.time()
    is_ = lambda rs: [(r.get("currentQty"), r.get("openingTimestamp")) for r in rs if acct.side_of(r) == doc["direction"]]   # noqa: E731
    for _ in range(STEADY_S):
        time.sleep(1.0)
        if is_(acct.position_rows(env, doc["vsym"])) != is_(rows):
            logging.warning(f"kucoin {doc['symbol']} {doc['direction']}: the position changed right before what a stop left is closed — not closed yet")
            return False
        if time.time() - start > 2 * STEADY_S:
            raise requests.exceptions.Timeout("KuCoin answers too slowly to look at the position for long enough")
    return True


def _swapped_since(env, doc, at, ends=()):
    """Since `at` some of the position was sold by no stop of Blave's, and some was bought (of a short: the other way round). The size alone
    does not show it, and whose the rest is with it. Not readable, or not all of it listed (_fills_since) = yes. What was seen is kept on the stops
    `ends` (looked), for the next look to go on from: refused for the region, they are looked at for longer than KuCoin lists."""
    try:
        now = time.time()
        ours = {str(r.get("id")) for r in _stops(doc) + (doc.get("ended") or [])}
        rows = _fills_since(env, doc, at)
        if rows is None:
            return True
        sides = {r["side"] for r in rows if str(r.get("orderId")) not in ours}.union(*(r["looked"][1] for r in ends if r.get("looked")))
        for r in ends:
            r["looked"] = [max(at, now - FILLS_LAG_S), sorted(sides)]
        return len(sides) > 1
    except Exception as e:
        logging.warning(f"kucoin {doc['symbol']} {doc['direction']}: fills since its stop ended not read ({type(e).__name__}: {e})")
        return True


def _make_good(env, doc, want, ends, most=None):
    """What the stops `ends` were to close and did not (`most` contracts at the most): closed at the market, once for each of them. The
    position and the book are read again first. Written down before it leaves, or it does not leave; what it fills counts as a stop's
    (fired_qty), so the strategy's own exit does not sell it again and no round buys it back. Returns the contracts held after it.
    What is raised left everything as it was: nothing was taken, and it is tried again next round (GOOD_WAIT_S). Beside the
    user's, a position that has less than both parts, or whose parts are not known, or that does not stay as it is (_steady), waits WHOSE_WAIT_S at the most for the book to settle whose is
    gone, as an exit does (portfolio.follow_account): not known by then, nothing is sent and they are told.
    Refused for the region: told as a refused close is, and sent again each round until it is closed or none of Blave's is left."""
    from lib import portfolio, venue_wiring
    _until_listed(max((r["at"] for r in ends), default=0.0))
    rows, held, opened = _leg(env, doc["vsym"], doc["direction"])
    part, since = _part(doc), venue_wiring._book_since(doc["symbol"], doc["direction"])   # later too once the book has what the user sold: those that waited for it stay
    # of a book that is over. One closed and opened by hand since is not known whose, below: they are told
    for r in [r for r in ends if not (r.get("whose") or r.get("region") or _of_book(r, since))]:
        r.pop("short", None)
        ends.remove(r)
    most = sum(r["n"] - r["filled"] - r.get("sent", 0) for r in ends) if most is None else most if ends else 0
    rest = min(want, held - _fixed_n(doc), held if part is None else part) - _sum(_known(doc, BOOK))
    n, again = min(most, rest), any(r.get("region") for r in ends)
    if n >= 1:
        own, known = portfolio.beside_book(doc["symbol"], doc["direction"]) if part is not None else (0.0, time.time())
        theirs = None if own is None else int(dec(round(own / float(dec(doc["lot"])), 6)).to_integral_value(rounding=ROUND_CEILING))
        for r in ends if known else ():
            r.setdefault("known", known)   # as first looked at: what is agreed on after a swap does not tell it either
        if theirs is not None and (opened > min(r["at"] for r in ends) or not _steady(env, doc, rows) or _swapped_since(env, doc, min(r["looked"][0] if r.get("looked") else min(r["at"], r.get("known", known)) for r in ends), ends)):
            theirs = None   # what the user closed and bought back would look like Blave's: opened after the stop ended, or both sides in the fills since
        if theirs != 0 and (theirs is None or held - _fixed_n(doc) - theirs < min(want, part)):
            look = portfolio._follow_again if any(r.get("whose") for r in ends) else portfolio._kick_again   # two reads apart settle it: the first one now
            if time.time() - min(r.setdefault("whose", time.time()) for r in ends) < WHOSE_WAIT_S:
                logging.warning(f"kucoin {doc['symbol']} {doc['direction']}: how much of the position is the user's is not settled — what a stop left is not closed yet")
                look("kucoin", read=False)
                return held
            n = 0
    terms = _close_terms(env, doc["vsym"], rows, doc["direction"]) if n >= 1 else None
    cap = get_contract_rules(env, doc["symbol"])["max_market"] if n >= 1 else None
    owe, came_off, sent = (doc.get("owed") or {}).get(BOOK), doc.pop("came_off", None), []
    px = owe["px"] if owe else ends[-1]["px"] if ends else None
    for r in ends:
        r["made"] = True
    went, refused = 0, None

    def undo(s, region=False):
        doc["stops"].remove(s)
        if region or not sent:
            for r in ends:
                r.pop("made")
            if came_off:
                doc["came_off"] = came_off
    for size in _pieces(n, cap or n) if n >= 1 else ():
        s = {"cid": _stop_cid(), "id": None, "n": size, "px": px, "kind": BOOK, "at": time.time(), "state": "firing", "market": True, **_began(doc, BOOK)}
        doc.setdefault("stops", []).append(s)
        try:
            _save(doc)
            data = _request("POST", "/api/v1/orders", env, _body(doc["vsym"], doc["direction"], size, True, terms, s["cid"], type="market"), symbol=doc["symbol"])
        except _SendUnknown:   # looked for by its id from now on; no other goes beside it
            sent.append(s["cid"])
            break
        except Exception as e:
            if acct.region_blocked(e):   # as any close: the next round again, for what is Blave's then
                undo(s, region=True)
                refused = e
                for r in ends:
                    r["region"] = True
                    r.pop("whose", None)   # not known whose once more: as long again
                    k = min(went, r["n"] - r["filled"] - r.get("sent", 0))
                    r["sent"], went = r.get("sent", 0) + k, went - k
                break
            if isinstance(e, KucoinError) and e.code not in (SETTLING, acct.UNVERIFIED):   # KuCoin does not take it: not asked again
                doc["stops"].remove(s)
                logging.error(f"kucoin {doc['symbol']} {doc['direction']}: {size} contracts a stop did not close were refused ({e})")
                held = 0 if e.code == NO_POSITION else held
                break
            undo(s)
            if sent:
                break
            _save(doc)
            e.unseen = True
            raise
        s["id"] = str(data.get("orderId") or "") or None if isinstance(data, dict) else None
        sent.append(s["cid"])
        went += size
    for i in range(LOOK_TRIES if sent else 0):
        time.sleep(LOOK_GAP_S if i else 0)
        _look_over(env, doc, held, opened)
        if not any(s["state"] == "firing" for s in _stops(doc, BOOK)):
            break
    filled = sum(r["filled"] for r in doc["ended"] if r["cid"] in sent)
    if owe and filled:
        owe["n"] = want - filled
        if owe["n"] < 1:
            doc["owed"].pop(BOOK)
    _mark_ours(doc)
    _save(doc)
    if refused or again and filled:   # the row and the notice of a close, counted with the strategy's own exit
        portfolio.queue_async_result(doc["symbol"], venue_wiring.detect_venue(venue_wiring.read_env()) or "kucoin", refused,
                                     -n if doc["direction"] == "long" else n, True, closes="all" if n == rest else "part")
    return held - filled


def cancel_book_stops(env, symbol, direction):
    """Cancel Blave's book-sized stops on one side: its book holds none of it any more (lib.venue_wiring)."""
    return _cancel_own(env, symbol, direction, (BOOK,))


def cancel_protective_orders(env, symbol):
    """Cancel the stops Blave placed on the symbol — never one the user set. Returns the cancel results."""
    return [r for direction in ("long", "short") for r in _cancel_own(env, symbol, direction, (BOOK, FIXED))]


def _cancel_own(env, symbol, direction, kinds):
    pid, doc = _of(symbol, direction)
    if pid is None:
        return []
    with _locked():
        doc = _load(pid)
        try:
            _, held, opened = _leg(env, doc["vsym"], direction)
        except Exception as e:   # a cancel does not wait for it
            logging.warning(f"kucoin {pid}: position not read before its stops come off ({type(e).__name__})")
            held, opened = 0, 0.0
        for kind in kinds:
            (doc.get("owed") or {}).pop(kind, None)
        if BOOK in kinds:
            for k in ("closing", "bare", "missing_told", "stays"):
                doc.pop(k, None)
            for r in doc.get("ended") or []:   # nothing of Blave's is left there
                r.pop("short", None)
        mine = [s for s in _stops(doc) if s["kind"] in kinds]
        failed = None
        if mine:
            try:
                _take_off(env, doc, mine, held, opened)
            except (ProtectionFailed, KucoinError) as e:
                failed = e
        # one whose end nobody can say stays no longer than KuCoin may still find it: Blave has no part in it any more
        doc["stops"] = [s for s in _stops(doc) if s not in mine or not s.get("gone_at") or s.get("asked")]
        here = {s["cid"] for s in _stops(doc)}
        _mark_ours(doc)
        _tell_ended(doc, held)
        _save(doc)
    if failed is not None and not isinstance(failed, StopStays):
        raise failed
    return [{"order_id": s.get("id") or s["cid"], "status": "cancel_accepted" if s["cid"] in here else "canceled"} for s in mine]


def cancel_all_orders(env, symbol):
    """Cancel Blave's stops and every unfilled order on the symbol. Only for when all of the position is closed another way:
    what a close is to put back is forgotten (stopped_out keeps it). orders_left = the ids still open after ([] = none), None
    when they could not be read."""
    algo, done, left = cancel_protective_orders(env, symbol), [], None
    for o in get_open_orders(env, symbol):
        done.append(cancel_order(env, symbol, order_id=o["order_id"]))
    for _ in range(2):
        try:
            left = [o["order_id"] for o in get_open_orders(env, symbol)]
        except Exception:
            left = None
        if left == []:
            break
        time.sleep(1.5)
    return {"orders": done, "orders_left": left, "algo_orders": algo}


def get_open_algo_orders(env, symbol=None):
    """The stops that stand and did not trigger yet, Blave's and the user's."""
    vsym = venue_symbol(symbol) if symbol else None
    known, out = acct.contracts(), []
    for o in _pages(env, "/api/v1/stopOrders", {"symbol": vsym}):
        if o.get("symbol") not in {vsym, *known}:
            continue
        n = _norm(o)
        out.append({"order_id": n["order_id"], "client_order_id": n["client_order_id"], "symbol": acct.canonical(o["symbol"]),
                    "side": o.get("side"), "pos_side": str(o.get("positionSide") or "").lower() or None, "stop_order_type": "STOP",
                    "stop_price": acct._opt(o.get("stopPrice"), True), "qty": n["orig_qty"], "reduce_only": n["reduce_only"]})
    return out


def sweep_orphan_stops(env, positions=None):
    """Every round (lib.venue_wiring): a position that is not listed on two reads UNLISTED_READS_S apart has no stop of
    Blave's left; KuCoin takes them off itself (documented). Owed again should it be listed after all. Notices not yet out are
    tried again, old rows dropped. While orders are held, the stops of a position that has another size are looked at. Never raises. Returns the order ids taken off."""
    swept = []
    try:
        docs = _docs()
        if not docs:
            return swept
        paused = not _may_place()
        listed = {(str(q["symbol"]), q["side"]): float(q.get("size") or 0) for q in (acct.get_positions(env) if positions is None else positions)}
    except Exception as e:
        logging.warning(f"kucoin: stop sweep skipped ({type(e).__name__}: {e})")
        return swept
    for pid, doc in docs:
        size = listed.get((doc["symbol"], doc["direction"]))
        there = size is not None
        try:
            old = [r for r in doc.get("ended") or [] if time.time() - r["at"] > ENDED_KEEP_S and not any(r.get(k) for k in ("yours", "short", "good"))]
            # orders are held: no round looks at the stops, so one that closed something is seen by the size of the position
            look = there and paused and _known(doc) and (doc.get("listed") != size or any(s["state"] != "on" for s in _stops(doc)))
            if there and not doc.get("away") and not old and not _untold(doc) and not look:
                continue
            with _locked():
                doc = _load(pid)
                if not doc:
                    continue
                if there:
                    doc.pop("away", None)
                    _, has, opened = _leg(env, doc["vsym"], doc["direction"])
                    if look:
                        doc["listed"] = size
                        _look_over(env, doc, has, opened)
                    _mark_ours(doc)
                    _tell_ended(doc, has)
                    _tell_cut_by_stops(env, doc, has, opened)
                elif _stops(doc) or doc.get("owed"):
                    if time.time() - doc.setdefault("away", time.time()) >= UNLISTED_READS_S:
                        rows, held, opened = _leg(env, doc["vsym"], doc["direction"])
                        if held:
                            doc.pop("away")
                        else:
                            _look_over(env, doc, held, opened)
                            if left := _standing(doc, BOOK):   # KuCoin left it there: the position may be, too
                                doc.setdefault("owed", {}).setdefault(BOOK, {"n": _sum(left), "px": left[-1]["px"], "since": time.time()})
                            swept += [s.get("id") or s["cid"] for s in _standing(doc)]
                            _take_off(env, doc, _standing(doc), held, opened)
                            _mark_ours(doc)
                            _tell_ended(doc, held)
                elif _untold(doc):
                    _mark_ours(doc)
                    _, has, opened = _leg(env, doc["vsym"], doc["direction"])
                    _tell_ended(doc, has)
                    _tell_cut_by_stops(env, doc, has, opened)
                if not _any_book(doc):   # kept while the book may still count them (fired_qty)
                    doc["ended"] = [r for r in doc.get("ended") or [] if r["cid"] not in {o["cid"] for o in old}]
                _save(doc)
        except Exception as e:
            logging.warning(f"kucoin {pid}: stops of a position that is gone not cleared ({type(e).__name__}: {e})")
    if swept:
        guard.audit("stops_cancelled_on_flat", order_ids=swept)
    return swept


def _any_book(doc):
    """Blave's book has something there; not known = it may."""
    from lib import venue_wiring
    try:
        return venue_wiring.book_has(doc["symbol"], doc["direction"]) is not False
    except Exception:
        return True


# ── what the stops closed, for the book ──────────────────────────────────────

def _by(by):
    """row → had it closed by then: fired_qty's `by`. An answer is written down later, and is about then when it is about one of its ids."""
    return lambda r: r["cid"] in by[1] if r.get("said") else r["at"] <= by[0] + 5


def fired_qty(symbol, direction, since=0, unknown=False, by=None):
    """Coin of Blave's book on that side its stops have closed (`unknown`: or may have). No network. by = (epoch, ids): of the
    position, what had closed by then."""
    pid, doc = _of(symbol, direction)
    if pid is None:
        return 0.0
    n = _fired_n(doc, since) if by is None else sum(r["filled"] for r in _fired(doc, since) if _by(by)(r))
    return _in_coin(doc, n) + (sum(s["qty"] for s in _unknown(pid, doc)) if unknown else 0.0)


def took_theirs(symbol, direction, since, by):
    """Coin of the user's its stops have closed there after `by` (fired_qty's). No network."""
    _, doc = _of(symbol, direction)
    return _in_coin(doc, sum(r["filled"] - r["ours"] for r in _fired(doc, since) if "ours" in r and not _by(by)(r))) if doc else 0.0


def not_fired(symbol, direction, after):
    """(coin, when): what the user has said since `after` (epoch) no stop of Blave's closed, and when last. No network."""
    _, doc = _of(symbol, direction)
    rows = [r for r in doc.get("said") or [] if r["at"] > after]
    return (_in_coin(doc, sum(r["n"] for r in rows)), max(r["at"] for r in rows)) if rows else (0.0, after)


def fires_unwritten(env, symbol, direction, since):
    """KuCoin says a stop of Blave's there closed something and that is not written down. Writes nothing; raises when it cannot be read."""
    _, doc = _of(symbol, direction)
    for s in _stops(doc, BOOK):
        try:
            o = get_order(env, doc["symbol"], order_id=s.get("id"), client_order_id=s["cid"])
        except KucoinError as e:
            if not _no_such_order(e):
                raise
            continue
        if o["n"]:
            return True
    return False


def book_is_flat(env, symbol, direction):
    """Every round while Blave holds nothing on that side: a stop that has triggered, or whose end is not known, is looked at
    again. What it closed was the user's, and they are to hear of it."""
    pid, doc = _of(symbol, direction)
    if any(s["state"] != "on" or s.get("gone_at") and not s.get("asked") for s in _stops(doc, BOOK)):
        _looked(env, pid, 0)


def _doubts(doc):
    return [s for s in _stops(doc, BOOK) if not s.get("gone_at") and (s["state"] != "on" or s.get("unread"))]


def in_doubt(symbol, direction, since=0):
    """What a stop of Blave's closed there is not known: its end cannot be read, or it is being filled. No network."""
    pid, doc = _of(symbol, direction)
    return bool(doc) and bool(_unknown(pid, doc) or _doubts(doc))


def doubt_from(symbol, direction):
    """Of in_doubt, what fired_qty's `unknown` has no quantity for: when the oldest such stop was sent (epoch); None = there is none. No network."""
    return min((s["at"] for s in _doubts(_of(symbol, direction)[1])), default=None)


def gone_ids(symbol, direction, since):
    """The ids of the stops whose end is not known. No network."""
    pid, doc = _of(symbol, direction)
    return [s["id"] for s in _unknown(pid, doc)] if doc else []


def unanswered(symbol, direction, since):
    """What a stop of Blave's closed is in question and nobody has said. No network."""
    return bool(gone_ids(symbol, direction, since))


def gone_stops():
    """The sides with a stop nobody can say the end of, its owner not asked yet: [{pid, symbol, direction, since, told}], seconds. No network."""
    return [{"pid": pid, "symbol": d["symbol"], "direction": d["direction"], "since": min(at), "told": d.get("missing_told") or 0}
            for pid, d in _docs() if (at := [s["gone_at"] for s in _stops(d, BOOK) if s.get("gone_at") and not s.get("asked") and not s.get("answered")])]


def stop_unknown(symbol, stop, held):
    """The exception that parks a stop of unknown end (lib/unconfirmed), as a close of its size: there is no order in doubt,
    the user is asked what a stop closed (`ask`). held = the coin that is not sold until they answer."""
    e = OrderNotConfirmed(f"kucoin {symbol}: what became of Blave's stop of {stop['qty']:g} cannot be read — nothing closed; check the "
                          f"order history in the app", symbol, client_order_id=f"kcstop.{stop['pid']}.{stop['id']}", sent_qty=stop["qty"])
    doc = _load(stop["pid"])
    e.ask = {**stop["ask"], "held": _figure(doc, dec(held) / dec(doc["lot"]))}
    return e


def stop_fired(client_order_id):
    """The parked order was a stop of Blave's, and it fired (read off KuCoin, or said by the user)."""
    m = STOP_PARK_RE.fullmatch(str(client_order_id or ""))
    return bool(m) and any(r["cid"] == m[3] and r["filled"] for r in _load(_pid(m[1], m[2])).get("ended") or [])


def stop_answered(client_order_id, qty):
    """lib/unconfirmed.resolve: the user has read off the app what a parked stop closed (coin, 0 = nothing). Written where a
    fired one is, never booked as a fill: a book below its target would be bought back. False = not a stop's park."""
    m = STOP_PARK_RE.fullmatch(str(client_order_id or ""))
    if not m:
        return False
    with _locked():
        doc = _load(_pid(m[1], m[2]))
        s = next((x for x in _stops(doc) if x["cid"] == m[3]), None)
        if s is None:
            return True   # its end was read meanwhile
        n, now = max(0, min(s["n"], _in_contracts(doc, qty))), time.time()
        if n:
            doc["stops"].remove(s)
            doc.setdefault("ended", []).append({**_as_ended(s), "at": now, "filled": n, "how": "fired", "said": True})
        else:
            s.pop("asked", None)
            s.setdefault("gone_at", now)
            s["answered"] = now   # it may stand all the same: looked for as before, and not asked about again
            _anew(doc, s["kind"])
        if s["kind"] == BOOK and n < s["n"]:
            doc["said"] = [*(r for r in doc.get("said") or [] if now - r["at"] < ENDED_KEEP_S), {"at": now, "n": s["n"] - n}]
        _mark_ours(doc)
        _save(doc)
    guard.audit("kucoin_stop_answered", contract=m[1], direction=m[2], contracts=n)
    return True


def stops_in_doubt():
    """What to ask the user about: [{symbol, direction, sl, qty, sent_at}] of every stop Blave cannot tell the state of, and of one it
    does not send any more (SENDS_IN_DOUBT). No network."""
    out = []
    for _, d in _docs():
        rows = [(s["px"], s["n"], s["at"]) for s in _stops(d) if _doubtful(s)]
        rows += [(o["px"], o["n"], o["sent_at"]) for k, o in (d.get("owed") or {}).items()
                 if o.get("tries", 0) >= SENDS_IN_DOUBT and not any(_doubtful(s) for s in _stops(d, k))]
        out += [{"symbol": d["symbol"], "direction": d["direction"], "sl": px, "qty": _in_coin(d, n), "sent_at": at} for px, n, at in rows]
    return out


def stop_not_there(env, symbol, direction):
    """The user has looked at the position in the KuCoin app and says Blave's stop is not on it — only on their word. Sends nothing.
    Read once more first, by its id and in KuCoin's list: Blave's stops are known by their ids there. Returns [{sl, qty, result, standing,
    park}], sl / qty of the one asked about, standing = Blave's stops on the position now [{sl, qty}]:
    'found' | 'fired' (qty = what it closed) |
    'put_back': the reconciler places it in its next round, not while orders are held |
    'ask': it had been placed, or KuCoin does not say whether it ever was, and what it closed is not known. Nothing changed. Ask how
    much it closed: unconfirmed.resolve(symbol, that, park_id=…) when `park` is listed there, else stop_answered(park, that); 0 = nothing,
    and it is placed again.
    [] = nothing was in doubt. Raises, and nothing changed: one sent under two minutes ago, KuCoin's list not to be read."""
    return _answered(env, symbol, direction, False)


def stop_is_there(env, symbol, direction):
    """The user has looked and says a stop IS on the position. Changes nothing but what KuCoin says itself: 'found' | 'fired' | 'ask' as
    stop_not_there's | 'theirs': KuCoin lists none of Blave's, the one they see is their own; Blave's is not placed for that
    reason alone until stop_not_there."""
    return _answered(env, symbol, direction, True)


def _doubtful(s):
    return not s.get("answered") and (s["state"] == "sent" or bool(s.get("unread") or s.get("gone_at")))


def _anew(doc, kind):
    """An owed stop is sent again as if for the first time."""
    owe = (doc.get("owed") or {}).get(kind)
    if owe is not None:
        for k in ("tries", "sent_at", "gave_up_told"):
            owe.pop(k, None)
        owe["since"] = time.time()


def _adopt(env, doc):
    """(those on the record now that KuCoin lists on that side and the record did not have, our ids of all it lists there).
    Raises when the list cannot be read."""
    known = {r["cid"] for k in ("stops", "ended") for r in doc.get(k) or []}
    kind = FIXED if set(doc.get("owed") or {}) == {FIXED} else BOOK
    owe, out, listed = (doc.get("owed") or {}).get(kind) or {}, [], set()
    for o in _pages(env, "/api/v1/stopOrders", {"symbol": doc["vsym"]}):
        cid, n, px = str(o.get("clientOid") or ""), acct._num(o.get("size")), acct._opt(o.get("stopPrice"), True)
        if (not cid.startswith(STOP_CID) or o.get("symbol") != doc["vsym"] or not n or px is None
                or o.get("side") != ("sell" if doc["direction"] == "long" else "buy")):
            continue
        listed.add(cid)
        if cid in known:
            continue
        out.append({"cid": cid, "id": str(o.get("id") or "") or None, "n": int(n), "kind": kind, "at": time.time(), "state": "on",
                    "px": owe["px"] if owe and dec(owe["px"]) == dec(px) else format(dec(px).normalize(), "f"), **_began(doc, kind)})
    if out:
        doc.setdefault("stops", []).extend(out)
        _arrived(doc, kind)
    return out, listed


def _answered(env, symbol, direction, there):
    pid, doc = _of(symbol, direction)
    if pid is None:
        return []
    with _locked():
        doc = _load(pid)
        asked = [dict(s) for s in _stops(doc) if _doubtful(s)]
        if not asked and not doc.get("owed"):
            return []
        _, held, opened = _leg(env, doc["vsym"], direction)
        if not held:
            return []
        _look_over(env, doc, held, opened)
        _mark_ours(doc)
        if any(time.time() - s["at"] < UNKNOWN_MIN_AGE_S for s in _in_transit(doc)):
            raise KucoinError(f"kucoin {symbol} {direction}: that stop was sent less than {UNKNOWN_MIN_AGE_S} s ago — nothing changed, "
                              f"look again after that")
        if any(s["state"] == "firing" for s in _stops(doc)):
            raise KucoinError(f"kucoin {symbol} {direction}: Blave's stop has triggered and is being filled — nothing changed, ask again in a minute")
        (adopted, listed), out = _adopt(env, doc), []
        for was in asked:
            now = next((s for s in _stops(doc) if s["cid"] == was["cid"]), None)
            end = next((r for r in doc.get("ended") or [] if r["cid"] == was["cid"]), None)
            row = {"kind": was["kind"], "sl": was["px"], "n": was["n"]}
            if end and not end["filled"] and (end["how"] == "over" or end["how"] == "off" and was["kind"] not in (doc.get("owed") or {})):
                continue   # of a position that is over, or taken off by Blave for good
            if end and (end["filled"] or end["how"] == "fired"):
                row.update(result="fired", n=end["filled"])
            elif now and not _doubtful(now) or was["cid"] in listed or any(a["kind"] == was["kind"] for a in adopted):
                row["result"] = "found"
                if now and was["cid"] in listed:
                    now["state"] = "on"
                    for k in ("unread", "none_at", "gone_at", "asked"):
                        now.pop(k, None)
                    _arrived(doc, was["kind"])
            elif now and (now.get("gone_at") or now.get("unread")):
                row.update(result="ask", park=_park_cid(pid, now))
            else:   # KuCoin has none of that id
                row["result"] = "theirs" if there else "put_back"
            if row["result"] == "put_back":
                if now:
                    doc["stops"].remove(now)
                if (doc.get("bare") or {}).get("cid") == was["cid"]:
                    doc.pop("bare")
                doc.setdefault("owed", {}).setdefault(was["kind"], {"n": was["n"] + _sum(_known(doc, was["kind"])), "px": was["px"], "since": time.time()})
            out.append(row)
        if adopted and adopted[0]["kind"] not in {r["kind"] for r in out}:   # all of one kind: one was asked about, `standing` has them all
            out.append({"kind": adopted[0]["kind"], "sl": adopted[0]["px"], "n": adopted[0]["n"], "result": "found"})
        out += [{"kind": k, "sl": o["px"], "n": o["n"], "result": "theirs" if there else "put_back"}
                for k, o in (doc.get("owed") or {}).items() if k not in {r["kind"] for r in out}]
        for r in out:
            if r["result"] == "put_back":
                _anew(doc, r["kind"])
                doc["missing_told"] = 0   # told that it stands once it does; and at once, not in 6 hours, when it fails again
        _save(doc)
        standing = [{"sl": s["px"], "qty": _in_coin(doc, s["n"])} for s in _standing(doc)]
    guard.audit("kucoin_stop_answered_for", contract=doc["vsym"], direction=direction, there=there, result=",".join(r["result"] for r in out))
    return [{"sl": r["sl"], "qty": _in_coin(doc, r["n"]), "result": r["result"], "standing": standing,
             **({"park": r["park"]} if r.get("park") else {})} for r in out]


def _resolve_stop(env, vsym, direction, cid):
    """A parked stop: (0, 0) once its end is known, None until then."""
    here = lambda d: any(s["cid"] == cid and not s.get("answered") for s in _stops(d))   # noqa: E731
    pid = _pid(vsym, direction)
    if not here(_load(pid)):
        return 0.0, 0.0
    with _locked():
        doc = _load(pid)
        for s in _stops(doc):
            if s["cid"] == cid:
                s["asked"] = True
        _, held, opened = _leg(env, vsym, direction)
        _look_over(env, doc, held, opened)
        _mark_ours(doc)
        _save(doc)
        still = any(s["cid"] == cid and (s.get("gone_at") or s.get("unread") or s["state"] == "firing") for s in _stops(doc))
    return None if still else (0.0, 0.0)


# ── entries that wait ────────────────────────────────────────────────────────

_held_until = {}    # symbol → when an entry held for a stop looks again
_entry_unread = {}  # symbol → {symbol, since, asked}
ENTRY_LOOKS_S = 10


def entry_hold_until(symbol):
    """When to ask again whether an entry on that contract may go, None = it may. Held while a stop of Blave's there is being
    filled, and while what one of an earlier position did is not known; one that still stands with nothing of Blave's behind it
    is taken off first. Not readable = held. No network unless a stop is on record."""
    sym = str(symbol).split("@")[0].upper().replace("-", "")
    if sym in _entry_unread:
        _entry_unread[sym]["asked"] = time.time()
    if _held_until.get(sym, 0) > time.time():
        return _held_until[sym]
    side, held = None, False
    try:
        for side in ("long", "short"):
            _, doc = _of(sym, side)
            if due := _due(doc):   # closed at the market first, in the next round: with more bought beside it nobody could say what that is
                held = True
            if not due and not any(doc.get(k) for k in ("stops", "owed", "closing", "bare")):
                continue
            from lib import venue_wiring
            flat = venue_wiring.book_has(sym, side) is False and not venue_wiring._parked(sym) and not venue_wiring._executing(sym)
            if any(s["state"] == "firing" for s in _stops(doc)) or flat and (doc.keys() & {"owed", "closing", "bare"} or _stops(doc, BOOK)):   # no old price on a new position
                env = venue_wiring.read_env()
                stopped_out(env, sym, side)
                if flat:
                    cancel_book_stops(env, sym, side)
                doc = _of(sym, side)[1]
                held = held or any(s["state"] == "firing" or flat and s["kind"] == BOOK and time.time() - (s.get("gone_at") or s["at"]) < UNKNOWN_MIN_AGE_S
                                   for s in _stops(doc) if s["state"] != "on")
        _entry_unread.pop(sym, None)
    except Exception as e:
        _entry_unread.setdefault(sym, {"symbol": symbol, "since": time.time(), "asked": time.time()})
        if getattr(e, "list_unread", None):
            note_unread(sym, side)
        logging.warning(f"kucoin {sym}: entries wait — what an earlier stop of Blave's did is not read ({type(e).__name__}: {e})")
        held = True
    if not held:
        _held_until.pop(sym, None)
        return None
    _held_until[sym] = time.time() + ENTRY_LOOKS_S
    return _held_until[sym]


def entries_unread():
    """[{symbol, since}] of the entries that wait because the stops cannot be read; one not asked for again is no longer wanted."""
    for sym in [k for k, r in _entry_unread.items() if time.time() - r["asked"] > UNREAD_ASKED_S]:
        _entry_unread.pop(sym)
    lists = unread_lists() if _entry_unread else []
    return [{"symbol": r["symbol"], "since": min([r["since"], *(u["since"] for u in lists if u["symbol"] == sym)])} for sym, r in _entry_unread.items()]


# ── what lib.venue_wiring tells their owner ──────────────────────────────────

def _change(pid, fn):
    with _locked():
        doc = _load(pid)
        if doc:
            fn(doc)
            _save(doc)


def _change_stop(pid, cid, **fields):
    _change(pid, lambda doc: [s.update(fields) for s in _stops(doc) if s["cid"] == cid])


def _gave_up(doc):
    owe = (doc.get("owed") or {}).get(BOOK) or {}
    return {"since": owe["sent_at"], "told": owe.get("gave_up_told") or 0, "kind": "sl"} if owe.get("tries", 0) >= SENDS_IN_DOUBT else None


def owed_stops(closing=False):
    """The sides with a stop still to be put on: [{pid, symbol, direction, since, told, gave_up, closing, looked, now}], seconds. now: nothing tries again, told at once.
    Not one whose old ones still stand for as much. closing: also those a close took off, or made smaller, that is not over. looked: put back
    from then on, not before (0 = at any time). No network."""
    out = []
    for pid, d in _docs():
        since = [o["since"] for k, o in (d.get("owed") or {}).items() if _sum(_standing(d, k)) < o["n"]]
        if closing and d.get("closing"):
            since.append(d["closing"]["at"])
        if since:
            out.append({"pid": pid, "symbol": d["symbol"], "direction": d["direction"], "since": min(since), "now": _given_up(d),
                        "told": max(d.get("missing_told") or 0, (d.get("shrink") or {}).get("told") or 0) or None,
                        "gave_up": _gave_up(d), "closing": bool(d.get("closing")), "looked": (d.get("closing") or {}).get("again") or 0})
    return out


def missing_state(env, pid, book_qty, unbooked_since=None):
    """What a side with an owed stop looks like NOW: None = nothing to say, else ('missing', unsure, past): no stop of Blave's is
    on it, or ('stop_short', …): those there are do not add up to its part; unsure = it cannot be read, or the one sent last is not known to stand; past = the price is past it, so it is not placed.
    book_qty = book_stop_qty's (None: the whole position is Blave's), less the closes under way, which may not be in the book yet."""
    with _locked():
        doc, unsure = _load(pid), False
        if not doc.get("owed"):
            return None
        try:
            _, held, opened = _leg(env, doc["vsym"], doc["direction"])
        except Exception as e:
            logging.warning(f"kucoin {pid}: position not read ({type(e).__name__})")
            held, unsure = 1, True
        else:
            if held < 1:
                return None
            unsure = bool(_look_over(env, doc, held, opened))
        took = _took(env, doc) if doc.get("closing") and unbooked_since is not None else 0
        _save(doc)
    part = held if book_qty is None else _in_contracts(doc, book_qty) - took
    kinds = [k for k in doc.get("owed") or {} if k == FIXED or part >= 1]
    lacks = {k: (min(part, doc["owed"][k]["n"]) if k == BOOK else doc["owed"][k]["n"]) - _sum(_standing(doc, k)) for k in kinds}
    if not any(n > 0 for n in lacks.values()) or any(s["state"] == "firing" for s in _stops(doc)):
        return None
    if any(_standing(doc, k) for k in kinds):
        # one just sent may be the rest of it: said once that is known, or no more are sent
        return None if any(_in_transit(doc, k) for k in kinds) and not _gave_up(doc) else ("stop_short", unsure, False)
    if not unsure and _goes_past(doc):
        return None   # Blave closes it, in the next round
    unsure = unsure or bool(_in_transit(doc)) or any(s.get("gone_at") and not s.get("answered") for s in _stops(doc))
    return "missing", unsure, any(_still_past(env, doc, doc["owed"][k]) for k in kinds)


def _still_past(env, doc, owe):
    """The price was past it when it was to be placed (_put), and is now, as far as can be read."""
    if not owe.get("passed"):
        return False
    try:
        return _is_past(doc["direction"], get_mark_price(env, doc["symbol"]), owe["px"])
    except Exception:
        return True


def owed_why(pid):
    """What the owner is told of why an owed stop is not there, None = nothing: 'region' = KuCoin refused the last one sent for it."""
    return "region" if any(o.get("region") for o in (_load(pid).get("owed") or {}).values()) else None


def note_missing_told(pid):
    _change(pid, lambda doc: doc.update(missing_told=time.time()) if doc.get("owed") or any(s.get("gone_at") for s in _stops(doc)) else None)


def note_shrink(pid, told):
    """Of one owed_stops says `now` of. told: its owner was. Else nothing lacks after all."""
    def note(doc):
        if told and doc.get("shrink"):
            doc["shrink"]["told"] = time.time()
        elif not told and _given_up(doc) and _sum(_standing(doc, BOOK)) >= ((doc.get("owed") or {}).get(BOOK) or doc.get("closing") or {"n": 0}).get("n", 0):
            doc.pop("closing", None)
            _leave(doc)
    _change(pid, note)


def note_gave_up_told(pid):
    _change(pid, lambda doc: doc["owed"][BOOK].update(gave_up_told=time.time()) if BOOK in (doc.get("owed") or {}) else None)


def still_closing(pid):
    """A stop there was taken off, or made smaller, for a close that is not over, in another process. No network."""
    return _closed_elsewhere(_load(pid))


def _less(doc, s):
    """The close it was made smaller for is over, and may not have taken all of it."""
    c = doc.get("closing")
    return bool(c) and s is next(iter(_standing(doc, BOOK)), None) and _sum(_standing(doc, BOOK)) < c["left"] - sum(o["n"] if o["filled"] is None else o["filled"] for o in c["orders"]) and not _closed_elsewhere(doc)


def stuck_stops():
    """The stops of Blave's that did not go when they were cancelled, or are smaller than what a close left: [{pid, id, symbol,
    direction, since, told, said, less}], seconds; less = put_back_unclosed has something to do. Not what
    owed_stops says `now` of. No network."""
    return [{"pid": pid, "id": s["cid"], "symbol": d["symbol"], "direction": d["direction"], "since": s.get("stuck") or d["closing"]["at"],
             "told": s.get("stuck_told"), "said": s.get("stuck_said"), "less": True}
            for pid, d in _docs() for s in _standing(d) if s.get("stuck") or not _given_up(d) and _less(d, s)]


def stuck_state(env, pid, cid, book_qty):
    """What to tell of one of them NOW, None = nothing (gone, or it does no harm): {reason, change, alone, price, kind, stop_qty: what
    it closes, qty, contracts}. stop_stuck 'closed' = Blave's part is closed, 'moved' = it closes some of the user's (qty, the
    most of it); stop_short 'stuck' = it closes less than Blave's part (qty). Raises when KuCoin does not say."""
    with _locked():
        doc = _load(pid)
        _, held, opened = _leg(env, doc["vsym"], doc["direction"])
        unread = _look_over(env, doc, held, opened)
        s = next((s for s in _standing(doc) if s["cid"] == cid), None)
    if s is None or not held:
        return None
    if s in unread:
        raise _unread_error(doc)
    part = min(held, held if book_qty is None else _in_contracts(doc, book_qty)) if s["kind"] == BOOK else min(held, s["n"])
    total = _sum(_standing(doc, BOOK)) if s["kind"] == BOOK else s["n"]
    theirs = min(total, held) - part
    if theirs > 0:
        if not s.get("stuck"):
            return None   # no cancel of it failed: it is brought to size, or off, in a round
        return {"reason": "stop_stuck", "change": "moved" if part else "closed", "alone": True, **_shown(doc, s["px"], s["n"], min(s["n"], theirs))}
    if theirs < 0:
        mine = _standing(doc, BOOK) if s["kind"] == BOOK else [s]
        return {"reason": "stop_short", "alone": True, **_shown(doc, s["px"], total, part), **_many(mine, part, {"change": "stuck"}, {"change": "stuck_many"})}
    return None


def note_stuck_told(pid, cid, change=None, n=None):
    _change_stop(pid, cid, stuck_told=time.time(), stuck_said=change)


OVER_CLOSES_NOTHING = True   # a stop larger than the whole position: lib.venue_wiring goes on looking at one its owner was told of


def larger_stops():
    """The book-sized stops Blave would bring to size, which it does not while orders are held: [{pid, symbol, direction, stops:
    [(coin they close together, Blave's part when their owner was last told, or None)]}]. No network."""
    return [{"pid": pid, "symbol": d["symbol"], "direction": d["direction"],
             "stops": [(_in_coin(d, _sum(stops)), _in_coin(d, stops[0]["larger_paused"]) if stops[0].get("larger_paused") else None)]}
            for pid, d in _docs() if (stops := [s for s in _standing(d, BOOK) if not s.get("stuck")])]


def larger_state(env, pid, book_qty):
    """Whether they close more than Blave's part NOW, beside a part of the user's own: [{ids, reason, price, kind, stop_qty, qty, contracts,
    unsure}] (several: _many), not one told at this size of Blave's part. unsure = it cannot be read. None = they are larger than the whole position:
    KuCoin cancels one at its trigger that is larger than what is left and closes nothing (measured), so whether it did is read, and told. Raises when the
    positions cannot be read."""
    with _locked():
        doc = _load(pid)
        _, held, opened = _leg(env, doc["vsym"], doc["direction"])
        part = held if book_qty is None else _in_contracts(doc, book_qty)
        if held and _sum(_standing(doc, BOOK)) > held:
            _look_over(env, doc, held, opened)
            _mark_ours(doc)
            _tell_ended(doc, held)
            _save(doc)
            return None
        if not 0 < part < held:
            return []
        unread = _look_over(env, doc, held, opened)
    mine = [s for s in _standing(doc, BOOK) if not s.get("stuck")]
    if _sum(mine) <= part or all(s.get("larger_paused") == part for s in mine):
        return []
    return [{"ids": [s["cid"] for s in mine], **_shown(doc, mine[0]["px"], _sum(mine), part), "unsure": any(s in unread for s in mine),
             **_many(mine, part, {"reason": "larger_paused"}, {"reason": "larger_many"})}]


def shrink_paused(env, symbol, direction):
    """Orders are held, so no round brings Blave's stops to size, and they close more than its part there: they come down to it,
    at the price they have; one that was to replace it (`moves`) goes on when trading is started. Never larger, never placed where none stood, nothing is closed. What comes off for it is put back as after a close (put_back_unclosed), SHRINK_TRIES
    times: when that fails its owner is told at once and may set one, so no more is placed until trading is started. Not where one has triggered or cannot be read."""
    pid, doc = _of(symbol, direction)
    if pid is None or not guard.halted() or guard.restart_stopped() or guard.account_held("kucoin"):   # nothing could be put back then
        return
    with _locked():
        doc = _load(pid)
        if doc.get("closing"):
            return
        _, held, opened = _leg(env, doc["vsym"], direction)
        unread = _look_over(env, doc, held, opened)
        _mark_ours(doc)
        _tell_ended(doc, held)
        _save(doc)
        part, mine = _part(doc), _stops(doc, BOOK)
        n = held - _fixed_n(doc)
        n = n if part is None else min(n, part)
        if unread or n < 1 or _sum(mine) <= n or any(s["state"] != "on" or s.get("gone_at") for s in mine):
            return
        px, owe = max((s["px"] for s in mine), key=lambda px: _sum([s for s in mine if s["px"] == px])), (doc.get("owed") or {}).pop(BOOK, None)
        if owe and dec(owe["px"]) != dec(px):
            doc["moves"] = {"px": owe["px"]}
        close = {"left": n, "was": n, "px": px, "at": time.time(), "by": _this_process(), "orders": []}
        doc.update(closing=close, shrink={"at": close["at"], "by": close["by"]})
        _save(doc)

    def again(doc):   # the price was past it, and for a close that is the end of it. Not when another close came between
        owe = (doc.get("owed") or {}).get(BOOK) or {}
        if not doc.get("closing") and (doc.get("shrink") or {}).get("at") == close["at"] and owe.get("passed") and owe["n"] == n:
            doc["closing"] = close
    for i in range(SHRINK_TRIES):
        time.sleep(SHRINK_GAP_S if i else 0)   # not under the lock
        if i:
            _change(pid, again)
            if (_load(pid).get("closing") or close)["at"] != close["at"]:   # a close has the stops now
                return
        put_back_unclosed(env, symbol, direction)
        doc = _load(pid)
        owe = (doc.get("owed") or {}).get(BOOK)
        if not owe or _sum(_standing(doc, BOOK)) >= owe["n"] or (doc.get("closing") or {}).get("again"):
            # done, or the old one did not go, or KuCoin is settling: later (tell_missing_stops)
            return _change(pid, lambda doc: doc.pop("shrink", None))
    _change(pid, lambda doc: doc["shrink"].update(failed=True) if doc.get("shrink") else None)


def note_larger_told(pid, said=None):
    """said = one of larger_state's; None: Blave's part covers them again, the next time is another."""
    _change(pid, lambda doc: [s.pop("larger_paused", None) if said is None else s.update(larger_paused=said["contracts"])
                              for s in _stops(doc) if said is None or s["cid"] in said["ids"]])


def changed_stops():
    """The sides where the user took a stop of Blave's off: [{pid, symbol, direction, due}]; due = not told yet. No network."""
    return [{"pid": pid, "symbol": d["symbol"], "direction": d["direction"], "due": not d["bare"].get("told")} for pid, d in _docs() if d.get("bare")]


def changed_state(env, pid, book_qty):
    """What to tell of them NOW: [{reason: 'no_stop_by_user', change: 'cancelled' ('stop_short', None: others of them stand), lacks, price, kind, stop_qty, qty, contracts}]: once, again
    when more lacks than they were told, and none is placed for it. KuCoin takes the worse-priced closing orders off itself when they add up to more than the position:
    not to be told from the user's doing (K7)."""
    with _locked():
        doc = _load(pid)
        bare = doc.get("bare")
        if not bare:
            return []
        _until_listed(bare.get("at") or 0.0)   # KuCoin takes the stop off itself when the position is over
        _, held, _ = _leg(env, doc["vsym"], doc["direction"])
        part = min(held, held if book_qty is None else _in_contracts(doc, book_qty))
        left = _sum(_standing(doc, BOOK))
        if part <= left:
            doc.pop("bare")
            _save(doc)
            return []
    if bare.get("told") and part - left <= bare["lacks"]:
        return []
    # some of them stand: the words for the other say there is none
    return [{**({"reason": "stop_short", "change": None} if left else {"reason": "no_stop_by_user", "change": "cancelled"}), "lacks": part - left,
             **_shown(doc, bare["px"], bare["n"], part)}]


def note_changed_told(pid, said):
    _change(pid, lambda doc: doc["bare"].update(told=time.time(), lacks=said["lacks"]) if doc.get("bare") else None)


def note_unread(symbol, direction):
    """What became of the stops on that side could not be read just now: since when is kept until it reads, and returned. Never raises."""
    since = time.time()
    try:
        pid, doc = _of(symbol, direction)
        if pid:
            since = doc.get("unread") or since
            if not doc.get("unread"):
                _change(pid, lambda doc: doc.update(unread=since))
    except Exception as e:
        logging.warning(f"kucoin {symbol} {direction}: when the stops stopped reading is not written down ({type(e).__name__}: {e})")
    return since


def forget_unread(pid):
    if _load(pid).get("unread"):
        _change(pid, lambda doc: doc.pop("unread", None))


def _maybe_standing(doc):
    return [] if doc.get("owed") else [s for s in _standing(doc, BOOK) if not s.get("stuck_told")]


def unread_lists():
    """[{pid, symbol, direction, since, told}] of the sides whose stops could not be read last time; told = when the owner last
    heard of each that may stand there, 0 = never. No network."""
    return [{"pid": pid, "symbol": d["symbol"], "direction": d["direction"], "since": d["unread"], "told": [s.get("unread_told") or 0 for s in _maybe_standing(d)]}
            for pid, d in _docs() if d.get("unread")]


def _unread_now(env, pid):
    """(record, contracts held, its stops that still cannot be read); None = they all read. Raises when the positions cannot be read."""
    with _locked():
        doc = _load(pid)
        if not doc:
            return None
        _, held, opened = _leg(env, doc["vsym"], doc["direction"])
        return (doc, held, unread) if (unread := _look_over(env, doc, held, opened)) else None


def unread_stops(env, pid):
    """What to tell of them NOW: [{ids, told, price, kind, stop_qty}], [] when the position is over. None = they read."""
    got = _unread_now(env, pid)
    if got is None:
        return None
    doc, held, unread = got
    mine = [s for s in _maybe_standing(doc) if s in unread] if held else []
    return [{"ids": [s["cid"] for s in mine], "told": min(s.get("unread_told") or 0 for s in mine),
             **{k: v for k, v in _shown(doc, mine[0]["px"], _sum(mine), 0).items() if k in ("price", "kind", "stop_qty")}}] if mine else []


def note_unread_told(pid, cid):
    _change_stop(pid, cid, unread_told=time.time())


def over_part(symbol, direction, book_qty):
    """Blave's stops there were larger than its part (coin) when last seen. No network."""
    _, doc = _of(symbol, direction)
    n = _in_contracts(doc, book_qty) if doc else 0
    return n >= 1 and _sum(_standing(doc, BOOK)) > n


def unread_over(env, pid, book_qty):
    """What to tell NOW of Blave's stops there that were larger than its part when last seen, the rest of the position being the
    user's: [{id, told, said, why, price, kind, stop_qty, qty, contracts}] (several: _many). None = they read."""
    got = _unread_now(env, pid)
    if got is None:
        return None
    doc, held, unread = got
    part = _in_contracts(doc, book_qty) if book_qty is not None else held
    if not 0 < part < held:
        return []
    mine = _maybe_standing(doc)
    return [{"id": s["cid"], "told": s.get("over_told") or 0, "said": s.get("told_n"), **_shown(doc, s["px"], _sum(mine), part),
             **_many(mine, part, {"why": "unread"}, {"why": "unread_many"})}
            for s in mine[:1] if _sum(mine) > part and any(x in unread for x in mine)]


def note_over_told(pid, cid, n):
    _change_stop(pid, cid, over_told=time.time(), told_n=n)


# ── asked of every lib whose stops follow the book, and never so here ────────

def alike_stops():
    """Two stops of one price and size are told apart by their own ids."""
    return []


def alike_state(env, pid, book_qty):
    return None


def note_alike_told(pid):
    return None


def left_stops():
    """No stop is left to the user to change: Blave knows its own by their ids."""
    return []


def left_state(env, pid, book_qty):
    return None


def note_left_told(pid, said):
    return None


def unseen_stops():
    """A stop of which it is not known whether it arrived is owed (owed_stops, unsure)."""
    return []


def unseen_state(env, pid, book_qty, gave_up=None):
    return None


def note_unseen_told(pid):
    return None


def settle_hold_until(symbol, reduce_only=False):
    """Nothing is held back ahead of a funding settlement: over the one measured (K9) KuCoin took every order and cancel, and 300015 says so when it does not."""
    return None


def last_settled(symbol):
    return 0


def ending(symbol, direction, since=0):
    """What became of a stop whose position is over is read off the stop itself."""
    return False


def went_over(symbol, direction, since=0):
    return False


def still_rests(env, symbol, order_id=None, client_order_id=None):
    """A resting order is found by its id (cancel_order, get_order)."""
    return None


def closed_by_hand(symbol, direction, since):
    """What the user closed is never taken for a stop's doing: a stop says itself what it closed."""
    return 0.0


def taken_by_hand(symbol, direction, qty, since):
    return None


# ── for strategies and the agent ─────────────────────────────────────────────

NO_TAKE_PROFIT = ("KuCoin: no take-profit is placed there. A stop and a take-profit together are more than the position, and KuCoin "
                  "takes the worse-priced one off. The strategy has to decide its own exit, and the machine has to be on")


def _tell_no_take_profit(symbol, direction):
    """Once for each contract and side; tried again at the next call until it is out. Nothing of it touches the stop-loss."""
    try:
        acct.gate()
        vsym = venue_symbol(symbol)
        if direction not in ("long", "short"):
            return
        said = os.path.join(STOPS_DIR, f"{_pid(vsym, direction)}.no_tp")
        if not os.path.exists(said) and _tell({"symbol": acct.canonical(vsym), "direction": direction}, "no_take_profit"):
            os.makedirs(STOPS_DIR, exist_ok=True)
            open(said, "w").close()
    except Exception as e:
        logging.warning(f"kucoin {symbol}: that no take-profit is placed was not told ({type(e).__name__}: {e})")


def place_protective_orders(env, symbol, direction, sl_price=None, tp_price=None, qty=None):
    """Stop-loss for an EXISTING position, triggered on the mark price. It closes a fixed quantity:
    - qty=None: what Blave's own book holds on that side (raises when the book has none, or that is not known yet), kept in
      step with the book by the reconciler afterwards. self_ledger off: the whole position.
    - qty given (BASE coin; a strategy that trades by itself, whose position is not in the book): that quantity, never changed
      later except down to the position's size.
    More than the contract's largest market order is several stops at that price ('algoIds').
    Called again it replaces Blave's own stop of the same kind; the user's are never touched. A take-profit is not placed
    (NO_TAKE_PROFIT): asked for alone it raises, beside a stop-loss the answer says so; the user is told once either way. Returns {'sl': {'algoId'}, 'tp': {'algoId': None, 'why'}}."""
    if sl_price is None and tp_price is None:
        return {}
    if sl_price is None:
        _tell_no_take_profit(symbol, direction)
        raise ProtectionFailed(NO_TAKE_PROFIT)
    kind, stands, stop = BOOK if qty is None else FIXED, False, []
    try:
        acct.gate()
        vsym = venue_symbol(symbol)
        name = acct.canonical(vsym)
        if qty is None:
            from lib import venue_wiring
            if _of(name, direction)[0]:
                stopped_out(env, name, direction, venue_wiring._book_since(name, direction))
            qty = venue_wiring.book_stop_qty(name, direction)
            if qty == 0 and venue_wiring.book_stop_qty(name, direction, unknown=False):
                raise KucoinError(f"{symbol} {direction}: whether the stop that is gone closed Blave's part is not known yet, nothing was sent — "
                                  f"call the same again in a minute, never with qty: such a stop does not follow the position")
            if qty == 0:
                raise KucoinError(f"{symbol} {direction}: Blave's book holds none of it — qty is only for a strategy that opens "
                                  f"positions by itself, outside the book")
        if not _may_place():
            raise guard.Halted(f"orders are held ({guard.halt_info()})")
        px = format_price(env, symbol, sl_price, buy=direction == "short")
        stands = bool(_standing(_load(_pid(vsym, direction)), kind))
        mark = get_mark_price(env, symbol)
        if _is_past(direction, mark, px):
            raise PricePassed(f"the mark price {mark:g} is past that stop already")

        def turn(i, bounded):
            nonlocal stands, stop
            own = qty
            if i and kind == BOOK and qty is not None:
                own = min(qty, venue_wiring.book_stop_qty(name, direction))
            with _locked():
                doc = _load(_pid(vsym, direction)) or _new(vsym, direction)
                rows, held, opened = _leg(env, vsym, direction)
                if not held:
                    raise KucoinError(f"kucoin {vsym}: no {direction} position to protect")
                if i and doc.get("closing"):
                    raise KucoinError(f"kucoin {vsym}: a close of it began meanwhile — what the stop still lacks is owed and goes on after it")
                stands = bool(_standing(doc, kind))
                if _look_over(env, doc, held, opened) and i:   # none goes before the new ones are known to stand
                    raise _unread_error(doc)
                other = sum(s["n"] for s in _known(doc) if s["kind"] != kind)
                n = min(held if own is None else _contracts(vsym, own), held - other)
                if n < 1:
                    raise KucoinError(f"kucoin {vsym}: {own} is below one contract, or another stop of Blave's covers the position")
                if not i:
                    (doc.get("owed") or {}).pop(kind, None)   # this call replaces it
                    if kind == BOOK:
                        doc.pop("came_off", None)
                        doc.pop("moves", None)
                _shape(env, doc, kind, n, px, rows, opened, bounded=bounded)
                stop = _known(doc, kind)
                if not stop:
                    raise KucoinError(f"kucoin {vsym}: the stop ended right after it was placed")
                if not _covered(doc, kind):
                    raise ProtectionFailed(f"the stops there cover {_sum(stop)} of {n} contracts, the rest has none: more than {STOPS_MOST} stops would be needed")
        _in_turns(turn)
    except ProtectionFailed as e:
        if isinstance(e, (StopUnrecognised, StopStays, StopFiring)):
            raise
        raise ProtectionFailed(f"{symbol} {direction}: its stop-loss was not placed ({e}) — " + (
            "the earlier one stands as far as is known" if stands else "the position may be NAKED")) from e
    except guard.Halted as e:
        raise ProtectionFailed(f"{guard.protection_halted_text(symbol, direction, ['sl'], {}, False)} {e}") from e
    except Exception as e:
        raise ProtectionFailed(f"{symbol} {direction}: its stop-loss was not placed ({type(e).__name__}: {e}) — the position may be NAKED "
                               f"until it is; look in the app") from e
    if tp_price is not None:
        _tell_no_take_profit(symbol, direction)
    ids = [s.get("id") or s["cid"] for s in stop]
    return {"sl": {"algoId": ids[-1], **({"algoIds": ids} if len(ids) > 1 else {})}, **({"tp": {"algoId": None, "why": NO_TAKE_PROFIT}} if tp_price is not None else {})}
