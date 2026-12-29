"""
Hyperliquid account reads + the bind check (spec hyperliquid-trading v9 §3.2, §3.5, §4.3, §4.4) — read only.

Reads need only the main account address (HYPERLIQUID_API_KEY): POST /info takes an address, no signature, and
it must be the MAIN address (an API wallet's address reads as empty). Nothing here signs; lib/hl_sign is used only
to derive the API wallet's address from its key and to ask userRole about it.

- Main-database USDC perps only (dex ""). HIP-3 dexes, vaults, staking, HyperEVM are not read.
- Account modes (userAbstraction): "disabled" and "default" (no mode ever chosen) are standard, "unifiedAccount" is
  unified. "portfolioMargin", "dexAbstraction" are not mapped (spec §4.3). VERIFIED_MODES (lib/venue_traits'
  hyperliquid row) is THE gate: empty = nothing is read or signed; a mode not in it refuses the bind and every entry.
  Positions are read and closes go out in any mode (Wei 2026-12-23): Hyperliquid's website can move an account that
  never chose a mode to unified, and Blave's position there has no stop on the exchange. clearinghouseState lists the main
  dex's positions the same way in every mode (measured on public unified and portfolio-margin accounts).
- "default" is not documented; measured 2026-12-23 on public accounts (11 mainnet, 16 testnet): margin on the perp side,
  spot apart, as "disabled". If that ever changes, get_equity raises instead of reading a unified account as a standard
  one: only a unified account's spot reply carries UNIFIED_KEY.
- Equity: standard = the main dex's marginSummary.accountValue. Unified = the spot reply's USDC `total` and nothing
  added to it: it already holds the positions' unrealized PnL (measured 2026-12-23 on main-dex positions: total moves one
  for one with it) and the part on hold; a unified account's accountValue is not its equity. Neither counts other coins,
  vault deposits or staking. No available balance: nothing asks for one, and which of Hyperliquid's figures it is has
  not been measured.
- No get_flows: which ledger delta types are external deposits / withdrawals is T12's (spec §4.4); the account
  reader treats a lib without get_flows as "no flows sent".
- get_account_id is the main address in lower case, "mainnet:" before it on mainnet (spec §3.2 S3): the multi-account
  SAME_ACCOUNT comparison and the account guard read it. It is compared, never shown or asked about: that is _address.

bind_check(env) is what runtime/command_listener._hyperliquid_bind_check runs in a child process (the workspace
interpreter: the listener's own venv has no lib on its path). It returns None (bind) or "<CODE>: <text>" (refuse);
no key value is ever in the text.
"""

import contextlib
import math
import re

from lib import hl_sign

try:
    from lib import venue_traits
except ImportError:  # half-updated workspace: no table → nothing verified → nothing read
    venue_traits = None
try:
    from lib import venue_errors
except ImportError:
    venue_errors = None

VENUE = "hyperliquid"
IS_MAINNET = hl_sign.IS_MAINNET   # spec v13 §26.2 a: one switch; a testnet account must never read mainnet
INFO_URL = (hl_sign.MAINNET_API_URL if IS_MAINNET else hl_sign.TESTNET_API_URL) + "/info"
CURRENCY = "USDC"
# testnet modes only for a process whose own switch says testnet (audit hl-v-vk V2-1): on mainnet the row's cell, or
# what a machine on the api's mainnet list holds (venue_traits.listed_modes)
VERIFIED_MODES = (frozenset() if venue_traits is None
                  else frozenset(venue_traits.verified_modes(VENUE)) if not IS_MAINNET
                  else frozenset(venue_traits.TRAITS.get(VENUE, {}).get("verified_modes")
                                 or getattr(venue_traits, "listed_modes", lambda v: ())(VENUE)))
MODE_WORDS = {"disabled": "standard", "default": "standard", "unifiedAccount": "unified"}
UNIFIED_KEY = "tokenToAvailableAfterMaintenance"   # in every unified spot reply (also an empty account's), in no standard one
_ADDR_RE = re.compile(r"0x[0-9a-fA-F]{40}")
_KEY_NAMES = ("HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY")

UNVERIFIED = "unverified"
_TRANSIENT = {"info_failed"}
_UNKNOWN = {UNVERIFIED, "unreadable"}


class HyperliquidError(Exception):
    """code: info_failed (network / HTTP), unreadable (a reply we cannot read), unverified (locked here, or an account
    mode Blave does not take) — classify() reads it. rate_limited: Hyperliquid answered 429."""

    def __init__(self, msg, code, rate_limited=False):
        super().__init__(msg)
        self.code, self.rate_limited = code, rate_limited


def _info(payload):
    try:
        hl_sign.check_network(IS_MAINNET)   # a process missing the testnet switch never reads mainnet for it
        return hl_sign._post_info(INFO_URL, payload, hl_sign.INFO_TIMEOUT_S)
    except Exception as e:
        raise HyperliquidError(f"Hyperliquid {payload.get('type')} lookup failed ({type(e).__name__})",
                               "info_failed", rate_limited=getattr(e, "code", None) == 429) from None


def _address(env):
    main = (env or {}).get("HYPERLIQUID_API_KEY")
    if not (isinstance(main, str) and _ADDR_RE.fullmatch(main)):
        raise HyperliquidError("HYPERLIQUID_API_KEY is not a 0x + 40 hex address", "unreadable")
    return main.lower()


def _num(v):
    try:
        n = float(v)
        if not math.isfinite(n):
            raise ValueError
        return n
    except (TypeError, ValueError):
        raise HyperliquidError(f"Hyperliquid returned a number we cannot read ({str(v)[:20]!r})", "unreadable") from None


def _opt(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def get_account_id(env: dict) -> str:
    """The main account address, lower case (spec §3.2 S3), marked on mainnet: the same wallet is another account
    there, so a machine that changes network starts its book over (lib/portfolio.book_account_check) instead of taking
    testnet positions for real ones. Testnet's stays the bare address, as workspaces up to 2026-12-23-b recorded it. Never
    change the mark once a mainnet account is bound: another id empties its book."""
    return "mainnet:" + _address(env) if IS_MAINNET else _address(env)


def account_mode(env):
    """'standard' / 'unified', or the raw userAbstraction value when it maps to neither."""
    raw = _info({"type": "userAbstraction", "user": _address(env)})
    if not isinstance(raw, str):
        raise HyperliquidError("Hyperliquid's userAbstraction reply could not be read", "unreadable")
    return MODE_WORDS.get(raw, raw)


def _require_open():
    """This machine may read and trade Hyperliquid at all, whatever the account's mode."""
    if not VERIFIED_MODES:
        raise HyperliquidError("Hyperliquid is not verified for Blave yet (venue_traits verified_modes empty)", UNVERIFIED)


# shown to the user as it is; manager/order_errors.json keeps 200 characters
_ENTRY_REFUSED = {
    "zh": ("Hyperliquid 帳戶現在是 {mode} 模式", "Hyperliquid 帳戶不是 Manual 模式",
           "，Blave 先不開新倉，平倉照常。到 Hyperliquid 把 Account Type 換成 Manual（手動），才會再開新倉。"),
    "cn": ("Hyperliquid 账户现在是 {mode} 模式", "Hyperliquid 账户不是 Manual 模式",
           "，Blave 先不开新仓，平仓照常。到 Hyperliquid 把账户类型（Account Type）换成手动（Manual），才会再开新仓。"),
    "en": ("Your Hyperliquid account is in {mode} mode", "Your Hyperliquid account isn't in Manual mode",
           ", so Blave opens no new positions. Closes still run. On Hyperliquid, set Account Type to Manual to open positions again."),
}
_MODE_NAMES = {"unified": "Unified", "portfolioMargin": "Portfolio Margin"}


def _entry_refused(mode):
    try:
        from lib.portfolio import _machine_lang
        words = _ENTRY_REFUSED[_machine_lang()]
    except Exception:  # noqa: BLE001 — an entry is refused all the same
        words = _ENTRY_REFUSED["zh"]
    named, other, rest = words
    e = HyperliquidError((named.format(mode=_MODE_NAMES[mode]) if mode in _MODE_NAMES else other) + rest, UNVERIFIED)
    e.no_backoff = True   # lib/portfolio._RejectBackoff: tried again every few minutes, never less often
    return e


def _require_mode(env):
    """Before an ENTRY: the account is in a mode Blave trades. A close never asks."""
    _require_open()
    mode = account_mode(env)
    if mode not in VERIFIED_MODES:
        raise _entry_refused(mode)
    return mode


_round = None   # {main address: its mode} inside one_read(); None outside


@contextlib.contextmanager
def one_read():
    """One pass of the account reader (runtime/account_reader.read_venue): equity and holdings ask the account mode
    once between them (20 of the 1,200 weight a minute an IP gets). Only a mode we know is kept, and only until the
    block ends; _require_mode itself, which every entry runs, always asks."""
    global _round
    _round = {}
    try:
        yield
    finally:
        _round = None


def _read_mode(env):
    """The mode the money below is read by: standard or unified, open for entries or not. Another mode's balance is not
    known where to read, so it raises (the positions are read all the same: `positions_in`)."""
    _require_open()
    main = _address(env)
    if _round is not None and main in _round:
        return _round[main]
    mode = account_mode(env)
    if mode not in MODE_WORDS.values():
        e = HyperliquidError(f"Hyperliquid account mode {str(mode)[:30]!r}: its balance is not one we can read", UNVERIFIED)
        e.positions_in = CURRENCY   # only the money cannot be read: runtime/account_reader goes on to the positions
        raise e
    if _round is not None:
        _round[main] = mode
    return mode


def _state(env):
    st = _info({"type": "clearinghouseState", "user": _address(env)})
    if not isinstance(st, dict) or not isinstance(st.get("marginSummary"), dict) \
            or not isinstance(st.get("assetPositions"), list):
        raise HyperliquidError("Hyperliquid's clearinghouseState reply could not be read", "unreadable")
    return st


def _spot_state(env):
    """(the balance rows, the whole reply)."""
    st = _info({"type": "spotClearinghouseState", "user": _address(env)})
    rows = st.get("balances") if isinstance(st, dict) else None
    if not isinstance(rows, list):
        raise HyperliquidError("Hyperliquid's spotClearinghouseState reply could not be read", "unreadable")
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("coin"), str)], st


def _unified_usdc(rows, st):
    """A unified account's USDC. No USDC row is 0 only when UNIFIED_KEY, the reply's own list of the coins it holds,
    is there and does not name USDC (token 0): an emptied account. Anything else raises."""
    own = [r for r in rows if r["coin"] == CURRENCY]
    held = st.get(UNIFIED_KEY)
    if not isinstance(held, list) or len(own) > 1 \
            or not own and any(not isinstance(h, list) or not h or h[0] == 0 for h in held):
        raise HyperliquidError("Hyperliquid's unified-account balance could not be read", "unreadable")
    return _num(own[0].get("total")) if own else 0.0


def get_equity(env: dict) -> dict:
    """{'equity', 'currency': 'USDC', 'accounts'}. standard: the main perp dex's accountValue, accounts {'perp', 'spot'}
    (spot = the spot wallet's USDC only; other spot coins are in get_holdings). unified: the one USDC balance, accounts
    {'unified'}. Shown to the user only: no order is sized from it."""
    if _read_mode(env) == "unified":
        equity = _unified_usdc(*_spot_state(env))
        return {"equity": equity, "currency": "USDC", "accounts": {"unified": equity}}
    equity = _num(_state(env)["marginSummary"].get("accountValue"))
    rows, st = _spot_state(env)
    if UNIFIED_KEY in st:   # the money is on the spot side: accountValue is not this account's equity
        raise HyperliquidError("Hyperliquid calls this account standard but answers as for a unified one", "unreadable")
    spot = sum(_num(r.get("total")) for r in rows if r["coin"] == CURRENCY)
    return {"equity": equity, "currency": "USDC", "accounts": {"perp": equity, "spot": spot}}


def canonical_symbol(coin):
    """A main-dex coin → the canonical symbol: BTC → BTCUSDT; a k-prefixed 1000× coin → 1000…USDT (kPEPE →
    1000PEPEUSDT, spec §4.2). The other direction is lib/data's (K batch); both are folded into one when the
    multi-account branch meets main."""
    if len(coin) > 1 and coin[0] == "k" and coin[1].isupper():
        return "1000" + coin[1:] + "USDT"
    return coin.upper() + "USDT"


def get_positions(env: dict) -> list:
    """In any account mode: a position that can be read can be closed."""
    _require_open()
    out, st = [], _state(env)
    if not st["assetPositions"] and _opt(st["marginSummary"].get("totalNtlPos")):
        # one reply, two answers: read as flat, the bot's position would be bought again. totalNtlPos is the listed rows'
        # sum in every account mode, 0 with none (measured on public accounts), so an account that is flat passes
        raise HyperliquidError("Hyperliquid listed no position while its margin summary holds one", "unreadable")
    for row in st["assetPositions"]:
        p = row.get("position") if isinstance(row, dict) else None
        if not isinstance(p, dict) or not isinstance(p.get("coin"), str):
            raise HyperliquidError("a Hyperliquid position row could not be read", "unreadable")
        szi = _num(p.get("szi"))
        if szi == 0:
            continue
        value = _opt(p.get("positionValue"))
        lev = p.get("leverage") if isinstance(p.get("leverage"), dict) else {}
        estimated = not value
        out.append({
            "symbol": canonical_symbol(p["coin"]), "side": "long" if szi > 0 else "short", "size": abs(szi),
            "mark_price": abs(value / szi) if value else _num(p.get("entryPx")), "mark_estimated": estimated,
            "entry_price": _opt(p.get("entryPx")), "unrealized_pnl": _opt(p.get("unrealizedPnl")),
            "margin": _opt(p.get("marginUsed")), "leverage": _opt(lev.get("value")),
        })
    return out


def get_holdings(env: dict) -> list:
    """Spot wallet coins, display only. USDC at face value; other coins carry usdt_value None (no price read here)."""
    wallet = "unified" if _read_mode(env) == "unified" else "spot"
    out = []
    for r in _spot_state(env)[0]:
        amount = _opt(r.get("total"))
        if not amount:
            continue
        out.append({"asset": r["coin"], "amount": amount, "wallet": wallet,
                    "usdt_value": amount if r["coin"] == CURRENCY else None})
    return sorted(out, key=lambda h: -(h["usdt_value"] or 0))


def api_wallet_status(env: dict) -> dict:
    """The API wallet seen from Hyperliquid (spec §3.5, read every 30 minutes): {'agent_check': 'ok' | 'main_key' |
    'foreign' | 'gone' | 'plain' | 'unknown', 'valid_until': ms | None}. A lookup that fails is 'unknown' — never a
    refusal. The credential-store marker's address is asked; the key is never read (spec v12 §3.7). 'plain' = .env
    holds the key itself, which nothing signs ([hl_key_plain])."""
    out = {"agent_check": "unknown", "valid_until": None}
    try:
        hl_sign.wallet_check(env, IS_MAINNET)
        # the store lost the key (spec v13 §3.7 V-1): a one-shot signer only ever retries, so the reader halts it —
        # after the signer's own 120-second grace; inside it the answer is unknown and the next run asks again
        if hl_sign.key_present(env) is False:
            out["agent_check"] = "gone" if hl_sign.key_gone(env) else "unknown"
            if out["agent_check"] == "unknown":
                return out
        else:
            out["agent_check"] = "ok"
    except hl_sign.HlKeyRefused as e:
        out["agent_check"] = {hl_sign.MAIN_KEY_TAG: "main_key", hl_sign.AGENT_FOREIGN_TAG: "foreign",
                              hl_sign.AGENT_GONE_TAG: "gone", hl_sign.KEY_PLAIN_TAG: "plain"}.get(
            getattr(e, "tag", None), "unknown")
        return out
    except Exception:
        return out
    try:
        agent = hl_sign.signer_address(env)
        rows = _info({"type": "extraAgents", "user": _address(env)})
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict) and str(r.get("address", "")).lower() == agent and isinstance(r.get("validUntil"), int):
                out["valid_until"] = r["validUntil"]
    except Exception:
        pass
    return out


def vault_deposits(env: dict, since_ms=None):
    """(rows, cursor): the main account's vault deposits recorded after since_ms, [{'ts': ms, 'vault', 'usdc', 'tx'}],
    and the time to pass next. since_ms None = start now, by Hyperliquid's own clock: ([], its time). An API wallet can
    sign one (spec hyperliquid-trading v13 §9: whoever holds its key moves money out that way) and Blave never does.
    Ledger type 'vaultDeposit' alone: a vault's equity moves with its profit. The cursor goes no further than the last row
    returned, so a reply cut short at the venue's row limit loses nothing. A row that does not read is skipped, a
    deposit's amount that does not read is None: neither may hide the deposit. Raises when Hyperliquid cannot be asked."""
    main = _address(env)
    if since_ms is None:
        st = _info({"type": "exchangeStatus"})
        now = st.get("time") if isinstance(st, dict) else None
        if type(now) is not int:
            raise HyperliquidError("Hyperliquid's exchangeStatus reply could not be read", "unreadable")
        return [], now
    rows = _info({"type": "userNonFundingLedgerUpdates", "user": main, "startTime": since_ms + 1})
    if not isinstance(rows, list):
        raise HyperliquidError("Hyperliquid's ledger reply could not be read", "unreadable")
    out, cursor = [], since_ms
    for r in rows:
        if not isinstance(r, dict) or type(r.get("time")) is not int or not isinstance(r.get("delta"), dict):
            continue
        cursor = max(cursor, r["time"])
        d = r["delta"]
        if d.get("type") == "vaultDeposit" and r["time"] > since_ms:
            usdc = _opt(d.get("usdc"))
            out.append({"ts": r["time"], "vault": str(d.get("vault") or "")[:42], "tx": str(r.get("hash") or "")[:66],
                        "usdc": usdc if usdc is not None and math.isfinite(usdc) else None})
    return out, cursor


def classify(exc) -> str:
    """lib.venue_errors TRANSIENT / CREDENTIAL / UNKNOWN for a failed read."""
    if venue_errors is None:
        return None
    if isinstance(exc, hl_sign.HlKeyRefused):
        return venue_errors.CREDENTIAL
    return venue_errors.classify(exc, getattr(exc, "code", None), None, _TRANSIENT, (), _UNKNOWN)


# ── the bind check (spec §3.2) ─────────────────────────────────────────────────────────────────────────────────
_MSG = {
    "INCOMPLETE_PAIR": "綁定 Hyperliquid 要主錢包地址與 API 錢包私鑰一起給,沒有儲存 "
                       "(a Hyperliquid bind needs the main wallet address and the API wallet key together — not saved)",
    "BAD_FORMAT": "Hyperliquid 金鑰格式不對:主錢包地址是 0x 加 40 個十六進位字元,API 錢包私鑰是 0x 加 64 個,沒有儲存 "
                  "(the address is 0x + 40 hex, the API wallet key 0x + 64 hex — not saved)",
    "MAIN_KEY": "這是主錢包私鑰,Blave 不收,也不會存。請到 Hyperliquid 的 API 頁產生 API 錢包,貼那把私鑰。"
                "如果這把主錢包私鑰曾經貼到別的地方,請當作已經外洩 "
                "(this is a main wallet's private key: Blave does not take it and has not saved it — create an API "
                "wallet on Hyperliquid's API page and paste that key; treat this key as leaked if it was pasted anywhere)",
    "AGENT_MISSING": "這把 API 錢包還沒授權,或已經過期,沒有儲存 "
                     "(this API wallet is not approved, or it has expired — not saved)",
    "AGENT_FOREIGN": "這把 API 錢包不是這個地址授權的,沒有儲存 "
                     "(this API wallet was not approved by this address — not saved)",
    "NOT_MAIN_ACCOUNT": "這個地址不是 Hyperliquid 主帳戶(子帳戶與 vault 這一版不收),沒有儲存 "
                        "(this address is not a Hyperliquid main account; sub-accounts and vaults are not taken — not saved)",
    "NO_ACCOUNT": "這個地址在 Hyperliquid 上還沒有帳戶(沒有入金過),沒有儲存 "
                  "(this address has no Hyperliquid account yet — not saved)",
    "MODE_UNSUPPORTED": "這個 Hyperliquid 帳戶模式 Blave 還沒開放,沒有儲存 "
                        "(Blave does not trade this Hyperliquid account mode yet — not saved)",
    "UNKNOWN": "連不上 Hyperliquid 或讀不懂它的回應,沒有儲存,請稍後再試 "
               "(could not reach Hyperliquid or read its answer — not saved, try again later)",
}
BIND_CODES = frozenset(_MSG)
_TAG_CODES = {hl_sign.MAIN_KEY_TAG: "MAIN_KEY", hl_sign.AGENT_FOREIGN_TAG: "AGENT_FOREIGN",
              hl_sign.AGENT_GONE_TAG: "AGENT_MISSING"}


def _refuse(code):
    return f"{code}: {_MSG[code]}"


def bind_check(env):
    """None = the pair may be written; else "<CODE>: <text>". Exactly HYPERLIQUID_API_KEY + HYPERLIQUID_SECRET_KEY
    (any case) and nothing else Hyperliquid's. In order: format; the key is not the main wallet's (offline, then
    userRole of its address: an agent of this main address, spec §3.2 item 2–3); the main address is a main account
    (item 4); its mode is verified (item 5). Every failure to ask or to read refuses (fail-closed)."""
    raw = [k for k in (env or {}) if isinstance(k, str) and k.upper().startswith("HYPERLIQUID")]
    got = {k.upper(): env[k] for k in raw}
    # exactly two names as sent: the same name in two cases would check one value and write both (audit M1)
    if len(raw) != len(_KEY_NAMES) or set(got) != set(_KEY_NAMES):
        return _refuse("INCOMPLETE_PAIR")
    pair = {k: got[k] for k in _KEY_NAMES}
    try:
        main, key_bytes = hl_sign._read_plain(pair)
    except hl_sign.HlKeyRefused:
        return _refuse("BAD_FORMAT")
    try:
        hl_sign._verify(main, key_bytes, IS_MAINNET, False)
    except hl_sign.HlKeyRefused as e:
        return _refuse(_TAG_CODES.get(getattr(e, "tag", None), "BAD_FORMAT"))
    except Exception:
        return _refuse("UNKNOWN")
    return _main_refusal(main)


def _main_refusal(main):
    """§3.2 items 4–5: the main address is a main account (userRole user) in a verified mode; None or the refusal."""
    try:
        role = _info({"type": "userRole", "user": main})
        raw = _info({"type": "userAbstraction", "user": main})
    except Exception:
        return _refuse("UNKNOWN")
    role = role.get("role") if isinstance(role, dict) else None
    if role == "missing":   # no account on Hyperliquid at this address (§26.2 c NO_ACCOUNT)
        return _refuse("NO_ACCOUNT")
    if role in ("subAccount", "vault", "agent"):
        return _refuse("NOT_MAIN_ACCOUNT")
    if role != "user" or not isinstance(raw, str):
        return _refuse("UNKNOWN")
    if MODE_WORDS.get(raw) not in VERIFIED_MODES:
        return _refuse("MODE_UNSUPPORTED")
    if MODE_WORDS[raw] == "standard":   # called standard, answering as a unified one: get_equity could not read it
        try:
            _, st = _spot_state({"HYPERLIQUID_API_KEY": main})
        except HyperliquidError:
            return _refuse("UNKNOWN")
        if UNIFIED_KEY in st:
            return _refuse("MODE_UNSUPPORTED")
    return None


def confirm_check(env):
    """The connect flow's confirmation (spec v13 §3.8 step 9, §3.9 B N4): what runtime/hyperliquid_connect commits
    with — HYPERLIQUID_API_KEY = data.user of userRole(agent), HYPERLIQUID_SECRET_KEY = vault:<agent>, the key itself
    never here. None = it may be written; else "<CODE>: <text>". Exactly the two names; only the credential-store
    marker (a plain key → BAD_FORMAT); the marker's address is an API wallet of this main address (item 3, asked
    afresh, nothing cached); the main address is a main account in a verified mode (items 4–5). SAME_ACCOUNT (item 7)
    is the listener's (lib/accounts.bind_refusal on the add path). Every failure to ask refuses."""
    raw = [k for k in (env or {}) if isinstance(k, str) and k.upper().startswith("HYPERLIQUID")]
    got = {k.upper(): env[k] for k in raw}
    if len(raw) != len(_KEY_NAMES) or set(got) != set(_KEY_NAMES):
        return _refuse("INCOMPLETE_PAIR")
    main, key = got["HYPERLIQUID_API_KEY"], got["HYPERLIQUID_SECRET_KEY"]
    m = hl_sign._VAULT_MARK_RE.fullmatch(key) if isinstance(key, str) else None
    if not (isinstance(main, str) and _ADDR_RE.fullmatch(main) and m):
        return _refuse("BAD_FORMAT")
    main, agent = main.lower(), m.group(1).lower()
    if agent == main:
        return _refuse("MAIN_KEY")
    try:
        hl_sign._check_role(main, agent, IS_MAINNET, (agent, main, IS_MAINNET))
    except hl_sign.HlKeyRefused as e:
        return _refuse(_TAG_CODES.get(getattr(e, "tag", None), "UNKNOWN"))
    except Exception:
        return _refuse("UNKNOWN")
    return _main_refusal(main)
