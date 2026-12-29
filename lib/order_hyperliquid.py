"""
Hyperliquid order execution — main-dex USDC perpetuals, one-way only (spec hyperliquid-trading v13 §4, §5.1, §6.3).

Companion to lib/account_hyperliquid.py (reads, account mode, the verified-modes gate) and lib/hl_sign.py (the
L1 signature; the only place the API wallet key is read). This lib never reads a key: it signs through
hl_sign.sign_action and keys its nonce lock and parked-order checks on hl_sign.signer_address. NEVER hand-write
Hyperliquid order calls; import from here.

LAYERS SHIPPED HERE: the reconciler's four fixed names, get_mark_price, get_position_mode (always one-way),
resolve_unknown_order (parked orders); the limit layer (place_limit_order / get_bbo / get_order / cancel_order /
get_open_orders); 限價追價 is switched off by CHASE_OFF below. Not here yet: stop-loss / take-profit (place_protective_orders and the rest wait on T9). The pre-entry
price comparison with Binance (spec §4.2) is lib.venue_wiring.instrument_gate's (venue_traits binance_price_band).

Broker attribution: the builder code (spec §6) — {"b": BUILDER_ADDRESS, "f": BUILDER_FEE_TENTHS_BP} on an order
action with no trigger order, while the main address has approved at least that fee (maxBuilderFee, cached
BUILDER_CACHE_S per main address; read fresh under HALT). No address for a network = never carried.

Facts (measured on testnet T-pre 2026-12-19 unless marked):
- POST /exchange {"action", "nonce", "signature", "expiresAfter"}; every action here carries expiresAfter
  (estimated Hyperliquid time + EXPIRES_MS). The outer reply is {"status": "ok" | "err", "response"}: "err"
  refuses the whole action (HTTP 200, response a string); on "ok" each order's own result is
  response.data.statuses[i] = {"filled": {totalSz, avgPx, oid, cloid}} | {"resting": {oid, cloid}} | {"error": s}
  — a refused order can sit inside an "ok". Builder not approved is a statuses error.
- No market order type: a market order is an IOC limit at the mid ± MARKET_SLIPPAGE (the SDK's 5%). An IOC that
  matched nothing is refused.
- Prices: at most 5 significant figures and 6 − szDecimals decimals, an integer always valid; sizes floored to
  szDecimals. Minimum order value $10, a limit's at its limit price.
- cloid ("0x" + 32 hex) is neither unique nor a duplicate guard: the same cloid is taken again while the first
  rests, after it filled, after it was cancelled; lookup and cancel by cloid reach the NEWEST one only. So nothing
  here rests on a cloid: an order known by oid is queried and cancelled by oid, and a resend always gets a new one.
  Blave's rc + 18 digits id maps one to one to a cloid under CLOID_MARK (cloid_of / client_id_of).
- Nonces are kept per signer (the API wallet): the newest 100, each new one above the smallest and unused, inside
  (T − 2 days, T + 1 day). Once the API server has received a (signer, nonce) — even in an action it refused (too
  low, expired, builder) — the same nonce is answered "Invalid nonce: duplicate nonce <n>". So "duplicate" means
  "received", never "landed": it is never taken as a fill. A noop accepted under a nonce proves the order signed
  with that nonce never lands.
- expiresAfter is judged on BLOCK time. Time here is l2Book.time (a snapshot behind block time by ~1 s) carried
  forward on time.monotonic(): never the wall clock, which jumps.

A LOST ANSWER (spec §5.1): an order action whose reply never came back is judged in the same call by a noop under
the SAME nonce: accepted → it never landed, resent once (new nonce, new cloid, the account and restart gates
asked again, never entry_blocked); "duplicate" exactly → looked up by cloid once (found → that order; not found
→ OrderNotConfirmed: parked, never resent); anything else → OrderNotConfirmed. lib/portfolio parks it and the
reconciler's resolve_unknown_order settles it. Before each order is sent its nonce, expiresAfter, signer, size and
send time go into SENT_PATH (per account); a write that fails sends nothing.
"""

import hashlib
import json
import logging
import math
import os
import re
import time
import urllib.error
import urllib.request
from decimal import ROUND_DOWN, ROUND_UP, Decimal

from lib import guard

p = getattr(guard, "p", None) or (lambda path, account=None: path)

guard.mark_money_process()  # Stop in the chat never kills this process (lib/guard)

from lib import account_hyperliquid as acct  # noqa: E402
from lib import hl_sign  # noqa: E402

try:
    from lib import reject_token
except ImportError:  # half-updated workspace
    reject_token = None
try:
    from lib.winreplace import atomic_replace, load_json
except ImportError:  # half-updated workspace
    atomic_replace = os.replace

    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)

VENUE = "hyperliquid"
EXPIRES_MS = 60_000
NOOP_EXPIRES_MS = 20_000
ANCHOR_TTL_S = 600
# 限價追價 off, open to everyone or not: a chase on Hyperliquid goes out as a market order and the user is told
# (lib.execute.dispatch_order). One resting order polled each second spends about 5/3 of the 1200 a minute one IP gets
# (fake exchange, 20 s with a partial fill). Remove it only once those reads are cut and the chase ran on a real account.
CHASE_OFF = "limit chase is not open on Hyperliquid yet"
MARKET_SLIPPAGE = 0.05
MIN_NOTIONAL = 10.0
RULES_TTL_S = 3600
HTTP_TIMEOUT_S = 15
NONCE_LOCK_WAIT_S = 30
SENT_KEEP_MS = 2 * 86_400_000
# resolve_unknown_order (spec §5.1 step 3)
NOOP2_AFTER_MS = 10_000
NOOP2_GAP_MS = 30_000
RELEASE_AFTER_MS = 300_000
PARK_LOOKBACK_MS = 300_000
PARK_LOOKAHEAD_MS = 600_000
# builder code (spec §6.3): {is_mainnet: Blave's address}; None carries nothing. The api asks the user to approve the same
# address and rate (openclaw/hyperliquid_connect.py HL_FEE_*, compared by its tests/check_hl_network_lists.py)
BUILDER_ADDRESS = {True: "0xaF8995D86496D36835a68DF37a150F9628221188", False: "0xaF8995D86496D36835a68DF37a150F9628221188"}
BUILDER_FEE_TENTHS_BP = 20
BUILDER_CACHE_S = 600
BUILDER_HALT_CACHE_S = 60  # while paused: closes many positions in a row, each question costs 20 of 1,200 a minute
BUILDER_UNREAD_S = 60      # the approval could not be read: no fee for this long, nothing asked
FEE_READ_TIMEOUT_S = 3     # the fee is never worth holding a close up
BUILDER_PAUSE_AFTER = 3
BUILDER_PAUSE_S = 3600
CLOID_MARK = "626c6176655f6964"  # "blave_id": the first 8 bytes of every cloid made from an rc id

DUPLICATE_NONCE = "Invalid nonce: duplicate nonce "
NONCE_TOO_LOW = "Invalid nonce: nonce too low"
NONCE_TOO_HIGH = "Invalid nonce: nonce too high"
EXPIRED = "Action already expired"
# in lower case. "Builder fee has not been approved." (T-pre ⑤) is the one measured; whatever else is refused over the
# builder must not hold an order back either, so any refusal naming it counts
BUILDER_REFUSED = "builder"
# a close refused for one of these is refused without the builder too. "Invalid nonce" must stay: a nonce already used
# means this very order may have landed, and sending it again would trade twice
NOT_THE_FEE = ("Order must have minimum value", "Order could not immediately match", "Reduce only order would",
               "Post only order would have immediately matched", "Action already expired", "Invalid nonce", "User or API Wallet",
               "Too many cumulative requests")
WALLET_NOT_EXIST = re.compile(r"User or API Wallet \S+ does not exist")
ORDER_GONE = "Order was never placed, already canceled, or filled."
MIN_VALUE = "Order must have minimum value of $10."
POST_ONLY_CROSS = "Post only order would have immediately matched"  # ", bbo was <bid>@<ask>. asset=<n>" (testnet 12-21)

SENT_PATH = p("state/hyperliquid_sent.json")
SENT_LOCK = p("state/hyperliquid_sent.lock")
NONCE_LOCK = "state/hyperliquid_nonce.{}.lock"  # one per machine, keyed by signer — never per account (spec §4.5)

_OPEN = {"open", "triggered"}
_FILLED = {"filled"}
_CID_HEX = re.compile(r"0x[0-9a-f]{32}")


class HyperliquidOrderError(Exception):
    """A refusal or a failure with Hyperliquid's own words. retry True = nothing was sent, try next round. rate_limited:
    a lookup before the send was answered 429 (manager/flatten waits and tries again); never set for the send itself —
    what a 429 there means is not measured (spec §15 P7), it stays an order with no usable answer."""

    def __init__(self, msg, kind=None, retry=False, rate_limited=False):
        super().__init__(reject_token.tag(kind, msg) if (kind and reject_token) else msg)
        self.kind, self.retry, self.rate_limited = kind, retry, rate_limited


try:
    from lib.unconfirmed import OrderOutcomeUnknown as _OutcomeUnknown
except ImportError:  # half-updated workspace: not parkable
    class _OutcomeUnknown(Exception):
        def __init__(self, msg, venue=None, venue_symbol=None, order_id=None, client_order_id=None):
            super().__init__(msg)
            self.venue, self.venue_symbol, self.order_id = venue, venue_symbol, order_id
            self.client_order_id = client_order_id

        def parkable(self):
            return False


class OrderNotConfirmed(_OutcomeUnknown):
    """An order Hyperliquid may have taken whose outcome is not known: the answer was lost and the noop under its
    nonce did not prove it never landed, or the order could not be found yet. It MAY have filled — query it, never
    resubmit. Carries venue / venue_symbol (canonical) / client_order_id (the id actually sent) so lib/portfolio
    can park it."""


class _Lost(Exception):
    """An order action sent with no usable answer."""

    def __init__(self, nonce, expires_after, cause):
        super().__init__(str(cause)[:200])
        self.nonce, self.expires_after = nonce, expires_after


# ── network ────────────────────────────────────────────────────────────────────────────────────────────────────

def is_mainnet():
    """The one network switch (spec §26.2 a): hl_sign.IS_MAINNET, read at call time."""
    return hl_sign.IS_MAINNET


def _base():
    return hl_sign.MAINNET_API_URL if is_mainnet() else hl_sign.TESTNET_API_URL


def _post(path, payload, timeout=HTTP_TIMEOUT_S):
    """POST JSON to <network>/<path>; the decoded reply. Any failure raises (urllib / ValueError)."""
    req = urllib.request.Request(_base() + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _info(payload, timeout=None):
    try:
        hl_sign.check_network(is_mainnet())  # keys made on the other network: nothing asked (spec §26.2 a)
    except hl_sign.HlSignUnverified as e:
        raise HyperliquidOrderError(f"Hyperliquid {payload.get('type')} not asked ({e})", retry=True) from None
    try:
        return _post("/info", payload, timeout or HTTP_TIMEOUT_S)
    except Exception as e:
        raise HyperliquidOrderError(f"Hyperliquid {payload.get('type')} lookup failed ({type(e).__name__})",
                                    retry=True, rate_limited=getattr(e, "code", None) == 429) from None


def _main(env):
    return acct._address(env)


# ── symbols, rules, prices ─────────────────────────────────────────────────────────────────────────────────────

_meta_cache = {}


def _universe():
    hit = _meta_cache.get(is_mainnet())
    if hit and time.monotonic() - hit[0] < RULES_TTL_S:
        return hit[1]
    meta = _info({"type": "meta"})
    rows = meta.get("universe") if isinstance(meta, dict) else None
    if not isinstance(rows, list):
        raise HyperliquidOrderError("Hyperliquid meta reply could not be read")
    out = {r["name"]: (i, r) for i, r in enumerate(rows) if isinstance(r, dict) and isinstance(r.get("name"), str)}
    _meta_cache[is_mainnet()] = (time.monotonic(), out)
    return out


def venue_symbol(symbol):
    """Canonical BASEUSDT → Hyperliquid's coin: BTCUSDT → BTC, 1000PEPEUSDT → kPEPE (spec §4.2)."""
    s = str(symbol or "").upper().replace("-", "").replace("_", "").replace("/", "")
    if not s.endswith("USDT") or len(s) <= 4:
        raise HyperliquidOrderError(f"cannot derive a Hyperliquid perpetual from {symbol!r}",
                                    kind=getattr(reject_token, "SYMBOL_UNAVAILABLE", None))
    base = s[:-4]
    return "k" + base[4:] if base.startswith("1000") and len(base) > 4 else base


def _asset(symbol):
    """(asset id, coin, szDecimals) of a listed, not delisted main-dex perpetual."""
    coin = venue_symbol(symbol)
    hit = _universe().get(coin)
    if hit is None or hit[1].get("isDelisted"):
        e = HyperliquidOrderError(f"Hyperliquid has no listed perpetual {coin} ({symbol})",
                                  kind=getattr(reject_token, "SYMBOL_UNAVAILABLE", None))
        if hit is not None:
            e.wont_clear = "symbol"   # lib/portfolio._wont_clear: isDelisted, Hyperliquid's own word
        raise e
    i, row = hit
    try:
        return i, coin, int(row["szDecimals"])
    except (KeyError, TypeError, ValueError):
        raise HyperliquidOrderError(f"Hyperliquid {coin}: szDecimals unreadable ({str(row)[:120]})") from None


def get_contract_rules(env, symbol):
    """{'step','min_qty','min_notional','contract_value'}: qty is base coin, floored to szDecimals; the minimum is
    an order value of $10 (min_qty = one step)."""
    _, _, szd = _asset(symbol)
    step = format(Decimal(1).scaleb(-szd), "f")
    return {"step": step, "min_qty": float(step), "min_notional": MIN_NOTIONAL, "contract_value": 1.0,
            "sz_decimals": szd}


def _floor(qty, szd):
    step = Decimal(1).scaleb(-szd)
    return (Decimal(str(abs(float(qty)))) / step).to_integral_value(rounding=ROUND_DOWN) * step


def format_price(price, szd, up):
    """A valid Hyperliquid price: 5 significant figures, at most 6 − szDecimals decimals (an integer is always
    valid). up=True rounds up, else down."""
    d = Decimal(str(price))
    if d <= 0:
        raise ValueError(f"price {price} is not positive")
    decimals = max(0, min(6 - szd, 4 - d.adjusted()))
    q = Decimal(1).scaleb(-decimals)
    out = d.quantize(q, rounding=ROUND_UP if up else ROUND_DOWN)
    return out.normalize() if out != out.to_integral_value() else out.to_integral_value()


def format_qty(env, symbol, qty, price=None):
    """BASE qty floored to szDecimals, as the order string. MIN-SIZE GATE ONLY. With `price`: below $10 of value
    raises ValueError tagged below_min_size. Without: only a qty that floors to 0 does — the callers' convention
    (manager/flatten, close_symbol, portfolio._venue_quantize): a close of the whole position is not held to $10, a close
    of part of it is (measured on testnet 2026-12-23), and only Hyperliquid knows which one an order is."""
    _, _, szd = _asset(symbol)
    q = _floor(qty, szd)
    if q <= 0 or (price and float(q) * float(price) < MIN_NOTIONAL):
        msg = f"{symbol} qty {qty} is below Hyperliquid's minimum order value ${MIN_NOTIONAL:g}"
        raise ValueError(reject_token.tag(reject_token.BELOW_MIN_SIZE, msg) if reject_token else msg)
    return format(q.normalize(), "f")


def _book(coin):
    book = _info({"type": "l2Book", "coin": coin})
    try:
        bid, ask = float(book["levels"][0][0]["px"]), float(book["levels"][1][0]["px"])
        t = int(book["time"])
    except (KeyError, IndexError, TypeError, ValueError):
        raise HyperliquidOrderError(f"Hyperliquid {coin}: l2Book has no usable top of book ({str(book)[:120]})",
                                    retry=True) from None
    if bid <= 0 or ask <= 0 or bid >= ask:
        raise HyperliquidOrderError(f"Hyperliquid {coin}: book top crossed or empty (bid {bid}, ask {ask})", retry=True)
    _set_anchor(t)
    return bid, ask


def get_bbo(env, symbol):
    """Top of the real book {'bid', 'ask'} off l2Book."""
    bid, ask = _book(venue_symbol(symbol))
    return {"bid": bid, "ask": ask}


def get_mark_price(env, symbol):
    """markPx of the coin off metaAndAssetCtxs."""
    i, coin, _ = _asset(symbol)
    rows = _info({"type": "metaAndAssetCtxs"})
    try:
        px = float(rows[1][i]["markPx"])
    except (IndexError, KeyError, TypeError, ValueError):
        raise HyperliquidOrderError(f"Hyperliquid {coin}: no mark price") from None
    if px <= 0:
        raise HyperliquidOrderError(f"Hyperliquid {coin}: no mark price")
    return px


def get_position_mode(env):
    """Hyperliquid perps are one net position per coin."""
    return "oneway"


def _held(env, coin):
    """Signed position size of `coin` (szi), 0 when flat."""
    for row in acct._state(env)["assetPositions"]:
        pos = row.get("position") if isinstance(row, dict) else None
        if isinstance(pos, dict) and pos.get("coin") == coin:
            return Decimal(str(pos.get("szi") or 0))
    return Decimal(0)


# ── Hyperliquid time (spec §4.5) ───────────────────────────────────────────────────────────────────────────────

_anchor = None  # (Hyperliquid ms, time.monotonic())


def _set_anchor(hl_ms):
    global _anchor
    _anchor = (int(hl_ms), time.monotonic())


def hl_now(coin="BTC", refresh=False):
    """Estimated Hyperliquid time (ms): the last l2Book.time carried forward on time.monotonic(). Read again after
    ANCHOR_TTL_S, or on refresh. No reading → HyperliquidOrderError(retry): nothing is sent."""
    if refresh or _anchor is None or time.monotonic() - _anchor[1] > ANCHOR_TTL_S:
        _book(coin)
    return _anchor[0] + int((time.monotonic() - _anchor[1]) * 1000)


# ── cloid ⇄ client order id ────────────────────────────────────────────────────────────────────────────────────

def cloid_of(client_order_id):
    """Blave's rc + 18 digits → 0x + CLOID_MARK + the number in 16 hex digits; a cloid already ("0x" + 32 hex) as
    is; any other id → 0x + the first 16 bytes of its SHA-256 (one way)."""
    cid = str(client_order_id)
    if guard.OWN_CID_RE.fullmatch(cid):
        return "0x" + CLOID_MARK + f"{int(cid[2:]):016x}"
    if _CID_HEX.fullmatch(cid.lower()):
        return cid.lower()
    return "0x" + hashlib.sha256(cid.encode()).hexdigest()[:32]


def client_id_of(cloid):
    """The reverse of cloid_of for Blave's own: rc + 18 digits; any other cloid as read; None → ""."""
    c = str(cloid or "").lower()
    if len(c) == 34 and c[2:18] == CLOID_MARK:
        n = int(c[18:], 16)
        if n < 10 ** 18:
            return "rc%018d" % n
    return c


def _new_cid():
    from lib.venue_wiring import _cid  # Blave's one rc id maker (spec §5.1); imported late, venue_wiring is heavy
    return _cid()


def _retry_cid(cid, used=()):
    """A fresh id for a resend (a cloid is no duplicate guard): Blave's own gets another rc id; a caller's own gets
    its stem plus r<n>."""
    if not cid or guard.OWN_CID_RE.fullmatch(str(cid)):
        fresh = _new_cid()
        while fresh in used or fresh == cid:
            time.sleep(0.000001)
            fresh = _new_cid()
        return fresh
    return f"{str(cid)[:28]}r{len(used) + 1}"


# ── nonce lock (machine-wide, keyed by the signer) ─────────────────────────────────────────────────────────────

def nonce_lock_path(signer):
    return NONCE_LOCK.format(signer)


def _next_nonce(signer, coin):
    """max(Hyperliquid time, last + 1) under the signer's file lock; the last one is stored in the same file. Every
    process on this machine signing with that API wallet takes the same lock, whatever its BLAVE_ACCOUNT."""
    if not re.fullmatch(r"0x[0-9a-f]{40}", signer or ""):
        raise HyperliquidOrderError("Hyperliquid signer address unreadable; not sent", retry=True)
    now = hl_now(coin)
    os.makedirs(os.path.dirname(nonce_lock_path(signer)), exist_ok=True)
    with open(nonce_lock_path(signer), "a+") as fh:
        deadline = time.monotonic() + NONCE_LOCK_WAIT_S
        while not guard._try_lock(fh.fileno()):
            if time.monotonic() >= deadline:
                raise HyperliquidOrderError("another process held the Hyperliquid nonce lock too long; not sent",
                                            retry=True)
            time.sleep(0.02)
        fh.seek(0)
        try:
            last = int(fh.read().strip() or 0)
        except ValueError:
            last = 0
        nonce = max(now, last + 1)
        fh.seek(0)
        fh.truncate()
        fh.write(str(nonce))
        fh.flush()
        os.fsync(fh.fileno())
    return nonce


# ── the sent file (per account) ────────────────────────────────────────────────────────────────────────────────

def _sent_load():
    try:
        doc = load_json(SENT_PATH)
    except FileNotFoundError:
        return {}
    return doc if isinstance(doc, dict) else {}


def _sent_update(fn):
    """Apply fn(doc) under the file's lock and write it back atomically. Raises when it cannot be written."""
    os.makedirs(os.path.dirname(SENT_PATH) or ".", exist_ok=True)
    with open(SENT_LOCK, "a+") as fh:
        deadline = time.monotonic() + NONCE_LOCK_WAIT_S
        while not guard._try_lock(fh.fileno()):
            if time.monotonic() >= deadline:
                raise TimeoutError("hyperliquid_sent lock busy")
            time.sleep(0.02)
        doc = _sent_load()
        fn(doc)
        tmp = f"{SENT_PATH}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(doc, f)
        atomic_replace(tmp, SENT_PATH)


def _sent_write(cloid, row):
    def put(doc):
        for k in [k for k, v in doc.items() if not isinstance(v, dict)
                  or row["sent_hl"] - int(v.get("sent_hl") or 0) > SENT_KEEP_MS]:
            doc.pop(k, None)
        doc[cloid] = row
    try:
        _sent_update(put)
    except Exception as e:
        raise HyperliquidOrderError(f"Hyperliquid: the sent record could not be written ({type(e).__name__}); "
                                    f"not sent", retry=True) from None


def _sent_drop(cloid):
    try:
        _sent_update(lambda doc: doc.pop(cloid, None))
    except Exception as e:
        logging.warning(f"hyperliquid: sent record {cloid} not removed ({e})")


def _sent_patch(cloid, **fields):
    _sent_update(lambda doc: doc[cloid].update(fields) if isinstance(doc.get(cloid), dict) else None)


# ── gates and HALT ─────────────────────────────────────────────────────────────────────────────────────────────

def _intent(action):
    t = action.get("type")
    if t == "order":
        orders = action.get("orders") or []
        if any("trigger" in (o.get("t") or {}) for o in orders):
            return "protective"
        return "reduce" if orders and all(o.get("r") is True for o in orders) else "entry"
    if t in ("cancel", "cancelByCloid", "noop"):
        return "cancel"
    if t == "updateLeverage":
        return "leverage"
    raise HyperliquidOrderError(f"hyperliquid: action {str(t)[:30]!r} is not built by this lib")


def _account_gates(env, intent, fields):
    guard.check_restart_stop(intent, fields)
    guard.check_account("hyperliquid", env, intent, fields)


def _key_owner(env):
    """The account whose key this is when this process was started for none on a machine with several (an agent
    script holding a2's key), else None: this process's own account is the one."""
    try:
        from lib import accounts
        if accounts.current() is None and accounts.multi_account():
            owners = accounts.key_owners(VENUE, env or {})
            return next(iter(owners)) if len(owners) == 1 else None
    except Exception:
        return None
    return None


def _halt_name(owner):
    """"Hyperliquid (<account id>)", as runtime/account_reader writes it: the pages read the id out of the reason. The
    id is left out when several accounts are here and none can be told (`owner` = _key_owner's)."""
    try:
        from lib import accounts
        mine = accounts.current()
        acct_id = (mine if mine and mine.split("__")[0] == VENUE else None) or owner or (
            None if accounts.multi_account() else VENUE)
    except Exception:
        acct_id = owner
    return f"Hyperliquid ({acct_id})" if acct_id else "Hyperliquid"


def _halt_refused(e, env=None):
    """HlKeyRefused: this key may not sign for this account — pause THAT account the way runtime/account_reader does
    (source portfolio, the tag at the end), so lib/halt_release words it. A key-shape refusal (no tag) carries
    [hl_key_plain]: the remedy is the same, Reconnect in Settings. A pause already on is left as it is."""
    tag = getattr(e, "tag", None) or hl_sign.KEY_PLAIN_TAG
    text = str(e).rstrip()
    text = text[:-len(tag)].rstrip() if text.endswith(tag) else text
    owner = _key_owner(env)
    who = _halt_name(owner)
    reason = f"{who}: {text}"[:299 - len(tag)] + f" {tag}"  # cut the words, never the tag halt_release reads
    saved, flag = os.environ.get("BLAVE_ACCOUNT"), getattr(guard, "_halt_flag", False)
    try:
        if owner:
            os.environ["BLAVE_ACCOUNT"] = owner
        if not os.path.exists(guard.halt_file()):
            guard.trip_halt(reason, "portfolio")
    except Exception as err:
        logging.error(f"hyperliquid: HALT not written ({err})")
    finally:
        if owner:
            guard._halt_flag = flag  # another account's pause: the file stops it, not this process's flag
            if saved is None:
                os.environ.pop("BLAVE_ACCOUNT", None)
            else:
                os.environ["BLAVE_ACCOUNT"] = saved


def _locked():
    """Read now: lib/venue_traits' empty row = nothing is signed, a noop or a cancel either — checked first, before
    anything that could pause the account."""
    if not acct.VERIFIED_MODES:
        raise HyperliquidOrderError("Hyperliquid is not verified for Blave yet (venue_traits verified_modes empty); "
                                    "nothing signed")
    if getattr(acct.venue_traits, "hand_keyed", lambda: False)():  # refused without a pause: these keys never traded
        raise HyperliquidOrderError("the Hyperliquid keys in .env were not made by Blave's connect box; nothing signed. "
                                    "Connect Hyperliquid there")


def _sign(env, action, nonce, expires_after):
    _locked()
    try:
        return hl_sign.sign_action(env, action, nonce, expires_after, is_mainnet())
    except hl_sign.HlKeyRefused as e:
        _halt_refused(e, env)
        raise
    except hl_sign.HlSignUnverified as e:  # HlKeyMissing / HlKeyNotHandedOver too: next round, fresh .env
        raise HyperliquidOrderError(f"Hyperliquid: not signed ({e}); retry next round", retry=True,
                                    rate_limited=getattr(e, "rate_limited", False)) from None


def _signer(env):
    """hl_sign.signer_address; a refused key shape pauses the account like any refusal (spec §26.2 a)."""
    try:
        return hl_sign.signer_address(env)
    except hl_sign.HlKeyRefused as e:
        _halt_refused(e, env)
        raise


def _post_action(env, action, nonce, expires_after):
    sig = _sign(env, action, nonce, expires_after)
    return {"action": action, "nonce": nonce, "signature": sig, "expiresAfter": expires_after}


def _wallet_check(env, reply):
    """/exchange's reply, as it came. A wallet that went after this process verified it (a pass lasts the process) shows
    only here: asked again, and the account paused when it is confirmed gone."""
    err = reply.get("response") if isinstance(reply, dict) and reply.get("status") == "err" else None
    if isinstance(err, str) and WALLET_NOT_EXIST.search(err):
        try:
            gone = hl_sign.wallet_gone(env, is_mainnet())
            if gone:
                _halt_refused(gone, env)
        except Exception as e:  # the order's own refusal must still reach the caller
            logging.error(f"hyperliquid: API wallet not re-checked ({type(e).__name__})")
    return reply


def _outer_err(reply):
    """The outer refusal string, or None when the action was taken."""
    if not isinstance(reply, dict) or reply.get("status") not in ("ok", "err"):
        raise ValueError(f"Hyperliquid exchange reply not understood ({str(reply)[:160]})")
    return str(reply.get("response")) if reply["status"] == "err" else None


def _statuses(reply):
    data = (reply.get("response") or {}).get("data") if isinstance(reply.get("response"), dict) else None
    st = data.get("statuses") if isinstance(data, dict) else None
    if not isinstance(st, list):
        raise HyperliquidOrderError(f"Hyperliquid exchange reply has no statuses ({str(reply)[:160]})")
    return st


# ── noop ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _noop(env, nonce, coin):
    """'accepted' | 'used' (exactly duplicate of THIS nonce) | 'low' | 'other' for a noop under `nonce`."""
    try:
        _account_gates(env, "cancel", {"intent": "cancel", "action": "noop", "nonce": nonce})
        body = _post_action(env, hl_sign.noop_action(), nonce, hl_now(coin) + NOOP_EXPIRES_MS)
        reply = _wallet_check(env, _post("/exchange", body))
        err = _outer_err(reply)
    except hl_sign.HlKeyRefused:
        raise
    except Exception as e:
        logging.info(f"hyperliquid: noop {nonce} unclear ({type(e).__name__}: {str(e)[:120]})")
        return "other"
    if err is None:
        return "accepted"
    if err == DUPLICATE_NONCE + str(nonce):
        return "used"
    if err.startswith(NONCE_TOO_LOW):
        return "low"
    return "other"


# ── orders ─────────────────────────────────────────────────────────────────────────────────────────────────────

_builder_cache = {}   # (main, network) → (monotonic, maxBuilderFee)
_builder_refusals = {}  # main → (count, paused_until monotonic)


def _builder_for(env, action_has_trigger, paused):
    addr = BUILDER_ADDRESS.get(is_mainnet())
    if action_has_trigger or not addr or not BUILDER_FEE_TENTHS_BP:
        return None
    main = _main(env)
    count, until = _builder_refusals.get(main, (0, 0.0))
    if until and time.monotonic() < until:
        return None
    key = (main, is_mainnet())
    hit = _builder_cache.get(key)
    age = time.monotonic() - hit[0] if hit else None
    if not hit or age >= (BUILDER_UNREAD_S if hit[1] is None else BUILDER_HALT_CACHE_S if paused else BUILDER_CACHE_S):
        try:
            val = int(_info({"type": "maxBuilderFee", "user": main, "builder": addr.lower()}, FEE_READ_TIMEOUT_S))
        except Exception:
            val = None
        _builder_cache[key] = hit = (time.monotonic(), val)
    if hit[1] is None:
        return None
    return {"b": addr.lower(), "f": BUILDER_FEE_TENTHS_BP} if hit[1] >= BUILDER_FEE_TENTHS_BP else None


def _over_builder(err, builder, closing):
    """`err` is Hyperliquid's own refusal of this order (the outer "err", or the one status it got): it did not trade, so
    the resend without the builder is safe. An answer that is lost or unreadable never gets here. A close goes out again
    whatever the words are, unless they are a reason of their own: nobody has seen all of Hyperliquid's words for it."""
    if not builder or not isinstance(err, str):
        return False
    return BUILDER_REFUSED in err.lower() or closing and not err.startswith(NOT_THE_FEE)


def _builder_refused(env):
    main = _main(env)
    _builder_cache.pop((main, is_mainnet()), None)
    count = _builder_refusals.get(main, (0, 0.0))[0] + 1
    if count >= BUILDER_PAUSE_AFTER:
        _builder_refusals[main] = (0, time.monotonic() + BUILDER_PAUSE_S)
        guard.audit("hl_builder_paused", account=os.environ.get("BLAVE_ACCOUNT") or VENUE, main=main)
    else:
        _builder_refusals[main] = (count, 0.0)


def _builder_ok(env):
    _builder_refusals.pop(_main(env), None)


def _wire(o, cloid):
    return hl_sign.order_request_to_order_wire(
        {"is_buy": o["is_buy"], "limit_px": float(o["px"]), "sz": float(o["sz"]), "reduce_only": o["reduce_only"],
         "order_type": o["order_type"], "cloid": hl_sign.Cloid.from_str(cloid)}, o["asset"])


def _submit(env, symbol, o, cid, reprice=None, restore=False):
    """Send ONE order through the gates and the transport. o = {asset, coin, is_buy, px, sz, reduce_only,
    order_type}. Returns (status dict, cid actually sent): {"filled": {...}} or {"resting": {...}}. Raises
    HyperliquidOrderError on a refusal, OrderNotConfirmed when the outcome is not known. restore: a netted restore."""
    _locked()
    probe = {"type": "order", "orders": [_wire(o, cloid_of(cid))]}
    intent = _intent(probe)
    has_trigger = intent == "protective"
    fields = {"symbol": symbol, "coin": o["coin"], "side": "buy" if o["is_buy"] else "sell", "qty": str(o["sz"]),
              "price": str(o["px"]), "reduce_only": o["reduce_only"], "intent": intent}
    halted_at_gate = guard.halted()
    _account_gates(env, intent, fields)
    if intent == "entry" and guard.entry_blocked():
        guard.audit("order_denied_halt", **fields)
        raise guard.Halted(
            f"state/HALT is set ({guard.halt_info()}) — entry order for {symbol} refused before reaching the "
            f"exchange. Closes and cancels still work. Only the user resumes trading (啟動下單 on the 自動下單 "
            f"page); never clear the halt for them. The one exception is the user's own program: "
            f"python3 -m lib.halt_release (AGENTS.md › Kill Switch).")
    used_pass = intent == "entry" and halted_at_gate
    guard.audit("order_attempt", client_order_id=cid, **fields)
    signer = _signer(env)
    builder = _builder_for(env, has_trigger, paused=guard.halted())
    closing = intent == "reduce" or restore
    resent, builder_dropped, used, stale = 0, False, [cid], None

    def regate(why):
        try:
            _account_gates(env, intent, fields)
            if intent == "entry" and guard.halted() and not used_pass:
                raise guard.Halted(f"state/HALT is set ({guard.halt_info()}) — the resend of {symbol} is not sent")
        except guard.Halted:
            guard.audit("hl_resend_halted", reason=why, client_order_id=cid, **fields)
            _sent_drop(cloid_of(cid))  # proven not to land: nothing left to settle
            raise
        if intent == "entry" and not restore:
            try:
                check_entry(env)   # the mode can have changed since the first send
            except Exception as e:
                guard.audit("order_error", error=str(e)[:200], reason=why, client_order_id=cid, **fields)
                _sent_drop(cloid_of(cid))
                raise

    def resend(why):
        nonlocal cid, stale
        regate(why)
        stale = cloid_of(cid)  # its row goes once the resend's own row is written
        cid = _retry_cid(cid, used)
        used.append(cid)
        if reprice:
            try:
                o["px"] = reprice()
            except Exception:
                if why != "builder" or not closing:
                    raise   # else: the price of a moment ago, 5% through the mid, still closes it
        guard.audit("hl_resend", reason=why, client_order_id=cid, **fields)

    while True:
        cloid = cloid_of(cid)
        action = hl_sign.order_action([_wire(o, cloid)], builder)
        try:
            reply = _send_order(env, action, cloid, o, signer, replaces=stale)
            stale = None
        except _Lost as lost:
            stale = None
            verdict = _noop_verdict(env, lost, o["coin"])
            if verdict == "accepted":
                if resent:
                    _sent_drop(cloid)
                    guard.audit("hl_resend_exhausted", client_order_id=cid, **fields)
                    raise HyperliquidOrderError(
                        f"Hyperliquid {symbol}: the order and its one resend both got no answer, and noops proved "
                        f"neither landed — nothing was traded") from None
                resent += 1
                if closing:
                    builder = None   # an answer like HTTP 4xx may have been about it
                resend("noop_accepted")
                continue
            if verdict == "used":
                try:
                    found = _lookup_once(env, symbol, cloid)
                except HyperliquidOrderError as e:
                    _sent_drop(cloid)
                    guard.audit("order_error", error=str(e)[:200], client_order_id=cid, **fields)
                    raise
                if found is not None:
                    _sent_drop(cloid)
                    guard.audit("order_ok", client_order_id=cid, order_id=str(found.get("oid") or ""), **fields)
                    return found, cid
            reason = "noop_used_not_found" if verdict == "used" else "noop_unclear"
            guard.audit("order_unknown", reason=reason, error=str(lost), client_order_id=cid, **fields)
            raise OrderNotConfirmed(
                f"hyperliquid order {cid} sent, no answer ({lost}) and not proven unsent ({reason}) — it may have "
                f"filled or be resting; check the position and open orders, do not resubmit",
                venue=VENUE, venue_symbol=symbol, client_order_id=cid) from None
        err = _outer_err(reply)
        if err is not None:
            if _over_builder(err, builder, closing):
                builder, builder_dropped = None, True
                guard.audit("hl_builder_dropped", client_order_id=cid, **fields)
                resend("builder")
                continue
            if err == EXPIRED and not resent:
                hl_now(o["coin"], refresh=True)
                resent += 1
                resend("clock")
                continue
            _sent_drop(cloid)
            if err == EXPIRED:
                guard.audit("order_error", error=err, client_order_id=cid, **fields)
                raise HyperliquidOrderError(f"送單時間跟 Hyperliquid 對不上（{symbol}: {err} twice）")
            guard.audit("order_error", error=err, client_order_id=cid, **fields)
            raise HyperliquidOrderError(f"Hyperliquid refused {symbol} order {cid}: {err}")
        try:
            st = _statuses(reply)
        except HyperliquidOrderError:
            st = None
        s = st[0] if st and len(st) == 1 else None
        msg = s.get("error") if isinstance(s, dict) else None
        if not (isinstance(s, dict) and ("filled" in s or "resting" in s)) and not isinstance(msg, str):
            # taken ("ok") but not readable: it may have landed — parked, its sent row kept for resolve_unknown_order
            guard.audit("order_unknown", reason="statuses_unreadable", error=str(reply)[:200], client_order_id=cid,
                        **fields)
            raise OrderNotConfirmed(
                f"hyperliquid order {cid} was taken but its status could not be read ({str(st)[:120]}) — it may have "
                f"filled or be resting; check the position and open orders, do not resubmit",
                venue=VENUE, venue_symbol=symbol, client_order_id=cid)
        if "filled" in s or "resting" in s:
            _sent_drop(cloid)
            if builder:
                _builder_ok(env)
            elif builder_dropped:
                _builder_refused(env)   # taken without it, refused with it: it was the fee
            guard.audit("order_ok", client_order_id=cid,
                        order_id=str((s.get("filled") or s.get("resting") or {}).get("oid") or ""), **fields)
            return s, cid
        if _over_builder(msg, builder, closing):
            builder, builder_dropped = None, True
            guard.audit("hl_builder_dropped", client_order_id=cid, **fields)
            resend("builder")
            continue
        _sent_drop(cloid)
        guard.audit("order_error", error=str(msg or s)[:200], client_order_id=cid, **fields)
        if isinstance(msg, str) and msg.startswith(POST_ONLY_CROSS):
            return {"post_only_rejected": msg}, cid
        raise HyperliquidOrderError(f"Hyperliquid refused {symbol} order {cid}: {msg or s}",
                                    kind=getattr(reject_token, "BELOW_MIN_SIZE", None)
                                    if isinstance(msg, str) and msg.startswith(MIN_VALUE) else None)


def _send_order(env, action, cloid, o, signer, replaces=None):
    """Sign, record in the sent file (then drop the row it `replaces`: a resend's predecessor), POST. The reply dict,
    or _Lost when none usable came back."""
    nonce = _next_nonce(signer, o["coin"])
    sent_hl = hl_now(o["coin"])
    expires_after = sent_hl + EXPIRES_MS
    body = _post_action(env, action, nonce, expires_after)
    _sent_write(cloid, {"nonce": nonce, "expires_after": expires_after, "asset": o["asset"], "coin": o["coin"],
                        "signer": signer, "sent_hl": sent_hl, "sz": str(o["sz"])})
    if replaces:
        _sent_drop(replaces)
    try:
        reply = _wallet_check(env, _post("/exchange", body))
        _outer_err(reply)
    except Exception as e:
        raise _Lost(nonce, expires_after, e) from None
    return reply


def _noop_verdict(env, lost, coin):
    """The first noop, in the same call (spec §5.1 step 2). HlKeyRefused pauses the account and leaves it unclear."""
    try:
        return _noop(env, lost.nonce, coin)
    except hl_sign.HlKeyRefused as e:
        _halt_refused(e, env)
        return "other"


def _lookup_once(env, symbol, cloid):
    """After a duplicate noop: the order under its cloid, as a statuses entry ({"filled"} / {"resting"}), {"error"}
    for a refused one, or None (not found or not readable)."""
    try:
        o = _order_status(env, symbol, cloid=cloid)
    except Exception:
        return None
    if o is None:
        return None
    if o["status"] == "open":
        return {"resting": {"oid": o["order_id"], "cloid": cloid}}
    if o["executed_qty"] > 0:
        if not o["avg_price"]:
            return None
        return {"filled": {"totalSz": str(o["executed_qty"]), "avgPx": str(o["avg_price"]), "oid": o["order_id"],
                           "cloid": cloid}}
    raise HyperliquidOrderError(f"Hyperliquid {symbol} order {cloid} ended {o['raw_status']} with nothing filled")


FILLS_PAGE = 2000  # userFillsByTime's most rows per answer
FILLS_PAGES = 10


def _fills(env, start_ms, end_ms=None, timeout=None):
    """Fill rows from start_ms to end_ms (now when None), paged on time: one answer holds at most FILLS_PAGE rows.
    The next page starts AT the last row's time (rows of one millisecond can straddle the cut), each row kept once by
    its tid. More than FILLS_PAGES pages raises rather than return a cut list."""
    out, seen, start = [], set(), int(start_ms)
    for _ in range(FILLS_PAGES):
        q = {"type": "userFillsByTime", "user": _main(env), "startTime": start}
        if end_ms is not None:
            q["endTime"] = int(end_ms)
        rows = _info(q, timeout)
        if not isinstance(rows, list):
            raise HyperliquidOrderError("Hyperliquid userFillsByTime reply could not be read")
        rows = [r for r in rows if isinstance(r, dict)]
        for r in rows:
            key = r.get("tid") if r.get("tid") is not None else json.dumps(r, sort_keys=True)
            if key not in seen:
                seen.add(key)
                out.append(r)
        if len(rows) < FILLS_PAGE:
            return out
        start = max(int(r.get("time") or 0) for r in rows)
    raise HyperliquidOrderError("Hyperliquid userFillsByTime: too many fill rows in the window")


def _sum_fills(rows):
    qty = sum(abs(Decimal(str(r.get("sz") or 0))) for r in rows)
    if qty <= 0:
        return 0.0, 0.0, 0.0, 0.0
    px = sum(abs(Decimal(str(r.get("sz") or 0))) * Decimal(str(r.get("px") or 0)) for r in rows) / qty
    fee = sum(Decimal(str(r.get("fee") or 0)) for r in rows)
    bfee = sum(Decimal(str(r.get("builderFee") or 0)) for r in rows)
    return float(qty), float(px), float(fee), float(bfee)


def _order_fees(env, oid, around_ms, qty):
    """(commission, builder_fee) of an order that filled `qty`; commission holds the builder fee already (Hyperliquid's
    `fee`). (None, None) = not known: its fill rows cannot be read, or do not add up to `qty` yet. Never raises: the
    order has traded. A short timeout, and one read while paused: the next position waits for this one."""
    for i in range(1 if guard.halted() else 3):
        if i:
            time.sleep(0.5 * i)
        try:
            rows = [r for r in _fills(env, around_ms - PARK_LOOKBACK_MS, timeout=FEE_READ_TIMEOUT_S)
                    if str(r.get("oid")) == str(oid)]
            got, _, fee, bfee = _sum_fills(rows)
            if rows and got >= qty - 1e-9 and math.isfinite(fee) and math.isfinite(bfee):
                return abs(fee), abs(bfee)
        except Exception:
            continue
    return None, None


def _sized(env, coin, szd, direction, qty, reduce_only):
    """(size to send, True when it closes the whole position); (None, False) = nothing to send."""
    q, whole = _floor(qty, szd), False
    if reduce_only:
        held = _held(env, coin)
        leg = held if direction == "long" else -held
        if leg <= 0:
            return None, False
        q, whole = min(q, _floor(leg, szd)), q >= leg
    return (q, whole) if q > 0 else (None, False)


def _close_too_small(e, reduce_only):
    """A close Hyperliquid refused for being under $10: place_*_order answers False (as lib/order_binance's -4164)."""
    return reduce_only and e.kind is not None and e.kind == getattr(reject_token, "BELOW_MIN_SIZE", None)


def check_entry(env):
    """Raises when no entry can go out now. lib/execute asks before it starts a TWAP / chase / custom execution."""
    acct._require_mode(env)


def _mode_gate(env, reduce_only):
    """First of all, before anything is signed: an entry only in a mode Blave trades. A close goes out in any mode: no
    order carries one."""
    if reduce_only:
        _locked()
    else:
        check_entry(env)


def place_market_order(env, symbol, direction, qty, client_order_id=None, reduce_only=False):
    """Confirmed market order (an IOC at the mid ± MARKET_SLIPPAGE). qty is BASE coin; direction is the position's,
    with reduce_only the leg being closed (capped at its size). Below $10 of value (an entry, or a
    close of part of the position) or no leg to close → False. Returns {'avg_price','executed_qty','commission',
    'order_id','builder_fee'} as Hyperliquid reports them (commission holds the builder_fee already; both None = not
    known yet); an IOC that matched nothing raises."""
    restore = guard.arm_restore(symbol, direction, qty, reduce_only)  # HALT's one netted-restore pass
    if direction not in ("long", "short"):
        raise ValueError(f"direction must be 'long' or 'short', got {direction!r}")
    _mode_gate(env, reduce_only or restore is True)   # a netted restore is a close, the one that cannot be reduce-only
    asset, coin, szd = _asset(symbol)
    q, whole = _sized(env, coin, szd, direction, qty, reduce_only)
    if q is None:
        return False
    buy = (direction == "long") != bool(reduce_only)

    def price():
        bid, ask = _book(coin)
        mid = (bid + ask) / 2
        return format_price(mid * (1 + MARKET_SLIPPAGE) if buy else mid * (1 - MARKET_SLIPPAGE), szd, up=buy)

    px = price()
    mid_value = float(q) * float(px) / (1 + MARKET_SLIPPAGE if buy else 1 - MARKET_SLIPPAGE)
    if not reduce_only and mid_value < MIN_NOTIONAL:
        return False
    if reduce_only and not whole and max(mid_value, float(q) * float(px)) < MIN_NOTIONAL:
        return False  # Hyperliquid refuses it: not signed, not sent
    o = {"asset": asset, "coin": coin, "is_buy": buy, "px": px, "sz": q, "reduce_only": bool(reduce_only),
         "order_type": {"limit": {"tif": "Ioc"}}}
    cid = str(client_order_id) if client_order_id else _new_cid()
    sent_at = hl_now(coin)
    try:
        s, cid = _submit(env, symbol, o, cid, reprice=price, restore=restore is True)
    except HyperliquidOrderError as e:
        if _close_too_small(e, reduce_only):
            return False
        raise
    f = s.get("filled")
    if not f:
        raise HyperliquidOrderError(f"Hyperliquid {symbol} market order {cid} did not fill ({str(s)[:160]})")
    oid = str(f.get("oid") or "")
    try:
        filled, avg = float(f["totalSz"]), float(f["avgPx"])
        if not (0 < filled < float("inf") and 0 < avg < float("inf")):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        # it did fill, how much is not said: read as a refusal it is sent again
        raise OrderNotConfirmed(f"Hyperliquid {symbol} order {cid} filled without how much ({str(s)[:160]}) — check "
                                f"the position, do not resubmit", venue=VENUE, venue_symbol=symbol,
                                order_id=oid or None, client_order_id=cid) from None
    fee, bfee = _order_fees(env, oid, sent_at, filled)
    return {"avg_price": avg, "executed_qty": filled, "commission": fee,
            "order_id": oid, "builder_fee": bfee}


def close_position_partial(env, symbol, direction, qty, client_order_id=None):
    """Reduce the `direction` leg by a BASE qty, reduce-only."""
    return place_market_order(env, symbol, direction, qty, client_order_id=client_order_id, reduce_only=True)


def place_limit_order(env, symbol, direction, qty, price, client_order_id=None, reduce_only=False,
                      time_in_force="GTC", post_only=False):
    """Limit order, UNCONFIRMED (it may rest): {'order_id', 'client_order_id', 'status'}. post_only=True → Alo;
    one that would cross comes back {'status': 'post_only_rejected'}. Below $10 at the limit price (an entry, or
    a close of part of the position) or no leg to close → False."""
    if direction not in ("long", "short"):
        raise ValueError(f"direction must be 'long' or 'short', got {direction!r}")
    _mode_gate(env, reduce_only)
    asset, coin, szd = _asset(symbol)
    q, whole = _sized(env, coin, szd, direction, qty, reduce_only)
    if q is None:
        return False
    buy = (direction == "long") != bool(reduce_only)
    px = format_price(price, szd, up=not buy)  # a passive price never rounds into the book
    if not whole and float(q) * float(px) < MIN_NOTIONAL:
        return False
    tif = "Alo" if post_only else {"GTC": "Gtc", "IOC": "Ioc", "ALO": "Alo"}.get(str(time_in_force).upper())
    if not tif:
        raise ValueError(f"hyperliquid: time_in_force {time_in_force!r} is not GTC / IOC / ALO")
    o = {"asset": asset, "coin": coin, "is_buy": buy, "px": px, "sz": q, "reduce_only": bool(reduce_only),
         "order_type": {"limit": {"tif": tif}}}
    cid = str(client_order_id) if client_order_id else _new_cid()
    try:
        s, cid = _submit(env, symbol, o, cid)
    except OrderNotConfirmed as e:
        e.limit = True  # may rest: cancelled each round it reads unfinished (lib/portfolio.park_or_halt)
        raise
    except HyperliquidOrderError as e:
        if _close_too_small(e, reduce_only):
            return False
        raise
    if "post_only_rejected" in s:
        return {"order_id": "", "client_order_id": cid, "status": "post_only_rejected"}
    hit = s.get("resting") or s.get("filled") or {}
    return {"order_id": str(hit.get("oid") or ""), "client_order_id": cid, "status": "open"}


# ── reads of orders ────────────────────────────────────────────────────────────────────────────────────────────

def _family(raw):
    """'open' | 'filled' | 'rejected' | 'canceled' | None (a status this lib does not know: never guessed)."""
    if raw in _OPEN:
        return "open"
    if raw in _FILLED:
        return "filled"
    if raw.endswith("Rejected") or raw == "rejected":
        return "rejected"
    if raw.endswith("Canceled") or raw in ("canceled", "scheduledCancel"):
        return "canceled"
    return None


def _order_status(env, symbol, order_id=None, cloid=None, rows_short_ok=False):
    """Normalized order by oid (preferred) or cloid; None for unknownOid. An unknown status string raises, and so do
    fill rows that do not add up to what the order says it filled, unless rows_short_ok."""
    ref = int(order_id) if order_id else cloid
    if ref is None:
        raise ValueError("an order lookup needs order_id or client_order_id")
    reply = _info({"type": "orderStatus", "user": _main(env), "oid": ref})
    if isinstance(reply, dict) and reply.get("status") == "unknownOid":
        return None
    try:
        wrap = reply["order"]
        o, raw, status_ms = wrap["order"], str(wrap["status"]), wrap.get("statusTimestamp")
        orig, left = Decimal(str(o["origSz"])), Decimal(str(o["sz"]))
    except (KeyError, TypeError, ValueError):
        raise HyperliquidOrderError(f"Hyperliquid orderStatus reply could not be read ({str(reply)[:160]})") from None
    fam = _family(raw)
    if fam is None:
        raise HyperliquidOrderError(f"Hyperliquid order status {raw!r} is not one this lib knows")
    out_oid = str(o.get("oid") or "")
    fills = None
    executed = Decimal(0) if fam == "rejected" else orig - left
    if fam == "filled" and executed <= 0:
        raise HyperliquidOrderError(f"Hyperliquid order {out_oid}: filled, but none of it reads as filled — not settled yet")
    if fam in ("filled", "canceled") and executed > 0:
        # "filled" is also what an IOC that filled in part ends as, the rest still in sz (testnet). The filled part is
        # the order's own number; its fill rows only price it, and must add up to it
        start = int(o.get("timestamp") or 0) - PARK_LOOKBACK_MS
        end = int(status_ms) + 60_000 if isinstance(status_ms, int) else None
        fills = _sum_fills([r for r in _fills(env, start, end) if str(r.get("oid")) == out_oid])
        if abs(Decimal(str(fills[0])) - executed) > Decimal("1e-9") and not rows_short_ok:
            raise HyperliquidOrderError(f"Hyperliquid order {out_oid}: {raw} with {executed} filled, its fill rows "
                                        f"add up to {fills[0]} — not settled yet")
    out = {"order_id": str(o.get("oid") or ""), "client_order_id": client_id_of(o.get("cloid")), "raw_status": raw,
           "status": "open" if fam == "open" else ("filled" if executed > 0 else "canceled"),
           "executed_qty": float(executed), "orig_qty": float(orig), "avg_price": 0.0,
           "reduce_only": bool(o.get("reduceOnly")), "timestamp": o.get("timestamp")}
    if fills and fills[0] > 0:
        out["avg_price"] = fills[1]
    elif executed > 0:
        try:
            start = int(o.get("timestamp") or 0) - PARK_LOOKBACK_MS
            rows = [r for r in _fills(env, start) if str(r.get("oid")) == out["order_id"]]
            qty, px, _, _ = _sum_fills(rows)
            if qty > 0:
                out["avg_price"] = px
        except Exception:
            pass
    return out


def get_order(env, symbol, order_id=None, client_order_id=None):
    """One order, normalized: {'order_id','client_order_id','status' (open|filled|canceled),'raw_status',
    'avg_price','executed_qty','orig_qty'} in BASE coin. By oid when given (a cloid reaches only the newest order
    under it). Not found raises."""
    o = _order_status(env, symbol, order_id, cloid_of(client_order_id) if client_order_id and not order_id else None)
    if o is None:
        raise HyperliquidOrderError(f"Hyperliquid has no order {order_id or client_order_id} (unknownOid)")
    return o


def get_open_orders(env, symbol=None):
    """Open orders of the main address (frontendOpenOrders), triggers included. client_order_id is Blave's rc id
    when the cloid is Blave's; the orphan sweep cancels each by its oid."""
    rows = _info({"type": "frontendOpenOrders", "user": _main(env)})
    if not isinstance(rows, list):
        raise HyperliquidOrderError("Hyperliquid frontendOpenOrders reply could not be read")
    coin = venue_symbol(symbol) if symbol else None
    out = []
    for r in rows:
        if not isinstance(r, dict) or (coin and r.get("coin") != coin):
            continue
        out.append({"order_id": str(r.get("oid") or ""), "client_order_id": client_id_of(r.get("cloid")),
                    "symbol": acct.canonical_symbol(str(r.get("coin") or "")),
                    "side": "BUY" if r.get("side") == "B" else "SELL", "type": r.get("orderType"),
                    "price": float(r.get("limitPx") or 0), "reduce_only": bool(r.get("reduceOnly")),
                    "is_trigger": bool(r.get("isTrigger")), "trigger_px": r.get("triggerPx")})
    return out


def cancel_order(env, symbol, order_id=None, client_order_id=None):
    """Cancel one order — by oid when given, else by cloid (newest under it). 'canceled' / 'order_finished' read
    back; 'order_not_found' when Hyperliquid says it was never placed, already cancelled or filled; else
    'cancel_accepted'."""
    asset, coin, _ = _asset(symbol)
    if order_id:
        action = hl_sign.cancel_action([(asset, int(order_id))])
    elif client_order_id:
        action = hl_sign.cancel_by_cloid_action([(asset, cloid_of(client_order_id))])
    else:
        raise ValueError("cancel_order needs order_id or client_order_id")
    _locked()
    fields = {"symbol": symbol, "order_id": str(order_id or ""), "client_order_id": client_order_id or "",
              "intent": "cancel"}
    _account_gates(env, "cancel", fields)
    signer = _signer(env)
    body = _post_action(env, action, _next_nonce(signer, coin), hl_now(coin) + EXPIRES_MS)
    reply = _wallet_check(env, _post("/exchange", body))
    err = _outer_err(reply)
    if err is not None:
        raise HyperliquidOrderError(f"Hyperliquid refused the cancel of {order_id or client_order_id}: {err}")
    s = _statuses(reply)[0]
    if isinstance(s, dict) and isinstance(s.get("error"), str):
        if s["error"].startswith(ORDER_GONE):
            return {"status": "order_not_found", "order_id": order_id}
        raise HyperliquidOrderError(f"Hyperliquid cancel {order_id or client_order_id}: {s['error']}")
    try:
        o = get_order(env, symbol, order_id, client_order_id)
    except Exception:
        return {"status": "cancel_accepted", "order_id": order_id}
    status = ("cancel_accepted" if o["status"] == "open" else
              "order_finished" if o["raw_status"] in _FILLED else "canceled")
    return {"status": status, "order_id": o["order_id"] or order_id}


# ── parked orders (spec §5.1 step 3) ───────────────────────────────────────────────────────────────────────────

def _short_fills(env, symbol, order_id, rows, row, now_hl):
    """(executed_qty, avg_price) of an order its cloid does not find and whose fill `rows` add up to less than was sent;
    None = ask again next round. It filled in part, or a row is not there yet, and the rows cannot tell which: booked
    short, the rest is bought again, or sold out of the user's own position. The oid on the rows may still find the
    order: its own amount, which the rows must add up to, for RELEASE_AFTER_MS past expiry at most (then at the price of
    those there are). No such order either: parked, with lib/unconfirmed's reminders and the agent's resolve(), for
    SENT_KEEP_MS at most: rows still missing after two days are not coming, it filled in part."""
    if not order_id and rows[0].get("oid") is not None:
        o = _order_status(env, symbol, order_id=rows[0]["oid"],
                          rows_short_ok=now_hl > int(row["expires_after"]) + RELEASE_AFTER_MS)
        if o is not None and o["status"] == "open":
            return None
        if o is not None and o["executed_qty"] > 0 and o["avg_price"]:
            return o["executed_qty"], o["avg_price"]
    return _sum_fills(rows)[:2] if now_hl > int(row["sent_hl"]) + SENT_KEEP_MS else None


def resolve_unknown_order(env, symbol, order_id=None, client_order_id=None, parked_at=None, now=None):
    """A parked order's outcome: (executed_qty, avg_price) once known — (0, 0) = it never filled — None while
    unknown. Never raises.

    NOT READ-ONLY, the one exception to lib.venue_wiring.query_parked_order's rule: step c signs a noop (intent
    cancel — it moves no position or money; it still passes this lib's gates and hl_sign's checks).
    a. orderStatus by oid, else cloid: terminal → its fills ("…Rejected" → (0, 0); "…Canceled" its filled part);
       open → None; a status not known → None.
    b. unknownOid → userFillsByTime around the SEND time in SENT_PATH (parked_at only when there is no row) for
       the cloid / oid; found → those fills. Less than the size in SENT_PATH (a row written before it was kept has
       none: taken as found) → _short_fills: nothing is booked or sent again meanwhile.
    c. the row is there and was signed by the current signer, Hyperliquid time is past expires_after + 10 s, no
       noop answered accepted / used / low yet and none sent in the last 30 s → a noop under the original nonce:
       accepted → (0, 0); used / low → recorded; this round never releases.
    d. Hyperliquid time (re-read first) past expires_after + 300 s, a and b asked after that, no noop this round,
       same signer → (0, 0): expiresAfter is judged on block time, so it can no longer land.
    No row, or another signer (the API wallet was renewed) → never released here: lib/unconfirmed's reminder and
    the agent's resolve() take it. Time is Hyperliquid's on time.monotonic(); parked_at (wall clock) decides nothing."""
    try:
        _locked()
        coin = venue_symbol(symbol)
        cloid = cloid_of(client_order_id) if client_order_id else None
        row = _sent_load().get(cloid) if cloid else None
        row = row if isinstance(row, dict) else None
        same_signer = bool(row) and row.get("signer") == _signer(env)
        now_hl = hl_now(coin, refresh=True) if same_signer else None
        o = _order_status(env, symbol, order_id=order_id, cloid=None if order_id else cloid)
        if o is not None:
            if o["status"] == "open":
                return None
            if o["executed_qty"] > 0 and not o["avg_price"]:
                return None
            if cloid:
                _sent_drop(cloid)
            return (o["executed_qty"], o["avg_price"]) if o["executed_qty"] > 0 else (0, 0)
        center = row.get("sent_hl") if row else (float(parked_at) * 1000 if parked_at else None)
        if center is not None and (cloid or order_id):
            rows = [r for r in _fills(env, center - PARK_LOOKBACK_MS, center + PARK_LOOKAHEAD_MS)
                    if (cloid and str(r.get("cloid") or "").lower() == cloid)
                    or (order_id and str(r.get("oid")) == str(order_id))]
            qty, px, _, _ = _sum_fills(rows)
            if qty > 0:
                sent = Decimal(str(row["sz"])) if row and row.get("sz") else None
                if sent is not None and Decimal(str(qty)) < sent - Decimal("1e-9"):
                    got = _short_fills(env, symbol, order_id, rows, row,
                                       now_hl if now_hl is not None else hl_now(coin, refresh=True))
                    if got is None:
                        return None
                    guard.audit("hl_park_short_fills", client_order_id=client_order_id, sent=row["sz"], rows=qty, executed_qty=got[0])
                    qty, px = got
                if cloid:
                    _sent_drop(cloid)
                return qty, px
        if not same_signer:
            return None
        exp = int(row["expires_after"])
        tried = row.get("noop2_at") is not None
        # one noop that never got an answer (no key handed over, refused, rate limited) does not hold d back
        if row.get("noop2_result") not in ("accepted", "used", "low") and now_hl >= exp + NOOP2_AFTER_MS \
                and not (tried and now_hl > exp + RELEASE_AFTER_MS) \
                and (not tried or now_hl - int(row["noop2_at"]) >= NOOP2_GAP_MS):
            _sent_patch(cloid, noop2_at=now_hl)
            try:
                res = _noop(env, int(row["nonce"]), coin)
            except hl_sign.HlKeyRefused as e:
                _halt_refused(e, env)
                return None
            guard.audit("hl_park_noop", client_order_id=client_order_id, result=res)
            if res == "accepted":
                _sent_drop(cloid)
                return (0, 0)
            if res in ("used", "low"):
                _sent_patch(cloid, noop2_result=res)
            return None
        if row.get("noop2_at") is not None and now_hl - int(row["noop2_at"]) < NOOP2_GAP_MS:
            return None  # a noop went out this round: d waits for a later one
        if now_hl > exp + RELEASE_AFTER_MS:
            guard.audit("hl_park_released_expired", client_order_id=client_order_id, expires_after=exp, hl_now=now_hl)
            _sent_drop(cloid)
            return (0, 0)
        return None
    except Exception as e:
        logging.info(f"hyperliquid: parked {order_id or client_order_id} not settled ({type(e).__name__}: "
                     f"{str(e)[:120]})")
        return None
