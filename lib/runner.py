import ast, bisect, contextlib, hashlib, io, json, logging, math, os, re, shutil, sys, tempfile, time
from pathlib import Path
try:
    import fcntl
except ImportError:  # Windows — msvcrt instead
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None
import numpy as np
import pandas as pd
try:
    from lib.accounts import platform_env
except ImportError:  # half-updated workspace (lib/accounts.py not landed): the old lib's .env entry
    def platform_env():
        from lib.venue_wiring import read_env
        return {k: v for k, v in read_env().items() if str(k).lower().startswith("blave_")}
from lib.execute import update_state, load_state, save_state
try:
    from lib.winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace
try:
    from lib.winreplace import load_json
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)
from lib.analysis import plot_pnl, plot_pnl_portfolio, precise_pnl, compute_stats, count_trades
try:
    from lib.analysis import count_round_trips
except ImportError:  # half-updated workspace (lib/analysis.py older than this runner): same definition
    def count_round_trips(position):
        side = np.sign(np.round(np.nan_to_num(np.asarray(position, dtype=float)), 4))
        return int(np.count_nonzero((side[:-1] != 0) & (side[1:] != side[:-1])))

_REPO_ROOT = Path(__file__).parent.parent

# Per-event trade log cap for a single backtest — mirrors api/openclaw/agent_strategies.py's
# TRADES_MAX_COUNT. Bounding it here too (source) rather than only on the api side means a
# live strategy's performance refresh (which rewrites its full trades history) can't grow
# past what the api will accept anyway, and it stops one dense strategy's (pre-truncation)
# trades array from blowing the api's overall report body-size check for everyone else.
TRADES_MAX_COUNT = 10000

# Caps for the PLOT_SERIES → stats.json `panes` output — mirrored server-side in
# api/openclaw/agent_strategies.py. Bounded at the source for the same reason as
# TRADES_MAX_COUNT above: a performance refresh rewrites a live strategy's stats.json, so
# an unbounded declaration would inflate every report, not just one backtest.
PANES_MAX_SERIES = 4
PANES_MAX_POINTS = 20000
PANES_NAME_MAX   = 64
PANES_PANE_MAX   = 32  # pane group id length cap
PANES_MAX_LEVELS = 4   # horizontal threshold lines per series
PANES_LEVEL_LABEL_MAX = 16
PANES_MAX_SHAPES = 2000  # entries whose drawn figure is kept in stats.json, the newest; chart/ has them all

# Cap for the stats.json `candles` output (Type A backtest OHLCV) — mirrored server-side
# in api/openclaw/agent_strategies.py. Same per-series budget as PANES_MAX_POINTS: daily
# bars = full history, 5min ≈ ten weeks — coordinated with the trades 10,000 tail window.
CANDLES_MAX_COUNT = 20000

# Full-history chart export (strategies/<name>/chart/, Type A backtest only) — the
# stats.json tails above are the first-paint payload; this is the complete version the
# workspace pulls chunk-by-chunk (api/openclaw/agent_chart_data.py). Caps mirrored there.
CHART_CHUNK_BARS = 20000
CHART_MAX_CHUNKS = 50
# Bars under 5 minutes: both readers stop loading at 500,000 bars (shell/renderer/report-trades.js
# SUB5_MAX_BARS, web workspace.html EXEC_SUB5_MAX_BARS — the third copy, another repo). The stats
# tail plus a partial newest chunk get there within 26 chunks; older ones were written and
# uploaded but never shown. tests/check_chart_export.py pins this to the shell's constant.
CHART_SUB5_MAX_CHUNKS = 26
CHART_LIVE_REFRESH_MIN_AGE = 86400  # performance-refresh rebuild throttle: at most once a day per strategy

# BLAVE_STATS_REFRESH=1 on a live run (BLAVE_MODE=live, or live inferred from the 下單設定):
# recompute the performance and rewrite stats.json — the workspace's 更新績效 button and the
# runtime's pre-report sweep (runtime/command_listener `stats_refresh`). A live tick itself
# writes state.json only: the performance block (PnL, stats, trades, panes, candles, a ~6 MB
# stats.json) was 65–90% of every tick's CPU and the reconciler needs none of it. The refresh
# is a live run in every other respect (same data path, quiet, no version, MCPT + Generated
# At carried over) and never writes state.json: it is not aligned to a bar close and has no
# freshness gate (manager/wait_for_bar.py has) — the scheduled tick alone owns the target.
STATS_REFRESH_ENV = 'BLAVE_STATS_REFRESH'
# With BLAVE_QUIET=1: lib.iterate put a version back inside an agent turn and the reply reports it,
# so its redrawn chart goes into the chat (and Telegram) like any backtest's.
PUSH_CHART_ENV = 'BLAVE_PUSH_CHART'
# The user's language for the chat chart's heading, set by the runtime per turn ('zh' / 'en'). Unset (an
# older runtime, the user's own agent over SSH) → Chinese, like the Telegram lines below.
UI_LANG_ENV = 'BLAVE_UI_LANG'



# 成交測試 tab: the same position / weights filled k bars later and at a higher per-side cost,
# through this backtest's own precise_pnl arrays. Computed only when the user asks (the tab's
# button: runtime stats_refresh with exec_test → EXEC_TEST_ENV "1"), so an agent backtest does
# not pay for it; see _exec_test_wanted. A run that does not compute it keeps the previous block
# while the code is the same (code_hash) — its Sharpe may have moved since, and the page marks
# that stale by comparing lag["0"] with the new Sharpe Ratio.
EXEC_TEST_KEY = 'exec_test'
EXEC_TEST_ENV = 'BLAVE_EXEC_TEST'
EXEC_TEST_LAGS = (0, 1, 2, 3, 5, 10)
EXEC_TEST_EXTRA_PCT = ('0.01', '0.02', '0.05', '0.1', '0.2', '0.5')

# MCPT (Monte Carlo Permutation Test) fields in stats.json — written automatically by every
# Type A backtest (see _auto_mcpt) and by lib.validation.write_mcpt_to_stats after a manual
# run. Mirrors lib.validation.MCPT_*_KEY.
MCPT_KEYS = ('MCPT p-value', 'MCPT Permutations', 'MCPT Distribution')
# Default permutation count for the automatic backtest MCPT; a strategy overrides it with
# `MCPT_N = <int>` or disables the test with `MCPT = False`. Measured 2026-09 on lib.validation
# .mcpt (pure numpy, one rolling std + n permutations of a 1D array), Apple M5, 40k bars 1h:
# n=500 0.2 s / 1000 0.3 s / 2000 0.7 s; 200k bars (5min, 2 years) n=2000 3.5 s. A 2-vCPU
# fleet VM is roughly 3–6× slower, so 2000 stays well inside the 30 s budget for a backtest
# — and matches the n the manual flow has always used, so p-values stay comparable.
MCPT_N_DEFAULT = 2000
# Runtime budget for the automatic MCPT, in bars × permutations: 200k bars × n=2000 (the
# 5min / 2-year case above, 3.5 s on M5, ≈ 10–20 s on the fleet). Fleet measurement: 1min
# bars over two years (1.05M bars) at n=2000 took 55–110 s — over the 30 s budget — so n is
# scaled down to budget // bars (never below MCPT_N_MIN, never above MCPT_N_MAX whatever
# MCPT_N says) and a warning names the original and effective n.
MCPT_BUDGET = 4e8
# MCPT_N_MIN must stay >= the library listing gate in api/openclaw/marketplace.py — whose
# own MCPT_N_MIN is the opposite thing (the minimum n a listing is ACCEPTED with), so the
# two move together despite living in different repos. With a lower floor here, every
# backtest past MCPT_BUDGET / gate bars (400k at 4e8 / 1000) silently gets an n that the
# MCPT itself is fine with but the listing rejects, and nothing in the UI says why. Cost of
# the floor is backtest time on long 1-min histories: 1.05M bars at n=1000 measured 7.6 s on
# M5 → ≈ 23–46 s on a 3–6× slower fleet VM (the n=2000 fleet figure above independently
# implies 28–55 s) — at or just over the 30 s budget for a 1-min 2-year strategy, and
# unnoticeable for anything shorter.
MCPT_N_MIN  = 1000
MCPT_N_MAX  = 20000
# Fixed seed for the automatic MCPT's permutations: the same backtest gives the same
# p-value on every run (a live tick carries it over, a re-run must not silently move it).
# Passed as a private RNG to mcpt() so the global numpy seed is untouched.
MCPT_SEED = 42
# Flat epoch-seconds key stamping when the stats were produced by an explicit backtest.
# The web compares scan.json's generated_at against it: a scan older than the last
# backtest means the parameters may have moved, so scan.current is shown as unknown.
GENERATED_AT_KEY = 'Generated At'


# One backtest per strategy at a time. A second one would overwrite the first's stats.json /
# chart / version mid-run, and an agent that lost track of a backtest it detached (nohup) in an
# earlier turn tends to start it again. The OS lock dies with its process, so a crashed run never
# leaves a stale lock; the sidecar (pid, start time) is only read to explain a refusal — a separate
# file because msvcrt locks are mandatory and a locked byte cannot be read on Windows.
BACKTEST_LOCK = '.backtest.lock'
BACKTEST_HOLDER = '.backtest.json'
_held_backtest_locks = {}   # strategy name → fd, held for the life of this process
# A restore's quiet re-run (BLAVE_QUIET=1) waits for a running backtest instead of failing: the user
# pressed 還原, and a "failed" line for a run that only had to queue would be wrong. Below the
# listener's RESTORE_RERUN_TIMEOUT_S (15 min) so the wait ends before the watcher kills the child.
QUIET_LOCK_WAIT_S = 10 * 60


def _try_lock(fd):
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        elif msvcrt is not None:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def _iterate(fn, *args):
    """lib/iterate's per-turn counters (AGENTS.md › Iteration Brakes). A workspace without lib/iterate.py
    (half-updated) counts nothing; IterateRefused, a SystemExit, is the one thing that stops a run."""
    try:
        from lib import iterate
    except ImportError:
        return None
    return getattr(iterate, fn)(*args)


def _hold_backtest_lock(name, out_dir, wait_s=0.0):
    if name in _held_backtest_locks:
        return
    fd = os.open(out_dir / BACKTEST_LOCK, os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.monotonic() + wait_s
    while not _try_lock(fd):
        if time.monotonic() < deadline:
            time.sleep(2)
            continue
        os.close(fd)
        try:
            with open(out_dir / BACKTEST_HOLDER, encoding='utf-8') as f:
                holder = json.load(f)
        except (OSError, ValueError):
            holder = {}
        raise SystemExit(
            f"❌ A backtest of {name} is already running (PID {holder.get('pid', '?')}, "
            f"started {holder.get('started', '?')}). Not starting a second one — wait for that run to "
            f"finish; do not kill it, and do not delete stats.json or versions/. If you changed the strategy "
            f"file after it started, its result is not for your code: run the backtest again once it ends.")
    _held_backtest_locks[name] = fd
    try:
        _write_json_atomic(out_dir / BACKTEST_HOLDER,
                           {'pid': os.getpid(), 'started': time.strftime('%Y-%m-%d %H:%M:%S %z')})
    except OSError as e:
        logging.warning("backtest holder note not written: %s", e)


def _carry_over(out_dir, mode):
    """Keys to carry from the existing stats.json into the one about to be rewritten.

    A performance refresh (mode != 'backtest' with STATS_REFRESH_ENV; a live tick itself
    no longer writes stats.json) rewrites the file with the SAME code and parameters, so
    the MCPT fields computed on them are still valid, and the last explicit backtest's
    'Generated At' still marks when the parameters last changed — both are read off the
    existing file and kept. An explicit backtest returns {} so the old MCPT keys are
    DROPPED (parameters may have changed) — the backtest then runs MCPT afresh itself
    (_auto_mcpt) and 'Generated At' is stamped fresh by the caller. A missing / unreadable
    / keyless old file is simply "nothing to carry" — never fatal.
    """
    if mode == 'backtest':
        return {}
    try:
        old = load_json(Path(out_dir) / 'stats.json', encoding='utf-8')
        return {k: old[k] for k in MCPT_KEYS + (GENERATED_AT_KEY,) if k in old}
    except Exception as e:  # absent on first tick, or a half-written file — carry nothing
        logging.debug("stats.json carry-over skipped: %s", e)
        return {}


def _write_json_atomic(path, obj, indent=2):
    """JSON via tmp + os.replace (same pattern as lib.param_scan.write_scan): these files
    are rewritten while the reporter reads them — stats.json on a performance refresh, the
    versions index while a backtest mints into it — and a reader landing mid-write would
    otherwise see a truncated file and drop keys for good (MCPT / Generated At carry-over,
    or the whole version list)."""
    _write_atomic(path, lambda f: json.dump(obj, f, indent=indent))


def _write_atomic(path, write):
    path = Path(path)
    tmp  = path.with_name(path.name + '.tmp')
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            write(f)
        atomic_replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


# Backtest preview: the target a live tick would hold if it ran on a backtest / performance
# refresh's last row (Type C: typec_live_state; Type A: the last signal) plus the code_hash it was
# computed with and that row's close(s). The page shows it while a strategy has no live state.json
# yet, and the save dialog turns it into shares (runtime/portfolio_reporter.backtest_previews);
# nothing trades on it, except what a signal_preview run left under SIGNAL_KEY (below).
BACKTEST_STATE_FILE = 'backtest_state.json'


def _utcnow():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _preview_row_is_live(config, src0, fetch_trims, data):
    """Is the backtest's last row the one a live tick would compute right now? Not when
    align_feed cut the fetch's tail (live waits for that row — fetch_trims None = not recorded,
    same), or the scheduler would not compute on this data yet (lib.bar_ready.computes_now: a
    member one bar behind inside its grace, a member with no data at all). A member stuck for
    days is no reason: live computes without it too, and both rows carry it as NaN."""
    if src0 is None or fetch_trims is None or fetch_trims:
        return False
    from lib.bar_ready import computes_now, expected_closed_bar_open
    from lib.data import tw_not_trading
    interval, now = config.get('INTERVAL', '1h'), _utcnow()
    inactive = (tw_not_trading(data[0].columns, expected_closed_bar_open(interval, now).strftime('%Y-%m-%d'))
                if isinstance(data, tuple) else ())
    return bool(computes_now(data, interval, now, inactive))


def _typec_preview(weights, price_df, config, src0, fetch_trims, data):
    """The Type C preview (typec_live_state + code_hash + `closes`, the last row's close per
    held symbol), or None when that row is not the live one (_preview_row_is_live)."""
    try:
        if not _preview_row_is_live(config, src0, fetch_trims, data):
            return None
        from lib.strategy import code_hash
        out = typec_live_state(weights, price_df, market=config.get('MARKET', 'swap'))
        last = price_df['close'].iloc[-1]
        closes = {}
        for col, px in zip(price_df['close'].columns, last.to_numpy(dtype=float)):
            sym = str(col).replace('-', '').upper()
            if out['weights'].get(sym) and math.isfinite(px) and px > 0:
                closes[sym] = float(px)
        out['closes'] = closes
    except Exception as e:
        logging.warning("backtest preview skipped: %s", e)
        return None
    out['code_hash'] = code_hash(src0)
    return out


def _typea_preview(signals, df, config, src0, fetch_trims, data):
    """The Type A preview: the position a live tick would write from the last bar (the same
    ffill as the live path, before clamp_spot — live clamps the NET spot target in
    lib/portfolio), that bar's label and close, and code_hash. None when the row is not the live
    one (_preview_row_is_live)."""
    try:
        if df.empty or not _preview_row_is_live(config, src0, fetch_trims, data):
            return None
        from lib.strategy import code_hash
        pos = float(signals.reindex(df.index).ffill().fillna(0).iloc[-1])
        close = float(df['Close'].iloc[-1])
        if not (math.isfinite(pos) and math.isfinite(close) and close > 0):
            return None
        return {'type': 'signal', 'symbol': config.get('SYMBOL', ''),
                'market': config.get('MARKET', 'swap'), 'position': pos,
                'bar_at': int(pd.Timestamp(df.index[-1]).timestamp()), 'close': close,
                'updated_at': int(time.time()), 'code_hash': code_hash(src0)}
    except Exception as e:
        logging.warning("backtest preview skipped: %s", e)
        return None


# `signal_preview` (runtime command_listener): the live tick up to its save. What it would have
# saved as state.json goes under SIGNAL_KEY of the preview file instead, with this variable's
# value, the runtime's fingerprint of the code / data source it started the run with. A later
# backtest rewrites the file without the key.
SIGNAL_PREVIEW_ENV = 'BLAVE_SIGNAL_PREVIEW'
SIGNAL_KEY = 'signal'


def _signal_run(mode, refresh):
    return bool(mode == 'live' and not refresh and os.environ.get(SIGNAL_PREVIEW_ENV))


def _write_signal_preview(out_dir, preview, state, src0):
    """The end of a signal_preview run. No preview (the scheduler would not compute on this data
    yet, _preview_row_is_live) = nothing marked; the runtime reads that as BAR_NOT_READY."""
    if preview is not None:
        preview = {**preview, SIGNAL_KEY: {'basis': os.environ.get(SIGNAL_PREVIEW_ENV),
                                           'at': int(time.time()), 'state': state}}
    _write_preview(out_dir, preview, src0)


def _write_preview(out_dir, preview, src0):
    """backtest_state.json ← preview. None (this run's last row is not the live one) removes an
    older file of other code; one of the same code stays — an earlier bar of this strategy, which
    the save dialog still prices from and the reporter marks `latest: false` (a Taiwan daily
    re-run during the session is never computable, and would otherwise wipe the only preview).
    Never fails the run."""
    path = Path(out_dir) / BACKTEST_STATE_FILE
    try:
        if preview is not None:
            _write_json_atomic(path, preview)
            return
        from lib.strategy import hash_matches
        try:
            with open(path, encoding='utf-8') as f:
                kept = json.load(f).get('code_hash')
        except (OSError, ValueError, AttributeError):
            kept = None
        if src0 is None or not hash_matches(src0, kept):
            path.unlink(missing_ok=True)
    except Exception as e:
        logging.warning("backtest preview not written: %s", e)


def _write_stats(out_dir, stats):
    # indent=2 / json.dump run the pure-Python encoder; compact json.dumps takes the C one. One
    # top-level key per line keeps `grep '"Benchmark Return'` / `head` to a line, not the curve.
    # dumps({k: v})[1:-1] rather than dumps(k) so non-str keys coerce exactly as json.dump does.
    body = '{\n' + ',\n'.join(json.dumps({k: v})[1:-1] for k, v in stats.items()) + '\n}\n'
    return _write_atomic(Path(out_dir) / 'stats.json', lambda f: f.write(body))


def _mcpt_n_effective(n_perm, bars):
    """Permutation count actually run: MCPT_N (or the default) scaled down to fit
    MCPT_BUDGET bars × permutations, capped at MCPT_N_MAX. MCPT_N_MIN floors the budget
    term only, so a result below MCPT_N_MIN can only have come from MCPT_N itself."""
    n_eff = min(int(n_perm), MCPT_N_MAX, max(MCPT_N_MIN, int(MCPT_BUDGET // max(int(bars), 1))))
    if n_eff < n_perm:
        # No action asked for: the floor keeps n_eff listable, so the only thing the reader
        # needs is why their p-value was computed on fewer permutations than they asked for.
        logging.warning("MCPT permutations reduced %d → %d: %d bars × n must stay under "
                        "%.0e to keep the backtest inside its runtime budget. The p-value "
                        "is still valid and n never drops below %d, the library listing "
                        "minimum — nothing to fix.",
                        n_perm, n_eff, bars, MCPT_BUDGET, MCPT_N_MIN)
    if n_eff < MCPT_N_MIN:
        # Unreachable from the budget term (that one is floored at MCPT_N_MIN), so this is
        # MCPT_N deliberately set below the listing gate. Kept as asked — raising an author's
        # own number silently would be worse than an n that cannot be listed — but said out
        # loud now rather than at submission time, which is the only place it used to surface.
        # warning, not info: info survives only while run()'s basicConfig actually took effect
        # (it is a no-op once root carries any handler, and root defaults to WARNING), and of
        # the two lines here this is the one with something to act on.
        logging.warning("MCPT n=%d is below %d, the minimum the strategy library accepts for "
                        "a listing. Kept as set: MCPT_N is the strategy's own choice and the "
                        "p-value is valid to read on its own. To make it listable, set "
                        "MCPT_N to %d or more and re-run — and if this strategy is not for "
                        "the library, leaving it is fine.",
                        n_eff, MCPT_N_MIN, MCPT_N_MIN)
    return n_eff


def _auto_mcpt(config, close_v, pos, index, fee, n_trades):
    """Type A backtest: run lib.validation.mcpt on the backtest's own close / position and
    return the three MCPT stats.json fields (see lib.validation.mcpt_stats_fields), or {}.

    `MCPT = False` in the strategy skips it; `MCPT_N` overrides the permutation count
    (default MCPT_N_DEFAULT, scaled to the runtime budget — see _mcpt_n_effective).
    periods_per_year comes from the data's real date span (same figure compute_stats
    annualizes with), fee from FEE, vol_window = one month of bars (ppy / 12, at least 20:
    1h crypto → 730 ≈ the lib default 720, daily → 21); max_lev / target_vol stay at the
    lib defaults. Permutations use a private RNG seeded with MCPT_SEED (reproducible,
    global seed untouched). Never raises: a strategy that never traded, too-short data, a
    stale lib/validation.py or any other failure logs a warning and the backtest ships
    every other stat as before — MCPT is an extra, not a gate. A sound p-value whose
    histogram came out unusable (edges collapsed) is written without the Distribution.

    Type C (portfolio) does NOT get an automatic MCPT: mcpt() permutes ONE forward-return
    series against ONE position series, and a portfolio has k of each. Collapsing the
    portfolio into a single return series and permuting that would be a bootstrap of the
    strategy's own realized returns — exactly the substitute AGENTS.md forbids, because it
    answers a different question. Until mcpt() grows a multi-asset variant, Type C stays
    manual/unavailable rather than faked.
    """
    if config.get('MCPT', True) is False:
        logging.info("MCPT skipped: strategy sets MCPT = False")
        return {}
    if n_trades == 0:
        logging.warning("MCPT skipped: 0 trades — no position to test")
        return {}
    try:
        from lib.validation import mcpt, mcpt_stats_fields, MCPT_P_KEY, MCPT_N_KEY
        from lib.analysis import periods_per_year
    except ImportError as e:  # stale lib on this workspace — fail open, keep the backtest
        logging.warning("MCPT skipped: lib is stale (%s)", e)
        return {}
    try:
        n_perm = int(config.get('MCPT_N', MCPT_N_DEFAULT))
        if n_perm <= 0:
            raise ValueError(f"MCPT_N must be a positive int, got {n_perm}")
        n_eff = _mcpt_n_effective(n_perm, len(close_v))
        ppy = periods_per_year(index, len(close_v))
        vol_window = max(20, int(round(ppy / 12)))
        actual, p_value, dist = mcpt(close_v, pos, n=n_eff, fee=fee, periods_per_year=ppy,
                                     vol_window=vol_window, rng=np.random.default_rng(MCPT_SEED))
    except Exception as e:
        logging.warning("MCPT failed (backtest stats still written without it): %s", e)
        return {}
    try:
        return mcpt_stats_fields(actual, p_value, dist)
    except Exception as e:
        # The histogram is a picture; the p-value is the result. When only the picture is
        # unusable (edges collapsed after rounding) keep p + n, same shape as a manual
        # write_mcpt_to_stats without dist. A non-finite actual / p / dist means the test
        # itself is unusable → no key at all (the api ingests with allow_nan=False).
        dist_arr = np.asarray(dist, dtype=float).ravel()
        try:
            p_ok = np.isfinite(float(actual)) and np.isfinite(float(p_value)) and 0.0 <= float(p_value) <= 1.0
        except (TypeError, ValueError):
            p_ok = False
        if p_ok and dist_arr.size and np.isfinite(dist_arr).all():
            logging.warning("MCPT Distribution dropped (%s); p-value still written", e)
            return {MCPT_P_KEY: round(float(p_value), 4), MCPT_N_KEY: int(dist_arr.size)}
        logging.warning("MCPT failed (backtest stats still written without it): %s", e)
        return {}


def _round4(x):
    x = float(x)
    return None if math.isnan(x) or math.isinf(x) else round(x, 4)


def _lagged(w_curr, exec_shifted, k):
    """w_curr held k bars later. Bars precise_pnl prices at the signal bar's close
    (exec_shifted: settlement / exec_at_close) keep their own weight: a TAIFEX contract is
    settled at 13:30 however late the bot is, so a lag must never carry a position across
    the unadjusted roll gap. Cost of the one rule: a settlement bar's intraday leg stays
    flat too (one w_curr per bar cannot hold 0 overnight and a position intraday)."""
    if k == 0:
        return w_curr
    out = np.zeros_like(w_curr)
    out[k:] = w_curr[:-k]
    out[exec_shifted] = w_curr[exec_shifted]
    return out


def _exec_cell(close_v, open_v, w_curr, exec_shifted, fee, index):
    w_prev = np.zeros_like(w_curr)
    w_prev[1:] = w_curr[:-1]        # = the backtest's w_prev: pos[t-2] == w_curr[t-1]
    pf_ret, _, delta_w, _ = precise_pnl(close_v, open_v, w_curr, w_prev, exec_shifted, fee)
    sharpe, _, _, mdd, ann = compute_stats(pf_ret, index)
    return [_round4(sharpe), _round4(ann * 100), _round4(-abs(mdd) * 100)], pf_ret, delta_w


def _exec_test(close_v, open_v, w_curr, exec_shifted, fee, index):
    """stats.json `exec_test` from the arrays the backtest just passed to precise_pnl, so
    lag["0"] is the backtest's own Sharpe / MDD bit for bit. Never raises: the tab is an
    extra, not part of the backtest."""
    try:
        lag = {str(k): _exec_cell(close_v, open_v, _lagged(w_curr, exec_shifted, k),
                                  exec_shifted, fee, index)[0] for k in EXEC_TEST_LAGS}
        close_fill = _exec_cell(close_v, open_v, w_curr, np.ones_like(exec_shifted), fee, index)[0]
        free, gross, delta_w = _exec_cell(close_v, open_v, w_curr, exec_shifted, 0.0, index)
        cost = {'free': free}
        for x in EXEC_TEST_EXTRA_PCT:
            cost[x] = _exec_cell(close_v, open_v, w_curr, exec_shifted, fee + float(x) / 100, index)[0]
        abs_dw = np.abs(np.nan_to_num(delta_w))
        if abs_dw.ndim > 1:
            abs_dw = abs_dw.sum(axis=1)
        sum_dw, gross_sum = float(abs_dw.sum()), float(np.nan_to_num(gross).sum())
        years = (index[-1] - index[0]).days / 365.25 if len(index) > 1 else 0.0
        return {
            'lag': lag,
            'close_fill': close_fill,
            'cost': cost,
            'fee_per_side_pct': _round4(fee * 100),
            'breakeven_pct_per_side': _round4(gross_sum / sum_dw * 100)
                                      if sum_dw > 0 and gross_sum > 0 else None,
            'turnover_per_year': _round4(sum_dw / years) if years > 0 else None,
            'position_changes': int(np.count_nonzero(np.round(abs_dw, 4))),
        }
    except Exception as e:
        logging.warning("exec_test skipped (backtest stats still written without it): %s", e)
        return None


def _exec_test_wanted(mode, refresh):
    """Spec lag-test-tab §4: only a performance refresh computes the grid — the live refresh
    (`refresh`) or the undeployed strategy's quiet backtest (BLAVE_QUIET=1) — and only when the
    runtime asked ("1") or said nothing: an old runtime never sets EXEC_TEST_ENV and its 更新績效
    must still fill the tab. A current runtime sets "0" on every other strategy subprocess."""
    if not (refresh or (mode == 'backtest' and os.environ.get('BLAVE_QUIET') == '1')):
        return False
    return os.environ.get(EXEC_TEST_ENV) in (None, '1')


def _exec_test_stamped(grid, src0):
    """The freshly computed block plus the code_hash it was computed on (what _exec_test_kept
    compares); no source to hash → no code_hash, and the next run that skips the grid drops it."""
    if grid and src0 is not None:
        from lib.strategy import code_hash
        grid['code_hash'] = code_hash(src0)
    return grid


def _exec_test_kept(out_dir, src0):
    """The previous stats.json's exec_test when it was computed on this very code, else None.
    Not _carry_over: that drops everything on a backtest, and the undeployed refresh IS one."""
    if src0 is None:
        return None
    try:
        old = load_json(Path(out_dir) / 'stats.json', encoding='utf-8').get(EXEC_TEST_KEY)
    except Exception as e:  # no file yet, or a half-written one — nothing to keep
        logging.debug("exec_test carry-over skipped: %s", e)
        return None
    from lib.strategy import hash_matches
    if isinstance(old, dict) and hash_matches(src0, old.get('code_hash')):
        return old
    return None


def _keep_exec_test(stats, out_dir, src0):
    """Not computed this run, or the requested compute failed: keep the same-code block from the
    file about to be replaced. Read under the results lock, right before the write — read any
    earlier and a refresh that landed meanwhile (MCPT takes tens of seconds) is written back over."""
    if EXEC_TEST_KEY not in stats:
        kept = _exec_test_kept(out_dir, src0)
        if kept:
            stats[EXEC_TEST_KEY] = kept


def _build_levels(raw):
    """opts["levels"] → stats.json panes[].levels (horizontal threshold lines).

    Accepts {label: value} or [value, ...]. Non-finite / non-numeric values are
    skipped (not the whole declaration), labels are truncated, first 4 kept. A
    sentinel "disabled" threshold (e.g. -1e9) is the author's to leave out — the
    runner does not guess which values are off-scale.
    """
    if isinstance(raw, dict):
        items = [(k, v) for k, v in raw.items()]
    elif isinstance(raw, (list, tuple)):
        items = [(None, v) for v in raw]
    else:
        return []
    levels = []
    for label, v in items:
        if len(levels) >= PANES_MAX_LEVELS:
            break
        if isinstance(v, bool):
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(fv):
            continue
        lvl = {'value': round(fv, 6)}
        if isinstance(label, str) and label.strip():
            lvl['label'] = label[:PANES_LEVEL_LABEL_MAX]
        levels.append(lvl)
    return levels


def _build_breaks(piece, series, df):
    """Timestamps of the points of `series` that begin a line of their own: `piece` changed since the bar before, or that
    bar had no value. None without a usable `piece`."""
    if isinstance(piece, str):
        piece = df[piece] if piece in df.columns else None
    if not isinstance(piece, pd.Series):
        return None
    has = np.isfinite(pd.to_numeric(series, errors='coerce').to_numpy(float))
    ids = piece.reindex(df.index).to_numpy()
    new = np.append(True, (ids[1:] != ids[:-1]) | ~has[:-1])
    return _index_ts(df.index[np.flatnonzero(has & new)])


def _figure_name(config):
    """The key of what the entry line of a strategy built from a drawing is (`lib.drawings.figure_name`), None when there is none."""
    if not config.get('DRAWING'):
        return None
    if _drawn_kind(config) == 'mark':
        return 'mark'
    try:
        from lib.drawings import figure_name
        return figure_name(config)
    except Exception as e:      # a name less on the chart
        logging.warning("the figure has no name: %s", e)
        return None


def _mark_shapes(config, data, signals):
    """`_entry_shapes` of a strategy built from marks (arrows, circles, vertical lines): one short stroke over the bar of every entry signal. 'own'
    on the entry at each bar the user marked, one bar off at most (as `lib.drawings._facts` looks), the stroke over their bar; none there → the
    newest marked bar comes last, 'live': 'mark' ('mark down': it only sells short), 'others': True when the position was held on that bar. None when the drawing is no mark."""
    if _drawn_kind(config) != 'mark' or not isinstance(data, pd.DataFrame) or 'LINE' in data.columns or not isinstance(signals, pd.Series):
        return None
    try:
        from lib.drawings import _naive, _positions, _usual, noted
        name = config['DRAWING']
        points = noted(name[0] if isinstance(name, (list, tuple)) else name)['points']
        marked = sorted({i for i, _ in _positions(_naive(data), points) if 0 <= i < len(data)})
        sign = np.sign(signals.reindex(data.index).ffill().fillna(0.0).to_numpy(float))
        into = np.flatnonzero((sign != 0) & (sign != np.append(0.0, sign[:-1]))).tolist()
        ts, high, low, room = _index_ts(data.index), data['High'].to_numpy(float), data['Low'].to_numpy(float), np.nan_to_num(_usual(data)) / 2

        def over(i):
            return [[[ts[i], round(float(high[i] + room[i]), 6)], [ts[i], round(float(low[i] - room[i]), 6)]]]

        mine = {}      # entry signal → the mark it is at; the nearest one, two as near: the earlier, which is filled on the marked bar
        for q in marked:
            near = [i for i in into if abs(q - i) <= 1]
            if near:
                mine[min(near, key=lambda i: (abs(q - i), i))] = q
        out = [{'at': ts[i], 'lines': over(mine.get(i, i)), **({'own': True} if i in mine else {})} for i in into]
        if marked and not mine:
            i = marked[-1]
            out.append({'at': ts[i], 'lines': over(i), 'live': 'mark down' if sign.min(initial=0) < 0 == sign.max(initial=0) else 'mark', 'of': 'mark', **({'others': True} if sign[i] else {})})
        return out
    except Exception as e:      # the picture is an extra
        logging.warning("marked bars skipped: %s", e)
        return None


def _mark_pane(shapes, df, capped):
    """The pane that carries `_mark_shapes`: one point only, there is no line; a reader that knows no shapes drops it."""
    first, last = int(df.index[0].timestamp()), int(df.index[-1].timestamp())
    kept = [q for q in shapes if first <= q['at'] <= last][-PANES_MAX_SHAPES if capped else 0:]
    return kept and {'name': 'Marked bars', 'overlay': True, 'points': [kept[-1]['lines'][0][0]], 'breaks': [], 'shapes': kept, 'figure': 'mark'}


def _entry_shapes(config, data, signals):
    """What a strategy built from a drawing had drawn at each entry → [{'at': ts of the entry signal's bar, 'lines': [[[ts, price], ...], ...]}],
    'own': True on the one at the stretch the user drew; no entry there → the rule's own figure of that stretch comes last: the one it has on the
    last bar, still unbroken, or with 'past': True the one it had and left. Its 'live': what it waits for ('break' | 'break down' | 'bounce'),
    'of': the kind of drawing, 'others': True when it got in on other lines meanwhile, 'crossed': True when price closed past the user's line, or
    was at it when the rule waits for that. Both: 'off': True when the lines differ from theirs to the eye (`off_theirs`): the chart does not write "yours". A rule that is not like the drawing (`tell`: NOT ALIKE) has none of these. For the pane of its LINE column. Worked out after the signals, on bars they are done with: the figure is drawn back to its first turn,
    where nobody knew it yet, so it is never a column of the df. None for every other strategy. `data` is what fetch_data gave, before WARMUP is cut."""
    if not config.get('DRAWING') or not isinstance(data, pd.DataFrame) or 'LINE' not in data.columns or not isinstance(signals, pd.Series):
        return _mark_shapes(config, data, signals) if config.get('DRAWING') else None
    try:
        from lib.drawings import entry_shapes, noted, off_theirs, theirs
        got, ts = entry_shapes(data, signals, config), _index_ts(data.index)
        name = config['DRAWING']
        which = got_it = rec = None
        off = {}
        try:
            rec = noted(name[0] if isinstance(name, (list, tuple)) else name)
            which, got_it = theirs(data, signals, config, rec, got) if got is not None else (None, None)
            off = {'off': True} if which and off_theirs(data, config, rec, got[got_it] if which == 'own' else got_it) else {}
        except Exception as e:      # which one is theirs is not known: the entries still have their figures
            logging.warning("the user's own stretch not looked for: %s", e)
        marks = [{'own': True, **off} if (which, got_it) == ('own', n) else {} for n in range(len(got or []))]
        if which in ('live', 'past'):
            marks.append({'live': got_it['waits'] + (' down' if got_it['down'] else ''), 'of': rec['kind'], **{k: True for k in ('others', 'crossed', 'newer', 'near') if got_it.get(k)}, **({'past': True} if which == 'past' else {}), **off})
            got = got + [got_it]
        return got and [{'at': ts[q['at']], 'lines': [[[ts[max(0, i)], round(float(v), 6)] for i, v in line] for line in q['lines']], **mark}
                        for q, mark in zip(got, marks)]
    except Exception as e:      # the picture is an extra; the lines of the column are still there
        logging.warning("entry shapes skipped: %s", e)
        return None


def _chart_opens_on(shapes, trades, candles, interval, another=False, unseen=None):
    """What the trade chart shows first, for the agent that writes the reply; None = there is no chart. shapes: the ones of `_entry_shapes`;
    trades, candles: as stats.json has them, the newest only. another: the reply opens with the line the rule goes by now, not to be said twice. unseen: `lib.drawings.compare`'s. report-trades.js opens by the same rule (openingTrack, liveShape)."""
    own, live = (next((q for q in reversed(shapes) if q.get(k)), None) for k in ('own', 'live'))

    def said(zh, en):
        return f"\n  THE REPLY SAYS THIS TOO, word for word, at the end of what it did, for a later version as well:\n  {zh}\n  {en}"

    def waiting():
        if live['live'].startswith('mark'):
            return ('The rule did not get in there' + (': it was in a trade from an earlier entry' if live.get('others') else '') +
                    '. Say none of this on your own; they ask → answer with these facts.')
        since = ' and has gone by newer ones since' if live.get('newer') else '; it has had none since'
        if live.get('past') and live.get('near'):      # the chart shows that entry
            return (f'The rule had that figure{since}. It got in on a line almost the same as theirs, from other highs or lows: never say that it did not get in there. '
                    'Say none of this on your own; they ask → answer with these facts.')
        if live.get('past') and live.get('crossed') and live.get('others'):      # it may have been in a trade of another line when price got there
            return (f'The rule had that figure{since}; price got to that line, or closed past theirs, with no entry on it: the rule trades one line at a time. '
                    'Say none of this on your own; they ask → answer with these facts.')
        if live.get('past'):
            return (f'The rule had that figure, got no entry on it{since}. Never say that theirs has not broken out.' +
                    (said('規則用過你畫的這一段，但沒有照它進場，後來換成新的了。', 'The rule had the pattern you drew, never entered on it, then moved to a newer one.') if live.get('newer') and not another else
                     said('規則用過你畫的這一段，但沒有照它進場。', 'The rule had the pattern you drew, but never entered on it.')))
        if live.get('others') or live.get('crossed'):
            at = 'was at' if live['live'].startswith('bounce') else 'closed past'
            return ((f'Price {at} their line in between; the rule has had no entry on this line yet' if live.get('crossed') else 'Their line is not broken yet') +
                    ('; an entry on the chart over that stretch, or a position held now, is on other lines of the rule' if live.get('others') else '') +
                    '. Say none of this on your own, nor that there is no entry, nor that theirs has not broken out; they ask → answer with these facts.')
        if live['live'].startswith('bounce'):
            if live.get('of') in ('box', 'fib', 'zone'):      # not one line
                return said('價格還沒回到進場價位，所以還沒有進場。', "Price hasn't come back to the entry level yet, so there's no entry there.")
            return said('價格還沒再碰到你畫的線，所以還沒有進場。', "Price hasn't come back to the line you drew yet, so there's no entry there.")
        zh, en = ('跌破', 'broken down') if live['live'] == 'break down' else ('突破', 'broken out')
        return said(f'你畫的這一段還沒{zh}，所以還沒有進場。', f"The pattern you drew hasn't {en} yet, so there's no entry there.")

    if not trades:
        return '  0 trades: the report has no trade chart, do not mention one.' + ((' ' if live.get('past') or live['live'].startswith('mark') else ' The rule has the figure the user drew now, with no entry in it. ') + waiting() if live else '') if shapes else None
    if not candles:
        return None
    bars, last = [q[0] for q in candles], candles[-1][0]
    kept = [q for q in shapes if q['at'] >= bars[0]][-PANES_MAX_SHAPES:]

    def filled(q):
        """The bar its trade was filled on, that of the signal or the next one, as the list under the chart has it, never the exit before it; None = not filled."""
        till = bars[min(bisect.bisect_right(bars, q['at']), len(bars) - 1)]
        return next((x['ts'] for x in trades if q['at'] <= x['ts'] <= till and x.get('position', 1)), None)

    def when(ts):
        if str(interval)[-1:] in 'dDwWM':
            return f"{pd.Timestamp(ts, unit='s') + pd.Timedelta(hours=8):%Y-%m-%d}"      # report-trades.js › DAY_TZ_SHIFT
        return time.strftime('%Y-%m-%d %H:%M (UTC%z)', time.localtime(ts))

    stroke = own['lines'][0] if own in kept and own.get('lines') else None
    if stroke and stroke[0][0] == stroke[-1][0]:      # over one bar: marks
        return f"  The trade chart opens on the bar the user marked, {when(stroke[0][0])}, and the rule's entry there" + (f', filled {when(filled(own))}.' if filled(own) else ', not filled yet.')
    if live in kept and live['live'].startswith('mark'):
        return f"  The trade chart opens on the bar the user marked, {when(live['at'])}. " + waiting()
    if own in kept and filled(own):
        return f'  The trade chart opens on the entry at the stretch the user drew, filled {when(filled(own))}.'
    if own in kept and own['at'] == last:
        return '  The trade chart opens on the stretch the user drew: its entry signal came on the last bar and is not filled yet.'
    if live in kept and live.get('past'):
        return f"  The trade chart opens on the stretch the user drew, up to {when(live['at'])}. The lines are the rule's, not the user's own. " + waiting()
    if live in kept:
        return "  The trade chart opens on the stretch the user drew: the rule has that figure there now, with no entry on it yet. The lines are the rule's, not the user's own. " + waiting()
    at = next((filled(q) for q in reversed(kept) if filled(q)), None)
    if unseen == 'near' and not own:      # its arrow would speak against it
        why = 'an entry is on a line almost the same as theirs: never say that the rule did not get in there'
    else:
        why = ('the rule did get in at the stretch the user drew, but earlier than what the chart holds when it opens' if own else
           'the rule did not get in on the figure the user drew, and does not have it unbroken now')
    return f"  The trade chart opens on the latest {'entry, filled ' + when(at) if at else 'trades'} ({why}: never say this one is theirs, nor that theirs has not broken out yet)." + (
        said('規則用過你畫的這一段，但沒有照它進場。', 'The rule had the pattern you drew, but never entered on it.') if unseen == 'had' and not own else '')


def _drawn_kind(config):
    """The kind of drawing the strategy was built from, None = not known here."""
    try:
        from lib.drawings import noted
        name = config['DRAWING']
        return (noted(name[0] if isinstance(name, (list, tuple)) else name) or {}).get('kind')
    except Exception:      # a word for the reply, never a reason to stop
        return None


def _for_the_reply(ret, bench, first, last, rounds, marks=False, later=False):
    """The numbers of a strategy built from a drawing as its reply gives them; the lines above them are for the agent.
    marks: arrows, circles or vertical lines at bars: they marked places, they drew no line. later: not the first version."""
    way = lambda v: ('made ' if round(v) >= 0 else 'lost ') + _pct_text(abs(v))
    few = f'"only {rounds} round trips"' if rounds < 30 else 'nothing about how many trades there were, not that they are enough either'
    day = lambda s: re.sub(r'-0?', '/', s)      # 2021/1/4, as the reply writes a date
    return (f'  FOR THE REPLY: {day(first)} to {day(last)}, {way(ret)}, buy-and-hold {way(bench)}; {few}. '
            'Whole percents, as here. Only for you, never in it unless they ask: Sharpe, MDD, cost, p-value, position changes'
            f'{", round trips" if rounds >= 30 else ""}. It ends with the doubt and the one question, buttons too.' +
            (' That is the reply on the version as drawn; on one made after it, by references/drawn-lines.md › After Iterating instead: Sharpe, MDD and round trips are in it.' if later else '') +
            ('\n  It opens 「照你標記的位置測，」 / "Tested at the kind of place you marked, ", never 「照你這種畫法」.' if marks else ''))


def _build_panes(plot_series, df, max_points=PANES_MAX_POINTS, shapes=None, figure=None):
    """PLOT_SERIES declaration → stats.json `panes` (workspace indicator overlay).

    plot_series is a dict of display name → spec, where spec is one of:
      "col"                              — column of the backtest df (sub-pane)
      pd.Series                          — reindexed to the df (sub-pane)
      ("col" | pd.Series, {"overlay": True})  — drawn on the price chart instead
      ("col" | pd.Series, {"pane": "<group>"}) — series sharing a group id render in
                                          one sub-pane (e.g. MACD + its signal line)
      ("col" | pd.Series, {"levels": {...} | [...]}) — horizontal threshold lines
                                          in that series' pane (see _build_levels)
      ("col" | pd.Series, {"piece": "col" | pd.Series}) — not one curve but separate lines: a new
                                          one starts where `piece` changes and after a gap. Written as
                                          `breaks`: the timestamps of the points that start one

    shapes: `_entry_shapes`'s, put on the pane of the LINE column: a chart that knows them draws these in place of its points.
    figure: `_figure_name`'s, beside them.

    Timestamps use the same basis as trades[].ts (df.index[t].timestamp()) so the
    frontend aligns both against one axis. Non-finite points are skipped rather
    than zero-filled — a gap is honest, a fake 0 draws a misleading spike.
    """
    panes, plot_series = [], plot_series if isinstance(plot_series, dict) else {}
    for name, spec in plot_series.items():
        if len(panes) >= PANES_MAX_SERIES:
            break
        opts, drawn = {}, None
        if isinstance(spec, tuple) and spec:
            opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
            spec = spec[0]
        if isinstance(spec, str):
            if spec not in df.columns:
                continue
            series, drawn = df[spec], shapes if spec == 'LINE' else None
        elif isinstance(spec, pd.Series):
            series = spec.reindex(df.index)
        else:
            continue
        values = series.to_numpy()
        fast = None
        if not max_points and values.dtype.kind in 'biufO':  # datetimes/complex: numpy would cast what float() refuses
            # full history (the chart export): column-wise when the whole series converts —
            # numpy's object→float is the same float() per element; one that doesn't
            # (a stray string) goes the per-element way below
            try:
                fast = np.asarray(values, dtype=float)
            except (TypeError, ValueError):
                fast = None
        if fast is not None:
            keep = np.flatnonzero(np.isfinite(fast))
            points = [[t, round(v, 6)] for t, v in zip(_index_ts(df.index[keep]), fast[keep].tolist())]
        else:
            # Capped: walk back from the end and stop at the cap instead of formatting years
            # of 1m bars only to keep the tail. Per-element float() because values may be object.
            if max_points:
                rows = zip(values[::-1], df.index[::-1])
            else:
                rows = zip(values, df.index)
            points = []
            for v, t in rows:
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(fv):
                    continue
                points.append([int(t.timestamp()), round(fv, 6)])
                if max_points and len(points) == max_points:
                    break
        if not points:
            continue
        if max_points:
            points.reverse()  # tail — same convention as trades
        entry = {
            'name':    str(name)[:PANES_NAME_MAX],
            'overlay': bool(opts.get('overlay', False)),
            'points':  points,
        }
        pane = opts.get('pane')
        if isinstance(pane, str) and pane.strip() and len(pane) <= PANES_PANE_MAX:
            entry['pane'] = pane
        breaks = _build_breaks(opts.get('piece'), series, df)
        if breaks:
            entry['breaks'] = [t for t in breaks if t >= points[0][0]]
        if drawn is not None:       # [] = it never got in: nothing to draw
            first = int(df.index[0].timestamp())
            entry['shapes'] = [q for q in drawn if q['at'] >= first][-PANES_MAX_SHAPES if max_points else 0:]
            if figure:
                entry['figure'] = figure
        levels = _build_levels(opts.get('levels'))
        if levels:  # optional field — absent (not empty) when nothing is declared/valid
            entry['levels'] = levels
        panes.append(entry)
    if figure == 'mark' and shapes and len(panes) < PANES_MAX_SERIES and not any('shapes' in p for p in panes):
        pane = _mark_pane(shapes, df, max_points)
        panes += [pane] if pane else []
    return panes


def _build_candles(df, max_count=CANDLES_MAX_COUNT):
    """Backtest df → stats.json `candles`: [[ts, open, high, low, close, volume], ...].

    The exact bars the backtest computed on (post-warmup, post-filter slice — the same
    df trades/panes are built from), so the frontend chart draws what the stats actually
    saw instead of re-fetching a kline endpoint that can diverge (adjusted stock prices,
    stitched futures contracts, warmup slicing). Same ts basis as trades[].ts and
    panes[].points. Bars with a non-finite/non-positive OHLC value are skipped — a gap
    is honest, a fake bar isn't. Volume is null when the df has no Volume column;
    a non-finite volume on an otherwise good bar also drops the bar.
    """
    cols = ('Open', 'High', 'Low', 'Close')
    if not all(c in df.columns for c in cols):
        return []
    try:
        o, h, l, c = (df[col].to_numpy(dtype=float) for col in cols)
        vol = df['Volume'].to_numpy(dtype=float) if 'Volume' in df.columns else None
    except (TypeError, ValueError):
        return []  # non-numeric column — no candles rather than a crashed run
    good = np.isfinite(o) & (o > 0) & np.isfinite(h) & (h > 0) \
        & np.isfinite(l) & (l > 0) & np.isfinite(c) & (c > 0)
    if vol is not None:
        good &= np.isfinite(vol)
    keep = np.flatnonzero(good)
    if max_count:  # tail — same convention as trades/panes; select it before formatting
        keep = keep[-max_count:]
        return [[int(t.timestamp()),
                 round(float(o[i]), 6), round(float(h[i]), 6),
                 round(float(l[i]), 6), round(float(c[i]), 6),
                 None if vol is None else float(vol[i])]
                for i, t in zip(keep, df.index[keep])]
    # full history (the chart export): column-wise, whole numbers without '.0'
    ts = _index_ts(df.index[keep])
    vols = [None] * len(keep) if vol is None else _chart_nums(vol[keep], None)
    return [list(r) for r in zip(ts, *(_chart_nums(a[keep]) for a in (o, h, l, c)), vols)]


def _chart_sub5(interval):
    from lib.data import _is_sub_5min
    try:
        return bool(_is_sub_5min(interval))
    except (TypeError, ValueError):  # '1M' and the like: not a sub-5-minute bar
        return False


def _index_ts(index):
    """[int(t.timestamp()) for t in index] without a Timestamp per bar (whole-second
    DatetimeIndex); anything else goes the per-bar way, so the result is the same."""
    if isinstance(index, pd.DatetimeIndex):
        denom = {'s': 1, 'ms': 10**3, 'us': 10**6, 'ns': 10**9}.get(getattr(index, 'unit', 'ns'))
        v = index.asi8
        if denom and not (v % denom).any():
            return (v // denom).tolist()
    return [int(t.timestamp()) for t in index]


def _chart_nums(a, digits=6):
    """Candle values for the full-history chart: round(x, digits) as before, but a whole number
    written without '.0' (TW futures and stock prices, lot volumes: ~20% of a chunk)."""
    whole = (np.floor(a) == a) & (np.abs(a) < 2**53)
    if whole.all():
        return a.astype(np.int64).tolist()
    whole = whole.tolist()
    vals = a.tolist()
    if digits is None:
        return [int(x) if w else x for x, w in zip(vals, whole)]
    return [int(x) if w else round(x, digits) for x, w in zip(vals, whole)]


def _slice_ts(rows, t0, t1, key):
    """rows sorted ascending by key(row) → the contiguous sub-list with t0 <= ts <= t1."""
    lo, hi = 0, len(rows)
    while lo < hi:
        mid = (lo + hi) // 2
        if key(rows[mid]) < t0: lo = mid + 1
        else: hi = mid
    start = lo
    hi = len(rows)
    while lo < hi:
        mid = (lo + hi) // 2
        if key(rows[mid]) <= t1: lo = mid + 1
        else: hi = mid
    return rows[start:lo]


def _write_chart_dir(out_dir, df, candles, panes, trades, symbol, interval):
    """Full-history chart export → strategies/<name>/chart/{manifest.json, chunk-<id>.json}.

    Same element schemas as stats.json's candles / panes[].points / trades, but untruncated
    and split into CHART_CHUNK_BARS-bar chunks (by df.index position, so a pane point or
    trade on a bar whose candle was skipped still lands in exactly one chunk). More than
    CHART_MAX_CHUNKS (CHART_SUB5_MAX_CHUNKS under 5-minute bars) → keep the newest and flag
    manifest.truncated. Built in chart.tmp/
    and swapped in whole (the reporter never sees a half-written set; per-chunk sha1 in
    the manifest lets it detect a swap that raced its read). Hash = the chunk content, so
    re-running an identical backtest is a no-op for the uploader.
    """
    chart_dir = out_dir / 'chart'
    if not candles:
        shutil.rmtree(chart_dir, ignore_errors=True)  # no stale chart from a previous run
        return None
    n = len(df)
    n_chunks = -(-n // CHART_CHUNK_BARS)
    first = max(0, n_chunks - (CHART_SUB5_MAX_CHUNKS if _chart_sub5(interval) else CHART_MAX_CHUNKS))
    truncated = first > 0
    _sweep_chart_leftovers(out_dir)
    # per writer: a live tick may rebuild chart/ while a BLAVE_MODE=backtest run does too
    tmp_dir = out_dir / f'chart.tmp-{os.getpid()}'
    shutil.rmtree(tmp_dir, ignore_errors=True)
    os.makedirs(tmp_dir)
    pane_pts = [p['points'] for p in panes]
    chunks, hasher = [], hashlib.sha1()
    for cid, ci in enumerate(range(first, n_chunks)):
        lo, hi = ci * CHART_CHUNK_BARS, min((ci + 1) * CHART_CHUNK_BARS, n)
        t0, t1 = int(df.index[lo].timestamp()), int(df.index[hi - 1].timestamp())
        c_rows = _slice_ts(candles, t0, t1, lambda r: r[0])
        body = {
            'candles': c_rows,
            'panes':   [{**p, 'points': _slice_ts(pts, t0, t1, lambda r: r[0]),
                         **({'breaks': [t for t in p['breaks'] if t0 <= t <= t1]} if 'breaks' in p else {}),
                         **({'shapes': [q for q in p['shapes'] if t0 <= q['at'] <= t1]} if 'shapes' in p else {})}
                        for p, pts in zip(panes, pane_pts)],
            'trades':  _slice_ts(trades, t0, t1, lambda r: r['ts']),
        }
        raw = json.dumps(body, separators=(',', ':')).encode()
        sha = hashlib.sha1(raw).hexdigest()
        hasher.update(sha.encode())
        with open(tmp_dir / f'chunk-{cid}.json', 'wb') as f:
            f.write(raw)
        chunks.append({'id': cid, 't0': t0, 't1': t1, 'bars': len(c_rows),
                       'sha1': sha, 'bytes': len(raw)})
    manifest = {
        'v': 1, 'hash': hasher.hexdigest(),
        'symbol': symbol, 'interval': interval,
        'start': df.index[first * CHART_CHUNK_BARS].strftime('%Y-%m-%d'),
        'end':   df.index[-1].strftime('%Y-%m-%d'),
        'chunk_bars': CHART_CHUNK_BARS, 'truncated': truncated, 'chunks': chunks,
    }
    with open(tmp_dir / 'manifest.json', 'w') as f:
        json.dump(manifest, f)
    _swap_chart_dir(tmp_dir, chart_dir)
    return manifest


def _swap_chart_dir(tmp_dir, chart_dir, attempts=5):
    """chart.tmp → chart, via chart → chart.old first, so the live set is never half-deleted:
    on Windows a rename fails while the reporter has a chunk open or Defender is scanning
    the fresh files, and a plain rmtree+rename would leave a gutted chart/ behind. Retries
    briefly; if it still fails the old set is put back and the error propagates."""
    old_dir = chart_dir.with_name(f'{chart_dir.name}.old-{os.getpid()}')
    for attempt in range(attempts):
        try:
            if chart_dir.exists():
                shutil.rmtree(old_dir, ignore_errors=True)
                os.rename(chart_dir, old_dir)
            os.rename(tmp_dir, chart_dir)
            break
        except OSError:
            if attempt == attempts - 1:
                if old_dir.exists() and not chart_dir.exists():
                    try: os.rename(old_dir, chart_dir)
                    except OSError: pass
                raise
            time.sleep(0.5)
    shutil.rmtree(old_dir, ignore_errors=True)


_CHART_LEFTOVER_STALE_S = 6 * 3600


def _sweep_chart_leftovers(out_dir):
    """chart.tmp* / chart.old* left by a run killed mid-write; only old ones, a live writer's are fresh."""
    now = time.time()
    for p in out_dir.glob('chart.*'):
        try:
            if p.name.startswith(('chart.tmp', 'chart.old')) and now - p.stat().st_mtime > _CHART_LEFTOVER_STALE_S:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def _chart_refresh_due(out_dir, tail_first_ts, tail_last_ts):
    """Performance refresh of a live strategy: should chart/ be rebuilt? stats.json's candle
    tail advances on every refresh while chart/ stays frozen at backtest time; once the
    tail's first bar has moved past the last chunk's t1 minus half the tail window, the two
    would soon stop overlapping and the workspace would show a gap scrolling left. Rebuild
    then (or when no usable manifest), throttled by the manifest's mtime so a short-window
    strategy can't rebuild on every refresh.
    """
    path = out_dir / 'chart' / 'manifest.json'
    try:
        with open(path) as f:
            last_t1 = json.load(f)['chunks'][-1]['t1']
        mtime = os.path.getmtime(path)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return True
    if tail_first_ts <= last_t1 - (tail_last_ts - tail_first_ts) / 2:
        return False
    return time.time() - mtime >= CHART_LIVE_REFRESH_MIN_AGE


def _version_fields(stats):
    """The six numbers plus the backtest window a version carries, read straight off the
    stats.json just written — canon §4 is explicit that nothing here is recomputed. A key
    the branch never writes (MCPT on Type C) stays null, never 0: the UI shows
    "—" for missing, and a 0 Sortino is a claim about the strategy."""
    return {
        'ret':     stats.get('Total Return [%]'),
        'sharpe':  stats.get('Sharpe Ratio'),
        'sortino': stats.get('Sortino Ratio'),
        'mdd':     stats.get('Max Drawdown [%]'),
        'trades':  stats.get('Trades'),
        'mcpt_p':  stats.get(MCPT_KEYS[0]),
        'start':   stats.get('start'),
        'end':     stats.get('end'),
    }


def _same_code_version(idx, items, src):
    """Which stored version this code already is, or None (canon §2, same code mints nothing).
    `current` first: a pre-rule history can hold the same hash several times (a re-run with no
    edit used to mint again — v3 and v6 identical), and after restoring v3 its own re-run must
    stay on v3, not jump to v6. Otherwise the highest-numbered match."""
    from lib.strategy import hash_matches
    cur = idx.get('current')
    for i in items:
        if i.get('n') == cur and hash_matches(src, i.get('code_hash')):
            return cur
    hits = [i.get('n') for i in items if hash_matches(src, i.get('code_hash')) and isinstance(i.get('n'), int)]
    return max(hits) if hits else None


class VersionIndexUnreadable(RuntimeError):
    pass


_BLOB_ONLY_KEYS = ('v', 'strategy', 'code', 'daily_dates', 'daily_returns', 'base', 'guide')


def _index_readable_or_raise(name):
    """Under the results lock, before stats.json is written: an index the mint will not be able
    to read fails the backtest with nothing written, not new numbers beside the old version's
    marker (canon §5). Broken or absent is the mint's to rebuild."""
    from lib.strategy import versions_dir
    try:
        load_json(versions_dir(name) / 'index.json', encoding='utf-8')
    except (FileNotFoundError, ValueError):
        pass
    except OSError as e:
        raise VersionIndexUnreadable(
            f"{versions_dir(name) / 'index.json'} could not be read ({type(e).__name__}) — nothing "
            f"written; run the backtest again") from e


def _index_for_mint(vdir):
    """versions/index.json for the mint's read-modify-write. Still locked after the retries →
    VersionIndexUnreadable (the backtest fails and can be run again). Not JSON / not an object
    → set aside as index.json.corrupt and rebuilt from the v<N>.json blobs on disk, the counter
    continuing from the highest N: never a counter back at 1 writing over a stored version."""
    path = vdir / 'index.json'
    try:
        idx = load_json(path, encoding='utf-8')
    except FileNotFoundError:
        idx = None
    except ValueError:
        idx = False
    except OSError as e:
        raise VersionIndexUnreadable(
            f"{path} could not be read ({type(e).__name__}) — no version minted; run the backtest "
            f"again") from e
    if isinstance(idx, dict):
        return idx
    if idx is not None:
        atomic_replace(path, vdir / 'index.json.corrupt')
    blobs = {}
    for f in vdir.glob('v*.json'):
        m = re.fullmatch(r'v(\d+)\.json', f.name)
        if m:
            blobs[int(m.group(1))] = f
    if not blobs:
        return {}
    items = []
    for n in sorted(blobs):
        try:
            blob = load_json(blobs[n], encoding='utf-8')
        except (OSError, ValueError):
            continue
        if isinstance(blob, dict) and blob.get('n') == n:
            items.append({k: v for k, v in blob.items() if k not in _BLOB_ONLY_KEYS})
    top = max(blobs)
    return {'v': 1, 'counter': top, 'current': items[-1]['n'] if items else None, 'items': items}


def _mint_version(config, stats, mode, src=None):
    """Freeze this backtest as strategies/<name>/versions/v<N>.json and refresh index.json
    (.claude/docs/strategy-versions.md). Returns the version number this run belongs to, or None.

    BACKTEST ONLY. run() is also the live/cron tick and the performance refresh, both on
    the same code — minting there would give a deployed 1h strategy 24 versions a day
    and push every real one out of the 20-version window within a day.

    `src` is the file's bytes as run() read them when it started — not re-read here: the
    version must be the code these numbers came from, whatever the file holds by now.

    Same code as a stored version → nothing minted: `current` points at that version and the
    run's newer numbers stay in stats.json (the stored six are read-only, canon §3/§4). That is
    what makes a restore's re-run, and any re-run without an edit, a no-op for the history.

    The blob is written before the index: the reporter walks the index to find what to
    upload, so a blob can never be listed before it exists. Version numbers come off a
    counter that only ever increases — pruning the oldest never frees its number."""
    if mode != 'backtest':
        return None
    if src is None:
        src_path = config.get('__file__')
        if not src_path:
            logging.warning("version not minted: no __file__ in config — call run(locals(), …)")
            return None
        src = Path(src_path).read_bytes()
    from lib.strategy import GUIDE_PENDING, VERSIONS_KEEP, code_hash, take_guide, versions_dir, versions_lock
    name = config['STRATEGY_NAME']
    vdir = versions_dir(name)
    os.makedirs(vdir, exist_ok=True)
    note  = config.get('VERSION_NOTE')
    note  = note.strip() if isinstance(note, str) else ''
    digest = code_hash(src)

    with versions_lock(name):
        idx   = _index_for_mint(Path(vdir))
        items = [i for i in (idx.get('items') or []) if isinstance(i, dict)]
        same  = _same_code_version(idx, items, src)
        if same is not None:
            if idx.get('current') != same or idx.get('last_note') != note:
                _write_json_atomic(vdir / 'index.json',
                                   {'v': 1, 'counter': idx.get('counter') or same, 'current': same,
                                    'last_note': note, 'items': items})
            try:
                os.remove(vdir / GUIDE_PENDING)   # nothing new to describe
            except OSError:
                pass
            n = same
        else:
            n = int(idx.get('counter') or 0) + 1
            # Unchanged note = the agent edited the code and forgot the note; store nothing rather
            # than a sentence describing the PREVIOUS change (canon §4). Compared against the last
            # mint's RAW note, not the stored one — comparing against the stored one makes an
            # unchanged note reappear every other version (A → "" → A).
            entry_note = '' if note and note == idx.get('last_note') else note
            at     = int(stats.get(GENERATED_AT_KEY) or time.time())
            entry  = {'n': n, 'at': at, 'note': entry_note, 'code_hash': digest, **_version_fields(stats)}
            # The version this edit started from (`current`, not n-1: restore v5, edit → base 5).
            # Blob only, with the guide written against it — canon §9 keeps index.json small.
            base = idx.get('current') if any(i.get('n') == idx.get('current') for i in items) else None
            guide = take_guide(vdir, src, base)
            extra = {k: v for k, v in (('base', base), ('guide', guide)) if v}

            # Compact (indent=None): the daily curve is thousands of numbers and this blob is
            # uploaded as-is.
            _write_json_atomic(vdir / f'v{n}.json',
                               {'v': 1, 'strategy': name, **entry, **extra,
                                'code':          src.decode('utf-8', 'replace'),
                                'daily_dates':   stats.get('daily_dates') or [],
                                'daily_returns': stats.get('daily_returns') or []},
                               indent=None)

            items.append(entry)
            for old in items[:-VERSIONS_KEEP]:  # canon §8: keep VERSIONS_KEEP; the api sweeps its own copy
                try:
                    os.remove(vdir / f"v{old.get('n')}.json")
                except OSError:
                    pass
            _write_json_atomic(vdir / 'index.json',
                               {'v': 1, 'counter': n, 'current': n, 'last_note': note,
                                'items': items[-VERSIONS_KEEP:]})
    # strategy.py is now exactly what v<n> stored, so any drift flag is stale.
    try:
        os.remove(vdir / 'drift.json')
    except OSError:
        pass
    return n


def _superseded(config, src0):
    """Backtest only, checked right before stats.json is written: has the strategy file changed
    since this run read it? Then these numbers belong to code that is no longer there — a
    restore's background re-run overtaken by an edit or by the next restore — and the run writes
    nothing (canon §2). Unreadable counts as changed: the strategy was deleted mid-run, and
    writing now would recreate its folder as a ghost.

    BLAVE_EXPECT_CODE_HASH (a restore's re-run: the restored version's code_hash) closes the
    one gap the comparison has — an edit that landed before run() read the file, i.e. while the
    interpreter was still importing: then src0 already is the edit, and only the hash the
    re-run was started for can tell."""
    if src0 is None:
        # __file__ given but unreadable when run() started: deleted while the interpreter
        # was still importing — same ghost as below
        return bool(config.get('__file__'))
    expect = os.environ.get('BLAVE_EXPECT_CODE_HASH')
    from lib.strategy import code_hash, hash_matches
    if expect and not hash_matches(src0, expect):
        return True
    try:
        # a rename landing mid-run is not an edit: same code, same numbers
        return code_hash(Path(config['__file__']).read_bytes()) != code_hash(src0)
    except OSError:
        return True


@contextlib.contextmanager
def _results_lock(name):
    """lib.strategy.versions_lock around a backtest's write tail — "file still what I ran →
    stats.json → version → rerun.json" — so a restore() landing in between cannot leave
    v<M>'s code beside v<N>'s numbers (restore takes the same lock for its whole write).
    A lock that stays busy past its timeout degrades to the unlocked write with a warning:
    a wedged lock must not cost the user the backtest they just ran."""
    from lib.strategy import versions_lock
    cm = versions_lock(name)
    try:
        cm.__enter__()
    except TimeoutError as e:
        logging.warning("results lock skipped: %s", e)
        yield
        return
    try:
        yield
    finally:
        cm.__exit__(None, None, None)


def _discard_superseded(strategy_name, what='Backtest'):
    logging.warning("%s discarded: strategy file changed while it ran (superseded)", what.lower())
    print(f"  ⚠️ {what} discarded — {strategy_name}'s strategy file changed while it ran; "
          f"nothing was written. Re-run it.")


def _results_lock_for(mode, refresh, strategy_name, out_dir):
    """The write-tail lock (_results_lock) for a backtest always; for a performance refresh
    only when versions/ already exists — the lock file would create the folder, and restore()
    (the writer the lock guards against) can only touch a strategy that has versions."""
    if mode == 'backtest' or (refresh and (Path(out_dir) / 'versions').is_dir()):
        return _results_lock(strategy_name)
    return contextlib.nullcontext()


def _clear_rerun(strategy_name):
    """A backtest just wrote stats.json for the code in the file, so a restore's pending re-run
    (versions/rerun.json, written by the runtime) is answered — whichever run it was."""
    from lib.strategy import versions_dir
    try:
        os.remove(versions_dir(strategy_name) / 'rerun.json')
    except OSError:
        pass


LIBRARY_PICKS = _REPO_ROOT / 'state' / 'library_picks.json'   # = shell/main.js LIB_PICKS_FILE
LIBRARY_PICK_TTL_S = 24 * 3600


def _library_picked(src):
    """Is this, byte for byte, a 策略庫 pick the desktop app downloaded? The record is left as it is."""
    try:
        return bool(src) and hashlib.sha256(src).hexdigest() in load_json(LIBRARY_PICKS, encoding='utf-8')
    except (OSError, ValueError, TypeError):
        return False


def _claim_library_pick(strategy_name, out_dir, src):
    """A desktop 策略庫 pick (shell/main.js libraryDownload records sha256(code) → listing id) gets
    its source.json on its first backtest, so it counts as a library install whatever the agent
    skipped (references/marketplace.md › Desktop-downloaded picks). Byte-identical code only, and
    only while every version under this name is that code: a re-install over the user's own
    strategy of the same name, a fork (its own STRATEGY_NAME, so other bytes) and a bundle's split
    files never match. A matched record is used up whether or not it labels anything."""
    if not src or (Path(out_dir) / 'source.json').exists():
        return
    try:
        picks = load_json(LIBRARY_PICKS, encoding='utf-8')
    except (OSError, ValueError):
        return
    digest = hashlib.sha256(src).hexdigest()
    pick = picks.get(digest) if isinstance(picks, dict) else None
    if not isinstance(pick, dict):
        return
    try:
        del picks[digest]
        _write_json_atomic(LIBRARY_PICKS, picks)
    except OSError:
        return   # not used up → not claimed: one record must never label two strategies
    sid, at = pick.get('id'), pick.get('at')
    if not (type(sid) is int and 0 < sid < 10 ** 10 and isinstance(at, (int, float))
            and 0 <= time.time() - at / 1000 <= LIBRARY_PICK_TTL_S):
        return
    from lib.strategy import hash_matches, load_index
    items = [i for i in ((load_index(strategy_name) or {}).get('items') or []) if isinstance(i, dict)]
    if items and all(hash_matches(src, i.get('code_hash')) for i in items):
        _write_json_atomic(Path(out_dir) / 'source.json', {'marketplace_id': sid}, indent=None)


FEED_WAIT_ENV = 'BLAVE_FEED_WAIT_FILE'   # = manager/wait_for_bar FEED_WAIT_ENV


def _note_feed_wait(e):
    """A live run refused by align_feed (FeedNotPublished): tell manager/wait_for_bar, which set
    FEED_WAIT_ENV, so it waits for the row like its own freshness check does instead of
    reporting a failed run. The exception still propagates."""
    path = os.environ.get(FEED_WAIT_ENV)
    if not path:
        return
    try:
        from lib.data import FeedNotPublished
    except ImportError:
        return
    if not isinstance(e, FeedNotPublished):
        return
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'source': str(e.source), 'need': pd.Timestamp(e.need).isoformat(),
                       'due_at': pd.Timestamp(e.due_at).isoformat(),
                       'last_bar': pd.Timestamp(e.last_bar).isoformat()}, f)
    except (OSError, TypeError, ValueError):
        pass


def _drift_flag(config, mode):
    """Live/cron tick: does strategy.py still match the code the current version stored?

    Mismatch writes versions/drift.json for the reporter to carry to the web (canon §6/§7:
    the badge reads 「上線中 · 檔案已改」 instead of a clean 「上線中」); a match removes it.
    A FLAG, never a refusal — refusing to run would leave state.json frozen on a stale
    signal, so the reconciler holds a position it can neither add to nor exit, and it would
    misfire on the two legitimate ways a file diverges (an older config on the machine, a
    user or BYO agent editing by hand). Backtests are not checked at all: fork-and-switch
    backtests the funded original side by side with its fork, and a gate there breaks it."""
    if mode == 'backtest' or not config.get('__file__'):
        return
    from lib.strategy import code_hash, hash_matches, load_index, versions_dir
    name  = config['STRATEGY_NAME']
    idx   = load_index(name) or {}
    items = [i for i in (idx.get('items') or []) if isinstance(i, dict)]
    if not items:
        return  # never versioned on this machine (older config) — nothing to compare against
    # the version `current` points at, not the last entry: after a restore they differ
    current = next((i for i in items if i.get('n') == idx.get('current')), items[-1])
    src     = Path(config['__file__']).read_bytes()
    digest  = code_hash(src)
    path    = versions_dir(name) / 'drift.json'
    if not hash_matches(src, current.get('code_hash')):
        # a restore may have written the file after the index was read above: read it again
        # before flagging, or the flag lands after restore removed it
        idx2  = load_index(name) or {}
        items2 = [i for i in (idx2.get('items') or []) if isinstance(i, dict)]
        if items2:
            current = next((i for i in items2 if i.get('n') == idx2.get('current')), items2[-1])
    if hash_matches(src, current.get('code_hash')):
        try:
            os.remove(path)
        except OSError:
            pass
        return
    try:  # only rewrite when the state actually changed — a 1m strategy ticks 1,440×/day
        with open(path, encoding='utf-8') as f:
            if json.load(f).get('code_hash') == digest:
                return
    except (OSError, ValueError):
        pass
    from lib.strategy import rekey_current
    if rekey_current(name, src):   # renamed in chat, current minted before the name stopped counting
        try:
            os.remove(path)
        except OSError:
            pass
        return
    _write_json_atomic(path, {'code_hash': digest, 'version': current.get('n'),
                              'at': int(time.time())})


def _picked_for_trading(name):
    """Is this strategy in the 下單設定 — i.e. would the platform be scheduling it live?

    Membership is the KEY in lib.portfolio.strategy_amounts(), not amount > 0: the web's
    picker schedules on pick (「選到就跑」, runtime/command_listener._cmd_amounts), so an
    amount of 0 is still a strategy whose signals feed the table. Same source as the
    restore() gate in lib/strategy.py:164-177, which is why the read stays CWD-relative
    (that gate detects a divergent cwd through it — do not make the path absolute): from
    anywhere but the workspace root the amounts read empty and this returns False, which is
    the fail-open direction — a hand-run becomes a backtest, never a live tick."""
    try:
        from lib.portfolio import strategy_amounts   # lazy: heavy module; only a run WITHOUT BLAVE_MODE gets here
        return name in strategy_amounts()
    except Exception as e:
        logging.warning("mode inference fell back to backtest: %s", e)
        return False


def _has_money(name):
    """An amount above 0 on any account: what it trades is on the pages, so its signals send no message. A strategy with
    none only gives signals, and the message is how its user hears of them — also when the amounts cannot be read."""
    try:
        from lib.portfolio import funded_names   # lazy, as in _picked_for_trading
        return name in funded_names()
    except Exception as e:
        logging.warning(f"[runner] amounts not read ({type(e).__name__}: {e}) — the signal is sent")
        return False


def _send_best_effort(send_fn, arg):
    """Everything this run produced is already on disk when it notifies, so a
    rejected send (Telegram 429 / "chat not found") must not fail the run: a
    live tick that raised here never saved its state and re-fired the same
    signal every tick. Printed as well as logged — the log goes to
    strategy.log, and the agent must not report a chart it never delivered."""
    try:
        send_fn(arg)
    except Exception as e:
        logging.warning(f"[runner] notification dropped ({e})")
        print(f"⚠️ Telegram send failed, nothing was delivered: {e}")


# ── The chart that goes into the chat (spec clarify-form-v2-2026-12-16 A) ─────
# A second drawing of pnl.png with a three-line heading: version and status, the numbers against
# buy-and-hold (Type A: Sharpe, Type C: total return), the strategy code. pnl.png itself keeps the
# plain title — it is also the web's backtest-tab picture and the listing image.

def _chart_zh():
    lang = (os.environ.get(UI_LANG_ENV) or '').strip().lower()
    return not lang or lang.startswith(('zh', 'cn'))


def _pct_text(x):
    """126.4 → '126%', 12345 → '12,345%', −3.6 → '−4%' (a real minus); −0.4 → '0%'."""
    r = int(round(float(x)))
    return f"{'−' if r < 0 else ''}{abs(r):,}%"


def _ratio_text(x):
    """0.874 → '0.87', −0.3 → '−0.30' (a real minus); −0.004 → '0.00'."""
    r = round(float(x), 2)
    return f"{'−' if r < 0 else ''}{abs(r):.2f}"


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _short_symbol(sym):
    s = str(sym or '')
    return s[:-4].rstrip('-_/') if s.upper().endswith('USDT') and len(s) > 4 else s


def _version_counter(name):
    """index.json's counter before this run mints; 0 when there are no versions yet. None when it cannot
    be told: an unreadable index beside stored v*.json blobs (_index_for_mint rebuilds from them and
    the same code gets its old number back) — the heading then says no check status."""
    try:
        from lib.strategy import load_index, versions_dir
        idx = load_index(name)
        if idx is None:
            return None if any(Path(versions_dir(name)).glob('v*.json')) else 0
        c = idx.get('counter')
        return int(c) if c is not None else 0
    except Exception:
        return None


DRAWN_NOTE_RE = '(?m)^VERSION_NOTE\\s*=\\s*["\'](照你畫的方式|照你畫的形狀，(?:跌|漲)幅取一半|類似的畫法|最接近的畫法|As drawn|The shape you drew, half the (?:drop|rise)|Similar to what you drew|The closest rule to what you drew)["\']\\s*(#.*)?$'.encode()


def _chart_version_state(name, out_dir, src, ver, counter0):
    """What the heading's first line says (A3), checked in order: 'kept' (lib.iterate's closing rerun,
    PUSH_CHART_ENV), 'plain' (a library install nobody edited: source.json and every version this
    code), 'plain' (what a user drew, exactly as drawn and noted so, lib.drawings used or not (an arrow, a
    freehand stroke): references/drawn-lines.md tests it once and stops, no further check is coming), 'new' (this run minted it — _mint_version returns the old number for unchanged code, so the
    counter is compared), 'plain' (a re-run of a version that may well have been checked).
    None: no version number → no first line."""
    if ver is None:
        return None
    if os.environ.get(PUSH_CHART_ENV) == '1':
        return 'kept'
    try:
        if src and (Path(out_dir) / 'source.json').exists():
            from lib.strategy import hash_matches, load_index
            items = [i for i in ((load_index(name) or {}).get('items') or []) if isinstance(i, dict)]
            if items and all(hash_matches(src, i.get('code_hash')) for i in items):
                return 'plain'
    except Exception as e:
        logging.warning("library check for the chart heading skipped: %s", e)
    if re.search(DRAWN_NOTE_RE, src or b''):
        return 'plain'
    return 'new' if counter0 is not None and ver > counter0 else 'plain'


def _drawing_before(name):
    """The DRAWING ids of the version this code comes after, read from its source; None = no version, or none that can be read."""
    try:
        from lib.strategy import load_index, versions_dir
        code = load_json(versions_dir(name) / f"v{int(load_index(name)['current'])}.json", encoding='utf-8')['code']
        got = [n.value for n in ast.parse(code).body if isinstance(n, ast.Assign) and any(getattr(t, 'id', None) == 'DRAWING' for t in n.targets)]
        got = ast.literal_eval(got[-1]) if got else None
        return [got] if isinstance(got, str) else list(got or [])
    except Exception:
        return None


def _against_drawing(config, src, out_dir, data, result):
    """A strategy built from what the user drew is held against that drawing (lib.drawings.compare) before any
    result is written: one that differs more than it has to, or was never compared, gives none (SystemExit).
    What is still off, or could not be compared, prints the sentence the reply opens with → {'say': (zh, en), 'head':
    (zh, en) for the chart's heading}, else None. Refuses the first version for a drawing only: a later one may be the
    user's own change; a question about the drawing nobody has answered refuses that one too. A library install is its author's drawing, a quiet re-run (a restore) refuses nothing."""
    try:
        from lib.drawings import compare, noted, noted_lately
    except ImportError:  # half-updated workspace
        return None
    signals = result[0] if isinstance(result, tuple) else result
    if not isinstance(signals, pd.Series) or not isinstance(data, pd.DataFrame) or (Path(out_dir) / 'source.json').exists():
        return None
    quiet = os.environ.get('BLAVE_QUIET') == '1'
    name, ids = config['STRATEGY_NAME'], config.get('DRAWING')
    first = not quiet and _version_counter(name) == 0
    if first and _library_picked(src):      # source.json comes after its first backtest (_claim_library_pick)
        return None
    ids    = [ids] if isinstance(ids, str) else list(ids or [])
    fresh  = set(ids) if first else set()      # drawings no version has been held against yet
    if not quiet and not first and 'DRAWING' in config:
        before = _drawing_before(name)
        fresh  = set(ids) - set(before) if before is not None else set()
        first  = bool(fresh) or bool(before and not ids)
    lately = None if quiet else noted_lately(config.get('SYMBOL'))      # on a shared machine it may be somebody else's: never a reason to refuse
    noted_so = re.search(DRAWN_NOTE_RE, src or b'')
    uses_lib = re.search(rb'(?m)^\s*(from\s+lib\.drawings|import\s+lib\.drawings|from\s+lib\s+import\b.*\bdrawings)\b', src or b'')
    unsaid = ('It is for that drawing → put it in, run again. If not, the reply says, word for word:\n'
              '  今天讀過一條這個標的的線，這一版沒有跟它比對。\n  A line on this symbol was read today; this version was not compared with it.')
    if not ids:
        # no such constant at all: written before there was one, and moved or copied here
        if first and 'DRAWING' in config and (noted_so or uses_lib):
            raise SystemExit("❌ Backtest refused: built from a drawing, never compared with it. Run lib.drawings.tell on the drawing and put the "
                             "DRAWING it prints into the strategy" + (f' (the last one read: "{lately}")' if lately else '')
                             + '. Not from a drawing → DRAWING = "none", and no VERSION_NOTE that says so.')
        if lately and (noted_so or uses_lib):
            print(f'  NOT COMPARED: a drawing on this symbol was read today ("{lately}") and the strategy has no DRAWING. {unsaid}')
        elif lately:
            print(f'  A drawing on this symbol was read today, this strategy was not compared with it. It is for that drawing → DRAWING = "{lately}", run again.')
        elif first and (noted_so or uses_lib):
            print('  This strategy has no DRAWING: not compared with one. For a line the user drew just now → lib.drawings.tell, put the DRAWING it prints into the strategy, run again.')
        return None
    if ids == ['none']:
        if first and noted_so:
            raise SystemExit('❌ Backtest refused: VERSION_NOTE says it is what the user drew, DRAWING says there is no drawing.')
        if lately and uses_lib:
            print(f'  NOT COMPARED: a drawing on this symbol was read today ("{lately}") and DRAWING is "none". {unsaid}')
        return None
    out = unseen = None
    for i, one in enumerate(ids):
        rec = noted(one)
        if rec is None:      # a strategy moved here from another machine: its drawing stayed there
            if one in fresh and not re.fullmatch('[0-9a-f]{10}', str(one)):
                raise SystemExit(f'❌ Backtest refused: "{one}" is no DRAWING that `tell` prints' + (f'. The last one: "{lately}".' if lately else '.'))
            print(f'  DRAWING "{one}" was not read on this machine: not compared. Read here just now → it is misspelt, put it right and run again.')
            continue
        try:      # of several lines the first is the one entered on; the others are compared, not held to the constants
            got = compare(data, signals, config, rec, first=one in fresh, entry=i == 0, quiet=quiet)
        except Exception as e:      # never compared → not done; a later version still runs, and says so
            if one in fresh:
                raise SystemExit(f'❌ Backtest refused: it could not be compared with the drawing ({type(e).__name__}: {e}). Build it from the example with the constants `tell` printed, or `tell` the drawing again.')
            logging.warning("comparison with the drawing failed: %s", e)
            got = {'refuse': [], 'say': ("這一版沒有跟你畫的線比對。", "This version was not compared with your drawing."),
                   'head': ("沒跟你畫的線比對", "not compared with your drawing"), 'compared': False}
        if got['refuse']:
            raise SystemExit('❌ Backtest refused, this is not what the user drew:\n'
                             + '\n'.join(f"   - {w}" for w in got['refuse']) + '\n   Put it right and run again; nothing goes to the user before that.')
        if got['say'] and not (out and out['say']) or got['head'] and out is None:
            out = got
        unseen = got.get('unseen') if i == 0 else unseen      # the line it gets in on: the chart opens on its entries
    if out and out['say'] and not quiet:
        print(f"  {'NOT LIKE' if out['compared'] else 'NOT COMPARED WITH'} THE DRAWING. AFTER THE RESULT in the reply, word for word:")
        print('\n'.join('  ' + s for s in out['say']))
    return {**(out or {'say': None, 'head': None}), 'unseen': unseen} if out or unseen else None


def _chart_headline(stats, ver, state, title, zh=None, drawn=None):
    """(line 1 or None, line 2 or None, line 3) for lib.analysis plot_pnl(headline=…). stats is this
    run's stats.json dict: the [%] keys are percents on both types (Type C's total_ret is a fraction).
    drawn: `_against_drawing`'s, for a strategy that is still far from what the user drew."""
    zh = _chart_zh() if zh is None else zh
    first = None
    if ver is not None and state:
        first = {'kept':  (f"留下第 {ver} 版", f"Kept v{ver}"),
                 'new':   (f"第 {ver} 版，還沒檢查完", f"v{ver}, checks not finished"),
                 'plain': (f"第 {ver} 版", f"v{ver}")}[state][0 if zh else 1]
        if drawn and drawn['head']:
            first += f"，{drawn['head'][0]}" if zh else f", {drawn['head'][1]}"
    second = None
    ret = stats.get('Total Return [%]')
    if _finite(ret):
        second = (f"總報酬 {_pct_text(ret)}" if zh else f"Return {_pct_text(ret)}")
        bh = stats.get('benchmark_bh')
        sh, bsh = stats.get('Sharpe Ratio'), stats.get('Benchmark Sharpe Ratio')
        if ('Benchmark Return [%]' in stats and 'benchmark_bh' not in stats and _finite(sh) and _finite(bsh)
                and stats.get('Trades') != 0):   # 0 trades: its Sharpe 0.0 is a placeholder, 0% is a fact
            second = (f"Sharpe {_ratio_text(sh)}，單純持有 {_ratio_text(bsh)}" if zh
                      else f"Sharpe {_ratio_text(sh)}, buy and hold {_ratio_text(bsh)}")
        elif 'Benchmark Return [%]' in stats:
            b = stats.get('Benchmark Return [%]')
            if _finite(b):
                second += (f"，單純持有 {_pct_text(b)}" if zh else f", buy and hold {_pct_text(b)}")
        elif isinstance(bh, dict) and _finite(bh.get('ret_pct')):
            sym = _short_symbol(bh.get('symbol'))
            b = (sym + ' ' if sym else '') + _pct_text(bh['ret_pct'])
            second += (f"，單純持有 {b}" if zh else f", buy and hold {b}")
        elif _finite(stats.get('benchmark_strategy_ret_pct')):
            b = _pct_text(stats['benchmark_strategy_ret_pct'])
            second += (f"，贏過 {b} 的隨機組合" if zh else f", beat {b} of random portfolios")
    return (first, second, str(title))


def _chat_chart(saved, draw, lines_fn):
    """(path to push, temp dir to remove or None). draw(path, headline) redraws the chart with the
    heading into a temp folder — same file name, so the .png mime (lib.notify) and every reader of
    the name stay as they are. Any failure → the saved pnl.png goes out as before."""
    tmp = None
    try:
        lines = lines_fn()
        tmp = tempfile.mkdtemp(prefix='blave-chart-')
        path = os.path.join(tmp, 'pnl.png')
        with contextlib.redirect_stdout(io.StringIO()):   # its "Chart saved: <temp>" is not for the agent
            draw(path, lines)
        if os.path.getsize(path) > 0:
            return path, tmp
    except Exception as e:  # half-updated lib.analysis without headline=, a font error, a full disk
        logging.warning("chat chart heading skipped: %s", e)
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    return saved, None


# ── Look-ahead (truncation-invariance) check — every backtest ─────────────────
# A causal strategy gives the same position at bar t whether or not bars after t exist.
# MCPT cannot see a look-ahead (it permutes returns under a fixed position), so this is the
# only automatic guard. The check re-runs fetch_data + compute_signals with the tail cut
# off at a few points and compares every bar the two runs share. fetch_data is re-run on
# REPLAYED lib.data results (recorded during the real fetch, truncated per cut, network
# blocked), so indicators built in _add_indicators inside fetch_data are covered too at no
# extra fetch cost. What it cannot see: a feed whose own timestamps overstate when it was
# published — truncating keeps that value, the lag lives in the source (R2 territory).
LOOKAHEAD_CUTS     = 5         # truncation points, one of them "drop the last bar"
LOOKAHEAD_SEED     = MCPT_SEED
LOOKAHEAD_BUDGET_S = 30.0      # stop adding cuts past this; the verdict says how many ran
# Type C also gets up to two cuts where the column set changes (a symbol's first priced bar),
# run first and outside the budget: a cross-sectional rank that counts a stock before it listed
# only shows up when the cut drops that stock while its other data is already there, and the
# random pool reached such a cut by luck.
LOOKAHEAD_RTOL     = 1e-6
LOOKAHEAD_ATOL     = 1e-9
# OOS dedicated machine only (coord sets these; nothing in the fleet does): the daily re-run of a
# listed strategy draws its cuts from the bars since the listing date first, more of them and on a
# longer budget, and writes the verdict where coord's collect step can read it.
LOOKAHEAD_FROM_ENV      = 'BLAVE_LOOKAHEAD_FROM'      # YYYY-MM-DD listing date
LOOKAHEAD_FROM_CUTS     = 20
LOOKAHEAD_FROM_BUDGET_S = 120.0
LOOKAHEAD_VERDICT_ENV   = 'BLAVE_LOOKAHEAD_VERDICT'   # verdict file path (relative = workspace root)
SKIP_MCPT_ENV           = 'BLAVE_SKIP_MCPT'           # '1': no automatic MCPT on this backtest
_LOOKAHEAD_PATTERNS = (
    ('shift(-',             'negative shift reads a later bar'),
    ('bfill',               'backward fill copies a later value onto earlier bars'),
    ("method='bfill'",      'backward fill copies a later value onto earlier bars'),
    ('center=True',         'a centred window reads later bars'),
    ("label='left'",        "resample(label='left') stamps a bucket's final value on its first bar"),
    ("direction='forward'", "merge_asof(direction='forward') attaches a later row"),
    ("direction='nearest'", "merge_asof(direction='nearest') can attach a later row"),
)


class _ReplayMiss(Exception):
    """The replayed fetch_data asked for something the real run never fetched through
    lib.data (or tried the network) — replay cannot stand in for it."""


def _cut_for(idx, cut, ref):
    """cut (a timestamp of the signal index `ref`) expressed on idx's axis. Same awareness:
    as is. Otherwise a naive axis is either UTC (lib.data's convention) or wall-clock in the
    signal's zone (a Taipei feed) — pick the reading under which idx lines up with the signal
    bars; if it lines up with neither (a daily feed under hourly bars), take the LATER
    candidate: cutting a frame late can only hide a leak, cutting it early invents one."""
    if (idx.tz is None) == (cut.tz is None):
        return cut
    try:
        if idx.tz is None:        # naive frame, aware signal
            cands = [(cut.tz_convert('UTC').tz_localize(None), ref.tz_convert('UTC').tz_localize(None)),
                     (cut.tz_localize(None), ref.tz_localize(None))]
        else:                     # aware frame, naive signal
            cands = [(cut.tz_localize('UTC'), ref.tz_localize('UTC'))]
            try:
                cands.append((cut.tz_localize(idx.tz), ref.tz_localize(idx.tz)))
            except Exception:     # DST-ambiguous wall clock: that reading is not usable
                pass
    except Exception:
        return None
    hits = [int(idx.isin(mapped).sum()) for _, mapped in cands]
    if max(hits) > 0:
        return cands[hits.index(max(hits))][0]
    return max(c for c, _ in cands)


USERDATA_SOURCE = 'userdata'   # _feed_source's key for fetch_userdata: indexed by known_at already


def _cut_by_availability(obj, cut, source):
    """A recorded lib.data feed (a FEED_TIMING source) cut to the rows PUBLISHED by `cut`
    rather than the rows STAMPED before it: a row stamped D 00:00 but published D 20:00 did
    not exist at a D 10:00 cut, so a strategy that let a D 09:00 bar read it shows up as a
    look-ahead. `cut` is the first removed bar's label = the last kept bar's close; a naive
    cut takes the later of its UTC / feed-tz readings (cutting late hides, never invents).
    The user's own data (USERDATA_SOURCE) is cut the same way by its known_at index — not by
    _cut_for, which would pick the Taipei reading for naive UTC daily bars and invent a leak.
    None when the frame's times cannot be computed — the caller falls back to stamps."""
    try:
        if source == USERDATA_SOURCE:
            avail, tz = obj.index, obj.index.tz
            if tz is None:
                return None
        else:
            from lib.data import FEED_TIMING, feed_available_at
            avail, tz = feed_available_at(obj, source), FEED_TIMING[source]['tz']
        if cut.tz is None:
            at = max(cut.tz_localize('UTC'), cut.tz_localize(tz))
        else:
            at = cut
        return obj.loc[np.asarray(avail <= at)].copy()
    except Exception:
        return None


def _truncate(obj, cut, ref=None, source=None):
    """Copy of obj with every time-indexed pandas object cut to index < cut (cut=None:
    plain copy); `ref` is the signal index the cut came from (see _cut_for). A frame whose
    axis cannot be related to the cut is left whole — hides, never invents. `source` (a
    FEED_TIMING key) cuts by publication time instead, see _cut_by_availability."""
    if cut is not None and source is not None and isinstance(obj, (pd.DataFrame, pd.Series)):
        cut_obj = _cut_by_availability(obj, cut, source)
        if cut_obj is not None:
            return cut_obj
    if isinstance(obj, (pd.DataFrame, pd.Series)):
        idx = obj.index
        if cut is not None and isinstance(idx, pd.DatetimeIndex):
            c = _cut_for(idx, cut, ref) if ref is not None else (
                cut if (idx.tz is None) == (cut.tz is None) else None)
            if c is not None:
                return obj.loc[idx < c].copy()
        return obj.copy()
    if isinstance(obj, dict):
        return {k: _truncate(v, cut, ref, source) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_truncate(v, cut, ref, source) for v in obj]
    if type(obj) is tuple:
        return tuple(_truncate(v, cut, ref, source) for v in obj)
    return obj


def _feed_source(fetcher_name):
    """lib.data fetcher name → its FEED_TIMING key (USERDATA_SOURCE for fetch_userdata), or None
    for price / snapshot fetchers."""
    if fetcher_name == 'fetch_userdata':
        return USERDATA_SOURCE
    try:
        from lib.data import FEED_TIMING
    except ImportError:
        return None
    key = fetcher_name[len('fetch_'):] if fetcher_name.startswith('fetch_') else fetcher_name
    return key if key in FEED_TIMING else None


class _Raised:
    """A recorded fetcher call that raised in the real run."""
    def __init__(self, exc):
        self.exc = exc


def _counted_fetchers():
    """The public lib.data fetchers a strategy's data may come from (quality_check's two lists,
    fetch_* only), or None on a lib without them — the no-lib-data check is then off.
    fetch_userdata is not one: the user's own numbers are never trading prices, so they neither
    count as lib data nor join the price pool the nomatch check compares against."""
    try:
        from lib.quality_check import _DESKTOP_PUBLIC_DATA, _BLAVE_DATA
    except ImportError:
        return None
    return frozenset(n for n in _DESKTOP_PUBLIC_DATA | _BLAVE_DATA
                     if n.startswith('fetch_') and n not in _NOT_PRICE_SOURCES)


_NOT_PRICE_SOURCES = frozenset({'fetch_userdata'})


_LIB_DATA_FILE = os.path.realpath(_REPO_ROOT / 'lib' / 'data.py')


def _official_fetcher(fn):
    """Defined in the workspace's own lib/data.py — not a function a strategy put in its place."""
    try:
        return (getattr(fn, '__module__', None) == 'lib.data'
                and os.path.realpath(fn.__code__.co_filename) == _LIB_DATA_FILE)
    except (AttributeError, TypeError, OSError):
        return False


def _has_rows(x):
    if isinstance(x, (pd.DataFrame, pd.Series)):
        return len(x) > 0
    if isinstance(x, dict):
        x = list(x.values())
    if isinstance(x, (list, tuple)):
        return any(len(v) > 0 if isinstance(v, (pd.DataFrame, pd.Series)) else v is not None for v in x)
    return x is not None


def _symbol_hint(args, kwargs):
    v = args[0] if args else kwargs.get('symbol', kwargs.get('stock_id'))
    return _norm_symbol(v) if isinstance(v, str) else None


def _norm_symbol(s):
    return re.sub(r'[^A-Z0-9]', '', str(s).upper())


class _FetchRecorder:
    """Wraps every lib.data fetch_* for the duration of one fetch_data call — and the
    strategy module's own global of the same function, for a top-level
    `from lib.data import fetch_kline`. Records (call → copy of result) on the real run;
    replays truncated copies during the look-ahead check. Top-level calls only: a fetcher
    calling another fetcher is recorded once, as the outer call.

    While recording it also notes whether fetch_data got any data from lib (got_lib): a call
    counts when it is a public fetcher of the official lib/data.py and returned something
    non-empty (a BatchIncomplete with a non-empty .partial too). Aliases the wrapping above
    does not reach (`fetch_kline as get_k`, functools.partial, a helper module in the
    strategy's folder) are counted through a pass-through wrapper that records nothing, so
    the look-ahead replay sees exactly what it saw before."""

    def __init__(self, config):
        import threading
        self.config  = config
        self.records = {}
        self.usable  = True
        self._depth  = threading.local()
        self.counted = _counted_fetchers()
        self.got_lib = False
        self.lib_calls = []   # (record key or None, symbol hint, BatchIncomplete.partial or None)
        self.mc_calls = set()   # places in lib_calls that are the user's MultiCharts bars

    def _note(self, name, fn, out, key, args, kwargs, raised=False):
        try:
            if self.counted is None or name not in self.counted or not _official_fetcher(fn):
                return
            partial = None
            if raised:
                import lib.data as D
                if not (isinstance(out, getattr(D, 'BatchIncomplete', ())) and _has_rows(getattr(out, 'partial', None))):
                    return
                partial = out.partial
            elif not _has_rows(out):
                return
            self.got_lib = True
            if name == 'fetch_mc_bars':
                self.mc_calls.add(len(self.lib_calls))
            self.lib_calls.append((key, _symbol_hint(args, kwargs), partial))
        except Exception as e:   # bookkeeping only: never in the way of the fetch
            logging.warning("lib data note skipped: %s", e)

    @staticmethod
    def _key(name, args, kwargs):
        return repr((name, args, sorted(kwargs.items())))

    def _patched(self, make):
        import contextlib
        import lib.data as D
        recorder = self

        @contextlib.contextmanager
        def cm():
            originals = {n: f for n, f in vars(D).items() if n.startswith('fetch_') and callable(f)}
            in_cfg = [n for n, f in originals.items() if recorder.config.get(n) is f]
            try:
                for n, f in originals.items():
                    setattr(D, n, make(n, f))
                for n in in_cfg:
                    recorder.config[n] = getattr(D, n)
                yield
            finally:
                for n, f in originals.items():
                    setattr(D, n, f)
                for n in in_cfg:
                    recorder.config[n] = originals[n]
        return cm()

    def recording(self):
        def make(name, fn):
            def wrapper(*args, **kwargs):
                depth = getattr(self._depth, 'n', 0)
                self._depth.n = depth + 1
                try:
                    out = fn(*args, **kwargs)
                except Exception as e:
                    # a symbol the real run skipped on error must be skipped the same way
                    if depth == 0:
                        key = self._key(name, args, kwargs)
                        self.records[key] = _Raised(e)
                        self._note(name, fn, e, key, args, kwargs, raised=True)
                    raise
                finally:
                    self._depth.n = depth
                if depth == 0:
                    key = self._key(name, args, kwargs)
                    try:
                        self.records[key] = _truncate(out, None)
                    except Exception:
                        self.usable = False
                        key = None
                    self._note(name, fn, out, key, args, kwargs)
                return out
            return wrapper

        def counter(name, fn):
            # Leaves _depth alone: the call goes straight through, so a composite fetcher's inner calls are
            # recorded at depth 0 exactly as without this wrapper (the look-ahead replay must not change).
            def wrapper(*args, **kwargs):
                top = getattr(self._depth, 'n', 0) == 0
                try:
                    out = fn(*args, **kwargs)
                except Exception as e:
                    if top:
                        self._note(name, fn, e, None, args, kwargs, raised=True)
                    raise
                if top:
                    self._note(name, fn, out, None, args, kwargs)
                return out
            return wrapper

        @contextlib.contextmanager
        def cm():
            import lib.data as D
            originals = {id(f): (n, f) for n, f in vars(D).items() if n.startswith('fetch_') and callable(f)}
            with self._patched(make):
                swapped = self._swap_aliases(originals, counter)
                try:
                    yield
                finally:
                    for d, k, old, new in reversed(swapped):
                        if d.get(k) is new:
                            d[k] = old
        return cm()

    def _swap_aliases(self, originals, counter):
        """Point the strategy's other names for a lib fetcher at a counting wrapper: its module
        globals and every module loaded from its folder. Returns (dict, key, old, new) to undo."""
        import functools
        spaces = [self.config]
        folder = _REPO_ROOT / 'strategies' / str(self.config.get('STRATEGY_NAME') or '')
        try:
            folder = os.path.realpath(folder) + os.sep
            for m in list(sys.modules.values()):
                f = getattr(m, '__file__', None)
                if f and os.path.realpath(f).startswith(folder) and vars(m) is not self.config:
                    spaces.append(vars(m))
        except Exception as e:
            logging.warning("lib data alias scan skipped: %s", e)
        swapped = []
        for d in spaces:
            for k, v in list(d.items()):
                try:
                    if isinstance(v, functools.partial) and id(v.func) in originals:
                        n, f = originals[id(v.func)]
                        new = functools.partial(counter(n, f), *v.args, **(v.keywords or {}))
                    elif callable(v) and id(v) in originals and originals[id(v)][1] is v:
                        n, f = originals[id(v)]
                        new = counter(n, f)
                    else:
                        continue
                    d[k] = new
                    swapped.append((d, k, v, new))
                except Exception as e:
                    logging.warning("lib data alias %s skipped: %s", k, e)
        return swapped

    def replaying(self, cut, ref=None):
        import contextlib
        import requests

        def make(name, fn):
            def wrapper(*args, **kwargs):
                key = self._key(name, args, kwargs)
                if key not in self.records:
                    self.missed = f"{name}() was called with arguments the real run did not use"
                    raise _ReplayMiss(self.missed)
                rec = self.records[key]
                if isinstance(rec, _Raised):
                    raise rec.exc
                return _truncate(rec, cut, ref, _feed_source(name))
            return wrapper

        def no_network(*_a, **_k):
            self.missed = "fetch_data reads data outside lib.data (network call)"
            raise _ReplayMiss(self.missed)

        @contextlib.contextmanager
        def cm():
            self.missed = None
            orig = requests.Session.request
            requests.Session.request = no_network
            try:
                with self._patched(make):
                    yield
            finally:
                requests.Session.request = orig
        return cm()


NO_LIB_DATA_LINE = ("⚠️ No lib data: fetch_data did not get any data from a successful lib.data fetch call — "
                    "if you wrote this strategy, fetch the bars with lib/data.py (references/strategy-code.md › "
                    "Data a strategy may use); if the user gave you the data, tell them what it means for live trading.")
NOMATCH_LINE = "⚠️ Data check: some trading prices are not in the lib data this run fetched."
# references/strategy-code.md › User data: the agent adds a sentence to the report for each
USERDATA_ASSUMED_LINE = ("ℹ️ User data assumed: {name} rows {start}–{end} are counted as known the day after "
                         "their date (filled in later; the real time is not known).")
USERDATA_FORCED_LINE = ("ℹ️ User data forced: {name} rows {start}–{end} were added although they did not match "
                        "the existing values.")
# references/multicharts-import.md: the agent says both in the report
MC_LINE = "ℹ️ MultiCharts data: {what}. It is the user's own database, not lib's data: name it in the report."
MC_PRICE_LINE = ("The trading prices are MultiCharts' too: contract rolls are still in them, and fee, benchmark and "
                 "currency are what the strategy file says — tell the user.")
NOMATCH_PER_SYMBOL = 200
NOMATCH_TOTAL = 2000


def _refuse_discontinued(data_mod):
    """A discontinued feed this process asked for (lib.data.FeedDiscontinued), also when the strategy
    swallowed it: what it computes without that feed is not its signal, so the run is refused before
    anything is saved — live keeps the last target, a backtest writes no stats."""
    gone = getattr(data_mod, '_feed_gone', None)
    if gone is not None:
        raise gone


def _userdata_lines(data_mod):
    """After compute: which of the user's assumed / forced rows this backtest's bars actually used
    (lib.data.align_userdata notes them) → one fixed line each, with the data set's name and span."""
    used = getattr(data_mod, '_userdata_used', None) if data_mod is not None else None
    if data_mod is not None:
        data_mod._userdata_used = None
    if not used:
        return
    for flag, line in (('assumed', USERDATA_ASSUMED_LINE), ('forced', USERDATA_FORCED_LINE)):
        for data_id, days in sorted(used.get(flag, {}).items()):
            if not days:
                continue
            name = data_id
            try:
                from lib.userdata import read_meta
                name = read_meta(data_id).get('name') or data_id
            except Exception as e:
                logging.warning("user data name not read: %s", e)
            ds = sorted(days)
            print(f"  {line.format(name=name, start=ds[0].replace('-', '/'), end=ds[-1].replace('-', '/'))}")


def _mc_lines(data_mod, recorder, data, result):
    """The user's MultiCharts data this backtest read (lib.data.fetch_mc_bars notes it) → one line for the agent and
    the stats.json field `mc_data`, or None. Whether the trading prices are MultiCharts' too is measured: they are
    when they are not among the closes the other lib fetches returned."""
    used = getattr(data_mod, '_mc_used', None) if data_mod is not None else None
    if data_mod is not None:
        data_mod._mc_used = None
    if not used:
        return None
    try:
        rest = [c for i, c in enumerate(recorder.lib_calls) if i not in recorder.mc_calls]
        price = _prices_off_lib(recorder, data, result, rest) is not False
    except Exception as e:
        logging.warning("MultiCharts price check skipped: %s", e)
        price = True
    field = [{'symbol': m['symbol'], 'id': m['mc_id'], 'hash': m['mc_hash'], 'read_at': m['read_at'],
              'refused': len(m['refused'])} for m in used.values()]
    what = ', '.join(f"{m['symbol']} (read {m['read_at'][:10]}" + (f", {m['refused']} blocks could not be read)" if m['refused'] else ')')
                     for m in field)
    print(f"  {MC_LINE.format(what=what)}{' ' + MC_PRICE_LINE if price else ''}")
    return {'products': field, 'trading_prices': price}


def _flag_backtest(why):
    """One bt_flagged event for this backtest (lib/iterate's turn ledger; the runtime sends it at turn end)."""
    try:
        _iterate('flag_backtest', why)
    except Exception as e:   # an older lib/iterate, or the ledger unwritable: measurement only
        logging.warning("bt_flagged %s not recorded: %s", why, e)


def _sig10(a):
    """Rounded to 10 significant digits: the same price parsed or copied twice compares equal. A strategy that
    casts prices to float32 no longer matches lib's float64 and is counted nomatch (known false positive)."""
    a = np.asarray(a, dtype=float)
    with np.errstate(divide='ignore', invalid='ignore'):
        mag = np.floor(np.log10(np.abs(a)))
    scale = 10.0 ** (9 - np.clip(np.where(np.isfinite(mag), mag, 0.0), -290, 290))
    return np.round(a * scale) / scale


def _priced(a):
    a = np.asarray(a, dtype=float).ravel()
    return a[np.isfinite(a) & (a > 0)]


def _lib_closes(obj, hint, out, depth=0):
    """Close prices in one lib return → out {normalised symbol or None: [arrays]}: a 'Close'
    column (any MultiIndex level), a dict's 'Close' key (a wide table: one column per symbol),
    a dict keyed by symbol (fetch_kline_batch)."""
    if depth > 3:
        return
    if isinstance(obj, pd.DataFrame):
        cols = obj.columns
        if isinstance(cols, pd.MultiIndex):
            for lvl in range(cols.nlevels):
                for v in cols.get_level_values(lvl).unique():
                    if str(v).lower() != 'close':
                        continue
                    sub = obj.xs(v, axis=1, level=lvl)
                    if isinstance(sub, pd.Series):
                        out.setdefault(hint, []).append(sub.values)
                    else:
                        for c in sub.columns:
                            out.setdefault(_norm_symbol(c), []).append(sub[c].values)
            return
        for c in cols:
            if str(c).lower() == 'close':
                col = obj[c]
                out.setdefault(hint, []).append((col.iloc[:, 0] if isinstance(col, pd.DataFrame) else col).values)
        return
    if isinstance(obj, pd.Series):
        if str(obj.name).lower() == 'close':
            out.setdefault(hint, []).append(obj.values)
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() == 'close' and isinstance(v, pd.DataFrame):
                for c in v.columns:
                    out.setdefault(_norm_symbol(c), []).append(v[c].values)
            elif str(k).lower() == 'close' and isinstance(v, pd.Series):
                out.setdefault(hint, []).append(v.values)
            else:
                _lib_closes(v, _norm_symbol(k) if isinstance(k, str) else hint, out, depth + 1)
        return
    if isinstance(obj, (list, tuple)):
        for v in obj:
            _lib_closes(v, hint, out, depth + 1)


def _trading_closes(data, result):
    """What the backtest books PnL on: Type A → {None: data['Close']}; Type C → {symbol: price_df['close'][symbol]}."""
    if isinstance(result, pd.Series) or (isinstance(result, tuple) and result and isinstance(result[0], pd.Series)):
        if isinstance(data, pd.DataFrame) and 'Close' in data.columns:
            col = data['Close']
            return {None: (col.iloc[:, 0] if isinstance(col, pd.DataFrame) else col).values}
        return {}
    if isinstance(result, tuple) and len(result) >= 2 and isinstance(result[1], pd.DataFrame) \
            and isinstance(result[1].columns, pd.MultiIndex) and 'close' in result[1].columns.get_level_values(0):
        close = result[1]['close']
        return {_norm_symbol(c): close[c].values for c in close.columns}
    return {}


def _sample(a, n):
    return a[np.unique(np.linspace(0, len(a) - 1, n).astype(int))] if len(a) > n else a


def _prices_off_lib(recorder, data, result, calls=None):
    """True when a sampled trading price is not among the same symbol's lib closes this run fetched;
    None when nothing could be compared (no lib Close found, no symbol with a same-name lib column).
    calls: compare with these lib_calls only."""
    lib = {}
    for key, hint, partial in recorder.lib_calls if calls is None else calls:
        rec = partial if partial is not None else recorder.records.get(key) if key is not None else None
        if rec is not None and not isinstance(rec, _Raised):
            _lib_closes(rec, hint, lib)
    if not lib:
        return None
    trade = _trading_closes(data, result)
    if None in trade:   # Type A, one symbol: every lib Close this run fetched
        pool = {None: [a for arrs in lib.values() for a in arrs]}
    else:
        pool = lib
    judged = [k for k in sorted(trade, key=str) if pool.get(k)]
    if not judged:
        return None
    per = max(1, min(NOMATCH_PER_SYMBOL, NOMATCH_TOTAL // len(judged)))
    left = NOMATCH_TOTAL
    for k in judged:
        if left <= 0:
            break
        want = _sig10(_sample(_priced(trade[k]), min(per, left)))
        left -= len(want)
        found = np.zeros(len(want), dtype=bool)
        for arr in pool[k]:
            found |= np.isin(want, _sig10(_priced(arr)))
            if found.all():
                break
        if not found.all():
            return True
    return False


def _lookahead_positions(result, warmup):
    """compute_fn output → what the backtest actually trades on, post-WARMUP:
    Type A → float Series (ffill + fillna(0), NaN = hold, as run() does);
    Type C → DataFrame of weights with the asset columns of price_df['close'];
    None when the shape is not one run() understands."""
    if isinstance(result, tuple) and result and isinstance(result[0], pd.Series):
        result = result[0]
    if isinstance(result, pd.Series):
        return result.iloc[warmup:].astype(float).ffill().fillna(0.0)
    if isinstance(result, tuple) and len(result) >= 2 and isinstance(result[0], np.ndarray):
        w, price_df = result[0], result[1]
        try:
            cols = list(price_df['close'].columns)
        except Exception:
            cols = list(range(w.shape[1]))
        if w.ndim != 2 or len(cols) != w.shape[1] or len(price_df.index) != w.shape[0]:
            return None
        return pd.DataFrame(w.astype(float), index=price_df.index, columns=cols).iloc[warmup:]
    return None


def _lookahead_diff(full, part, cut, excused=()):
    """First bar before `cut` where the truncated run disagrees with the full one, as
    (timestamp, column or None, full value, truncated value) — or None if they agree.

    `excused`: bars lib.data.align_feed itself cut from the end of the truncated run (a feed
    row due by their close is not in the data — live refuses those bars). A row that never
    lands, a market holiday on the TW / US weekday calendars, is such a cut in the truncated
    run but a held NaN mid-history in the full one: no value was computed for the bar, so it
    is not compared. Only bars absent from the truncated run are excused."""
    shared = full.index[full.index < cut]
    if len(excused):
        shared = shared[~(shared.isin(excused) & ~shared.isin(part.index))]
    if isinstance(full, pd.Series):
        a = full.loc[shared].to_numpy()
        b = part.reindex(shared).to_numpy()
        bad = ~np.isclose(a, b, rtol=LOOKAHEAD_RTOL, atol=LOOKAHEAD_ATOL, equal_nan=True)
        if bad.any():
            i = int(np.flatnonzero(bad)[0])
            return shared[i], None, a[i], b[i]
        return None
    f = full.loc[shared]
    a = f.to_numpy(dtype=float)
    b = part.reindex(index=shared, columns=f.columns).to_numpy(dtype=float, copy=True)
    # an asset the truncated run never saw counts as flat there — it must not have held
    # weight before the cut in the full run either
    unseen = ~np.asarray(f.columns.isin(part.columns))
    b[:, unseen] = np.nan_to_num(b[:, unseen], nan=0.0)
    bad = ~np.isclose(np.nan_to_num(a, nan=0.0), np.nan_to_num(b, nan=0.0),
                      rtol=LOOKAHEAD_RTOL, atol=LOOKAHEAD_ATOL) | (np.isnan(a) != np.isnan(b))
    if bad.any():
        i, j = (int(x[0]) for x in np.nonzero(bad))
        return shared[i], f.columns[j], a[i, j], b[i, j]
    return None


def _frames(obj, depth=0):
    """DataFrames inside a fetch_data output (tuple / list / dict, two levels deep)."""
    if isinstance(obj, pd.DataFrame):
        return [obj]
    if depth < 2 and isinstance(obj, (tuple, list)):
        return [f for v in obj for f in _frames(v, depth + 1)]
    if depth < 2 and isinstance(obj, dict):
        return [f for v in obj.values() for f in _frames(v, depth + 1)]
    return []


def _lookahead_column_cuts(result, data, index, lo_hard, lo_pool, skip):
    """Type C cut positions k (bars >= index[k] removed) where a symbol has not started yet,
    at most two. A symbol's start is its first priced bar in price_df['close'] (weights are 0,
    never NaN, before a listing). A cut at k only catches a rank over a not-yet-listed symbol
    when that symbol already has OTHER data (fundamentals, revenue…) before k and its price
    starts at or after k — so the cuts are chosen to cover the most such symbols, from the
    fetch_data frames that share close's columns. With none of those, fall back to the latest
    start and the earliest one past the pool floor. A settlement bar steps the cut earlier
    (keeps the symbol absent), never below the pool floor once the pick was above it.
    → (cuts, notes): notes name the fetch_data frames that could not be read — only that frame
    is left out of the choice."""
    if not (isinstance(result, tuple) and len(result) >= 2 and isinstance(result[0], np.ndarray)):
        return [], []
    n = len(index)
    try:
        close = result[1]['close']
        has = close.notna().to_numpy()
        start = np.where(has.any(axis=0), has.argmax(axis=0), n)
    except Exception:
        return [], []
    first, notes = np.full(len(close.columns), n), []
    for i, f in enumerate(_frames(data)):
        try:
            if not len(f.columns.intersection(close.columns)) or f.columns.has_duplicates:
                continue
            got = f.reindex(index=index, columns=close.columns).notna().to_numpy()
            first = np.minimum(first, np.where(got.any(axis=0), got.argmax(axis=0), n))
        except Exception as e:
            notes.append(f"fetch_data frame #{i + 1} skipped when placing it ({str(e)[:80]})")
    live = (start >= lo_hard) & (start < n)
    lo_c, hi_c = first[live], start[live]
    early = lo_c < hi_c                      # data before its first priced bar
    picks = []
    if early.any():
        lo_c, hi_c = lo_c[early], hi_c[early]
        cand = np.unique(hi_c)
        if (cand >= lo_pool).any():
            cand = cand[cand >= lo_pool]
        cover = (lo_c[None, :] < cand[:, None]) & (cand[:, None] <= hi_c[None, :])
        for _ in range(2):
            if not cover.any():
                break
            i = int(cover.sum(axis=1).argmax())
            picks.append(int(cand[i]))
            cover &= ~cover[i][None, :]
    else:
        starts = sorted({int(k) for k in hi_c})
        picks = [starts[-1]] if starts else []
        picks += [k for k in starts if k >= lo_pool][:1]
    out = []
    for k in picks:
        floor = lo_pool if k >= lo_pool else lo_hard
        while k > floor and skip[k - 1]:
            k -= 1
        if not skip[k - 1] and k not in out:
            out.append(k)
    return out, notes


def _lookahead_skip_mask(result, data, index):
    """Bars that must not be the LAST bar of a truncated run: settlement bars. Both
    settlement helpers mark the bar before a roll only once the roll is visible
    (settlement_signals_from_db needs the next bar's instrument_id; txf_settlement_mask
    stops at index.max()), so cutting right after one would read as a look-ahead. That
    dependence is a real live gap of its own, tracked separately — not this check's call."""
    n    = len(index)
    skip = np.zeros(n, dtype=bool)
    ea   = None
    if isinstance(result, tuple) and len(result) >= 2 and isinstance(result[0], pd.Series):
        ea = result[1]
    elif isinstance(result, tuple) and len(result) >= 3 and isinstance(result[0], np.ndarray):
        ea = result[2]
    if ea is not None:
        try:
            if hasattr(ea, 'reindex'):
                skip |= ea.reindex(index).fillna(False).to_numpy(dtype=bool)
            else:
                arr = np.asarray(ea, dtype=bool)
                if len(arr) == n:
                    skip |= arr
        except Exception:
            pass
    if isinstance(data, pd.DataFrame) and 'instrument_id' in data.columns:
        inst = data['instrument_id'].reindex(index)
        skip |= (inst != inst.shift(-1)).fillna(False).to_numpy(dtype=bool)
    return skip


_NEWER_LIB_RE = re.compile(r"(\w+)\(\) got an unexpected keyword argument '(\w+)'")


def _raise_if_newer_lib(e):
    """A lib function called with an argument it does not take: a typo, or a strategy written on
    a newer lib — one sentence that names the arguments it does take, not a traceback (a live
    tick's output reaches the user through manager/alert_failure.py)."""
    import difflib, inspect
    m = _NEWER_LIB_RE.search(str(e))
    fn = m and next((f for name, mod in list(sys.modules.items()) if name.startswith('lib.')
                     for f in (vars(mod).get(m.group(1)),) if callable(f)), None)   # not getattr: lib.data's module __getattr__ raises
    if not fn:
        return
    try:
        params = [p for p in inspect.signature(fn).parameters if p not in ('args', 'kwargs')]
    except (TypeError, ValueError):
        params = []
    close = difflib.get_close_matches(m.group(2), params, n=1)
    raise SystemExit(
        f"❌ {m.group(1)}() has no argument {m.group(2)}= in this machine's lib — a typo, or a strategy "
        f"written on a newer lib."
        + (f" Did you mean {close[0]}=?" if close else "")
        + (f" It takes: {', '.join(params)}." if params else "")
        + " Your own strategy: fix the name. A strategy from elsewhere (library, another machine) that "
          "uses it as written: update first (say 「更新」 / press Update), then run it again.") from e


def _lookahead_source_hints(config):
    """Lines of the strategy file that match a known look-ahead pattern — attached to a
    refusal only (never a finding on their own: `shift(-1)` in a comment is harmless)."""
    path = config.get('__file__')
    if not path:
        return []
    try:
        lines = Path(path).read_text(encoding='utf-8-sig').splitlines()
    except OSError:
        return []
    hints = []
    for no, line in enumerate(lines, 1):
        code = line.split('#', 1)[0]
        for pat, why in _LOOKAHEAD_PATTERNS:
            if pat in code:
                hints.append(f"line {no}: {line.strip()[:120]}  ← {why}")
                break
    return hints[:8]


def _lookahead_check(config, fetch_data_fn, compute_fn, hdrs, data, result, recorder, compute_s=0.0,
                     meta=None):
    """Truncation-invariance verdict for this backtest:
      ('pass', detail) | ('partial', detail) | ('skip', reason) |
      ('leak', (cut, ts, col, full_v, part_v, how, missing)) — `missing`: columns of the full
      run absent from the truncated one (Type C), [] otherwise.

    Two replay modes, best first: 'fetch' re-runs fetch_data on recorded lib.data results
    (covers _add_indicators), 'compute' re-runs compute_signals on the truncated fetch_data
    output. A mode is used only if its untruncated replay reproduces the real result
    exactly — that control is what separates a look-ahead from a nondeterministic strategy
    or a fetch_data the replay cannot stand in for. Checker trouble never refuses a
    backtest ('skip'); only a reproduced, cut-dependent difference does ('leak').
    `meta` (a dict) receives 'cuts': how many truncated runs completed."""
    import contextlib, io
    meta = {} if meta is None else meta
    meta['cuts'] = 0
    since, budget, n_cuts = None, LOOKAHEAD_BUDGET_S, LOOKAHEAD_CUTS
    if os.environ.get(LOOKAHEAD_FROM_ENV):
        since = pd.Timestamp(os.environ[LOOKAHEAD_FROM_ENV])   # malformed → 'skip' (checker error)
        if since is pd.NaT:
            raise ValueError(f'{LOOKAHEAD_FROM_ENV} is not a date')
        budget, n_cuts = LOOKAHEAD_FROM_BUDGET_S, LOOKAHEAD_FROM_CUTS
    if compute_s > 2 * budget:
        return 'skip', (f'compute_signals took {compute_s:.0f}s — the check re-runs it at least '
                        f'twice, over the {budget:.0f}s budget')
    warmup = int(config.get('WARMUP', 0) or 0)
    full   = _lookahead_positions(result, warmup)
    if full is None or len(full) == 0:
        return 'skip', 'compute_signals output is not a shape the check understands'
    if isinstance(result, pd.Series):
        index = result.index
    elif isinstance(result[0], pd.Series):
        index = result[0].index
    else:
        index = result[1].index
    if not isinstance(index, pd.DatetimeIndex) or not index.is_monotonic_increasing:
        return 'skip', 'the bar index is not a sorted DatetimeIndex'

    trims = []

    def via_fetch(cut):
        try:
            import lib.data as _data
        except ImportError:   # half-updated workspace: nothing is recorded, nothing excused
            _data = None
        if _data is not None:
            _data._feed_trims = []
        try:
            with recorder.replaying(cut, index):
                out = compute_fn(fetch_data_fn(hdrs))
        finally:
            trims[:] = getattr(_data, '_feed_trims', None) or []
            if _data is not None:
                _data._feed_trims = None
        if recorder.missed:
            raise _ReplayMiss(recorder.missed)
        return out

    def via_compute(cut):
        trims[:] = []
        return compute_fn(_truncate(data, cut, index))

    def quiet(fn, cut):
        with contextlib.redirect_stdout(io.StringIO()):
            return _lookahead_positions(fn(cut), warmup)

    started, why_not = time.monotonic(), []
    modes = ([('fetch', via_fetch)] if recorder is not None and recorder.usable and recorder.records
             else []) + [('compute', via_compute)]
    for how, fn in modes:
        try:
            same = quiet(fn, None)
        except (Exception, SystemExit) as e:
            why_not.append(f"{how}: {e}"[:160])
            continue
        if same is None or _lookahead_diff(full, same, index[-1] + pd.Timedelta(days=36500)) is not None:
            why_not.append(f"{how}: re-running on identical data gave a different result "
                           f"(nondeterministic strategy?)")
            continue
        n    = len(index)
        lo   = max(warmup + 20, n // 3)
        if n - 1 <= lo:
            return 'skip', f'only {n} bars (WARMUP {warmup}) — too short to test'
        skip = _lookahead_skip_mask(result, data, index)
        fixed, notes = _lookahead_column_cuts(result, data, index, warmup + 20, lo, skip)
        # "drop the last bar" is also outside the budget: a slow strategy may only get the
        # fixed cuts, and a leak that shows only on the newest bar needs this one
        always = fixed + ([n - 1] if not skip[n - 2] and n - 1 not in fixed else [])
        rng  = np.random.default_rng(LOOKAHEAD_SEED)
        if since is not None:
            if index.tz is not None:
                since = since.tz_localize(index.tz) if since.tz is None else since.tz_convert(index.tz)
            k0 = min(max(lo, int(index.searchsorted(since))), n - 1)
            pool = ([n - 1] + list(rng.permutation(np.arange(k0, n - 1)))
                    + list(rng.permutation(np.arange(lo, k0))))
        else:
            pool = [n - 1] + list(rng.permutation(np.arange(lo, n - 1)))
        cuts = fixed + [k for k in pool if not skip[k - 1] and k not in fixed][:n_cuts]
        if not cuts:
            return 'skip', 'every candidate cut sits on a settlement bar'
        ran, errors, fixed_ran, fixed_dropped, fixed_err = 0, [], 0, 0, []
        for k in cuts:
            if k not in always and ran and time.monotonic() - started > budget:
                break
            cut = index[k]
            err = None
            try:
                part = quiet(fn, cut)
            except (Exception, SystemExit) as e:
                part, err = None, str(e)[:120]
            if err is None and part is None:
                err = 'truncated run returned an unexpected shape'
            if err is None and len(part) >= len(full):  # the replay did not actually lose the tail
                err = 'truncation did not shorten the data'
            if err is not None:
                errors.append(err)
                if k in fixed:
                    fixed_err.append(err)
                continue
            ran += 1
            meta['cuts'] = ran
            missing = (list(full.columns.difference(part.columns, sort=False))
                       if isinstance(full, pd.DataFrame) and isinstance(part, pd.DataFrame) else [])
            if k in fixed:
                fixed_ran += 1
                fixed_dropped += bool(missing)
            d = _lookahead_diff(full, part, cut, excused=pd.DatetimeIndex(trims))
            if d is not None:
                return 'leak', (cut,) + d + (how, missing)
        if ran == 0:
            why_not.append(f"{how}: every truncated run failed ({'; '.join(errors[:2])})")
            continue
        scope = 'fetch_data + compute_signals' if how == 'fetch' else 'compute_signals only'
        detail = f"{ran} truncation point(s), {scope}"
        # say what the symbol-set cuts actually established — a cut that ran but kept every
        # column (row-truncated replay, a strategy that reindexes to a fixed universe) proves
        # nothing about ranking stocks before they listed
        detail += ''.join(f"; {x}" for x in notes)
        if fixed_dropped:
            return 'pass', detail + f"; {fixed_dropped} of them dropped not-yet-listed symbols"
        if fixed_ran:
            return 'partial', detail + ("; the symbol-set check did not take effect (the columns "
                                        "are still there after truncation)")
        if fixed:
            return 'partial', detail + ("; the symbol-set cut failed to run: "
                                        + (fixed_err[0] if fixed_err else 'not reached'))
        return 'pass', detail
    return 'skip', '; '.join(why_not) or 'no replay mode available'


def _enforce_lookahead(config, fetch_data_fn, compute_fn, hdrs, data, result, recorder, compute_s=0.0):
    """Backtest gate. A reproduced look-ahead refuses the backtest (SystemExit before any
    stats.json / version / chart is written — same shape as the settlement-mask guard): the
    numbers of a strategy that reads the future are fiction, and a version frozen from them
    would be the one that gets deployed. Anything short of a proven difference only warns.
    Returns how many truncation points ran."""
    meta = {}
    try:
        verdict, info = _lookahead_check(config, fetch_data_fn, compute_fn, hdrs, data,
                                         result, recorder, compute_s, meta)
    except Exception as e:  # the checker itself broke — never take the backtest down with it
        verdict, info = 'skip', f'checker error: {e}'
    _write_lookahead_verdict('fail' if verdict == 'leak' else verdict,
                             cuts=meta.get('cuts', 0), compute_s=compute_s)
    if verdict == 'pass':
        logging.info("look-ahead check passed: %s", info)
        print(f"  Look-ahead check: passed ({info})")
        return meta.get('cuts', 0)
    if verdict == 'partial':   # the cuts that ran agree, but ranking before listing is unproven
        logging.warning("look-ahead check passed with a gap: %s", info)
        print(f"  ⚠️ Look-ahead check passed with a gap — NOT verified for a rank over stocks not "
              f"listed yet: {info}")
        return meta.get('cuts', 0)
    if verdict == 'skip':
        logging.warning("look-ahead check skipped: %s", info)
        print(f"  ⚠️ Look-ahead check skipped — this backtest is NOT verified free of look-ahead: {info}")
        return meta.get('cuts', 0)
    cut, ts, col, full_v, part_v, how, missing = info
    where = f"{ts}" + (f" [{col}]" if col is not None else "")
    scope = ('fetch_data (incl. _add_indicators) + compute_signals' if how == 'fetch'
             else 'compute_signals')
    lines = [
        "❌ 偷看未來 (look-ahead): a bar's position changed when LATER bars were removed.",
        f"❌ Removed every bar from {cut} on and re-ran {scope}: at {where} the full data "
        f"gives {full_v:g}, the data that existed at that time gives {part_v:g}.",
        "❌ A causal strategy gives the same value at bar t whether or not bars after t exist. "
        "Usual causes: shift(-n), bfill, rolling(center=True), a mean/std/min/max/percentile/rank "
        "over the WHOLE series (use rolling/expanding), resample(label='left') joined back onto "
        "shorter bars (use label='right', closed='left'), merge_asof(direction='forward'), an "
        "external feed (三大法人, 融資, PCR, alpha…) join/ffilled onto bars that close before it "
        "is published (attach it with lib.data.align_feed). "
        "Type C: the old _rebalance_mask `(s != s.shift(-1)).fillna(True)` does this — use "
        "`(s != s.shift(1)).to_numpy()` (first bar of each period).",
    ]
    if missing:
        # a weight that moved on a symbol present in both runs is the denominator effect; one on
        # a missing symbol is a position held before it existed, which has other causes too
        rule = ("a cross-sectional rank/mean/percentile must first mask stocks that did not exist "
                "yet or whose data is incomplete at that point." if col not in missing else
                "possibly a cross-sectional rank/mean/percentile, or weights over all columns, that "
                "did not first mask stocks that did not exist yet or whose data is incomplete at "
                "that point.")
        lines.append(f"❌ {len(missing)} column(s) exist in the full data but not at the cut, e.g. "
                     f"{', '.join(map(str, missing[:8]))} — {rule}")
    lines += [f"❌ {h}" for h in _lookahead_source_hints(config)]
    lines.append("❌ Backtest refused — fix it so every bar uses only data up to its own close, then re-run.")
    msg = '\n'.join(lines)
    logging.error(msg)
    raise SystemExit(msg)


def _write_lookahead_verdict(verdict, cuts=0, compute_s=None, guard=None):
    """OOS dedicated machine: the look-ahead verdict (pass / partial / skip / fail) or a guard's
    refusal (guard_refused) as JSON at $BLAVE_LOOKAHEAD_VERDICT — printed lines are all a fleet
    run gets. Fixed fields only, no free text: coord's collect step parses this file."""
    path = os.environ.get(LOOKAHEAD_VERDICT_ENV)
    if not path:
        return
    path = Path(path)
    if not path.is_absolute():
        path = _REPO_ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json_atomic(path, {
        'verdict':   verdict,
        'guard':     guard,
        'cuts':      int(cuts),
        'compute_s': None if compute_s is None else round(float(compute_s), 3),
        'from':      os.environ.get(LOOKAHEAD_FROM_ENV) or None,
    })


def _refuse_zero_trades_c(name):
    """Type C backtest whose weights were zero on every bar (from flat, any nonzero weight is a
    trade). Refused like a look-ahead failure — no stats.json, no version: 2026-10-03 the data
    quota ran out mid-fetch, the universe came back near-empty and a 0-trade backtest was filed
    as the strategy's result. The run cannot tell missing data from a strategy that truly held
    nothing, so it names both."""
    msg = '\n'.join([
        f"❌ {name}: 0 trades — the weight vector was zero on every bar, so there is no backtest to keep.",
        "❌ Possible causes: (1) data missing — look above for `[batch] … failed` / fetch errors, or "
        "symbols that returned no rows in this range (a quota or upstream outage: re-run later, do not "
        "change the strategy); (2) the selection or entry condition never fires on this data — check "
        "thresholds against the data's actual range; (3) weights became NaN / 0 after alignment "
        "(universe filter, rebalance mask, feed join); (4) the strategy truly holds nothing in this "
        "span — a longer START would show it trade.",
        # Not 「Backtest refused」: the restore re-run classifier reads that as final (no 再跑一次 button),
        # and a data gap is often temporary.
        "❌ No backtest kept — no stats.json or version was written. Tell the user which of these it is "
        "before changing anything.",
    ])
    logging.error(msg)
    raise SystemExit(msg)


def _weight_row_warnings(weights, index):
    """Type C weight rows the backtest will silently mis-book: gross above 1 (tied ranks
    under rank()'s default method='average' give 1.5 for a top-2 of [3,3,3,1]) and
    non-finite entries (NaN turns the whole equity curve NaN). Warn, not refuse — a
    deliberately levered portfolio is legal, it just has to be said out loud."""
    out = []
    w = np.asarray(weights, dtype=float)
    if w.ndim != 2 or not len(w):
        return out
    bad = ~np.isfinite(w).all(axis=1)
    if bad.any():
        out.append(f"{int(bad.sum())} weight row(s) contain NaN/inf (first {index[int(np.flatnonzero(bad)[0])]}) "
                   f"— fill them (0.0 = flat) or the equity curve turns NaN")
    gross = np.nansum(np.abs(w), axis=1)
    over = gross > 1 + 1e-6
    if over.any():
        i = int(np.flatnonzero(over)[0])
        out.append(f"{int(over.sum())} weight row(s) sum above 1 in absolute value (max {gross.max():.3f}, "
                   f"first {index[i]}) — that is leverage. Tied ranks do this: use "
                   f"rank(method='first'), or divide each row by max(1, its gross).")
    return out


def _dead_member_warnings(close_df, interval):
    """UNIVERSE members that stopped trading before the data ends (lib.bar_ready.dead_members,
    the rule the scheduler stops waiting by). Warned, not refused: their last price is held flat
    from then on, so compute_signals can still give them weight — live, an order for a delisted id."""
    from lib.bar_ready import dead_members, interval_to_timedelta, naive_utc
    from lib.data import tw_not_trading
    try:
        last = close_df.apply(lambda col: col.last_valid_index()).dropna()
        if len(last) < 2:
            return []
        try:
            td = interval_to_timedelta(interval or '')
        except ValueError:
            td = None
        latest = {str(k): naive_utc(v) for k, v in last.items()}
        dead = dead_members(latest, tw_not_trading(latest), td)
    except Exception as e:  # a warning must never take the backtest down
        logging.info("delisted-member check skipped: %s", e)
        return []
    if not dead:
        return []
    shown = ', '.join(f"{k} (last {latest[k]:%Y-%m-%d})" for k in dead[:10]) + (' …' if len(dead) > 10 else '')
    return [f"{len(dead)} UNIVERSE symbol(s) stopped trading before the data ends (delisted or suspended): "
            f"{shown} — their last price is held flat after that, so they can still be ranked and weighted, "
            f"and live that weight becomes an order for a symbol that no longer trades. Remove the "
            f"delisted ones from UNIVERSE."]


def typec_live_state(weights, price_df, now=None, market='swap'):
    """The state.json a Type C live tick writes (lib.portfolio.aggregate_portfolio
    reads it): {'type': 'portfolio', 'weights': {SYMBOL: w}, 'rebalance_at',
    'bar_at', 'updated_at'}.

    weights = the LAST row of the weight matrix — the backtest holds row t
    during bar t+1, so the row the live tick computes at bar t's close is the
    target from now on (Type A takes its last signal the same way). NaN = 0.
    Symbols are price_df['close']'s columns, dashless upper like single-symbol
    states. rebalance_at = the first bar of the trailing run of identical rows:
    with the template's rebalance mask it is the period's rebalance bar and
    stays put until the next one — the "new signal" marker (resume_wait)."""
    w = np.nan_to_num(np.asarray(weights, dtype=float), nan=0.0)
    close = price_df['close']
    idx = close.index
    last = w[-1]
    i = len(w) - 1
    while i > 0 and np.allclose(w[i - 1], last, rtol=0, atol=1e-12):
        i -= 1
    syms = [str(c).replace('-', '').upper() for c in close.columns]
    total = float(np.abs(last).sum())
    if total > 1 + 1e-9:
        logging.warning(f"Type C weights sum to {total:.4f} > 1 — traded as computed "
                        f"(the backtest does the same)")
    return {'type': 'portfolio', 'market': market,
            'weights': {s: round(float(x), 10) for s, x in zip(syms, last)},
            'rebalance_at': int(pd.Timestamp(idx[i]).timestamp()),
            'bar_at': int(pd.Timestamp(idx[-1]).timestamp()),
            'updated_at': int(now if now is not None else time.time())}


_TW_STOCK_RE = re.compile(r"^\d{4,6}[A-Z]?(?:\.TWO?)?$")
TW_CLOSE_FIELDS = ('raw_closes', 'raw_close_dates', 'raw_closes_est', 'raw_close_want')
# the price lookup is display-only and runs after the tick's state.json is saved, in a child
# process killed after this many seconds — lib.data's batch fetch retries for minutes and its
# thread pools are joined at interpreter exit, so a thread could not bound the tick
TW_CLOSE_BUDGET_S = 10
# "module:function" the child calls with (codes, start, end, headers)
TW_CLOSE_FETCH = 'lib.data:fetch_twstock_price_batch'
# and with (code, schema, headers) → [date, close] for an intraday Type A: the bar paper fills at
TW_INTRADAY_FETCH = 'lib.paper_data:tw_intraday_close'
# a close still short of its round's date (that day's bar not in yet) is retried each tick for
# this long, then kept as an estimate
TW_CLOSE_WANT_DAYS = 7


def tw_carry_closes(prev, targets, end_date):
    """The Taiwan-stock sizing closes this tick can carry without any I/O, and what is left
    to price. The portfolio page (shell trade.js trTwLots, runtime portfolio_reporter.tw_lots)
    turns them into whole lots. Returns (fields, need): fields = {raw_closes: {SYM: px},
    raw_close_dates: {SYM: date}, raw_closes_est: [SYM], raw_close_want: {SYM: date}} (only the
    non-empty ones), need = {SYM: (want date, estimate)}.

    A symbol is priced once, at the close of the round its target changed (want = that round's
    Taipei date), and carried while the target holds — a daily re-price would move the shares
    every day and ask for orders nobody needs. A close dated before its want (that day's bar was
    not in yet) is carried as an estimate and asked for again until the want-day close arrives
    or TW_CLOSE_WANT_DAYS pass. A state from before these fields (same target, no close) is
    priced at the latest close and stays an estimate."""
    prev = prev if isinstance(prev, dict) else {}
    if isinstance(prev.get('weights'), dict):
        before = {str(k).replace('-', '').upper(): v for k, v in prev['weights'].items()}
    elif prev.get('symbol'):
        before = {str(prev['symbol']).replace('-', '').upper(): prev.get('position', 0)}
    else:
        before = {}
    get = lambda k: prev.get(k) if isinstance(prev.get(k), dict) else {}
    old_px, old_dt, old_want = get('raw_closes'), get('raw_close_dates'), get('raw_close_want')
    old_est = prev.get('raw_closes_est') if isinstance(prev.get('raw_closes_est'), list) else []
    old_est = {x for x in old_est if isinstance(x, str)}
    closes, dates, est, want, need = {}, {}, set(), {}, {}
    for sym, tgt in targets.items():
        try:
            tgt = float(tgt)
        except (TypeError, ValueError):
            continue
        if not _TW_STOCK_RE.match(sym) or not math.isfinite(tgt) or tgt == 0:
            continue
        try:
            same = sym in before and abs(float(before[sym]) - tgt) <= 1e-9
        except (TypeError, ValueError):
            same = False
        if not same:
            need[sym] = (end_date, False)
            continue
        px, dt = old_px.get(sym), old_dt.get(sym)
        if not (isinstance(px, (int, float)) and not isinstance(px, bool) and math.isfinite(px)
                and px > 0 and isinstance(dt, str)):
            need[sym] = (end_date, True)
            continue
        closes[sym], dates[sym] = float(px), dt
        w = old_want.get(sym)
        if isinstance(w, str) and dt < w:
            est.add(sym)
            if (pd.Timestamp(end_date) - pd.Timestamp(w)).days <= TW_CLOSE_WANT_DAYS:
                want[sym] = w
                need[sym] = (w, False)
        elif sym in old_est and not isinstance(w, str):
            est.add(sym)
    fields = {}
    if closes:
        fields['raw_closes'], fields['raw_close_dates'] = closes, dates
    if est:
        fields['raw_closes_est'] = sorted(est)
    if want:
        fields['raw_close_want'] = want
    return fields, need


# The child: {groups: {day: [code]}, hdrs, fn, paths, budget_s} on stdin → one "TWCLOSE {day:
# {code: [date, close]}}" line, the last raw close on or before each day. It ends itself with
# os._exit — on success, on error, and from a timer just past the parent's budget — so neither
# lib.data's thread pools (joined at a normal exit) nor a killed parent leave it running.
_TW_CLOSE_CHILD = r"""
import json, os, sys
try:
    p = json.load(sys.stdin)
    import threading
    t = threading.Timer(float(p['budget_s']) + 2, os._exit, (0,))
    t.daemon = True
    t.start()
    sys.path[:0] = p['paths'] + [os.getcwd()]
    import importlib, math
    import pandas as pd
    m, a = p['fn'].split(':')
    f = getattr(importlib.import_module(m), a)
    out = {}
    intraday = p.get('intraday') or {}
    if intraday:
        m, a = p['ifn'].split(':')
        fi = getattr(importlib.import_module(m), a)
    for day, codes in p['groups'].items():
        res = out.setdefault(day, {})
        daily = []
        for code in codes:
            try:
                if code not in intraday:
                    raise LookupError
                d, px = fi(code, intraday[code], p['hdrs'])
                if d <= day and math.isfinite(px) and px > 0:
                    res[code] = [d, float(px)]
                    continue
            except Exception:
                pass
            daily.append(code)   # no intraday bar: the daily close, an estimate until its day lands
        if not daily:
            continue
        start = (pd.Timestamp(day) - pd.Timedelta(days=14)).strftime('%Y-%m-%d')
        got = f(list(daily), start, day, p['hdrs']) or {}
        for code in daily:
            try:
                df = got.get(code)
                c = df['Close'][df['Close'] > 0].dropna()
                if getattr(c.index, 'tz', None) is not None:
                    c.index = c.index.tz_convert('Asia/Taipei').tz_localize(None)
                c = c[c.index <= pd.Timestamp(day)]   # never a close after the round's own day
                px = float(c.iloc[-1])
                if math.isfinite(px) and px > 0:
                    res[code] = [pd.Timestamp(c.index[-1]).strftime('%Y-%m-%d'), px]
            except Exception:
                pass
    sys.stdout.write('\nTWCLOSE ' + json.dumps(out) + '\n')
    sys.stdout.flush()
finally:
    os._exit(0)
"""


def _tw_fetch_child(groups, hdrs, budget_s, intraday=None):
    """{day: {code: [date, close]}} from a child process, or None when it failed or ran past
    budget_s (then it is killed — that pid only). Headers go over stdin, never argv.
    intraday = {code: schema}: those codes at their latest unadjusted bar (TW_INTRADAY_FETCH)."""
    import subprocess, sys
    payload = json.dumps({'groups': groups, 'hdrs': hdrs, 'fn': TW_CLOSE_FETCH, 'budget_s': budget_s,
                          'intraday': intraday or {}, 'ifn': TW_INTRADAY_FETCH,
                          'paths': [str(Path(__file__).resolve().parent.parent)]})
    # -E, not -I: -I also drops the user site, and a cloud machine's pandas may live there
    # (pip3 at provisioning on a PEP 668 image, or the agent's own --user installs)
    proc = subprocess.Popen([sys.executable, '-E', '-c', _TW_CLOSE_CHILD], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        out, _ = proc.communicate(payload.encode(), timeout=budget_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        logging.warning("Taiwan target close: lookup over %ss, killed (retried next tick)", budget_s)
        return None
    for line in reversed(out.decode('utf-8', 'replace').splitlines()):
        if line.startswith('TWCLOSE '):
            return json.loads(line[8:])
    logging.warning("Taiwan target close not recorded (exit %s, retried next tick)", proc.returncode)
    return None


def tw_fetch_closes(fields, need, hdrs, budget_s=None, schema=None):
    """fields (tw_carry_closes) with the `need` symbols priced from the unadjusted daily close
    (fetch_twstock_price_batch, as a broker app shows, with its CDN / no-key fallback and month
    cache). The strategy's own close cannot be used: lib.data's dividend adjustment is anchored
    at the fetch window's start (2330 on 2026-10-16: 2420 from a 10-day window, 2755.89 from
    2020). schema (an intraday Type A, paper_data.tw_intraday_schema): its latest unadjusted
    bar instead — the bar paper fills at (lib/paper_data._tw_stock_price), so mid-session the
    page does not size at the day before's close; that bar unreadable → the daily close.
    A close dated before its want is recorded as an estimate with raw_close_want, asked
    for again next tick. None = nothing new (failed or over the budget) — the next tick
    retries; the caller has already saved the state without it."""
    budget_s = TW_CLOSE_BUDGET_S if budget_s is None else budget_s
    groups = {}
    for sym, (day, _e) in need.items():
        groups.setdefault(day, {})[re.sub(r'\.TWO?$', '', sym)] = sym
    intraday = {c: schema for codes in groups.values() for c in codes} if schema else None
    got = _tw_fetch_child({d: sorted(c) for d, c in groups.items()}, hdrs, budget_s, intraday)
    if not got:
        return None
    out = {k: dict(v) if isinstance(v, dict) else list(v) for k, v in fields.items()}
    closes, dates = out.setdefault('raw_closes', {}), out.setdefault('raw_close_dates', {})
    est, want = set(out.get('raw_closes_est', [])), out.setdefault('raw_close_want', {})
    changed = False
    for day, codes in groups.items():
        for code, sym in codes.items():
            try:
                d, px = got[day][code]
                d, px = str(d), float(px)
            except (KeyError, TypeError, ValueError):
                continue
            if not (math.isfinite(px) and px > 0) or d > day:
                continue
            if sym in closes and dates.get(sym, '') >= d:
                continue   # the bar asked for is still not in: keep what is carried
            closes[sym], dates[sym], changed = px, d, True
            if need[sym][1]:   # a pre-field state: no round to wait for, an estimate for good
                est.add(sym)
            elif d < day:
                est.add(sym)
                want[sym] = day
            else:
                want.pop(sym, None)
                est.discard(sym)
    if not changed:
        return None
    out['raw_closes_est'] = sorted(est)
    return {k: v for k, v in out.items() if v}


def _preview_raw_closes(preview, hdrs):
    """preview + raw_closes {SYM: unadjusted close} for its Taiwan stocks, the close paper fills
    at: the save dialog sizes shares from it. The preview's own close is the strategy's adjusted
    one, anchored at the fetch window's start (tw_fetch_closes). The lookup is the live path's
    child process under TW_CLOSE_BUDGET_S; failed or over it = the preview without the field (the
    dialog falls back). Never fails the run."""
    try:
        if not preview or preview.get('bar_at') is None:
            return preview
        syms = [preview.get('symbol')] if preview.get('type') == 'signal' else list(preview.get('closes') or {})
        codes = {re.sub(r'\.TWO?$', '', s): s for s in syms if isinstance(s, str) and _TW_STOCK_RE.match(s)}
        if not codes:
            return preview
        day = _taipei_date(pd.Timestamp(int(preview['bar_at']), unit='s'))
        got = _tw_fetch_child({day: sorted(codes)}, hdrs, TW_CLOSE_BUDGET_S) or {}
        raw = {}
        for code, sym in codes.items():
            try:
                d, px = got[day][code]
                d, px = str(d), float(px)
            except (KeyError, TypeError, ValueError):
                continue
            if math.isfinite(px) and px > 0 and d <= day:
                raw[sym] = px
        return dict(preview, raw_closes=raw) if raw else preview
    except Exception as e:
        logging.warning("backtest preview: Taiwan unadjusted close skipped: %s", e)
        return preview


def _tw_closes_after_save(strategy_name, state, prev, targets, bar_ts, hdrs, schema=None):
    """Carry what needs no I/O into `state`, save it, then price the rest under a time budget
    and save again only if something new came in. Never fails the tick: the target position
    is on disk before any of this can go wrong."""
    need = {}
    try:
        for k in TW_CLOSE_FIELDS:
            state.pop(k, None)
        fields, need = tw_carry_closes(prev, targets, _taipei_date(bar_ts))
        state.update(fields)
    except Exception as e:
        logging.warning("Taiwan target close carry skipped: %s", e)
    save_state(strategy_name, state)
    if not need:
        return
    try:
        path = f'strategies/{strategy_name}/state.json'
        saved = os.stat(path).st_mtime_ns
        more = tw_fetch_closes({k: state[k] for k in TW_CLOSE_FIELDS if k in state}, need, hdrs,
                               schema=schema)
        # another writer (an agent's hand-run live tick takes no scheduler lock) may have saved
        # a newer target meanwhile: never write this older one back over it
        if more and os.stat(path).st_mtime_ns == saved:
            for k in TW_CLOSE_FIELDS:
                state.pop(k, None)
            state.update(more)
            # a new mtime: the reconciler runs one more round on the same target (no order).
            # Setting the mtime back would hide a real new target landing in between.
            # The stat-then-replace above still leaves a microsecond window; closing it needs a
            # file lock between writers
            save_state(strategy_name, state)
    except Exception as e:
        logging.warning("Taiwan target close not recorded (retried next tick): %s", e)


def _tw_schema(interval):
    try:
        from lib.paper_data import tw_intraday_schema
    except ImportError:  # half-updated workspace: the daily close, as before
        return None
    return tw_intraday_schema(interval)


def _taipei_date(ts):
    """The Taipei trading date of a bar label (Taiwan bars are labelled at Taipei or UTC
    midnight of the trading date; read in UTC+8 both are that date)."""
    t = pd.Timestamp(ts)
    t = t.tz_localize('UTC') if t.tzinfo is None else t
    return t.tz_convert('Asia/Taipei').strftime('%Y-%m-%d')


def _ladder_sizing_lines(ladder, config):
    """Backtest hint for a lib.strategy.ladder_position strategy: its base order is only
    1/Σ mult**k of the amount, and live never sends an order under the entry gate — so a thin
    amount enters rungs later than the backtest, at a different average. Printed, never
    blocking. Lots when lib.portfolio.native_units says so for the 下單設定 spec / venue, or —
    no venue saved yet — when the strategy is TAIFEX (the settlement-mask guard's own test);
    otherwise the reconciler's entry gate, looked up on the bound venue when it can be."""
    from lib.execute import RECONCILE_THRESHOLD
    from lib.strategy import ladder_sizing
    from lib.portfolio import load_portfolio_config, native_units, strategy_amounts, txf_root
    name, symbol = config.get('STRATEGY_NAME'), config.get('SYMBOL')
    from lib import accounts
    from lib.portfolio import strategy_venues
    try:
        cfg = load_portfolio_config()
        amount = strategy_amounts(cfg).get(name)
        spec = (cfg.get('asset_specs') or {}).get(name)
        exchange = min(strategy_venues(name, cfg), default=None)
        # several accounts: each sends its own orders, so each amount gets its own rung check
        shares = (accounts.shares(name, cfg.get('amounts') or {}, cfg.get('exchanges') or {},
                                  cfg.get('allocations')) if cfg.get('allocations') else {})
    except Exception:
        amount, spec, exchange, shares = None, None, None, {}
    lots = native_units(spec, *([exchange] if exchange else []))
    if not lots and not exchange:
        try:
            from lib.quality_check import taifex_strategy
            lots = bool(config.get('__file__')) and taifex_strategy(config['__file__'])
        except ImportError:
            lots = False
        lots = lots or bool(txf_root(symbol))
    devs, mult = ladder['devs'], ladder['mult']
    lot = 0.0
    if lots:
        unit, floor_note, min_order = ' lots', 'whole lots, rounded half-up', None
    else:
        min_order = float(RECONCILE_THRESHOLD)
        try:
            from lib.execute import _venue_sizes_usd
            min_order, lot = _venue_sizes_usd(f"{symbol}@spot" if config.get('MARKET') == 'spot' else symbol,
                                              float(RECONCILE_THRESHOLD))
            min_order = max(float(RECONCILE_THRESHOLD), float(min_order))
        except Exception as e:
            logging.warning("ladder sizing: venue minimum lookup failed: %s", e)
        unit = ''
        floor_note = (f"venue minimum order {min_order:,.2f}, one lot {lot:,.2f}" if lot > 0 else
                      f"flat {min_order:,.0f} floor — venue minimum not looked up, it can be higher")
    try:   # paper TW stocks trade whole shares, floored (lib.order_paper)
        from lib.paper_data import is_tw_stock
        lot_floor = bool(is_tw_stock(symbol))
    except Exception:
        lot_floor = False
    full = ladder_sizing(amount or 0, devs, mult, min_order=min_order, lots=lots, lot=lot or None,
                         lot_floor=lot_floor)
    lines = [f"Scaling in: the base order is {full['base_frac'] * 100:.2f}% of the strategy's amount; "
             f"every order trades at an amount of {full['min_amount']:,.2f}{unit} ({floor_note}, "
             f"this strategy alone, before netting"
             + ("; with whole-lot rounding a rung can still merge into the one before it at some amounts "
                "above that — check the user's amount with lib.strategy.ladder_sizing" if lot > 0 else "")
             + ") — tell the user before deploying"
             if full['min_amount'] is not None else
             f"Scaling in: the base order is {full['base_frac'] * 100:.2f}% of the strategy's amount ({floor_note})"]
    def at(amount, sized, where=""):
        if sized['skipped']:
            first = next((k for k, x in enumerate(sized['trades']) if x), None)
            why = ("it never enters at all" if first is None else
                   f"its first order goes out at rung {first}, later than the backtest" if first else
                   "those rungs merge into the next one that trades")
            lines.append(f"⚠️ WARNING: at the saved amount {amount:,.2f}{unit}{where} live sends nothing for order(s) "
                         f"{sized['skipped']} (0 = base): {why}, so entries and the average cost differ "
                         f"from the backtest — raise the amount or use fewer / flatter rungs")
        else:
            lines.append(f"Scaling in: at the saved amount {amount:,.2f}{unit}{where} every order trades")
    if len(shares) > 1:
        for acct, share in sorted(shares.items()):
            at(share, ladder_sizing(share, devs, mult, min_order=min_order, lots=lots, lot=lot or None,
                                    lot_floor=lot_floor), f" on account {acct}")
    elif amount:
        at(amount, full)
    return lines


def _fill_invalid_cells(close_v, open_v):
    """Type C price arrays (n, k) with invalid cells repaired per asset — the portfolio
    cannot drop a bar for one asset the way Type A drops it. Left alone, an Open-0 cell books
    overnight -100% on that asset and a Close-0 cell intraday -100%.
      Close NaN / <= 0 → Open and Close = the asset's last valid Close (a no-move bar; the
                         next valid bar's overnight leg spans the gap)
      Open  NaN / <= 0, Close valid → Open = the last valid Close (overnight 0, the bar's
                         real move lands in its intraday leg)
    Cells before the asset's first valid Close stay NaN (0 return, as before). open_v None =
    no Open column, Close is used for both."""
    close = np.asarray(close_v, dtype=float)
    opn   = close if open_v is None else np.asarray(open_v, dtype=float)
    with np.errstate(invalid='ignore'):
        c_ok = np.isfinite(close) & (close > 0)
        o_ok = np.isfinite(opn) & (opn > 0)
    if (c_ok & o_ok).all():
        return close, opn
    last_valid = pd.DataFrame(np.where(c_ok, close, np.nan)).ffill().to_numpy()
    prev_valid = np.vstack([np.full((1, close.shape[1]), np.nan), last_valid[:-1]])
    new_close = np.where(c_ok, close, last_valid)
    new_open  = np.where(c_ok & o_ok, opn, np.where(c_ok, prev_valid, last_valid))
    return new_close, new_open


TW_BENCHMARK = '0050'
# every listed TWSE/TPEx code, incl. preferred shares like 2887Z1 that _TW_STOCK_RE (the paper /
# sizing route) leaves out: one such column in a whole-market universe must not drop 0050
_TW_LISTED_RE = re.compile(r"^\d{4,6}(?:[A-Z]\d?)?(?:\.TWO?)?$")


def _is_tw_universe(columns):
    """A Type C whose every column is a Taiwan stock / ETF code: benchmarked against 0050
    buy-and-hold instead of random portfolios."""
    return len(columns) > 0 and all(isinstance(c, str) and _TW_LISTED_RE.match(c) for c in columns)


CRYPTO_BENCHMARK = 'BTCUSDT'
US_BENCHMARK = 'SPY'


def _price_markets(strategy_name):
    """{lib.data fetcher name: market} for the PRICE fetchers strategies/<name>/strategy.py
    (under _REPO_ROOT) names as code (lib.data._price_fetcher_scan — the same reading
    lib.costs prices a US stock by). None when the file cannot be read."""
    import tokenize
    from lib.data import _PRICE_FETCHERS, _price_fetcher_scan
    try:
        with tokenize.open(_REPO_ROOT / 'strategies' / strategy_name / 'strategy.py') as f:
            names, _ = _price_fetcher_scan(f.read())
    except (OSError, SyntaxError, ValueError):
        return None
    return {n: _PRICE_FETCHERS[n] for n in names}


def _pick_benchmark(close_df, strategy_name, interval, hdrs):
    """(symbol, kind, adjusted, fetch(start, end) -> Close) of a Type C's buy-and-hold
    benchmark, or None for the random-portfolio one:
      every column a Taiwan stock / ETF code          → 0050 (adjusted)
      every price fetcher a crypto kline               → BTCUSDT on the strategy's interval and
                                                         kline source (a stock perp such as
                                                         NVDAUSDT via fetch_kline counts too)
      every price fetcher fetch_usstock_price          → SPY daily (adjusted)
    Signal feeds (funding rate, OI, fear & greed …) do not count; prices of two markets, or no
    readable strategy.py, keep the random one. The fetcher decides, not the column names:
    'BTC' is also a US ETF. INTERVAL defaults to '1h' in _run, so a daily Type C that leaves it
    out is benchmarked on hourly BTC bars (the 00:00 bar's close on each day) — accepted."""
    from lib import data as D
    if _is_tw_universe(close_df.columns):
        return (TW_BENCHMARK, f'{TW_BENCHMARK}_bh', True,
                lambda s, e: D.fetch_twstock_price_adj(TW_BENCHMARK, s, e, hdrs)['Close'])
    price = _price_markets(strategy_name)
    markets = set(price.values()) if price else set()
    if markets == {'crypto'}:
        if set(price) == {'fetch_bingx_kline'}:   # BingX-only: BTC from BingX too, not Binance
            return (CRYPTO_BENCHMARK, 'BTC_bh', False,
                    lambda s, e: D.fetch_bingx_kline('BTC-USDT', interval, s, e)['Close'])
        if set(price) == {'fetch_okx_kline'}:     # OKX-only: BTC from OKX too
            return (CRYPTO_BENCHMARK, 'BTC_bh', False,
                    lambda s, e: D.fetch_okx_kline(CRYPTO_BENCHMARK, interval, s, e)['Close'])
        if set(price) == {'fetch_bitunix_kline'}:  # Bitunix-only: BTC from Bitunix too
            return (CRYPTO_BENCHMARK, 'BTC_bh', False,
                    lambda s, e: D.fetch_bitunix_kline(CRYPTO_BENCHMARK, interval, s, e)['Close'])
        if set(price) == {'fetch_hyperliquid_kline'}:  # Hyperliquid-only: BTC from Hyperliquid too
            return (CRYPTO_BENCHMARK, 'BTC_bh', False,
                    lambda s, e: D.fetch_hyperliquid_kline(CRYPTO_BENCHMARK, interval, s, e)['Close'])
        return (CRYPTO_BENCHMARK, 'BTC_bh', False,
                lambda s, e: D.fetch_kline(CRYPTO_BENCHMARK, interval, s, e, hdrs)['Close'])
    if markets == {'us'}:
        return (US_BENCHMARK, f'{US_BENCHMARK}_bh', True,
                lambda s, e: D.fetch_usstock_price(US_BENCHMARK, s, e, hdrs)['Close'])
    return None


def _txf_roll_bars_of(config, index, src):
    """lib.data._txf_roll_bars for a strategy trading TXF / MXF / TMF, else None. `src` = the
    strategy file's bytes: TMF is a US ETF too, told apart by the price fetcher, as lib.costs does."""
    try:
        from lib.costs import us_members
        from lib.data import _price_fetcher_scan, _txf_roll_bars
        from lib.paper_data import _norm, _txf_family
    except ImportError:   # half-updated workspace
        return None
    sym = config.get('SYMBOL')
    code = _norm(str(sym or '').split('@')[0])
    if not _txf_family(code):
        return None
    try:
        us = us_members(_price_fetcher_scan(src), [sym]) if src is not None else code == 'TMF'
    except (ValueError, SyntaxError):
        us = code == 'TMF'   # source unread: cannot tell it from the ETF
    if us:
        return None
    return _txf_roll_bars(index)


def _on_free_txf_daily(data_mod, config):
    """Did the fetch that just ended give a daily TXF / MXF / TMF strategy the key-free TXF bars, which reach a
    live run the next morning (lib.data._txf_daily_free)? False from an older lib.data."""
    if not getattr(data_mod, '_txf_daily_free', False) or not re.fullmatch(r'\d+d', str(config.get('INTERVAL', '1h'))):
        return False
    try:
        from lib.paper_data import _norm, _txf_family
    except ImportError:   # half-updated workspace
        return False
    return bool(_txf_family(_norm(str(config.get('SYMBOL') or '').split('@')[0])))


def _bh_benchmark(close_df, symbol, kind, fetch_close, adjusted):
    """(stats['benchmark_bh'], its per-bar equity for pnl.png); None when the benchmark cannot
    be fetched or starts after the first bar — the key stays, since
    strategy_reporter.is_portfolio_stats tells Type C apart by a benchmark_* key."""
    from lib.analysis import bh_benchmark
    try:
        start = (close_df.index[0] - pd.Timedelta(days=14)).strftime('%Y-%m-%d')
        end = (close_df.index[-1] + pd.Timedelta(days=1)).strftime('%Y-%m-%d')
        out, line = bh_benchmark(fetch_close(start, end), close_df, kind, symbol, adjusted)
    except Exception as e:
        logging.warning("%s benchmark skipped: %s", symbol, e)
        out, line = None, None
    if out is None:
        print(f"  ⚠️ WARNING: {symbol} buy-and-hold benchmark unavailable for this period")
    else:
        sh = out['sharpe_ratio']
        print(f"  Benchmark {symbol} buy & hold: {out['ret_pct']:.1f}%  Sharpe: {'n/a' if sh is None else f'{sh:.2f}'}  "
              f"(CAGR {out['cagr_pct']}%, MDD {out['mdd_pct']}%)")
    return out, line


BH_CARRY_DAYS = 7


def _previous_bh(out_dir, kind, end):
    """The last stats.json's benchmark_bh when it is the same benchmark, stamped `as_of` (the
    last day its numbers reach — kept from the first carry, so a chain of failed refreshes
    does not move it), else None: a performance refresh whose fetch failed keeps it rather
    than blanking the row, for up to BH_CARRY_DAYS past `as_of` (both 'YYYY-MM-DD'); older
    than that, its return beside the strategy's to `end` misleads more than a blank."""
    try:
        old = load_json(Path(out_dir) / 'stats.json', encoding='utf-8')
        bh = old.get('benchmark_bh')
        if not (isinstance(bh, dict) and bh.get('kind') == kind):
            return None
        as_of = bh.get('as_of') or old.get('end')
        if not as_of or (pd.Timestamp(end) - pd.Timestamp(as_of)).days > BH_CARRY_DAYS:
            return None
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return {**bh, 'as_of': str(as_of)}


def _cost_line(fee, total_pct, config):
    """The stdout cost line. FEE is the whole per-side cost (commission + tax + slippage) —
    labelled so, with where it came from, because "Fee Rate" was read as the commission."""
    try:
        from lib.costs import market_fee_of
        default = market_fee_of(config)
    except Exception as e:  # a label only: a half-updated lib/costs.py or an odd UNIVERSE never stops the backtest
        logging.warning("cost label: market default unknown (%s)", e)
        default = None
    if config.get('FEE') is None:
        src = 'market default' if default is not None else 'no market default for this symbol — set FEE'
    elif default is None:
        src = "strategy's own FEE"
    elif abs(float(config['FEE']) - default) < 1e-12:
        src = 'market default'
    else:
        src = f"strategy's own FEE; market default {default * 100:.4f}%"
    return (f"  Cost per side: {fee * 100:.4f}% ({src}; commission + tax + slippage)  "
            f"Total cost paid: {total_pct:.2f}%")


class _StageClock:
    """Where a backtest's wall time goes. One stage runs at a time, so the stages add up to the total;
    time nobody claimed is `other`."""
    SHOWN = ('fetch', 'compute', 'lookahead', 'pnl', 'mcpt', 'write', 'fills')

    def __init__(self):
        self.spent, self.stage = {}, 'other'
        self.started = self.since = time.monotonic()

    def to(self, stage):
        now = time.monotonic()
        self.spent[self.stage] = self.spent.get(self.stage, 0.0) + now - self.since
        self.stage, self.since = stage, now

    def line(self, notes):
        """`notes`: {stage: "5 cuts"}; None = the stage did no work, printed `skipped` when it cost nothing."""
        self.to('other')
        parts, rest = [], round(self.since - self.started, 1)
        total = rest
        for k in self.SHOWN:
            if k == 'fills' and k not in self.spent:
                continue                       # the 成交測試 grid belongs to the quiet rerun only
            sec = round(self.spent.get(k, 0.0), 1)
            rest -= sec
            if k in notes and notes[k] is None and not sec:
                parts.append(f"{k} skipped")
            else:
                parts.append(f"{k} {sec:.1f}s" + (f" ({notes[k]})" if notes.get(k) else ""))
        return 'Timing: ' + ' · '.join(parts + [f"other {max(rest, 0.0):.1f}s", f"total {total:.1f}s"])


def _run(config, fetch_data_fn, compute_fn, send_telegram_fn=None):
    """
    Unified runner for Type A and Type C strategies.

    compute_fn(data) → pd.Series | (pd.Series, exec_at_close) | (weights, price_df[, exec_at_close])

      Type A:
        pd.Series of signals  — positive=long, negative=short, 0=flat, nan=hold
        optional tuple (signals, exec_at_close) where exec_at_close is a bool Series/array

      Type C:
        (weights_mat, price_df[, exec_at_close])
        price_df: MultiIndex DataFrame with 'close' and optionally 'open' as top-level keys
        exec_at_close: optional bool array (n,) in original space
    """
    clock = _StageClock()
    # The file's MODE constant is not read: the platform's schedulers set
    # BLAVE_MODE=live, and a run without it is live exactly when the strategy is
    # in the 下單設定 (see _picked_for_trading) — so a hand-run of a deployed
    # strategy cannot mint a version, re-run MCPT or announce 「回測完成」 over
    # the live one. BLAVE_MODE=backtest is the escape hatch when the user wants
    # that backtest anyway. A live run is also QUIET: no chart re-render, no
    # chart/report pushed into the chat or Telegram — an hourly pnl.png would
    # spam the conversation and re-upload images every report; the tick's job
    # is the signal, nothing else — not even stats.json, which only a backtest
    # or a performance refresh (STATS_REFRESH_ENV) writes.
    _env_mode      = os.environ.get('BLAVE_MODE') or None   # '' counts as unset
    _inferred_live = not _env_mode and _picked_for_trading(config['STRATEGY_NAME'])
    mode           = _env_mode or ('live' if _inferred_live else 'backtest')
    if _inferred_live:
        # lib.data's gates read BLAVE_MODE, not this local: without it a hand-run of a picked
        # US strategy reaches Yahoo and writes a state.json every scheduled tick then refuses
        os.environ['BLAVE_MODE'] = 'live'
    refresh        = mode != 'backtest' and os.environ.get(STATS_REFRESH_ENV) == '1'
    quiet          = (_env_mode not in (None, 'backtest')) or _inferred_live
    # BLAVE_QUIET=1: a restore's background re-run (runtime command_listener). Still a full
    # backtest — mints under the same-code rule, MCPT, chart export, pnl.png redrawn — but
    # nothing is pushed: no chart into the chat, no Telegram. The user pressed a button, not
    # asked the agent for a backtest. PUSH_CHART_ENV lifts only the push.
    muted          = quiet or (os.environ.get('BLAVE_QUIET') == '1'
                               and os.environ.get(PUSH_CHART_ENV) != '1')
    strategy_name  = config['STRATEGY_NAME']
    # The code this run executes, read once up front: the version it mints is THIS code, and
    # a backtest whose file changed underneath it writes nothing (_superseded).
    try:
        src0 = Path(config['__file__']).read_bytes() if config.get('__file__') else None
    except OSError:
        src0 = None
    try:
        from lib.costs import fee_of
        fee       = fee_of(config)      # FEE, else the market default (references/trading-costs.md)
    except ImportError:  # half-updated workspace (lib/costs.py not landed)
        fee       = config.get('FEE', 0.0005)
    interval      = config.get('INTERVAL', '1h')

    # TAIFEX settlement-mask enforcement — an unmasked backtest on the unadjusted
    # continuous series books roll gaps as fake PnL, so refuse to produce stats at
    # all rather than deliver silently-wrong numbers (AGENTS.md › Backtest Output;
    # detection lives in lib/quality_check.py). Checked before the data fetch so a
    # doomed run costs nothing. Live/cron runs are NOT blocked here: stopping an
    # already-deployed strategy's signal feed is a fleet-ops decision, not this
    # guard's call.
    if mode == 'backtest' and config.get('__file__'):
        # Defensive import: a workspace whose lib/quality_check.py predates this
        # guard (partial/stale sync) must not crash every backtest — fail open.
        try:
            from lib.quality_check import txf_settlement_findings
        except ImportError:
            logging.warning("lib/quality_check.py is stale — settlement-mask guard skipped")
            txf_settlement_findings = None
        problems = txf_settlement_findings(config['__file__']) if txf_settlement_findings else []
        if problems:
            _write_lookahead_verdict('guard_refused', guard='txf_settlement')
            raise SystemExit(
                '\n'.join(f"❌ Line {p['line']}: {p['msg']}" for p in problems)
                + '\n❌ Backtest refused — apply txf_settlement_mask, then re-run.'
            )

        # Pinned-END enforcement — nothing on the live path overrides END, so a
        # fixed date freezes a deployed strategy's signals at that date forever.
        # Refusing the backtest closes the deployment funnel (the deploy ritual
        # starts with one); live/cron runs are NOT blocked, same fleet-ops
        # reasoning as above.
        try:
            from lib.quality_check import end_pinned_findings
        except ImportError:
            logging.warning("lib/quality_check.py is stale — pinned-END guard skipped")
            end_pinned_findings = None
        problems = end_pinned_findings(config['__file__']) if end_pinned_findings else []
        if problems:
            _write_lookahead_verdict('guard_refused', guard='end_pinned')
            raise SystemExit(
                '\n'.join(f"❌ Line {p['line']}: {p['msg']}" for p in problems)
                + '\n❌ Backtest refused — set END = None, then re-run.'
            )

    # The user's MultiCharts files opened by path: unlike the two above this one stops a live run, as
    # lib.data's own gate does — they do not update, so the signal would stay on the day they were read.
    if mode != 'backtest' and src0:
        try:
            from lib.data import _mc_refuse
            from lib.quality_check import reads_mcdata_path
        except ImportError:   # half-updated workspace
            reads_mcdata_path = None
        if reads_mcdata_path and reads_mcdata_path(src0):
            _mc_refuse()

    env  = platform_env()
    hdrs = {'api-key': env.get('blave_api_key', ''), 'secret-key': env.get('blave_secret_key', '')}

    out_dir = _REPO_ROOT / 'strategies' / strategy_name
    os.makedirs(out_dir, exist_ok=True)
    if mode == 'backtest':
        _hold_backtest_lock(strategy_name, out_dir,
                            QUIET_LOCK_WAIT_S if os.environ.get('BLAVE_QUIET') == '1' else 0.0)
        _iterate('before_backtest', strategy_name, src0)   # may refuse (round / time limit), before any fetch
    # Without Telegram, make_sender() (evaluated before run()) logs a warning first, which
    # implicitly installs a bare stderr StreamHandler and would make basicConfig a no-op.
    # Drop only that one (not force=True) so handlers other code attached stay in place.
    root = logging.getLogger()
    for h in root.handlers[:]:
        if type(h) is logging.StreamHandler:
            root.removeHandler(h)
            h.close()
    logging.basicConfig(
        filename=str(out_dir / 'strategy.log'),
        level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s'
    )
    if refresh and not (out_dir / 'stats.json').is_file():
        # Nothing to refresh: never backtested, or restore() stashed the results and its re-run
        # has not succeeded yet — a state canon §5 reserves for the next successful BACKTEST.
        # Writing one here would also stamp a Generated At no backtest produced.
        logging.warning("performance refresh skipped: no stats.json — run a backtest first")
        print(f"  ⚠️ No stats.json to refresh for {strategy_name} — run a backtest first "
              f"(BLAVE_MODE=backtest).")
        return

    signal_run = _signal_run(mode, refresh)
    try:  # visibility only — never blocks the tick (see _drift_flag)
        if not signal_run:
            _drift_flag(config, mode)
    except Exception as e:
        logging.warning("version drift check skipped: %s", e)

    import contextlib
    try:  # a still-forming crypto bar must not become the live tick's iloc[-1]
        from lib.data import closed_bars_only
    except ImportError:
        closed_bars_only = contextlib.nullcontext
    try:  # live: align_feed refuses a bar whose external row has not been published yet
        from lib.data import live_feeds
    except ImportError:
        live_feeds = contextlib.nullcontext
    try:  # live: the US-stock gate reads which strategy (SYMBOL, venue) is fetching
        from lib.data import us_live_strategy
    except ImportError:
        us_live_strategy = lambda *a: contextlib.nullcontext()
    recorder = _FetchRecorder(config) if mode == 'backtest' else None
    # the bars align_feed cut off this fetch's tail (a live tick would wait for them instead):
    # a backtest whose tail was cut cannot stand in for the live target (_typec_preview)
    try:
        import lib.data as _data
        _data._feed_trims = []
        _data._txf_daily_free = False
        _data._mc_refused = False
        if mode == 'backtest':
            _data._userdata_used = {'assumed': {}, 'forced': {}}
            _data._mc_used = {}
    except ImportError:   # half-updated workspace: nothing is recorded
        _data = None
    clock.to('fetch')
    try:
        with closed_bars_only(), (live_feeds() if mode != 'backtest' else contextlib.nullcontext()), \
                (us_live_strategy(strategy_name, config.get('SYMBOL'))
                 if mode != 'backtest' else contextlib.nullcontext()), \
                (recorder.recording() if recorder else contextlib.nullcontext()):
            data = fetch_data_fn(hdrs)
    except Exception as e:
        _note_feed_wait(e)
        raise
    finally:
        fetch_trims = list(getattr(_data, '_feed_trims', None) or []) if _data is not None else None
        if _data is not None:
            _data._feed_trims = None
    txf_daily_free = _on_free_txf_daily(_data, config)
    clock.to('other')
    # Data a strategy may use (references/strategy-code.md): measured, never refused, this version
    no_lib = recorder is not None and recorder.counted is not None and not recorder.got_lib
    _refuse_discontinued(_data)   # asked for at import, or in a backtest's fetch_data
    if no_lib:
        print(f"  {NO_LIB_DATA_LINE}")
        logging.warning("no lib data: fetch_data made no successful lib.data fetch")
        _flag_backtest('no_source')
    clock.to('compute')
    compute_t0 = time.monotonic()
    try:
        # the same scope as the fetch: a live run inside a scheduled report is a live tick here too
        with (us_live_strategy(strategy_name, config.get('SYMBOL')) if mode != 'backtest' else contextlib.nullcontext()):
            result = compute_fn(data)
    except TypeError as e:
        _raise_if_newer_lib(e)
        raise
    compute_s = time.monotonic() - compute_t0
    clock.to('other')
    if mode != 'backtest' and getattr(_data, '_mc_refused', False):
        _data._mc_refuse()   # refused while fetching or computing, and the strategy caught it: nothing is saved
    mc_data = None
    if mode == 'backtest':
        _userdata_lines(_data)
        mc_data = _mc_lines(_data, recorder, data, result)
    if recorder is not None and recorder.got_lib and recorder.usable:
        try:
            off = _prices_off_lib(recorder, data, result)
        except Exception as e:
            logging.warning("lib price check skipped: %s", e)
            off = None
        if off:
            print(f"  {NOMATCH_LINE}")
            logging.warning("trading prices not in the lib data this run fetched")
            _flag_backtest('nomatch')
    _refuse_discontinued(_data)   # asked for in compute_signals
    drawn = None
    if mode == 'backtest':
        clock.to('lookahead')
        cuts = _enforce_lookahead(config, fetch_data_fn, compute_fn, hdrs, data, result, recorder, compute_s)
        clock.to('other')
        drawn = _against_drawing(config, src0, out_dir, data, result)

    # Unpack optional exec_at_close for Type A: (signals, exec_at_close) → signals
    exec_at_close_orig = None
    if isinstance(result, tuple) and isinstance(result[0], pd.Series):
        signals_raw, *_rest = result
        exec_at_close_orig  = _rest[0] if _rest else None
        result              = signals_raw
    # read before clamp_spot / warmup / reindex — attrs need not survive them
    ladder = result.attrs.get('ladder') if isinstance(result, pd.Series) else None

    # ── Type A: signal strategy ───────────────────────────────────────────────
    if isinstance(result, pd.Series):
        df      = data
        signals = result
        signals_live = result   # the preview's position: what the live path below reads
        if mode == 'backtest':  # live clamps the NET spot target in lib/portfolio (after netting strategies)
            from lib.exits import clamp_spot
            signals = clamp_spot(signals, config.get('MARKET'))

        warmup = config.get('WARMUP', 0)
        if warmup > 0:
            df      = df.iloc[warmup:]
            signals = signals.iloc[warmup:]
            signals_live = signals_live.iloc[warmup:]

        # Drop bars with invalid prices (e.g. futures overnight gaps). Open counts too: a
        # valid Close on an Open-0 bar would book overnight = 0/close[t-1] - 1 = -100%.
        # Dropping loses nothing — the next bar's overnight leg spans the gap.
        valid = (df['Close'].notna() & (df['Close'] > 0)
                 & df['Open'].notna() & (df['Open'] > 0))
        if not valid.all():
            df      = df[valid]
            signals = signals.reindex(df.index).ffill()

        # ── Live tick: the last bar's signal → state.json, nothing else ────────
        if mode != 'backtest' and not refresh:
            t, r = df.index[-1], df.iloc[-1]
            # close only: update_state reads nothing else, and the backtest needs no High/Low either
            candle = {'time': int(t.timestamp()), 'close': float(r['Close'])}

            # signal_preview: what a FIRST tick would save, whatever state.json holds
            state  = (None if signal_run else load_state(strategy_name)) or {
                'position': float(signals.ffill().fillna(0).iloc[-1]),
            }
            # Same ffill as the backtest's pos: a tick that skipped bars (slow tick, fetch backoff)
            # would otherwise lose any entry/exit on them for good; this way the next tick converges.
            signal = float(signals.ffill().fillna(0).iloc[-1])
            logging.info(f"signal={signal:.4f} close={candle['close']}")

            prev = dict(state)
            update_state(candle, signal, state, mode,
                         symbol=config.get('SYMBOL', ''),
                         send_telegram_fn=(lambda m: _has_money(strategy_name) or _send_best_effort(send_telegram_fn, m))
                         if send_telegram_fn and not signal_run else None)
            if signal_run:
                _write_signal_preview(out_dir, _preview_raw_closes(
                    _typea_preview(signals_live, df, config, src0, fetch_trims, data), hdrs), state, src0)
                return
            _tw_closes_after_save(
                strategy_name, state, prev,
                {str(state['symbol']).replace('-', '').upper(): state.get('position', 0)}
                if state.get('symbol') else {}, t, hdrs, schema=_tw_schema(interval))
            return

        # ── Performance: backtest, or a refresh of a live strategy ─────────────
        backtest_state = _preview_raw_closes(_typea_preview(signals_live, df, config, src0, fetch_trims, data), hdrs)
        clock.to('pnl')
        n   = len(df)
        pos = signals.ffill().fillna(0).values  # shape (n,)

        # 2-lag weight arrays
        w_curr      = np.empty(n)
        w_curr[0]   = 0.0
        w_curr[1:]  = pos[:-1]
        w_prev      = np.zeros(n)
        if n >= 2:
            w_prev[2:] = pos[:-2]

        # exec_at_close mask (original space → shift +1 to align with w_curr/w_prev)
        if exec_at_close_orig is not None:
            if hasattr(exec_at_close_orig, 'reindex'):
                ea = exec_at_close_orig.reindex(df.index).fillna(False).values.astype(bool)
            else:
                ea = np.asarray(exec_at_close_orig, dtype=bool)[-n:]
        elif 'instrument_id' in df.columns:
            ea = (df['instrument_id'] != df['instrument_id'].shift(-1)).fillna(False).values.astype(bool)
        else:
            ea = np.zeros(n, dtype=bool)

        exec_shifted      = np.zeros(n, dtype=bool)
        exec_shifted[1:]  = ea[:-1]

        close_v = df['Close'].values
        open_v  = df['Open'].values

        pf_ret, overnight, delta_w, tc_daily = precise_pnl(
            close_v, open_v, w_curr, w_prev, exec_shifted, fee
        )

        pf_series = pd.Series(pf_ret, index=df.index)
        sharpe, sortino, omega, mdd_raw, _ = compute_stats(pf_ret, df.index)
        exec_test = None
        if _exec_test_wanted(mode, refresh):
            clock.to('fills')
            exec_test = _exec_test_stamped(_exec_test(close_v, open_v, w_curr, exec_shifted, fee, df.index), src0)
            clock.to('pnl')

        total_ret  = float(np.prod(1 + np.nan_to_num(pf_ret)) - 1) * 100
        mdd        = -abs(mdd_raw) * 100  # drawdown is a loss from peak → always ≤ 0
        bench_ret  = (close_v[-1] / close_v[0] - 1) * 100
        bench_r    = np.concatenate([[0.0], np.diff(close_v) / close_v[:-1]])
        roll       = _txf_roll_bars_of(config, df.index, src0)
        if roll:   # a roll is a new contract's price, not a return of holding
            bench_r[roll] = close_v[roll] / open_v[roll] - 1
            bench_ret     = (float(np.prod(1 + bench_r)) - 1) * 100
        # Same-symbol buy-and-hold Sharpe on the same bars: the auto-iterate stop rule compares risk-adjusted
        # (lib/iterate.good_enough); return alone is beaten by raising exposure
        bench_sharpe = compute_stats(bench_r, df.index)[0]
        total_fees = float(tc_daily.sum()) * 100
        n_trades   = count_trades(delta_w)

        def _v(x):
            if x is None: return None
            if isinstance(x, float) and (math.isnan(x) or math.isinf(x)): return None
            return round(float(x), 4)

        # Per-event trade log for the workspace overlay. One row per nonzero delta_w[t],
        # each carrying `position` = the post-event position (w_curr[t]) — authoritative
        # for the frontend's flat/flip/open classification. Cumsum-rebuilding from the
        # 4dp-rounded deltas is NOT equivalent: the quantization residual (~1e-4 per
        # event) dwarfs any zero-epsilon, so vol-scaled continuous-weight strategies
        # never read as flat, and any event dropped below makes the rebuilt curve
        # drift permanently. Price alignment MUST mirror precise_pnl's own exec_shifted
        # logic (same t index, same close_v[t-1]/open_v[t] choice) or the overlay marks
        # won't land on the bar precise_pnl actually priced the trade at.
        #
        # delta_w_clean (nan_to_num'd) is only used to locate nonzero indices — the values
        # actually written per event come from the raw (un-cleaned) arrays and go through
        # _v() below, so a genuine nan/inf delta/price is dropped instead of silently
        # surviving as a large-but-finite number that math.isinf() can no longer catch.
        delta_w_clean = np.nan_to_num(delta_w)
        trades = []
        # Pre-event position (w_prev[t], the same chain precise_pnl differenced) per
        # retained event — kept parallel to `trades` so tail-truncation below can
        # anchor the surviving events for frontends still on the legacy cumsum
        # fallback (data produced before per-event `position` existed).
        pre_positions = []
        for t in np.flatnonzero(delta_w_clean):
            dw_raw = float(delta_w[t])
            dw     = _v(dw_raw)
            if dw is None:
                continue  # nan/inf delta — drop the event rather than write a bad value

            price_raw = close_v[t - 1] if exec_shifted[t] else open_v[t]
            price     = _v(price_raw)
            if price is None or price <= 0:
                continue  # nan/inf/non-positive price (e.g. futures overnight gap) — drop the event

            position = _v(w_curr[t])
            if position is None:
                continue  # nan/inf post-event position — drop the event, same as delta/price above

            trades.append({
                # epoch seconds, not isoformat() — matches the live-mode candles payload
                # below; isoformat() is tz-naive for crypto but tz-aware for TXF/twstock,
                # which JS `new Date()` parses inconsistently (local time vs. UTC offset).
                'ts':        int(df.index[t].timestamp()),
                'price':     price,
                'direction': 'buy' if dw_raw > 0 else 'sell',
                'delta':     dw,
                'position':  position,
            })
            pre_positions.append(float(w_prev[t]))
        trades_full = trades
        if len(trades) > TRADES_MAX_COUNT:
            trades        = trades[-TRADES_MAX_COUNT:]  # tail — most recent trades matter first
            pre_positions = pre_positions[-TRADES_MAX_COUNT:]
        # Position before the first retained event: start + Σ(retained deltas) walks the
        # same values w_curr held. Always written so the frontend needn't special-case
        # truncation; null (nan/inf via _v) means "no anchor — fall back".
        trades_start_position = _v(pre_positions[0]) if pre_positions else 0.0

        from lib.pnl import daily_returns_typeA
        d_dates, d_rets = daily_returns_typeA(pf_series)
        n_round = count_round_trips(w_curr)

        print(f"  Total Return: {total_ret:.2f}%  Sharpe: {sharpe:.2f}  MDD: {mdd:.2f}%")
        print(_cost_line(fee, total_fees, config))
        print(f"  Position changes: {n_trades} (an entry and an exit count once each)  Round trips: {n_round}")
        if d_dates:
            print(f"  Benchmark {config.get('SYMBOL') or ''} buy & hold: {bench_ret:.2f}%  Sharpe: {bench_sharpe:.2f}  "
                  f"({d_dates[0]} → {d_dates[-1]}, first to last bar computed"
                  f"{f'; {len(roll)} monthly roll gaps left out' if roll else ''})")
            if mode == 'backtest' and config.get('DRAWING') and n_trades:
                print(_for_the_reply(total_ret, bench_ret, str(d_dates[0]), str(d_dates[-1]), n_round, _drawn_kind(config) == 'mark', _version_counter(strategy_name) > 0))
        if n_trades == 0:
            print("  ⚠️ WARNING: 0 trades — the entry condition never fired; "
                  "all stats are meaningless. Check thresholds against the data's actual range.")
        # Non-blocking, unlike the settlement guard: a missing PLOT_SERIES only costs
        # the workspace its indicator pane, so hint in the output the agent reads
        # after every backtest rather than refuse the run.
        if mode == 'backtest' and config.get('__file__'):
            try:
                from lib.quality_check import plot_series_findings
            except ImportError:  # stale lib/quality_check.py on this workspace
                logging.warning("lib/quality_check.py is stale — PLOT_SERIES hint skipped")
                plot_series_findings = None
            for p in (plot_series_findings(config['__file__']) if plot_series_findings else []):
                logging.warning(p['msg'])
                print(f"  ⚠️ WARNING: {p['msg']}")

        if mode == 'backtest' and isinstance(ladder, dict):
            try:
                for line in _ladder_sizing_lines(ladder, config):
                    logging.warning(line)
                    print(f"  {line}")
            except Exception as e:
                logging.warning("ladder sizing hint skipped: %s", e)

        # Hand-written exit loop / a ladder across a roll → WARNING lines only, never block.
        if mode == 'backtest' and config.get('__file__'):
            for fn in ('exit_loop_findings', 'ladder_roll_findings'):
                try:
                    from lib import quality_check as _qc
                    for p in getattr(_qc, fn)(config['__file__']):
                        logging.warning(p['msg'])
                        print(f"  ⚠️ WARNING: {p['msg']}")
                except Exception as e:  # stale quality_check / parse trouble: skip the hint, keep the run
                    logging.warning("%s hint skipped: %s", fn, e)

        equity   = np.cumprod(1 + np.nan_to_num(pf_ret))
        result_d = {
            'strat_ret':    pf_ret,
            'position':     w_curr,
            'realized_vol': df['realized_vol'].values if 'realized_vol' in df.columns
                            else np.full(n, np.nan),
            'cum':          equity / equity[0],
        }

        stats = {'strategy': strategy_name, 'symbol': config.get('SYMBOL'), 'interval': interval,
                 'start': config.get('START'), 'end': df.index[-1].strftime('%Y-%m-%d'),
                 'fee [%]': round(fee * 100, 4),
                 'Total Return [%]':     _v(total_ret),
                 'Benchmark Return [%]': _v(bench_ret),
                 'Benchmark Sharpe Ratio': _v(bench_sharpe),
                 **({} if roll is None else {'Rolls Left Out': len(roll)}),   # absent on TXF = an older file, gaps still in
                 'Max Drawdown [%]':     _v(mdd),
                 'Sharpe Ratio':         _v(sharpe),
                 'Sortino Ratio':        _v(sortino),
                 'Omega Ratio':          _v(omega),
                 'Total Fees Paid [%]':  round(total_fees, 4),
                 'Trades':               n_trades,
                 'Round Trips':          n_round,
                 'daily_dates': d_dates, 'daily_returns': d_rets,
                 'trades': trades,
                 'trades_start_position': trades_start_position,
                 }
        if exec_test:  # optional field — absent when it could not be computed
            stats[EXEC_TEST_KEY] = exec_test
        shapes = _entry_shapes(config, data, signals)
        panes = _build_panes(config.get('PLOT_SERIES'), df, shapes=shapes, figure=_figure_name(config))
        if panes:  # optional field — absent (not empty) when nothing is declared/valid
            stats['panes'] = panes
        candles = _build_candles(df)
        if candles:  # optional field — same absent-not-empty convention as panes
            stats['candles'] = candles
        if mc_data:  # optional field — only when the user's MultiCharts data was read
            stats['mc_data'] = mc_data
        if txf_daily_free:  # optional field — the desktop's backtest page says live fills come later
            stats['txf_daily_free'] = True
        if mode == 'backtest' and any('shapes' in p for p in panes):
            print(_chart_opens_on(shapes, trades, candles, config.get('INTERVAL'), bool(drawn and drawn.get('another')), (drawn or {}).get('unseen')) or '', end='\n' if shapes else '')
        if mode == 'backtest' and os.environ.get(SKIP_MCPT_ENV) == '1':
            logging.info("MCPT skipped: %s=1", SKIP_MCPT_ENV)
        elif mode == 'backtest':  # automatic MCPT — backtest only; a live tick carries it over below
            clock.to('mcpt')
            mcpt_fields = _auto_mcpt(config, close_v, pos, df.index, fee, n_trades)
            clock.to('pnl')
            if mcpt_fields:
                stats.update(mcpt_fields)
                p_v, n_v = mcpt_fields[MCPT_KEYS[0]], mcpt_fields[MCPT_KEYS[1]]
                # The count is what the agent relays in plain words; p is stored at 4 places, so
                # round(p × n) is the exact count only up to n = 10,000 — past that it is left out
                # (same rule as the app's tooltip, strategy_versions.js mcptBeat).
                beat = f"{round(p_v * n_v)} beat it, " if 1 <= n_v <= 10000 else ""
                print(f"  MCPT p-value: {p_v:.4f}  (n={n_v}, {beat}"
                      f"{'p < 0.05: significant edge' if p_v < 0.05 else 'p >= 0.05: no significant edge'})")
                if n_v < MCPT_N_MIN:
                    # Its own line, never folded into the one above: the agent reads that line's
                    # `MCPT p-value: … (n=…` head, an extra line is not. _mcpt_n_effective says the same
                    # thing to strategy.log, which the agent does not read on a normal run, and
                    # a listing gate the author only meets at submission time is the gap this
                    # whole branch exists to close — so it has to reach the one channel that
                    # surfaces on every backtest.
                    print(f"  n={mcpt_fields[MCPT_KEYS[1]]} is below the strategy library's "
                          f"listing minimum of {MCPT_N_MIN} — raise MCPT_N to {MCPT_N_MIN} or "
                          f"more and re-run to make it listable, or leave it as is if this "
                          f"strategy is not for the library.")
        clock.to('write')
        stats.update(_carry_over(out_dir, mode))  # refresh keeps MCPT + Generated At; backtest drops/restamps
        if mode == 'backtest':  # the record that a backtest ran — a refresh never stamps one
            stats[GENERATED_AT_KEY] = int(time.time())
        # A refresh checks the file too: a restore() landing mid-run would otherwise leave
        # v<N>'s code beside these numbers (canon §5); versions/ is only created by a backtest
        if _superseded(config, src0):   # before the lock creates versions/
            _discard_superseded(strategy_name, 'Backtest' if mode == 'backtest' else 'Performance refresh')
            return
        with _results_lock_for(mode, refresh, strategy_name, out_dir):
            if _superseded(config, src0):
                _discard_superseded(strategy_name, 'Backtest' if mode == 'backtest' else 'Performance refresh')
                return
            if mode == 'backtest':
                _index_readable_or_raise(strategy_name)
            _keep_exec_test(stats, out_dir, src0)
            _write_stats(out_dir, stats)
            _write_preview(out_dir, backtest_state, src0)
            ver = counter0 = None
            if mode == 'backtest':
                counter0 = _version_counter(strategy_name)
                try:  # a version is a record of the run, not part of it — never fail the backtest
                    ver = _mint_version(config, stats, mode, src0)
                except VersionIndexUnreadable:
                    raise  # except this: minting past an index it cannot read would rewrite history
                except Exception as e:
                    logging.warning("version mint failed: %s", e)
                _clear_rerun(strategy_name)
                try:
                    _claim_library_pick(strategy_name, out_dir, src0)
                except Exception as e:
                    logging.warning("library pick not recorded: %s", e)
        if mode == 'backtest':
            _iterate('after_backtest', strategy_name, src0, stats, ver, w_curr)

        # Full chart export on every user-run backtest; a refresh re-serializing years of bars
        # each time would burn the VM for nothing (the uploader is content-hashed, but the
        # build isn't free) — so it only rebuilds when the stats tail is about to outrun
        # chart/ (see _chart_refresh_due).
        if mode == 'backtest' or (candles and _chart_refresh_due(
                out_dir, candles[0][0], int(df.index[-1].timestamp()))):
            try:
                _write_chart_dir(out_dir, df, _build_candles(df, max_count=None),
                                 _build_panes(config.get('PLOT_SERIES'), df, max_points=None, shapes=shapes, figure=_figure_name(config)),
                                 trades_full, config.get('SYMBOL'), interval)
            except Exception as e:  # the chart is an extra; stats/pnl/notify still ship
                logging.warning("chart export failed: %s", e)

        push_png, push_tmp = str(out_dir / 'pnl.png'), None
        try:
            if not quiet:
                plot_pnl(df, result_d, title=strategy_name,
                         output_path=str(out_dir / 'pnl.png'))
                if not muted:
                    push_png, push_tmp = _chat_chart(
                        push_png,
                        lambda p, h: plot_pnl(df, result_d, title=strategy_name, output_path=p, headline=h),
                        lambda: _chart_headline(stats, ver, _chart_version_state(
                            strategy_name, out_dir, src0, ver, counter0), strategy_name, drawn=drawn))
                    # Mirror the chart into the web workspace chat (no-op off web); separate
                    # from the Telegram gate below so it shows regardless of send_telegram_fn.
                    from lib.notify import report_photo_web
                    report_photo_web(push_png)

            if mode == 'backtest':
                if send_telegram_fn and not muted:
                    from lib.notify import send_photo
                    _send_best_effort(send_photo, push_png)
                    _send_best_effort(send_telegram_fn,
                        f"回測完成：{strategy_name}\n"
                        f"Return {total_ret:.1f}%  "
                        f"Sharpe {sharpe:.2f}  "
                        f"MDD {mdd:.1f}%  "
                        f"Trades {n_trades}"
                        + ("\n⚠️ 0 筆交易——進場條件從未觸發，數字無意義" if n_trades == 0 else "")
                    )
        finally:
            if push_tmp:
                shutil.rmtree(push_tmp, ignore_errors=True)
        # a refresh ends here: stats.json rewritten, state.json left to the scheduled tick

    # ── Type C: portfolio strategy ────────────────────────────────────────────
    elif isinstance(result, tuple) and isinstance(result[0], np.ndarray):
        weights_orig, price_df, *_opt = result
        exec_at_close_orig_c = np.asarray(_opt[0], dtype=bool) if _opt else None

        warmup = config.get('WARMUP', 0)
        if warmup > 0:
            weights_orig         = weights_orig[warmup:]
            price_df             = price_df.iloc[warmup:]
            if exec_at_close_orig_c is not None:
                exec_at_close_orig_c = exec_at_close_orig_c[warmup:]

        # ── Live tick: the live target → state.json, nothing else ──────────────
        if mode != 'backtest' and not refresh:
            # the live target (lib.portfolio.aggregate_portfolio): per-asset
            # weights of the last computed row, and the rebalance bar they began on
            live = typec_live_state(weights_orig, price_df, market=config.get('MARKET', 'swap'))
            if signal_run:
                _write_signal_preview(out_dir, _preview_raw_closes(
                    _typec_preview(weights_orig, price_df, config, src0, fetch_trims, data), hdrs), live, src0)
                return
            prev = load_state(strategy_name) or {}
            if prev.get('rebalance_at') != live['rebalance_at']:
                logging.info(f"Type C rebalance at {live['rebalance_at']}: {live['weights']}")
            _tw_closes_after_save(strategy_name, live, prev, live['weights'],
                                  price_df.index[-1], hdrs)
            return

        # ── Performance: backtest, or a refresh of a live strategy ─────────────
        backtest_state = _preview_raw_closes(_typec_preview(weights_orig, price_df, config, src0, fetch_trims, data), hdrs)
        clock.to('pnl')
        if mode == 'backtest':
            for msg in _weight_row_warnings(weights_orig, price_df.index) + _dead_member_warnings(
                    price_df['close'], config.get('INTERVAL')):
                logging.warning(msg)
                print(f"  ⚠️ WARNING: {msg}")

        close_df = price_df['close']
        open_df  = price_df['open'] if 'open' in price_df.columns.get_level_values(0) else None

        n, k = weights_orig.shape

        # 2-lag weight arrays
        w_curr = np.vstack([np.zeros((1, k)), weights_orig[:-1]])   # shift 1: w_curr[t] = orig[t-1]
        w_prev = np.vstack([np.zeros((2, k)), weights_orig[:-2]])   # shift 2: w_prev[t] = orig[t-2]

        # exec_at_close mask (original space → shift +1)
        if exec_at_close_orig_c is not None:
            exec_shifted_c      = np.zeros(n, dtype=bool)
            exec_shifted_c[1:]  = exec_at_close_orig_c[:-1]
        else:
            exec_shifted_c = np.zeros(n, dtype=bool)

        close_v, open_v = _fill_invalid_cells(
            close_df.values, open_df.values if open_df is not None else None)

        pf_ret, overnight, delta_w, tc_daily = precise_pnl(
            close_v, open_v, w_curr, w_prev, exec_shifted_c, fee
        )

        bench_stats = {}

        pf_equity = np.cumprod(1 + pf_ret)
        pf_series = pd.Series(pf_ret, index=close_df.index)
        total_ret = pf_equity[-1] - 1
        sharpe, sortino, omega, mdd, ann_ret = compute_stats(pf_ret, close_df.index)
        exec_test = None
        if _exec_test_wanted(mode, refresh):
            clock.to('fills')
            exec_test = _exec_test_stamped(_exec_test(close_v, open_v, w_curr, exec_shifted_c, fee, close_df.index), src0)
            clock.to('pnl')

        n_trades = count_trades(delta_w)

        print(f"  Total Return:  {total_ret:.1%}")
        print(f"  Ann. Return:   {ann_ret:.1%}")
        print(f"  Sharpe Ratio:  {sharpe:.2f}")
        print(f"  Max Drawdown:  {mdd:.1%}")
        print(_cost_line(fee, tc_daily.sum() * 100, config))
        print(f"  Weight changes: {n_trades} (each change of one asset's weight counts once; not round trips)")
        if n_trades == 0 and mode == 'backtest':
            _refuse_zero_trades_c(strategy_name)
        if n_trades == 0:
            print("  ⚠️ WARNING: 0 trades — the weight vector never changed; "
                  "all stats are meaningless. Check thresholds against the data's actual range.")

        try:
            picked = _pick_benchmark(close_df, strategy_name, interval, hdrs)
        except Exception as e:   # the random benchmark, as before
            logging.warning("buy-and-hold benchmark check skipped: %s", e)
            picked = None
        if picked:
            bench_sym, kind, adjusted, bench_close = picked
            bh, bench_line = _bh_benchmark(close_df, bench_sym, kind, bench_close, adjusted)
            if bh is None and refresh:
                bh = _previous_bh(out_dir, kind, close_df.index[-1].strftime('%Y-%m-%d'))
            bench_stats, bench_pct = {'benchmark_bh': bh}, None
        else:
            bench_sym = bench_line = None
            from lib.analysis import random_bh_benchmark, held_count
            # bands only feed pnl.png, which a quiet run (live refresh) never draws;
            # stats['benchmark_band'] comes out of both paths
            bench_stats, bench_pct = random_bh_benchmark(close_df, total_ret * 100, sharpe,
                                                         bands=not quiet,
                                                         n_held=held_count(delta_w, w_curr))

        def _v(x):
            if x is None: return None
            if isinstance(x, float) and (math.isnan(x) or math.isinf(x)): return None
            return round(float(x), 4)

        from lib.pnl import daily_returns_typeC
        d_dates, d_rets = daily_returns_typeC(pf_series)
        band = bench_stats.get('benchmark_band')
        if band and any(len(v) != len(d_dates) for v in band.values()):
            del bench_stats['benchmark_band']   # misaligned points would plot on the wrong days
        bh = bench_stats.get('benchmark_bh')
        if bh and len(bh['series']) != len(d_dates):
            del bh['series']

        # No automatic MCPT for Type C — see _auto_mcpt's docstring (mcpt() is single-series).
        clock.to('write')
        carried = _carry_over(out_dir, mode)  # refresh keeps MCPT + Generated At; backtest drops/restamps
        if mode == 'backtest':  # the record that a backtest ran — a refresh never stamps one
            carried[GENERATED_AT_KEY] = int(time.time())
        stats = {'strategy': strategy_name, 'interval': interval,
                 'start': close_df.index[0].strftime('%Y-%m-%d'),
                 'end':   close_df.index[-1].strftime('%Y-%m-%d'),
                 'fee': fee,                        # pre-existing key, kept for older readers
                 'fee [%]': round(fee * 100, 4),    # the key the workspace report reads (as Type A)
                 'Total Return [%]':    _v(total_ret * 100),
                 'Ann. Return [%]':     _v(ann_ret   * 100),
                 'Sharpe Ratio':        _v(sharpe),
                 'Sortino Ratio':       _v(sortino),
                 'Omega Ratio':         _v(omega),
                 'Max Drawdown [%]':    _v(mdd       * 100),
                 'Total Fees Paid [%]': round(float(tc_daily.sum()) * 100, 4),
                 'Trades':              n_trades,
                 **bench_stats,
                 'daily_dates': d_dates, 'daily_returns': d_rets,
                 **carried,
                 }
        if exec_test:
            stats[EXEC_TEST_KEY] = exec_test
        if mc_data:
            stats['mc_data'] = mc_data
        if txf_daily_free:
            stats['txf_daily_free'] = True
        if _superseded(config, src0):   # before the lock creates versions/ (same as Type A)
            _discard_superseded(strategy_name, 'Backtest' if mode == 'backtest' else 'Performance refresh')
            return
        with _results_lock_for(mode, refresh, strategy_name, out_dir):
            if _superseded(config, src0):
                _discard_superseded(strategy_name, 'Backtest' if mode == 'backtest' else 'Performance refresh')
                return
            if mode == 'backtest':
                _index_readable_or_raise(strategy_name)
            _keep_exec_test(stats, out_dir, src0)
            _write_stats(out_dir, stats)
            _write_preview(out_dir, backtest_state, src0)
            ver = counter0 = None
            if mode == 'backtest':
                counter0 = _version_counter(strategy_name)
                try:  # same as Type A: the record must not be able to fail the run
                    ver = _mint_version(config, stats, mode, src0)
                except VersionIndexUnreadable:
                    raise
                except Exception as e:
                    logging.warning("version mint failed: %s", e)
                _clear_rerun(strategy_name)
                try:
                    _claim_library_pick(strategy_name, out_dir, src0)
                except Exception as e:
                    logging.warning("library pick not recorded: %s", e)
        if mode == 'backtest':
            _iterate('after_backtest', strategy_name, src0, stats, ver, w_curr)

        push_png, push_tmp = str(out_dir / 'pnl.png'), None
        try:
            if not quiet:
                bench_label = f'{bench_sym} buy & hold' if bench_sym else None
                plot_pnl_portfolio(pf_series, close_df, title=strategy_name,
                                   output_path=str(out_dir / 'pnl.png'),
                                   bench_pct=bench_pct, bench_line=bench_line,
                                   bench_label=bench_label)
                if not muted:
                    push_png, push_tmp = _chat_chart(
                        push_png,
                        lambda p, h: plot_pnl_portfolio(pf_series, close_df, title=strategy_name, output_path=p,
                                                        bench_pct=bench_pct, bench_line=bench_line,
                                                        bench_label=bench_label, headline=h),
                        lambda: _chart_headline(stats, ver, _chart_version_state(
                            strategy_name, out_dir, src0, ver, counter0), strategy_name))
                    # Mirror into the web workspace chat (no-op off web), regardless of the
                    # Telegram gate below.
                    from lib.notify import report_photo_web
                    report_photo_web(push_png)

            if send_telegram_fn and not muted:  # a refresh is quiet (muted): backtest only in practice
                from lib.notify import send_photo
                _send_best_effort(send_photo, push_png)
                _send_best_effort(send_telegram_fn,
                    f"回測完成：{strategy_name}\n"
                    f"總報酬 {total_ret:.1%}  年化 {ann_ret:.1%}\n"
                    f"Sharpe {sharpe:.2f}  MDD {mdd:.1%}  Trades {n_trades}"
                    + ("\n⚠️ 0 筆交易——權重從未變動，數字無意義" if n_trades == 0 else "")
                )
        finally:
            if push_tmp:
                shutil.rmtree(push_tmp, ignore_errors=True)

    else:
        raise TypeError(f"compute_fn must return pd.Series (Type A) or tuple (Type C), got {type(result)}")

    if mode == 'backtest':
        n_mcpt = stats.get(MCPT_KEYS[1])
        line = clock.line({'lookahead': f"{cuts} cut{'s' if cuts > 1 else ''}" if cuts else None,
                           'mcpt': f"n={n_mcpt}" if n_mcpt else None})
        logging.info(line)
        print(f"  {line}")


def run(config, fetch_data_fn, compute_fn, send_telegram_fn=None):
    # _run() may set BLAVE_MODE=live for an inferred-live run; put it back so a second run() in
    # the same process (param scans, tests) infers its own mode instead of inheriting live
    prior = os.environ.get('BLAVE_MODE')
    # lib.userdata refuses to write while this is set (here and in anything the strategy starts)
    prior_run = os.environ.get('BLAVE_STRATEGY_RUN')
    os.environ['BLAVE_STRATEGY_RUN'] = '1'
    try:
        return _run(config, fetch_data_fn, compute_fn, send_telegram_fn)
    finally:
        if prior is None:
            os.environ.pop('BLAVE_MODE', None)
        else:
            os.environ['BLAVE_MODE'] = prior
        if prior_run is None:
            os.environ.pop('BLAVE_STRATEGY_RUN', None)
        else:
            os.environ['BLAVE_STRATEGY_RUN'] = prior_run


run.__doc__ = _run.__doc__
