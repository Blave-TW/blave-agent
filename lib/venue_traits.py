"""Which venues break the crypto auto-wire contract, and how.

Every branch in manager/, lib/ and runtime/ that behaves differently for a
Taiwan broker asks this table instead of comparing a venue id string, so
wiring in another broker is one row here plus its own libs — not a hunt
through the reconciler, flatten and the runtime for `== "capital"`.
tests/check_venue_traits.py fails on a bare venue-id literal outside this
file, the venue's own libs, and runtime/venue_traits.py (a verbatim copy:
the runtime ships on its own channel and may sit on an older workspace).

A missing trait means the crypto default (auto-wired, perp, sized in
account currency). Trait meanings:
  auto_wire          False: lib.venue_wiring never routes it (signed-diff
                     contract; the reconciler or nothing handles it)
  hand_wired         manager/reconciler.py routes get_positions/place_order
                     to this venue's own block when a strategy is bound to it
  native_units       rows are diffed in lots, not account currency
  perp               False: manager/close_symbol.py refuses it
  windows_identity   only a password-logon Windows Administrator can log in
                     to it: flatten skips it under any other identity, the
                     report's can_flatten says so, the reconciler service
                     runs as Administrator
  resolved_contracts positions come back as root+YYMM contract codes
                     (TM2610) that flatten maps to the book key (TMF)
  lots_close_partial flatten closes its lots through close_position_partial
                     (not place_contract_market_order)
  close_needs_fill   flatten books a close as done only on a confirmed fill
  snapshot_settle_wait  the worker's position snapshot lags an order sent on
                     this machine: flatten reads it only once a read started
                     lib.<venue>_vault.ORDER_SETTLE_S after the last send
                     (last_order_at on the vault, else on lib.order_<venue>)
  part_close_min     a close of part of a position worth less than this (account currency)
                     is refused, in the venue's own app too: flatten's row says so
  netted_writeoff    the bot's share that offset the user's opposite position and is under the venue's
                     minimum order value comes off the book when it cannot be given back
                     (lib/portfolio.write_off_netted); elsewhere the row stays. A row that small whose entry went
                     past the user's position comes off too (lib/venue_wiring.settle_netted_small)
  bound_marker       a workspace-relative file only this venue's own bind leaves, never
                     removed: without it the venue's keys are left over from before
                     (dormant()) — never read by runtime/account_reader, never flattened
  reference          the onboarding doc chat binding points to
  label              the broker's name in user-facing messages
  account_name       what an account with no name of its own is called, when it is not
                     the label (lib/accounts.py, runtime/portfolio_reporter.account_names)
  verified_modes     the account types whose real-account run passed (Bitget:
                     "uta" / "classic"; Bitunix: the position modes "one_way" /
                     "hedge"). Declared only by a venue whose libs ship
                     ahead of that run (venue-onboarding §3). Empty = unverified:
                     never auto-wired, never read by runtime/account_reader, not
                     bindable from chat, and the venue's own libs sign nothing.
                     Non-empty: the venue wires, and its libs refuse a key whose
                     account is of a type not listed (bind and every read say
                     so). The libs read the raw cell (verified_modes()), so a
                     deleted row or cell stays closed. Filled in by the backend in
                     the commit that merges the verified libs.
  reads              True: the account may be read before any mode is verified (readable(), unread()): bound, logged
                     in and shown, while the empty verified_modes keep it dormant() for everything that sends

Crypto cells, read by lib.venue_wiring.instrument_gate / kline_venue. Every crypto
venue with a lib/order_<id>.py declares the two gate cells explicitly
(tests/check_crypto_venue_traits.py), so a venue left out of a check says why here:
  instrument_class   which classes its get_contract_rules "category" reports, compared
                     with Binance's underlyingType before an entry on Binance bars:
                     "coin_stock_commodity" (all three), "stock" (only a stock is
                     citable; anything else falls back to the coin-vs-US-stock mirror
                     on "equity"), None (not compared)
  binance_name_gate  an entry on Binance bars into a ticker Binance does not list is
                     refused: this venue names multiplied coins per coin (PEPEUSDT)
                     where Binance's bars are per 1000 (1000PEPEUSDT)
  native_kline       the lib.data fetcher that reads this venue's own contract (a
                     strategy only on it is not compared with Binance)

Protective orders, read by lib.venue_wiring.resize_protection:
  fixed_qty_stops    a stop-loss / take-profit closes the quantity it was placed for,
                     not the position: after the reconciler sees a leg's size change it
                     calls lib/order_<id>.resize_protective_orders(env, symbol, direction,
                     was_qty=, on_each=) — re-place its own whole-leg stops (at was_qty)
                     for the size held, leave a part-covering one ('partial'), never add a
                     stop, tick on_each before each venue call, raise on failure. The
                     venues that close the whole position (closePosition, closeFraction,
                     close / auto_size, Full) leave it out
  stops_follow_book  (CoinW, KuCoin) a stop-loss / take-profit closes its own quantity too, and Blave's is
                     sized to what its book holds on that side, not to the leg: each round
                     resize_protection hands lib/order_<id>.resize_protective_orders the book's
                     quantity (book_qty=). Never together with fixed_qty_stops
  shrinks_paused     (KuCoin) while orders are held a stop larger than Blave's part is made smaller
                     (lib/order_<id>.shrink_paused, a cancel and a new one: an order there cannot be changed), and
                     its notice says so (lib.venue_wiring._own_stop_words)
  stop_ids           the client id a stop-loss / take-profit of Blave's carries on the exchange's
                     open list (a regex, whole): lib.venue_wiring.own_stops_standing tells it from
                     the user's by that. A venue told some other way ships own_stops_standing(env,
                     symbol, side) in its order lib; neither = not to be told

  close_in_parts     (KuCoin) one market order may fill less than was asked, or be capped: a close the user asked for goes out
                     order after order, each one in the book before the next leaves

Symbols, read by lib/portfolio._order_symbol:
  renames_stocks     its US stock perps have another name than the strategies' (NCSKNVDA2USD-USDT for
                     NVDAUSDT): lib/account_<id>.canonical or lib/order_<id>._canonical_symbol reads it back

Execution, read by lib.execute, lib.venue_wiring and manager/reconciler.py:
  close_market_only  a close never goes through a resting order (a chase's reduce leg is a market
                     order): the venue's close has no post-only, or no client id to find it by
  settle_window      the venue takes no order around a funding settlement: an order is held while
                     lib/order_<id>.settle_hold_until(symbol, reduce_only=) names a time
"""

import json
import os
import re

CAPITAL = "capital"
PRESIDENT = "president"
SINOPAC = "sinopac"
FUBON = "fubon"

# Futures only: the odd-lot stock path was removed (Wei 2026-11-17; Blave orders no TW stock).
# Real-account runs 2026-11-23 (desktop, two buy/close round trips). The runtime's copy is what
# opens the connect flow and starts the worker; this copy opens the worker, order and account libs.
# A machine holding only the odd-lot era's sinopac_* keys stays dormant() (no bound_marker):
# not read, not flattened, not routed (lib.venue_wiring.hand_wired_venue).
_SINOPAC_MODES = ("futures",)
_SINOPAC_FUTURES = "futures" in _SINOPAC_MODES
# 富邦 futures, desktop only (富邦 takes logins from Taiwan IPs alone). Real-account run 2026-12-31: one lot bought and closed.
# Three switches, each filled in both copies. _FUBON_READ: bindable, its worker logs in, the account is read and shown; no order leaves and
# it stays dormant() for everything that sends. _FUBON_MODES: orders too; it says nothing while _FUBON_READ is False.
_FUBON_READ = True
_FUBON_MODES = ("futures",)
# 限價追價 for its entries (lib/order_fubon.LimitRun), once _FUBON_MODES is on. Shut: an entry is one market order, as before
_FUBON_CHASE = False

TRAITS = {
    CAPITAL: {
        "auto_wire": False,
        "hand_wired": True,
        "native_units": True,
        "perp": False,
        "windows_identity": True,
        "resolved_contracts": True,
        "lots_close_partial": True,
        "close_needs_fill": True,
        "snapshot_settle_wait": True,
        "reference": "references/capital-broker.md",
        "label": "群益",
        "account_name": "群益期貨",  # an unnamed account's name when it is not the label: what the pages call it
    },
    SINOPAC: {
        "auto_wire": False,
        "hand_wired": _SINOPAC_FUTURES,
        "native_units": _SINOPAC_FUTURES,
        "perp": False,
        "close_needs_fill": True,
        # M0-b 2026-11-16: list_positions right after a Filled order still read []; the wait
        # (lib/sinopac_vault.ORDER_SETTLE_S, 20 s) held on 11-23; the lag itself is not timed yet
        "snapshot_settle_wait": True,
        "verified_modes": _SINOPAC_MODES,
        # lib/sinopac_worker.ENABLED_PATH, written by its first start (only a futures bind starts it)
        # and never removed: keys from the odd-lot era alone are never read or flattened; a machine
        # that has had futures reads a lost snapshot as an error and close-all reports 永豐 failed
        "bound_marker": "state/sinopac_futures_enabled.json",
        "reference": "references/sinopac-broker.md",
        "label": "永豐期貨",
        # the lowercase names odd-lot machines were bound with (web CX_VENUES) are locked; an
        # unbind drops all six, the CA password (often the national id) included
        "cred_env": {
            "sinopac_api_key": "API_KEY",
            "sinopac_secret_key": "SECRET_KEY",
            "sinopac_ca_path": "EXTRA",
            "sinopac_ca_passwd": "EXTRA",
            "sinopac_person_id": "EXTRA",
            "sinopac_live": "EXTRA",
        },
    },
    FUBON: {
        "auto_wire": False,
        "hand_wired": _FUBON_READ,
        "native_units": _FUBON_READ,
        "perp": False,
        "close_needs_fill": True,
        "snapshot_settle_wait": True,
        "reads": _FUBON_READ,
        "verified_modes": _FUBON_MODES if _FUBON_READ else (),
        "limit_chase": bool(_FUBON_READ and _FUBON_MODES and _FUBON_CHASE),
        "bound_marker": "state/fubon_futures_enabled.json",   # lib/fubon_worker.ENABLED_PATH
        "reference": "references/fubon-broker.md",
        "label": "富邦期貨",
        # every value in .env is a stand-in (lib/fubon_vault.bound_env). PASSWORD: the pair rule every
        # "is it bound" check uses wants a second secret beside the API key
        "cred_env": {
            "fubon_api_key": "API_KEY",
            "fubon_ca_password": "PASSWORD",
            "fubon_person_id": "EXTRA",
            "fubon_ca_path": "EXTRA",
        },
    },
    # real-account runs passed on a classic account (2026-10-22, both position modes) and a UTA
    # (T1–T12; T11c's stop-loss re-run 2026-10-26)
    "bitget": {
        "verified_modes": ("classic", "uta"),
        "reference": "references/exchange-connect.md",
        "label": "Bitget",
        # v3 symbolType / instrumentType stock|etf (lib/stock_perps.bitget_is_stock). Its
        # metal class covers PAXGUSDT / XAUTUSDT, which Binance lists as coins (2026-10-28)
        "instrument_class": "stock",
        "renames_stocks": True,
        "stop_ids": r"rc\d{18}",   # lib/guard.OWN_CID_RE
        # multiplied-coin names not in references/lib.md's table: unverified, not gated
        "binance_name_gate": False,
    },
    # USDT-M perps only, no spot. verified_modes lists the POSITION modes whose real-account run
    # passed — both: tests/live_bitunix_verify.py R0–R10 / T1–T13 (2026-11-28/29) and
    # tests/live_bitunix_protect_verify.py P1–P7 (2026-12-01 cross, 2026-12-02 isolated): cross and
    # isolated margin both measured (BTCUSDT, the minimum size, one-way and hedge). Not measured:
    # other symbols, a real deposit / withdrawal in get_flows, chase / TWAP from the reconciler.
    # No fixed_qty_stops: a position TP/SL shows the quantity it was placed for but closes the position
    # of the moment it fires (P7, 2026-12-01: one-way + hedge, long + short, after an add and a reduce;
    # BTCUSDT, cross and isolated, MARK_PRICE, minimum size). Re-run P7
    # (tests/live_bitunix_protect_verify.py --only P7) after Bitunix changes its TP/SL.
    "bitunix": {
        "verified_modes": ("one_way", "hedge"),
        "reference": "references/exchange-connect.md",
        "label": "Bitunix",
        # its trading-pairs list has no class field (docs 2026-11-28): not compared
        "instrument_class": None,
        # multiplied-coin names not checked against Binance's: unverified, not gated
        "binance_name_gate": False,
        "native_kline": "fetch_bitunix_kline",
    },
    # USDT-margined perps only. verified_modes lists the MARGIN modes ("isolated", "cross") whose real-account run
    # passed (tests/live_coinw_verify.py). An account in a mode that is not listed is refused when it is connected.
    "coinw": {
        "verified_modes": ("cross", "isolated"),
        "reference": "references/exchange-connect.md",
        "label": "CoinW",
        # stocks and commodities sit in the same list and its class field is empty on all 355 (2026-12-23)
        "instrument_class": None,
        # six multiplied-coin names are spelled differently from Binance's (2026-12-23): the price decides
        "binance_name_gate": False,
        "binance_price_band": 0.05,
        # its close endpoint has no post-only and takes no client order id
        "close_market_only": True,
        "stops_follow_book": True,
        # no smallest close above one contract: a close "not taken" had no position in the list to close
        "closes_any_lot": True,
        # takes no order around each funding settlement (lib/order_coinw.settle_hold_until)
        "settle_window": True,
    },
    # USDT-margined perps of a CLASSIC account. verified_modes lists the MARGIN modes whose real-account run passed
    # (tests/live_kucoin_verify.py, 2026-12-30: both, each one-way and hedge). Both or neither: with one, the other is
    # refused and there is no line that says why. The desktop and the cloud machine read this one cell; from a cloud
    # machine's address one-way cross was run (K1-K6), isolated and hedge were not.
    "kucoin": {
        "verified_modes": ("cross", "isolated"),
        "reference": "references/exchange-connect.md",
        "label": "KuCoin",
        # assetClass (2026-12-29: 502 coins, 205 stocks, 6 metals, 3 commodities). PAXG and XAUT are metals there and coins
        # on Binance: only a stock is comparable
        "instrument_class": "stock",
        # PEPE, FLOKI, LUNC, SHIB and XEC are one coin each there and 1000 on Binance; two more names are another price (measured 2026-12-29)
        "binance_name_gate": True,
        "binance_price_band": 0.05,
        "stops_follow_book": True,
        "shrinks_paused": True,
        # its own prefix: `rc` + 18 digits is what a restart cancels as left behind (lib/guard)
        "stop_ids": r"blsl\d{18}",
        "close_in_parts": True,
    },
    # Hyperliquid (spec hyperliquid-trading v9 §4.2, §4.3, §5.2): main-dex USDC perps, one-way only. verified_modes
    # lists ACCOUNT modes (userAbstraction "disabled" = standard, "unifiedAccount" = unified), one only once its
    # real-account runs (§15) passed; an account in another mode is refused at the connect (MODE_UNSUPPORTED). Empty =
    # locked: no surface, every bind refused, no read, nothing signed. The shell's two lists (cloudcmd.js,
    # trade.js) hold the same value; the api's switches are HL_CONNECT_OPEN and HL_DESKTOP_OPEN. Bound from the connect
    # box only (§3.6). k-prefixed coins are 1000×
    # (kPEPE = 1000PEPEUSDT; kNEIRO has no Binance match): the Binance name gate stays on, and an entry whose mark is
    # more than binance_price_band from Binance's is refused (spec §4.2: a same-name other coin, a 1000× unit).
    "hyperliquid": {
        "verified_modes": ("standard",),
        "reference": "references/exchange-connect.md",
        "label": "Hyperliquid",
        "instrument_class": None,
        "binance_price_band": 0.05,
        # lib/portfolio copies these fill fields into the orders.jsonl leg (builder fee, spec §5.1 M8)
        "leg_fields": ("builder_fee",),
        "part_close_min": 10,
        "netted_writeoff": True,
        "binance_name_gate": True,
        "native_kline": "fetch_hyperliquid_kline",
    },
    # instCategory 1 crypto / 3 stocks / 4 commodities (measured 2026-11-14); PEPE-USDT-SWAP
    # is per coin where Binance has 1000PEPEUSDT (references/lib.md, multiplied contracts)
    "okx": {"label": "OKX", "native_kline": "fetch_okx_kline",
            "instrument_class": "coin_stock_commodity", "binance_name_gate": True,
            "stop_ids": r"bl(?:sl|tp|sltp)[0-9a-f]+"},
    # contract_type "stocks" (lib/order_gateio). Its "metals" covers PAXG_USDT, a coin on
    # Binance (2026-10-19). Name gate off until Gate.io has its own kline in lib.data: PEPE_USDT
    # is per coin (references/lib.md), but refusing it — and every Gate-only coin or stock perp
    # Binance does not list — would leave no bars to move to
    "gateio": {"label": "Gate.io", "instrument_class": "stock", "binance_name_gate": False,
               "stop_ids": r"t-rc\d{15}"},
    # symbolType stock / ETF (references/stock-perps.md); no commodity value verified.
    # Name gate off: SHIB1000USDT is Binance's 1000SHIBUSDT spelled otherwise (a name check
    # would refuse a matching contract); 10000SATSUSDT vs Binance 1000SATSUSDT is a real
    # 10x gap this leaves ungated (references/lib.md, multiplied contracts)
    "bybit": {"label": "Bybit", "instrument_class": "stock", "binance_name_gate": False,
              "renames_stocks": True},
    # stock swaps are NCSK… names only lib/stock_perps maps to, never a coin's; own bars
    "bingx": {"label": "BingX", "native_kline": "fetch_bingx_kline",
              "instrument_class": None, "binance_name_gate": False, "renames_stocks": True},
    # no class field read by its libs or documented (references/stockcoin-skill.md):
    # unverified, not compared
    "stockcoin": {"label": "StockCoin", "instrument_class": None, "binance_name_gate": False,
                  # no close-the-whole-position flag: a STOP closes its own contracts
                  "fixed_qty_stops": True},
    # the data source itself
    "binance": {"label": "Binance", "instrument_class": None, "binance_name_gate": False,
                "stop_ids": r"x-YyrV4Thn.*"},   # lib/order_binance.BROKER_PREFIX
    # the simulator: no venue contract to compare with
    "paper": {"instrument_class": None, "binance_name_gate": False},
    PRESIDENT: {
        "auto_wire": False,
        "hand_wired": True,
        "native_units": True,
        "perp": False,
        "close_needs_fill": True,
        "snapshot_settle_wait": True,
        "reference": "references/president-broker.md",
        "label": "統一期貨",
        # the five names bound machines already use are locked; the last two
        # switch to production
        "cred_env": {
            "president_account": "API_KEY",
            "president_password": "PASSWORD",
            "president_test_url": "EXTRA",
            "president_ca_path": "EXTRA",
            "president_ca_password": "EXTRA",
            "president_url": "EXTRA",
            "president_live": "EXTRA",
        },
    },
}

_DEFAULTS = {"auto_wire": True, "perp": True}


def venue_of(account_id):
    """`binance__a2` → `binance`, an id as given otherwise: an exchange account's venue (lib.accounts.venue_of,
    here so every lookup by venue can take it without importing lib.accounts)."""
    m = re.match(r"^([a-z0-9]{2,20})__a[0-9]{1,3}$", account_id) if isinstance(account_id, str) else None
    return m.group(1) if m else account_id


def get(venue, trait):
    # exact id match, no case folding: the branches this replaced compared == "capital"
    row = TRAITS.get(venue, {}) if isinstance(venue, str) else {}
    return row.get(trait, _DEFAULTS.get(trait, False))


def has(venue, trait):
    return bool(get(venue, trait))


def venues(trait, value=True):
    """Venue ids whose `trait` equals `value` (defaults applied)."""
    return frozenset(v for v in TRAITS if get(v, trait) == value)


# A Hyperliquid testnet machine (BLAVE_HL_TESTNET=1 in the process environment = lib/hl_sign.IS_MAINNET False; set
# only in Wei's test machines' service settings) trades these account modes; mainnet keeps the row's own cell
# (Wei 2026-12-21). tests/check_hl_contract.py pins mainnet to the row.
TESTNET_MODES = {"hyperliquid": ("standard", "unified")}
# read once, at import — the same moment lib/hl_sign reads IS_MAINNET: a switch set later in the process opens nothing
# (audit hl-v-vk V2-1)
_TESTNET = os.environ.get("BLAVE_HL_TESTNET") == "1"


def verified_modes(venue):
    """The account types a venue's own libs may trade (raw cell: a venue whose row has no
    verified_modes gets () here — its libs stay shut; TESTNET_MODES on a testnet machine). Only those libs ask this."""
    if isinstance(venue, str) and venue in TESTNET_MODES and _TESTNET:
        return TESTNET_MODES[venue]
    row = TRAITS.get(venue, {}) if isinstance(venue, str) else {}
    return tuple(row.get("verified_modes") or ())


# Used only while the row above is empty (it is not now): mainnet for the people on the api's list alone (Wei 2026-12-23). The
# list is api code (openclaw/hyperliquid_connect.HL_MAINNET_UIDS); nothing here names a person or reads a switch. What
# opens a machine is its own connect record: runtime/hyperliquid_connect.keygen makes a mainnet key only when the api's
# command says so, and the record holding one (bound or waiting to be approved) is what every process asks. Unbound =
# closed again. Never on a testnet process or the desktop. The people are added and removed in
# the api; closing one machine is unbinding its account.
LISTED_MODES = {"hyperliquid": ("standard",)}
_BOUND_KEY_RE = re.compile(r"^\s*HYPERLIQUID(?:__A[0-9]{1,3})?_SECRET_KEY\s*=\s*[\"']?vault:0x[0-9a-f]{40}\b", re.I | re.M)


def _workspace():
    """This workspace, asked from its own lib/ or from the runtime's copy."""
    here = os.path.dirname(os.path.abspath(__file__))
    return (os.path.dirname(here) if os.path.basename(here) == "lib"
            else os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace"))


def _connect_record():
    """hyperliquid_public.json: = lib/hl_sign.PUBLIC from the workspace's copy, = runtime/hyperliquid_connect._paths()
    from the runtime's."""
    return os.path.join(os.path.dirname(_workspace()), "credentials", "hyperliquid_public.json")


def _key_bound():
    """.env holds a Hyperliquid key of the connect flow (its credential-store marker), any account's. A .env that is
    there but does not read counts as holding one, as the record does."""
    try:
        with open(os.path.join(_workspace(), ".env"), encoding="utf-8", errors="replace") as f:
            return bool(_BOUND_KEY_RE.search(f.read()))
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _mainnet_held():
    """Does the connect record say this machine holds a mainnet key: True / False; None = it does not read, or does
    not say (no network, cells of the wrong shape); it is always written whole."""
    try:
        with open(_connect_record(), encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    if doc.get("network") == "testnet":
        return False
    cells = doc.get("keys"), doc.get("pending", {})
    if doc.get("network") != "mainnet" or not all(isinstance(c, dict) for c in cells):
        return None
    return any(cells)


def listed_modes(venue):
    """LISTED_MODES when this machine holds a mainnet key the api's list let it make, else (). A record that cannot
    tell leaves a machine with a Hyperliquid key bound open: closed, close-all would skip its positions without a word.
    That lets nobody trade: lib/hl_sign refuses a record that does not parse, and with one that parses but does not say,
    an order still needs the key in the credential store and that key's approval on mainnet."""
    if not (isinstance(venue, str) and venue in LISTED_MODES) or _TESTNET \
            or os.environ.get("BLAVE_AGENT_LOCAL") == "1" or os.environ.get("BLAVE_HL_STDIN") == "1":
        return ()
    held = _mainnet_held()
    return LISTED_MODES[venue] if held or held is None and _key_bound() else ()


_HL_KEY_LINE_RE = re.compile(r"^\s*HYPERLIQUID(?:__A[0-9]{1,3})?_(?:API|SECRET)_KEY\s*=", re.I | re.M)


def hand_keyed():
    """.env has Hyperliquid keys and none of them came through the connect flow: no credential-store marker, and the
    connect record names no key bound here. Written by hand before Hyperliquid was open, they were never read or
    signed with, and stay so: opening the venue must not pause a machine for them. A key the flow did bind keeps the
    venue awake whatever .env says now (a main wallet's key pasted over its marker is refused and pauses), and so does
    a .env or a record that does not read: asleep, close-all would skip its positions without a word. A connect
    waiting to be approved is not a bound key."""
    try:
        with open(os.path.join(_workspace(), ".env"), encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return False
    if not _HL_KEY_LINE_RE.search(text) or _BOUND_KEY_RE.search(text):
        return False
    try:
        with open(_connect_record(), encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    return isinstance(doc, dict) and doc.get("keys") == {}


def unverified():
    """Venue ids that declare verified_modes and have none yet: kept off every surface. A
    venue without the cell (every venue that shipped verified, an agent-written lib)
    is not in it, nor one this machine was let in to (listed_modes). Hyperliquid is in it too where its
    keys were written by hand (hand_keyed)."""
    return frozenset(v for v, t in TRAITS.items()
                     if "verified_modes" in t and not verified_modes(v) and not listed_modes(v)) \
        | (frozenset(("hyperliquid",)) if hand_keyed() else frozenset())


def dormant(workspace):
    """Venue ids nothing reads or flattens in `workspace`: unverified() ones, and a venue whose
    bound_marker file is not there."""
    return unverified() | frozenset(
        v for v, t in TRAITS.items()
        if t.get("bound_marker") and not os.path.exists(os.path.join(workspace, t["bound_marker"])))


def readable(venue):
    """Its account may be read: an account type verified, or opened for reading alone (`reads`)."""
    return bool(verified_modes(venue)) or has(venue, "reads")


def only_read(venue):
    """Its account is read and no order goes out for it, a close neither: opened for reading alone."""
    return has(venue, "reads") and not verified_modes(venue)


def unread(workspace):
    """Venue ids whose account nothing reads in `workspace`: dormant() less those bound here and open for reading alone."""
    return dormant(workspace) - frozenset(
        v for v, t in TRAITS.items()
        if t.get("reads") and t.get("bound_marker") and os.path.exists(os.path.join(workspace, t["bound_marker"])))


def cred_env(name):
    """(VENUE_ID, role) when `name` is one of a venue's own cred_env names
    (case-insensitive), else None."""
    n = str(name or "").strip().casefold()
    for v, t in TRAITS.items():
        role = (t.get("cred_env") or {}).get(n)
        if role:
            return v.upper(), role
    return None


def hand_wired_routed(exchanges):
    """The first hand-wired venue among `exchanges` (portfolio_config's
    strategy -> venue values), or None."""
    for v in exchanges or ():
        if has(v, "hand_wired"):
            return v
    return None
