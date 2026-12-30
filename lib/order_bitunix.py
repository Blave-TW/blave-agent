"""
Bitunix order execution — USDT-M perpetuals, one-way and hedge position modes.

Companion to lib/account_bitunix.py (credentials, signing, error table, the gate). NEVER
hand-write Bitunix order calls; import from here.

LAYERS SHIPPED HERE: the reconciler's four fixed names, get_mark_price, get_position_mode,
resolve_unknown_order (parked orders); the limit layer (place_limit_order / get_bbo /
get_order / cancel_order / get_open_orders); SL/TP as one position TP/SL order
(place_protective_orders / open_position / cancel_protective_orders, sweep_orphan_stops).
Not here: spot.

Requests and replies come from Bitunix's OpenAPI docs (read 2026-11-28), the official SDK
(github.com/BitunixOfficial/open-api) and the open ccxt pull request for Bitunix (#30602), and were
measured on a live key where a fact below says so: tests/live_bitunix_verify.py (T1–T13, one-way and
hedge, 2026-11-29) and tests/live_bitunix_protect_verify.py (P1–P7, 2026-12-01). Orders are signed only
for the position modes in account_bitunix.VERIFIED_MODES (lib/venue_traits' bitunix row: one_way,
hedge). Chase / TWAP have not been run from the reconciler on this venue yet.

Broker attribution: none — Bitunix publishes no broker / channel field (2026-11-28).

THE SIDE TABLE (the one place a mistake opens the opposite position). On a HEDGE account
`side` names the LEG when tradeSide is CLOSE (docs' table; ccxt flips buy/sell the same way):
                  hedge                                  one-way
  open long       BUY  + tradeSide OPEN                  BUY
  close long      BUY  + tradeSide CLOSE + positionId    SELL + reduceOnly
  open short      SELL + tradeSide OPEN                  SELL
  close short     SELL + tradeSide CLOSE + positionId    BUY  + reduceOnly
Measured on a live one-way account (T11, 2026-11-29): a plain SELL (no reduceOnly) nets a long of
the same size away to flat, and the next SELL opens a short — one net position per symbol, as
lib.venue_wiring's netted-room handling expects; this lib still sends every one-way close
reduce-only. Position rows on both modes say side BUY / SELL (account_bitunix.position_side).
A hedge close names the position it closes (positionId, required): it is read from the
pending positions right before the order, capped at that leg's size, and a leg that is not
there is nothing to close (False, nothing sent).

Other facts this lib relies on (docs, unmeasured):
- qty is BASE coin, floored to basePrecision decimals; minTradeVolume is the minimum (base);
  prices carry quotePrecision decimals. isApiSupported false or a symbolStatus other than OPEN
  = the contract takes no API order (symbol_unavailable).
- market order = orderType MARKET; limit = LIMIT + price + effect (GTC / IOC / FOK /
  POST_ONLY). No post-only error code is documented: a crossing POST_ONLY is read back and
  counts as rejected when it ended CANCELED with nothing filled. Measured (T6, 2026-11-29): a
  post-only far from the book rests (status NEW_, in the open orders); one priced through the ask
  ended CANCELED with nothing filled (its detail showed effect IOC). The read right after placing
  may still see NEW_ — the chase then cancels it itself.
- clientId is ours on every order, but Bitunix does NOT refuse a reused one: T2 (2026-11-29) sent a
  filled order's clientId again and got a second fill under a new orderId (30042 never came). So
  no retry here rests on the clientId: an order POST refused before it was taken (timestamp, rate
  limit 429 / 10005 / 10006, a connect that never opened) is looked up under every clientId it has
  gone out with and resent only under a NEW one; 10009 (busy) on an order is looked up and parked; an order POST that may have reached Bitunix is never sent again, market or limit — it is looked up by clientId (order
  detail, then the open orders) once, else raises OrderNotConfirmed (lib/unconfirmed parks it,
  resolve_unknown_order settles it; a chase parks a limit and posts nothing over it).
- minTradeVolume is the minimum OPENING amount: closes are only floored to the step.
  maxMarketOrderVolume / maxLimitOrderVolume cap one order (an entry over it is refused, a close
  goes out at the cap) and priceProtectScope bounds a limit price around the mark.
- order status INIT / NEW / NEW_ (measured on a resting limit) / PART_FILLED are open; FILLED, CANCELED, PART_FILLED_CANCELED and
  EXPIRED are terminal. The order reply's avgPrice is in the official SDK's class but a live FILLED
  market order answered avgPrice null (T1 2026-11-29; `price` held another number): the fill price
  comes from the order's trade rows whenever avgPrice is missing.
- leverage is the account's own setting (T1 read 50×, not the pair's defaultLeverage 10) and may
  differ by side (get_leverage_margin_mode answered longLeverage 50 / shortLeverage 20): this lib
  never sets it and sizes nothing off it — quantities are base coin.
- margin mode (CROSS / ISOLATION) is a per-pair account setting (change_margin_mode; docs: refused
  while the pair has a position or an order). An order carries no margin field and opens on the
  pair's mode; the venue checks the margin. This lib never changes the mode and treats both alike.
  On ISOLATION a liquidation takes that position's margin, not the wallet. Measured on an isolated
  pair too (P1–P7, 2026-12-02, one-way and hedge): orders, closes and TP/SL behave as on cross.
- an order's `price` on a MARKET order is Bitunix's protection price (T1: mark × 1.01), never the
  fill price.
- best bid / ask come from the depth endpoint: the ticker carries mark and last only.
- stop-loss / take-profit = one position TP/SL order (tpsl/position/place_order) on the leg's
  positionId, triggered on MARK_PRICE. Measured on a live key (P6 / P7, 2026-12-01, one-way and hedge,
  tests/live_bitunix_protect_verify.py):
  * When it fires it closes the POSITION OF THAT MOMENT, whatever size it was placed on: grown
    0.0001 → 0.0002 all 0.0002 closed; shrunk 0.0002 → 0.0001 the rest closed and nothing opened the
    other way (a reduce-only market order). So a size change needs no re-placing, and nothing here or in
    the reconciler re-places it. tpQty / slQty in the list stay at the placing size (T12 / T13): display
    only, never a reason to re-place.
  * One per position, and a POST on a position that has one rewrites it IN PLACE: same id, orderId null
    in the reply, the price that was not sent CLEARED. So both prices always go out together, and a
    POST is never sent over a TP/SL the user set or changed in the app (place_protective_orders).
  * A refused POST (30022 / 30023 wrong side of the mark) leaves the old one as it was.
  Bounds: BTCUSDT, MARK_PRICE, the minimum size, once per case (take-profit: one long case per mode),
  cross and isolated margin both measured (P7 isolated 2026-12-02, one-way and hedge, all CERTAIN);
  the lib treats both alike (a position TP/SL is per position, whatever its margin). Other symbols are
  not measured (expected the same: it is the position TP/SL's own rule). Run P7 again after Bitunix
  changes its TP/SL.
- cancels answer successList / failureList; success "is not necessarily the success of the
  operation" (docs), so a cancel reads the order back before calling it gone.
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

from lib import account_bitunix as acct  # noqa: E402
from lib.account_bitunix import BitunixError  # noqa: E402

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

PLACE = "/api/v1/futures/trade/place_order"
CANCEL = "/api/v1/futures/trade/cancel_orders"
CANCEL_ALL = "/api/v1/futures/trade/cancel_all_orders"
TPSL_PLACE = "/api/v1/futures/tpsl/position/place_order"
TPSL_CANCEL = "/api/v1/futures/tpsl/cancel_order"

RULES_TTL_S = 3600
NOT_FOUND = "20007"
DUPLICATE_CID = "30042"
RATE_LIMITED = {"10005", "10006"}
BUSY = "10009"  # "another order operation is in progress, please try again shortly" — refused
# A placement answered with one of these may have executed (docs: 10001 "Network Error")
SEND_UNKNOWN_CODES = {"10001"}

_rules_cache = {}
# "NEW_" is what a live resting limit answered (T6 2026-11-29); neither the docs (detail / pending /
# history pages) nor the SDK's OrderStatus enum list any underscored value, so only the measured
# one is added — any other status still raises rather than being read as open or done
_OPEN = {"INIT", "NEW", "NEW_", "PART_FILLED"}
_FILLED = {"FILLED"}
_GONE = {"CANCELED", "CANCELLED", "PART_FILLED_CANCELED", "EXPIRED"}
_CID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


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
    """An order Bitunix took, or may have taken, whose outcome is not known: the POST got no
    usable answer and its clientId could not be found right away, or no terminal state was
    read before the confirm timeout. It may have filled (a limit: may be resting) — query it,
    never resubmit. Raised by market and limit orders, carrying venue / venue_symbol (canonical) /
    order_id or client_order_id so lib/portfolio can park it."""


class _SendUnknown(Exception):
    """A market order POST whose outcome is unknown; _request turns it into OrderNotConfirmed."""


class ProtectionFailed(Exception):
    """The position is OPEN but its stop-loss / take-profit could not be placed or verified —
    it may be NAKED. Alert the user."""


# ── symbols ──────────────────────────────────────────────────────────────────

def venue_symbol(symbol):
    """Canonical BASEUSDT → Bitunix's symbol (the same string)."""
    s = str(symbol or "").upper().replace("-", "").replace("_", "").replace("/", "")
    if not s.endswith("USDT") or len(s) <= 4:
        raise ValueError(reject_token.tag(reject_token.SYMBOL_UNAVAILABLE,
                                          f"cannot derive a Bitunix USDT perpetual from {symbol!r}"))
    return s


# ── transport ────────────────────────────────────────────────────────────────

def _order_intent(method, path, params):
    """'entry' | 'reduce' | 'protective' | 'cancel' | None, from the BODY: tradeSide CLOSE or
    reduceOnly reduces; anything else on place_order builds exposure."""
    if method.upper() != "POST":
        return None
    if path in (CANCEL, CANCEL_ALL, TPSL_CANCEL):
        return "cancel"
    if path == TPSL_PLACE:
        return "protective"
    if path == PLACE:
        p = params or {}
        closes = str(p.get("tradeSide") or "").upper() == "CLOSE" or p.get("reduceOnly") is True
        return "reduce" if closes else "entry"
    return None


_AUDIT_KEYS = ("symbol", "side", "tradeSide", "orderType", "qty", "price", "effect", "reduceOnly",
               "positionId", "clientId", "slPrice", "tpPrice")


def _request(method, path, env, params=None, retries=3):
    """Signed request with the guard gate + audit on order-mutating calls."""
    intent = _order_intent(method, path, params)
    if intent is None:
        return _send(method, path, env, params, retries)
    fields = {k: params[k] for k in _AUDIT_KEYS if k in (params or {})}
    fields["intent"] = intent
    guard.check_restart_stop(intent, fields)
    guard.check_account("bitunix", env, intent, fields)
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
    # every order POST (market or limit): a limit whose answer was lost may be resting, so a
    # chase must park it, never post a second one over it (lib.execute._park_post)
    order_post = method.upper() == "POST" and path == PLACE
    try:
        data = _send(method, path, env, params, retries, no_resend=order_post)
    except _SendUnknown as e:
        cid = (params or {}).get("clientId")
        guard.audit("order_unknown", error=str(e), client_order_id=cid, **fields)
        raise OrderNotConfirmed(
            f"bitunix order {cid} sent, no answer ({e}) and not found by its clientId yet — "
            f"it may have filled or be resting; check the position and open orders, do not resubmit", venue="bitunix",
            venue_symbol=(params or {}).get("symbol"), client_order_id=cid) from e
    except Exception as e:
        guard.audit("order_error", error=str(e), **fields)
        raise
    oid = data.get("orderId") if isinstance(data, dict) else ""
    guard.audit("order_ok", order_id=str(oid or ""), **fields)
    return data


def _never_sent(e):
    """No byte reached Bitunix: a connect timeout, or a socket that never opened. A TLS or read
    timeout cannot be told apart from a lost answer, so it does not count."""
    if isinstance(e, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(e, requests.exceptions.ConnectionError):
        return False
    inner = e.args[0] if e.args else None
    return isinstance(getattr(inner, "reason", inner), NewConnectionError)


def _send(method, path, env, params=None, retries=3, no_resend=False):
    """data of a successful reply. no_resend (every order POST): once the request may have
    reached Bitunix it is never sent again — a dropped connection, a read timeout, a 5xx, a
    non-JSON 2xx, 30042 or a SEND_UNKNOWN_CODES answer is looked up once by its clientId;
    found → that order, else _SendUnknown. Only a request that never left, 10011 (refused at
    authentication, re-signed), 10005 / 10006 (rate limited) and 10009 (busy, refused) go out
    again."""
    method = method.upper()
    # the caller's own dict: a resend's new clientId (before_resend) must reach the caller's park
    params = params if isinstance(params, dict) else {}
    order_post = method == "POST" and path == PLACE
    resynced = False
    last_err = None
    used_cids = [params.get("clientId")] if order_post else []

    def before_resend():
        """An order POST goes out again only after its clientId is looked up and not found, and
        then under a NEW clientId: Bitunix does not refuse a reused one (measured T2 2026-11-29 —
        the same clientId filled a second time). Returns the order when the first one landed."""
        if not order_post:
            return None
        for used in used_cids:  # every clientId this POST has gone out under
            found = _lookup_cid(env, {**params, "clientId": used})
            if found:
                return found
        params["clientId"] = _retry_cid(used_cids[0], attempt, used_cids)
        used_cids.append(params["clientId"])
        return None

    def landed_or(err):
        for used in used_cids:
            found = _lookup_cid(env, {**params, "clientId": used})
            if found:
                return found
        if no_resend:
            raise _SendUnknown(str(err)[:200]) from (err if isinstance(err, BaseException) else None)
        if isinstance(err, BaseException):
            raise err
        raise BitunixError(str(err))

    for attempt in range(retries):
        try:
            r = acct.send(env, method, path, params, timeout=15)
        except BitunixError:
            raise  # the gate: nothing was sent
        except (requests.exceptions.InvalidURL, requests.exceptions.MissingSchema,
                requests.exceptions.InvalidSchema, requests.exceptions.InvalidHeader):
            raise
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
            if method == "POST":
                found = before_resend()
                if found:
                    return found
            continue
        err = acct.error_of(env, r, path)
        if err is None:
            data = r.json().get("data")
            return {} if data is None else data
        if err.code is None or (r.status_code >= 400 and err.code == str(r.status_code)):
            # no venue code: an HTTP-level failure or a body that is not the venue's. 429 was not
            # taken; a 408 / 5xx / 2xx-without-JSON on an order POST may have been
            if r.status_code == 429 and attempt < retries - 1:
                time.sleep(1 + attempt * 2)
                last_err = err
                found = before_resend()
                if found:
                    return found
                continue
            if order_post and (r.status_code >= 500 or r.status_code == 408 or r.status_code < 400):
                return landed_or(err)
            if method == "GET" and r.status_code >= 500 and attempt < retries - 1:
                time.sleep(1 + attempt)
                last_err = err
                continue
            raise err
        if err.code == acct.TIMESTAMP_ERROR and not resynced and attempt < retries - 1:
            resynced = True
            acct._sync_from(r)
            last_err = err
            found = before_resend()
            if found:
                return found
            continue
        # 10009 "another order operation is in progress": a refusal by its words, but not one this
        # lib may resend an order on — an order POST is looked up and parked (landed_or); a read retries
        if err.code == BUSY and order_post:
            return landed_or(err)
        if err.code == BUSY and path == TPSL_PLACE:
            raise err  # it may have landed: sent again it would read as a rewrite of another one
        if (err.code in RATE_LIMITED or err.code == BUSY) and attempt < retries - 1:
            time.sleep(1 + attempt * 2)
            last_err = err
            found = before_resend()
            if found:
                return found
            continue
        if order_post and (err.code == DUPLICATE_CID or (no_resend and err.code in SEND_UNKNOWN_CODES)):
            return landed_or(err)
        raise err
    raise last_err


def _retry_cid(cid, attempt, used=()):
    """A fresh clientId for a resend (Bitunix fills a reused one again). Blave's own (lib/guard.OWN_CID_RE,
    rc + 18 digits) gets another of that form, or the orphan sweep would not know a resent limit that
    rests; a caller's own id keeps its stem plus the attempt, under 32 characters."""
    own = getattr(guard, "OWN_CID_RE", None)
    if not cid or (own is not None and own.fullmatch(str(cid))):
        fresh = _cid()
        while fresh in used or fresh == cid:
            time.sleep(0.000001)
            fresh = _cid()
        return fresh
    return f"{str(cid)[:28]}r{attempt + 1}"


def _lookup_cid(env, params):
    """{'orderId', 'clientId'} of the order a clientId already names — order detail first, then the
    open-order list (a resting limit the detail side has not caught up with) — or None."""
    cid = (params or {}).get("clientId")
    if not cid:
        return None
    try:
        row = _send("GET", "/api/v1/futures/trade/get_order_detail", env, {"clientId": cid}, retries=1)
        if isinstance(row, dict) and row.get("orderId"):
            return {"orderId": str(row["orderId"]), "clientId": cid}
    except Exception:
        pass
    try:
        rows = (_send("GET", "/api/v1/futures/trade/get_pending_orders", env,
                      {"symbol": params.get("symbol"), "clientId": cid}, retries=1) or {}).get("orderList") or []
    except Exception:
        return None
    hit = next((r for r in rows if str(r.get("clientId") or "") == cid and r.get("orderId")), None)
    return {"orderId": str(hit["orderId"]), "clientId": cid} if hit else None


def _public(path, params=None):
    return acct._public(path, params)


# ── contract rules ───────────────────────────────────────────────────────────

def _pair(vsym):
    rows = _public("/api/v1/futures/market/trading_pairs", {"symbols": vsym}) or []
    row = next((r for r in rows if isinstance(r, dict) and str(r.get("symbol") or "").upper() == vsym), None)
    if row is None:
        raise BitunixError(f"bitunix: no USDT perpetual {vsym}", kind=reject_token.SYMBOL_UNAVAILABLE)
    return row


def get_contract_rules(env, symbol):
    """{'step','min_qty','min_notional','contract_value','tick'} — step / min_qty in BASE coin,
    contract_value 1 (qty is base coin). Public data only. A contract closed to API orders or not
    OPEN raises symbol_unavailable."""
    vsym = venue_symbol(symbol)
    hit = _rules_cache.get(vsym)
    if hit and time.time() - hit[0] < RULES_TTL_S:
        return hit[1]
    row = _pair(vsym)
    if row.get("isApiSupported") is False:
        e = BitunixError(f"Bitunix 不開放 {vsym} 用 API 下單（isApiSupported false），請把策略換到別的"
                         f"交易所或別的商品", kind=reject_token.SYMBOL_UNAVAILABLE)
        e.wont_clear = "symbol"   # lib/portfolio._wont_clear: Bitunix's own word
        raise e
    status = str(row.get("symbolStatus") or "").upper()
    if status != "OPEN":
        e = BitunixError(f"bitunix {vsym}: symbolStatus {status or '?'} — not tradable now",
                         kind=reject_token.SYMBOL_UNAVAILABLE)
        if status == "STOP":   # "can't open/close position"; CANCEL_ONLY and PREVIEW may pass
            e.wont_clear = "symbol"
        raise e
    try:
        base_dp, quote_dp = int(row["basePrecision"]), int(row["quotePrecision"])
        min_qty = Decimal(str(row["minTradeVolume"]))
    except (KeyError, TypeError, ValueError) as e:
        raise BitunixError(f"bitunix {vsym}: trading pair rules unreadable ({e}: {str(row)[:160]})")
    step = Decimal(1).scaleb(-base_dp)
    rules = {"step": format(step, "f"), "min_qty": float(min_qty), "min_notional": 0.0,
             "contract_value": 1.0, "tick": format(Decimal(1).scaleb(-quote_dp), "f"),
             "max_market_qty": acct._opt(row.get("maxMarketOrderVolume"), positive=True),
             "max_limit_qty": acct._opt(row.get("maxLimitOrderVolume"), positive=True),
             "price_protect": acct._opt(row.get("priceProtectScope"), positive=True)}
    _rules_cache[vsym] = (time.time(), rules)
    return rules


def _check_price_band(env, vsym, price, buy, rules):
    """priceProtectScope is a fraction of the mark (trading-pairs doc: 0.02 → buys up to mark ×
    1.02, sells down to mark × 0.98; a live key read "0.01" for BTC / ETH / SOL, R7 2026-11-29 = 1%).
    A buy above mark × (1 + scope) or a sell below mark × (1 − scope) is refused by Bitunix —
    refused here first, with the band in the message. Whether the band is measured against the mark
    or the last price on the venue's side is T6's to see."""
    scope = rules.get("price_protect")
    if not scope:
        return
    mark = get_mark_price(None, vsym)
    lo, hi = mark * (1 - scope), mark * (1 + scope)
    if (buy and float(price) > hi) or (not buy and float(price) < lo):
        raise BitunixError(f"bitunix {vsym}: limit {'buy' if buy else 'sell'} at {price} is outside Bitunix's "
                           f"price band ({lo:g}–{hi:g} around mark {mark:g}) — refused before sending")


def _floor(qty, step):
    step = Decimal(str(step))
    return (Decimal(str(abs(float(qty)))) / step).to_integral_value(rounding=ROUND_DOWN) * step


def format_qty(env, symbol, qty, price=None):
    """BASE qty floored to the step, as the order string. Raises ValueError below minTradeVolume.
    MIN-SIZE GATE ONLY — place_market_order takes the base qty itself."""
    rules = get_contract_rules(env, symbol)
    q = _floor(qty, rules["step"])
    if q <= 0 or q < Decimal(str(rules["min_qty"])):
        raise ValueError(reject_token.tag(reject_token.BELOW_MIN_SIZE,
                                          f"{symbol} qty {qty} is below Bitunix's minimum {rules['min_qty']}"))
    return format(q.normalize(), "f")


def format_price(env, symbol, price, buy=True):
    """Price at quotePrecision. Buys round down and sells up, so a passive price never rounds
    into the book."""
    tick = Decimal(get_contract_rules(env, symbol)["tick"])
    out = (Decimal(str(price)) / tick).to_integral_value(rounding=ROUND_DOWN if buy else ROUND_UP) * tick
    if out <= 0:
        raise ValueError(f"{symbol}: price {price} formats to {out}")
    return format(out.normalize(), "f")


# ── market data ──────────────────────────────────────────────────────────────

def get_mark_price(env, symbol):
    """Mark price off the public tickers (USD→qty conversion, execute._venue_min_slice_usd)."""
    vsym = venue_symbol(symbol)
    px = acct.mark_prices({vsym}).get(vsym)
    if not px:
        raise BitunixError(f"bitunix {vsym}: ticker has no mark price")
    return px


def get_bbo(env, symbol):
    """Top of the real book {'bid', 'ask'} off the public depth — never mark or last (the
    tickers carry no bid / ask). Levels may be strings or numbers (docs vs ccxt fixtures)."""
    vsym = venue_symbol(symbol)
    book = _public("/api/v1/futures/market/depth", {"symbol": vsym, "limit": "1"}) or {}
    bids, asks = book.get("bids") or [], book.get("asks") or []
    try:
        bid = max(float(r[0]) for r in bids)
        ask = min(float(r[0]) for r in asks)
    except (ValueError, TypeError, IndexError):
        raise BitunixError(f"bitunix {vsym}: depth has no usable top of book ({str(book)[:120]})")
    if bid <= 0 or ask <= 0 or bid >= ask:
        raise BitunixError(f"bitunix {vsym}: depth top crossed or empty (bid {bid}, ask {ask})")
    return {"bid": bid, "ask": ask}


# ── positions / mode ─────────────────────────────────────────────────────────

def _mode(env):
    """The account's position mode, refused unless its real-account run passed."""
    return acct.require_mode(env)


def get_position_mode(env):
    """'oneway' | 'hedge' (lib.venue_wiring._NET_MODES spelling)."""
    return "oneway" if acct.position_mode(env) == acct.ONE_WAY else "hedge"


def _leg(env, vsym, direction):
    """(positionId, base qty) of the `direction` leg on vsym, (None, 0) when there is none.
    Two rows for one leg is not a state this lib knows how to close: raise."""
    want = direction
    rows = [p for p in acct.position_rows(env, vsym)
            if str(p.get("symbol") or "").upper() == vsym and abs(acct._num(p.get("qty")) or 0) > 0
            and acct.position_side(p) == want]
    if not rows:
        return None, Decimal(0)
    if len(rows) > 1:
        raise BitunixError(f"bitunix {vsym}: {len(rows)} {want} positions — refusing to pick one to close")
    pid = rows[0].get("positionId")
    if not pid:
        raise BitunixError(f"bitunix {vsym}: {want} position has no positionId ({str(rows[0])[:120]})")
    return str(pid), abs(Decimal(str(rows[0].get("qty"))))


def _held(env, vsym, direction):
    return _leg(env, vsym, direction)[1]


# ── orders ───────────────────────────────────────────────────────────────────

def _cid(client_order_id=None):
    if not client_order_id:
        return "rc" + time.strftime("%y%m%d%H%M%S", time.gmtime()) + f"{int(time.time() * 1e6) % 1000000:06d}"
    cid = str(client_order_id)
    if not _CID_RE.match(cid):
        raise ValueError(f"client_order_id {cid[:40]!r}: Bitunix clientId kept to 1-32 of [A-Za-z0-9_-]")
    return cid


def order_body(vsym, direction, qty_str, reduce_only, mode, position_id=None):
    """The side fields of one order (THE SIDE TABLE in the header). `direction` is the
    position's: the leg being opened, or with reduce_only the leg being closed."""
    if direction not in ("long", "short"):
        raise ValueError(f"direction must be 'long' or 'short', got {direction!r}")
    body = {"symbol": vsym, "qty": qty_str}
    if mode == acct.HEDGE:
        body["side"] = "BUY" if direction == "long" else "SELL"
        body["tradeSide"] = "CLOSE" if reduce_only else "OPEN"
        if reduce_only:
            if not position_id:
                raise ValueError(f"bitunix {vsym}: a hedge close needs the leg's positionId")
            body["positionId"] = position_id
    elif mode == acct.ONE_WAY:
        buy = (direction == "long") != bool(reduce_only)
        body["side"] = "BUY" if buy else "SELL"
        if reduce_only:
            body["reduceOnly"] = True
    else:
        raise ValueError(f"bitunix: unknown position mode {mode!r}")
    return body


def _sized(env, vsym, direction, qty, reduce_only, mode, rules, max_qty=None):
    """(qty string, positionId) after the step floor and, for a close, the cap at the leg's
    size — or None when nothing can go out (below the minimum, no leg to close)."""
    q = _floor(qty, rules["step"])
    pid = None
    if reduce_only:
        pid, held = _leg(env, vsym, direction)
        if held <= 0:
            return None
        q = min(q, _floor(held, rules["step"]))
        if mode == acct.ONE_WAY:
            pid = None
    # minTradeVolume is the minimum OPENING amount (trading-pairs doc): a close below it still
    # goes out, or a remainder under the minimum could never be closed (live step T9 measures it)
    if q <= 0 or (not reduce_only and q < Decimal(str(rules["min_qty"]))):
        return None
    if max_qty and q > Decimal(str(max_qty)):
        if not reduce_only:
            raise BitunixError(f"bitunix {vsym}: {format(q.normalize(), 'f')} is over Bitunix's largest order "
                               f"of this type ({max_qty}) — refused before sending")
        q = _floor(max_qty, rules["step"])  # a close goes out in pieces; the rest next round
    return format(q.normalize(), "f"), pid


def _norm(o):
    if not isinstance(o, dict) or "status" not in o:
        raise BitunixError(f"bitunix: order reply has no status ({str(o)[:160]})")
    raw = str(o.get("status") or "").upper()
    # how much an ended order filled not given, or a filled one with 0, is no answer: read as nothing filled it is sent again
    executed = acct._num(o.get("tradeQty"))
    if (raw in _FILLED or raw in _GONE) and (executed is None or raw in _FILLED and not executed):
        raise BitunixError(f"bitunix: order {raw} without how much it filled ({o.get('tradeQty')!r})")
    executed = abs(executed or 0.0)
    if raw in _FILLED:
        status = "filled"
    elif raw in _GONE:
        status = "filled" if executed > 0 else "canceled"
    elif raw in _OPEN:
        status = "open"
    else:
        raise BitunixError(f"bitunix: unknown order status {raw!r}")
    avg = acct._num(o.get("avgPrice"))
    return {
        "order_id": str(o.get("orderId") or ""),
        "client_order_id": o.get("clientId") or "",
        "status": status,
        "raw_status": raw,
        "avg_price": avg if avg and avg > 0 else 0.0,
        "executed_qty": executed,
        "orig_qty": abs(acct._num(o.get("qty")) or 0.0),
        "reduce_only": bool(o.get("reduceOnly")),
        "fee": acct._num(o.get("fee")),
    }


def _trade_rows(env, vsym, order_id, attempts=3):
    """The order's own trade rows (history trades by orderId). They may land after the order
    reads FILLED: a miss is re-read briefly. [] when they still cannot be read."""
    for i in range(attempts):
        if i:
            time.sleep(0.5 * i)
        try:
            data = _request("GET", "/api/v1/futures/trade/get_history_trades", env,
                            {"symbol": vsym, "orderId": order_id, "limit": 100})
        except Exception:
            continue
        rows = [t for t in (data or {}).get("tradeList") or [] if str(t.get("orderId")) == str(order_id)]
        if rows:
            return rows
    return []


def _vwap(rows):
    qty = sum(abs(Decimal(str(t.get("qty") or 0))) for t in rows)
    if qty <= 0:
        return None, None
    px = sum(abs(Decimal(str(t.get("qty") or 0))) * Decimal(str(t.get("price") or 0)) for t in rows) / qty
    return float(qty), float(px)


def get_order(env, symbol, order_id=None, client_order_id=None):
    """One order, normalized: {'order_id','status' (open|filled|canceled),'avg_price',
    'executed_qty','orig_qty'} in BASE coin. A fill with no avgPrice on the order is priced
    from its trade rows."""
    q = {"orderId": order_id} if order_id else {"clientId": client_order_id} if client_order_id else None
    if q is None:
        raise ValueError("get_order needs order_id or client_order_id")
    o = _norm(_request("GET", "/api/v1/futures/trade/get_order_detail", env, q))
    if o["executed_qty"] > 0 and o["status"] != "open" and not o["avg_price"]:
        _, px = _vwap(_trade_rows(env, venue_symbol(symbol), o["order_id"]))
        if px:
            o["avg_price"] = px
    return o


def _confirm(env, symbol, order_id, timeout=20):
    deadline = time.time() + timeout
    delay = 0.4
    o, last_err = None, None
    while time.time() < deadline:
        try:
            o = get_order(env, symbol, order_id)
        except Exception as e:
            # the id came from the placement answer: a read timeout, a 5xx or 20007 (the query
            # side not caught up yet) leave the order's fate unknown, not rejected
            last_err = e
            time.sleep(delay)
            delay = min(delay * 1.6, 2.0)
            continue
        if o["status"] != "open" and (o["status"] == "canceled" or o["avg_price"] > 0):
            return o
        time.sleep(delay)
        delay = min(delay * 1.6, 2.0)
    state = (f"still {o['raw_status']}" if o and o["status"] == "open" else
             "filled but no fill price readable" if o else
             f"not queryable ({type(last_err).__name__}: {str(last_err)[:80]})")
    err = OrderNotConfirmed(
        f"bitunix {symbol} order {order_id} accepted but {state} after {timeout}s — it may have "
        f"filled; check the position, do not resubmit",
        venue="bitunix", venue_symbol=symbol, order_id=str(order_id))
    err.last_status = o["raw_status"] if o else None
    raise err


def place_market_order(env, symbol, direction, qty, client_order_id=None, reduce_only=False):
    """Confirmed market order. qty is BASE coin; direction is the position's ('long'|'short'),
    with reduce_only the leg being closed — capped at that leg's size. Below the minimum, or no
    leg to close → False. Returns {'avg_price','executed_qty','commission','order_id'} as
    Bitunix reports them."""
    guard.arm_restore(symbol, direction, qty, reduce_only)  # HALT's one netted-restore pass
    if direction not in ("long", "short"):
        raise ValueError(f"direction must be 'long' or 'short', got {direction!r}")
    vsym = venue_symbol(symbol)
    mode = _mode(env)  # first: an unverified venue or mode sends nothing, public reads included
    rules = get_contract_rules(env, symbol)
    sized = _sized(env, vsym, direction, qty, reduce_only, mode, rules, rules.get("max_market_qty"))
    if sized is None:
        return False
    body = order_body(vsym, direction, sized[0], reduce_only, mode, sized[1])
    body.update({"orderType": "MARKET", "clientId": _cid(client_order_id)})
    try:
        placed = _request("POST", "/api/v1/futures/trade/place_order", env, body)
        oid = placed.get("orderId") if isinstance(placed, dict) else None
        if not oid:
            raise OrderNotConfirmed(
                f"bitunix {vsym}: order {body['clientId']} accepted without an orderId "
                f"({str(placed)[:160]}) — it may have filled; check the position, do not resubmit",
                venue="bitunix", client_order_id=body["clientId"])
        o = _confirm(env, vsym, oid)
    except OrderNotConfirmed as e:
        e.venue_symbol = vsym  # canonical, so the park is queried through this lib's get_order
        e.client_order_id = e.client_order_id or body["clientId"]
        raise
    if o["status"] != "filled":
        raise BitunixError(f"bitunix {vsym} market order {oid} ended {o['raw_status']} with nothing filled")
    fee = o["fee"]
    if fee is None:
        rows = _trade_rows(env, vsym, oid)
        fee = sum(abs(acct._num(t.get("fee")) or 0.0) for t in rows) if rows else None
    return {"avg_price": o["avg_price"], "executed_qty": o["executed_qty"],
            "commission": abs(fee) if fee is not None else None, "order_id": o["order_id"]}


def close_position_partial(env, symbol, direction, qty, client_order_id=None):
    """Reduce the `direction` leg by a BASE qty. Under HALT only as the user's explicit close
    (lib.guard halt close pass)."""
    return place_market_order(env, symbol, direction, qty, client_order_id=client_order_id,
                              reduce_only=True)


# a parked order the detail endpoint no longer finds (20007) is searched in history from
# PARK_LOOKBACK_S before the park to PARK_LOOKAHEAD_S after it
PARK_LOOKBACK_S = 300
PARK_LOOKAHEAD_S = 600


def resolve_unknown_order(env, symbol, order_id=None, client_order_id=None, parked_at=None, now=None):
    """A parked market order's outcome (lib/unconfirmed): (executed_qty, avg_price) in BASE coin
    once terminal — qty 0 = ended with no fill — None while unknown. Read-only: order detail by
    orderId, else clientId; 20007 (not found) is searched in the history orders around the park
    (they take orderId and clientId) — an order none of them shows stays unknown."""
    try:
        o = get_order(env, symbol, order_id, client_order_id)
    except BitunixError as e:
        if e.code != NOT_FOUND or not parked_at:
            return None
        try:
            o = _from_history(env, symbol, order_id, client_order_id, parked_at)
        except Exception:
            return None
        if o is None:
            return None
    except Exception:
        return None
    if o["status"] == "open":
        return None
    qty, price = o["executed_qty"], o["avg_price"]
    return (qty, price) if qty <= 0 or price > 0 else None


def _from_history(env, symbol, order_id, client_order_id, parked_at):
    vsym = venue_symbol(symbol)
    q = {"symbol": vsym, "limit": 100,
         "startTime": int((float(parked_at) - PARK_LOOKBACK_S) * 1000),
         "endTime": int((float(parked_at) + PARK_LOOKAHEAD_S) * 1000)}
    q.update({"orderId": order_id} if order_id else {"clientId": client_order_id})
    rows = (_request("GET", "/api/v1/futures/trade/get_history_orders", env, q) or {}).get("orderList") or []
    for row in rows:
        if (order_id and str(row.get("orderId") or "") == str(order_id)) or \
                (client_order_id and str(row.get("clientId") or "") == str(client_order_id)):
            o = _norm(row)
            if o["executed_qty"] > 0 and not o["avg_price"]:
                _, px = _vwap(_trade_rows(env, vsym, o["order_id"]))
                o["avg_price"] = px or 0.0
            return o
    return None


# ── cancels ──────────────────────────────────────────────────────────────────

def cancel_order(env, symbol, order_id=None, client_order_id=None):
    """Cancel one LIMIT order. The cancel reply proves nothing: a success line only says Bitunix
    took the request (docs), and an order that never existed is answered code 0 with its id in
    successList (measured R9 2026-11-29). So the order is read back: 'canceled' /
    'order_finished' when it is terminal; 'order_not_found' only when the order detail does not
    know it AND it is not in the open orders (a just-placed order the detail side has not caught
    up with still rests); anything else 'cancel_accepted' (the caller confirms with get_order)."""
    vsym = venue_symbol(symbol)
    ident = {"orderId": str(order_id)} if order_id else {"clientId": client_order_id} if client_order_id else None
    if ident is None:
        raise ValueError("cancel_order needs order_id or client_order_id")
    res = _request("POST", "/api/v1/futures/trade/cancel_orders", env,
                   {"symbol": vsym, "orderList": [ident]}) or {}
    failed = res.get("failureList") or []
    try:
        o = get_order(env, vsym, order_id, client_order_id)
    except BitunixError as e:
        if e.code == NOT_FOUND:
            try:
                resting = [r for r in get_open_orders(env, vsym)
                           if (order_id and r["order_id"] == str(order_id))
                           or (client_order_id and r["client_order_id"] == client_order_id)]
            except Exception:
                return {"status": "cancel_accepted", "order_id": order_id}
            return {"status": "cancel_accepted" if resting else "order_not_found", "order_id": order_id}
        if failed:
            raise BitunixError(f"bitunix cancel {ident}: {failed[0].get('errorCode')} "
                               f"{failed[0].get('errorMsg')}", code=failed[0].get("errorCode"))
        return {"status": "cancel_accepted", "order_id": order_id}
    status = ("order_finished" if o["raw_status"] in _FILLED else "canceled" if o["status"] != "open"
              else "cancel_accepted")
    return {"status": status, "order_id": o["order_id"] or order_id}


def get_open_algo_orders(env, symbol=None):
    """Open TP/SL orders on this account (this lib's and any the user placed)."""
    q = {"limit": 100}
    if symbol:
        q["symbol"] = venue_symbol(symbol)
    rows = _request("GET", "/api/v1/futures/tpsl/get_pending_orders", env, q) or []
    if isinstance(rows, dict):
        rows = rows.get("orderList") or rows.get("list") or []
    return [{
        "order_id": str(o.get("id") or o.get("orderId") or ""),
        "position_id": str(o.get("positionId") or ""),
        "symbol": str(o.get("symbol") or "").upper(),
        "stop_order_type": "TPSL",
        "sl_price": acct._num(o.get("slPrice")),
        "tp_price": acct._num(o.get("tpPrice")),
        "sl_qty": o.get("slQty"),
        "tp_qty": o.get("tpQty"),
    } for o in acct.own_rows(env, rows)]


def cancel_algo_order(env, symbol, order_id):
    """Cancel one TP/SL order; read the pending list back to say whether it is gone (the cancel's
    success says nothing). 20007 = already gone (measured R9 2026-11-29): idempotent. Sent once: after
    any other failure the list says whether it still stands. One Blave placed that the user has since
    changed in the app is theirs: refused, nothing sent."""
    vsym = venue_symbol(symbol)
    for o in get_open_algo_orders(env, vsym):
        if o["order_id"] == str(order_id) and _owner(o) == "changed":
            raise BitunixError(f"bitunix {vsym}: TP/SL {order_id} was changed by the user in the app (now SL "
                               f"{o['sl_price']} TP {o['tp_price']}) — not cancelled; only the user removes it")
    return _cancel_tpsl(env, vsym, order_id)


def _cancel_tpsl(env, vsym, order_id):
    try:
        _request("POST", "/api/v1/futures/tpsl/cancel_order", env, {"symbol": vsym, "orderId": str(order_id)},
                 retries=1)
    except (BitunixError, requests.exceptions.RequestException) as e:
        if getattr(e, "code", None) in (NOT_FOUND, "30004"):
            return {"status": "order_not_found", "order_id": str(order_id)}
        if str(order_id) in {o["order_id"] for o in get_open_algo_orders(env, vsym)}:
            raise
        return {"status": "canceled", "order_id": str(order_id)}
    still = {o["order_id"] for o in get_open_algo_orders(env, vsym)}
    return {"status": "cancel_accepted" if str(order_id) in still else "canceled", "order_id": str(order_id)}


def cancel_protective_orders(env, symbol):
    """Cancel the TP/SL Blave placed on the symbol — never one the user set or changed (that one goes
    with its position). Returns the cancel results."""
    vsym = venue_symbol(symbol)
    return [_cancel_tpsl(env, vsym, o["order_id"]) for o in get_open_algo_orders(env, vsym) if _owner(o) == "blave"]


def get_open_orders(env, symbol=None):
    """Open LIMIT orders (orphan sweep, close_symbol). TP/SL orders are a separate list."""
    q = {"limit": 100}
    if symbol:
        q["symbol"] = venue_symbol(symbol)
    rows = (_request("GET", "/api/v1/futures/trade/get_pending_orders", env, q) or {}).get("orderList") or []
    return [{
        "order_id": str(o.get("orderId") or ""),
        "client_order_id": o.get("clientId") or "",
        "symbol": str(o.get("symbol") or "").upper(),
        "side": o.get("side"),
        "type": o.get("orderType") or o.get("type"),
        "price": acct._num(o.get("price")) or 0.0,
        "reduce_only": bool(o.get("reduceOnly")),
    } for o in rows if isinstance(o, dict)]


def cancel_all_orders(env, symbol):
    """Cancel Blave's TP/SL and every LIMIT order on the symbol (close_symbol: only when the position is
    being closed too; a TP/SL the user set goes with the position) — TP/SL first, so a stop cannot fire into a half-cancelled book. The cancel
    reply's successList is not proof (cancel_order): what still rests is read back, up to
    CANCEL_ALL_READS times CANCEL_ALL_WAIT_S apart. orders_left = the ids still open ([] = none),
    None when the open orders could not be read."""
    vsym = venue_symbol(symbol)
    algo = cancel_protective_orders(env, vsym)
    res = _request("POST", "/api/v1/futures/trade/cancel_all_orders", env, {"symbol": vsym}) or {}
    left = None
    for _ in range(CANCEL_ALL_READS):
        time.sleep(CANCEL_ALL_WAIT_S)
        try:
            left = [o["order_id"] for o in get_open_orders(env, vsym)]
        except Exception:
            left = None
            continue
        if not left:
            break
    return {"orders": res, "orders_left": left, "algo_orders": algo}


CANCEL_ALL_READS = 2
CANCEL_ALL_WAIT_S = 1.5


# ── limit layer ──────────────────────────────────────────────────────────────

def place_limit_order(env, symbol, direction, qty, price, client_order_id=None, reduce_only=False,
                      time_in_force="GTC", post_only=False):
    """Limit order, UNCONFIRMED (it may rest): {'order_id', 'client_order_id', 'status'}. qty is
    BASE coin; direction is the position's, with reduce_only the leg being closed (capped at its
    size). post_only=True → effect POST_ONLY; one Bitunix cancels for crossing comes back as
    {'status': 'post_only_rejected'}. Below the minimum or no leg to close → False."""
    vsym = venue_symbol(symbol)
    mode = _mode(env)  # first: an unverified venue or mode sends nothing, public reads included
    rules = get_contract_rules(env, symbol)
    sized = _sized(env, vsym, direction, qty, reduce_only, mode, rules, rules.get("max_limit_qty"))
    if sized is None:
        return False
    body = order_body(vsym, direction, sized[0], reduce_only, mode, sized[1])
    buy = (direction == "long") != bool(reduce_only)  # the order's economic direction, either mode
    _check_price_band(env, vsym, price, buy, rules)
    body.update({"orderType": "LIMIT", "price": format_price(env, symbol, price, buy),
                 "effect": "POST_ONLY" if post_only else str(time_in_force or "GTC").upper(),
                 "clientId": _cid(client_order_id)})
    try:
        placed = _request("POST", "/api/v1/futures/trade/place_order", env, body)
        oid = (placed or {}).get("orderId")
        if not oid:
            raise OrderNotConfirmed(
                f"bitunix {vsym}: limit order {body['clientId']} accepted without an orderId ({str(placed)[:160]}) "
                f"— it may rest or have filled; do not resubmit", venue="bitunix")
    except OrderNotConfirmed as e:
        e.venue_symbol = vsym
        e.client_order_id = e.client_order_id or body["clientId"]
        e.limit = True  # may rest: cancelled each round it reads unfinished (lib/portfolio.park_or_halt)
        raise
    out = {"order_id": str(oid), "client_order_id": body["clientId"], "status": "open"}
    if post_only:
        try:
            o = get_order(env, vsym, oid)
        except Exception:
            return out
        if o["status"] == "canceled":
            return {**out, "status": "post_only_rejected"}
    return out


# ── protective orders (position TP/SL) ───────────────────────────────────────

# One small file per position: the TP/SL Blave placed on it, as last read back. A pending TP/SL row
# carries no client id, so this is what tells Blave's from the user's: the same id at the recorded
# prices and quantities is Blave's; the same id at anything else was changed in the app and is theirs.
# 'sent' = prices of a POST whose outcome is not known yet (a lost answer, a crash): also Blave's.
TPSL_DIR = p("state/bitunix_tpsl")
TPSL_LOCK_WAIT_S = 30
TPSL_RECORD_KEEP_S = 7 * 86400


def _record_path(position_id):
    if not re.match(r"^[A-Za-z0-9_-]{1,64}$", str(position_id)):
        raise ValueError(f"bitunix: positionId {str(position_id)[:40]!r} is not a usable id")
    return os.path.join(TPSL_DIR, f"{position_id}.json")


def _record(position_id):
    """The record of a position, {} when there is none. A file that is there and cannot be read
    raises: a lost record would turn Blave's TP/SL into the user's."""
    try:
        rec = load_json(_record_path(position_id))
    except FileNotFoundError:
        return {}
    return rec if isinstance(rec, dict) else {}


def _write_record(position_id, rec):
    path = _record_path(position_id)
    if rec is None:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(TPSL_DIR, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f)
    atomic_replace(tmp, path)


@contextmanager
def _tpsl_lock():
    """One place_protective_orders at a time across processes: read the list, POST, record."""
    os.makedirs(TPSL_DIR, exist_ok=True)
    with open(os.path.join(TPSL_DIR, "lock"), "a+") as fh:
        deadline = time.time() + TPSL_LOCK_WAIT_S
        while not guard._try_lock(fh.fileno()):
            if time.time() >= deadline:
                raise TimeoutError(f"another process has been placing a Bitunix TP/SL for {TPSL_LOCK_WAIT_S}s")
            time.sleep(0.1)
        yield


def _same_num(a, b):
    a, b = (None if x in (None, "", 0) else Decimal(str(x)) for x in (a, b))
    return a == b


def _prices_are(row, want):
    return bool(want) and _same_num(row["sl_price"], want.get("sl")) and _same_num(row["tp_price"], want.get("tp"))


def _owner(row, rec=None):
    """'blave' | 'changed' (Blave's id, altered since) | 'user' of one get_open_algo_orders row."""
    rec = _record(row["position_id"]) if rec is None else rec
    sent = _prices_are(row, rec.get("sent"))
    if not rec.get("id"):
        return "blave" if sent else "user"  # placed on an empty position, its id never learned
    if row["order_id"] != rec["id"]:
        return "user"
    as_recorded = _prices_are(row, rec) and all(
        _same_num(row[k], rec.get(k)) for k in ("sl_qty", "tp_qty") if k in rec)
    return "blave" if sent or as_recorded else "changed"


def own_stop_ids(env, symbol, side):
    return [o["order_id"] for o in get_open_algo_orders(env, symbol) if _owner(o) == "blave"]


def own_stops_standing(env, symbol, side):
    """Is a TP/SL Blave placed still open on this symbol (venue_traits: stop_ids)? It belongs to a position, not to a side."""
    return bool(own_stop_ids(env, symbol, side))


def _position_tpsl(env, vsym, position_id):
    return [o for o in get_open_algo_orders(env, vsym) if o["position_id"] == position_id]


def _refused(e):
    """True when the failed TP/SL POST certainly changed nothing: our own gate, a request that never
    left, or an answer that says no. A lost answer, 408 / 5xx, a reply without a code, 10001, 10009
    and code 1 ("a system error occurred", P6) say nothing either way."""
    if isinstance(e, (guard.Halted, guard.TurnMoneyBusy)):
        return True
    if isinstance(e, BitunixError):
        if e.code in SEND_UNKNOWN_CODES or e.code in (BUSY, "1"):
            return False
        if e.code is None or (e.http_status and e.code == str(e.http_status)):
            return bool(e.http_status) and 400 <= e.http_status < 500 and e.http_status != 408
        return True
    return _never_sent(e)


def place_protective_orders(env, symbol, direction, sl_price=None, tp_price=None, verify=True,
                            _after_entry=False):
    """Stop-loss / take-profit for an EXISTING leg: the one position TP/SL on its positionId, both
    triggers on the mark price. It closes the whole position of the moment it fires (P7), so it is
    never re-placed for a size change. Called again it changes the prices IN PLACE — nothing is
    cancelled, there is no gap — and a price left None KEEPS the one standing (sent along: Bitunix
    clears what a POST does not carry). To drop one side, cancel_protective_orders first.
    Nothing is sent, ProtectionFailed, when the position carries a TP/SL that is not Blave's as it
    left it: one the user set, or Blave's whose price or quantity the user changed in the app (theirs
    from then on). Read back: the order there with both prices as sent (its quantity is not compared).
    Returns {'sl'|'tp': {'algoId'}} (a kept side also has 'kept': True)."""
    vsym = venue_symbol(symbol)
    wanted = {k: p for k, p in (("sl", sl_price), ("tp", tp_price)) if p is not None}
    if not wanted:
        return {}
    standing = {}  # what is on the position, once known: the message says whether a stop stands
    try:
        with _tpsl_lock():
            return _place_locked(env, symbol, vsym, direction, wanted, verify, standing)
    except ProtectionFailed:
        raise
    except guard.Halted as e:
        text = guard.protection_halted_text(symbol, direction, list(wanted), {}, _after_entry)
        raise ProtectionFailed(f"{text}{_stands(standing)} {e}") from e
    except Exception as e:
        raise ProtectionFailed(f"{symbol} {direction}: its TP/SL was not placed or changed ({e})"
                               f"{_stands(standing) or ' — the position may be NAKED'}") from e


def _stands(standing):
    if not standing:
        return ""
    return (f" — the TP/SL already on the position still stands (SL {standing.get('sl')}, TP {standing.get('tp')}; "
            f"{'the user’s, or Blave’s with its record lost' if standing.get('user') else 'Blave’s, unchanged'})")


def _place_locked(env, symbol, vsym, direction, wanted, verify, standing):
    _mode(env)
    pid, _held_now = _leg(env, vsym, direction)
    if not pid:
        raise BitunixError(f"bitunix {vsym}: no {direction} position to protect")
    rows, rec = _position_tpsl(env, vsym, pid), _record(pid)
    ours = rows[0] if len(rows) == 1 and _owner(rows[0], rec) == "blave" else None
    if rows:
        standing.update({"sl": rows[0]["sl_price"], "tp": rows[0]["tp_price"], "user": ours is None})
    if rows and ours is None:
        what = ("Blave’s TP/SL was changed in the Bitunix app" if any(_owner(o, rec) == "changed" for o in rows)
                else "a TP/SL not placed by Blave is on this position")
        raise BitunixError(f"{what}: {[o['order_id'] for o in rows]} — it is the user’s, or Blave’s own whose "
                           f"record was lost; either way Blave does not touch it. Nothing was sent. To let Blave "
                           f"manage it again the user removes it in the app")
    closing_buy = direction == "short"
    send = {k: format_price(env, vsym, p, closing_buy) for k, p in wanted.items()}
    kept = {k: format_price(env, vsym, ours[f"{k}_price"], closing_buy) for k in ("sl", "tp")
            if ours and k not in wanted and ours[f"{k}_price"]}
    send.update(kept)
    base = ({"id": ours["order_id"], "sl": ours["sl_price"], "tp": ours["tp_price"],
             "sl_qty": ours["sl_qty"], "tp_qty": ours["tp_qty"]} if ours else {})
    before = base or None  # what the record goes back to after a refusal
    _write_record(pid, {**base, "sent": send})
    try:
        oid = _post_tpsl(env, vsym, pid, send)
    except Exception as e:
        if _refused(e):
            _write_record(pid, before)
            raise
        oid = _settle_unknown(env, vsym, pid, ours, send, e)
    if ours is None and oid is None:
        # an empty position answered "rewritten": one was set there between the read and the POST
        _write_record(pid, None)
        guard.audit("bitunix_tpsl_overwrote", symbol=vsym, positionId=pid, sent=send)
        standing.update({**send, "user": True})
        raise BitunixError(f"another TP/SL appeared on the position just before this one was sent, and Bitunix "
                           f"rewrote that one to SL {send.get('sl')} TP {send.get('tp')} — tell the user, its "
                           f"earlier prices are not known; Blave does not manage it")
    if ours and oid and oid != ours["order_id"]:
        # ours was removed between the read and the POST, so the POST made a new one: whoever removed
        # it wanted none — this one, and only this one, is taken back
        back = _cancel_tpsl(env, vsym, oid)
        standing.clear()
        if back["status"] == "cancel_accepted":
            _write_record(pid, {"id": oid, "sl": send.get("sl"), "tp": send.get("tp")})
            standing.update({**send, "user": False})
        else:
            _write_record(pid, None)
        raise BitunixError("Blave’s TP/SL was removed while its price was being changed — it is not put back")
    oid = oid or ours["order_id"]
    _write_record(pid, {"id": oid, "sl": send.get("sl"), "tp": send.get("tp")})
    standing.clear()
    try:
        rows = _position_tpsl(env, vsym, pid)
    except Exception as e:
        if not verify:
            rows = None
        else:
            raise ProtectionFailed(f"{symbol} {direction}: TP/SL {oid} was accepted but could not be read back "
                                   f"({e}) — check it stands") from e
    row = next((o for o in rows or [] if o["order_id"] == oid), None)
    if row and _prices_are(row, send):
        _write_record(pid, {"id": oid, "sl": row["sl_price"], "tp": row["tp_price"],
                            "sl_qty": row["sl_qty"], "tp_qty": row["tp_qty"]})
    elif verify:
        raise ProtectionFailed(
            f"{symbol} {direction}: TP/SL {oid} was accepted but is NOT in the pending TP/SL list — position may be "
            f"naked" if row is None else
            f"{symbol} {direction}: TP/SL {oid} reads SL {row['sl_price']} TP {row['tp_price']}, sent "
            f"SL {send.get('sl')} TP {send.get('tp')} — check it before relying on it")
    return {k: {"algoId": oid, **({"kept": True} if k in kept else {})} for k in send}


def _settle_unknown(env, vsym, pid, ours, send, error):
    """A TP/SL POST with no usable answer, judged by the list: its id when the prices sent are there
    (a fresh one: the only TP/SL on a position that had none). Else raises — the record keeps 'sent', so a
    late one is still known as Blave's."""
    rows = _position_tpsl(env, vsym, pid)
    if len(rows) == 1 and _prices_are(rows[0], send) and (ours is None or rows[0]["order_id"] == ours["order_id"]):
        return rows[0]["order_id"]
    raise error


def _post_tpsl(env, vsym, pid, prices):
    """POST the position TP/SL of `pid`, prices as sent. Its orderId, or None when Bitunix rewrote the
    one already there (orderId null). A success reply of any other shape raises."""
    body = {"symbol": vsym, "positionId": pid}
    for k, p in prices.items():
        body.update({f"{k}Price": p, f"{k}StopType": "MARK_PRICE"})
    res = _request("POST", "/api/v1/futures/tpsl/position/place_order", env, body)
    if not isinstance(res, dict) or "orderId" not in res:
        raise BitunixError(f"bitunix {vsym}: TP/SL reply has no orderId field ({str(res)[:160]})")
    return str(res["orderId"]) if res["orderId"] else None


def open_position(env, symbol, direction, qty, sl_price=None, tp_price=None, client_order_id=None):
    """Confirmed market entry, then its stop-loss / take-profit (two steps: a naked window of one
    round trip; ProtectionFailed if they don't verify)."""
    entry = place_market_order(env, symbol, direction, qty, client_order_id=client_order_id)
    if entry is False:
        return False
    protection = {}
    if sl_price is not None or tp_price is not None:
        protection = place_protective_orders(env, symbol, direction, sl_price=sl_price,
                                             tp_price=tp_price, _after_entry=True)
    return {"entry": entry, "protection": protection}


def sweep_orphan_stops(env, positions=None):
    """Every reconcile round (lib.venue_wiring): cancel Blave's TP/SL whose position is gone. A
    position TP/SL goes with its position (SYSTEM_CANCELED in its history, 2026-12-01); this is the
    net for one that does not. Only an order Blave placed, whose positionId is absent from a fresh
    positions read. Never raises. Returns the order ids swept."""
    try:
        _mode(env)
        stops = [o for o in get_open_algo_orders(env) if o["position_id"] and _owner(o) == "blave"]
        if not stops:
            return []
        # position_rows raises on a reply without data: an empty read never strips every TP/SL
        live = {str(p.get("positionId")) for p in acct.position_rows(env)}
    except Exception as e:
        logging.warning(f"bitunix: TP/SL sweep skipped ({e})")
        return []
    swept = []
    for o in stops:
        if o["position_id"] not in live:
            try:
                if _cancel_tpsl(env, o["symbol"], o["order_id"])["status"] in ("canceled", "order_not_found"):
                    swept.append(o["order_id"])
            except Exception as e:
                logging.warning(f"bitunix {o['symbol']}: orphan TP/SL {o['order_id']} not cancelled ({e})")
    for name in os.listdir(TPSL_DIR) if os.path.isdir(TPSL_DIR) else ():
        pid, path = name[:-5], os.path.join(TPSL_DIR, name)
        try:
            if name.endswith(".json") and pid not in live and time.time() - os.path.getmtime(path) > TPSL_RECORD_KEEP_S:
                os.remove(path)  # its position closed long ago
        except OSError:
            pass
    if swept:
        guard.audit("stops_cancelled_on_flat", order_ids=swept)
    return swept
