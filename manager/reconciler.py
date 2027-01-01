import os, sys

# Before any other import, in the process itself (not when a test imports this file): the workspace folders come
# off sys.path and only lib/ is reachable from the workspace, through lib/secret_imports.py (audit 2026-11-19 M1).
# os is loaded at interpreter startup and runpy is imported only once the workspace is off sys.path.
# Same block in lib/president_worker.py, lib/capital_worker.py, lib/sinopac_worker.py, lib/touchance_quote.py,
# manager/reconciler.py, manager/flatten.py.
if __name__ == "__main__" and not __package__:
    _WS = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    _OWN = {os.path.normcase(os.path.realpath(d)) for d in (_WS, os.path.join(_WS, "lib"), os.path.join(_WS, "manager"))}
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.realpath(p or os.curdir)) not in _OWN]
    import runpy
    _imports = runpy.run_path(os.path.join(_WS, "lib", "secret_imports.py"))
    _imports["install"](_WS, _imports["SCRIPT_SIBLINGS"])

import contextlib, copy, functools, threading
import hashlib, importlib, json, logging, re, time
from datetime import datetime
from pathlib import Path

# One reconciler per exchange account on a machine with several (spec multi-account-per-host v3 §4.2):
# `--account <id>` is this process's account, set before any lib module computes its per-account paths.
_acct_args = ([i for i, a in enumerate(sys.argv) if i and (a == "--account" or a.startswith("--account="))]
              if __name__ == "__main__" else [])
if _acct_args:
    _i = _acct_args[0]
    _acct = (sys.argv[_i].split("=", 1)[1] if "=" in sys.argv[_i]
             else sys.argv[_i + 1] if _i + 1 < len(sys.argv) else "")
    if len(_acct_args) > 1 or not re.match(r"^[a-z0-9]{2,20}(__a[0-9]{1,3})?$", _acct):
        sys.stderr.write(f"reconciler: --account needs one account id, got {_acct!r}\n")
        sys.exit(2)
    os.environ["BLAVE_ACCOUNT"] = _acct

if not any(type(f).__name__ == "WorkspaceLibFinder" for f in sys.meta_path) and str(Path(__file__).parent.parent) not in sys.path:  # imported by a test; a run has the finder
    sys.path.append(str(Path(__file__).parent.parent))

from lib import events, guard, venue_errors, venue_traits

# half-updated workspace: an older lib/guard.py or lib/venue_traits.py (the update keeps one the user
# edited) has neither name — one exchange account per machine then; an account's process does not run
def _one_account_path(path, account=None):
    if account or os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/guard.py predates exchange accounts: this account's process cannot run on it")
    return path


p = getattr(guard, "p", None) or _one_account_path
def _one_account_venue_of():
    if os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/venue_traits.py predates exchange accounts: this account's process cannot run on it")
    return lambda v: v


venue_of = getattr(venue_traits, "venue_of", None) or _one_account_venue_of()
try:
    from lib.winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace
try:
    from lib.winreplace import load_json, read_retry
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def read_retry(read, *args, **kwargs):
        return read(*args, **kwargs)

    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)
from lib.portfolio import (reconcile, load_portfolio_config, strategy_amounts,
                           aggregate_portfolio)

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

POLL_INTERVAL  = 5    # seconds between polls
# minimum diff (account currency) to place an order; lib/portfolio's spot_scope / compute_diff
# defaults read the same constant
try:
    from lib.execute import RECONCILE_THRESHOLD as THRESHOLD
except ImportError:  # half-updated workspace (lib/execute.py not landed yet): the value it carries
    THRESHOLD = 10
MIN_ORDER_TTL_S = 60  # how long a symbol's venue minimum stays cached: the LOT
                      # is static for the session, its account-currency VALUE
                      # is not (it is the lot valued at mark). Shorter than the
                      # heartbeat on purpose — this dedupes the lookups WITHIN
                      # a round, it is not a cross-round cache
UNREACHABLE_EVENT_AFTER_S = 1800  # 讀持倉連續失敗(暫時性或認不得)這麼久 → exchange_unreachable 事件;
                                  # 狀態檔 reconciler.outage.long 同一個門檻(畫面不再講執行中)
# 一直讀不到也不 HALT:從 30 分鐘那則起每 2 小時再發一次 exchange_unreachable,minutes 帶累計時間,每一家都一樣
# (群益 Wei 11-09;所有交易所 Wei 12-15,平台從 30 分鐘那則起就是 P1)
UNREACHABLE_REPEAT_S = 7200
ACCOUNT_GUARD_PATH = p('state/venue_account.json')  # 帳戶守門:交易所帳號 id + 待確認
ACCOUNT_ID_READ_PATH = p('state/account_id_read.json')  # 最近一次帳號 id 讀取的結果,給平台看
OUTAGE_PATH = p('state/reconciler_outage.json')
KICK_PATH = p('state/execution/kick')
LAST_RECONCILE_PATH = p('manager/last_reconcile.json')  # 進行中的暫時性斷線(重啟後接續計時)
OUTAGE_STALE_S = 3600  # 存檔的最後一次失敗比這還舊 → 載入時丟掉(daemon 停過一陣子)
ROUND_ERROR_PATH = p('state/reconciler_round_error.json')  # 「這一輪沒跑完」那段的起點與講過幾次(重啟後接續)
ROUND_ERROR_GAP_S = 3600  # 隔這麼久沒再失敗 = 那段過了,下一次失敗重新講
ROUND_ERROR_STEPS_S = (0, 6 * 3600)  # 第一次、滿 6 小時;之後滿 24 小時起每 24 小時一則(同讀不到帳戶的級距)。不分錯誤種類
RECONCILE_EVERY_S = 300  # 定期心跳對帳:就算沒有任何 mtime 變動也要每 5 分鐘
                         # 對一次帳——斷鏈、金鑰失效、倉位漂移不能等下一次訊號
                         # 變動(可能一小時後)才被發現


_min_order_gate = {}  # symbol -> (expires_at, entry gate, reduce gate, whole-close gate)


def _symbol_threshold(symbol, reduce_only=False):
    """The reconcile gate for ONE symbol on ONE side.

    ENTRY legs: THRESHOLD, or the venue's own minimum order size when larger.
    venue_wiring._entry_qty rounds an entry half-up to a whole lot, so a gap
    under one lot buys a WHOLE lot and lands the position over target; the
    reduce leg that follows ceils to a whole lot and sells it back — on a
    coarse instrument (one BTC perp lot ≈ $78, against a flat gate of 10) that
    is a real buy/sell round trip every 300s, fees included. Gating entries at
    the venue's own minimum converges the leftover instead. Deliberately the
    ONE-LOT scale and not the half-lot rounding boundary: the boundary is not
    stable under a moving mark (a leftover of 0.53 lots would pass a half-lot
    gate and restart the churn).

    The 1.05 inside that minimum (lib.execute._venue_min_slice_usd) is there
    for THIS cache: the gate carries a mark up to MIN_ORDER_TTL_S old while the
    gap it judges is priced now. After a ceil-sell leaves the position 0.99
    lots short, a 2% rise inside the cache window would put the gap over a 1.0x
    gate — _entry_qty rounds it up to a whole lot, the next reduce ceils it
    back off, and the churn is back. Do not "simplify" it to 1.0 (pinned in
    tests/check_reconcile_threshold.py).

    REDUCE legs that leave part of the position (a shrink): THRESHOLD, or
    HALF a lot when larger. A leg that takes the WHOLE position off — target
    flat, or the close leg of a flip — never asks this function: lib.portfolio
    gates it at the flat THRESHOLD (`.flat` below, _close_threshold), see the
    end of this paragraph. The entry gate alone only shuts one direction of
    the churn — measured 2026-09-09 (uid 32321, 3 lots vs a $227 target): the
    mark drifted the position $10 over target, _reduce_qty ceiled that to a
    whole $79 lot, the flat gate let it through, and the resulting $69 gap was
    bought straight back. 442 real fills. Half a lot is the one value that
    converges on its own: an over-target under 0.5 lot is left alone; over it
    the ceil-sell leaves a gap of ceil(x) − x, i.e. < 1 lot, which is under the
    1.05-lot entry gate, so nothing buys it back. Anything ≥ one lot is fatal here: a
    position of exactly one lot could then not be closed or flipped AT ALL
    (the flat-10 rule this replaces was itself the fix for that P0), and any
    stale-mark buffer on top pushes toward that line — so none. 0.5 leaves a
    50% margin on a 60s-old mark. Under self_ledger a reduce leg is sized from
    the bot's own book and rounded to a lot (venue_wiring._book_reduce_qty), and
    the diff it is gated on is in the book's cost, not the mark — the gate is
    the same half lot, valued at the mark. That mismatch is why a whole-position
    close is NOT gated here: a one-lot book that more than doubled costs less
    than half a lot at the mark, so the signal said flat and no order went out,
    every round (N lots: mark/entry > 2N). Exempting it cannot bring the churn
    back — a full close leaves no ceil remainder, target 0 has no entry leg to
    buy it back, and a flip's entry leg is still gated at 1.05 lots. On an
    account-read book it changes nothing: a swap position is whole lots, always
    over half of one. A row of the bot's own book with a known quantity has no
    gate on its whole close at all (lib.portfolio._own_whole).
    Spot and a failed lookup stay on the flat THRESHOLD.

    The whole-position close gate itself (`.close`, _close_gate) is THRESHOLD
    less half a lot while a lot is under 2×THRESHOLD, else THRESHOLD. An entry
    rounds half-up to whole lots, so the smallest position the bot opens from a
    THRESHOLD-sized gap is about THRESHOLD − ½ lot: one Gate.io / OKX BTC
    contract (0.0001 BTC ≈ $8.4) out of a $10 gap. Gated at the flat
    THRESHOLD, that position — the bot's own — could never be closed. The gate
    compares the book's cost to a lot at today's mark, so the band runs to two
    lots' worth, not one: the same contract still closes after the mark rose
    past $10 a lot. It decides for a row without a known quantity, spot, and an
    account-read book; there, dust under the line is left alone.

    Native-unit rows (asset_spec.type futures_contracts / shares, capital) never
    reach here — lib.portfolio skips the account-currency threshold for them
    entirely. In account-read mode lib.portfolio also lays its drift band
    (max(5%, 2σ) of the target, same-side adjustments only) over both gates.
    """
    # asked once per symbol inside reconcile() (compute_diff), next to its drift-band fetch: the
    # progress stamp moves per symbol, so a long symbol loop is never read as a hang
    _progress()
    now = time.time()
    cached = _min_order_gate.get(symbol)
    if not (cached and cached[0] > now):
        try:
            from lib.execute import _venue_sizes_usd
            entry, lot_usd = _venue_sizes_usd(symbol, THRESHOLD)
        except Exception as e:
            # _venue_sizes_usd already degrades to the floor internally; this
            # only catches the import. Either way the fallback is the flat gate =
            # the behaviour before this function existed.
            logging.warning(f"[reconciler] venue minimum unavailable for {symbol} ({e})")
            entry, lot_usd = THRESHOLD, 0.0
        reduce = max(THRESHOLD, 0.5 * lot_usd)
        try:
            from lib.execute import _paper_tw_reduce_gate
            reduce = _paper_tw_reduce_gate(symbol, THRESHOLD) or reduce
        except ImportError:  # an older lib/execute.py
            pass
        cached = (now + MIN_ORDER_TTL_S, entry, reduce,
                  THRESHOLD - 0.5 * lot_usd if 0 < lot_usd < 2 * THRESHOLD else THRESHOLD)
        _min_order_gate[symbol] = cached
        _progress()
    return cached[2] if reduce_only else cached[1]


def _close_gate(symbol):
    """The gate for a leg that takes the WHOLE position off (lib.portfolio
    _close_threshold): see the end of _symbol_threshold's docstring. Never a
    size: what the close sells is the bot's own book quantity, floored to a lot
    (venue_wiring._book_reduce_qty), so a lower gate cannot reach the user's
    share."""
    _symbol_threshold(symbol, True)  # fills the cache
    return _min_order_gate[symbol][3]


# lib.portfolio.compute_diff records a gate for the workspace only when it is
# above the flat one; with both sides venue-scaled now, neither side IS the
# flat value any more, so the callable carries it. It is also the gate
# lib.portfolio applies to a whole-position close (_close_threshold).
_symbol_threshold.flat = THRESHOLD
_symbol_threshold.close = _close_gate


# ── 該不該對帳 ───────────────────────────────────────────────────────────────
# 這支 daemon 每輪先確認自己的前提,而不是靠外面把它停掉(level-triggered:
# 每輪重讀現況,不依賴收到某個事件)。實例 2026-09-09 uid 29026:web 解綁了
# 交易所,平台端 _stop_reconciler() 沒能確認停掉這支 daemon,於是它連續 16 小時
# 每 5 分鐘 raise 一次 "no officially-supported venue bound" 並各送一則 Telegram
# (190 則),而用戶正是刻意解綁的——那些通知沒有任何可採取的行動。
#
# 沒綁交易所 = 沒有可對帳的對象:跳過整輪(不讀持倉、不下單、不送通知),心跳照
# 打,重新綁定後下一輪自己恢復。這讓「daemon 還活著」從一天 288 則通知降級成
# 一支閒置 process,平台端停不停得掉不再是正確性問題。
#
# 刻意「只」擋沒綁 venue,不擋「amounts 全空」:把 下單設定 的金額設成 0 正是
# references/manager.md 教的平倉手法(「set the strategies' amounts to 0 from
# the web 下單設定 and let the reconciler close them」),擋掉會讓部位永遠關不掉。
_idle_logged = False


_CRED_ENV_RE = re.compile(r"^([A-Za-z0-9_]+)_(API_KEY|SECRET_KEY|PASSWORD|PASSPHRASE)$", re.I)


def _env_venue_ids():
    """Venue ids holding a credential pair in .env — the runtime's pair rule
    (runtime/command_listener._venue_cred_ids, which the workspace cannot
    import): a venue's own cred_env names first, then {ID}_API_KEY plus one of
    SECRET_KEY / PASSWORD / PASSPHRASE; BLAVE / ADMIN / DATA_* are never a venue."""
    from lib.venue_wiring import read_env
    sfx = {}
    for name in read_env():
        m = venue_traits.cred_env(name)
        if not m:
            r = _CRED_ENV_RE.match(name)
            m = (r.group(1), r.group(2)) if r else None
        if not m:
            continue
        vid, role = m[0].upper(), m[1].upper()
        if vid in ("BLAVE", "ADMIN") or vid.startswith("DATA_"):
            continue
        sfx.setdefault(vid.lower(), set()).add(role)
    return {v for v, s in sfx.items() if "API_KEY" in s and s & {"SECRET_KEY", "PASSWORD", "PASSPHRASE"}}


def _venue_bound():
    """這台機器現在有沒有綁著任何交易所/券商:.env 裡有那家的金鑰對,而且綁定
    manifest(manager/credentials.ui.json)讀得到時也列著那家。

    不用 detect_venue():它走 official_venues(),會跳過 venue_wiring._NON_AUTO
    ({sinopac, president, capital}),拿它當閘門會把只綁台灣券商的機器永遠鎖成
    閒置;而且多 venue 時每次呼叫都 log 一則 WARNING,這裡每 5 秒一輪。

    fail-closed(2026-10-13):沒連交易所的機器現在也每根 K 線重算訊號,所以「解綁
    時停不住、成員與路由留著」的對帳器不能靠訊號不動當保險——它手上可能還有
    台灣券商的登入快取。manifest 不在或壞掉就只看 .env;判斷
    途中出錯當沒綁、這輪空轉。已綁的機器不受影響:manifest 不在的舊機器 .env
    照樣有金鑰對。"""
    try:
        from lib.venue_wiring import _ui_bound_ids
        ids = _ui_bound_ids()
        account = os.environ.get("BLAVE_ACCOUNT")
        if ids is not None and account:
            # its view names its keys by the venue (binance__a3 → BINANCE_*); its own id must be listed, a TW broker's bare id too
            v = venue_of(account)
            ids = {v} if account in ids or (venue_traits.has(venue_of(account), "hand_wired") and v in ids) else set()
        env = _env_venue_ids()
        return bool(env if ids is None else env & ids)
    except Exception as e:
        logging.warning(f"[reconciler] venue check failed ({e}) — idling this round")
        return False


def _account_halt_path():
    account = os.environ.get('BLAVE_ACCOUNT')
    return guard.account_halt_path(account) if account else None


def _active_state_mtimes():
    """{strategy: state.json mtime} for funded strategies, plus the config
    itself — a reconcile is due when a SIGNAL moved or when the user changed
    the AMOUNTS (下單設定儲存); watching only state.json would leave a new
    allocation sitting unapplied until the next strategy tick."""
    mtimes = {}
    cfg_path = 'manager/portfolio_config.json'
    if os.path.exists(cfg_path):
        mtimes['__config__'] = os.path.getmtime(cfg_path)
    # HALT tripping/clearing must also trigger a round: 啟動下單 clears the
    # flag and the user expects orders within seconds, not at the next tick.
    # an account's own pause too (lib/guard two layers): its 啟動 must start a round the same way
    for key, halt_path in (('__halt__', guard.HALT_PATH), ('__halt_account__', _account_halt_path())):
        mtimes[key] = os.path.getmtime(halt_path) if halt_path and os.path.exists(halt_path) else 0
    # an async execution (TWAP/custom, lib.execute) touches this on completion
    # so the residual gap converges within one poll, not the 5-min heartbeat
    kick_path = KICK_PATH
    mtimes['__execution__'] = os.path.getmtime(kick_path) if os.path.exists(kick_path) else 0
    for name, amt in strategy_amounts().items():
        if amt <= 0:
            continue
        path = f'strategies/{name}/state.json'
        if os.path.exists(path):
            mtimes[name] = os.path.getmtime(path)
    return mtimes


# ── Capital (群益) hand-wired path ───────────────────────────────────────────
# TW brokers are excluded from lib.venue_wiring's auto-wire (_NON_AUTO) because
# the data shape differs from every crypto venue: LOTS not account-currency
# notional, buy/sell not long/short, and the resolved contract code (TM2608)
# differs from the order alias (TM0000) sent on the wire. This block converts
# between the two and activates ONLY when a strategy in portfolio_config
# routes to "capital" (get_positions) / the order carries exchange="capital"
# (place_order) — every other machine (crypto exchanges, the overwhelming
# majority of the fleet) falls straight through to the auto-wire calls below,
# completely untouched.
#
# capital_symbol / resolved_prefix derive MECHANICALLY from the strategy's
# SYMBOL (references/capital-broker.md Step 8) — not user config, so this
# table is read-only fact, not a per-deployment setting. Only TM0000 ->
# TM2608 is LIVE-VERIFIED (2026-08-14); TX00/MTX00's resolved-code prefix is
# inferred from the same alias-stripping convention and unverified — confirm
# on the first live TXF/MXF capital order and update this comment.
# contract_value is kept for reference/parity with the asset_specs table
# (capital-broker.md Step 8) — no longer read by this module: 2026-08-14 lots
# are stored/compared directly (see _capital_get_positions), so no code path
# here converts lots <-> TWD notional anymore.
_CAPITAL_FUTURES_SPEC = {
    "TXF": {"capital_symbol": "TX00",   "resolved_prefix": "TX",  "contract_value": 200},
    "MXF": {"capital_symbol": "MTX00",  "resolved_prefix": "MTX", "contract_value": 50},
    "TMF": {"capital_symbol": "TM0000", "resolved_prefix": "TM",  "contract_value": 10},
}
# 台指選擇權 (monthly TXO, Wednesday weeklies TX1/TX2/TX4/TX5, Friday
# weeklies TXU/TXV/TXX/TXY/TXZ): root + strike + month
# letter (A-L call, M-X put) + year digit, e.g. TXO22000J6. Only these are
# safely ignorable; any other TX/MTX/TM row may be a futures contract in a
# resolved format we haven't seen (TX/MTX are unverified, see above).
_CAPITAL_OPTION_RE = re.compile(r"^TX[O1245UVXYZ]\d{3,6}[A-X]\d$")

# reconcile()'s account-currency THRESHOLD is meaningless for lot-scale
# diffs — capital rows skip it entirely (lib.portfolio.compute_diff) — so
# _capital_place_order's round-half-up is the only minimum-order gate for
# capital: a diff under half a lot rounds to 0 and places nothing.


# ── Capital Read-Your-Writes guard ──────────────────────────────────────────
# Race (found live 2026-08-14): lib/capital_worker.py refreshes
# state/capital_account.json every 60s; force_next re-reconciles within 5s of
# a fill. A round landing in that gap reads the PRE-order snapshot, sees the
# position unchanged, and re-sends the same order (margin happened to reject
# the duplicate that day — not a backstop to rely on). lib/order_capital marks
# every 群益 futures order on this machine (lib.capital_vault.mark_order_sent —
# reconciler, flatten and scripts alike); _capital_get_positions re-reads that
# mark every round and refuses a snapshot whose read did not start settled
# after it. Read every round, not once at import: a flatten in another process
# kicks this reconciler right after its closes.


class CapitalCacheLagError(Exception):
    """state/capital_account.json has not yet been refreshed since this
    machine's last capital order — a Read-Your-Writes guard, NOT a
    connectivity failure. Must not open an outage (see _on_read_failure) or be
    treated as a "state consumed" round in the main loop (see __main__)."""


def _capital_check_snapshot_caught_up(query_started_at):
    """Raise iff a capital order was sent on this machine and the worker's
    last read did not START at least capital_vault.ORDER_SETTLE_S after it.
    The query start, not the write time (read_at): a read begun before the
    order and written after it still shows the old open interest. No-op when
    no order was ever marked — the normal, overwhelming-majority-of-rounds
    path is untouched.

    Ordering contract (caller): call this AFTER the snapshot's own
    freshness/ok check (lib.account_capital._read_snapshot, raised inside
    get_positions()) has already passed — otherwise a genuinely dead worker
    would trip this guard forever instead of surfacing as the real stale-
    snapshot error that counts toward auto-halt."""
    from lib.capital_vault import ORDER_SETTLE_S, last_order_at
    last = last_order_at()
    if last and query_started_at < last + ORDER_SETTLE_S:
        raise CapitalCacheLagError(
            f"群益部位快取尚未跟上最近一次下單(快取查詢開始於 {query_started_at:.0f}"
            f",下單於 {last:.0f},需晚 {ORDER_SETTLE_S} 秒)—— 本輪跳過,等下一輪快取更新")


def _hand_wired_routed():
    """One-machine-one-venue (AGENTS.md § Broker Onboarding): the hand-wired
    venue (lib.venue_traits) this machine is bound to — the bind manifest's,
    else the one a strategy in portfolio_config["exchanges"] routes to
    (lib.venue_wiring.hand_wired_venue) — or None: the signal get_positions()
    uses to pick that venue's own block over the crypto auto-wire
    (get_positions takes no per-call venue argument)."""
    from lib.venue_wiring import hand_wired_venue
    return hand_wired_venue()


# the pre-extraction name: a user-kept older manager/seed_ledger.py still calls it
_is_capital_routed = _hand_wired_routed


def _capital_get_positions(claim=False):
    """Actual capital futures positions as {symbol: {'side':'long'|'short',
    'size': lots}} — 'size' is a LOT COUNT (2026-08-14: lots stored/compared
    directly end-to-end, no price round-trip — see references/manager.md §
    amounts semantics; the old lots->TWD->lots conversion introduced rounding
    error whenever the index moved between the state.json snapshot and this
    read, e.g. a constant 1-lot signal like tmf_always_hold could drift off 1
    lot for no reason other than the index ticking). Reads EVERY open futures
    position on the account (not just currently-configured strategies) so
    removing a strategy from portfolio_config still generates a close order —
    futures parity with lib.venue_wiring.spot_scope's exit-on-removal
    behaviour. Error contract unchanged: any failure (worker down/stale
    snapshot) PROPAGATES — never catch-and-return {} (see get_positions
    docstring).

    Read-Your-Writes guard (2026-08-14): after the snapshot's own freshness
    check passes, also refuses a snapshot whose read did not start settled
    after this machine's last capital order (_capital_check_snapshot_caught_up)
    — raises CapitalCacheLagError in that post-order window instead of
    returning stale positions. `claim`: a reconcile round's read — parked sends
    (_capital_claim_pending) are settled against it before the book is read."""
    from lib import account_capital
    from lib.account_capital import get_positions as _acct_positions, get_query_started_at
    from lib.order_capital import CAPITAL_FUT_RE
    from lib.portfolio import book_months
    raw = _acct_positions({})  # env unused — reads state/capital_account.json
    _capital_check_snapshot_caught_up(get_query_started_at())
    if claim:
        _capital_claim_pending(get_query_started_at())
    # the contract months the bot's book holds per root: a month it does not hold
    # is the user's and stays out of the read (None = no book, a guessed month or
    # an account lib without contract_month: every month counts, as before).
    contract_month = getattr(account_capital, 'contract_month', None)
    owned_by_root = book_months(venue_traits.CAPITAL) if contract_month else None
    contract_month = contract_month or (lambda _code: None)
    net, months, by_month, manual, manual_by_root = {}, {}, {}, [], {}
    for resolved_sym, pos in raw.items():
        # Anchored root+YYMM: a TX-prefixed option row (TXO22000J6) must never
        # count as an actual TXF position — the diff would send a real 大台 order.
        sym = str(resolved_sym).strip().upper()
        m = CAPITAL_FUT_RE.match(sym)
        root = m.group(1) if m else None
        if not m and sym.startswith(("TX", "MTX", "TM")) and not _CAPITAL_OPTION_RE.match(sym):
            # Could be a real TXF/MXF position in an unseen format; ignoring it
            # would read as flat and re-enter on top. Fail the read (same path
            # as a stale snapshot) so nothing trades on it.
            raise RuntimeError(f"capital: unrecognized 群益 position code {sym!r} (not a "
                               f"TXF/MXF/TMF contract or TX option) — trading paused so "
                               f"it isn't mistaken for a futures position. Close or handle "
                               f"this position in the 群益 trading app, or contact support; "
                               f"resuming before that pauses again.")
        for canon, spec in _CAPITAL_FUTURES_SPEC.items():
            if root == spec['resolved_prefix']:
                # account_capital.get_positions() already normalizes to
                # 'long'/'short' (account_TEMPLATE.py's contract, fixed
                # 2026-08-14 alongside this call site — pos['side'] is NOT
                # 'buy'/'sell' here; do not re-translate or long positions
                # silently read as short).
                # Two months of one root (TM2610 + TM2611 across a roll) are
                # signed-summed, not overwritten: every order goes out on the
                # near-month alias and moves the root's net by its size
                # whichever month it resolves to, so net is what the account-read
                # diff and account_guard_decide must see (capital is hand-wired:
                # venue_wiring's self_ledger short check never reads it).
                if pos.get('side') not in ('long', 'short'):
                    raise RuntimeError(f"capital: position {sym!r} has side "
                                       f"{pos.get('side')!r}, expected long/short — "
                                       f"trading paused rather than guess its direction")
                size = float(pos['size'])
                signed = size if pos['side'] == 'long' else -size
                ym = contract_month(sym)
                owned = (None if owned_by_root is None
                         else owned_by_root.get(canon, set()))
                if owned is not None and ym not in owned:
                    manual.append((sym, signed))
                    manual_by_root.setdefault(canon, {})[ym] = (
                        manual_by_root.get(canon, {}).get(ym, 0.0) + signed)
                    break
                net[canon] = net.get(canon, 0.0) + signed
                months.setdefault(canon, []).append(sym)
                by_month.setdefault(canon, {})[ym] = by_month.get(canon, {}).get(ym, 0.0) + signed
                break
        else:
            logging.warning(f"[reconciler/capital] position {resolved_sym!r} matched no "
                            f"TXF/MXF/TMF futures contract (root + YYMM) — ignored "
                            f"(TX option or non-index product)")
    for canon, syms in months.items():
        if len(syms) > 1:
            # The alias only reaches the near month: a far leg (and a
            # calendar spread netting to 0) can't be closed from here until
            # it becomes the near month.
            logging.warning(f"[reconciler/capital] {canon} held in several contract months "
                            f"{sorted(syms)} — reading net {net[canon]:+g} lots")
    out = {
        canon: {'side': 'long' if n > 0 else 'short', 'size': abs(n), 'exchange': venue_traits.CAPITAL,
                'months': {m: q for m, q in by_month[canon].items() if m and q}}
        for canon, n in net.items() if n != 0
    }
    _note_manual_months(venue_traits.CAPITAL, manual, manual_by_root, lambda: _every_month(manual_by_root))
    return out


_manual_noted = set()


def _note_manual_months(venue, rows, by_root=None, outside=None):
    """A held contract month the bot's book does not hold is the user's: left
    out of the read. Audited once per (contract, lots) per process
    (`manual_month_excluded`). notifications.md has no event type for it yet —
    a P2 candidate, so it is the audit line only. `by_root` ({root: {month:
    lots}}) also goes to lib.portfolio so a reduce leg can tell "the account
    holds this root only in months the book does not" from a manual close.
    `outside`: a function giving {root: signed lots}, of those the page shows as the user's own
    (_every_month / _calendar_months); display only, so nothing it raises reaches the round."""
    from lib import portfolio
    note = getattr(portfolio, 'note_manual_read', None)
    if note:
        note(venue, by_root or {})
    try:
        note_outside = getattr(portfolio, 'note_outside_read', None)   # not in an older lib/portfolio
        if note_outside and outside:
            note_outside(venue, outside())
    except Exception as e:
        logging.warning(f"[reconciler] {venue}: the user's own lots were not noted for the page ({type(e).__name__}: {e})")
    for code, lots in rows:
        if (venue, code, lots) in _manual_noted:
            continue
        _manual_noted.add((venue, code, lots))
        logging.warning(f"[reconciler] {venue} {code} {lots:+g}: a contract month the bot's book "
                        f"does not hold — the user's, left out of the read and never traded")
        guard.audit('manual_month_excluded', venue=venue, contract=code, lots=lots)


def _every_month(by_root):
    """群益: its account read counts every month of a root, so every month left out."""
    return {root: sum(months.values()) for root, months in by_root.items()}


def _calendar_months(rows):
    """統一, 永豐, 富邦: of the rows left out, the months their account read counts by the calendar — not a far month, a
    settled one or one that cannot be told. {} when a row does not say (an older account lib)."""
    out = {}
    for r in rows:
        if 'calendar' not in r:
            return {}
        if r['calendar'] in ('bot', 'pending'):
            out[r['root']] = out.get(r['root'], 0) + r['net']
    return out


# ── Taiwan futures session gates (lib/tw_clock) ───────────────────────────────
# An entry goes out only inside the regular session on a checked clock: a pre-open
# market IOC is queued to the open, read as "not filled" and sent again every round
# (+110 lots simulated from a 5-lot target). A close waits only while the broker takes
# no order at all (13:45–14:51, 05:00–08:31, weekends): sent then it is refused, and
# sent again every round with a login of its own. A pre-open close goes. Both read the
# clock checked against the api's (the machine's own when not measured, said once — Wei),
# and the order lib's window reads the same clock for closes.
_entry_wake_at = None  # machine epoch of the next open / pre-open an order is waiting for (main loop)
_clock_noted = None    # the band ('off' / 'far' / 'far_halt') this process last told the user about


def _wake_at(at):
    global _entry_wake_at
    _entry_wake_at = at if _entry_wake_at is None else min(_entry_wake_at, at)


_settle_held = {}   # symbol -> epoch its orders go again
_stop_waits = set()   # symbols whose entry this round left for after their stops


def _held_for_settlement(symbol, signed_diff, reduce_only):
    """True = the venue takes no order now, around its funding settlement or before an entry whose way is not clear yet
    (lib.execute.settle_hold_until, entry_hold_until): nothing of this
    symbol is sent, an in-flight entry the other way is stopped, and the main loop is woken a second after the window
    for a round on fresh signals. Not an order error. Once a leg was held, the symbol's next one is too: a flip whose
    close was held must not open the other side."""
    try:
        from lib.execute import entry_hold_until, settle_hold_until, stop_opposite_entry
    except ImportError:  # a lib.execute from before settlement windows
        return False
    until = settle_hold_until(symbol, reduce_only)
    if until is None and not reduce_only:
        until = entry_hold_until(symbol)
    if until is not None:
        _settle_held[symbol] = until + 1
    if time.time() >= _settle_held.get(symbol, 0):
        _settle_held.pop(symbol, None)
        if reduce_only or not _stops_first(symbol):
            return False
        _stop_waits.add(symbol)   # _after_settlement says when to look again: the stops' pass of this round comes first
        logging.info(f"[reconciler] {symbol} {signed_diff:+.2f} waits for Blave's stop there to follow first, the settlement is just over")
        return True
    stop_opposite_entry(symbol, signed_diff)
    _wake_at(_settle_held[symbol])
    logging.info(f"[reconciler] {symbol} {signed_diff:+.2f} waits for the funding settlement, or for what an earlier stop of Blave's did")
    return True


def _settles_here():
    """Whether a venue bound here takes no order around its funding settlements."""
    return any(venue_traits.has(venue_of(v), "settle_window") for v in _env_venue_ids())


def _stops_first(symbol):
    try:
        from lib import venue_wiring
        return _settles_here() and venue_wiring.stops_first(symbol)
    except Exception as e:   # a half-updated lib, or its times do not read: the entry goes as before
        logging.warning(f"[reconciler] {symbol}: whether a stop goes first is not known ({type(e).__name__}: {e})")
        return False


SETTLE_AGAIN_S = 20        # a round after a settlement that did not come to its end is tried again after this
SETTLE_AGAIN_FOR_S = 600   # … for this long, then at the heartbeat's pace
_settle_due = None         # when the settlement is over that a round is owed for, until one came to its end
_stops_passed = True       # the last pass of the stops came to its end, each of them at the book


def _after_settlement(done):
    """The end of every round, of one that failed too. A stop, an unknown order or an entry that ran into a funding settlement is not left to the
    heartbeat: a round is due a second after it, and again every SETTLE_AGAIN_S until one came to its end, the stops' pass included, with no order
    of unknown outcome left. Not while orders are held (the user's pause, a rejected key): 啟動下單 starts a round."""
    global _settle_due
    waits = list(_stop_waits)
    _stop_waits.clear()
    if waits:
        _wake_at(time.time() + (1 if done and not all(map(_stops_first, waits)) else SETTLE_AGAIN_S))
    try:
        if _settle_due is None and not _settles_here():
            return
        from lib import execute, venue_wiring
        at = venue_wiring.settled_at(set(_settle_held) | execute.ended_for_settlement())
        now = time.time()
        _settle_due = at or _settle_due
        if _settle_due is None:
            return
        if now < _settle_due:
            _wake_at(_settle_due + 1)
        elif guard.halted() or now - _settle_due > SETTLE_AGAIN_FOR_S or done and _round_at >= _settle_due and not venue_wiring._parked_symbols():
            _settle_due = None
        else:
            _wake_at(now + SETTLE_AGAIN_S)
    except Exception as e:
        logging.warning(f"[reconciler] round after the settlement not planned ({type(e).__name__}: {e})")


_read_asked = {}   # {venue: when a read was last asked for}


def _look_again(venue, until, close=True):
    """Wake the loop for a parked order that a read begun at `until` or later settles. 永豐 reads every 5 minutes (15 past
    QUERY_SOFT), so for a close it is asked for that read: once, and again only when none has come in 5 minutes. The others
    read every minute."""
    now = time.time()
    if now < until:
        return _wake_at(until + 1)
    if close and venue == venue_traits.SINOPAC and (_read_asked.get(venue, 0.0) < until or now - _read_asked[venue] >= 300):
        _read_asked[venue] = now
        try:
            from lib import order_sinopac
            order_sinopac._request_snapshot_refresh(close=True)
        except Exception as e:   # a half-updated lib: the scheduled read, as before
            logging.warning(f"[reconciler/{venue}] read not asked for ({type(e).__name__}: {e})")
        return _wake_at(now + 5)
    if now - until < 600:   # past that no read is due (the market is shut): the heartbeat looks
        _wake_at(now + (15 if now - until < 90 else 60))


def _read_began(venue, quiet=False):
    """When the account read in hand began; not known: now (`quiet`: None, and not logged)."""
    import importlib
    try:
        return float(importlib.import_module(f'lib.account_{venue_of(venue)}').get_query_started_at())
    except Exception as e:
        if quiet:
            return None
        logging.warning(f"[reconciler/{venue}] when the account was read is not known ({type(e).__name__}: {e})")
        return time.time()


def _tw_close_held(sym, venue):
    """True = this TW futures close waits for the broker's next pre-open (logged only: not an
    error, nothing sent); the main loop is woken then. Not measured (fewer than KEEP samples, or
    past SKEW_MAX_S): held on the machine's own clock, and said once (P1 tw_clock_unchecked, HALT
    or not) — a clock hours off would otherwise hold a stop in the session unseen. Unmeasured, it
    first asks the api once (tw_clock.probe) and holds only if that still measures nothing."""
    try:
        from lib import tw_clock
        halted = guard.halted()
        hold = tw_clock.close_hold()
        if tw_clock.skew() is None and _probe(tw_clock):  # not measured at all: ask before either clock decides (as flatten)
            hold = tw_clock.close_hold()
        if not halted:  # under HALT no close goes but close-all's leg: the entry words don't fit
            _clock_episode(sym, venue, tw_clock)
        unchecked = tw_clock.skew() is None
    except (ImportError, AttributeError):  # half-updated workspace: closes go, as before
        return False
    if hold is None:
        return False
    if unchecked:
        _unchecked_close_note(sym, venue, tw_clock, halted)
    _wake_at(hold['until'])
    from datetime import datetime
    at = datetime.fromtimestamp(hold['until'], tw_clock.TAIPEI).strftime('%a %H:%M')
    logging.info(f"[reconciler/{venue}] {sym}: close waits — the broker takes no order until {at}")
    return True


START_WAIT_S = 180   # what a close waits at most, from the first round it was held, for a read that began since the start
_start_waits = {}   # {symbol: [the start, when its close was first held, the round that last asked]} (_start_close_held)
_round_began = None   # when the account read this round goes by began (get_positions)


def _start_wait(sym, at, now):
    """When `sym`'s close was first held since the start at `at`; this round asks for it too."""
    wait = _start_waits.get(sym)
    if not wait or wait[0] != at:
        wait = _start_waits[sym] = [at, now, None]
    wait[2] = _round_no
    return wait[1]


def _start_close_held(sym, venue):
    """True = this close waits: trading was started again (啟動下單), and the read this round goes by began before that plus the settle
    wait. The user is told to pause and close by hand, and an older read still shows the bot's lots: the close would sell the user's own.
    However long after the start: 永豐 is read every 5 or 15 minutes, and not at all past QUERY_HARD, unless a close asks. A read since
    shows them gone, and portfolio.follow_account leaves them out. Entries do not wait. No such read in START_WAIT_S: it goes by the
    read there is, or a stop would wait for a broker that does not answer."""
    at, now = _resumed_at(), time.time()
    if at is None or now < at:
        return False
    import importlib
    until = at + getattr(importlib.import_module(f'lib.{venue_of(venue)}_vault'), 'ORDER_SETTLE_S', 20)
    if (_read_began(venue) if _round_began is None else _round_began) >= until:
        return False
    first = _start_wait(sym, at, now)
    if now - first >= START_WAIT_S:
        return False
    _closes_deferred.add(sym)   # a flip's entry waits with it
    _look_again(venue, until)
    _wake_at(min(first + START_WAIT_S, now + 15))   # _look_again wakes for no read long after `until`
    logging.info(f"[reconciler/{venue}] {sym}: close waits for a read begun since trading was started again — the user may have closed it by hand")
    return True


def _start_waits_over():
    """After a round that ran through: a close it did not ask for is not wanted any more, and the next one has START_WAIT_S of its own.
    Not after a skipped round, or a stop would wait anew each time. One lib.portfolio held back itself for a read has been waiting
    as well: the two waits are one, not one after the other."""
    from lib import portfolio
    held = getattr(portfolio, 'closes_held', None)   # a half-updated lib
    at = _resumed_at() if held else None
    if at is not None:
        for sym in held:
            _start_wait(str(sym).upper(), at, time.time())
    for k in [k for k, w in _start_waits.items() if w[2] != _round_no]:
        del _start_waits[k]


def _tw_halt_close_held(sym, venue):
    """True = a close under HALT waits for the regular session. Since 0.1.54 no close leg goes
    out under HALT (a 0.1.53 deferred close-all is dropped, lib.portfolio._drop_tw_deferred); kept
    one more version as the last gate against a pre-open close queued at the broker."""
    if not guard.halted():
        return False
    try:
        from lib import tw_clock
        until = tw_clock.queued_until()
        if tw_clock.skew() is None and _probe(tw_clock):
            until = tw_clock.queued_until()
        unchecked = tw_clock.skew() is None
    except (ImportError, AttributeError):
        return False
    if until is None:
        return False
    if unchecked:  # the open read off this machine's own clock
        _unchecked_close_note(sym, venue, tw_clock, True)
    _wake_at(until)
    logging.info(f"[reconciler/{venue}] {sym}: close-all's close waits for the open")
    return True


def _gross(tw_clock):
    return getattr(tw_clock, 'gross_skew', tw_clock.skew)()


def _probe(tw_clock):
    """No measurement at all: one on-demand sample (rate-limited in tw_clock.probe). True = a reply
    was noted, so the caller reads the clock again. Past SKEW_MAX_S is measured: no request."""
    if _gross(tw_clock) is not None:
        return False
    return bool(getattr(tw_clock, 'probe', lambda: False)())


CLOCK_REPEAT_S = 3600  # the platform's cooldown for these rows (api agent_events p1_cooldown_s)
_last_said = (None, 0.0)


def _say_again(band):
    """False = `band` is the row this process wrote last, under CLOCK_REPEAT_S ago: samples
    flickering in and out of a measurement end and start a spell, and say nothing new. Stamps it
    otherwise."""
    global _last_said
    now = time.time()
    if _last_said[0] == band and now - _last_said[1] < CLOCK_REPEAT_S:
        return False
    _last_said = (band, now)
    return True


def _clock_episode(sym, venue, tw_clock):
    """One P1 row per band of a clock past SKEW_BLOCK_S, from whichever leg sees it first — a
    stop-out round has no entry; a change of band is a new row. Up to SKEW_MAX_S ('off') closes run
    on the corrected clock (clock_skew_hold, whose platform copy says closes go); past it ('far')
    closes run on this machine's clock (tw_clock_unchecked, carrying the machine's sentence)."""
    global _clock_noted, _unchecked_noted
    g = _gross(tw_clock)
    if g is None:
        if _clock_noted is not None:  # not back within SKEW_BLOCK_S: no longer measured
            logging.warning(f"[reconciler/{venue}] clock samples gone — not measured, entries read this machine's clock")
            _clock_noted = None
        return
    _unchecked_noted = False  # samples again: the next unchecked spell is a new episode
    if abs(g) <= tw_clock.SKEW_BLOCK_S:
        if _clock_noted is not None:
            logging.info(f"[reconciler/{venue}] clock back within {tw_clock.SKEW_BLOCK_S} s of the api's — entries resume")
            guard.audit('entry_clock_resumed', venue=venue)
            _clock_noted = None
        return
    band = 'far' if abs(g) > tw_clock.SKEW_MAX_S else 'off'
    if _clock_noted == band:
        return
    _clock_noted = band
    guard.audit('order_denied_clock', venue=venue, symbol=sym, skew=round(g, 1))
    if not _say_again(band):
        return
    from lib.portfolio import _record_order_error
    if band == 'far':
        _record_order_error(sym, venue, f"這台電腦的時鐘{tw_clock.skew_words(g)}。台指期新倉暫停，"
                                        f"平倉要等它顯示開盤才送。打開系統的自動設定時間就會恢復。",
                            extra={'kind': KIND_CLOCK_UNCHECKED, 'clock': 'far'})
    else:
        _record_order_error(sym, venue, f"這台電腦的時鐘{tw_clock.skew_words(g)}。台指期新倉先暫停，"
                                        f"平倉照常。打開系統的自動設定時間就會恢復。",
                            extra={'kind': KIND_CLOCK_HOLD})


_unchecked_noted = False  # a close held on an unmeasured clock was said this spell (cleared by a measurement)


def _unchecked_close_note(sym, venue, tw_clock, halted):
    """A close held on this machine's own clock (skew() not known): one P1 row per spell.
    Not measured: said here, HALT or not. Past SKEW_MAX_S: _clock_episode says it outside HALT;
    under HALT (no entry goes anyway) this row says the close only, once — a 'far' row said
    before the HALT already covers it."""
    global _unchecked_noted, _clock_noted
    g = _gross(tw_clock)
    from lib.portfolio import _record_order_error
    if g is None:
        if _unchecked_noted:
            return
        _unchecked_noted = True
        guard.audit('close_held_unchecked_clock', venue=venue, symbol=sym)
        if not _say_again('unmeasured'):
            return
        _record_order_error(sym, venue, "量不到這台電腦的時鐘準不準。台指期平倉要等它顯示開盤才送。"
                                        "請打開系統的自動設定時間。",
                            extra={'kind': KIND_CLOCK_UNCHECKED, 'clock': 'unmeasured'})
    elif halted and abs(g) > tw_clock.SKEW_MAX_S and _clock_noted not in ('far', 'far_halt'):
        _clock_noted = 'far_halt'
        guard.audit('close_held_unchecked_clock', venue=venue, symbol=sym, skew=round(g, 1))
        if not _say_again('far_halt'):
            return
        _record_order_error(sym, venue, f"這台電腦的時鐘{tw_clock.skew_words(g)}。"
                                        f"台指期平倉要等它顯示開盤才送。請打開系統的自動設定時間。",
                            extra={'kind': KIND_CLOCK_UNCHECKED, 'clock': 'far_halt'})


def _clock_round():
    """Each round: a measured clock ends the unmeasured spell — also when no TW futures leg ran in
    between to see it. The next spell's row is still subject to _say_again."""
    global _unchecked_noted, _clock_noted
    if not _unchecked_noted and _clock_noted != 'far_halt':
        return
    try:
        from lib import tw_clock
        g = _gross(tw_clock)
        if g is not None:
            _unchecked_noted = False
        # under HALT _clock_episode does not run: a clock back under SKEW_MAX_S ends the 'far_halt' spell here
        if _clock_noted == 'far_halt' and (g is None or abs(g) <= tw_clock.SKEW_MAX_S):
            _clock_noted = None
    except Exception:  # half-updated workspace: the flag stays, at worst one note too few
        pass


def _tw_entry_held(sym, venue):
    """True = this TW futures entry waits (logged, a P1 row once per clock episode)."""
    try:
        from lib import tw_clock
    except ImportError:
        return False
    hold = tw_clock.entry_hold()
    # about to send on an unmeasured clock, or held for 1–2 samples hours off (not said yet): ask first
    if (hold is None or hold['why'] == 'clock') and _probe(tw_clock):
        hold = tw_clock.entry_hold()
    _clock_episode(sym, venue, tw_clock)
    if hold is None:
        return False
    if hold['why'] == 'session':
        _wake_at(hold['until'])
        logging.info(f"[reconciler/{venue}] {sym}: entry waits for the regular session")
        return True
    logging.warning(f"[reconciler/{venue}] {sym}: entry held — this clock is {hold['skew']:+.0f} s off the api's")
    return True


def _capital_place_order(symbol, signed_diff, asset_spec=None, reduce_only=False):
    """place_order body for a capital-routed order (exchange == 'capital').
    signed_diff is a LOT COUNT (2026-08-14: amounts[strategy] for
    futures_contracts strategies IS lots — see lib/portfolio.strategy_amounts
    — so aggregate_portfolio's target/actual are already lots and no
    lots<->TWD conversion is needed here): > 0 buy, < 0 sell. Calls
    lib.order_capital.place_futures_market_order — never hand-write SKCOM
    calls (references/capital-broker.md).

    Rounding: round-half-up the lot magnitude (Wei 2026-08-14 — fixed a bug
    where floor-then-reject-under-1-lot made the [0.5, 1.0) diff band never
    trade: it passed a >=0.5 gate but then floored to 0 and was rejected
    anyway, so a vol-scaled/fractional capital target could sit forever
    without crossing a whole lot). math.floor(raw_lots + 0.5) is used
    instead of Python's round() because round() does banker's rounding
    (0.5 ties go to even, i.e. down to 0 here) — the opposite of what's
    wanted. A diff below 0.5 lots still rounds to 0 and correctly places
    nothing.

    NOTE: this is the diff-execution gate only. It is unrelated to the
    separate, deliberately floor/round-down convention used for crypto
    futures contract-quantity sizing (e.g. lib/order_binance.py,
    lib/order_okx.py, lib/order_bingx.py's _floor_to_step) — that
    "never risk more than intended" convention is untouched by this fix."""
    import math
    from lib.order_capital import place_futures_market_order

    spec = _CAPITAL_FUTURES_SPEC.get(str(symbol).upper())
    if not spec:
        raise RuntimeError(f"capital: {symbol!r} is not a supported TW futures symbol "
                           f"(TXF/MXF/TMF only — securities reconciliation is not wired)")
    configured_alias = (asset_spec or {}).get('capital_symbol')
    if configured_alias not in (None, spec['capital_symbol']):
        raise RuntimeError(
            f"capital: {symbol} portfolio_config asset_spec.capital_symbol="
            f"{configured_alias!r} disagrees with the documented alias "
            f"{spec['capital_symbol']!r} (capital-broker.md Step 8) — fix portfolio_config")

    raw_lots = abs(signed_diff)
    lots = math.floor(raw_lots + 0.5)  # round-half-up; NOT round() (banker's rounding)
    if lots < 1:
        return False  # below half a lot — nothing to trade

    action = 'buy' if signed_diff > 0 else 'sell'
    intent = 'reduce' if reduce_only else 'entry'
    root = str(symbol).upper()
    unread = False
    try:
        row = _parked(CAPITAL_PENDING_PATH).get(root)
    except PendingUnreadable as e:
        # unknown whether lots are parked: entries wait, closes go — but for a row held here, or a send that may
        # still fill (_unread_close_held)
        unread = True
        row = _rows_outside(CAPITAL_PENDING_PATH).get(root) or {'legs': []}
        _note_capital_pending_unreadable(root, e)
    if reduce_only and any(l.get('queued_until') or (l.get('broker_ack') and l.get('intent') == 'reduce') or _close_short(l)
                           for l in (row or {}).get('legs') or []):
        # sNewClose=2: a second close while the first may sit queued to the open opens the other
        # side — 統一's broker refuses that over-close (9868), 群益's does not. So a close 群益 took
        # without reporting it holds the next close too, until the claim settles the row (at most
        # QUEUED_HOLD_S; CLOSE_HOLD_S when 群益 said nothing or reported a part): a stop is late by that much when only the
        # report was lost (Wei 11-05, D3; 12-26)
        logging.info(f"[reconciler/capital] {root}: close of {lots} waits — the close sent before is "
                     f"not reported yet and may be queued at the broker")
        return False
    if reduce_only and unread and _unread_close_held(CAPITAL_PENDING_PATH, venue_traits.CAPITAL, root, signed_diff):
        return False
    if reduce_only and (_tw_close_held(root, venue_traits.CAPITAL)
                        or _tw_halt_close_held(root, venue_traits.CAPITAL) or _start_close_held(root, venue_traits.CAPITAL)):
        _closes_deferred.add(root)
        return False
    if not reduce_only:
        if root in _closes_deferred:
            logging.info(f"[reconciler/capital] {root}: entry of {lots} waits — this round's close "
                         f"of {root} was deferred, the position is still open")
            return False
        if row is not None:
            logging.info(f"[reconciler/capital] {root}: entry of {lots} waits — a send reported no fill "
                         f"and is not claimed yet (see _capital_claim_pending)")
            return False
        if not _capital_read_after_send(root):
            # a flip: the snapshot predates its close, so the entry's park baseline would too
            logging.info(f"[reconciler/capital] {root}: entry of {lots} waits for a read after the "
                         f"last {root} order")
            return False
        if _tw_entry_held(root, venue_traits.CAPITAL):
            return False
    try:
        base = _capital_nets(root)
    except Exception as e:  # a close still goes; a 'sent' below then parks with no baseline
        logging.warning(f"[reconciler/capital] {root}: account read for the park baseline failed ({e})")
        base = None
    if reduce_only and unread:
        lots = _less_unread_filled(CAPITAL_PENDING_PATH, venue_traits.CAPITAL, root, signed_diff, lots, base)
        if not lots:
            return False
    if reduce_only and base:
        lots = _capital_closable(root, 1 if action == 'sell' else -1, lots, base)
        if not lots:
            _closes_deferred.add(root)   # a flip's entry waits with it
            return False
    env = _dotenv_env()
    began = time.time()
    # the Read-Your-Writes mark is written by the order lib, around the send
    try:
        result = _tw_send(symbol, venue_traits.CAPITAL, lambda: place_futures_market_order(env, spec['capital_symbol'], action, lots, intent),
                          lots if reduce_only else 0)
    finally:
        _capital_sent_at[root] = time.time()
    got = float(result.get('fill_qty') or 0)
    requested = lots if action == 'buy' else -lots
    if got > lots + 1e-9:
        _capital_overfill(symbol, root, result, lots, requested, base, intent)
        return False
    parked, park_id = True, None
    if got + 1e-9 < lots or row is not None:
        park_id = _capital_park(root, result, requested, base, intent)
        parked = park_id is not False
    if root in _rows_outside(CAPITAL_PENDING_PATH):
        pass  # the park was not saved: HALT (_park_saved), whose reason is the P1 — this row says closes go on
    elif result.get('status') != 'filled' or got + 1e-9 < lots:
        # P1 (notifications.md 下單失敗 row): order_errors.json is diffed by the platform into an
        # order_error event — workspace, TG, email. Under self_ledger the book counts only `got`;
        # the rest is parked until an account read settles it (_capital_claim_pending).
        # what the claim does (_capital_claim_pending): left alone, a fill is booked and no fill is
        # sent again by the signal; a lot closed by hand reads as no fill. Only the HALT path needs a hand
        if result.get('error'):
            logging.warning(f"[reconciler/capital] {root}: {result['error']}")
        if not reduce_only:
            _note_entry_waits(symbol, venue_traits.CAPITAL, began, lots, got, park_id, _said(venue_traits.CAPITAL, result), result.get('seq_no'))
        else:
            from lib.portfolio import _record_order_error
            if not parked:
                # nothing will claim this send: "booked by itself, no hand re-entry" would not hold
                said = 'took' if got else _said(venue_traits.CAPITAL, result)
                msg = _unparked_words(venue_traits.CAPITAL, symbol, lots - got, True, (result.get('seq_no') or '?') if said == 'took' else None, said)
            elif result.get('status') == 'sent':
                # the close gate above holds the next close on this row until the claim settles it
                msg = _took_close_words(venue_traits.CAPITAL, symbol, lots, True, result.get('seq_no') or '?')
            else:
                msg = _short_close_words(venue_traits.CAPITAL, symbol, lots, got)
            extra = _close_row(symbol, venue_traits.CAPITAL, began, got, parked and result.get('status') != 'sent')
            if isinstance(park_id, str):
                extra['park_id'] = park_id  # the claim releases this row (lib.portfolio.mark_park_released)
            elif not parked:
                extra['unparked'] = True  # only the user can settle it (_capital_release_orphan_rows)
            _record_order_error(symbol, venue_traits.CAPITAL, msg, extra=extra)
    return {
        'avg_price':       result.get('avg_fill_price') or 0.0,
        'executed_qty':    result.get('fill_qty') or 0.0,
        'exchange':        venue_traits.CAPITAL,
        'resolved_symbol': result.get('symbol'),
        'status':          result.get('status'),
        'sent_qty':        lots,  # no sent_symbol: a 'sent' only names the alias (TM0000)
    }


def _capital_overfill(symbol, root, result, lots, requested, base, intent):
    """A report of more lots than were sent can only be a misread report (a column that moved, a
    row counted under another order's seq): booking it sizes the book off a number the account
    never held. Not booked; HALT; the whole send parked so the account read settles what did fill.
    The HALT is the P1 (notifications.md): no order_errors row beside it."""
    got = float(result.get('fill_qty') or 0)
    seq = result.get('seq_no') or '?'
    if _en():
        # the api keeps 200 characters of a halt reason (_halt_words): the seq stays in audit and log
        msg = (f"Capital reported {got:g} lots filled on {symbol}, {lots} sent. Not booked. {_paused_words(True)[1]}, "
               f"closes and stops too. Check {symbol} in the Capital app. Blave won't handle any "
               f"difference. Then press Start Trading.")
    else:
        msg = (f"群益回報 {symbol} 成交 {got:g} 口，比送出的 {lots} 口多（序號 {seq}）。Blave 沒有記這筆。"
               f"{_paused_words(True)[0]}，平倉與停損也不會送。到群益 app 核對 {symbol} 部位，"
               f"差額 Blave 不會處理。之後再按「啟動下單」。")
    guard.audit('order_overfill_refused', venue=venue_traits.CAPITAL, symbol=root, lots=lots, fill_qty=got,
                seq_no=result.get('seq_no'))
    logging.error(f"[reconciler/capital] {root}: {got:g} lots reported filled for a {lots}-lot order — "
                  f"not booked, parked, HALT")
    try:
        guard.trip_halt(msg, 'reconciler')
    except Exception as e:
        logging.error(f"[reconciler/capital] HALT file not written ({e}) — halted in this process")
    finally:
        # parked as 'sent' with 0 filled: broker_ack holds the clear for QUEUED_HOLD_S while the worker
        # catches up, so a real fill is adopted rather than cleared and re-sent after 解除暫停; halted
        # keeps the claim from tripping a second HALT over this reason
        if _capital_park(root, dict(result, fill_qty=0.0, status='sent'), requested, base, intent,
                         halted=True) is False:
            logging.error(f"[reconciler/capital] {root}: the overfilled send is not parked — "
                          f"check {root} in the Capital app before releasing the HALT")


# ── the park files' lock ───────────────────────────────────────────────────────
_park_locks = {}   # {park file: the thread that holds its lock in this process}
_park_lock_missed = set()   # the park files whose lock a park in progress did not get
_claims_missed = {}   # {park file: the claims in a row that did not get its lock}
CLAIMS_MISSED_MAX = 3   # then it is as a file that does not read: its rows hold a close QUEUED_HOLD_S and no longer, and a row says so


@contextlib.contextmanager
def _park_lock(path):
    """The park file is read, changed and saved by one process at a time (全部平倉 is another): held from the read to the last save.
    Entered again by the thread that has it. OSError past 5 s."""
    from lib import portfolio
    me = threading.get_ident()
    if _park_locks.get(path) == me:
        yield
        return
    with portfolio._file_lock(f"{path}.lock", 5):
        _park_locks[path] = me
        try:
            yield
        finally:
            del _park_locks[path]


def _one_at_a_time(name, claim=False):
    """A park or a claim of the park file named `name` here, under its lock. Not had: a claim waits for the next round (CLAIMS_MISSED_MAX
    of them), a park goes the way of a file that does not read (_note_unparked) — the order is out. A claim also waits, uncounted, for a
    running 全部平倉 that has read this broker's book (portfolio.close_all_lock_path)."""
    def wrap(fn):
        @functools.wraps(fn)
        def run(*a, **k):
            path = globals()[name]
            with contextlib.ExitStack() as held:
                from lib import portfolio
                if claim and hasattr(portfolio, 'close_all_lock_path'):   # not in an older lib
                    try:
                        held.enter_context(portfolio._file_lock(portfolio.close_all_lock_path(path), 0))
                    except TimeoutError:
                        logging.info(f"[reconciler] {path}: a close-all is running — claimed after it")
                        return None
                    except OSError as e:
                        logging.warning(f"[reconciler] {path}: {type(e).__name__}: {e} — claimed without the close-all's lock")
                try:
                    held.enter_context(_park_lock(path))
                    _claims_missed.pop(path, None)
                except TimeoutError as e:
                    logging.warning(f"[reconciler] {path}: another process has it ({type(e).__name__}: {e}) — "
                                    f"{'claimed next round' if claim else 'noted beside it'}")
                    if claim:
                        _claims_missed[path] = _claims_missed.get(path, 0) + 1
                        if _claims_missed[path] < CLAIMS_MISSED_MAX:
                            return None
                    _park_lock_missed.add(path)
                    held.callback(_park_lock_missed.discard, path)
                except OSError as e:   # no lock to be had here (a full disk): as before there was one, never a claim skipped for good
                    logging.warning(f"[reconciler] {path}.lock: {type(e).__name__}: {e} — going on without it")
                return fn(*a, **k)
        return run
    return wrap


# ── 群益 parked sends ─────────────────────────────────────────────────────────
# The 統一 park (below) for 群益: a send that came back short or 'sent' (no fill row in
# confirm_timeout + LATE_REPORT_S) may still fill — pre-open it sits queued to the open.
# Under self_ledger the book did not move, so the next diff would send it again. Parked per
# root (a 'sent' only names the alias, not the month) with every month's account net the
# book now expects; each round's read claims it: exactly one month moved by the parked lots →
# booked in that month; nothing moved → not taken, dropped (held past the open when sent
# outside the session); anything else → PENDING_SENT_MAX_READS reads, then P1 + HALT, and a
# close is booked by what the account did move (_unexplained_park).
# A later fill on the root while a row is parked moves the row's expectation with it.
CAPITAL_PENDING_PATH = 'state/capital_pending_sent.json'
_capital_sent_at = {}  # root → when this process last sent on it


def _save_capital_pending(pending):
    _save_park_file(CAPITAL_PENDING_PATH, pending)


def _capital_read_after_send(root):
    """The worker's read started settled after this process's last send on `root`."""
    sent = _capital_sent_at.get(root)
    if sent is None:
        return True
    from lib.account_capital import get_query_started_at
    from lib.capital_vault import ORDER_SETTLE_S
    try:
        return get_query_started_at() >= sent + ORDER_SETTLE_S
    except Exception:
        return False


def _capital_root(code):
    from lib.order_capital import CAPITAL_FUT_RE
    m = CAPITAL_FUT_RE.match(str(code).strip().upper())
    return next((c for c, s in _CAPITAL_FUTURES_SPEC.items() if m and s['resolved_prefix'] == m.group(1)), None)


def _capital_nets(root=None):
    """{contract: signed lots} of every TXF/MXF/TMF futures row in the worker snapshot (the
    user's months included: a parked send is matched against the raw account)."""
    from lib.account_capital import get_positions as _acct_positions
    nets = {}
    for code, pos in _acct_positions({}).items():
        canon = _capital_root(code)
        if canon is None or (root is not None and canon != root) or pos.get('side') not in ('long', 'short'):
            continue
        code = str(code).strip().upper()
        nets[code] = nets.get(code, 0.0) + float(pos['size']) * (1 if pos['side'] == 'long' else -1)
    return nets


_settled_kept = set()   # (root, month…) whose close was held as settled: in the audit once


def _capital_closable(root, sign, lots, nets):
    """`lots` less what is held in a month that has settled (lib.portfolio.closable_lots)."""
    from lib import account_capital, portfolio
    month_of = getattr(account_capital, 'contract_month', None)
    if month_of is None or not hasattr(portfolio, 'closable_lots'):   # a half-updated lib
        return lots
    held = {}
    for code, q in nets.items():
        held[month_of(code)] = held.get(month_of(code), 0.0) + q
    try:
        row = (portfolio.ledger_positions(venue_traits.CAPITAL) or {}).get(root) or {}
    except Exception:
        row = {}
    out = int(portfolio.closable_lots(held, sign, lots, None if row.get('months_guess') else row.get('months')))
    if out < lots:
        key = (root, *sorted(map(str, held)))
        if key not in _settled_kept:
            _settled_kept.add(key)
            guard.audit('close_settled_month_kept', venue=venue_traits.CAPITAL, symbol=root, lots=lots - out, months=sorted(map(str, held)))
        portfolio.note_settled_left(venue_traits.CAPITAL, root, {c: month_of(c) for c, q in nets.items() if q * sign > 0})
        logging.info(f"[reconciler/capital] {root}: {lots - out} of a close of {lots} not sent — that month has settled and the "
                     f"account still lists it")
    return out


_capital_pending_unreadable_noted = False


def _tw_hold_row_ok():
    """A tw_entry_hold row says "entries held, closes go on". Under HALT nothing goes out and the HALT
    is already the P1, so the row is not written then (log only)."""
    if guard.halted():
        logging.warning("[reconciler] HALT is on: no tw_entry_hold row (closes don't go out either)")
        return False
    return True


def _note_capital_pending_unreadable(root, err):
    global _capital_pending_unreadable_noted
    if _unsaved_unreadable(CAPITAL_PENDING_PATH, venue_traits.CAPITAL, err):
        return
    logging.error(f"[reconciler/capital] {err} — no 群益 entry until it reads again (never remove it: it holds sends that may have filled)")
    if _capital_pending_unreadable_noted or not _tw_hold_row_ok():
        return   # under HALT: not noted, so the row is written once HALT is cleared and it still fails
    _capital_pending_unreadable_noted = True
    from lib.portfolio import _record_order_error
    _record_order_error(root or 'TXF/MXF/TMF', venue_traits.CAPITAL,
                        _hold_words(venue_traits.CAPITAL, _unread_rows(CAPITAL_PENDING_PATH, venue_traits.CAPITAL, root, 0.0)),
                        extra={'kind': KIND_TW_HOLD})


def _capital_out(status, intent):
    """May what 群益 did not report still fill? 'sent' is only returned after ncode 0 and a sequence number: 群益 took it and reported
    nothing, as 統一's 0000. An entry reported in part, or lost to a component error, says no more than that (Wei 12-26)."""
    return status == 'sent' or intent == 'entry'


@_one_at_a_time('CAPITAL_PENDING_PATH')
def _capital_park(root, result, requested, base, intent=None, halted=False, sent=None):
    """`requested` signed lots, `base` {contract: net} read before the send (None: unknown —
    the row can then only end in the PENDING_SENT_MAX_READS HALT). The unfilled part is parked;
    a fill on a root already parked moves the row's expectation. Returns the row's park id (None:
    no row), False = the park file could not be read, so nothing claims this send before it reads again (_parked, which
    then calls this with `sent`).
    halted=True: the send already tripped HALT — the claim adopts or clears it, never re-trips."""
    filled = float(result.get('fill_qty') or 0) * (1 if requested > 0 else -1)
    unfilled = requested - filled
    code = str(result.get('symbol') or '').strip().upper()
    key = f"capital:{root}"
    try:
        pending = _pending_sent(CAPITAL_PENDING_PATH) if sent else _parked(CAPITAL_PENDING_PATH)
    except PendingUnreadable as e:
        if sent:
            raise
        guard.audit('order_unfilled_unparked', venue=venue_traits.CAPITAL, symbol=root, lots=unfilled,
                    error=str(e))
        _note_unparked(CAPITAL_PENDING_PATH, venue_traits.CAPITAL, root, root, requested, result, None if base is None else dict(base), intent, halted)
        _note_capital_pending_unreadable(root, e)
        return False
    row = pending.get(root)
    if sent and row is not None:
        row['replayed'] = [*(row.get('replayed') or []), sent[0]]   # saved with what this send changes (_put_back)
    booked = _row_booked(key, row) if row is not None else False
    if booked:
        old_id = _park_id(key, row)
        guard.audit('late_fill_already_booked', venue=venue_traits.CAPITAL, symbol=root,
                    lots=row.get('lots'), park_id=old_id)
        _release_park(row, old_id, True)
        row = None
    elif booked is None:
        _halt_unknown_booked(root, root, row, venue_traits.CAPITAL, key)
    if not unfilled and (row is None or row.get('halted')):
        # a halted row keeps its lots and baseline (as 統一's): the user is sorting it out
        return _drop_rest(pending, root, _save_capital_pending, CAPITAL_PENDING_PATH, venue_traits.CAPITAL, code, filled) if (row or {}).get('rest') else row and _park_id(key, row)
    shared = None
    if row is None or row.pop('halted', None):
        legs, held, shared = _anew(row)
        row = {'root': root, 'lots': held, 'legs': legs, 'reads': [],
               **({'told': row['told']} if (row or {}).get('told') else {}),
               'months_expected': None if base is None else dict(base)}
    exp = row.get('months_expected')
    if exp is not None and filled:
        if _capital_root(code) != root:
            exp = None  # a fill that names no month: the row cannot be matched any more
        else:
            exp[code] = exp.get(code, 0.0) + filled
    row['months_expected'] = exp
    row['lots'] = float(row['lots']) + unfilled
    row['reads'] = []
    if unfilled:
        at, queued = sent or (time.time(), _queued_until())
        leg = {'at': at, 'lots': unfilled, 'status': result.get('status'),
               'seq_no': result.get('seq_no'), 'orderno': result.get('seq_no'), 'intent': intent}
        if _capital_out(result.get('status'), intent):
            leg['broker_ack'] = True
        leg.update(_brief(venue_traits.CAPITAL, result, intent))
        if filled:
            leg['part_filled'] = True   # for the row of a close-all pressed while this waits (manager/flatten._part_filled)
        if queued:
            leg['queued_until'] = queued
        _own_id(row, leg, key, shared)
        row['legs'].append(leg)
        guard.audit('order_unfilled_parked', venue=venue_traits.CAPITAL, symbol=root, lots=unfilled,
                    status=result.get('status'), seq_no=result.get('seq_no'))
        logging.warning(f"[reconciler/capital] {root}: {unfilled:+g} lots reported no fill in time — "
                        f"parked; no {root} entry until a read claims it")
    if halted:
        row['halted'] = True
    pending[root] = row
    _park_saved(_save_capital_pending, CAPITAL_PENDING_PATH, pending, root, venue_traits.CAPITAL, root)
    return (leg.get('park_id') if unfilled else None) or _park_id(key, row)


@_one_at_a_time('CAPITAL_PENDING_PATH', claim=True)
def _capital_claim_pending(started):
    """_president_claim_pending for 群益's rows (see the block comment above)."""
    try:
        pending = _parked(CAPITAL_PENDING_PATH)
    except PendingUnreadable as e:
        _note_capital_pending_unreadable(None, e)
        _tell_filled(CAPITAL_PENDING_PATH, venue_traits.CAPITAL)
        return
    _book_filled_records(pending, CAPITAL_PENDING_PATH, venue_traits.CAPITAL,
                         lambda: _save_claimed(pending, venue_traits.CAPITAL, path=CAPITAL_PENDING_PATH, save=_save_capital_pending))
    if not pending:
        _flush_settled(pending, CAPITAL_PENDING_PATH, _save_capital_pending)
        _capital_release_orphan_rows(set())
        return
    from lib.capital_vault import ORDER_SETTLE_S
    _claim_rows(pending, venue_traits.CAPITAL, _capital_nets(), started, ORDER_SETTLE_S, _capital_root, CAPITAL_PENDING_PATH, _save_capital_pending)
    _capital_release_orphan_rows(set(pending))


CAPITAL_UNPARKED_WORDS = 'Blave 記不進待確認紀錄'   # in the rows of older versions


def _capital_release_orphan_rows(held):
    """Only what the pages read: a malformed order_errors.json or orders.jsonl must not take
    down the claim round, which reads the 群益 account before any order goes."""
    try:
        _capital_release_orphan_rows_once(held)
    except Exception as e:
        logging.warning(f"[reconciler/capital] old order_unconfirmed rows not released this round "
                        f"({type(e).__name__}: {e})")


def _capital_release_orphan_rows_once(held):
    """order_unconfirmed rows written before they carried a park id (before VERSION
    2026-11-07-b) have nothing that releases them, so the pages kept painting 結果不明 after
    the claim settled the send. With no park left on their root, nothing about them is unknown.
    Unparked sends stay (the old ones only by their words): only the user can settle those.
    filled: a row naming its seq filled only if a 群益 late fill booked that seq (a cleared send
    re-sent and filled would otherwise read as this one); a row naming none falls back to any
    fill on the symbol since (mark_inflight_released's rule)."""
    from lib import portfolio

    def orphan(r):
        return (isinstance(r, dict) and r.get('kind') == KIND_NO_REPORT and not r.get('released')
                and r.get('exchange') == venue_traits.CAPITAL and not r.get('park_id')
                and not r.get('inflight_id') and not r.get('close_all') and not r.get('unparked')
                and CAPITAL_UNPARKED_WORDS not in str(r.get('error') or '')
                and str(r.get('symbol') or '').upper() not in held)

    try:
        rows = portfolio.load_json('manager/order_errors.json')
    except (OSError, ValueError):
        return
    if not isinstance(rows, list) or not any(orphan(r) for r in rows):
        return
    adopted = set()  # 群益 lines only: 統一's order numbers are digits too
    try:
        with open(portfolio._ORDERS_LOG_PATH) as f:
            for ln in f:
                if '"late_fill_ordernos"' in ln:
                    try:
                        e = json.loads(ln)
                    except ValueError:
                        continue
                    if e.get('exchange') == venue_traits.CAPITAL:
                        adopted.update(str(s) for s in e.get('late_fill_ordernos') or [])
    except FileNotFoundError:
        pass
    except OSError as e:
        logging.warning(f"[reconciler/capital] orders.jsonl unreadable ({e}) — old rows left as they are")
        return

    def ident(r):
        return (str(r.get('ts')), str(r.get('symbol')), str(r.get('error')))

    # worked out before the read-modify-write of order_errors.json: every other writer waits for that one
    filled = {}
    for r in rows:
        if orphan(r):
            m = re.search(r'序號 (\d+)', str(r.get('error') or ''))
            filled[ident(r)] = m.group(1) in adopted if m else portfolio._filled_since(r.get('symbol'), r.get('ts'))
    portfolio.mark_rows_released(lambda r: filled.get(ident(r)) if orphan(r) else None)


# ── President (統一期貨) hand-wired path ─────────────────────────────────────
# Same shape as the Capital block — lots end to end, positions from a worker
# snapshot (lib/president_worker → lib/account_president), a Read-Your-Writes
# guard — with two differences: the snapshot is already keyed by the strategy
# SYMBOL (TXF/MXF/TMF), and a close must name the held contract with
# opencloseflag "1" while an entry goes to the computed near month
# (lib/order_president), so a flip is two orders: the close, then — only once
# the close is confirmed filled — the entry.

class PresidentCacheLagError(CapitalCacheLagError):
    """state/president_account.json predates this machine's last 統一 order
    (lib/order_president's per-contract send marker, shared by every process
    that sends — flatten included). Same TRANSIENT handling as Capital's."""


# An order that came back without a fill ('sent': no report within the confirm
# timeout; 'unknown': an SDK-undefined code) may still have filled — the book
# did not move, so the next diff would send the same entry again and double the
# position (lib/order_president's "never resubmit on 'sent'" binds the lib, not
# this loop). The unfilled lots are parked here with the contract's account net
# the book now expects, and every caught-up snapshot of a reconcile round tries
# to claim them: net = expected + lots → the fill is booked (lib.portfolio.
# book_late_fill, one orders.jsonl line); net = expected → the IOC was not
# taken, dropped; anything else → the account changed in a way the order does
# not explain. Entries for that root wait while lots are parked (closes still
# go — snapshot-checked in the lib — unless the user holds lots of that contract
# too: _president_close_waits). After PENDING_SENT_MAX_READS distinct
# snapshots without a claim HALT is tripped (its reason is the user's P1). A close:
# what the account did move by is booked, down to a flat book, and the row is gone
# (_unexplained_park). Anything else: the row stays, marked `halted`, until the
# user clears HALT — by then the lots are theirs, like any lots the book does not hold.
# The match is against the raw account net of that one contract, so the
# self_ledger known gap (references/president-broker.md) has a new face here: a
# manual order in the SAME contract while lots are parked is read as the bot's
# (+1 by hand → adopted as the bot's fill) or hides the bot's fill (bot +1
# filled, user −1 by hand → read as not filled and re-sent). Other months and
# other roots are untouched.
PENDING_SENT_PATH = 'state/president_pending_sent.json'
PENDING_SENT_MAX_READS = 3
# roots whose close leg this round was skipped (snapshot not caught up, the broker's
# closed hours — 統一 and 群益 both): a flip's entry leg must not open the other side on
# top of the still-open position. Cleared by _next_round().
_closes_deferred = set()
# venue -> machine epoch: the broker answered the market is shut (order_president SessionClosed with
# from_broker) — nothing is sent there before this, the next session's open (_next_session_at)
_broker_shut_until = {}


def _next_session_at():
    """Machine epoch of the next TAIFEX session open after now (lib/tw_clock, corrected clock);
    an hour from now on a workspace without it."""
    try:
        from lib import tw_clock
        s = tw_clock.skew() or 0
        return tw_clock.next_open(time.time() - s) + s
    except (ImportError, AttributeError):
        return time.time() + 3600


KIND_BROKER_SHUT = 'broker_session_closed'   # api agent_overview routes it (P3), not an order_error P1
_BROKER_SHUT_WORDS = {True: "統一期貨回覆休市，這筆平倉沒成交，下一個交易時段再送。",
                      False: "統一期貨回覆休市，這筆新倉沒成交，下一個交易時段再送。"}


def _note_broker_shut(sym, reduce_only):
    """One order_errors row (kind broker_session_closed) for a leg 統一 refused as the market shut, or
    held because it did; the same leg again inside the cooldown counts on that row."""
    from lib.portfolio import _order_error_fresh, _record_order_error
    msg = _BROKER_SHUT_WORDS[bool(reduce_only)]
    leg = 'reduce' if reduce_only else 'entry'
    _record_order_error(sym, venue_traits.PRESIDENT, msg, {'kind': KIND_BROKER_SHUT},
                        repeat=not _order_error_fresh(sym, msg, leg))


def _president_broker_shut(sym, reduce_only, e):
    """統一 answered the market is shut (order_president.SessionClosed from_broker). 9901 is the whole
    venue: nothing is sent there before the next session (_broker_shut_until). 9876 names one product
    (the expiring month after a settlement day's 13:30): only that contract waits — order_president
    refuses it before the login — and the other months, stops included, go on. Said either way."""
    if getattr(e, 'contract', None) is None:
        until = _broker_shut_until[venue_traits.PRESIDENT] = _next_session_at()
    else:
        until = getattr(e, 'until', None) or _next_session_at()
    _wake_at(until)
    _note_broker_shut(sym, reduce_only)


class PendingUnreadable(RuntimeError):
    """A park file (state/<venue>_pending_sent.json) or its side file exists but cannot be read
    or parsed: whether lots are parked is unknown, so entries wait (fail-closed)."""


class _Park(dict):
    """_pending_sent's answer. `held`: the keys whose row the park file lacks (its side file, this
    process); `seen`: those and the keys marked settled there; `main`: the park file's own layer.
    A refused save needs all three (_keep_outside)."""
    held = seen = frozenset()
    main = {}


def _park_layer(p):
    from lib import president_vault
    try:
        return president_vault.park_layer(p) or {}
    except OSError as e:
        raise PendingUnreadable(f"{p}: {type(e).__name__}") from e
    except ValueError as e:
        raise PendingUnreadable(f"{p} does not parse ({e})") from e


def _stat_sig(p):
    try:
        st = os.stat(p)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _outside(path):
    """{key: row | settled mark} held outside the park file: its side file
    (lib/president_vault.park_side), what only this process holds laid over it. A mark names the
    one row of the park file that is settled and stale there (president_vault.park_settled)."""
    from lib import president_vault
    side = president_vault.park_side(path)
    sig = _side_stale.get(path)
    if sig is not None and sig == _stat_sig(side):
        layer = {}
    else:
        _side_stale.pop(path, None)  # removed since, or written again by another process (flatten)
        layer = _park_layer(side)
    return {**layer, **(_park_unsaved.get(path) or {})}


def _pending_sent(path=PENDING_SENT_PATH):
    """The parked rows: the park file, with what is held outside it (_outside) laid over it by
    key. Both files are read every time: another process (flatten) parks into them too."""
    from lib import president_vault
    main, out = _park_layer(path), _outside(path)
    try:
        rows = _Park(president_vault.park_merge(main, out))
    except ValueError as e:
        raise PendingUnreadable(f"{president_vault.park_side(path)} does not parse ({e})") from e
    rows.held = frozenset(k for k, v in out.items() if rows.get(k) is v)
    rows.seen, rows.main = frozenset(out), main
    _park_seen[path] = copy.deepcopy(dict(rows))
    return rows


# {park file: {key: row}} as this process last read or saved it: while the file does not read, they stand for it (_unread_rows)
_park_seen = {}
# {park file: {small file: send}} the sends the park file could not take, as this process wrote them (_note_unparked)
_unparked = {}
_unparked_back = set()   # the small files whose send this process has put back into the park file (_parked)
_sent_before = {}   # {park file: when the last order there went out, as this process first needed it}: its own sends it knows


# what a park call reads of an order's result, and all of it the small file keeps: no key, no account, no strategy
_UNPARKED_RESULT = ('symbol', 'fill_qty', 'status', 'statuscode', 'ack', 'broker_ack', 'seq', 'seq_no', 'ordno', 'orderno', 'intent', 'by_hand',
                    'limit_counted')


def _by_hand(r):
    """{'by_hand': True} for a close the user pressed (manager/flatten): the signal does not send it again, so nothing says it will."""
    return {'by_hand': True} if r.get('by_hand') else {}


def _note_unparked(path, venue, key, root, requested, result, base, intent=None, halted=False):
    """The park file does not read and an order just went out: a small file of its own keeps what the park call needs, so a restart
    puts it back too (_parked). One per send: 全部平倉 is another process and writes them as well. A fill too: it moves what the
    account should show. Refused as well → this process only, and a restart forgets it. Never raises: the order is out."""
    from lib import president_vault
    at = time.time()
    send = {'venue': venue, 'key': key, 'root': root, 'at': at, 'queued_until': _queued_until(), 'requested': requested,
            'result': {k: result[k] for k in _UNPARKED_RESULT if result.get(k) is not None},
            'base': base, 'intent': intent, 'halted': halted}
    name = f"{path}.{int(at * 1e6)}-{os.getpid()}{getattr(president_vault, 'UNPARKED', '.unparked')}"
    _unparked.setdefault(path, {})[name] = send
    try:
        president_vault.replace_json(name, send)
        send['saved'] = True   # from here the file says whether it is still to be put back: another process may do it
    except Exception as e:
        guard.audit('order_unparked_unsaved', venue=venue, symbol=root, error=f"{type(e).__name__}: {e}")
        logging.error(f"[reconciler/{venue}] {name} not saved ({type(e).__name__}: {e}) — the send is kept in this process only "
                      f"(a restart forgets it)")


def _unparked_sends(path):
    """([(small file, send)] still to be put back, oldest first; the small files that do not read). OSError: not known."""
    from lib import president_vault
    mine, sends, unread = _unparked.get(path) or {}, [], []
    names = set(getattr(president_vault, 'unparked_files', lambda p: [])(path))   # a half-updated lib
    for name in sorted(names | {n for n, s in mine.items() if not s.get('saved')}):
        try:
            send = mine.get(name) or president_vault.park_layer(name)
            if send is not None:   # None: put back by another process since
                float(send['at']), float(send['requested']), send['key'], send['root'], _PARKS[send['venue']], dict(send['result'])
                sends.append((name, send))
        except (OSError, ValueError, TypeError, KeyError) as e:
            logging.error(f"[reconciler] {name} does not read ({type(e).__name__}: {e})")
            unread.append(name)
    return sends, unread


def _unparked_lots(send):
    """(signed lots not filled, signed lots filled) of a send."""
    filled = float(send['result'].get('fill_qty') or 0) * (1 if send['requested'] > 0 else -1)
    return send['requested'] - filled, filled


def _parked(path):
    """_pending_sent with the sends the park file could not take (_note_unparked) put back first, as if it had taken them then: the
    claim settles them, and an entry that filled is not bought again. Each once, a kill in between and 全部平倉 beside this
    process included: the row names the sends put back into it (`replayed`, saved with them), the small file goes only once the row is
    in a file, and nothing is claimed before it is gone. A close sent before a close-all zeroed the book has nothing left to
    take off. One that cannot be put back → PendingUnreadable: held like all of them, tried again at the next read."""
    if path in _park_lock_missed or _claims_missed.get(path, 0) >= CLAIMS_MISSED_MAX:
        raise PendingUnreadable(f"{path}: another process is changing it")
    rows = _pending_sent(path)
    try:
        if not any(_unparked_sends(path)):
            return rows
        with _park_lock(path):
            sends, unread = _unparked_sends(path)
            if unread:
                raise ValueError(f"{', '.join(unread)} does not read")
            rows = _pending_sent(path)
            for name, send in sends:
                if name not in _unparked_back:
                    _put_back(path, send, rows.get(send['key']) or {})
                    _unparked_back.add(name)
                    rows = _pending_sent(path)
                if send['key'] in (_park_unsaved.get(path) or {}):
                    continue   # the row is in this process only: the small file outlives it
                try:
                    read_retry(os.remove, name)
                except FileNotFoundError:
                    pass
                (_unparked.get(path) or {}).pop(name, None)
    except PendingUnreadable:
        raise
    except Exception as e:
        raise PendingUnreadable(f"{path}: a send is not back in it ({type(e).__name__}: {e})") from e
    return rows


def _put_back(path, send, row):
    from lib import portfolio
    at, venue, root, (unfilled, _) = send['at'], send['venue'], send['root'], _unparked_lots(send)
    if at in (row.get('replayed') or []) or any(l.get('at') == at for l in row.get('legs') or []):
        return   # killed before the small file was gone
    if portfolio._sent_before_reset(venue, at):
        guard.audit('order_unparked_dropped_reset', venue=venue, symbol=root, lots=unfilled)
        return
    if unfilled and portfolio._zeroed_since(root, {'reduce_only': send['intent'] == 'reduce', 'parked_at': at, 'venue': venue}):
        guard.audit('order_unparked_dropped_zeroed', venue=venue, symbol=root, lots=unfilled)
        return
    pid = _PARKS[venue](send, (at, send['queued_until']))
    if unfilled and isinstance(pid, str):
        name = getattr(portfolio, 'name_unparked_rows', lambda *a: None)   # a half-updated lib
        try:   # a close beside an entry has an id of its own (_own_id)
            name(pid, root, venue, at, close=send['intent'] == 'reduce')
        except TypeError:
            name(pid, root, venue, at)


_PARKS = {
    venue_traits.CAPITAL: lambda s, sent: _capital_park(s['root'], s['result'], s['requested'], s['base'], s['intent'], s['halted'], sent),
    getattr(venue_traits, 'SINOPAC', None): lambda s, sent: _sinopac_park(s['root'], s['result'], s['requested'], s['base'], s['intent'],
                                                                         s['halted'], sent),
    getattr(venue_traits, 'FUBON', None): lambda s, sent: _fubon_park(s['root'], s['result'], s['requested'], s['base'], s['intent'],
                                                                     s['halted'], sent),
    venue_traits.PRESIDENT: lambda s, sent: _president_park_unfilled(s['root'], s['result'], s['requested'], s['base'], sent)}


def _last_order_at(venue):
    import importlib
    vault = importlib.import_module(f'lib.{venue_of(venue)}_vault')   # 統一 keeps its marker in the order lib
    at = getattr(vault, 'last_order_at', None) or importlib.import_module(f'lib.order_{venue_of(venue)}').last_order_at
    return float(at())


def _last_order_before(path, venue):
    """_last_order_at; not known (its marker does not read either: raises, or answers "just now"), no later than that marker and
    the park files were last written. Never the moment of asking: each 全部平倉 is a new process, and would wait anew."""
    import importlib
    from lib import president_vault
    asked, at = time.time(), None
    try:
        at = _last_order_at(venue)
        if at < asked:
            return at
    except Exception as e:
        logging.warning(f"[reconciler/{venue}] when the last order went out is not known ({type(e).__name__}: {e})")
    files, wrote = [path, president_vault.park_side(path)], []
    try:
        for lib in (importlib.import_module(f'lib.{venue_of(venue)}_vault'),
                    importlib.import_module(f'lib.order_{venue_of(venue)}')):
            files.append(getattr(lib, 'LAST_ORDER_PATH', None))
        files += getattr(president_vault, 'unparked_files', lambda p: [])(path)
        for f in filter(None, files):
            try:
                wrote.append(os.stat(f).st_mtime)
            except FileNotFoundError:
                pass
    except Exception as e:
        logging.warning(f"[reconciler/{venue}] {path}: nor when it was written ({type(e).__name__}: {e})")
        return asked
    return min(asked, max(wrote, default=asked))


def _unread_known(path, venue, root, lots):
    """{key: row} of `root` (None: of any) while the park file does not tell of them: what it held when it last read, and the sends
    it could not take. Never read since this process started: what is parked is not known, so the last order sent there before
    counts as a close (`lots`) without a report ('?')."""
    seen = _park_seen.get(path)
    try:
        sends, unread = _unparked_sends(path)
    except OSError:
        sends, unread = [(n, s) for n, s in (_unparked.get(path) or {}).items()], [path]
    if seen is None or unread:
        if path not in _sent_before:
            _sent_before[path] = _last_order_before(path, venue)
        last = _sent_before[path]
        seen = {**(seen or {}), '?': {'root': root, 'lots': lots, 'legs': [
            {'at': last, 'lots': lots, 'status': 'sent', 'broker_ack': True, 'intent': 'reduce'}]}}
    rows = dict(seen)
    for name, s in sends:
        old, res, (left, filled) = rows.get(s['key']) or {}, s['result'], _unparked_lots(s)
        if name in _unparked_back:
            continue   # `seen` has it
        legs = [{'at': s['at'], 'lots': left, 'queued_until': s['queued_until'], 'intent': s['intent'], 'status': res.get('status'),
                 'statuscode': res.get('statuscode'), **_brief(s['venue'], res, s['intent']), **({'part_filled': True} if filled else {}), **_by_hand(res),
                 'broker_ack': _capital_out(res.get('status'), s['intent']) if s['venue'] == venue_traits.CAPITAL else bool(res.get('broker_ack'))}] if left else []
        what, base = 'months_expected' if s['base'] is None or isinstance(s['base'], dict) else 'net_expected', old
        if what not in old:
            base = {what: s['base']}
        exp = base[what]   # what the account should show with no fill but the reported ones, as the parks keep it
        if filled and exp is not None:
            code = str(res.get('symbol') or '').strip().upper()
            exp = {**exp, code: float(exp.get(code) or 0) + filled} if isinstance(exp, dict) else float(exp) + filled
        rows[s['key']] = {'root': s['root'], **old, what: exp, 'lots': float(old.get('lots') or 0) + left, 'legs': (old.get('legs') or []) + legs}
    return {k: r for k, r in rows.items() if root is None or r.get('root') == root}


def _unread_rows(path, venue, root, lots, at=None):
    """_unread_known's rows that may still fill at the broker. Each for as long as a send without a report waits (_row_queued) and
    no longer: nothing claims a row here. `at`: when the read a close goes by began (None: now)."""
    at = time.time() if at is None else at
    return {k: r for k, r in _unread_known(path, venue, root, lots).items() if _row_queued(r, at)}


FILLED = '.filled'
_filled_seen = {}   # {park file: its _filled_records as this process last read or changed them}


def _filled_records(path):
    """{key: {root, contract, lots (signed), ats, park_id, told}}: the closes counted as filled without a report (_unread_filled),
    kept in one file beside the park file: a restart and 全部平倉 (another process) go by them too, whatever the user has traded
    there since. Gone once the claim has booked them (_book_filled_records). A record that does not read: as this process knows it."""
    from lib import president_vault
    mine = _filled_seen.setdefault(path, {})
    try:
        disk = president_vault.park_layer(path + FILLED) or {}
        for key, r in disk.items():
            r = {'root': str(r['root']), 'contract': str(r['contract']), 'lots': float(r['lots']), 'ats': [float(a) for a in r['ats']],
                 'park_id': str(r['park_id']), 'told': float(r.get('told') or 0)}
            old = mine.get(key)
            if old is None or abs(r['lots']) > abs(old['lots']) or (r['lots'] == old['lots'] and r['told'] > old['told']):
                mine[key] = r
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        logging.error(f"[reconciler] {path + FILLED} does not read ({type(e).__name__}: {e})")
        return mine
    if mine != disk:
        _save_filled(path)
    return mine


def _save_filled(path):
    """False: refused — kept in this process, tried again at every look; until then another process has only the account to go
    by (_unread_filled)."""
    from lib import president_vault
    try:
        with _park_lock(path):
            if _filled_seen.get(path):
                president_vault.replace_json(path + FILLED, _filled_seen[path])
            else:
                read_retry(os.remove, path + FILLED)
    except FileNotFoundError:
        pass
    except OSError as e:
        logging.error(f"[reconciler] {path + FILLED} not saved ({type(e).__name__}: {e}) — kept in this process only")
        return False
    return True


def _unread_filled(path, venue, root, lots, nets, rows=None):
    """How many lots of `root` the closes sent and never reported took off the account while the park file does not tell: one
    contract month is short by just what was sent, all of it or its last order alone (_claimed_part), or by more than all of it:
    the user closed there as well. They count as filled from then on (_filled_records) — sent again they would be the user's own.
    Only the months the bot's book holds are looked at. 0.0 whenever that is not what the account (`nets`) shows, or it cannot be
    told. `rows`: the park file does read and these are its rows, not claimed yet: compared the same, nothing noted — the claim's."""
    known, seen, found = _unread_known(path, venue, root, lots) if rows is None else rows, _filled_records(path), {}
    in_book = _in_book_months(venue, root) if nets is not None else None
    for key, row in known.items() if nets is not None else ():
        legs, one = row.get('legs') or [], 'net_expected' in row
        exp, park = {key: row['net_expected']} if one else row.get('months_expected'), key if one else f'{venue}:{key}'
        if key == '?' or row.get('root') != root or exp is None or not legs or row.get('halted') or any(float(l.get('lots') or 0) * lots <= 0 for l in legs) \
                or _row_booked(park, row) is not False:
            continue
        moved = {c: d for c in (exp if one else {*exp, *nets})
                 if in_book(c) and abs(d := float(nets.get(c) or 0) - float(exp.get(c) or 0)) > 1e-9}
        if len(moved) != 1:
            continue
        (contract, d), sent = next(iter(moved.items())), float(row['lots'])
        n = next((float(n) for n in (sent, legs[-1]['lots']) if abs(d - float(n)) < 1e-9), sent if d * sent > 0 and abs(d) > abs(sent) else 0.0)
        if rows is not None:
            found[key] = abs(n)
            continue
        old = seen.get(key) if set((seen.get(key) or {}).get('ats') or ()) & {l.get('at') for l in legs} else None
        if n and (old is None or abs(n) > abs(old['lots'])):
            seen[key] = {'root': row['root'], 'contract': contract, 'lots': n, 'ats': [l['at'] for l in legs],
                         'park_id': _park_id(park, row), 'told': old['told'] if old else 0.0}
            _save_filled(path)
    for r in _filled_of(path, root, lots, known, rows is not None):
        found[r['key']] = max(found.get(r['key'], 0.0), abs(r['lots']))
    return sum(found.values())


def _in_book_months(venue, root):
    """Is this contract in a month the bot's book of `root` holds? Always, for a book without months or with a guessed one."""
    from lib import portfolio
    book, month = portfolio.ledger_positions(venue).get(root) or {}, portfolio._contract_month_fn(venue)
    if not book.get('months') or book.get('months_guess') or not month:
        return lambda c: True
    return lambda c: month(c) in book['months']


def _filled_of(path, root, lots, known, known_all=False):
    """The records of `root` on the side of `lots` (None, 0: any) that still stand: not booked, and for the row parked under that key now (`known`;
    none there: still one, unless `known_all`)."""
    from lib import portfolio
    out = []
    for key, r in _filled_seen.get(path, {}).items():
        row = known.get(key)
        if root in (None, r['root']) and (not lots or r['lots'] * lots > 0) and (not known_all if row is None else set(r['ats']) & {l.get('at') for l in row.get('legs') or []}):
            try:
                if portfolio.late_fill_booked(r['park_id']):
                    continue
            except OSError:
                pass   # not known: never sent again for that
            out.append({**r, 'key': key})
    return out


def _tell_filled(path, venue, root=None, lots=0):
    """One order_errors row per close counted as filled: released once the claim has booked it (its park id). Said once the row is
    written; not written → again at the next look, each round the park file does not read."""
    from lib import portfolio
    _filled_records(path)   # after a restart too
    for r in _filled_of(path, root, lots, {}):
        if abs(r['lots']) > r['told'] and getattr(portfolio, 'tell_close_seen_filled', lambda *a: True)(r['root'], venue, r['park_id']):   # a half-updated lib
            guard.audit('close_seen_filled', venue=venue, symbol=r['root'], lots=abs(r['lots']), park_id=r['park_id'])
            _filled_seen[path][r['key']]['told'] = abs(r['lots'])
            _save_filled(path)


def _filled_to_tell(path, root, lots):
    """全部平倉 says it itself: (the park id for its row, was that order said before)."""
    rows = _filled_of(path, root, lots, {})
    return rows[-1]['park_id'] if rows else None, all(r['told'] >= abs(r['lots']) for r in rows)


def _filled_told(path, root, lots):
    """…and its row is written."""
    for r in _filled_of(path, root, lots, {}):
        _filled_seen[path][r['key']]['told'] = abs(r['lots'])
    _save_filled(path)


def _less_unread_filled(path, venue, root, signed_diff, lots, nets):
    """`lots` of a close about to go, less what an unreported one before it already closed (_unread_filled); 0 = nothing to send.
    What the account is short of the book is off `lots` already (portfolio.hand_wired_reduce_cap): not taken off twice. The user
    is asked to look at that order, once each."""
    from lib import portfolio
    gone = _unread_filled(path, venue, root, signed_diff, nets)
    if not gone:
        return lots
    book, in_book, side = float((portfolio.ledger_positions(venue).get(root) or {}).get('qty') or 0), _in_book_months(venue, root), \
        -1 if signed_diff > 0 else 1
    held = sum(float(n) for c, n in (nets or {}).items() if in_book(c) and (venue != venue_traits.PRESIDENT or c[:len(root)] == root)) * side
    left = max(0, int(round(lots - max(0.0, gone - max(0.0, book - max(0.0, held)))))) if nets is not None else max(0, int(round(lots - gone)))
    logging.warning(f"[reconciler/{venue}] {root}: the account is {gone:g} short by the close sent before — counted as filled, "
                    f"{left} of {lots} sent")
    _tell_filled(path, venue, root, signed_diff)
    if not left:
        _closes_deferred.add(root)
    return left


def _book_filled_records(pending, path, venue, save):
    """The park file reads again: a parked close counted as filled (_filled_records) is booked as that, by what was seen then. The
    user was told so and may have closed those lots since, or bought there: the account of now does not tell. Its orders leave
    the row, one sent since stays parked. A record without a row (settled, dropped with a zeroed book) goes."""
    from lib import portfolio
    seen = _filled_records(path)
    for key, r in list(seen.items()):
        row = pending.get(key)
        ats = {l.get('at') for l in (row or {}).get('legs') or []}
        if not ats & set(r['ats']):
            portfolio.mark_park_released(r['park_id'], False)
        else:
            legs = [l for l in row['legs'] if l.get('at') in r['ats']]
            nos = [str(l.get('orderno') or l.get('seq_no')) for l in legs if l.get('orderno') or l.get('seq_no')]
            _book_late_fill_or_halt(_VENUE_WORDS[venue][0], row['root'], venue, r['contract'], r['lots'], r['park_id'], nos, legs)
            rest = [l for l in row['legs'] if l.get('at') not in r['ats']]
            if rest:
                row.update(legs=rest, lots=sum(float(l['lots']) for l in rest), reads=[])
                if 'net_expected' in row:
                    row['net_expected'] = float(row['net_expected']) + r['lots']
                elif isinstance(row.get('months_expected'), dict):
                    row['months_expected'] = {**row['months_expected'], r['contract']:
                                              float(row['months_expected'].get(r['contract']) or 0) + r['lots']}
            else:
                del pending[key]
            if not save():
                return   # the record stays with the row: the next round comes here again, and books by its id once
            guard.audit('late_fill_adopted', venue=venue, symbol=row['root'], contract=r['contract'], lots=r['lots'], legs=legs,
                        park_id=r['park_id'], seen=True)
            if rest:
                portfolio.mark_park_released(r['park_id'], True)
            else:
                _release_park(row, r['park_id'], True)
        del seen[key]
        _save_filled(path)


def _close_may_be_out(rows, at=None):
    """Until when a close among `rows` (or anything sent before the open) may still fill, by a read begun `at` (None: now); None: none may."""
    return _row_queued({'legs': [l for r in rows.values() for l in r.get('legs') or []
                                 if l.get('queued_until') or (l.get('broker_ack') and l.get('intent') == 'reduce') or _close_short(l)]}, time.time() if at is None else at)


_quota_unread = {}   # {park file: `quota_until` plus the settle wait of the closes it does not tell of} (_tell_quota_out)


def _unread_close_held(path, venue, root, lots):
    """True = this 群益 / 永豐 / 富邦 close waits for the one sent before, which the park file does not tell of: the rule of a
    parked one (Wei 11-05, D3), at most QUEUED_HOLD_S, or past the open for one sent before it — and then a read begun after
    that: what filled is counted off the account (_less_unread_filled)."""
    began = _read_began(venue)
    until = _close_may_be_out(_unread_rows(path, venue, root, lots, began), began)   # an entry beside it holds no close
    quota = _quota_unread.get(path, 0.0)
    if began < quota and any(l.get('intent') == 'reduce' for r in _unread_known(path, venue, root, lots).values() for l in r.get('legs') or []):
        until = max(until or 0.0, quota)
    if not until:
        return False
    _closes_deferred.add(root)   # a flip's entry waits with it
    _look_again(venue, until)
    logging.warning(f"[reconciler/{venue}] {root}: close of {abs(lots):g} waits up to {max(0.0, until - time.time()):.0f} s and a read past it — one sent before "
                    f"may still fill, and {path} does not tell of it")
    return True


def _hold_words(venue, rows, saved=True):
    """The tw_entry_hold row of a park file that does not read, or refuses its saves (`saved` False): the next close may wait with
    the entries when one sent before may be among `rows` (designer 028-money-strings-2026-12-23 §5.7.1). Blave is started again
    by hand on the desktop only."""
    from lib.portfolio import _machine_lang
    zh = _VENUE_WORDS.get(venue, ('', ''))[0]
    cn, en, wait, m = _VENUE_CN.get(zh, zh), _VENUE_EN.get(zh, (zh, ''))[0], _close_may_be_out(rows), QUEUED_HOLD_S // 60
    here = os.environ.get('BLAVE_AGENT_LOCAL') == '1'
    return {
        'zh': f"{zh}待確認的單{'讀不到' if saved else '存不進'}紀錄。新倉先暫停，"
              + (f"下一筆平倉可能晚點送，盤中最多 {m} 分鐘。要自己平，先看{zh}的委託。" if wait else "平倉照常。")
              + ("重新開啟 Blave，還是這樣就寫信到 info@blave.org。" if here else "一直這樣就寫信到 info@blave.org。"),
        'cn': f"{cn}待确认的单{'读不到' if saved else '存不进'}记录。新仓先暂停，"
              + (f"下一笔平仓可能晚点送，盘中最多 {m} 分钟。要自己平，先看{cn}的委托。" if wait else "平仓照常。")
              + ("重新打开 Blave，还是这样就写信到 info@blave.org。" if here else "一直这样就写信到 info@blave.org。"),
        'en': f"Unconfirmed {en} orders can't be {'read' if saved else 'saved'}. "
              + (f"Entries on hold; the next close may wait up to {m} min, or until the open. Check open orders before closing. "
                 + ("Restart Blave, or email info@blave.org." if here else "If this continues, email info@blave.org.") if wait else
                 "New entries are on hold, closes still run. " + ("Restart Blave. If it continues, email info@blave.org." if here
                                                                 else "If this continues, email info@blave.org."))}[_machine_lang()]


def _unparked_words(venue, sym, lots, reduce_only, seq=None, said='took'):
    """A send the park record could not take, at most the 200 characters a row keeps (designer sinopac-entry-wait-copy §8.4); `said`: _said."""
    from lib.portfolio import _machine_lang
    zh, m = _VENUE_WORDS[venue][0], QUEUED_HOLD_S // 60
    cn, en, no = _VENUE_CN.get(zh, zh), _VENUE_EN[zh][0], (f"（序號 {seq}）", f"（序号 {seq}）", f" (no. {seq})") if seq else ("", "", "")
    head = _no_answer_words(venue, sym, lots, said, reduce_only)
    if said == 'took':
        close = {'zh': '平倉', 'cn': '平仓', 'en': 'a close of '} if reduce_only else {'zh': '', 'cn': '', 'en': ''}
        head = {'zh': f"{zh}收了 {sym} {lots:g} 口{close['zh']}{no[0]}，還沒回報成交",
                'cn': f"{cn}收了 {sym} {lots:g} 口{close['cn']}{no[1]}，还没回报成交",
                'en': f"{en} took {close['en']}{lots:g} {sym}{no[2]}, no fill reported"}
    if reduce_only:
        return {'zh': f"{head['zh']}，Blave 現在查不到結果。{sym} 新倉先停。查到結果前（盤中最多 {m} 分鐘）不要自己買賣這個標的。"
                      f"急著平，先看委託。",
                'cn': f"{head['cn']}，Blave 现在查不到结果。{sym} 新仓先停。查到结果前（盘中最多 {m} 分钟）不要自己买卖这个标的。"
                      f"急着平，先看委托。",
                'en': f"{head['en']}; Blave can't check it now. Don't trade it until the result is in (up to {m} min, or after open). "
                      f"Can't wait? Check orders first."}[_machine_lang()]
    return {'zh': f"{head['zh']}，Blave 現在查不到結果。{sym} 新倉先停，平倉照常。到{zh} app 看這筆有沒有成交。",
            'cn': f"{head['cn']}，Blave 现在查不到结果。{sym} 新仓先停，平仓照常。到{cn} app 看这笔有没有成交。",
            'en': f"{head['en']}; Blave can't check it now. {sym} entries are on hold, closes still run. "
                  f"See if it filled in the {en} app."}[_machine_lang()]


_TILL_KNOWN = "有成交會自動記帳，沒成交會照訊號再送。查到結果前不要自己買賣這個標的。"


def _close_row(sym, venue, sent_at, got, short):
    """The fields of the row of a close not reported in full: the pages say the next close may wait, `short`: about CLOSE_HOLD_S (not so
    for one the park record could not take: up to QUEUED_HOLD_S), and it is then sent again: `streak` / `silent` say which of those in a
    row with no answer at all the user is told of (portfolio.close_unanswered). `reduce_only` is on every one of them: not to trade the
    symbol until the result is in (Wei 12-26) holds for one that keeps no close waiting too."""
    from lib import portfolio
    return {'kind': KIND_NO_REPORT, 'sent_at': sent_at, 'reduce_only': True, 'close_waits': True, **({'close_waits_short': True} if short else {}),
            **({'part_filled': True} if got else {}),
            **(getattr(portfolio, 'close_unanswered', lambda *a: {})(sym, venue) if short and not got else {})}   # a half-updated lib


def _short_close_words(venue, sym, lots, got, said='none'):
    """The row of a parked close that was not answered, or reported in part (designer sinopac-entry-wait-copy §10.2)."""
    zh, m = _VENUE_WORDS[venue][0], CLOSE_HOLD_S // 60
    head = f"{zh}只回報成交 {got:g}／{lots} 口平倉" if got else _no_answer_words(venue, sym, lots, said, True)['zh']
    return f"{head}。{sym} 新倉和下一筆平倉先停，盤中約 {m} 分鐘。{_TILL_KNOWN}"


def _took_close_words(venue, sym, lots, waits, seq=None):
    """The row of a parked close `venue` took and reported nothing of. `waits`: the next close waits for it, else for a read only."""
    hold = f"新倉和下一筆平倉先停，最多等 {QUEUED_HOLD_S // 60} 分鐘。" if waits else "新倉先停，下一筆平倉讀到最新的部位才送。"
    return f"{_VENUE_WORDS[venue][0]}收了 {sym} {lots} 口平倉{f'（序號 {seq}）' if seq else ''}，還沒回報成交。{sym} {hold}{_TILL_KNOWN}"


def _no_answer_words(venue, sym, lots, said, close=False):
    """{language: the first part of what is told of an order `venue` did not say it took} (designer sinopac-entry-wait-copy §8.4)."""
    zh = _VENUE_WORDS[venue][0]
    cn, en = _VENUE_CN.get(zh, zh), _VENUE_EN[zh][0]
    what = {'zh': f"這 {lots:g} 口 {sym}{' 平倉' if close else ''}", 'cn': f"这 {lots:g} 口 {sym}{' 平仓' if close else ''}",
            'en': f"{'a close of ' if close else ''}{lots:g} {sym}"}
    if said == 'odd':
        return {'zh': f"{zh}的回覆看不懂，{what['zh']} 結果不明", 'cn': f"{cn}的回复看不懂，{what['cn']} 结果不明",
                'en': f"{en} sent a reply Blave can't read for {what['en']}"}
    return {'zh': f"{zh}沒有回覆{what['zh']}", 'cn': f"{cn}没有回复{what['cn']}", 'en': f"No reply from {en} on {what['en']}"}


def _took(venue, result):
    """Whether the broker said it has the order; 統一 says so with a code."""
    return _said(venue, result) == 'took'


def _said(venue, result):
    """What the broker said of an order: 'took' it, 'odd' = a code nobody defines, 'none'."""
    ack = result.get('ack') if result.get('ack') != 'STAR' else None   # 統一's SDK fills that in itself before it sends
    if result.get('status') != 'unknown' and (venue != venue_traits.PRESIDENT or ack):
        return 'took'
    return 'odd' if ack else 'none'


def _tw_send(sym, venue, send, lots=0):
    """send() (the order lib's, one order out). An answer of the broker's ends the run of entries it did not answer; one to a close of
    `lots`, or any fill (an entry's: the closes are of another position now), that of the closes (portfolio.close_unanswered)."""
    from lib import portfolio
    entry = getattr(portfolio, 'entry_answered', lambda *a: None)   # a half-updated lib
    close = getattr(portfolio, 'close_answered', lambda *a: None)
    try:
        result = send()
    except Exception as e:
        if getattr(e, 'refused', False) or getattr(e, 'from_broker', False):
            entry(sym, venue)
            if lots:
                close(sym, venue)
        raise
    got = float(result.get('fill_qty') or 0)
    if _took(venue, result) or got:
        entry(sym, venue)
    over = _president_over(result.get('statuscode')) if venue == venue_traits.PRESIDENT else \
        result.get('broker_status') in (*_FUBON_OVER, 'Cancelled', 'Failed', 'Inactive')
    if got or lots and (over or not _unanswered(venue, result)):
        close(sym, venue)
    return result


def _note_entry_waits(sym, venue, sent_at, lots, got, park_id, said, seq=None):
    """The order_errors row of an entry that is parked for up to QUEUED_HOLD_S, the same for every TW broker (Wei 12-26). `said`: _said.
    `park_id` False: the park record does not read. How long it takes is not known then (no `entry_waits`), and the user is told to look."""
    from lib import portfolio
    zh = _VENUE_WORDS[venue][0]
    extra = {'kind': KIND_NO_REPORT, 'sent_at': sent_at, **({'part_filled': True} if got else {})}
    if park_id is False:
        extra['unparked'], msg = True, _unparked_words(venue, sym, lots - got, False, seq, 'took' if got else said)
    else:
        extra.update(entry_waits=True, park_id=park_id)
        if said != 'took' and not got:
            extra.update(getattr(portfolio, 'entry_unanswered', lambda *a: {})(sym, venue))   # a half-updated lib
        msg = (f"{zh}只回報成交 {got:g}／{lots} 口。" if got else
               f"{zh}收了 {sym} {lots} 口{f'（序號 {seq}）' if seq else ''}，還沒回報成交。" if said == 'took' else
               _no_answer_words(venue, sym, lots, said)['zh'] + "。") \
            + f"{sym} 新倉先停，平倉照常，盤中最多等 {QUEUED_HOLD_S // 60} 分鐘。{_TILL_KNOWN}"
    portfolio._record_order_error(sym, venue, msg, extra=extra)


# {path: {key: row | settled mark}} what neither the park file nor its side file took (full disk): only
# this process has it, and a restart forgets it. Empty whenever the side file took the save.
_park_unsaved = {}
# {path: stat of its side file}: the park file took a save and os.remove of the side file was
# refused. This process stops reading that file — its rows are in the park file; the next save
# removes it. A restart (or flatten) reads it once more: its rows are settled again by the claim
# (a booked one by its park id), and its settled marks name rows the park file no longer holds.
_side_stale = {}


def _rows_outside(path):
    """{key: row} of the rows the park file lacks. A side file that does not read may hold one:
    '?' stands for it."""
    from lib.president_vault import park_is_settled
    try:
        return {k: v for k, v in _outside(path).items() if not park_is_settled(v)}
    except PendingUnreadable:
        return {**{k: v for k, v in (_park_unsaved.get(path) or {}).items() if not park_is_settled(v)}, '?': {}}


def _keep_outside(path, pending, key=None):
    """The park file refused a save of `pending`. What it then lacks goes to the side file, which
    a restart reads back: the row just parked (`key`), the rows already held outside, and for each
    of those the claim has settled a mark naming the older row the park file still holds under
    that key — read again, that row is booked as a late fill. No such row in the park file → no
    mark. A settled row the park file alone held is left to it: the next round settles the same
    row again (a booked one by its park id). A kept rest (_book_seen) has replaced such a row: it goes too.
    The side file refused too (full disk) → kept in this process."""
    from lib import president_vault
    mem = _park_unsaved.get(path) or {}
    held = (set(getattr(pending, 'held', ())) | {key}
            | {k for k, v in mem.items() if not president_vault.park_is_settled(v)}
            | {k for k, r in pending.items() if r.get('rest')})
    seen = set(getattr(pending, 'seen', ())) | set(mem)
    main = getattr(pending, 'main', {})
    marks = {k: president_vault.park_settled(main[k]) for k in seen if k not in pending and k in main}
    delta = {**{k: m for k, m in marks.items() if m}, **{k: pending[k] for k in held if k in pending}}
    if not delta:
        _park_unsaved.pop(path, None)
        if seen:
            _drop_side(path)  # all it held is settled and the park file never had it
        return
    try:
        president_vault.replace_json(president_vault.park_side(path), delta)
        _side_stale.pop(path, None)
        _park_unsaved.pop(path, None)
    except Exception as e:
        _park_unsaved[path] = delta
        logging.error(f"[reconciler] {president_vault.park_side(path)} not saved either ({type(e).__name__}: {e}) "
                      f"— {', '.join(delta)} kept in this process only (a restart forgets it)")


def _drop_side(path):
    from lib import president_vault
    side = president_vault.park_side(path)
    try:
        read_retry(os.remove, side)
    except FileNotFoundError:
        pass
    except OSError as e:
        _side_stale[path] = _stat_sig(side)
        logging.warning(f"[reconciler] {side} not removed ({type(e).__name__}) — not read by this process, "
                        f"removed at the next save")
        return
    _side_stale.pop(path, None)


def _save_park_file(path, pending):
    from lib import president_vault
    president_vault.replace_json(path, pending)
    _park_seen[path] = copy.deepcopy(dict(pending))
    _park_unsaved.pop(path, None)  # `pending` held every row of this path: all in the file now
    _drop_side(path)


def _flush_settled(pending, path, save):
    """A claim found nothing parked. A settled mark in the side file still stands for a stale row in
    the park file, and a side file os.remove refused is still there: one save of the empty set puts
    both right once the park file takes it. Quiet when it does not — no root is waiting on it."""
    if not getattr(pending, 'seen', None) and path not in _side_stale:
        return
    try:
        save(pending)
    except OSError as e:
        logging.info(f"[reconciler] {path} still refuses a save ({type(e).__name__}) — settled keys stay in its side file")


def _unsaved_halt(venue, what):
    if guard.halted():  # a HALT already on keeps its source and reason (_park_unexplained's rule)
        return
    try:
        guard.trip_halt(_unverified_words(venue, 'TXF/MXF/TMF' if what == '?' else what), 'reconciler')
    except Exception as e:
        logging.error(f"[reconciler/{venue}] HALT file not written ({e}) — halted in this process")


def _unsaved_unreadable(path, venue, err):
    """The park file or its side file is there but cannot be read while rows are held outside the
    park file (or the side file itself is what does not read): HALT again and True — never the
    row saying closes go on."""
    held = _rows_outside(path)
    if not held:
        return False
    logging.error(f"[reconciler/{venue}] {err} while {', '.join(held)} is held outside the park file — HALT")
    _unsaved_halt(venue, next(iter(held)))
    return True


def _park_saved(save, path, pending, key, venue, sym):
    """A park's save of pending[key], after the order went out. Never raises: an exception from
    here leaves place_order as a failed order — nothing booked, no row holding the root — and the
    next diff sends the same lots again. Refused → the row goes to the side file, or stays in this
    process when that is refused too (_keep_outside), and HALT either way (its reason is the
    user's P1, no order_errors row beside it). False = not in the park file."""
    try:
        save(pending)
        return True
    except Exception as e:
        _keep_outside(path, pending, key)
        guard.audit('order_unfilled_park_unsaved', venue=venue, symbol=sym, contract=key,
                    error=f"{type(e).__name__}: {e}")
        logging.error(f"[reconciler/{venue}] {key}: the park record was not saved ({type(e).__name__}: {e}) — "
                      f"kept outside the park file, HALT")
        _unsaved_halt(venue, key)
        return False


_pending_unreadable_noted = False


def _note_pending_unreadable(sym, err):
    """One order_errors row (P1) per process, a log line every time: entries for
    統一 wait until the file reads again; closes go on."""
    global _pending_unreadable_noted
    if _unsaved_unreadable(PENDING_SENT_PATH, venue_traits.PRESIDENT, err):
        return
    logging.error(f"[reconciler/president] {err} — no 統一 entry until it reads again (never remove it: it holds sends that may have filled)")
    if _pending_unreadable_noted or not _tw_hold_row_ok():
        return   # under HALT: not noted, so the row is written once HALT is cleared and it still fails
    _pending_unreadable_noted = True
    from lib.portfolio import _record_order_error
    # never "remove the file": it holds sends that may have filled — removed, they go out again
    _record_order_error(sym or 'TXF/MXF/TMF', venue_traits.PRESIDENT,
                        _hold_words(venue_traits.PRESIDENT, _unread_rows(PENDING_SENT_PATH, venue_traits.PRESIDENT, sym, 0.0)),
                        extra={'kind': KIND_TW_HOLD})


def _save_pending_sent(pending):
    _save_park_file(PENDING_SENT_PATH, pending)


def _president_nets():
    """{productid: signed lots} of every row in the worker snapshot — the user's
    months included; a parked order is matched against the raw account."""
    from lib import account_president
    nets = {}
    for r in account_president.position_rows():
        nets[r['productid']] = nets.get(r['productid'], 0) + int(r['net'])
    return nets


@_one_at_a_time('PENDING_SENT_PATH')
def _president_park_unfilled(sym, leg, requested, net_before, sent=None):
    """`requested` signed lots asked for, `net_before` the contract's account net
    before the send; what did not fill is parked against the net the book expects. Returns the park id of what was parked (None: nothing,
    or not saved, which paused trading), False = the park file could not be read (as _capital_park)."""
    filled = float(leg.get('fill_qty') or 0) * (1 if requested > 0 else -1)
    unfilled = requested - filled
    pid = leg.get('symbol')
    try:
        pending = _pending_sent() if sent else _parked(PENDING_SENT_PATH)
    except PendingUnreadable as e:
        if sent:
            raise
        # the file already blocks every entry; nothing is written over it
        guard.audit('order_unfilled_unparked', venue=venue_traits.PRESIDENT, symbol=sym, contract=pid,
                    lots=unfilled, error=str(e))
        _note_unparked(PENDING_SENT_PATH, venue_traits.PRESIDENT, pid, sym, requested, leg, float(net_before), leg.get('intent'))
        _note_pending_unreadable(sym, e)
        return False
    row = pending.get(pid)
    if sent and row is not None:
        row['replayed'] = [*(row.get('replayed') or []), sent[0]]   # saved with what this send changes (_put_back)
    booked = _row_booked(pid, row) if row is not None else False
    if booked:
        # a claim booked this row but its save was refused: the row is done, and merging
        # this leg into it would drop the leg with it next round (the id is in the book)
        guard.audit('late_fill_already_booked', venue=venue_traits.PRESIDENT, symbol=sym, contract=pid,
                    lots=row.get('lots'), park_id=_park_id(pid, row))
        _release_park(row, _park_id(pid, row), True)
        row = None
    elif booked is None:
        _halt_unknown_booked(sym, pid, row)
    if not unfilled and (row is None or row.get('halted')):
        if (row or {}).get('rest'):
            _drop_rest(pending, pid, _save_pending_sent, PENDING_SENT_PATH, venue_traits.PRESIDENT, pid, filled)
        return
    row = row or {'root': sym, 'productid': pid, 'lots': 0.0,
                  'net_expected': float(net_before), 'legs': [], 'reads': []}
    rebased, shared = bool(row.pop('halted', None)), None
    if rebased:
        # the old baseline is the one three snapshots already failed to explain: the
        # new leg is matched from this snapshot's net, the old lots stay in `legs` only — but for an entry still waited for
        legs, held, shared = _anew(row)
        row.update(lots=held, net_expected=float(net_before), legs=legs)
        row.pop('rest', None)
    row['net_expected'] += filled
    row['lots'] += unfilled
    row['reads'] = []
    if not unfilled:
        # a fill beside a parked send of the same contract moves what the account should show
        # (_capital_park does the same): else the claim reads this fill as the parked one's
        pending[pid] = row
        _park_saved(_save_pending_sent, PENDING_SENT_PATH, pending, pid, venue_traits.PRESIDENT, sym)
        return
    at, queued = sent or (time.time(), _queued_until())
    new = {'at': at, 'lots': unfilled, 'status': leg.get('status'),
           'ack': leg.get('ack'), 'statuscode': leg.get('statuscode'), 'seq': leg.get('seq'),
           'orderno': leg.get('orderno'), **({'queued_until': queued} if queued else {}),
           **{k: leg[k] for k in ('intent', 'broker_ack') if leg.get(k)}, **_brief(venue_traits.PRESIDENT, leg, leg.get('intent')), **({'part_filled': True} if filled else {})}
    _own_id(row, new, pid, shared)
    row['legs'].append(new)
    pending[pid] = row
    if not _park_saved(_save_pending_sent, PENDING_SENT_PATH, pending, pid, venue_traits.PRESIDENT, sym):
        return
    guard.audit('order_unfilled_parked', venue=venue_traits.PRESIDENT, symbol=sym, contract=pid,
                lots=unfilled, status=leg.get('status'), orderno=leg.get('orderno'), rebased=rebased)
    logging.warning(f"[reconciler/president] {pid}: {unfilled:+g} lots reported no fill in time — "
                    f"parked; no {sym} entry until a snapshot claims it")
    return new.get('park_id') or _park_id(pid, row)


def _queued_until():
    try:
        from lib import tw_clock
    except ImportError:
        return None
    return tw_clock.queued_until()


# A market IOC in session is filled (0004) or its rest canceled (0002) at once; one that only
# got 0000 委託成功 was queued (QK899, 11-04 pre-open: filled at the open). Pre-open runs at most
# 15 minutes, so past this no fill means none — whatever this machine's clock says.
QUEUED_HOLD_S = 16 * 60
CLOSE_HOLD_S = 120   # a close never answered, or reported only in part (_close_short)


def _row_queued(row, at, settle=None):
    """Until when an unchanged account is not "the IOC was not taken": a leg sent outside the
    regular session (lib/tw_clock) waits for the open plus the settle wait; a leg the broker
    only acknowledged (統一 0000 and 0001, 群益 'sent' — broker_ack) and any entry whose outcome is not known (_entry_out) wait
    QUEUED_HOLD_S; a close never answered or reported only in part (_close_short, Wei 12-26),
    CLOSE_HOLD_S plus the settle wait: a fill inside it shows in the read that ends it. `quota_until`: the user was told to close it
    himself before that midnight, so the read has to be one that shows that too. None = not held."""
    if settle is None:
        from lib.president_vault import ORDER_SETTLE_S as settle
    until = 0.0
    for l in row.get('legs') or []:
        if l.get('quota_until'):
            until = max(until, float(l['quota_until']) + settle)
        if l.get('queued_until'):
            until = max(until, float(l['queued_until']) + settle)
        elif _entry_out(l) or (l.get('status') == 'sent' and (l.get('statuscode') in ('0000', '0001') or l.get('broker_ack'))):
            until = max(until, float(l.get('at') or 0) + QUEUED_HOLD_S)
        elif _close_short(l):
            until = max(until, float(l.get('at') or 0) + CLOSE_HOLD_S + settle)
    return until if at < until else None


def _claimed_part(row, moved, left, started):
    """(lots, legs) of a parked row to match against `moved`, the one signed move of the account since it was
    parked (None: none, or not one contract's), which `left` that contract at: the whole row, or its last order
    alone when the account moved by just that much — an earlier one never filled. Alone only at the read that
    would end in the HALT (until then the others' fills may still be on their way), and only when the contract is
    flat (flatten._close_unclaimed's rule): lots left there may be the user's, and whose were closed is not known."""
    legs = row.get('legs') or []
    if moved is not None and abs(left) < 1e-9 and len(legs) > 1 and abs(moved - float(row['lots'])) > 1e-9 \
            and len({*(row.get('reads') or []), started}) >= PENDING_SENT_MAX_READS:
        last = float(legs[-1].get('lots') or 0)
        if last and abs(moved - last) < 1e-9:
            return last, legs[-1:]
    return float(row['lots']), legs


def _park_id(key, row):
    """Stable id of one parked row: its key and the send time of its first leg. The late
    fill's book line carries it (lib.portfolio.book_late_fill), so a claim cut off after
    booking is recognised next round instead of booked a second time."""
    legs = row.get('legs') or [{}]
    return f"{key}@{legs[0].get('at')}"


def _row_booked(key, row):
    """True when the claim already booked `row` (its park id is in the book), None when
    orders.jsonl cannot be read to tell."""
    from lib import portfolio
    try:
        return portfolio.late_fill_booked(_park_id(key, row))
    except OSError as e:
        logging.error(f"[reconciler] {key}: orders.jsonl unreadable ({e}) — can't tell whether the "
                      f"parked row was booked")
        return None


# order_errors kinds for the TW futures notices that are not an exchange refusal: the pages and the
# platform title them by kind (api openclaw/agent_overview._error_events), never as 「下單失敗」
KIND_CLOCK_HOLD = 'clock_skew_hold'     # entries held for this machine's clock; nothing was sent
KIND_NO_REPORT = 'order_unconfirmed'    # 群益 took it and has not reported the fill (the existing kind)
KIND_TW_HOLD = 'tw_entry_hold'          # the parked-send record unreadable or unsaved: entries held, closes go
KIND_CLOCK_UNCHECKED = 'tw_clock_unchecked'  # clock not measured (or past SKEW_MAX_S): closes on this machine's clock
# (the HALTs below write no row: HALT is a full freeze and the platform's halt P1 carries its reason)
_VENUE_WORDS = {venue_traits.PRESIDENT: ('統一', '統一 app '), venue_traits.CAPITAL: ('群益', '群益 app '),
                getattr(venue_traits, 'SINOPAC', None): ('永豐', '永豐 app '),
                getattr(venue_traits, 'FUBON', None): ('富邦', '富邦 app ')}


_VENUE_CN = {'統一': '统一', '群益': '群益', '永豐': '永丰', '富邦': '富邦'}
_VENUE_EN = {'統一': ('President', 'the President app'), '群益': ('Capital', 'the Capital app'),
             '永豐': ('SinoPac', 'the SinoPac app'), '富邦': ('Fubon', 'the Fubon app')}


def _exchange_names(venue):
    """{lang: name} of a venue in a sentence, a TW broker by its short name (= api openclaw/notify._VENUE_NAMES)."""
    v = venue_of(venue) or ''
    zh = _VENUE_WORDS[v][0] if v in _VENUE_WORDS else venue_traits.get(venue_of(v), 'label') or v
    return {'zh': zh, 'cn': _VENUE_CN.get(zh, zh), 'en': _VENUE_EN.get(zh, (zh, ''))[0]}


def _account_names(venue):
    """{lang: name} of the account this process trades: the exchange's name, or this account's own label on a machine
    with several (= api openclaw/notify.account_label; its name is the user's, left as typed)."""
    names, acct = _exchange_names(venue), os.environ.get('BLAVE_ACCOUNT')
    if not acct:
        return names
    v, zh, en = venue_of(acct), names['zh'], names['en']
    try:
        from lib import accounts
        name = str((accounts.accounts().get(acct) or {}).get('name') or '')
    except Exception:   # the exchange's name still says more than nothing
        name = ''
    if not name or name.casefold() in (en.casefold(), zh.casefold(), v):
        return names
    if re.fullmatch(re.escape(en) + r" \d+", name, re.IGNORECASE):
        return dict.fromkeys(names, name)
    own = venue_traits.get(venue_of(v), 'account_name') or venue_traits.get(venue_of(v), 'label') or zh
    if re.fullmatch(f"({re.escape(zh)}|{re.escape(own)})( \\d+)?", name):
        return {'zh': name, 'cn': name, 'en': f"{name} ({en})"}
    return {'zh': f"「{name}」（{zh}）", 'cn': f"「{name}」（{names['cn']}）", 'en': f"{name} ({en})"}


def _pad(name):
    """A name inside a Chinese sentence: a half-width space only where it starts or ends with a letter or digit."""
    return " " * bool(re.match(r"[A-Za-z0-9]", name)) + name + " " * bool(re.search(r"[A-Za-z0-9]$", name))


def _en():
    from lib.portfolio import _machine_lang
    return _machine_lang() == 'en'


def _paused_words(trip=False):
    """(zh, en, cn) of what stopped, by the file the pause is on (`trip`: is about to be written to): one account's own,
    or the whole machine's (designer close-rows-review §1)."""
    try:
        path = guard.halt_on_file() if guard.halted() and not trip else guard.halt_file()
    except AttributeError:   # a half-updated workspace's guard: state/HALT is all it has
        path = guard.HALT_PATH
    if path == guard.HALT_PATH:
        return "自動下單已全部暫停", "All trading paused", "自动下单已全部暂停"
    return "這個帳戶已暫停下單", "Account paused", "这个账户已暂停下单"


def _halt_words(name, app, what, lots, reads, before, now, left=None):
    """The HALT a parked send ends in (both venues). HALT is a full freeze (lib/guard): no entry,
    no close, no stop goes out until 〔啟動下單〕 (or 〔解除暫停〕, the Z-state button). The reason is the platform's halt P1, so it says so.
    After it the lots are the user's (dropped from the park), so it never says "close it if filled": the send is
    most often a close, and a filled close leaves nothing to close — the user checks the position and owns the
    difference (designer halt-unexplained-copy-review §一).
    `left`: the lots the book holds now that the account's move is booked as this close (_seen_close); None: the
    book still counts what it did before the send, and a close pressed before the check can take the user's own.
    Sentences: designer close-rows-review §1."""
    zh_paused, en_paused = _paused_words()[:2]
    if _en():
        en = _VENUE_EN[name][0]
        # the api keeps 200 characters of a halt reason (agent_events halt.fields.reason): 統一, a full contract and three digits is exactly 200.
        # past that, the product alone (TXFA7 → TXF; the pause's `symbol` field keeps the month): fits up to five digits
        book, end = ((", not in Blave's records", f"Check {en} before closing or pressing Start Trading. Any difference is yours to fix.")
                     if left is None else
                     ("", f"Blave now counts {left:g}; the rest is yours and Blave won't touch it. Check {en}, then press Start Trading."))
        text = lambda w: (f"{en} {w}: {abs(lots):g}-lot {'buy' if lots > 0 else 'sell'}, fill unknown{book}. {en_paused}, "
                          f"closes and stops too. {end}")
        return text(what) if len(text(what)) <= 200 else text(what[:3])
    return (f"{name} {what} {'買' if lots > 0 else '賣'} {abs(lots):g} 口沒回報成交，帳戶讀了 {reads} 次都對不上"
            f"（送單前 {before}、現在 {now}）。{zh_paused}，平倉與停損也不會送。"
            + (f"Blave 的紀錄沒算進這筆，核對前別再平倉，可能平錯口數。到{app}核對 {what} 部位，差額 Blave 不會處理。之後再按「啟動下單」。"
               if left is None else
               f"Blave 的紀錄改成 {left:g} 口，帳戶裡其餘的算你自己的，Blave 不會動。到{app}核對後，再按「啟動下單」。"))


def _park_unexplained(msg, symbol, venue, park_id):
    """A parked row the account reads did not explain: HALT with `msg` — its reason is the P1, so no
    order_errors row beside it. A HALT already on (the user's stop — every 全部平倉 park sits under one —
    or any other) keeps its source and reason, as _halt's rule: rewritten, the platform reads a
    reconciler source as an automatic P1 and the user's own reason is gone. The row goes into that
    HALT's `unexplained` list instead (lib/guard.annotate_halt), from which the platform raises the same
    halt P1 once per park id. No order_errors row: its order_unconfirmed copy says closes go on and the
    result follows by itself, both untrue under HALT (canon notifications.md)."""
    # which account and symbol, for the pages
    account = os.environ.get('BLAVE_ACCOUNT')
    where = {'park_id': park_id, 'venue': venue, 'symbol': symbol, **({'account': account} if account else {})}
    if guard.halted():
        annotate = getattr(guard, 'annotate_halt', None)  # a half-updated workspace's guard lacks it
        noted = bool(annotate and annotate({**where, 'at': time.time(), 'reason': msg}))
        guard.audit('park_unexplained_under_halt', venue=venue, symbol=symbol, park_id=park_id,
                    halt_source=(guard.halt_info() or {}).get('source'), reason=msg, noted=noted)
        logging.error(f"[reconciler/{venue}] {symbol}: {msg} — HALT already on, kept as it is"
                      f"{'' if noted else ' (not noted on it: no P1 from the platform)'}")
        return
    try:   # not in `unexplained`: the platform would raise a second P1 from it
        guard.trip_halt(msg, 'reconciler', park_mismatch=where)
    except TypeError:  # a guard from before trip_halt took extra fields
        guard.trip_halt(msg, 'reconciler')


def _release_park(row, park_id, filled):
    """mark_park_released for a settled `row`, and for the orders booked in part it is the rest of (`told`)."""
    from lib import portfolio
    if not filled and any(l.get('unsure') and not l.get('park_id') for l in row.get('legs') or []):
        _release_unsure(park_id)
    else:
        portfolio.mark_park_released(park_id, filled)
    _release_own(row.get('legs'), filled)
    _release_told(row)


def _release_unsure(pid):
    """mark_park_released for an order nothing more is waited for, and whether it filled before the pause is not known."""
    from lib import portfolio
    try:
        portfolio.mark_park_released(pid, False, unsure=True)
    except TypeError:   # a half-updated lib
        portfolio.mark_park_released(pid, False)


def _release_told(row):
    from lib import portfolio
    for pid in row.get('told') or []:
        portfolio.mark_park_released(pid, True)


def _release_own(legs, filled):
    """mark_park_released for the `legs` with an id of their own (_own_id)."""
    from lib import portfolio
    for l in [l for l in legs or [] if l.get('park_id')]:
        pid = l['park_id']
        if l.get('unsure') and not filled:
            _release_unsure(pid)
            continue
        try:
            portfolio.mark_park_released(pid, filled, apart=not filled and not l.get('closes'))
        except TypeError:   # a half-updated lib
            portfolio.mark_park_released(pid, filled)


def _closing_legs(row, sign):
    """The legs of `row` that trade the way of `sign`."""
    legs = [l for l in row.get('legs') or [] if l.get('lots')]
    if abs(sum(float(l['lots']) for l in legs) - float(row['lots'])) > 1e-9:   # the legs of an older, already dropped row are kept
        legs = [{'lots': float(row['lots'])}]
    return [l for l in legs if float(l['lots']) * sign > 0]


def _seen_close(root, venue, contract, moved, row, park_id):
    """(signed lots, lots the book holds after them) the account moved by, as the parked close: at most what was sent
    and what the book holds. None: not a close, no one contract moved that way, a month the bot does not hold (the
    user's), or sent before the book was reset. An unreadable book raises."""
    from lib import portfolio
    book = portfolio.ledger_positions(venue).get(root) or {}
    held = float(book.get('qty') or 0) * (-1 if book.get('side') == 'short' else 1)
    if not moved or held * moved >= 0 or portfolio._sent_before_reset(venue, park_id.rsplit('@', 1)[-1]):
        return None
    month = portfolio._contract_month_fn(venue)
    if book.get('months') and not book.get('months_guess') and month and month(contract) not in book['months']:
        return None
    got = min(abs(moved), abs(held), sum(abs(float(l['lots'])) for l in _closing_legs(row, -held)))
    return (got if moved > 0 else -got, abs(held) - got) if got > 1e-9 else None


def _seen_entry(root, venue, contract, moved, row, park_id):
    """(lots, lots the book holds after them) the account moved by, when an entry never answered and the close parked beside it add up to
    it: the entry filled in part, or both filled, and the book is right with it either way. None: anything else."""
    from lib import portfolio
    book = portfolio.ledger_positions(venue).get(root) or {}
    held = float(book.get('qty') or 0) * (-1 if book.get('side') == 'short' else 1)
    if not moved or held * moved <= 0 or not _row_closes(row) or abs(moved - sum(float(l['lots']) for l in row['legs'])) > 1e-9 \
            or portfolio._sent_before_reset(venue, park_id.rsplit('@', 1)[-1]):
        return None
    month = portfolio._contract_month_fn(venue)
    if book.get('months') and not book.get('months_guess') and month and month(contract) not in book['months']:
        return None
    return moved, abs(held + moved)


def _moved_in_book(root, venue, row, moved):
    """`moved` of a parked close without the months the bot's book does not hold: the user traded those at the same
    time (audit fix-028-book-on-mismatch P2-3). As it is when only one month moved, for a parked entry, on a guessed
    or unreadable book, and when none of the book's months moved. A kept rest (_unexplained_park) stands as long as
    trading is paused: for it one month alone is checked too, and none of the book's means it did not move."""
    from lib import portfolio
    try:
        book = portfolio.ledger_positions(venue).get(root) or {}
        month, side = portfolio._contract_month_fn(venue), -1 if book.get('side') == 'short' else 1
        rest = bool(row.get('rest'))
        if not moved or (len(moved) < 2 and not rest) or not book.get('months') or book.get('months_guess') or not month \
                or any(float(l['lots']) * side > 0 for l in row['legs']):
            return moved
        own = {c: d for c, d in moved.items() if month(c) in book['months']}
        return own if own or rest else moved
    except Exception as e:
        logging.error(f"[reconciler/{venue}] {root}: the book's months are unreadable ({type(e).__name__}: {e})")
        return moved


def _anew(row):
    """(legs, their lots, id) a halted row (None: no row) starts anew with once another order is parked in it. The entries still waited for,
    or, with none, the old legs for the record and no lots. id: of the close before it, whose notice is settled as the next close's is."""
    old = (row or {}).get('legs', [])
    wait = [l for l in old if _entry_out(l) and _row_queued({'legs': [l]}, time.time())]
    told = wait and not (row.get('rest') and row.get('told'))
    legs = wait or [{**l, 'broker_ack': False} if _entry_out(l) else l for l in old]
    return legs, float(sum(float(l['lots']) for l in wait)), next((l['park_id'] for l in reversed(old) if l.get('park_id')), None) if told else None


def _own_id(row, leg, key, shared):
    """A close parked beside an entry still waited for is settled apart from it, so its notice has an id of its own. So has one
    beside 富邦's closes (`closes`): each is booked by itself (_fubon_part)."""
    if leg.get('intent') != 'reduce':
        return
    if any(_entry_out(l) for l in row['legs']):
        leg['park_id'] = shared or f"{key}@{leg['at']}"
    elif row['legs'] and key.startswith(f"{_FUBON_ID}:"):
        leg.update(park_id=f"{key}@{leg['at']}", closes=True)


def _drop_rest(pending, key, save, path, venue, contract, filled):
    """A close sent since filled in full: it closed the lots the kept rest (_unexplained_park) stood for. Refused by the
    park file, the row stays but expects that fill: else the claim reads it as the rest's and books it again."""
    row = pending.pop(key)
    wait = _row_entries(row)
    if wait['legs']:   # an entry whose outcome is not known waits on
        exp = _exp_of(row) or {}
        pending[key] = {**wait, **_exp_as(row, {**exp, contract: float(exp.get(contract, 0.0)) + filled})}
        _release_told(row)
        _release_own([l for l in row['legs'] if not row.get('told')], False)
        _park_saved(save, path, pending, key, venue, key)
        return
    _release_park(row, _park_id(key, row), True)
    try:
        save(pending)
    except OSError:
        if 'net_expected' in row:
            row['net_expected'] += filled
        else:
            row['months_expected'][contract] = row['months_expected'].get(contract, 0.0) + filled
        pending[key] = row
        _park_saved(save, path, pending, key, venue, key)


def _unexplained_park(pending, key, root, venue, contract, moved, lots, expected, net, park_id, ordernos, base):
    """The last read of a parked row the account does not explain (`moved` = how one `contract` moved, None: not one):
    HALT, and what the account moved by is booked as the parked close, the row gone — the book kept at its old
    lots would close the user's own of that month once trading starts (Wei 12-23: the account decides; the user's
    own close cannot be told from ours, so the bot's lots may be what is left to them). HALT first: killed in
    between, the row is still there and this runs again; a booked one is never seen here (its park id). Anything
    not booked keeps its row, halted until the user starts trading. So does what the close still lacks, up to what
    the book holds (`rest`, against `base`, the account now): the broker may fill it while trading is paused, and
    start would then close those lots again, out of the user's own. With no broker_ack or statuscode: once started,
    an unmoved account drops it at once. `hold_until`: how long 全部平倉 does not send beside it (flatten._close_held)."""
    row, (name, app) = pending[key], _VENUE_WORDS[venue]
    try:
        seen, readable = _seen_close(root, venue, contract, moved, row, park_id), True
        part = None if seen else _seen_entry(root, venue, contract, moved, row, park_id)
    except Exception as e:
        logging.error(f"[reconciler/{venue}] {key}: the book is unreadable ({type(e).__name__}: {e}) — read again next round")
        seen = part = None
        readable = False
    before = f"{expected:g} 口" if expected is not None else "不明"
    _park_unexplained(_halt_words(name, app, key, lots, len(row['reads']), before, f"{net:g} 口", (seen or part or (0, None))[1]),
                      key, venue, park_id)
    row['legs'] = [{**l, 'unsure': True} for l in row['legs']]   # whatever comes later does not tell what filled before the pause
    if part:
        _book_entry_part(pending, key, root, venue, contract, part, base)
    elif seen:
        _book_seen(pending, key, root, venue, contract, moved, seen, park_id, ordernos, base)
    elif readable:
        row['halted'] = True


def _book_seen(pending, key, root, venue, contract, moved, seen, park_id, ordernos, base):
    """Books `seen` (_seen_close) as the parked close pending[key]; what it still lacks stays as its `rest` while trading is
    paused. Its order_errors row is released with that rest: until then the order is not done (`told`)."""
    from lib import portfolio
    row = pending[key]
    own = [l for l in row['legs'] if l.get('park_id')]
    wait = [l for l in row['legs'] if own and _entry_out(l)]   # an entry still waited for, the account moved by a close beside it
    if wait:
        ordernos = _row_ordernos({'legs': own})
    _book_late_fill_or_halt(_VENUE_WORDS[venue][0], root, venue, contract, seen[0],
                            _part_id(park_id.rsplit('@', 1)[0], own[0]) if wait else park_id, ordernos)
    left = min(sum(abs(float(l['lots'])) for l in _closing_legs(row, moved)) - abs(seen[0]), seen[1])
    del pending[key]
    if left > 1e-9 and guard.halted():
        now = time.time()
        # an order whose outcome was never known (status unknown) may be out as long as one only acknowledged
        out = {'legs': [{**l, 'status': 'sent'} if l.get('broker_ack') else l for l in (own if wait else row['legs']) if not _entry_out(l)]}
        lots = left if moved > 0 else -left
        rest = {'at': now, 'lots': lots, 'intent': 'reduce', **_by_hand({'by_hand': any(l.get('by_hand') for l in _closing_legs(row, moved))}), **({'park_id': f"{park_id.rsplit('@', 1)[0]}@{now}"} if wait else {})}
        pending[key] = {**{k: row[k] for k in ('root', 'productid') if k in row}, **base, 'reads': [], 'halted': True, 'rest': True,
                        'lots': lots + sum(float(l['lots']) for l in wait), 'hold_until': row.get('hold_until') or _row_queued(out, now),
                        'told': [*(row.get('told') or []), *([] if wait else [park_id]), *(l['park_id'] for l in own if wait or l['park_id'] != park_id)],
                        'legs': [*wait, rest]}
    elif wait:
        pending[key] = {**{k: row[k] for k in ('root', 'productid', 'replayed') if k in row}, **base, 'reads': [],
                        'lots': sum(float(l['lots']) for l in wait), 'legs': wait}
        _release_own(own, True)
        _release_told(row)
    else:
        _release_park(row, park_id, True)
    note = getattr(portfolio, 'note_book_change', None)   # a half-updated workspace's lib lacks it
    if note and guard.halted():
        note(venue, root, 'long' if moved < 0 else 'short', seen[1] + abs(seen[0]), seen[1], 'close_seen')
    guard.audit('mismatch_booked', venue=venue, symbol=root, contract=contract, lots=seen[0], left=seen[1],
                parked=row['lots'], legs=row['legs'], park_id=park_id, waiting=max(left, 0.0))
    logging.warning(f"[reconciler/{venue}] {key}: the account moved {moved:+g} against {float(row['lots']):+g} parked — "
                    f"{seen[0]:+g} booked, the book holds {seen[1]:g}")


def _book_entry_part(pending, key, root, venue, contract, part, base):
    """Books `part` (_seen_entry) as the entry's; what it still lacks and the close stay parked, as a kept rest does (`rest`)."""
    from lib import portfolio
    row, (lots, left) = pending[key], part
    entry = next(l for l in row['legs'] if _entry_out(l) and float(l['lots']) * lots > 0)
    _book_late_fill_or_halt(_VENUE_WORDS[venue][0], root, venue, contract, lots, f"{venue}:{key}:cut{entry['lots']:g}@{entry['at']}",
                            _row_ordernos({'legs': [entry]}))
    guard.audit('mismatch_booked', venue=venue, symbol=root, contract=contract, lots=lots, left=left, parked=row['lots'], legs=row['legs'],
                waiting=float(entry['lots']) - lots)
    now = time.time()
    legs = [{**l, 'lots': float(l['lots']) - lots} if l is entry else l for l in row['legs']]
    pending[key] = {**row, **base, 'legs': legs, 'lots': sum(float(l['lots']) for l in legs), 'reads': [], 'halted': True, 'rest': True,
                    'hold_until': row.get('hold_until') or _row_queued({'legs': [{**l, 'status': 'sent'} for l in legs if l.get('intent') == 'reduce']}, now)}
    note = getattr(portfolio, 'note_book_change', None)   # a half-updated workspace's lib lacks it
    if note:
        note(venue, root, 'long' if lots > 0 else 'short', left - abs(lots), left, 'entry_seen')
    logging.warning(f"[reconciler/{venue}] {key}: the account moved {lots:+g}, all or part of an entry — booked, the book holds {left:g}")


def _rest_moved(pending, key, root, venue, contract, moved, park_id, ordernos, base, started):
    """A kept rest, and the account moved, not by just its lots: the user traded that month beside the broker's late fill.
    As when trading stopped (Wei 12-23), what it moved by comes off the book, at most the rest. Less than the rest waits
    PENDING_SENT_MAX_READS reads while paused: more of the fill may be on its way. False = not settled here."""
    row = pending[key]
    try:
        seen = _seen_close(root, venue, contract, moved, row, park_id)
    except Exception as e:
        logging.error(f"[reconciler/{venue}] {key}: the book is unreadable ({type(e).__name__}: {e}) — read again next round")
        return True
    if not seen:
        return False
    if guard.halted() and abs(moved) < sum(abs(float(l['lots'])) for l in _closing_legs(row, moved)) - 1e-9:
        reads = row.setdefault('reads', [])
        if started not in reads:
            reads.append(started)
        if len(reads) < PENDING_SENT_MAX_READS:
            return True
    _book_seen(pending, key, root, venue, contract, moved, seen, park_id, ordernos, base)
    return True


def _unverified_words(venue, pid):
    name, app = _VENUE_WORDS[venue]
    if _en():
        en, en_app = _VENUE_EN[name]
        return (f"{en} {pid}: an order with no fill report may not be booked. {_paused_words(True)[1]}, closes and "
                f"stops too. Check the {pid} position in {en_app}, then press Start Trading.")
    return (f"{name} {pid} 有一筆沒回報成交，Blave 確認不了它記帳了沒。{_paused_words(True)[0]}，平倉與停損也不會送。"
            f"到{app}核對 {pid} 部位，再按「啟動下單」。")


def _halt_unknown_booked(sym, pid, row, venue=venue_traits.PRESIDENT, key=None):
    """A new leg is parked onto a row whether booked or not is unknown (the book went
    unreadable after this round's send). The merge goes ahead — the order is already
    out, nothing is left to hold back — but if that row was booked the next claim drops
    it by its id and this leg with it, so the user is told and HALT is tripped
    (the _book_late_fill_or_halt pattern). The HALT reason is the user's P1 (the platform's halt
    event): no order_errors row beside it."""
    guard.audit('order_unfilled_park_unverified', venue=venue, symbol=sym, contract=pid,
                park_id=_park_id(key or pid, row))
    try:
        guard.trip_halt(_unverified_words(venue, pid), 'reconciler')
    except Exception as e:
        logging.error(f"[reconciler/{venue}] HALT file not written ({e}) — halted in this process")


CLAIM_SAVE_FAILS_MAX = 3
_claim_save_fails = {}


def _save_claimed(pending, venue, end_of_round=False, path=PENDING_SENT_PATH, save=None):
    """A claim's save of the park file. Never raises: a row the file still holds is
    settled again next round (a booked one by its park id), and a locked file here is
    not a failed account read (it would be counted as one by _get_positions_guarded).
    The claim's last save of a round (`end_of_round`) counts: CLAIM_SAVE_FAILS_MAX
    failed rounds in a row → one order_errors row (P1), since rows the file keeps hold
    their roots' entries back, unseen otherwise."""
    try:
        (save or _save_pending_sent)(pending)
        if end_of_round:
            _claim_save_fails.pop(venue, None)
        return True
    except OSError as e:
        _keep_outside(path, pending)
        held = _rows_outside(path)
        if held and end_of_round:
            # rows the park file lacks, and it still refuses them: HALT again, as when they were parked
            logging.error(f"[reconciler/{venue}] park file not saved ({type(e).__name__}: {e}) while "
                          f"{', '.join(held)} is held outside it — HALT")
            _unsaved_halt(venue, next(iter(held)))
            return False
        n = _claim_save_fails.get(venue, 0)
        if end_of_round:
            n = _claim_save_fails[venue] = n + 1
        logging.warning(f"[reconciler/{venue}] park file not saved ({type(e).__name__}: {e}, {n} in a row) — "
                        f"the row is settled again next round")
        if end_of_round and n == CLAIM_SAVE_FAILS_MAX and not _tw_hold_row_ok():
            _claim_save_fails[venue] = n - 1   # held back under HALT: the first refused round after it writes the row
        elif end_of_round and n == CLAIM_SAVE_FAILS_MAX:
            from lib import portfolio
            logging.error(f"[reconciler/{venue}] {path} refused {n} rounds in a row — another program "
                          f"(an antivirus scan) may hold it")
            # the rows the file still holds are what the next close is judged by
            portfolio._record_order_error('TXF/MXF/TMF', venue, _hold_words(venue, getattr(pending, 'main', {}), saved=False),
                                          extra={'kind': KIND_TW_HOLD})
        return False


def _row_ordernos(row):
    return [str(l.get('orderno') or l.get('seq_no')) for l in row.get('legs') or [] if l.get('orderno') or l.get('seq_no')]


def _book_late_fill_or_halt(name, root, venue, contract, lots, park_id, ordernos=None, legs=(), **more):
    """book_late_fill with the park id; None (nothing booked) too when `legs`, the orders it was, are closes sent before the book was
    zeroed: it does not hold them. Any failure (book unreadable, append refused,
    HALT file refused inside it) → HALT here (its reason is the user's P1, the platform's halt
    event), then re-raised: the park row is still on disk, so the next round books it — once, by its id."""
    from lib import portfolio
    try:
        if legs and all(l.get('intent') == 'reduce' and l.get('at') for l in legs) and portfolio._zeroed_since(
                root, {'reduce_only': True, 'parked_at': max(float(l['at']) for l in legs), 'venue': venue}):
            guard.audit('order_unparked_dropped_zeroed', venue=venue, symbol=root, lots=lots)
            return None
        if ordernos:
            return portfolio.book_late_fill(root, venue, contract, lots, park_id=park_id, ordernos=ordernos, **more)
        return portfolio.book_late_fill(root, venue, contract, lots, park_id=park_id)
    except Exception as e:
        # HALT is a full freeze; the row stays, so the round after 解除暫停 books it (once, by its park id)
        if _en():
            msg = (f"{_VENUE_EN.get(name, (name,))[0]} {contract}: a late {abs(lots):g}-lot fill wasn't recorded. "
                   f"{_paused_words(True)[1]}, closes and stops too. Check {root}, then press Start Trading; Blave records it next round.")
        else:
            msg = (f"{name} {contract} 有 {abs(lots):g} 口晚到的成交記不進帳本。{_paused_words(True)[0]}，平倉與停損也不會送。"
                   f"核對 {root} 部位後按「啟動下單」，Blave 下一輪會再記一次。")
        logging.error(f"[reconciler/{venue}] {contract}: late fill of {lots:+g} lots not booked "
                      f"({type(e).__name__}: {e}) — HALT, the park row is kept")
        try:
            guard.trip_halt(msg, 'reconciler')
        except Exception as e2:
            logging.error(f"[reconciler/{venue}] HALT file not written ({e2}) — halted in this process; "
                          f"the park row keeps the root waiting after a restart")
        raise


def _entry_out(leg):
    """An entry whose outcome is not known, whatever the broker did say (Wei 12-26): it may still fill, so it waits QUEUED_HOLD_S from
    its send. The park of each broker marks it so (`broker_ack`). A close: _close_short."""
    return leg.get('intent') == 'entry' and bool(leg.get('broker_ack'))


def _close_short(leg):
    """A close never answered, or reported only in part: the next automatic one waits CLOSE_HOLD_S for it (Wei 12-26). One the
    broker took and reported nothing of waits as before. 統一's and 群益's is marked `brief`: a close the user presses goes by `broker_ack`,
    and is not held by this one (manager/flatten._close_held)."""
    return leg.get('intent') == 'reduce' and (bool(leg.get('brief')) or bool(leg.get('broker_ack')) and leg.get('status') in ('unknown', 'filled'))


def _unanswered(venue, result):
    """The broker never said it has this order (統一's last code may, after the wait for the first one ended), or 富邦
    gave an order number and its end could not be read (the line dropped)."""
    if venue == _FUBON_ID and result.get('broker_status') == 'unknown':
        return True
    return _said(venue, result) != 'took' and not (result.get('status') == 'sent' and result.get('statuscode') in ('0000', '0001'))


def _brief(venue, result, intent):
    """{'brief': True} for the leg of such a close of 統一 or 群益; {}: the broker took it whole, or said it is over."""
    if intent != 'reduce' or venue not in (venue_traits.PRESIDENT, venue_traits.CAPITAL) \
            or venue == venue_traits.PRESIDENT and _president_over(result.get('statuscode')):
        return {}
    return {'brief': True} if float(result.get('fill_qty') or 0) or _unanswered(venue, result) else {}


def _part_id(key, leg):
    """The book id of one parked order booked apart from its row: _park_id is the whole row's, and another row's once this leg is gone."""
    return f"{key}:part@{leg.get('at')}"


def _row_alone(row, one):
    """The one parked order the account moved by (`one`) when it is not all of them, in a row with an order never answered:
    the others stay parked. Two of the same lots: the earlier one, so what is left is the one with longer to wait."""
    legs = row['legs']
    if one is None or (row.get('halted') and not row.get('rest')) or len(legs) < 2 \
            or not any(_entry_out(l) or _close_short(l) for l in legs) \
            or abs(one - float(row['lots'])) < 1e-9 or abs(sum(float(l['lots']) for l in legs) - float(row['lots'])) > 1e-9:
        return None
    return next((l for l in legs if abs(float(l['lots']) - one) < 1e-9), None)


def _row_closes(row):
    """Signed lots of the closes parked beside an entry never answered; 0: not such a row."""
    return sum(float(l['lots']) for l in row['legs'] if l.get('intent') == 'reduce') if any(_entry_out(l) for l in row['legs']) else 0.0


def _lots_told(row, one, lots):
    """The lots the pause names: with an entry waited for beside a close, only the orders on the side the account moved to (the close's
    when it is not one month that moved), not their sum."""
    closes = _row_closes(row)
    if not closes:
        return lots
    return closes if one is None else sum(float(l['lots']) for l in row['legs'] if float(l['lots']) * one > 0) or lots


def _exp_as(row, exp):
    """`exp` {contract: lots the account should show} (None: not known) as `row` keeps it: 統一's row is one contract's."""
    return {'net_expected': sum(float(v) for v in exp.values())} if 'net_expected' in row else {'months_expected': exp}


def _exp_of(row):
    """…and back: {contract: lots}, or None."""
    return {row['productid']: float(row['net_expected'])} if 'net_expected' in row else row.get('months_expected')


def _row_less(row, gone, moved, now):
    """`row` without the order `gone`, booked: what the account should show then. `now` (the account as it is) unless what
    moved besides it is just what is left: that fills too, and is still to be booked."""
    row['legs'] = [l for l in row['legs'] if l is not gone]
    row['lots'], row['reads'] = sum(float(l['lots']) for l in row['legs']), []
    exp, lots = _exp_of(row) or {}, float(gone['lots'])
    for c in moved or {}:
        rest = [d for d in {**moved, c: moved[c] - lots}.values() if abs(d) > 1e-9]
        if len(rest) == 1 and any(abs(rest[0] - n) < 1e-9 for n in (row['lots'], *(float(l['lots']) for l in row['legs']))):
            row.update(_exp_as(row, {**exp, c: float(exp.get(c, 0.0)) + lots}))
            return
    row.update(_exp_as(row, now))


def _row_entries(row, exp=None):
    """`row` as its entries never answered alone, once what was parked beside them is settled or dropped: each keeps its own
    QUEUED_HOLD_S from its send, a pause and a start in between or not."""
    legs = [l for l in row['legs'] if _entry_out(l)]
    return {'root': row['root'], 'lots': sum(float(l['lots']) for l in legs), 'legs': legs, 'reads': [],
            **_exp_as(row, _exp_of(row) if exp is None else exp), **{k: row[k] for k in ('productid', 'replayed', 'unmoved_at') if k in row}}


def _claim_rows(pending, venue, nets, started, settle, root_of, path, save_file, skip=()):
    """One round's claim of a TW broker's parked rows against `nets`, the account read that started at `started`: exactly one month
    moved by the parked lots → booked there; nothing moved → not taken, cleared (held past the open / QUEUED_HOLD_S when the broker
    took it unreported or an entry was never answered / CLOSE_HOLD_S when a close was never answered or reported in part); anything else →
    PENDING_SENT_MAX_READS reads, then HALT. A row is one root's with every month's expected net, or one contract's (統一's:
    `net_expected`, its key the contract). `root_of`: a contract's root (not asked for a row of one contract). `skip`: rows the
    account cannot tell of now."""
    from lib import portfolio
    try:
        booked = portfolio._booked_park_ids('late_fill_park_id')
    except OSError:
        booked = set()
    save = lambda: _save_claimed(pending, venue, path=path, save=save_file)  # noqa: E731
    todo = list(pending.items())
    for key, row in todo:
        if key in skip or row.get('limit') or _limit_waits(pending, key, started):
            continue   # _fubon_claim_limits'; what the account did says nothing of an order beside one that may still fill
        of_one = 'net_expected' in row   # 統一's: a row of one contract
        root, named = (row['root'], {'contract': key}) if of_one else (key, {})
        exp = {key: float(row['net_expected'])} if of_one else row.get('months_expected')
        row_key = key if of_one else f"{venue}:{root}"
        park_id = _park_id(row_key, row)
        moved = None
        if isinstance(exp, dict):
            codes = set(exp) if of_one else {c for c in nets if root_of(c) == root} | set(exp)
            moved = {c: nets.get(c, 0.0) - float(exp.get(c, 0.0)) for c in codes}
            moved = {c: d for c, d in moved.items() if abs(d) > 1e-9}
            moved = moved if of_one else _moved_in_book(root, venue, row, moved)
        contract = key if of_one else next(iter(moved)) if moved and len(moved) == 1 else None
        one = moved.get(contract, 0.0) if contract is not None else None
        lots, legs = _claimed_part(row, one, nets.get(contract, 0.0) if one is not None else None, started)
        expected = sum(float(v) for v in exp.values()) if isinstance(exp, dict) else None
        now = {key: float(nets.get(key, 0))} if of_one else {c: v for c, v in nets.items() if root_of(c) == root}
        net = sum(now.values())
        base = {'net_expected': net} if of_one else {'months_expected': now}
        ordernos = _row_ordernos({'legs': legs})
        alone = next((l for l in row['legs'] if _part_id(row_key, l) in booked), None)   # booked, and the save after it did not come
        if alone is None and park_id not in booked:
            alone = _row_alone(row, one)
            if alone is None and venue == _FUBON_ID and one is not None and abs(one - float(row['lots'])) > 1e-9:
                alone = _fubon_part(root, row, one, nets.get(contract, 0.0), started)
        if alone is not None and len(row['legs']) > 1:
            pid, part = alone.get('park_id') or f"{row_key}@{alone.get('at')}", _part_id(row_key, alone)
            took = False if part in booked else _book_late_fill_or_halt(
                _VENUE_WORDS[venue][0], root, venue, contract, float(alone['lots']), part, _row_ordernos({'legs': [alone]}), [alone])
            _row_less(row, alone, moved, now)
            settled = row if row.get('rest') and not any(l.get('intent') == 'reduce' for l in row['legs']) else {}
            if settled:
                row = pending[key] = _row_entries(row)
            save()
            portfolio.mark_park_released(pid, True)
            _release_told(settled)
            guard.audit('late_fill_dropped_after_reset' if took is None else 'late_fill_adopted', venue=venue,
                        symbol=root, **named, lots=float(alone['lots']), legs=[alone], park_id=pid)
            todo.append((key, row))   # what is left, by this same read
        elif park_id in booked or alone is not None:
            del pending[key]
            save()
            guard.audit('late_fill_already_booked', venue=venue, symbol=root, **named, lots=lots,
                        park_id=park_id)
            _release_park(row, park_id, True)
        elif one is not None and abs(one - lots) < 1e-9 and not _row_closes(row):
            # an entry and a close that add up to it: the one on that side filled in part, or both filled. Not known which, so as one
            # filled in part (_unexplained_park): what it lacks and the other are both waited for
            took = _book_late_fill_or_halt(_VENUE_WORDS[venue][0], root, venue, contract, lots, park_id,
                                           ordernos, row['legs'])
            del pending[key]
            save()
            _release_park(row, park_id, True)
            if took is None:  # sent before an unbind emptied this book: the user's now, not booked
                guard.audit('late_fill_dropped_after_reset', venue=venue, symbol=root,
                            contract=contract, lots=lots, legs=row['legs'], park_id=park_id)
            else:
                guard.audit('late_fill_adopted', venue=venue, symbol=root, contract=contract,
                            lots=lots, legs=row['legs'], park_id=park_id)
                logging.warning(f"[reconciler/{venue}] {key}: the account shows the {lots:+g} lots in "
                                f"{contract} the order reported no fill for — booked, not re-sent")
        elif moved == {} and row.get('rest') and guard.halted():
            continue  # what is left of a close booked in part (_unexplained_park): its fill may still come
        elif moved == {} and _row_queued(row, started, settle):
            beside = [l for l in row['legs'] if not _entry_out(l)]
            out = _row_queued({'legs': beside}, started, settle)
            _look_again(venue, out or _row_queued(row, started, settle), close=bool(out))
            over = [] if (row.get('halted') and guard.halted()) or out else beside
            whole = abs(sum(float(l['lots']) for l in row['legs']) - float(row['lots'])) < 1e-9   # not a rebuilt older row
            if over and whole and _entry_out(row['legs'][0]):
                # only the entry holds the row: a close beside it did not fill, and holds no next one
                settled, row = row, _row_entries(row)
                pending[key], lots = row, row['lots']
                save()
                guard.audit('unfilled_order_cleared', venue=venue, symbol=root, **named,
                            lots=sum(float(l['lots']) for l in over), legs=over)
                _release_own(over, False)
                _release_told(settled)
            if venue in (_SINOPAC_ID, _FUBON_ID) and float(row.get('unmoved_at') or 0) <= max((float(l.get('at') or 0) for l in row['legs']), default=0.0):
                row['unmoved_at'] = started  # manager/flatten lets the user close again from here, and 富邦's next close goes
                save()
            logging.info(f"[reconciler/{venue}] {key}: {lots:+g} lots may still be queued at the broker")
        elif moved == {}:
            del pending[key]
            save()
            guard.audit('unfilled_order_cleared', venue=venue, symbol=root, **named, lots=lots,
                        legs=row['legs'])
            _release_park(row, park_id, False)
            logging.info(f"[reconciler/{venue}] {key}: the {lots:+g} lots did not fill (account "
                         f"unchanged) — cleared, the next diff may send again")
        elif row.get('rest') and one is not None and _rest_moved(pending, key, root, venue, contract,
                                                                 one, park_id, ordernos, base, started):
            save()
        elif row.get('halted'):
            if guard.halted():
                continue
            left = _row_entries(row, now)
            if left['legs'] and _row_queued(left, started, settle):
                pending[key], gone = left, [l for l in row['legs'] if not _entry_out(l)]
                save()
                guard.audit('parked_order_dropped', venue=venue, symbol=root, **named, legs=gone, waiting=left['lots'])
                _release_own(gone, False)
                _release_told(row)
                logging.warning(f"[reconciler/{venue}] {key}: HALT cleared, the account as it is now is what the "
                                f"{left['lots']:+g} lots never answered are waited for against")
                continue
            del pending[key]
            save()
            guard.audit('parked_order_dropped', venue=venue, symbol=root, **named, lots=lots,
                        legs=row['legs'])
            _release_park(row, park_id, False)
            logging.warning(f"[reconciler/{venue}] {key}: HALT cleared with {lots:+g} parked lots still "
                            f"unexplained — dropped as the user's; entries resume")
        else:
            reads = row.setdefault('reads', [])
            if started not in reads:
                reads.append(started)
            if len(reads) < PENDING_SENT_MAX_READS:
                if any(l.get('intent') == 'reduce' for l in row['legs']):
                    _look_again(venue, started + 60)   # what it did not close is open: counted a minute apart, not a heartbeat
                logging.warning(f"[reconciler/{venue}] {key}: account {net:+g} does not explain the "
                                f"{lots:+g} parked lots ({len(reads)}/{PENDING_SENT_MAX_READS} reads)")
                continue
            _unexplained_park(pending, key, root, venue, contract,
                              one, _lots_told(row, one, lots), expected, net, park_id, ordernos, base)
            save()
    _save_claimed(pending, venue, end_of_round=True, path=path, save=save_file)


@_one_at_a_time('PENDING_SENT_PATH', claim=True)
def _president_claim_pending(started):
    """Match every parked order against the snapshot whose read started at
    `started` (already caught up with the last send): _claim_rows. A matched row is booked
    first, under its park id (_park_id), then dropped from the file: a failure
    or a kill anywhere in between leaves the row, and the next round either
    finds the id in the book (drops the row) or books it — never twice, never
    silently lost. A booking failure HALTs (_book_late_fill_or_halt)."""
    try:
        pending = _parked(PENDING_SENT_PATH)
    except PendingUnreadable as e:
        _note_pending_unreadable(None, e)
        _tell_filled(PENDING_SENT_PATH, venue_traits.PRESIDENT)
        return
    _book_filled_records(pending, PENDING_SENT_PATH, venue_traits.PRESIDENT, lambda: _save_claimed(pending, venue_traits.PRESIDENT))
    if not pending:
        _flush_settled(pending, PENDING_SENT_PATH, _save_pending_sent)
        return
    from lib import account_president
    no_data = getattr(account_president, 'positions_from_no_data', None)
    try:
        no_data_read = callable(no_data) and no_data()
    except Exception:
        no_data_read = False  # no readable snapshot: the read below fails (or is faked) as it always did
    if no_data_read:
        # a 查無資料 empty read says nothing about a parked order: matched against it a filled entry looks
        # unfilled (cleared, then sent again) and a parked close looks like a late fill (the book zeroed
        # over held lots). Claim nothing this round; the rows wait for a read with positions.
        logging.info("[reconciler/president] positions read is 查無資料 — parked orders not claimed this round")
        # the rows are unchanged, but the round's save still runs: it is what moves rows held outside the park
        # file (its side file, this process) back into it (_save_claimed / _keep_outside)
        _save_claimed(pending, venue_traits.PRESIDENT, end_of_round=True)
        return
    from lib.president_vault import ORDER_SETTLE_S
    _claim_rows(pending, venue_traits.PRESIDENT, _president_nets(), started, ORDER_SETTLE_S, None, PENDING_SENT_PATH, _save_pending_sent)


def _president_get_positions(claim=False):
    """{symbol: {'side', 'size': lots, 'exchange'}} from the worker snapshot.
    Errors propagate (stale / worker down / one root in two months / an open
    interest the snapshot can't pin down) — never {}. `claim`: a reconcile
    round's read (the daemon, via _get_positions_guarded) — parked orders are
    claimed and may write the book; a read-only caller (seed_ledger) never does."""
    from lib import account_president, order_president
    from lib.portfolio import book_months
    ok, started, last = order_president.snapshot_caught_up()
    if not ok:
        raise PresidentCacheLagError(f"統一快照(查詢開始 {started:.0f})未晚於最後一筆下單({last:.0f})"
                                     f"加寬限——本輪跳過,等下一輪快取更新")
    if claim:
        _president_claim_pending(started)  # before the book is read: a claimed fill is in this diff
    owned = book_months(venue_traits.PRESIDENT)
    raw = account_president.get_positions({}, book_months=owned)
    manual = ([] if owned is None
              else account_president.split_position_rows(book_months=owned)[2])
    by_root = {}
    for r in manual:
        ym = account_president.contract_month(r['productid'])
        by_root.setdefault(r['root'], {})[ym] = by_root.get(r['root'], {}).get(ym, 0.0) + r['net']
    _note_manual_months(venue_traits.PRESIDENT, [(r['productid'], r['net']) for r in manual], by_root, lambda: _calendar_months(manual))
    return {sym: {'side': p['side'], 'size': p['size'], 'exchange': venue_traits.PRESIDENT,
                  'months': {account_president.contract_month(p['productid']):
                             p['size'] if p['side'] == 'long' else -p['size']}}
            for sym, p in raw.items()}


def _president_close_waits(sym, signed_diff, rows, nets):
    """A close of the same side is parked (`rows`) and that contract holds lots beside the bot's: before that send
    (net_expected; not known: any month of it) or now."""
    from lib import portfolio
    book = float((portfolio.ledger_positions(venue_traits.PRESIDENT).get(sym) or {}).get('qty') or 0)
    return bool(book) and any(
        any(float(l.get('lots') or 0) * signed_diff > 0 for l in r.get('legs') or [])
        and max(abs(float(r['net_expected'])) if r.get('net_expected') is not None else
                max((abs(float(n)) for c, n in nets.items() if str(c).startswith(sym)), default=0.0),
                abs(float(nets.get(pid) or 0))) > book + 1e-9 for pid, r in rows)


_president_told = set()   # park ids whose wait was said
_president_rows = set()   # (park id, close_waits, close_waits_short) a close's row was written with


def _note_president_close(sym, leg, requested, got, sent_at, park_id, nets):
    """The order_errors row of a close 統一 has not reported in full (Wei 12-26), as the other three's. With no lots of the user's beside
    it the next close goes at the next read, into the same parked row: said once for that row, not for each."""
    from lib.portfolio import _record_order_error
    pid, lots, said = leg.get('symbol'), int(abs(requested)), _said(venue_traits.PRESIDENT, leg)
    short = park_id is not False and (bool(got) or _unanswered(venue_traits.PRESIDENT, leg))
    waits = park_id is False or short or bool(_queued_until()) or _president_close_waits(
        sym, requested, [(pid, {'legs': [{'lots': requested}], 'net_expected': float(nets.get(pid) or 0)})], nets)
    if park_id and (park_id, waits, short) in _president_rows:
        return
    extra = _close_row(sym, venue_traits.PRESIDENT, sent_at, got, short)
    if not waits:
        extra.pop('close_waits')
    if park_id is False:
        extra['unparked'], msg = True, _unparked_words(venue_traits.PRESIDENT, sym, lots - got, True, said='took' if got else said)
    else:
        extra['park_id'] = park_id
        msg = _short_close_words(venue_traits.PRESIDENT, sym, lots, got, said) if short else \
            _took_close_words(venue_traits.PRESIDENT, sym, lots, waits)
    if _record_order_error(sym, venue_traits.PRESIDENT, msg, extra=extra) and park_id:
        _president_rows.add((park_id, waits, short))


def _note_president_wait(sym, signed_diff, rows):
    """Audit only (the parked close has its order_errors row: _note_president_close): the next close is
    held for one 統一 took and has not reported, once per parked row."""
    for pid, row in rows:
        park_id = _park_id(pid, row)
        legs = [l for l in row['legs'] if float(l['lots']) * signed_diff > 0]
        until = _row_queued({'legs': legs}, time.time())
        if park_id in _president_told or not until:
            continue
        _president_told.add(park_id)
        guard.audit('close_waits_for_report', venue=venue_traits.PRESIDENT, symbol=sym, contract=pid,
                    lots=sum(float(l['lots']) for l in legs), park_id=park_id, until=until)


def _president_over(code):
    from lib import president_vault
    over = getattr(president_vault, 'order_over', None)   # a half-updated lib: as not known
    return bool(over and over(code))


def _president_place_order(symbol, signed_diff, asset_spec=None, reduce_only=False):
    """signed_diff in LOTS (> 0 buy), round-half-up like Capital. reconcile()
    already split the diff by the BOOK (references/manager.md § self_ledger):
    a reduce_only leg is a close of the bot's own lots — capped at what the
    account holds by lib.portfolio.hand_wired_reduce_cap — and goes to the
    contract month the book holds; any other leg is an entry (the month the
    book holds, else the computed near month). The broker's net position never
    decides which is which: a user's lots in the same month would otherwise be
    closed as if they were the bot's."""
    import math
    from lib import order_president
    from lib.portfolio import book_months

    sym = str(symbol).upper()
    if sym not in order_president.ROOTS:
        raise RuntimeError(f"president: {symbol!r} is not TXF/MXF/TMF — only TW index futures "
                           f"are wired")
    lots = math.floor(abs(signed_diff) + 0.5)  # round-half-up; NOT round() (banker's rounding)
    if lots < 1:
        return False
    action = 'buy' if signed_diff > 0 else 'sell'
    owned = book_months(venue_traits.PRESIDENT)
    months = None if owned is None else owned.get(sym, set())
    try:
        rows = [(pid, r) for pid, r in _parked(PENDING_SENT_PATH).items() if r.get('root') == sym]
        parked, unread = [pid for pid, _r in rows], False
    except PendingUnreadable as e:
        # unknown whether lots are parked: entries wait, closes go — but for the rows held here and what may still fill
        unread = True
        rows = [(pid, r) for pid, r in _rows_outside(PENDING_SENT_PATH).items()
                if r.get('root') == sym]
        parked = [pid for pid, _r in rows] or ['?']
        _note_pending_unreadable(sym, e)
    if reduce_only and unread:
        began = _read_began(venue_traits.PRESIDENT)
        more = _unread_rows(PENDING_SENT_PATH, venue_traits.PRESIDENT, sym, signed_diff, began)
        if more:
            _look_again(venue_traits.PRESIDENT, max(_row_queued(r, began) or 0.0 for r in more.values()))
        rows += [(pid, r) for pid, r in more.items() if pid not in dict(rows)]
    # until a snapshot started past the open settles the row (the claim drops or books it)
    queued = any(l.get('queued_until') for _pid, r in rows for l in r.get('legs') or [])
    if reduce_only and queued:
        # the close sent before the open is still queued there: another is refused 9868
        logging.info(f"[reconciler/president] {sym}: close of {lots} waits — the one sent before "
                     f"the open is queued at the broker")
        _closes_deferred.add(sym)
        return False
    if reduce_only and (_tw_close_held(sym, venue_traits.PRESIDENT)
                        or _tw_halt_close_held(sym, venue_traits.PRESIDENT) or _start_close_held(sym, venue_traits.PRESIDENT)):
        _closes_deferred.add(sym)
        return False
    until = _broker_shut_until.get(venue_traits.PRESIDENT)
    if until is not None and time.time() < until:
        # the broker itself said the market is shut (9901: a holiday, a typhoon): no send — and no
        # login — until the next session; a held close says so (the same row, deduped)
        if reduce_only:
            _closes_deferred.add(sym)
            _note_broker_shut(sym, True)
        _wake_at(until)
        logging.info(f"[reconciler/president] {sym}: {'close' if reduce_only else 'entry'} of {lots} waits — "
                     f"統一 answered the market is shut; next try at the next session")
        return False
    if not reduce_only:
        if guard.halted():
            return False
        if sym in _closes_deferred:
            logging.warning(f"[reconciler/president] {sym}: entry of {lots} waits — this round's close "
                            f"of {sym} was deferred, the position is still open")
            return False
        if parked:
            logging.info(f"[reconciler/president] {sym}: entry of {lots} waits — {', '.join(parked)} "
                         f"reported no fill and is not claimed yet (see _president_claim_pending)")
            return False
        if _tw_entry_held(sym, venue_traits.PRESIDENT):
            return False
    # net_before must come from a snapshot read AFTER the last send settled — the
    # one the lib's own check (_claim → snapshot_caught_up) will also accept. A
    # flip's entry leg runs seconds after its close: a net read from the older
    # snapshot would park the wrong baseline (a false P1, or a real fill never
    # booked). Not caught up → nothing sent this round (the lib would refuse too).
    ok, _started, _last = order_president.snapshot_caught_up()
    if not ok:
        if reduce_only:
            _closes_deferred.add(sym)
            logging.warning(f"[reconciler/president] {sym}: close of {lots} deferred — the snapshot has "
                            f"not caught up with the last order; no {sym} entry this round")
        else:
            logging.info(f"[reconciler/president] {sym}: entry of {lots} waits — the snapshot has not "
                         f"caught up with the last order")
        return False
    net_before = _president_nets()
    if reduce_only and any(_close_short(l) and float(l['lots']) * signed_diff > 0 for _pid, r in rows for l in r.get('legs') or []):
        logging.info(f"[reconciler/president] {sym}: close of {lots} waits — the one sent before was not reported in full and may still fill")
        _note_president_wait(sym, signed_diff, rows)
        _closes_deferred.add(sym)
        return False
    if reduce_only and _president_close_waits(sym, signed_diff, rows, net_before):
        # 統一 refuses a close beyond the lots held, but not one that takes the user's own of the month: with some
        # there, the close sent before is claimed first. With none, a second one goes at once, as ever
        logging.info(f"[reconciler/president] {sym}: close of {lots} waits — the one sent before is not claimed "
                     f"yet and the account holds more than the book")
        _note_president_wait(sym, signed_diff, rows)
        _closes_deferred.add(sym)
        return False
    if reduce_only and unread:
        lots = _less_unread_filled(PENDING_SENT_PATH, venue_traits.PRESIDENT, sym, signed_diff, lots, net_before)
        if not lots:
            return False
    session_closed = getattr(order_president, 'SessionClosed', ())
    began = time.time()   # the park is only made after its answer
    if reduce_only:
        try:
            leg = _tw_send(sym, venue_traits.PRESIDENT, lambda: order_president.place_futures_market_order(
                {}, sym, action, lots, 'reduce', book_months=months), lots)
        except session_closed as e:
            _closes_deferred.add(sym)
            if getattr(e, 'from_broker', False):
                logging.warning(f"[reconciler/president] {sym}: close of {lots} refused, market shut — {e}")
                _president_broker_shut(sym, True, e)
                return False
            # the lib's window refused it before any login, on the clock the hold above passed:
            # only at an edge. Said once per cooldown (the next minute retries), as a plain row:
            # the existing kinds all say closes go
            from lib.portfolio import _order_error_fresh, _record_order_error
            _wake_at(time.time() + 60)
            logging.info(f"[reconciler/president] {sym}: close of {lots} deferred — {e}")
            msg = "統一期貨現在不收單，這次平倉沒送出，一分鐘後再送。"
            _record_order_error(sym, venue_traits.PRESIDENT, msg,
                                repeat=not _order_error_fresh(sym, msg, 'reduce'))
            return False
    else:
        try:
            leg = _tw_send(sym, venue_traits.PRESIDENT, lambda: order_president.place_futures_market_order(
                {}, sym, action, lots, 'entry', book_months=months))
        except session_closed as e:
            logging.info(f"[reconciler/president] {sym}: entry of {lots} waits — {e}")
            if getattr(e, 'from_broker', False):
                _president_broker_shut(sym, False, e)
            return False
        except order_president.EntryDeferred as e:
            # the snapshot has not caught up with the last order (a flip's close
            # leg, a moment ago): the entry picks its month next round —
            # scheduled, not an error, nothing sent. This is also what keeps an
            # entry from opening behind an unconfirmed close: _claim writes the
            # send marker before the close even logs in, and snapshot_caught_up
            # wants a read STARTED ≥ ORDER_SETTLE_S after that marker — a close
            # that returned within its confirm_timeout (15 s < 20 s) can never
            # have such a read yet; tests/check_president_lib.py pins the proxy
            # (a close that took longer is already in the read it then waits for)
            logging.info(f"[reconciler/president] {sym}: entry of {lots} deferred — {e}")
            return False
    if leg.get('status') == 'unknown':
        # a code the SDK does not define, or an entry whose send raised (no code): nothing is resent, the unfilled lots are parked below
        logging.warning(f"[reconciler/president] {sym}: broker status {leg.get('ack')!r} "
                        f"does not tell the outcome — not resent")
    requested = lots if action == 'buy' else -lots
    got = float(leg.get('fill_qty') or 0)
    if got < lots or leg.get('symbol') in dict(rows) or unread:
        waits = not _president_over(leg.get('statuscode'))
        park_id = _president_park_unfilled(sym, dict(leg, intent='reduce' if reduce_only else 'entry', broker_ack=waits and not reduce_only),
                                           requested, net_before.get(leg.get('symbol'), 0))
        if waits and got < lots and park_id is not None and reduce_only:
            _note_president_close(sym, leg, requested, got, began, park_id, net_before)
        elif waits and got < lots and park_id is not None:
            _note_entry_waits(sym, venue_traits.PRESIDENT, began, lots, got, park_id, _said(venue_traits.PRESIDENT, leg))
    return {
        'avg_price':       float(leg.get('avg_fill_price') or 0.0),
        'executed_qty':    float(leg.get('fill_qty') or 0),
        'exchange':        venue_traits.PRESIDENT,
        'resolved_symbol': leg.get('symbol'),
        'status':          leg.get('status'),
        'ack':             leg.get('ack'),
        'statuscode':      leg.get('statuscode'),
        'orderno':         leg.get('orderno'),
        'sent_qty':        lots,
        'sent_symbol':     leg.get('symbol'),
    }


# ── SinoPac (永豐期貨) hand-wired path ───────────────────────────────────────
# Routed only while lib/venue_traits lists "futures" for 永豐 (hand_wired follows it). Lots end to
# end, positions from lib/sinopac_worker's snapshot (read through lib/account_sinopac), the
# snapshot keyed by month code like 統一's.
# The read-your-writes marker is machine-wide (lib/sinopac_vault): one worker sends every order
# and one list_positions reads every month, and M0-b's lag was the whole account reading [].
# Its account held one position, so whether the lag is per row or the whole list is not known; a
# per-contract marker would trust a read for one root while another's send is unsettled. The cost:
# a flatten's first close waits inside manager/flatten.TURN_SETTLE_BUDGET_S (25 s), and each
# further root's close waits up to lib/sinopac_vault.ORDER_SETTLE_S in the worker before its pre-send read —
# send time that tests/check_turn_money_lock.py's sum does not count (it counts no venue's sends).
# Parked sends follow 群益's rule, per root with every month's expected net: an outcome the worker
# never reported (OrderNotConfirmed) does not name its month. A send is parked when it came back
# 'sent' (IOC with no fill seen; broker_ack while 永豐's status was not final) or unknown;
# _sinopac_claim_pending settles it from the first snapshot read ORDER_SETTLE_S past the send — an entry
# taken or never answered is not read as unfilled for QUEUED_HOLD_S, a close never answered for CLOSE_HOLD_S.
SINOPAC_PENDING_PATH = 'state/sinopac_pending_sent.json'


class SinopacCacheLagError(CapitalCacheLagError):
    """The 永豐 snapshot's read started before this machine's last send had settled (M0-b: the
    position read lags a fill) — skip the round, not a failed read."""


def _sinopac_acct():
    from lib import account_sinopac
    return account_sinopac


def _sinopac_login_stopped():
    try:
        from lib import sinopac_vault
        return sinopac_vault.login_stopped()
    except Exception:
        return False


def _sinopac_waiting():
    try:
        return _sinopac_acct().waiting()
    except Exception:
        return None


def _sinopac_root(code):
    from lib import president_contracts as c
    code = str(code or '').strip().upper()
    return code[:3] if c.PROD_RE.match(code) else None


def _sinopac_nets(root=None):
    """{month code: signed lots} of every row in the worker snapshot, the user's months included
    (a parked send is matched against the raw account). A lagging snapshot → SinopacCacheLagError."""
    acct = _sinopac_acct()
    try:
        rows = acct.position_rows()
    except acct.SnapshotLag as e:
        raise SinopacCacheLagError(str(e)) from e
    nets = {}
    for r in rows:
        if root is None or r['root'] == root:
            nets[r['productid']] = nets.get(r['productid'], 0.0) + float(r['net'])
    return nets


def _save_sinopac_pending(pending):
    _save_park_file(SINOPAC_PENDING_PATH, pending)


_sinopac_pending_unreadable_noted = False


def _note_sinopac_pending_unreadable(root, err):
    global _sinopac_pending_unreadable_noted
    if _unsaved_unreadable(SINOPAC_PENDING_PATH, venue_traits.SINOPAC, err):
        return
    logging.error(f"[reconciler/sinopac] {err} — no 永豐 entry until it reads again (never remove it: it holds sends that may have filled)")
    if _sinopac_pending_unreadable_noted or not _tw_hold_row_ok():
        return
    _sinopac_pending_unreadable_noted = True
    from lib.portfolio import _record_order_error
    _record_order_error(root or 'TXF/MXF/TMF', venue_traits.SINOPAC,
                        _hold_words(venue_traits.SINOPAC, _unread_rows(SINOPAC_PENDING_PATH, venue_traits.SINOPAC, root, 0.0)),
                        extra={'kind': KIND_TW_HOLD})


def _month_park(venue, path, save, unreadable, root, result, requested, base, intent, halted, sent):
    """_capital_park for 永豐 and 富邦 (same rule, each its own file): `result` {'fill_qty', 'status', 'symbol'
    (month code or None), 'broker_ack'}, `base` {month: net} read before the send (None: unknown).
    Returns the row's park id, None (no row) or False (the park file unreadable: nothing claims
    this send before it reads again)."""
    filled = float(result.get('fill_qty') or 0) * (1 if requested > 0 else -1)
    unfilled = requested - filled
    code = str(result.get('symbol') or '').strip().upper()
    key = f"{venue}:{root}"
    try:
        pending = _pending_sent(path) if sent else _parked(path)
    except PendingUnreadable as e:
        if sent:
            raise
        guard.audit('order_unfilled_unparked', venue=venue, symbol=root, lots=unfilled,
                    error=str(e))
        _note_unparked(path, venue, root, root, requested, result, None if base is None else dict(base), intent, halted)
        unreadable(root, e)
        return False
    row = pending.get(root)
    if sent and row is not None:
        row['replayed'] = [*(row.get('replayed') or []), sent[0]]   # saved with what this send changes (_put_back)
    booked = _row_booked(key, row) if row is not None else False
    if booked:
        old_id = _park_id(key, row)
        guard.audit('late_fill_already_booked', venue=venue, symbol=root,
                    lots=row.get('lots'), park_id=old_id)
        _release_park(row, old_id, True)
        row = None
    elif booked is None:
        _halt_unknown_booked(root, root, row, venue, key)
    if not unfilled and (row is None or row.get('halted')):
        return _drop_rest(pending, root, save, path, venue, code, filled) if (row or {}).get('rest') else row and _park_id(key, row)
    shared = None
    if row is None or row.pop('halted', None):
        legs, held, shared = _anew(row)
        row = {'root': root, 'lots': held, 'legs': legs, 'reads': [],
               **({'told': row['told']} if (row or {}).get('told') else {}),
               **({'limit_counted': dict(result['limit_counted'])} if result.get('limit_counted') else {}),
               'months_expected': None if base is None else dict(base)}
    exp = row.get('months_expected')
    if exp is not None and filled:
        if _sinopac_root(code) != root:
            exp = None  # a fill that names no month: the row cannot be matched any more
        else:
            exp[code] = exp.get(code, 0.0) + filled
    row['months_expected'] = exp
    row['lots'] = float(row['lots']) + unfilled
    row['reads'] = []
    if unfilled:
        at, queued = sent or (time.time(), _queued_until())
        leg = {'at': at, 'lots': unfilled, 'status': result.get('status'),
               'contract': code or None, 'orderno': result.get('ordno') or None, 'intent': intent, **_by_hand(result)}
        if result.get('broker_ack'):
            leg['broker_ack'] = True  # held QUEUED_HOLD_S like 統一's 0000 (_row_queued)
        if filled:
            leg['part_filled'] = True   # as _capital_park
        if result.get('req'):
            leg.update(req=result['req'], booked=abs(filled))
        if queued:
            leg['queued_until'] = queued
        _own_id(row, leg, key, shared)
        row['legs'].append(leg)
        guard.audit('order_unfilled_parked', venue=venue, symbol=root, lots=unfilled,
                    status=result.get('status'), contract=code or None)
        logging.warning(f"[reconciler/{venue}] {root}: {unfilled:+g} lots reported no fill — "
                        f"parked; no {root} entry until a read claims it")
    if halted:
        row['halted'] = True
    pending[root] = row
    _park_saved(save, path, pending, root, venue, root)
    return (leg.get('park_id') if unfilled else None) or _park_id(key, row)


@_one_at_a_time('SINOPAC_PENDING_PATH')
def _sinopac_park(root, result, requested, base, intent=None, halted=False, sent=None):
    return _month_park(venue_traits.SINOPAC, SINOPAC_PENDING_PATH, _save_sinopac_pending, _note_sinopac_pending_unreadable,
                       root, result, requested, base, intent, halted, sent)


@_one_at_a_time('SINOPAC_PENDING_PATH', claim=True)
def _sinopac_claim_pending(started):
    """_president_claim_pending for 永豐's rows."""
    try:
        pending = _parked(SINOPAC_PENDING_PATH)
    except PendingUnreadable as e:
        _note_sinopac_pending_unreadable(None, e)
        _tell_filled(SINOPAC_PENDING_PATH, venue_traits.SINOPAC)
        return
    _book_filled_records(pending, SINOPAC_PENDING_PATH, venue_traits.SINOPAC,
                         lambda: _save_claimed(pending, venue_traits.SINOPAC, path=SINOPAC_PENDING_PATH, save=_save_sinopac_pending))
    if not pending:
        _flush_settled(pending, SINOPAC_PENDING_PATH, _save_sinopac_pending)
        return
    from lib.sinopac_vault import ORDER_SETTLE_S
    _claim_rows(pending, venue_traits.SINOPAC, _sinopac_nets(), started, ORDER_SETTLE_S, _sinopac_root, SINOPAC_PENDING_PATH, _save_sinopac_pending)


@_one_at_a_time('SINOPAC_PENDING_PATH', claim=True)
def _tell_quota_out(until):
    """P1, once for each close and day: 永豐's 1,000 queries of the day are used up and what became of it is not known, so nothing tells
    before `until` (midnight) and it is not sent again before then (Wei 12-26, designer sinopac-entry-wait-copy §14). `quota_until` on
    its leg: said, and what _row_queued holds it to. One the user pressed (`by_hand`) is held the same and not said."""
    from lib import portfolio
    from lib.sinopac_vault import ORDER_SETTLE_S
    venue = venue_traits.SINOPAC
    try:
        pending = _parked(SINOPAC_PENDING_PATH)
    except PendingUnreadable:   # said by a row of its own (_note_sinopac_pending_unreadable); the wait past midnight is the same
        if time.time() < until:
            _quota_unread[SINOPAC_PENDING_PATH] = until + ORDER_SETTLE_S
        return
    book = portfolio.ledger_positions(venue)
    told = lambda l: float(l.get('quota_until') or 0) > until - 43200   # the same midnight: `until` moves with the measured clock
    for root, row in pending.items():
        # one the user pressed, or one told of whose midnight moved: written without a word
        closes, quiet = {}, [l for l in row.get('legs') or [] if l.get('intent') == 'reduce'
                             and (abs(float(l['quota_until']) - until) > 1 if told(l) else l.get('by_hand'))]
        if quiet and time.time() < until:
            for l in quiet:
                l['quota_until'] = until
            _save_claimed(pending, venue, path=SINOPAC_PENDING_PATH, save=_save_sinopac_pending)
        for l in row.get('legs') or []:
            if l.get('intent') == 'reduce' and not l.get('by_hand'):
                closes.setdefault(l.get('park_id') or _park_id(f"{venue}:{root}", row), []).append(l)
        left = abs(float((book.get(root) or {}).get('qty') or 0))   # all of them together never ask him to close more than the bot has
        for park_id, legs in closes.items():
            lots = int(min(sum(abs(float(l['lots'])) for l in legs), left) + 0.5)
            left -= lots
            if not lots or all(map(told, legs)):
                continue
            if time.time() >= until:
                return   # midnight passed while the lock was waited for: it is looked up and sent again now, not his to close
            if not portfolio._record_order_error(
                    root, venue, f"永豐今天的查詢次數用完了，{root} 這筆平倉（{lots} 口）查不到結果，0 點前不會再送。到永豐 app 看委託，"
                                 f"沒成交就在 0 點前自己平掉這 {lots} 口。0 點後還沒平的，Blave 會再送。",
                    extra={'kind': portfolio.KIND_QUOTA_OUT, 'lots': lots, 'park_id': park_id}):
                continue   # the next round says it
            for l in legs:
                l['quota_until'] = until
            _save_claimed(pending, venue, path=SINOPAC_PENDING_PATH, save=_save_sinopac_pending)
            guard.audit('close_waits_for_queries', venue=venue, symbol=root, lots=lots, until=until, park_id=park_id)
    _wake_at(until + ORDER_SETTLE_S + 1)


def _note_quota_out():
    """_tell_quota_out when it is so. Not while trading is paused: nothing is sent again then. Never stops a round."""
    try:
        until = getattr(_sinopac_acct(), 'out_of_queries', lambda: None)()   # a half-updated lib
        if until and not guard.halted():
            _tell_quota_out(until)
    except Exception as e:
        logging.warning(f"[reconciler/sinopac] the used-up query count was not said ({type(e).__name__}: {e})")


def _sinopac_get_positions(claim=False):
    """{symbol: {'side', 'size': lots, 'exchange', 'months'}} from the worker snapshot. Errors
    propagate (stale / worker down / one root in two months / unverified) — never {}. A snapshot
    whose read started inside the last send's settle window → SinopacCacheLagError (TRANSIENT:
    the round is skipped, M0-b's [] after a fill is never read as flat). `claim`: a reconcile
    round's read settles parked sends first."""
    from lib.portfolio import book_months
    acct = _sinopac_acct()
    ok, started, last = acct.snapshot_caught_up()
    if not ok:
        if claim:
            _note_quota_out()
        raise SinopacCacheLagError(f"永豐快照(查詢開始 {started:.0f})未晚於最後一筆下單({last:.0f})"
                                   f"加寬限——本輪跳過,等下一輪快取更新")
    if claim:
        try:
            _sinopac_claim_pending(started)
        finally:   # after it: the day's last read may be the one that tells
            _note_quota_out()
    owned = book_months(venue_traits.SINOPAC)
    try:
        raw = acct.get_positions({}, book_months=owned)
        manual = [] if owned is None else acct.split_position_rows(book_months=owned)[2]
    except acct.SnapshotLag as e:  # the worker replaced the file with a lagging read meanwhile
        raise SinopacCacheLagError(str(e)) from e
    by_root = {}
    for r in manual:
        ym = acct.contract_month(r['productid'])
        by_root.setdefault(r['root'], {})[ym] = by_root.get(r['root'], {}).get(ym, 0.0) + r['net']
    _note_manual_months(venue_traits.SINOPAC, [(r['productid'], r['net']) for r in manual], by_root, lambda: _calendar_months(manual))
    return {sym: {'side': p['side'], 'size': p['size'], 'exchange': venue_traits.SINOPAC,
                  'months': {acct.contract_month(p['productid']):
                             p['size'] if p['side'] == 'long' else -p['size']}}
            for sym, p in raw.items()}


def _sinopac_place_order(symbol, signed_diff, asset_spec=None, reduce_only=False):
    """signed_diff in LOTS (> 0 buy), round-half-up. A reduce_only leg is a close of the bot's own
    lots (the worker sends it as Cover on the book's month and refuses one the position does not
    cover); any other leg is an entry (the book's month, else the near month — never a month the
    user holds on their own). Nothing goes out on a snapshot that has not caught
    up with the last send: the park baseline would predate it."""
    import math
    from lib import order_sinopac
    from lib.portfolio import book_months

    sym = str(symbol).upper()
    if sym not in order_sinopac.FUT_ROOTS:
        raise RuntimeError(f"sinopac: {symbol!r} is not TXF/MXF/TMF — only TW index futures are wired")
    lots = math.floor(abs(signed_diff) + 0.5)  # round-half-up; NOT round() (banker's rounding)
    if lots < 1:
        return False
    action = 'buy' if signed_diff > 0 else 'sell'
    intent = 'reduce' if reduce_only else 'entry'
    owned = book_months(venue_traits.SINOPAC)  # the worker leaves the user's own months alone
    months = None if owned is None else owned.get(sym, set())
    unread = False
    try:
        row = _parked(SINOPAC_PENDING_PATH).get(sym)
    except PendingUnreadable as e:
        # as 群益's (_capital_place_order)
        unread = True
        row = _rows_outside(SINOPAC_PENDING_PATH).get(sym) or {'legs': []}
        _note_sinopac_pending_unreadable(sym, e)
    if reduce_only and any(l.get('queued_until') or (l.get('broker_ack') and l.get('intent') == 'reduce')
                           for l in (row or {}).get('legs') or []):
        # a close 永豐 took unreported may sit queued: the worker reads the position as still held
        # and would send a second Cover beside it
        logging.info(f"[reconciler/sinopac] {sym}: close of {lots} waits — the close sent before is "
                     f"not reported yet and may be queued at the broker")
        return False
    if reduce_only and unread and _unread_close_held(SINOPAC_PENDING_PATH, venue_traits.SINOPAC, sym, signed_diff):
        return False
    if reduce_only and (_tw_close_held(sym, venue_traits.SINOPAC)
                        or _tw_halt_close_held(sym, venue_traits.SINOPAC) or _start_close_held(sym, venue_traits.SINOPAC)):
        _closes_deferred.add(sym)
        return False
    if not reduce_only:
        if guard.halted():
            return False
        if sym in _closes_deferred:
            logging.info(f"[reconciler/sinopac] {sym}: entry of {lots} waits — this round's close "
                         f"of {sym} was deferred, the position is still open")
            return False
        if row is not None:
            logging.info(f"[reconciler/sinopac] {sym}: entry of {lots} waits — a send reported no fill "
                         f"and is not claimed yet (see _sinopac_claim_pending)")
            return False
        if _tw_entry_held(sym, venue_traits.SINOPAC):
            return False
    ok, _started, _last = _sinopac_acct().snapshot_caught_up()
    if not ok:
        if reduce_only:
            _closes_deferred.add(sym)
        logging.info(f"[reconciler/sinopac] {sym}: {intent} of {lots} waits — the snapshot has not "
                     f"caught up with the last order")
        return False
    try:
        base = _sinopac_nets(sym)
    except Exception as e:  # a close still goes; a park then has no baseline (as 群益's)
        logging.warning(f"[reconciler/sinopac] {sym}: account read for the park baseline failed ({e})")
        base = None
    if reduce_only and unread:
        lots = _less_unread_filled(SINOPAC_PENDING_PATH, venue_traits.SINOPAC, sym, signed_diff, lots, base)
        if not lots:
            return False
    requested = lots if action == 'buy' else -lots
    began = time.time()   # the park is only made after its answer, up to a minute on
    try:
        result = _tw_send(sym, venue_traits.SINOPAC, lambda: order_sinopac.place_futures_market_order(
            {}, sym, action, lots, intent, book_months=months), lots if reduce_only else 0)
    except order_sinopac.SnapshotNotSettled as e:
        # the worker saw a send under ORDER_SETTLE_S old and sent nothing: next round
        if reduce_only:
            _closes_deferred.add(sym)
        logging.info(f"[reconciler/sinopac] {sym}: {intent} of {lots} deferred — {e}")
        return False
    except order_sinopac.SessionClosed as e:
        if reduce_only:
            _closes_deferred.add(sym)
        if getattr(e, 'from_broker', False):
            _wake_at(_next_session_at())
            logging.warning(f"[reconciler/sinopac] {sym}: {intent} of {lots} refused, market shut — {e}")
        else:
            logging.info(f"[reconciler/sinopac] {sym}: entry of {lots} waits — {e}")
        return False
    except order_sinopac.OrderNotConfirmed as e:
        # may have filled: parked, never re-sent blind
        result = {'status': 'unknown', 'fill_qty': 0.0, 'symbol': getattr(e, 'contract', None),
                  'broker_ack': True, 'error': str(e)}
    got = float(result.get('fill_qty') or 0)
    if got > lots + 1e-9:
        if _en():
            msg = (f"SinoPac reported {got:g} lots filled on {sym}, {lots} sent. Not booked. {_paused_words(True)[1]}, "
                   f"closes and stops too. Check {sym} in the SinoPac app. Blave won't handle any "
                   f"difference. Then press Start Trading.")
        else:
            msg = (f"永豐回報 {sym} 成交 {got:g} 口，比送出的 {lots} 口多。Blave 沒有記這筆。{_paused_words(True)[0]}，"
                   f"平倉與停損也不會送。到永豐 app 核對 {sym} 部位，差額 Blave 不會處理。之後再按「啟動下單」。")
        guard.audit('order_overfill_refused', venue=venue_traits.SINOPAC, symbol=sym, lots=lots, fill_qty=got)
        try:
            guard.trip_halt(msg, 'reconciler')
        except Exception as e:
            logging.error(f"[reconciler/sinopac] HALT file not written ({e}) — halted in this process")
        finally:
            _sinopac_park(sym, dict(result, fill_qty=0.0, status='sent', broker_ack=True), requested, base,
                          intent, halted=True)
        return False
    if (got + 1e-9 < lots and result.get('status') in ('sent', 'filled')
            and result.get('broker_status') not in ('Cancelled', 'Failed', 'Inactive')):
        result = dict(result, broker_ack=True)  # 永豐 took it and its status was not final: more may fill
    park_id = None
    if got + 1e-9 < lots or row is not None:
        park_id = _sinopac_park(sym, result, requested, base, intent)
    if sym in _rows_outside(SINOPAC_PENDING_PATH):
        pass  # the park was not saved: HALT (_park_saved), whose reason is the P1 — this row says closes go on
    elif result.get('broker_ack') and got + 1e-9 < lots:
        # P1 (notifications.md 下單失敗 row, kind order_unconfirmed): the claim settles it
        mute = result.get('status') == 'unknown'
        if not reduce_only:
            _note_entry_waits(sym, venue_traits.SINOPAC, began, lots, got, park_id, _said(venue_traits.SINOPAC, result))
        else:
            from lib.portfolio import _record_order_error
            if park_id is False:
                msg = _unparked_words(venue_traits.SINOPAC, sym, lots - got, True, said='none' if mute else 'took')
            elif got or mute:
                msg = _short_close_words(venue_traits.SINOPAC, sym, lots, got)
            else:
                msg = _took_close_words(venue_traits.SINOPAC, sym, lots, True)
            extra = _close_row(sym, venue_traits.SINOPAC, began, got, bool(got or mute) and park_id is not False)
            if isinstance(park_id, str):
                extra['park_id'] = park_id
            elif park_id is False:
                extra['unparked'] = True
            _record_order_error(sym, venue_traits.SINOPAC, msg, extra=extra)
    return {
        'avg_price':       float(result.get('avg_fill_price') or 0.0),
        'executed_qty':    got,
        'exchange':        venue_traits.SINOPAC,
        'resolved_symbol': result.get('symbol'),
        'status':          result.get('status'),
        'orderno':         result.get('ordno'),
        'sent_qty':        lots,
        'sent_symbol':     result.get('symbol'),
    }


# ── Fubon (富邦期貨) hand-wired path ─────────────────────────────────────────
# 永豐's path beside it, parked and claimed by the same code (_month_park, _claim_rows); routed only while lib/venue_traits lists
# "futures" for 富邦. What differs:
# - An outcome not known clears after QUEUED_HOLD_S only, a new entry or not (_fubon_parked).
# - The next close does not wait that long: the first read past the send that shows the account unmoved lets it go
#   beside the parked one, unless the month holds lots of the user's too (_fubon_close_until).
# - One order takes order_fubon.max_lots() at most: the round sends that many, the next ones the rest.
# - Nothing of the bot's own goes out before the open: 富邦 takes it as a pre-order for the session.
FUBON_PENDING_PATH = 'state/fubon_pending_sent.json'
_FUBON_ID = getattr(venue_traits, 'FUBON', None)   # a half-updated workspace's table lacks it
_FUBON_OVER = ('Cancelled', 'Failed')   # broker_status: that order is over, what it did not fill never will


class FubonCacheLagError(CapitalCacheLagError):
    """The 富邦 snapshot's read started before this machine's last send had settled — skip the round."""


def _fubon_acct():
    from lib import account_fubon
    return account_fubon


def _fubon_login_stopped():
    try:
        from lib import fubon_vault
        return fubon_vault.login_stopped()
    except Exception:
        return False


def _rows_waiting(path):
    try:
        return bool(_parked(path))
    except Exception:
        return True


def _fubon_waiting():
    try:
        return _fubon_acct().waiting()
    except Exception:
        return None


def _fubon_nets(root=None):
    """{month code: signed lots} of every row in the worker snapshot, the user's months included."""
    acct = _fubon_acct()
    try:
        rows = acct.position_rows()
    except acct.SnapshotLag as e:
        raise FubonCacheLagError(str(e)) from e
    nets = {}
    for r in rows:
        if root is None or r['root'] == root:
            nets[r['productid']] = nets.get(r['productid'], 0.0) + float(r['net'])
    return nets


def _fubon_columns(root=None):
    """{month code: (the most lots it may hold, how many can be closed)}, signless, of the months whose two counts differ."""
    try:
        return {r['productid']: (abs(int(r['most'])), int(r['closable'])) for r in _fubon_acct().position_rows()
                if 'most' in r and (root is None or r['root'] == root)}
    except Exception as e:
        logging.warning(f"[reconciler/fubon] the lots that can be closed are not known ({type(e).__name__}: {e})")
        return {}


def _fubon_parked(result):
    """`result` as the park file keeps it. What 富邦 has not said the end of — no answer, or lots short while the order's
    status is not final — keeps broker_ack: _row_queued holds that leg QUEUED_HOLD_S, a close never answered ('unknown': _unanswered) or
    reported in part ('filled') CLOSE_HOLD_S. An order that is over does not: cleared by the first settled read that shows nothing moved."""
    out = {k: result.get(k) for k in ('fill_qty', 'symbol', 'ordno')}
    if result.get('req'):
        out['req'] = result['req']   # the worker's record of it (_fubon_claim_told)
    over = result.get('status') != 'unknown' and result.get('broker_status') in _FUBON_OVER
    if result.get('limit_counted'):
        out['limit_counted'] = result['limit_counted']   # the limit fills its baseline has (_book_limit)
    return {**out, 'status': 'sent' if over else 'filled' if float(out['fill_qty'] or 0) else 'unknown' if _unanswered(_FUBON_ID, result) else 'sent',
            'broker_ack': not over}


def _fubon_beside(root, row, nets):
    """The month a parked close (`row`) is in holds lots beside the bot's: before that send or now (`nets`, None: not
    read). Not known what it held before: it may."""
    from lib import portfolio
    book = abs(float((portfolio.ledger_positions(_FUBON_ID).get(root) or {}).get('qty') or 0))
    if not book:
        return False   # no book of its own: the whole account is the bot's
    exp = row.get('months_expected')
    if not isinstance(exp, dict):
        return True
    ours = _in_book_months(_FUBON_ID, root)
    return any(max(abs(float(exp.get(c) or 0)), abs(float((nets or {}).get(c) or 0))) > book + 1e-9
               for c in {*exp, *(nets or {})} if _sinopac_root(c) == root and ours(c))


def _fubon_close_until(root, signed_diff, row, nets, read_wait=None, now=None):
    """(until, why) a close beside the parked one of its side waits for, (None, None): it goes now. 'open': that one was
    sent before the open. 'beside': the user holds lots there too, which a second fill would close — until the claim
    settles it, QUEUED_HOLD_S at most. 'read': no read since shows the account unmoved (`read_wait` s at most). 'short': never
    answered or reported in part (_close_short), an automatic close (`read_wait` None) waits till the claim settles it."""
    from lib.fubon_vault import ORDER_SETTLE_S
    now, until, why = time.time() if now is None else now, None, None
    for l in (row or {}).get('legs') or []:
        if l.get('intent') != 'reduce' or float(l.get('lots') or 0) * signed_diff <= 0:
            continue
        at = float(l.get('at') or 0)
        if l.get('queued_until'):
            t, w = float(l['queued_until']) + ORDER_SETTLE_S, 'open'
        elif not l.get('broker_ack'):
            continue
        elif _close_short(l) and read_wait is None:
            t, w = max(at + CLOSE_HOLD_S + ORDER_SETTLE_S, now + ORDER_SETTLE_S), 'short'
        elif _fubon_beside(root, row, nets):
            t, w = at + (CLOSE_HOLD_S + ORDER_SETTLE_S if _close_short(l) else QUEUED_HOLD_S), 'beside'
        elif float(row.get('unmoved_at') or 0) > at:
            continue
        else:
            t, w = at + (QUEUED_HOLD_S if read_wait is None else read_wait), 'read'
        if t > now and t > (until or 0):
            until, why = t, w
    return until, why


def _fubon_part(root, row, moved, left, started):
    """The one close of `row` that filled, None = not told from this: several went out one after another (_fubon_close_until)
    and the account moved by one of them (beside an entry: _row_alone). At the read that would end in the HALT, as _claimed_part,
    and for lots left there (`left`) too when the month held none but the bot's: what left it was the bot's. Of several with as
    many lots, the first that may still have been out: what is left is the one with longer to wait."""
    legs = row.get('legs') or []
    if len(legs) < 2 or row.get('halted') or row.get('rest') or any(l.get('intent') != 'reduce' for l in legs) \
            or len({*(row.get('reads') or []), started}) < PENDING_SENT_MAX_READS \
            or abs(left) > 1e-9 and _fubon_beside(root, row, None):
        return None
    same = [l for l in legs if abs(float(l.get('lots') or 0) - moved) < 1e-9]
    return next((l for l in same if l.get('broker_ack')), same[0] if same else None)


def _save_fubon_pending(pending):
    _save_park_file(FUBON_PENDING_PATH, pending)


# ── 富邦's limit orders (限價追價 for an entry; lib/order_fubon.LimitRun through lib/execute's chase) ──
# A resting order may fill until its session closes: no wait clears it, as QUEUED_HOLD_S does a market IOC. Its row is one of its
# own in the park file, `<root>#limit`, and holds the root's entries. What settles it: the worker's own record of the order
# (FUBON_RESTING_PATH, by its id), else a read of the account from after that close, against what it held before the run and what
# the book took of the root since (portfolio.lots_booked_since: a close beside it, whoever sent it). The lots booked of each order
# are read back from orders.jsonl (portfolio.limit_lots_booked): only what is missing is booked, whoever booked the rest.
# A record not settled whose thread is gone gets its row here.
FUBON_RESTING_PATH = 'state/fubon_resting.json'
FUBON_SETTLED_PATH = 'state/fubon_limits_settled.json'   # {order id: when}: those the account settled, the record still open
FUBON_SETTLED_KEEP_S = 45 * 86400   # past lib/fubon_worker.RESTING_OPEN_KEEP_S: forgotten before its record, it would be parked again
LIMIT_KEY = '#limit'
CHASE_CLOSE_LEAD_S = 120   # nearer the close than this an entry is one market order
WORKER_BEHIND_S = 600   # a worker from before an update is waited for this long before the entry fails out loud
_behind_since = [None]
_limits_seen = {}   # {order id: lots} found booked by this process
_limits_settled = {}   # FUBON_SETTLED_PATH's, of this process


def _limit_waits(pending, root, started):
    """Is a limit order of `root` parked that may have filled after the read that started at `started`?"""
    row = pending.get(f"{root}{LIMIT_KEY}")
    return row is not None and started < _limit_over_at(row)


def _limit_over_at(row):
    from lib.fubon_vault import ORDER_SETTLE_S
    leg = row['legs'][0]
    return float(leg.get('ends') or float(leg['at']) + 15 * 3600) + ORDER_SETTLE_S   # no session is longer


def _limit_records():
    """The worker's records of its limit orders that name lots; [] when it has none. Unreadable: the worker holds the entries."""
    try:
        return [r for r in load_json(FUBON_RESTING_PATH, encoding='utf-8')['orders'] if r.get('rid')]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        logging.warning(f"[reconciler/fubon] {FUBON_RESTING_PATH} does not read ({type(e).__name__})")
        return []


def _limits_closed():
    try:
        return {**load_json(FUBON_SETTLED_PATH, encoding='utf-8'), **_limits_settled}
    except (OSError, ValueError, TypeError):
        return dict(_limits_settled)   # not read: a record is parked again, and settles the same way


def _limit_closed(rid):
    from lib import president_vault
    _limits_settled[rid] = time.time()
    try:
        president_vault.replace_json(FUBON_SETTLED_PATH, {k: v for k, v in _limits_closed().items() if time.time() - v < FUBON_SETTLED_KEEP_S})
    except OSError as e:
        logging.warning(f"[reconciler/fubon] {FUBON_SETTLED_PATH} not saved ({type(e).__name__})")


def _limits_open(records):
    """Those whose end neither 富邦's list nor the account has told; an order of a book that was reset since is the user's."""
    left = [r for r in records if not r.get('done')]
    if not left:
        return []
    from lib import portfolio
    closed = _limits_closed()
    return [r for r in left if r['rid'] not in closed and not portfolio._sent_before_reset(_FUBON_ID, r.get('at'))]


def _limits_in(root, started):
    """{order id: lots} an account read started at `started` shows of `root`'s limit orders, those with nothing left to book apart."""
    from lib.fubon_vault import ORDER_SETTLE_S
    return {r['rid']: max([n for at, n in r.get('steps') or [] if at + ORDER_SETTLE_S <= started], default=0)
            for r in _limit_records() if r.get('root') == root
            and (not r.get('done') or r.get('filled') and _limits_seen.get(r['rid']) != r['filled'])}


def _expects(row, contract, lots):
    if isinstance((row or {}).get('months_expected'), dict):
        row['months_expected'][contract] = float(row['months_expected'].get(contract) or 0) + lots


def _fubon_claim_limits(pending, started):
    """Books what a limit order filled and no thread booked, and settles the parked ones."""
    from lib import portfolio
    from lib.execute import list_inflight
    running = {str(m.get('key')).split('#')[0] for m in list_inflight()}   # before the records: one read open may end by its thread
    records = {r['rid']: r for r in _limit_records()}
    rows = {r['legs'][0].get('rid'): (k, r) for k, r in pending.items() if r.get('limit')}
    lost = [r for r in _limits_open(records.values()) if r['rid'] not in rows and r['root'] not in running
            and f"{r['root']}{LIMIT_KEY}" not in pending]
    todo = [r for rid, r in records.items() if r.get('filled') and _limits_seen.get(rid) != r['filled'] or rid in rows]
    if not todo and not rows and not lost:
        return
    booked = portfolio.limit_lots_booked()
    save = lambda: _save_claimed(pending, _FUBON_ID, path=FUBON_PENDING_PATH, save=_save_fubon_pending)  # noqa: E731
    for r in lost:
        key, sign, had = f"{r['root']}{LIMIT_KEY}", 1 if r['action'] == 'buy' else -1, booked.get(r['rid'], 0)
        row = _limit_row(r['root'], dict(r, ordno=r.get('order_no')), r['rid'], sign, r.get('held'), r.get('held_at'), had)
        rows[r['rid']] = (key, row)
        pending[key] = row
        guard.audit('order_unfilled_parked', venue=_FUBON_ID, symbol=r['root'], lots=row['lots'], contract=r['contract'], limit=r['rid'])
        logging.warning(f"[reconciler/fubon] {r['root']}: a limit order of {r['lots']} with no thread and no end known — parked")
    if lost:
        save()
    for r in todo:
        rid, root, got = r['rid'], r['root'], int(r.get('filled') or 0)
        if root in running:
            continue   # its thread books it
        key, row = rows.get(rid, (None, None))
        _book_limit(pending, root, rid, r['contract'], 1 if r['action'] == 'buy' else -1, booked.get(rid, 0), got, r.get('at'),
                    r.get('order_no'), row, save)
        booked[rid] = _limits_seen[rid] = max(got, booked.get(rid, 0))
        if row is not None and r.get('done'):
            del pending[key]
            save()
            _release_park(row, _park_id(f"{_FUBON_ID}:{key}", row), bool(got))
    for rid, (key, row) in rows.items():
        if key not in pending or row['root'] in running:
            continue
        if started >= _limit_over_at(row):
            _limit_by_account(pending, key, row, rid, booked.get(rid, 0), started, save)
        elif row.get('untold') and records.get(rid, {}).get('phase') == 'unknown':   # the worker asked, and was not told
            _note_limit_waits(row['root'], int(abs(row['lots'])), row['legs'][0]['at'], _park_id(f"{_FUBON_ID}:{key}", row))
            del row['untold']
            save()


def _book_limit(pending, root, rid, contract, sign, had, got, at, orderno, row, save):
    """The lots of one limit order past the `had` already booked. The rows of the root expect them first, saved once: cut off in
    between, the next round books them and moves nothing twice. `limit_counted`: the lots of each order a row's expectation has."""
    if got <= had:
        return
    moved = False
    for x in (row, pending.get(root)):
        if x is None:
            continue
        was = x.setdefault('limit_counted', {}).get(rid, had)
        if was < got:
            _expects(x, contract, sign * (got - was))
            x['limit_counted'][rid], moved = got, True
    if moved:
        save()
    _book_late_fill_or_halt(_VENUE_WORDS[_FUBON_ID][0], root, _FUBON_ID, contract, float(sign * (got - had)),
                            f"{_FUBON_ID}:limit:{rid}:{got}@{at}", [str(orderno or rid)], limit_orders={rid: got - had})
    guard.audit('late_fill_adopted', venue=_FUBON_ID, symbol=root, contract=contract, lots=sign * (got - had), limit=rid)


def _limit_by_account(pending, key, row, rid, had, started, save):
    """Its session is over and the worker's record did not say how it ended: the account does, once no other order of the root is
    waited for beside it."""
    root, leg = row['root'], row['legs'][0]
    if pending.get(root) is not None:
        return
    from lib import portfolio, president_contracts as contracts
    park_id, lots = _park_id(f"{_FUBON_ID}:{key}", row), float(leg['lots'])
    sign, exp, nets = 1 if lots > 0 else -1, row.get('months_expected'), _fubon_nets(root)
    if isinstance(exp, dict) and row.get('base_at'):
        exp = dict(exp)
        for contract, n in portfolio.lots_booked_since(root, _FUBON_ID, row['base_at'], str(rid).rsplit('-', 1)[0]).items():
            exp[contract] = float(exp.get(contract) or 0) + n
    if row.get('halted'):
        if not guard.halted():
            _limit_closed(rid)
            del pending[key]
            save()
            _release_park(row, park_id, False)
        return
    moved = {c: nets.get(c, 0.0) - float(exp.get(c, 0.0)) for c in {*nets, *exp}} if isinstance(exp, dict) else None
    # a month settled since is gone from the account whatever this order did: cash, with nothing left to book
    moved = moved and {c: d for c, d in moved.items() if abs(d) > 1e-9
                       and not contracts.settled_by_time(contracts.ym(*contracts.month_of(c)))}
    if moved is not None and (not moved or len(moved) == 1 and 0 < sum(moved.values()) * sign <= abs(lots) - had + 1e-9):
        for contract, d in moved.items():
            _book_limit(pending, root, rid, contract, sign, had, had + int(round(abs(d))), leg['at'], leg.get('orderno'), row, save)
        _limit_closed(rid)
        del pending[key]
        save()
        _release_park(row, park_id, bool(moved) or bool(had))
        return
    reads = row.setdefault('reads', [])
    if started not in reads:
        reads.append(started)
    if len(reads) >= PENDING_SENT_MAX_READS:
        name, app = _VENUE_WORDS[_FUBON_ID]
        before = f"{sum(float(v) for v in exp.values()):g} 口" if isinstance(exp, dict) else "不明"
        _park_unexplained(_halt_words(name, app, root, lots, len(reads), before, f"{sum(nets.values()):g} 口"), root, _FUBON_ID, park_id)
        row['halted'] = True
    save()


def _limit_row(root, order, rid, sign, base, base_at, had=None):
    """`base`: what the account holds without this order, by month, but for what the book took after `base_at`. `had`: the lots of
    it booked already, by a row made here from the worker's record; nobody has told the user of that one."""
    leg = {'at': order['at'], 'lots': float(sign * order['lots']), 'status': 'sent', 'intent': 'entry', 'broker_ack': True, 'rid': rid,
           'ends': order.get('ends'), 'orderno': order.get('ordno') or None, 'contract': order.get('contract')}
    row = {'root': root, 'limit': True, 'lots': leg['lots'], 'legs': [leg], 'reads': [], 'limit_counted': {rid: had or 0},
           'months_expected': None if base is None else dict(base), 'base_at': base_at, **({} if had is None else {'untold': True})}
    if had:
        _expects(row, leg['contract'], sign * had)
    return row


@_one_at_a_time('FUBON_PENDING_PATH')
def _fubon_park_limit(root, order, rid, sign, base, base_at):
    """A limit order whose end is not known. `order`: LimitRun's; `base`, `base_at`: _limit_row's."""
    key = f"{root}{LIMIT_KEY}"
    row = _limit_row(root, order, rid, sign, base, base_at)
    leg = row['legs'][0]
    park_id = _park_id(f"{_FUBON_ID}:{key}", row)
    guard.audit('order_unfilled_parked', venue=_FUBON_ID, symbol=root, lots=leg['lots'], contract=leg['contract'], limit=rid)
    try:
        pending = _parked(FUBON_PENDING_PATH)
    except PendingUnreadable as e:   # the worker's record of the order holds the entries, and settles it
        _note_fubon_pending_unreadable(root, e)
        _unsaved_halt(_FUBON_ID, root)
        return park_id
    pending[key] = row
    _park_saved(_save_fubon_pending, FUBON_PENDING_PATH, pending, key, _FUBON_ID, root)
    return park_id


def _note_limit_waits(root, lots, sent_at, park_id):
    """The order_errors row of a parked limit order. No time is named: the entry waits until the result is in."""
    from lib import portfolio
    zh, cn, en = (f"富邦收了 {root} {lots} 口限價單，還不知道成交多少。{root} 新倉先停，查到結果才恢復，平倉照常。{_TILL_KNOWN}",
                  f"富邦收了 {root} {lots} 口限价单，还不知道成交多少。{root} 新仓先停，查到结果才恢复，平仓照常。"
                  f"有成交会自动记账，没成交会照信号再送。查到结果前不要自己买卖这个标的。",
                  f"Fubon took a limit order for {lots} {root}, fill not known yet. {root} entries resume once it is, exits still run. "
                  f"Fills are booked, the rest is resent per the signal. Don’t trade {root} yourself until then.")
    return portfolio._record_order_error(root, _FUBON_ID, {'zh': zh, 'cn': cn, 'en': en}[portfolio._machine_lang()],
                                         extra={'kind': KIND_NO_REPORT, 'sent_at': sent_at, 'entry_waits': True, 'park_id': park_id})


def _fubon_chase(sym, requested, months, base, asset_spec, contributors):
    """This entry by 限價追價: False = taken by the thread, or left to a later round; None = one market order, as every close is."""
    from lib import execute, order_fubon, president_contracts, tw_clock
    if not getattr(order_fubon, 'CHASES', False) or base is None:
        return None
    spec = execute.resolve_execution(contributors)
    if spec is None:   # the settings are being written
        return False
    end = tw_clock.session_end()
    if spec.get('type') != 'chase' or end is None or end - time.time() <= CHASE_CLOSE_LEAD_S:
        return None
    lots, sign = abs(requested), 1 if requested > 0 else -1
    action = 'buy' if sign > 0 else 'sell'
    run = order_fubon.LimitRun(sym, action, lots, months)
    try:
        run.open()   # here: what refuses it is said as for a market entry
        _behind_since[0] = None
    except order_fubon.WorkerBehind as e:   # not a market order instead: the setting is the user's
        _behind_since[0] = _behind_since[0] or time.monotonic()
        if time.monotonic() - _behind_since[0] > WORKER_BEHIND_S:
            raise
        logging.info(f"[reconciler/fubon] {sym}: entry of {lots} waits for the worker's restart — {e}")
        return False
    except (order_fubon.RunOver, order_fubon.SnapshotNotSettled) as e:
        logging.info(f"[reconciler/fubon] {sym}: entry of {lots} waits — {e}")
        return False
    end = president_contracts.closes_at(run.contract)   # the month it works may stop before the session does
    if end is None or end - time.time() <= CHASE_CLOSE_LEAD_S:
        run.end()
        return None
    market = {}

    def expected():
        """What the account holds by what this run knows, whatever the snapshot of the moment shows."""
        got = sum(o['filled'] for o in run.ended.values()) + market.get('executed_qty', 0)
        return {**base, run.contract: float(base.get(run.contract) or 0) + sign * got}

    def place(remaining, px, _tag, _buy):
        try:
            return {'status': 'open', 'order_id': run.place(int(round(remaining)), px, held=expected())}
        except order_fubon.OrderNotConfirmed as e:
            from lib.unconfirmed import OrderOutcomeUnknown
            unknown = OrderOutcomeUnknown(str(e), venue=_FUBON_ID, venue_symbol=sym)
            unknown.rid = e.rid
            raise unknown from e

    def said(rid):
        done = run.ended.get(rid)
        if done is None:
            return None
        return {'status': 'filled' if done['filled'] >= run.orders[rid]['lots'] else 'canceled',
                'executed_qty': float(done['filled']), 'avg_price': done['avg']}

    def cancel(rid):
        run.cancel(rid)
        return said(rid) or {'status': 'unknown'}

    def status(rid):
        if said(rid) is None and run.look(rid).get('ended'):
            run.cancel(rid)   # the list says how many: a report may be missing
        return said(rid) or {'status': 'open', 'executed_qty': 0.0, 'avg_price': 0.0}

    def park(rid, why):
        order = dict(run.orders[rid], contract=run.contract)
        logging.warning(f"[reconciler/fubon] {sym}: limit order of {order['lots']} not settled ({why}) — parked")
        try:
            return bool(_note_limit_waits(sym, order['lots'], order['at'], _fubon_park_limit(sym, order, rid, sign, expected(),
                                                                                                  run.began)))
        except Exception as e:  # noqa: BLE001 — the worker's record of it is there either way
            logging.error(f"[reconciler/fubon] {sym}: the limit order was not parked ({type(e).__name__}: {e})")
            _unsaved_halt(_FUBON_ID, sym)
            return True

    def rest(remaining):
        placed = _fubon_send(sym, action, int(round(remaining)), 'entry', months, expected(), None,
                             {rid: o['filled'] for rid, o in run.ended.items()}, run_id=run.id) or {}
        market.update(placed)
        return placed

    def leg():
        filled = {rid: o['filled'] for rid, o in run.ended.items() if o['filled']}
        total = sum(filled.values()) + market.get('executed_qty', 0)
        nos = [str(run.orders[rid].get('ordno')) for rid in filled if run.orders[rid].get('ordno')]
        return {'executed_qty': float(total), 'resolved_symbol': run.contract, 'sent_symbol': run.contract, 'sent_qty': lots,
                'limit_orders': filled or None, 'orderno': market.get('orderno') or (nos[-1] if nos else None),
                'ordernos': nos or None}

    return execute.chase_lots(sym, requested, asset_spec, _FUBON_ID, contributors, {
        'venue': _FUBON_ID, 'native_lots': True, 'bbo': run.bbo, 'place': place, 'cancel': cancel, 'status': status, 'park': park,
        'market': rest, 'leg': leg, 'end': run.end,
        'over': (order_fubon.RunOver, order_fubon.SnapshotNotSettled, order_fubon.SessionClosed, order_fubon.WorkerUnavailable)})


_fubon_pending_unreadable_noted = False


def _note_fubon_pending_unreadable(root, err):
    global _fubon_pending_unreadable_noted
    if _unsaved_unreadable(FUBON_PENDING_PATH, _FUBON_ID, err):
        return
    logging.error(f"[reconciler/fubon] {err} — no 富邦 entry until it reads again (never remove it: it holds sends that may have filled)")
    if _fubon_pending_unreadable_noted or not _tw_hold_row_ok():
        return
    _fubon_pending_unreadable_noted = True
    from lib.portfolio import _record_order_error
    _record_order_error(root or 'TXF/MXF/TMF', _FUBON_ID,
                        _hold_words(_FUBON_ID, _unread_rows(FUBON_PENDING_PATH, _FUBON_ID, root, 0.0)),
                        extra={'kind': KIND_TW_HOLD})


@_one_at_a_time('FUBON_PENDING_PATH')
def _fubon_park(root, result, requested, base, intent=None, halted=False, sent=None):
    """`result` as _fubon_parked gives it."""
    return _month_park(_FUBON_ID, FUBON_PENDING_PATH, _save_fubon_pending, _note_fubon_pending_unreadable,
                       root, result, requested, base, intent, halted, sent)


# the worker's record of the market orders that ended with no answer (lib/fubon_worker.Told)
FUBON_SENT_PATH = 'state/fubon_sent.json'


def _fubon_told_records():
    try:
        return {r['req']: r for r in load_json(FUBON_SENT_PATH, encoding='utf-8')['orders'] if r.get('req')}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        logging.warning(f"[reconciler/fubon] {FUBON_SENT_PATH} does not read ({type(e).__name__}) — the account tells")
        return {}


def _fubon_filled(rec, columns, nets):
    """The lots of a parked order that filled, None: not known. 富邦's order list says, by the order's own numbers. An order it does not
    have is taken for one that never went only if the month reads as it did right before the send; when the session is over and
    no list has told, by what the month's own lots moved. Fewer that can be closed and as many lots: the close filled, or one of the
    user's rests there. Not known. Where the two counts agree the account tells as ever (_claim_rows)."""
    if rec['state'] == 'done':
        return int(rec['filled'])
    code, most, can = rec['contract'], *rec['before']
    if rec['state'] == 'out' or code not in columns:
        return None
    now = columns[code]
    if rec['state'] == 'absent' and now == (most, can):
        return 0
    if rec['state'] == 'lost' or time.time() > float(rec['ends']) + QUEUED_HOLD_S:
        if rec['intent'] != 'entry' and now[0] >= most and now[1] < can:
            return None
        return max(0, min(int(rec['lots']), now[0] - most if rec['intent'] == 'entry' else most - now[0]))
    return None


def _fubon_claim_told(pending, started, save):
    """Settles the parked orders the worker's record of them tells of, each once by its own id, and → the roots whose others the
    account cannot tell of now: the two lot counts of a month of theirs differ. Those stay parked: not booked, not sent again, no
    pause. The user is told once when that lasts past QUEUED_HOLD_S."""
    from lib import portfolio
    recs, columns, nets, hold = _fubon_told_records(), _fubon_columns(), None, set()
    for root, row in list(pending.items()):
        key = f"{_FUBON_ID}:{root}"
        if row.get('limit') or row.get('halted') or not any(l.get('req') for l in row['legs']) or _row_booked(key, row) is not False:
            continue
        for leg in list(row['legs']):
            rec = recs.get(leg.get('req'))
            if rec is None or not rec.get('before'):
                continue
            sign, booked = 1 if float(leg['lots']) > 0 else -1, int(leg.get('booked') or 0)
            out = sign * (int(rec['lots']) - booked)
            if abs(out - float(leg['lots'])) > 1e-9:   # cut to what could be closed, and the answer with that count never came
                row['lots'] = float(row['lots']) + out - float(leg['lots'])
                leg['lots'] = float(out)
            filled = _fubon_filled(rec, columns, nets)
            if filled is None:
                continue
            n, alone = sign * max(0, filled - booked), len(row['legs']) == 1
            pid = _park_id(key, row) if alone else leg.get('park_id') or f"{key}@{leg.get('at')}"
            took = _book_late_fill_or_halt(_VENUE_WORDS[_FUBON_ID][0], root, _FUBON_ID, rec['contract'], float(n), _part_id(key, leg),
                                           _row_ordernos({'legs': [leg]}), [leg]) if n else False
            settled = dict(row, legs=[leg])
            row['legs'] = [l for l in row['legs'] if l is not leg]
            row.update(lots=sum(float(l['lots']) for l in row['legs']), reads=[])
            if n and isinstance(row.get('months_expected'), dict):
                exp = row['months_expected']
                row['months_expected'] = {**exp, rec['contract']: float(exp.get(rec['contract']) or 0) + n}
            if alone:
                del pending[root]
            save()
            if alone:
                _release_park(settled, pid, bool(n))
            else:
                portfolio.mark_park_released(pid, bool(n))
            guard.audit('unfilled_order_cleared' if not n else 'late_fill_dropped_after_reset' if took is None else 'late_fill_adopted',
                        venue=_FUBON_ID, symbol=root, contract=rec['contract'], lots=n or float(leg['lots']), legs=[leg], park_id=pid, told=rec['state'])
        if root in pending and any(_sinopac_root(c) == root for c in columns):
            hold.add(root)
            _wake_at(time.time() + (15 if time.time() - float(row['legs'][-1]['at']) < 900 else 60))
            late = [l for l in row['legs'] if time.time() - float(l['at']) >= QUEUED_HOLD_S and not l.get('told_late')]
            if late and _tw_hold_row_ok():
                close = any(l.get('intent') == 'reduce' for l in late)
                for l in late:
                    l['told_late'] = True
                save()
                extra = _close_row(root, _FUBON_ID, late[0]['at'], 0, False) if close else {'kind': KIND_NO_REPORT, 'sent_at': late[0]['at'], 'entry_waits': True}
                portfolio._record_order_error(root, _FUBON_ID, _fubon_late_words(root, close), extra={**extra, 'overdue': True, 'park_id': _park_id(key, row)})
    return hold


def _fubon_late_words(sym, close):
    """An order whose outcome 富邦 has not told in QUEUED_HOLD_S, and the account cannot tell."""
    from lib.fubon_vault import product
    from lib.portfolio import _machine_lang
    lang = _machine_lang()
    p = product(sym, lang)
    return {
        'zh': f"一直查不到{p}{'平倉' if close else '新倉'}有沒有成交，新倉和平倉先停。到富邦 app 看過委託，要平就在那裡平。",
        'cn': f"一直查不到{p}{'平仓' if close else '新仓'}有没有成交，新仓和平仓先停。到富邦 app 看过委托，要平就在那里平。",
        'en': f"Still no result for the {p} {'close' if close else 'entry'}, so its entries and closes are on hold. Check your orders in the "
              f"Fubon app and close there if you need to."}[lang]


@_one_at_a_time('FUBON_PENDING_PATH', claim=True)
def _fubon_claim_pending(started):
    """_president_claim_pending for 富邦's rows."""
    try:
        pending = _parked(FUBON_PENDING_PATH)
    except PendingUnreadable as e:
        _note_fubon_pending_unreadable(None, e)
        _tell_filled(FUBON_PENDING_PATH, _FUBON_ID)
        return
    _book_filled_records(pending, FUBON_PENDING_PATH, _FUBON_ID,
                         lambda: _save_claimed(pending, _FUBON_ID, path=FUBON_PENDING_PATH, save=_save_fubon_pending))
    _fubon_claim_limits(pending, started)
    skip = _fubon_claim_told(pending, started, lambda: _save_claimed(pending, _FUBON_ID, path=FUBON_PENDING_PATH, save=_save_fubon_pending)) if pending else ()
    if not pending:
        _flush_settled(pending, FUBON_PENDING_PATH, _save_fubon_pending)
        return
    from lib.fubon_vault import ORDER_SETTLE_S
    _claim_rows(pending, _FUBON_ID, _fubon_nets(), started, ORDER_SETTLE_S, _sinopac_root, FUBON_PENDING_PATH, _save_fubon_pending, skip)


def _fubon_get_positions(claim=False):
    """{symbol: {'side', 'size': lots, 'exchange', 'months'}} from the worker snapshot, as _sinopac_get_positions:
    an error propagates, never {}; a read started inside the last send's settle window skips the round."""
    from lib.portfolio import book_months
    acct = _fubon_acct()
    ok, started, last = acct.snapshot_caught_up()
    if not ok:
        raise FubonCacheLagError(f"富邦快照(查詢開始 {started:.0f})未晚於最後一筆下單({last:.0f})"
                                   f"加寬限——本輪跳過,等下一輪快取更新")
    if claim:
        _fubon_claim_pending(started)
    owned = book_months(_FUBON_ID)
    try:
        raw = acct.get_positions({}, book_months=owned)
        manual = [] if owned is None else acct.split_position_rows(book_months=owned)[2]
    except acct.SnapshotLag as e:  # the worker replaced the file with a lagging read meanwhile
        raise FubonCacheLagError(str(e)) from e
    by_root = {}
    for r in manual:
        ym = acct.contract_month(r['productid'])
        by_root.setdefault(r['root'], {})[ym] = by_root.get(r['root'], {}).get(ym, 0.0) + r['net']
    _note_manual_months(_FUBON_ID, [(r['productid'], r['net']) for r in manual], by_root, lambda: _calendar_months(manual))
    return {sym: {'side': p['side'], 'size': p['size'], 'exchange': _FUBON_ID,
                  'months': {acct.contract_month(p['productid']):
                             p['size'] if p['side'] == 'long' else -p['size']}}
            for sym, p in raw.items()}


def _fubon_no_report_words(sym, lots, got, kind, said):
    """The row of a close 富邦 has not reported in full (an entry: _note_entry_waits; `said`: _said). `kind`: 'reduce' (the next close waits for a
    read), 'waits' (beside the user's lots: the next one waits too) or 'short' (_close_short)."""
    from lib.portfolio import _machine_lang
    m, short = QUEUED_HOLD_S // 60, CLOSE_HOLD_S // 60
    zh, cn, en = {
        'short': (f"{sym} 新倉和下一筆平倉先停，盤中約 {short} 分鐘。",
                  f"{sym} 新仓和下一笔平仓先停，盘中约 {short} 分钟。",
                  f"{sym} entries and the next close are on hold for about {short} min, or until the open."),
        'waits': (f"{sym} 新倉和下一筆平倉先停，最多等 {m} 分鐘。",
                  f"{sym} 新仓和下一笔平仓先停，最多等 {m} 分钟。",
                  f"{sym} entries and the next close are on hold for up to {m} min."),
        'reduce': (f"{sym} 新倉先停，下一筆平倉讀到最新的部位才送。",
                   f"{sym} 新仓先停，下一笔平仓读到最新的仓位才送。",
                   f"{sym} entries are on hold; the next close waits for the latest "
                   f"positions."),
    }[kind]
    head = {'zh': f"富邦只回報成交 {got:g}／{lots} 口平倉。", 'cn': f"富邦只回报成交 {got:g}／{lots} 口平仓。",
            'en': f"Fubon reported {got:g} of {lots} lots of a {sym} close filled. "} if got else {
        k: f"{v}。" if k != 'en' else f"{v}. " for k, v in _no_answer_words(_FUBON_ID, sym, lots, said, True).items()} if said != 'took' else {
        'zh': f"富邦收了 {sym} {lots} 口平倉，還沒回報成交。", 'cn': f"富邦收了 {sym} {lots} 口平仓，还没回报成交。",
        'en': f"Fubon took a close of {lots} {sym}, no fill reported yet. "}
    return {'zh': f"{head['zh']}{zh}{_TILL_KNOWN}",
            'cn': f"{head['cn']}{cn}有成交会自动记账，没成交会照信号再送。查到结果前不要自己买卖这个标的。",
            'en': f"{head['en']}{en} Don’t trade {sym} yourself until the result is in."}[_machine_lang()]   # 200 characters is all a row takes


def _fubon_place_order(symbol, signed_diff, asset_spec=None, reduce_only=False, contributors=None):
    """signed_diff in LOTS (> 0 buy), round-half-up, one order of at most order_fubon.max_lots(): `sent_qty` says how
    many went, the next round's diff the rest. A reduce_only leg closes the bot's own lots (Close on the book's month);
    any other leg is an entry (New, never into a month the user holds on their own)."""
    import math
    from lib import order_fubon
    from lib.portfolio import book_months

    sym = str(symbol).upper()
    if sym not in order_fubon.FUT_ROOTS:
        raise RuntimeError(f"fubon: {symbol!r} is not TXF/MXF/TMF — only TW index futures are wired")
    asked = math.floor(abs(signed_diff) + 0.5)  # round-half-up; NOT round() (banker's rounding)
    if asked < 1:
        return False
    action = 'buy' if signed_diff > 0 else 'sell'
    intent = 'reduce' if reduce_only else 'entry'
    owned = book_months(_FUBON_ID)  # the worker leaves the user's own months alone
    months = None if owned is None else owned.get(sym, set())
    if getattr(order_fubon, 'CHASES', False):
        from lib.execute import leg_waits
        if leg_waits(sym, signed_diff, reduce_only):
            if reduce_only:
                _closes_deferred.add(sym)
            return False
    unread = False
    try:
        parked = _parked(FUBON_PENDING_PATH)
        row = parked.get(sym)
        if not reduce_only and row is None:
            row = parked.get(f"{sym}{LIMIT_KEY}")
            if row is None and any(r['root'] == sym for r in _limits_open(_limit_records())):
                logging.info(f"[reconciler/fubon] {sym}: entry of {asked} waits — an earlier limit order is not settled")
                return False
    except PendingUnreadable as e:
        # as 群益's (_capital_place_order)
        unread = True
        row = _rows_outside(FUBON_PENDING_PATH).get(sym) or {'legs': []}
        _note_fubon_pending_unreadable(sym, e)
    if reduce_only and unread and _unread_close_held(FUBON_PENDING_PATH, _FUBON_ID, sym, signed_diff):
        return False
    if reduce_only and (_tw_close_held(sym, _FUBON_ID) or _tw_halt_close_held(sym, _FUBON_ID)
                        or _start_close_held(sym, _FUBON_ID) or _fubon_preopen_held(sym)):
        _closes_deferred.add(sym)
        return False
    if not reduce_only:
        if guard.halted():
            return False
        if sym in _closes_deferred:
            logging.info(f"[reconciler/fubon] {sym}: entry of {asked} waits — this round's close "
                         f"of {sym} was deferred, the position is still open")
            return False
        if row is not None:
            logging.info(f"[reconciler/fubon] {sym}: entry of {asked} waits — a send reported no fill "
                         f"and is not claimed yet (see _fubon_claim_pending)")
            return False
        if _tw_entry_held(sym, _FUBON_ID):
            return False
    ok, started, _last = _fubon_acct().snapshot_caught_up()
    if not ok:
        if reduce_only:
            _closes_deferred.add(sym)
        logging.info(f"[reconciler/fubon] {sym}: {intent} of {asked} waits — the snapshot has not "
                     f"caught up with the last order")
        return False
    try:
        base = _fubon_nets(sym)
    except Exception as e:  # a close still goes; a park then has no baseline (as 群益's)
        logging.warning(f"[reconciler/fubon] {sym}: account read for the park baseline failed ({e})")
        base = None
    if reduce_only:
        until, why = _fubon_close_until(sym, signed_diff, row, base)
        if until:
            _closes_deferred.add(sym)
            _wake_at(until)
            logging.info(f"[reconciler/fubon] {sym}: close of {asked} waits ({why}) — the one sent before is not "
                         f"reported yet")
            return False
        if unread:
            asked = _less_unread_filled(FUBON_PENDING_PATH, _FUBON_ID, sym, signed_diff, asked, base)
            if not asked:
                return False
        ours = _in_book_months(_FUBON_ID, sym)
        if any(ours(c) and not can for c, (_most, can) in _fubon_columns(sym).items()):
            # it would come back whole; asked of the account again every minute, told once (portfolio's rejection rows)
            _closes_deferred.add(sym)
            _wake_at(time.time() + 60)
            raise order_fubon.refused_close(order_fubon.NOT_CLOSABLE, sym)
    lots = min(asked, order_fubon.max_lots())
    if lots < asked:
        logging.info(f"[reconciler/fubon] {sym}: {lots} of {asked} this round — the most one order takes now")
        if reduce_only:
            _closes_deferred.add(sym)   # the flip's entry waits for the rest
    if not reduce_only:
        handed = _fubon_chase(sym, lots if action == 'buy' else -lots, months, base, asset_spec, contributors)
        if handed is not None:
            return handed
    return _fubon_send(sym, action, lots, intent, months, base, row, _limits_in(sym, started))


def _fubon_send(sym, action, lots, intent, months, base, row, counted, **run):
    """One market order out, and what 富邦 has not said the end of parked against `base`, which has the limit fills `counted`
    ({order id: lots}). `run`: run_id, the limit run it is the rest of — a refusal that ends the run is raised, and `unknown` says
    that lots of it may still fill."""
    from lib import order_fubon
    reduce_only = intent == 'reduce'
    requested = lots if action == 'buy' else -lots
    began = time.time()   # as 永豐's
    try:
        result = _tw_send(sym, _FUBON_ID, lambda: order_fubon.place_futures_market_order(
            {}, sym, action, lots, intent, book_months=months, **run), lots if reduce_only else 0)
    except order_fubon.SnapshotNotSettled as e:
        # the worker saw a send under ORDER_SETTLE_S old and sent nothing: next round
        if reduce_only:
            _closes_deferred.add(sym)
        logging.info(f"[reconciler/fubon] {sym}: {intent} of {lots} deferred — {e}")
        return False
    except order_fubon.CloseRefused as e:
        _closes_deferred.add(sym)
        if e.code == order_fubon.NOT_CLOSABLE:
            _wake_at(time.time() + 60)
        raise
    except order_fubon.SessionClosed as e:
        if reduce_only:
            _closes_deferred.add(sym)
        if getattr(e, 'from_broker', False):
            _wake_at(_next_session_at())
            logging.warning(f"[reconciler/fubon] {sym}: {intent} of {lots} refused, market shut — {e}")
        else:
            logging.info(f"[reconciler/fubon] {sym}: entry of {lots} waits — {e}")
        return False
    except order_fubon.OrderNotConfirmed as e:
        # may have filled: parked, never re-sent blind
        result = {'status': 'unknown', 'fill_qty': 0.0, 'symbol': getattr(e, 'contract', None), 'error': str(e),
                  'req': getattr(e, 'req', None), 'lots': getattr(e, 'lots', None)}
    result = {**result, 'limit_counted': counted}
    out = int(result.get('lots') or lots)
    if out < lots:   # the worker cut it: fewer could be closed when it went
        logging.warning(f"[reconciler/fubon] {sym}: {out} of {lots} went, no more could be closed")
        _closes_deferred.add(sym)
        lots, requested = out, out if action == 'buy' else -out
    got = float(result.get('fill_qty') or 0)
    if got > lots + 1e-9:
        if _en():
            msg = (f"Fubon reported {got:g} lots filled on {sym}, {lots} sent. Not booked. {_paused_words(True)[1]}, "
                   f"closes and stops too. Check {sym} in the Fubon app. Blave won't handle any "
                   f"difference. Then press Start Trading.")
        else:
            msg = (f"富邦回報 {sym} 成交 {got:g} 口，比送出的 {lots} 口多。Blave 沒有記這筆。{_paused_words(True)[0]}，"
                   f"平倉與停損也不會送。到富邦 app 核對 {sym} 部位，差額 Blave 不會處理。之後再按「啟動下單」。")
        guard.audit('order_overfill_refused', venue=_FUBON_ID, symbol=sym, lots=lots, fill_qty=got)
        try:
            guard.trip_halt(msg, 'reconciler')
        except Exception as e:
            logging.error(f"[reconciler/fubon] HALT file not written ({e}) — halted in this process")
        finally:
            _fubon_park(sym, dict(_fubon_parked(dict(result, fill_qty=0.0, status='unknown')), status='sent'), requested, base, intent,
                        halted=True)
        return False
    parked = _fubon_parked(result)
    park_id = None
    if got + 1e-9 < lots or row is not None:
        park_id = _fubon_park(sym, parked, requested, base, intent)
    if sym in _rows_outside(FUBON_PENDING_PATH):
        pass  # the park was not saved: HALT (_park_saved), whose reason is the P1 — this row says closes go on
    elif parked['broker_ack'] and got + 1e-9 < lots:
        # P1 (notifications.md 下單失敗 row, kind order_unconfirmed): the claim settles it
        if not reduce_only:
            _note_entry_waits(sym, _FUBON_ID, began, lots, got, park_id, _said(_FUBON_ID, result))
        else:
            from lib.portfolio import _record_order_error
            short = bool(got) or _unanswered(_FUBON_ID, result)
            waits = park_id is False or short or _fubon_beside(sym, {'months_expected': base}, base)
            if park_id is False:
                msg = _unparked_words(_FUBON_ID, sym, lots - got, True, said='took' if got else _said(_FUBON_ID, result))
            else:
                msg = _fubon_no_report_words(sym, lots, got, 'short' if short else 'waits' if waits else 'reduce', _said(_FUBON_ID, result))
            extra = _close_row(sym, _FUBON_ID, began, got, short and park_id is not False)
            if not waits:
                extra.pop('close_waits')
            if isinstance(park_id, str):
                extra['park_id'] = park_id
            elif park_id is False:
                extra['unparked'] = True
            _record_order_error(sym, _FUBON_ID, msg, extra=extra)
    return {
        'avg_price':       float(result.get('avg_fill_price') or 0.0),
        'executed_qty':    got,
        'exchange':        _FUBON_ID,
        'resolved_symbol': result.get('symbol'),
        'status':          result.get('status'),
        'orderno':         result.get('ordno'),
        'sent_qty':        lots,
        'sent_symbol':     result.get('symbol'),
        **({'unknown': bool(parked['broker_ack'] and got + 1e-9 < lots)} if run else {}),
    }


def _fubon_preopen_held(sym):
    """True = this close waits for the open: _tw_close_held lets one go in the pre-open, where 富邦 takes no order for the
    session but as a pre-order. A close the user presses goes at once (manager/flatten)."""
    until = _queued_until()
    if until is None:
        return False
    _wake_at(until)
    logging.info(f"[reconciler/fubon] {sym}: close waits for the open")
    return True


# venue id -> (get_positions, place_order) for every hand_wired venue in
# lib.venue_traits; tests/check_venue_traits.py pins the two in step.
_HAND_WIRED = {venue_traits.CAPITAL: (_capital_get_positions, _capital_place_order),
               venue_traits.PRESIDENT: (_president_get_positions, _president_place_order)}
if venue_traits.has(venue_of(_FUBON_ID), 'hand_wired'):
    _HAND_WIRED[_FUBON_ID] = (_fubon_get_positions, _fubon_place_order)
# getattr: a half-updated workspace's venue_traits has no SINOPAC (nor the trait)
_SINOPAC_ID = getattr(venue_traits, 'SINOPAC', None)
if venue_traits.has(venue_of(_SINOPAC_ID), 'hand_wired'):  # on with the futures gate flip
    _HAND_WIRED[_SINOPAC_ID] = (_sinopac_get_positions, _sinopac_place_order)
# their reads take claim=True
_CLAIMS = (venue_traits.CAPITAL, venue_traits.PRESIDENT, _SINOPAC_ID, _FUBON_ID)


def _president_credentials_ready():
    try:
        from lib import president_vault
        return president_vault.credentials_ready()
    except Exception:
        return True  # an older lib: let the order lib report what it reports


def _hand_wired_impl(venue):
    impl = _HAND_WIRED.get(venue_of(venue))
    if impl is None:
        # never fall through to the crypto auto-wire with a TW broker's lots
        raise RuntimeError(f"{venue}: marked hand_wired in lib/venue_traits.py but the "
                           f"reconciler has no block for it — trading paused")
    return impl


# True only while _get_positions_guarded runs a reconcile round's read: 統一's
# read then claims parked orders and may write the book. A flag, not a kwarg —
# get_positions() stays zero-arg so a hand-replaced body (and every stub) keeps working.
_claim_parked = False


def get_positions():
    """
    Actual open positions: {symbol: {'side': 'long'|'short'|None, 'size': float}}
    with 'size' in account currency (USD), and spot inventory under
    "SYMBOL@spot" keys (lib/portfolio.market_key).

    OFFICIAL VENUES AUTO-WIRE — DO NOT HAND-WIRE THEM: when the bound venue
    ships both lib/account_{id}.py and lib/order_{id}.py (Binance / BingX /
    OKX), lib/venue_wiring routes everything — swap positions, spot inventory
    (MARKET="spot" strategies via spot_scope, incl. exit-on-removal), and the
    reduce-leg lot handling. Rebinding to another official venue needs no
    reconciler change at all.

    CAPITAL (群益) IS HAND-WIRED (see _capital_get_positions above): when any
    strategy routes to "capital", 'size' is a LOT COUNT, not USD/TWD notional
    (2026-08-14) — matches portfolio_config["amounts"] for
    asset_specs[strategy]["type"] == "futures_contracts" strategies, which is
    itself lots, not account currency (see lib/portfolio.strategy_amounts).

    Replace this body ONLY for a venue WITHOUT official libs (follow
    references/exchange-connect.md). Keep the ERROR CONTRACT: on any failure
    let the exception PROPAGATE — never catch-and-return {} ("all flat"), or
    reconcile() re-buys the entire target the moment the link recovers, and
    the auto-halt wrapper can only count failures it actually sees.
    """
    global _round_began
    hand_wired = _hand_wired_routed()
    if hand_wired:
        _round_began = _read_began(hand_wired, quiet=True)   # before it is read: a newer one since is not what this round goes by
        read = _hand_wired_impl(hand_wired)[0]
        return read(claim=True) if _claim_parked and venue_of(hand_wired) in _CLAIMS else read()
    from lib.venue_wiring import auto_get_positions
    return auto_get_positions()


# Test-only (spec live-order-hang-wake-0158 §6): every leg parks after its inflight marker and
# before the send, so the hang watch, the kill, the respawn and its notices run for real on a
# paper account. Only the environment of whoever starts the service turns it on (a systemd
# drop-in, the desktop dev launch): no workspace file is read for it — the agent writes those —
# and a process started from inside an agent turn (its turn variables are set) is refused.
TEST_HANG_ENV = 'BLAVE_TEST_HANG_BEFORE_SEND'
_TEST_HANG_S = None


def _test_hang_from_env(env):
    """Seconds each leg parks ('forever' / 'inf' = it never returns), or None = off."""
    raw = env.get(TEST_HANG_ENV)
    if raw is None or env.get('BLAVE_TURN_PID') or env.get('BLAVE_TURN_INTERRUPT_FILE'):
        return None
    raw = raw.strip().lower()
    if raw in ('forever', 'inf'):
        return float('inf')
    try:
        s = float(raw)
    except ValueError:
        return None
    return s if 0 < s < float('inf') else None


def _test_hang_label():
    return 'forever' if _TEST_HANG_S == float('inf') else f'{_TEST_HANG_S:g}s'


def _test_hang_park(symbol):
    """Parks like a send that never answers: no progress touch and no stop check meanwhile. True =
    the process is stopping by the time the park ends, so the leg is not sent."""
    logging.warning(f"[reconciler] TEST {TEST_HANG_ENV}: {symbol} parked before the send "
                    f"({_test_hang_label()})")
    end = time.monotonic() + _TEST_HANG_S
    while time.monotonic() < end:
        time.sleep(max(0.0, min(1.0, end - time.monotonic())))
    ex = sys.modules.get('lib.execute')
    return bool(callable(getattr(ex, 'stopping', None)) and ex.stopping())


def _dormant_venues():
    # getattr: a half-updated workspace's venue_traits has no dormant()
    dormant = getattr(venue_traits, "dormant", None)
    return dormant(os.getcwd()) if dormant else frozenset()


def place_order(symbol, signed_diff, asset_spec=None, reduce_only=False,
                exchange=None, contributors=None):
    """
    Order closing the target/actual gap. signed_diff is account
    currency (USD): > 0 buy, < 0 sell. `symbol` may carry a market suffix
    ("BTCUSDT@spot") — split with lib.portfolio.split_key.

    OFFICIAL VENUES AUTO-WIRE (see get_positions) — lib.execute.dispatch_order
    resolves the portfolio-wide execution style (下單方式: market / TWAP / chase /
    custom, portfolio_config["execution_default"]) and routes market legs straight
    through lib/venue_wiring (spot buys sized in quote currency, spot sells
    capped at inventory, swap converted at the live mark with reduce legs
    ceiled to a whole lot and capped at the position). TWAP / custom legs run
    in a background thread — this returns False while one is in flight and the
    reconcile loop keeps serving every other symbol.

    CAPITAL (群益) IS HAND-WIRED (see _capital_place_order above): routed by
    exchange == 'capital' (reconcile() passes portfolio_config's exchange
    label through per-order — see references/manager.md § portfolio_config.json
    Exchange Routing). signed_diff is a LOT COUNT here (2026-08-14, no
    lots<->TWD conversion), round-half-up to whole lots, no TWAP/custom support.

    Replace this body ONLY for a venue WITHOUT official libs — never for TW
    stocks on any broker (SinoPac included): Blave does not auto-trade them.
    Contract:
      return False  = intentionally skipped (below exchange minimum, or the
                      leg is executing asynchronously) — no Telegram here,
                      no phantom trade
      return dict   = exchange-confirmed fills ({'avg_price','executed_qty',
                      'exchange', ...}) — report fills, never intent
      raise         = real failure (network, rejection) — surfaces to the user
    Qty precision: floor to the instrument's step via the order lib's
    format_qty (Decimal, never float division — measured: 0.01/0.1 floors a
    whole lot short); asset_spec passes through from portfolio_config for
    non-fractional instruments (futures contracts etc.).
    """
    if guard.restart_stopped():
        # the record landed mid-round: the legs left in this round are not sent
        logging.info(f"[reconciler] {symbol}: machine restarted — not sent until 啟動下單")
        return False
    venue = venue_of(exchange)  # a book row no strategy holds carries the account id (`capital__a3`)
    if venue == venue_traits.PRESIDENT and _president_login_stopped():
        # a 統一 login failed: nothing logs in until the user confirms it (lib/president_vault
        # STOP) — skip, not an order_error per leg; other venues' legs go on
        return False
    if venue == venue_traits.CAPITAL and _capital_login_stopped():
        # 群益 answered 300/307: nothing logs in with these credentials until the user re-enters
        # the password (lib/capital_vault BLOCK) — skip like 統一's stop, other venues go on
        return False
    if _SINOPAC_ID and venue == _SINOPAC_ID and _sinopac_login_stopped():
        # the 永豐 worker stopped on a failed login: nothing can send until the user confirms one
        return False
    if _FUBON_ID and venue == _FUBON_ID and _fubon_login_stopped():
        return False   # as 永豐's
    if venue == venue_traits.PRESIDENT and not _president_credentials_ready():
        # desktop, right after the daemon (re)started: the app hands the passwords over
        # within seconds and this reconciler is respawned with them — skip, not an error
        logging.info(f"[reconciler] {symbol}: 統一 credentials not handed over yet — skipped this round")
        return False
    ex = sys.modules.get('lib.execute')
    if callable(getattr(ex, 'stopping', None)) and ex.stopping():
        # the desktop app is stopping this process: the leg in flight finishes, no new one starts
        logging.info(f"[reconciler] {symbol}: stopping — not sent")
        return False
    _progress()
    if _TEST_HANG_S is not None and _test_hang_park(symbol):
        return False
    if venue_traits.has(venue_of(exchange), 'hand_wired') and venue_of(exchange) in _dormant_venues():
        # keys from before the venue's own bind (永豐's odd-lot era): nothing reads it, so nothing
        # is sent to it either (= lib.venue_wiring.hand_wired_venue)
        logging.warning(f"[reconciler] {symbol}: {exchange} was never bound for trading here — not sent")
        return False
    try:
        if venue_traits.has(venue_of(exchange), 'hand_wired'):
            if not reduce_only:
                try:
                    from lib.venue_wiring import route_gate
                except ImportError:  # an older lib/: no route check, as before
                    route_gate = None
                if route_gate:
                    route_gate(symbol, exchange, False, contributors, venue=venue_of(exchange))
            who = {'contributors': contributors} if _FUBON_ID and venue_of(exchange) == _FUBON_ID else {}   # its chase's record names them
            return _hand_wired_impl(exchange)[1](symbol, signed_diff, asset_spec=asset_spec,
                                                 reduce_only=reduce_only, **who)
        if _held_for_settlement(symbol, signed_diff, reduce_only):
            return False
        from lib.execute import dispatch_order
        return dispatch_order(symbol, signed_diff, asset_spec=asset_spec,
                              reduce_only=reduce_only, exchange=exchange,
                              contributors=contributors)
    finally:
        _progress()


# ── 讀持倉失敗怎麼辦 + 帳戶守門 (references/manager.md § Auto-halt) ──────────
# 基礎設施,交易所無關——實作 get_positions() 時不用碰它。
#
# 失敗分三類(lib/venue_errors,各 lib/account_<venue>.classify 帶自己的碼表):
# TRANSIENT 跳過本輪、不 HALT(uid 8232 2026-09-09:OKX 50001/50013 十五分鐘就被舊的
# 「任何失敗連三次」HALT,擋了四天進場);CREDENTIAL 立刻 HALT;UNKNOWN 這一輪失敗、
# 一直重讀、不 HALT(Wei 12-15:統一一段 503 被連三次 HALT,停了四天沒人發現)。
# TRANSIENT 與 UNKNOWN 共用斷線計時(_outage):滿 UNREACHABLE_EVENT_AFTER_S 發
# exchange_unreachable,狀態檔 reconciler.outage 讓畫面改講「讀不到、重試中、沒在下單」。
# HALT 只掛不解,只有用戶能 resume。
#
# 舊的「任何失敗都算」同時擋掉一個真危險:讀到空持倉(金鑰換到另一個帳戶/空帳戶),
# reconcile 會把整份 target 重新買一次。讀取失敗不再 HALT 之後(金鑰被拒除外),這個危險改由帳戶
# 守門明確擋:在「啟動、斷線後第一次讀成功、金鑰指紋變了」這三個時點,讀數通過
# 守門之前本輪不下任何單。
_consecutive_failures = 0
_guard_due = True  # 啟動那一輪就是時點
_key_fp = None


class ReadSkipped(Exception):
    """This round has no position read it may act on — place nothing.
    `original` is the transient error behind it (None for an account-guard
    hold); the main loop picks the retry cadence from it."""

    def __init__(self, msg, original=None):
        super().__init__(msg)
        self.original = original


def _read_env():
    from lib.venue_wiring import read_env
    return read_env()


def _book_key(venue):
    """The key `venue`'s book has in the seed (lib.portfolio.book_venue): this process's exchange
    account when it is one of `venue`'s — the legacy account's id is the venue id itself."""
    account = os.environ.get('BLAVE_ACCOUNT')
    return account if venue and account and venue_of(account) == venue else venue


def _current_venue():
    """Venue id for classification, events and the account guard. Resolved
    only on failure / guard rounds: detect_venue logs a WARNING per call on a
    multi-venue machine, and this loop polls every 5s."""
    hand_wired = _hand_wired_routed()
    if hand_wired:
        return hand_wired
    from lib.venue_wiring import detect_venue
    return detect_venue(_read_env())


def _key_fingerprint(env):
    """sha256 of the venue credential values. Only the digest is kept, and
    only in memory — startup is itself a guard trigger, so nothing persists."""
    h = hashlib.sha256()
    for k in sorted(env):
        ku = k.upper()
        if ku.startswith('BLAVE_'):
            continue
        # _BOUND_TS: a paper rebind keeps the fixed marker keys
        if ku.endswith(('_API_KEY', '_SECRET_KEY', '_API_SECRET', '_PASSPHRASE', '_PASSWORD',
                        '_BOUND_TS')):
            h.update(f"{ku}={env[k]}\n".encode())
    return h.hexdigest()


def _classify(venue, exc):
    if isinstance(exc, CapitalCacheLagError):
        return venue_errors.TRANSIENT
    fn = None
    if venue:
        try:
            fn = getattr(importlib.import_module(f"lib.account_{venue_of(venue)}"), 'classify', None)
        except ImportError as e:
            logging.warning(f"[reconciler] lib.account_{venue_of(venue)} unavailable for classify ({e})")
    try:
        # a lib without venue_errors (partial update) answers None → the floor
        return (fn(exc) if fn else None) or venue_errors.classify(exc)
    except Exception as e:
        logging.warning(f"[reconciler] classify failed ({e}) — treating as unknown")
        return venue_errors.UNKNOWN


_halt_file_seen = False
JUST_RESUMED_S = 60  # the platform's two reports after a 啟動下單 are out well within this
_AUDIT_TAIL_BYTES = 256 * 1024


def _just_resumed():
    at = _resumed_at()
    return at is not None and time.time() - at < JUST_RESUMED_S


def _resumed_at():
    """When a pause this process answers to was last lifted (whoever lifted it: the audit log); None: not in its tail."""
    try:
        with read_retry(open, guard.AUDIT_PATH, 'rb') as f:   # a miss lets the first close after a start go by an old read
            f.seek(max(0, f.seek(0, os.SEEK_END) - _AUDIT_TAIL_BYTES))
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if b'"halt_cleared"' not in line:
            continue
        try:
            row = json.loads(line)
            if (row['event'] != 'halt_cleared' or row.get('scope')
                    or row.get('account') not in (None, os.environ.get('BLAVE_ACCOUNT'))):
                continue
            return datetime.fromisoformat(row['ts']).timestamp()
        except (ValueError, KeyError, TypeError):
            continue
    return None


def _halt(reason, retrip=False):
    """Trip HALT once; True when this call tripped it. retrip=True rewrites the
    reason of a HALT the reconciler itself tripped (an account-guard trip: the
    user must read THIS reason before resuming, since clearing the HALT is what
    confirms the account) — never anyone else's: a user's stop (web / flatten /
    chat) keeps its source, or the platform reads it as an automatic P1.
    The HALT itself is the notice — the platform's `halt` P1 event carries this reason to
    the page, email and Telegram (canon notifications.md). It fires only when one report runs
    and the next is paused, so the two trips it can miss go out from here: another reason over
    our own HALT, and a HALT right after a resume (both reports may read paused)."""
    global _halt_file_seen
    keep = {}
    unseen = False
    if guard.halted():
        info = guard.halt_info() or {}
        if not retrip or info.get('source') != 'reconciler':
            return False
        # a close-all pressed on this pause (runtime command_listener._close_all) keeps its press id:
        # the page pairs it with last_flatten.close_id (the orders still to be checked: guard.trip_halt keeps them)
        keep = {k: info[k] for k in ('close_id', 'already_halted') if k in info}
        unseen = info.get('reason') != reason
    else:
        unseen = _just_resumed()
    global _recovered_pending
    _recovered_pending = None  # this HALT is the notice: no 'trading resumed' for the outage before it
    guard.trip_halt(reason, 'reconciler', **keep)  # raises if the file did not land
    _halt_file_seen = True
    if unseen:
        send_telegram(_paused_telegram(reason.replace(_BITGET_COPY_KEY, '').strip()))
    return True


def _paused_telegram(why):
    """What stopped, then why, then the way out. One account's own pause says which account, in the platform's words
    (api openclaw/notify._HALT_ACCOUNT); the machine's names no exchange. A reason that already says to press the
    button ends the message."""
    from lib.portfolio import _machine_lang
    acct, lang = os.environ.get('BLAVE_ACCOUNT'), _machine_lang()
    zh, en, cn = _paused_words()
    if acct and guard.halt_on_file() != guard.HALT_PATH:
        n = _account_names(acct)
        zh_row, cn_row = _pad(n['zh']), _pad(n['cn'])
        say = {'zh': (f"🚨 {zh_row.lstrip()}已自動暫停，不下任何單，平倉與停損也不會執行。其他帳戶照常下單。",
                      f"處理好後，到「自動下單」按{zh_row}那一列的「啟動下單」。"),
               'cn': (f"🚨 {cn_row.lstrip()}已自动暂停，不下任何单，平仓与止损也不会执行。其他账户照常下单。",
                      f"处理好后，到「自动下单」按{cn_row}那一列的「启动下单」。"),
               'en': (f"🚨 {n['en']} is auto-paused. It sends no orders, including exits and stops. "
                      "Your other accounts keep trading.",
                      f"Once it's fixed, press Start Trading on the {n['en']} row on the Auto trading page.")}
    else:
        say = {'zh': (f"🚨 {zh}，平倉與停損也不會送。", "處理好後，到「自動下單」按「啟動下單」。"),
               'cn': (f"🚨 {cn}，平仓与止损也不会送。", "处理好后，到「自动下单」按「启动下单」。"),
               'en': (f"🚨 {en}. Exits and stops won't go out either.",
                      "Once it's fixed, press Start Trading on the Auto trading page.")}
    what, out = say[lang]
    told = any(w in why for w in ("啟動下單", "启动下单", "Start Trading"))
    return f"{what}\n\n{'Reason: ' if lang == 'en' else '原因：'}{why}" + ("" if told else f"\n\n{out}")


def _sync_halt_flag(halt_mtime):
    """Called every poll with the mtime of the HALT that stands (state/HALT, else this account's;
    0 = neither). trip_halt in
    THIS process also sets guard's in-memory flag, and the web resume clears
    only the file (it runs in the command listener) — so once the file this
    process saw is gone, drop our copy too, or 啟動下單 on a live daemon
    silently changes nothing. Never-seen files (a trip whose write failed on a
    full disk) keep the flag: that is what the flag exists for."""
    global _halt_file_seen
    if halt_mtime:
        _halt_file_seen = True
    elif _halt_file_seen:
        _halt_file_seen = False
        if guard.halted():
            logging.info("[reconciler] HALT removed by another process — resuming")
            guard.release_memory_halt()


def _blank_outage():
    # kind: the class of the latest failure in the streak (venue_errors TRANSIENT / UNKNOWN)
    return {"since": None, "venue": None, "announced": False, "last": None, "announced_at": None,
            "kind": None, "told_at": None}


def _load_outage(now=None):
    """The outage a restarted process inherits: its start and whether
    exchange_unreachable last went out — so a watchdog restart mid-outage
    neither re-emits it early (the 2-hour repeat keeps its clock) nor loses
    the exchange_recovered that should follow.
    A save whose last failure is older than OUTAGE_STALE_S is dropped: the
    daemon was down, and the link state since then is unknown."""
    now = time.time() if now is None else now
    try:
        with open(OUTAGE_PATH) as f:
            doc = json.load(f)
        since, last = float(doc['since']), float(doc.get('last') or doc['since'])
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return _blank_outage()
    if now - last > OUTAGE_STALE_S:
        return _blank_outage()
    announced = bool(doc.get('announced'))
    try:
        at = float(doc['announced_at'])
    except (KeyError, TypeError, ValueError):
        # a save from before the field: its one event went out at the 30-minute mark
        at = since + UNREACHABLE_EVENT_AFTER_S
    kind = doc.get('kind')
    told_at = doc.get('told_at')
    return {"since": since, "venue": doc.get('venue'), "announced": announced, "last": last,
            "announced_at": at if announced else None,
            "told_at": told_at if isinstance(told_at, (int, float)) else None,
            # a save from before the field: only a transient failure opened an outage then
            "kind": kind if kind in (venue_errors.TRANSIENT, venue_errors.UNKNOWN)
            else venue_errors.TRANSIENT}


_outage = _load_outage()


def _save_outage():
    try:
        if _outage['since'] is None:
            if os.path.exists(OUTAGE_PATH):
                os.remove(OUTAGE_PATH)
            return
        os.makedirs(os.path.dirname(OUTAGE_PATH), exist_ok=True)
        tmp = OUTAGE_PATH + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(_outage, f)
        atomic_replace(tmp, OUTAGE_PATH)
    except OSError as e:
        logging.warning(f"[reconciler] outage state not persisted: {e}")


def _reset_outage():
    had = _outage['since'] is not None
    _outage.update(_blank_outage())
    if had:
        _save_outage()


_BITGET_COPY_KEY = "[bitget_copy_trading_key]"  # lib/account_bitget.COPY_KEY_TAG (40731)


def _unreachable_words(venue, minutes, err):
    from lib.portfolio import _machine_lang
    if venue == 'paper':   # no real money: nothing about stops or where else to trade (the platform's row)
        say = {'zh': f"⚠️ 已經 {minutes} 分鐘讀不到模擬帳戶。這段時間不會下單。讀到就自動接回。",
               'cn': f"⚠️ 已经 {minutes} 分钟读不到模拟账户。这段时间不会下单。读到就自动接回。",
               'en': f"⚠️ Paper account unreadable for {minutes} min. No orders go out meanwhile. "
                     "Trading resumes once it reads again."}
    else:   # = api openclaw/notify._UNREACHABLE_P1_MIN; Capital's way out is _CAPITAL_UNREADABLE_MIN's
        venue = venue or os.environ.get('BLAVE_ACCOUNT')
        who, at = _account_names(venue), _exchange_names(venue)
        out = {'zh': f"要處理部位就直接到{_pad(at['zh'])}下單。", 'cn': f"要处理部位就直接到{_pad(at['cn'])}下单。",
               'en': f"To manage positions, trade at {at['en']} directly."}
        if venue_of(venue) == venue_traits.CAPITAL:
            out = {'zh': "請檢查群益連線。", 'cn': "请检查群益连线。", 'en': "Check the Capital connection."}
        elif not venue:   # which one is not known (_current_venue): the sentence without a name
            out = {'zh': "要處理部位就直接到交易所或券商下單。", 'cn': "要处理部位就直接到交易所或券商下单。",
                   'en': "To manage positions, trade at the exchange or broker directly."}
        say = {'zh': f"🚨 已經 {minutes} 分鐘讀不到{_pad(who['zh'])}帳戶。這段時間不會下單，平倉與停損也不執行。讀到就自動接回。{out['zh']}",
               'cn': f"🚨 已经 {minutes} 分钟读不到{_pad(who['cn'])}账户。这段时间不会下单，平仓与止损也不执行。读到就自动接回。{out['cn']}",
               'en': f"🚨 {(who['en'] + ' account') if venue else 'Account'} unreadable for {minutes} min. No orders go out meanwhile, exits and stops included. "
                     f"Trading resumes once it reads again. {out['en']}"}
    lang = _machine_lang()
    return f"{say[lang]}\n\n{'Reason: ' if lang == 'en' else '原因：'}{err}"


def _on_read_failure(venue, exc, kind, now):
    global _consecutive_failures, _guard_due
    if isinstance(exc, CapitalCacheLagError):
        # our own snapshot lagging our own order (≤60s) — not a link failure,
        # so it neither opens an outage nor re-arms the account guard
        logging.info(f"[reconciler/{venue or '?'}] {exc}")
        return
    _guard_due = True  # the next good read is checked before anything trades on it
    global _recovered_pending
    _recovered_pending = None  # read again failed before the guard passed: no 'resumed'
    code = getattr(exc, 'code', None)
    if code is None:
        code = venue_errors.http_status(exc)
    what = f"{venue or '?'} {type(exc).__name__} code={code}"
    if kind == venue_errors.CREDENTIAL:
        logging.error(f"get_positions: the venue rejected the API key ({what}): {exc}")
        if _BITGET_COPY_KEY in str(exc):
            # a rebind of the same kind of key cannot fix this one: say which kind. Readable text
            # first, the marker the desktop / api read last (the reason stays far under 200)
            why = ("a copy-trading or elite-trader account's key — bind a trading key of a regular "
                   "account (read + trade, no withdrawal)")
            _halt(f"the exchange rejected the API key ({venue} {code}): {why} {_BITGET_COPY_KEY}")
            return
        _halt(f"the exchange rejected the API key / permission ({venue} {code})")
        return
    # TRANSIENT and UNKNOWN: nothing trades this round, the reads go on, the next good read
    # resumes behind the account guard (_guard_due above). One outage clock for both: that
    # clock is what exchange_unreachable and the report's reconciler.outage are about
    if _outage['since'] is None:
        _outage.update(since=now, venue=venue)
    _outage.update(last=now, kind=kind if kind == venue_errors.TRANSIENT else venue_errors.UNKNOWN)
    minutes = int((now - _outage['since']) // 60)
    if kind == venue_errors.TRANSIENT:
        logging.warning(f"get_positions transient failure ({what}, {minutes} min into "
                        f"the outage) — round skipped: {exc}")
    else:
        _consecutive_failures += 1
        # every unclassified error is logged with venue + class + code: this line is
        # where a venue's TRANSIENT/CREDENTIAL table grows from
        logging.error(f"get_positions failed ({_consecutive_failures} unclassified since the last good "
                      f"read, {minutes} min into the outage), unclassified {what}: {exc}")
    # not while halted: that event tells the user trading resumes by itself
    due = (not _outage['announced'] and now - _outage['since'] >= UNREACHABLE_EVENT_AFTER_S) or (
        _outage['announced'] and now - (_outage.get('announced_at') or 0) >= UNREACHABLE_REPEAT_S)
    if due and not guard.halted():
        # kind: the latest failure's class, so the platform can word it without another machine change
        if events.emit("exchange_unreachable", venue=venue, minutes=minutes,
                       code=None if code is None else str(code), kind=_outage['kind']):
            _outage.update(announced=True, venue=venue, announced_at=now)
        elif _outage['told_at'] is None or now - _outage['told_at'] >= UNREACHABLE_REPEAT_S:
            # not in the event file: the platform will not say it, so the machine does; the event stays due
            _outage['told_at'] = now
            send_telegram(_unreachable_words(venue, minutes, _short_error(exc)))
    _save_outage()


def _load_round_error():
    try:
        doc = load_json(ROUND_ERROR_PATH)
        out = {k: float(doc[k]) for k in ('since', 'last', 'told_at')}
        if 0 <= out['since'] <= out['last'] < 1e11 and 0 <= out['told_at'] < 1e11:   # not NaN, not inf
            return {**out, 'told': int(doc['told'])}
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        pass
    return None


_round_error = _load_round_error()


def _round_error_due(now=None):
    """A round failed for something no platform event tells (a broken settings file, a fault of ours): is it time to say so?
    The first time, 6 h in, 24 h in, then every 24 h of the same spell, across restarts. A spell is over once an hour went by
    without such a round; a 啟動下單 since the last notice starts one too, the user is waiting to see it run."""
    global _round_error
    now = time.time() if now is None else now
    was = _round_error
    fresh = was is None or not 0 <= now - was['last'] <= ROUND_ERROR_GAP_S or (_resumed_at() or 0) > was['told_at']
    if fresh:
        was = {'since': now, 'last': now, 'told_at': now, 'told': 0}
    for_s = now - was['since']
    step = sum(for_s >= s for s in ROUND_ERROR_STEPS_S) + int(for_s // 86400)
    due = step > was['told']
    _round_error = {**was, 'last': now, **({'told': step, 'told_at': now} if due else {})}
    try:
        os.makedirs(os.path.dirname(ROUND_ERROR_PATH), exist_ok=True)
        tmp = ROUND_ERROR_PATH + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(_round_error, f)
        atomic_replace(tmp, ROUND_ERROR_PATH)
    except OSError as e:
        logging.warning(f"[reconciler] round-error state not persisted: {e}")
    return due


def _outage_has_it(round_at):
    """The round begun at round_at failed on a read the outage clock counts: exchange_unreachable (or the
    Telegram _on_read_failure sends in its place) is that notice. Not `since` alone — a clock left open by an earlier read says nothing about this round's error."""
    return _outage['since'] is not None and (_outage['last'] or 0) >= round_at


ERROR_NOTIFY_MAX_CHARS = 160  # the hourly notice's error text: a venue can answer with a whole HTML page


def _short_error(e):
    """The hourly Telegram's 原因: one line, at most ERROR_NOTIFY_MAX_CHARS (the log keeps it whole)."""
    s = " ".join(str(e).split())
    return s if len(s) <= ERROR_NOTIFY_MAX_CHARS else s[:ERROR_NOTIFY_MAX_CHARS - 1] + "…"


_recovered_pending = None  # exchange_recovered held until the account guard passes (_recovered_send)


def _on_read_success(now):
    """A good read ends the outage. An announced one is answered with exchange_recovered only once the
    account guard has passed this read (the desktop's N4 and the platform's, same rule: Wei 12-15) — a
    guard that trips sends its HALT instead, never 'trading resumed' first."""
    global _consecutive_failures, _recovered_pending
    if _outage['announced']:
        _recovered_pending = {"venue": _outage['venue'], "minutes": int((now - _outage['since']) // 60)}
    _consecutive_failures = 0
    _reset_outage()


SINOPAC_RECOVERED_PATH = 'state/sinopac_recovered.json'  # = lib/sinopac_worker.RECOVERED_PATH (one per machine)
FUBON_RECOVERED_PATH = 'state/fubon_recovered.json'  # = lib/fubon_worker.RECOVERED_PATH


def _sinopac_recovered_waiting(venue):
    """The 永豐 worker announced an outage and has read the account again (lib/sinopac_worker._note_recovered):
    its rounds here were skipped as `waiting`, so this process has no outage of its own to answer."""
    path = _recovered_path(venue)
    return bool(path) and os.path.exists(path)


def _recovered_path(venue):
    return {_SINOPAC_ID: SINOPAC_RECOVERED_PATH, _FUBON_ID: FUBON_RECOVERED_PATH}.get(venue) if venue else None


def _sinopac_recovered_adopt(venue=_SINOPAC_ID):
    """Take the worker's note as this read's pending exchange_recovered (sent by _recovered_send once the
    account guard passed, dropped under HALT — one outage, one notice: the note is removed here)."""
    global _recovered_pending
    path = _recovered_path(venue)
    try:
        doc = load_json(path)
        os.remove(path)
    except (OSError, ValueError):
        return
    if isinstance(doc, dict) and _recovered_pending is None:
        try:
            _recovered_pending = {"venue": venue, "minutes": int(doc.get("minutes") or 0)}
        except (TypeError, ValueError):
            pass


def _recovered_send_drop():
    global _recovered_pending
    _recovered_pending = None


def _recovered_send():
    global _recovered_pending
    # not while halted (a pause the user pressed after the outage notice, anyone's HALT): it would say trading
    # resumed while nothing trades — the same rule as exchange_unreachable. The held one is dropped, not delayed
    if _recovered_pending and not guard.halted():
        # gated: sent after the account guard passed — the platform raises it to P2 only with this (an older
        # reconciler sent it before the guard, and a guard trip followed it with a HALT)
        events.emit("exchange_recovered", gated=True, **_recovered_pending)
    _recovered_pending = None


def _load_account_guard():
    try:
        doc = load_json(ACCOUNT_GUARD_PATH)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


# Memory is authoritative in-process: a failed write (full disk) must not drop
# a pending confirmation and let the next round trade the unconfirmed account.
_account_guard = _load_account_guard()


def _save_account_guard(state, mark_taken=False):
    """The runtime's `bind_reset` lives only in the file (this process's copy predates it): kept, unless this round took it."""
    global _account_guard
    _account_guard = state
    if not mark_taken:
        try:
            mark = (load_json(ACCOUNT_GUARD_PATH) or {}).get('bind_reset')
        except (OSError, ValueError, AttributeError):
            mark = None
        if mark:
            state = {**state, 'bind_reset': mark}
    try:
        os.makedirs(os.path.dirname(ACCOUNT_GUARD_PATH), exist_ok=True)
        tmp = ACCOUNT_GUARD_PATH + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(state, f)
        atomic_replace(tmp, ACCOUNT_GUARD_PATH)
    except OSError as e:
        logging.warning(f"[reconciler] account guard state not persisted: {e}")


def _president_no_data_held(venue=None):
    """The 統一 rows the bot believes are held (its book, or the last good read) when this round's
    統一 read is an empty list that came from 查無資料; None when the read is anything else."""
    try:
        venue = _current_venue() if venue is None else venue
    except Exception:
        return None
    if venue != venue_traits.PRESIDENT:
        return None
    try:
        from lib import account_president as _ap
        if not callable(getattr(_ap, 'positions_from_no_data', None)) or not _ap.positions_from_no_data():
            return None
    except Exception:
        return None  # no readable snapshot: get_positions has already failed on it
    held = set()
    try:
        from lib.portfolio import ledger_positions
        held |= {k for k, v in (ledger_positions(venue) or {}).items()
                 if isinstance(v, dict) and float(v.get('size') or 0)}
    except Exception:
        held.add('(book unreadable)')  # cannot tell: not a flat to trust
    held |= {k for k, v in _last_actual().items()
             if isinstance(v, dict) and v.get('exchange') == venue and float(v.get('size') or 0)}
    return sorted(held) or None


def _last_actual():
    """The previous round's actual: reconcile() writes it before placing and a
    skipped round never reaches that write, so this is the last GOOD read."""
    try:
        return load_json(LAST_RECONCILE_PATH).get('actual') or {}
    except (OSError, ValueError, AttributeError):
        return {}


def _read_account_id(venue, env):
    """(id, error, transient) — lib.portfolio._read_account_id, recorded for the
    portfolio reporter. id None + error None = the venue's account lib cannot
    read an id (no lib, or no get_account_id: capital)."""
    if not venue:
        return None, None, False
    from lib import portfolio as _pf
    uid, err, transient = _pf._read_account_id(venue, env)
    if err:
        logging.warning(f"[reconciler] {venue} account id unreadable ({err})")
    _save_account_id_read(venue, uid is not None or err is not None, err)
    return uid, err, transient


def _save_account_id_read(venue, supported, error):
    """The fail-soft skip above is otherwise visible only over SSH; the
    portfolio reporter forwards this file. `supported` = the venue's account
    lib has get_account_id at all, so an unseeded id on a venue without one is
    not read as a failing guard. Class and code only — an exception message
    can carry a signed request URL."""
    try:
        os.makedirs(os.path.dirname(ACCOUNT_ID_READ_PATH), exist_ok=True)
        tmp = ACCOUNT_ID_READ_PATH + '.tmp'
        with open(tmp, 'w') as f:
            json.dump({"venue": venue, "supported": supported, "error": error,
                       "at": int(time.time())}, f)
        atomic_replace(tmp, ACCOUNT_ID_READ_PATH)
    except OSError as e:
        logging.warning(f"[reconciler] account-id read result not persisted: {e}")


def _live(rows):
    """True when any row holds something. auto_get_positions returns a size-0
    row for every flat spot-scoped symbol, and a gated target is excluded from
    the diff — neither counts."""
    return any(isinstance(v, dict) and float(v.get('size') or 0) > 0 and not v.get('gated')
               for v in (rows or {}).values())


# An empty read is taken as "the account is empty" only as the EMPTY_READS-th in a row, EMPTY_SPAN_S after the
# first: a venue that answers one empty page under load costs a skipped round, not a HALT.
EMPTY_READS = 3
EMPTY_SPAN_S = 60
EMPTY_REREAD_S = 30     # the next read comes this soon, not at the heartbeat
EMPTY_GAP_S = 3 * RECONCILE_EVERY_S   # two empty reads further apart than this are not in a row (idle, stopped)
EMPTY_WAIT = "positions read back empty — read again before trusting it"


def account_guard_decide(state, venue, account_id, prev_actual, target, actual, halted,
                         reset_reason=None, now=None):
    """Pure. Returns (new_state, reason, fresh): reason = why this round must
    place nothing (None = trade on); fresh = a new trip, vs one still waiting.

    Which account the bot's book belongs to is decided before this, by
    lib.portfolio.book_account_check: another account id resets that venue's
    book at once and arrives here as `reset_reason`. That trip stores
    `pending` and holds every round while HALT stands; the user clearing HALT
    resumes on the new account from an empty book — it confirms nothing about
    the old book, which is already gone. `account_id` is only kept for the
    report. Clearing any pending trip also skips the empty-read check that
    round (the snapshot it compares against is still pre-trip, so it would
    re-trip on every resume otherwise).

    The empty-read check is also skipped while someone else's HALT stands: the
    user already stopped trading, and 全部平倉 empties the account under a HALT
    while last_reconcile.json still holds the pre-flatten actual.

    Until an empty read is trusted (EMPTY_READS), `empty_seen` {venue, since, last,
    reads} is kept and the reason is EMPTY_WAIT, not fresh: the round places
    nothing. Any other outcome (a non-empty read, a reset, a pending trip, a HALT,
    another venue) drops it."""
    state = dict(state or {})
    seen = state.pop('empty_seen', None)
    pending = state.pop('pending', None)
    confirmed = False
    if pending:
        if halted:
            state['pending'] = pending
            return state, pending.get('reason') or 'awaiting account confirmation', False
        confirmed = True
    if account_id is not None:
        state.update(venue=venue, account_id=account_id)
    if reset_reason:
        state['pending'] = {'reason': reset_reason, 'venue': venue}
        return state, reset_reason, True
    if not confirmed and not halted and _live(prev_actual) and _live(target) \
            and not _live(actual):
        now = time.time() if now is None else now
        since, reads = now, 1
        try:
            if seen['venue'] == venue and 0 <= now - float(seen['last']) <= EMPTY_GAP_S:
                since, reads = float(seen['since']), int(seen['reads']) + 1
        except (KeyError, TypeError, ValueError):
            pass
        if reads < EMPTY_READS or now - since < EMPTY_SPAN_S:
            state['empty_seen'] = {'venue': venue, 'since': since, 'last': now, 'reads': reads}
            return state, EMPTY_WAIT, False
        reason = ("positions read back empty while strategies still hold targets — "
                  "confirm this is the right account and that the positions were "
                  "closed on purpose, then resume")
        state['pending'] = {'reason': reason, 'venue': venue}
        return state, reason, True
    return state, None, False


def _bind_reset_marked(venue):
    """runtime `bind_reset` for `venue`, read from the file (the runtime writes
    it; this process's copy of the state predates it)."""
    try:
        mark = (load_json(ACCOUNT_GUARD_PATH) or {}).get('bind_reset')
    except (OSError, ValueError, AttributeError):
        return False
    if not venue or not isinstance(mark, dict) or mark.get('venue') != venue:
        return False
    return 'acked' if mark.get('acked') else True


def _hold_on_file():
    """A bind's account question (runtime _mark_book_hold), which this process's copy of the state does not have: the account
    is checked every round until lib.portfolio takes it off, also when the key was checked before the question was written."""
    try:
        return isinstance((load_json(ACCOUNT_GUARD_PATH) or {}).get('book_hold'), dict)
    except (OSError, ValueError, AttributeError):
        return False


BOOK_HOLD_TRANSIENT_S = 600     # a network-class id-read failure this long…
BOOK_HOLD_TRANSIENT_ROUNDS = 3  # …over this many held rounds in a row (≈ 2 heartbeats) asks


def _book_hold(venue, verdict, detail, now=None):
    """The account id could not be told after a credentials change while the
    bot's book on this venue holds positions: nothing trades until it reads or
    the user answers whether it is the same account (runtime
    `book_account_confirm`). Unreadable → HALT once, with the reason, and
    `ask` = the report asks the user; transient → wait for the next round, but
    only BOOK_HOLD_TRANSIENT_S / _ROUNDS: a read that keeps failing is treated
    as unreadable, so a venue that skips every round never sits behind a page
    that reads 執行中. Either way the check stays due, so every round retries."""
    global _guard_due
    now = time.time() if now is None else now
    held = _account_guard.get('book_hold') or {}
    same_hold = held.get('venue') == venue
    t_since = held.get('transient_since') if same_hold else None
    t_rounds = int(held.get('transient_rounds') or 0) if same_hold else 0
    if verdict == 'transient':
        t_since, t_rounds = t_since or now, t_rounds + 1
        if t_rounds >= BOOK_HOLD_TRANSIENT_ROUNDS and now - t_since >= BOOK_HOLD_TRANSIENT_S:
            verdict = 'unreadable'
            detail = (f"{detail} (the account id read has failed for "
                      f"{int((now - t_since) // 60)} minutes)")
    # an unanswered question re-HALTs after any resume (chat, a runtime that
    # predates its own check): the page must never read 執行中 over a held venue
    fresh = verdict == 'unreadable' and not (same_hold and held.get('halted') and guard.halted())
    state = dict(_account_guard)
    state['book_hold'] = {'venue': venue, 'reason': detail,
                          'since': held.get('since') if same_hold and held.get('since')
                          else int(now),
                          'transient_since': t_since, 'transient_rounds': t_rounds,
                          'ask': bool(same_hold and held.get('ask')) or verdict == 'unreadable',
                          'halted': bool(same_hold and held.get('halted'))
                          or verdict == 'unreadable'}
    if state != _account_guard:
        _save_account_guard(state)
    if fresh:
        logging.error(f"[reconciler] {detail}")
        if not _halt(detail, retrip=True):   # someone else's HALT keeps its source: the platform says nothing about this
            send_telegram(f"⚠️ {detail}")
    _guard_due = True
    raise ReadSkipped(f"account id unverified: {detail}")


_stop_noted_round = None
_round_at = None  # when the round under way began
_round_no = 0


def _next_round():
    global _round_no, _round_at
    _round_no += 1
    _round_at = time.time()
    _closes_deferred.clear()
    _clock_round()


STOP_NOTICE_RETRY_AFTER_S = 60  # the stop's writer sends its P1 within this; past it, this round does


def _president_login_stopped():
    """True while a failed 統一 login has stopped logins. One audit line per round."""
    global _stop_noted_round
    try:
        from lib import president_vault
        kind = president_vault.stopped()
    except Exception:
        return False
    if kind and _stop_noted_round != _round_no:
        _stop_noted_round = _round_no
        logging.warning(f"[reconciler] 統一 login stopped ({kind}) — its legs skipped until the user confirms the login")
        try:
            president_vault.notify_stopped(min_age=STOP_NOTICE_RETRY_AFTER_S)
        except AttributeError:   # half-updated workspace: a vault without it
            pass
    return bool(kind)


_cap_stop_noted_round = None


def _dotenv_env():
    """python-dotenv's .env through lib.accounts.read; a half-updated workspace whose lib has no
    lib/accounts.py yet reads it through the old venue_wiring.read_env."""
    try:
        from lib.accounts import read
    except ImportError:
        from lib.venue_wiring import read_env
        return read_env()
    return read(dotenv=True)


def _capital_login_stopped():
    """True while 群益 answered 300/307 to this machine's credentials. One audit line per round.
    Not a failed read: counting it would HALT the whole machine three rounds later."""
    global _cap_stop_noted_round
    try:
        from lib import accounts, capital_vault
        code = capital_vault.stopped(accounts.read(dotenv=True))
    except Exception:
        return False
    if code and _cap_stop_noted_round != _round_no:
        _cap_stop_noted_round = _round_no
        logging.warning(f"[reconciler] 群益 login stopped ({code}) — its legs skipped until the user "
                        f"re-enters the trading password")
        try:
            capital_vault.notify_stopped(min_age=STOP_NOTICE_RETRY_AFTER_S)
        except AttributeError:   # half-updated workspace: a vault without it
            pass
    return bool(code)


def _president_waiting():
    try:
        from lib import account_president
        return account_president.waiting()
    except Exception:
        return None


def _get_positions_guarded(now=None):
    """reconcile()'s get_positions_fn: the read plus failure classification,
    the outage events and the account guard. Raises ReadSkipped for a round
    that must place nothing without counting as a failure."""
    _progress()
    try:
        return _get_positions_read(now)
    finally:
        _progress()


def _get_positions_read(now=None):
    global _guard_due, _key_fp
    now = time.time() if now is None else now
    env = _read_env()
    fp = _key_fingerprint(env)
    if fp != _key_fp:
        if _key_fp is not None:
            logging.info("[reconciler] exchange credentials changed — account guard due")
            if _account_guard.get('empty_seen'):   # read under the old key: says nothing about the new one
                _save_account_guard({k: v for k, v in _account_guard.items() if k != 'empty_seen'})
        _key_fp, _guard_due = fp, True
    worker_back = None   # the venue whose worker did
    if any(os.path.exists(f) for f in (SINOPAC_RECOVERED_PATH, FUBON_RECOVERED_PATH)):
        try:
            worker_back = _current_venue()
            if not _sinopac_recovered_waiting(worker_back):
                worker_back = None
        except Exception:
            worker_back = None
        if worker_back:
            _guard_due = True  # the worker's outage: this read goes through the account guard before 'resumed'
    check = _guard_due or any(_account_guard.get(k) for k in ('pending', 'book_hold', 'empty_seen')) or _hold_on_file()
    global _claim_parked
    _claim_parked = True
    try:
        result = get_positions()
    except Exception as e:
        _claim_parked = False
        venue = None
        try:
            venue = _current_venue()
        except Exception as ve:
            logging.warning(f"[reconciler] venue lookup failed ({ve})")
        if venue == venue_traits.PRESIDENT and _president_login_stopped():
            # the worker stopped on a failed login and wrote no snapshot: not an outage
            raise ReadSkipped(f"{venue} login stopped — round skipped", original=e) from e
        if venue == venue_traits.CAPITAL and _capital_login_stopped():
            raise ReadSkipped(f"{venue} login stopped — round skipped", original=e) from e
        if _SINOPAC_ID and venue == _SINOPAC_ID and _sinopac_login_stopped():
            # the worker wrote a not-ok snapshot and its one venue_login_blocked: not an outage
            raise ReadSkipped(f"{venue} login stopped — round skipped", original=e) from e
        if _SINOPAC_ID and venue == _SINOPAC_ID and _sinopac_waiting():
            # a login that got no answer, waiting for its spaced retry; the worker sends that streak's
            # exchange_unreachable itself (lib/sinopac_worker.announce_due), so no outage clock here
            raise ReadSkipped(f"{venue} worker login retry — round skipped", original=e) from e
        if _FUBON_ID and venue == _FUBON_ID and (_fubon_login_stopped() or _fubon_waiting()):
            if not _fubon_login_stopped() and _rows_waiting(FUBON_PENDING_PATH):
                _wake_at(now + 15)   # what became of an order is asked as soon as the account reads again, not a heartbeat later
            raise ReadSkipped(f"{venue} login stopped or waiting — round skipped", original=e) from e   # as 永豐's
        gap = _president_waiting() if venue == venue_traits.PRESIDENT else None
        if gap:
            # logged out outside a trading window, or a TIMEOUT waiting for its one retry: planned
            raise ReadSkipped(f"{venue} worker {gap} — round skipped", original=e) from e
        kind = _classify(venue, e)
        _on_read_failure(venue, e, kind, now)
        if kind == venue_errors.TRANSIENT:
            raise ReadSkipped(f"transient {venue} read error — round skipped ({e})",
                              original=e) from e
        raise
    _claim_parked = False
    held = _president_no_data_held()
    if held:
        # 統一 answered 查無資料 for the positions (the worker takes that as flat only with no margin in use),
        # yet the book or the last good read holds 統一 rows. Taken as flat, two such reads would confirm a
        # "manual close" (lib.portfolio.note_account_short), zero the book and open it again — double the
        # real position. So it is a failed read: no orders, no book change; the outage clock runs as for
        # any transient read failure. The same rule as manager/flatten._empty_read_untrusted.
        e = RuntimeError(f"統一 answered 查無資料 for positions while {','.join(held)} are held — not taken as flat")
        _on_read_failure(venue_traits.PRESIDENT, e, venue_errors.TRANSIENT, now)
        raise ReadSkipped(f"president read not trusted — round skipped ({e})", original=e) from e
    _on_read_success(now)
    if worker_back:
        _sinopac_recovered_adopt(worker_back)
    if not check:
        _recovered_send()
        return result
    venue = None
    try:
        venue = _current_venue()
    except Exception as ve:
        logging.warning(f"[reconciler] venue lookup failed ({ve}) — account-id check skipped")
    account = _read_account_id(venue, env)
    verdict, detail = 'unsupported', None
    if venue:
        from lib import portfolio as _pf
        try:
            verdict, detail = _pf.book_account_check(env, _book_key(venue), account=account)
        except Exception as e:
            verdict, detail = 'unreadable', (f"{venue} book account check failed "
                                             f"({type(e).__name__}: {e})")
    if verdict in ('unreadable', 'transient'):
        _book_hold(venue, verdict, detail, now)
    elif _account_guard.get('book_hold'):
        state = dict(_account_guard)
        state.pop('book_hold')
        _save_account_guard(state)
    # a TW futures row whose every contract month is past its settlement time
    # may be gone because it cash-settled: that is not an empty account
    # (lib.portfolio.settle_expired_months books it), so it is not compared
    from lib.portfolio import past_settlement
    reset_reason = None
    prev_actual = {k: v for k, v in _last_actual().items() if not past_settlement(v)}
    # a bind that already reset this venue's book for another account
    # (runtime _mark_bind_account_change) is the same event, found earlier
    bound_reset = _bind_reset_marked(venue)
    if verdict == 'reset' or bound_reset:
        logging.warning(f"[reconciler] {detail or f'{venue}: another account bound at bind'}")
        # the last snapshot is the previous account's: no empty-read check against it
        prev_actual = {}
        if venue != 'paper':  # a paper rebind or reset is always the user's own act
            from lib import portfolio as _pf
            reset_reason = _pf.account_changed_reason(venue)
            if verdict != 'reset' and bound_reset == 'acked':
                # the user already pressed 啟動下單 after that bind: the bind's own
                # HALT (reported right after the credentials command) was the
                # notice — the platform `halt` P1 carried this reason; nothing
                # more to send, and no second HALT
                reset_reason = None
    state, reason, fresh = account_guard_decide(
        _account_guard, venue, account[0], prev_actual, aggregate_portfolio(), result,
        guard.halted(), reset_reason=reset_reason, now=now)
    state.pop('bind_reset', None)
    if state != _account_guard or bound_reset:  # the runtime's marker lives only in the file
        _save_account_guard(state, mark_taken=bool(bound_reset))
    _guard_due = False
    if state.get('empty_seen'):
        # not trusted yet: nothing is said, and an exchange_recovered still waiting stays waiting
        _wake_at(now + EMPTY_REREAD_S)
        logging.warning(f"[reconciler] {venue}: positions read back empty "
                        f"({state['empty_seen']['reads']}/{EMPTY_READS}) — round skipped, read again")
        raise ReadSkipped(f"account guard: {reason}")
    if reason:
        if fresh:
            logging.error(f"[reconciler] account guard tripped on {venue}: {reason}")
            if not _halt(reason, retrip=True):
                # someone else's HALT stands and keeps its source; still say why
                # resuming now also confirms the account
                send_telegram(f"⚠️ {reason} (trading is already stopped — resuming "
                              f"confirms this account)")
        _recovered_send_drop()
        raise ReadSkipped(f"account guard: {reason}")
    _recovered_send()
    return result


from lib.notify import make_sender as _make_sender

# Telegram is optional: a web-workspace user may never pair a bot, and the
# reconciler must trade for them anyway. No config → log instead of notify;
# the workspace page is their surface for state.
try:
    _raw_send = _make_sender()
except Exception as _e:
    logging.warning(f"telegram notify unavailable ({_e}) — falling back to log-only")
    _raw_send = None


# Telegram goes out on its own thread, in order: lib/notify waits up to 30 s per chat per chunk, so a
# slow or blocked api.telegram.org held the main loop for minutes after an order — long enough for the
# hang watch (HANG_STALL_S) to kill a healthy reconciler, and three of those in an hour HALT it
# (audit release-0157-merged D-M2). What is still queued at exit goes first (_tg_flush: atexit, a
# cloud SIGTERM, runtime/local_daemon's stop path); past that budget it is logged as dropped.
# A SIGKILL (the hang watch's kill, an OOM) loses what is queued without a line: accepted — HALT, order
# errors and outages go through events.jsonl, not Telegram; what is lost is fill / summary chatter.
# Bounded: at most TG_QUEUE_MAX waiting, and one older than TG_MAX_AGE_S when its turn comes (Telegram
# was down for that long) is dropped with a line rather than sent as if it were news.
import queue as _queue  # noqa: E402
import threading as _threading  # noqa: E402

_tg_queue = _queue.Queue(maxsize=200)
TG_QUEUE_MAX = _tg_queue.maxsize
_tg_thread = None
_tg_lock = _threading.Lock()
TG_FLUSH_EXIT_S = 60
TG_TERM_S = 5          # a cloud SIGTERM (systemd stop, restart_reconciler): what the queue gets before we go
TG_MAX_AGE_S = 30 * 60


def _tg_deliver(msg):
    try:
        _raw_send(msg)
    except Exception as e:
        logging.warning(f"[reconciler] notification dropped ({e}): {str(msg)[:200]}")


def _tg_worker():
    while True:
        at, msg = _tg_queue.get()
        try:
            if time.monotonic() - at > TG_MAX_AGE_S:
                logging.warning(f"[reconciler] notification dropped (queued {int((time.monotonic() - at) // 60)} min ago, "
                                f"Telegram unreachable meanwhile): {str(msg)[:200]}")
            else:
                _tg_deliver(msg)
        finally:
            _tg_queue.task_done()


def send_telegram(msg):
    """Never raises, never waits on Telegram. A rejected send (429, "chat not found") inside the main
    loop's error handler would otherwise escape the loop and exit the process;
    inside _halt it would replace the error being classified. HALT, order
    errors and outage events reach the platform through the report payload
    and events.jsonl, not through this. Inline rather than lib.notify.safe:
    a workspace update can leave lib/notify.py older than this file."""
    global _tg_thread
    if _raw_send is None:
        logging.warning(f"[notify-unavailable] {msg}")
        return
    try:
        with _tg_lock:  # one worker, or two threads' first calls could start two and reorder
            if _tg_thread is None or not _tg_thread.is_alive():
                _tg_thread = _threading.Thread(target=_tg_worker, name="telegram", daemon=True)
                _tg_thread.start()
    except Exception as e:  # no thread to be had: send here, the old way
        logging.warning(f"[reconciler] notification thread unavailable ({e}) — sending inline")
        _tg_deliver(msg)
        return
    try:
        _tg_queue.put_nowait((time.monotonic(), msg))
    except _queue.Full:
        logging.warning(f"[reconciler] notification dropped ({TG_QUEUE_MAX} already waiting on Telegram): {str(msg)[:200]}")


def _tg_flush(deadline=None):
    """Wait for the queued notifications, up to `deadline` (monotonic; default TG_FLUSH_EXIT_S from
    now), touching the progress stamp meanwhile. → how many are still unsent (logged as dropped)."""
    q = _tg_queue
    deadline = time.monotonic() + TG_FLUSH_EXIT_S if deadline is None else deadline
    while q.unfinished_tasks and time.monotonic() < deadline and _tg_thread is not None and _tg_thread.is_alive():
        _progress()
        time.sleep(0.1)
    left = q.unfinished_tasks
    if left:
        logging.warning(f"[reconciler] {left} notification(s) dropped: still unsent when the reconciler stopped")
    return left


def _on_term(signum, frame):
    """The cloud's stop (systemd, restart_reconciler) is a plain SIGTERM: before, it ended the process at
    once; now the queue gets TG_TERM_S, then the same exit status. Only installed when nobody else
    handles SIGTERM — on the desktop runtime/local_daemon's handler owns it (and flushes itself)."""
    _tg_flush(time.monotonic() + TG_TERM_S)
    os._exit(128 + signum)


import atexit as _atexit  # noqa: E402
_atexit.register(_tg_flush)


HEARTBEAT_PATH = Path(p('state/heartbeat/reconciler'))
# lib/guard.RESTART_STOP_PATH: written by the runtime when the machine rebooted
# while trading, removed by 啟動下單. While it exists this daemon runs no round,
# so it places no order, closes and stops included (Wei 2026-09-22: a reboot is
# a full stop, and a kill that did not land must not change that); lib/order_*
# refuses every order too (guard.check_restart_stop), which is what stops a
# TWAP/chase already in flight. The one thing that still runs is the startup
# sweep of this daemon's own resting orders — a cancel, never an order.
# Read every round, not once: resume removes it while this process keeps running.
RESTART_STOP_PATH = Path(guard.RESTART_STOP_PATH)
_restart_stop_logged = False
# Touched with the heartbeat every round, by this gated version only: the
# runtime's proof that the RUNNING process honours RESTART_STOP_PATH (a new
# reconciler.py on disk says nothing about an old process still running).
GATED_MARKER_PATH = Path(p('state/heartbeat/reconciler.gated'))

# One reconciler per workspace, whoever started it (systemd, tmux, NSSM, the
# desktop app, a hand run): two would each place the same diff — every order
# doubled — and the second one's startup sweep would cancel the first one's
# resting chase orders. The lock lives exactly as long as the process (the OS
# drops it on any exit, SIGKILL included), so a crash leaves nothing stale.
# DUPLICATE_EXIT tells the watchdog wrappers to retry quietly, not alert.
SINGLETON_PATH = p('state/reconciler.pid')
DUPLICATE_EXIT = 75

# A machine with several exchange accounts runs one reconciler per account (BLAVE_ACCOUNT). One
# started without it would trade every account's summed amounts on whichever key it found
# (spec multi-account-per-host v3 §3.5), so it exits before its first read with its own code: the
# watchdog wrappers say why and retry slowly. ACCOUNT_MISSING_PATH says so while it lasts
# ({reason: "unset", accounts}); runtime/portfolio_reporter turns it into one accounts_runtime_missing event.
ACCOUNT_MISSING_EXIT = 78
ACCOUNT_MISSING_PATH = 'state/accounts_runtime_missing'


def _missing_marker_is_ours():
    """The marker is a reconciler's (reason `unset`; `{at}` from before the reason). The watchdog's
    (`runtime`: no handshake; `venue`: an account a hand edit of .env added gets no reconciler — an
    unreadable one is taken as the watchdog's) is the watchdog's to clear: an account's reconciler
    restarting meanwhile must not end its notice (the reporter would send it again)."""
    try:
        doc = load_json(ACCOUNT_MISSING_PATH)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    return isinstance(doc, dict) and doc.get('reason') in (None, 'unset')


def _account_missing():
    """True = this reconciler must not start: several accounts here and BLAVE_ACCOUNT not set."""
    try:
        from lib import accounts
    except ImportError:  # half-updated workspace: an old lib has one account per machine
        return False
    multi = accounts.multi_account()
    if accounts.current() or not multi:
        if not multi or _missing_marker_is_ours():
            try:
                os.remove(ACCOUNT_MISSING_PATH)
            except OSError:
                pass
        return False
    logging.error("[reconciler] this machine has several exchange accounts and this reconciler "
                  "was started for none (BLAVE_ACCOUNT) — exiting before any read or order")
    try:
        os.makedirs(os.path.dirname(ACCOUNT_MISSING_PATH), exist_ok=True)
        try:
            ids = sorted(a for a, r in accounts.accounts().items() if r.get('bound'))
        except Exception:
            ids = []
        tmp = f"{ACCOUNT_MISSING_PATH}.{os.getpid()}.tmp"   # whole or not at all: the reporter reads it any time
        try:
            with open(tmp, 'w') as f:
                json.dump({'at': time.time(), 'reason': 'unset', 'accounts': ids}, f)
            atomic_replace(tmp, ACCOUNT_MISSING_PATH)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    except OSError as e:
        logging.warning(f"[reconciler] {ACCOUNT_MISSING_PATH} not written: {e}")
    return True


def _accounts_appeared():
    """Every round, before it reads or orders: a reconciler started for no account (a machine with one)
    while the machine has since got a second account (spec §3.5: it would trade every account's summed
    amounts with the original account's key, and the added account would have no reconciler). True =
    exit ACCOUNT_MISSING_EXIT now; the watchdog's one-account loop then starts one reconciler per account.
    No marker: this is an account just added, not a runtime that cannot run accounts (the start check)."""
    try:
        from lib import accounts
    except ImportError:
        return False
    if accounts.current() or not accounts.multi_account():
        return False
    logging.warning("[reconciler] a second exchange account was added — exiting so the watchdog starts "
                    "one reconciler per account")
    return True


# Present exactly while reconcile() runs — the synchronous order legs live
# inside that call and leave no in-flight marker (only TWAP/chase do). Read by
# manager/update_workspace.py trading_busy() so a workspace update never
# restarts this process between a leg and its fill. Cleared at startup too: a
# process that died mid-round would otherwise leave a marker nobody removes.
ROUND_MARKER_PATH = Path(p('state/execution/round'))


# A poll sleep that returns far later than asked = this computer was asleep (a closed laptop on the
# desktop app). 群益's COM session is not trusted across that: drop it so the next order logs in
# again instead of sending through a dead connection every round. Desktop app only: a cloud box does
# not sleep, and a wall-clock step there (time sync) must not send it down an in-process re-login
# nobody has run on a cloud machine. Only an already-loaded order lib: never import SKCOM on a
# machine that has not traded 群益.
WAKE_GAP_S = 60


def _poll_sleep():
    global _poll_gap
    t0 = time.time()
    time.sleep(POLL_INTERVAL)
    t1 = time.time()
    if t1 - t0 <= POLL_INTERVAL + WAKE_GAP_S:
        return False
    if os.environ.get("BLAVE_AGENT_LOCAL") == "1":
        _poll_gap = (t0, t1)  # _wake_check picks it up at the top of the next round
    oc = sys.modules.get("lib.order_capital")
    if oc is not None and os.environ.get("BLAVE_AGENT_LOCAL") == "1":
        oc.reset_session()
        logging.info("[reconciler] woke from sleep — 群益 session dropped, the next order logs in again")
    return True


# 群益 answered 9997 (five failed logins — the manual says restart the API): no login in this
# process can succeed again, stops included. Desktop app only: leave at the top of the loop —
# between rounds, so no order leg is in flight — and the daemon's supervisor starts a fresh
# reconciler RESTART_DELAY_S later with the same credentials line. Its first login still waits
# out the backoff order_capital persisted, so a 9997 that survives the restart is not a login storm.
CAPITAL_RESTART_EXIT = 76


def _capital_restart_due():
    oc = sys.modules.get("lib.order_capital")
    fn = getattr(oc, "restart_needed", None)
    return os.environ.get("BLAVE_AGENT_LOCAL") == "1" and callable(fn) and fn() is True


def _round_marker(on):
    try:
        if on:
            ROUND_MARKER_PATH.parent.mkdir(parents=True, exist_ok=True)
            ROUND_MARKER_PATH.write_text(str(os.getpid()))
        else:
            ROUND_MARKER_PATH.unlink()
    except FileNotFoundError:
        pass
    except OSError as e:  # the marker must never cost a round
        logging.warning(f"[reconciler] round marker {'write' if on else 'remove'} failed: {e}")


# Written by manager/update_workspace.py before it copies files and removed
# when its restart is done or given up. Its busy check reads the round marker
# above; a round that began between that check and the systemctl call would be
# cut mid-leg, so while the hold exists no round is started. A hold older than
# UPDATE_HOLD_STALE_S is a script that died without cleaning up: ignored and
# removed, never a permanent stop.
UPDATE_HOLD_PATH = Path(p('state/execution/hold'))
UPDATE_HOLD_STALE_S = 900  # the script waits --wait-busy 600 at most, plus the copy
_hold_logged = False


def _pid_gone(pid):
    """True only when `pid` is known to have exited (manager/wait_for_bar._pid_alive's probe,
    inverted): any doubt keeps the hold and leaves the age limit in charge."""
    if os.name == "nt":
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not h:
            return ctypes.get_last_error() == 87  # ERROR_INVALID_PARAMETER: no such pid
        try:
            return k.WaitForSingleObject(h, 0) == 0  # WAIT_OBJECT_0 = exited
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def _update_hold():
    """True while a live hold is on disk: state/execution/hold (the workspace update, the
    desktop respawn) or any state/execution/hold.<who> (hold.amounts = the 下單設定 save).
    Each writer removes only its own file. A hold whose writer's pid (first word of the
    file) is gone is removed at once — a writer killed mid-hold must not stop every round,
    closes included, for the whole age limit; one older than UPDATE_HOLD_STALE_S is removed
    whatever it says."""
    global _hold_logged
    live = False
    for path in sorted(UPDATE_HOLD_PATH.parent.glob(UPDATE_HOLD_PATH.name + "*")):
        if path.name != UPDATE_HOLD_PATH.name and not path.name.startswith(UPDATE_HOLD_PATH.name + "."):
            continue
        if path.name.endswith(".tmp"):
            continue
        try:
            age = time.time() - path.stat().st_mtime
            words = read_retry(path.read_text, encoding="utf-8", errors="replace").split()
        except OSError:
            continue
        pid = int(words[0]) if words and words[0].isdigit() else None
        if age > UPDATE_HOLD_STALE_S or (pid is not None and pid != os.getpid() and _pid_gone(pid)):
            logging.warning(f"[reconciler] {path.name}: its writer is gone or it is {age:.0f}s old "
                            f"— removing it")
            try:
                path.unlink()
            except OSError:
                pass
            continue
        live = True
    if not live:
        if _hold_logged:
            logging.info("[reconciler] hold released — resuming reconciliation")
            _hold_logged = False
        return False
    if not _hold_logged:
        logging.info("[reconciler] a hold is on (workspace update / settings save) — no round until it is released")
        _hold_logged = True
    return True


def _hold_singleton():
    """The fd holding the lock (keep it open), or None: another one runs."""
    os.makedirs(os.path.dirname(SINGLETON_PATH), exist_ok=True)
    fd = os.open(SINGLETON_PATH, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            import fcntl
        except ImportError:
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    try:
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode())
    except OSError:
        pass  # the pid is for humans; the lock is what counts
    return fd


# ── Hang watch: progress stamp + the startup half (desktop 0.1.58) ───────────────────────────────
# The runtime watch (runtime/hang_watch.py, from local_daemon's tick and the cloud command_listener)
# kills a reconciler whose stamp has not moved for its threshold and leaves the respawn to the
# supervisor. Content written once at startup = this process's pid = its proof that it is a version
# that marks every order leg (lib/portfolio's "<symbol>#market") — an older one is never killed.
# Touched at the top of every loop, around the startup sweep/reap, around every order leg, every
# position read and every venue-minimum lookup. Not the heartbeat: GATED_MARKER must stay in step
# with that one.
PROGRESS_PATH = Path(p('state/heartbeat/reconciler_progress'))
HANG_KILL_PATH = Path(p('state/execution/hang_kill.json'))  # = runtime/hang_watch.RECORD
HANG_RECORD_FRESH_S = 900
_progress_on = False
_progress_err_logged = False


def _progress_capable():
    """lib/execute and lib/portfolio are both 0.1.58+: a workspace can be half updated."""
    try:
        import inspect
        from lib import execute as ex, portfolio as pf
        if not all(callable(getattr(ex, n, None)) for n in ('sync_leg_active', 'stopping', 'request_stop')):
            return False
        if not callable(getattr(pf, 'set_wake_hold', None)):
            return False
        return 'cause' in inspect.signature(ex.reap_dead_inflight).parameters
    except Exception:
        return False


def _progress_init():
    global _progress_on
    _progress_on = False
    if not _progress_capable():
        logging.info("[reconciler] lib older than the hang watch — no progress stamp")
        return
    try:
        PROGRESS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PROGRESS_PATH.with_name(PROGRESS_PATH.name + '.tmp')
        # ppid: on the Windows desktop the daemon's child is the venv launcher, this process its child
        # at: when this process started watching itself — the Windows desktop checks it against the
        # process's creation time before it kills that pid (runtime/local_daemon._win_is_our_reconciler)
        tmp.write_text(json.dumps({"pid": os.getpid(), "ppid": os.getppid(), "at": time.time(), "v": 1}))
        atomic_replace(str(tmp), str(PROGRESS_PATH))
        _progress_on = True
    except OSError as e:
        logging.warning(f"[reconciler] progress stamp not written ({e}) — not watched for hangs")


def _progress():
    global _progress_err_logged
    if not _progress_on:
        return
    try:
        os.utime(PROGRESS_PATH)
        _progress_err_logged = False
    except OSError as e:
        if not _progress_err_logged:
            _progress_err_logged = True
            logging.warning(f"[reconciler] progress stamp touch failed: {e}")


def _reap(cause):
    """reap_dead_inflight, with the cause only when this lib takes it (signature, not a TypeError
    retry: a TypeError from inside reap would run its HALT and event twice)."""
    import inspect
    from lib.execute import reap_dead_inflight
    try:
        takes = 'cause' in inspect.signature(reap_dead_inflight).parameters
    except (TypeError, ValueError):
        takes = False
    return reap_dead_inflight(cause=cause) if cause and takes else reap_dead_inflight()


def _startup_reap(now=None):
    """The startup reap plus the one notice for a hang kill (spec §2.4); the type sent, or None.
    Markers on disk now + self_ledger on = the reap HALTs and sends execution_interrupted (cause
    hang when the kill record is this one's), so nothing else is sent. Otherwise a fresh record
    gets reconciler_hang_halted (the watch tripped HALT, third hang) or reconciler_hang_restarted.
    The record is removed whatever its age: one left by a failed respawn goes at the next good start."""
    now = time.time() if now is None else now
    try:
        rec = load_json(str(HANG_KILL_PATH))
        rec = rec if isinstance(rec, dict) else {}
    except (OSError, ValueError):
        rec = None
    at = (rec or {}).get('at')
    hang = (rec is not None and rec.get('pid') != os.getpid() and isinstance(at, (int, float))
            and 0 <= now - at <= HANG_RECORD_FRESH_S)
    if rec is not None and not hang:
        logging.info(f"[reconciler] old hang record ({rec}) — removed, nothing sent")
    had, own = [], True
    try:
        from lib.execute import list_inflight, _own_only
        had = list_inflight()
        try:
            own = _own_only()
        except Exception:
            own = True  # reap's own rule: can't read config — assume the risky mode
    except Exception as e:
        logging.warning(f"[reconciler] in-flight markers unreadable before the reap: {e}")
    try:
        _reap('hang' if hang else None)
    except Exception as e:
        logging.warning(f"[reconciler] dead-inflight reap skipped: {e}")
    sent = None
    if hang and not (had and own):
        if rec.get('halt') is True:
            sent = 'reconciler_hang_halted'
            events.emit("reconciler_hang_halted")
        else:
            sent = 'reconciler_hang_restarted'
            events.emit("reconciler_hang_restarted")
        logging.warning(f"[reconciler] previous process (pid {rec.get('pid')}) was killed hung — {sent}")
    if rec is not None:
        try:
            HANG_KILL_PATH.unlink()
        except FileNotFoundError:
            pass
        except OSError as e:
            logging.warning(f"[reconciler] hang record not removed: {e}")
    return sent


# ── Woke from sleep (desktop only, Wei 11-17 甲) ───────────────────────────────────────────────
# A gap is either a poll sleep that came back late (_poll_sleep) or, for a sleep inside a round,
# wall clock running ahead of the monotonic clock between two loop tops (macOS and Linux do not
# count suspend in it). After one: entries and adds of a strategy that has not recomputed since
# wait up to WAKE_HOLD_MAX_S (lib/portfolio.set_wake_hold); reduces and closes go at once. A long
# gap on a machine with real money at stake is told once (machine_woke).
WAKE_HOLD_MAX_S = 180
WAKE_NOTIFY_MIN_S = 1800
WAKE_PATH = Path(p('state/execution/wake.json'))
_poll_gap = None
_loop_clock = None
_wake_until = None


def _wake_check(wall=None, mono=None):
    """At the top of each loop: (from, to) of a sleep since the last top, else None."""
    global _poll_gap, _loop_clock
    wall = time.time() if wall is None else wall
    mono = time.monotonic() if mono is None else mono
    prev, _loop_clock = _loop_clock, (wall, mono)
    gap, _poll_gap = _poll_gap, None
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        return None
    if prev is not None and (wall - prev[0]) - (mono - prev[1]) > WAKE_GAP_S:
        gap = (prev[0], wall)
    return gap


def _write_wake(doc):
    try:
        WAKE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = WAKE_PATH.with_name(WAKE_PATH.name + '.tmp')
        tmp.write_text(json.dumps(doc))
        atomic_replace(str(tmp), str(WAKE_PATH))
    except OSError as e:
        logging.warning(f"[reconciler] {WAKE_PATH} not written: {e}")


def _funded(cfg):
    """{strategy: venue} with an amount on it."""
    amounts, exchanges = strategy_amounts(cfg), cfg.get('exchanges') or {}
    out = {}
    for name, amt in amounts.items():
        try:
            if float(amt) != 0 and isinstance(exchanges, dict) and exchanges.get(name):
                out[name] = str(exchanges[name]).lower()
        except (TypeError, ValueError):
            continue
    return out


def _real_money_at_stake(cfg):
    if any(v != 'paper' for v in _funded(cfg).values()):
        return True
    try:
        snap = load_json(LAST_RECONCILE_PATH)
    except (OSError, ValueError):
        return False
    target = (snap.get('target') or {}) if isinstance(snap, dict) else {}
    real_bound = any(v.lower() != 'paper' for v in _env_venue_ids())
    for key, row in ((snap.get('actual') or {}) if isinstance(snap, dict) else {}).items():
        if not isinstance(row, dict) or not float(row.get('size') or 0):
            continue
        venue = (target.get(key) or {}).get('exchange') if isinstance(target.get(key), dict) else None
        if (venue and str(venue).lower() != 'paper') or (not venue and real_bound):
            return True
    return False


def _on_wake(frm, to):
    """A sleep from `frm` to `to` (wall clock): hold entries, tell once."""
    global _wake_until
    _write_wake({"from": int(frm), "to": int(to)})
    pf = sys.modules.get('lib.portfolio')
    if not callable(getattr(pf, 'set_wake_hold', None)):
        return  # an older lib: trade at once, as before 0.1.58
    pf.set_wake_hold(to, to + WAKE_HOLD_MAX_S)
    _wake_until = to + WAKE_HOLD_MAX_S
    logging.info(f"[reconciler] woke after {int(to - frm)}s — entries of strategies not recomputed since "
                 f"wait up to {WAKE_HOLD_MAX_S}s")
    if to - frm < WAKE_NOTIFY_MIN_S:
        return
    if guard.halted() or RESTART_STOP_PATH.exists() or not _venue_bound():
        # paused, stopped after a reboot or nothing bound: no order is going out, so "trading
        # resumed" would contradict the page (audit 0.1.57 S3)
        logging.info("[reconciler] woke while not trading — no wake notice")
        return
    try:
        cfg = load_portfolio_config()
        if not _real_money_at_stake(cfg):
            return
        held = any(not pf._recomputed_since_one(n, to, cfg) for n in _funded(cfg))
    except Exception as e:
        logging.warning(f"[reconciler] wake notice skipped: {e}")
        return
    events.emit("machine_woke", minutes=int((to - frm) // 60), held=held)


def _resize_protection():
    """After a completed round: stops that close a fixed quantity follow a leg's new size
    (lib.venue_wiring.resize_protection). Its failures stay out of the round's: _stops_passed."""
    global _stops_passed
    _stops_passed = True
    try:
        if _hand_wired_routed():
            return
        from lib import venue_wiring
        fn = getattr(venue_wiring, "resize_protection", None)   # half-updated workspace
        if fn:
            venue_wiring.ROUND_AT, venue_wiring.FOLLOW_FAILED = _round_at, False
            fn(on_each=_progress)
            _stops_passed = not venue_wiring.FOLLOW_FAILED
    except Exception as e:
        _stops_passed = False
        logging.warning(f"[reconciler] stop re-size pass skipped: {e}")
    finally:
        _progress()


def _tell_missing_stops():
    """Every poll, pauses included: a stop-loss gone from the venue is told in time though no round runs."""
    try:
        if not _venue_bound() or _hand_wired_routed():
            return
        from lib import venue_wiring
        fn = getattr(venue_wiring, "tell_missing_stops", None)   # half-updated workspace
        if fn:
            fn()
    except Exception as e:
        logging.warning(f"[reconciler] gone stops not checked: {e}")


_settings_stale = False   # the last look at portfolio_config.json: unreadable for so long that closes only, or nothing, may go
_settings_say = None      # the kind of the account's row for it


def _settings_watch():
    """After every look at portfolio_config.json (_active_state_mtimes), one that raised too. While it has not been readable for
    120 s (lib.portfolio.config_state): the entries still running stop, and the account's row says what goes. Returns (is the file
    why nothing could be read, is a round due now)."""
    global _settings_stale, _settings_say
    pf = sys.modules.get('lib.portfolio')
    if not callable(getattr(pf, 'config_state', None)):   # half-updated workspace
        return False, False
    state = pf.config_state()
    if state == 'waiting':
        return True, False
    stale, (used, sends) = state != 'ok', pf.config_round()
    # to closes only, or back; or it broke and was mended inside one round, which opened nothing
    due = stale != _settings_stale or not stale and used
    _settings_stale = stale
    try:
        if not stale:
            _settings_say = None
            pf.tell_config_unread()
        else:
            from lib import execute
            stop = getattr(execute, 'stop_entries', None)
            if stop:
                stop(lambda *run: True)
            everything = pf.KIND_CONFIG_UNREAD_ALL
            if state == 'none':
                _settings_say = everything
                pf.tell_config_unread(everything, not (guard.halted() or guard.account_held(pf.book_venue())))
            elif sends != 'paused':
                if sends is not None or _settings_say != everything:   # a round that read no account sent nothing either: that stands
                    _settings_say = {'closes': pf.KIND_CONFIG_UNREAD, 'nothing': everything}.get(sends)
                pf.tell_config_unread(_settings_say, not guard.halted())
    except Exception as e:
        logging.warning(f"[reconciler] what the unreadable settings hold back was not told ({type(e).__name__}: {e})")
    return stale, due


def _wake_expired(now=None):
    """True once, when the wake window ends: the hold goes and a round is due."""
    global _wake_until
    if _wake_until is None or (time.time() if now is None else now) < _wake_until:
        return False
    _wake_until = None
    pf = sys.modules.get('lib.portfolio')
    if callable(getattr(pf, 'clear_wake_hold', None)):
        pf.clear_wake_hold()
    return True


if __name__ == '__main__':
    _TEST_HANG_S = _test_hang_from_env(os.environ)   # read before the turn variables go below
    _test_hang_raw = os.environ.pop(TEST_HANG_ENV, None)   # no child of this process inherits it
    # resident, never part of an agent turn (a tmux / nohup start from inside one hands these over):
    # lib/guard must not hold the turn order lock for this process's whole life
    os.environ.pop("BLAVE_TURN_INTERRUPT_FILE", None)
    os.environ.pop("BLAVE_TURN_PID", None)
    if _account_missing():
        sys.exit(ACCOUNT_MISSING_EXIT)
    _singleton_fd = _hold_singleton()
    if _singleton_fd is None:
        logging.warning(f"[reconciler] another reconciler holds {SINGLETON_PATH} — "
                        f"exiting without a round")
        sys.exit(DUPLICATE_EXIT)
    logging.info(f"Reconciler started (poll={POLL_INTERVAL}s, "
                 f"threshold=max({THRESHOLD}, per-symbol venue minimum))")
    if _TEST_HANG_S is not None:
        logging.warning(f"[reconciler] !!! TEST SWITCH {TEST_HANG_ENV} ON: every order leg parks "
                        f"{_test_hang_label()} after its inflight marker, before the send — "
                        f"test machines on a paper account only !!!")
    elif _test_hang_raw is not None:
        logging.warning(f"[reconciler] {TEST_HANG_ENV}={_test_hang_raw!r} ignored "
                        f"(started from inside an agent turn, or not a positive number / 'forever')")
    _progress_init()
    import signal as _signal
    if _signal.getsignal(_signal.SIGTERM) in (_signal.SIG_DFL, None):
        _signal.signal(_signal.SIGTERM, _on_term)

    # A crash mid-chase strands a resting limit order on the venue (market/TWAP
    # slices die clean — only chase posts resting orders). Sweep our own
    # fingerprinted orders once at startup; best-effort, never blocks the loop.
    _progress()
    try:
        from lib.venue_wiring import sweep_orphan_orders
        import inspect as _inspect
        # every cancel moves the stamp: with a slow venue, 15 s × N orphans passed HANG_STALL_S (D-M2)
        _swept = (sweep_orphan_orders(on_each=_progress)
                  if 'on_each' in _inspect.signature(sweep_orphan_orders).parameters else sweep_orphan_orders())
        if _swept:
            logging.info(f"[reconciler] cancelled {_swept} resting order(s) left by a previous run")
    except Exception as _e:
        logging.warning(f"[reconciler] orphan sweep skipped: {_e}")

    # A previous process that died mid-TWAP/chase/custom may have filled at the
    # exchange without logging — under self_ledger that understates the book
    # and the next round would re-buy it. reap_dead_inflight() trips HALT and
    # notifies instead of trading on a book known to be missing fills
    # (audit P1 #1). Best-effort like the sweep above. A hang kill's one notice goes from here.
    _progress()
    _startup_reap()
    _progress()

    try:  # resident: an unmeasured clock may ask the api once before a TW futures gate acts on it
        from lib import tw_clock as _twc
        _twc.probe_enabled = os.environ.get("BLAVE_CLOCK_PROBE") != "0"   # tests/_run_all.py: 0
    except ImportError:
        pass

    from lib import portfolio as _pf
    if hasattr(_pf, 'keep_last_config'):   # half-updated workspace
        _pf.keep_last_config()
    _round_marker(False)
    last_mtimes = {}
    last_reconcile_at = 0.0
    force_next = False  # 下單後強制再對帳一輪:把成交後的實際部位寫進快照,
                        # 不然「實際/差額」會停在下單前的狀態直到下次訊號變動

    while True:
        if _capital_restart_due():
            logging.warning("[reconciler] 群益 refused further logins in this process (9997) — "
                            "exiting for a fresh reconciler")
            sys.exit(CAPITAL_RESTART_EXIT)
        if _accounts_appeared():
            sys.exit(ACCOUNT_MISSING_EXIT)
        # heartbeat for manager/healthcheck.py — a stale file means this daemon died.
        # Touched BEFORE the idle gate below on purpose: an idling daemon is alive
        # and healthy, and must not look dead to the healthcheck.
        HEARTBEAT_PATH.parent.mkdir(parents=True, exist_ok=True)
        HEARTBEAT_PATH.touch()
        GATED_MARKER_PATH.touch()
        _progress()
        _gap = _wake_check()
        if _gap:
            _on_wake(*_gap)
        if _wake_expired():
            force_next = True  # strategies still not recomputed trade their last target now

        if _update_hold():
            _poll_sleep()
            continue

        _tell_missing_stops()
        if RESTART_STOP_PATH.exists():
            if not _restart_stop_logged:
                logging.info("[reconciler] machine restarted — no orders of any kind "
                             "(closes included) until the user presses 啟動下單")
                _restart_stop_logged = True
            _poll_sleep()
            continue
        if _restart_stop_logged:
            logging.info("[reconciler] 啟動下單 pressed — resuming reconciliation")
            _restart_stop_logged = False
            force_next = True  # the rounds skipped while gated are due now

        # 沒綁交易所就整輪跳過 —— 見 _venue_bound。轉態時各記一行,不刷 log。
        if not _venue_bound():
            # an unbind mid-outage must not carry its clock into the next bind
            _reset_outage()
            if not _idle_logged:
                logging.info("[reconciler] no venue bound — idling (no positions "
                             "read, no orders, no notifications) until one is bound")
                _idle_logged = True
            _poll_sleep()
            continue
        if _idle_logged:
            logging.info("[reconciler] venue bound again — resuming reconciliation")
            _idle_logged = False

        try:
            # Inside the try: this json-loads portfolio_config.json, which the
            # web command listener rewrites — a mid-write read must be a skipped
            # round, not a daemon crash-loop.
            current_mtimes = _active_state_mtimes()
        except Exception as e:
            unread, _due = _settings_watch()
            force_next = force_next or _due
            if not unread:   # lib.portfolio logs that one, once
                logging.error(f"[reconciler] state scan failed: {e}")
            _poll_sleep()
            continue
        if _settings_watch()[1]:
            force_next = True
        _sync_halt_flag(current_mtimes.get('__halt__', 0) or current_mtimes.get('__halt_account__', 0))
        changed = [k for k in current_mtimes if current_mtimes[k] != last_mtimes.get(k)]
        heartbeat_due = time.time() - last_reconcile_at > RECONCILE_EVERY_S
        wake_due = _entry_wake_at is not None and time.time() >= _entry_wake_at
        if wake_due:
            _entry_wake_at = None  # an entry held for the session: its round at the open, not up to a heartbeat later

        if changed or force_next or heartbeat_due or wake_due:
            logging.info(f"State changed: {changed} — running reconciliation")
            _round_marker(True)
            _next_round()
            round_at, round_done = time.time(), False
            try:
                orders = reconcile(
                    get_positions_fn=_get_positions_guarded,
                    place_order_fn=place_order,
                    threshold=_symbol_threshold,
                    send_telegram_fn=send_telegram,
                )
                _start_waits_over()
                if not orders:
                    logging.info("Converged — nothing filled this round")
                # reconcile() returns only orders that actually FILLED ≥1 leg —
                # so a persistent failure does not become a 5-second retry
                # storm; failures wait for the next state change / heartbeat.
                force_next = bool(orders)
                last_mtimes = current_mtimes
                last_reconcile_at = time.time()
                _resize_protection()
                round_done = _stops_passed
            except ReadSkipped as e:
                if isinstance(e.original, CapitalCacheLagError):
                    # Read-Your-Writes guard, not a real failure (see class
                    # docstring) — deliberately do NOT advance last_mtimes /
                    # last_reconcile_at, so whatever triggered this round
                    # (changed state, or force_next from the order that caused
                    # the lag) fires again next poll tick instead of being
                    # silently deferred up to RECONCILE_EVERY_S. No Telegram —
                    # this is an expected, self-resolving (≤60s) condition, not
                    # something to page the user for.
                    logging.info(f"[reconciler] round skipped: {e.original}")
                else:
                    # Exchange busy/down, or an account-guard hold. No Telegram:
                    # the 30-min exchange_unreachable event / the HALT message
                    # are the user's signal. Back to heartbeat cadence —
                    # force_next too, or a transient right after a fill would
                    # retry every poll tick.
                    logging.info(f"[reconciler] round skipped: {e}")
                    force_next = False
                    last_mtimes = current_mtimes
                    last_reconcile_at = time.time()
            except Exception as e:
                logging.error(f"[reconciler] ERROR: {e}")
                # 節奏(_round_error_due):失敗會一直失敗到有人處理,每 5 分鐘一則只是洗版。訊息寫成
                # 用戶看得懂的後果 + 原始錯誤(原本只丟 raw exception,用戶收到的是
                # "no officially-supported venue bound (keys + lib/account_*.py ...)"
                # 這種工程師黑話)。讀不到帳戶那種由 exchange_unreachable 講;這則留給沒有平台事件的
                # (設定檔壞了、程式錯):它是唯一的通知
                if not _outage_has_it(round_at) and _round_error_due():
                    send_telegram("⚠️ 自動下單這一輪沒跑完，部位維持原狀，系統會繼續重試。"
                                  f"\n\n原因：{_short_error(e)}")
                # A persistent failure (dead key, network) must retreat to the
                # heartbeat cadence, not retry+Telegram every poll tick. BOTH
                # lines are needed: last_reconcile_at throttles the heartbeat
                # branch, and last_mtimes must also advance or the `changed`
                # branch keeps firing — auto-halt's own trip writes state/HALT,
                # whose fresh mtime would otherwise re-trigger a failing round
                # (and a Telegram error) every 5 seconds, forever. A REAL new
                # state change still produces a newer mtime and fires at once.
                last_mtimes = current_mtimes
                last_reconcile_at = time.time()
            finally:
                _round_marker(False)
                _after_settlement(round_done)

        _poll_sleep()
