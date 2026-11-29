"""
Bitunix order execution — USDT-M perpetuals, one-way and hedge position modes.

Companion to lib/account_bitunix.py (credentials, signing, error table, the gate). NEVER
hand-write Bitunix order calls; import from here.

LAYERS SHIPPED HERE: the reconciler's four fixed names, get_mark_price, get_position_mode,
resolve_unknown_order (parked orders); the limit layer (place_limit_order / get_bbo /
get_order / cancel_order / get_open_orders); SL/TP as one position TP/SL order
(place_protective_orders / open_position / cancel_protective_orders, sweep_orphan_stops).
Not here: spot.

NOTHING HERE IS MEASURED YET: requests and replies come from Bitunix's OpenAPI docs
(read 2026-11-28), the official SDK (github.com/BitunixOfficial/open-api) and the open ccxt
pull request for Bitunix (#30602, its request / response fixtures). Orders are signed only
for the position modes in account_bitunix.VERIFIED_MODES (lib/venue_traits' bitunix row) —
empty today, so nothing is sent. tests/live_bitunix_verify.py is the real-account run.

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
- an order's `price` on a MARKET order is Bitunix's protection price (T1: mark × 1.01), never the
  fill price.
- best bid / ask come from the depth endpoint: the ticker carries mark and last only.
- stop-loss / take-profit = one position TP/SL order (tpsl/position/place_order) on the leg's
  positionId, triggered on MARK_PRICE. Its tpQty / slQty are FIXED at the position's size when
  placed: measured T12 (2026-11-29, one-way) — placed on 0.0001, the position grown to 0.0002, the
  order still read 0.0001 (the docs' "closes the position quantity at that time" is not what the
  list shows), so the added size has no stop. The modify endpoint (tpsl/position/modify_order)
  takes prices only, no quantity. So place_protective_orders cancels the position's existing TP/SL
  and places a new one sized to the position NOW, then reads it back and raises ProtectionFailed
  unless tpQty / slQty equal the held size. Measured both ways (2026-11-29, hedge): after an add
  the re-place read back 0.0002 = the position (T12); after a reduce-only close of half, the TP/SL
  still read 0.0002 on a 0.0001 position (T13) — it does not shrink either. So after ANY change of
  size, up or down, it must be called again. What Bitunix does when an oversized TP/SL fires is
  not measured — never wait for one to find out. Nothing in the reconciler re-places stops today
  (they are a strategy's own call, on every venue).
  Bitunix allows one per position: placing again replaces nothing, hence the cancel first.
- cancels answer successList / failureList; success "is not necessarily the success of the
  operation" (docs), so a cancel reads the order back before calling it gone.
"""

import logging
import re
import time
from decimal import ROUND_DOWN, ROUND_UP, Decimal

import requests
from urllib3.exceptions import NewConnectionError

from lib import guard

guard.mark_money_process()  # Stop in the chat never kills this process (lib/guard)

from lib import account_bitunix as acct  # noqa: E402
from lib.account_bitunix import BitunixError  # noqa: E402

try:
    from lib import reject_token
except ImportError:  # half-updated workspace (lib/reject_token.py not landed): orders work, messages go out untagged
    reject_token = acct.reject_token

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
    guard.check_account_hold("bitunix", intent, fields)
    if intent == "entry" and guard.entry_blocked():
        guard.audit("order_denied_halt", **fields)
        raise guard.Halted(
            f"state/HALT is set ({guard.halt_info()}) — entry order for "
            f"{fields.get('symbol')} refused before reaching the exchange. "
            f"Closes and cancels still work. Only the user may clear the halt "
            f"(guard.clear_halt)."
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
        params["clientId"] = _retry_cid(used_cids[0], attempt)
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


def _retry_cid(cid, attempt):
    """A fresh clientId for a resend (Bitunix fills a reused one again): the original's stem plus
    the attempt, kept under 32 characters and in the venue's alphabet."""
    stem = str(cid or _cid())[:28]
    return f"{stem}r{attempt + 1}"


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
        raise BitunixError(f"Bitunix 不開放 {vsym} 用 API 下單（isApiSupported false），請把策略換到別的"
                           f"交易所或別的商品", kind=reject_token.SYMBOL_UNAVAILABLE)
    status = str(row.get("symbolStatus") or "").upper()
    if status != "OPEN":
        raise BitunixError(f"bitunix {vsym}: symbolStatus {status or '?'} — not tradable now",
                           kind=reject_token.SYMBOL_UNAVAILABLE)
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
    executed = abs(acct._num(o.get("tradeQty")) or 0.0)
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
    success says nothing). 20007 = already gone (measured R9 2026-11-29): idempotent."""
    vsym = venue_symbol(symbol)
    try:
        _request("POST", "/api/v1/futures/tpsl/cancel_order", env, {"symbol": vsym, "orderId": str(order_id)})
    except BitunixError as e:
        if e.code in (NOT_FOUND, "30004"):
            return {"status": "order_not_found", "order_id": str(order_id)}
        raise
    still = {o["order_id"] for o in get_open_algo_orders(env, vsym)}
    return {"status": "cancel_accepted" if str(order_id) in still else "canceled", "order_id": str(order_id)}


def cancel_protective_orders(env, symbol):
    """Cancel every TP/SL order on the symbol. Returns the cancel results."""
    return [cancel_algo_order(env, symbol, o["order_id"]) for o in get_open_algo_orders(env, symbol)]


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
    """Cancel every TP/SL and LIMIT order on the symbol (close_symbol: only when the position is
    being closed too) — TP/SL first, so a stop cannot fire into a half-cancelled book. The cancel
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
    except OrderNotConfirmed as e:
        e.venue_symbol = vsym
        e.client_order_id = e.client_order_id or body["clientId"]
        raise
    oid = (placed or {}).get("orderId")
    if not oid:
        raise BitunixError(f"bitunix {vsym}: limit order reply has no orderId ({str(placed)[:160]})")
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

def place_protective_orders(env, symbol, direction, sl_price=None, tp_price=None, verify=True,
                            _after_entry=False):
    """Stop-loss / take-profit for an EXISTING leg: one position TP/SL order on its positionId,
    both triggers on the mark price, sized by Bitunix to the position as it is NOW (fixed after —
    measured T12). An existing TP/SL on the same position is cancelled first (one per position),
    so calling this again after the position grew or shrank re-sizes the protection — needed both
    ways: an add leaves the extra size unprotected (T12), a reduce leaves the stop bigger than the
    position (T13). Verified in
    the pending TP/SL list: the order present AND its tpQty / slQty equal to the held size;
    ProtectionFailed otherwise. Returns {'sl'|'tp': {'algoId'}}.
    On a one-way account the position is the netted one, so a TP/SL the user set on it by hand is
    replaced too."""
    vsym = venue_symbol(symbol)
    wanted = [k for k, p in (("sl", sl_price), ("tp", tp_price)) if p is not None]
    if not wanted:
        return {}
    placed = {}
    try:
        _mode(env)
        pid, held = _leg(env, vsym, direction)
        if not pid:
            raise BitunixError(f"bitunix {vsym}: no {direction} position to protect")
        for o in get_open_algo_orders(env, vsym):
            if o["position_id"] == pid:
                cancel_algo_order(env, vsym, o["order_id"])
        body = {"symbol": vsym, "positionId": pid}
        closing_buy = direction == "short"
        if sl_price is not None:
            body.update({"slPrice": format_price(env, vsym, sl_price, closing_buy), "slStopType": "MARK_PRICE"})
        if tp_price is not None:
            body.update({"tpPrice": format_price(env, vsym, tp_price, closing_buy), "tpStopType": "MARK_PRICE"})
        res = _request("POST", "/api/v1/futures/tpsl/position/place_order", env, body) or {}
        oid = res.get("orderId")
        if not oid:
            raise BitunixError(f"bitunix {vsym}: TP/SL reply has no orderId ({str(res)[:160]})")
        placed = {k: {"algoId": str(oid)} for k in wanted}
    except guard.Halted as e:
        raise ProtectionFailed(
            guard.protection_halted_text(symbol, direction, wanted, placed, _after_entry) + f" {e}") from e
    except Exception as e:
        raise ProtectionFailed(f"{symbol} {direction} position may be NAKED — placing its TP/SL failed: {e}") from e
    if verify:
        try:
            row = next((o for o in get_open_algo_orders(env, vsym) if o["order_id"] == str(oid)), None)
            _, held_now = _leg(env, vsym, direction)
        except Exception as e:
            raise ProtectionFailed(f"{symbol} {direction}: TP/SL {oid} placed but could not be read back ({e}) — "
                                   f"position may be naked") from e
        if row is None:
            raise ProtectionFailed(f"{symbol} {direction}: TP/SL {oid} accepted but NOT in the pending "
                                   f"TP/SL list — position may be naked")
        short_of = [f"{k} {row.get(k + '_qty')}" for k in wanted
                    if row.get(k + "_qty") is None or Decimal(str(row[k + "_qty"])) != held_now]
        if short_of:
            raise ProtectionFailed(f"{symbol} {direction}: TP/SL {oid} covers {', '.join(short_of)}, the position "
                                   f"holds {format(held_now.normalize(), 'f')} — part of it has no stop")
    return placed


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
    """Every reconcile round (lib.venue_wiring): cancel TP/SL orders whose position is gone. A
    position TP/SL should go with its position; this is the net for one that does not (not
    measured). Only an order whose positionId is absent from a fresh positions read is cancelled.
    Never raises. Returns the order ids swept."""
    try:
        _mode(env)
        stops = get_open_algo_orders(env)
        if not stops:
            return []
        # position_rows raises on a reply without data: an empty read never strips every TP/SL
        live = {str(p.get("positionId")) for p in acct.position_rows(env)}
    except Exception as e:
        logging.warning(f"bitunix: TP/SL sweep skipped ({e})")
        return []
    swept = []
    for o in stops:
        if o["position_id"] and o["position_id"] not in live:
            try:
                if cancel_algo_order(env, o["symbol"], o["order_id"])["status"] in ("canceled", "order_not_found"):
                    swept.append(o["order_id"])
            except Exception as e:
                logging.warning(f"bitunix {o['symbol']}: orphan TP/SL {o['order_id']} not cancelled ({e})")
    if swept:
        guard.audit("stops_cancelled_on_flat", order_ids=swept)
    return swept
