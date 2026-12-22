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

import hashlib, importlib, json, logging, re, time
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
ERROR_NOTIFY_COOLDOWN_S = 3600  # 對帳失敗通知最多每小時一則。計時是 per-process、
                               # 不分錯誤種類(一小時內換一種失敗也一樣被壓下,
                               # log 與 workspace 的 order_errors 照記):失敗會
                               # 持續到有人處理為止,每 5 分鐘一則只是洗到不看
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
    over half of one. Dust under the flat THRESHOLD is left alone either way.
    Spot and a failed lookup stay on the flat THRESHOLD.

    The whole-position close gate itself (`.close`, _close_gate) is THRESHOLD
    less half a lot while a lot is under 2×THRESHOLD, else THRESHOLD. An entry
    rounds half-up to whole lots, so the smallest position the bot opens from a
    THRESHOLD-sized gap is about THRESHOLD − ½ lot: one Gate.io / OKX BTC
    contract (0.0001 BTC ≈ $8.4) out of a $10 gap. Gated at the flat
    THRESHOLD, that position — the bot's own — could never be closed. The gate
    compares the book's cost to a lot at today's mark, so the band runs to two
    lots' worth, not one: the same contract still closes after the mark rose
    past $10 a lot. Dust under the line (a fine-grained instrument, where the
    line is ~THRESHOLD) is left alone as before.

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
    try:
        from lib.ctpro_route import settled_since_back
    except ImportError:   # half-updated workspace: an older lib/ctpro_route.py, or none
        return
    if not settled_since_back(venue_traits.CAPITAL, query_started_at):
        raise CapitalCacheLagError("群益部位快取是改回 Blave 直接送單之前讀的—— 本輪跳過,等下一輪快取更新")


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


def _ctpro_routed(venue):
    try:
        from lib import ctpro_route
    except ImportError:  # half-updated workspace: no CTPro path, and the order lib cannot refuse either
        return False
    return ctpro_route.routed(venue)


def _ctpro_book(venue):
    """The CTPro book side runs for this process's account of `venue` (lib/ctpro_route.book_on of its book key,
    lib/portfolio._book_key: B_READY, the route on for the broker and this account its owner — another account of the
    broker is not)."""
    try:
        from lib import ctpro_route
    except ImportError:  # half-updated workspace: no CTPro path
        return False
    book_on = getattr(ctpro_route, 'book_on', None)
    try:
        return bool(book_on and book_on(_ctpro_acct(venue)))
    except Exception as e:
        unreadable = getattr(sys.modules.get('lib.accounts'), 'AccountsUnreadable', None)
        if unreadable and isinstance(e, unreadable):
            # who owns the broker is unknown this round (code-auditor int025 P3-2): the read is skipped like a lagging
            # snapshot — no outage clock, no account-guard re-arm, retried next poll — never read month-filtered
            raise CTProOwnerUnknown(str(e)) from None
        raise


def _ctpro_acct(venue):
    """This process's book key for `venue` (lib/portfolio._book_key): the exchange account id in an account's process."""
    from lib import portfolio as pf
    return pf._book_key(venue)


def _ctpro_polls_here(ctpro_route, venue):
    """lib/ctpro_route.polls_here: one reconciler watches CTPro on a machine with several accounts (a half-updated
    lib without it has one account per machine)."""
    polls = getattr(ctpro_route, 'polls_here', None)
    if polls is None:
        return True
    try:
        here = polls(venue)
    except Exception as e:
        unreadable = getattr(sys.modules.get('lib.accounts'), 'AccountsUnreadable', None)
        if not (unreadable and isinstance(e, unreadable)):
            raise
        # who owns the broker is unknown (accounts.json unreadable): no poll this time, said once until it reads again
        if not _CTPRO_OWNER_UNKNOWN[0]:
            _CTPRO_OWNER_UNKNOWN[0] = True
            logging.error(f"[reconciler] CTPro polls wait: {e}")
        return False
    _CTPRO_OWNER_UNKNOWN[0] = False
    return here


_CTPRO_OWNER_UNKNOWN = [False]


def _ctpro_tamper_round():
    """Every round on a machine routed to CTPro: a signal file changed outside Blave is put back
    and HALTs (lib/ctpro_route.check_tamper; spec §5.7 ③) before this round reads or writes."""
    try:
        venue = _hand_wired_routed()
        if not venue or not _ctpro_routed(venue):
            return
        from lib import ctpro_route
        if not _ctpro_polls_here(ctpro_route, venue):
            return
        hit = ctpro_route.check_tamper(venue)
    except Exception as e:  # never the round's reason to fail
        logging.error(f"[reconciler] CTPro signal-file check failed ({type(e).__name__}: {e})")
        return
    if hit:
        logging.error(f"[reconciler] CTPro signal file(s) {hit} changed outside Blave — put back, HALT")


# the no-route sweep is due: at this process's first poll, and again once a route was seen (it may disappear next)
_CTPRO_SWEEP = [True]


def _ctpro_tamper_poll():
    """Every 5-second poll, before the hold / restart-stop / unbound gates (a hold file stops every round
    while the heartbeat stays fresh): a changed CTPro signal file is put back when safe and HALTs;
    during the restart stop nothing is put back or moved (check_tamper's gates). The venue is the route
    file's own, not portfolio_config's (the agent can edit that one); no route file, nothing to do."""
    try:
        from lib import ctpro_route
    except ImportError:  # half-updated workspace: no CTPro path
        return
    try:
        if not os.path.exists(ctpro_route.ROUTE_PATH):
            # no route (unbound: the runtime deleted it): a CTPro switch-off row left from before ends here, so a
            # later bind does not show it (code-auditor ctpro-e-part1 A3). Once per reconciler process and once after a
            # route disappears, not every poll: a machine that never used CTPro reads nothing more (C8, S11). Every
            # account's reconciler sweeps — it only releases rows, and the account that owned the route may be gone
            if _CTPRO_SWEEP[0]:
                _CTPRO_SWEEP[0] = False
                _ctpro_end_off_rows(ctpro_route, None, False, set())
                _ctpro_short_check(ctpro_route, None, False)
                _ctpro_over_end(None, None, _CTPRO_BOOK_WHYS, ended='route_off')   # unbound: the claim's rows end too
            return
        _CTPRO_SWEEP[0] = True
        route = ctpro_route.load_route()
        venue = route.get("venue") if route else None
        if not isinstance(venue, str) or not _ctpro_polls_here(ctpro_route, venue):
            return
        hit = ctpro_route.check_tamper(venue, act=False)
    except Exception as e:  # never the loop's reason to fail
        logging.error(f"[reconciler] CTPro signal-file poll failed ({type(e).__name__}: {e})")
        return
    if hit:
        logging.error(f"[reconciler] CTPro signal file(s) {hit} changed outside Blave — HALT (put back when safe)")
    note_rolls = getattr(ctpro_route, 'note_rolls', None)   # a half-updated workspace's lib lacks it
    if note_rolls and route.get('on') is True and getattr(ctpro_route, 'B_READY', False):
        note_rolls(venue)   # CTPro's roll table, while its rows are there (a row is gone once its roll ran)
    if route.get('on') is True and getattr(ctpro_route, 'B_READY', False):
        _ctpro_reread(ctpro_route, venue)
    _ctpro_disabled_poll(ctpro_route, venue, route.get('on') is True)


_CTPRO_REREAD_AT = [0.0]
_CTPRO_RECOUNT = [None]   # the count already asked for: one ask per read of it


def _ctpro_reread(ctpro_route, venue):
    """Ask 永豐's worker for an early account read: CTPro has a fresh target to fill (lib/ctpro_route.reread_due), a read
    did not match and the two that settle it are due (recount_due), or the day's count is spent and an exit is not in the
    account (exit_read_due: a TW future has no broker-side stop, 沒跟上 must still be said)."""
    recount = getattr(ctpro_route, 'recount_due', None)   # a half-updated workspace's lib lacks it
    try:
        due_for = recount and recount(importlib.import_module(f"lib.account_{venue_of(venue)}"))
        if due_for and due_for != _CTPRO_RECOUNT[0]:
            _CTPRO_RECOUNT[0] = due_for
            ctpro_route.request_refresh(venue)
            return
    except Exception as e:  # never the loop's reason to fail; the scheduled reads go on
        logging.debug(f"[reconciler] CTPro recount read not asked ({type(e).__name__})")
    due = getattr(ctpro_route, 'reread_due', None)   # a half-updated workspace's lib lacks it
    now = time.time()
    if due is None or 0 <= now - _CTPRO_REREAD_AT[0] < ctpro_route.REREAD_EVERY_S:
        return
    try:
        acct, env = importlib.import_module(f"lib.account_{venue_of(venue)}"), _read_env()
        exit_due = getattr(ctpro_route, 'exit_read_due', None)
        for_exit = bool(exit_due and exit_due(venue, acct, env, now))
        if for_exit or due(venue, acct, env, now):
            _CTPRO_REREAD_AT[0] = now
            ctpro_route.request_refresh(venue, close=for_exit)
    except Exception as e:  # never the loop's reason to fail; the scheduled reads go on
        _CTPRO_REREAD_AT[0] = now   # said once a minute, not every poll
        logging.warning(f"[reconciler] CTPro early account read not asked ({type(e).__name__})")


def _ctpro_disabled_poll(ctpro_route, venue, on=True):
    """CTPro switched off one of Blave's strategies (lib/ctpro_route.check_disabled): its file is followed
    no more — a ctpro_lag row, P1 at once (spec §5.5; T5 measured CTPro's own notice gone on one click)."""
    check = getattr(ctpro_route, 'check_disabled', None)   # a half-updated workspace's lib lacks it
    if check is None:
        return
    try:
        new = check(venue)
    except Exception as e:  # never the loop's reason to fail
        logging.error(f"[reconciler] CTPro strategy-state check failed ({type(e).__name__}: {e})")
        return
    from lib.portfolio import _record_order_error
    for item in new:
        # note: CTPro's own reason (「連續下單」 for its anti-churn guard) — the desktop's 停用 box words by it
        # by: where Blave saw it ("log" = CTPro's guard line 「停用策略: Blave_X」, the only one its log pattern matches)
        _record_order_error(item['root'], venue, ctpro_route.disabled_words(item),
                            extra={'kind': 'ctpro_lag', 'target': item['target'], 'since': item['since'],
                                   'p1': True, 'why': 'ctpro_disabled', 'note': item.get('note') or '',
                                   'by': item.get('by') or ''})
    # back on in CTPro (check_disabled's ctpro_enabled), or Blave no longer sends this venue through CTPro (the
    # route turned off, another venue): its row is released — the desktop's alert ends, the event list says so
    try:
        off = ctpro_route.off_record() if on else {}
    except Exception as e:  # never the loop's reason to fail
        logging.error(f"[reconciler] CTPro strategy-state record unreadable ({type(e).__name__})")
        return
    poll_began = time.time()
    _ctpro_end_off_rows(ctpro_route, venue, on, set(off))
    if on:
        _ctpro_off_rows_back(ctpro_route, venue, off)
    # Wei 12-14: re-enabled with trading off, CTPro sets the group to the file's value and sends nothing, then never fills
    # the difference. Judged on the first account snapshot whose read began after the recovery (D2 review e2; code-auditor
    # R7: a worker snapshot is up to 60 s old, and one from before the recovery misses an order CTPro sent on the way back)
    _ctpro_short_check(ctpro_route, venue, on, poll_began)
    _ctpro_lag_check(ctpro_route, venue, on)


# CTPro 沒跟上 (spec §5.5): per product, the segment Blave is judging — the file's target it is about, when it first
# read behind, the open-market seconds behind so far, the last snapshot counted, which rows it already wrote.
# In this process only: a restarted reconciler starts the count again (late, never early) and finds its P2 row on disk.
_CTPRO_LAG = {}
_CTPRO_LAG_EVERY_S = 10.0     # the account read at most this often for the check (each poll is 5 s)
_CTPRO_LAG_P1_S = 600         # 10 minutes of open market behind → a P1 row (a TW future has no broker-side stop)
_CTPRO_LAG_STEP_MAX_S = 60    # one check-to-check step at most: a machine asleep in between is not "open market behind"
_CTPRO_LAG_LAST = [0.0]
_CTPRO_LAG_AWAKE = [0.0]      # those steps added up: the time this process was there to see
_CTPRO_LAG_CLOSE_S = 300      # a close's own 0 is left to the close this long (its runtime limit); after that, judged (S33)


def _ctpro_lag_rows(rows, venue):
    return [r for r in rows if isinstance(r, dict) and r.get('kind') == 'ctpro_lag' and r.get('why') == 'lag'
            and not r.get('released') and r.get('exchange') == venue]


def _ctpro_lag_check(ctpro_route, venue, on, now=None):
    """CTPro 沒跟上 (spec §5.5, review-e3 R11 必改 3): the account against what Blave last wrote into each product's file.
    A target that has been in the file a grace (GRACE_S) before the snapshot's read began, and the account still not at
    it, while the market is open: a P2 row (why "lag"); 10 minutes of open-market time with the account not at the file —
    across target changes (Wei 12-14, audit R19), started over only once the account is at the target — one P1 row. The
    account at the target on a snapshot read after the row: released. A new target ends the old target's rows (ended
    retarget) and its P2 waits its own grace; the route off ends them (route_off). Shut market: nothing counts, nothing is
    written (CTPro sends after the open). Order: a product CTPro switched off, or with a recovered_short or write_failed row
    open, is not judged here and its P2 ends (superseded; 停用 > 恢復後對不上 > 沒跟上); a 0 written by a close
    (〔關閉部位〕, 全部平倉, 解除連接) is not judged either — the close reports its own result. Only the reconciler
    that polls CTPro runs it (lib/ctpro_route.polls_here), so one process counts and writes these rows."""
    from lib.portfolio import _record_order_error, mark_rows_released
    now = time.time() if now is None else now
    try:
        rows = read_retry(load_json, 'manager/order_errors.json')
    except (OSError, ValueError):
        rows = []
    rows = rows if isinstance(rows, list) else []
    if not on:
        _CTPRO_LAG.clear()
        if any(isinstance(r, dict) and r.get('kind') == 'ctpro_lag' and r.get('why') in _CTPRO_BOOK_WHYS
               and not r.get('released') and r.get('exchange') == venue for r in rows):
            _ctpro_over_end(venue, None, _CTPRO_BOOK_WHYS, ended='route_off')
        if _ctpro_lag_rows(rows, venue):
            mark_rows_released(lambda r: {'filled': False, 'ended': 'route_off'}
                               if r.get('kind') == 'ctpro_lag' and r.get('why') == 'lag' and r.get('exchange') == venue else None)
        return
    if now - _CTPRO_LAG_LAST[0] < _CTPRO_LAG_EVERY_S:
        return
    _CTPRO_LAG_AWAKE[0] += min(now - _CTPRO_LAG_LAST[0], _CTPRO_LAG_STEP_MAX_S)
    _CTPRO_LAG_LAST[0] = now
    awake = _CTPRO_LAG_AWAKE[0]
    try:
        state = ctpro_route._load_state()
        acct = importlib.import_module(f"lib.account_{venue_of(venue)}")
        snap = acct._read_snapshot() if hasattr(acct, "_read_snapshot") else {}
        read_began = snap.get("query_started_at") if isinstance(snap, dict) else None
        if not isinstance(read_began, (int, float)):
            return   # no worker query start (an old 群益 worker): nothing judged, as the recovery check (S14)
        read_began = float(read_began)
        positions = ctpro_route.read_positions(acct, _read_env())
        nets = {root: ctpro_route.account_net(positions, root) for root in ctpro_route.ROOTS}   # V1: raises here
        shut = ctpro_route.market_shut()
    except Exception as e:  # never the loop's reason to fail
        logging.error(f"[reconciler] CTPro lag check: account read failed ({type(e).__name__}) — next poll")
        return
    is_off = _ctpro_disabled_test(ctpro_route)
    halted_now = guard.halted()
    # a manual_short row keeps 沒跟上 off its product only while its file waits under HALT to come down (R2-4): once
    # trading resumes the claim lowers it; a file that still does not come down is then judged as any target
    skip = {r.get('symbol') for r in rows if isinstance(r, dict) and not r.get('released') and r.get('exchange') == venue
            and (is_off(r) or (r.get('kind') == 'ctpro_lag'
                               and (r.get('why') in ('recovered_short', 'write_failed', 'unexplained')
                                    or (r.get('why') == 'manual_short' and r.get('state') == 'pending' and halted_now))))}
    open_rows = _ctpro_lag_rows(rows, venue)
    released, retargeted, superseded = set(), set(), set()
    user_closes = getattr(ctpro_route, 'USER_CLOSES', ('flatten', 'close_symbol'))
    for root in ctpro_route.ROOTS:
        row = state.get(root) if isinstance(state.get(root), dict) else {}
        target, at = row.get('target'), row.get('at')
        if not isinstance(target, int) or not isinstance(at, (int, float)):
            _CTPRO_LAG.pop(root, None)
            continue
        held = nets[root]
        mine = [r for r in open_rows if r.get('symbol') == root]
        if any(r.get('target') != target for r in mine):
            retargeted.add(root)   # Blave wrote another target: that segment is over, a new one starts below
        seg = _CTPRO_LAG.get(root)
        if seg is None:
            seg = _CTPRO_LAG[root] = {'target': target, 'acc': 0.0, 'tick': None, 'p2': False, 'p1': False, 'carry': False}
        elif seg['target'] != target:
            # Wei 12-14 (audit R19): a new target starts a new P2 (its own grace), but the open-market time behind carries
            # on — a strategy changing its target every few minutes while CTPro sends nothing still reaches the P1. Only
            # the account at the target once (below) starts the count over
            seg.update(target=target, p2=False)
        if held == target:
            if any(r.get('target') == target and read_began > float(r.get('since') or 0) for r in mine):
                released.add(root)
            _CTPRO_LAG.pop(root, None)
            continue
        rolling = getattr(ctpro_route, 'rolling', None)
        if rolling and rolling(root, read_began):
            # CTPro's roll (spec §5.4): 先平後開 reads 1 → 0 → 1 for a moment — not behind, not counted
            seg['tick'] = None
            seg.pop('off', None)
            continue
        # the first read off the file in this stretch: a P2 waits until the account has read off it for ODD_MIN_S
        # (a roll at a time no window knows reads off once, for one snapshot — spec §5.4 (e))
        seg.setdefault('off', read_began)
        if root in skip:
            # 停用／恢復後對不上／寫不進檔 has its own row now: this one's P2 ends (audit round 9 S30)
            if mine:
                superseded.add(root)
            seg['tick'] = None
            continue
        if row.get('source') in user_closes and read_began - at < _CTPRO_LAG_CLOSE_S:
            # the 0 is a close's (〔關閉部位〕, 全部平倉, 解除連接), not a strategy target: the close reports its own result
            # (close_row / last_flatten), no 沒跟上 row next to it (audit round 9 S31) — for the close's own run only
            # (300 s, ctpro_local.CLOSE_TIMEOUT_S): a 0 still not reached after that is judged as any target (audit S33)
            seg['tick'] = None
            continue
        if shut:
            seg['tick'] = None   # not counted: market shut
            continue
        settled = at < read_began - ctpro_route.GRACE_S
        if not settled and not seg['carry']:
            seg['tick'] = None   # a fresh target not a grace old yet, and nothing behind before it: normal fill latency
            continue
        if seg['tick'] is not None and read_began > seg['tick']:
            # the time between the two reads, however far apart (永豐: up to 15 minutes), less what this process slept
            step = min(read_began - seg['tick'], max(awake - seg['mark'], _CTPRO_LAG_STEP_MAX_S))
            seg['acc'] += step
            seg['mark'] = min(seg['mark'] + step, awake)
        elif seg['tick'] is None:
            seg['mark'] = awake
        if seg['tick'] is None or read_began > seg['tick']:
            seg['tick'] = read_began
        seg['carry'] = True
        if not settled:
            continue   # behind since an earlier target: counted, but this target's P2 waits for its own grace
        has = {bool(r.get('p1')) for r in mine if r.get('target') == target}
        name = ctpro_route.signal_name(root)
        if read_began - seg['off'] < getattr(ctpro_route, 'ODD_MIN_S', 0):
            continue   # off the file for less than ODD_MIN_S: counted toward the P1, no P2 yet
        if not seg['p2'] and False not in has and True not in has:
            _record_order_error(root, venue, f"CTPro 沒跟上 {name}：檔案是 {target:+d} 口，帳上 {held:+d} 口。"
                                             f"請到 CTPro 確認{ctpro_route.CHECK_WORDS}。",
                                extra={'kind': 'ctpro_lag', 'why': 'lag', 'target': target, 'since': float(at), 'p1': False,
                                       'held': held})
        seg['p2'] = True
        if seg['acc'] >= _CTPRO_LAG_P1_S and not seg['p1'] and True not in has:
            _record_order_error(root, venue, f"CTPro 已經 10 分鐘沒跟上 {name}：檔案是 {target:+d} 口，帳上 {held:+d} 口。"
                                             f"台指期沒有券商端停損單，請到 CTPro 確認{ctpro_route.CHECK_WORDS}，"
                                             f"或改回 Blave 直接送單。",
                                extra={'kind': 'ctpro_lag', 'why': 'lag', 'target': target, 'since': float(at), 'p1': True,
                                       'held': held})
            seg['p1'] = True
        elif True in has:
            seg['p1'] = True
    if superseded:
        mark_rows_released(lambda r: {'filled': False, 'ended': 'superseded'}
                           if (r.get('kind') == 'ctpro_lag' and r.get('why') == 'lag' and r.get('exchange') == venue
                               and r.get('symbol') in superseded) else None)
    if released or retargeted:
        mark_rows_released(lambda r: (True if r.get('symbol') in released else {'filled': False, 'ended': 'retarget'})
                           if (r.get('kind') == 'ctpro_lag' and r.get('why') == 'lag' and r.get('exchange') == venue
                               and (r.get('symbol') in released or (r.get('symbol') in retargeted
                                                                    and r.get('target') != (state.get(r.get('symbol')) or {}).get('target'))))
                           else None)


def _iso_ts(v):
    """An order_errors ISO time (UTC, lib/portfolio's datetime.utcnow().isoformat()) → epoch seconds, None if not one."""
    try:
        from datetime import datetime, timezone
        return datetime.fromisoformat(str(v)).replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def _ctpro_short_rows(rows):
    return [r for r in rows if isinstance(r, dict) and r.get('kind') == 'ctpro_lag' and r.get('why') == 'recovered_short'
            and not r.get('released')]


def _ctpro_pending_recoveries(ctpro_route, rows, venue, before):
    """{root: recovered at} from disk (code-auditor R8): a switch-off row CTPro ended (released, not route_off) that the
    recovery check has not judged yet (no short_checked). A reconciler restarted in between finds it again."""
    out = {}
    is_off = _ctpro_disabled_test(ctpro_route)
    for r in rows:
        if (isinstance(r, dict) and is_off(r) and r.get('released') is True and r.get('ended') != 'route_off'
                and not r.get('short_checked') and r.get('exchange') == venue and r.get('symbol') in ctpro_route.ROOTS):
            at = _iso_ts(r.get('released_at'))
            if at is not None and at < before:   # ended in an earlier poll: never judged in the poll that saw it
                out[r['symbol']] = max(at, out.get(r['symbol'], 0))
    return out


def _ctpro_short_check(ctpro_route, venue, on, poll_began=None):
    """recovered_short (Wei 12-14, P1 at once): a product CTPro followed again whose account — on a snapshot whose read
    began after the recovery — differs from what Blave last wrote into the file gets a ctpro_lag row, and the switch-off
    row is marked short_checked either way; an open one ends once a snapshot read after it shows the file's lots (its
    已跟上 row), or when Blave no longer sends this venue through CTPro (route_off). A snapshot not caught up yet, or an
    account that cannot be read, decides nothing: the next poll reads again. No other ctpro_lag writer exists on this
    branch yet: a recovery this check never judges (its row pushed out of the 5 before it) stays 等 CTPro, no notice."""
    from lib.portfolio import _record_order_error, annotate_rows, mark_rows_released
    try:
        rows = read_retry(load_json, 'manager/order_errors.json')
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        return
    open_rows = {r.get('symbol'): r for r in _ctpro_short_rows(rows) if venue is None or r.get('exchange') == venue}
    if not on:
        if open_rows:
            mark_rows_released(lambda r: {'filled': False, 'ended': 'route_off'}
                               if r.get('kind') == 'ctpro_lag' and r.get('why') == 'recovered_short' else None)
        return
    due = _ctpro_pending_recoveries(ctpro_route, rows, venue, poll_began if poll_began is not None else time.time())
    if not due and not open_rows:
        return
    try:
        state = ctpro_route._load_state()
        acct = importlib.import_module(f"lib.account_{venue_of(venue)}")
        # the time first, the positions after (S13): a snapshot replaced in between only makes the time older — the
        # safe side. The worker's own query start only (S14): a 群益 worker too old to write it falls back to read_at,
        # which can be after the recovery for a read that began before it — wait instead
        snap = acct._read_snapshot() if hasattr(acct, "_read_snapshot") else {}
        read_began = snap.get("query_started_at") if isinstance(snap, dict) else None
        if not isinstance(read_began, (int, float)):
            logging.warning("[reconciler] CTPro recovery check: the account snapshot has no query start — next poll")
            return
        read_began = float(read_began)
        positions = ctpro_route.read_positions(acct, _read_env())   # one snapshot for every root (B6)
        nets = {root: ctpro_route.account_net(positions, root) for root in ctpro_route.ROOTS}
    except Exception as e:  # never the loop's reason to fail
        logging.error(f"[reconciler] CTPro recovery check: account read failed ({type(e).__name__}) — next poll")
        return

    def written(root):
        row = state.get(root) if isinstance(state.get(root), dict) else {}
        return row.get('target') if isinstance(row.get('target'), int) else None

    def settled(root):
        # S12: the target must have been in the file a grace before this snapshot's read began — one Blave wrote since
        # (a bar closed) has not reached the account yet, and judging on it would tell the user to fill a lot CTPro will send
        row = state.get(root) if isinstance(state.get(root), dict) else {}
        at = row.get('at')
        return isinstance(at, (int, float)) and at < read_began - ctpro_route.GRACE_S
    judged = set()
    rolling = getattr(ctpro_route, 'rolling', lambda _root, _t: False)
    for root, at in due.items():
        if read_began <= at or not settled(root) or rolling(root, read_began):
            continue   # this snapshot's read began before the recovery, or the target is too new: wait for the next one
        judged.add(root)
        target, held = written(root), nets[root]
        if target is None or held == target or root in open_rows:
            continue
        # 目標不是 0 按「補」並核對「補單口數」;目標是 0 按帳戶區的「清」(清倉欄)(設計 補／清 12-14),「庫存」對了才按(ctpro-check6 12-20)
        way = ("CTPro 帳戶區的「庫存」跟帳上一樣，才在那一列按「清」（清倉欄），不一樣就改回 Blave 直接送單。" if target == 0 else
               "到 CTPro 帳戶區那一列按「補」，按確定前看「補單口數」對不對，或改回 Blave 直接送單。")
        _record_order_error(root, venue,
                            f"CTPro 恢復跟 {ctpro_route.signal_name(root)} 了，但帳上 {held:+d} 口、檔案是 {target:+d} 口。" + way,
                            extra={'kind': 'ctpro_lag', 'target': target, 'since': time.time(), 'p1': True,
                                   'why': 'recovered_short', 'held': held})
    if judged:
        is_off = _ctpro_disabled_test(ctpro_route)
        annotate_rows(lambda r: {'short_checked': True} if (is_off(r) and r.get('released') is True and not r.get('short_checked')
                                                             and r.get('exchange') == venue and r.get('symbol') in judged) else None)
    done = {root for root, r in open_rows.items() if written(root) is not None
            and read_began > float(r.get('since') or 0) and nets.get(root) == written(root)}
    if done:
        mark_rows_released(lambda r: True if (r.get('kind') == 'ctpro_lag' and r.get('why') == 'recovered_short'
                                              and r.get('exchange') == venue and r.get('symbol') in done) else None)


def _ctpro_disabled_test(ctpro_route):
    return getattr(ctpro_route, 'disabled_row', None) or (
        lambda r: r.get('kind') == 'ctpro_off' or (r.get('kind') == 'ctpro_lag' and r.get('why') == 'ctpro_disabled'))


def _ctpro_end_off_rows(ctpro_route, venue, on, off):
    """Release the switch-off rows that no longer hold: CTPro follows the file again (not in `off`), or Blave no
    longer sends this venue through CTPro (route off, another venue, no route) — those carry ended route_off, so the
    desktop draws no 恢復 row for them."""
    from lib.portfolio import mark_rows_released
    is_off = _ctpro_disabled_test(ctpro_route)

    def ended(r):
        if not is_off(r):
            return None
        if not on or r.get('exchange') != venue:
            return {'filled': False, 'ended': 'route_off'}
        return False if ctpro_route.signal_name(r.get('symbol')) not in off else None
    mark_rows_released(ended)


def _ctpro_off_rows_back(ctpro_route, venue, off):
    """Every strategy CTPro still has off keeps one unreleased row (the desktop's standing alert): one released by a
    route turned off and on again, or pushed out of the 5 rows before, is written again — marked `again`, the desktop
    does not notify twice for the same switch-off (code-auditor ctpro-e-part1 必改 3, 4)."""
    if not off:
        return
    from lib.portfolio import _record_order_error
    is_off = _ctpro_disabled_test(ctpro_route)
    try:
        rows = read_retry(load_json, 'manager/order_errors.json')
    except FileNotFoundError:
        rows = []
    except (OSError, ValueError):
        return   # unreadable now: the next poll tries again (lib/portfolio sets a broken file aside)
    shown = {r.get('symbol') for r in rows if isinstance(r, dict) and is_off(r) and not r.get('released')
             and r.get('exchange') == venue}
    try:
        state = ctpro_route._load_state()
    except Exception:
        state = {}
    for root in ctpro_route.ROOTS:
        name = ctpro_route.signal_name(root)
        if name not in off or root in shown:
            continue
        rec = off[name]
        row = state.get(root) if isinstance(state.get(root), dict) else {}
        item = {'root': root, 'name': name, 'note': rec.get('note') or '', 'by': rec.get('by') or '',
                'since': rec.get('since'), 'target': row.get('target')}
        _record_order_error(root, venue, ctpro_route.disabled_words(item),
                            extra={'kind': 'ctpro_lag', 'target': item['target'], 'since': item['since'],
                                   'p1': True, 'why': 'ctpro_disabled', 'note': item['note'], 'by': item['by'],
                                   'again': True})


def _ctpro_wake(now, fired):
    """(run a round now, the dues already run) for the CTPro targets the throttle held back
    (lib/ctpro_route.deferred_dues): one round per due time, each product's own — a row its round did not
    clear (a gate refused it, the target moved back to what the file says) never stands in for another's.
    A round that failed is retried on the loop's own cadence, like any other."""
    try:
        from lib import ctpro_route
        dues = ctpro_route.deferred_dues()
    except Exception:  # ImportError (half-updated workspace), AttributeError (older lib): no throttle there
        return False, set()
    ripe = {d for d in dues if d <= now} - fired
    return bool(ripe), (fired & set(dues)) | ripe


_CTPRO_WOKEN = set()   # the (read, second look) a round already ran for


def _ctpro_read_wake(now):
    """永豐 through CTPro: run a round now — each new account read that is off Blave's book (the claim runs in rounds
    only, and a heartbeat is 5 minutes: three reads a minute apart would still take a quarter of an hour), and once more
    for the write-off's second look (lib/portfolio.note_account_short). A read at the book starts none."""
    try:
        from lib import ctpro_route
        from lib import portfolio as pf
        if not os.path.exists(ctpro_route.ROUTE_PATH) or not ctpro_route.book_on(_ctpro_acct(venue_traits.SINOPAC)):
            return False
        from lib import account_sinopac as acct
        began = acct.get_query_started_at()
        key = (began, any(pf.account_short_pending(r) for r in ctpro_route.ROOTS))
        if key in _CTPRO_WOKEN:
            return False
        rows = ctpro_route.read_positions(acct, {})
        ledger = pf.ledger_positions(_ctpro_acct(venue_traits.SINOPAC)) or {}
        if all(ctpro_route.account_net(rows, r) == ctpro_route.book_net(ledger.get(r)) for r in ctpro_route.ROOTS):
            return False
    except Exception:  # unreadable now: the heartbeat round reads it and says so
        return False
    _CTPRO_WOKEN.clear()
    _CTPRO_WOKEN.update({(began, False), key})
    return True


def _ctpro_place(venue, root, requested, reduce_only):
    """A TW send while `venue` goes through CTPro (lib/ctpro_route): the target — what the file asks for now
    (Blave's record; the book when there is none) plus this leg — goes to the signal file instead of the broker;
    every hold above has already run. reconcile() diffs a CTPro root against that same file target
    (lib/portfolio._ctpro_asked), so a strategy back at the book while CTPro has not filled is still written,
    and splits a flip into its close leg (→ 0) and an entry leg sized from 0. Nothing is booked here: a write is
    not a fill — _ctpro_claim books what the account reads. While the file is ahead of the book (CTPro has not
    filled), a leg away from 0 past the book too waits (spec §5.2: the parked root takes no add); a leg toward 0,
    or back to the book, still lands (Wei 12-18). Returns False."""
    from lib import ctpro_route
    from lib import portfolio as pf
    if not pf.own_positions_only(load_portfolio_config()):
        raise RuntimeError(f"{venue}: CTPro needs Blave's own book (self_ledger) to size its target — "
                           f"{root} not written")
    acct = _ctpro_acct(venue)
    if ctpro_route.B_READY and not ctpro_route.book_on(acct):
        # another account of the broker CTPro sends for: CTPro is logged in to the route's account only, so a target
        # from this one would trade the other's position — refused, nothing written (fail-closed; Wei to rule)
        raise ctpro_route.RoutedToCTPro(acct, root)
    book = ctpro_route.book_net((pf.ledger_positions(venue) or {}).get(root))
    try:
        asked = ctpro_route.recorded_targets(venue).get(root, book)
    except (OSError, ValueError) as e:
        logging.error(f"[reconciler/{venue}] {root}: CTPro record unreadable ({type(e).__name__}) — nothing written "
                      f"this round")
        return False
    base = 0 if (not reduce_only and asked and (requested > 0) != (asked > 0)) else asked
    target = base + requested
    # waits only past the book too: back to the book is no add (Wei 12-18) — the file is a target, CTPro squares it itself
    if asked != book and 'entry' in ctpro_route.legs(asked, target) and 'entry' in ctpro_route.legs(book, target):
        logging.info(f"[reconciler/{venue}] {root}: target {target:+d} waits — CTPro has not filled the "
                     f"{asked:+d} in the file yet (book {book:+d})")
        return False
    reentry = 'entry' in ctpro_route.legs(book, target) and any(
        r.get('state') in ('lowered', 'reentry_held') for r in _ctpro_manual_rows(venue, root))   # held, then landed (R4-3)
    try:
        res = ctpro_route.write_target(venue, root, target, base=base, source='reconciler')
        if reentry and res.get('written'):
            _ctpro_reentered(venue, root, book, target)   # the re-entry is in the file now (R3-2): its own row, a notice
    except ctpro_route.WriteFailed as e:
        from lib.portfolio import _record_order_error
        _record_order_error(root, venue, f"{root} 的目標 {target:+d} 口沒寫進 CTPro 的訊號檔（檔案被別的程式佔用）。"
                                         f"Blave 下一輪會再寫；一直出現請看 CTPro 有沒有卡住。",
                            extra={'kind': 'ctpro_lag', 'target': target, 'since': e.since, 'p1': False,
                                   'why': 'write_failed'},
                            repeat=not e.first)
    except Exception:   # a gate refused it (HALT, the restart stop, the account hold, the turn lock): said on the row
        if reentry:
            _ctpro_manual_set(venue, root, 'reentry_held', book, book, target)
        raise
    return False


_CTPRO_OVER_REMIND_S = 3600   # an unexplained reading the user resumed over: one P1 reminder an hour (Wei 12-18)


def _record_order_error_pf(root, venue, msg, extra):
    from lib.portfolio import _record_order_error
    _record_order_error(root, venue, msg, extra=extra)


_CTPRO_BOOK_WHYS = ('unexplained', 'manual_short')   # the claim's own ctpro_lag rows (not the lag check's)


def _ctpro_over_end(venue, root=None, whys=('unexplained',), ended=None):
    """The claim's rows of `root` (every root: None) end (released): the account reads right again, or (`ended`:
    route_off) Blave no longer sends this venue through CTPro."""
    from lib.portfolio import mark_rows_released
    fields = True if ended is None else {'filled': False, 'ended': ended}
    try:
        mark_rows_released(lambda r: fields if (r.get('kind') == 'ctpro_lag' and r.get('why') in whys
                                                and (venue is None or r.get('exchange') == venue)
                                                and (root is None or r.get('symbol') == root)
                                                and not r.get('released')) else None)
    except Exception as e:  # noqa: BLE001 — never the claim's reason to fail
        logging.warning(f"[reconciler/{venue}] {root}: CTPro book rows not released ({type(e).__name__})")


def _ctpro_claim(acct, positions, read_began):
    """CTPro's fills into the book (spec §5.3, §5.4): each root's account net (every month added) against the book
    and what Blave wrote (lib/ctpro_route.claim_step). A reconcile round's read only (claim=True), before the
    book is read for its diff — a fill booked here is in this round's diff. A failed book write HALTs and the
    next read books it again (the verdict is recomputed from the book, so never twice).
    `acct`: this process's account of the broker (its book key) — the caller runs this only when the route is that
    account's (lib/ctpro_route.book_on); the record (credentials/ctpro_signal.json) is the route's, one per machine."""
    from lib import ctpro_route
    from lib import president_contracts as tw
    from lib import portfolio as pf
    if not pf.own_positions_only(load_portfolio_config()):
        return
    ledger = pf.ledger_positions(acct) or {}
    try:
        state = ctpro_route._load_state(strict=True)
    except (OSError, ValueError) as e:
        logging.error(f"[reconciler/{acct}] CTPro record unreadable ({type(e).__name__}) — nothing claimed this read")
        return
    venue = venue_traits.venue_of(acct)
    for root in ctpro_route.ROOTS:
        row = state.get(root)
        if not isinstance(row, dict) or not isinstance(row.get('target'), int):
            continue
        book_row = ledger.get(root)
        book = ctpro_route.book_net(book_row)
        held = ctpro_route.account_net(positions, root)
        if row['target'] != book and _ctpro_manual_pending(venue, root):
            # a manual close written off while the file could not come down (HALT, a held file): every read retries (R2-4)
            if _ctpro_lower(venue, root, book, row['target']):
                _ctpro_manual_set(venue, root, 'lowered', book, held)
                row = ctpro_route._load_state().get(root) or row
        months = (book_row or {}).get('months') or {}
        settling = any(tw.settled_by_time(m) for m in months)
        verdict, fields = ctpro_route.claim_step(book, row, held, read_began,
                                                 rolling=ctpro_route.rolling(root, read_began), settling=settling)
        if verdict in ('idle', 'settled', 'wait', 'adopt', 'own_close'):
            pf.note_account_short(root, False)
        if verdict in ('idle', 'settled', 'wait', 'adopt'):
            # at the file's target: done (filled, the desktop draws 已跟上); only back at the book: ended (no 已跟上, R4-5)
            at_target = held == row.get('target')
            _ctpro_over_end(venue, root, _CTPRO_BOOK_WHYS if at_target else ('unexplained',),
                            ended=None if at_target else 'at_book')
        if verdict == 'adopt':
            fill_id = f"ctpro:{acct}:{root}@{read_began:.3f}:{book:+d}>{held:+d}"
            # across 0 (a flip CTPro filled): to 0 first, then the other side — two lines, each a plain close / open (B9)
            steps = [-book, held] if book and held and (book > 0) != (held > 0) else [held - book]
            try:
                took = [pf.book_ctpro_fill(root, acct, lots, fill_id + (f"#{i}" if len(steps) > 1 else ""))
                        for i, lots in enumerate(steps)]
            except Exception as e:
                logging.error(f"[reconciler/{venue}] {root}: CTPro fill {held - book:+d} not booked "
                              f"({type(e).__name__}: {e}) — HALT; the next read books it")
                guard.trip_halt(ctpro_route.unbooked_words(venue, root, held - book, en=_en()), 'reconciler')
                continue
            guard.audit('ctpro_fill_adopted', venue=venue, symbol=root, book=book, held=held,
                        target=row.get('target'), lots=held - book, fill_id=fill_id, booked=took)
            logging.warning(f"[reconciler/{venue}] {root}: the account reads {held:+d} — CTPro filled "
                            f"{held - book:+d} of the {row.get('target'):+d} written; booked")
        elif verdict == 'short' and pf.note_account_short(root, True):
            reason = 'ctpro: the account held less than the book'
            if held and (held > 0) == (book > 0):
                pf._rebase_to_account(root, acct, book, abs(held), (positions or {}).get(root) or {}, reason)
            else:
                pf.apply_ledger_writeoff(root, reason, venue=acct, held=held)
            fields = dict(fields, odd=None)
            _ctpro_manual_short(venue, root, book, held, row)
        elif verdict == 'unexplained':
            span = [book, row['target']] + (row.get('span') or [])
            reads = len((fields.get('odd') or {}).get('reads') or [])
            n_months = len(((positions or {}).get(root) or {}).get('months') or {})
            # more of its own side than every target (a manual add, CTPro over-sending): the same rule, figure and steps as
            # the hourly reminder (UX audit F4); two months at once is most likely a roll no window knew: no "close the extra"
            over = n_months <= 1 and ((held > 0 and held > max(span) >= 0) or (held < 0 and held < min(span) <= 0))
            msg = ctpro_route.unexplained_words(venue, root, book, held, min(span), max(span), reads, en=_en(),
                                                added=over, months=n_months)
            guard.audit('ctpro_unexplained', venue=venue, symbol=root, book=book, held=held,
                        target=row.get('target'), span=row.get('span'), reads=reads)
            _park_unexplained(msg, root, venue, f"ctpro:{venue}:{root}@{(fields.get('odd') or {}).get('since')}")
            fields = dict(fields, reminded_at=float(read_began))
        elif verdict == 'halted' and not guard.halted() and (
                read_began - float(row.get('reminded_at') or 0) >= _CTPRO_OVER_REMIND_S) and not ctpro_route.market_shut():
            # only while TAIFEX trades (day and night session, Blave's holiday table: ctpro_route.market_shut — Wei 12-18,
            # UX audit F10): nothing can be closed in a shut market; the hour already due goes out at the first read after
            # the open
            # the HALT was lifted, the account still off what Blave wrote: one P1 an hour until it reads right (Wei 12-18)
            span = [book, row['target']] + (row.get('span') or [])
            n = int(row.get('reminders') or 0) + 1
            n_months = len(((positions or {}).get(root) or {}).get('months') or {})
            added = n_months <= 1 and ctpro_route.manual_add(book, held, bool(row.get('span')) or row['target'] != book)
            # beyond every target on its own side of 0 (not the other side: that is the other mismatch)
            # two months at once is a roll most likely: no "close the extra" (R4-1, as the HALT sentence)
            over = n_months <= 1 and ((held > 0 and held > max(span) >= 0) or (held < 0 and held < min(span) <= 0))
            # the hour before's row ends as superseded (not 已跟上): one open row per root, never a pile of them (B5, R2-3)
            _ctpro_over_end(venue, root, ended='superseded')
            _record_order_error_pf(root, venue, ctpro_route.over_reminder_words(venue, root, book, held, min(span),
                                                                                 max(span), en=_en(), added=added,
                                                                                 over=over),
                                   {'kind': 'ctpro_lag', 'why': 'unexplained', 'p1': True, 'reminder': True,
                                    'count': n, 'target': row.get('target'), 'held': held, 'since': float(read_began),
                                    'over': over, 'months': n_months, **({'added': held - book} if added else {}),
                                    # the lots to close and the target they are counted from (evOver's {n} / {tgt})
                                    **({'far': (max(span) if held > 0 else min(span)),
                                        'n': abs(held - (max(span) if held > 0 else min(span)))} if over else {})})
            guard.audit('ctpro_unexplained_reminder', venue=venue, symbol=root, book=book, held=held,
                        target=row.get('target'), count=n)
            fields = dict(fields, reminded_at=float(read_began), reminders=n)
        elif verdict in ('roll', 'roll_lag', 'counting', 'settling'):
            logging.info(f"[reconciler/{venue}] {root}: account {held:+d}, book {book:+d}, file "
                         f"{row.get('target'):+d} — {verdict}")
        try:
            ctpro_route.patch_judged(root, row.get('target'), fields)
        except OSError as e:
            logging.warning(f"[reconciler/{venue}] {root}: CTPro record not updated ({type(e).__name__}) — next read")


def _ctpro_lower(venue, root, target, base):
    """CTPro's file to `target` (toward 0 / the book: the gates a reduce passes). True when it landed now (not deferred,
    not refused)."""
    from lib import ctpro_route
    try:
        return not ctpro_route.write_target(venue, root, target, base=base, source='reconciler').get('deferred')
    except Exception as e:  # noqa: BLE001 — HALT, a held file: the caller keeps the row pending, the next read retries
        logging.warning(f"[reconciler/{venue}] {root}: CTPro file not brought down to {target:+d} ({type(e).__name__})")
        return False


def _ctpro_manual_rows(venue, root):
    try:
        rows = read_retry(load_json, 'manager/order_errors.json')
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(rows, list) and isinstance(r, dict) and r.get('kind') == 'ctpro_lag'
            and r.get('why') == 'manual_short' and not r.get('released') and r.get('exchange') == venue
            and r.get('symbol') == root]


def _ctpro_manual_pending(venue, root):
    return any(r.get('state') == 'pending' for r in _ctpro_manual_rows(venue, root))


def _ctpro_manual_set(venue, root, state, book, held, target=None):
    """The open manual_short row of `root` moves to `state` (ctpro_route.MANUAL_STATES), its sentence with it — worded
    from the book and account the row recorded at the write-off (api / App / agent read `error`; R4-2), `book` / `held`
    here only for a row that lacks them."""
    from lib import ctpro_route
    from lib.portfolio import annotate_rows

    def fields(r):
        if not (r.get('kind') == 'ctpro_lag' and r.get('why') == 'manual_short' and not r.get('released')
                and r.get('exchange') == venue and r.get('symbol') == root):
            return None
        b = r.get('book') if isinstance(r.get('book'), int) else book
        h = r.get('held') if isinstance(r.get('held'), int) else held
        words = ctpro_route.manual_short_words(venue, root, b, h, state, target, en=_en())
        return {'state': state, 'error': words[:200], 'written': state != 'pending',
                **({'target': target} if isinstance(target, int) else {})}
    annotate_rows(fields)
    guard.audit('ctpro_manual_short_state', venue=venue, symbol=root, state=state, book=book, held=held, target=target)


def _ctpro_reentered(venue, root, book, target):
    """The strategy's target landed in the file after a manual close was written off: Blave re-entered with real money, so
    it is a new row (the desktop notifies on a new row — Wei 12-18: re-entry is pushed, P2 with a local notice), the
    open manual_short row of `root` ending as superseded. Worded from the book and account that row recorded (R4-2)."""
    from lib import ctpro_route
    rows = _ctpro_manual_rows(venue, root)
    old = rows[-1] if rows else {}
    b = old.get('book') if isinstance(old.get('book'), int) else book
    h = old.get('held') if isinstance(old.get('held'), int) else book
    _ctpro_over_end(venue, root, ('manual_short',), ended='superseded')
    _record_order_error_pf(root, venue, ctpro_route.manual_short_words(venue, root, b, h, 'reentered', target, en=_en()),
                           {'kind': 'ctpro_lag', 'why': 'manual_short', 'p1': False, 'state': 'reentered', 'target': target,
                            'held': h, 'book': b, 'written': True, 'since': time.time()})
    guard.audit('ctpro_manual_short_state', venue=venue, symbol=root, state='reentered', book=b, held=h, target=target)


def _ctpro_manual_short(venue, root, book, held, row):
    """After the write-off of a short with nothing in flight (most often closed by hand): CTPro's file comes down with
    the book, and one P2 row says what happened — no 補, no six checks (code-auditor ctpro-b B1). Its sentence follows
    what really happened (R3-2): lowered; pending while the file cannot come down (HALT, a held file — every read
    retries, R2-4); reentered only once the strategy's target landed in the file (_ctpro_place, Wei 12-18: re-entry
    as the direct path does); reentry_held when a gate refused that target."""
    from lib import ctpro_route
    state = 'lowered' if _ctpro_lower(venue, root, held, row.get('target') if isinstance(row.get('target'), int) else book) \
        else 'pending'
    _record_order_error_pf(root, venue, ctpro_route.manual_short_words(venue, root, book, held, state, en=_en()),
                           {'kind': 'ctpro_lag', 'why': 'manual_short', 'p1': False, 'target': held, 'held': held,
                            'book': book, 'written': state == 'lowered', 'state': state, 'since': time.time()})
    guard.audit('ctpro_manual_short', venue=venue, symbol=root, book=book, held=held, file_before=row.get('target'),
                state=state)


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
    # CTPro rolls the months itself (_ctpro_book): every month is CTPro's, none the user's
    ctpro = _ctpro_book(venue_traits.CAPITAL)
    contract_month = getattr(account_capital, 'contract_month', None)
    owned_by_root = book_months(venue_traits.CAPITAL) if contract_month and not ctpro else None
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
    if ctpro:
        if claim:
            _ctpro_claim(_ctpro_acct(venue_traits.CAPITAL), out, get_query_started_at())
        return out
    _note_manual_months(venue_traits.CAPITAL, manual, manual_by_root)
    return out


_manual_noted = set()


def _ctpro_merged(venue, acct, started, claim):
    """統一 / 永豐 positions while CTPro sends for `venue`: every month of a root added (merge_months — CTPro rolls
    the months, two at once is its roll in flight, none is the user's), no manual-month note; a round's read
    (`claim`) books CTPro's fills first (_ctpro_claim)."""
    raw = acct.get_positions({}, merge_months=True)
    out = {sym: {'side': p['side'], 'size': p['size'], 'exchange': venue, 'months': dict(p.get('months') or {})}
           for sym, p in raw.items()}
    if claim:
        _ctpro_claim(_ctpro_acct(venue), out, started)
    return out


def _note_manual_months(venue, rows, by_root=None):
    """A held contract month the bot's book does not hold is the user's: left
    out of the read. Audited once per (contract, lots) per process
    (`manual_month_excluded`). notifications.md has no event type for it yet —
    a P2 candidate, so it is the audit line only. `by_root` ({root: {month:
    lots}}) also goes to lib.portfolio so a reduce leg can tell "the account
    holds this root only in months the book does not" from a manual close."""
    from lib import portfolio
    note = getattr(portfolio, 'note_manual_read', None)
    if note:
        note(venue, by_root or {})
    for code, lots in rows:
        if (venue, code, lots) in _manual_noted:
            continue
        _manual_noted.add((venue, code, lots))
        logging.warning(f"[reconciler] {venue} {code} {lots:+g}: a contract month the bot's book "
                        f"does not hold — the user's, left out of the read and never traded")
        guard.audit('manual_month_excluded', venue=venue, contract=code, lots=lots)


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
    try:
        row = _pending_sent(CAPITAL_PENDING_PATH).get(root)
    except PendingUnreadable as e:
        # unknown whether lots are parked: entries wait, closes go — but for a row held here
        row = _rows_outside(CAPITAL_PENDING_PATH).get(root) or {'legs': []}
        _note_capital_pending_unreadable(root, e)
    if reduce_only and any(l.get('queued_until') or (l.get('broker_ack') and l.get('intent') == 'reduce')
                           for l in (row or {}).get('legs') or []):
        # sNewClose=2: a second close while the first may sit queued to the open opens the other
        # side — 統一's broker refuses that over-close (9868), 群益's does not. So a close 群益 took
        # without reporting it holds the next close too, until the claim settles the row (at most
        # QUEUED_HOLD_S): a stop is late by that much when only the report was lost (Wei 11-05, D3)
        logging.info(f"[reconciler/capital] {root}: close of {lots} waits — the close sent before is "
                     f"not reported yet and may be queued at the broker")
        return False
    if reduce_only and (_tw_close_held(root, venue_traits.CAPITAL)
                        or _tw_halt_close_held(root, venue_traits.CAPITAL)):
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
    if _ctpro_routed(venue_traits.CAPITAL):
        return _ctpro_place(venue_traits.CAPITAL, root, lots if action == 'buy' else -lots, reduce_only)
    try:
        base = _capital_nets(root)
    except Exception as e:  # a close still goes; a 'sent' below then parks with no baseline
        logging.warning(f"[reconciler/capital] {root}: account read for the park baseline failed ({e})")
        base = None
    env = _dotenv_env()
    # the Read-Your-Writes mark is written by the order lib, around the send
    try:
        result = place_futures_market_order(env, spec['capital_symbol'], action, lots, intent)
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
        from lib.portfolio import _record_order_error
        # what the claim does (_capital_claim_pending): left alone, a fill is booked and no fill is
        # sent again by the signal; a lot closed by hand reads as no fill. Only the HALT path needs a hand
        if not parked:
            # nothing will claim this send: "booked by itself, no hand re-entry" would not hold
            msg = (f"群益收了 {symbol} {lots - got:g} 口（序號 {result.get('seq_no') or '?'}），還沒回報成交，"
                   f"{CAPITAL_UNPARKED_WORDS}。{symbol} 新倉先停，平倉照常。到群益下單軟體核對這筆。")
        elif result.get('status') == 'sent' and reduce_only:
            # the close gate above holds the next close on this row until the claim settles it
            msg = (f"群益收了 {symbol} {lots} 口平倉（序號 {result.get('seq_no') or '?'}），還沒回報成交。"
                   f"{symbol} 新倉和下一筆平倉先停，最多等 {QUEUED_HOLD_S // 60} 分鐘。"
                   f"有成交會自動記帳，沒成交會照訊號再送，不用自己補單。")
        elif result.get('status') == 'sent':
            msg = (f"群益收了 {symbol} {lots} 口（序號 {result.get('seq_no') or '?'}），還沒回報成交。"
                   f"{symbol} 新倉先停，平倉照常。有成交會自動記帳，沒成交會照訊號再送，不用自己補單。")
        else:
            msg = (f"群益只回報成交 {got:g}／{lots} 口。另外 {lots - got:g} 口有成交會自動記帳，"
                   f"沒成交會照訊號再送，不用自己補單。")
        if result.get('error'):
            msg += f"（{result['error']}）"
        extra = {'kind': KIND_NO_REPORT}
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
        msg = (f"Capital reported {got:g} lots filled on {symbol}, {lots} sent. Not booked. All trading "
               f"paused, closes and stops too. Check {symbol} in the Capital app. Blave won't handle any "
               f"difference. Then press Start Trading.")
    else:
        msg = (f"群益回報 {symbol} 成交 {got:g} 口，比送出的 {lots} 口多（序號 {seq}）。Blave 沒有記這筆。"
               f"自動下單已全部暫停，平倉與停損也不會送。到群益下單軟體核對 {symbol} 部位，"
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


# ── 群益 parked sends ─────────────────────────────────────────────────────────
# The 統一 park (below) for 群益: a send that came back short or 'sent' (no fill row in
# confirm_timeout + LATE_REPORT_S) may still fill — pre-open it sits queued to the open.
# Under self_ledger the book did not move, so the next diff would send it again. Parked per
# root (a 'sent' only names the alias, not the month) with every month's account net the
# book now expects; each round's read claims it: exactly one month moved by the parked lots →
# booked in that month; nothing moved → not taken, dropped (held past the open when sent
# outside the session); anything else → PENDING_SENT_MAX_READS reads, then P1 + HALT.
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
                        "群益待確認的單讀不到紀錄。新倉先暫停，平倉照常。重新開啟 Blave；還是這樣，寫信到 info@blave.org。",
                        extra={'kind': KIND_TW_HOLD})


def _capital_park(root, result, requested, base, intent=None, halted=False):
    """`requested` signed lots, `base` {contract: net} read before the send (None: unknown —
    the row can then only end in the PENDING_SENT_MAX_READS HALT). The unfilled part is parked;
    a fill on a root already parked moves the row's expectation. Returns the row's park id (None:
    no row), False = the park file could not be read, so nothing claims this send later.
    halted=True: the send already tripped HALT — the claim adopts or clears it, never re-trips."""
    filled = float(result.get('fill_qty') or 0) * (1 if requested > 0 else -1)
    unfilled = requested - filled
    code = str(result.get('symbol') or '').strip().upper()
    key = f"capital:{root}"
    try:
        pending = _pending_sent(CAPITAL_PENDING_PATH)
    except PendingUnreadable as e:
        guard.audit('order_unfilled_unparked', venue=venue_traits.CAPITAL, symbol=root, lots=unfilled,
                    error=str(e))
        _note_capital_pending_unreadable(root, e)
        return False
    row = pending.get(root)
    booked = _row_booked(key, row) if row is not None else False
    if booked:
        old_id = _park_id(key, row)
        guard.audit('late_fill_already_booked', venue=venue_traits.CAPITAL, symbol=root,
                    lots=row.get('lots'), park_id=old_id)
        from lib import portfolio
        portfolio.mark_park_released(old_id, True)
        row = None
    elif booked is None:
        _halt_unknown_booked(root, root, row, venue_traits.CAPITAL, key)
    if not unfilled and (row is None or row.get('halted')):
        # a halted row keeps its lots and baseline (as 統一's): the user is sorting it out
        return None if row is None else _park_id(key, row)
    if row is None or row.pop('halted', None):
        row = {'root': root, 'lots': 0.0, 'legs': (row or {}).get('legs', []), 'reads': [],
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
        leg = {'at': time.time(), 'lots': unfilled, 'status': result.get('status'),
               'seq_no': result.get('seq_no'), 'orderno': result.get('seq_no'), 'intent': intent}
        if result.get('status') == 'sent':
            # lib/order_capital returns 'sent' only after ncode 0 and a sequence number: 群益 took
            # it and reported nothing — 統一's 0000, held the same QUEUED_HOLD_S (_row_queued)
            leg['broker_ack'] = True
        queued = _queued_until()
        if queued:
            leg['queued_until'] = queued
        row['legs'].append(leg)
        guard.audit('order_unfilled_parked', venue=venue_traits.CAPITAL, symbol=root, lots=unfilled,
                    status=result.get('status'), seq_no=result.get('seq_no'))
        logging.warning(f"[reconciler/capital] {root}: {unfilled:+g} lots reported no fill in time — "
                        f"parked; no {root} entry until a read claims it")
    if halted:
        row['halted'] = True
    pending[root] = row
    _park_saved(_save_capital_pending, CAPITAL_PENDING_PATH, pending, root, venue_traits.CAPITAL, root)
    return _park_id(key, row)


def _capital_claim_pending(started):
    """_president_claim_pending for 群益's rows (see the block comment above)."""
    global _entry_wake_at
    try:
        pending = _pending_sent(CAPITAL_PENDING_PATH)
    except PendingUnreadable as e:
        _note_capital_pending_unreadable(None, e)
        return
    if not pending:
        _flush_settled(pending, CAPITAL_PENDING_PATH, _save_capital_pending)
        _capital_release_orphan_rows(set())
        return
    from lib import portfolio
    from lib.capital_vault import ORDER_SETTLE_S
    nets = _capital_nets()
    try:
        booked = portfolio._booked_park_ids('late_fill_park_id')
    except OSError:
        booked = set()
    save = lambda: _save_claimed(pending, venue_traits.CAPITAL, path=CAPITAL_PENDING_PATH,  # noqa: E731
                                 save=_save_capital_pending)
    for root, row in list(pending.items()):
        lots, exp = float(row['lots']), row.get('months_expected')
        park_id = _park_id(f"capital:{root}", row)
        moved = None
        if isinstance(exp, dict):
            codes = {c for c in nets if _capital_root(c) == root} | set(exp)
            moved = {c: nets.get(c, 0.0) - float(exp.get(c, 0.0)) for c in codes}
            moved = {c: d for c, d in moved.items() if abs(d) > 1e-9}
        expected = sum(float(v) for v in exp.values()) if isinstance(exp, dict) else None
        net = sum(v for c, v in nets.items() if _capital_root(c) == root)
        seqs = [str(l['seq_no']) for l in row.get('legs') or [] if l.get('seq_no')]
        if park_id in booked:
            del pending[root]
            save()
            guard.audit('late_fill_already_booked', venue=venue_traits.CAPITAL, symbol=root, lots=lots,
                        park_id=park_id)
            portfolio.mark_park_released(park_id, True)
        elif moved is not None and len(moved) == 1 and abs(next(iter(moved.values())) - lots) < 1e-9:
            contract = next(iter(moved))
            took = _book_late_fill_or_halt('群益', root, venue_traits.CAPITAL, contract, lots, park_id, seqs)
            del pending[root]
            save()
            # dropped after reset: the lots did fill, they are the user's now (not in the book)
            portfolio.mark_park_released(park_id, True)
            if took is None:  # sent before an unbind emptied this book: the user's now, not booked
                guard.audit('late_fill_dropped_after_reset', venue=venue_traits.CAPITAL, symbol=root,
                            contract=contract, lots=lots, legs=row['legs'], park_id=park_id)
            else:
                guard.audit('late_fill_adopted', venue=venue_traits.CAPITAL, symbol=root, contract=contract,
                            lots=lots, legs=row['legs'], park_id=park_id)
                logging.warning(f"[reconciler/capital] {root}: the account shows the {lots:+g} lots in "
                                f"{contract} the order reported no fill for — booked, not re-sent")
        elif moved == {} and _row_queued(row, started, ORDER_SETTLE_S):
            wake = _row_queued(row, started, ORDER_SETTLE_S) + 1
            _entry_wake_at = wake if _entry_wake_at is None else min(_entry_wake_at, wake)
            logging.info(f"[reconciler/capital] {root}: {lots:+g} lots may still be queued at the broker")
        elif moved == {}:
            del pending[root]
            save()
            guard.audit('unfilled_order_cleared', venue=venue_traits.CAPITAL, symbol=root, lots=lots,
                        legs=row['legs'])
            portfolio.mark_park_released(park_id, False)
            logging.info(f"[reconciler/capital] {root}: the {lots:+g} lots did not fill (account "
                         f"unchanged) — cleared, the next diff may send again")
        elif row.get('halted'):
            if guard.halted():
                continue
            del pending[root]
            save()
            guard.audit('parked_order_dropped', venue=venue_traits.CAPITAL, symbol=root, lots=lots,
                        legs=row['legs'])
            portfolio.mark_park_released(park_id, False)
            logging.warning(f"[reconciler/capital] {root}: HALT cleared with {lots:+g} parked lots still "
                            f"unexplained — dropped as the user's; entries resume")
        else:
            reads = row.setdefault('reads', [])
            if started not in reads:
                reads.append(started)
            if len(reads) < PENDING_SENT_MAX_READS:
                logging.warning(f"[reconciler/capital] {root}: account {net:+g} does not explain the "
                                f"{lots:+g} parked lots ({len(reads)}/{PENDING_SENT_MAX_READS} reads)")
                continue
            before = f"{expected:g} 口" if expected is not None else "不明"
            msg = _halt_words('群益', '群益下單軟體', root, lots, len(reads), before, f"{net:g} 口")
            _park_unexplained(msg, root, venue_traits.CAPITAL, park_id)
            row['halted'] = True
            save()
    _save_claimed(pending, venue_traits.CAPITAL, end_of_round=True, path=CAPITAL_PENDING_PATH,
                  save=_save_capital_pending)
    _capital_release_orphan_rows(set(pending))


CAPITAL_UNPARKED_WORDS = 'Blave 記不進待確認紀錄'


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

    # worked out before the read-modify-write of order_errors.json, which has no lock: a row
    # another process appends inside that window is lost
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

class CTProOwnerUnknown(CapitalCacheLagError):
    """manager/accounts.json there but unreadable on a CTPro-routed broker (_ctpro_book): the round's read is skipped."""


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
# go — snapshot-checked in the lib). After PENDING_SENT_MAX_READS distinct
# snapshots without a claim the user is told (order_errors row = P1 下單失敗 on
# the platform) and HALT is tripped; the row stays, marked `halted`, until the
# user clears HALT — by then the lots are theirs (the message says to flatten
# them in the app first), like any lots the book does not hold.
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
    return rows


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
    row again (a booked one by its park id).
    The side file refused too (full disk) → kept in this process."""
    from lib import president_vault
    mem = _park_unsaved.get(path) or {}
    held = (set(getattr(pending, 'held', ())) | {key}
            | {k for k, v in mem.items() if not president_vault.park_is_settled(v)})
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
                        "統一待確認的單讀不到紀錄。新倉先暫停，平倉照常。重新開啟 Blave；還是這樣，寫信到 info@blave.org。",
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


def _president_park_unfilled(sym, leg, requested, net_before):
    """`requested` signed lots asked for, `net_before` the contract's account net
    before the send; what did not fill is parked against the net the book expects."""
    filled = float(leg.get('fill_qty') or 0) * (1 if requested > 0 else -1)
    unfilled = requested - filled
    pid = leg.get('symbol')
    try:
        pending = _pending_sent()
    except PendingUnreadable as e:
        # the file already blocks every entry; nothing is written over it
        guard.audit('order_unfilled_unparked', venue=venue_traits.PRESIDENT, symbol=sym, contract=pid,
                    lots=unfilled, error=str(e))
        _note_pending_unreadable(sym, e)
        return
    row = pending.get(pid)
    booked = _row_booked(pid, row) if row is not None else False
    if booked:
        # a claim booked this row but its save was refused: the row is done, and merging
        # this leg into it would drop the leg with it next round (the id is in the book)
        guard.audit('late_fill_already_booked', venue=venue_traits.PRESIDENT, symbol=sym, contract=pid,
                    lots=row.get('lots'), park_id=_park_id(pid, row))
        row = None
    elif booked is None:
        _halt_unknown_booked(sym, pid, row)
    if not unfilled and (row is None or row.get('halted')):
        return
    row = row or {'root': sym, 'productid': pid, 'lots': 0.0,
                  'net_expected': float(net_before), 'legs': [], 'reads': []}
    rebased = bool(row.pop('halted', None))
    if rebased:
        # the old baseline is the one three snapshots already failed to explain: the
        # new leg is matched from this snapshot's net, the old lots stay in `legs` only
        row.update(lots=0.0, net_expected=float(net_before))
    row['net_expected'] += filled
    row['lots'] += unfilled
    row['reads'] = []
    if not unfilled:
        # a fill beside a parked send of the same contract moves what the account should show
        # (_capital_park does the same): else the claim reads this fill as the parked one's
        pending[pid] = row
        _park_saved(_save_pending_sent, PENDING_SENT_PATH, pending, pid, venue_traits.PRESIDENT, sym)
        return
    sent = {'at': time.time(), 'lots': unfilled, 'status': leg.get('status'),
            'ack': leg.get('ack'), 'statuscode': leg.get('statuscode'), 'seq': leg.get('seq'),
            'orderno': leg.get('orderno')}
    queued = _queued_until()
    if queued:
        sent['queued_until'] = queued
    row['legs'].append(sent)
    pending[pid] = row
    if not _park_saved(_save_pending_sent, PENDING_SENT_PATH, pending, pid, venue_traits.PRESIDENT, sym):
        return
    guard.audit('order_unfilled_parked', venue=venue_traits.PRESIDENT, symbol=sym, contract=pid,
                lots=unfilled, status=leg.get('status'), orderno=leg.get('orderno'), rebased=rebased)
    logging.warning(f"[reconciler/president] {pid}: {unfilled:+g} lots reported no fill in time — "
                    f"parked; no {sym} entry until a snapshot claims it")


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


def _row_queued(row, at, settle=None):
    """Until when an unchanged account is not "the IOC was not taken": a leg sent outside the
    regular session (lib/tw_clock) waits for the open plus the settle wait; a leg the broker
    only acknowledged (統一 0000, 群益 'sent' — broker_ack) waits QUEUED_HOLD_S. None = not held."""
    if settle is None:
        from lib.president_vault import ORDER_SETTLE_S as settle
    until = 0.0
    for l in row.get('legs') or []:
        if l.get('queued_until'):
            until = max(until, float(l['queued_until']) + settle)
        elif l.get('status') == 'sent' and (l.get('statuscode') == '0000' or l.get('broker_ack')):
            until = max(until, float(l.get('at') or 0) + QUEUED_HOLD_S)
    return until if at < until else None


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
_VENUE_WORDS = {venue_traits.PRESIDENT: ('統一', '統一 app '), venue_traits.CAPITAL: ('群益', '群益下單軟體'),
                getattr(venue_traits, 'SINOPAC', None): ('永豐', '永豐 app ')}


_VENUE_EN = {'統一': ('President', 'the President app'), '群益': ('Capital', 'the Capital app'),
             '永豐': ('SinoPac', 'the SinoPac app')}


def _en():
    from lib.portfolio import _machine_lang
    return _machine_lang() == 'en'


def _halt_words(name, app, what, lots, reads, before, now):
    """The HALT a parked send ends in (both venues). HALT is a full freeze (lib/guard): no entry,
    no close, no stop goes out until 〔啟動下單〕 (or 〔解除暫停〕, the Z-state button). The reason is the platform's halt P1, so it says so.
    After it the lots are the user's (dropped from the park, the book unchanged), so it never says
    "close it if filled": the send is most often a close, and a filled close leaves nothing to close —
    the user checks the position and owns the difference (designer halt-unexplained-copy-review §一)."""
    if _en():
        en, en_app = _VENUE_EN[name]
        # the api keeps 200 characters of a halt reason (agent_events halt.fields.reason): the steps must fit
        return (f"{en} {what}: {abs(lots):g}-lot {'buy' if lots > 0 else 'sell'}, no fill report. All trading paused, "
                f"closes and stops too. Check {what} in {en_app}; Blave won't handle any difference. Then press Start Trading.")
    return (f"{name} {what} {'買' if lots > 0 else '賣'} {abs(lots):g} 口沒回報成交，帳戶讀了 {reads} 次都對不上"
            f"（送單前 {before}、現在 {now}）。自動下單已全部暫停，平倉與停損也不會送。到{app}核對 {what} 部位，"
            f"差額 Blave 不會處理。之後再按「啟動下單」。")


def _park_unexplained(msg, symbol, venue, park_id):
    """A parked row the account reads did not explain: HALT with `msg` — its reason is the P1, so no
    order_errors row beside it. A HALT already on (the user's stop — every 全部平倉 park sits under one —
    or any other) keeps its source and reason, as _halt's rule: rewritten, the platform reads a
    reconciler source as an automatic P1 and the user's own reason is gone. The row goes into that
    HALT's `unexplained` list instead (lib/guard.annotate_halt), from which the platform raises the same
    halt P1 once per park id. No order_errors row: its order_unconfirmed copy says closes go on and the
    result follows by itself, both untrue under HALT (canon notifications.md)."""
    if guard.halted():
        annotate = getattr(guard, 'annotate_halt', None)  # a half-updated workspace's guard lacks it
        noted = bool(annotate and annotate({'park_id': park_id, 'venue': venue, 'symbol': symbol,
                                            'at': time.time(), 'reason': msg}))
        guard.audit('park_unexplained_under_halt', venue=venue, symbol=symbol, park_id=park_id,
                    halt_source=(guard.halt_info() or {}).get('source'), reason=msg, noted=noted)
        logging.error(f"[reconciler/{venue}] {symbol}: {msg} — HALT already on, kept as it is"
                      f"{'' if noted else ' (not noted on it: no P1 from the platform)'}")
        return
    guard.trip_halt(msg, 'reconciler')


def _unverified_words(venue, pid):
    name, app = _VENUE_WORDS[venue]
    if _en():
        en, en_app = _VENUE_EN[name]
        return (f"{en} {pid}: an order with no fill report may not be booked. All trading paused, closes and "
                f"stops too. Check the {pid} position in {en_app}, then press Start Trading.")
    return (f"{name} {pid} 有一筆沒回報成交，Blave 確認不了它記帳了沒。自動下單已全部暫停，平倉與停損也不會送。"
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
            portfolio._record_order_error('TXF/MXF/TMF', venue,
                                          f"{_VENUE_WORDS.get(venue, ('', ''))[0]}待確認的單存不進紀錄。新倉先暫停，平倉照常。"
                                          f"重新開啟 Blave；還是這樣，寫信到 info@blave.org。",
                                          extra={'kind': KIND_TW_HOLD})
        return False


def _row_ordernos(row):
    return [str(l['orderno']) for l in row.get('legs') or [] if l.get('orderno')]


def _book_late_fill_or_halt(name, root, venue, contract, lots, park_id, ordernos=None):
    """book_late_fill with the park id. Any failure (book unreadable, append refused,
    HALT file refused inside it) → HALT here (its reason is the user's P1, the platform's halt
    event), then re-raised: the park row is still on disk, so the next round books it — once, by its id."""
    from lib import portfolio
    try:
        if ordernos:
            return portfolio.book_late_fill(root, venue, contract, lots, park_id=park_id, ordernos=ordernos)
        return portfolio.book_late_fill(root, venue, contract, lots, park_id=park_id)
    except Exception as e:
        # HALT is a full freeze; the row stays, so the round after 解除暫停 books it (once, by its park id)
        if _en():
            msg = (f"{_VENUE_EN.get(name, (name,))[0]} {contract}: a late {abs(lots):g}-lot fill wasn't recorded. All "
                   f"trading paused, closes and stops too. Check {root}, then press Start Trading; Blave records it next round.")
        else:
            msg = (f"{name} {contract} 有 {abs(lots):g} 口晚到的成交記不進帳本。自動下單已全部暫停，平倉與停損也不會送。"
                   f"核對 {root} 部位後按「啟動下單」，Blave 下一輪會再記一次。")
        logging.error(f"[reconciler/{venue}] {contract}: late fill of {lots:+g} lots not booked "
                      f"({type(e).__name__}: {e}) — HALT, the park row is kept")
        try:
            guard.trip_halt(msg, 'reconciler')
        except Exception as e2:
            logging.error(f"[reconciler/{venue}] HALT file not written ({e2}) — halted in this process; "
                          f"the park row keeps the root waiting after a restart")
        raise


def _president_claim_pending(started):
    """Match every parked order against the snapshot whose read started at
    `started` (already caught up with the last send). A matched row is booked
    first, under its park id (_park_id), then dropped from the file: a failure
    or a kill anywhere in between leaves the row, and the next round either
    finds the id in the book (drops the row) or books it — never twice, never
    silently lost. A booking failure HALTs (_book_late_fill_or_halt)."""
    global _entry_wake_at
    try:
        pending = _pending_sent()
    except PendingUnreadable as e:
        _note_pending_unreadable(None, e)
        return
    if not pending:
        _flush_settled(pending, PENDING_SENT_PATH, _save_pending_sent)
        return
    from lib import account_president, portfolio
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
    nets = _president_nets()
    try:
        booked = portfolio._booked_park_ids('late_fill_park_id')
    except OSError:
        booked = set()  # unreadable book: a matching row's booking below raises and HALTs
    for pid, row in list(pending.items()):
        root, lots, expected = row['root'], float(row['lots']), float(row['net_expected'])
        net = float(nets.get(pid, 0))
        park_id = _park_id(pid, row)
        if park_id in booked:
            # booked last time, the file kept the row (save refused, or killed before it)
            del pending[pid]
            _save_claimed(pending, venue_traits.PRESIDENT)
            guard.audit('late_fill_already_booked', venue=venue_traits.PRESIDENT, symbol=root,
                        contract=pid, lots=lots, park_id=park_id)
            logging.info(f"[reconciler/president] {pid}: park {park_id} is already in the book — row dropped")
        elif abs(net - (expected + lots)) < 1e-9:
            took = _book_late_fill_or_halt('統一', root, venue_traits.PRESIDENT, pid, lots, park_id, _row_ordernos(row))
            del pending[pid]
            _save_claimed(pending, venue_traits.PRESIDENT)
            if took is None:  # sent before an unbind emptied this book: the user's now, not booked
                guard.audit('late_fill_dropped_after_reset', venue=venue_traits.PRESIDENT, symbol=root,
                            contract=pid, lots=lots, legs=row['legs'], park_id=park_id)
            else:
                guard.audit('late_fill_adopted', venue=venue_traits.PRESIDENT, symbol=root, contract=pid,
                            lots=lots, legs=row['legs'], park_id=park_id)
                logging.warning(f"[reconciler/president] {pid}: the account shows the {lots:+g} lots the "
                                f"order reported no fill for — booked, not re-sent")
        elif abs(net - expected) < 1e-9 and _row_queued(row, started):
            wake = _row_queued(row, started) + 1
            _entry_wake_at = wake if _entry_wake_at is None else min(_entry_wake_at, wake)
            logging.info(f"[reconciler/president] {pid}: {lots:+g} lots may still be queued at the "
                         f"broker — not read as unfilled before {wake:.0f}")
        elif abs(net - expected) < 1e-9:
            del pending[pid]
            _save_claimed(pending, venue_traits.PRESIDENT)
            guard.audit('unfilled_order_cleared', venue=venue_traits.PRESIDENT, symbol=root,
                        contract=pid, lots=lots, legs=row['legs'])
            logging.info(f"[reconciler/president] {pid}: the {lots:+g} lots did not fill (account "
                         f"unchanged) — cleared, the next diff may send again")
        elif row.get('halted'):
            if guard.halted():
                continue  # still waiting for the user; the account may yet match above
            # the user cleared HALT after sorting the lots out in the app: theirs now
            del pending[pid]
            _save_claimed(pending, venue_traits.PRESIDENT)
            guard.audit('parked_order_dropped', venue=venue_traits.PRESIDENT, symbol=root,
                        contract=pid, lots=lots, legs=row['legs'])
            logging.warning(f"[reconciler/president] {pid}: HALT cleared with {lots:+g} parked lots "
                            f"still unexplained — dropped as the user's; entries resume")
        else:
            reads = row.setdefault('reads', [])
            if started not in reads:
                reads.append(started)
            if len(reads) < PENDING_SENT_MAX_READS:
                logging.warning(f"[reconciler/president] {pid}: account {net:+g} explains neither "
                                f"{expected:+g} nor {expected + lots:+g} ({len(reads)}/"
                                f"{PENDING_SENT_MAX_READS} reads) — {root} entries still wait")
                continue
            msg = _halt_words('統一', '統一 app ', pid, lots, len(reads), f"{expected:g} 口", f"{net:g} 口")
            _park_unexplained(msg, pid, venue_traits.PRESIDENT, park_id)
            row['halted'] = True
            _save_claimed(pending, venue_traits.PRESIDENT)
    _save_claimed(pending, venue_traits.PRESIDENT, end_of_round=True)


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
    if _ctpro_book(venue_traits.PRESIDENT):
        return _ctpro_merged(venue_traits.PRESIDENT, account_president, started, claim)
    owned = book_months(venue_traits.PRESIDENT)
    raw = account_president.get_positions({}, book_months=owned)
    manual = ([] if owned is None
              else account_president.split_position_rows(book_months=owned)[2])
    by_root = {}
    for r in manual:
        ym = account_president.contract_month(r['productid'])
        by_root.setdefault(r['root'], {})[ym] = by_root.get(r['root'], {}).get(ym, 0.0) + r['net']
    _note_manual_months(venue_traits.PRESIDENT, [(r['productid'], r['net']) for r in manual], by_root)
    return {sym: {'side': p['side'], 'size': p['size'], 'exchange': venue_traits.PRESIDENT,
                  'months': {account_president.contract_month(p['productid']):
                             p['size'] if p['side'] == 'long' else -p['size']}}
            for sym, p in raw.items()}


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
        rows = [(pid, r) for pid, r in _pending_sent().items() if r.get('root') == sym]
        parked = [pid for pid, _r in rows]
    except PendingUnreadable as e:
        # unknown whether lots are parked: entries wait, closes go — but for the rows held here
        rows = [(pid, r) for pid, r in _rows_outside(PENDING_SENT_PATH).items()
                if r.get('root') == sym]
        parked = [pid for pid, _r in rows] or ['?']
        _note_pending_unreadable(sym, e)
    # until a snapshot started past the open settles the row (the claim drops or books it)
    queued = any(l.get('queued_until') for _pid, r in rows for l in r.get('legs') or [])
    if reduce_only and queued:
        # the close sent before the open is still queued there: another is refused 9868
        logging.info(f"[reconciler/president] {sym}: close of {lots} waits — the one sent before "
                     f"the open is queued at the broker")
        return False
    if reduce_only and (_tw_close_held(sym, venue_traits.PRESIDENT)
                        or _tw_halt_close_held(sym, venue_traits.PRESIDENT)):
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
    if _ctpro_routed(venue_traits.PRESIDENT):
        return _ctpro_place(venue_traits.PRESIDENT, sym, lots if action == 'buy' else -lots, reduce_only)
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
    session_closed = getattr(order_president, 'SessionClosed', ())
    if reduce_only:
        try:
            leg = order_president.place_futures_market_order({}, sym, action, lots, 'reduce',
                                                             book_months=months)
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
            leg = order_president.place_futures_market_order({}, sym, action, lots, 'entry',
                                                             book_months=months)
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
        # a code the SDK does not define: nothing is resent, the unfilled lots are
        # parked below. P3 (log + the lib's order_unknown_status audit) on purpose —
        # every order_errors row is a P1 order_error on the platform today; making
        # this P2 needs api to route the kind and notifications.md to rank it first.
        logging.warning(f"[reconciler/president] {sym}: broker status {leg.get('ack')!r} "
                        f"not defined by the SDK — not resent")
    requested = lots if action == 'buy' else -lots
    if float(leg.get('fill_qty') or 0) < lots or leg.get('symbol') in dict(rows):
        _president_park_unfilled(sym, leg, requested, net_before.get(leg.get('symbol'), 0))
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
# _sinopac_claim_pending settles it from the first snapshot read ORDER_SETTLE_S past the send.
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
                        "永豐待確認的單讀不到紀錄。新倉先暫停，平倉照常。重新開啟 Blave；還是這樣，寫信到 info@blave.org。",
                        extra={'kind': KIND_TW_HOLD})


def _sinopac_park(root, result, requested, base, intent=None, halted=False):
    """_capital_park for 永豐 (same rule, its own file): `result` {'fill_qty', 'status', 'symbol'
    (month code or None), 'broker_ack'}, `base` {month: net} read before the send (None: unknown).
    Returns the row's park id, None (no row) or False (the park file unreadable: nothing claims
    this send later)."""
    filled = float(result.get('fill_qty') or 0) * (1 if requested > 0 else -1)
    unfilled = requested - filled
    code = str(result.get('symbol') or '').strip().upper()
    key = f"{venue_traits.SINOPAC}:{root}"
    try:
        pending = _pending_sent(SINOPAC_PENDING_PATH)
    except PendingUnreadable as e:
        guard.audit('order_unfilled_unparked', venue=venue_traits.SINOPAC, symbol=root, lots=unfilled,
                    error=str(e))
        _note_sinopac_pending_unreadable(root, e)
        return False
    row = pending.get(root)
    booked = _row_booked(key, row) if row is not None else False
    if booked:
        old_id = _park_id(key, row)
        guard.audit('late_fill_already_booked', venue=venue_traits.SINOPAC, symbol=root,
                    lots=row.get('lots'), park_id=old_id)
        from lib import portfolio
        portfolio.mark_park_released(old_id, True)
        row = None
    elif booked is None:
        _halt_unknown_booked(root, root, row, venue_traits.SINOPAC, key)
    if not unfilled and (row is None or row.get('halted')):
        return None if row is None else _park_id(key, row)
    if row is None or row.pop('halted', None):
        row = {'root': root, 'lots': 0.0, 'legs': (row or {}).get('legs', []), 'reads': [],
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
        leg = {'at': time.time(), 'lots': unfilled, 'status': result.get('status'),
               'contract': code or None, 'orderno': result.get('ordno') or None, 'intent': intent}
        if result.get('broker_ack'):
            leg['broker_ack'] = True  # held QUEUED_HOLD_S like 統一's 0000 (_row_queued)
        queued = _queued_until()
        if queued:
            leg['queued_until'] = queued
        row['legs'].append(leg)
        guard.audit('order_unfilled_parked', venue=venue_traits.SINOPAC, symbol=root, lots=unfilled,
                    status=result.get('status'), contract=code or None)
        logging.warning(f"[reconciler/sinopac] {root}: {unfilled:+g} lots reported no fill — "
                        f"parked; no {root} entry until a read claims it")
    if halted:
        row['halted'] = True
    pending[root] = row
    _park_saved(_save_sinopac_pending, SINOPAC_PENDING_PATH, pending, root, venue_traits.SINOPAC, root)
    return _park_id(key, row)


def _sinopac_claim_pending(started):
    """_capital_claim_pending for 永豐's rows: exactly one month moved by the parked lots → booked
    there; nothing moved → not taken, cleared (held past the open / QUEUED_HOLD_S when 永豐 took
    it unreported); anything else → PENDING_SENT_MAX_READS reads, then HALT."""
    global _entry_wake_at
    try:
        pending = _pending_sent(SINOPAC_PENDING_PATH)
    except PendingUnreadable as e:
        _note_sinopac_pending_unreadable(None, e)
        return
    if not pending:
        _flush_settled(pending, SINOPAC_PENDING_PATH, _save_sinopac_pending)
        return
    from lib import portfolio
    from lib.sinopac_vault import ORDER_SETTLE_S
    nets = _sinopac_nets()
    try:
        booked = portfolio._booked_park_ids('late_fill_park_id')
    except OSError:
        booked = set()
    save = lambda: _save_claimed(pending, venue_traits.SINOPAC, path=SINOPAC_PENDING_PATH,  # noqa: E731
                                 save=_save_sinopac_pending)
    for root, row in list(pending.items()):
        lots, exp = float(row['lots']), row.get('months_expected')
        park_id = _park_id(f"{venue_traits.SINOPAC}:{root}", row)
        moved = None
        if isinstance(exp, dict):
            codes = {c for c in nets if _sinopac_root(c) == root} | set(exp)
            moved = {c: nets.get(c, 0.0) - float(exp.get(c, 0.0)) for c in codes}
            moved = {c: d for c, d in moved.items() if abs(d) > 1e-9}
        expected = sum(float(v) for v in exp.values()) if isinstance(exp, dict) else None
        net = sum(v for c, v in nets.items() if _sinopac_root(c) == root)
        ordernos = [str(l['orderno']) for l in row.get('legs') or [] if l.get('orderno')]
        if park_id in booked:
            del pending[root]
            save()
            guard.audit('late_fill_already_booked', venue=venue_traits.SINOPAC, symbol=root, lots=lots,
                        park_id=park_id)
            portfolio.mark_park_released(park_id, True)
        elif moved is not None and len(moved) == 1 and abs(next(iter(moved.values())) - lots) < 1e-9:
            contract = next(iter(moved))
            took = _book_late_fill_or_halt('永豐', root, venue_traits.SINOPAC, contract, lots, park_id,
                                           ordernos)
            del pending[root]
            save()
            portfolio.mark_park_released(park_id, True)
            if took is None:  # sent before an unbind emptied this book: the user's now, not booked
                guard.audit('late_fill_dropped_after_reset', venue=venue_traits.SINOPAC, symbol=root,
                            contract=contract, lots=lots, legs=row['legs'], park_id=park_id)
            else:
                guard.audit('late_fill_adopted', venue=venue_traits.SINOPAC, symbol=root, contract=contract,
                            lots=lots, legs=row['legs'], park_id=park_id)
                logging.warning(f"[reconciler/sinopac] {root}: the account shows the {lots:+g} lots in "
                                f"{contract} the order reported no fill for — booked, not re-sent")
        elif moved == {} and _row_queued(row, started, ORDER_SETTLE_S):
            wake = _row_queued(row, started, ORDER_SETTLE_S) + 1
            _entry_wake_at = wake if _entry_wake_at is None else min(_entry_wake_at, wake)
            logging.info(f"[reconciler/sinopac] {root}: {lots:+g} lots may still be queued at the broker")
        elif moved == {}:
            del pending[root]
            save()
            guard.audit('unfilled_order_cleared', venue=venue_traits.SINOPAC, symbol=root, lots=lots,
                        legs=row['legs'])
            portfolio.mark_park_released(park_id, False)
            logging.info(f"[reconciler/sinopac] {root}: the {lots:+g} lots did not fill (account "
                         f"unchanged) — cleared, the next diff may send again")
        elif row.get('halted'):
            if guard.halted():
                continue
            del pending[root]
            save()
            guard.audit('parked_order_dropped', venue=venue_traits.SINOPAC, symbol=root, lots=lots,
                        legs=row['legs'])
            portfolio.mark_park_released(park_id, False)
            logging.warning(f"[reconciler/sinopac] {root}: HALT cleared with {lots:+g} parked lots still "
                            f"unexplained — dropped as the user's; entries resume")
        else:
            reads = row.setdefault('reads', [])
            if started not in reads:
                reads.append(started)
            if len(reads) < PENDING_SENT_MAX_READS:
                logging.warning(f"[reconciler/sinopac] {root}: account {net:+g} does not explain the "
                                f"{lots:+g} parked lots ({len(reads)}/{PENDING_SENT_MAX_READS} reads)")
                continue
            before = f"{expected:g} 口" if expected is not None else "不明"
            msg = _halt_words('永豐', '永豐 app ', root, lots, len(reads), before, f"{net:g} 口")
            _park_unexplained(msg, root, venue_traits.SINOPAC, park_id)
            row['halted'] = True
            save()
    _save_claimed(pending, venue_traits.SINOPAC, end_of_round=True, path=SINOPAC_PENDING_PATH,
                  save=_save_sinopac_pending)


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
        raise SinopacCacheLagError(f"永豐快照(查詢開始 {started:.0f})未晚於最後一筆下單({last:.0f})"
                                   f"加寬限——本輪跳過,等下一輪快取更新")
    if claim:
        _sinopac_claim_pending(started)
    if _ctpro_book(venue_traits.SINOPAC):
        try:
            return _ctpro_merged(venue_traits.SINOPAC, acct, started, claim)
        except acct.SnapshotLag as e:  # the worker replaced the file with a lagging read meanwhile
            raise SinopacCacheLagError(str(e)) from e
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
    _note_manual_months(venue_traits.SINOPAC, [(r['productid'], r['net']) for r in manual], by_root)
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
    try:
        row = _pending_sent(SINOPAC_PENDING_PATH).get(sym)
    except PendingUnreadable as e:
        # unknown whether lots are parked: entries wait, closes go — but for a row held here
        row = _rows_outside(SINOPAC_PENDING_PATH).get(sym) or {'legs': []}
        _note_sinopac_pending_unreadable(sym, e)
    if reduce_only and any(l.get('queued_until') or (l.get('broker_ack') and l.get('intent') == 'reduce')
                           for l in (row or {}).get('legs') or []):
        # a close 永豐 took unreported may sit queued: the worker reads the position as still held
        # and would send a second Cover beside it
        logging.info(f"[reconciler/sinopac] {sym}: close of {lots} waits — the close sent before is "
                     f"not reported yet and may be queued at the broker")
        return False
    if reduce_only and (_tw_close_held(sym, venue_traits.SINOPAC)
                        or _tw_halt_close_held(sym, venue_traits.SINOPAC)):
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
    if _ctpro_routed(venue_traits.SINOPAC):
        return _ctpro_place(venue_traits.SINOPAC, sym, lots if action == 'buy' else -lots, reduce_only)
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
    requested = lots if action == 'buy' else -lots
    try:
        result = order_sinopac.place_futures_market_order({}, sym, action, lots, intent,
                                                          book_months=months)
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
            msg = (f"SinoPac reported {got:g} lots filled on {sym}, {lots} sent. Not booked. All trading "
                   f"paused, closes and stops too. Check {sym} in the SinoPac app. Blave won't handle any "
                   f"difference. Then press Start Trading.")
        else:
            msg = (f"永豐回報 {sym} 成交 {got:g} 口，比送出的 {lots} 口多。Blave 沒有記這筆。自動下單已全部暫停，"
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
        from lib.portfolio import _record_order_error
        if park_id is False:
            msg = (f"永豐收了 {sym} {lots - got:g} 口，還沒回報成交，Blave 記不進待確認紀錄。"
                   f"{sym} 新倉先停，平倉照常。到永豐 app 核對這筆。")
        elif got:
            msg = (f"永豐只回報成交 {got:g}／{lots} 口。另外 {lots - got:g} 口有成交會自動記帳，"
                   f"沒成交會照訊號再送，不用自己補單。")
        elif reduce_only:
            msg = (f"永豐收了 {sym} {lots} 口平倉，還沒回報成交。{sym} 新倉和下一筆平倉先停，"
                   f"最多等 {QUEUED_HOLD_S // 60} 分鐘。有成交會自動記帳，沒成交會照訊號再送，不用自己補單。")
        else:
            msg = (f"永豐收了 {sym} {lots} 口，還沒回報成交。{sym} 新倉先停，平倉照常。"
                   f"有成交會自動記帳，沒成交會照訊號再送，不用自己補單。")
        extra = {'kind': KIND_NO_REPORT}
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


# venue id -> (get_positions, place_order) for every hand_wired venue in
# lib.venue_traits; tests/check_venue_traits.py pins the two in step.
_HAND_WIRED = {venue_traits.CAPITAL: (_capital_get_positions, _capital_place_order),
               venue_traits.PRESIDENT: (_president_get_positions, _president_place_order)}
# getattr: a half-updated workspace's venue_traits has no SINOPAC (nor the trait)
_SINOPAC_ID = getattr(venue_traits, 'SINOPAC', None)
if venue_traits.has(venue_of(_SINOPAC_ID), 'hand_wired'):  # on with the futures gate flip
    _HAND_WIRED[_SINOPAC_ID] = (_sinopac_get_positions, _sinopac_place_order)
# their reads take claim=True
_CLAIMS = (venue_traits.CAPITAL, venue_traits.PRESIDENT, _SINOPAC_ID)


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
    hand_wired = _hand_wired_routed()
    if hand_wired:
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
    if exchange == venue_traits.PRESIDENT and _president_login_stopped():
        # a 統一 login failed: nothing logs in until the user confirms it (lib/president_vault
        # STOP) — skip, not an order_error per leg; other venues' legs go on
        return False
    if exchange == venue_traits.CAPITAL and _capital_login_stopped():
        # 群益 answered 300/307: nothing logs in with these credentials until the user re-enters
        # the password (lib/capital_vault BLOCK) — skip like 統一's stop, other venues go on
        return False
    if _SINOPAC_ID and exchange == _SINOPAC_ID and _sinopac_login_stopped():
        # the 永豐 worker stopped on a failed login: nothing can send until the user confirms one
        return False
    if exchange == venue_traits.PRESIDENT and not _president_credentials_ready():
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
            return _hand_wired_impl(exchange)[1](symbol, signed_diff, asset_spec=asset_spec,
                                                 reduce_only=reduce_only)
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


def _halt(reason, message, retrip=False, notify=True):
    """Trip HALT once; True when this call tripped it. retrip=True rewrites the
    reason of a HALT the reconciler itself tripped (an account-guard trip: the
    user must read THIS reason before resuming, since clearing the HALT is what
    confirms the account) — never anyone else's: a user's stop (web / flatten /
    chat) keeps its source, or the platform reads it as an automatic P1.
    notify=False: the HALT itself is the notice — the platform's `halt` P1
    event carries this reason to the page, email and Telegram — so no machine
    Telegram on top (the account-changed trip; canon notifications.md)."""
    global _halt_file_seen
    keep = {}
    if guard.halted():
        info = guard.halt_info() or {}
        if not retrip or info.get('source') != 'reconciler':
            return False
        # a close-all pressed on this pause (runtime command_listener._close_all) keeps its press id:
        # the page pairs it with last_flatten.close_id
        keep = {k: info[k] for k in ('close_id', 'already_halted') if k in info}
    global _recovered_pending
    _recovered_pending = None  # this HALT is the notice: no 'trading resumed' for the outage before it
    guard.trip_halt(reason, 'reconciler', **keep)  # raises if the file did not land
    _halt_file_seen = True
    if notify:
        send_telegram(message)
    return True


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
            "kind": None}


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
    return {"since": since, "venue": doc.get('venue'), "announced": announced, "last": last,
            "announced_at": at if announced else None,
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


# CTProOwnerUnknown past this long (a lagging snapshot heals in 60 s, a broken accounts.json does not): one P1 row
CTPRO_OWNER_ROW_AFTER_S = 600
KIND_CTPRO_OWNER_UNKNOWN = 'ctpro_owner_unknown'
_ctpro_owner_unknown = {'since': None, 'row': False}


def _ctpro_owner_unknown_note(venue, now):
    """A read skipped as CTProOwnerUnknown: after CTPRO_OWNER_ROW_AFTER_S in a row, one P1 order_error row (code-auditor
    int025 P3-B) — CTPro keeps holding its last target while Blave neither claims nor closes."""
    st = _ctpro_owner_unknown
    if st['since'] is None:
        st['since'] = now
    if st['row'] or now - st['since'] < CTPRO_OWNER_ROW_AFTER_S:
        return
    st['row'] = True
    try:
        msg = ("Blave can't read the account settings file and stopped changing Taiwan index futures lots. CTPro holds the "
               "last lots, and no stop will exit." if _en() else
               '帳戶設定檔讀不到，Blave 停止改台指期口數。CTPro 照最後的口數守著，沒有停損出場。')
        _record_order_error_pf('TXF,MXF,TMF', venue, msg, {'kind': KIND_CTPRO_OWNER_UNKNOWN})
    except Exception as e:  # noqa: BLE001 — never the read's reason to fail
        st['row'] = False
        logging.warning(f"[reconciler/{venue}] CTPro owner-unknown row not written ({type(e).__name__})")


def _ctpro_owner_unknown_end():
    """The owner reads again (a good read): the clock resets and the row is released."""
    st = _ctpro_owner_unknown
    had = st['row']
    st['since'], st['row'] = None, False
    if not had:
        return
    from lib.portfolio import mark_rows_released
    try:
        mark_rows_released(lambda r: True if r.get('kind') == KIND_CTPRO_OWNER_UNKNOWN and not r.get('released') else None)
    except Exception as e:  # noqa: BLE001
        logging.warning(f"[reconciler] CTPro owner-unknown row not released ({type(e).__name__})")


def _on_read_failure(venue, exc, kind, now):
    global _consecutive_failures, _guard_due
    if isinstance(exc, CTProOwnerUnknown):
        _ctpro_owner_unknown_note(venue, now)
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
            _halt(f"the exchange rejected the API key ({venue} {code}): {why} {_BITGET_COPY_KEY}",
                  f"🚨 HALT engaged: the exchange rejected the API key ({venue} {code}): {why}, then resume")
            return
        _halt(f"the exchange rejected the API key / permission ({venue} {code})",
              f"🚨 HALT engaged: the exchange rejected the API key / permission "
              f"({venue} {code}) — fix or rebind the key, then resume")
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
        _outage.update(announced=True, venue=venue, announced_at=now)
        # kind: the latest failure's class, so the platform can word it without another machine change
        events.emit("exchange_unreachable", venue=venue, minutes=minutes,
                    code=None if code is None else str(code), kind=_outage['kind'])
    _save_outage()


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
    _ctpro_owner_unknown_end()
    if _outage['announced']:
        _recovered_pending = {"venue": _outage['venue'], "minutes": int((now - _outage['since']) // 60)}
    _consecutive_failures = 0
    _reset_outage()


SINOPAC_RECOVERED_PATH = 'state/sinopac_recovered.json'  # = lib/sinopac_worker.RECOVERED_PATH (one per machine)


def _sinopac_recovered_waiting(venue):
    """The 永豐 worker announced an outage and has read the account again (lib/sinopac_worker._note_recovered):
    its rounds here were skipped as `waiting`, so this process has no outage of its own to answer."""
    return bool(_SINOPAC_ID) and venue == _SINOPAC_ID and os.path.exists(SINOPAC_RECOVERED_PATH)


def _sinopac_recovered_adopt():
    """Take the worker's note as this read's pending exchange_recovered (sent by _recovered_send once the
    account guard passed, dropped under HALT — one outage, one notice: the note is removed here)."""
    global _recovered_pending
    try:
        doc = load_json(SINOPAC_RECOVERED_PATH)
        os.remove(SINOPAC_RECOVERED_PATH)
    except (OSError, ValueError):
        return
    if isinstance(doc, dict) and _recovered_pending is None:
        try:
            _recovered_pending = {"venue": _SINOPAC_ID, "minutes": int(doc.get("minutes") or 0)}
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


def _save_account_guard(state):
    global _account_guard
    _account_guard = state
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


def account_guard_decide(state, venue, account_id, prev_actual, target, actual, halted,
                         reset_reason=None):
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
    while last_reconcile.json still holds the pre-flatten actual."""
    state = dict(state or {})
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
        if not _halt(detail, f"🚨 HALT engaged: {detail}", retrip=True):
            send_telegram(f"⚠️ {detail}")
    _guard_due = True
    raise ReadSkipped(f"account id unverified: {detail}")


_stop_noted_round = None
_round_no = 0


def _next_round():
    global _round_no
    _round_no += 1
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
    _ctpro_tamper_round()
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
        _key_fp, _guard_due = fp, True
    sinopac_back = False
    if _SINOPAC_ID and os.path.exists(SINOPAC_RECOVERED_PATH):
        try:
            sinopac_back = _sinopac_recovered_waiting(_current_venue())
        except Exception:
            sinopac_back = False
        if sinopac_back:
            _guard_due = True  # the worker's outage: this read goes through the account guard before 'resumed'
    check = _guard_due or bool(_account_guard.get('pending')) or bool(_account_guard.get('book_hold'))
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
    if sinopac_back:
        _sinopac_recovered_adopt()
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
        guard.halted(), reset_reason=reset_reason)
    state.pop('bind_reset', None)
    if state != _account_guard or bound_reset:  # the runtime's marker lives only in the file
        _save_account_guard(state)
    _guard_due = False
    if reason:
        if fresh:
            logging.error(f"[reconciler] account guard tripped on {venue}: {reason}")
            # an account change: the HALT is the notice (platform `halt` P1 with
            # this reason) — one notice, no machine Telegram beside it
            if not _halt(reason, f"🚨 HALT engaged: {reason}", retrip=True,
                         notify=not reset_reason):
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
    (lib.venue_wiring.resize_protection). Its failures stay out of the round's."""
    try:
        if _hand_wired_routed():
            return
        from lib import venue_wiring
        fn = getattr(venue_wiring, "resize_protection", None)   # half-updated workspace
        if fn:
            fn(on_each=_progress)
    except Exception as e:
        logging.warning(f"[reconciler] stop re-size pass skipped: {e}")
    finally:
        _progress()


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
            send_telegram(f"♻️ cancelled {_swept} resting order(s) left by a previous run")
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

    _round_marker(False)
    last_mtimes = {}
    last_reconcile_at = 0.0
    last_error_notify_at = 0.0  # ERROR_NOTIFY_COOLDOWN_S 的計時起點
    _ctpro_fired = set()        # the CTPro deferrals whose round already ran (_ctpro_wake)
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
        _ctpro_tamper_poll()

        if _update_hold():
            _poll_sleep()
            continue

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
            logging.error(f"[reconciler] state scan failed: {e}")
            _poll_sleep()
            continue
        _sync_halt_flag(current_mtimes.get('__halt__', 0) or current_mtimes.get('__halt_account__', 0))
        changed = [k for k in current_mtimes if current_mtimes[k] != last_mtimes.get(k)]
        heartbeat_due = time.time() - last_reconcile_at > RECONCILE_EVERY_S
        wake_due = _entry_wake_at is not None and time.time() >= _entry_wake_at
        if wake_due:
            _entry_wake_at = None  # an entry held for the session: its round at the open, not up to a heartbeat later
        ctpro_wake, _ctpro_fired = _ctpro_wake(time.time(), _ctpro_fired)
        wake_due = wake_due or ctpro_wake or _ctpro_read_wake(time.time())

        if changed or force_next or heartbeat_due or wake_due:
            logging.info(f"State changed: {changed} — running reconciliation")
            _round_marker(True)
            _next_round()
            try:
                orders = reconcile(
                    get_positions_fn=_get_positions_guarded,
                    place_order_fn=place_order,
                    threshold=_symbol_threshold,
                    send_telegram_fn=send_telegram,
                )
                if not orders:
                    logging.info("Converged — nothing filled this round")
                # reconcile() returns only orders that actually FILLED ≥1 leg —
                # so a persistent failure does not become a 5-second retry
                # storm; failures wait for the next state change / heartbeat.
                force_next = bool(orders)
                last_mtimes = current_mtimes
                last_reconcile_at = time.time()
                _resize_protection()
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
                # 冷卻:失敗會一直失敗到有人處理,每 5 分鐘一則只是洗版。訊息寫成
                # 用戶看得懂的後果 + 原始錯誤(原本只丟 raw exception,用戶收到的是
                # "no officially-supported venue bound (keys + lib/account_*.py ...)"
                # 這種工程師黑話)。
                if time.time() - last_error_notify_at > ERROR_NOTIFY_COOLDOWN_S:
                    last_error_notify_at = time.time()
                    send_telegram(
                        "⚠️ 自動下單這一輪沒跑完，部位維持原狀，系統會繼續重試。"
                        f"錯誤持續的話這則訊息每 {ERROR_NOTIFY_COOLDOWN_S // 3600} "
                        f"小時提醒一次。\n\n原因：{_short_error(e)}")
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

        _poll_sleep()
