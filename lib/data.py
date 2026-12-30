import os
import io
import re
import collections
import contextlib
import itertools
import csv
import hashlib
import json
import shutil
import numbers
import random
import time
import threading
import logging
import requests
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from datetime import datetime, timedelta, timezone, date as _date
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
try:
    from lib import winreplace as _winreplace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace, no retry
    import types
    _winreplace = types.SimpleNamespace(REPLACE_RETRY_DELAYS=(), atomic_replace=os.replace)
try:
    from lib.progress import Progress
except ImportError:  # half-updated workspace (lib/progress.py not copied yet) — fail open, no progress lines
    class Progress:
        def __init__(self, *a, **k): pass
        def tick(self, n=1): pass


class _RateLimiter:
    """Token bucket: allows max_calls requests per period seconds."""
    def __init__(self, max_calls, period):
        self._max   = max_calls
        self._period = period
        self._calls  = []
        self._lock   = threading.Lock()

    def acquire(self):
        with self._lock:
            now = time.time()
            self._calls = [t for t in self._calls if now - t < self._period]
            if len(self._calls) >= self._max:
                wait = self._period - (now - self._calls[0])
                if wait > 0:
                    time.sleep(wait)
                    now = time.time()
                    self._calls = [t for t in self._calls if now - t < self._period]
            self._calls.append(time.time())


class _MachineBudget:
    """Request weight one venue got from every process on this machine in the last `period` s, in one small file: an IP
    limit counts them together. A live tick may bring the total to `cap`, everything else (backtest, scan, report) only
    to `background_cap`, so a tick never waits for a backtest. The file's OS lock (lib/guard._try_lock: flock / msvcrt)
    is held to read and write the sum, never while waiting, and the OS drops it when its holder dies. Lock not to be had
    in LOCK_WAIT_S, file not writable, older lib/guard → this process counts for itself, to the same two limits; the
    next LOCK_AGAIN_S it only looks whether the lock is free, without waiting for it. Anything but a live tick raises
    `full` after GIVE_UP_S without room for one request: strategies that trade every minute can leave none for good."""
    LOCK_WAIT_S = 5
    LOCK_AGAIN_S = 60
    GIVE_UP_S = 600

    def __init__(self, path, cap, background_cap, period, full):
        self._full = full
        self._path, self._cap, self._background_cap, self._period = path, cap, background_cap, period
        self._own, self._own_lock, self._busy_until = [], threading.Lock(), 0

    def _room(self, spent, weight, cap):
        """(the record as it is now, 0 with `weight` added to it / the seconds until there may be room)."""
        now, wait = time.time(), 0
        # min: a clock set back must not leave weight on the record for longer than a period
        spent = sorted([min(t, now), w] for t, w in spent if now - t < self._period)
        over = sum(w for _, w in spent) + weight - cap
        for t, w in spent:
            if over <= 0:
                break
            over, wait = over - w, t + self._period - now
        return spent + ([] if wait else [[now, weight]]), wait

    def _take(self, weight, cap):
        """0 = there was room and `weight` is on the record; else the seconds until there may be."""
        from lib import guard
        os.makedirs(self._path.parent, exist_ok=True)
        with open(f'{self._path}.lock', 'a+') as fh:
            start = time.monotonic()
            while not guard._try_lock(fh.fileno()):
                if start < self._busy_until:
                    raise TimeoutError(f'{self._path.name} lock still busy')
                if time.monotonic() - start >= self.LOCK_WAIT_S:
                    self._busy_until = time.monotonic() + self.LOCK_AGAIN_S
                    raise TimeoutError(f'{self._path.name} lock busy')
                time.sleep(0.02)
            try:
                spent = [[float(t), float(w)] for t, w in json.loads(_read_text(self._path, encoding='utf-8'))]
            except (FileNotFoundError, ValueError, TypeError):
                spent = []
            spent, wait = self._room(spent, weight, cap)
            tmp = self._path.with_name(self._path.name + '.tmp')
            tmp.write_text(json.dumps(spent))
            _winreplace.atomic_replace(tmp, self._path)
        return wait

    def acquire(self, weight):
        live, since, told, warned = _us_live_tick(), time.monotonic(), False, False
        cap = self._cap if live else self._background_cap
        while True:
            try:
                wait = self._take(weight, cap)
            except (OSError, ImportError, AttributeError) as e:
                if not warned:
                    logging.warning(f'{self._path.name} not usable ({type(e).__name__}): counting for this process only')
                    warned = True
                with self._own_lock:
                    self._own, wait = self._room(self._own, weight, cap)
            if not wait:
                return
            if not live and time.monotonic() - since >= self.GIVE_UP_S:
                raise RuntimeError(self._full)
            if wait >= 5 and not told:
                print(f'  {self._path.stem}: this machine used its request budget — waiting {wait:.0f}s', flush=True)
                told = True
            time.sleep(min(wait + 0.05, 5))   # 5: a clock set meanwhile is noticed


# Overridable so the desktop build (free software, user's own machine) can point
# the whole lib somewhere else. Unset on every fleet machine → unchanged.
BASE      = os.environ.get('BLAVE_API_BASE', 'https://api.blave.org')
_CACHE_DIR = Path(__file__).parent.parent / 'cache'


def _kline_source():
    """'blave' (default) or 'binance' — where fetch_kline gets its bars.

    Read per call rather than at import so a shell that exports it after this
    module is loaded still takes effect. Opt-in by design: an unset variable is
    the fleet's behaviour, byte for byte.
    """
    return os.environ.get('BLAVE_KLINE_SOURCE', 'blave').strip().lower()


class DataAccessError(RuntimeError):
    """No Blave data access this turn (BLAVE_DATA_ACCESS=0, or a scheduled desktop run whose `.env`
    holds no working key). Its own type so a caller with a
    public fallback (the report templates) can tell it from a fetch that failed."""


def _check_data_access(headers=None):
    """Desktop shell sets BLAVE_DATA_ACCESS=0 when it withheld the Blave key this turn
    (not signed in / no plan that includes data / hourly fee not covered). Failing here, before any request,
    is what stops the agent from hunting for credentials after a low-level error —
    a KeyError or 403 reads as a bug to fix, this reads as a fact. Unset or 1: no-op, except
    that a scheduled desktop run with no key in `headers` fails the same way (_check_desktop_key)."""
    if os.environ.get('BLAVE_DATA_ACCESS') == '0':
        raise DataAccessError(_NO_ACCESS_MSG)
    if headers is not None:
        _check_desktop_key(headers)


_NO_ACCESS_MSG = ('Blave data is not reachable on this desktop this turn (not signed in, no plan '
                  'that includes data, or the hourly fee not covered); stop here, do not look for credentials in .env, '
                  'the environment or elsewhere, and answer the user with what public klines allow.')


def _daemon_on_desktop():
    """A scheduled report job on the desktop: report_runner marks it BLAVE_SCHEDULED_RUN=1 next
    to BLAVE_AGENT_LOCAL=1. Not inferred from BLAVE_DATA_ACCESS being absent — the shell leaves
    that unset on a chat turn too when the user put their own key in `.env`."""
    return os.environ.get('BLAVE_AGENT_LOCAL') == '1' and os.environ.get('BLAVE_SCHEDULED_RUN') == '1'


def _check_desktop_key(headers):
    """On the desktop the shell keeps workspace `.env` in step with the account — the Blave
    key is there only while the account has data access — so an empty key is that state
    file saying "no access", not a bug to chase. Scheduled runs have no per-turn flag and
    read it here; nothing is sent."""
    if _daemon_on_desktop() and not (headers or {}).get('api-key'):
        raise DataAccessError(_NO_ACCESS_MSG)


def _desktop_denied(r):
    """Scheduled run on the desktop: the key in `.env` stopped working since the shell last
    synced it (no data access ERR007, key revoked ERR005, 401). Same meaning as an
    empty key. A chat turn keeps the raw 403 — its body carries what the user must be told."""
    if not _daemon_on_desktop():
        return
    if r.status_code == 401 or (r.status_code == 403 and any(c in r.text for c in ('ERR007', 'ERR005'))):
        raise DataAccessError(_NO_ACCESS_MSG)


_NO_KEY_HEADERS_MSG = (
    "Blave answered 422 ERR001: this request carried no api-key / secret-key headers, so it was "
    "read as a sign-in that is not there. Pass headers built as AGENTS.md › Blave API Headers says: "
    "load_dotenv(), then {'api-key': os.environ['blave_api_key'], 'secret-key': "
    "os.environ['blave_secret_key']}. If .env holds no Blave key, this turn has no Blave data: stop "
    "here, do not look for credentials anywhere else.")


def _no_key_headers(r):
    """A Blave route that also takes a sign-in (token_or_api_plan_required) answers a request
    without both key headers 422 ERR001 "Token is invalid or expired." — say what is missing.
    Both keys sent and still 422 ERR001: not that case — the raw HTTPError stays visible."""
    if r.status_code != 422 or 'ERR001' not in r.text:
        return
    sent = getattr(getattr(r, 'request', None), 'headers', None) or {}
    if sent.get('api-key') and sent.get('secret-key'):
        return
    raise DataAccessError(_NO_KEY_HEADERS_MSG)


def _note_clock(r, t0, t1):
    """The api's Date header against this machine's clock (lib/tw_clock: a clock minutes off
    holds Taiwan futures entries). A workspace without the module skips it."""
    try:
        from lib import tw_clock
    except ImportError:
        return
    tw_clock.note_reply(r, t0, t1)


def _retry_get(url, max_retries=6, _method='get', _body_on_5xx=False, _before_try=None, **kwargs):
    """GET with exponential backoff on transient failures: 2, 4, 8, 16, 32 s between the
    six tries (~1 min of waiting); after the last try it raises at once.

    Retries 429 (Blave per-IP rate limit, 500/5min), 5xx (incl. 503, which the
    API returns when upstream FinMind itself rate-limits), and connection/read
    timeouts (a slow batch endpoint under load — e.g. a big multi-symbol crypto
    kline request — reads exactly like this; previously an unlucky timeout just
    silently dropped that whole chunk's symbols with no retry). 403 is NOT
    retried — the API returns it only for a missing/invalid api-key, a permanent
    error that backing off would just delay surfacing.

    A non-retried 4xx raises requests.HTTPError with the response body appended
    (truncated to 200 chars) — the 4xx bodies carry the only explanation there is.

    _method='post' is for read-only Blave endpoints (the screener), where a retried body is harmless.
    _body_on_5xx: the last 429/5xx also carries the body (the screener and sector endpoints put
    the reason there, e.g. themes_unavailable).
    _before_try: called before every request, the retried ones too (Hyperliquid's machine-wide budget).
    """
    blave = url.startswith(BASE)   # BingX / OKX klines share this helper and stay public
    if blave:
        _check_data_access(kwargs.get('headers') or {})
    for attempt in range(max_retries):
        if _before_try:
            _before_try()
        try:
            t0 = time.time()
            r = getattr(requests, _method)(url, **kwargs)
            if blave:
                _note_clock(r, t0, time.time())
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt == max_retries - 1:
                raise
            wait = 2 ** (attempt + 1)
            print(f"  {type(e).__name__} transient — retrying in {wait}s ({url.split('/')[-2]}/{url.split('/')[-1]})")
            time.sleep(wait)
            continue
        if r.status_code != 429 and r.status_code < 500:
            if blave:
                _desktop_denied(r)
                _no_key_headers(r)
            try:
                r.raise_for_status()
            except requests.HTTPError as exc:
                # raise_for_status()'s message is status + URL only. The API puts the
                # reason in the body ("start must not be after end", "Invalid start
                # date, expected YYYY-MM-DD"), and a strategy author who never sees it
                # cannot tell a bad argument from a broken endpoint. Same type and
                # .response as before so the callers switching on status still work.
                raise requests.HTTPError(f'{exc} — {r.text[:200]}', response=r) from exc
            return r
        if attempt == max_retries - 1:
            break   # no retry left: sleeping first would only delay the raise
        wait = 2 ** (attempt + 1)
        print(f"  {r.status_code} transient — retrying in {wait}s ({url.split('/')[-2]}/{url.split('/')[-1]})")
        time.sleep(wait)
    if _body_on_5xx:
        try:
            r.raise_for_status()
        except requests.HTTPError as exc:
            raise requests.HTTPError(f'{exc} — {r.text[:200]}', response=r) from exc
    r.raise_for_status()
    return r


def _monthly_cache_dir(prefix, params):
    """cache/{prefix}_{param_str}/  — parent dir for monthly parquet files."""
    param_str = '_'.join(str(v) for _, v in sorted(params.items()))
    return _CACHE_DIR / f'{prefix}_{param_str}'


def _next_month(ym):
    """'2022-01' → '2022-02', '2022-12' → '2023-01'"""
    y, m = int(ym[:4]), int(ym[5:7])
    return f'{y+1}-01' if m == 12 else f'{y}-{m+1:02d}'


def _ymd(value):
    """A date, datetime or Timestamp → 'YYYY-MM-DD'; anything else (str, None) unchanged —
    the cache helpers slice start / end as strings."""
    return value.strftime('%Y-%m-%d') if hasattr(value, 'strftime') else value


def _iter_months(start_str, end_str):
    """Yield 'YYYY-MM' strings from start month to end month (inclusive)."""
    ym, end_ym = start_str[:7], end_str[:7]
    while ym <= end_ym:
        yield ym
        ym = _next_month(ym)


def _contiguous_spans(months):
    """Group a sorted list of 'YYYY-MM' into runs of consecutive months.
    ['2022-01','2022-02','2022-05'] → [['2022-01','2022-02'], ['2022-05']]."""
    spans, cur = [], []
    for ym in months:
        if cur and _next_month(cur[-1]) == ym:
            cur.append(ym)
        else:
            if cur:
                spans.append(cur)
            cur = [ym]
    if cur:
        spans.append(cur)
    return spans


def _normalise_index(df):
    """Convert tz-aware index to tz-naive UTC in-place-safe copy."""
    if df.index.tz is not None:
        df = df.copy()
        df.index = df.index.tz_convert('UTC').tz_localize(None)
    return df


def _month_end_utc(ym):
    """Naive-UTC datetime of the first instant AFTER month `ym` ('YYYY-MM')."""
    nxt = _next_month(ym)
    return datetime(int(nxt[:4]), int(nxt[5:7]), 1)


def _written_before_month_end(path, ym):
    """True if `path` was last written before month `ym` was over (UTC).

    A past-month file written while that month was still the current month may
    be missing its tail (the delta-update path stops running once the month
    rolls over), so it needs one completing re-fetch. After that re-fetch the
    file's mtime is later than the month end and this never triggers again.
    An unstatable file counts as incomplete → re-fetch.
    """
    try:
        return datetime.utcfromtimestamp(path.stat().st_mtime) < _month_end_utc(ym)
    except Exception:
        return True


# Blave's Taiwan series can lag the exchanges: the read that completes a month can run before
# the api has that month's last days, and the file then looks complete for good. So such a month
# only counts as final once it has been read this long after it ended. A lag beyond this bound
# still freezes a hole. Taiwan's exchange-direct monthly caches publish same-day and are not listed.
_SETTLE_DAYS = 7
_SETTLE_PREFIXES = ('twstock_minute_', 'twfutures3_', 'twfutures_bav')
# A month stays open, by this footer, from the first write of this rule until a read has
# settled it. A file without it is final and this rule never asks about it: filling a hole in the
# past changes what a live strategy recomputes from it, and that is a real order no signal asked
# for. So this rule only fixes months that end from now on. The older paths that can still touch
# such a file are listed in references/cache.md.
_OPEN_META = {b'blave_month_open': b'1'}
# Same rule for crypto, on a shorter clock. The tick at 00:00:05 is the worst moment to complete a
# month: finalized alpha needs a 5m base that lands up to 15 min late, plus 5 min of api cache, and
# a kline can still be forming. Every read inside the grace asks again, so a live tick gets last
# month's closing bar as soon as it exists. db_* (CME via its own vendor) has not been looked at.
_CRYPTO_GRACE = timedelta(minutes=30)
_CRYPTO_SETTLE_PREFIXES = (
    'kline3', 'bingx_kline', 'okx_kline', 'hyperliquid_kline', 'oi_history', 'holder_concentration', 'funding_rate',
    'taker_intensity',
    'whale_hunter', 'unusual_movement', 'squeeze_momentum', 'liquidation', 'market_direction',
    'capital_shortage', 'market_sentiment', 'blave_top_trader', 'supertrend')
_EMPTY_READ_RETRY = timedelta(days=1)   # an answer that does not reach the month's end is doubted this long


def _settle_delay(prefix):
    """How long after a month ends a read of it is final; None = this series is not tracked."""
    if prefix.startswith(_SETTLE_PREFIXES):
        return timedelta(days=_SETTLE_DAYS)
    return _CRYPTO_GRACE if prefix.startswith(_CRYPTO_SETTLE_PREFIXES) else None


def _settled_by(ym, now, delay):
    return now >= _month_end_utc(ym) + delay


def _tail_short(idx, ym):
    idx = pd.DatetimeIndex(idx)
    if len(idx) < 2:
        return True
    return idx[-1] + pd.Series(idx).diff().median() * 1.5 < _month_end_utc(ym)


def _month_final(idx, ym, now, delay):
    """May a read at `now` that left the month with index `idx` flag it? An api still behind
    past the grace leaves the tail short: not final yet, though a series that really ended
    (a delisting) must stop asking, so the doubt runs out after _EMPTY_READ_RETRY."""
    if not delay or not _settled_by(ym, now, delay):
        return False
    return delay != _CRYPTO_GRACE or _settled_by(ym, now, delay + _EMPTY_READ_RETRY) or not _tail_short(idx, ym)


def _month_open(path):
    try:
        return bool((_read_schema(path).metadata or {}).get(b'blave_month_open'))
    except Exception:
        return False


def _reread_from(path, ym, delay):
    """The day to re-read past month `path` from just to settle it, None when it needs none:
    its last bar's day, so a tick pays for the closing bars and not for a month. Inside the grace
    a crypto month is asked on every read; a Taiwan month waits for its mark. Only the tail is
    ever asked: a head or inside gap may be older than this rule, and that stays as it is."""
    if delay is None or not _month_open(path):
        return None
    if delay != _CRYPTO_GRACE and not _settled_by(ym, datetime.utcnow(), delay):
        return None
    idx = _normalise_index(_read_parquet(path, columns=[])).index
    return idx[-1].strftime('%Y-%m-%d') if len(idx) else f'{ym}-01'


_HEAD_VERIFIED_META = {b'blave_head_verified': b'1'}
_HEAD_TOLERANCE = timedelta(hours=1)


def _head_short_unverified(path, ym):
    """True if past month `path` starts more than _HEAD_TOLERANCE after the month
    begins and has never been re-fetched to confirm that — one completing
    re-fetch, then the footer flag _HEAD_VERIFIED_META stops it recurring.

    Why: an earlier lib clamped sub-5min fetch ranges to a 45-day floor, so a
    month straddling that floor was cached from the clamp date onward (real
    incident: 2026-07 stored as 07-10 → 07-31, nine days missing) — and the
    mtime rule above then treats it as complete forever, so a later two-year
    backtest inherits the hole. A listing month is legitimately head-short;
    it re-fetches once, gets the flag, and is never re-fetched again.
    Footer-only schema read first (cheap), index read only when unflagged.
    """
    try:
        schema = _read_schema(path)
        if not schema.names or (schema.metadata or {}).get(b'blave_head_verified'):
            return False                  # empty marker, or already verified
        idx = pd.to_datetime(_read_parquet(path, columns=[]).index)
        if getattr(idx, 'tz', None) is not None:
            idx = idx.tz_convert('UTC').tz_localize(None)
        month_start = datetime(int(ym[:4]), int(ym[5:7]), 1)
        return idx.min() > pd.Timestamp(month_start) + _HEAD_TOLERANCE
    except Exception:
        return True


def _stale_incomplete_month(path, ttl_hours, ym, edge_days=15):
    """True if `path` is an empty or implausibly-partial past month older than
    `ttl_hours` — used by sources whose history is backfilled progressively
    server-side, where a month fetched mid-backfill caches a permanent hole.

    Only called when a TTL is set. mtime is checked first (cheap stat) so files
    younger than the TTL are never opened. Past the age gate only the index is
    read; the month counts as stale when it has 0 rows, or its first bar starts
    more than `edge_days` after the month begins, or its last bar ends more than
    `edge_days` before the month ends (15 days clears the longest TAIFEX Lunar
    New Year closure, ~11 calendar days). A month that passes gets its mtime
    refreshed so it is re-examined at most once per TTL window. An unreadable
    file counts as stale → re-fetch.

    Known blind spots (heuristic limits, accepted): a hole of <= `edge_days` at
    either month edge, and any hole strictly inside the month, pass the check and
    are never re-fetched. Also note the flip side: a month that can never be
    complete (source history starts mid-month, delisting, pre-history empty
    months inside the requested range) re-fetches once per TTL window forever —
    clamp the requested start to the source's known history start where possible.
    """
    try:
        if time.time() - path.stat().st_mtime <= ttl_hours * 3600:
            return False
        idx = _read_parquet(path, columns=[]).index   # index only, no data pages
        if len(idx) == 0:
            return True
        month_start = datetime(int(ym[:4]), int(ym[5:7]), 1)
        month_end   = _month_end_utc(ym)
        idx = pd.to_datetime(idx)
        if getattr(idx, 'tz', None) is not None:
            idx = idx.tz_convert('UTC').tz_localize(None)
        margin = timedelta(days=edge_days)
        if idx.min() > pd.Timestamp(month_start) + margin:
            return True
        if idx.max() < pd.Timestamp(month_end) - margin:
            return True
        try:
            os.utime(path)   # passed — skip the index read until the TTL expires again
        except OSError:
            pass             # can't refresh mtime — worst case we re-check next call
        return False
    except Exception:
        return True


def _tmp_path(path):
    """Same-directory tmp name unique per process AND thread: two threads writing the same month
    (a batch with a repeated symbol, report bricks fetching in parallel) must not share one tmp —
    the first one's cleanup deleted the second one's file before its os.replace."""
    return path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')


def _retry_read(read, *args, **kwargs):
    """Cache-file read that waits out the same Windows window from the reader's side: opening the
    month while a writer's os.replace swaps it (or Defender scans it) raises PermissionError
    (Errno 13). Uncaught it failed fetch_data and parked a 1m strategy for RETRY_BACKOFF_SECONDS.
    Same delays as the writer side (lib/winreplace); none on POSIX."""
    for delay in _winreplace.REPLACE_RETRY_DELAYS:
        try:
            return read(*args, **kwargs)
        except PermissionError:
            time.sleep(delay)
    return read(*args, **kwargs)


def _read_parquet(*args, **kwargs):
    return _retry_read(pd.read_parquet, *args, **kwargs)


def _read_schema(path):
    return _retry_read(pq.read_schema, path)


def _read_table(*args, **kwargs):
    return _retry_read(pq.read_table, *args, **kwargs)


def _read_text(path, **kwargs):
    return _retry_read(Path.read_text, path, **kwargs)


def _read_bytes(path):
    return _retry_read(Path.read_bytes, path)


def _atomic_to_parquet(df, path, footer_meta=None):
    """Write `df` to `path` via same-directory tmp file + os.replace.
    `footer_meta` (bytes→bytes) is merged into the parquet schema metadata.

    Readers (and concurrent writers racing on the same month) never see a
    half-written parquet: a crash/kill mid-write leaves only a *.tmp file,
    and os.replace on the same filesystem is atomic.
    """
    tmp = _tmp_path(path)
    try:
        if footer_meta:
            table = pa.Table.from_pandas(df)
            table = table.replace_schema_metadata({**(table.schema.metadata or {}), **footer_meta})
            pq.write_table(table, tmp)
        else:
            df.to_parquet(tmp)
        _winreplace.atomic_replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _extend_cache_monthly(prefix, params, fetch_raw_fn, start, end,
                          empty_marker_ttl_hours=None, month_by_month=False, present_fresh_after=None):
    """Monthly-partitioned cache.

    Past months (before current month) are stored immutably — fetched once, never re-fetched,
    with one exception: a past-month file last written BEFORE that month ended
    (i.e. cached while it was still the current month, so its tail may be
    missing) gets one completing re-fetch, merged with what is already cached.
    Current month is delta-updated: load cached, fetch from last bar to now, merge.

    empty_marker_ttl_hours (opt-in): by default (None) an empty past month is
    marked once and never re-fetched — correct for sources whose history is
    truly immutable. Sources that backfill history progressively server-side
    (e.g. twstock minute lines, Taiwan futures) pass a TTL: a past month that
    is empty or implausibly partial (first/last bar far from the month edges —
    the backfill-frontier month) and whose mtime is older than the TTL is
    treated as a cache miss and re-fetched, merged with the existing rows. If
    the re-fetch adds nothing the file is rewritten (mtime refreshed), so the
    source is hit at most once per TTL window per incomplete span.

    month_by_month (opt-in): fetch and write one missing past month at a time
    instead of a whole span per call — for a source that is itself one throttled
    request per month (TWSE STOCK_DAY: 3 s each, ~7 min for ten years), so a run
    cut short keeps the months it already has and the next run resumes there.

    present_fresh_after (opt-in, naive UTC datetime): a current-month file written at or
    after it is served as is, no delta fetch — for a source that publishes once a day at a
    known time (the exchanges' 17:35 final), so a warm call does not re-ask every stock-month.

    Directory: cache/{prefix}_{params}/
    Files:     YYYY-MM.parquet  (one per month)

    Daily-frequency prefixes listed in _SINGLE_FILE_PREFIXES are routed to the
    one-file-per-id layout (_extend_cache_single) — same contract, same return.
    """
    start, end = _ymd(start), _ymd(end)
    if prefix in _SINGLE_FILE_PREFIXES:
        if empty_marker_ttl_hours is not None:
            raise ValueError(f'{prefix}: empty_marker_ttl_hours is monthly-layout only')
        return _extend_cache_single(prefix, params, fetch_raw_fn, start, end)
    cache_dir = _monthly_cache_dir(prefix, params)
    cache_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.utcnow()
    end_str   = end or now.strftime('%Y-%m-%d')
    current_ym = now.strftime('%Y-%m')
    tomorrow   = (now + timedelta(days=1)).strftime('%Y-%m-%d')

    all_months    = list(_iter_months(start, end_str))
    past_months   = [ym for ym in all_months if ym < current_ym]
    present_months = [ym for ym in all_months if ym >= current_ym]   # current (+ any future)

    # ── Backfill missing/incomplete PAST months in contiguous spans ───────────
    # Past months are immutable once complete. Fetch each contiguous run of missing
    # months with a SINGLE ranged call — raw_fn chunks it concurrently internally —
    # instead of one slow sequential call per month, then split the result into
    # per-month parquets. A month re-fetched here is MERGED with any existing rows,
    # never blindly overwritten, so a thin/partial re-fetch cannot shrink the cache.
    # Empty months still get a marker file so they are never re-fetched — unless
    # empty_marker_ttl_hours is set, in which case an expired empty or implausibly-
    # partial month is treated as missing and re-fetched (see docstring).
    # Sub-5min klines get a one-shot month-head check (see _head_short_unverified);
    # every past month written below carries the verified flag so it never recurs.
    try:
        head_check = prefix == 'kline3' and _is_sub_5min(params.get('period', '1d'))
    except Exception:
        head_check = False
    footer_meta = _HEAD_VERIFIED_META if head_check else None
    delay = _settle_delay(prefix)
    rereads = {}      # months read only to settle them (the cache already served these) → from day

    def _needs_fetch(ym):
        path = cache_dir / f'{ym}.parquet'
        if not path.exists():
            return True
        if _written_before_month_end(path, ym):
            return True   # cached mid-month, tail may be missing — complete it once
        reread = _reread_from(path, ym, delay)
        if reread:
            rereads[ym] = reread
            return True
        if head_check and _head_short_unverified(path, ym):
            return True   # cached from a clamped start, head may be missing — complete it once
        return (empty_marker_ttl_hours is not None
                and _stale_incomplete_month(path, empty_marker_ttl_hours, ym))
    missing = [ym for ym in past_months if _needs_fetch(ym)]
    tails = [ym for ym in missing if rereads.get(ym, f'{ym}-01') != f'{ym}-01']
    whole = [ym for ym in missing if ym not in tails]
    for span in [[ym] for ym in tails] + ([[ym] for ym in whole] if month_by_month else _contiguous_spans(whole)):
        span_start = rereads[span[0]] if span[0] in tails else f'{span[0]}-01'
        span_end   = f'{_next_month(span[-1])}-01'   # exclusive upper bound
        only_rereads = all(ym in rereads for ym in span)
        try:
            df = fetch_raw_fn(span_start, span_end)
        except _NeedsBatchRange:
            if not only_rereads:
                raise
            continue                      # older than this batch's window: it keeps what it has
        except Exception as e:
            if not only_rereads:
                raise
            print(f"  ⚠️  {prefix} {span[0]}..{span[-1]}: re-read failed ({type(e).__name__}: {str(e)[:100]}) "
                  f"— using the cache, asking again next call")
            continue
        if not df.empty:
            df = _normalise_index(df)
            df = df[~df.index.duplicated(keep='last')].sort_index()
            by_month = {ym: grp for ym, grp in df.groupby(df.index.strftime('%Y-%m'))}
        else:
            by_month = {}
        for ym in span:
            grp  = by_month.get(ym)
            path = cache_dir / f'{ym}.parquet'
            existed = path.exists()
            was_open = existed and _month_open(path)
            if existed:
                try:
                    existing = _normalise_index(_read_parquet(path))
                except Exception:
                    existing = pd.DataFrame()
                if not existing.empty:
                    if grp is None and ym in rereads and not _settled_by(ym, now, delay + _EMPTY_READ_RETRY):
                        continue          # nothing came back: not evidence the month is final
                    grp = existing if grp is None else pd.concat([existing, grp])
                    grp = grp[~grp.index.duplicated(keep='last')].sort_index()
            grp = grp if grp is not None else pd.DataFrame()
            final = _month_final(grp.index, ym, now, delay) if len(grp) else bool(delay and _settled_by(ym, now, delay))
            stays_open = delay and not final and (was_open or not existed or not _settled_by(ym, now, delay))
            month_meta = {**(footer_meta or {}), **(_OPEN_META if stays_open else {})}
            try:
                _atomic_to_parquet(grp, path, month_meta)
            except Exception as e:
                if ym not in rereads:
                    raise
                print(f"  ⚠️  {prefix} {ym}: could not save the re-read ({type(e).__name__}) — asking again next call")

    # One batched read for all past months instead of one read_parquet call per month
    # file — with hundreds of ids x ~140 month files each, the per-file open/parse
    # overhead is what makes warm multi-stock backtests slow (2026-08: 151s of a
    # tw_low_pe run was this loop). Caveat: a multi-file read takes the FIRST file's
    # schema — an empty-month marker (no columns) first in the list would silently
    # blank the whole id, and a month with a divergent schema would silently lose
    # columns. So filter markers out with a footer-only schema read (~50x cheaper
    # than a full read) and only batch when every schema matches; otherwise fall
    # back to the per-file loop, whose concat unions columns.
    frames = []
    non_empty, names0, uniform = [], None, True
    for ym in past_months:
        path = cache_dir / f'{ym}.parquet'
        names = _read_schema(path).names
        if not names:
            continue                      # empty-month marker
        if names0 is None:
            names0 = names
        elif names != names0:
            uniform = False
        non_empty.append(path)
    if non_empty and uniform:
        try:
            cached = _read_parquet(non_empty)
            if not cached.empty:
                frames.append(cached)
        except Exception:                 # e.g. same names, clashing dtypes
            uniform = False
    if non_empty and not uniform:
        for path in non_empty:
            cached = _read_parquet(path)
            if not cached.empty:
                frames.append(cached)

    # ── Current month (and any future month in range) — delta update ──────────
    present_meta = _OPEN_META if delay else None
    for ym in present_months:
        path     = cache_dir / f'{ym}.parquet'
        ym_start = f'{ym}-01'
        if path.exists() and present_fresh_after is not None and \
                datetime.utcfromtimestamp(path.stat().st_mtime) >= present_fresh_after:
            cached = _read_parquet(path)
            if not cached.empty:
                frames.append(_normalise_index(cached))
            continue
        if path.exists():
            cached = _normalise_index(_read_parquet(path))
            last_ts = cached.index[-1].strftime('%Y-%m-%d')
            delta = fetch_raw_fn(last_ts, tomorrow)
            if not delta.empty:
                delta  = _normalise_index(delta)
                merged = pd.concat([cached, delta])
                merged = merged[~merged.index.duplicated(keep='last')].sort_index()
                _atomic_to_parquet(merged, path, present_meta)
                frames.append(merged)
            else:
                frames.append(cached)
        else:
            df = fetch_raw_fn(ym_start, tomorrow)
            if df.empty:
                continue
            df = _normalise_index(df)
            df = df[~df.index.duplicated(keep='last')].sort_index()
            _atomic_to_parquet(df, path, present_meta)
            frames.append(df)

    if not frames:
        return pd.DataFrame()

    result = pd.concat(frames)
    result = _normalise_index(result)
    result = result[~result.index.duplicated(keep='last')].sort_index()

    start_ts = pd.Timestamp(start)
    end_ts   = pd.Timestamp(end_str) + pd.Timedelta(days=1)
    return result[(result.index >= start_ts) & (result.index < end_ts)]


def _save_monthly(prefix, params, df, requested=None):
    """Split df by month and save each month's slice to its own parquet file.
    Used by batch fetchers to populate the monthly cache after a bulk API call.
    `requested` (start, end timestamps): the fetch was widened to whole months for the months
    it creates; a final month already on disk takes only what the caller asked for.
    """
    cache_dir = _monthly_cache_dir(prefix, params)
    cache_dir.mkdir(parents=True, exist_ok=True)
    df = _normalise_index(df)
    df = df[~df.index.duplicated(keep='last')].sort_index()
    now, delay = datetime.utcnow(), _settle_delay(prefix)
    for ym, grp in df.groupby(df.index.strftime('%Y-%m')):
        path = cache_dir / f'{ym}.parquet'
        existed = path.exists()
        open_month = existed and _month_open(path)
        if existed:
            final_file = not open_month and (not delay or _settled_by(ym, now, delay))
            if final_file and requested:
                grp = grp[(grp.index >= requested[0]) & (grp.index < requested[1])]
                if grp.empty:
                    continue
            existing = _normalise_index(_read_parquet(path))
            grp = pd.concat([existing, grp])
            grp = grp[~grp.index.duplicated(keep='last')].sort_index()
        stays_open = delay and not _month_final(grp.index, ym, now, delay) and \
            (open_month or not existed or not _settled_by(ym, now, delay))
        _atomic_to_parquet(grp, path, _OPEN_META if stays_open else None)


# ── Single-file cache layout (daily datasets) ─────────────────────────────────
#
# Monthly partitioning is right for minute bars (hundreds of thousands of rows,
# only the current month ever changes) but wrong for daily series: a 台股 daily
# dataset is ~20 rows / 7KB per month, so a 300-stock universe is 41,400 tiny
# parquets and the per-file open/parse/write overhead dominates everything.
# Measured on a real Windows customer box (2026-08-22, 300 stocks, 723k rows):
# cold write 41,400 monthly files ≈ 13 min vs 300 single files ≈ 2.3 s; warm
# read 32.0 s vs 1.1 s; the same 300-stock Type C backtest went 14.5 min cold /
# 57 s warm → 45 s cold / 15 s warm. So daily datasets keep ONE parquet per
# (prefix, id) whose parquet footer metadata carries what the monthly layout
# encoded in file names and mtimes: which months are covered (one contiguous
# range — fetch spans always fill the whole requested range, empty months
# included, so no empty-month markers are needed) and when the tail was last
# fetched (a month is complete iff it was fetched after it ended; the current
# month is delta-updated on every call, exactly as before), plus `settled`: the
# last month read _SETTLE_DAYS or more after it ended. Meta lives INSIDE
# the parquet (schema metadata key b'blave_cache_meta'), so frame and coverage
# are always written together in one atomic replace — no sidecar that could
# describe somebody else's frame under concurrent writers.
#
# File: cache/{prefix}_{params}.parquet   all rows, tz-naive UTC index, sorted;
#       footer meta {"from": "YYYY-MM", "to": "YYYY-MM",
#                    "tail_fetched_at": "YYYY-MM-DDTHH:MM:SS", "settled": "YYYY-MM"}
# An existing monthly directory for the same (prefix, params) is consolidated
# into the single file on first touch and removed — machines already in the
# field migrate lazily, no manual step.
# twstock_price3: the Blave 後復權 series. The api changed past values twice in 2026-10
# (stock-only dividends + ETF duplicate rows, then splits / 減資 / 面額變更 from the exchange
# event tables), and the single-file layout never re-fetches the past — under an old key a fixed
# tail would land on an under-adjusted history with a fake gap at the seam, so the old
# `twstock_price_<id>` / `twstock_price2_<id>` files are left unread.
_SINGLE_FILE_PREFIXES = frozenset({
    'twstock_price3', 'twstock_price_nonadj', 'twstock_inst', 'twstock_margin',
    'twstock_shareholding', 'twstock_per', 'twstock_foreign_sh', 'twstock_mv',
    'twmarket_index', 'twmarket_turnover', 'twmarket_institutional', 'twmarket_margin',
    'twmarket_margin_maint',
    'twfutures_institutional',
})
_META_TS_FMT = '%Y-%m-%dT%H:%M:%S'
_META_KEY = b'blave_cache_meta'


def _single_path(prefix, params):
    return Path(f'{_monthly_cache_dir(prefix, params)}.parquet')   # same stem as the old directory


def _write_single(prefix, params, df, meta):
    """One atomic write: frame + coverage meta in the parquet footer."""
    path = _single_path(prefix, params)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not df.empty:
        df = _normalise_index(df)
        df = df[~df.index.duplicated(keep='last')].sort_index()
    table = pa.Table.from_pandas(df, preserve_index=True)
    table = table.replace_schema_metadata({**(table.schema.metadata or {}),
                                           _META_KEY: json.dumps(meta).encode()})
    tmp = _tmp_path(path)
    try:
        pq.write_table(table, tmp)
        _winreplace.atomic_replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read_single_meta(prefix, params):
    """Footer-only read of the coverage meta (no data pages). None if absent/unreadable."""
    path = _single_path(prefix, params)
    try:
        raw = (_read_schema(path).metadata or {}).get(_META_KEY)
        meta = json.loads(raw) if raw else None
        if meta and all(k in meta for k in ('from', 'to', 'tail_fetched_at')):
            return meta
    except Exception:
        pass
    return None


def _read_monthly_dir_all(cache_dir):
    """Read every month file in a monthly cache dir. Returns (frame, months_ok,
    months_bad): markers count as ok (fetched, empty); unreadable files are
    reported in months_bad so the caller can keep them OUT of the claimed
    coverage. Same schema-uniform batch read / per-file fallback as
    _extend_cache_monthly."""
    paths, names0, uniform, ok, bad = [], None, True, [], []
    for path in sorted(cache_dir.glob('*.parquet')):
        ym = path.stem
        if not (len(ym) == 7 and ym[4] == '-'):
            continue                      # not a month file (e.g. a stray tmp)
        try:
            names = _read_schema(path).names
        except Exception:
            bad.append(ym)
            continue
        ok.append(ym)
        if not names:
            continue                      # empty-month marker
        if names0 is None:
            names0 = names
        elif names != names0:
            uniform = False
        paths.append(path)
    if not paths:
        return pd.DataFrame(), ok, bad
    df = None
    if uniform:
        try:
            df = _read_parquet(paths)
        except Exception:
            df = None
    if df is None:
        frames = []
        for p in paths:
            try:
                f = _read_parquet(p)
            except Exception:
                bad.append(p.stem); ok.remove(p.stem)
                continue
            if not f.empty:
                frames.append(f)
        df = pd.concat(frames) if frames else pd.DataFrame()
    return df, ok, bad


def _migrate_monthly_to_single(prefix, params):
    """Consolidate an old monthly directory into the single-file layout and
    remove it. Claimed coverage = the LAST contiguous run of readable month
    files (a directory can legitimately hold disjoint ranges — a 2021 backtest
    then a 2025 live run — and claiming the gap would freeze a hole forever;
    rows outside the claimed range are kept and simply get overlaid when an
    earlier start is requested). tail_fetched_at = mtime of the LAST month's
    file, which is exactly what the monthly layout used to judge that month's
    completeness (only the last month can ever be incomplete). The directory
    is renamed first so a concurrent caller never globs a half-deleted dir:
    the loser of the rename sees no cache and takes the cold path, which merges
    on write (_merge_single). Returns (frame, meta) or (None, None)."""
    cache_dir = _monthly_cache_dir(prefix, params)
    work = cache_dir.with_name(f'{cache_dir.name}.migrating.{os.getpid()}')
    try:
        os.rename(cache_dir, work)
    except OSError:
        return None, None                 # someone else is migrating it, or it's gone
    try:
        df, ok, _bad = _read_monthly_dir_all(work)
        spans = _contiguous_spans(sorted(set(ok)))
        if not spans:
            shutil.rmtree(work, ignore_errors=True)   # nothing readable in it
            return None, None
        last = spans[-1]
        try:
            newest = (work / f'{last[-1]}.parquet').stat().st_mtime
        except Exception:
            newest = 0                    # unstatable → treated as never complete → re-fetched
        meta = {'from': last[0], 'to': last[-1],
                'tail_fetched_at': datetime.utcfromtimestamp(newest).strftime(_META_TS_FMT)}
        _write_single(prefix, params, df, meta)
    except Exception:
        # Keep the history: put the directory back so the next call retries the
        # migration instead of paying a full cold fetch for 41k files' worth of data.
        try:
            os.rename(work, cache_dir)
        except OSError:
            pass
        raise
    shutil.rmtree(work, ignore_errors=True)       # only after the single file landed
    return (_normalise_index(df) if not df.empty else df), meta


_LEFTOVERS, _LEFTOVERS_LOCK = {}, threading.Lock()


def _migrating_leftovers(stale):
    """`<stale>.migrating.<pid>` dirs a killed migration left behind. The cache dir is listed
    once per process, not once per id: a glob per id made a warm 2,000-stock read O(n²) —
    16k directory entries scanned 4,000 times, five of the six minutes of a full-market tick."""
    parent = stale.parent
    with _LEFTOVERS_LOCK:
        found = _LEFTOVERS.get(parent)
        if found is None:
            found = {}
            try:
                for entry in os.scandir(parent):
                    if '.migrating.' in entry.name:
                        found.setdefault(entry.name.split('.migrating.')[0], []).append(Path(entry.path))
            except OSError:
                pass
            _LEFTOVERS[parent] = found
    return found.get(stale.name, [])


def _read_single(prefix, params):
    """→ (frame, meta) or (None, None) when nothing is cached. Migrates a
    monthly directory on first touch."""
    path = _single_path(prefix, params)
    if path.exists():
        meta = _read_single_meta(prefix, params)
        if meta is not None:
            try:
                df = _read_parquet(path)
            except Exception:
                df = None                 # unreadable: fall through, treat as uncached
            if df is not None:
                # A monthly dir (rename lost a race / an earlier cold write beat the
                # migration) or an orphan .migrating.* would otherwise sit forever.
                stale = _monthly_cache_dir(prefix, params)
                for d in [stale] + _migrating_leftovers(stale):
                    if d.is_dir():
                        shutil.rmtree(d, ignore_errors=True)
                return (_normalise_index(df) if not df.empty else df), meta
    cache_dir = _monthly_cache_dir(prefix, params)
    if cache_dir.is_dir():
        return _migrate_monthly_to_single(prefix, params)
    return None, None


def _has_single_cache(prefix, params):
    if _single_path(prefix, params).exists():
        return True
    cache_dir = _monthly_cache_dir(prefix, params)
    return cache_dir.is_dir() and any(cache_dir.glob('*.parquet'))


def _tail_needs_completion(meta, ym):
    """True if month `ym` (<= meta['to']) may be missing its tail: it was last
    fetched before it ended — the single-file twin of _written_before_month_end."""
    try:
        fetched = datetime.strptime(meta['tail_fetched_at'], _META_TS_FMT)
    except Exception:
        return True
    return fetched < _month_end_utc(ym)


def _seam_from(meta, current_ym):
    """First day still to re-read because the months after meta['settled'] have ended (or are
    ending) unsettled — None when no finished month in coverage is waiting. This, not the tail
    delta, is what picks up last month's days the api had not published at the rollover. A file
    from before `settled` has nothing waiting: see _OPEN_META for why old holes stay."""
    if 'settled' not in meta:
        return None
    first = max(f"{_next_month(meta['settled'])}-01", f"{meta['from']}-01")
    return first if first < min(f"{_next_month(meta['to'])}-01", f'{current_ym}-01') else None


def _settled_month(now, read_until):
    """The last month settled by a read at `now` that reached `read_until` (exclusive)."""
    settled = ((now - timedelta(days=_SETTLE_DAYS)).replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
    return min(settled, (datetime.strptime(read_until, '%Y-%m-%d') - timedelta(days=1)).strftime('%Y-%m'))


def _merge_frames(a, b):
    parts = [x for x in (a, b) if x is not None and not x.empty]
    if not parts:
        return pd.DataFrame()
    out = pd.concat([_normalise_index(x) for x in parts])
    return out[~out.index.duplicated(keep='last')].sort_index()


def _extend_cache_single(prefix, params, fetch_raw_fn, start, end):
    """One-file-per-id twin of _extend_cache_monthly. Fetch windows are month-
    aligned like the monthly layout's spans, so the batch prefetch in
    _fetch_batch_cached serves the same spans:
      - no cache:        fetch [from-01, upper)
      - earlier start:   fetch [req_from-01, from-01) and prepend
      - tail:            fetch [max(last cached bar, to-01), upper) when the
                         last covered month is the current one or was fetched
                         before it ended; or [next_month(to)-01, upper) when
                         the request reaches past a complete `to`
      - seam:            the window above reaches back to _seam_from while a
                         finished month is unsettled (the first week of a month)
    upper = tomorrow when the request touches the current month, else the first
    day after the requested end month. Returns rows in [start, end]."""
    now        = datetime.utcnow()
    end_str    = end or now.strftime('%Y-%m-%d')
    current_ym = now.strftime('%Y-%m')
    tomorrow   = (now + timedelta(days=1)).strftime('%Y-%m-%d')
    req_from, req_to = start[:7], end_str[:7]
    cap_to = min(req_to, current_ym)       # never claim coverage of a future month
    upper  = tomorrow if req_to >= current_ym else f'{_next_month(req_to)}-01'
    stamp  = now.strftime(_META_TS_FMT)

    # When the caller left `end` to us and the requested start is past even tomorrow,
    # the window simply has not happened yet (a forward settlement date, a scheduled
    # backfill span) and the honest answer is "no rows yet". The API cannot tell that
    # from a reversed range — it sees start > end and returns 400 — so decide it here
    # and skip the pointless call. "Tomorrow" is Taipei's, not the machine's: this is
    # a Taiwan dataset and the boxes run UTC. UTC being 8 h behind happens to make the
    # naive compare safe (tomorrow_utc >= Taipei today), but that is an accident of
    # sign holding up a silently-empty answer, so it is pinned instead. Two cases
    # deliberately still reach the API: an explicit `end` (a caller who wrote the
    # order backwards made a typo and should read the message) and a malformed
    # `start` (nothing to compare; the 400 names the expected format).
    if end is None:
        tpe_tomorrow = (datetime.now(_TPE) + timedelta(days=1)).strftime('%Y-%m-%d')
        if tpe_tomorrow < start:
            try:
                datetime.strptime(start, '%Y-%m-%d')
                return pd.DataFrame()
            except ValueError:
                pass

    df, meta = _read_single(prefix, params)
    changed = False
    if df is None:
        fetched = fetch_raw_fn(f'{req_from}-01', upper)
        df = _merge_frames(fetched, None)
        meta = {'from': req_from, 'to': cap_to, 'tail_fetched_at': stamp,
                'settled': _settled_month(now, upper)}
        # Merge rather than write: a concurrent migration may have landed a
        # wider file between our read and now (we'd be the rename-race loser).
        _merge_single(prefix, params, df, meta)
        df, meta2 = _read_single(prefix, params)
        if df is None:                    # vanishingly unlikely; keep the fetched frame
            df = _merge_frames(fetched, None)
        else:
            meta = meta2
        changed = False
    else:
        if req_from < meta['from']:
            early = fetch_raw_fn(f'{req_from}-01', f"{meta['from']}-01")
            df = _merge_frames(early, df)
            meta['from'] = req_from
            changed = True
        delta_start, seam = None, None
        if not _tail_fresh(meta, _fresh_since(), cap_to):   # else: fetched moments ago by the same tick
            seam = _seam_from(meta, current_ym)
            if seam and not df.empty:     # the month's closing days only, as in the monthly layout: a
                tail = df.index[df.index < _month_end_utc(seam[:7])]   # whole-month read rewrites what a live strategy recomputes from
                seam = max(seam, tail[-1].strftime('%Y-%m-%d')) if len(tail) else seam
            if meta['to'] >= current_ym or _tail_needs_completion(meta, meta['to']):
                floor = f"{meta['to']}-01"
                if not df.empty:
                    floor = max(floor, df.index[-1].strftime('%Y-%m-%d'))
                delta_start = floor
            elif req_to > meta['to']:
                delta_start = f"{_next_month(meta['to'])}-01"
        read_from = min(filter(None, (delta_start, seam)), default=None)
        if read_from is not None and read_from < upper:
            df = _merge_frames(df, fetch_raw_fn(read_from, upper))
            if delta_start is not None and delta_start < upper:
                meta['to'] = max(meta['to'], cap_to)
                meta['tail_fetched_at'] = stamp
            before_this_month = (now.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
            meta['settled'] = max(meta.get('settled', before_this_month), _settled_month(now, upper))
            changed = True
    if changed:
        _write_single(prefix, params, df, meta)
    if df.empty:
        return pd.DataFrame()
    start_ts = pd.Timestamp(start)
    end_ts   = pd.Timestamp(end_str) + pd.Timedelta(days=1)
    return df[(df.index >= start_ts) & (df.index < end_ts)]


def _merge_meta(old, new):
    """Coverage union ONLY when the two ranges overlap or touch — a gap between
    them was never fetched and must not be claimed (it would freeze a hole).
    Disjoint: keep the segment with the larger `to` (same rule as migration;
    the other segment's rows stay in the file as harmless extras and get
    overlaid by the next early fetch). tail_fetched_at follows the segment
    that owns `to`; when both end in the same month, the fresher stamp wins."""
    a, b = (old, new) if old['to'] <= new['to'] else (new, old)   # a ends first
    if _next_month(a['to']) >= b['from'] and _next_month(b['to']) >= a['from']:
        if a['to'] == b['to']:
            tail = max(a['tail_fetched_at'], b['tail_fetched_at'])
        else:
            tail = b['tail_fetched_at']
        out = {'from': min(a['from'], b['from']), 'to': b['to'], 'tail_fetched_at': tail}
        if 'settled' in a and 'settled' in b:   # absent = from before this rule: nothing is re-read
            # a read that ends inside the old coverage says nothing about the months after it
            out['settled'] = old['settled'] if new['to'] <= old['to'] else min(a['settled'], b['settled'])
        return out
    return dict(b)


def _merge_single(prefix, params, df, meta):
    """Write `df`+`meta` merged with whatever is already cached — never narrows
    or blanks an existing file. Used by the phase-2 batch save and by the cold
    path of _extend_cache_single (a concurrent migration may have landed a wider
    file in between)."""
    existing, old_meta = _read_single(prefix, params)
    if existing is None:
        _write_single(prefix, params, df if df is not None else pd.DataFrame(), meta)
        return
    if df is None or df.empty:
        return                            # never blank a cache that has something
    _write_single(prefix, params, _merge_frames(existing, df), _merge_meta(old_meta, meta))


def _save_single(prefix, params, df, start, end):
    """Phase-2 twin of _save_monthly + _mark_empty_months: a full-range batch
    fetch covered every month in [start, end] (empty ones included). Merges with
    whatever is already cached (an id can reach phase 2 after a phase-1 demotion
    in a rate-limit storm, and a wider older cache must survive that); an empty
    result only creates a file when none exists (same rule as _mark_empty_months).
    tail_fetched_at = min(now, end+1d): "freshness = how far the fetch reached",
    so a past mid-month `end` leaves that month marked incomplete and the next
    call completes it instead of freezing a hole."""
    now = datetime.utcnow()
    end_str = end or now.strftime('%Y-%m-%d')
    reached = min(now, datetime.strptime(end_str, '%Y-%m-%d') + timedelta(days=1))
    meta = {'from': start[:7], 'to': min(end_str[:7], now.strftime('%Y-%m')),
            'tail_fetched_at': reached.strftime(_META_TS_FMT),
            'settled': _settled_month(now, reached.strftime('%Y-%m-%d'))}
    _merge_single(prefix, params, df, meta)


# ── Kline ─────────────────────────────────────────────────────────────────────

def _sanity_check_ohlc(df, label):
    """Drop bars with impossible OHLC values (high<low, non-positive or NaN price).

    Corrupt upstream/exchange data would otherwise silently propagate into every
    indicator and signal computed on top of it — not a hypothetical, this is the
    failure mode a strategy author can't see just by eyeballing a chart.

    Called at READ time (on the assembled result, after the cache), never before
    writing the cache: the cache must keep the raw upstream bars, so a transient
    upstream glitch doesn't become a permanent hole in an immutable monthly
    parquet, and bars already cached before this check existed are covered too.

    Dropping leaves a gap in the bar series (shift/pct_change will span it) —
    same as an exchange outage. The dropped timestamps are printed so the gap
    is diagnosable; corrupt bars are strictly worse than a visible gap.

    A bar whose open or close lies outside its own high-low range is repaired,
    not dropped: the high is raised / the low lowered to hold them. Measured
    2026-10-01 over the existing caches: 0 such bars in ~7.4M crypto, ~3.6M
    Taiwan futures and ~25k Yahoo US bars; 76 in ~168k Blave 台股原始日K bars,
    all of them an Open off the range by a median 0.3–0.65 % (max 2.9 %) with
    the Close inside (6669 / 6770 before listing). Those prints did trade, so
    the range held them; dropping the bar would cut the close every indicator
    reads, keeping it as is would let an intrabar exit fire at a level the
    bar's own high never reached.
    """
    if df.empty or not all(c in df.columns for c in ('Open', 'High', 'Low', 'Close')):
        return df
    ohlc = df[['Open', 'High', 'Low', 'Close']]
    bad = (df['High'] < df['Low']) | (ohlc <= 0).any(axis=1) | ohlc.isna().any(axis=1)
    if bad.any():
        ts = ', '.join(str(t) for t in df.index[bad][:5])
        more = '' if int(bad.sum()) <= 5 else f' (+{int(bad.sum()) - 5} more)'
        print(f"  ⚠️  {label}: dropped {int(bad.sum())} bar(s) with invalid OHLC "
              f"(high<low, non-positive or NaN price) at: {ts}{more}")
        df = df[~bad]
    body_hi = df[['Open', 'Close']].max(axis=1)
    body_lo = df[['Open', 'Close']].min(axis=1)
    # 1e-9 relative: rescaled bars (Yahoo's adjclose next to high × adjclose/close) differ by
    # float rounding (≤ 2e-16 measured); the smallest real case measured was 1.4e-4
    fix = (df['High'] < body_hi * (1 - 1e-9)) | (df['Low'] > body_lo * (1 + 1e-9))
    if fix.any():
        ts = ', '.join(str(t) for t in df.index[fix][:5])
        more = '' if int(fix.sum()) <= 5 else f' (+{int(fix.sum()) - 5} more)'
        print(f"  ⚠️  {label}: widened the high/low of {int(fix.sum())} bar(s) whose open or "
              f"close lay outside it at: {ts}{more}")
        df = df.copy()
        df['High'] = df['High'].where(~fix, np.maximum(df['High'], body_hi))
        df['Low'] = df['Low'].where(~fix, np.minimum(df['Low'], body_lo))
    return df


_closed_bars_only = 0   # >0 while a strategy's fetch_data runs under closed_bars_only()


class closed_bars_only:
    """Scope in which the crypto kline fetchers drop the bar that has not closed yet.

    The runner and wait_for_bar wrap a strategy's fetch_data in it: every 24/7 crypto
    source hands the forming bar back — Blave /kline resamples closed 1m/5m base bars into
    the requested period without dropping the partial last bucket (at 10:32 the "10:00 1h
    bar" holds 32 minutes), Binance / BingX / OKX klines always include the open candle — and the
    live tick reads iloc[-1], so the signal would come from a half bar the backtest never
    sees. Outside the scope nothing changes: paper fills, reports and the drift-band sigma
    read the current price / trim the forming bar themselves.
    """
    def __enter__(self):
        global _closed_bars_only
        _closed_bars_only += 1
        return self

    def __exit__(self, *exc):
        global _closed_bars_only
        _closed_bars_only -= 1
        return False


def _drop_forming_bar(df, interval, now=None, force=False):
    """Rows with label + interval <= now (label = bar open time, crypto/UTC/continuous).
    No-op outside closed_bars_only() unless force; a weekly-or-longer or unparseable
    interval passes through untouched — its label convention is not open-time."""
    if not (force or _closed_bars_only):
        return df
    try:
        td = pd.Timedelta(interval)
    except (ValueError, TypeError):
        return df
    if df.empty or not isinstance(df.index, pd.DatetimeIndex) or td >= pd.Timedelta(days=7):
        return df
    now = pd.Timestamp.now(tz='UTC') if now is None else pd.Timestamp(now)
    if df.index.tz is None:
        now = (now.tz_convert('UTC') if now.tz is not None else now).tz_localize(None)
    elif now.tz is None:
        now = now.tz_localize('UTC')
    return df[df.index + td <= now]


def _is_sub_5min(interval):
    return pd.Timedelta(interval) < pd.Timedelta('5min')


def _fetch_kline_raw(symbol, interval, start, end, headers, max_retries=6):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    sub_5min = _is_sub_5min(interval)
    s = datetime.strptime(start, '%Y-%m-%d')
    e = datetime.utcnow() if not end else datetime.strptime(end, '%Y-%m-%d')
    chunks, cursor = [], s
    chunk_days = 30 if sub_5min else 365
    while cursor < e:
        chunk_end = min(cursor + timedelta(days=chunk_days), e)
        chunks.append((cursor.strftime('%Y-%m-%d'), chunk_end.strftime('%Y-%m-%d')))
        cursor = chunk_end

    def _fetch_one(cs, ce):
        # Sub-5min cold fetches hit Binance fapi server-side and can take minutes;
        # _retry_get also covers transient 429/5xx/timeouts a bare requests.get dropped.
        try:
            r = _retry_get(f'{BASE}/kline', headers=headers, max_retries=max_retries, params={
                'symbol': symbol, 'period': interval,
                'start_date': cs, 'end_date': ce,
            }, timeout=300 if sub_5min else 60)
        except requests.HTTPError as exc:
            resp = exc.response
            raise RuntimeError(
                f'/kline {symbol} {interval} HTTP {resp.status_code}: {resp.text[:200]}'
            ) from exc
        return r.json()

    rows = []
    progress = Progress(f'fetch {symbol} {interval}', len(chunks), 'chunks')  # cold deep history → ETA lines
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_fetch_one, cs, ce): (cs, ce) for cs, ce in chunks}
        for future in as_completed(futures):
            rows.extend(future.result())
            progress.tick()

    if not rows:
        return pd.DataFrame(columns=['Open', 'High', 'Low', 'Close', 'Volume'])
    df = pd.DataFrame(rows)
    df['time'] = pd.to_datetime(df['time'], unit='s', utc=True)
    df = df.set_index('time').sort_index()
    df = df[~df.index.duplicated(keep='first')]
    df = df.rename(columns={'open': 'Open', 'high': 'High', 'low': 'Low',
                            'close': 'Close', 'volume': 'Volume'})
    if 'Volume' not in df.columns:
        df['Volume'] = 0
    return df[['Open', 'High', 'Low', 'Close', 'Volume']].astype(float)


def normalize_symbol(symbol):
    """Any venue/ccxt symbol form → platform canonical dashless uppercase
    ('BTC/USDT', 'BTC-USDT', 'BTC_USDT', 'btcusdt', StockCoin's 'BTC-PERP-USDT'
    → 'BTCUSDT').

    THE single normalization recipe (the get_positions() symbol contract in
    references/lib.md quotes it) — a new venue whose symbol format introduces a
    separator not covered here must extend this function, not a local copy.
    Hyperliquid's k-prefixed coins are 1000 units (kPEPE → 1000PEPE, kPEPE-USDT →
    1000PEPEUSDT): only a lowercase k before an uppercase letter, so 'kasusdt' stays KASUSDT.
    """
    if len(symbol) > 1 and symbol[0] == 'k' and symbol[1].isupper():
        symbol = '1000' + symbol[1:]
    return symbol.replace('-PERP-', '-').replace('/', '').replace('-', '').replace('_', '').upper()


def fetch_kline(symbol, interval, start, end, headers, max_retries=6):
    """Fetch OHLCV kline data from Blave API with date chunking and local cache.

    All intervals reach back to the symbol's Binance um-futures listing date
    (sub-5min included — the API backfills old months from Binance's official
    archive). A window before listing returns empty, not an error. Sub-5min
    requests are chunked 30 days each server-side, so deep 1min backtests pull
    history month-by-month on first run. Cache namespace is kline3 — the old
    kline cache has Volume hard-zeroed and must not be mixed with real volume;
    kline2 holds a stray partial bar past end_date (an api-side chunk-boundary
    leak) baked into immutable past-month parquets, so it must not be mixed either.

    With BLAVE_KLINE_SOURCE=binance (the desktop build's BYO data) the bars come
    straight from Binance's public endpoint instead, `headers` unused. Same
    market (USDT-M perps), same columns, same kline3 cache. Not literally the
    same bars: measured 2026-09-19, 8 of 41,335 1h BTCUSDT bars come back from
    /kline as placeholders (O=H=L=C, Volume 0) where Binance has the real bar,
    so a cache dir fed by both sources is a mixed one.

    `max_retries` is _retry_get's (default 6, ~1 min of backoff on 429/5xx):
    a caller inside a latency budget passes fewer (the reconciler's σ lookup).
    """
    # Venue forms like 'BTC/USDT' → Binance 'BTCUSDT'; the API 400s on
    # separator forms and the separator would leak into the cache dir name.
    symbol = normalize_symbol(symbol)
    if _kline_source() == 'binance':
        fetch_raw = lambda s, e: _fetch_binance_kline_raw(symbol, interval, s, e)
    else:
        fetch_raw = lambda s, e: _fetch_kline_raw(symbol, interval, s, e, headers, max_retries)
    df = _extend_cache_monthly(
        'kline3', {'symbol': symbol, 'period': interval},
        fetch_raw, start, end,
    )
    return _drop_forming_bar(_sanity_check_ohlc(df, f'{symbol} {interval} kline'), interval)


def price_at(df, t, interval):
    """Close of the last bar already closed at time t — the price an event at t sees.

    Bars are labelled by their open time (crypto klines: UTC, 24/7), so the bar labelled t
    closes at t + interval and `close.asof(t)` / `.loc[t]` return a price from after the
    event. This returns the Close of the last row with label + interval <= t, or NaN when
    that bar is missing (no row closing in (t - interval, t]) — never an older price.

    df: a frame with a `Close` column (fetch_kline / fetch_kline_batch) or a close Series,
    sorted tz-naive UTC index. t: a timestamp; naive is read as UTC. interval: the bars'
    interval ('1h', '15min', '1d'). Not for series labelled by date (Taiwan daily bars).

    Taiwan intraday (fetch_twstock_ohlcv / fetch_twfutures_ohlcv under 1d): the index is
    naive UTC; pass a tz-aware t (Asia/Taipei) — a naive Taipei string is read as UTC and is
    off by 8h. Events outside the session return NaN. TAIFEX 1m bars are labelled by their
    close minute, so there the result is one minute older than needed, never later.
    """
    close = df['Close'] if isinstance(df, pd.DataFrame) else df
    if not close.index.is_monotonic_increasing:
        raise ValueError("price_at needs a sorted index (df.sort_index())")
    td = pd.Timedelta(interval)
    t = pd.Timestamp(t)
    if close.index.tz is None:
        t = t.tz_convert('UTC').tz_localize(None) if t.tz is not None else t
    elif t.tz is None:
        t = t.tz_localize('UTC')
    pos = close.index.searchsorted(t - td, side='right') - 1
    if pos < 0 or close.index[pos] + td <= t - td:
        return np.nan
    return float(close.iloc[pos])


def fetch_kline_batch(symbols, interval, start, end, headers):
    """Batch fetch OHLCV kline for many symbols via /kline/batch (chunk_size=20).
    Returns dict {symbol: DataFrame(Open, High, Low, Close, Volume)} — keys are
    the NORMALIZED canonical symbols (see normalize_symbol), not the caller's
    original strings: index the result with 'BTCUSDT' even if you passed 'BTC/USDT'.

    Uses the same monthly cache dir naming as fetch_kline ('kline3_{interval}_{symbol}')
    so single-symbol and batch calls share cache — a symbol already cached via
    fetch_kline is a warm hit here too, and vice versa. Warm ids are extended through
    the batch endpoint too (not one call per symbol) — see _fetch_batch_cached.

    Under BLAVE_KLINE_SOURCE=binance there is no batch endpoint to call, so this
    fans out to fetch_kline per symbol — otherwise a desktop Type C backtest
    would quietly keep pulling its prices from api.blave.org."""
    symbols = [normalize_symbol(s) for s in symbols]
    if _kline_source() == 'binance':
        return _binance_batch(list(dict.fromkeys(symbols)), interval, start, end, headers)
    def _parse(records):
        df = pd.DataFrame(records)
        df['time'] = pd.to_datetime(df['time'], unit='s', utc=True)
        df = df.set_index('time').sort_index()
        df = df[~df.index.duplicated(keep='first')]
        df = df.rename(columns={'open': 'Open', 'high': 'High', 'low': 'Low',
                                'close': 'Close', 'volume': 'Volume'})
        if 'Volume' not in df.columns:
            df['Volume'] = 0
        return df[['Open', 'High', 'Low', 'Close', 'Volume']].astype(float)

    def _clean(results):
        return {sid: _drop_forming_bar(_sanity_check_ohlc(df, f'{sid} {interval} kline'), interval)
                for sid, df in results.items()}
    try:
        results = _fetch_batch_cached(
            f'kline3_{interval}', f'{BASE}/kline/batch?period={interval}', 'symbols',
            lambda sid, s, e, hdrs: _fetch_kline_raw(sid, interval, s, e, hdrs),
            _parse, symbols, start, end, headers,
            chunk_size=20, start_param='start_date', end_param='end_date',
            date_chunk_days=30 if _is_sub_5min(interval) else 365,
        )
    except BatchIncomplete as e:
        e.partial = _clean(e.partial)   # a caller that degrades gets the same frames a full result would hold
        raise
    return _clean(results)


def _binance_batch(uniq, interval, start, end, headers):
    """fetch_kline per symbol, up to 4 side by side (the limiter and _BINANCE_INFLIGHT still pace
    the requests). Sub-5-minute intervals stay one at a time: a cold year of 1m bars is ~360 MB of
    raw rows per symbol, so four at once would quadruple a large backtest's peak memory. The first
    failure stops the rest (cancel what has not started) and is raised, as the sequential loop did."""
    from concurrent.futures import ThreadPoolExecutor, FIRST_EXCEPTION, wait
    workers = 1 if _is_sub_5min(interval) else min(4, max(1, len(uniq)))
    if workers == 1:
        return {sid: fetch_kline(sid, interval, start, end, headers) for sid in uniq}
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        futs = {sid: pool.submit(fetch_kline, sid, interval, start, end, headers) for sid in uniq}
        done, _ = wait(futs.values(), return_when=FIRST_EXCEPTION)
        for f in done:
            if f.exception() is not None:
                pool.shutdown(wait=True, cancel_futures=True)
                raise f.exception()
        return {sid: f.result() for sid, f in futs.items()}
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


# ── Exchange-native kline ─────────────────────────────────────────────────────
# Blave's own /kline serves Binance USDT-M perps only. A contract listed on the
# exchange the user actually trades — BingX's gold perp GOLD(XAU)-USDT, say — is
# simply not in it, and substituting a same-ish Binance symbol silently backtests
# a different instrument than the one the orders go to (that is a real incident,
# not a hypothetical). Fetch those straight from the exchange instead.

_BINGX_BASE = 'https://open-api.bingx.com'

# lib interval string → BingX interval. Blave's /kline periods spell minutes
# 'min'; BingX spells them 'm'.
_BINGX_INTERVALS = {
    '1min': '1m', '3min': '3m', '5min': '5m', '15min': '15m', '30min': '30m',
    '1h': '1h', '2h': '2h', '4h': '4h', '6h': '6h', '8h': '8h', '12h': '12h',
    '1d': '1d', '3d': '3d', '1w': '1w',
}

# Measured against the live endpoint: a response is capped at 1000 bars (not the
# documented limit=1440) and keeps the NEWEST end of the requested window, so
# paging walks backwards from endTime.
_BINGX_PAGE = 1000
_EPOCH = datetime(1970, 1, 1)


# BingX's "busy" codes (HTTP 200, the code in the body): 100410 rate limit, 100500 internal error —
# the same pair lib/order_bingx.py RETRYABLE_CODES retries. Waits before each retry of the page.
_BINGX_BUSY_CODES = (100410, 100500)
_BINGX_BUSY_WAITS = (2, 4, 8)


class BingXBusy(RuntimeError):
    """BingX kept answering 100410 (rate limit) / 100500 after every retry — not a bug in lib."""


def _fetch_bingx_kline_raw(symbol, interval, start, end):
    bx_interval = _BINGX_INTERVALS.get(interval)
    if bx_interval is None:
        raise ValueError(f"fetch_bingx_kline: unsupported interval {interval!r} "
                         f"(supported: {', '.join(_BINGX_INTERVALS)})")

    to_ms = lambda s: int((datetime.strptime(s, '%Y-%m-%d') - _EPOCH).total_seconds() * 1000)
    start_ms = to_ms(start)
    end_ms   = to_ms(end) if end else int((datetime.utcnow() - _EPOCH).total_seconds() * 1000)

    rows, cursor_ms, prev_oldest = [], end_ms, None
    while cursor_ms > start_ms:
        for wait in (*_BINGX_BUSY_WAITS, None):
            r = _retry_get(f'{_BINGX_BASE}/openApi/swap/v3/quote/klines', params={
                'symbol': symbol, 'interval': bx_interval,
                'startTime': start_ms, 'endTime': cursor_ms, 'limit': _BINGX_PAGE,
            }, timeout=30)
            body = r.json()
            if body.get('code') not in _BINGX_BUSY_CODES or wait is None:
                break
            print(f"  BingX kline code={body.get('code')} — retrying the page in {wait}s")
            time.sleep(wait)
        if body.get('code') in _BINGX_BUSY_CODES:
            raise BingXBusy(f"BingX kline {symbol} {bx_interval}: still code={body.get('code')} "
                            f"({body.get('msg')}) after {len(_BINGX_BUSY_WAITS)} retries — BingX is "
                            f"throttling; run it again in a minute")
        # BingX signals errors in the body with HTTP 200, so raise_for_status
        # inside _retry_get sees nothing. Fail loud rather than return a short
        # series that looks like "the contract just has no history there".
        if body.get('code') != 0:
            raise RuntimeError(f"BingX kline {symbol} {bx_interval}: "
                               f"code={body.get('code')} {body.get('msg')}")
        page = body.get('data') or []
        if not page:
            break
        rows.extend(page)
        oldest = min(int(bar['time']) for bar in page)
        if prev_oldest is not None and oldest >= prev_oldest:
            break            # no progress — stop instead of spinning forever
        prev_oldest = oldest
        cursor_ms = oldest - 1

    cols = ['Open', 'High', 'Low', 'Close', 'Volume']
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    df['time'] = pd.to_datetime(df['time'].astype('int64'), unit='ms', utc=True)
    df = df.set_index('time').sort_index()
    df = df[~df.index.duplicated(keep='first')]
    df = df.rename(columns={'open': 'Open', 'high': 'High', 'low': 'Low',
                            'close': 'Close', 'volume': 'Volume'})
    return df[cols].astype(float)


def fetch_bingx_kline(symbol, interval, start, end):
    """OHLCV for a BingX perpetual, straight from BingX's public API — no key needed.

    `symbol` is the BingX API symbol (always with a dash), NOT the dashless SYMBOL the
    strategy orders with and NOT the display name shown on the chart: BTCUSDT is
    `BTC-USDT`, GOLD(XAU)-USDT is `NCCOGOLD2USD-USDT`. Look a stock or commodity up in
    `GET /openApi/swap/v3/quote/contracts` (the `symbol` / `displayName` pair).
    Whatever you pass here must be the contract the orders go to.
    """
    if '-' not in str(symbol):
        raise ValueError(
            f"fetch_bingx_kline: got {symbol!r}, but BingX API symbols carry a dash — a coin is "
            f"BTCUSDT → 'BTC-USDT'. A stock or commodity is not just a dash added (NVDAUSDT is not "
            f"'NVDA-USDT'): read its `symbol` from GET https://open-api.bingx.com/openApi/swap/v3/quote/"
            f"contracts (match `displayName`; references/lib.md › fetch_bingx_kline). Keep the "
            f"strategy's SYMBOL dashless; pass the dashed name here only")
    df = _extend_cache_monthly(
        'bingx_kline', {'symbol': symbol, 'period': interval},
        lambda s, e: _fetch_bingx_kline_raw(symbol, interval, s, e),
        start, end,
    )
    return _drop_forming_bar(_sanity_check_ohlc(df, f'{symbol} {interval} bingx_kline'), interval)


_BITUNIX_KLINE = 'https://fapi.bitunix.com/api/v1/futures/market/kline'

# Bitunix spells minutes 'm' and has no 3-minute bar.
_BITUNIX_INTERVALS = {
    '1min': '1m', '5min': '5m', '15min': '15m', '30min': '30m',
    '1h': '1h', '2h': '2h', '4h': '4h', '6h': '6h', '8h': '8h', '12h': '12h',
    '1d': '1d', '3d': '3d', '1w': '1w',
}

# Docs (changelog 2026-10-27): at most 200 bars a page, paged back from endTime with limit (no
# startTime), the bar opening AT endTime excluded, closed bars only; 10 requests/s per IP.
# Until that date the history query could skip bars in the middle of a range, so every series
# is checked for holes and a hole is asked for once more before anything is returned.
_BITUNIX_PAGE = 200
_BITUNIX_LIMITER = _RateLimiter(5, 1)


def _bitunix_page(symbol, bx_interval, end_ms, limit):
    _BITUNIX_LIMITER.acquire()
    body = _retry_get(_BITUNIX_KLINE, params={
        'symbol': symbol, 'interval': bx_interval, 'endTime': end_ms, 'limit': limit,
    }, timeout=30).json()
    # errors are HTTP 200 with a non-zero code: a short series must never pass for "no history"
    if str(body.get('code')) != '0':
        raise RuntimeError(f"Bitunix kline {symbol} {bx_interval}: code={body.get('code')} {body.get('msg')}")
    return [r for r in body.get('data') or [] if isinstance(r, dict) and r.get('time') is not None]


def _kline_holes(times_ms, step_ms):
    """(after_ms, before_ms) for every pair of neighbouring bars further apart than one step."""
    return [(a, b) for a, b in zip(times_ms, times_ms[1:]) if b - a > step_ms]


def _bitunix_hole_text(symbol, interval, times_ms, step_ms):
    """None when the bars run without a hole, else the message naming the first one."""
    holes = _kline_holes(times_ms, step_ms)
    if not holes:
        return None
    first = pd.Timestamp(holes[0][0], unit='ms', tz='UTC')
    missing = sum((b - a) // step_ms - 1 for a, b in holes)
    return (f"Bitunix kline {symbol} {interval}: {missing} bar(s) missing in {len(holes)} hole(s), "
            f"first after {first:%Y-%m-%d %H:%M} UTC (asked for again, still missing)")


def _fetch_bitunix_kline_raw(symbol, interval, start, end, allow_gaps=False):
    bx_interval = _BITUNIX_INTERVALS.get(interval)
    if bx_interval is None:
        raise ValueError(f"fetch_bitunix_kline: unsupported interval {interval!r} "
                         f"(supported: {', '.join(_BITUNIX_INTERVALS)})")
    step_ms = int(pd.Timedelta(interval).total_seconds() * 1000)
    to_ms = lambda s: int((datetime.strptime(s, '%Y-%m-%d') - _EPOCH).total_seconds() * 1000)
    start_ms = to_ms(start)
    end_ms = to_ms(end) if end else int(
        (datetime.now(timezone.utc).replace(tzinfo=None) - _EPOCH).total_seconds() * 1000)

    bars, cursor_ms = {}, end_ms
    while cursor_ms > start_ms:
        page = _bitunix_page(symbol, bx_interval, cursor_ms, _BITUNIX_PAGE)
        if not page:
            break
        for r in page:
            bars[int(r['time'])] = r
        oldest = min(int(r['time']) for r in page)
        if oldest >= cursor_ms:
            break            # no progress — stop instead of spinning forever
        cursor_ms = oldest
    times = sorted(t for t in bars if start_ms <= t < end_ms)
    for after, before in _kline_holes(times, step_ms):
        missing = (before - after) // step_ms - 1
        for r in _bitunix_page(symbol, bx_interval, before, min(_BITUNIX_PAGE, missing + 1)):
            bars.setdefault(int(r['time']), r)

    cols = ['Open', 'High', 'Low', 'Close', 'Volume']
    rows = [bars[t] for t in sorted(bars) if start_ms <= t < end_ms]
    # raised HERE, before the monthly cache writes anything: a hole kept in an immutable past
    # month would raise forever, even after Bitunix fills it in
    hole = _bitunix_hole_text(symbol, interval, [int(r['time']) for r in rows], step_ms)
    if hole and not allow_gaps:
        raise RuntimeError(hole + " — pass allow_gaps=True to use the series with its holes")
    if hole:
        logging.warning(hole)
    if not rows:
        return pd.DataFrame(columns=cols)
    # baseVol is the coin volume (docs: "Volume in base coin")
    df = pd.DataFrame([[r['time'], r['open'], r['high'], r['low'], r['close'], r.get('baseVol', 0)]
                       for r in rows], columns=['time'] + cols)
    df['time'] = pd.to_datetime(df['time'].astype('int64'), unit='ms', utc=True)
    df = df.set_index('time').sort_index()
    df = df[~df.index.duplicated(keep='first')]
    return df[cols].astype(float)


def fetch_bitunix_kline(symbol, interval, start, end, allow_gaps=False):
    """OHLCV for a Bitunix USDT perpetual, straight from Bitunix's public API — no key needed.

    `symbol` is the strategy's dashless SYMBOL ('BTCUSDT') — Bitunix names its contracts the
    same way. Volume is in coins. No '3min'. Bars missing in the middle of the series (Bitunix's
    history query skipped some until 2026-10-27; a maintenance window is a real hole) are asked
    for once more; still missing → RuntimeError naming the first hole, unless allow_gaps=True
    (then the holes are logged and left as they are — say so wherever the result is reported).
    A series with a hole is never cached: allow_gaps=True reads Bitunix straight, every call.
    """
    if allow_gaps:
        df = _fetch_bitunix_kline_raw(symbol, interval, start, end, allow_gaps=True)
    else:
        df = _extend_cache_monthly(
            'bitunix_kline', {'symbol': symbol, 'period': interval},
            lambda s, e: _fetch_bitunix_kline_raw(symbol, interval, s, e),
            start, end,
        )
    return _drop_forming_bar(_sanity_check_ohlc(df, f'{symbol} {interval} bitunix_kline'), interval)


_OKX_CANDLES = 'https://www.okx.com/api/v5/market/history-candles'

# OKX's plain 6H/12H/1D/1W bars open at UTC+8; the `utc` spellings open at UTC like every
# other crypto fetcher here. OKX has no 8-hour bar, and its 3Dutc bars start on different days
# than Binance's 3d (measured 2026-11-14), so 3d is left out rather than silently differ.
_OKX_INTERVALS = {
    '1min': '1m', '3min': '3m', '5min': '5m', '15min': '15m', '30min': '30m',
    '1h': '1H', '2h': '2H', '4h': '4H', '6h': '6Hutc', '12h': '12Hutc',
    '1d': '1Dutc', '1w': '1Wutc',
}

# Docs: limit max 300, newest first, `after` = strictly older than that ts, no start parameter;
# 20 requests / 2 s per IP. Half that per process, leaving room for other processes on the IP.
_OKX_PAGE = 300
_OKX_LIMITER = _RateLimiter(10, 2)


def _okx_inst(symbol, market='swap'):
    """The instId lib/order_okx orders `symbol` under (lib/okx_inst — one mapping for both)."""
    from lib import okx_inst
    if market not in ('swap', 'spot'):
        raise ValueError(f"fetch_okx_kline: market must be 'swap' or 'spot', not {market!r}")
    try:
        return (okx_inst.spot_inst if market == 'spot' else okx_inst.swap_inst)(symbol)
    except ValueError:
        raise ValueError(f"fetch_okx_kline: pass the strategy's dashless SYMBOL ('XAUUSDT', "
                         f"'BTCUSDT'), not {symbol!r}") from None


def _fetch_okx_kline_raw(inst, interval, start, end, spot=False):
    bar = _OKX_INTERVALS.get(interval)
    if bar is None:
        raise ValueError(f"fetch_okx_kline: unsupported interval {interval!r} "
                         f"(supported: {', '.join(_OKX_INTERVALS)})")

    to_ms = lambda s: int((datetime.strptime(s, '%Y-%m-%d') - _EPOCH).total_seconds() * 1000)
    start_ms = to_ms(start)
    end_ms   = to_ms(end) if end else int(
        (datetime.now(timezone.utc).replace(tzinfo=None) - _EPOCH).total_seconds() * 1000)

    rows, cursor_ms = [], end_ms
    while cursor_ms > start_ms:
        _OKX_LIMITER.acquire()
        body = _retry_get(_OKX_CANDLES, params={
            'instId': inst, 'bar': bar, 'after': cursor_ms, 'limit': _OKX_PAGE,
        }, timeout=30).json()
        # Errors come back as HTTP 200 with a non-"0" string code (51001 = no such instId).
        if body.get('code') != '0':
            raise RuntimeError(f"OKX kline {inst} {bar}: code={body.get('code')} {body.get('msg')}")
        page = body.get('data') or []
        if not page:
            break
        rows.extend(page)
        oldest = min(int(r[0]) for r in page)
        if oldest >= cursor_ms:
            break            # no progress — stop instead of spinning forever
        cursor_ms = oldest

    cols = ['Open', 'High', 'Low', 'Close', 'Volume']
    # confirm "0" is the forming bar: dropped here too, not only by _drop_forming_bar's clock
    rows = [r for r in rows if int(r[0]) >= start_ms and not (len(r) > 8 and r[8] == '0')]
    if not rows:
        return pd.DataFrame(columns=cols)
    # Base-asset volume, as Binance's: on a swap `vol` counts contracts and `volCcy` coins;
    # on spot `vol` is already the coin and `volCcy` the quote.
    vol_at = 5 if spot else 6
    df = pd.DataFrame([[r[0], r[1], r[2], r[3], r[4], r[vol_at]] for r in rows], columns=['time'] + cols)
    df['time'] = pd.to_datetime(df['time'].astype('int64'), unit='ms', utc=True)
    df = df.set_index('time').sort_index()
    df = df[~df.index.duplicated(keep='first')]
    return df[cols].astype(float)


def fetch_okx_kline(symbol, interval, start, end, market='swap'):
    """OHLCV for an OKX contract, straight from OKX's public API — no key needed.

    `symbol` is the strategy's dashless SYMBOL ('XAUUSDT'); it resolves to the instId the
    orders go to ('XAU-USDT-SWAP') through the mapping lib/order_okx uses. market='spot'
    reads the spot pair instead (a MARKET = 'spot' strategy). An instId typed by hand
    ('XAU-USDT-SWAP') raises. Volume is in coins (base asset), not contracts. No '3d' / '8h'.
    """
    inst = _okx_inst(symbol, market)
    df = _extend_cache_monthly(
        'okx_kline', {'symbol': inst, 'period': interval},
        lambda s, e: _fetch_okx_kline_raw(inst, interval, s, e, spot=market == 'spot'),
        start, end,
    )
    return _drop_forming_bar(_sanity_check_ohlc(df, f'{inst} {interval} okx_kline'), interval)


_HL_INFO = 'https://api.hyperliquid.xyz/info'

# Hyperliquid's 3d bars start on other days than Binance's and its 1w bars open on Thursday
# (measured 2026-12-12), and it has no 6h: left out rather than silently differ.
_HL_INTERVALS = {
    '1min': '1m', '3min': '3m', '5min': '5m', '15min': '15m', '30min': '30m',
    '1h': '1h', '2h': '2h', '4h': '4h', '8h': '8h', '12h': '12h', '1d': '1d',
}

# Docs: only the most recent 5000 candles of an interval exist; a time-range reply holds at most
# 500 elements (one reply held all 5000, measured 2026-12-12), paged on from the last timestamp.
# Weight per IP is 1200 / minute, shared with every order the machine sends; candleSnapshot is
# 20 plus more per 60 candles returned, budgeted here as 1 per 60 — and only half the minute, for
# every process on the machine together: orders and closes never look at this budget, the other half
# is theirs. Backtests stop at 310 (three pages of 5,000 bars, 103 each), ticks counted, so 290 is left for ticks. A tick
# weighs 40 (1h) to 64 (1min, late in the UTC day): `meta` 20 and the bars since midnight, once — the strategy's own
# process reads what wait_for_bar's check just cached, `meta` and the bars again only when the new bar has no trade yet.
# All at the same minute without waiting: seven 1h strategies while backtests use their 310, fifteen without them
# (1min: four and nine). A retried request (429) is counted again.
_HL_KEEP = 5000
_HL_LIMITER = _MachineBudget(Path(__file__).parent.parent / 'state' / 'hyperliquid_kline_weight.json', 600, 310, 60, (
    "Hyperliquid 查詢上限用滿，過幾分鐘再試 (Hyperliquid's request limit per minute: the live strategies on this machine "
    "and other backtests used it for 10 minutes. This fetch stopped; try again in a few minutes.)"))
_hl_universe = {}
_hl_noted = set()


def _hl_coin(symbol):
    """The strategy's dashless SYMBOL → Hyperliquid main-dex coin: 'BTCUSDT' → 'BTC',
    '1000PEPEUSDT' → 'kPEPE' (k = 1000 units, only when that k coin is listed). An unknown name
    is refused here: candleSnapshot answers an unknown coin with HTTP 500, not an error body."""
    sym = normalize_symbol(symbol)
    if not sym.endswith('USDT') or len(sym) <= 4:
        raise ValueError(f"fetch_hyperliquid_kline: pass the strategy's dashless SYMBOL ('BTCUSDT', "
                         f"'1000PEPEUSDT'), not {symbol!r}")
    if not _hl_universe:
        body = _retry_get(_HL_INFO, _method='post', json={'type': 'meta'}, timeout=30,
                          _before_try=lambda: _HL_LIMITER.acquire(20)).json()
        _hl_universe.update({u['name']: bool(u.get('isDelisted')) for u in body['universe']})
    base = sym[:-4]
    coin = 'k' + base[4:] if base.startswith('1000') else base
    if coin not in _hl_universe:
        hint = (f"; Hyperliquid lists k{base} = 1000 {base} per unit, a different contract "
                f"(its Binance-style name is 1000{base}USDT)") if 'k' + base in _hl_universe else ''
        raise ValueError(f"fetch_hyperliquid_kline: {sym} is not listed on Hyperliquid's main perp dex{hint}")
    if _hl_universe[coin]:
        raise ValueError(f"fetch_hyperliquid_kline: {coin} is delisted on Hyperliquid — no bars")
    return coin


def _fetch_hyperliquid_kline_raw(coin, interval, start, end):
    hl_interval = _HL_INTERVALS.get(interval)
    if hl_interval is None:
        raise ValueError(f"fetch_hyperliquid_kline: unsupported interval {interval!r} "
                         f"(supported: {', '.join(_HL_INTERVALS)})")
    step_ms = int(pd.Timedelta(interval).total_seconds() * 1000)
    to_ms = lambda s: int((datetime.strptime(s, '%Y-%m-%d') - _EPOCH).total_seconds() * 1000)
    start_ms = to_ms(start)
    # the cache asks to tomorrow: asked for as is, every fetch would end with a request for bars still to come
    end_ms = int((datetime.now(timezone.utc).replace(tzinfo=None) - _EPOCH).total_seconds() * 1000)
    if end:
        end_ms = min(end_ms, to_ms(end))

    bars, cursor_ms = {}, start_ms
    # after the first reply, only for a bar that has closed: the forming one alone is not worth a request
    while cursor_ms + (step_ms if bars else 1) <= end_ms:
        weight = 20 + min(_HL_KEEP, (end_ms - cursor_ms) // step_ms + 1) // 60
        page = _retry_get(_HL_INFO, _method='post', json={'type': 'candleSnapshot', 'req': {
            'coin': coin, 'interval': hl_interval, 'startTime': cursor_ms, 'endTime': end_ms - 1,
        }}, timeout=30, _before_try=lambda: _HL_LIMITER.acquire(weight)).json()
        if not isinstance(page, list):
            raise RuntimeError(f"Hyperliquid kline {coin} {hl_interval}: unexpected reply {str(page)[:200]}")
        if not page:
            break
        for r in page:
            bars[int(r['t'])] = r
        newest = max(int(r['t']) for r in page)
        if newest + step_ms <= cursor_ms:
            break            # no progress — stop instead of spinning forever
        cursor_ms = newest + step_ms

    cols = ['Open', 'High', 'Low', 'Close', 'Volume']
    # the reply starts at the bar holding startTime, which can open before start
    rows = [bars[t] for t in sorted(bars) if start_ms <= t < end_ms]
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame([[r['t'], r['o'], r['h'], r['l'], r['c'], r['v']] for r in rows],
                      columns=['time'] + cols)
    df['time'] = pd.to_datetime(df['time'].astype('int64'), unit='ms', utc=True)
    return df.set_index('time').sort_index()[cols].astype(float)


def fetch_hyperliquid_kline(symbol, interval, start, end):
    """OHLCV for a Hyperliquid main-dex perpetual, straight from Hyperliquid's public API — no key.

    `symbol` is the strategy's dashless SYMBOL ('BTCUSDT'); '1000PEPEUSDT' reads Hyperliquid's
    kPEPE. A name Hyperliquid does not list, or a delisted one, raises. Volume is in the coin's
    units (kPEPE: thousands of PEPE, as Binance's 1000PEPEUSDT).
    Hyperliquid keeps only the latest 5,000 bars of each interval (1h ≈ 208 days, 1d ≈ 13.7
    years, 1min ≈ 3.5 days): a start before that window returns a shorter series, and a series
    with a hole (e.g. a 1min cache left alone longer than 3.5 days) keeps it; both are logged once
    per process — say so wherever the result is reported. No '6h' / '3d' / '1w'.
    """
    coin = sym = normalize_symbol(symbol)
    now, df, params = pd.Timestamp.now(tz='UTC'), None, {'symbol': sym, 'period': interval}
    cached = lambda **k: _extend_cache_monthly(
        'hyperliquid_kline', params,
        lambda s, e: _fetch_hyperliquid_kline_raw(_hl_coin(symbol), interval, s, e),
        start, end, **k,
    )
    # A live tick fetches twice, wait_for_bar's check and then the strategy's own process, and strategies share symbols:
    # the cached bars do when the one forming now is among them. Every bar before it then came in a reply sent after that
    # bar closed (a fetch re-reads the whole day of the last cached bar), and the forming one is dropped below.
    if _closed_bars_only and not end and _monthly_cache_dir('hyperliquid_kline', params).exists():
        df = cached(present_fresh_after=datetime.min)
        if df.empty or df.index[-1] < now.tz_localize(None).floor(interval):
            df = None   # just closed, or nobody has traded since: ask
    if df is None:
        coin, now = _hl_coin(symbol), None
        df = cached()
    if (sym, interval, _ymd(start)) not in _hl_noted:
        _hl_noted.add((sym, interval, _ymd(start)))
        idx = pd.DatetimeIndex(df.index)
        idx = idx.tz_convert('UTC').tz_localize(None) if idx.tz is not None else idx
        step = pd.Timedelta(interval)
        if not len(idx) or idx[0] > pd.Timestamp(_ymd(start)) + step:
            logging.warning(f"Hyperliquid {coin} {interval}: asked from {_ymd(start)}, bars start "
                            f"{f'{idx[0]:%Y-%m-%d %H:%M} UTC' if len(idx) else 'nowhere'} — Hyperliquid "
                            f"serves only its latest {_HL_KEEP:,} bars (or the coin listed later)")
        holes = _kline_holes([t.value // 10**6 for t in idx], step.value // 10**6)
        if holes:
            logging.warning(f"Hyperliquid {coin} {interval}: {len(holes)} hole(s) in the series, first after "
                            f"{pd.Timestamp(holes[0][0], unit='ms'):%Y-%m-%d %H:%M} UTC")
    return _drop_forming_bar(_sanity_check_ohlc(df, f'{coin} {interval} hyperliquid_kline'), interval, now)


# ── BYO kline source: Binance fapi, no key ────────────────────────────────────
# The desktop build is free software running on the user's own machine, so its
# market data is BYO: with BLAVE_KLINE_SOURCE=binance, fetch_kline pages the
# public Binance endpoint directly instead of api.blave.org. Off unless that
# variable is set, so the fleet never reaches this code.

# USDT-M perpetuals, deliberately — that is the market /kline serves and the
# collector stores. Pointing this at spot (api.binance.com/api/v3/klines) would
# make the same strategy backtest differently on the desktop than in the cloud,
# because basis and funding live in the perp price and not in the spot price.
_BINANCE_KLINES = 'https://fapi.binance.com/fapi/v1/klines'
_BINANCE_PAGE   = 1000          # server cap per response, not a preference

# fapi's own exchangeInfo reports 2400 request-weight per minute and a 1000-bar
# kline page costs 5 (measured off the x-mbx-used-weight-1m header, not the
# docs). 400 pages/min = 2000 weight, leaving headroom for whatever else the box
# is doing; the 429 handling below is the backstop, not the throttle.
_BINANCE_LIMITER = _RateLimiter(400, 60)
# At most 10 Binance requests in flight per process — one symbol's page pool was already 10;
# fetch_kline_batch running symbols side by side must not multiply it (IP-level 429s).
_BINANCE_INFLIGHT = threading.BoundedSemaphore(10)

# Binance and BingX spell intervals identically, so the lib's own '1min' family
# maps onto both. Binance spellings map to themselves: lib/paper_data calls
# fetch_kline with '1m'.
_BINANCE_INTERVALS = {**_BINGX_INTERVALS, **{v: v for v in _BINGX_INTERVALS.values()}}


class BinanceUnavailable(requests.HTTPError):
    """Binance answered 451: it refuses requests from where this network is. Not a bug and not
    transient — no retry, no other host or key gets past it."""


class BinanceSymbolNotFound(requests.HTTPError, LookupError):
    """Binance has no such symbol (400, body code -1121 "Invalid symbol."). Still an HTTPError
    with the body in its text: lib/paper_data._binance_last matches '"code":-1121' on it."""


_BINANCE_451_MSG = ("Binance refuses requests from where this network is (HTTP 451, restricted location). "
                    "Retrying will not help; do not try another Binance host or API key. Tell the user "
                    "Binance market data cannot be reached from this network.")


def _binance_get(url, params, max_retries=6, timeout=30, max_wait=None):
    """GET a public Binance endpoint, honouring Retry-After on 429/418.

    Deliberately not _retry_get: that one is the fleet's path to our own API and
    its fixed 2/4/8… backoff is tuned for it. Binance answers a rate-limit with
    the exact number of seconds to wait and escalates an ignored 429 into a 418
    IP ban, so guessing the wait here is the wrong move.
    """
    for attempt in range(max_retries):
        _BINANCE_LIMITER.acquire()
        try:
            with _BINANCE_INFLIGHT:
                r = requests.get(url, params=params, timeout=timeout)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt == max_retries - 1:
                raise
            wait = 2 ** (attempt + 1)
            print(f'  {type(e).__name__} transient — retrying in {wait}s (binance klines)')
            time.sleep(wait)
            continue
        if r.status_code in (429, 418) or r.status_code >= 500:
            if attempt == max_retries - 1:
                break
            try:
                wait = int(r.headers.get('Retry-After', ''))
            except ValueError:
                wait = 2 ** (attempt + 1)
            print(f'  {r.status_code} from Binance — retrying in {wait}s')
            if max_wait is not None and wait > max_wait:
                break   # a caller that cannot wait (a report brick) gives up instead
            time.sleep(min(wait, 300 if max_wait is None else max_wait))
            continue
        if r.status_code == 451:
            raise BinanceUnavailable(_BINANCE_451_MSG, response=r)
        try:
            r.raise_for_status()
        except requests.HTTPError as exc:
            # Binance puts the reason in the body ({"code":-1121,"msg":"Invalid
            # symbol."}); raise_for_status() alone would say only "400". The code also
            # goes outside the braces: an error report scrubs {…} bodies.
            try:
                code = r.json().get('code')
            except (ValueError, AttributeError):
                code = None
            if code == -1121:
                raise BinanceSymbolNotFound(
                    f"Binance has no symbol {params.get('symbol') or params.get('symbols') or ''} "
                    f"(binance code=-1121) — check the ticker; it may be delisted or not a USDT-M perp. "
                    f"{r.text[:200]}", response=r) from exc
            where = f' binance code={code}' if code is not None else ''
            raise requests.HTTPError(f'{exc}{where} — {r.text[:200]}', response=r) from exc
        return r
    r.raise_for_status()
    return r


def _binance_klines_to_df(rows):
    """Binance's array-of-arrays → the five-column frame every lib consumer eats.

    Index 0 is the bar's open time in ms, 1-4 OHLC, 5 the base-asset volume;
    everything after (close time, quote volume, taker splits) is dropped.
    """
    cols = ['Open', 'High', 'Low', 'Close', 'Volume']
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame([row[:6] for row in rows], columns=['time'] + cols)
    df['time'] = pd.to_datetime(df['time'].astype('int64'), unit='ms', utc=True)
    df = df.set_index('time').sort_index()
    df = df[~df.index.duplicated(keep='first')]
    return df[cols].astype(float)


def _fetch_binance_kline_raw(symbol, interval, start, end):
    """_fetch_kline_raw's twin against Binance. Same 30/365-day chunking, so the
    monthly cache sees the same spans either way; inside a chunk we page forward
    on startTime because one response is capped at 1000 bars — a 30-day 1min
    chunk is 43,200 of them.
    """
    bn_interval = _BINANCE_INTERVALS.get(interval)
    if bn_interval is None:
        raise ValueError(f"fetch_kline (binance source): unsupported interval {interval!r} "
                         f"(supported: {', '.join(sorted(_BINANCE_INTERVALS))})")
    s = datetime.strptime(start, '%Y-%m-%d')
    e = datetime.utcnow() if not end else datetime.strptime(end, '%Y-%m-%d')
    chunks, cursor = [], s
    chunk_days = 30 if _is_sub_5min(interval) else 365
    while cursor < e:
        chunk_end = min(cursor + timedelta(days=chunk_days), e)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end

    to_ms = lambda d: int((d - _EPOCH).total_seconds() * 1000)

    def _fetch_one(cs, ce):
        rows, cursor_ms, end_ms = [], to_ms(cs), to_ms(ce)
        while cursor_ms <= end_ms:
            page = _binance_get(_BINANCE_KLINES, {
                'symbol': symbol, 'interval': bn_interval,
                'startTime': cursor_ms, 'endTime': end_ms, 'limit': _BINANCE_PAGE,
            }).json()
            if not page:
                break
            rows.extend(page)
            nxt = int(page[-1][0]) + 1
            if nxt <= cursor_ms:
                break                      # no progress — stop instead of spinning forever
            cursor_ms = nxt
            if len(page) < _BINANCE_PAGE:
                break                      # short page = this window is exhausted
        return rows

    rows = []
    progress = Progress(f'fetch {symbol} {interval} (binance)', len(chunks), 'chunks')
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(_fetch_one, cs, ce) for cs, ce in chunks]
        for future in as_completed(futures):
            rows.extend(future.result())
            progress.tick()
    return _binance_klines_to_df(rows)


# ── Alpha data ────────────────────────────────────────────────────────────────

def _fetch_alpha_raw(endpoint, params, headers, start, end, cols=('alpha',), chunk_days=365):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    s = datetime.strptime(start, '%Y-%m-%d')
    e = datetime.utcnow() if not end else datetime.strptime(end, '%Y-%m-%d')
    chunks, cursor = [], s
    while cursor < e:
        # chunk_days=None: the endpoint has no window cap, the whole span is one request
        chunk_end = min(cursor + timedelta(days=chunk_days), e) if chunk_days else e
        chunks.append((cursor.strftime('%Y-%m-%d'), chunk_end.strftime('%Y-%m-%d')))
        cursor = chunk_end

    def _fetch_one(cs, ce):
        # 3 not the default 6: worst case ~3 min instead of ~8, which would swallow a 1m/5m strategy's cycle
        r = _retry_get(f'{BASE}/{endpoint}', max_retries=3, headers=headers, params={
            **params, 'start_date': cs, 'end_date': ce,
        }, timeout=60)
        data = r.json().get('data', {})
        return data.get('timestamp', []), [data.get(c, []) for c in cols]

    ts_list, col_lists = [], [[] for _ in cols]
    progress = Progress(f'fetch {endpoint}', len(chunks), 'chunks')
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_fetch_one, cs, ce): (cs, ce) for cs, ce in chunks}
        for future in as_completed(futures):
            ts, values = future.result()
            ts_list.extend(ts)
            for acc, v in zip(col_lists, values):
                acc.extend(v)
            progress.tick()

    df = pd.DataFrame({
        'time':  pd.to_datetime(ts_list, unit='s', utc=True),
        **{c: pd.to_numeric(v, errors='coerce') for c, v in zip(cols, col_lists)},
    }).set_index('time').sort_index()
    return df[~df.index.duplicated(keep='first')]


def _fetch_alpha(endpoint, params, headers, start, end, cols=('alpha',), chunk_days=365, cache_name=None):
    slug = endpoint.split('/')[0]
    return _extend_cache_monthly(
        cache_name or slug, params,
        lambda s, e: _fetch_alpha_raw(endpoint, params, headers, s, e, cols, chunk_days),
        start, end,
    )


def fetch_holder_concentration(symbol, interval, start, end, headers):
    """籌碼集中度 Holder Concentration. Returns DataFrame with 'alpha' column."""
    return _fetch_alpha('holder_concentration/get_alpha',
                        {'symbol': symbol, 'period': interval}, headers, start, end)


def fetch_funding_rate(symbol, interval, start, end, headers, exchange='binance'):
    """資金費率 Funding Rate. Returns DataFrame with 'alpha' column (alpha = funding rate × 100).
    exchange: 'binance' (default) / 'okx' / 'bingx' / 'bybit' — the perp whose funding is read;
    close price is always the Binance perp.

    'alpha' is the PREDICTED (live-estimate) rate, never a settled one: the current-period rate
    sampled every 5 min (Binance: premiumIndex.lastFundingRate, which moves until settlement),
    so the latest row is the estimate for the coming settlement. Exception: Bybit before
    2026-09-20 is backfilled settled rates, forward-filled. Calling premiumIndex directly gives
    the same estimate; a settled rate comes only from GET /fapi/v1/fundingRate.
    A reply quoting a rate says which it is (「本期即時預估 x%」 / 「上一期已結算 x%」) and gives
    settlement times in the user's time zone — 8h contracts: 台北 08:00 / 16:00 / 00:00 (= 00/08/16
    UTC); 4h/1h contracts per fundingIntervalHours in /fapi/v1/fundingInfo. Details: references/lib.md."""
    params = {'symbol': symbol, 'period': interval}
    # default omitted so the cache dir of every existing Binance fetch stays valid
    if exchange != 'binance':
        params['exchange'] = exchange
    return _fetch_alpha('funding_rate/get_alpha', params, headers, start, end)


def fetch_taker_intensity(symbol, interval, start, end, headers, timeframe='24h'):
    """多空力道 Taker Intensity. Returns DataFrame with 'alpha' column."""
    return _fetch_alpha('taker_intensity/get_alpha',
                        {'symbol': symbol, 'period': interval, 'timeframe': timeframe},
                        headers, start, end)


def fetch_whale_hunter(symbol, interval, start, end, headers, timeframe='24h', score_type='score_oi'):
    """巨鯨警報 Whale Hunter. Returns DataFrame with 'alpha' column."""
    return _fetch_alpha('whale_hunter/get_alpha',
                        {'symbol': symbol, 'period': interval,
                         'timeframe': timeframe, 'score_type': score_type},
                        headers, start, end)


def fetch_unusual_movement(symbol, interval, start, end, headers, timeframe='24h'):
    """異常漲跌 Unusual Movement. Returns DataFrame with 'alpha' column."""
    return _fetch_alpha('unusual_movement/get_alpha',
                        {'symbol': symbol, 'period': interval, 'timeframe': timeframe},
                        headers, start, end)


def fetch_squeeze_momentum(symbol, start, end, headers):
    """擠壓動能 Squeeze Momentum (period fixed to 1d). Returns DataFrame with 'alpha' column."""
    return _fetch_alpha('squeeze_momentum/get_alpha',
                        {'symbol': symbol, 'period': '1d'}, headers, start, end)


# Cache namespace, like kline3: past months are never re-read, so when the api changes the series
# (its Supertrend.DATA_VERSION, 'st<N>') this number moves with it — otherwise a machine keeps old
# months under new ones. api tests/check_supertrend.py compares the two.
_SUPERTREND_CACHE = 'supertrend1'


def fetch_supertrend(symbol, start, end, headers, variant='std'):
    """Supertrend 趨勢方向 — a Blave-built trend indicator for crypto perpetual contracts and TXF
    (台指期) (the recipe is not public; say what it measures and how to read it, nothing else).
    Returns DataFrame with 'trend': +1 = uptrend, -1 = downtrend. It changes only when a bar
    closes; a value holds until the next change, so most rows repeat the previous one.
    variant picks which Supertrend: 'std' is the one Blave Studio shows for crypto, 't1' the one
    the official crypto trend strategy follows, 't2' the one the official TXF trend strategy
    follows. Crypto symbols take 'std' / 't1', symbol='TXF' ('MXF' / 'TMF' read the same series)
    takes only 't2'. There is no interval argument. Rows are closed bars only (row label = bar
    open); the symbol's earliest bars have no row yet. Needs Blave data access.
    Details: references/lib.md."""
    params = {'symbol': normalize_symbol(symbol), 'variant': variant}
    # one request per span: the endpoint has no window cap
    df = _fetch_alpha('supertrend/get_alpha', params, headers, start, end,
                      cols=('trend',), chunk_days=None, cache_name=_SUPERTREND_CACHE)
    # the row of the bar still forming is dropped whatever the caller's scope; the bar size is read
    # off the rows (fewer than two rows: nothing closed can be told apart yet)
    step = df.index.to_series().diff().median() if len(df) > 1 else None
    return _drop_forming_bar(df, step, force=True) if step is not None else df.iloc[:0]


def fetch_liquidation(symbol, interval, start, end, headers, timeframe='24h'):
    """爆倉指標 Liquidation. Returns DataFrame with 'alpha' column."""
    return _fetch_alpha('liquidation/get_alpha',
                        {'symbol': symbol, 'period': interval, 'timeframe': timeframe},
                        headers, start, end)


def fetch_liquidation_coin(symbol, headers):
    """每幣爆倉 Liquidation by coin — one coin's forced liquidations across the exchange
    feeds Blave collects (binance / bybit / gate / okx / htx / bitfinex), as USD notional.
    Returns a dict — NOT a DataFrame, since it is a point-in-time snapshot with no date
    range to index on:
      windows{'1'|'4'|'12'|'24'}: rolling window ending at the latest 5-minute bucket —
        total_liq_usd / long_liq_usd / short_liq_usd, long_pct / short_pct (None when the
        window is 0), covered_hours, by_exchange{name: {total/long/short_liq_usd}} (an
        exchange with no event in the window has no key)
      series: bucket_seconds=3600, points = 24 hourly {ts, long_liq_usd, short_liq_usd},
        old → new on clock hours, the last one = the current hour so far (zeros, never gaps)
      exchanges[]: exchange, listed (True / False / None = unknown), last_event_at,
        price_basis, coverage, time_basis — every feed, including ones with no event
      rank (1–50 by 24 h total across exchanges, else None), detail_complete (False when
        the coin may have been cut from a full bucket → windows can under-count),
        updated_at
    `windows['24']` is the same rolling frame as the exchange matrix (same number for the
    same coin); `series` is clock hours, so Σ points ≠ windows['24'] by design — read
    totals from windows, timing from points.
    `symbol` accepts BTC / BTCUSDT / btc. Returns None for a symbol no feed lists (the
    API's 404). A 503 (upstream feed not answering) propagates as requests.HTTPError after
    _retry_get's backoff. No local cache — the server holds a 5-minute cache; every call
    means "now"."""
    try:
        r = _retry_get(f'{BASE}/liquidation/get_coin', headers=headers,
                       params={'symbol': symbol}, timeout=30)
    except requests.exceptions.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            return None
        raise
    return r.json().get('data', {})


def _raw_snapshot(endpoint, headers, params=None, allow_404=False):
    """Shared GET for the raw cross-exchange snapshot endpoints (long/short ratio, open
    interest, CVD, liquidation matrix). No local cache — the server holds the snapshot;
    every call means "now". A 503 (the scheduled job has no fresh result / a feed is
    silent) propagates as requests.HTTPError after _retry_get's backoff: an empty table
    would read as "nothing is happening", which is a different claim from "unknown".
    allow_404 → None for a coin no source collects (an answer, not an error)."""
    try:
        r = _retry_get(f'{BASE}/{endpoint}', headers=headers, params=params, timeout=30)
    except requests.exceptions.HTTPError as e:
        if allow_404 and e.response is not None and e.response.status_code == 404:
            return None
        raise
    return r.json().get('data', {})


def fetch_long_short_ratio_table(headers):
    """多空比總表 Long/short ratio (GET /long_short_ratio/get_table), every coin × every source, latest cross-section.
    Returns a dict — a point-in-time snapshot, not a time series:
      coins[]: token, token_id, and one ratio per source key (null when that exchange has
        no such feed for the coin). Ordered by Binance open-interest notional
      sources[]: the 10 feeds — exchange, key, type ('account' / 'top_account' /
        'top_position'), last_at, stale. Binance / OKX / Gate publish all three types,
        Bybit only 'account'. **Read `sources[]`, never a hard-coded key list.**
      summary{binance_long_majority, binance_tokens}, tokens_shown / tokens_total, full,
        updated_at
    The ratio is longs ÷ shorts; long share = r / (1 + r), computed by the caller.
    **"Top trader" means something different at each exchange** — Binance = the top 20 %
    of users by margin balance, OKX = the top 5 % of traders by open-position value, Gate
    has never published its rule. So `binance_top_account` and `okx_top_account` are not
    comparable as levels; compare each source against its own history instead.
    Only coins that resolve to a CoinMarketCap crypto are listed. An API key sees every
    row (`full: true`); anonymous callers get 30."""
    return _raw_snapshot('long_short_ratio/get_table', headers)


def fetch_long_short_ratio_coin(symbol, headers):
    """一檔幣的多空比 — one coin's long/short ratio per source (GET /long_short_ratio/get_coin). Returns a dict:
      latest{<source key>: {ts, value}}: newest 5-minute sample of each source
      series: bucket_seconds=3600, days=7, timestamp[] (epoch seconds, 168 slots,
        old → new), one array per source key (last sample of each hour, null for an hour
        with no sample), price[] (Binance perp close on the same frame, null when the coin
        has no Binance perp) with price_symbol / price_multiplier, and provisional_from
        (first slot that can still change)
      sources[]: the full roster — exchange, key, type, listed (False = that exchange has
        no such feed for this coin, its array is all null), last_at, stale
      symbol, token_id, updated_at (the newest source; it says nothing about the others —
        judge a single source by its own `last_at` / `stale`)
    `symbol` accepts BTC / BTCUSDT / btc. Returns None for a coin no source collects (the
    API's 404); 503 (a listed source unreadable) propagates as requests.HTTPError.
    Capped at 200 calls/hour per API key (429) — for many coins' latest values call fetch_long_short_ratio_table once."""
    return _raw_snapshot('long_short_ratio/get_coin', headers,
                         {'symbol': symbol}, allow_404=True)


def fetch_open_interest_table(headers):
    """未平倉量總表 Open interest (GET /oi_imbalance/get_table — the path still carries the
    old "imbalance" name; this is the RAW table, not that indicator, see below), every coin
    × 5 exchanges, in USD notional.
    Basis: USDT-margined perpetuals only, USD notional, one-sided — an exchange that
    reports both sides is halved (`exchanges[].side_factor`, Gate = 0.5). Returns a dict:
      coins[]: token, token_id, oi_total (USD, summed across exchanges), chg_1h / chg_4h /
        chg_24h (decimal fractions, null when no exchange has a baseline at that window's
        start), market_cap, oi_mcap (= oi_total ÷ market cap), by_exchange{name: {oi,
        chg_1h, chg_4h, chg_24h}}
      exchanges[]: binance / okx / bingx / bybit / gate — whole-market oi, side_factor,
        since + full_7d (False = that feed started less than 7 days ago), last_at, stale
      total{oi, chg_*, n_exchanges, n_full_7d}, summary{oi_mcap_leader,
        oi_mcap_leader_value}, tokens_shown / tokens_total, full, updated_at
    Each exchange's value is already USD notional, so 1000PEPE-style multiplied contracts
    add up across exchanges without rescaling.
    **`oi_total` / `oi_mcap` here are NOT the "OI 失衡" indicator** (`/oi_imbalance/
    get_overview_data`, Binance + OKX + BingX only) — two different numbers; a threshold
    tuned on one does not carry over to the other.
    Built by a scheduled job, so this is not a per-second feed; a stale result is a 503,
    never a table of zeros. API key sees every row; anonymous callers get 30."""
    return _raw_snapshot('oi_imbalance/get_table', headers)


def fetch_open_interest_coin(symbol, headers):
    """一檔幣的未平倉量 — one coin's open interest per exchange (GET /oi_imbalance/get_coin;
    same basis as fetch_open_interest_table). Returns a dict:
      exchanges[]: the full roster — key, oi (USD), share, chg_1h / chg_4h / chg_24h /
        chg_7d, side_factor, listed (False = not listed there, values null), since /
        full_7d, last_at, stale
      oi_total, market_cap, oi_mcap, oi_mcap_rank / tokens_total (from the table job's last
        round; null when it has no fresh result)
      windows{'1h','4h','24h','7d'}: chg, chg_usd, and `exchanges` = which exchanges were
        counted in that window (only those with a baseline at its start — numerator and
        denominator over the same set, so 24h and 7d can count fewer exchanges than 1h)
      series: bucket_seconds=3600, days=7, timestamp[] (epoch seconds, 168 slots),
        total[] (only the `total_exchanges` — the feeds with a full 7 days — are in this
        line), total_exchanges[], price[] + price_symbol / price_multiplier,
        provisional_from
      symbol, token_id, updated_at
    `symbol` accepts BTC / BTCUSDT / btc. 404 → None; 503 propagates.
    Capped at 200 calls/hour per API key (429) — for many coins' latest values call fetch_open_interest_table once.
    This is the last 7 days only; for a backtest-length series use
    fetch_open_interest_history (one exchange, coin units — a different basis)."""
    return _raw_snapshot('oi_imbalance/get_coin', headers,
                         {'symbol': symbol}, allow_404=True)


# First 5-minute bucket per exchange. The cache asks for whole months (from the 1st), and a
# window starting before the exchange's history is a 400, so every request is moved up to this.
# Move these earlier if the platform backfills deeper — anything before them is silently dropped.
_OI_HISTORY_START = {'binance': '2021-12-01', 'bybit': '2025-08-21', 'gate': '2026-03-28'}


def fetch_open_interest_history(symbol, interval, start, end, headers, exchange='binance'):
    """未平倉量歷史 Open interest history (GET /oi_imbalance/get_history) — ONE coin on ONE
    exchange, backtestable. Returns DataFrame with 'alpha' column, UTC index (bucket start).
    alpha = **one-sided open interest in COINS, not USD**; multiplied contracts are already
    converted back to coins (1000PEPE → PEPE count). Same basis as the Studio dashboard 未平倉量
    card. Each bucket is the LAST reading of its period (a stock level, never summed); the
    current bucket (today's, on '1d') keeps moving until its period closes, as with klines.
    exchange: 'binance' (default) / 'bybit' / 'gate'. History starts (5-minute resolution):
    binance 2021-12-01 (or the coin's listing), bybit 2025-08-21, gate 2026-03-28 — an earlier
    `start` is moved up to that day, so read df.index[0] for the real first bucket. Only
    currently listed contracts; a delisted coin, or one this exchange (or Binance perps) does
    not list, raises requests.HTTPError 404 "<TOKEN> is not a collected symbol on <exchange>".
    interval: min / h / d units, minimum 5min ('5min', '1h', '4h', '1d'); '1w' is a 400.
    USD OI: alpha × the price of ONE coin. On a multiplied contract fetch_kline's close is per
    contract unit (per 1000 coins for 1000PEPEUSDT), so divide it by the multiplier first;
    for BTC-style contracts alpha × close ≈ USD OI.
    NOT the same number as fetch_open_interest_table / _coin (5 exchanges summed, USD) and NOT
    the OI 失衡 indicator. 400 / 404 raise at once (body in the message); 503 is retried, then
    raises. Cached monthly; an empty or partial past month is re-checked after 24 h."""
    # 'Gate' would miss its floor and get a cache dir of its own
    exchange = exchange.lower()
    params = {'symbol': symbol, 'period': interval}
    # default omitted, as in fetch_funding_rate
    if exchange != 'binance':
        params['oi_exchange'] = exchange
    floor = _OI_HISTORY_START.get(exchange)
    endpoint = 'oi_imbalance/get_history'
    return _extend_cache_monthly(
        'oi_history', params,
        lambda s, e: _fetch_alpha_raw(endpoint, params, headers, max(s, floor) if floor else s, e),
        start, end, empty_marker_ttl_hours=24,
    )


def fetch_liquidation_map(symbol, headers):
    """爆倉地圖 Liquidation map (GET /liquidation/get_map) — one coin, two layers over the same
    200 price buckets (labels, USDT), around the current `price`:
      actual     liquidation['24h']: buy_liq[] / sell_liq[] — liquidations that HAPPENED in
                 the last 24 h, bucketed by fill price, USD, a Blave-built estimate for the
                 whole market. buy_liq = short liquidations (above price), sell_liq = long liquidations.
      estimated  oi_value[] / cumsum[] — a MODEL ESTIMATE of where open interest would be
                 liquidated, USD. Not real orders and not actual events; any block built from
                 it must say so.
    `symbol` accepts BTC / BTCUSDT / btc. Needs data access (a Blave Agent plan, its card trial, or an API plan); no cache —
    the server snapshot is the state. 400 with "symbol is required" never happens from here."""
    sym = normalize_symbol(symbol if str(symbol).upper().endswith('USDT') else str(symbol).upper() + 'USDT')
    return _raw_snapshot('liquidation/get_map', headers, {'symbol': sym})


def fetch_cvd_table(headers):
    """主動買賣淨額總表 CVD (cumulative volume delta; GET /taker_intensity/get_cvd_table), every coin × 3 exchanges, USD.
    Basis: each exchange's own reported taker turnover, never volume × a borrowed price —
    Binance = the 5-minute kline's taker-buy quote volume (sell = the bar's total minus
    it), OKX = its USD taker volume, Gate = taker contracts × the same row's multiplier
    and mark price. Perpetuals only: **no spot, and not trade-by-trade** (spot next to the
    perpetual: fetch_cvd_spot_perp). Returns a dict:
      coins[]: token, token_id, buy_24h / sell_24h, net_1h / net_4h / net_24h (USD;
        net = buy − sell), by_exchange{name: {buy_24h, sell_24h, net_1h, net_4h, net_24h}}
      exchanges[]: binance / okx / gate — whole-market buy_24h / sell_24h / net_24h,
        last_at, stale. A feed more than an hour behind answers null windows and
        `stale: true` rather than a sum that quietly covers less than the window; the
        totals then add only the fresh exchanges
      total{buy_24h, sell_24h, net_24h}, tokens_shown / tokens_total, full, updated_at
    Windows are rolling, ending at the last closed bar. Built by a scheduled job; a stale
    result is a 503, never zeros. API key sees every row; anonymous callers get 30."""
    return _raw_snapshot('taker_intensity/get_cvd_table', headers)


def fetch_cvd_coin(symbol, headers):
    """一檔幣的主動買賣淨額 — one coin's CVD per exchange (GET /taker_intensity/get_cvd_coin;
    same basis as fetch_cvd_table). Returns a dict:
      windows{'1h','4h','24h','7d'}: buy / sell / net in USD, summed over the fresh
        exchanges
      exchanges[]: the full roster — key, listed, windows{...} per exchange, since /
        full_7d (False = fewer than 7 days of history here; its 7d window is null and it
        is left out of the 7d total and of the series), last_at, stale
      series: bucket_seconds=3600, days=7, timestamp[] (epoch seconds, 168 slots), net[]
        (clock-hour sums), cvd[] (running total, cvd[0] = 0), exchanges[] (who is in the
        line), price[] + price_symbol / price_multiplier, provisional_from
      symbol, token_id, updated_at
    `symbol` accepts BTC / BTCUSDT / btc. 404 → None; 503 propagates."""
    return _raw_snapshot('taker_intensity/get_cvd_coin', headers,
                         {'symbol': symbol}, allow_404=True)


_CVD_SPOT_PERP_RANGES = ('3m', '1y', 'all')


def fetch_cvd_spot_perp(symbol, headers, range='1y'):
    """現貨與永續 CVD — one coin's net taker flow on the Binance USDT spot pair next to the
    Binance USDT perpetual (GET /taker_intensity/get_cvd_spot_perp), each as a rolling
    7 / 30 / 90-day share of turnover: (taker buy − taker sell) ÷ total turnover × 100.
    Binance only, from 5-minute bars — a different basis from fetch_cvd_table / fetch_cvd_coin
    (3 exchanges, perps, net USD); never add the two or compare their levels.
    range: '3m' (last 90 days, hourly) / '1y' (last 365 days, every 4 h; default) / 'all'
    (from 2021-01-01 or the later listing, daily); anything else raises ValueError here,
    nothing is sent. Returns a dict of parallel arrays, old → new:
      symbol (normalised coin), has_spot, spot_pair / perp_symbol (1000PEPEUSDT perp ↔
        PEPEUSDT spot), range, resolution_s (3600 / 14400 / 86400), updated_at (epoch
        seconds, close of the last 5-minute bar both markets have)
      t[]: epoch seconds on the resolution_s grid; the LAST element is always updated_at, so
        it can sit off the grid
      price[]: spot close at each t (None when that step has no spot bar)
      windows{'7','30','90'} (string keys): spot_pct[] / perp_pct[] (%, positive = taker
        buying exceeds selling), spot_vol[] / perp_vol[] (USDT turnover over the window),
        available (both markets listed long enough for the window), median {spot, perp,
        since} over the whole 'all' history (None under one year of samples). It is
        computed up to NOW: as a backtest threshold it is look-ahead — read the current
        value against it, and build a backtest threshold from past data only (a rolling /
        expanding median of the series, or a fixed number)
    A point is None when that market has under 80% of the window's bars (young listing or
    missing bars) — never filled; spot and perp are judged separately. Each point already
    covers its whole window, so neighbours overlap: this is a rolling share, not a cumulative
    line. `has_spot: False` (Binance has no USDT spot pair or no USDT perp for the coin) comes
    back as {'symbol', 'has_spot'} only — check it before indexing.
    As a DataFrame: pd.DataFrame({'spot': w['spot_pct'], 'perp': w['perp_pct']},
    index=pd.to_datetime(out['t'], unit='s', utc=True)) with w = out['windows']['30'].
    `symbol` accepts BTC / BTCUSDT / btc. 404 → None; 503 (the series is being rebuilt, bars
    not landed yet) is retried, then propagates.
    Capped at 200 calls/hour per API key (429), and every call counts, 404 and 503 included —
    a call that meets 503 is retried, so that one call can use up to 6 of the 200. Never loop
    it over a universe; one call already carries all three windows. No local cache: in a
    backtest, a scan or an iteration fetch once and reuse the dict, never refetch per run."""
    if range not in _CVD_SPOT_PERP_RANGES:
        raise ValueError(f'range must be one of {_CVD_SPOT_PERP_RANGES}, got {range!r}')
    return _raw_snapshot('taker_intensity/get_cvd_spot_perp', headers,
                         {'symbol': symbol, 'range': range}, allow_404=True)


def fetch_liquidation_exchanges(headers, hours=24, top_n=10):
    """爆倉矩陣 (GET /liquidation/get_exchanges) — forced liquidations aggregated across exchanges for the whole market,
    as the coin × exchange matrix behind fetch_liquidation_coin. USD notional is converted
    at collection time, so exchanges can be added up. Returns a dict:
      exchanges[]: binance / bybit / gate / okx / htx / bitfinex — total / long /
        short_liq_usd, long_pct / short_pct, events, last_event_at, and the two basis
        columns (price_basis, coverage, time_basis) that say how comparable a row is
      coins[]: the top `top_n` by cross-exchange total — token, token_id, total / long /
        short_liq_usd, by_exchange{name: {total/long/short_liq_usd}}
      others{total/long/short_liq_usd, by_exchange, coin_count}: everything the top_n cut
        off, so coins[] + others adds back up to each exchange's total
      total{total/long/short_liq_usd, long_pct, short_pct}, covered_hours, buckets,
        window_hours / window_start / window_end, updated_at
    `long_liq_usd` = long positions liquidated (price fell), `short_liq_usd` = shorts.
    The window is rolling, aligned to 5-minute buckets — the same frame as
    fetch_liquidation_coin's `windows`, so a coin's 24 h total matches on both.
    `hours` 1–168 and `top_n` 1–50; outside that the API answers 400 (it does not clamp).
    No local cache — the server caches 5 minutes."""
    return _raw_snapshot('liquidation/get_exchanges', headers,
                         {'hours': hours, 'top_n': top_n})


def fetch_market_direction(interval, start, end, headers):
    """市場方向 Market Direction (market-wide, no symbol). Returns DataFrame with 'alpha' column."""
    return _fetch_alpha('market_direction/get_alpha',
                        {'period': interval}, headers, start, end)


def fetch_capital_shortage(interval, start, end, headers):
    """資金稀缺 Capital Shortage (market-wide, no symbol). Returns DataFrame with 'alpha' column."""
    return _fetch_alpha('capital_shortage/get_alpha',
                        {'period': interval}, headers, start, end)


def fetch_market_sentiment(symbol, interval, start, end, headers):
    """市場情緒 Market Sentiment. Returns DataFrame with 'alpha' column."""
    return _fetch_alpha('market_sentiment/get_alpha',
                        {'symbol': symbol, 'period': interval}, headers, start, end)


def fetch_top_trader_exposure(interval, start, end, headers):
    """Blave頂尖交易員曝險 Top Trader Exposure (market-wide, no symbol). Returns DataFrame with 'alpha' column."""
    return _fetch_alpha('blave_top_trader/get_exposure',
                        {'period': interval}, headers, start, end)


_ALPHA_FETCHERS = (
    'fetch_holder_concentration', 'fetch_funding_rate', 'fetch_taker_intensity',
    'fetch_whale_hunter', 'fetch_unusual_movement', 'fetch_squeeze_momentum',
    'fetch_liquidation', 'fetch_market_direction', 'fetch_capital_shortage',
    'fetch_market_sentiment', 'fetch_top_trader_exposure', 'fetch_supertrend',
)


class UnknownFetcher(ImportError):
    """A guessed fetcher name (`fetch_alpha`, `get_alpha`, `fetch_indicator`, a misspelt
    `fetch_<alpha>`): the message lists the real alpha fetchers with their signatures.
    ImportError on purpose — `from lib.data import fetch_alpha` (the agent's usual first
    guess) swallows an AttributeError raised by a module __getattr__ and prints only the
    bare `cannot import name`; an ImportError propagates as is. Cost: hasattr(lib.data,
    'fetch_<missing>') raises instead of answering False — no caller does that."""


def _in_replaced_copy(name):
    """The sentence naming the backup of this file that still defines `name` (updates replace
    official files whole and keep the old one under .official-backup/<VERSION>-<time>/), newest
    first; '' when none does or it cannot be read. The backup is only read, never run."""
    root = Path(__file__).resolve().parent.parent
    when = lambda d: re.sub(r'\D', '', (re.findall(r'\d{4}-?\d\d-?\d\dT[\d_]+', d.name) or [''])[-1])[:14]
    try:
        for d in sorted((root / '.official-backup').iterdir(), key=when, reverse=True):
            old = d / 'lib' / 'data.py'
            if old.is_file() and re.search(rf'^def {re.escape(name)}\s*\(',
                                           old.read_text(encoding='utf-8', errors='replace'), re.M):
                return (f" The lib/data.py from before an update still has {name!r}: "
                        f"{old.relative_to(root).as_posix()} — updates replace this file whole. "
                        f"Move that function into a new file under lib/ and import it from there.")
    except OSError:
        pass
    return ''


def __getattr__(name):
    if name.startswith('__') or not (name.startswith(('fetch_', 'get_'))
                                     or 'alpha' in name or 'indicator' in name):
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import inspect
    sigs = '; '.join(f'{n}{inspect.signature(globals()[n])}' for n in _ALPHA_FETCHERS)
    kept = _in_replaced_copy(name)
    raise UnknownFetcher(
        f"lib.data has no {name!r}. There is no generic alpha fetcher — each Blave alpha has "
        f"its own function (all return a DataFrame with an 'alpha' column; 'headers' is the "
        f"api-key/secret-key dict, see references/lib.md > 'Alpha fetchers - quick reference'): "
        f"{sigs}{'.' if kept else ''}{kept}", name=__name__)


# ── CME / NYMEX / ICE futures (via /studio/market/db) ────────────────────────

_DB_CHUNK_DAYS = {'ohlcv-1m': 28, 'ohlcv-1h': 365, 'ohlcv-1d': 3650}


def _fetch_db_raw(dataset, symbol, schema, start, end, headers):
    """Fetch OHLCV — chunks fetched concurrently, chunk size by schema."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    _check_data_access(headers)
    s    = datetime.strptime(start, '%Y-%m-%d')
    e    = datetime.utcnow() if not end else datetime.strptime(end, '%Y-%m-%d')
    days = _DB_CHUNK_DAYS.get(schema, 30)

    chunks, cursor = [], s
    while cursor < e:
        chunk_end = min(cursor + timedelta(days=days), e)
        chunks.append((cursor.strftime('%Y-%m-%d'), chunk_end.strftime('%Y-%m-%d')))
        cursor = chunk_end

    def _fetch_one(cs, ce):
        import time as _time
        for attempt in range(3):
            try:
                r = requests.get(
                    f'{BASE}/studio/market/db/ohlcv/{dataset}/{symbol}/{schema}',
                    headers=headers,
                    params={'start': cs, 'end': ce},
                    timeout=120,
                )
                r.raise_for_status()
                return r.json().get('data', [])
            except Exception:
                if attempt == 2:
                    raise
                _time.sleep(2 ** attempt)

    rows = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(_fetch_one, cs, ce): (cs, ce) for cs, ce in chunks}
        for future in as_completed(futures):
            rows.extend(future.result())

    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df['time'] = pd.to_datetime(df['ts'], utc=True)
    df = df.set_index('time').sort_index()
    df = df[~df.index.duplicated(keep='first')]
    df = df.rename(columns={'open': 'Open', 'high': 'High', 'low': 'Low',
                             'close': 'Close', 'volume': 'Volume'})
    ohlcv = df[['Open', 'High', 'Low', 'Close', 'Volume']].astype(float)
    if 'instrument_id' in df.columns:
        ohlcv['instrument_id'] = df['instrument_id'].values
    return ohlcv


def settlement_signals_from_db(df, signal):
    """Force signal=0.0 on last bar before each instrument_id rollover (contract expiry).

    Returns (signal, exec_at_close) where exec_at_close is a bool Series marking
    settlement bars — those bars execute at this-bar close, not next-bar open.
    If instrument_id column is absent, exec_at_close is all-False.
    """
    import pandas as pd
    exec_at_close = pd.Series(False, index=df.index)
    if 'instrument_id' not in df.columns:
        return signal, exec_at_close
    changes = (df['instrument_id'] != df['instrument_id'].shift(1)).values
    for i, changed in enumerate(changes):
        if changed and i > 0:
            signal.iloc[i - 1]       = 0.0
            exec_at_close.iloc[i - 1] = True
    return signal, exec_at_close


def fetch_db_kline(dataset, symbol, schema, start, end, headers):
    """Fetch CME/NYMEX/ICE OHLCV with local cache."""
    slug = schema.replace('-', '')
    df = _extend_cache_monthly(
        f'db_{slug}', {'dataset': dataset.replace('.', ''), 'symbol': symbol},
        lambda s, e: _fetch_db_raw(dataset, symbol, schema, s, e, headers),
        start, end,
    )
    return _sanity_check_ohlc(df, f'{symbol} {schema} db_kline')


# ── CME crypto futures positioning (CFTC Commitments of Traders) ─────────────

_CME_COT_CONTRACTS = ('btc', 'micro_btc', 'eth', 'micro_eth', 'btc_combined', 'eth_combined')


def _cot_frame(rows):
    """API rows (nested tff / legacy groups) → one row per report date, flat columns
    `{tff|legacy}_{group}_{field}`. A row with `legacy: null` leaves its legacy columns NaN."""
    flat = []
    for r in rows:
        out = {'date': r['date'], 'open_interest': r.get('open_interest'),
               'open_interest_change': r.get('open_interest_change'), 'price': r.get('price')}
        for report in ('tff', 'legacy'):
            for group, fields in (r.get(report) or {}).items():
                for field, value in fields.items():
                    out[f'{report}_{group}_{field}'] = value
        if 'included' in r:
            out['included'] = ','.join(r['included'])
        flat.append(out)
    if not flat:
        return pd.DataFrame(columns=['open_interest', 'open_interest_change', 'price'])
    df = pd.DataFrame(flat)
    df['date'] = pd.to_datetime(df['date'])
    df = df.set_index('date').sort_index()
    num = [c for c in df.columns if c != 'included']
    df[num] = df[num].apply(pd.to_numeric, errors='coerce').astype(float)
    return df


def fetch_cme_cot(contract, start, end, headers):
    """CME Bitcoin / Ether futures positioning from the weekly CFTC Commitments of Traders
    report (GET /cme_cot/get_history), futures only. → DataFrame, one row per report date
    (usually a Tuesday, a Monday when Tuesday is a US holiday — the positions are as of that day;
    CFTC publishes them that week's Friday 15:30 New York, later after a Wed–Fri holiday or a
    shutdown — FEED_TIMING['cme_cot'] knows those dates, so attach with
    `align_feed(bars, cot, 'cme_cot', interval, bar_tz='UTC')`, never `join`).

    contract: 'btc' (5 BTC/contract) / 'micro_btc' (0.1) / 'eth' (50 ETH) / 'micro_eth' (0.1) —
      positions in CONTRACTS; 'btc_combined' / 'eth_combined' — standard + micro summed in
      COINS (the usual choice). Micro contracts start 2021-05-04 (BTC) / 2021-12-14 (ETH): a
      combined row before that is the standard contract alone, and that week's changes include
      micro's whole first position — the `included` column says which contracts a row holds.
    start: 'YYYY-MM-DD' (None = the API default, the last 365 days — pass an early date for
      full history: BTC from 2018-04-10, ETH from 2021-04-06). end: None = latest.
    columns: open_interest(_change); price = Binance spot BTCUSDT / ETHUSDT UTC close on the
      report date (NaN when unavailable); tff_{dealer|asset_manager|leveraged_funds|
      other_reportables|nonreportable}_{long|short|spread|net|long_change|short_change|
      spread_change|net_change}; legacy_{non_commercial|commercial|nonreportable}_… (same
      fields). `*_change` is CFTC's own week-over-week figure (CFTC skips weeks, so never
      diff rows), `net` = long − short. nonreportable / commercial have no spread.
    attrs: contract (name, coin, coin_per_contract or components / micro_since), units,
      source (CFTC attribution — keep it next to any figure shown), price_source, stale
      (True = CFTC unreachable, last stored copy served), source_updated.
    No local cache: the whole history is one request."""
    contract = str(contract).strip().lower()
    if contract not in _CME_COT_CONTRACTS:
        raise ValueError(f"fetch_cme_cot: contract must be one of {_CME_COT_CONTRACTS}")
    params = {'contract': contract}
    if start:
        params['start_date'] = start
    if end:
        params['end_date'] = end
    r = _retry_get(f'{BASE}/cme_cot/get_history', headers=headers, params=params, timeout=60)
    data = r.json().get('data', {})
    df = _cot_frame(data.get('rows', []))
    df.attrs.update({k: data.get(k) for k in ('contract', 'units', 'source', 'price_source',
                                              'stale', 'source_updated')})
    if data.get('stale'):
        print(f"  ⚠️  cme_cot: CFTC was unreachable — this is the last stored copy "
              f"(source_updated {data.get('source_updated')}); the latest week may be missing")
    return df


# ── Taiwan stock data ─────────────────────────────────────────────────────────

# ── Daily bars straight from the exchanges (free, no key) ─────────────────────
# 資料來源:臺灣證券交易所、證券櫃檯買賣中心
# The daily bar travels source → this machine only, never through a Blave server: Blave
# ships the code (as the twstock package does), the user fetches public data for their own
# use. Both sites' terms ask that the source be named — _TW_PUBLIC_SOURCE_ZH is the line a
# report must carry; it claims no licence (the history is not in the open-data sets, only the
# latest day is). One request answers one stock-
# month, which is the monthly cache's own unit; neither site documents a rate limit, so
# everything here (FinMind included) goes through one shared 1 request/s throttle.
_TWSE_STOCK_DAY      = 'https://www.twse.com.tw/exchangeReport/STOCK_DAY'
_TWSE_STOCK_DAY_ALL  = 'https://www.twse.com.tw/exchangeReport/STOCK_DAY_ALL'
_TWSE_EXRIGHT        = 'https://www.twse.com.tw/rwd/zh/exRight/TWT49U'
_TWSE_REDUCTION      = 'https://www.twse.com.tw/rwd/zh/reducation/TWTAUU'
_TWSE_PAR_CHANGE     = 'https://www.twse.com.tw/rwd/zh/change/TWTB8U'
_TWSE_ETF_SPLIT      = 'https://www.twse.com.tw/rwd/zh/split/TWTCAU'
_TPEX_TRADING_STOCK  = 'https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock'
_TPEX_MAINBOARD      = 'https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes'
_TPEX_EXRIGHT        = 'https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ'
_TPEX_REDUCTION      = 'https://www.tpex.org.tw/www/zh-tw/bulletin/revivt'
_TPEX_PAR_CHANGE     = 'https://www.tpex.org.tw/www/zh-tw/bulletin/pvChgRslt'
_TPEX_ETF_SPLIT      = 'https://www.tpex.org.tw/www/zh-tw/bulletin/etfSplitRslt'
_TPEX_ETF_REV_SPLIT  = 'https://www.tpex.org.tw/www/zh-tw/bulletin/etfRvsRslt'
_FINMIND_DATA        = 'https://api.finmindtrade.com/api/v4/data'
_TWSE_STOCK_DAY_FROM = '2010-01'      # STOCK_DAY: 「查詢日期小於99年1月4日」 before this
_TW_PUBLIC_SOURCE_ZH = '資料來源:臺灣證券交易所、證券櫃檯買賣中心'
_TW_PUBLIC_SOURCE_EN = 'Source: Taiwan Stock Exchange, Taipei Exchange'
_TW_PUBLIC_HEADERS   = {'User-Agent': 'Mozilla/5.0 (compatible; blave-agent; +https://blave.org)'}
_TW_PUBLIC_LIMITER   = _RateLimiter(1, 1.0)
# twse.com.tw on its own, slower bucket: it blocks an IP at roughly one request a second (no
# published number), and the IP it blocks is the user's home connection.
_TWSE_LIMITER        = _RateLimiter(1, 3.0)
_TW_PUBLIC_SESSION   = None
_TW_DAILY_COLS       = ['Open', 'High', 'Low', 'Close', 'Volume']
_TW_EXRIGHT_COLS     = ['stock_id', 'prev_close', 'ref_price']


class TwPublicUnavailable(RuntimeError):
    """The key-free path could not serve this request (site down, layout changed, blocked,
    or the id is on neither exchange) — the caller moves on to the next source."""


def _twstock_daily_source():
    """'cdn' (Blave CDN → Blave → exchange → FinMind free), 'public' (exchange → FinMind free →
    Blave) or 'blave' (the Blave endpoint only).

    'cdn' is the default on every machine, single stock and batch alike: download.blave.org is
    Blave's own copy, faster than the endpoint and the same numbers. The free sources behind it
    (twse.com.tw, tpex.org.tw, FinMind) run only on the user's own computer — the desktop build
    marks itself with BLAVE_AGENT_LOCAL=1 (shell/daemon.js, runtime/agent_turn.py, the flag
    tw_market_public_allowed reads) — so on a cloud fleet machine the chain is CDN → Blave and
    no Blave server ever hits the exchanges or FinMind: no exchange tail while the CDN is late,
    the holiday table instead of an exchange probe. BLAVE_TWSTOCK_DAILY_SOURCE=cdn|public|blave
    overrides either way."""
    forced = os.environ.get('BLAVE_TWSTOCK_DAILY_SOURCE', '').strip().lower()
    if forced in ('cdn', 'public', 'blave'):
        return forced
    return 'cdn'


def _tw_public_session():
    global _TW_PUBLIC_SESSION
    if _TW_PUBLIC_SESSION is None:
        _TW_PUBLIC_SESSION = requests.Session()
    return _TW_PUBLIC_SESSION


def _tw_public_get(url, params, tries=3):
    """One throttled GET at an exchange site or FinMind. Timeouts, connection errors, 429
    and 5xx are retried twice with a short backoff; anything else raises — there is no
    per-user quota worth waiting on, and the caller has further sources to try."""
    limiter = _TWSE_LIMITER if '.twse.com.tw/' in url else _TW_PUBLIC_LIMITER
    for attempt in range(tries):
        limiter.acquire()
        try:
            r = _tw_public_session().get(url, params=params, headers=_TW_PUBLIC_HEADERS, timeout=30)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            if attempt == tries - 1:
                raise
            time.sleep(2 ** (attempt + 1))
            continue
        if (r.status_code == 429 or r.status_code >= 500) and attempt < tries - 1:
            time.sleep(2 ** (attempt + 1))
            continue
        r.raise_for_status()
        return r


def _roc_date(s):
    """民國 date '113/01/02' or '112年03月16日' → Timestamp 2024-01-02 / 2023-03-16."""
    parts = [p for p in s.replace('年', '/').replace('月', '/').replace('日', '').split('/') if p.strip()]
    y, m, d = (int(p) for p in parts[:3])
    return pd.Timestamp(year=y + 1911, month=m, day=d)


def _tw_num(s):
    """'27,997,826' → 27997826.0, '+3.00' → 3.0; '--' (no trade), blank or 全形空白 → NaN."""
    try:
        return float(str(s).replace(',', '').replace('　', '').strip())
    except ValueError:
        return float('nan')


def _tw_daily_frame(rows):
    """rows (date, open, high, low, close, shares) → the fetch_twstock_price frame: naive
    Taipei dates, floats, zero/blank prices forward-filled exactly as the Blave path does."""
    if not rows:
        return pd.DataFrame(columns=_TW_DAILY_COLS)
    df = pd.DataFrame(rows, columns=['date'] + _TW_DAILY_COLS).set_index('date').sort_index()
    return df.astype(float).replace(0, float('nan')).ffill()


def _twse_stock_day(stock_id, ym):
    """One TWSE stock-month (STOCK_DAY, date=YYYYMM01). Empty when the month has no rows
    for the id; any other non-OK answer raises so it can never be cached as an empty month."""
    r = _tw_public_get(_TWSE_STOCK_DAY, {'response': 'json', 'date': f'{ym[:4]}{ym[5:7]}01',
                                         'stockNo': stock_id})
    j = r.json()
    stat = str(j.get('stat', ''))
    if stat != 'OK':
        if '沒有符合條件' in stat:
            return _tw_daily_frame([])
        raise TwPublicUnavailable(f'TWSE STOCK_DAY {stock_id} {ym}: {stat[:60]}')
    # 日期, 成交股數, 成交金額, 開盤價, 最高價, 最低價, 收盤價, …
    return _tw_daily_frame([(_roc_date(x[0]), _tw_num(x[3]), _tw_num(x[4]), _tw_num(x[5]),
                             _tw_num(x[6]), _tw_num(x[1])) for x in j.get('data', [])])


def _tpex_trading_stock(stock_id, ym):
    """One TPEx stock-month (tradingStock, date=YYYY/MM/01). 成交仟股 → shares (×1,000, so
    volume is rounded to the thousand — TWSE and FinMind carry exact shares)."""
    r = _tw_public_get(_TPEX_TRADING_STOCK, {'code': stock_id, 'date': f'{ym[:4]}/{ym[5:7]}/01',
                                             'response': 'json'})
    tables = r.json().get('tables') or []
    if not tables:
        raise TwPublicUnavailable(f'TPEx tradingStock {stock_id} {ym}: no tables in the answer')
    # 日 期, 成交仟股, 成交仟元, 開盤, 最高, 最低, 收盤, …
    return _tw_daily_frame([(_roc_date(x[0]), _tw_num(x[3]), _tw_num(x[4]), _tw_num(x[5]),
                             _tw_num(x[6]), _tw_num(x[1]) * 1000) for x in tables[0].get('data', [])])


def _tw_public_months(start, end):
    """The 'YYYY-MM' months whose first day is in [start, end) — `end` exclusive, as
    _extend_cache_monthly passes it — and not past the current Taipei month."""
    last = datetime.now(_TPE).strftime('%Y-%m')
    return [ym for ym in _iter_months(start, end) if f'{ym}-01' < end and ym <= last]


def _fetch_twstock_daily_public_raw(stock_id, market, start, end):
    fetch = _twse_stock_day if market == 'twse' else _tpex_trading_stock
    frames = [f for f in (fetch(stock_id, ym) for ym in _tw_public_months(start, end)) if not f.empty]
    return pd.concat(frames) if frames else _tw_daily_frame([])


def _tw_market_file():
    return _CACHE_DIR / 'twstock_public_market.json'


def _twse_all_codes():
    r = _tw_public_get(_TWSE_STOCK_DAY_ALL, {'response': 'open_data'})
    rows = list(csv.reader(io.StringIO(r.content.decode('utf-8-sig'))))
    if not rows or '證券代號' not in rows[0]:
        raise TwPublicUnavailable('TWSE STOCK_DAY_ALL: unexpected layout')
    col = rows[0].index('證券代號')
    return sorted({row[col].strip() for row in rows[1:] if len(row) > col})


def _tpex_all_codes():
    r = _tw_public_get(_TPEX_MAINBOARD, {})
    codes = {str(x.get('SecuritiesCompanyCode', '')).strip() for x in r.json()} - {''}
    if not codes:
        raise TwPublicUnavailable('TPEx mainboard quotes: no rows')
    return sorted(codes)


def _tw_public_market(stock_id):
    """'twse' / 'tpex' from the exchanges' latest full-market files (TWSE STOCK_DAY_ALL open
    data, TPEx mainboard quotes — the two daily sets registered on data.gov.tw), or the
    market an earlier probe settled on; None when the id is in neither (delisted or
    unknown). A hit in a stale file still counts — listing status does not flip overnight —
    so the two files are re-fetched only on a miss, at most once a day."""
    path = _tw_market_file()
    try:
        data = json.loads(_read_text(path))
    except Exception:
        data = {}

    def _lookup():
        for m in ('twse', 'tpex'):
            if stock_id in data.get(m, ()):
                return m
        return data.get('resolved', {}).get(stock_id)

    market = _lookup()
    day_ago = (datetime.utcnow() - timedelta(days=1)).strftime(_META_TS_FMT)
    if market is None and data.get('fetched_at', '') < day_ago:
        data.update(twse=_twse_all_codes(), tpex=_tpex_all_codes(),
                    fetched_at=datetime.utcnow().strftime(_META_TS_FMT))
        _write_market_file(data)
        market = _lookup()
    return market


def _write_market_file(data):
    path = _tw_market_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_path(path)
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        _winreplace.atomic_replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _tw_public_probe_market(stock_id, ym):
    """Neither exchange lists the id today (delisted?): ask each for the first requested
    month, and the one with rows is the market — remembered so this runs once per id."""
    for market, fetch in (('twse', _twse_stock_day), ('tpex', _tpex_trading_stock)):
        if market == 'twse' and ym < _TWSE_STOCK_DAY_FROM:
            continue
        if not fetch(stock_id, ym).empty:
            try:
                data = json.loads(_read_text(_tw_market_file()))
            except Exception:
                data = {}
            data.setdefault('resolved', {})[stock_id] = market
            _write_market_file(data)
            return market
    raise TwPublicUnavailable(f'{stock_id}: no rows on TWSE or TPEx for {ym}')


# Every exchange table whose (前收盤, 參考價) pair is a price-continuity break: 除權息, 減資
# (退還股款／彌補虧損), 變更面額 and ETF 分割／反分割. Each answers a whole year per request; the
# first column is the trading day the new reference applies (ex-date / 恢復買賣日期).
# TWTAUU refuses a start before 2011-01-01 — earlier years are simply not covered there.
_TW_ADJ_TABLES = {
    'twse': (('exright', _TWSE_EXRIGHT), ('reduction', _TWSE_REDUCTION),
             ('par', _TWSE_PAR_CHANGE), ('split', _TWSE_ETF_SPLIT)),
    'tpex': (('exright', _TPEX_EXRIGHT), ('reduction', _TPEX_REDUCTION), ('par', _TPEX_PAR_CHANGE),
             ('split', _TPEX_ETF_SPLIT), ('revsplit', _TPEX_ETF_REV_SPLIT)),
}
_TW_ADJ_FIRST_YEAR = {_TWSE_REDUCTION: 2011}
_TW_ADJ_DATE  = ('資料日期', '除權息日期', '恢復買賣日期')
_TW_ADJ_CODE  = ('股票代號', '證券代號', 'ETF代號', '代號')
_TW_ADJ_PREV  = ('除權息前收盤價', '停止買賣前收盤價格', '最後交易日之收盤價格')
_TW_ADJ_REF   = ('除權息參考價', '恢復買賣參考價', '減資恢復買賣開始日參考價格', '恢復買賣開始參考價')


def _tw_roc_compact(s):
    """'1080909' / '990104' (TPEx 減資 and 面額 tables) or any _roc_date form → Timestamp."""
    t = str(s).strip()
    if t.isdigit() and len(t) in (6, 7):
        return pd.Timestamp(year=int(t[:-4]) + 1911, month=int(t[-4:-2]), day=int(t[-2:]))
    return _roc_date(t)


def _tw_adj_table_rows(url, fields, data):
    """Rows of one corporate-action table → (date, stock_id, prev_close, ref_price), columns
    found by their published names. A 減資並現金增資 row carries a 除權參考價 that replaces
    the resumption reference on that day."""
    f = [re.sub(r'\s+', '', str(x)) for x in fields]

    def col(names):
        for n in names:
            if n in f:
                return f.index(n)
        raise TwPublicUnavailable(f'{url}: unrecognized columns {f[:6]}')
    i_d, i_c, i_p, i_r = col(_TW_ADJ_DATE), col(_TW_ADJ_CODE), col(_TW_ADJ_PREV), col(_TW_ADJ_REF)
    i_x = f.index('除權參考價') if '除權參考價' in f else None
    rows = []
    for x in data:
        ref = _tw_num(x[i_r])
        if i_x is not None and _tw_num(x[i_x]) > 0:
            ref = _tw_num(x[i_x])
        rows.append((_tw_roc_compact(x[i_d]), str(x[i_c]).strip(), _tw_num(x[i_p]), ref))
    return rows


def _tw_adj_year_rows(market, year, end_day):
    """All of one exchange's price-continuity events in `year` up to `end_day`."""
    rows = []
    for _kind, url in _TW_ADJ_TABLES[market]:
        if year < _TW_ADJ_FIRST_YEAR.get(url, 0):
            continue
        if market == 'twse':
            r = _tw_public_get(url, {'response': 'json', 'startDate': f'{year}0101',
                                     'endDate': end_day.replace('-', '')})
            j = r.json()
            stat = str(j.get('stat', ''))
            if stat != 'OK':
                if '沒有符合條件' in stat:
                    continue
                raise TwPublicUnavailable(f'TWSE {url.rsplit("/", 1)[-1]} {year}: {stat[:60]}')
            rows += _tw_adj_table_rows(url, j.get('fields') or [], j.get('data') or [])
        else:
            r = _tw_public_get(url, {'startDate': f'{year}/01/01', 'endDate': end_day.replace('-', '/'),
                                     'response': 'json'})
            tables = r.json().get('tables') or []
            if not tables:
                raise TwPublicUnavailable(f'TPEx {url.rsplit("/", 1)[-1]} {year}: no tables in the answer')
            rows += _tw_adj_table_rows(url, tables[0].get('fields') or [], tables[0].get('data') or [])
    return rows


def _tw_exright_events(market, start, end):
    """The exchange's whole-market price-continuity events (_TW_ADJ_TABLES: 除權息, 減資, 變更面額,
    ETF 分割／反分割) with dates in [start, end]: index = the day the new reference applies,
    columns stock_id / prev_close / ref_price. One parquet per month under
    cache/twstock_adjev_{market}/ (the 除權息-only twstock_exright_* months from before are
    left unread): a past month is fetched once (completed once if written before the month
    ended, like every monthly cache), the current month re-fetched when older than an hour.
    Each table answers a whole year per request, so a missing month costs one request per
    table and fills the year's other months too."""
    cache_dir = _CACHE_DIR / f'twstock_adjev_{market}'
    cache_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now(_TPE)
    current_ym = today.strftime('%Y-%m')
    end_str = end or today.strftime('%Y-%m-%d')
    months = [ym for ym in _iter_months(start, end_str) if ym <= current_ym]

    def _needs(ym):
        path = cache_dir / f'{ym}.parquet'
        if not path.exists():
            return True
        if ym < current_ym:
            return _written_before_month_end(path, ym)
        return time.time() - path.stat().st_mtime > 3600

    for year in sorted({ym[:4] for ym in months if _needs(ym)}):
        rows = _tw_adj_year_rows(market, int(year), min(f'{year}-12-31', today.strftime('%Y-%m-%d')))
        df = pd.DataFrame(rows, columns=['date'] + _TW_EXRIGHT_COLS)
        df = df.astype({'stock_id': str, 'prev_close': float, 'ref_price': float})
        df.index = pd.DatetimeIndex(df.pop('date'), name='date')
        for ym in _iter_months(f'{year}-01', min(f'{year}-12', current_ym)):
            _atomic_to_parquet(df[df.index.strftime('%Y-%m') == ym], cache_dir / f'{ym}.parquet')
    frames = [_read_parquet(cache_dir / f'{ym}.parquet') for ym in months]
    out = pd.concat(frames) if frames else pd.DataFrame(columns=_TW_EXRIGHT_COLS)
    return out[(out.index >= pd.Timestamp(start)) & (out.index <= pd.Timestamp(end_str))]


def _tw_exright_for(stock_id, market, start, end):
    markets = (market,) if market else ('twse', 'tpex')
    events = pd.concat([_tw_exright_events(m, start, end) for m in markets])
    return events[events['stock_id'] == stock_id]


def _tw_forward_adjust(df, events, first_bar=None, factor_out=None):
    """後復權 by the api's forward_adjust rule (api/tw/twstock/adjuster.py): rows before an
    ex-date keep their price, rows from the ex-date on are multiplied by 除權息前收盤價 ÷
    除權息參考價. For cash and stock dividends that is prev_close × (1 + stock_ratio) ÷
    (prev_close − cash). The api adjusts with these same exchange events, so the two series
    agree except where the api falls back to its dividend formula on a bar no exchange event
    reaches (mostly pre-2010 and 興櫃-era history), and on an event day before the CDN's
    17:55 publish, when the api already has the morning-listed event and this frame does not.
    An event with no bar before it is skipped and OHLC is rounded to 2, both as there; "before"
    is the frame's first row, or `first_bar` (the stock's first day on the CDN) for a frame that
    starts later — events from then to the frame's start still scale the whole frame.
    `factor_out` (a list) receives the unrounded factor on the last row."""
    factor = pd.Series(1.0, index=df.index)
    first = pd.Timestamp(first_bar) if first_bar else df.index[0]
    for ex_date, prev_close, ref in events[['prev_close', 'ref_price']].sort_index().itertuples():
        if not (prev_close > 0 and ref > 0) or ex_date <= first:
            continue
        factor[df.index >= ex_date] *= prev_close / ref
    if factor_out is not None:
        factor_out.append(float(factor.iloc[-1]) if len(factor) else 1.0)
    out = df.copy()
    cols = [c for c in ('Open', 'High', 'Low', 'Close') if c in out.columns]
    out[cols] = out[cols].mul(factor, axis=0).round(2)
    return out


def _tw_last_final_utc(now=None):
    """Naive-UTC instant of the latest weekday 17:35 Taipei (the exchanges' final daily
    version, FEED_TIMING twstock_price) not after `now`."""
    now = now or datetime.now(_TPE)
    t = now.replace(hour=17, minute=35, second=0, microsecond=0)
    if t > now:
        t -= timedelta(days=1)
    while t.weekday() >= 5:
        t -= timedelta(days=1)
    return t.astimezone(timezone.utc).replace(tzinfo=None)


def _fetch_twstock_daily_public(stock_id, start, end, adjust=False):
    """Daily OHLCV for one stock from its own exchange — TWSE STOCK_DAY (listed, 2010-01-04
    on) or TPEx tradingStock (OTC) — month by month through the monthly cache: a past month
    is fetched once, the current month re-fetched only when its file predates the latest
    17:35 Taipei final (_tw_last_final_utc). adjust=True forward-adjusts with
    the exchange's 除權息計算結果表 (_tw_forward_adjust). Raises TwPublicUnavailable / a
    requests error when the exchange cannot serve it; the caller falls back."""
    # A window that has not happened yet (end left to us, start past Taipei tomorrow) is an
    # empty answer, not a request — the same rule as _extend_cache_single.
    if end is None and (datetime.now(_TPE) + timedelta(days=1)).strftime('%Y-%m-%d') < start:
        df = _tw_daily_frame([])
        df.attrs['source'] = 'TWSE/TPEx'
        return df
    market = _tw_public_market(stock_id) or _tw_public_probe_market(stock_id, start[:7])
    if market == 'twse' and start[:7] < _TWSE_STOCK_DAY_FROM:
        raise TwPublicUnavailable(f'TWSE STOCK_DAY has no data before 2010-01-04 (asked from {start})')
    df = _extend_cache_monthly(
        'twstock_daily', {'id': stock_id, 'src': market},
        lambda s, e: _fetch_twstock_daily_public_raw(stock_id, market, s, e), start, end,
        # TWSE says 「沒有符合條件」 for a month the id had no rows — and, unverified, maybe
        # when it throttles too; an empty month is re-asked once a day, never cached for good
        empty_marker_ttl_hours=24, month_by_month=True, present_fresh_after=_tw_last_final_utc())
    if adjust and not df.empty:
        df = _tw_forward_adjust(df, _tw_exright_for(stock_id, market, start, end))
    df.attrs['source'] = 'TWSE' if market == 'twse' else 'TPEx'
    return df


def _fetch_twstock_daily_finmind_raw(stock_id, start, end):
    """FinMind free tier, raw TaiwanStockPrice: no token, 300 requests/hour, the whole range
    in one answer, numbers identical to the exchanges'. It has no adjusted series (that is
    the Sponsor tier), so factors still come from the exchanges' tables."""
    r = _tw_public_get(_FINMIND_DATA, {'dataset': 'TaiwanStockPrice', 'data_id': stock_id,
                                       'start_date': start, 'end_date': end})
    j = r.json()
    if j.get('status') != 200:
        raise TwPublicUnavailable(f"FinMind TaiwanStockPrice {stock_id}: {str(j.get('msg'))[:80]}")
    return _tw_daily_frame([(pd.Timestamp(x['date']), x['open'], x['max'], x['min'], x['close'],
                             x['Trading_Volume']) for x in j.get('data', [])])


def _fetch_twstock_daily_free(stock_id, start, end, adjust=False):
    """The two key-free sources in order (exchange, then FinMind free); → frame with
    attrs['source'], or raises when both fail so the caller can try Blave."""
    try:
        return _fetch_twstock_daily_public(stock_id, start, end, adjust)
    except Exception as e:
        print(f"  ⚠️  {stock_id} daily bars: exchange path failed ({type(e).__name__}: "
              f"{str(e)[:120]}) — trying FinMind free")
    df = _extend_cache_monthly(
        'twstock_daily', {'id': stock_id, 'src': 'finmind'},
        lambda s, e: _fetch_twstock_daily_finmind_raw(stock_id, s, e), start, end)
    if adjust and not df.empty:
        df = _tw_forward_adjust(df, _tw_exright_for(stock_id, _tw_public_market(stock_id), start, end))
    df.attrs['source'] = 'FinMind'
    return df


# ── Daily bars from the Blave CDN (desktop) ───────────────────────────────────
# The same exchange numbers as the path above, collected once a day by Blave from TWSE
# MI_INDEX / TPEx dailyQuotes (whole-market day files) and published as one parquet per stock
# at download.blave.org — five cold stocks cost five GETs instead of ~200 throttled exchange
# requests each. Files carry the exchanges' raw OHLCV plus their own (前收盤, 參考價) events
# (除權息, 減資, 變更面額, ETF 分割); adjustment is _tw_forward_adjust, as on the exchange path.
# Attribution is unchanged: the data is the exchanges', so anything citing it carries
# _TW_PUBLIC_SOURCE_ZH / _EN.
_TW_CDN_BASE        = os.environ.get('BLAVE_TWSTOCK_CDN_BASE', 'https://download.blave.org/data/twstock/daily/v1/')
_TW_CDN_SCHEMA      = 'twstock-daily-v1'
_TW_CDN_FIRST_DAY   = '2010-01-04'
_TW_CDN_RECHECK_S   = 600           # a manifest behind the expected day is re-asked at most this often
_TW_CDN_PUBLISHED   = (18, 5)       # Taipei: published 17:55 after the exchanges' 17:30 final + 10 min cache
_TW_CDN_WHOLE_MARKET_IDS = 40       # a batch above this reads the whole-market year files
_TW_CDN_SESSION     = None


class TwCdnUnavailable(TwPublicUnavailable):
    """The Blave CDN cannot serve this request (unreachable, switched off, id or range not on
    it) — the caller moves on to the next source."""


def _tw_cdn_dir():
    return _CACHE_DIR / 'twstock_cdn'


def _tw_cdn_get(key, etag=None, base=None):
    """GET one CDN file (under `base`, default the 台股 CDN) → (body or None when 304, etag).
    Raises TwCdnUnavailable."""
    global _TW_CDN_SESSION
    if _TW_CDN_SESSION is None:
        _TW_CDN_SESSION = requests.Session()
    headers = dict(_TW_PUBLIC_HEADERS)
    if etag:
        headers['If-None-Match'] = etag
    for attempt in range(2):
        try:
            r = _TW_CDN_SESSION.get((base or _TW_CDN_BASE) + key, headers=headers, timeout=30)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt:
                raise TwCdnUnavailable(f'{key}: {type(e).__name__}') from e
            time.sleep(1)
            continue
        if r.status_code == 304:
            return None, etag
        if r.status_code == 200:
            return r.content, r.headers.get('ETag')
        if r.status_code < 500 or attempt:
            raise TwCdnUnavailable(f'{key}: HTTP {r.status_code}')
        time.sleep(1)


def _tw_cdn_write(path, body, meta):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_path(path)
    try:
        tmp.write_bytes(body)
        _winreplace.atomic_replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    side = path.with_name(path.name + '.meta.json')
    tmp = _tmp_path(side)
    try:
        tmp.write_text(json.dumps(meta))
        _winreplace.atomic_replace(tmp, side)
    finally:
        tmp.unlink(missing_ok=True)


def _tw_cdn_meta(path):
    try:
        return json.loads(_read_text(path.with_name(path.name + '.meta.json')))
    except Exception:
        return {}


def _tw_cdn_expected_asof(now=None, published=None):
    """The latest weekday whose CDN publication time (`published`, default the 台股 CDN's) has
    passed — what a fresh manifest's `asof` should be unless that day was a holiday."""
    now = now or datetime.now(_TPE)
    hm = published or _TW_CDN_PUBLISHED
    d = now.date() if (now.hour, now.minute) >= hm else now.date() - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.strftime('%Y-%m-%d')


def _tw_official_expected_day(now=None):
    """The latest weekday whose exchange bar is final (FEED_TIMING twstock_price, 17:35)."""
    now = now or datetime.now(_TPE)
    d = now.date() if (now.hour, now.minute) >= (17, 35) else now.date() - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.strftime('%Y-%m-%d')


class _CdnSpec:
    """One Blave CDN data set: where it is cached, how a file is fetched, what its manifest must
    carry, when a day is published. Callables, read at call time, so a test that replaces
    _tw_cdn_get / _tw_cdn_dir reaches every helper."""

    def __init__(self, cache_dir, get, schema, keys, expected_asof):
        self.cache_dir, self.get, self.schema = cache_dir, get, schema
        self.keys, self.expected_asof = keys, expected_asof


_TW_CDN_SPEC = _CdnSpec(lambda: _tw_cdn_dir(), lambda key, etag=None: _tw_cdn_get(key, etag),
                        _TW_CDN_SCHEMA, ('asof', 'stocks', 'years', 'files'),
                        lambda: _tw_cdn_expected_asof())


def _tw_cdn_manifest(spec=None):
    """The CDN manifest (`spec`, default the 台股 CDN), cached; re-asked (conditional GET) only
    while its `asof` is behind the expected day, at most every _TW_CDN_RECHECK_S. Raises
    TwCdnUnavailable when there is none or Blave switched the CDN off (`enabled: false` reaches
    every desktop within the hour — a fresh manifest is still re-asked hourly: 台股 goes back to
    the exchange path, the futures one has no other source and fails)."""
    spec = spec or _TW_CDN_SPEC
    path = spec.cache_dir() / 'manifest.json'
    meta = _tw_cdn_meta(path)
    try:
        cached = json.loads(_read_text(path))
    except Exception:
        cached = None
    age = time.time() - meta.get('checked_at', 0)
    stale = (cached is None or cached.get('asof', '') < spec.expected_asof())
    if (stale and age > _TW_CDN_RECHECK_S) or age > 3600:
        try:
            body, etag = spec.get('manifest.json', meta.get('etag') if cached else None)
            if body is not None:
                try:
                    fresh = json.loads(body)
                except ValueError as e:
                    raise TwCdnUnavailable(f'manifest is not JSON ({e})') from e
                if fresh.get('schema') != spec.schema or not all(k in fresh for k in spec.keys):
                    raise TwCdnUnavailable(f"manifest schema {fresh.get('schema')!r} or keys not understood")
                cached = fresh
                _tw_cdn_write(path, body, {'etag': etag, 'checked_at': time.time()})
            else:
                _tw_cdn_write(path, _read_bytes(path), {'etag': etag, 'checked_at': time.time()})
        except TwCdnUnavailable:
            # remember the miss too, or every stock call of a backtest re-asks a dead CDN
            path.parent.mkdir(parents=True, exist_ok=True)
            path.with_name(path.name + '.meta.json').write_text(
                json.dumps({**meta, 'checked_at': time.time(), 'unreachable': True}))
            if cached is None:
                raise
    if cached is None:
        raise TwCdnUnavailable('no manifest')
    if not cached.get('enabled'):
        raise TwCdnUnavailable('switched off by Blave (manifest enabled=false)')
    return cached


def _tw_cdn_parquet(key, body):
    """Refuse a body that is not a readable parquet before it reaches the cache."""
    try:
        return pq.read_table(io.BytesIO(body))
    except Exception as e:
        raise TwCdnUnavailable(f'{key}: unreadable file ({type(e).__name__})') from e


def _tw_cdn_stock_file(stock_id, manifest):
    """One stock's CDN file → (raw DataFrame, events list, last day actually in the file).
    Downloaded when the cached copy's own last day is before the manifest's last day for the
    id. The cached copy's last day is read from the file, never copied from the manifest: a
    CDN edge can still serve the previous version for a few minutes after a publication,
    and that copy must not count as current."""
    entry = manifest['stocks'].get(stock_id)
    if entry is None:
        raise TwCdnUnavailable(f'{stock_id} is not on the CDN')
    key = f'stock/{stock_id}.parquet'
    path = _tw_cdn_dir() / 'stock' / f'{stock_id}.parquet'
    meta = _tw_cdn_meta(path)
    if not path.exists() or meta.get('last', '') < entry[2]:
        body, etag = _tw_cdn_get(key, meta.get('etag') if path.exists() else None)
        if body is not None:
            table = _tw_cdn_parquet(key, body)
            dates = table.column('date').to_pandas()
            last = str(pd.Timestamp(dates.max()).date()) if len(dates) else ''
            _tw_cdn_write(path, body, {'etag': etag, 'last': last})
    try:
        table = _read_table(path)
    except Exception as e:
        raise TwCdnUnavailable(f'{key}: unreadable cached file ({type(e).__name__})') from e
    events = json.loads((table.schema.metadata or {}).get(b'blave.events', b'[]'))
    return table.to_pandas(), events, _tw_cdn_meta(path).get('last', '')


def _tw_cdn_events_frame(events, end):
    """[[date, prev_close, ref_price, kind], …] → the frame _tw_forward_adjust takes. Every
    event up to `end`, not from the window's start: see _tw_cdn_adjust_fill."""
    ev = pd.DataFrame([(pd.Timestamp(d), float(p), float(r)) for d, p, r, *_ in events],
                      columns=['date', 'prev_close', 'ref_price']).set_index('date')
    ev.insert(0, 'stock_id', '')
    end_ts = pd.Timestamp(end) if end else pd.Timestamp.max
    return ev[ev.index <= end_ts]


def _tw_cdn_bars(raw, fill=True):
    """CDN rows → the fetch_twstock_price frame, built exactly as _tw_daily_frame builds it
    (untraded prices null → forward-filled). fill=False keeps the untraded rows null, for a
    frame that is adjusted before it is filled (_tw_cdn_adjust_fill)."""
    if raw.empty:
        return pd.DataFrame(columns=_TW_DAILY_COLS)
    df = pd.DataFrame({'Open': raw['open'].values, 'High': raw['high'].values, 'Low': raw['low'].values,
                       'Close': raw['close'].values, 'Volume': raw['volume'].values},
                      index=pd.DatetimeIndex(pd.to_datetime(raw['date']), name='date')).sort_index()
    df = df.astype(float).replace(0, float('nan'))
    return df.ffill() if fill else df


def _tw_cdn_adjust_fill(df, events, adjust, first_bar):
    """Unfilled CDN bars → adjusted (when asked), then forward-filled.

    The factors accumulate from the stock's first CDN day (`first_bar`, 2010-01-04 at the
    earliest), whatever the window: a stock gets one adjusted series, so two backtests with
    different starts see the same prices on the days they share. It is not the Blave endpoint's
    series: that one accumulates from before 2010 (and through 興櫃 days the CDN does not carry)
    and each is rounded to 2 decimals on its own level, so the ratio between them drifts and a
    low-priced stock's daily returns differ (6235, 2609: up to ~0.4% a day). The two are never
    joined as they are — a late CDN takes only its missing days from Blave, put on this base
    (_tw_blave_tail). attrs['tw_factor'] is the unrounded factor on the last row, for that.

    Adjusting first is what
    the Blave endpoint does: a halted day has no price there, so an ex-date that falls inside a
    halt (6242 2016-08-31, 1805 2011-09-08 減資) shows the last traded adjusted price until the
    stock trades again. Filling first would carry the pre-event price into the event day and
    put a fake jump there, undone on the resumption day."""
    factor = [1.0]
    if adjust and not df.empty:
        df = _tw_forward_adjust(df, events, first_bar, factor)
    df = df.ffill()
    df.attrs['tw_factor'] = factor[-1]
    return df


def _tw_slice(df, start, end):
    end_ts = pd.Timestamp(end) + pd.Timedelta(days=1) if end else pd.Timestamp.max
    return df[(df.index >= pd.Timestamp(start)) & (df.index < end_ts)]


def _fetch_twstock_daily_cdn(stock_id, start, end, adjust=False):
    """Daily OHLCV for one stock from the Blave CDN (the exchanges' numbers, see the block
    comment). Final days the CDN has not published yet (17:35–18:05 on a trading day, or a late
    publication) are filled from the exchange path for those days only — on the desktop; a
    cloud machine never asks the exchange and leaves that to its caller (_tw_cdn_lagging).
    attrs['asof'] = the day
    the frame is complete through (the CDN's asof, or the latest 17:35 final once the exchange
    answered for the days after it). Raises TwCdnUnavailable when the CDN cannot serve the
    request; the caller falls back."""
    if end is None and (datetime.now(_TPE) + timedelta(days=1)).strftime('%Y-%m-%d') < start:
        df = _tw_daily_frame([])
        df.attrs['source'] = 'TWSE/TPEx'
        return df
    manifest = _tw_cdn_manifest()
    if start < manifest.get('first_day', _TW_CDN_FIRST_DAY):
        raise TwCdnUnavailable(f'the CDN starts {_TW_CDN_FIRST_DAY} (asked from {start})')
    raw, events, file_last = _tw_cdn_stock_file(stock_id, manifest)
    entry = manifest['stocks'][stock_id]
    market = entry[0]
    final = _tw_official_expected_day()
    asof = manifest['asof']
    if file_last < entry[2]:
        asof = min(asof, file_last)   # an edge copy older than the manifest says: its own last day is what we have
    elif file_last > asof:
        # Around a publication the file is a day ahead of the manifest (uploaded last, re-asked
        # every _TW_CDN_RECHECK_S). It carries that day's bar and events together, the ones served
        # once the manifest names them: its own last day is what we have, up to the latest final.
        # Asking the exchange or Blave for that day as well would put it in twice.
        asof = max(asof, min(file_last, final))
    df = _tw_cdn_bars(raw, fill=False)
    df = df[df.index <= pd.Timestamp(asof)]
    ev = _tw_cdn_events_frame(events, end)
    want_to = end or datetime.now(_TPE).strftime('%Y-%m-%d')
    complete = asof
    if want_to > asof and final > asof and tw_market_public_allowed():
        tail_start = (pd.Timestamp(asof) + pd.Timedelta(days=1)).strftime('%Y-%m-%d')
        try:
            extra = _fetch_twstock_daily_public(stock_id, tail_start, end, adjust=False)
            # before 17:35 the exchange already shows today's 14:00 / 15:30 version: not final
            idx = pd.DatetimeIndex(extra.index)   # an empty answer has a plain index
            extra = extra[(idx > pd.Timestamp(asof)) & (idx <= pd.Timestamp(final))]
            if not extra.empty:
                df = pd.concat([df, extra[_TW_DAILY_COLS]])
                if adjust:
                    ev = pd.concat([ev, _tw_exright_for(stock_id, market, tail_start, end)])
            complete = final
        except Exception as e:
            print(f"  ⚠️  {stock_id} daily bars: days after the CDN's {asof} not available from the exchange "
                  f"({type(e).__name__}: {str(e)[:120]}) — serving through {asof}")
    df = _tw_slice(_tw_cdn_adjust_fill(df, ev, adjust, entry[1]), start, end)
    df.attrs['source'] = 'TWSE' if market == 'twse' else 'TPEx'
    df.attrs['via'] = 'Blave CDN'
    df.attrs['asof'] = complete
    return df


def _tw_cdn_hashed(key, manifest, covered_from=None, spec=None, keep=False):
    """A whole-market file (year/<YYYY>.parquet, recent.parquet, events.parquet) checked by the
    sha256 the manifest names for it: downloaded until the bytes match (an edge copy from
    before the publication does not), then served from the cache. covered_from (the open
    year): a cached copy whose own last day reaches it is kept even if the year has grown
    since — recent.parquet carries those days, so a whole-market user does not re-download
    the open year every day. keep: a download that fails leaves the cached copy in use instead of
    raising (its meta sha256 is then not the manifest's — _twfut_cdn_kept)."""
    spec = spec or _TW_CDN_SPEC
    want = manifest['files'].get(key)
    if want is None:
        raise TwCdnUnavailable(f'{key} is not in the manifest')
    path = spec.cache_dir() / key
    meta = _tw_cdn_meta(path)
    if path.exists() and covered_from and meta.get('last', '') >= covered_from:
        return path
    if not path.exists() or meta.get('sha256') != want:
        try:
            body, etag = spec.get(key, meta.get('etag') if path.exists() else None)
            table = None if body is None else _tw_cdn_parquet(key, body)
        except TwCdnUnavailable:
            if not (keep and path.exists()):
                raise
            return path
        if body is not None:
            got = hashlib.sha256(body).hexdigest()
            if got != want:
                print(f"  ⚠️  {key}: the CDN served a copy older than its manifest — using it, asking again next call")
            last = ''
            if 'date' in table.column_names and table.num_rows:
                last = str(pd.Timestamp(table.column('date').to_pandas().max()).date())
            _tw_cdn_write(path, body, {'etag': etag if got == want else None, 'sha256': got, 'last': last})
    return path


def _tw_cdn_whole_market(ids, start, end, manifest):
    """Rows for `ids` from the whole-market year files + recent.parquet and the events table,
    each checked against the manifest's sha256. → (rows with stock_id, events frame). Around a
    publication the rows can reach past the manifest's asof; the caller cuts them."""
    last = min(end or manifest['asof'], manifest['asof'])
    want = [y for y in sorted(manifest['years']) if y.isdigit() and len(y) == 4 and start[:4] <= y <= last[:4]]
    frames = []
    for y in want:
        info = manifest['years'][y]
        path = _tw_cdn_hashed(f'year/{y}.parquet', manifest,
                              None if info.get('immutable') else manifest.get('recent_from'))
        frames.append(_read_table(path, filters=[('stock_id', 'in', list(ids))]).to_pandas())
    recent = _tw_cdn_hashed('recent.parquet', manifest)
    events = _tw_cdn_hashed('events.parquet', manifest)
    frames.append(_read_table(recent, filters=[('stock_id', 'in', list(ids))]).to_pandas())
    rows = pd.concat(frames, ignore_index=True)
    rows['date'] = pd.to_datetime(rows['date'])
    rows = rows.drop_duplicates(['stock_id', 'date'], keep='last')
    ev = _read_parquet(events)
    ev = ev[ev['stock_id'].isin(ids)]
    return rows, ev


def _tw_cdn_refuse_behind(frames, end, manifest, due_hm, label):
    """CDN frames ({id: df}) that stop before the latest 17:35 final the window asks for (a late
    CDN the exchange could not fill in): FeedNotPublished in a live scope — a live tick (incl.
    wait_for_bar's priming) must not compute on the older day while Blave-access machines have
    the final one — else a ⚠️ line; attrs['asof'] names the day either way."""
    behind, need = _tw_cdn_behind(frames, end, manifest)
    if not behind:
        return
    asof = min(frames[sid].attrs['asof'] for sid in behind)
    if _live_feeds:
        global _feed_refused
        due = pd.Timestamp(f"{need} {'%02d:%02d' % due_hm}", tz='Asia/Taipei')
        err = FeedNotPublished('twstock_price', need, due, pd.Timestamp(asof))
        if _feed_refused is None:
            _feed_refused = err
        raise err
    print(f"  ⚠️  {label}: Blave CDN data ends {asof}, the latest exchange final is {need} — "
          f"{len(behind)} of {len(frames)} id(s) served through {asof} (df.attrs['asof'])")


def _tw_cdn_behind(frames, end, manifest):
    """→ (ids whose CDN frame stops before the latest 17:35 final the window asks for, that day)."""
    need = min(end or datetime.now(_TPE).strftime('%Y-%m-%d'), _tw_official_expected_day())
    if not manifest:
        return [], need
    # an id that did not trade on the CDN's last day (suspended, delisted) says nothing about lag
    return sorted(sid for sid, df in frames.items()
                  if sid in manifest['stocks'] and _tw_cdn_traded_last_day(sid, manifest)
                  and df.attrs.get('via') == 'Blave CDN' and df.attrs.get('asof', need) < need), need


def _tw_cdn_traded_last_day(sid, manifest):
    return manifest['stocks'][sid][2] >= manifest['asof']


def tw_not_trading(ids, day=None):
    """Of `ids`, the stocks the cached CDN manifest lists that are absent from `day`'s exchange
    daily table (default: its last day) — delisted, or halted the whole day: no bar is coming for
    them. A listed stock with no trades that day keeps its table row (close null), so it counts
    as trading here; only lib.bar_ready's 30-day rule catches one that stays untraded. Empty
    while the manifest does not reach `day` yet: a stock halted the day before may trade on it,
    and its bar then comes with the CDN's next file. Reads the cached file only, never the
    network; empty without one. lib.bar_ready's `inactive` for a Taiwan Type C universe."""
    try:
        manifest = json.loads(_read_text(_tw_cdn_dir() / 'manifest.json'))
        if day is not None and manifest['asof'] < day:
            return set()
        if day is None:
            return {str(i) for i in ids if str(i) in manifest['stocks']
                    and not _tw_cdn_traded_last_day(str(i), manifest)}
        return {str(i) for i in ids if str(i) in manifest['stocks'] and manifest['stocks'][str(i)][2] < day}
    except Exception:
        return set()


def _tw_cdn_lagging(frames, end, manifest, headers):
    """Ids whose CDN frame is short of the latest final — the caller asks Blave for the missing
    days (_tw_blave_tail), which it has from 17:35, before the CDN publishes. On a cloud machine
    (no exchange to fill or probe with) a gap whose weekdays are all closed in the holiday table
    is no gap: those frames' attrs['asof'] move up to the final day and nothing lags. An unknown
    table counts as a session, so the worst case is a Blave call, never a short frame taken as
    complete."""
    behind, need = _tw_cdn_behind(frames, end, manifest)
    if not behind or tw_market_public_allowed():
        return behind
    since = min(frames[sid].attrs['asof'] for sid in behind)
    days = pd.bdate_range(pd.Timestamp(since) + pd.Timedelta(days=1), pd.Timestamp(need))
    if any(is_tw_trading_day(d, headers) is not False for d in days):
        return behind
    for sid in behind:
        frames[sid].attrs['asof'] = need
    return []


def _tw_tail_events(raw_close, adj_close):
    """Cumulative event factor on each day after the first of `raw_close`, read from how the
    Blave adjusted close moves against the raw one; a move within the 2-decimal rounding of the
    adjusted prices is no event. None when the adjusted series lacks one of those days."""
    if adj_close is None:
        return None
    a = adj_close.reindex(raw_close.index)
    if a.isna().any() or raw_close.isna().any() or (raw_close <= 0).any():
        return None
    step = (a / a.shift()) / (raw_close / raw_close.shift())
    bound = 0.005 * (1 / a + 1 / a.shift()) * 1.01 + 1e-9
    return step.where((step - 1).abs() > bound, 1.0).iloc[1:].cumprod()


def _tw_blave_tail(frames, ids, end, adjust, fetch):
    """The days a lagging CDN frame lacks (`ids` in `frames`, each from its attrs['asof'] to the
    latest 17:35 final), from Blave, on the CDN's adjustment base; frames are replaced in place.
    The history stays the CDN's: Blave's adjusted series is on another base (see
    _tw_cdn_adjust_fill), so joining it as it is would make a backtest's returns depend on the
    hour it ran. A tail day is Blave's raw bar × the CDN frame's factor on its last day
    (attrs['tw_factor']) × any event Blave's adjusted series shows since — on a day with no event,
    the very number the CDN publishes. fetch(ids, start, adjust) → {id: Blave frame}; it may raise.

    attrs['asof'] becomes the tail's last day, or the latest final when Blave has that day for
    some id of the same request on the same exchange (an id without it did not trade). An id Blave has no bar for on
    the CDN's last day (nothing to join on), or no adjusted day to read an event from, is left
    as it was — _tw_cdn_refuse_behind then sees it short."""
    cap = min(end, _tw_official_expected_day()) if end else _tw_official_expected_day()
    groups = {}
    for sid in ids:
        groups.setdefault(frames[sid].attrs['asof'], []).append(sid)
    for asof, group in groups.items():
        raw = fetch(group, asof, False)
        adj = fetch(group, asof, True) if adjust else {}
        tails = {}
        for sid in group:
            df, r = frames[sid], raw.get(sid)
            if r is None or pd.Timestamp(asof) not in r.index or (adjust and 'tw_factor' not in df.attrs):
                continue
            r = r[(r.index >= pd.Timestamp(asof)) & (r.index <= pd.Timestamp(cap))]
            tail = r[r.index > pd.Timestamp(asof)].reindex(columns=df.columns)
            if adjust and not tail.empty:
                a = adj.get(sid)
                ev = _tw_tail_events(r['Close'], None if a is None or a.empty else a['Close'])
                if ev is None:
                    continue
                cols = [c for c in ('Open', 'High', 'Low', 'Close') if c in tail.columns]
                tail[cols] = tail[cols].mul(ev * df.attrs['tw_factor'], axis=0).round(2)
            tails[sid] = tail
        # per market: Blave takes each exchange's closing file on its own, one can be in while
        # the other is not
        reached = {frames[sid].attrs.get('source') for sid, t in tails.items()
                   if not t.empty and t.index[-1] == pd.Timestamp(cap)}
        for sid, tail in tails.items():
            df = frames[sid]
            if df.attrs.get('source') in reached:
                upto = cap
            elif not tail.empty:
                upto = str(tail.index[-1].date())
            else:
                continue
            out = pd.concat([df, tail]) if not tail.empty else df.copy()
            out.attrs = {**df.attrs, 'asof': upto, 'tail_via': 'Blave',
                         'tail_from': str(tail.index[0].date()) if not tail.empty else None}
            frames[sid] = out


def _tw_final_only(df):
    """Drop a bar after the latest 17:35 final: before then the exchange shows today's 14:00 /
    15:30 version, which a CDN-served id never carries."""
    return df[pd.DatetimeIndex(df.index) <= pd.Timestamp(_tw_official_expected_day())]


def _tw_cdn_whole_complete(ids, end, manifest):
    """The day whole-market rows are complete through: the manifest's asof, or the latest 17:35
    final when the exchange shows no session after it (a holiday). A few listed ids are probed
    rather than every one — the probe only tells "the CDN is late" from "there was no session"."""
    asof, final = manifest['asof'], _tw_official_expected_day()
    recent_last = _tw_cdn_meta(_tw_cdn_dir() / 'recent.parquet').get('last') or asof
    if recent_last != asof:
        # an edge copy from before the publication: its own last day. A copy ahead of the manifest:
        # still the manifest's, for the events table may not have that day's events yet
        return min(recent_last, asof)
    if (end or datetime.now(_TPE).strftime('%Y-%m-%d')) <= asof or final <= asof:
        return asof
    if not tw_market_public_allowed():
        return asof   # cloud: no exchange probe; _tw_cdn_lagging reads the holiday table instead
    after = (pd.Timestamp(asof) + pd.Timedelta(days=1)).strftime('%Y-%m-%d')
    for sid in [i for i in ids if manifest['stocks'][i][2] == asof][:3]:
        try:
            got = _fetch_twstock_daily_public(sid, after, end, adjust=False)
        except Exception:
            return asof
        idx = pd.DatetimeIndex(got.index)
        if ((idx > pd.Timestamp(asof)) & (idx <= pd.Timestamp(final))).any():
            return asof
    return final


def _twstock_cdn_frames(on_cdn, start, end, adjust, manifest):
    """The CDN's part of a batch: {id: frame} for ids the manifest lists (per stock, or the
    whole-market files above _TW_CDN_WHOLE_MARKET_IDS ids) → (frames, whole). For an id it lists
    the CDN is authoritative: no rows in the window (listed later, delisted before) is an empty
    frame, not a crawl elsewhere. An id it could not serve is left out for the next source."""
    results = {}
    whole = len(on_cdn) > _TW_CDN_WHOLE_MARKET_IDS
    if whole:
        try:
            rows, ev = _tw_cdn_whole_market(on_cdn, start, end, manifest)
            complete = _tw_cdn_whole_complete(on_cdn, end, manifest)
            rows = rows[rows['date'] <= pd.Timestamp(complete)]   # a later day comes with the tail, or it is in twice
        except Exception as e:
            print(f"  ⚠️  台股 batch: Blave CDN whole-market files unavailable ({type(e).__name__}: {str(e)[:100]}) "
                  f"— fetching each id")
            whole, rows, ev = False, None, None
    if whole:
        for sid in on_cdn:
            df = _tw_daily_frame([])
            df.attrs['source'] = 'TWSE' if manifest['stocks'][sid][0] == 'twse' else 'TPEx'
            df.attrs['via'] = 'Blave CDN'
            df.attrs['asof'] = complete
            results[sid] = df
        for sid, g in rows.groupby('stock_id'):
            e = ev[ev['stock_id'] == sid]
            e = e.assign(date=pd.to_datetime(e['date'])).set_index('date')[['stock_id', 'prev_close', 'ref_price']]
            df = _tw_slice(_tw_cdn_adjust_fill(_tw_cdn_bars(g, fill=False), e, adjust,
                                               manifest['stocks'][sid][1]), start, end)
            df.attrs['source'] = 'TWSE' if manifest['stocks'][sid][0] == 'twse' else 'TPEx'
            df.attrs['via'] = 'Blave CDN'
            df.attrs['asof'] = complete
            results[sid] = df
    elif on_cdn:
        def _one(sid):
            try:
                return sid, _fetch_twstock_daily_cdn(sid, start, end, adjust)
            except Exception:
                return sid, None
        asof = manifest['asof']
        lagging = (end or datetime.now(_TPE).strftime('%Y-%m-%d')) > asof and _tw_official_expected_day() > asof
        # a late CDN sends every id to the exchange for its tail: one id per market first warms
        # the market list and that market's year tables, so the pool does not fetch them N times
        first = list({manifest['stocks'][sid][0]: sid for sid in reversed(on_cdn)}.values()) \
            if lagging and tw_market_public_allowed() else []
        for sid in first:
            _, df = _one(sid)
            if df is not None:
                results[sid] = df
        with ThreadPoolExecutor(max_workers=8) as pool:
            for fut in as_completed([pool.submit(_one, sid) for sid in on_cdn if sid not in first]):
                sid, df = fut.result()
                if df is not None:
                    results[sid] = df
    return results, whole


def _twstock_batch(blave_call, stock_ids, start, end, adjust, headers=None):
    """Batch daily bars. 'cdn' (the default, see _twstock_daily_source): the Blave CDN for every
    id it lists from its first day on, then `blave_call(ids)` for the rest — ids the CDN does not
    list (興櫃, a listing newer than the manifest), a start before 2010-01-04, a CDN that is down;
    an id whose CDN frame stops before the latest final (_tw_cdn_lagging) keeps it and takes only
    the missing days from Blave (_tw_blave_tail). Without Blave access
    (DataAccessError, 401/403) the desktop goes on to the key-free single-stock chain for what is
    still missing; a cloud machine raises the access error. Ids still missing → BatchIncomplete.
    A CDN frame still short of the latest final → FeedNotPublished in a live scope, else a ⚠️
    line; attrs['asof'] names the day. 'blave' / 'public': `blave_call` alone, as before."""
    if _twstock_daily_source() != 'cdn':
        return blave_call(list(stock_ids))
    ids = list(dict.fromkeys(stock_ids))
    free = tw_market_public_allowed()
    try:
        manifest = _tw_cdn_manifest()
    except TwCdnUnavailable as e:
        print(f"  ⚠️  台股 batch: Blave CDN unavailable ({e}) — asking Blave"
              + (", then the exchange" if free else ""))
        manifest = None
    first_day = (manifest or {}).get('first_day', _TW_CDN_FIRST_DAY)
    on_cdn = [i for i in ids if i in manifest['stocks']] if manifest and start >= first_day else []
    results, whole = _twstock_cdn_frames(on_cdn, start, end, adjust, manifest) if on_cdn else ({}, False)
    lagging = _tw_cdn_lagging(results, end, manifest, headers)
    if lagging:
        def _tail(group, s, adj):
            try:
                return _tw_blave_daily_batch(group, s, end, headers, adj)
            except BatchIncomplete as e:
                return e.partial
        try:
            _tw_blave_tail(results, lagging, end, adjust, _tail)
        except Exception as e:
            if not _no_blave_access(e):
                print(f"  ⚠️  台股 batch: Blave failed for the days after the CDN's ({type(e).__name__}: "
                      f"{str(e)[:100]}) — serving the CDN through its day")
    rest = [i for i in ids if i not in results]
    no_access = None
    if rest:
        try:
            got = blave_call(rest)
        except BatchIncomplete as e:
            raise BatchIncomplete(str(e), {**results, **e.partial}, e.failed) from e
        except DataAccessError as e:
            got, no_access = None, e
        except requests.HTTPError as e:
            if getattr(e.response, 'status_code', None) not in (401, 403):
                raise
            got, no_access = None, e
        if got is not None:
            results.update(got)
    missing = [i for i in rest if i not in results]
    if missing and no_access is not None:
        if not free:
            raise no_access
        if start < first_day and len(missing) > _TW_CDN_WHOLE_MARKET_IDS:
            # the exchange path is ~200 throttled requests per listed stock: hours for a universe
            raise BatchIncomplete(
                f'台股 daily batch without Blave access starts {first_day} on the Blave CDN (asked from {start}); '
                f'ask from {first_day}, or for at most {_TW_CDN_WHOLE_MARKET_IDS} ids, or with Blave data access.',
                results, missing)
        failed = []
        for sid in missing:
            try:
                results[sid] = _tw_final_only(_fetch_twstock_daily_free(sid, start, end, adjust))
            except Exception as e:
                print(f"  ⚠️  {sid} daily bars: no key-free source could serve it ({type(e).__name__}: {str(e)[:100]})")
                failed.append(sid)
        if failed:
            raise BatchIncomplete(
                f'台股 daily batch without Blave access: {len(failed)} of {len(ids)} ids could not be fetched '
                f'from the Blave CDN or the key-free sources: {failed[:20]}', results, failed)
    _tw_cdn_refuse_behind(results, end, manifest, (17, 35) if not whole else _TW_CDN_PUBLISHED, '台股 batch')
    # Blave leaves out an id it has no rows for; so does this
    return {sid: results[sid] for sid in ids if sid in results}


def _no_blave_access(e):
    return isinstance(e, DataAccessError) or (
        isinstance(e, requests.HTTPError) and getattr(e.response, 'status_code', None) in (401, 403))


def _twstock_daily(stock_id, start, end, headers, adjust, blave_fn):
    """Source chain for the two daily entries, logging which one served:
    'cdn' (the default) Blave CDN → Blave (`blave_fn`; a desktop without data access falls
    straight through) → exchange → FinMind free, the last two on the desktop only; a CDN frame
    short of the latest final (_tw_cdn_lagging) takes the missing days from Blave (_tw_blave_tail).
    'public' exchange → FinMind free → Blave; 'blave' the Blave endpoint only — and so does a
    malformed `start`, whose Blave 400 names the expected format."""
    try:
        datetime.strptime(start, '%Y-%m-%d')
        well_formed = True
    except (TypeError, ValueError):
        well_formed = False
    source = _twstock_daily_source() if well_formed else 'blave'

    def _blave():
        df = blave_fn()
        df.attrs['source'] = 'Blave'
        logging.info('%s daily bars served by Blave', stock_id)
        return df

    if source == 'cdn':
        errors, df = [], None
        try:
            df = _fetch_twstock_daily_cdn(stock_id, start, end, adjust)
            manifest = _tw_cdn_manifest()
        except Exception as e:
            errors.append(e)
            print(f"  ⚠️  {stock_id} daily bars: Blave CDN failed ({type(e).__name__}: {str(e)[:120]}) — trying Blave")
        if not errors:
            if _tw_cdn_lagging({stock_id: df}, end, manifest, headers):
                frames = {stock_id: df}
                try:
                    _tw_blave_tail(frames, [stock_id], end, adjust, lambda group, s, adj: {
                        i: _tw_blave_daily(i, s, end, headers, adj) for i in group})
                except Exception as e:
                    if not _no_blave_access(e):
                        print(f"  ⚠️  {stock_id} daily bars: Blave failed ({type(e).__name__}: {str(e)[:120]}) "
                              f"— serving the CDN through {df.attrs['asof']}")
                df = frames[stock_id]
            # outside the try: a refusal must not send the chain on to the next source
            _tw_cdn_refuse_behind({stock_id: df}, end, manifest, (17, 35), f'{stock_id} daily bars')
            logging.info('%s daily bars served by the Blave CDN (%s)', stock_id, df.attrs['source'])
            return df
        free = tw_market_public_allowed()
        try:
            return _blave()
        except Exception as e:
            errors.append(e)
            if not free:
                raise e from errors[0]
            if not _no_blave_access(e):
                print(f"  ⚠️  {stock_id} daily bars: Blave failed ({type(e).__name__}: {str(e)[:120]}) — trying the exchange")
        try:
            df = _tw_final_only(_fetch_twstock_daily_free(stock_id, start, end, adjust))
            logging.info('%s daily bars served by %s', stock_id, df.attrs['source'])
            return df
        except Exception as e:
            # Same contract as the 'public' chain: "no Blave access" surfaces as the gate error
            # carrying the free sources' failure, so a caller can tell an outage from a paywall.
            if isinstance(errors[-1], DataAccessError):
                raise errors[-1] from e
            raise e from errors[-1]

    free_err = None
    if source == 'public':
        try:
            df = _fetch_twstock_daily_free(stock_id, start, end, adjust)
            logging.info('%s daily bars served by %s', stock_id, df.attrs['source'])
            return df
        except Exception as e:
            free_err = e
            print(f"  ⚠️  {stock_id} daily bars: free sources failed ({type(e).__name__}: "
                  f"{str(e)[:120]}) — trying Blave")
    try:
        return _blave()
    except DataAccessError as e:
        # Keep the free chain's failure on the gate error: without it a caller reads "no Blave
        # access" where the true cause is the exchange / FinMind being down.
        if free_err is not None:
            raise e from free_err
        raise


def _tw_daily_note(frames, start):
    """BLAVE_TW_DAILY_NOTE=<path> (set by the strategy-library update machine, api oos_machine): one
    JSON line per Taiwan daily request counting its frames by where they came from — 'cdn',
    'cdn+blave_tail', 'blave' (an id the CDN does not list, a start before it), 'blave_not_cdn' (an
    id the CDN lists, served by Blave because the CDN failed: another adjustment base) or
    'exchange' (an exchange path, or the empty frame of a window not begun yet) — so a run can
    tell whether its history is the CDN's. Unset: nothing."""
    path = os.environ.get('BLAVE_TW_DAILY_NOTE')
    if not path:
        return
    try:
        m = json.loads(_read_text(_tw_cdn_dir() / 'manifest.json'))
        listed = set(m['stocks']) if start >= m.get('first_day', _TW_CDN_FIRST_DAY) else set()
    except Exception:
        listed = None   # the CDN never answered: count Blave as standing in for it
    kinds, off = {}, []
    for sid, df in frames.items():
        if df.attrs.get('via') == 'Blave CDN':
            k = 'cdn+blave_tail' if df.attrs.get('tail_via') else 'cdn'
        elif df.attrs.get('source') in ('TWSE', 'TPEx', 'TWSE/TPEx', 'FinMind'):
            k = 'exchange'
        else:
            k = 'blave_not_cdn' if listed is None or sid in listed else 'blave'
        kinds[k] = kinds.get(k, 0) + 1
        if k == 'blave_not_cdn':
            off.append(sid)
    try:
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'kinds': kinds, 'not_cdn': off[:20]}) + '\n')
    except OSError:
        pass


def _fetch_twstock_price_raw(stock_id, start, end, headers):
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twstock/price_adj/{stock_id}',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame(columns=['Open', 'Close'])
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    df = df.set_index('date').sort_index()[['open', 'close']].rename(
        columns={'open': 'Open', 'close': 'Close'}).astype(float)
    return df.replace(0, float('nan')).ffill()


def _tw_blave_daily(stock_id, start, end, headers, adjust):
    """One stock's daily bars from the Blave endpoint (price_adj / price), through its cache."""
    raw_fn = _fetch_twstock_price_raw if adjust else _fetch_twstock_price_nonadj_raw
    return _extend_cache_monthly(
        'twstock_price3' if adjust else 'twstock_price_nonadj', {'id': stock_id},
        lambda s, e: raw_fn(stock_id, s, e, headers), start, end)


def fetch_twstock_price_adj(stock_id, start, end, headers):
    """台股向後調整日K（除權息還原價）. Returns DataFrame with Open/Close columns.
    Use for backtesting — prices are dividend-adjusted so returns are comparable across time.

    Served without a key from the stock's own exchange (TWSE / TPEx, adjusted with their
    除權息計算結果表), then FinMind's free tier, then the Blave endpoint — see
    _fetch_twstock_daily_public; df.attrs['source'] names the one that answered."""
    df = _twstock_daily(stock_id, start, end, headers, True,
                        lambda: _tw_blave_daily(stock_id, start, end, headers, True))
    _tw_daily_note({stock_id: df}, start)
    return df[['Open', 'Close']] if {'Open', 'Close'} <= set(df.columns) else df


def _fetch_twstock_price_nonadj_raw(stock_id, start, end, headers):
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twstock/price/{stock_id}',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame(columns=['Open', 'High', 'Low', 'Close', 'Volume'])
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    cols = [c for c in ['open', 'high', 'low', 'close', 'volume'] if c in df.columns]
    df = df.set_index('date').sort_index()[cols].rename(
        columns={'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close', 'volume': 'Volume'}).astype(float)
    return df.replace(0, float('nan')).ffill()


def fetch_twstock_price(stock_id, start, end, headers):
    """台股原始日K（未除權息）. Returns DataFrame with Open/High/Low/Close/Volume columns.
    Use for visualization/charting — matches prices users see on broker apps.
    Do NOT use for backtesting (dividends cause artificial price drops that distort signals).

    Served without a key from the stock's own exchange (TWSE STOCK_DAY / TPEx tradingStock;
    Volume in shares, TPEx rounded to the thousand), then FinMind's free tier, then the Blave
    endpoint — see _fetch_twstock_daily_public; df.attrs['source'] names the one that
    answered."""
    df = _twstock_daily(stock_id, start, end, headers, False,
                        lambda: _tw_blave_daily(stock_id, start, end, headers, False))
    _tw_daily_note({stock_id: df}, start)
    return _sanity_check_ohlc(df, f'{stock_id} twstock price')


def fetch_twstock_quote(stock_id, headers):
    """台股即時報價快照（約 10 秒更新）. Returns a flat dict — NOT a DataFrame, since a quote
    is a single point-in-time observation with no date range to index on. Keys: open/high/low/close
    (today so far), change_price, change_rate, average_price, volume (latest tick), total_volume
    (day cumulative), amount, total_amount, yesterday_volume, buy_price/buy_volume (best bid),
    sell_price/sell_volume (best ask), volume_ratio, quote_time (full timestamp), stock_id,
    tick_type (0=indeterminate/1=sell-initiated/2=buy-initiated).
    No local cache — the server enforces a 10s Redis TTL; every call means "right now"."""
    r = _retry_get(f'{BASE}/studio/market/twstock/quote/{stock_id}', headers=headers, timeout=30)
    return r.json().get('data', {})


def fetch_twstock_quote_batch(stock_ids, headers):
    """Batch 即時報價（最多 50 檔）. Returns dict {stock_id: quote_dict}, same fields as
    fetch_twstock_quote per entry. No local cache, same as the single-stock version."""
    r = _retry_get(f'{BASE}/studio/market/twstock/quote', headers=headers,
                    params={'stock_ids': ','.join(stock_ids)}, timeout=30)
    return r.json().get('data', {})


def fetch_twstock_quote_all(headers):
    """Whole-market 即時報價 snapshot in one request (~2,800 rows) — a DataFrame indexed by
    stock_id, same fields as fetch_twstock_quote per row. For screening the whole market on
    today's change / volume ratio; fetch_twstock_quote_batch stays the call for a known list.
    No local cache, same as the single-stock version (server cache 10 s)."""
    r = _retry_get(f'{BASE}/studio/market/twstock/quote/all', headers=headers, timeout=60)
    df = pd.DataFrame(r.json().get('data', []))
    if df.empty:
        return df
    if 'stock_id' not in df.columns:
        raise ValueError(f'fetch_twstock_quote_all: the api rows carry no stock_id (columns: {list(df.columns)})')
    return df.set_index('stock_id')


# ── Taiwan stock minute-line OHLCV ────────────────────────────────────────────

_TWSTOCK_MINUTE_CHUNK_DAYS = {'1d': 3650, '1m': 28, '5m': 28, '15m': 28, '30m': 28, '60m': 28}
# Server-side per-request range caps — also used as the default lookback window
# when start is omitted, matching the endpoint's own default.
_TWSTOCK_MINUTE_MAX_DAYS = {'1d': 3650, '1m': 31, '5m': 62, '15m': 93, '30m': 186, '60m': 365}


def _fetch_twstock_minute_raw(stock_id, schema, start, end, headers, adjust=False):
    s = datetime.strptime(start, '%Y-%m-%d')
    e = datetime.utcnow() if not end else datetime.strptime(end, '%Y-%m-%d')
    chunk_days = _TWSTOCK_MINUTE_CHUNK_DAYS.get(schema, 28)

    chunks, cursor = [], s
    while cursor < e:
        chunk_end = min(cursor + timedelta(days=chunk_days), e)
        chunks.append((cursor.strftime('%Y-%m-%d'), chunk_end.strftime('%Y-%m-%d')))
        cursor = chunk_end

    def _fetch_one(cs, ce):
        r = _retry_get(
            f'{BASE}/studio/market/twstock/minute/ohlcv/{stock_id}/{schema}',
            headers=headers,
            params={'start': cs, 'end': ce, 'adjust': '1' if adjust else '0'},
            timeout=60,
        )
        return r.json().get('data', [])

    rows = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(_fetch_one, cs, ce): (cs, ce) for cs, ce in chunks}
        for future in as_completed(futures):
            rows.extend(future.result())

    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df['time'] = pd.to_datetime(df['ts'], utc=True)
    df = df.set_index('time').sort_index()
    df = df[~df.index.duplicated(keep='first')]
    df = df.rename(columns={'open': 'Open', 'high': 'High', 'low': 'Low',
                             'close': 'Close', 'volume': 'Volume'})
    return df[['Open', 'High', 'Low', 'Close', 'Volume']].astype(float)


def fetch_twstock_ohlcv(stock_id, schema, headers, start=None, end=None, adjust=False):
    """台股現股分線 OHLCV. Returns DataFrame with Open/High/Low/Close/Volume columns.

    stock_id: any listed TWSE/TPEx security (e.g. '2330')
    schema: '1d' | '1m' | '5m' | '15m' | '30m' | '60m'
    Volume is in lots (張), NOT shares. Bars carry minute-START labels (UTC
    index); the 13:30 Taipei bar is the closing auction. start/end optional
    (YYYY-MM-DD): omitted end = today, omitted start = end minus the server's
    max window for the schema (1m→31d, 5m→62d, 15m→93d, 30m→186d, 60m→365d,
    1d→3650d).

    adjust=True returns forward-adjusted (後復權) OHLC — use for backtests
    spanning ex-dividend dates; same factor pipeline as fetch_twstock_price_adj
    so the numbers match the Studio daily adjusted series exactly. Volume is
    unchanged. If the factor source is unavailable the server fails loud (503,
    retried then raised here) instead of silently returning raw prices.
    Raw and adjusted bars are cached in separate monthly cache dirs.

    History starts at 2019-01-01 (FinMind TaiwanStockKBar data origin); an
    earlier start is silently clamped to 2019-01-01 so pre-2019 months are
    never queried or cached.

    Server-side, the whole market's history is already backfilled from
    2019-01; only very newly listed stocks are demand-driven — seeded on
    their first-ever query and queued for deep backfill, so that query may
    return only recent data, with full history usually landing by the next
    day. Locally,
    an empty past month is cached with a 24-hour TTL (not permanently): once
    the server has the data, the next query after the TTL re-fetches and
    self-heals the cache.

    For 1d: index is Asia/Taipei tz so df.index[-1].date() returns the correct trading date.

    headers is the THIRD argument here, unlike every other kline fetcher; the usual order
    (stock_id, schema, start, end, headers) is accepted too.
    """
    if isinstance(end, dict):
        headers, start, end = end, headers, start
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    if not start:
        lookback = _TWSTOCK_MINUTE_MAX_DAYS.get(schema, 31)
        start = (datetime.strptime(end_str, '%Y-%m-%d')
                 - timedelta(days=lookback)).strftime('%Y-%m-%d')
    if start < '2019-01-01':
        start = '2019-01-01'
    # 'v': 3 on adjusted bars only — same reason as twstock_price3 (_SINGLE_FILE_PREFIXES);
    # raw bars did not change, so their cache keeps its key.
    params = {'id': stock_id, 'adj': 1, 'v': 3} if adjust else {'id': stock_id, 'adj': 0}
    df = _extend_cache_monthly(
        f'twstock_minute_{schema}', params,
        lambda s, e: _fetch_twstock_minute_raw(stock_id, schema, s, e, headers, adjust=adjust),
        start, end,
        empty_marker_ttl_hours=24,
    )
    df = _sanity_check_ohlc(df, f'{stock_id} {schema} twstock minute')
    if schema == '1d' and not df.empty:
        # Cache stores naive UTC (midnight TWN = prev-day 16:00 UTC). Convert to Asia/Taipei
        # so the index date matches the actual trading date.
        df = df.copy()
        df.index = pd.to_datetime(df.index, utc=True).tz_convert('Asia/Taipei')
    return df


def fetch_twstock_ohlcv_symbols(headers):
    """Stocks that currently have minute-line data server-side — the covered set
    for fetch_twstock_ohlcv. Returns a plain list of stock_id strings.

    Unlike the stock-futures variant, absence here is not a hard 400: any listed
    TWSE/TPEx stock_id can still be queried, and the first query seeds recent
    data + enrolls the stock for ongoing collection. Call this first anyway to
    know whether deep history is already backfilled before running a backtest.
    """
    r = _retry_get(f'{BASE}/studio/market/twstock/minute/ohlcv/symbols',
                   headers=headers, timeout=30)
    return r.json().get('data', [])


def _fetch_twstock_inst_raw(stock_id, start, end, headers):
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twstock/institutional/{stock_id}',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame()
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    df = df.set_index('date').sort_index()
    df['foreign_net'] = df['foreign_buy'] - df['foreign_sell']
    return df.fillna(0)


def fetch_twstock_institutional(stock_id, start, end, headers):
    """台股三大法人每日買賣超. Returns DataFrame with foreign_net and raw columns."""
    return _extend_cache_monthly(
        'twstock_inst', {'id': stock_id},
        lambda s, e: _fetch_twstock_inst_raw(stock_id, s, e, headers),
        start, end,
    )


_TWSTOCK_MARGIN_COLUMNS = [
    'margin_buy', 'margin_sell', 'margin_cash_repay', 'margin_balance', 'margin_prev_balance',
    'margin_limit', 'short_buy', 'short_sell', 'short_cash_repay', 'short_balance',
    'short_prev_balance', 'short_limit', 'offset_loan_short',
]


def _fetch_twstock_margin_raw(stock_id, start, end, headers):
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twstock/margin/{stock_id}',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame(columns=_TWSTOCK_MARGIN_COLUMNS)
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    df = df.set_index('date').sort_index()
    df = df[~df.index.duplicated(keep='last')]
    missing = [c for c in _TWSTOCK_MARGIN_COLUMNS if c not in df.columns]
    if missing:
        # a column the api stopped sending must not turn into zeros (a 0 margin_limit reads as a real cap)
        raise ValueError(f'twstock margin {stock_id}: the api answer lacks {missing}')
    return df[_TWSTOCK_MARGIN_COLUMNS].fillna(0).astype('int64')


def fetch_twstock_margin(stock_id, start, end, headers):
    """個股融資融券 (per-stock margin trading), one row per trading day. Naive date index.
    Every column is in lots (張), not shares: margin_buy / margin_sell / margin_cash_repay,
    margin_balance / margin_prev_balance (融資今日 / 前日餘額), margin_limit (融資限額 as
    published that day = the cap for the NEXT business day), the same six for 融券 with a
    short_ prefix, and offset_loan_short (資券相抵). Take every figure of a ratio from the
    same row (融資使用率 = margin_balance / margin_limit). History is per stock (2330 from
    2001). Whole-market totals are fetch_twmarket_margin — never sum this across stocks."""
    return _extend_cache_monthly(
        'twstock_margin', {'id': stock_id},
        lambda s, e: _fetch_twstock_margin_raw(stock_id, s, e, headers),
        start, end,
    )


def _fetch_twstock_shareholding_raw(stock_id, start, end, headers):
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twstock/shareholding/{stock_id}',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame(columns=['shareholders'])
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    total = df[df['level'] == 'total'].set_index('date').sort_index()
    result = total[['people']].rename(columns={'people': 'shareholders'}).astype(float)
    return result[~result.index.duplicated(keep='last')]


def fetch_twstock_shareholding(stock_id, start, end, headers):
    """台股週頻股東人數（持股分級表 total）. Returns DataFrame with 'shareholders' column."""
    return _extend_cache_monthly(
        'twstock_shareholding', {'id': stock_id},
        lambda s, e: _fetch_twstock_shareholding_raw(stock_id, s, e, headers),
        start, end,
    )


def _fetch_twstock_per_raw(stock_id, start, end, headers):
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twstock/per/{stock_id}',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame()
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    return df.set_index('date').sort_index()


def fetch_twstock_per(stock_id, start, end, headers):
    """台股每日本益比 / 股價淨值比 / 殖利率. Columns: dividend_yield, PER, PBR. Data from 2005-10-01."""
    return _extend_cache_monthly(
        'twstock_per', {'id': stock_id},
        lambda s, e: _fetch_twstock_per_raw(stock_id, s, e, headers),
        start, end,
    )


_DIVIDEND_COLUMNS = ['record_date', 'period', 'announce_date', 'cash_ex_date',
                     'stock_ex_date', 'pay_date', 'cash', 'stock', 'stock_ratio']


def _dividend_slice(df, start, end):
    """Range-filter on the API's three-tier effective date (cash_ex_date, else
    stock_ex_date, else record_date) — same ladder the server applies, so a
    locally-sliced full-history cache matches a server-side ranged query.
    Announced-but-undated rows fall through to record_date and stay visible."""
    if df.empty or (not start and not end):
        return df
    eff = df['cash_ex_date'].where(df['cash_ex_date'] != '', df['stock_ex_date'])
    eff = eff.where(eff != '', df['record_date'])
    mask = pd.Series(True, index=df.index)
    if start:
        mask &= eff >= start
    if end:
        mask &= eff <= end
    return df[mask]


def fetch_twstock_dividend(stock_id, start, end, headers):
    """台股股利事件 (one row per announcement row; cash + stock dividends).
    Columns: record_date, period, announce_date, cash_ex_date, stock_ex_date,
    pay_date, cash, stock, stock_ratio. Empty dates are '' (never NaN); `period`
    is an OPAQUE label ('114年第3季', '不適用', …) — never parse it as a year.
    Zero-value rows (cash==0 and stock==0) are announced no-distribution
    decisions and are kept. Returns an empty DataFrame for unknown ids / no
    dividend history (the API's 404). Full history is cached per stock with a
    1-day TTL (new announcements land daily) and sliced locally, so repeated
    calls with different ranges cost one API hit per stock per day."""
    path = _fundamental_cache_path('twstock_dividend', stock_id)
    df = _load_fundamental_cache(path, max_age_days=1)
    if df is None:
        try:
            r = _retry_get(f'{BASE}/studio/market/twstock/dividend/{stock_id}',
                           headers=headers, timeout=30)
        except requests.exceptions.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                return pd.DataFrame(columns=_DIVIDEND_COLUMNS)
            raise
        df = pd.DataFrame(r.json().get('data', []))
        if not df.empty:
            _save_fundamental_cache(path, df)
    return _dividend_slice(df, start, end).reset_index(drop=True)


def fetch_twstock_dividend_batch(stock_ids, start, end, headers):
    """Batch 台股股利事件. Returns dict {stock_id: DataFrame} (same columns as
    fetch_twstock_dividend). Ids with no dividend history are silently absent
    (the batch API's contract); ids in the API's `failed` list (or of an errored request) get one
    serial retry in chunks of 10, and if still failing BatchIncomplete is raised with the rest in
    `.partial`. Cache-first per stock (1-day TTL, full history), uncached ids fetched in chunks of 50;
    ranges sliced locally."""
    results, uncached = {}, []
    for sid in stock_ids:
        path = _fundamental_cache_path('twstock_dividend', sid)
        df = _load_fundamental_cache(path, max_age_days=1)
        if df is not None:
            results[sid] = _dividend_slice(df, start, end).reset_index(drop=True)
        else:
            uncached.append(sid)

    url = f'{BASE}/studio/market/twstock/batch/dividend'
    pending = list(dict.fromkeys(uncached))
    for size in (50, 10):
        if not pending:
            break
        failed, answered = [], False
        for i in range(0, len(pending), size):
            chunk = pending[i:i + size]
            try:
                payload = _retry_get(url, headers=headers, params={'stock_ids': ','.join(chunk)}, timeout=120).json()
            except DataAccessError:
                raise
            except requests.HTTPError as e:
                status = getattr(e.response, 'status_code', None)
                if status is not None and status < 500 and status != 429:
                    raise
                failed.extend(chunk)
                continue
            except (requests.RequestException, ValueError):
                failed.extend(chunk)
                continue
            answered = True
            server_failed = set(payload.get('failed') or ())
            failed.extend(sid for sid in chunk if sid in server_failed)
            for sid, records in (payload.get('data') or {}).items():
                if not records or sid in server_failed:
                    continue
                df = pd.DataFrame(records)
                _save_fundamental_cache(_fundamental_cache_path('twstock_dividend', sid), df)
                results[sid] = _dividend_slice(df, start, end).reset_index(drop=True)
        pending = failed
        if not answered:
            break
    if pending:
        raise BatchIncomplete(f'{url}: {len(pending)} stock ids still failed after retrying — refusing to '
                              f'return a result missing them: {pending}. Usually temporary: run again later.',
                              results, pending)
    return results


_ALERT_KINDS = ('disposal', 'notice')
_ALERT_MARKETS = ('twse', 'tpex')
_ALERT_COLUMNS = ['stock_id', 'stock_name', 'market', 'kind', 'count', 'start', 'end', 'condition',
                  'measure', 'match_minutes', 'reason', 'close', 'pe']
_ALERT_FIRST_YEAR = 2001
_ALERT_RECENT_TTL_DAYS = 1 / 24   # the api store is rewritten 17:45 / 21:30 / 07:00 Taipei


def _alerts_frame(records):
    df = pd.DataFrame(records, columns=['date'] + _ALERT_COLUMNS)
    for c in ('date', 'start', 'end'):
        df[c] = pd.to_datetime(df[c])
    df = df.astype({'count': 'Int64', 'match_minutes': 'Int64', 'close': float, 'pe': float})
    return df.set_index('date')


def _alerts_get(params, headers):
    r = _retry_get(f'{BASE}/studio/market/twstock/alerts', headers=headers, params=params, timeout=120)
    return _alerts_frame(r.json().get('data', []))


def _alerts_year(kind, year, headers):
    """One kind's whole-market rows touching calendar year `year` — a calendar year is ≤ 366 days,
    the api's cap without stock_id. The api keeps refetching a year until 30 days after it ends
    (late corrections), so only a copy written after that is kept for good; the rest lives 1 h."""
    path = _CACHE_DIR / f'twstock_alerts_y_{kind}_{year}.parquet'
    settle_at = pd.Timestamp(year + 1, 2, 1, tz='Asia/Taipei').timestamp()
    final = path.exists() and path.stat().st_mtime >= settle_at
    df = _load_fundamental_cache(path, max_age_days=float('inf') if final else _ALERT_RECENT_TTL_DAYS)
    if df is None:
        df = _alerts_get({'start': f'{year}-01-01', 'end': f'{year}-12-31', 'kind': kind}, headers)
        _save_fundamental_cache(path, df)
    return df


def _alerts_slice(df, lo, hi, kind=None, market=None, stock_ids=None):
    """The api's query semantics, applied locally: a disposal whose period overlaps [lo, hi], a
    notice dated inside it. A disposal crossing a year boundary is in both years' answers."""
    when = df.index
    keep = (((df['kind'] == 'disposal') & (df['start'] <= hi) & (df['end'] >= lo))
            | ((df['kind'] == 'notice') & (when >= lo) & (when <= hi)))
    if kind:
        keep &= df['kind'] == kind
    if market:
        keep &= df['market'] == market
    if stock_ids is not None:
        keep &= df['stock_id'].isin(stock_ids)
    out = df[keep.to_numpy()].reset_index()
    out = out[~out.duplicated(['date', 'market', 'kind', 'stock_id', 'start', 'end'])]
    out = out.sort_values(['date', 'market', 'kind', 'stock_id', 'start'], kind='stable')
    return out.set_index('date')


def fetch_twstock_alerts(headers, start=None, end=None, kind=None, market=None, stock_id=None):
    """台股注意股／處置股 — TWSE / TPEx attention (kind='notice') and disposition
    (kind='disposal') announcements, one row per announcement.

    index = `date`, the ANNOUNCEMENT day (naive Taipei; repeats — pivot before align_feed).
    Columns: stock_id, stock_name, market ('twse' / 'tpex'), kind, count, start, end (disposal
    period, both days included; NaT on notices), condition, measure, match_minutes (Int64, <NA>
    when the text names none), reason (full text), close, pe (NaN on TWSE disposals).

    Range as the api: a disposal whose period overlaps [start, end], a notice dated inside it.
    No start / end → today (Taipei). No end → today; no start → the whole history (2001) with
    stock_id, else end − 365 days. Longer whole-market ranges are fetched per calendar year
    (kind filtered on the request, market locally); finished years are cached for good, the
    current one 1 h. With stock_id: one request for the stock's whole history, cached 1 h.
    History: TWSE from 2001, TPEx notices from 2002-02, TPEx disposals from 2003-09.
    A disposal takes effect the trading day after its announcement — see
    twstock_disposal_mask for "is this stock under disposition on day D". references/twstock.md
    › 注意股／處置股."""
    if kind not in (None,) + _ALERT_KINDS:
        raise ValueError(f"kind must be one of {_ALERT_KINDS} or None, got {kind!r}")
    if market not in (None,) + _ALERT_MARKETS:
        raise ValueError(f"market must be one of {_ALERT_MARKETS} or None, got {market!r}")
    today = pd.Timestamp.now(tz='Asia/Taipei').normalize().tz_localize(None)
    lo = pd.Timestamp(start) if start else None
    hi = pd.Timestamp(end) if end else None
    if lo is None and hi is None:
        lo = hi = today
    hi = hi if hi is not None else max(lo, today)
    if lo is None:
        lo = pd.Timestamp(f'{_ALERT_FIRST_YEAR}-01-01') if stock_id else hi - pd.Timedelta(days=365)
    if lo > hi:
        raise ValueError(f"start {lo.date()} is after end {hi.date()}")
    if stock_id:
        path = _fundamental_cache_path('twstock_alerts', stock_id)
        df = _load_fundamental_cache(path, max_age_days=_ALERT_RECENT_TTL_DAYS)
        if df is None:
            df = _alerts_get({'stock_id': stock_id, 'start': f'{_ALERT_FIRST_YEAR}-01-01',
                              'end': f'{today.year + 1}-12-31'}, headers)
            _save_fundamental_cache(path, df)
        return _alerts_slice(df, lo, hi, kind, market)
    years = range(max(lo.year, _ALERT_FIRST_YEAR), min(hi.year, today.year + 1) + 1)
    frames = [_alerts_year(k, y, headers) for k in ((kind,) if kind else _ALERT_KINDS) for y in years]
    frames = [f for f in frames if not f.empty]
    if not frames:
        return _alerts_frame([])
    return _alerts_slice(pd.concat(frames), lo, hi, kind, market)


def twstock_disposal_mask(stock_ids, dates, headers):
    """Bool DataFrame (index = `dates`, columns = `stock_ids`): True where the stock is under
    disposition (處置) on that Taipei day — the period's first and last day included. Use it to
    drop disposed stocks from a backtest universe.

    Point in time: a disposal is announced after the close of the day before its period starts
    (one 2007 TPEx row is the only same-day exception), so the value for day D was public before
    D's open. `weights[mask] = 0` takes the stock out from the bar of D on (the order fills at the
    next open, so D itself is still held). Staying out of D as well would need D−1's evening
    announcement at bar D−1's close — `mask.shift(-1)` is look-ahead.

    `dates`: anything DatetimeIndex accepts; tz-aware stamps are read in Taipei, the time of day
    is ignored. Whole-market disposals are fetched once (cached per year) from January of the
    first date's year — never per stock. An id that never appears (an unknown code) is all False.
    `start` / `end` are the announced period: a 休市 / suspension inside it extends the real end,
    which the announcement does not record."""
    index = pd.DatetimeIndex(dates)
    days = (index.tz_convert('Asia/Taipei').tz_localize(None) if index.tz is not None else index).normalize()
    ids = list(dict.fromkeys(str(s) for s in stock_ids))
    out = pd.DataFrame(False, index=index, columns=ids)
    if len(days) == 0 or not ids:
        return out
    events = fetch_twstock_alerts(headers, start=f'{days.min().year}-01-01', kind='disposal')
    events = events[events['stock_id'].isin(ids)]
    day_ns = days.to_numpy()
    for sid, s, e in zip(events['stock_id'], events['start'], events['end']):
        out[sid] = out[sid].to_numpy() | ((day_ns >= s.to_datetime64()) & (day_ns <= e.to_datetime64()))
    return out


# ── Taiwan broker-branch data (分點): discontinued from 2027-01-02 ────────────
# From that day no request, and never the per-day files kept in cache/: they stop at the day the feed
# did, and a signal from them would keep trading on that day.
_BROKER_GONE_FROM = datetime(2027, 1, 2, tzinfo=timezone(timedelta(hours=8)))   # 00:00 in Taipei
_BROKER_SOURCES = frozenset({
    'twstock_broker', 'twstock_broker_sparse', 'twstock_all_broker_net', 'twstock_branch_daily_net',
    'twstock_trader_flows', 'twstock_broker_net',
})
_BROKER_KINDS = frozenset({'broker_total', 'broker_branch'})   # join_tw_flow's
_feed_gone = None   # the first FeedDiscontinued raised in this process; never cleared (lib/runner.py reads it)


class FeedDiscontinued(RuntimeError):
    """A feed that is no longer offered. Not FeedNotPublished: no later tick will have it."""


def _broker_gone(name):
    """From _BROKER_GONE_FROM on, raise FeedDiscontinued; before it, nothing. The clock is read on every call: a
    process that runs over that midnight stops there. The refusal is remembered, so a strategy that swallows it is
    refused anyway: by live_feeds() when fetch_data returns, by lib.runner after compute_signals (which also covers
    a call at import)."""
    global _feed_gone, _feed_refused
    if datetime.now(timezone.utc) < _BROKER_GONE_FROM:   # an instant: the machine's own time zone does not matter
        return
    err = FeedDiscontinued(f"❌ {name}: 分點資料 2027-01-02 起停止提供，請改用別的資料。 "
                           f"(Taiwan broker-branch data is discontinued from 2027-01-02 — use another feed.)")
    if _feed_gone is None:
        _feed_gone = err
    if _live_feeds:
        _feed_refused = err   # over a late row's refusal: waiting would not bring this one
    raise err


def _broker_day_cache_path(stock_id, date_str):
    """cache/twstock_broker_stock_<stock_id>/<date>.parquet"""
    d = _CACHE_DIR / f'twstock_broker_stock_{stock_id}'
    d.mkdir(parents=True, exist_ok=True)
    return d / f'{date_str}.parquet'


# An empty answer for a day this recent may just be "not published yet" (21:30 Taipei)
# or a server-side outage, so it is not cached; older empty days (holidays, gaps) are.
_BROKER_RECENT_EMPTY_DAYS = 3


def _make_date_chunks(dates, chunk_days=90):
    """Split a sorted date list into chunks, each spanning ≤ chunk_days calendar days."""
    if not dates:
        return []
    chunks = []
    start = dates[0]
    for i, d in enumerate(dates):
        if i == len(dates) - 1 or (dates[i + 1] - start).days >= chunk_days:
            chunks.append((start, d))
            if i < len(dates) - 1:
                start = dates[i + 1]
    return chunks


def _populate_broker_day_cache(stock_id, weekdays, headers,
                               chunk_days=90, rate_limit=270, period=300,
                               max_retries=5):
    """Ensure all weekdays have cached broker data. Uses 90-day range API chunks."""
    EMPTY_COLS = ['date', 'stock_id', 'broker_id', 'broker_name', 'price', 'buy', 'sell']
    missing = [d for d in weekdays if not _broker_day_cache_path(stock_id, d.isoformat()).exists()]
    if not missing:
        return
    _check_data_access(headers)  # before the loop: its except Exception would swallow the raise

    chunks  = _make_date_chunks(missing, chunk_days)
    limiter = _RateLimiter(rate_limit, period)
    total   = len(chunks)

    for idx, (cs, ce) in enumerate(chunks):
        chunk_missing = [d for d in missing if cs <= d <= ce]
        for attempt in range(max_retries):
            try:
                limiter.acquire()
                r = requests.get(
                    f'{BASE}/studio/market/twstock/broker/stock/{stock_id}',
                    headers=headers,
                    params={'start': cs.isoformat(), 'end': ce.isoformat()},
                    timeout=120,
                )
                if r.status_code == 429:
                    time.sleep(2 ** (attempt + 1))
                    continue
                if r.status_code >= 500:
                    time.sleep(2 ** (attempt + 1))
                    continue
                r.raise_for_status()
                data    = r.json().get('data', [])
                df_all  = pd.DataFrame(data) if data else pd.DataFrame(columns=EMPTY_COLS)
                by_date = {}
                if not df_all.empty and 'date' in df_all.columns:
                    for date_str, grp in df_all.groupby('date'):
                        by_date[date_str] = grp
                today = datetime.now(_TPE).date()
                for d in chunk_missing:
                    date_str = d.isoformat()
                    if date_str not in by_date and (today - d).days <= _BROKER_RECENT_EMPTY_DAYS:
                        continue
                    df_day   = by_date.get(date_str, pd.DataFrame(columns=EMPTY_COLS)).copy()
                    df_day['date'] = date_str
                    df_day.to_parquet(_broker_day_cache_path(stock_id, date_str),
                                      index=False, compression='snappy')
                print(f"  [broker_cache {stock_id}] chunk {idx+1}/{total} "
                      f"({cs.isoformat()}~{ce.isoformat()})", flush=True)
                break
            except requests.exceptions.Timeout:
                time.sleep(2 ** (attempt + 1))
            except Exception as e:
                print(f"  [broker_cache {stock_id}] error chunk {cs}~{ce}: {e}")
                break


def _populate_trader_day_cache(trader_id, weekdays, headers,
                               chunk_days=90, rate_limit=270, period=300,
                               max_retries=5):
    """Ensure all weekdays have cached trader data. Uses 90-day range API chunks."""
    EMPTY_COLS = ['date', 'broker_id', 'broker_name', 'stock_id', 'price', 'buy', 'sell']
    missing = [d for d in weekdays if not _trader_day_cache_path(trader_id, d.isoformat()).exists()]
    if not missing:
        return
    _check_data_access(headers)  # before the loop: its except Exception would swallow the raise

    chunks  = _make_date_chunks(missing, chunk_days)
    limiter = _RateLimiter(rate_limit, period)
    total   = len(chunks)

    for idx, (cs, ce) in enumerate(chunks):
        chunk_missing = [d for d in missing if cs <= d <= ce]
        for attempt in range(max_retries):
            try:
                limiter.acquire()
                r = requests.get(
                    f'{BASE}/studio/market/twstock/broker/trader/{trader_id}',
                    headers=headers,
                    params={'start': cs.isoformat(), 'end': ce.isoformat()},
                    timeout=120,
                )
                if r.status_code == 429:
                    time.sleep(2 ** (attempt + 1))
                    continue
                if r.status_code >= 500:
                    time.sleep(2 ** (attempt + 1))
                    continue
                r.raise_for_status()
                data    = r.json().get('data', [])
                df_all  = pd.DataFrame(data) if data else pd.DataFrame(columns=EMPTY_COLS)
                by_date = {}
                if not df_all.empty and 'date' in df_all.columns:
                    for date_str, grp in df_all.groupby('date'):
                        by_date[date_str] = grp
                today = datetime.now(_TPE).date()
                for d in chunk_missing:
                    date_str = d.isoformat()
                    if date_str not in by_date and (today - d).days <= _BROKER_RECENT_EMPTY_DAYS:
                        continue
                    df_day   = by_date.get(date_str, pd.DataFrame(columns=EMPTY_COLS)).copy()
                    df_day['date'] = date_str
                    df_day.to_parquet(_trader_day_cache_path(trader_id, date_str),
                                      index=False, compression='snappy')
                print(f"  [trader_cache {trader_id}] chunk {idx+1}/{total} "
                      f"({cs.isoformat()}~{ce.isoformat()})", flush=True)
                break
            except requests.exceptions.Timeout:
                time.sleep(2 ** (attempt + 1))
            except Exception as e:
                print(f"  [trader_cache {trader_id}] error chunk {cs}~{ce}: {e}")
                break


def fetch_twstock_broker_net(stock_id, broker_id, start, end, headers,
                             max_workers=10, rate_limit=270, period=300,
                             max_retries=5):
    """台股特定分點每日淨買賣超 (buy - sell 股數).
    Discontinued: raises FeedDiscontinued from 2027-01-02 (Taipei).

    broker_id: securities_trader_id, e.g. '9217' for 凱基-松山.
    Local cache: cache/twstock_broker_stock_<stock_id>/<YYYY-MM-DD>.parquet
    每天存全部分點完整資料，任何 broker_id 都可直接從 local cache 過濾，無需重抓。
    只 fetch 尚未 cache 的日期；concurrent requests + token bucket rate limit。
    """
    _broker_gone('fetch_twstock_broker_net')
    from datetime import date as _date

    end_dt   = _date.fromisoformat(end)   if end   else _date.today()
    start_dt = _date.fromisoformat(start)

    weekdays = [start_dt + timedelta(days=i)
                for i in range((end_dt - start_dt).days + 1)
                if (start_dt + timedelta(days=i)).weekday() < 5]

    _populate_broker_day_cache(stock_id, weekdays, headers,
                               rate_limit=rate_limit, period=period, max_retries=max_retries)

    frames = []
    for d in weekdays:
        path = _broker_day_cache_path(stock_id, d.isoformat())
        if not path.exists():
            continue
        df_day = _read_parquet(path)
        row = df_day[df_day['broker_id'] == broker_id]
        if not row.empty:
            net = float(row['buy'].sum() - row['sell'].sum())
            frames.append({'date': d.isoformat(), 'net': net})

    if not frames:
        return pd.DataFrame(columns=['net'])
    result = pd.DataFrame(frames)
    result['date'] = pd.to_datetime(result['date'])
    return result.set_index('date').sort_index()


def fetch_twstock_broker_search(name, headers):
    """券商分點查詢: branch name → broker_id, for fetch_twstock_broker_net / trader_flows.
    Discontinued: raises FeedDiscontinued from 2027-01-02 (Taipei).
    `name` is any part of the branch name, case-insensitive ('松山' → 凱基-松山 '9217').
    Returns a list of {'broker_id', 'broker_name'}; [] = no branch matches. ~1,000 branches,
    no local cache (the server holds the directory)."""
    _broker_gone('fetch_twstock_broker_search')
    name = (name or '').strip()
    if not name:
        raise ValueError('fetch_twstock_broker_search: name must be a non-empty string')
    r = _retry_get(f'{BASE}/studio/market/twstock/broker/search', headers=headers,
                   params={'name': name}, timeout=30)
    return r.json().get('data', [])


def fetch_twstock_all_broker_net(stock_id, start, end, headers,
                                  max_workers=10, rate_limit=270, period=300,
                                  max_retries=5):
    """台股每日全市場所有分點合計淨買賣超 (sum of buy - sell across ALL broker branches).
    Discontinued: raises FeedDiscontinued from 2027-01-02 (Taipei).

    Shares the same per-day parquet cache as fetch_twstock_broker_net.
    Returns pd.Series indexed by date (trading days only).
    """
    _broker_gone('fetch_twstock_all_broker_net')
    from datetime import date as _date

    end_dt   = _date.fromisoformat(end)   if end   else _date.today()
    start_dt = _date.fromisoformat(start)

    weekdays = [start_dt + timedelta(days=i)
                for i in range((end_dt - start_dt).days + 1)
                if (start_dt + timedelta(days=i)).weekday() < 5]

    _populate_broker_day_cache(stock_id, weekdays, headers,
                               rate_limit=rate_limit, period=period, max_retries=max_retries)

    frames = []
    for d in weekdays:
        path = _broker_day_cache_path(stock_id, d.isoformat())
        if not path.exists():
            continue
        df_day = _read_parquet(path)
        net = float(df_day['buy'].sum() - df_day['sell'].sum()) if not df_day.empty else 0.0
        frames.append({'date': d.isoformat(), 'net': net})

    if not frames:
        return pd.Series(dtype=float, name='net')
    result = pd.DataFrame(frames)
    result['date'] = pd.to_datetime(result['date'])
    return result.set_index('date')['net'].sort_index()


def fetch_twstock_branch_daily_net(stock_id, start, end, headers,
                                    max_workers=10, rate_limit=270, period=300,
                                    max_retries=5):
    """台股每日各分點淨買賣超明細.
    Discontinued: raises FeedDiscontinued from 2027-01-02 (Taipei).

    Returns DataFrame shape (dates, broker_ids): each cell = daily net (buy - sell)
    for that branch on that date. Missing branch-day pairs are 0.
    Shares the same per-day parquet cache as fetch_twstock_broker_net.
    """
    _broker_gone('fetch_twstock_branch_daily_net')
    from datetime import date as _date

    end_dt   = _date.fromisoformat(end)   if end   else _date.today()
    start_dt = _date.fromisoformat(start)

    weekdays = [start_dt + timedelta(days=i)
                for i in range((end_dt - start_dt).days + 1)
                if (start_dt + timedelta(days=i)).weekday() < 5]

    _populate_broker_day_cache(stock_id, weekdays, headers,
                               rate_limit=rate_limit, period=period, max_retries=max_retries)

    frames = []
    for d in weekdays:
        path = _broker_day_cache_path(stock_id, d.isoformat())
        if not path.exists():
            continue
        df_day = _read_parquet(path)
        if df_day.empty:
            frames.append(pd.Series(dtype=float, name=d.isoformat()))
            continue
        df_day['_net'] = df_day['buy'] - df_day['sell']
        net_per_branch = df_day.groupby('broker_id')['_net'].sum()
        net_per_branch.name = d.isoformat()
        frames.append(net_per_branch)

    if not frames:
        return pd.DataFrame()
    result = pd.DataFrame(frames)   # shape: (dates × branches)
    result.index = pd.to_datetime(result.index)
    return result.sort_index().fillna(0.0)


# ── Taiwan fundamental data (quarterly / monthly) ────────────────────────────

def _fundamental_cache_path(prefix, stock_id, types=None):
    """`types` (a normalized tuple) gets its own file: a subset must never sit under the
    full frame's name, or every later full read would silently get only those rows."""
    if not types:
        return _CACHE_DIR / f'{prefix}_{stock_id}.parquet'
    tag = hashlib.sha1('\x1f'.join(types).encode()).hexdigest()[:10]
    return _CACHE_DIR / f'{prefix}_types-{tag}_{stock_id}.parquet'


_STATEMENT_TYPE_RE = re.compile(r'[\w\-()（）]{1,100}')
_STATEMENT_TYPES_MAX = 50


def _statement_types(types):
    """None → None; a str or an iterable of FinMind `type` names → a sorted, de-duplicated
    tuple (the cache key). Same whitelist as the api's `types` parameter."""
    if types is None:
        return None
    if isinstance(types, str):
        types = [types]
    out = tuple(sorted({str(t).strip() for t in types}))
    if not out:
        raise ValueError('types must name at least one statement item, or be None for all')
    bad = [t for t in out if not _STATEMENT_TYPE_RE.fullmatch(t)]
    if bad:
        raise ValueError(f'invalid statement type name(s): {bad}')
    if len(out) > _STATEMENT_TYPES_MAX:
        raise ValueError(f'at most {_STATEMENT_TYPES_MAX} types per call, got {len(out)}')
    return out


def _only_types(df, types):
    """An api that predates `types` answers every item; the subset is cut here either way."""
    if not types or df.empty:
        return df
    return df[df['type'].isin(types)]


_FULL_AT_KEY = b'blave_full_fetched_at'


def _full_fetched_at(path):
    """When this file's whole history was last fetched. A /bulk refresh only replaces the
    recent rows and keeps the stamp, so the 30-day full re-read still happens; files
    without it (every full write) are as old as their mtime."""
    try:
        raw = (_read_schema(path).metadata or {}).get(_FULL_AT_KEY)
        if raw:
            return float(raw)
    except Exception:
        pass
    return path.stat().st_mtime


def _load_fundamental_cache(path, max_age_days=30, prefix=None):
    if not path.exists():
        return None
    if (time.time() - _full_fetched_at(path)) / 86400 > max_age_days:
        return None
    if prefix and _filing_due_since(prefix, path.stat().st_mtime):
        return None
    return _read_parquet(path)


def _filing_due_since(prefix, written_epoch):
    """Has a filing become servable (FEED_TIMING's time for it) since this cache file was
    written? Then the 30-day cache would hide it — a live tick would keep trading on the
    previous quarter / month for weeks."""
    rules = {'twstock_rev':  ('MS', (_revenue_available, _revenue_available_insurance)),
             'twstock_fin':  ('QS', (_quarterly_report_available, _quarterly_report_available_finance)),
             'twstock_bs':   ('QS', (_quarterly_report_available, _quarterly_report_available_finance)),
             'twstock_cf':   ('QS', (_quarterly_report_available, _quarterly_report_available_finance)),
             'twstock_ratios': ('QS', (_quarterly_report_available, _quarterly_report_available_finance))}
    if prefix not in rules:
        return False
    freq, fns = rules[prefix]
    now = pd.Timestamp.now(tz='Asia/Taipei')
    written = pd.Timestamp(written_epoch, unit='s', tz='UTC').tz_convert('Asia/Taipei')
    key = (prefix, written.normalize(), now.normalize())
    times = _FILING_TIMES.get(key)
    if times is None:
        # one date_range per (written day, today), not per file: 2,000 cache files written in
        # the same tick spent ~25 s here building the same stamps
        stamps = pd.date_range((written - pd.Timedelta(days=400)).normalize().tz_localize(None),
                               now.normalize().tz_localize(None), freq=freq).tz_localize('Asia/Taipei')
        times = _FILING_TIMES[key] = [fn(stamps) for fn in fns]
    return any(((t > written) & (t <= now)).any() for t in times)


_FILING_TIMES = {}


def _save_fundamental_cache(path, df, full_fetched_at=None):
    path.parent.mkdir(exist_ok=True)
    if full_fetched_at is None:
        df.to_parquet(path, compression='snappy')
        return
    table = pa.Table.from_pandas(df)
    table = table.replace_schema_metadata({**(table.schema.metadata or {}),
                                           _FULL_AT_KEY: repr(float(full_fetched_at)).encode()})
    pq.write_table(table, path, compression='snappy')


def _fundamental_frame(records):
    df = pd.DataFrame(records)
    df['date'] = pd.to_datetime(df['date'])
    return df.set_index('date').sort_index()


def _frame_records(df):
    """A cached frame back to the api's record shape, so a merged frame is built (and its
    dtypes inferred) exactly like one parsed from a single full answer."""
    out = df.reset_index()
    out['date'] = out['date'].dt.strftime('%Y-%m-%d')
    return out.to_dict(orient='records')


_FUNDAMENTAL_BULK = frozenset({'monthly_revenue', 'ratios'})


def _bulk_refresh_fundamental(prefix, endpoint, pending, headers):
    """Filing-day refresh for a large universe: ids whose full-history cache went stale only
    because a filing came due (still inside the 30-day full window) get the last
    _BULK_FUNDAMENTAL_DAYS of rows from one /bulk request, spliced onto their cached older
    rows. → ({id: frame}, ids still pending for /batch)."""
    if endpoint not in _FUNDAMENTAL_BULK or len(pending) < _BULK_MIN_IDS:
        return {}, pending
    stale = {}
    for sid in pending:
        path = _fundamental_cache_path(prefix, sid)
        if path.exists():
            full_at = _full_fetched_at(path)
            if (time.time() - full_at) / 86400 <= 30:
                stale[sid] = (path, full_at)
    if len(stale) < _BULK_MIN_IDS:
        return {}, pending
    today = datetime.now(_TPE).date()
    start = (today - timedelta(days=_BULK_FUNDAMENTAL_DAYS - 1)).isoformat()
    bulk = _fetch_twstock_bulk(endpoint, start, today.isoformat(), headers)
    if bulk is None:
        return {}, pending
    records, covered, failed = bulk
    done = {}
    for sid, (path, full_at) in stale.items():
        if sid not in covered or sid in failed:
            continue
        try:
            cached = _read_parquet(path)
        except Exception:
            continue   # unreadable: a full /batch fetch replaces it
        older = _frame_records(cached[cached.index < pd.Timestamp(start)]) if not cached.empty else []
        rows = older + list(records.get(sid) or ())
        if not rows:
            continue
        df = _fundamental_frame(rows)
        _save_fundamental_cache(path, df, full_fetched_at=full_at)
        done[sid] = df
    return done, [sid for sid in pending if sid not in done]


def _fetch_twstock_fundamental_raw(endpoint, stock_id, headers):
    r = _retry_get(f'{BASE}/studio/market/twstock/{endpoint}/{stock_id}',
                   headers=headers, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame()
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    return df.set_index('date').sort_index()


def _fetch_fundamental(prefix, endpoint, stock_id, headers):
    path = _fundamental_cache_path(prefix, stock_id)
    df = _load_fundamental_cache(path, prefix=prefix)
    if df is not None:
        return df
    df = _fetch_twstock_fundamental_raw(endpoint, stock_id, headers)
    if not df.empty:
        _save_fundamental_cache(path, df)
    return df


def fetch_twstock_financials(stock_id, headers):
    """台股季頻綜合損益表 (long format). index=date, columns: type, value, origin_name.
    Key types: Revenue, GrossProfit, OperatingIncome, IncomeAfterTaxes, EPS.
    Pivot: df.pivot_table(index='date', columns='type', values='value', aggfunc='last')"""
    return _fetch_fundamental('twstock_fin', 'financials', stock_id, headers)


def fetch_twstock_balance_sheet(stock_id, headers):
    """台股季頻資產負債表 (long format). index=date, columns: type, value, origin_name.
    Key types: TotalAssets, Equity. ROE = IncomeAfterTaxes / Equity."""
    return _fetch_fundamental('twstock_bs', 'balance_sheet', stock_id, headers)


def fetch_twstock_cashflow(stock_id, headers):
    """台股季頻現金流量表 (long format). index=date (quarter end), columns: type, value,
    origin_name; history from 2013; values in TWD (元, full amount, not thousands). Key types:
    CashFlowsFromOperatingActivities, CashProvidedByInvestingActivities, CashFlowsProvidedFromFinancingActivities,
    PropertyAndPlantAndEquipment (capex, negative), CashBalancesEndOfPeriod.
    Flow items are YEAR-TO-DATE cumulative, as filed: the 06-30 row is Q1+Q2. One quarter =
    this row − the same year's row three months earlier (03-31 as is); balances
    (CashBalances*) are point-in-time and never differenced. Filter on `type`, not
    origin_name. Ready-made free cash flow per quarter / TTM: fetch_twstock_ratios."""
    return _fetch_fundamental('twstock_cf', 'cashflow', stock_id, headers)


def fetch_twstock_monthly_revenue(stock_id, headers):
    """台股月營收. index=date, columns: revenue (NTD 元, full amount not thousands), revenue_month, revenue_year.
    YoY = (rev - rev_same_month_last_year) / abs(rev_same_month_last_year)."""
    return _fetch_fundamental('twstock_rev', 'monthly_revenue', stock_id, headers)


def _ratios_range(df, start, end):
    """The cache holds a stock's whole ratio history; start / end only cut what is returned.
    A ratio that is null in every quarter (a bank's gross margin) arrives as an object column
    of None — cast, so it is NaN like every other gap."""
    if df.empty:
        return df
    cast = {c: float for c in df.columns if c != 'stock_id' and df[c].dtype != 'float64'}
    if cast:   # only the odd column: casting all 46 of 2,000 stocks' frames took ~10 s a tick
        df = df.astype(cast)
    return df if start is None and end is None else df.loc[start:end]


def fetch_twstock_ratios(stock_id, headers, start=None, end=None):
    """台股季頻財務比率 (wide format), computed by Blave from the three statements.
    index=date (quarter END, not the publication day — attach with align_feed
    'twstock_ratios', or 'twstock_financials_finance' timing for 金融業), one column per
    ratio: <ratio>_q (the quarter alone) / <ratio>_ttm (trailing four quarters), plus
    debt_ratio, current_ratio, quick_ratio, equity_multiplier (period end). Percentages are
    already ×100; fcf_* is raw TWD. A ratio the filing cannot support is NaN, never 0.
    History from 2013-03-31. A stock with no statements (ETFs) raises requests.HTTPError 404.
    Formulas and null rules: references/twstock.md › Financial ratios."""
    return _ratios_range(_fetch_fundamental('twstock_ratios', 'ratios', stock_id, headers), start, end)


def _twstock_list_cache_path():
    return _CACHE_DIR / 'twstock_list.parquet'


def fetch_twstock_list(headers, max_retries=6, timeout=60):
    """全市場股票清單（上市+上櫃，含 ETF）。DataFrame indexed by stock_id, columns:
    name, close, industry_code, listing_date (YYYY-MM-DD). Basic company data, not a
    time series — refreshed once a day: single-file cache like fundamentals (see
    references/cache.md), just 1-day TTL instead of 30-day.
    ETFs and other non-company securities have industry_code/listing_date = None/NaN
    (use .notna() to filter, not `is not None` — parquet round-trips None as NaN).
    industry_code is TWSE/TPEx's raw numeric 產業別 code (e.g. '24'=半導體業), not a
    decoded name — group/filter by it; twstock_industry_name(code) gives the name."""
    path = _twstock_list_cache_path()
    df = _load_fundamental_cache(path, max_age_days=1)
    if df is not None:
        return df
    r = _retry_get(f'{BASE}/studio/market/twstock/list', max_retries=max_retries, headers=headers, timeout=timeout)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame()
    df = pd.DataFrame(data).set_index('stock_id')
    _save_fundamental_cache(path, df)
    return df


def fetch_twstock_info(stock_id, headers):
    """單支股票基本資料: {stock_id, name, close, industry_code, listing_date}, or None
    if not currently listed. Looks up within fetch_twstock_list's cached universe
    (same 1-day-fresh data) instead of a separate network call."""
    df = fetch_twstock_list(headers)
    if df.empty or stock_id not in df.index:
        return None
    return {'stock_id': stock_id, **df.loc[stock_id].to_dict()}


# 上市、上櫃共用同一套代碼、同碼同名(TWSE/TPEx 公司基本資料 × ISIN 公告逐檔 join,零衝突)。
# 07/13/19/34 目前沒有任何公司;32、33 只有上櫃,01/08/09/11/12/18/91 只有上市。
TWSE_INDUSTRY_NAMES = {
    '01': '水泥工業', '02': '食品工業', '03': '塑膠工業', '04': '紡織纖維', '05': '電機機械',
    '06': '電器電纜', '08': '玻璃陶瓷', '09': '造紙工業', '10': '鋼鐵工業', '11': '橡膠工業',
    '12': '汽車工業', '14': '建材營造業', '15': '航運業', '16': '觀光餐旅', '17': '金融保險業',
    '18': '貿易百貨業', '20': '其他業', '21': '化學工業', '22': '生技醫療業', '23': '油電燃氣業',
    '24': '半導體業', '25': '電腦及週邊設備業', '26': '光電業', '27': '通信網路業',
    '28': '電子零組件業', '29': '電子通路業', '30': '資訊服務業', '31': '其他電子業',
    '32': '文化創意業', '33': '農業科技業', '35': '綠能環保', '36': '數位雲端', '37': '運動休閒',
    '38': '居家生活',
    # ISIN 公告的產業別欄對 91 是空白;成員全是 -DR,名稱是我們依成員定的,不是官方標籤。
    '91': '存託憑證',
}


def twstock_industry_name(code):
    """TWSE/TPEx 產業別代碼 → 名稱 ('24' → '半導體業'). Accepts '24', 24 or '5'; None/NaN
    (ETFs) → None; a code not in TWSE_INDUSTRY_NAMES comes back unchanged, never guessed."""
    if code is None or (isinstance(code, float) and code != code):
        return None
    s = str(code).strip()
    if not s:
        return None
    key = s.zfill(2) if s.isdigit() else s
    return TWSE_INDUSTRY_NAMES.get(key, s)


def fetch_twstock_market_value_all(headers, top=None):
    """全市場市值排名快照 (whole-market market-cap ranking). 上市 + 上櫃 + ETF
    (興櫃 excluded, ETNs have no data) — about 2,400 rows. DataFrame with columns
    rank (1-based, market_value desc), stock_id, name, market_value (NTD 元,
    integer), market ('TWSE' 上市 / 'TPEx' 上櫃), is_etf (bool); the as-of
    publication date and the 上市 ex-ETF market-cap total ride along in
    `df.attrs['date']` ('YYYY-MM-DD') and `df.attrs['twse_ex_etf_market_value']`
    (NTD 元, int). Updated once a day after the close; server caches 30 min.

    `top` (int 1–3000) keeps the first N ranks, None = all. This is the first-layer
    screening filter for anything market-cap based (top-N pool, top-10 權值股) —
    never rebuild it from per-stock shares × price across the market.

    ETFs are in the ranking (0050 is rank 6) — filter them with the `is_etf`
    column: `df[~df['is_etf']]`. Never by stock_id prefix ('00' is a market
    convention rather than a contract, and it misses REITs like '01010T') and never
    by fetching a classification yourself — is_etf IS that classification (FinMind
    industry_category), and it is the same criterion the denominator uses, so the
    two can never disagree. is_etf False means 'not in the ETF set', NOT 'confirmed
    not an ETF': a security FinMind publishes no category for (REIT '01010T') is
    False and stays inside the denominator. `market` is a listing-board tag, not an
    ETF flag.

    `attrs['twse_ex_etf_market_value']` is the index-weight (權值比重) denominator:
    the sum of the market == 'TWSE' rows that are not ETFs on the same as-of day,
    whole-market regardless of `top` (REITs and preferred shares are NOT excluded
    from it). So market_value / twse_ex_etf_market_value is a weight only
    for a row whose market is 'TWSE' and which is not an ETF — over a TPEx or ETF
    row it is not a weight. `rank` is on a different universe — still 上市 + 上櫃
    including ETFs — so never present the ratio and the rank as one ranking.

    Single-file cache like fetch_twmarket_dividend_points: the FULL ranking is
    fetched once (one call, ~2.4k rows) and kept 1 hour, `top` is sliced locally,
    so repeat calls with different `top` are free within the hour. Whether attrs
    survive the parquet round-trip is pandas-version dependent, so it is NOT
    relied on: a cache hit that came back without the new column or without either
    attr is discarded and refetched. The returned frame therefore always carries
    both attrs, whatever the machine's pandas version."""
    if top is not None and (not isinstance(top, numbers.Integral)
                            or isinstance(top, bool) or not 1 <= top <= 3000):
        raise ValueError(f'top must be an int in 1–3000 or None, got {top!r}')
    path = _CACHE_DIR / 'twstock_market_value_all.parquet'
    df = _load_fundamental_cache(path, max_age_days=1 / 24)
    # Old cache file, or a pandas whose parquet writer drops DataFrame.attrs: either way
    # a field would silently go missing and callers would filter on a column that is not
    # there. Every field this function promises is checked. `not in` rather than a falsy
    # test — a genuine null denominator must not refetch on every call.
    if df is not None and ('market' not in df.columns or 'is_etf' not in df.columns
                           or 'date' not in df.attrs
                           or 'twse_ex_etf_market_value' not in df.attrs):
        df = None
    if df is None:
        r = _retry_get(f'{BASE}/studio/market/twstock/market_value/all',
                       headers=headers, timeout=60)
        payload = r.json()
        data = payload.get('data', [])
        if not data:
            out = pd.DataFrame(
                columns=['rank', 'stock_id', 'name', 'market_value', 'market', 'is_etf'])
            out.attrs['date'] = payload.get('date')
            out.attrs['twse_ex_etf_market_value'] = payload.get('twse_ex_etf_market_value')
            return out
        df = pd.DataFrame(data)[['rank', 'stock_id', 'name', 'market_value', 'market',
                                 'is_etf']]
        df = df.sort_values('rank').reset_index(drop=True)
        df.attrs['date'] = payload.get('date')
        df.attrs['twse_ex_etf_market_value'] = payload.get('twse_ex_etf_market_value')
        _save_fundamental_cache(path, df)
    out = df if top is None else df.head(top).copy()
    out.attrs = dict(df.attrs)   # slicing must not drop the as-of date / denominator
    return out


def _empty_dated(columns=()):
    return pd.DataFrame(columns=list(columns), index=pd.DatetimeIndex([], name='date'))


# The api's column sets (its *_client.py _COLUMNS), so an empty answer keeps the schema.
_TW_LENDING_COLUMNS = ['stock_id', 'transaction_type', 'volume', 'fee_rate', 'close',
                       'original_return_date', 'original_lending_period']
_TW_GOV_BANK_COLUMNS = ['stock_id', 'bank_name', 'buy', 'buy_amount', 'sell', 'sell_amount']
_TW_NEWS_COLUMNS = ['stock_id', 'title', 'source', 'link']
_TWFUT_DAILY_COLUMNS = ['futures_id', 'contract_date', 'open', 'max', 'min', 'close', 'spread',
                        'spread_per', 'volume', 'settlement_price', 'open_interest',
                        'trading_session']
_TWFUT_DAILY_AGG_COLUMNS = ['contract_date', 'open', 'high', 'low', 'close', 'settlement_price',
                            'volume', 'open_interest', 'is_settlement_day']
_TW_LARGE_TRADER_COLUMNS = ['name', 'contract_type'] + [
    f'{side}_{top}_{kind}_open_interest{per}' for top in ('top5', 'top10') for side in ('buy', 'sell')
    for kind in ('trader', 'specific') for per in ('', '_per')] + ['market_open_interest']
_TWOPT_INST_COLUMNS = ['option_id', 'call_put', 'institutional_investors'] + [
    f'{side}_{what}' for side in ('long', 'short')
    for what in ('deal_volume', 'deal_amount', 'open_interest_balance_volume',
                 'open_interest_balance_amount')]


def _tw_dated_rows(path, headers, params=None, columns=()):
    """GET a Blave TW endpoint answering {'data': [rows with 'date']} → DataFrame indexed by
    the naive `date` (several rows per date allowed, the api's row order kept). No local
    cache: these are long-format tables the api already caches, and the month cache keeps
    one row per date."""
    r = _retry_get(f'{BASE}/{path}', headers=headers, params=params or {}, timeout=60)
    df = pd.DataFrame(r.json().get('data', []))
    if df.empty:
        return _empty_dated(columns)
    df['date'] = pd.to_datetime(df['date'])
    return df.set_index('date')


_TW_CAPPED_MAX_SPAN_DAYS = 366


def _tw_dated_rows_capped(path, start, end, headers, max_days, columns=()):
    """_tw_dated_rows for an endpoint that refuses a span over `max_days` (end − start): a
    longer [start, end] goes in consecutive windows. start None = the 7 days up to `end`
    (the api's own default when end is None too). The whole span is capped at a year: each
    window costs the api one upstream read per day from a quota every user shares."""
    if start is None and end is None:
        return _tw_dated_rows(path, headers, columns=columns)
    hi = _date.fromisoformat(end) if end else datetime.now(_TPE).date()
    lo = _date.fromisoformat(start) if start else hi - timedelta(days=6)
    if lo > hi:
        raise ValueError(f'start {lo} is after end {hi}')
    if (hi - lo).days >= _TW_CAPPED_MAX_SPAN_DAYS:
        raise ValueError(f'{path.split("/")[-2]}: {lo}..{hi} is over a year — every day costs '
                         f'the api an upstream read from a shared quota; ask for at most '
                         f'{_TW_CAPPED_MAX_SPAN_DAYS} days per call')
    frames = []
    while lo <= hi:
        top = min(hi, lo + timedelta(days=max_days))
        frames.append(_tw_dated_rows(path, headers, {'start': lo.isoformat(), 'end': top.isoformat()},
                                     columns))
        lo = top + timedelta(days=1)
    frames = [f for f in frames if not f.empty]
    return pd.concat(frames) if frames else _empty_dated(columns)


def _fetch_twstock_market_value_raw(stock_id, start, end, headers):
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    df = _tw_dated_rows(f'studio/market/twstock/market_value/{stock_id}', headers,
                        {'start': start, 'end': end_str})
    if df.empty:
        return pd.DataFrame(columns=['market_value'])
    return df.sort_index()[['market_value']].astype(float)


def fetch_twstock_market_value(stock_id, start, end, headers):
    """One stock's daily market cap (市值) history. → DataFrame indexed by naive date, one
    column `market_value` (NTD 元, float). History from 2004-01-01 (start None = from
    then). Cached one file per stock like fetch_twstock_per. For a market-cap ranking or a
    top-N pool use fetch_twstock_market_value_all (one call for the whole market) —
    never this one per stock across the market."""
    return _extend_cache_monthly(
        'twstock_mv', {'id': stock_id},
        lambda s, e: _fetch_twstock_market_value_raw(stock_id, s, e, headers),
        start or '2004-01-01', end,
    )


def fetch_twstock_lending(stock_id, start, end, headers):
    """借券成交明細 (securities-lending trades) of one stock. → DataFrame indexed by naive
    date, several rows per day: stock_id, transaction_type ('競價' / '議借'), volume (張),
    fee_rate (%), close, original_return_date, original_lending_period (days). History
    from 2001-05; start / end None = the whole history / up to today. One request for any
    span, no local cache (several rows per date). Published after the close: in a strategy use a day's rows from the next trading day on (no FEED_TIMING, align_feed does not take it)."""
    params = {k: v for k, v in (('start', start), ('end', end)) if v}
    return _tw_dated_rows(f'studio/market/twstock/lending/{stock_id}', headers, params,
                          _TW_LENDING_COLUMNS)


def fetch_twstock_gov_bank(stock_id, start, end, headers):
    """八大行庫 (the eight government-owned banks) buying / selling one stock. → DataFrame
    indexed by naive date, one row per bank per day: stock_id, bank_name, buy / sell (shares
    股 — divide by 1,000 for 張), buy_amount / sell_amount (NTD 元). Sum the bank rows for the
    day's total — there is no total row. start None = the 7 days up to end. The api caps a
    request at 31 days; a longer span goes in 31-day windows here, at most a year per call
    (each window walks every weekday server-side). No local cache.
    Published after the close: in a strategy use a day's rows from the next trading day on (no FEED_TIMING, align_feed does not take it)."""
    return _tw_dated_rows_capped(f'studio/market/twstock/gov_bank/{stock_id}', start, end,
                                 headers, 31, _TW_GOV_BANK_COLUMNS)


def fetch_twstock_news(stock_id, start, end, headers):
    """Taiwan news headlines tagged to one stock. → DataFrame indexed by the publication
    time (naive, Taipei), columns stock_id, title, source, link. start None = the 7 days up
    to end; the api caps a request at 31 days, a longer span goes in 31-day windows, at most a
    year per call. No local cache.

    Not fetch_news: that one is the licensed market headline feed (all markets, no link,
    filter with `q`); this one is per stock, links to the outlet's article, and its outlets
    vary. One story can still appear twice when two outlets ran it."""
    return _tw_dated_rows_capped(f'studio/market/twstock/news/{stock_id}', start, end,
                                 headers, 31, _TW_NEWS_COLUMNS)


_TW_SECTOR_WINDOWS = (10, 20, 60)


def fetch_twstock_sector_overview(headers, window=20):
    """Sector rotation (板塊輪動) across the ~32 TWSE sector indices (類股指數), latest
    close. → DataFrame indexed by sector `slug`, one row per sector:
      name, group ('elec' 電子 / 'fin' 金融 / 'trad' 傳產), weight (% of mapped market cap)
      returns.d1 / .d5 / .d10 / .d20 / .d60 / .ytd   index return, percent
      rs, momentum         relative strength vs TAIEX over `window` days (100 = in line) and its
                           5-day change recentred on 100 — both clamped for the chart (clamped
                           True when they were); quadrant 'leading' / 'weakening' /
                           'improving' / 'lagging' is computed from the unclamped values;
                           migration_days = days in that quadrant; tail = the 4 previous
                           [rs, momentum] points
      foreign / trust / dealer   the sector's institutional net buy that day (億元, estimated)
      foreign_win / trust_win / dealer_win / foreign_win_prev   the same summed over `window`
                           days (億元), and the previous window's foreign sum
      stats.*              streaks and one-year percentiles the web page shows
    attrs: date (as of), summary (dict: up / down sector counts, migrations_today,
    whole-market foreign_total / trust_total in 億元 with their streaks, margin_change 億元,
    margin_pctl), concentration (dict: top3_buy_share = the top 3 sectors' share (0–1, not percent) of
    foreign net buying), flow_caps. window: 10 / 20 / 60. Blave data, any machine; no local
    cache (the api caches until the next close). Sector `slug`s are the keys
    fetch_twstock_sector_constituents takes."""
    if window not in _TW_SECTOR_WINDOWS:
        raise ValueError(f'window must be one of {_TW_SECTOR_WINDOWS}, got {window!r}')
    r = _retry_get(f'{BASE}/studio/market/twstock/sector/overview', headers=headers,
                   params={'window': window}, timeout=60, _body_on_5xx=True)
    body = r.json()
    df = pd.json_normalize(body.get('sectors') or [])
    df = df.set_index('slug') if 'slug' in df.columns else df
    df.attrs.update({k: body.get(k) for k in ('date', 'summary', 'concentration', 'flow_caps')})
    return df


def fetch_twstock_sector_up_share(headers, days=365):
    """Daily share of the ~32 TWSE sector indices that closed up — a sector-level breadth
    line. → Series `pct_up` (percent, 0–100) indexed by naive date over the last `days`
    calendar days (the api serves at most 730). The denominator is the sector indices that had
    a change figure that day, so it can vary from day to day. Blave data, any machine, no local
    cache.

    Not fetch_tw_sector_breadth: that one is the desktop-only count of up / down STOCKS per
    industry for the latest session, from TWSE open data. This one is a history of how many
    sector INDICES rose — use it on a cloud machine, or for a breadth time series."""
    if isinstance(days, bool) or not isinstance(days, numbers.Integral) or days < 1:
        raise ValueError(f'days must be a positive int, got {days!r}')
    r = _retry_get(f'{BASE}/studio/market/twstock/sector/breadth', headers=headers,
                   params={'days': int(days)}, timeout=60, _body_on_5xx=True)
    body = r.json()
    return pd.Series(body.get('pct_up') or [], index=pd.to_datetime(body.get('dates') or []),
                     name='pct_up', dtype=float).rename_axis('date')


def fetch_twstock_sector_constituents(slug, headers):
    """The five largest stocks by market cap in one sector (slug from
    fetch_twstock_sector_overview, e.g. 'semiconductor'), latest session. → DataFrame
    columns stock_id, name, chg (that day's change, percent), foreign (外資 net buy, 億元,
    estimated from net shares × close), themes (list of {'slug', 'name': {'zh', 'en', 'cn'}}
    for the concept themes in effect, [] when none or the theme store is down); attrs date (as
    of) and total (how many stocks the sector has). Only the top five come back — the full
    member list is not on this endpoint. An unknown slug is a 404. No local cache."""
    r = _retry_get(f'{BASE}/studio/market/twstock/sector/constituents/{slug}',
                   headers=headers, timeout=60, _body_on_5xx=True)
    body = r.json()
    df = pd.DataFrame(body.get('stocks') or [],
                      columns=['stock_id', 'name', 'chg', 'foreign', 'themes'])
    df.attrs.update({'date': body.get('date'), 'total': body.get('total')})
    return df


def fetch_twstock_screener(headers, filters=None, include_types=None, sort=None, limit=300):
    """Taiwan stock screener over Blave's nightly whole-market snapshot (POST
    /studio/market/twstock/screener/run) — one request, no local cache. → DataFrame of the
    matching stocks, best first by `sort`, at most `limit` (1–300) rows: stock_id, name,
    market ('twse' / 'tpex'), sec_type, industry (產業別 code), fin_quarter / rev_month (the
    filing each fundamental comes from), adj, themes, disposal / notice (None when the alert
    list was unavailable) and every numeric indicator. attrs: as_of, dates, total (matches
    before `limit`), columns, sort.

    filters: list of conditions, all must hold —
      {'indicator': <numeric key>, 'operator_id': 1 '>' | 2 '<' | 3 '>=' | 4 '<=', 'value': n}
      {'indicator': 'market' | 'industry' | 'theme', 'op': 'in' | 'not_in', 'values': [...]}
      {'indicator': 'exclude', 'values': ['disposal', 'notice']}   drop 處置股 / 注意股
    Numeric keys: per, pbr, debt_to_equity, interest_coverage_ttm (倍), dividend_yield, roe_ttm,
    gross_margin_q, operating_margin_q, rev_yoy, eps_yoy_q, eps_yoy_std_8q (8-quarter std of
    EPS YoY), debt_ratio, current_ratio, ret_{5,20,60}d (percent), eps_ttm, close (元),
    market_cap, turnover_20d, fcf_ttm, foreign_{5,20,60}d, trust_{5,20,60}d (億元 —
    `market_cap >= 300` is 300 億). A null value
    never matches. industry values are the 產業別 codes ('24' 半導體, see TWSE_INDUSTRY_NAMES).
    include_types: add any of 'etf', 'etn', 'reit', 'preferred', 'dr' (default: common stock
    only). sort: {'indicator': <numeric key>, 'dir': 'asc' | 'desc'} (default market cap,
    descending). An unknown key or value is a 400 whose message names it — fix the
    condition, never drop it."""
    body = {'filters': filters or [], 'include_types': include_types or [], 'limit': limit}
    if sort:
        body['sort'] = sort
    r = _retry_get(f'{BASE}/studio/market/twstock/screener/run', _method='post', json=body,
                   headers=headers, timeout=60, _body_on_5xx=True)
    out = r.json()
    df = pd.DataFrame(out.get('rows') or [])
    df.attrs.update({k: out.get(k) for k in ('as_of', 'dates', 'total', 'columns', 'sort')})
    return df

_TW_THEME_WINDOWS = (10, 20, 60)
_TW_THEME_RANGES = ('3m', '1y', '3y')
_TW_CHIP_SCOPES = ('theme', 'sector')


def _tw_groups_frame(rows, index='slug'):
    """Group rows → DataFrame on `index`: nested dicts flattened to dotted columns
    ('returns.d5', 'foreign.ratio') except `name`, which stays as the api sends it (a
    {'zh', 'en', 'cn'} dict for a theme, a plain string for a TWSE sector)."""
    rows = [dict(r) for r in rows or []]
    names = [r.pop('name', None) for r in rows]
    df = pd.json_normalize(rows)
    if rows:
        df.insert(0, 'name', names)
    return df.set_index(index) if index in df.columns else df


def _tw_snapshot(path, headers, params=None):
    r = _retry_get(f'{BASE}/{path}', headers=headers, params=params or {}, timeout=60,
                   _body_on_5xx=True)
    return r.json()


def fetch_twstock_theme_overview(headers, window=20):
    """Concept themes (題材族群: Blave's curated stock lists such as 'ai', 'memory'), latest
    close. → DataFrame indexed by theme `slug`, one row per active theme:
      name                 {'zh', 'en', 'cn'} — pick the user's language, e.g. name['zh']
      count                members still listed; snapshot_ym = the monthly list in use
      returns.d1 … .d60 / .ytd   the theme index's return, percent (equal-weight, total return);
                           returns_backfill.* True = that return reaches back before the list
                           first took effect (computed with today's members — say so)
      foreign / trust / dealer   that day's net buy over the members, 億元 (estimated, net shares
                           × close); *_win = summed over `window` days; foreign_win_prev = the
                           window before; foreign_win_ex_top = foreign_win without the largest
                           member; foreign_buy_members = members the foreign investors net-bought
      top.stock_id / top.name / top.mv_share   the largest member and its % of the theme's
                           market cap; top5 = the five largest [{'stock_id', 'name'}]. top,
                           top5 and mv_share use market caps as of the list's effective date
      stats.*              streaks and one-year percentiles; indexable (a page flag)
    attrs: date (as of), summary (up / down theme counts on the day, top / bottom by 20-day return,
    foreign_top), list_ym, first_ym, list_age_days, stale_months, pctl_includes_backfill,
    flow_caps. window: 10 / 20 / 60. No local cache. Members of one theme:
    fetch_twstock_theme_constituents; its index history: fetch_twstock_theme_index."""
    if window not in _TW_THEME_WINDOWS:
        raise ValueError(f'window must be one of {_TW_THEME_WINDOWS}, got {window!r}')
    body = _tw_snapshot('studio/market/twstock/theme/overview', headers, {'window': window})
    df = _tw_groups_frame(body.get('themes'))
    df.attrs.update({k: v for k, v in body.items() if k != 'themes'})
    return df


def fetch_twstock_theme_constituents(slug, headers):
    """One concept theme's member list. → DataFrame, one row per member (delisted ones last):
    stock_id, name, market ('twse' / 'tpex'), sector_slug, chg (that day's change, percent),
    foreign (that day's 外資 net buy, 億元, estimated), ret20 (20-day return, percent), rev_yoy
    (percent), roe (percent), foreign_share_chg_20d (change in foreign holding share, percentage
    points), disposal, delisted, last_trade_date, also (the other theme slugs holding it),
    reason ({'zh', 'en', 'cn'}: why it is in the list), sources (list of {'date', 'kind',
    'label': {'zh', 'en', 'cn'}, 'url'}). attrs: name and intro ({'zh', 'en', 'cn'}), date,
    count, snapshot_ym, effective_date, published_at, first_ym, status, changes ({'added',
    'removed', 'prev_ym'} vs last month's list), related, list_age_days, stale_months. The
    list is Blave's own curation, revised monthly. Unknown slug → 404, retired → 410. No
    local cache."""
    body = _tw_snapshot(f'studio/market/twstock/theme/constituents/{slug}', headers)
    df = pd.DataFrame(body.get('stocks') or [])
    df.attrs.update({k: v for k, v in body.items() if k != 'stocks'})
    return df


def fetch_twstock_theme_index(slug, headers, range='3m'):
    """One concept theme's index history. → DataFrame indexed by naive date: value (the theme
    index — equal weight, total return, 100 on attrs['base_date']), taiex / tpex (the TWSE /
    TPEx total-return indices scaled to 100 on the same day), n (members counted that day),
    snapshot_ym (the list used), is_backfill. range: '3m' / '1y' / '3y'. History from 2023.

    is_backfill True = before the theme's first list took effect: those days use that first
    list, chosen with hindsight — a backtest over them has look-ahead (survivorship) bias. Do
    not backtest on them; say so when a chart or a return includes them. A day's value is
    published after the close: use it from the next trading day on. No local cache."""
    if range not in _TW_THEME_RANGES:
        raise ValueError(f'range must be one of {_TW_THEME_RANGES}, got {range!r}')
    body = _tw_snapshot(f'studio/market/twstock/theme/{slug}/index', headers, {'range': range})
    df = pd.DataFrame(body.get('points') or [])
    if not df.empty:
        df['date'] = pd.to_datetime(df['date'])
        df = df.set_index('date')
    df.attrs.update({k: v for k, v in body.items() if k != 'points'})
    return df


def fetch_twstock_chip_breadth(scope, headers, window=20, inst='foreign'):
    """法人買超族群: per group, the share of its companies an institution net-bought over the
    last `window` trading days, against the same share for the whole market. → DataFrame
    indexed by group `slug`, ranked best first by `inst`:
      name                 a theme's {'zh', 'en', 'cn'} dict, or a sector's string
      total                companies counted (common stock with a known window sum)
      foreign.buy / .ratio / .gap / .rank   how many were net-bought, that share (percent), the
                           share minus the market's (percentage points), the rank by share
      trust.*              the same for investment trusts
    attrs: as_of (the flows date), baseline ({'foreign': {'buy', 'ratio', 'total'}, 'trust': …,
    'universe': 'twse' or 'twse+tpex'}), excluded (groups under min_group companies, not
    ranked), min_group, scope, window, inst, sources (attribution, {'zh', 'en', 'cn'}).
    scope: 'theme' (concept themes, 上市 + 上櫃) or 'sector' (TWSE sectors, 上市 only, compared
    with 上市 only). window 10 / 20 / 60; inst 'foreign' / 'trust'. A count of buyers, not
    money — a group can be mostly bought while its net flow is negative. Built nightly after
    the close: use from the next trading day on. No local cache."""
    if scope not in _TW_CHIP_SCOPES:
        raise ValueError(f'scope must be one of {_TW_CHIP_SCOPES}, got {scope!r}')
    if window not in _TW_THEME_WINDOWS:
        raise ValueError(f'window must be one of {_TW_THEME_WINDOWS}, got {window!r}')
    if inst not in ('foreign', 'trust'):
        raise ValueError(f"inst must be 'foreign' or 'trust', got {inst!r}")
    body = _tw_snapshot(f'studio/market/twstock/chip_breadth/{scope}', headers,
                        {'window': window, 'inst': inst})
    df = _tw_groups_frame(body.get('groups'))
    df.attrs.update({k: v for k, v in body.items() if k != 'groups'})
    return df


def fetch_twstock_chip_breadth_constituents(scope, slug, headers, window=20):
    """The counted companies of one fetch_twstock_chip_breadth group, market cap first. →
    DataFrame: stock_id, name, market, foreign / trust ('buy' / 'sell' / 'flat' over the
    window), market_cap (億元), ret_<window>d (percent), foreign_<window>d (外資 net buy over
    the window, 億元, estimated), themes ([{'slug', 'name': {'zh', 'en', 'cn'}}], the other
    themes), disposal / notice (None when attrs['alerts_available'] is False). attrs: group
    (this group's row, as in fetch_twstock_chip_breadth), ranked (False = under min_group),
    baseline, as_of, price_as_of, excluded_count, alerts_available, min_group, scope, window,
    slug, sources. No local cache."""
    if scope not in _TW_CHIP_SCOPES:
        raise ValueError(f'scope must be one of {_TW_CHIP_SCOPES}, got {scope!r}')
    if window not in _TW_THEME_WINDOWS:
        raise ValueError(f'window must be one of {_TW_THEME_WINDOWS}, got {window!r}')
    body = _tw_snapshot(f'studio/market/twstock/chip_breadth/{scope}/{slug}', headers,
                        {'window': window})
    df = pd.DataFrame(body.get('stocks') or [])
    df.attrs.update({k: v for k, v in body.items() if k != 'stocks'})
    return df


# Retry passes for ids the server could not fetch: smaller chunks, longer waits. The first
# pass keeps up to _FUNDAMENTAL_BATCH_WORKERS requests in flight: these datasets are read from the
# api's own whole-market store (no FinMind quota behind them), and a whole-market run is
# ~40 requests per dataset against the 500 / 5 min per-IP and per-key limit, which counts
# requests, not concurrency. Retry passes stay one request at a time — they only run when
# the server is already struggling.
_FUNDAMENTAL_RETRY_PASSES = ((50, 0), (10, 10), (5, 30))
_FUNDAMENTAL_BATCH_WORKERS = 4


def _in_order(fn, items, workers):
    """fn over items with at most `workers` calls in flight, results yielded in input
    order. Closing the generator (the caller raised) stops handing out new calls; only
    the ones already in flight finish."""
    if workers <= 1:
        yield from map(fn, items)
        return
    it = iter(items)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        window = collections.deque(pool.submit(fn, x) for x in itertools.islice(it, workers))
        while window:
            done = window.popleft().result()
            for x in itertools.islice(it, 1):
                window.append(pool.submit(fn, x))
            yield done


def _fetch_fundamental_batch(prefix, endpoint, stock_ids, headers, types=None):
    """Batch fetch fundamental data. Returns dict {stock_id: DataFrame}.
    Uses cache first; fetches uncached stocks via the batch API.

    `types` (statements only) keeps just those `type` rows: cut locally from a fresh full
    cache file when there is one, otherwise asked of the api and cached under a
    types-specific file, never the full one.

    An id the server reports in `failed` (rate limit / upstream error), or whose request
    errored, is retried; if it still fails, raises RuntimeError naming the ids instead of
    returning a result that silently lacks them. Ids absent from both `data` and `failed`
    genuinely have no data and are simply absent from the result."""
    types = _statement_types(types)
    results = {}
    pending = []

    for sid in stock_ids:
        df = _load_fundamental_cache(_fundamental_cache_path(prefix, sid), prefix=prefix)
        if df is not None and types:
            df = _only_types(df, types)
            if df.empty:
                continue   # full file has none of them: same answer the api would give
        elif df is None and types:
            df = _load_fundamental_cache(_fundamental_cache_path(prefix, sid, types), prefix=prefix)
        if df is not None:
            results[sid] = df
        else:
            pending.append(sid)
    pending = list(dict.fromkeys(pending))
    if not types:
        refreshed, pending = _bulk_refresh_fundamental(prefix, endpoint, pending, headers)
        results.update(refreshed)

    url = f'{BASE}/studio/market/twstock/batch/{endpoint}'
    params = {'types': ','.join(types)} if types else {}

    def _request(chunk):
        try:
            r = _retry_get(url, headers=headers,
                           params={'stock_ids': ','.join(chunk), **params}, timeout=120)
            return r.json()
        except Exception as e:   # handed back and judged in order by the caller
            return e

    for pass_no, (chunk_size, wait) in enumerate(_FUNDAMENTAL_RETRY_PASSES):
        if not pending:
            break
        if wait:
            print(f'  [batch] {endpoint}: retrying {len(pending)} failed ids in {wait}s')
            time.sleep(wait)
        chunks = [pending[i:i + chunk_size] for i in range(0, len(pending), chunk_size)]
        workers = _FUNDAMENTAL_BATCH_WORKERS if pass_no == 0 else 1
        failed, answered = [], False
        with contextlib.closing(_in_order(_request, chunks, workers)) as answers:
            for chunk, body in zip(chunks, answers):
                if isinstance(body, DataAccessError):
                    raise body
                if isinstance(body, requests.HTTPError):
                    status = getattr(body.response, 'status_code', None)
                    if status is not None and status < 500 and status != 429:
                        raise body   # bad request / auth: retrying cannot change the answer
                    failed.extend(chunk)
                    continue
                if isinstance(body, (requests.RequestException, ValueError)):
                    failed.extend(chunk)
                    continue
                if isinstance(body, BaseException):
                    raise body
                answered = True
                server_failed = set(body.get('failed') or ())
                failed.extend(sid for sid in chunk if sid in server_failed)
                for sid, records in (body.get('data') or {}).items():
                    if not records or sid in server_failed:
                        continue
                    df = pd.DataFrame(records)
                    df['date'] = pd.to_datetime(df['date'])
                    df = df.set_index('date').sort_index()
                    if types and not df['type'].isin(types).all():
                        # an api that predates `types` sent every item: that is the full frame
                        _save_fundamental_cache(_fundamental_cache_path(prefix, sid), df)
                        df = _only_types(df, types)
                    if df.empty:
                        continue
                    _save_fundamental_cache(_fundamental_cache_path(prefix, sid, types), df)
                    results[sid] = df
        pending = failed
        if not answered:
            # Every request already exhausted _retry_get's backoff: the server is not
            # answering, and smaller chunks would only multiply that wait.
            break

    if pending:
        raise RuntimeError(
            f'{url}: {len(pending)} stock ids still failed after retrying '
            f'(server rate limit, upstream error or no response) '
            f'— refusing to return a result missing them: {pending}')
    return results


def fetch_twstock_financials_batch(stock_ids, headers, types=None):
    """Batch fetch 台股季頻綜合損益表. Returns dict {stock_id: DataFrame}.
    types=['IncomeAfterTaxes', ...] returns only those items (much less to download)."""
    return _fetch_fundamental_batch('twstock_fin', 'financials', stock_ids, headers, types)


def fetch_twstock_balance_sheet_batch(stock_ids, headers, types=None):
    """Batch fetch 台股季頻資產負債表. Returns dict {stock_id: DataFrame}.
    types=['Equity', ...] returns only those items (much less to download)."""
    return _fetch_fundamental_batch('twstock_bs', 'balance_sheet', stock_ids, headers, types)


def fetch_twstock_monthly_revenue_batch(stock_ids, headers):
    """Batch fetch 台股月營收. Returns dict {stock_id: DataFrame}."""
    return _fetch_fundamental_batch('twstock_rev', 'monthly_revenue', stock_ids, headers)


def fetch_twstock_ratios_batch(stock_ids, headers, start=None, end=None):
    """Batch fetch 台股季頻財務比率. Returns dict {stock_id: DataFrame} (frames as
    fetch_twstock_ratios). A stock with no statements (ETFs), or no quarter inside
    start / end, is absent from the result."""
    frames = _fetch_fundamental_batch('twstock_ratios', 'ratios', stock_ids, headers)
    out = {sid: _ratios_range(df, start, end) for sid, df in frames.items()}
    return {sid: df for sid, df in out.items() if not df.empty}


def _mark_empty_months(prefix, sid, start, end):
    """Write empty-marker parquets for every PAST month in [start, end] that has
    no cached file.

    The /batch endpoint only returns months that have data, so the empty early
    months (e.g. institutional before the dataset existed) never get a file from
    _save_monthly — and the next run's extend path would re-fetch every one of
    them. Marking them here keeps a cold batch fetch a true cache hit on re-run.
    """
    cache_dir = _monthly_cache_dir(prefix, {'id': sid})
    cache_dir.mkdir(parents=True, exist_ok=True)
    current_ym = datetime.utcnow().strftime('%Y-%m')
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    for ym in _iter_months(start, end_str):
        if ym >= current_ym:        # never freeze the current (still-growing) month
            continue
        path = cache_dir / f'{ym}.parquet'
        if not path.exists():
            pd.DataFrame().to_parquet(path)


# /bulk: one request answers a dataset for every listed stock over a date window (api
# 2026-10). Worth it once a universe is a sizeable part of the market — below that the
# ~50-id /batch chunks download less. An older api (404) or any error → the /batch path.
_BULK_MIN_IDS = 400
_BULK_FUNDAMENTAL_DAYS = 400   # = the api's BULK_FUNDAMENTAL_MAX_DAYS
_BULK_BUILDING_WAIT_S = 90     # > the api's build budget (45 s) + its last chunk + gzip + one poll
# 503 `building` polls per dataset per fetch: every poll counts against the api's
# `twstock_bulk` 60 / 5 min, and one tick asks up to 4 datasets twice (check + run)
_BULK_MAX_POLLS = 6


def _fetch_twstock_bulk(endpoint, start, end, headers):
    """→ (records {id: rows}, covered ids, failed ids), or None to fall back to /batch.
    `covered` is the universe the api answered for: an id in it with no rows has none in
    the window; an id outside it was not looked at and must be asked of /batch."""
    url = f'{BASE}/studio/market/twstock/bulk/{endpoint}'
    give_up = time.monotonic() + _BULK_BUILDING_WAIT_S
    polls = 0
    while True:
        try:
            # one attempt each, bounded under the edge proxy's 100 s: /batch is the retry
            r = _retry_get(url, max_retries=1, headers=headers,
                           params={'start': start, 'end': end}, timeout=90)
            body = r.json()
            return body['data'], set(body['stock_ids']), set(body.get('failed') or ())
        except DataAccessError:
            raise
        except requests.HTTPError as e:
            # 503 `building`: another machine's request is building this very answer
            building = getattr(e.response, 'status_code', None) == 503 and '"building"' in (
                getattr(e.response, 'text', '') or '')
            if building and polls < _BULK_MAX_POLLS and time.monotonic() < give_up:
                polls += 1
                try:
                    wait = float(e.response.headers.get('Retry-After') or 3)
                except ValueError:
                    wait = 3.0
                # jitter: machines that ticked together must not come back together
                time.sleep(min(wait, 30) + random.uniform(0, 2))
                continue
            print(f'  [bulk] {endpoint}: {str(e)[:160]} — using /batch')
            return None
        except Exception as e:   # timed out, connection, malformed body
            print(f'  [bulk] {endpoint}: {type(e).__name__}: {str(e)[:160]} — using /batch')
            return None


def _fresh_since():
    """BLAVE_FETCH_FRESH_SINCE (naive-UTC ISO): manager/wait_for_bar sets it on the run that
    follows its freshness check, which fetched the same data moments before — a daily cache
    whose tail was fetched since then is served as is instead of asking the api again."""
    v = os.environ.get('BLAVE_FETCH_FRESH_SINCE')
    if not v:
        return None
    try:
        return datetime.strptime(v, _META_TS_FMT).strftime(_META_TS_FMT)
    except ValueError:
        return None


def _tail_fresh(meta, fresh_since, cap_to):
    """The single-file cache already reaches cap_to with a tail fetched at/after fresh_since."""
    return bool(fresh_since and meta and meta.get('to', '') >= cap_to
                and meta.get('tail_fetched_at', '') >= fresh_since)


class BatchIncomplete(RuntimeError):
    """A batch fetch where some ids still failed after the retry pass (server `failed` —
    upstream quota / error — or an errored request). `partial` holds the ids that did come
    back, `failed` the rest; a caller that can degrade (a report) may use `partial`, a
    backtest or live tick must not."""
    def __init__(self, msg, partial, failed):
        super().__init__(msg)
        self.partial, self.failed = partial, failed


class _NeedsBatchRange(RuntimeError):
    """A batch id whose cached range does not reach back to `start` (see _make_fetch_fn)."""


def _fetch_batch_cached(prefix, batch_url, id_param_name, raw_fn, parse_fn, ids, start, end, headers,
                         chunk_size=50, mark_empty_months=True, start_param='start', end_param='end',
                         date_chunk_days=None, bulk_endpoint=None):
    """Shared batch fetcher for monthly-cached datasets (Taiwan stocks and stock futures).

    Phase 1: ids that already have a local cache are extended (current-month delta).
             The delta itself is fetched through batch_url in chunk_size-id chunks — NOT
             one request per id — then handed to _extend_cache_monthly for the merge/write.
             (Previously this phase called raw_fn per id individually: on a warm run with
             ids in the hundreds that meant that many single-id HTTP calls, each paying
             api_plan_required's full auth cost — bcrypt check + 2 uncached MySQL lookups
             + 2 Redis rate-limit hits — independently, which is what actually made warm
             runs slow, not the local parquet reads. See twstock_momentum backtest timeout,
             2026-07.)
    Phase 2: ids with no local cache yet are fetched the same way, chunk_size ids per
             request, full requested range.

    raw_fn(id, start, end, headers) -> DataFrame   not called: a span before the cache goes to
                                                   phase 2 (see _make_fetch_fn); kept for callers
    parse_fn(records) -> DataFrame                 one id's batch records -> cached frame
    bulk_endpoint                                  台股 /bulk name: phase 1's delta comes from one
                                                   whole-market request when to_extend is large
    """
    start, end = _ymd(start), _ymd(end)
    results, uncached = {}, []

    single = prefix in _SINGLE_FILE_PREFIXES
    to_extend = []
    for _id in ids:
        if single:
            cached = _has_single_cache(prefix, {'id': _id})
        else:
            cache_dir = _monthly_cache_dir(prefix, {'id': _id})
            cached = cache_dir.exists() and bool(list(cache_dir.glob('*.parquet')))
        (to_extend if cached else uncached).append(_id)

    def _date_spans(range_start, range_end):
        """Split [range_start, range_end] into <= date_chunk_days pieces. Some batch
        endpoints (crypto /kline*) silently clamp an over-long single request to their
        own max window instead of erroring — chunking client-side is the only way to
        actually get the full requested range back."""
        if not date_chunk_days:
            return [(range_start, range_end)]
        s = datetime.strptime(range_start, '%Y-%m-%d')
        e = datetime.utcnow() if not range_end else datetime.strptime(range_end, '%Y-%m-%d')
        spans, cursor = [], s
        while cursor <= e:
            span_end = min(cursor + timedelta(days=date_chunk_days), e)
            spans.append((cursor.strftime('%Y-%m-%d'), span_end.strftime('%Y-%m-%d')))
            cursor = span_end + timedelta(days=1)
        return spans

    answered = []

    def _fetch_batch_range(id_list, range_start, range_end, size=chunk_size, workers=8, give_up_after=None):
        """size ids per request x date_chunk_days-sized date spans, `workers` at a time.
        give_up_after=N (serial only): when the first N requests all fail outright, the rest are
        not sent and their ids count as failed — a dead upstream answers the same to every one.
        Returns ({id: DataFrame}, failed_ids): frames merged across spans,
        missing/empty ids simply absent (caller treats absence as 'no data') — EXCEPT
        ids in failed_ids, whose chunk errored or was server-side rate-limited; for
        those, absence is unknown, not 'empty', and must never be cached as empty."""
        out, failed_ids = {}, set()
        id_chunks = [id_list[i:i + size] for i in range(0, len(id_list), size)]
        date_spans = _date_spans(range_start, range_end)
        jobs = [(idx, chunk, span) for idx, chunk in enumerate(id_chunks) for span in date_spans]

        def _fetch_chunk(idx, chunk, span):
            span_start, span_end = span
            partial = {}
            try:
                params = {id_param_name: ','.join(chunk), start_param: span_start, end_param: span_end}
                r = _retry_get(batch_url, headers=headers, params=params, timeout=120)
                body = r.json()
                answered.append(True)
                failed = body.get('failed', [])
                if failed:
                    print(f'  [batch] {batch_url} server-side fetch failed (rate limit or upstream error), dropped: {failed}')
                    failed_ids.update(failed)
                for _id, records in body.get('data', {}).items():
                    if records:
                        partial[_id] = _normalise_index(parse_fn(records))
            except DataAccessError:
                raise
            except requests.HTTPError as e:
                status = getattr(e.response, 'status_code', None)
                if status is not None and status < 500 and status != 429:
                    raise   # bad request / auth / unknown symbol: not a quota problem, retrying cannot help
                print(f'  [batch] {batch_url} chunk {idx + 1} {span}: error: {e}')
                failed_ids.update(chunk)
            except Exception as e:
                print(f'  [batch] {batch_url} chunk {idx + 1} {span}: error: {e}')
                failed_ids.update(chunk)
            return partial

        def _merge(partial):
            for _id, df in partial.items():
                out[_id] = pd.concat([out[_id], df]) if _id in out else df

        if workers == 1:
            dead = 0
            for n, (idx, chunk, span) in enumerate(jobs):
                if give_up_after and n >= give_up_after and dead == n:
                    print(f'  [batch] {batch_url}: first {n} retries all failed — not sending the rest')
                    for _, rest, _ in jobs[n:]:
                        failed_ids.update(rest)
                    break
                partial = _fetch_chunk(idx, chunk, span)
                dead += not partial and set(chunk) <= failed_ids
                _merge(partial)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_fetch_chunk, idx, chunk, span) for idx, chunk, span in jobs]
                for future in as_completed(futures):
                    _merge(future.result())

        for _id, df in out.items():
            out[_id] = df[~df.index.duplicated(keep='last')].sort_index()
        return out, failed_ids

    # Pre-fetch the delta for every to_extend id in one batched pass instead of
    # per-id inside _extend_one below. _extend_cache_monthly asks for
    # (last_cached_ts, tomorrow) which falls inside the current month, so a
    # current-month-start..tomorrow batch fetch covers the common case. After a
    # month rollover it ALSO asks each id to complete the previous month (its file
    # was last written mid-month — see _written_before_month_end); when any id
    # needs that, widen the batch window to the previous month's start so those
    # spans are served from the same batched pass — otherwise every warm id would
    # fall back to one single-id HTTP call each (the twstock_momentum-timeout
    # storm, once per month across the whole warm cache). Extra days before each
    # id's own last_ts are harmless, _extend_cache_monthly dedupes by index.
    prefetch_batch, prefetch_failed, prefetch_start = {}, set(), None
    if to_extend:
        now = datetime.utcnow()
        current_ym = now.strftime('%Y-%m')
        prev_ym = (now.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
        tomorrow = (now + timedelta(days=1)).strftime('%Y-%m-%d')

        def _prev_month_from(_id):
            """The day this id's previous month is read from, None when it needs no read."""
            whole = f'{prev_ym}-01'
            if single:
                meta = _read_single_meta(prefix, {'id': _id})   # footer only, no data pages
                # unknown / older coverage → treat as needing the wider window
                incomplete = meta is None or meta['to'] < prev_ym or _tail_needs_completion(meta, prev_ym)
                return whole if incomplete else None
            path = _monthly_cache_dir(prefix, {'id': _id}) / f'{prev_ym}.parquet'
            if not path.exists() or _written_before_month_end(path, prev_ym):
                return whole
            return _reread_from(path, prev_ym, _settle_delay(prefix))

        needed = [_prev_month_from(_id) for _id in to_extend] if prev_ym >= start[:7] else []
        prefetch_start = min([f'{current_ym}-01', *filter(None, needed)])
        fresh = _fresh_since()
        if single and fresh:
            cap_to = min((end or now.strftime('%Y-%m-%d'))[:7], current_ym)
            to_ask = [_id for _id in to_extend
                      if not _tail_fresh(_read_single_meta(prefix, {'id': _id}), fresh, cap_to)]
        else:
            to_ask = to_extend
        if single:
            # every id's seam re-read has to fall inside the window, or it demotes to phase 2
            metas = (_read_single_meta(prefix, {'id': _id}) for _id in to_ask)
            upper = tomorrow if (end or tomorrow)[:7] >= current_ym else f'{_next_month(end[:7])}-01'
            seams = [s for s in (_seam_from(m, current_ym) for m in metas if m) if s and s < upper]
            prefetch_start = min([prefetch_start, *seams])
        bulk = None
        # /bulk only serves the 1st of this or last month: an older start is /batch
        if bulk_endpoint and len(to_ask) >= _BULK_MIN_IDS and prefetch_start >= f'{prev_ym}-01':
            bulk = _fetch_twstock_bulk(bulk_endpoint, prefetch_start, tomorrow, headers)
        if bulk is None:
            prefetch_batch, prefetch_failed = _fetch_batch_range(to_ask, prefetch_start, tomorrow) \
                if to_ask else ({}, set())
        else:
            records, covered, bulk_failed = bulk
            prefetch_batch = {}
            for _id in to_ask:
                if _id in covered and _id not in bulk_failed and records.get(_id):
                    df = _normalise_index(parse_fn(records[_id]))
                    prefetch_batch[_id] = df[~df.index.duplicated(keep='last')].sort_index()
            rest = [_id for _id in to_ask if _id not in covered or _id in bulk_failed]
            prefetch_failed = set()
            if rest:
                more, prefetch_failed = _fetch_batch_range(rest, prefetch_start, tomorrow)
                prefetch_batch.update(more)

    def _make_fetch_fn(_id):
        def _fetch(s, e):
            # Any span inside the pre-fetched window (current-month delta, and the
            # previous-month completion after a rollover): serve from the batch.
            if prefetch_start is not None and s >= prefetch_start:
                if _id in prefetch_failed:
                    # Absence is unknown, not 'no data' — serving an empty frame here
                    # would let the previous-month completion path rewrite the month
                    # file (mtime past month end = complete) and freeze the hole.
                    # Raising demotes this id to the phase-2 full-range batch refetch.
                    raise RuntimeError(f'batch prefetch failed for {_id}')
                df = prefetch_batch.get(_id)
                if df is None:
                    return pd.DataFrame()
                return df[(df.index >= s) & (df.index < e)]
            # A span before the pre-fetched window (an earlier start than the cache, a
            # common edit while iterating on a backtest): not one single-id request per id —
            # 300 ids that way blew Blave's 500 requests / 5 min and sat in 429 backoff.
            # Raising demotes the id to the phase-2 batch over the whole range, which
            # _save_monthly / _save_single merge with what is already cached.
            raise _NeedsBatchRange(_id)
        return _fetch

    def _extend_one(_id):
        return _extend_cache_monthly(
            prefix, {'id': _id},
            _make_fetch_fn(_id),
            start, end,
        )

    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_extend_one, _id): _id for _id in to_extend}
        for future in as_completed(futures):
            _id = futures[future]
            try:
                results[_id] = future.result()
            except Exception:
                uncached.append(_id)

    # Whole months, like _extend_cache_monthly's spans: a month stored here counts as
    # complete from then on, so a mid-month start (or a mid-month `end` in a past month,
    # monthly layout; the single layout tracks that in tail_fetched_at) would otherwise
    # leave a permanent hole. The answer is cut back to [start, end] below, and a month
    # already final on disk takes only that range (_save_monthly).
    full_start = f'{start[:7]}-01' if start else start
    full_end = end
    if end and not single and end[:7] < datetime.utcnow().strftime('%Y-%m'):
        full_end = (_month_end_utc(end[:7]) - timedelta(days=1)).strftime('%Y-%m-%d')
    answered.clear()
    fetched, failed_ids = _fetch_batch_range(uncached, full_start, full_end)
    # One serial pass in smaller chunks, no waiting and no loop: the usual cause is the server's
    # hourly upstream quota (2026-10-03: FinMind 27k calls against 18k, 7,254 stock-requests
    # dropped and a backtest went through with 0 trades), which will not come back within the run.
    # Skipped when no request got any answer — _retry_get already backed off.
    if failed_ids and answered:
        retry_ids = [_id for _id in dict.fromkeys(uncached) if _id in failed_ids]
        retry_ids += sorted(failed_ids.difference(retry_ids))
        print(f'  [batch] {batch_url}: retrying {len(retry_ids)} failed ids, one request at a time')
        again, failed_ids = _fetch_batch_range(retry_ids, full_start, full_end,
                                               size=max(1, chunk_size // 5), workers=1, give_up_after=3)
        for _id, df in again.items():
            df = pd.concat([fetched[_id], df]) if _id in fetched else df
            fetched[_id] = df[~df.index.duplicated(keep='last')].sort_index()
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end_str) + pd.Timedelta(days=1)
    for _id, df in fetched.items():
        if _id in failed_ids:
            continue   # partial spans of a failed id: caching them would freeze the hole
        if single:
            _save_single(prefix, {'id': _id}, df, start, end)
        else:
            _save_monthly(prefix, {'id': _id}, df, (start_ts, end_ts))
        # match _extend_cache_monthly's own [start, end] clamp so both phases return
        # the same range regardless of how much extra the raw fetch pulled back
        results[_id] = df[(df.index >= start_ts) & (df.index < end_ts)]
    # Mark every in-range past month with no data as an empty parquet, so the next
    # run is a cache hit instead of re-fetching the empty months. Ids with any
    # failed chunk are skipped for the whole range: a transient fetch failure is
    # not evidence of an empty month, and a wrongly-frozen empty parquet would
    # hide that id's history on every future warm run. (Single-file layout: an
    # id that came back with no rows at all gets an empty frame whose footer meta
    # covers the range — same "fetched, empty" meaning; never overwrites a file
    # that already has rows.)
    if start and mark_empty_months:
        for _id in uncached:
            if _id in failed_ids:
                continue
            if single:
                if _id not in fetched:
                    _save_single(prefix, {'id': _id}, pd.DataFrame(), start, end)
            else:
                _mark_empty_months(prefix, _id, start, end)

    if failed_ids:
        failed = sorted(failed_ids)
        shown = ', '.join(map(str, failed[:100])) + (f' … (+{len(failed) - 100} more)' if len(failed) > 100 else '')
        raise BatchIncomplete(
            f'{batch_url}: {len(failed)} ids still failed after retrying — refusing to return a result missing '
            f'them: {shown}. Usually temporary (the server\'s data quota or an upstream outage): run again later. '
            f'If the same ids fail on every run, they do not exist or are delisted on this source — remove them '
            f'from the universe.', results, failed)
    return results


_TWSTOCK_BULK_DAILY = frozenset({'price', 'price_adj'})


def _fetch_twstock_cached_batch(prefix, endpoint, raw_fn, parse_fn, stock_ids, start, end, headers):
    """Shared batch fetcher for monthly-cached 台股 datasets. Thin wrapper over
    _fetch_batch_cached — kept for existing callers (stock_ids param name, 50/chunk)."""
    return _fetch_batch_cached(
        prefix, f'{BASE}/studio/market/twstock/batch/{endpoint}', 'stock_ids',
        raw_fn, parse_fn, stock_ids, start, end, headers, chunk_size=50,
        bulk_endpoint=endpoint if endpoint in _TWSTOCK_BULK_DAILY else None)


def fetch_twstock_shareholding_batch(stock_ids, start, end, headers):
    """Batch fetch 台股週頻股東人數. Returns dict {stock_id: DataFrame(shareholders)}."""
    def _parse(records):
        df = pd.DataFrame(records)
        df['date'] = pd.to_datetime(df['date'])
        df = df.set_index('date').sort_index()
        total = df[df['level'] == 'total'][['people']].rename(columns={'people': 'shareholders'}).astype(float)
        return total[~total.index.duplicated(keep='last')]
    return _fetch_twstock_cached_batch(
        'twstock_shareholding', 'shareholding', _fetch_twstock_shareholding_raw, _parse,
        stock_ids, start, end, headers)


def _tw_parse_adj_records(records):
    df = pd.DataFrame(records)
    df['date'] = pd.to_datetime(df['date'])
    df = df.set_index('date').sort_index()[['open', 'close']].rename(
        columns={'open': 'Open', 'close': 'Close'}).astype(float)
    return df.replace(0, float('nan')).ffill()


def _tw_parse_raw_records(records):
    df = pd.DataFrame(records)
    df['date'] = pd.to_datetime(df['date'])
    cols = [c for c in ['open', 'high', 'low', 'close', 'volume'] if c in df.columns]
    df = df.set_index('date').sort_index()[cols].rename(
        columns={'open': 'Open', 'high': 'High', 'low': 'Low',
                 'close': 'Close', 'volume': 'Volume'}).astype(float)
    return df.replace(0, float('nan')).ffill()


def _tw_blave_daily_batch(stock_ids, start, end, headers, adjust):
    """Daily bars for many stocks from the Blave batch endpoint (price_adj / price), cached."""
    if adjust:
        return _fetch_twstock_cached_batch('twstock_price3', 'price_adj', _fetch_twstock_price_raw,
                                           _tw_parse_adj_records, stock_ids, start, end, headers)
    return _fetch_twstock_cached_batch('twstock_price_nonadj', 'price', _fetch_twstock_price_nonadj_raw,
                                       _tw_parse_raw_records, stock_ids, start, end, headers)


def fetch_twstock_price_adj_batch(stock_ids, start, end, headers):
    """Batch fetch 台股向後調整日K. Returns dict {stock_id: DataFrame(Open, Close)}."""
    results = _twstock_batch(lambda ids: _tw_blave_daily_batch(ids, start, end, headers, True),
                             stock_ids, start, end, True, headers)
    _tw_daily_note(results, start)
    return {sid: df[['Open', 'Close']] if {'Open', 'Close'} <= set(df.columns) else df
            for sid, df in results.items()}


def fetch_twstock_price_batch(stock_ids, start, end, headers):
    """Batch fetch 台股原始日K OHLCV（未除權息）. Returns dict {stock_id: DataFrame(Open,
    High, Low, Close, Volume)}. Same data and cache as fetch_twstock_price — use for
    High/Low-based screens (KD, breakout, range) across many stocks; do NOT use for
    backtesting across ex-dividend dates (use fetch_twstock_price_adj_batch)."""
    results = _twstock_batch(lambda ids: _tw_blave_daily_batch(ids, start, end, headers, False),
                             stock_ids, start, end, False, headers)
    _tw_daily_note(results, start)
    return {sid: _sanity_check_ohlc(df, f'{sid} twstock price')
            for sid, df in results.items()}


_TW_WIDE_FIELDS = {'Open': 'open', 'High': 'high', 'Low': 'low', 'Close': 'close', 'Volume': 'volume',
                   'Amount': 'amount'}
_TW_WIDE_PRICES = ('Open', 'High', 'Low', 'Close')


def fetch_twstock_wide(stock_ids, start, end, headers, fields=('Open', 'Close'), adjust=True):
    """台股日線寬表 for a large pool: {field: DataFrame(date × stock_id)} — fields from Open, High,
    Low, Close (adjusted when `adjust`, as fetch_twstock_price_adj_batch; raw OHLC as
    fetch_twstock_price_batch, with its invalid-bar drop), Volume (shares) and Amount (成交金額,
    TWD). The prices are the batch's, cell for cell, built straight from the Blave CDN's
    whole-market files without one DataFrame per stock: the whole market 2015 on is about 0.85 GB
    at its peak for Open + Close, the batch about 2.5 GB.

    Volume and Amount are the exchange's numbers as they are — 0 on a listed day with no trade —
    not carried forward like the batch's Volume. A stock's days without a row (before it lists,
    halted all day, after a delisting) are NaN in every field. Columns: the ids asked, in order,
    that have at least one row in the window; the index is every day any of them has a row.
    attrs['asof'] (on each table) = the day the tables are complete through.

    Same sources and refusals as the batch: a CDN short of the latest 17:35 final takes the
    missing days from Blave (_tw_blave_tail; Amount is NaN on those days — Blave does not serve
    it), and in a live scope a table still short raises FeedNotPublished; ids the CDN does not
    list come from the batch chain (Blave, the desktop's key-free sources), as does everything
    when the CDN cannot serve — their Volume then is the batch's and Amount NaN (a ⚠️ line says
    so). BatchIncomplete / an access error as the batch raises them."""
    fields = tuple(fields)
    if not fields or any(f not in _TW_WIDE_FIELDS for f in fields):
        raise ValueError(f'fetch_twstock_wide: fields must be some of {list(_TW_WIDE_FIELDS)}, got {fields}')
    ids = list(dict.fromkeys(str(i) for i in stock_ids))
    manifest = None
    if _twstock_daily_source() == 'cdn':
        try:
            manifest = _tw_cdn_manifest()
        except TwCdnUnavailable as e:
            print(f"  ⚠️  台股寬表: Blave CDN unavailable ({e}) — using the batch")
    on_cdn = [i for i in ids if i in manifest['stocks']] \
        if manifest and start >= manifest.get('first_day', _TW_CDN_FIRST_DAY) else []
    whole = len(on_cdn) > _TW_CDN_WHOLE_MARKET_IDS or (on_cdn and {'Volume', 'Amount'} & set(fields))
    tables = None
    if whole:
        try:
            tables, meta = _tw_wide_cdn(on_cdn, start, end, fields, adjust, manifest, headers)
        except (TwCdnUnavailable, OSError) as e:
            print(f"  ⚠️  台股寬表: Blave CDN whole-market files unavailable ({type(e).__name__}: {str(e)[:100]}) "
                  f"— using the batch")
    if tables is None:
        meta, on_cdn = {}, []
    else:
        _tw_cdn_refuse_behind(meta, end, manifest, _TW_CDN_PUBLISHED, '台股寬表')
    rest = [i for i in ids if i not in on_cdn]
    if rest:
        frames = _twstock_batch(lambda r: _tw_blave_daily_batch(r, start, end, headers, adjust),
                                rest, start, end, adjust, headers)
        if not adjust:
            frames = {sid: _sanity_check_ohlc(df, f'{sid} twstock price') for sid, df in frames.items()}
        if {'Volume', 'Amount'} & set(fields):
            print(f"  ⚠️  台股寬表: {len(rest)} id(s) not served from the Blave CDN files — their Volume is the "
                  f"batch's (carried forward on untraded days), Amount is NaN")
        meta.update(frames)
        extra = {f: pd.DataFrame({sid: df[f] for sid, df in frames.items() if not df.empty and f in df.columns})
                 for f in fields}
        if tables is None:
            tables = {f: extra[f] for f in fields}
        else:
            tables = {f: pd.concat([tables[f], extra[f]], axis=1) for f in fields}
    _tw_daily_note(meta, start)
    order = [i for i in ids if any(i in tables[f].columns and tables[f][i].notna().any() for f in fields)
             or (i in meta and not meta[i].empty)]
    asof = min((df.attrs['asof'] for df in meta.values() if df.attrs.get('asof')), default=None)
    out = {}
    for f in fields:
        t = tables[f].reindex(columns=order)
        t = t.sort_index()
        t.index.name = 'date'
        t.attrs = {'asof': asof} if asof else {}
        out[f] = t
    index = out[fields[0]].index
    for f in fields[1:]:
        index = index.union(out[f].index)
    return {f: t.reindex(index) if not t.index.equals(index) else t for f, t in out.items()}


def _tw_wide_cdn(ids, start, end, fields, adjust, manifest, headers):
    """The CDN part of fetch_twstock_wide → ({field: DataFrame}, {id: empty frame with the batch's
    attrs}). The batch's own lag chain runs on the attrs frames: a lagging id gets a one-row frame
    (its last CDN day and factor) that _tw_blave_tail extends, and the tail rows go back into the
    tables."""
    import pyarrow.compute as pc
    last = min(end or manifest['asof'], manifest['asof'])
    years = [y for y in sorted(manifest['years']) if y.isdigit() and len(y) == 4 and start[:4] <= y <= last[:4]]
    need = set(fields) | (set(_TW_WIDE_PRICES) if not adjust else set())
    cols = ['stock_id', 'date'] + [_TW_WIDE_FIELDS[f] for f in _TW_WIDE_FIELDS if f in need]
    paths = [_tw_cdn_hashed(f'year/{y}.parquet', manifest,
                            None if manifest['years'][y].get('immutable') else manifest.get('recent_from'))
             for y in years]
    paths.append(_tw_cdn_hashed('recent.parquet', manifest))
    events = _read_parquet(_tw_cdn_hashed('events.parquet', manifest))
    complete = _tw_cdn_whole_complete(ids, end, manifest)
    # from the start year's first day, as the batch: a stock untraded on the window's first days
    # carries the price before the window in (filled first, cut to `start` after)
    lo = pa.scalar(pd.Timestamp(start[:4] + '-01-01').date())
    hi = pa.scalar(min(pd.Timestamp(end or complete), pd.Timestamp(complete)).date())   # a later day comes with the tail
    want = pa.array(ids)
    parts = []
    for p in paths:
        t = _read_table(p, columns=cols)
        keep = pc.and_(pc.is_in(t['stock_id'], value_set=want), pc.greater_equal(t['date'], lo))
        keep = pc.and_(keep, pc.less_equal(t['date'], hi))
        parts.append(t.filter(keep))
    days = np.unique(np.concatenate([p['date'].to_numpy() for p in parts] + [np.array([], 'datetime64[D]')]))
    present = set().union(*(pc.unique(p['stock_id']).to_pylist() for p in parts))
    columns = [i for i in ids if i in present]
    cpos = {s: k for k, s in enumerate(columns)}
    shape = (len(days), len(columns))
    arrays = {f: np.full(shape, np.nan) for f in _TW_WIDE_FIELDS if f in need}
    has_row = np.zeros(shape, dtype=bool)
    for t in parts:   # the years in order, then recent.parquet: a later file's row wins (the batch's keep='last')
        r = np.searchsorted(days, t['date'].to_numpy())
        enc = t['stock_id'].combine_chunks().dictionary_encode()
        c = np.array([cpos[s] for s in enc.dictionary.to_pylist()], dtype=np.int64)[enc.indices.to_numpy()]
        has_row[r, c] = True
        for f, a in arrays.items():
            a[r, c] = t[_TW_WIDE_FIELDS[f]].to_numpy(zero_copy_only=False).astype(float)
    del parts
    index = pd.DatetimeIndex(days.astype('datetime64[ns]'), name='date')
    factor = np.ones(shape)
    if adjust and columns:
        ev = events[events['stock_id'].isin(columns) & (events['prev_close'] > 0) & (events['ref_price'] > 0)]
        ev_day = pd.to_datetime(ev['date'])
        first = pd.to_datetime(ev['stock_id'].map(lambda s: manifest['stocks'][s][1]))
        ev, ev_day = ev[ev_day > first], ev_day[ev_day > first]
        step = np.ones((len(days) + 1, len(columns)))
        # an event before the window scales the whole window, one after its last day nothing
        np.multiply.at(step, (index.searchsorted(ev_day.to_numpy(), 'left'),
                              pd.Index(columns).get_indexer(ev['stock_id'])),
                       (ev['prev_close'] / ev['ref_price']).to_numpy())
        factor = np.cumprod(step[:-1], axis=0)
        del step
    for f, a in arrays.items():
        if f in _TW_WIDE_PRICES:
            a[a == 0] = np.nan
            if adjust:
                np.round(a * factor, 2, out=a)
            a[:] = pd.DataFrame(a).ffill().to_numpy()
        a[~has_row] = np.nan
    cut = index >= pd.Timestamp(start)
    if not cut.all():
        arrays = {f: a[cut] for f, a in arrays.items()}
        has_row, factor, index = has_row[cut], factor[cut], index[cut]
        k = has_row.any(axis=0)
        if not k.all():   # a stock whose rows all fall before `start` is not a column, as in the batch
            columns = [c for c, keep in zip(columns, k) if keep]
            arrays = {f: a[:, k] for f, a in arrays.items()}
            has_row, factor = has_row[:, k], factor[:, k]
    if not adjust:
        _tw_wide_drop_invalid(arrays, has_row)
        keep = has_row.any(axis=1)   # a day whose only bars were dropped is not a day of the batch's tables
        if not keep.all():
            arrays = {f: a[keep] for f, a in arrays.items()}
            has_row, factor, index = has_row[keep], factor[keep], index[keep]
    tables = {f: pd.DataFrame(arrays.pop(f), index=index, columns=columns) for f in fields}
    del arrays

    def stub(sid):
        df = pd.DataFrame(columns=_TW_DAILY_COLS)
        df.attrs.update({'source': 'TWSE' if manifest['stocks'][sid][0] == 'twse' else 'TPEx',
                         'via': 'Blave CDN', 'asof': complete})
        return df
    meta = {sid: stub(sid) for sid in ids}
    lagging = _tw_cdn_lagging(meta, end, manifest, headers)
    if lagging:
        _tw_wide_tail(tables, meta, lagging, factor, has_row, columns, index, end, adjust, headers)
    return tables, meta


def _tw_wide_tail(tables, meta, lagging, factor, has_row, columns, index, end, adjust, headers):
    """The batch's Blave tail for the lagging ids, joined onto the tables in place."""
    rows = {}
    for sid in lagging:
        k = columns.index(sid) if sid in columns else None
        last = np.flatnonzero(has_row[:, k]) if k is not None else []
        if not len(last):
            continue
        day = index[last[-1]]
        df = pd.DataFrame({c: [np.nan] for c in _TW_DAILY_COLS}, index=pd.DatetimeIndex([day], name='date'))
        df.attrs.update({**meta[sid].attrs, 'tw_factor': float(factor[last[-1], k])})
        rows[sid] = df
        meta[sid] = df

    def _tail(group, s, adj):
        try:
            return _tw_blave_daily_batch(group, s, end, headers, adj)
        except BatchIncomplete as e:
            return e.partial
    try:
        _tw_blave_tail(meta, list(rows), end, adjust, _tail)
    except Exception as e:
        if not _no_blave_access(e):
            print(f"  ⚠️  台股寬表: Blave failed for the days after the CDN's ({type(e).__name__}: "
                  f"{str(e)[:100]}) — serving the CDN through its day")
    for sid, one in rows.items():
        df = meta[sid]
        meta[sid] = _tw_attrs_only(df)
        tail = df[df.index > one.index[0]]
        if tail.empty:
            continue
        if not adjust:
            tail = _sanity_check_ohlc(tail, f'{sid} twstock price')
        for f, t in tables.items():
            if f == 'Amount' or f not in tail.columns:
                continue
            new = tail.index.difference(t.index)
            if len(new):
                tables[f] = t = pd.concat([t, pd.DataFrame(np.nan, index=new, columns=t.columns)]).sort_index()
            t.loc[tail.index, sid] = tail[f].to_numpy(float)


def _tw_attrs_only(df):
    out = pd.DataFrame(columns=_TW_DAILY_COLS)
    out.attrs = dict(df.attrs)
    return out


def _tw_wide_drop_invalid(arrays, has_row):
    """_sanity_check_ohlc on the raw tables: a bar with high < low or a missing / non-positive price
    is dropped (NaN in every field), an open or close outside the range widens it."""
    o, h, l, c = (arrays[f] for f in _TW_WIDE_PRICES)
    with np.errstate(invalid='ignore'):
        bad = has_row & ((h < l) | np.isnan(o) | np.isnan(h) | np.isnan(l) | np.isnan(c)
                         | (o <= 0) | (h <= 0) | (l <= 0) | (c <= 0))
    if bad.any():
        print(f"  ⚠️  台股寬表: dropped {int(bad.sum())} bar(s) with invalid OHLC (high<low, non-positive or NaN price) "
              f"in {int(bad.any(axis=0).sum())} id(s)")
        for a in arrays.values():
            a[bad] = np.nan
        has_row &= ~bad
    with np.errstate(invalid='ignore'):
        body_hi, body_lo = np.fmax(o, c), np.fmin(o, c)
        fix = has_row & ((h < body_hi * (1 - 1e-9)) | (l > body_lo * (1 + 1e-9)))
    if fix.any():
        print(f"  ⚠️  台股寬表: widened the high/low of {int(fix.sum())} bar(s) whose open or close lay outside it")
        h[fix] = np.maximum(h, body_hi)[fix]
        l[fix] = np.minimum(l, body_lo)[fix]


def fetch_twstock_per_batch(stock_ids, start, end, headers):
    """Batch fetch 台股每日本益比/股價淨值比/殖利率. Returns dict {stock_id:
    DataFrame(dividend_yield, PER, PBR)}. Same data and cache as fetch_twstock_per —
    use for value screens (殖利率 > x%, PER < y) across many stocks."""
    def _parse(records):
        df = pd.DataFrame(records)
        df['date'] = pd.to_datetime(df['date'])
        return df.set_index('date').sort_index()
    return _fetch_twstock_cached_batch(
        'twstock_per', 'per', _fetch_twstock_per_raw, _parse,
        stock_ids, start, end, headers)


def fetch_twstock_institutional_batch(stock_ids, start, end, headers):
    """Batch fetch 台股三大法人. Returns dict {stock_id: DataFrame(foreign_net, ...)}."""
    def _parse(records):
        df = pd.DataFrame(records)
        df['date'] = pd.to_datetime(df['date'])
        df = df.set_index('date').sort_index()
        df['foreign_net'] = df['foreign_buy'] - df['foreign_sell']
        return df.fillna(0)
    return _fetch_twstock_cached_batch(
        'twstock_inst', 'institutional', _fetch_twstock_inst_raw, _parse,
        stock_ids, start, end, headers)


def _fetch_twstock_foreign_shareholding_raw(stock_id, start, end, headers):
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twstock/foreign_shareholding/{stock_id}',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame()
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    return df.set_index('date').sort_index()


def fetch_twstock_foreign_shareholding_batch(stock_ids, start, end, headers):
    """Batch fetch 台股外資持股表. Returns dict {stock_id: DataFrame}.
    Key columns: ForeignInvestmentSharesRatio (持股比率%), ForeignInvestmentShares (持股股數),
    ForeignInvestmentRemainRatio (剩餘可投資比率%), NumberOfSharesIssued (已發行股數)."""
    def _parse(records):
        df = pd.DataFrame(records)
        df['date'] = pd.to_datetime(df['date'])
        return df.set_index('date').sort_index()
    return _fetch_twstock_cached_batch(
        'twstock_foreign_sh', 'foreign_shareholding', _fetch_twstock_foreign_shareholding_raw, _parse,
        stock_ids, start, end, headers)


# ── Taiwan market-wide data (大盤) ────────────────────────────────────────────
# 全市場層級,沒有 stock_id 維度。個股層級的同名資料請用上面的 fetch_twstock_* 系列。

def _fetch_twmarket_index_raw(index_id, start, end, headers):
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twmarket/index/{index_id}',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame(columns=['Open', 'High', 'Low', 'Close'])
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    return df.set_index('date').sort_index()[['open', 'high', 'low', 'close']].rename(
        columns={'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close'}).astype(float)


def fetch_twmarket_index(start, end, headers, index_id='TAIEX'):
    """大盤加權指數日K（發行量加權股價指數）. Returns DataFrame with Open/High/Low/Close.
    1999-01-05 起;`TAIEX` 是目前唯一支援的 index_id（其他值 API 回 400）。
    指數本身沒有成交量欄位——大盤成交量/成交金額請用 fetch_twmarket_turnover。"""
    df = _extend_cache_monthly(
        'twmarket_index', {'id': index_id},
        lambda s, e: _fetch_twmarket_index_raw(index_id, s, e, headers),
        start, end,
    )
    return _sanity_check_ohlc(df, f'{index_id} twmarket index')


def _fetch_twmarket_raw(endpoint, columns, start, end, headers):
    """Shared raw fetch for the market-wide (no stock_id) twmarket endpoints."""
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twmarket/{endpoint}',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame(columns=columns)
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    df = df.set_index('date').sort_index()
    cols = [c for c in columns if c in df.columns]
    return df[cols].astype(float)


_TWMARKET_TURNOVER_COLUMNS = ['volume', 'value', 'trades']
_TWMARKET_INST_COLUMNS = ['foreign', 'investment_trust', 'dealer', 'total']
_TWMARKET_MARGIN_COLUMNS = ['margin_balance', 'margin_balance_prev', 'margin_balance_value',
                            'short_balance', 'short_balance_prev']


def fetch_twmarket_turnover(start, end, headers):
    """全市場每日成交量值（TWSE 集中市場）. Returns DataFrame with columns:
    volume（成交股數,股）、value（成交金額,元）、trades（成交筆數）. 1990-01-04 起。"""
    return _extend_cache_monthly(
        'twmarket_turnover', {'id': 'TWSE'},
        lambda s, e: _fetch_twmarket_raw('turnover', _TWMARKET_TURNOVER_COLUMNS, s, e, headers),
        start, end,
    )


def _inst_off_total(df):
    """Rows where foreign + investment_trust + dealer is not 合計 (NaN counts as off)."""
    return ~((df['foreign'] + df['investment_trust'] + df['dealer'] - df['total']).abs() <= 0.5)


_INST_SUM_MAX_DROPS = 3


def _drop_twmarket_inst_off_total():
    """The Blave series used to add 外資自營商 to dealer a second time (it is already inside
    自營商), and past rows in the cache are never re-fetched. Delete the cached file while any row
    is off 合計; mark it good once a file passes, so a copy downloaded before the api served the
    fix is dropped again instead of frozen. At most one drop per UTC day and
    _INST_SUM_MAX_DROPS in all: a row the api itself still serves off 合計 must not cost a full
    re-download on every call. NaN rows are skipped (a source gap, not this bug)."""
    path = _single_path('twmarket_institutional', {'id': 'TWSE'})
    good = path.with_name(f'{path.name}.dealer_sum')
    if good.exists():
        return
    try:
        df = _read_parquet(path, columns=_TWMARKET_INST_COLUMNS)
    except Exception:
        return                            # nothing cached yet, or an old monthly dir not migrated
    drops = path.with_name(f'{path.name}.dealer_sum_drops')
    try:
        days = _read_text(drops).split()
    except OSError:
        days = []
    today = datetime.utcnow().strftime('%Y-%m-%d')
    try:
        if not _inst_off_total(df.dropna()).any() or len(days) >= _INST_SUM_MAX_DROPS:
            good.touch()
            drops.unlink(missing_ok=True)
        elif today not in days:
            path.unlink(missing_ok=True)
            drops.write_text(' '.join(days + [today]))
    except OSError:
        return                            # file in use (Windows) — try again next call


def fetch_twmarket_institutional(start, end, headers):
    """全市場三大法人每日買賣超. Returns DataFrame with columns:
    foreign / investment_trust / dealer / total,皆為淨買賣超金額（元,買 - 賣）。
    2004-04-07 起。foreign + investment_trust + dealer = total:外資自營商已含在 dealer
    (自營商)裡,foreign 不含外資自營商。
    個股層級請改用 fetch_twstock_institutional。"""
    _drop_twmarket_inst_off_total()
    return _extend_cache_monthly(
        'twmarket_institutional', {'id': 'TWSE'},
        lambda s, e: _fetch_twmarket_raw('institutional', _TWMARKET_INST_COLUMNS, s, e, headers),
        start, end,
    )


def fetch_twmarket_margin(start, end, headers):
    """全市場融資融券餘額. Returns DataFrame with columns:
    margin_balance / margin_balance_prev（融資餘額與前日餘額,張）、
    margin_balance_value（融資金額,元）、
    short_balance / short_balance_prev（融券餘額與前日餘額,張）. 2001-01-03 起。"""
    return _extend_cache_monthly(
        'twmarket_margin', {'id': 'TWSE'},
        lambda s, e: _fetch_twmarket_raw('margin', _TWMARKET_MARGIN_COLUMNS, s, e, headers),
        start, end,
    )


def fetch_twmarket_margin_maintenance(start, end, headers):
    """大盤融資維持率 (whole-market margin maintenance ratio). → DataFrame indexed by naive date,
    one column `maintenance_ratio` in percent (151.93 = 151.93 %). 上市 (TWSE) only — there is no
    上櫃 series. History from 2002-11-26 (start None = from then). Cached one file like
    fetch_twmarket_margin. Published after the close: in a strategy use a day's value from the
    next trading day on (no FEED_TIMING entry, align_feed does not take it)."""
    return _extend_cache_monthly(
        'twmarket_margin_maint', {'id': 'TWSE'},
        lambda s, e: _fetch_twmarket_raw('margin_maintenance', ['maintenance_ratio'], s, e, headers),
        start or '2002-11-26', end,
    )


def fetch_twmarket_dividend_points(start, end, headers):
    """加權指數每日除息點數 (TAIEX daily index dividend points) — the correction
    term for 正逆價差 fair-basis math. DatetimeIndex, columns: points (index
    points), estimated (bool: False = realized, TR-index derived, from 2003;
    True = forecast — announced dividends + last-year template, zero-filled on
    event-less future weekdays, horizon today+120).

    Deliberately NOT month-file cached (unlike the other twmarket series): the
    estimated leg is recomputed server-side every day and the realized/estimated
    boundary sweeps through the current month, so month files would freeze stale
    forecasts as if they were history. Instead the FULL series (one API call)
    sits in a single-file cache with a 1-hour TTL — realized history rides along
    for free, forecasts are never older than an hour, and cost is capped at 24
    calls/day. Slice locally. Realized leg updates ~17:00 Taipei daily.

    The API's `meta` (estimated_coverage / degraded) rides along in the
    returned frame's `df.attrs['meta']` — pandas attrs survive the parquet
    cache round-trip, so cache hits carry the meta of the fetch that filled
    the cache (same ≤1h freshness as the data itself). Callers whose math
    depends on the estimated leg (e.g. mispricing D(t)) MUST check
    `attrs['meta'].get('degraded')` and refuse to compute on a lower-bound
    estimate; the print below is a courtesy for ad-hoc use, not the guard."""
    path = _CACHE_DIR / 'twmarket_dividend_points.parquet'
    df = _load_fundamental_cache(path, max_age_days=1 / 24)
    if df is None:
        r = _retry_get(f'{BASE}/studio/market/twmarket/dividend_points',
                       headers=headers, timeout=60)
        payload = r.json()
        meta = payload.get('meta') or {}
        if meta.get('degraded'):
            print(f"  [dividend_points] WARNING degraded estimate — synthesis "
                  f"coverage {meta.get('estimated_coverage')}; treat the "
                  f"estimated leg as a lower bound")
        data = payload.get('data', [])
        if not data:
            out = pd.DataFrame(columns=['points', 'estimated'])
            out.attrs['meta'] = meta
            return out
        df = pd.DataFrame(data)
        df['date'] = pd.to_datetime(df['date'])
        df = df.set_index('date').sort_index()
        df.attrs['meta'] = meta
        _save_fundamental_cache(path, df)
    out = df
    if start:
        out = out[out.index >= pd.Timestamp(start)]
    if end:
        out = out[out.index <= pd.Timestamp(end)]
    out.attrs = dict(df.attrs)   # slicing must not drop the meta
    return out


# ── Taiwan market calendar ────────────────────────────────────────────────────

_HOLIDAY_MEMO = {}
_HOLIDAY_MEMO_TTL = 3600
# Row types of the holiday table that close the market. The api's contract is "every row
# is a closure"; manager/wait_for_bar reads this set too, so a new type is decided here once.
TW_CLOSED_TYPES = frozenset({'holiday', 'settlement_only', 'adhoc_closed'})
_TPE = timezone(timedelta(hours=8))


def _taipei_date(value):
    """'YYYY-MM-DD' (zero padding optional: '2026-9-1' is fine), date, datetime or
    Timestamp → the Taipei calendar date. A tz-aware value is converted to Taipei first;
    a naive one is taken as Taipei already. Anything else raises instead of being guessed."""
    if isinstance(value, str):
        try:
            return datetime.strptime(value.strip(), '%Y-%m-%d').date()
        except ValueError:
            raise ValueError(f"date must be 'YYYY-MM-DD' (Taipei), got {value!r}") from None
    if isinstance(value, datetime):   # pd.Timestamp included
        return (value.astimezone(_TPE) if value.tzinfo else value).date()
    if isinstance(value, _date):
        return value
    raise TypeError(f"date must be 'YYYY-MM-DD', a date or a datetime, got {type(value).__name__}")


def fetch_twstock_holidays(headers, year=None, timeout=20, max_retries=2):
    """Taiwan market closures for `year` (default: this Taipei year): TWSE 年度休市表 plus the
    ad-hoc closures Blave has confirmed.

    DataFrame, one row per closed day: date (Timestamp), name, type, note. type is one of
    TW_CLOSED_TYPES: 'holiday' / 'settlement_only' (市場無交易,僅辦理結算交割 — nothing trades
    that day either) from the TWSE annual schedule, whose 「…開始/最後交易日」 marker rows are
    already removed server-side (weekend dates may appear); 'adhoc_closed' (name 臨時停市) = a
    weekday both TWSE and TPEx published no closing quotes for (typhoon days), added by Blave
    **after the fact** — the evening of that day or the next morning. It can never say in
    advance whether tomorrow trades.

    df.attrs: year, source / source_zh (the TWSE schedule's licence attribution — copy one
    verbatim into any report or reply that cites the table), adhoc_source / adhoc_source_zh
    (present when the year has 'adhoc_closed' rows: the attribution for those rows), note,
    stale (True = TWSE was unreachable and this is the last stored copy).

    Returns None — and prints why — when the endpoint is unreachable or TWSE has not
    published that year (published:false). None means "unknown", never "no holidays"."""
    if year is None:
        year = datetime.now(_TPE).year
    year = int(year)
    hit = _HOLIDAY_MEMO.get(year)
    if hit and time.time() - hit[0] < _HOLIDAY_MEMO_TTL:
        return hit[1]
    try:
        # 5xx 預設退避約兩分鐘;休市表只是判斷用,拿不到就回 None,不值得讓報告卡那麼久。
        r = _retry_get(f'{BASE}/studio/market/twmarket/holidays', headers=headers,
                       params={'year': year}, timeout=timeout, max_retries=max_retries)
        payload = r.json()
    except (requests.exceptions.RequestException, ValueError) as e:
        print(f"  [holidays] {year}: holiday table unavailable ({type(e).__name__}) — trading-day status unknown")
        return None
    if not isinstance(payload, dict) or not payload.get('published') or not payload.get('data'):
        reason = payload.get('reason') if isinstance(payload, dict) else None
        what = ("the source no longer serves this year's table" if reason == 'not_available_from_source'
                else "TWSE has not published this year's table")
        print(f"  [holidays] {year}: {what} ({reason or 'published:false'}) "
              f"— trading-day status unknown, not 'no holidays'")
        return None
    df = pd.DataFrame(payload['data'])
    for col in ('name', 'type', 'note'):
        if col not in df.columns:
            df[col] = None
    df['date'] = pd.to_datetime(df['date'])
    df = df[['date', 'name', 'type', 'note']].sort_values('date').reset_index(drop=True)
    df.attrs = {k: payload.get(k) for k in ('year', 'source', 'source_zh', 'note', 'stale')}
    for k in ('adhoc_source', 'adhoc_source_zh'):
        if payload.get(k):
            df.attrs[k] = payload[k]
    if payload.get('stale'):
        print(f"  [holidays] {year}: WARNING TWSE unreachable, this is the last stored copy of the table")
    _HOLIDAY_MEMO[year] = (time.time(), df)
    return df


def is_tw_trading_day(date, headers, timeout=20, max_retries=2):
    """Is `date` a TWSE trading day? 'YYYY-MM-DD', date, datetime or Timestamp; a tz-aware
    value is converted to Taipei first, a naive one is taken as a Taipei date. True / False,
    or None when unknown (holiday table unavailable or that year not published).
    Saturday/Sunday → False without any fetch; a row of any TW_CLOSED_TYPES type → False.
    True only means "not in the table yet": an ad-hoc (typhoon) closure is added the evening
    of the day or the next morning, so True about today or a future day is no promise."""
    d = _taipei_date(date)
    if d.weekday() >= 5:
        return False
    kw = {} if (timeout, max_retries) == (20, 2) else {'timeout': timeout, 'max_retries': max_retries}
    table = fetch_twstock_holidays(headers, d.year, **kw)
    if table is None:
        return None
    closed = table[table['type'].isin(TW_CLOSED_TYPES)]['date'].dt.date
    return d not in set(closed)


# ── Taiwan futures data ───────────────────────────────────────────────────────

_TW_FUTURES_CHUNK_DAYS = {'1d': 3650, '1m': 28, '5m': 28, '15m': 28, '30m': 28, '60m': 28}


def _fetch_twfutures_raw(symbol, schema, start, end, headers):
    _check_data_access(headers)
    s = datetime.strptime(start, '%Y-%m-%d')
    e = datetime.utcnow() if not end else datetime.strptime(end, '%Y-%m-%d')
    chunk_days = _TW_FUTURES_CHUNK_DAYS.get(schema, 28)

    chunks, cursor = [], s
    while cursor < e:
        chunk_end = min(cursor + timedelta(days=chunk_days), e)
        chunks.append((cursor.strftime('%Y-%m-%d'), chunk_end.strftime('%Y-%m-%d')))
        cursor = chunk_end

    def _fetch_one(cs, ce):
        # The 500/5min limit is per machine: a TW-stock strategy on the same box can spend it.
        r = _retry_get(
            f'{BASE}/studio/market/twfutures/ohlcv/{symbol}/{schema}',
            headers=headers,
            params={'start': cs, 'end': ce},
            timeout=60,
        )
        return r.json().get('data', [])

    rows = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(_fetch_one, cs, ce): (cs, ce) for cs, ce in chunks}
        for future in as_completed(futures):
            rows.extend(future.result())

    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df['time'] = pd.to_datetime(df['ts'], utc=True)
    df = df.set_index('time').sort_index()
    df = df[~df.index.duplicated(keep='first')]
    df = df.rename(columns={'open': 'Open', 'high': 'High', 'low': 'Low',
                             'close': 'Close', 'volume': 'Volume'})
    return df[['Open', 'High', 'Low', 'Close', 'Volume']].astype(float)


class _ExportUnavailable(Exception):
    """Bulk-export endpoint not deployed / symbol not served — fall back to chunked JSON."""


_TW_FUTURES_RESAMPLE_RULES = {'5m': '5min', '15m': '15min', '30m': '30min', '60m': '60min'}


def _fetch_twfutures_via_export(symbol, schema, start, end, headers):
    """Fetch intraday OHLCV via the 1m-parquet bulk export endpoint
    (GET /studio/market/twfutures/ohlcv/<symbol>/export/<year>) and resample locally.

    One request per calendar year, zero server-side computation — the server just
    streams its own year parquet. Resample semantics replicate the server's
    (resample(rule).agg(first/max/min/last/sum), dropna on open), so the output is
    interchangeable with _fetch_twfutures_raw's. Processes one year at a time to
    keep peak memory at ~one year of 1m bars (~20MB), not the full span.

    Raises _ExportUnavailable when the endpoint isn't deployed yet (or rejects the
    symbol) so the caller can fall back to the chunked JSON path.
    """
    import io
    s = datetime.strptime(start, '%Y-%m-%d')
    e = datetime.utcnow() if not end else datetime.strptime(end, '%Y-%m-%d')
    rule = _TW_FUTURES_RESAMPLE_RULES.get(schema)  # None for '1m' — no resample

    frames = []
    for year in range(s.year, e.year + 1):
        try:
            # _retry_get backs off on 429/5xx — matters when downloading many
            # year files in a row (100 symbols × 8 years brushes the rate limit)
            r = _retry_get(
                f'{BASE}/studio/market/twfutures/ohlcv/{symbol}/export/{year}',
                headers=headers, timeout=120,
            )
        except requests.HTTPError as exc:
            resp = exc.response
            if resp is not None and resp.status_code == 404:
                try:
                    if resp.json().get('error') == 'no_data':
                        continue  # valid year, just no data (e.g. before backfill start)
                except ValueError:
                    pass
                raise _ExportUnavailable(f'export route missing for {symbol}/{year}')
            raise _ExportUnavailable(f'export {symbol}/{year} -> '
                                     f'{resp.status_code if resp is not None else exc}')

        raw = pd.read_parquet(io.BytesIO(r.content))
        if raw.empty:
            continue
        raw.index = pd.to_datetime(raw['ts'], utc=True)
        data = raw[['open', 'high', 'low', 'close', 'volume']].sort_index()
        data = data[~data.index.duplicated(keep='first')]
        if rule:
            data = data.resample(rule).agg(
                open=('open', 'first'), high=('high', 'max'), low=('low', 'min'),
                close=('close', 'last'), volume=('volume', 'sum'),
            ).dropna(subset=['open'])
        frames.append(data)

    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames).sort_index()
    df = df[(df.index >= pd.Timestamp(start, tz='UTC')) &
            (df.index < pd.Timestamp(e.strftime('%Y-%m-%d'), tz='UTC') + pd.Timedelta(days=1))]
    df = df.rename(columns={'open': 'Open', 'high': 'High', 'low': 'Low',
                             'close': 'Close', 'volume': 'Volume'})
    df.index.name = 'time'
    return df[['Open', 'High', 'Low', 'Close', 'Volume']].astype(float)


def _fetch_twfutures_raw_smart(symbol, schema, start, end, headers):
    """Long intraday spans → try the bulk-export path first (zero server CPU, one
    request per year); short spans, '1d', or export-unavailable → chunked JSON API."""
    if schema != '1d':
        s = datetime.strptime(start, '%Y-%m-%d')
        e = datetime.utcnow() if not end else datetime.strptime(end, '%Y-%m-%d')
        if (e - s).days > 62:
            try:
                return _fetch_twfutures_via_export(symbol, schema, start, end, headers)
            except _ExportUnavailable as exc:
                print(f'  [twfutures] export unavailable ({exc}); falling back to chunked fetch')
    return _fetch_twfutures_raw(symbol, schema, start, end, headers)


# ── TW live quote feed (達錢 / 統一 / 群益 / 永豐) ──────────────────────────────
# A feed's worker writes state/<feed>_bars_TXF_1m.json (lib/touchance_quote, lib/president_quote,
# lib/capital_quote, lib/sinopac_quote) in the cache's own convention (END labels, naive UTC epoch,
# closing-match bars dropped); a live tick extends the Blave series past its last bar from
# it. Blave stays first: the delta fetch runs as always, the feed only adds the minutes
# Blave does not have yet (an overlap is Blave's; a snapshot that starts after Blave's last
# bar cannot be joined → the next feed, then Blave alone). The feeds' bars never enter the
# parquet cache, so a backtest reads the same series as any other machine. The feeds are tried
# in order (_tw_feed_sources: 達錢 on a Windows desktop that connected it, then the bound
# broker); another broker's leftover snapshot is never read.
_STATE_DIR = Path(__file__).parent.parent / 'state'
_PRESIDENT_BARS_MAX_AGE_S = 90
# a paused snapshot whose rows end within this is the session that just closed: its closing
# bin (label 13:45 / 05:00) is complete, and the tick that asks for it comes when the bin is
# due — up to an hour after the last label (the 60m 05:00 bin is due at 06:00)
_PRESIDENT_CLOSE_TAIL_S = 65 * 60
_PRESIDENT_NOT_ENABLED = 'QUOTE_NOT_ENABLED'
_FEED_LOGGED_OUT = 'logged_out'   # = lib/sinopac_quote.LOGGED_OUT
_TW_FEED_SCALE_TOL = 0.05
_TOUCHANCE = 'touchance'
_ON_WINDOWS = os.name == 'nt'   # 達錢 is Windows only (a module flag: tests cannot flip os.name under pathlib)
# 達錢 is usable only while its last bar is this young in a trading minute (Wei 12-03: "90 秒沒更新" is the age
# of the last 1m bar's END label) — the trade page's tr.quote.why.stale says 90 seconds, keep the two equal
_TOUCHANCE_LAG_S = 90
# the overlap check every feed passes (spec touchance-live-tail §7.3): fewer than _LABEL_OVERLAP_MIN whole bars
# both have = not judged; a share of equal closes under _LABEL_MATCH_MIN = the feed's labels (or month) are off
_LABEL_OVERLAP_MIN = 10
_LABEL_MATCH_MIN = 0.60
# the backup message's name for a feed lib/venue_traits does not know (it lists order venues only)
_TW_FEED_NAMES = {_TOUCHANCE: '達錢'}


def _tw_feed_file(broker, root):
    from lib import venue_traits
    return {venue_traits.PRESIDENT: f'president_bars_{root}_1m.json',
            venue_traits.CAPITAL: f'capital_bars_{root}_1m.json',
            venue_traits.SINOPAC: f'sinopac_bars_{root}_1m.json',
            _TOUCHANCE: f'touchance_bars_{root}_1m.json'}.get(broker)


def _tw_feed_broker():
    """The bound TW broker whose quote feed this tick may read, or None: a live tick
    (BLAVE_MODE=live, not a scheduled report) of a machine bound to 統一 / 群益 / 永豐 — the
    daemon passes the bound broker as BLAVE_TW_BROKER (runtime/command_listener.
    _tw_broker_flag); this module never asks lib/venue_wiring itself (it would drag every
    strategy's data import into the money-module closure the scheduled-run guard blocks).
    On the desktop (BLAVE_AGENT_LOCAL=1) any of them; a cloud machine 群益 and 永豐 only — the cloud
    統一 tick stays Blave-only until that is decided on its own."""
    from lib import venue_traits
    if os.environ.get('BLAVE_MODE') != 'live' or os.environ.get('BLAVE_SCHEDULED_RUN') == '1':
        return None
    broker = os.environ.get('BLAVE_TW_BROKER') or None
    if broker is None or _tw_feed_file(broker, 'TXF') is None:
        return None
    if os.environ.get('BLAVE_AGENT_LOCAL') != '1' and broker not in (venue_traits.CAPITAL, venue_traits.SINOPAC):
        return None
    if broker == _TOUCHANCE:
        return None
    return broker


def _tw_feed_touchance():
    """True when this tick may read 達錢's snapshot: a live tick (not a scheduled report) on the Windows
    desktop app whose daemon passed BLAVE_TW_QUOTE=touchance (runtime/command_listener._tw_quote_flag: the user
    connected it on this computer). Never a cloud machine, a Mac or a backtest."""
    return (os.environ.get('BLAVE_MODE') == 'live' and os.environ.get('BLAVE_SCHEDULED_RUN') != '1'
            and os.environ.get('BLAVE_AGENT_LOCAL') == '1' and _ON_WINDOWS
            and os.environ.get('BLAVE_TW_QUOTE') == _TOUCHANCE)


def _tw_feed_sources():
    """The feeds this tick tries, in order: 達錢 (when _tw_feed_touchance), then the bound broker."""
    out = [_TOUCHANCE] if _tw_feed_touchance() else []
    broker = _tw_feed_broker()
    if broker:
        out.append(broker)
    return out


def _read_broker_bars(broker, root, now):
    """(1m DataFrame in the cache convention, None, written_at) or (None, reason, written_at)."""
    try:
        snap = json.loads(_read_text(_STATE_DIR / _tw_feed_file(broker, root), encoding='utf-8'))
    except (OSError, ValueError):
        return None, 'no_file', None
    if not isinstance(snap, dict):
        return None, 'no_file', None
    written_at = float(snap.get('written_at') or 0)
    rows = [r for r in (snap.get('rows') or []) if isinstance(r, list) and len(r) == 6]
    if snap.get('paused') == _FEED_LOGGED_OUT:
        # the worker logged out of its window (lib/sinopac_quote.QuoteFeed.close): no session outside the
        # trading minutes; inside them the next window's login has not written yet — an outage, not a close
        from lib import twf_feed
        if twf_feed.trading(datetime.fromtimestamp(now, _TPE)):
            return None, 'not_ok:QUOTE_LOGGED_OUT', written_at
        return None, 'paused', written_at
    if snap.get('paused'):
        # no session / broker maintenance: nothing to be stale about — except right after the
        # close, when the worker is still re-stamping `paused` (fresh written_at), its last poll
        # was good and the rows end minutes ago: the market cannot add to that session, so the
        # rows are read as live and the pause stamp is the clock that closes the final bin
        # (_resample_broker). Maintenance windows never fall inside a session.
        if not (snap.get('ok') and rows and now - written_at <= _PRESIDENT_BARS_MAX_AGE_S
                and now - float(rows[-1][0]) <= _PRESIDENT_CLOSE_TAIL_S):
            from lib import venue_traits
            if snap.get('ok') or broker not in (venue_traits.CAPITAL, venue_traits.SINOPAC):
                return None, 'paused', written_at
            # 群益 / 永豐 closed with a feed that was not good when the session ended: the app must not
            # say their quotes are in use (`paused` reads as the normal line there). 統一's pause
            # also covers its maintenance windows and keeps its shipped wording.
            return None, f"not_ok:{snap.get('error') or ''}"[:120], written_at
    if not snap.get('ok'):
        err = str(snap.get('error') or '')
        return None, 'not_enabled' if err == _PRESIDENT_NOT_ENABLED else f'not_ok:{err}'[:120], written_at
    if now - written_at > _PRESIDENT_BARS_MAX_AGE_S:
        return None, 'stale', written_at
    if not rows:
        return None, 'empty', written_at
    df = pd.DataFrame(rows, columns=['ts', 'Open', 'High', 'Low', 'Close', 'Volume'])
    df.index = pd.to_datetime(df.pop('ts'), unit='s')
    df.index.name = 'time'
    df = df[~df.index.duplicated(keep='last')].sort_index().astype(float)
    raw = snap.get('raw_last_label')   # 達錢: the newest bar before its volume-0 bars were dropped
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        df.attrs['raw_last_label'] = float(raw)
    return df, None, written_at


_TW_SESSION_FIRST_LABELS = ((0, 46), (7, 1))   # UTC: the 08:46 / 15:01 Taipei END labels that open a session


def _resample_broker(df, rule, clock):
    """The broker's 1m rows → the server's intraday schema (same resample as
    _fetch_twfutures_via_export), whole bins only: a bin is whole once its last
    minute's END label is in the rows, or that minute had passed when the
    snapshot was written (`clock` = its written_at, not the wall clock — a feed
    that fell a minute behind must not pass a short bin off as closed). The first
    bin is dropped unless the rows start on its first label or on a session's
    opening bar (the rolling window's edge lands on any minute)."""
    out = df.resample(rule).agg(Open=('Open', 'first'), High=('High', 'max'), Low=('Low', 'min'),
                                Close=('Close', 'last'), Volume=('Volume', 'sum')).dropna(subset=['Open'])
    if out.empty:
        return out
    step = pd.Timedelta(rule)
    last_minute = out.index + step - pd.Timedelta(minutes=1)
    whole = last_minute.isin(df.index) | ((out.index + step) <= pd.Timestamp(clock, unit='s'))
    first = df.index[0]
    if first != out.index[0] and (first.hour, first.minute) not in _TW_SESSION_FIRST_LABELS:
        whole = whole & (out.index != out.index[0])
    return out[whole]


def _scale_mismatch(hist, bars_1m):
    """True when the broker's price level is off Blave's over the stretch both cover by more
    than _TW_FEED_SCALE_TOL (median close to median close: a divisor error, not noise; works
    whatever bar size `hist` is)."""
    seg = hist.loc[bars_1m.index[0]:, 'Close']
    if seg.empty:
        return False
    return bool(abs(bars_1m['Close'].median() / seg.median() - 1) > _TW_FEED_SCALE_TOL)


def _label_match(hist, bars):
    """Share of the whole bars both have whose closes are equal, or None under _LABEL_OVERLAP_MIN of them (spec
    touchance-live-tail §7.3). Closes only: 統一's volume is ~0.6 % above the cache by design."""
    h = hist[~hist.index.duplicated(keep='last')]
    ov = bars.index.intersection(h.index)
    if len(ov) < _LABEL_OVERLAP_MIN:
        return None
    return float(((bars.loc[ov, 'Close'] - h.loc[ov, 'Close']).abs() < 1e-6).mean())


def _tw_session_open(now):
    """Epoch of the opening of the Taipei session `now` is in (twf_feed.session_open: 08:45 / 15:00, the early hours
    the 15:00 of the day before); `now` itself outside the feed windows."""
    from lib import twf_feed
    op = twf_feed.session_open(datetime.fromtimestamp(now, _TPE))
    return op.timestamp() if op is not None else now


def _tw_feed_lag(bars, now):
    """達錢 only: its last bar's END is over _TOUCHANCE_LAG_S old in a minute a trade can print (twf_feed.trading)
    — a link that answers but no longer brings bars. In the **night** session the age is measured on the snapshot's
    raw_last_label (the newest bar TOUCHANCE answered, its volume-0 no-trade bars included), so a quiet night minute
    is not lag. In the **day** session TXF trades nearly every minute, so only a bar with volume counts: no such bar
    for _TOUCHANCE_LAG_S is lag even while TOUCHANCE keeps sending empty bars (a link cut upstream). Nothing can be
    older than the session's own open."""
    from lib import twf_feed
    t = datetime.fromtimestamp(now, _TPE)
    if not twf_feed.trading(t):
        return False
    op = twf_feed.session_open(t)
    night = op is not None and (op.hour, op.minute) == twf_feed.NIGHT_OPEN
    last = bars.index[-1].timestamp()
    if night:
        last = max(last, bars.attrs.get('raw_last_label') or 0)
    return now - max(last, _tw_session_open(now)) > _TOUCHANCE_LAG_S


def _tw_feed_closed(now, headers):
    """True when Blave's trading calendar says the trading day of the session `now` is in is a closed day
    (a holiday inside the feed windows twf_feed.in_session cannot know). Asked only before a feed would be given
    up for a stale / failed snapshot or lag; one short try (timeout 3 s, no retry); unknown = a trading day.
    The night session's early hours belong to the day before (twf_feed.session_open)."""
    from lib import twf_feed
    t = datetime.fromtimestamp(now, _TPE)
    if not twf_feed.in_session(t):
        return False
    op = twf_feed.session_open(t)
    if op is None:
        return False
    day = op.date()
    try:
        return is_tw_trading_day(day, headers, timeout=3, max_retries=0) is False
    except Exception:  # noqa: BLE001 — an optional lookup never fails the tick
        return False


# A feed's rows must run on from Blave's last bar without a hole: the snapshot keeps KEEP_DAYS of rows across
# a stop (app closed Friday 20:00, opened Monday), and a walk that restarts reaches back less (達錢 WALK_DAYS,
# 統一 a failed page) — joined as is, the strategy computes on a series missing half a night. Counted in
# minutes a trade can print (twf_feed.trading). 30, not 1: 達錢 drops its volume-0 minutes and a quiet night
# leaves single minutes without a print (the collector's own stall rule calls 10 silent TXF minutes a stall;
# 30 leaves room for that and still catches any lost session part). A weekday holiday is not known here and
# reads as a hole: the tick falls back to Blave, as a feed that cannot be joined did before.
_TW_FEED_HOLE_MIN = 30


def _next_feed_window(m):
    """The first minute after `m` (naive UTC Timestamp, outside the feed windows) that opens one
    (twf_feed.SESSIONS starts: 08:40, 14:55, 00:00 Taipei), as naive UTC."""
    from lib import twf_feed
    t = m + pd.Timedelta(hours=8)
    day = t.normalize()
    starts = [day + pd.Timedelta(hours=s.hour, minutes=s.minute) for s, _ in twf_feed.SESSIONS]
    starts += [x + pd.Timedelta(days=1) for x in starts]
    return min(x for x in starts if x > t) - pd.Timedelta(hours=8)


def _feed_hole(bars, since):
    """True when `bars` (the feed's 1m rows, END labels, naive UTC) leave more than _TW_FEED_HOLE_MIN trading
    minutes without a row anywhere between `since` (Blave's last bar) and their newest row. Stretches outside
    the feed windows (nights 05:05–08:40, weekends) are jumped over, not asked minute by minute."""
    from lib import twf_feed
    idx = bars.index[bars.index > since]
    prev = pd.Timestamp(since)
    for t in idx:
        if t - prev > pd.Timedelta(minutes=_TW_FEED_HOLE_MIN):
            n, m = 0, prev + pd.Timedelta(minutes=1)
            while m < t:
                aware = m.tz_localize('UTC').to_pydatetime()
                if not twf_feed.in_session(aware):
                    m = _next_feed_window(m)
                    continue
                if twf_feed.trading(aware):
                    n += 1
                    if n > _TW_FEED_HOLE_MIN:
                        return True
                m += pd.Timedelta(minutes=1)
        prev = t
    return False


def _with_broker_tail(hist, traded, schema, sources, headers=None):
    """`hist` extended from the first usable feed in `sources` (_tw_feed_sources), as the module note above:
    each feed in turn is read (fresh `ok` snapshot), joined (starts by Blave's last bar, no hole after it:
    _feed_hole), checked for its price
    level and its overlap with Blave (_label_match) and, for 達錢, its last bar's age (_tw_feed_lag); the first
    that passes adds the minutes Blave lacks. A paused feed (no session), or one that would be given up for a
    stale / failed snapshot or lag on a day the calendar says is closed, makes the whole tick "closed": no other
    feed is tried, nothing counts as an outage. The outcome goes to state/twfutures_live_source.json."""
    if isinstance(sources, str):
        sources = [sources]
    sources = list(sources)
    now = time.time()
    broker = next((x for x in sources if x != _TOUCHANCE), None)
    tc = _TOUCHANCE in sources
    source, added, out = 'blave', 0, hist
    reasons, match, cal = {}, {}, {}

    def closed():
        if 'v' not in cal:
            cal['v'] = _tw_feed_closed(now, headers)
        return cal['v']

    for src in sources:
        try:
            bars, why, written_at = _read_broker_bars(src, 'TXF', now)
            if bars is None:
                if why == 'paused' or ((why == 'stale' or why.startswith('not_ok:')) and closed()):
                    reasons[src] = 'paused'
                    break
                reasons[src] = why
                continue
            if hist.empty or bars.index[0] > hist.index[-1]:
                reasons[src] = 'no_overlap'
                continue
            if _feed_hole(bars, hist.index[-1]):
                reasons[src] = 'gap'
                continue
            # the price level, every feed (群益's push prices are raw integers divided locally)
            if _scale_mismatch(hist, bars):
                reasons[src] = 'price_mismatch'
                continue
            rule = _TW_FUTURES_RESAMPLE_RULES.get(schema)
            whole = _resample_broker(bars, rule, written_at) if rule else bars
            rate = _label_match(hist, whole)
            if rate is not None:
                match[src] = round(rate, 4)
                if rate < _LABEL_MATCH_MIN:
                    reasons[src] = 'label_mismatch'
                    continue
            if src == _TOUCHANCE and _tw_feed_lag(bars, now):
                if closed():
                    reasons[src] = 'paused'
                    break
                reasons[src] = 'lag'
                continue
            new = whole[~whole.index.isin(hist.index) & (whole.index > hist.index[0])]
            if not new.empty:
                out = pd.concat([hist, new[hist.columns.intersection(new.columns)]]).sort_index()
                added = len(new)
            source = src
            break
        except Exception as e:  # noqa: BLE001 — an optional source never fails the tick
            reasons[src] = f'error:{type(e).__name__}'
    first = sources[0] if sources else broker
    reason = None if source == first else reasons.get(first)
    status = {'source': source, 'reason': reason, 'at': int(now), 'root': 'TXF', 'traded': traded,
              'schema': schema, 'added': added, 'broker': broker,
              'last_bar': out.index[-1].strftime('%Y-%m-%dT%H:%M:%SZ') if not out.empty else None}
    if tc:
        status['tc'] = True
        status['match'] = match
        if source == 'blave' and broker:
            status['broker_reason'] = reasons.get(broker)
    elif match:
        status['match'] = match
    try:
        path = _STATE_DIR / 'twfutures_live_source.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = _tmp_path(path)
        tmp.write_text(json.dumps(status, ensure_ascii=False))
        _winreplace.atomic_replace(tmp, path)
    except OSError:
        pass
    if source == 'blave' and reason != 'paused':
        logging.warning(f'[twfutures] live bars from the Blave cache, not {"/".join(sources)} ({reason})')
    # the outage is the first feed's (its marker, its name in the notice); a reason that never counts there
    # (達錢 not set up: no_file) does not hide the bound broker's own outage
    counted = reason
    if counted in _TW_FEED_UNCOUNTED and counted != 'paused' and source == 'blave' and broker and broker != first:
        counted = reasons.get(broker) or counted
    _tw_feed_episode(first, source, counted, now)
    return out


# One tw_feed_fallback (P2) per outage of a broker's own quote feed. Not counted: `paused` (no
# session), `no_file` / `not_enabled` (never logged in / quote right not opened — setup, shown on
# the 自動下單 line and by the login notices). A session's first minute or two is routinely
# `no_overlap` (Blave has not got the opening bar yet), hence the dwell: the notice goes once the
# fallback has lasted _TW_FEED_NOTICE_AFTER_S across ticks — a 60m strategy's second tick. The
# outage ends on the first tick that reads the broker again; a pause before the notice went
# forgets the start, so last night's two stale minutes do not page at this morning's open.
_TW_FEED_NOTICE_AFTER_S = 300
_TW_FEED_UNCOUNTED = ('paused', 'no_file', 'not_enabled')


def _tw_feed_episode(broker, source, reason, now):
    try:
        path, marker = _STATE_DIR / 'tw_feed_down.json', _STATE_DIR / f'tw_feed_notified_{broker}'
        try:
            book = json.loads(_read_text(path, encoding='utf-8'))
            book = book if isinstance(book, dict) else {}
        except (OSError, ValueError):
            book = {}
        since = book.get(broker)

        def save():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = _tmp_path(path)
            tmp.write_text(json.dumps(book))
            _winreplace.atomic_replace(tmp, path)

        # the outage ends on the first tick that reads any feed again (達錢 down but the broker read: no notice)
        if source != 'blave' or reason is None or (reason == 'paused' and not marker.exists()):
            if since is not None:
                book.pop(broker, None)
                save()
            if source != 'blave':
                marker.unlink(missing_ok=True)
            return
        if reason in _TW_FEED_UNCOUNTED:
            return
        if not isinstance(since, (int, float)) or isinstance(since, bool):
            book[broker] = now
            save()
            return
        if now - since < _TW_FEED_NOTICE_AFTER_S:
            return
        try:   # several strategies tick in the same minute: the one that creates the marker sends
            os.close(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            return
        from lib.events import emit
        if emit("tw_feed_fallback", venue=broker, reason=str(reason)[:32]):
            return   # a row on the page, no message (Wei 12-27); without the row this is the only word of it
        from lib import venue_traits
        from lib.notify import send_text
        venue_of = getattr(venue_traits, 'venue_of', None) or (lambda v: v)   # an older venue_traits: one account
        # 永豐 by its short name, as api, the app and the web say it (its label is 永豐期貨)
        name = _TW_FEED_NAMES.get(broker) or {venue_traits.SINOPAC: '永豐'}.get(broker) \
            or venue_traits.get(venue_of(broker), 'label') or '券商'
        send_text(f'⚠️ {name}的台指期即時行情斷了，訊號改用 Blave 的資料，會有延遲。行情回來會自動切回。')
    except Exception as e:  # noqa: BLE001 — a notice never fails the tick
        logging.warning(f'[twfutures] feed-outage notice skipped ({e})')


# The END of the newest intraday TXF bar this process fetched (epoch; a resampled bin's label + its step):
# manager/wait_for_bar asks it whether an expected bar that spans a session break is really whole
# (_tw_data_behind) — internal: strategies do not call these. A 4h bar labelled 12:00 is "in" from its first minute, also when Blave's minutes
# stop at 13:45 and the 15:00–16:00 night hour never came.
# daily_lag: how long after a trading date its daily bar is due (a timedelta from Taipei midnight) when the
# TAIFEX daily bars this process fetched were the key-free ones; None = the Blave series.
_tw_bars = {'end': None, 'daily_lag': None}
# Did a fetch take its newest TXF daily bar from the key-free series? lib/runner clears it before a run's fetch
# and writes it into stats.json (daily_lag cannot say: the free 股票期貨 rows set it too).
_txf_daily_free = False


def _tw_bars_reset():
    _tw_bars['end'] = _tw_bars['daily_lag'] = None


def _tw_bars_end_at():
    return _tw_bars['end']


def _tw_daily_lag():
    return _tw_bars['daily_lag']


def fetch_twfutures_ohlcv(symbol, schema, start, end, headers):
    """台灣期貨 OHLCV. Returns DataFrame with Open/High/Low/Close/Volume/Amount columns.

    symbol: 'TXF' ('MXF'/'TMF' accepted as aliases — see below)
    schema: '1d' | '1m' | '5m' | '15m' | '30m' | '60m'
    Volume is in contracts (口數).

    A Shioaji-style 'R1' suffix (TXFR1, MXFR1, CDFR1…) is accepted and mapped to
    the endpoint's own name (TXF…): the underlying series is the continuous
    near-month, only the naming differs. 'R2' (next-month continuous) is NOT this
    data and is deliberately not mapped — it still 400s server-side.

    'MXF' / 'TMF' are EXECUTION-INSTRUMENT aliases for the TXF series: a
    strategy's SYMBOL declares the contract it actually trades (大台/小台/微台),
    but signals and backtests always run on TXF data — arbitrage pins all three
    to the same price, TXF minute history is the deepest, and the server has no
    TMF minute data at all. Both map to 'TXF' here (shared cache dir), so
    SYMBOL='TMF' fetches TXF bars while the order layer trades TM0000.

    For 1d: index is Asia/Taipei tz so df.index[-1].date() returns the correct trading date.

    TXF '1d' on the desktop (BLAVE_AGENT_LOCAL=1) reaches back to 1998: with no Blave data
    access this turn the whole frame comes from TAIFEX (fetch_txf_daily_public, attrs['source']
    = 'TAIFEX'); with access the Blave series is unchanged and a `start` before its first bar
    (2011-01-03) gets the TAIFEX bars in front of it (attrs['source'] = 'TAIFEX/Blave'). A
    cloud machine, and every intraday schema, is the Blave series alone as before.

    Intraday on a live tick of a 統一 / 群益 / 永豐-bound machine, or a Windows desktop that connected 達錢: the
    Blave series (cache + delta, as always) is extended past its last bar from the first usable 1m feed —
    達錢 first, then the bound broker (state/<feed>_bars_TXF_1m.json, lib/touchance_quote / president_quote /
    capital_quote / sinopac_quote); every feed must pass the overlap check against Blave — see _with_broker_tail; the outcome
    goes to state/twfutures_live_source.json. Backtests never read it.
    """
    symbol = symbol.upper()
    if symbol.endswith('R1') and len(symbol) > 2:
        symbol = symbol[:-2]
    traded = symbol
    if symbol in ('MXF', 'TMF'):
        symbol = 'TXF'
    txf_daily_desktop = symbol == 'TXF' and schema == '1d' and tw_market_public_allowed()
    if txf_daily_desktop and _no_data_access(headers):
        return fetch_txf_daily_public(start, end, traded)
    # Past months are never re-fetched, so a server-side rebuild needs a fresh namespace:
    # twfutures2 (2026-10-03, stock futures re-stamped), twfutures3 (2026-10, every series —
    # settlement day is the expiring month all day, the next month from the 15:00 session).
    # The TAIFEX head below covers everything before the Blave series: asking Blave for those
    # months would only leave empty markers that are re-asked every day.
    blave_start = max(start, _TXF_BLAVE_START[:8] + '01') if txf_daily_desktop else start
    df = _extend_cache_monthly(
        f'twfutures3_{schema}', {'symbol': symbol},
        lambda s, e: _fetch_twfutures_raw_smart(symbol, schema, s, e, headers),
        blave_start, end,
        empty_marker_ttl_hours=24,   # history is backfilled progressively server-side
    )
    feeds = _tw_feed_sources() if symbol == 'TXF' and schema != '1d' else []
    if feeds:
        df = _with_broker_tail(df, traded, schema, feeds, headers)
    df = _sanity_check_ohlc(df, f'{symbol} {schema} twfutures')
    if symbol == 'TXF' and schema != '1d' and not df.empty:
        last = pd.Timestamp(df.index[-1])
        last = last.tz_convert('UTC').tz_localize(None) if last.tzinfo is not None else last
        step = pd.Timedelta(_TW_FUTURES_RESAMPLE_RULES[schema]) if schema in _TW_FUTURES_RESAMPLE_RULES else pd.Timedelta(0)
        bar_end = (last + step - pd.Timestamp(0)).total_seconds()   # 1m labels are END labels already
        _tw_bars['end'] = max(_tw_bars['end'] or bar_end, bar_end)
    if schema == '1d' and not df.empty:
        # Cache stores naive UTC (midnight TWN = prev-day 16:00 UTC). Convert to Asia/Taipei
        # so the index date matches the actual trading date.
        df = df.copy()
        df.index = pd.to_datetime(df.index, utc=True).tz_convert('Asia/Taipei')
    if txf_daily_desktop and start < _TXF_BLAVE_START:
        df = _txf_daily_with_taifex_head(df, traded, start, end)
    return df


def fetch_twfutures_ohlcv_batch(symbols, schema, start, end, headers, max_workers=8):
    """Batch fetch_twfutures_ohlcv across many symbols, concurrently.

    Same per-symbol semantics (monthly cache, export-first for long intraday
    spans, chunked fallback) — this just runs the symbols through a thread pool
    so the per-request fixed overhead (auth round-trips) is amortised instead
    of paid serially. Safe to parallelise: each symbol has its own cache dir.

    Returns dict {symbol: DataFrame} for symbols that succeeded; failures are
    dropped with a printed warning (mirrors fetch_stock_futures_batch_daily).
    """
    results = {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(fetch_twfutures_ohlcv, sym, schema, start, end, headers): sym
            for sym in symbols
        }
        for future in as_completed(futures):
            sym = futures[future]
            try:
                results[sym] = future.result()
            except Exception as e:
                print(f"  [twfutures batch] skip {sym}: {e}")
    return results


# 達錢 TOUCHANCE chips (Windows desktop that connected 達錢; written by lib/touchance_quote's worker, one file per
# UTC day). Column order = lib/touchance_quote.CHIP_COLUMNS (tests/check_touchance_chips.py pins the two equal).
_TOUCHANCE_CHIP_COLUMNS = ('up_volume', 'down_volume', 'unch_volume', 'up_tick', 'down_tick',
                           'total_bid_count', 'total_bid_volume', 'total_ask_count', 'total_ask_volume', 'session')
_TOUCHANCE_BOOK = ('total_bid_count', 'total_bid_volume', 'total_ask_count', 'total_ask_volume')


_TOUCHANCE_CHIP_DEFAULT_DAYS = 365
_TOUCHANCE_WARNED = set()


def _touchance_coverage(prog, names, today):
    """(covered_from, covered_to, gaps) of the up / down history: the progress file's oldest..newest, then every
    weekday in it with no day file that the backfill did not confirm empty, the days it gave up on, and the
    weekdays between `newest` and yesterday it has not reached yet."""
    oldest = prog.get('oldest') if isinstance(prog.get('oldest'), str) else None
    newest = prog.get('newest') if isinstance(prog.get('newest'), str) else None
    if not oldest or not newest:
        return oldest, newest, []
    have = {n[:10] for n in names}
    empty = set(prog.get('empty_weekdays') or [])
    gaps = set(x for x in (prog.get('failed') or []) if isinstance(x, str))
    d = datetime.strptime(oldest, '%Y-%m-%d').date()
    end = max(datetime.strptime(newest, '%Y-%m-%d').date(), today - timedelta(days=1))
    while d <= end:
        k = d.strftime('%Y-%m-%d')
        if d.weekday() < 5 and k not in have and k not in empty:
            gaps.add(k)
        d += timedelta(days=1)
    return oldest, newest, sorted(gaps)


def fetch_twfutures_touchance_chips(start=None, end=None):
    """達錢 TOUCHANCE 籌碼 for the TXF series, per minute (END label, naive UTC index `time` — the same index as
    fetch_twfutures_ohlcv('TXF', '1m', ...), join on it). Local files only, no request, no headers.

    start / end: 'YYYY-MM-DD' (UTC days, inclusive). **start=None reads only the last 365 days**; pass
    start='2016-10-01' for the whole history (read file by file into float32 columns: ~2,600 days is a few hundred MB).
    Columns:
      up_volume, down_volume, unch_volume, up_tick, down_tick — TOUCHANCE's own split of each 1-minute bar
        (Up + Down + Unch = the bar's volume). Its definition is TOUCHANCE's; it has NOT been compared with Blave's
        own aggressor split (fetch_twfutures_bid_ask_vol), so never treat the two as the same series. Minutes with
        no trade have no row (like the bars). History goes back to TOUCHANCE's first day (2016-10): it is backfilled
        in the background after the first connect, so it may still be partial — see attrs.
      total_bid_count, total_bid_volume, total_ask_count, total_ask_volume — the resting order counts / contracts
        TOUCHANCE pushes live, the minute's last value. **No history**: only minutes since this computer connected
        TOUCHANCE; NaN before that and whenever a push was not received.
      session — 'YYYYMMDDD' / 'YYYYMMDDN' (the session's opening Taipei day + day / night).
      total_*_delta — the per-minute change of each book total within its session: the first minute of a session
        (and a total that went down) is the total itself, never a jump from the previous session.
    A field TOUCHANCE did not send is NaN. No files (not a Windows desktop, 達錢 not connected yet) → an empty frame
    with these columns.

    attrs: source 'TOUCHANCE'; covered_from / covered_to = the UTC days the up / down history covers so far (None
    before the backfill starts); gaps = weekdays inside that span (or up to yesterday) with no data yet; history_complete
    = True only once it reached TOUCHANCE's first day with no gap. A backtest starting before covered_from, or over a
    gap, has no up / down data there — say so, never fill it (a one-time warning is logged too)."""
    base = _STATE_DIR / 'touchance_chips_TXF'
    cols = list(_TOUCHANCE_CHIP_COLUMNS) + [c + '_delta' for c in _TOUCHANCE_BOOK]
    try:   # lib/touchance_quote.Backfill's progress
        prog = json.loads(_read_text(base / '_backfill.json', encoding='utf-8'))
        prog = prog if isinstance(prog, dict) else {}
    except (OSError, ValueError):
        prog = {}
    try:
        names = sorted(n for n in os.listdir(base) if re.fullmatch(r'\d{4}-\d{2}-\d{2}\.json', n))
    except OSError:
        names = []
    today = datetime.now(timezone.utc).date()
    cov_from, cov_to, gaps = _touchance_coverage(prog, names, today)
    meta = {'source': 'TOUCHANCE', 'covered_from': cov_from, 'covered_to': cov_to, 'gaps': gaps,
            'history_complete': prog.get('done') is True and bool(cov_from) and not gaps}
    lo = datetime.strptime(start, '%Y-%m-%d').date() if start else today - timedelta(days=_TOUCHANCE_CHIP_DEFAULT_DAYS)
    hi = datetime.strptime(end, '%Y-%m-%d').date() if end else None
    if names and (not cov_from or lo < datetime.strptime(cov_from, '%Y-%m-%d').date() or gaps) \
            and (lo, cov_from) not in _TOUCHANCE_WARNED:
        _TOUCHANCE_WARNED.add((lo, cov_from))
        logging.warning(f'[touchance chips] up/down history covers {cov_from}..{cov_to} with {len(gaps)} gap day(s); '
                        f'the asked span starts {lo} — no data there, do not fill it')
    num = [c for c in _TOUCHANCE_CHIP_COLUMNS if c != 'session']
    parts = []
    for n in names:
        day = datetime.strptime(n[:10], '%Y-%m-%d').date()
        if day < lo or (hi and day > hi):
            continue
        try:
            doc = json.loads(_read_text(base / n, encoding='utf-8'))
        except (OSError, ValueError):
            continue
        rows = [r for r in ((doc.get('rows') or []) if isinstance(doc, dict) else [])
                if isinstance(r, list) and len(r) == 11 and isinstance(r[0], (int, float))]
        if not rows:
            continue
        arr = np.array([[np.nan if v is None or isinstance(v, (str, bool)) else v for v in r[1:10]] for r in rows],
                       dtype=np.float32)
        part = pd.DataFrame(arr, columns=num, index=pd.to_datetime([int(r[0]) for r in rows], unit='s'))
        part['session'] = [r[10] if isinstance(r[10], str) else None for r in rows]
        parts.append(part)
        del doc, rows, arr
    if not parts:
        out = pd.DataFrame(columns=cols, index=pd.DatetimeIndex([], name='time'))
        out.attrs.update(meta)
        return out
    df = pd.concat(parts, copy=False)
    del parts
    df.index.name = 'time'
    df = df[~df.index.duplicated(keep='last')].sort_index()
    df['session'] = df['session'].astype('category')
    for c in _TOUCHANCE_BOOK:
        # the previous known total in the same session (a minute with no push in between is skipped over)
        prev = df.groupby('session', observed=True, dropna=False)[c].transform(lambda x: x.ffill().shift())
        d = df[c] - prev
        df[c + '_delta'] = d.where(prev.notna() & (d >= 0), df[c]).astype(np.float32)
    out = df[cols]
    out.attrs.update(meta)
    return out


_TW_BAV_START = '2018-02-22'   # first row the server has (blave-quant-skill: "Data from 2018-02-22 (TXF)")


def _fetch_twfutures_bid_ask_vol_raw(start, end, headers):
    """Raw bid/ask vol for [start, end], one request per ≤31 days (the endpoint's cap), so a
    calendar month is one request. The endpoint reads through end + 1 day by itself.

    Two tries per request (≈2 min at worst: 60 s × 2 + 2 s), not _retry_get's six (≈7 min): a
    live tick must not sit that long, and a cold backfill resumes from the months already
    cached. Nothing is asked before _TW_BAV_START — a range with no data at all is a 503 that
    makes the server query its upstream again on every try."""
    _check_data_access(headers)
    s = datetime.strptime(max(start, _TW_BAV_START), '%Y-%m-%d')
    e = datetime.utcnow() if not end else datetime.strptime(end, '%Y-%m-%d')

    rows, cursor = [], s
    while cursor < e:
        chunk_end = min(cursor + timedelta(days=31), e)
        r = _retry_get(
            f'{BASE}/studio/market/twfutures/bid_ask_vol/TXF',
            max_retries=2,
            headers=headers,
            params={'start': cursor.strftime('%Y-%m-%d'), 'end': chunk_end.strftime('%Y-%m-%d')},
            timeout=60,
        )
        rows.extend(r.json().get('data', []))
        cursor = chunk_end

    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df['time'] = pd.to_datetime(df['ts'], utc=True)
    df = df.set_index('time').sort_index()
    df = df[~df.index.duplicated(keep='first')]
    return df[['bid_vol', 'ask_vol', 'total_vol']].astype(int)


def fetch_twfutures_pcr(start, end, headers):
    """台指選擇權買賣權未平倉量比率（日）. Returns DataFrame with 'pcr' column.

    Source: TAIFEX (台灣期貨交易所). (History range: see the blave-quant skill / Notion API doc.)
    index: date (daily, trading days only)
    pcr: 買賣權未平倉量比率%
    """
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twfutures/option/pcr',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame(columns=['pcr'])
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    return df.set_index('date').sort_index()[['pcr']].astype(float)


_TWFUT_INST_INVESTORS = (('foreign', '外資'), ('investment_trust', '投信'), ('dealer', '自營商'))
_TWFUT_INST_COLUMNS = [f'{k}_{m}' for k, _ in _TWFUT_INST_INVESTORS
                       for m in ('net_oi', 'long_oi', 'short_oi', 'net_deal')]
# 用戶會拿執行商品名(TXF/MXF)來問法人籌碼,但 TAIFEX 的法人統計按商品代號分:
# TX=台指期、MTX=小台。微台的代號就是 TMF,有自己的一套法人統計(與 MTX 數字不同),直通。
_TWFUT_INST_ALIASES = {'TXF': 'TX', 'MXF': 'MTX'}


def _fetch_twfutures_institutional_raw(futures_id, start, end, headers):
    """Raw fetch → one row per date, 12 float columns (see _TWFUT_INST_COLUMNS).
    The endpoint returns 3 rows per day (外資/投信/自營商); pivoted here so the
    cache layer sees a plain date-indexed frame like the twmarket_* series."""
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    r = _retry_get(f'{BASE}/studio/market/twfutures/institutional/{futures_id}',
                   headers=headers, params={'start': start, 'end': end_str}, timeout=60)
    data = r.json().get('data', [])
    if not data:
        return pd.DataFrame(columns=_TWFUT_INST_COLUMNS)
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    out = {}
    for key, label in _TWFUT_INST_INVESTORS:
        sub = df[df['institutional_investors'] == label].set_index('date').sort_index()
        sub = sub[~sub.index.duplicated(keep='last')]
        long_oi = sub['long_open_interest_balance_volume'].astype(float)
        short_oi = sub['short_open_interest_balance_volume'].astype(float)
        out[f'{key}_net_oi'] = long_oi - short_oi
        out[f'{key}_long_oi'] = long_oi
        out[f'{key}_short_oi'] = short_oi
        out[f'{key}_net_deal'] = (sub['long_deal_volume'].astype(float)
                                  - sub['short_deal_volume'].astype(float))
    return pd.DataFrame(out).sort_index()


def fetch_twfutures_institutional(futures_id, start, end, headers):
    """期貨三大法人未平倉與交易口數(日). Returns a date-indexed DataFrame with
    12 float columns, 口數:
      {foreign|investment_trust|dealer}_net_oi   未平倉淨口數(多 − 空)——「外資期貨淨多單」就是 foreign_net_oi
      {…}_long_oi / {…}_short_oi                  未平倉多方 / 空方口數
      {…}_net_deal                                當日交易淨口數(買 − 賣)

    futures_id: 'TX'(台指期)、'MTX'(小台)、'TMF'(微台,有自己的統計);'TE'/'TF' 端點接受但
    未實測。執行商品名 'TXF'→'TX'、'MXF'→'MTX' 自動對應。
    個股期貨沒有法人統計(伺服器回 404)。資料來源 TAIFEX,盤後約 15:00 後才有當日。
    Cached like the twmarket_* daily series (one parquet per id, delta-updated).
    Raw 3-rows-per-day layout: see references/twfutures.md.
    """
    futures_id = _TWFUT_INST_ALIASES.get(futures_id.upper(), futures_id.upper())
    return _extend_cache_monthly(
        'twfutures_institutional', {'id': futures_id},
        lambda s, e: _fetch_twfutures_institutional_raw(futures_id, s, e, headers),
        start, end,
    )


_TWFUT_CARRY_IDENTITY = {'foreign': 'foreign', 'investment_trust': 'investment_trust',
                         'dealer': 'dealer', '外資': 'foreign', '投信': 'investment_trust',
                         '自營商': 'dealer'}
_TWFUT_CARRY_NUMERIC = ['net_open_interest', 'net_open_interest_change', 'cost', 'mark_price',
                        'txf_close', 'unrealized_pnl', 'realized_pnl', 'total_pnl']


def fetch_twfutures_carrying_cost(identity, start, end, headers, scope='all'):
    """三大法人台指期持倉成本 (GET /studio/market/twfutures/carrying_cost/<identity>) — Blave's
    estimate of one institution's average cost on its TAIEX-futures position. → DataFrame
    indexed by trading date (naive Taipei date):
      net_open_interest         net OI (long − short) in TX-equivalent contracts
                                (scope 'all': TX + MTX/4 + TMF/20; 'tx': 大台 only)
      net_open_interest_change  vs the previous trading day
      cost                      weighted-average cost (index points); NaN when flat
      mark_price                TAIFEX's own valuation of the position (settlement-price based)
      txf_close                 TX near-month day-session close
      unrealized_pnl / realized_pnl / total_pnl   TWD (元). realized_pnl is cumulative since
                                cycle_start and resets to 0 every settlement day
      cycle_start               the settlement day that opened the current cycle (Timestamp)
    identity: 'foreign' / 'investment_trust' / 'dealer' (外資 / 投信 / 自營商 accepted).
    start None = full history (from 2023-10-18 — TAIFEX keeps ~3 years); end None = latest.
    A trading day's row arrives the next morning (Blave jobs 06:55 / 07:40 Taipei) — attach to intraday bars
    with join_tw_flow(..., 'carrying_cost', id=identity) or align_feed(...,
    'twfutures_carrying_cost', ...). attrs['stale'] = True: the newest
    trading day's row is not in yet (normal from that afternoon to the next morning). Method and limits:
    references/twfutures.md › 法人持倉成本. No local cache: the whole history is one request."""
    ident = _TWFUT_CARRY_IDENTITY.get(str(identity).strip().lower(),
                                      _TWFUT_CARRY_IDENTITY.get(str(identity).strip()))
    if ident is None:
        raise ValueError("fetch_twfutures_carrying_cost: identity must be 'foreign', "
                         "'investment_trust' or 'dealer'")
    if scope not in ('all', 'tx'):
        raise ValueError("fetch_twfutures_carrying_cost: scope must be 'all' or 'tx'")
    params = {'scope': scope}
    if start:
        params['start'] = start
    if end:
        params['end'] = end
    r = _retry_get(f'{BASE}/studio/market/twfutures/carrying_cost/{ident}',
                   headers=headers, params=params, timeout=60)
    body = r.json()
    df = pd.DataFrame(body.get('data', []))
    if df.empty:
        df = pd.DataFrame(columns=_TWFUT_CARRY_NUMERIC + ['cycle_start'])
    else:
        df['date'] = pd.to_datetime(df['date'])
        df = df.set_index('date').sort_index()
        df[_TWFUT_CARRY_NUMERIC] = df[_TWFUT_CARRY_NUMERIC].apply(pd.to_numeric, errors='coerce').astype(float)
        df['cycle_start'] = pd.to_datetime(df['cycle_start'])
        df = df[_TWFUT_CARRY_NUMERIC + ['cycle_start']]
    df.attrs.update({'identity': ident, 'scope': scope, 'stale': bool(body.get('stale'))})
    if body.get('stale'):
        print("  ⚠️  twfutures_carrying_cost: the newest trading day's row is not in yet "
              "(it normally arrives the next morning)")
    return df


def fetch_twfutures_daily(futures_id, start, end, headers, aggregate=False):
    """期貨日行情 per contract month (GET /studio/market/twfutures/daily/<futures_id>). →
    DataFrame indexed by naive trading date.

    aggregate=False (default): every row as the exchange publishes it — several per day, one
    per contract month × trading_session ('position' = regular session, 'after_market' =
    the evening session dated to the business day it settles into) plus calendar-spread
    rows (contract_date with '/', e.g. '202505/202506'). Columns futures_id, contract_date,
    open, max, min, close, spread, spread_per, volume, settlement_price, open_interest,
    trading_session.
    aggregate=True: one row per date — the nearest monthly contract still trading that day
    (the one expiring that day is skipped) for contract_date / open / high / low / close /
    settlement_price, volume and open_interest summed over all months (regular session,
    spreads out), is_settlement_day. A 0 price (no trade that day) comes back as NaN.

    futures_id: 'TX' 台指期, 'MTX' 小台, 'TMF' 微台, 'TE' / 'TF', or a stock-futures id
    ('CDF'); 'TXF' → 'TX' and 'MXF' → 'MTX' map automatically. start / end None = the whole
    history (TX from 1998) / up to today — pass a start: the raw full history is a large
    answer. One request, no local cache. For bars to trade or backtest use
    fetch_twfutures_ohlcv (the continuous near-month series with the roll rule); this one is
    for open interest, settlement prices and per-month detail. Published after the close: in a strategy use a day's rows from the next trading day on (no FEED_TIMING, align_feed does not take it)."""
    futures_id = _TWFUT_INST_ALIASES.get(futures_id.upper(), futures_id.upper())
    params = {k: v for k, v in (('start', start), ('end', end)) if v}
    if aggregate:
        params['aggregate'] = '1'
    return _tw_dated_rows(f'studio/market/twfutures/daily/{futures_id}', headers, params,
                          _TWFUT_DAILY_AGG_COLUMNS if aggregate else _TWFUT_DAILY_COLUMNS)


def fetch_twfutures_large_traders(futures_id, start, end, headers):
    """期貨大額交易人未沖銷部位 (large-trader open interest). → DataFrame indexed by naive
    trading date, three rows per day by contract_type: 'week' (the weekly contract), the
    near month ('202505'-style) and 'all'. Columns futures_id, name, contract_type,
    {buy|sell}_{top5|top10}_trader_open_interest(_per) (contracts / percent of market OI),
    the same for _specific_ (特定法人), market_open_interest. futures_id 'TX' / 'MTX' ('TXF' /
    'MXF' map); stock futures have no large-trader data (404). start / end None = the whole
    history / up to today. One request, no local cache. Published after the close: in a strategy use a day's rows from the next trading day on (no FEED_TIMING, align_feed does not take it)."""
    futures_id = _TWFUT_INST_ALIASES.get(futures_id.upper(), futures_id.upper())
    params = {k: v for k, v in (('start', start), ('end', end)) if v}
    return _tw_dated_rows(f'studio/market/twfutures/large_traders/{futures_id}', headers, params,
                          ['futures_id'] + _TW_LARGE_TRADER_COLUMNS)


def fetch_twoption_large_traders(option_id, start, end, headers):
    """選擇權大額交易人未沖銷部位. → DataFrame indexed by naive trading date, six rows per day:
    put_call ('call' / 'put') × contract_type ('week' / near month / 'all'). Columns
    option_id, name, put_call, contract_type, {buy|sell}_{top5|top10}_trader_open_interest
    (_per), the same for _specific_, market_open_interest. option_id 'TXO' (台指選擇權).
    start / end None = the whole history / up to today. One request, no local cache.
    The official put/call ratio is fetch_twfutures_pcr — do not rebuild it from this.
    Published after the close: in a strategy use a day's rows from the next trading day on (no FEED_TIMING, align_feed does not take it)."""
    params = {k: v for k, v in (('start', start), ('end', end)) if v}
    return _tw_dated_rows(f'studio/market/twfutures/option/large_traders/{option_id.upper()}',
                          headers, params, ['option_id', 'put_call'] + _TW_LARGE_TRADER_COLUMNS)


def fetch_twoption_institutional(option_id, start, end, headers):
    """選擇權三大法人 (option positions of the three institutional investor groups). →
    DataFrame indexed by naive trading date, six rows per day: call_put ('買權' / '賣權') ×
    institutional_investors ('外資' / '投信' / '自營商'). Columns option_id, call_put,
    institutional_investors, long_ / short_deal_volume / _amount (that day's trades),
    long_ / short_open_interest_balance_volume / _amount (open interest).
    option_id 'TXO'. start / end None = from 2018-06 / up to today. One request, no local
    cache. Published after the close: in a strategy use a day's rows from the next trading day on (no FEED_TIMING, align_feed does not take it)."""
    params = {k: v for k, v in (('start', start), ('end', end)) if v}
    return _tw_dated_rows(f'studio/market/twfutures/option/institutional/{option_id.upper()}',
                          headers, params, _TWOPT_INST_COLUMNS)


def fetch_twfutures_retail_long_short_ratio(futures_id, headers, date=None):
    """散戶多空比 (retail long/short open-interest ratio) of one index future for ONE trading
    day. → dict: date, futures_id, market_open_interest, institutional_long_open_interest,
    institutional_short_open_interest, retail_long_open_interest, retail_short_open_interest,
    retail_long_short_ratio (percent). retail long = market OI − the three institutions'
    long OI, retail short likewise; ratio = (retail long − retail short) / market OI × 100,
    positive = retail net long. date 'YYYY-MM-DD' or None = the latest settled day; a date
    with no data is a 404. futures_id 'TX' 大台 / 'MTX' 小台 / 'TMF' 微台 ('TXF' / 'MXF' map);
    TMF has data from 2024-07-29 (its listing day). The three are different contracts with different
    retail shares (2026-11-06: TMF +47.14 %, MTX +17.37 %, TX +5.92 %) — never compare one
    with another or pick one silently. When the user says 散戶多空比 without a contract, the
    one Blave Studio's page shows is TMF; name the contract with the number. For a series
    use fetch_twfutures_retail_long_short_ratio_history (one call), never one call per day."""
    futures_id = _TWFUT_INST_ALIASES.get(futures_id.upper(), futures_id.upper())
    r = _retry_get(f'{BASE}/studio/market/twfutures/retail_long_short_ratio/{futures_id}',
                   headers=headers, params={'date': date} if date else {}, timeout=60)
    return r.json()


_TWFUT_RETAIL_LSR_COLUMNS = ['futures_id', 'market_open_interest',
                             'institutional_long_open_interest', 'institutional_short_open_interest',
                             'retail_long_open_interest', 'retail_short_open_interest',
                             'retail_long_short_ratio']


def fetch_twfutures_retail_long_short_ratio_history(futures_id, start, end, headers):
    """散戶多空比 series of one index future. → DataFrame indexed by naive trading date, oldest
    first, one row per day: futures_id, market_open_interest, institutional_long_open_interest,
    institutional_short_open_interest, retail_long_open_interest, retail_short_open_interest
    (contracts), retail_long_short_ratio (percent, unrounded; > 0 = retail net long). Same
    formula as fetch_twfutures_retail_long_short_ratio. futures_id 'TX' / 'MTX' / 'TMF' ('TXF' /
    'MXF' map). start / end 'YYYY-MM-DD'; start None = the whole history (TX / MTX from
    2018-06-05, TMF from 2024-07-29, its listing day), end None = up to today. A range with no
    settled day is an empty frame, not an error; an id with no data at all is a 404. TX, MTX
    and TMF are different contracts with different retail shares (2026-11-06: TMF +47.14 %,
    MTX +17.37 %, TX +5.92 %) — never compare one with another; name the contract with the
    number. One request, no local cache. Published after the close: in a strategy use a day's
    value from the next trading day on (no FEED_TIMING, align_feed does not take it)."""
    futures_id = _TWFUT_INST_ALIASES.get(futures_id.upper(), futures_id.upper())
    params = {k: v for k, v in (('start', start), ('end', end)) if v}
    return _tw_dated_rows(f'studio/market/twfutures/retail_long_short_ratio/{futures_id}/history',
                          headers, params, _TWFUT_RETAIL_LSR_COLUMNS)


def fetch_stock_futures_list(headers):
    """Every listed stock future (股票期貨) on TAIFEX now. → DataFrame indexed by futures_id
    ('CDF'): code, stock_id (the underlying), stock_name, stock_full_name, unit (shares per
    contract: 2,000 standard, 100 mini — one stock can have both, e.g. 2330 has CDF and QFF,
    and their contract counts are not comparable), minute_line_enabled (True = intraday bars
    exist, the same set as fetch_stock_futures_ohlcv_symbols). The count changes as TAIFEX
    lists and delists — never hard-code it. No local cache."""
    r = _retry_get(f'{BASE}/studio/market/twfutures/stock_futures/list', headers=headers,
                   timeout=60)
    df = pd.DataFrame(r.json().get('data') or [])
    return df.set_index('futures_id') if 'futures_id' in df.columns else df


def fetch_stock_futures_liquidity_ranking(headers):
    """Stock futures ranked by liquidity. → DataFrame indexed by futures_id, best first: rank,
    avg_volume and avg_open_interest (contracts, mean of the last 20 trading days; regular
    session only — evening session and calendar spreads out, weekly contracts in), the
    fetch_stock_futures_list columns (unit, stock_id, …) and minute_line_enabled. Compare
    volumes only within one `unit` — a mini contract is 1/20 of a standard one. A contract
    with no daily data is absent. The api rebuilds the ranking after the close and caches it
    an hour; no local cache."""
    r = _retry_get(f'{BASE}/studio/market/twfutures/stock_futures/liquidity_ranking',
                   headers=headers, timeout=120)
    df = pd.DataFrame(r.json().get('data') or [])
    if 'rank' in df.columns:
        df = df.sort_values('rank')
    return df.set_index('futures_id') if 'futures_id' in df.columns else df


# ── Market-wide series straight from TWSE / TAIFEX (free, no key) ────────────
# The key-free twin of fetch_twmarket_* and fetch_twfutures_institutional, for the two TAIEX
# report templates when this turn has no Blave data access. Same columns and units as the
# Blave series. Runs only on the user's own computer (BLAVE_AGENT_LOCAL=1, the flag
# _twstock_daily_source reads): a cloud machine never calls twse.com.tw / taifex.com.tw.
_TWSE_INDEX_HIST = 'https://www.twse.com.tw/indicesReport/MI_5MINS_HIST'
_TWSE_FMTQIK     = 'https://www.twse.com.tw/exchangeReport/FMTQIK'
_TWSE_BFI82U     = 'https://www.twse.com.tw/fund/BFI82U'
_TWSE_MI_MARGN   = 'https://www.twse.com.tw/exchangeReport/MI_MARGN'
# TAIFEX open data: the latest trading day only. Its site (www.taifex.com.tw) has refused programs
# since 2026-12-25 and is not asked for anything here.
_TAIFEX_OPENAPI_INST = ('https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTraders'
                        'DetailsOfFuturesContractsBytheDate')
# Not "開放授權": BFI82U (三大法人) is not in the TWSE open-data set, so the line names the site
# the four series are read from and claims no licence. TAIFEX daily bars the same: most of their
# history is not from the open-data set, so _TAIFEX_SOURCE_ZH names the exchange and nothing else.
# The open-data lines (_TWSE_/_TAIFEX_OPENDATA_SOURCE_ZH) are for what is read from openapi.twse.com.tw /
# openapi.taifex.com.tw alone. Both spell the licence link out: the footnote merge keeps text only.
_TWSE_SOURCE_ZH   = '資料來源:臺灣證券交易所網站'
_TWSE_SOURCE_EN   = 'Source: Taiwan Stock Exchange website'
_TAIFEX_SOURCE_ZH = '資料來源:臺灣期貨交易所'
_TAIFEX_SOURCE_EN = 'Source: Taiwan Futures Exchange'
# zh attribution line → its en twin, for a report published with lang="en".
_TWSE_OPENDATA_SOURCE_ZH = '資料來源:臺灣證券交易所(政府資料開放授權) https://data.gov.tw/license'
_TWSE_OPENDATA_SOURCE_EN = ('Source: Taiwan Stock Exchange (Open Government Data License) '
                            'https://data.gov.tw/license')
_TAIFEX_OPENDATA_SOURCE_ZH = '資料來源:臺灣期貨交易所(政府資料開放授權) https://data.gov.tw/license'
_TAIFEX_OPENDATA_SOURCE_EN = ('Source: Taiwan Futures Exchange (Open Government Data License) '
                              'https://data.gov.tw/license')
PUBLIC_SOURCE_EN = {_TW_PUBLIC_SOURCE_ZH: _TW_PUBLIC_SOURCE_EN, _TWSE_SOURCE_ZH: _TWSE_SOURCE_EN,
                    _TWSE_OPENDATA_SOURCE_ZH: _TWSE_OPENDATA_SOURCE_EN, _TAIFEX_SOURCE_ZH: _TAIFEX_SOURCE_EN,
                    _TAIFEX_OPENDATA_SOURCE_ZH: _TAIFEX_OPENDATA_SOURCE_EN}
# TWSE answers 200 + stat for everything: these mean "no rows for that date", anything
# else non-OK (throttle, layout change) raises and is never cached as an empty day.
_TWSE_NO_DATA = ('很抱歉', '沒有符合條件', '查詢日期大於', '查詢日期小於')
# BFI82U row names changed twice per side: 外資 → 外資及陸資 (2009-05) → 外資及陸資(不含外資自營商)
# + 外資自營商 (2017-12-18); 自營商 → 自營商(自行買賣) + 自營商(避險) (2014-12-01). One day only ever
# carries one era's names, so each bucket is summed from rows that never overlap. 外資自營商 maps to
# None: TWSE already counts it inside 自營商 and leaves it out of 合計, so foreign + investment_trust
# + dealer = 合計 on every day.
_BFI82U_BUCKET = {'外資': 'foreign', '外資及陸資': 'foreign', '外資及陸資(不含外資自營商)': 'foreign',
                  '外資自營商': None, '投信': 'investment_trust', '自營商': 'dealer',
                  '自營商(自行買賣)': 'dealer', '自營商(避險)': 'dealer', '合計': 'total'}
_TAIFEX_INST_NAME = {'TX': '臺股期貨', 'MTX': '小型臺指期貨', 'TMF': '微型臺指期貨'}
_TAIFEX_INVESTOR = {'外資及陸資': 'foreign', '外資': 'foreign', '投信': 'investment_trust', '自營商': 'dealer'}


def tw_market_public_allowed():
    """True only on the desktop build (BLAVE_AGENT_LOCAL=1) — canon: key-free sources are
    fetched on the user's own computer, never from a Blave-hosted machine."""
    return os.environ.get('BLAVE_AGENT_LOCAL') == '1'


def _tw_market_public_gate():
    if not tw_market_public_allowed():
        raise TwPublicUnavailable('key-free market data runs only on the desktop build (BLAVE_AGENT_LOCAL=1)')


def _twse_json(url, params, label):
    """TWSE JSON with stat OK → payload; a no-data stat → None; anything else raises."""
    j = _tw_public_get(url, dict(params, response='json')).json()
    stat = str(j.get('stat', ''))
    if stat == 'OK':
        return j
    if any(m in stat for m in _TWSE_NO_DATA):
        return None
    raise TwPublicUnavailable(f'TWSE {label}: {stat[:60]}')


def _in_window(df, s, e):
    return df[(df.index >= pd.Timestamp(s)) & (df.index < pd.Timestamp(e))] if len(df) else df


def _twse_monthly_raw(url, label, cols, parse, s, e):
    rows = []
    for ym in _tw_public_months(s, e):
        j = _twse_json(url, {'date': f'{ym[:4]}{ym[5:7]}01'}, f'{label} {ym}')
        for x in (j or {}).get('data') or []:
            d = _roc_date(x[0])
            if d.strftime('%Y-%m') == ym:   # TWSE sometimes pads a month with a neighbour's rows
                rows.append((d, *parse(x)))
    df = pd.DataFrame(rows, columns=['date'] + cols).set_index('date').sort_index()
    return _in_window(df.astype(float), s, e)


def _twse_daily_raw(url, label, params, cols, parse, s, e):
    """One request per TWSE trading day in [s, e) — the days come from the public index
    series, so holidays cost nothing. A no-data answer for an older trading day raises (it
    would otherwise be cached as a hole for good); for today it means not published yet, and
    so it does for yesterday within this month (MI_MARGN comes out in the evening and runs
    past midnight on heavy days — the frame then ends a day earlier instead of failing)."""
    now = datetime.now(_TPE)
    today = now.strftime('%Y-%m-%d')
    yesterday = (now - timedelta(days=1)).strftime('%Y-%m-%d')
    days = fetch_twmarket_index_public(s, (pd.Timestamp(e) - timedelta(days=1)).strftime('%Y-%m-%d')).index
    rows = []
    for d in days:
        day = d.strftime('%Y-%m-%d')
        j = _twse_json(url, params(day.replace('-', '')), f'{label} {day}')
        if j is None:
            if day < today and not (day >= yesterday and day[:7] == today[:7]):
                raise TwPublicUnavailable(f'TWSE {label} {day}: no data for a trading day')
            continue
        rows.append((d, *parse(j)))
    return pd.DataFrame(rows, columns=['date'] + cols).set_index('date').sort_index().astype(float)


def _bfi82u_row(j):
    net = {}
    for x in j.get('data') or []:
        name = str(x[0]).strip()
        if name not in _BFI82U_BUCKET:   # an unmapped rename would be cached as a NaN column for good
            raise TwPublicUnavailable(f'TWSE BFI82U: unknown row {name[:20]}')
        bucket = _BFI82U_BUCKET[name]
        if bucket is not None:
            net[bucket] = net.get(bucket, 0.0) + _tw_num(x[3])
    out = tuple(net.get(c, float('nan')) for c in _TWMARKET_INST_COLUMNS)
    if np.isnan(out).any():   # a missing row or '--' would be cached as NaN for good
        raise TwPublicUnavailable(f'TWSE BFI82U: missing or blank row ({sorted(net)})')
    return out


def _mi_margn_row(j):
    # 信用交易統計: 項目, 買進, 賣出, 現金(券)償還, 前日餘額, 今日餘額 — 交易單位 = 張, 金額 仟元
    tables = [t for t in j.get('tables') or [] if '信用交易統計' in str(t.get('title', ''))]
    rows = {str(x[0]).strip(): x for x in (tables[0].get('data') if tables else [])}
    try:
        m, s, v = rows['融資(交易單位)'], rows['融券(交易單位)'], rows['融資金額(仟元)']
    except KeyError:
        raise TwPublicUnavailable('TWSE MI_MARGN: 信用交易統計 layout changed') from None
    return _tw_num(m[5]), _tw_num(m[4]), _tw_num(v[5]) * 1000, _tw_num(s[5]), _tw_num(s[4])


def _public_series(kind, raw, start, end, source, month_by_month=False):
    _tw_market_public_gate()
    df = _extend_cache_monthly('twmarket_public', {'kind': kind}, raw, start, end,
                               month_by_month=month_by_month)
    df.attrs['source'] = source
    return df


def fetch_twmarket_index_public(start, end):
    """fetch_twmarket_index('TAIEX') from TWSE MI_5MINS_HIST, one month per request.
    Desktop only (tw_market_public_allowed); attrs['source'] = 'TWSE'."""
    raw = lambda s, e: _twse_monthly_raw(_TWSE_INDEX_HIST, 'MI_5MINS_HIST', ['Open', 'High', 'Low', 'Close'],
                                         lambda x: tuple(_tw_num(v) for v in x[1:5]), s, e)
    return _sanity_check_ohlc(_public_series('index', raw, start, end, 'TWSE'), 'TAIEX twse index')


def fetch_twmarket_turnover_public(start, end):
    """fetch_twmarket_turnover from TWSE FMTQIK (成交股數 / 成交金額 元 / 成交筆數)."""
    raw = lambda s, e: _twse_monthly_raw(_TWSE_FMTQIK, 'FMTQIK', _TWMARKET_TURNOVER_COLUMNS,
                                         lambda x: tuple(_tw_num(v) for v in x[1:4]), s, e)
    return _public_series('turnover', raw, start, end, 'TWSE')


def _drop_bfi82u_stale_months():
    """Months cached by older mappings are wrong and, being past, never re-fetched: up to 2017-12
    NaN foreign (dealer up to 2014-11) from the unmapped old row names, and from 2017-12-18
    dealer + 外資自營商 again. Both show as foreign + investment_trust + dealer ≠ total, so delete
    exactly those month files once. Only the broken months go (a kind/version bump would
    re-download every correct day at 3 s each); the marker makes it a single pass per machine."""
    d = _monthly_cache_dir('twmarket_public', {'kind': 'institutional'})
    marker = d / '.bfi82u_dealer_sum'
    if marker.exists():
        return
    for path in d.glob('*.parquet'):
        try:
            if not set(_TWMARKET_INST_COLUMNS) <= set(_read_schema(path).names):
                continue                      # empty-month marker
            if _inst_off_total(_read_parquet(path, columns=_TWMARKET_INST_COLUMNS)).any():
                path.unlink(missing_ok=True)
        except Exception:
            path.unlink(missing_ok=True)      # unreadable → re-fetch, as _extend_cache_monthly would
    d.mkdir(parents=True, exist_ok=True)
    marker.touch()


def fetch_twmarket_institutional_public(start, end):
    """fetch_twmarket_institutional from TWSE BFI82U, one trading day per request (net 元;
    foreign + investment_trust + dealer = total, as the Blave series: 外資自營商 is already inside
    自營商 and is not added again). From 2004-05-03; before 2017-12-18 TWSE prints one 外資(及陸資)
    row with no 外資自營商 split, and it lands in foreign."""
    _tw_market_public_gate()
    _drop_bfi82u_stale_months()
    raw = lambda s, e: _twse_daily_raw(_TWSE_BFI82U, 'BFI82U', lambda d: {'type': 'day', 'dayDate': d},
                                       _TWMARKET_INST_COLUMNS, _bfi82u_row, s, e)
    # one request per day: a cold ten-year span is hours, so each month is kept as it lands
    return _public_series('institutional', raw, start, end, 'TWSE', month_by_month=True)


def fetch_twmarket_margin_public(start, end):
    """fetch_twmarket_margin from TWSE MI_MARGN 信用交易統計, one trading day per request
    (balances in 張, margin_balance_value 元 = 融資金額仟元 × 1,000)."""
    raw = lambda s, e: _twse_daily_raw(_TWSE_MI_MARGN, 'MI_MARGN', lambda d: {'date': d, 'selectType': 'MS'},
                                       _TWMARKET_MARGIN_COLUMNS, _mi_margn_row, s, e)
    return _public_series('margin', raw, start, end, 'TWSE', month_by_month=True)


def _taifex_inst_days(rows):
    """{futures_id: one-row frame} from TAIFEX's open-data 三大法人-區分各期貨契約 (one trading day).
    A contract without exactly its three investors, or with no open interest at all (not settled
    yet), is left out: what is kept is never asked again."""
    out = {}
    for fid, name in _TAIFEX_INST_NAME.items():
        rec, days = {}, set()
        for x in rows:
            if str(x['ContractCode']).strip() != name:
                continue
            who = _TAIFEX_INVESTOR[str(x['Item']).strip()]
            lo, so = _tw_num(x['OpenInterest(Long)']), _tw_num(x['OpenInterest(Short)'])
            rec[f'{who}_net_oi'], rec[f'{who}_long_oi'], rec[f'{who}_short_oi'] = lo - so, lo, so
            rec[f'{who}_net_deal'] = _tw_num(x['TradingVolume(Long)']) - _tw_num(x['TradingVolume(Short)'])
            days.add(x['Date'])
        df = pd.DataFrame([rec], columns=_TWFUT_INST_COLUMNS, dtype=float)
        if len(days) == 1 and not df.isna().to_numpy().any() and \
                df.filter(regex='_(long|short)_oi$').to_numpy().sum() > 0:
            df.index = pd.DatetimeIndex([pd.to_datetime(days.pop(), format='%Y%m%d')], name='date')
            out[fid] = df
    return out


class TwHistoryShort(TwPublicUnavailable):
    """The days this computer has collected do not reach back to the start asked for. Raised, not served
    short: a rolling window over too few rows is NaN, which a signal reads as 0 — an exit."""


class TwCalendarUnavailable(TwPublicUnavailable):
    """The list of trading days did not load, so a missed day cannot be ruled out. Transient: the next run
    asks again (wait_for_bar._source_did_not_answer)."""


def _say(zh, en):
    """The user's language of this turn (BLAVE_UI_LANG, as lib/runner._chart_zh); unset → Chinese."""
    lang = (os.environ.get('BLAVE_UI_LANG') or '').strip().lower()
    return zh if not lang or lang.startswith(('zh', 'cn')) else en


def fetch_twfutures_institutional_public(futures_id, start, end, partial=False):
    """fetch_twfutures_institutional (same 12 columns, 口數) from TAIFEX's open data, which serves the
    LATEST trading day only (_TAIFEX_OPEN_DATA_LAG). Each day asked is kept in
    cache/taifex_open_inst/, so the history is what this computer has collected, and the frame is
    the unbroken run of trading days up to the newest one: a day missed (computer off) starts it
    over. A run that does not reach back to `start` raises TwHistoryShort: a backtest stops with that
    reason and a live tick leaves the position as it is. The trading days did not load → TwCalendarUnavailable. partial=True (reports only) returns what there is.
    One request per _TW_CDN_RECHECK_S at most, failed ones included.
    'TX'/'TXF', 'MTX'/'MXF', 'TMF' only; attrs['source'] = 'TAIFEX'."""
    _tw_market_public_gate()
    fid = _TWFUT_INST_ALIASES.get(futures_id.upper(), futures_id.upper())
    if fid not in _TAIFEX_INST_NAME:
        raise TwPublicUnavailable(f'TAIFEX institutional: {futures_id} not supported on the key-free path')
    folder = _CACHE_DIR / 'taifex_open_inst'
    folder.mkdir(parents=True, exist_ok=True)
    asked = folder / 'asked'
    path = lambda f: folder / f'{f}.parquet'
    if not asked.exists() or time.time() - asked.stat().st_mtime > _TW_CDN_RECHECK_S:
        asked.touch()
        try:
            for f, row in _taifex_inst_days(_tw_public_get(_TAIFEX_OPENAPI_INST, {}).json()).items():
                df = pd.concat([_read_parquet(path(f)), row]) if path(f).exists() else row
                _atomic_to_parquet(df[~df.index.duplicated(keep='last')].sort_index(), path(f))
        except (requests.exceptions.RequestException, ValueError, KeyError, TypeError) as e:
            print(f"  ⚠️  TAIFEX open data (期貨三大法人) not available ({type(e).__name__}: {str(e)[:120]})")
    if not path(fid).exists():
        raise TwPublicUnavailable('TAIFEX open data: no 期貨三大法人 day collected on this computer yet')
    df = _read_parquet(path(fid))
    want = pd.Timestamp(start)
    ask_from = max(want, df.index[0] - pd.Timedelta(days=14))   # past the longest closure: short either way
    try:
        traded = fetch_twmarket_index_public(*(d.strftime('%Y-%m-%d') for d in (min(ask_from, df.index[0]), df.index[-1]))).index
        missing = traded.difference(df.index)
        df = df[df.index > missing[-1]] if len(missing) else df
    except (TwPublicUnavailable, requests.exceptions.RequestException):
        df, traded = df.tail(1), None   # the trading days are not known: no row that might not be the day before
    first = df.index[0]
    if not partial and want < first and \
            (ask_from > want or traded is None or ((traded >= want) & (traded < first)).any()):
        if traded is None and ask_from == want:
            raise TwCalendarUnavailable(_say(
                f'暫時不能算：這次抓不到台股交易日清單，不能確認期貨三大法人（{fid}）有沒有漏一天。這次沒有算，稍後再試。',
                f"Can’t compute for now: the list of Taiwan trading days didn’t load, so a missing day in futures "
                f"institutional data ({fid}) can’t be ruled out. Nothing was computed. Try again later."))
        raise TwHistoryShort(_say(
            f'資料不足：期貨三大法人（{fid}）在這台電腦只連續收到 {len(df)} 個交易日（{first:%Y-%m-%d} 起），'
            f'策略要從 {want:%Y-%m-%d} 起。這次沒有算。以前的天數這台電腦補不回來，要接上 Blave 資料，'
            '或讓策略不用這份資料。只把起點往後改，指標可能算不出來，變成空手。',
            f'Not enough data: this computer has only {len(df)} trading day{"s" * (len(df) != 1)} in a row of futures '
            f'institutional data ({fid}), from {first:%Y-%m-%d}. The strategy needs it from {want:%Y-%m-%d}. Nothing was '
            'computed. Earlier days can’t be collected on this computer. Connect Blave data, or have the strategy stop '
            'using this data. Only moving the start later can leave indicators empty, which reads as no position.'))
    df = df[(df.index >= pd.Timestamp(start)) & (df.index <= pd.Timestamp(end or datetime.now(_TPE).date()))]
    df.attrs['source'] = 'TAIFEX'
    return df


# ── TXF daily bars from TAIFEX's own numbers (free, no key) ──────────────────
# The key-free twin of fetch_twfutures_ohlcv('TXF', '1d'): TAIFEX 期貨每日交易行情 stitched into a
# near-month continuous series of the same shape, read from the Blave CDN. Desktop only, like the
# series above. Settlement day is the expiring month on both; where it differs from the Blave
# series (holiday-eve evening session, spread-leg volume): references/twfutures.md.
_TXF_BLAVE_START = '2011-01-03'    # first bar of the Blave continuous series
# First trading day TAIFEX lists per contract (MTX and TMF probed 2026-10-06): the key-free
# bars are TX prices for all three, served only from the day the traded contract existed.
_TAIFEX_INDEX_FUT_LISTED = {'TXF': '1998-07-21', 'MXF': '2001-04-09', 'TMF': '2024-07-29'}


def _taifex_near_month_bars(rows, col):
    """Per-contract session rows → one bar per trading date on the near month — how the CDN's
    txf.parquet is built (the api job runs the same function; its test compares the two): the lowest
    outright month (YYYYMM — no weeklies, no calendar spreads) with a 一般 row that day, so on
    settlement day still the expiring month, holiday-shifted settlements included (the rule
    the Blave continuous series follows too). TAIFEX dates a 盤後 row by the business day it settles
    to, so a date's bar is its 盤後 row (Open, High/Low) then its 一般 row (Close), Volume both;
    a date whose 一般 row is not out yet has no bar. Index naive UTC (Taipei midnight − 8h),
    the shape fetch_twfutures_ohlcv('1d') caches."""
    by_date = {}
    for x in rows:
        month = x[col['到期月份(週別)']].strip()
        if len(month) != 6 or not month.isdigit():
            continue
        o = _tw_num(x[col['開盤價']])
        if o != o:
            continue   # listed, no trade
        h, lo, c = (_tw_num(x[col[k]]) for k in ('最高價', '最低價', '收盤價'))
        # a single-trade session prints '-' for high/low
        h, lo = (h if h == h else max(o, c)), (lo if lo == lo else min(o, c))
        date = x[col['交易日期']].strip().replace('/', '-')
        sessions = by_date.setdefault(date, {}).setdefault(month, {})
        sessions[x[col['交易時段']].strip()] = (o, h, lo, c, _tw_num(x[col['成交量']]))
    out = []
    for date, months in by_date.items():
        near = min((m for m, s in months.items() if '一般' in s), default=None)
        if near is None:
            continue
        o, h, lo, c, v = months[near]['一般']
        night = months[near].get('盤後')
        if night:
            o, h, lo, v = night[0], max(h, night[1]), min(lo, night[2]), v + night[4]
        out.append((pd.Timestamp(date) - pd.Timedelta(hours=8), o, h, lo, c, v))
    df = pd.DataFrame(out, columns=['time'] + _TW_DAILY_COLS).set_index('time').sort_index()
    return df.astype(float)


# ── TXF and 股票期貨 daily bars from the Blave CDN (desktop) ─────────────────────
# TAIFEX's own daily quotes, taken once a day by Blave from its open data for every contract and
# published at download.blave.org: txf.parquet is the near-month series (_taifex_near_month_bars),
# year/<YYYY>.parquet + recent.parquet are the 股票期貨 rows in the Blave API's columns. Same
# attribution (_TAIFEX_SOURCE_ZH). Desktop only, and the only key-free source of the history:
# TAIFEX's open data is the latest day alone, so a CDN that cannot serve and has nothing cached
# here is an error, not a slower path.
_TWFUT_CDN_BASE      = os.environ.get('BLAVE_TWFUTURES_CDN_BASE', 'https://download.blave.org/data/twfutures/daily/v1/')
_TWFUT_CDN_SCHEMA    = 'twfutures-daily-v1'
_TWFUT_SF_COLS = ['date', 'futures_id', 'contract_date', 'open', 'max', 'min', 'close', 'spread',
                  'spread_per', 'volume', 'settlement_price', 'open_interest', 'trading_session']
_TWFUT_SF_FROM = '2010-01-25'      # first 股票期貨 trading day


def _twfut_cdn_dir():
    return _CACHE_DIR / 'twfutures_cdn'


def _twfut_cdn_get(key, etag=None):
    return _tw_cdn_get(key, etag, _TWFUT_CDN_BASE)


_TWFUT_CDN_SPEC = _CdnSpec(lambda: _twfut_cdn_dir(), lambda key, etag=None: _twfut_cdn_get(key, etag),
                           _TWFUT_CDN_SCHEMA, ('asof', 'txf', 'stock_futures', 'years', 'files'),
                           lambda: _twfut_cdn_expected_asof())


def _twfut_cdn_expected_asof(now=None):
    """The latest weekday whose rows are out (_TAIFEX_OPEN_DATA_LAG; holidays not known here)."""
    d = ((now or datetime.now(_TPE)) - _TAIFEX_OPEN_DATA_LAG).date()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.strftime('%Y-%m-%d')


def _twfut_cdn_kept(manifest, key):
    """The last day of the cached `key` when that copy is served because the CDN did not answer
    (manifest or file), else None."""
    folder = _twfut_cdn_dir()
    meta = _tw_cdn_meta(folder / key)
    if _tw_cdn_meta(folder / 'manifest.json').get('unreachable') or meta.get('sha256') != manifest['files'].get(key):
        return meta.get('last') or manifest['asof']
    return None


def _txf_daily_cdn(start, end):
    """The bars of the CDN's txf.parquet in [start, end], naive UTC (Taipei midnight − 8 h).
    Raises TwCdnUnavailable."""
    manifest = _tw_cdn_manifest(_TWFUT_CDN_SPEC)
    try:
        raw = _read_parquet(_tw_cdn_hashed('txf.parquet', manifest, spec=_TWFUT_CDN_SPEC, keep=True))
    except TwCdnUnavailable:
        raise
    except Exception as e:
        raise TwCdnUnavailable(f'txf.parquet: unreadable cached file ({type(e).__name__})') from e
    kept = _twfut_cdn_kept(manifest, 'txf.parquet')
    if kept:
        print(_say(f"  ⚠️  台指期日 K 這次沒拿到更新，先用這台電腦存的，只到 {kept}。",
                   f"  ⚠️  TAIEX futures daily bars: no update this time. Using the copy on this computer, which ends {kept}."))
    idx = pd.DatetimeIndex(pd.to_datetime(raw['date']), name='time') - pd.Timedelta(hours=8)
    df = pd.DataFrame({'Open': raw['open'].values, 'High': raw['high'].values, 'Low': raw['low'].values,
                       'Close': raw['close'].values, 'Volume': raw['volume'].values}, index=idx).astype(float)
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    end_ts = pd.Timestamp(end_str) + pd.Timedelta(days=1)
    return df[(df.index >= pd.Timestamp(start)) & (df.index < end_ts)]


def fetch_txf_daily_public(start, end=None, symbol='TXF'):
    """fetch_twfutures_ohlcv('TXF', '1d') from TAIFEX's daily quotes — the same frame (Open/High/
    Low/Close/Volume in contracts, Asia/Taipei midnight index), no Blave key. Desktop only
    (tw_market_public_allowed); attrs['source'] = 'TAIFEX'. From the Blave CDN, kept under
    cache/twfutures_cdn/ (served from there, with a printed last day, while the CDN or that file is
    unreachable); TwPublicUnavailable
    when it cannot serve. A trading day's bar arrives the next morning (_TAIFEX_OPEN_DATA_LAG).
    History from 1998-07-21; an earlier start is clamped.
    symbol 'MXF' / 'TMF': the same TX bars, from that contract's own listing day on."""
    _tw_market_public_gate()
    listed = _TAIFEX_INDEX_FUT_LISTED.get(symbol)
    if listed is None:
        raise TwPublicUnavailable(f'TAIFEX daily bars: {symbol} is not TXF / MXF / TMF')
    start = max(start, listed[:8] + '01')
    if end is not None and end < start:
        df = pd.DataFrame(columns=_TW_DAILY_COLS, dtype=float)
    else:
        try:
            df = _txf_daily_cdn(start, end)
        except Exception as e:
            raise TwPublicUnavailable(f'{symbol} daily bars: Blave CDN unavailable '
                                      f'({type(e).__name__}: {str(e)[:120]})') from e
    global _txf_daily_free
    _tw_bars['daily_lag'] = _TAIFEX_OPEN_DATA_LAG
    _txf_daily_free = True
    df = _sanity_check_ohlc(df, 'TXF 1d taifex')
    if not df.empty:
        df = df.copy()
        df.index = pd.to_datetime(df.index, utc=True).tz_convert('Asia/Taipei')
        df = df[df.index >= pd.Timestamp(listed, tz='Asia/Taipei')]
    df.attrs['source'] = 'TAIFEX'
    return df


def _no_data_access(headers):
    try:
        _check_data_access(headers)
    except DataAccessError:
        return True
    return False


def _txf_daily_with_taifex_head(blave, traded, start, end):
    """The Blave daily series with the TAIFEX bars before its first bar in front (no price
    adjustment — both are unadjusted near-month prices). TAIFEX being unreachable leaves the
    Blave series as it was, with a printed warning, never a failed fetch."""
    global _txf_daily_free
    first = blave.index[0] if not blave.empty else None
    head_end = (first - pd.Timedelta(days=1)).strftime('%Y-%m-%d') if first is not None else end
    lag, free = _tw_bars['daily_lag'], _txf_daily_free
    try:
        head = fetch_txf_daily_public(start, head_end, traded)
    except (TwPublicUnavailable, requests.exceptions.RequestException) as e:
        print(f"  ⚠️  {traded} daily bars before {_TXF_BLAVE_START}: TAIFEX unavailable "
              f"({type(e).__name__}: {str(e)[:120]}) — returning the Blave series only")
        return blave
    finally:
        _tw_bars['daily_lag'], _txf_daily_free = lag, free   # the newest bar is still the Blave series' own
    if first is not None and not head.empty:
        head = head[head.index < first]
    if head.empty:
        return blave
    df = pd.concat([head, blave]) if first is not None else head
    df.attrs['source'] = 'TAIFEX/Blave' if first is not None else 'TAIFEX'
    return df


# Third Wednesday that was closed → the day TXF settled instead. Every case since the Blave TXF
# series begins (2011), the same four txf_settlement_mask's docstring and the API's settlement
# calendar name; the two inside the bid/ask history (2018-02-22 on) were checked against the
# server's own TXF bar and bid/ask stores, where they are the only third Wednesdays without a
# day session. A postponement after 2026 is not here until someone adds it.
_TXF_POSTPONED_SETTLEMENT = {
    '2013-08-21': '2013-08-22',   # typhoon
    '2015-02-18': '2015-02-24',   # Lunar New Year
    '2023-01-18': '2023-01-30',   # Lunar New Year
    '2026-02-18': '2026-02-23',   # Lunar New Year
}


def _drop_txf_settlement_window(df):
    """Bid/ask rows without the ones between the expiring month's 13:30 close and the 15:00
    night open on monthly settlement days — the continuous series is the expiring month for
    the whole settlement day, the next month from 15:00. The rebuilt server no longer has
    those rows; months cached before the rebuild still do, and this makes both read the same.

    The store mixes two minute labels, told per day as the server's rebuild does: a day that
    opens with an 08:45 row and holds no zero-volume row is minute-START (tick aggregates) —
    its 13:30 row is already after the close and goes; a day that opens at 08:46 with
    zero-volume rows is minute-END (the Touchance import) — its 13:30 row is the expiring
    month's last minute and stays. Any other day loses only 13:31–14:59, which is past the
    close under either label.

    Settlement day = the third Wednesday, or its entry in _TXF_POSTPONED_SETTLEMENT — a fixed
    calendar, NOT txf_settlement_mask's reading of the index: there a third Wednesday without
    rows moves the settlement to the next day that has some, which is right for flattening a
    position (once too often costs nothing) and wrong for deleting rows, because a hole in the
    cache looks exactly like a closed market. A third Wednesday with no rows and no entry
    deletes nothing; a postponed settlement not listed yet is left to the server, which no
    longer produces those rows."""
    if df.empty:
        return df
    utc = df.index.tz_localize('UTC') if df.index.tz is None else df.index.tz_convert('UTC')
    local = utc.tz_convert('Asia/Taipei')
    hm = local.hour * 100 + local.minute
    day = local.normalize()
    settle = []
    for first in pd.date_range(local.min().strftime('%Y-%m-01'), local.max().strftime('%Y-%m-%d'), freq='MS'):
        wed = (first + pd.Timedelta(days=(2 - first.weekday()) % 7 + 14)).strftime('%Y-%m-%d')
        settle.append(_TXF_POSTPONED_SETTLEMENT.get(wed, wed))
    on_settle = (hm >= 845) & (hm < 1500) & day.isin(pd.DatetimeIndex(settle, tz='Asia/Taipei'))
    if not on_settle.any():
        return df
    rows = pd.DataFrame({'day': day[on_settle], 'hm': hm[on_settle],
                         'zero': (df['total_vol'].to_numpy() == 0)[on_settle]})
    per_day = rows.groupby('day').agg(first=('hm', 'min'), zero=('zero', 'any'))
    start_label = set(per_day.index[(per_day['first'] == 845) & ~per_day['zero']])
    cut = np.where(day.isin(start_label), 1330, 1331)
    return df[~(on_settle & (hm >= cut))]


def fetch_twfutures_bid_ask_vol(start, end, headers):
    """台指期內外盤成交量（1 分鐘）. Returns DataFrame indexed by UTC time.

    Columns: bid_vol (內盤口數), ask_vol (外盤口數), total_vol (總口數).
    Both day session (08:45-13:45 TWN) and night session included.
    History from 2018-02-22; an earlier start is clamped to it.
    Monthly cache: cache/twfutures_bav_TXF/YYYY-MM.parquet, one request and one file per
    month, so a cold fetch cut short resumes with the months it lacks. Settlement day follows
    the bars' roll rule — no rows between the 13:30 close and the 15:00 night open — applied
    here on return (_drop_txf_settlement_window), so months cached before the 2026-10 server
    rebuild need no re-fetch.
    """
    result = _extend_cache_monthly(
        'twfutures_bav', {'symbol': 'TXF'},
        lambda s, e: _fetch_twfutures_bid_ask_vol_raw(s, e, headers),
        max(start, _TW_BAV_START), end,
        empty_marker_ttl_hours=24,   # history is backfilled progressively server-side
        month_by_month=True,
    )
    if result.empty:
        return result
    result = _drop_txf_settlement_window(result)
    for col in ['bid_vol', 'ask_vol', 'total_vol']:
        if col in result.columns:
            result[col] = result[col].astype(int)
    return result


def fetch_stock_futures_batch_daily(futures_ids, start, end, headers):
    """Batch daily OHLCV/OI for individual stock futures (max 250 ids per call,
    server-side parallel fetch + cache). Returns dict {futures_id: DataFrame}
    for ids with data; ids that hit persistent upstream rate-limiting are
    dropped and printed as a warning (a genuinely empty dataset for a valid id
    is not an error, just an empty DataFrame — not omitted).

    Locally cached per (futures_id, start, end) under cache/twfutures_stockfut/ —
    an EXACT-range cache, not the monthly-delta cache the other twstock/twfutures
    fetchers use. This dataset has multiple rows per day per id (every listed
    contract month x trading_session), so the monthly cache's dedup-by-date would
    silently collapse those down to one row per day. An exact-range cache avoids
    that at the cost of not supporting incremental "extend to today" delta fetches —
    with END=None (the standard config, END is never pinned) the resolved end date
    moves daily, so the first run each day re-fetches the full range; later runs the
    same day hit the cache.

    The raw fetch_twfutures_daily columns, `date` a column here: date, futures_id, contract_date,
    open, max, min, close, spread, spread_per, volume, settlement_price,
    open_interest, trading_session. futures_ids must be valid stock futures
    ids (股票期貨, e.g. 'CDF') — arbitrary ids are rejected (400).

    Desktop without Blave data access this turn: the same rows from TAIFEX instead
    (_stock_futures_batch_free), each frame's attrs['source'] = 'TAIFEX'.
    """
    if tw_market_public_allowed() and _no_data_access(headers):
        return _stock_futures_batch_free(futures_ids, start, end)
    end_str = end or datetime.utcnow().strftime('%Y-%m-%d')
    cache_dir = _CACHE_DIR / 'twfutures_stockfut'
    cache_dir.mkdir(parents=True, exist_ok=True)

    results, to_fetch = {}, []
    for fid in futures_ids:
        path = cache_dir / f'{fid}__{start}__{end_str}.parquet'
        if path.exists():
            results[fid] = _read_parquet(path)
        else:
            to_fetch.append(fid)

    def _fetch_chunk(chunk):
        r = _retry_get(
            f'{BASE}/studio/market/twfutures/stock_futures/batch/daily',
            headers=headers,
            params={'futures_ids': ','.join(chunk), 'start': start, 'end': end},
            timeout=120,
        )
        body = r.json()
        failed = body.get('failed', [])
        if failed:
            print(f"[fetch_stock_futures_batch_daily] rate-limited after retries, dropped: {failed}")
        for fid, rows in body.get('data', {}).items():
            df = pd.DataFrame(rows)
            df.to_parquet(cache_dir / f'{fid}__{start}__{end_str}.parquet')
            results[fid] = df

    chunks = [to_fetch[i:i + 200] for i in range(0, len(to_fetch), 200)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(_fetch_chunk, chunks))

    return results


def _stock_futures_frame(rows):
    """Rows in _TWFUT_SF_COLS order → the frame pd.DataFrame(<Blave API rows>) gives: date
    'YYYY-MM-DD', prices float, volume / open_interest int, sorted by date, month, session."""
    df = pd.DataFrame(rows, columns=_TWFUT_SF_COLS)
    df = df.astype({c: float for c in ('open', 'max', 'min', 'close', 'spread', 'spread_per', 'settlement_price')})
    df = df.astype({'volume': 'int64', 'open_interest': 'int64'})
    return df.sort_values(['date', 'contract_date', 'trading_session'], kind='stable').reset_index(drop=True)


def _stock_futures_cdn(ids, start, end, manifest):
    """{id: rows} for the ids on the CDN, from its year files + recent.parquet (each checked
    against the manifest's sha256)."""
    end_str = end or datetime.now(_TPE).strftime('%Y-%m-%d')
    last = min(end_str, manifest['asof'])
    known = [f for f in ids if f in manifest['stock_futures']]
    if not known or last < start:
        return {f: _stock_futures_frame([]) for f in known}
    frames = []
    for y in sorted(manifest['years']):
        if not (start[:4] <= y <= last[:4]):
            continue
        info = manifest['years'][y]
        path = _tw_cdn_hashed(f'year/{y}.parquet', manifest,
                              None if info.get('immutable') else manifest.get('recent_from'), spec=_TWFUT_CDN_SPEC)
        frames.append(_read_table(path, filters=[('futures_id', 'in', known)]).to_pandas())
    recent = _tw_cdn_hashed('recent.parquet', manifest, spec=_TWFUT_CDN_SPEC, keep=True)
    frames.append(_read_table(recent, filters=[('futures_id', 'in', known)]).to_pandas())
    rows = pd.concat(frames, ignore_index=True)
    rows['date'] = pd.to_datetime(rows['date']).dt.strftime('%Y-%m-%d')
    rows = rows.drop_duplicates(['date', 'futures_id', 'contract_date', 'trading_session'], keep='last')
    rows = rows[(rows['date'] >= start) & (rows['date'] <= end_str)]
    by_id = {f: g for f, g in rows.groupby('futures_id')}
    return {f: _stock_futures_frame(by_id[f][_TWFUT_SF_COLS].values.tolist()) if f in by_id
            else _stock_futures_frame([]) for f in known}


def _stock_futures_batch_free(futures_ids, start, end):
    """fetch_stock_futures_batch_daily without Blave data (desktop only), from the Blave CDN;
    TwPublicUnavailable when it cannot serve. Same columns and dtypes as the Blave API's rows;
    calendar spreads (contract_date with '/') are not included. An id the CDN does not list is not a
    股票期貨 TAIFEX knows: dropped with a printed line, as the Blave API refuses it. A trading day
    arrives the next morning (_TAIFEX_OPEN_DATA_LAG); attrs['asof'] names the last day held."""
    _tw_market_public_gate()
    try:
        manifest = _tw_cdn_manifest(_TWFUT_CDN_SPEC)
        cdn = _stock_futures_cdn(futures_ids, start, end, manifest)
    except Exception as e:
        raise TwPublicUnavailable(f'股票期貨 daily rows: Blave CDN unavailable '
                                  f'({type(e).__name__}: {str(e)[:120]})') from e
    _tw_bars['daily_lag'] = _TAIFEX_OPEN_DATA_LAG
    kept = _twfut_cdn_kept(manifest, 'recent.parquet')
    if kept:
        print(_say(f"  ⚠️  股票期貨日 K 這次沒拿到更新，先用這台電腦存的，只到 {kept}。",
                   f"  ⚠️  Stock futures daily bars: no update this time. Using the copy on this computer, which ends {kept}."))
    for fid in futures_ids:
        if fid not in cdn:
            print(f"  [fetch_stock_futures_batch_daily] {fid}: not a 股票期貨 on the Blave CDN — skipped")
            continue
        cdn[fid].attrs.update(asof=min(kept or manifest['asof'], manifest['asof']), via='Blave CDN', source='TAIFEX')
    return cdn


def fetch_stock_futures_ohlcv_symbols(headers):
    """Currently-allowed symbols for fetch_twfutures_ohlcv (intraday/minute-line
    coverage) — always includes 'TXF' plus whichever individual stock futures
    ids currently have backfilled Shioaji minute-line data (a dynamically-
    growing subset of the 231 total). Returns a plain list of symbol strings.

    Call this before fetch_twfutures_ohlcv on a stock future to check coverage
    up front, instead of trial-and-erroring against the 400 response.

    Entries are suffix-less names ('TXF', 'CDF') — strip a Shioaji-style 'R1'
    suffix before the membership check (fetch_twfutures_ohlcv itself accepts
    'CDFR1' and maps it, but 'CDFR1' will never appear in this list). 'MXF' /
    'TMF' likewise never appear — fetch_twfutures_ohlcv aliases them to 'TXF'.
    """
    r = _retry_get(f'{BASE}/studio/market/twfutures/ohlcv/symbols', headers=headers, timeout=30)
    return r.json().get('data', [])


def txf_settlement_mask(index):
    """Return a boolean Series (same index) that is True on the last bar strictly
    before each TAIFEX monthly settlement (13:30 TWN on the 3rd Wednesday, or on the
    next day the market traded when that Wednesday was closed — 2013-08-22, 2015-02-24,
    2023-01-30, 2026-02-23).

    Interval-agnostic: 1m data marks the 13:29 bar, 60m data marks the 13:00 bar,
    etc. Applies to every TAIFEX monthly-settled product — TXF and individual
    stock futures share the same settlement calendar — and MUST be applied by any
    strategy on `fetch_twfutures_*` data: the source is a continuous near-month
    series (the expiring month through its 13:30 close on settlement day, the next
    month from the 15:00 session) WITHOUT price adjustment, so an unmasked position
    books the contract-basis gap as fake PnL (measured 2018-2026 across 10 stock
    futures: mean +0.36%/roll, std 3.9%, August dividend-season mean -1.9%).

    A postponed settlement is read from the index itself, not from a calendar: a 3rd
    Wednesday with no day-session bar (08:00–13:59 TWN; any bar for daily data) moves
    the settlement to the next date that has one, and the Wednesday keeps its own mark,
    so a symbol that merely did not trade that day is flattened once more, never less.
    Blind spot: a daily series that carries a bar on the holiday itself (the Blave 1d
    series dates a holiday-eve evening session that way) looks open on that Wednesday.

    Usage in compute_signals:
        settle = txf_settlement_mask(df.index)
        signal[settle] = 0.0        # Type A;  Type C: weights.loc[settle] = 0.0
        return signal, settle       # settle doubles as exec_at_close
    """
    import bisect
    import datetime
    from zoneinfo import ZoneInfo   # stdlib — no pytz dependency (pandas 3.x stopped pulling it in;
                                    # a fresh Windows box had no pytz and every 台指期 backtest died here)

    twn = ZoneInfo('Asia/Taipei')   # ZoneInfo handles offsets/DST natively — no pytz localize() needed

    def _third_wed(year, month):
        d, count = datetime.date(year, month, 1), 0
        while True:
            if d.weekday() == 2:
                count += 1
                if count == 3:
                    return d
            d = d + datetime.timedelta(days=1)

    def _moment(d):
        ts = pd.Timestamp(datetime.datetime(d.year, d.month, d.day, 13, 30, tzinfo=twn)
                          .astimezone(datetime.timezone.utc))
        return ts.tz_localize(None) if index.tz is None else ts

    mask  = pd.Series(False, index=index)
    start = index.min()
    end   = index.max()
    # Reach one bar past the last label: on a live tick the pre-settlement bar IS the last
    # bar, and bounding the loop at index.max() never considered the settlement it precedes,
    # so live held through settlement while the backtest (which sees the next bar) was flat.
    # One bar, not one day — a day would mark the 12:00 tick and flatten hours early.
    bar = index.to_series().diff().median() if len(index) > 1 else pd.NaT
    if pd.notna(bar):
        end = end + bar

    daily = pd.notna(bar) and bar >= pd.Timedelta(days=1)
    # Taipei has been a fixed UTC+8 since 1980, so the open days come straight from the epoch
    # integers: tz-converting and normalizing every bar cost seconds per call on two years of 1m
    # (every look-ahead replay and every live tick). asi8 is UTC in the index's own unit.
    per_sec = {'s': 1, 'ms': 10**3, 'us': 10**6, 'ns': 10**9}[getattr(index, 'unit', 'ns')]
    utc = index.asi8
    if len(utc) and utc.min() >= 315532800 * per_sec:   # 1980-01-01 UTC; NaT is below it too
        local_t = utc + 8 * 3600 * per_sec
        day = local_t // (86400 * per_sec)
        if not daily:
            hour = (local_t // (3600 * per_sec)) % 24
            day = day[(hour >= 8) & (hour < 14)]
        open_days = np.unique(day).astype('datetime64[D]').tolist()
    else:
        local = (index.tz_localize('UTC') if index.tz is None else index).tz_convert(twn)
        day_session = local if daily else local[(local.hour >= 8) & (local.hour < 14)]
        open_days = sorted(set(day_session.normalize().unique().date))
    open_set = set(open_days)

    def _mark(ts_settle):
        # last bar with label strictly before the settlement moment; guard
        # against marking a far-away bar when the symbol has a data gap
        pos = index.searchsorted(ts_settle) - 1
        if pos >= 0 and (ts_settle - index[pos]) <= pd.Timedelta(days=1):
            mask.iloc[pos] = True

    year, month = start.year, start.month
    while True:
        wed = _third_wed(year, month)
        if _moment(wed) > end:
            break
        _mark(_moment(wed))
        if wed not in open_set:
            nxt = open_days[bisect.bisect_right(open_days, wed):][:1]
            if nxt and (nxt[0] - wed).days <= 14 and _moment(nxt[0]) <= end:
                _mark(_moment(nxt[0]))
        month += 1
        if month > 12:
            month, year = 1, year + 1
    return mask


def _txf_roll_bars(index):
    """Positions of the bars whose open carries a TXF roll: per settlement, the first bar from
    the 15:00 session on. Not simply "the bar after txf_settlement_mask's": below 60m the expiring
    month still prints a 13:30 bar in between, and so do bars labelled at their close. And not
    every mark is a roll — of two in one month (a postponed settlement keeps the Wednesday's own
    mark) only the later is, and a settlement before the first bar has none (the mask then marks
    the first day)."""
    if not len(index):
        return []
    loc = (index.tz_localize('UTC') if index.tz is None else index).tz_convert('Asia/Taipei')
    # no 08:xx label = bars labelled at their close (references/strategy-code.md txf_4h): the
    # settlement day's last one is 14:00; labelled at the open, 14:00 is already the night's first
    day_end = 14 if (loc.hour == 8).any() else 15
    marks = {(loc[i].year, loc[i].month): i
             for i in np.flatnonzero(txf_settlement_mask(index).to_numpy())}
    out = []
    for (y, m), i in marks.items():
        wed = 15 + (2 - pd.Timestamp(y, m, 15).weekday()) % 7
        if pd.Timestamp(y, m, wed, 14, tz='Asia/Taipei') <= loc[0]:
            continue
        q = i + 1
        while q < len(loc) and loc[q].date() == loc[i].date() and loc[q].hour < day_end:
            q += 1
        if q < len(loc):
            out.append(q)
    return out


def _trader_day_cache_path(trader_id, date_str):
    """cache/twstock_broker_trader_<trader_id>/<date>.parquet"""
    d = _CACHE_DIR / f'twstock_broker_trader_{trader_id}'
    d.mkdir(parents=True, exist_ok=True)
    return d / f'{date_str}.parquet'


def fetch_twstock_trader_flows(trader_id, start, end, headers,
                               rate_limit=270, period=300, max_retries=5, **_kwargs):
    """分點對所有股票每日淨買賣超 (buy - sell).
    Discontinued: raises FeedDiscontinued from 2027-01-02 (Taipei).

    trader_id: securities_trader_id, e.g. '9217' for 凱基-松山.
    Local cache: cache/twstock_broker_trader_<trader_id>/<YYYY-MM-DD>.parquet
    每天存全部股票完整資料，只 fetch 沒有的日期（90-day range chunks）。
    Returns long-format DataFrame indexed by (date, stock_id) with 'net' column.
    """
    _broker_gone('fetch_twstock_trader_flows')
    from datetime import date as _date

    end_dt   = _date.fromisoformat(end)   if end   else _date.today()
    start_dt = _date.fromisoformat(start)

    weekdays = [start_dt + timedelta(days=i)
                for i in range((end_dt - start_dt).days + 1)
                if (start_dt + timedelta(days=i)).weekday() < 5]

    _populate_trader_day_cache(trader_id, weekdays, headers,
                               rate_limit=rate_limit, period=period, max_retries=max_retries)

    frames = []
    for d in weekdays:
        path = _trader_day_cache_path(trader_id, d.isoformat())
        if not path.exists():
            continue
        df_day = _read_parquet(path)
        if df_day.empty or 'stock_id' not in df_day.columns:
            continue
        df_day = df_day.copy()
        df_day['net'] = df_day['buy'].astype(float) - df_day['sell'].astype(float)
        df_day['date'] = pd.to_datetime(d.isoformat())
        frames.append(df_day[['date', 'stock_id', 'net']])

    if not frames:
        return pd.DataFrame(columns=['date', 'stock_id', 'net']).set_index(['date', 'stock_id'])
    result = pd.concat(frames, ignore_index=True)
    return result.groupby(['date', 'stock_id'])['net'].sum().to_frame()


_TWSE_OPENAPI = 'https://openapi.twse.com.tw/v1'


def _twse_openapi(path):
    """One TWSE open-data JSON list (openapi.twse.com.tw). Keys are stripped: the feeds carry
    stray spaces in field names (t187ap04_L's 「主旨 」)."""
    _tw_market_public_gate()
    rows = _tw_public_get(f'{_TWSE_OPENAPI}/{path}', {}).json()
    if not isinstance(rows, list):
        raise TwPublicUnavailable(f'TWSE openapi {path}: not a list')
    return [{str(k).strip(): v for k, v in r.items()} for r in rows if isinstance(r, dict)]


def fetch_tw_announcements_public():
    """上市公司重大訊息 (TWSE open data t187ap04_L) — the latest publication day only, straight
    from TWSE, desktop only (BLAVE_AGENT_LOCAL=1; TwPublicUnavailable elsewhere). DataFrame,
    newest first: time (Taipei, tz-aware), stock_id, name, subject, clause (「第51款」),
    fact_date ('YYYY-MM-DD' or None). The long 說明 text is left out.
    attrs['source'] is the attribution line to keep with anything that shows it."""
    cols = ['time', 'stock_id', 'name', 'subject', 'clause', 'fact_date']
    out = []
    for r in _twse_openapi('opendata/t187ap04_L'):
        try:
            day = _roc_ymd(r.get('發言日期'))
            hms = str(r.get('發言時間') or '0').strip().zfill(6)
            t = day + pd.Timedelta(hours=int(hms[:2]), minutes=int(hms[2:4]), seconds=int(hms[4:6]))
        except (TypeError, ValueError):
            continue
        subject = ' '.join(str(r.get('主旨') or '').split())
        if not subject:
            continue
        try:
            fact = _roc_ymd(r.get('事實發生日')).strftime('%Y-%m-%d')
        except (TypeError, ValueError):
            fact = None
        out.append({'time': t.tz_localize('Asia/Taipei'), 'stock_id': str(r.get('公司代號') or '').strip(),
                    'name': str(r.get('公司名稱') or '').strip(), 'subject': subject,
                    'clause': str(r.get('符合條款') or '').strip(), 'fact_date': fact})
    df = pd.DataFrame(out, columns=cols).sort_values('time', ascending=False).reset_index(drop=True)
    df.attrs['source'] = _TWSE_OPENDATA_SOURCE_ZH
    return df


def fetch_twse_day_all_public():
    """Every TWSE-listed security's last trading day (TWSE open data STOCK_DAY_ALL), desktop
    only. DataFrame indexed by stock_id: name, value (成交金額, NTD), volume (股), close, change
    (points), trades; attrs['date'] ('YYYY-MM-DD'), attrs['source'] (attribution). ETFs and
    other listed securities are in it — the feed has no type column."""
    rows, day = [], None
    for r in _twse_openapi('exchangeReport/STOCK_DAY_ALL'):
        code = str(r.get('Code') or '').strip()
        if not code:
            continue
        day = day or r.get('Date')
        rows.append({'stock_id': code, 'name': str(r.get('Name') or '').strip(),
                     'value': _tw_num(r.get('TradeValue')), 'volume': _tw_num(r.get('TradeVolume')),
                     'close': _tw_num(r.get('ClosingPrice')), 'change': _tw_num(r.get('Change')),
                     'trades': _tw_num(r.get('Transaction'))})
    df = pd.DataFrame(rows, columns=['stock_id', 'name', 'value', 'volume', 'close', 'change', 'trades'])
    df = df.set_index('stock_id')
    df.attrs['date'] = _roc_ymd(day).strftime('%Y-%m-%d') if day else None
    df.attrs['source'] = _TWSE_OPENDATA_SOURCE_ZH
    return df


def _twse_common_day_all():
    """fetch_twse_day_all_public cut down to 4-digit codes not starting with 0 — the feed has no
    type column, and that rule drops ETFs (00xx), 特別股 (2881A) and every longer code.
    → (traded rows with change_pct added, count of kept codes with no close / change that day)."""
    df = fetch_twse_day_all_public()
    kept = df[[len(c) == 4 and c.isascii() and c.isdigit() and c[0] != '0' for c in df.index]]
    traded = kept[kept['close'].notna() & kept['change'].notna()].copy()
    prev = traded['close'] - traded['change']
    traded['change_pct'] = (traded['change'] / prev.where(prev > 0)) * 100
    traded.attrs = dict(df.attrs)
    return traded, len(kept) - len(traded)


def fetch_tw_breadth_public():
    """上市漲跌家數 of the last published session, counted from TWSE open data STOCK_DAY_ALL.
    Desktop only (TwPublicUnavailable on a cloud machine, before any request). dict: date
    ('YYYY-MM-DD'), up, down, flat, total (= up + down + flat), untraded, source (attribution).

    What it is not: 上櫃 is not in it (TWSE-listed only); it is the finished session, never
    intraday — compare `date` with the day you are describing, the feed keeps the previous
    session until TWSE publishes the new one; and it is our own count over 4-digit codes not
    starting with 0 (ETFs, 特別股 and longer codes dropped, 4-digit 存託憑證 kept), so it can differ from
    TWSE's official 漲跌家數. `change` is against TWSE's reference price. A kept code with no
    close or no change that day is `untraded`, never flat."""
    df, untraded = _twse_common_day_all()
    up, down = int((df['change'] > 0).sum()), int((df['change'] < 0).sum())
    return {'date': df.attrs.get('date'), 'up': up, 'down': down, 'flat': len(df) - up - down,
            'total': len(df), 'untraded': untraded, 'source': df.attrs.get('source')}


def fetch_tw_sector_breadth(headers):
    """上市各產業的漲跌家數與平均漲跌幅 — fetch_tw_breadth_public's rows grouped by the
    `industry_code` of fetch_twstock_list. Needs both: the desktop (TwPublicUnavailable on a
    cloud machine) and Blave data access for the stock list. DataFrame indexed by industry_code
    ('24'), best avg_change_pct first: name (twstock_industry_name), up, down, flat,
    avg_change_pct (percent; equal-weighted mean of each stock's change, NOT cap-weighted and
    not TWSE's 類股指數). attrs: date, source, unclassified (traded stocks the list gives no
    industry for — left out of every row). Same limits as fetch_tw_breadth_public: 上市 only,
    finished session, same code filter. An empty stock list → an empty frame."""
    df, _ = _twse_common_day_all()
    lst = fetch_twstock_list(headers)
    codes = lst['industry_code'].reindex(df.index) if 'industry_code' in lst else pd.Series(index=df.index, dtype=object)
    codes = codes.map(lambda c: None if c is None or c != c or not str(c).strip()
                      else (str(c).strip().zfill(2) if str(c).strip().isdigit() else str(c).strip()))
    g = df.assign(industry_code=codes, up=df['change'] > 0, down=df['change'] < 0,
                  flat=df['change'] == 0).dropna(subset=['industry_code']).groupby('industry_code')
    out = g[['up', 'down', 'flat']].sum().astype(int)
    out['avg_change_pct'] = g['change_pct'].mean()
    out.insert(0, 'name', [twstock_industry_name(c) for c in out.index])
    out = out.sort_values('avg_change_pct', ascending=False)
    out.attrs = {'date': df.attrs.get('date'), 'source': df.attrs.get('source'),
                 'unclassified': int(codes.isna().sum())}
    return out


def _roc_ymd(s):
    """民國 'YYYMMDD' ('1150925') → Timestamp 2026-09-25."""
    s = str(s).strip()
    if not s.isdigit() or len(s) not in (6, 7):
        raise ValueError(f'not a ROC yyyMMdd date: {s!r}')
    return pd.Timestamp(year=int(s[:-4]) + 1911, month=int(s[-4:-2]), day=int(s[-2:]))


_BINANCE_TICKER_24H = 'https://fapi.binance.com/fapi/v1/ticker/24hr'


def fetch_binance_ticker_24h():
    """Binance USDT-M perpetuals, rolling 24 h (public, no key, any machine). DataFrame indexed
    by symbol (BTCUSDT): last, change_pct (percent, +3.2 = +3.2 %), quote_volume (USDT), volume
    (base asset, rolling 24 h — the same unit as a daily kline's Volume).
    Only symbols ending in USDT; one request."""
    # A report brick, not a backtest: two tries, then the caller drops the table (a blocked region must
    # not stall every brief for minutes of backoff).
    rows = _binance_get(_BINANCE_TICKER_24H, {}, max_retries=2, timeout=15, max_wait=5).json()
    out = [{'symbol': r['symbol'], 'last': float(r['lastPrice']), 'change_pct': float(r['priceChangePercent']),
            'quote_volume': float(r['quoteVolume']), 'volume': float(r.get('volume') or 'nan')}
           for r in rows if isinstance(r, dict) and str(r.get('symbol', '')).endswith('USDT')]
    return pd.DataFrame(out, columns=['symbol', 'last', 'change_pct', 'quote_volume', 'volume']).set_index('symbol')


def fetch_news(headers, q=None, since=None, limit=None):
    """鉅亨 B2B news candidates via Blave (licensed; needs Blave data access like the paid
    series — DataAccessError without it). DataFrame newest first: id, title, published_at
    (unix s), source, tags (list), stocks (list). Titles and times only, no article text and
    no link: the licence covers the headline. `q` matches title / tags (whole word for
    Latin: SOL does not match Solidigm), `since` unix seconds. A down upstream is a 503
    (requests.HTTPError after retries), never an empty frame."""
    params = {}
    if q:
        params['q'] = q
    if since is not None:
        params['since'] = int(since)
    if limit is not None:
        params['limit'] = int(limit)
    # A report brick: give up in seconds (two tries, ~6 s of backoff) and let the brief go out
    # without the candidates, rather than hold every brief for two minutes while the source is down.
    r = _retry_get(f'{BASE}/studio/market/anue/news', headers=headers, params=params, timeout=10,
                   max_retries=2)
    data = r.json().get('data') or []
    return pd.DataFrame(data, columns=['id', 'title', 'published_at', 'source', 'tags', 'stocks'])


def fetch_economic_calendar(headers, start=None, end=None, countries=None,
                            max_priority=None, limit=None, lang='zh'):
    """總經事件行事曆（授權資料源）—— 事件時間、市場預期值、前值、實際值。

    **這是總經事件與其數字的唯一來源。** 任何「本週有什麼重要事件」「這個數據預期多少 /
    前值多少」的問題都用這支，不要自己上網搜、更不要憑記憶寫數字：實測 agent 自行搜尋會
    整張抄到內容農場的錯誤表格（把已公布的實際值當成預期值），沒抄到的欄位再用訓練資料
    填空，連「前值」這種唯一解的數字都會寫錯，也會把 A 指標的數字安到 B 指標上。
    查不到的欄位就說查不到，不要填。

    資料只涵蓋前後約五週（滾動窗口，非歷史庫）；超出範圍的區間回空 DataFrame，不是錯誤。

    start / end: 'YYYY-MM-DD' 台北日期，含頭含尾（省略 = 不限）。
    countries:   ISO 兩碼 list，如 ['US', 'CN', 'TW']（省略 = 全部）。
    max_priority: 只回 priority <= 此值。**priority 1 最重要、3 最不重要**（1 是非農、
                 利率決議這種級別）—— 所以「只要最重要的事件」是 max_priority=1，不是 3。
    limit:       筆數上限（依事件時間排序後截斷）。
    lang:        指標與國名的顯示語言，'zh'（預設）或 'en'。伺服器只換掉對照表裡有的
                 名稱，沒收錄的維持原本的中文，所以 'en' 會拿到中英混雜的結果。

    Returns DataFrame sorted by event time, one row per event:
      datetime      台北時間（time 為 null 的事件用當日 00:00）
      date / time   台北日期、'HH:MM'（部分事件沒有公布時間，time 為 None）
      country       ISO 兩碼 / country_name 中文國名
      subject       指標名稱；subject_title 是期別，如 '<7月>'、'<2季>'
      predict       市場預期（consensus）；未提供為 None
      last          前值
      real          實際值；尚未公布為 None
      unit          單位（'%'、'point'、'億USD' …）
      priority      1~3，1 最重要
    """
    params = {'lang': lang}
    if start:
        params['start'] = start
    if end:
        params['end'] = end
    if countries:
        params['country'] = ','.join(countries)
    if max_priority is not None:
        params['max_priority'] = max_priority
    if limit is not None:
        params['limit'] = limit

    r = _retry_get(f'{BASE}/studio/market/anue/economic_calendar',
                   headers=headers, params=params, timeout=60)
    payload = r.json()
    data = payload.get('data', []) if isinstance(payload, dict) else payload
    if not data:
        return pd.DataFrame(columns=['datetime', 'date', 'time', 'country', 'country_name',
                                     'subject_title', 'subject', 'predict', 'last', 'real',
                                     'unit', 'priority'])

    df = pd.DataFrame(data).rename(columns={
        'countryId': 'country', 'countryName': 'country_name', 'subjectTitle': 'subject_title',
    })
    # startDate 是事件當天（台北日期）的 epoch 秒；time 是台北時間的 'HH:MM'
    df['date'] = pd.to_datetime(df['startDate'], unit='s').dt.normalize()
    df['datetime'] = df['date'] + pd.to_timedelta(
        df['time'].fillna('00:00') + ':00'
    )
    # Re-apply the filters locally: this workspace and the API deploy on separate
    # schedules, so an older server silently ignores the query params and hands
    # back all ~1,400 rows. Filtering here keeps the contract true either way.
    if start:
        df = df[df['date'] >= pd.Timestamp(start)]
    if end:
        df = df[df['date'] <= pd.Timestamp(end)]
    if countries:
        wanted = {c.upper() for c in countries}
        df = df[df['country'].str.upper().isin(wanted)]
    if max_priority is not None:
        df = df[df['priority'] <= max_priority]  # 上游 1 最重要、3 最不重要

    cols = ['datetime', 'date', 'time', 'country', 'country_name', 'subject_title',
            'subject', 'predict', 'last', 'real', 'unit', 'priority']
    df = df[[c for c in cols if c in df.columns]].sort_values('datetime').reset_index(drop=True)
    return df.head(limit) if limit else df


# ── Crypto Fear & Greed index (alternative.me, free, no key) ──────────────────
# 資料來源:alternative.me — their API rules (https://alternative.me/crypto/fear-and-greed-index/,
# read 2026-09-24): "You must properly acknowledge the source of the data and prominently
# reference it accordingly. Commercial use is allowed as long as the attribution is given
# right next to the display of the data." A report or reply that shows the number carries
# the line; the frame carries it in attrs['source'].
_FNG_URL   = 'https://api.alternative.me/fng/'
_FNG_START = '2018-02-01'     # first row of the history (timestamp 1517443200)
_FNG_SOURCE = '資料來源:alternative.me (Crypto Fear & Greed Index)'


def _fetch_fear_greed_raw(start, end):
    """Rows from `start` on, in one request: `limit` = the days from start to today (0 = the
    whole history, when start is at or before the first row). Same throttle as the other
    key-free daily sources."""
    days = (datetime.utcnow().date() - datetime.strptime(start, '%Y-%m-%d').date()).days + 2
    limit = 0 if start <= _FNG_START else max(days, 1)
    r = _tw_public_get(_FNG_URL, {'limit': limit, 'format': 'json'})
    j = r.json()
    if (j.get('metadata') or {}).get('error'):
        raise RuntimeError(f"alternative.me fng: {j['metadata']['error']}")
    rows = j.get('data', [])
    if not rows:
        return pd.DataFrame(columns=['value', 'classification'])
    df = pd.DataFrame({
        'value': [float(x['value']) for x in rows],
        'classification': [str(x['value_classification']) for x in rows],
    }, index=pd.to_datetime([int(x['timestamp']) for x in rows], unit='s'))
    df.index.name = 'date'
    return df.sort_index()


def fetch_fear_greed(start=None, end=None):
    """Crypto Fear & Greed index, one row per UTC day (naive UTC midnight index, like
    fetch_kline '1d'): `value` 0–100 (0 = extreme fear) and `classification` (Extreme
    Fear / Fear / Neutral / Greed / Extreme Greed). History from 2018-02-01; start defaults
    to it. No key; monthly cache (past months once, the current month re-fetched).

    The row for day D is the index computed at D 00:00 UTC — the API's own countdown
    (time_until_update) points at the next 00:00 UTC — so it is a snapshot taken at the
    day's open, and align_feed / FEED_TIMING['fear_greed'] make it visible from D 01:00.
    attrs['source'] is the attribution line alternative.me's rules require next to the
    number; keep it in any report or reply that shows the value."""
    start = start or _FNG_START
    df = _extend_cache_monthly('fear_greed', {'src': 'alternative.me'}, _fetch_fear_greed_raw, start, end)
    df.attrs['source'] = _FNG_SOURCE
    return df


# ── US stock daily bars: Yahoo Finance ──────────────────────────
# Fetched on the user's own machine — the desktop app or their cloud machine — for the user's own
# use (data-onboarding canon §9). Yahoo's public v8 chart endpoint first, the yfinance package as
# the fallback where it is installed (the desktop installs it; without it a Yahoo failure ends the chain).
#
# Caliber, both sources: Yahoo's quote series is split-adjusted but not dividend-adjusted.
# Open/High/Low are scaled by adjclose / close and Close becomes adjclose; Volume stays as
# Yahoo has it — yfinance's own auto_adjust (yfinance/utils.py, 1.7.0) step for step, so a
# series reads the same whichever source served it.
#
# Cache: one parquet per (symbol, source) holding the whole history from ONE answer. Not the
# monthly layout: every split or dividend rescales all earlier bars, so months fetched on
# different days would sit on different factors. A snapshot is replaced whole, never merged;
# one request returns all of it (AAPL from 1980: 11.5k bars, 1.3 MB).
_YAHOO_CHART   = 'https://query1.finance.yahoo.com/v8/finance/chart/'
# Measured 2026-10-01 from a home connection: this UA → 200; requests' default UA and a
# desktop-Chrome UA sent over requests' own TLS → 429 every time.
_YAHOO_HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; blave-agent; +https://blave.org)'}
_YAHOO_LIMITER = _RateLimiter(1, 1.0)
_YAHOO_SESSION = None
_YAHOO_PERIOD1 = -2208988800          # 1900-01-01: from the first bar
_US_TZ         = 'America/New_York'
_US_PREFIX     = 'usstock_daily'
_US_RAW_COLS   = ['Open', 'High', 'Low', 'Close', 'AdjClose', 'Volume']
_US_SOURCE_ZH  = '資料來源:Yahoo Finance(僅供個人使用,可能失效或有誤)'
_US_SOURCE_EN  = 'Source: Yahoo Finance (personal use only; may be unavailable or wrong)'
PUBLIC_SOURCE_EN[_US_SOURCE_ZH] = _US_SOURCE_EN
_YF_CACHE_SET  = False
# Circuit breaker: once a source is still rate-limiting after its retries, the rest of this
# process skips it instead of asking again for every symbol of a universe (and lengthening the block).
_US_BLOCK_S    = 900
_US_BLOCKED    = {'yahoo': 0.0, 'yfinance': 0.0}

def _us_not_live(reason):
    return (f"This live tick may not fetch US stock data: {reason}. The position is left as it is. "
            f"Stop here and tell the user in one sentence: 這支美股策略不能自動下單:{reason}")


class UsStockUnavailable(RuntimeError):
    """US daily bars cannot be served here: a live tick that may not fetch them, or neither Yahoo
    nor yfinance answered. The message is written to be relayed to the user, not debugged."""


class UsStockNotHere(UsStockUnavailable):
    """This process may not fetch US data (a live tick the US rule refuses) — raised before any request."""


class UsStockNotFound(LookupError):
    """Yahoo has no such ticker (its 404 "No data found, symbol may be delisted") — yfinance
    asks the same Yahoo, so the chain stops here."""


# What differs between the markets served from Yahoo's daily chart. type: the meta
# instrumentType a new market's answer must carry (with exchangeTimezoneName == tz) — None for
# the US, whose answers are EQUITY / ETF / MUTUALFUND and whose recorded fixtures predate the check.
_US_MARKET = {'tz': _US_TZ, 'prefix': _US_PREFIX, 'feed': 'usstock_price', 'type': None,
              'what': 'US ticker', 'label': 'US', 'cache_sym': lambda s: s,
              'closed': lambda d: us_market_closed(d),
              'unavailable': UsStockUnavailable, 'not_found': UsStockNotFound}


def _us_live_tick():
    """A live tick, or a live lib.runner / wait_for_bar fetch under us_live_strategy — even inside
    a scheduled report (BLAVE_SCHEDULED_RUN=1): its run.py can call lib.runner.run on a picked
    strategy, and that run writes the state.json the reconciler trades."""
    if _US_LIVE is not None:
        return True
    return os.environ.get('BLAVE_MODE') == 'live' and os.environ.get('BLAVE_SCHEDULED_RUN') != '1'


_US_LIVE = None    # (strategy name, SYMBOL) while a live tick fetches under us_live_strategy()
_us_live_pass = 0  # >0 inside fetch_usstock_price once _us_live_gate let this live tick through


class us_live_strategy:
    """Scope naming the strategy a live tick fetches for (lib.runner, manager/wait_for_bar):
    the US gate (_us_live_gate) needs its SYMBOL and the venue it is routed to."""
    def __init__(self, name, symbol):
        self.scope = (name, symbol)

    def __enter__(self):
        global _US_LIVE
        self.prior, _US_LIVE = _US_LIVE, self.scope
        return self

    def __exit__(self, *exc):
        global _US_LIVE
        _US_LIVE = self.prior
        return False


def _us_request_gate():
    """Every function that sends a request to Yahoo calls this first, so no path — public or
    private — reaches Yahoo from a live trading tick unless fetch_usstock_price's _us_live_gate
    found it trading the stock's own perp. Desktop and cloud alike: a scheduled report runs with
    BLAVE_MODE=live but BLAVE_SCHEDULED_RUN=1, so it is not a tick unless it runs a strategy live."""
    if not _us_live_tick() or _us_live_pass:
        return
    raise UsStockNotHere(_us_not_live("美股資料只在對話、回測、報告,與綁在加密交易所的股票永續策略上用得到"))


def _us_routed_venues(name):
    """The venues the 下單設定 sends `name` to (lib.accounts.venues: each funded account's, else
    its `exchanges` route) — the UI mirror when it is valid, as lib.portfolio.load_portfolio_config
    reads it (not imported: lib.data stays out of the order-placing import closure,
    tests/check_sched_bash_guard.py); empty when unrouted."""
    from lib import accounts
    src = None
    try:
        ui = json.loads(_read_text(Path('manager/amounts.ui.json'), encoding='utf-8'))
        if isinstance(ui.get('amounts'), dict) and isinstance(ui.get('exchanges'), dict):
            src = ui
    except FileNotFoundError:
        pass
    except (ValueError, AttributeError):
        pass  # a malformed mirror is ignored, as load_portfolio_config does
    # any other OSError (still locked after the retries) raises: the config's routing may differ
    if src is None:
        try:
            src = json.loads(_read_text(Path('manager/portfolio_config.json'), encoding='utf-8'))
        except FileNotFoundError:
            return set()
    allocations = src.get('allocations')
    return accounts.venues(name, src.get('amounts') or {}, src.get('exchanges') or {},
                           allocations if isinstance(allocations, dict) else None)


def _us_live_gate(sym):
    """A live tick (desktop or cloud) may fetch `sym` only for a Type A strategy routed to a crypto
    exchange or paper whose SYMBOL is `sym`'s Binance stock perp (lib.stock_perps
    us_signal_refusal). UsStockNotHere with the reason otherwise; UsStockUnavailable when the
    routing or Binance's contract list cannot be read this round (the tick fails, the position
    stays). Whether the bound exchange lists that perp is the order's check
    (symbol_unavailable) and the save's, not this one's."""
    if _US_LIVE is None:
        raise UsStockNotHere(_us_not_live("這次執行沒有標明是哪一支策略,請更新 blave agent"))
    name, symbol = _US_LIVE
    try:
        venues = _us_routed_venues(name)
    except (OSError, ValueError, AttributeError) as e:
        raise UsStockUnavailable(f"{name}: the 下單設定 is unreadable this round ({type(e).__name__}) — "
                                 f"US bars not fetched, the position is left as it is") from e
    from lib import stock_perps, venue_traits
    if not venues:
        raise UsStockNotHere(_us_not_live(f"「{name}」還沒綁交易所"))
    venue_of = getattr(venue_traits, 'venue_of', None)
    if venue_of is None:   # an older venue_traits: one account per machine, or refuse
        if os.environ.get('BLAVE_ACCOUNT'):
            raise ImportError("lib/venue_traits.py predates exchange accounts")
        venue_of = lambda v: v  # noqa: E731
    if any(v != 'paper' and not venue_traits.get(venue_of(v), 'perp') for v in venues):
        raise UsStockNotHere(_us_not_live(f"「{name}」綁的是台灣期貨商,美股訊號只能下加密交易所的股票永續"))
    if symbol is None:
        raise UsStockNotHere(_us_not_live(f"「{name}」沒有單一 SYMBOL,投資組合(Type C)策略還不能用美股訊號下單"))
    try:
        why = stock_perps.us_signal_refusal(symbol, {sym})
    except requests.exceptions.ConnectionError as e:
        raise UsStockUnavailable(f"{name}: {e} — US bars not fetched, the position is left as it is") from e
    if why:
        raise UsStockNotHere(_us_not_live(f"「{name}」{why}"))


def _us_check_block(src):
    left = _US_BLOCKED[src] - time.time()
    if left > 0:
        raise UsStockUnavailable(f"{src} rate-limited this process; not asked again for {left / 60:.0f} min")


def _us_symbol(symbol):
    """'aapl' → 'AAPL', 'BRK.B' → 'BRK-B' (Yahoo's class-share spelling). ValueError naming the
    right fetcher for a Taiwan id, a currency pair or a Binance perp, and for anything that is not
    a ticker."""
    s = str(symbol or '').strip().upper()
    if s.endswith(('.SS', '.SZ')):
        raise ValueError(f"fetch_usstock_price: {symbol!r} is a Shanghai / Shenzhen A-share code — "
                         f"A-share daily bars are not offered")
    if re.fullmatch(r'[A-Z]{6}(=X)?', s):
        raise ValueError(f"fetch_usstock_price: {symbol!r} is a currency pair — use fetch_forex_price")
    if s[:1].isdigit():
        raise ValueError(f"fetch_usstock_price: {symbol!r} looks like a Taiwan stock id — "
                         f"use fetch_twstock_price")
    if s.endswith(('USDT', 'USDC')):
        raise ValueError(f"fetch_usstock_price: {symbol!r} is a Binance perp symbol — its own candles "
                         f"come from fetch_kline; for US daily bars pass the ticker ('NVDA')")
    s = s.replace('.', '-')
    if not re.fullmatch(r'[A-Z]{1,5}(-[A-Z]{1,2})?', s):
        raise ValueError(f"fetch_usstock_price: expects a US ticker as Yahoo spells it ('AAPL', "
                         f"'SPY', 'BRK-B'), got {symbol!r}; indices (^GSPC, ^IXIC) are not offered")
    return s


def _yahoo_session():
    """Yahoo's own session — and the live-tick gate every direct Yahoo request passes."""
    global _YAHOO_SESSION
    _us_request_gate()
    if _YAHOO_SESSION is None:
        _YAHOO_SESSION = requests.Session()
    return _YAHOO_SESSION


def _yahoo_get(url, params, tries=3):
    """One throttled GET at Yahoo on its own session, User-Agent and throttle — never the Taiwan
    sources' (_tw_public_get), whose requests stay exactly as they are. Timeouts, connection
    errors, 429 and 5xx are retried twice; the answer comes back unraised so a 404 can be read.
    A 429 that outlasts the retries opens the circuit breaker for the rest of the process. The
    live-tick gate is in _yahoo_session, which every request here goes through."""
    _us_check_block('yahoo')
    for attempt in range(tries):
        _YAHOO_LIMITER.acquire()
        try:
            r = _yahoo_session().get(url, params=params, headers=_YAHOO_HEADERS, timeout=30)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            if attempt == tries - 1:
                raise
            time.sleep(2 ** (attempt + 1))
            continue
        if (r.status_code == 429 or r.status_code >= 500) and attempt < tries - 1:
            time.sleep(2 ** (attempt + 1))
            continue
        if r.status_code == 429:
            _US_BLOCKED['yahoo'] = time.time() + _US_BLOCK_S
            raise UsStockUnavailable(f'Yahoo answered 429 (rate-limited) {tries} times; '
                                     f'not asked again for {_US_BLOCK_S // 60} min')
        return r


def _us_empty():
    return pd.DataFrame(columns=_US_RAW_COLS, index=pd.DatetimeIndex([], name='date'), dtype=float)


def _us_tidy(df):
    """Raw frame → floats on naive New York dates, one row a day, slots without a close dropped
    (Yahoo pads non-trading slots with nulls)."""
    df = df.astype(float)
    df.index.name = 'date'
    df = df[df['Close'].notna()]
    return df[~df.index.duplicated(keep='last')].sort_index()


def _yahoo_chart(sym, mk):
    """One v8 chart answer for `sym` → its result dict (meta, timestamp, indicators), raising
    the market's NotFound / Unavailable."""
    r = _yahoo_get(_YAHOO_CHART + sym, {'interval': '1d', 'events': 'div,splits',
                                        'period1': _YAHOO_PERIOD1, 'period2': int(time.time()) + 86400})
    try:
        j = r.json()
    except ValueError:
        j = {}
    err = (j.get('chart') or {}).get('error') or {}
    if r.status_code == 404 and err.get('code') == 'Not Found':
        raise mk['not_found'](f"Yahoo has no {mk['what']} {sym!r} ({err.get('description')}) — "
                              f"check the symbol with the user")
    r.raise_for_status()
    if err:
        raise mk['unavailable'](f"Yahoo chart {sym}: {err.get('code')} {str(err.get('description'))[:120]}")
    res = ((j.get('chart') or {}).get('result') or [None])[0] or {}
    if not res.get('timestamp'):
        # a ticker Yahoo does not have is a 404 (above); 200 with nothing in it is a soft block or
        # a glitch, and caching it would serve an empty history until the next bar is final
        raise mk['unavailable'](f'Yahoo chart {sym}: 200 with no bars')
    if mk['type']:
        meta = res.get('meta') or {}
        got = (meta.get('instrumentType'), meta.get('exchangeTimezoneName'))
        if got != (mk['type'], mk['tz']):
            raise mk['unavailable'](f"Yahoo chart {sym}: instrumentType / exchangeTimezoneName are {got}, "
                                    f"not {(mk['type'], mk['tz'])} — not served")
    return res


def _fetch_usstock_yahoo_raw(sym):
    """The whole daily history in one v8 chart answer → _US_RAW_COLS."""
    res = _yahoo_chart(sym, _US_MARKET)
    ind = res.get('indicators') or {}
    q = (ind.get('quote') or [{}])[0] or {}
    adj = ((ind.get('adjclose') or [{}])[0] or {}).get('adjclose')
    if adj is None:
        # without it the caliber cannot be reached — never hand back half-adjusted bars
        raise UsStockUnavailable(f'Yahoo chart {sym}: the answer has no adjclose series')
    idx = pd.to_datetime(res['timestamp'], unit='s', utc=True).tz_convert(_US_TZ).tz_localize(None).normalize()
    return _us_tidy(pd.DataFrame({'Open': q.get('open'), 'High': q.get('high'), 'Low': q.get('low'),
                                  'Close': q.get('close'), 'AdjClose': adj,
                                  'Volume': q.get('volume')}, index=idx))


def _fetch_usstock_yfinance_raw(sym):
    """Same frame from yfinance (Chrome-impersonating TLS via curl_cffi), auto_adjust=False so
    the one adjustment below applies to both sources."""
    global _YF_CACHE_SET
    _us_request_gate()
    _us_check_block('yfinance')
    try:
        import yfinance as yf
    except ImportError as e:
        raise UsStockUnavailable('the yfinance package is not installed here') from e
    if not _YF_CACHE_SET:
        (_CACHE_DIR / 'yfinance').mkdir(parents=True, exist_ok=True)
        yf.set_tz_cache_location(str(_CACHE_DIR / 'yfinance'))   # its timezone/cookie db stays in the workspace
        cfg = getattr(yf, 'config', None)
        if cfg is not None:
            cfg.debug.hide_exceptions = False   # raise instead of logging (raise_errors= is deprecated)
        _YF_CACHE_SET = True
    _YAHOO_LIMITER.acquire()
    try:
        h = yf.Ticker(sym).history(period='max', interval='1d', auto_adjust=False, actions=True)
    except Exception as e:
        if type(e).__name__ == 'YFRateLimitError':
            _US_BLOCKED['yfinance'] = time.time() + _US_BLOCK_S
        raise
    if h is None or h.empty:
        raise UsStockUnavailable(f'yfinance {sym}: no bars')
    div = h['Dividends'] if 'Dividends' in h.columns else pd.Series(0.0, index=h.index)
    # yfinance fills a missing adjclose with Close (yfinance/utils.py parse_quotes): with a dividend
    # after the first bar, Adj Close equal to Close on every bar is that fill, not an adjustment
    if bool((div.iloc[1:] > 0).any()) and bool((h['Adj Close'] == h['Close']).all()):
        raise UsStockUnavailable(f'yfinance {sym}: the answer has no adjclose series (Adj Close is Close)')
    idx = pd.DatetimeIndex(h.index)
    idx = (idx.tz_convert(_US_TZ).tz_localize(None) if idx.tz is not None else idx).normalize()
    return _us_tidy(pd.DataFrame({'Open': h['Open'].to_numpy(), 'High': h['High'].to_numpy(),
                                  'Low': h['Low'].to_numpy(), 'Close': h['Close'].to_numpy(),
                                  'AdjClose': h['Adj Close'].to_numpy(),
                                  'Volume': h['Volume'].to_numpy()}, index=idx))


def _us_adjust(raw):
    """yfinance's auto_adjust on a raw frame: Open/High/Low × adjclose/close, Close = adjclose,
    Volume untouched."""
    ratio = raw['AdjClose'] / raw['Close']
    out = pd.DataFrame({c: raw[c] * ratio for c in ('Open', 'High', 'Low')}, index=raw.index)
    out['Close'] = raw['AdjClose']
    out['Volume'] = raw['Volume']
    return out


def _final_at(days, mk):
    """Naive exchange-zone dates → when each day's bar is final (FEED_TIMING[mk['feed']])."""
    return FEED_TIMING[mk['feed']]['available'](pd.DatetimeIndex(days).tz_localize(mk['tz']))


def _us_final_at(days):
    """Naive New York dates → when each day's bar is final (FEED_TIMING['usstock_price'])."""
    return _final_at(days, _US_MARKET)


# NYSE full-day closures outside the rule table below (national days of mourning, storms).
_NYSE_SPECIAL_CLOSED = ('2001-09-11', '2001-09-12', '2001-09-13', '2001-09-14', '2004-06-11',
                        '2007-01-02', '2012-10-29', '2012-10-30', '2018-12-05', '2025-01-09')


def us_market_closed(day):
    """True when NYSE does not trade on `day` (a date): weekends, its holiday rules (NYSE Rule
    7.2: New Year's Day — not moved back to a Friday — MLK Day, Washington's Birthday, Good
    Friday, Memorial Day, Juneteenth from 2022, Independence Day, Labor Day, Thanksgiving,
    Christmas; a Saturday holiday closes the Friday before, a Sunday one the Monday after) and
    _NYSE_SPECIAL_CLOSED. Not the federal calendar (_us_fed_closed_days): Columbus and Veterans
    Day trade. A closure announced later (a new day of mourning) reads as open."""
    d = pd.Timestamp(day).normalize()
    if d.dayofweek >= 5:
        return True
    if d.strftime('%Y-%m-%d') in _NYSE_SPECIAL_CLOSED:
        return True
    from pandas.tseries.holiday import (AbstractHolidayCalendar, GoodFriday, Holiday,
                                        USLaborDay, USMartinLutherKingJr, USMemorialDay,
                                        USPresidentsDay, USThanksgivingDay, nearest_workday,
                                        sunday_to_monday)

    class _Nyse(AbstractHolidayCalendar):
        rules = [Holiday('NewYear', month=1, day=1, observance=sunday_to_monday),
                 USMartinLutherKingJr, USPresidentsDay, GoodFriday, USMemorialDay,
                 Holiday('Juneteenth', month=6, day=19, start_date='2022-01-01',
                         observance=nearest_workday),
                 Holiday('Independence', month=7, day=4, observance=nearest_workday),
                 USLaborDay, USThanksgivingDay,
                 Holiday('Christmas', month=12, day=25, observance=nearest_workday)]
    return d in _Nyse().holidays(d - pd.Timedelta(days=3), d + pd.Timedelta(days=3))


def _published(df, now, mk):
    """Rows whose bar is final by `now`: Yahoo hands today's bar back while the session is still
    open, and a half session must reach neither the cache nor a backtest."""
    if df.empty:
        return df
    return df[np.asarray(_final_at(df.index, mk) <= now)]


def _us_published(df, now):
    return _published(df, now, _US_MARKET)


# A snapshot missing the latest final bar the request covers is asked again at most this often:
# Yahoo's first answer after the bar is due can still lack it (a day the exchange did trade).
_YAHOO_RECHECK = pd.Timedelta(hours=1)
_YAHOO_RECENT = pd.Timedelta(days=7)


def _stale(fetched_at, end, now, mk, last=None):
    """True when a snapshot taken at `fetched_at` may lack a bar the request covers: the latest
    weekday on or before min(end, exchange-zone today) whose bar is final by `now` became final
    after the snapshot — or, when the snapshot's `last` bar is older than that day and the
    market traded it (mk['closed']) within the last _YAHOO_RECENT, the snapshot is _YAHOO_RECHECK
    old (an old `end` past a delisted ticker's last bar is not a missing bar). A holiday the closed
    rule does not know costs one refetch per _YAHOO_RECHECK that day."""
    today = now.tz_convert(mk['tz']).tz_localize(None).normalize()
    day = today
    if end:
        day = min(day, pd.Timestamp(end))
    for _ in range(7):
        if day.dayofweek < 5:
            final = _final_at([day], mk)[0]
            if final <= now:
                if final > fetched_at:
                    return True
                return (last is not None and pd.Timestamp(last) < day and today - day <= _YAHOO_RECENT
                        and not mk['closed'](day) and now - fetched_at >= _YAHOO_RECHECK)
        day -= pd.Timedelta(days=1)
    return False


def _us_stale(fetched_at, end, now, last=None):
    return _stale(fetched_at, end, now, _US_MARKET, last)


def _yahoo_cache_read(prefix, sym, src):
    """(snapshot, fetched_at, meta) — (None, None, {}) when absent or unreadable."""
    path = _single_path(prefix, {'symbol': sym, 'src': src})
    try:
        meta = json.loads((_read_schema(path).metadata or {})[_META_KEY])
        return _read_parquet(path), pd.Timestamp(meta['fetched_at'], tz='UTC'), meta
    except Exception:
        return None, None, {}


def _us_cache_read(sym, src):
    df, fetched_at, _ = _yahoo_cache_read(_US_PREFIX, sym, src)
    return df, fetched_at


def _yahoo_merge(new, old):
    """(snapshot to keep, ⚠️ text or None) for a fresh answer `new` against the cached `old`.
    An answer that starts later than the cache (a truncated history no empty / no-adjclose / 404
    check catches) keeps the cached bars before its first one, rescaled onto its factors at the
    median ratio over the shared days (split: OHLC and Volume; dividend: AdjClose — one revised
    day cannot shift the seam), and takes everything else —
    newer bars included — from `new`. When the shared days disagree after that (the ticker now
    names something else) or there are none, `new` replaces the cache as before."""
    if old is None or old.empty or new.empty or new.index[0] <= old.index[0]:
        return new, None
    shared = new.index.intersection(old.index)
    if not len(shared):
        return new, f"starts {new.index[0].date()}, after every cached bar — it replaces the cache"
    s = float((new.loc[shared, 'Close'] / old.loc[shared, 'Close']).median())
    prices = [c for c in ('Open', 'High', 'Low', 'Close') if c in old.columns]
    head = old.copy()
    head[prices] = head[prices] * s
    if 'Volume' in head.columns:
        head['Volume'] = head['Volume'] / s
    if 'AdjClose' in head.columns:
        head['AdjClose'] = head['AdjClose'] * float((new.loc[shared, 'AdjClose'] / old.loc[shared, 'AdjClose']).median())
    if not ((head.loc[shared, 'Close'] / new.loc[shared, 'Close'] - 1).abs() < 0.01).mean() >= 0.99:
        return new, (f"starts {new.index[0].date()} and disagrees with the cached bars on the days both "
                     f"hold — it replaces the cache")
    head = head[head.index < new.index[0]]
    return (pd.concat([head, new]).sort_index(),
            f"starts {new.index[0].date()}, the cached one {old.index[0].date()} — the {len(head)} earlier "
            f"cached bars are kept")


def _yahoo_daily(sym, end, mk, sources):
    """Raw snapshot for `sym` from the first of `sources` ((src, label, fetch), read at call time
    so a test can replace a fetcher) that can serve it, cached or fetched, with attrs['source']
    naming it and attrs['null_days'] the dates whose null close was dropped (forex). Each call
    answers from ONE source's snapshot."""
    now = pd.Timestamp.now(tz='UTC')
    failed = []
    for i, (src, label, fetch) in enumerate(sources):
        key = {'symbol': mk['cache_sym'](sym), 'src': src}
        df, fetched_at, meta = _yahoo_cache_read(mk['prefix'], key['symbol'], src)
        if df is None or _stale(fetched_at, end, now, mk, df.index.max() if len(df) else None):
            try:
                new = _published(fetch(sym), now, mk)
            except mk['not_found']:
                raise
            except Exception as e:
                failed.append(f'{label}: {type(e).__name__}: {str(e)[:120]}')
                print(f"  ⚠️  {sym} daily bars: {failed[-1]} — "
                      + (f'trying {sources[i + 1][1]}' if i + 1 < len(sources) else 'no source left'))
                continue
            null_days = new.attrs.get('null_days')
            merged, why = _yahoo_merge(new, df)
            if why:
                print(f"  ⚠️  {sym} daily bars: {label}'s answer {why}")
            if merged is not new:
                null_days = None if null_days is None else sorted(
                    {d for d in meta.get('null_days') or () if pd.Timestamp(d) < new.index[0]} | set(null_days))
                new = merged
            meta = {'fetched_at': now.strftime(_META_TS_FMT)}
            if null_days is not None:
                meta['null_days'] = list(null_days)
            _write_single(mk['prefix'], key, new, meta)
            df = new
        df.attrs['source'] = label
        df.attrs['null_days'] = list(meta.get('null_days') or [])
        logging.info('%s daily bars served by %s', sym, label)
        return df
    raise mk['unavailable'](f"{sym}: no {mk['label']} daily bars this time — {'; '.join(failed)}")


def _usstock_daily(sym, end):
    """Raw snapshot for `sym` from the first source that can serve it, cached or fetched, with
    attrs['source'] naming it. Each call answers from ONE source's snapshot."""
    _us_request_gate()
    return _yahoo_daily(sym, end, _US_MARKET, (('yahoo', 'Yahoo', _fetch_usstock_yahoo_raw),
                                               ('yfinance', 'yfinance', _fetch_usstock_yfinance_raw)))


def fetch_usstock_price(symbol, start, end, headers=None):
    """US stock / ETF daily bars, split- and dividend-adjusted. Returns Open/High/Low/Close/Volume
    on naive New York trading dates (bar_tz='America/New_York' for align_feed).

    `symbol` is the ticker as Yahoo spells it ('AAPL', 'SPY', 'BRK-B'; 'BRK.B' is accepted).
    Prices: Open/High/Low × adjclose/close, Close = adjclose — yfinance's auto_adjust=True — so
    returns across splits and dividends are real; the level of old bars is NOT what was quoted
    then. Volume is Yahoo's (split-adjusted, never dividend-scaled).

    Desktop app and cloud machine alike: fetched from Yahoo Finance's public chart endpoint, then
    the yfinance package where it is installed. A live tick fetches it only for a Type A
    strategy routed to a crypto exchange (or paper) whose SYMBOL is this ticker's Binance stock
    perp, NVDA → 'NVDAUSDT' (_us_live_gate). `headers` is accepted for a uniform fetch_data
    signature and never sent. A day's bar appears from 17:00 New York time
    (FEED_TIMING['usstock_price']). df.attrs['source'] = 'Yahoo' or 'yfinance'; a report or
    reply that shows these numbers carries _US_SOURCE_ZH (personal use only, may be wrong).
    Raises UsStockNotFound for a ticker Yahoo does not have."""
    sym = _us_symbol(symbol)
    datetime.strptime(start, '%Y-%m-%d')
    if end:
        datetime.strptime(end, '%Y-%m-%d')
    global _us_live_pass
    if _us_live_tick():
        _us_live_gate(sym)
        _us_live_pass += 1
        try:
            raw = _usstock_daily(sym, end)
        finally:
            _us_live_pass -= 1
    else:
        raw = _usstock_daily(sym, end)
    df = _us_adjust(raw)
    keep = df.index >= pd.Timestamp(start)
    if end:
        keep &= df.index < pd.Timestamp(end) + pd.Timedelta(days=1)
    df = _sanity_check_ohlc(df[keep], f'{sym} usstock price')
    df.attrs['source'] = raw.attrs['source']
    return df


# ── Forex daily bars: Yahoo Finance ─────────────────────────────────────────────
# Same endpoint, throttle, circuit breaker and caching as the US bars above, on the user's own
# machine (desktop and cloud alike, data-onboarding canon §9). Backtest only: no supported venue
# trades a currency pair, so a live tick never fetches it (ForexNotHere) and the save refuses
# any strategy that calls it (runtime command_listener FX_NO_LIVE). No yfinance fallback: its
# history() normalizes today's running bar to 00:00, so the running bar cannot be told apart.
#
# Measured 2026-11-30 (EURUSD=X, USDJPY=X, USDTWD=X, full history against 30 days of 1h bars):
# a day's bar is stamped 00:00 Europe/London (23:00 UTC under BST) and today's running bar
# carries the current time instead; High / Low span that London day to a few bp, but from 2011
# the daily `close` is within a few bp of the same bar's open (97–100 % of bars, |close − open|
# under a tenth of the range) — a 00:00 print, not the day's last. The next bar's Open sits from
# the day's last 1h close a median 2.5 bp (EURUSD) / 1.9 bp (USDJPY) Monday–Thursday, p90 7–10 bp,
# EURUSD's daily and hourly series also carrying a ~2.6 pip fixed offset (independent review,
# 2026-11-30). So Close here is the next bar's Open, never an intraday bar: the bar runs 00:00 →
# 00:00 London, and the last day in an answer (no next Open yet) is left out. Friday's Close is
# Monday's open, so the weekend gap is Friday's. No Volume (Yahoo's is 0 throughout), no adjustment.
_FX_TZ     = 'Europe/London'
_FX_PREFIX = 'forex_daily'


class ForexUnavailable(RuntimeError):
    """Forex daily bars cannot be served here: Yahoo did not answer, or answered something that
    is not a London-stamped currency series. Relayed to the user, not debugged."""


class ForexNotHere(ForexUnavailable):
    """A live tick asked for forex bars — forex is backtest-only; raised before any request."""


class ForexNotFound(LookupError):
    """Yahoo has no such currency pair (its 404)."""


_FX_MARKET = {'tz': _FX_TZ, 'prefix': _FX_PREFIX, 'feed': 'forex_price', 'type': 'CURRENCY',
              'what': 'currency pair', 'label': 'forex', 'cache_sym': lambda s: s[:6],
              'closed': lambda d: False, 'unavailable': ForexUnavailable, 'not_found': ForexNotFound}


def _fx_refuse_live():
    if _us_live_tick():
        raise ForexNotHere("This live tick may not fetch forex data: forex is backtest-only, no venue "
                           "trades it. The position is left as it is. Stop here and tell the user in one "
                           "sentence: 這支策略用到外匯日線,外匯目前只能回測,不能自動下單")


def _fx_symbol(pair):
    """'eurusd' / 'EURUSD' → 'EURUSD=X'. ValueError for any other spelling."""
    s = str(pair or '').strip().upper()
    if re.fullmatch(r'[A-Z]{6}', s):
        s += '=X'
    if not re.fullmatch(r'[A-Z]{6}=X', s) or s[:3] == s[3:6]:
        raise ValueError(f"fetch_forex_price: expects a currency pair as Yahoo spells it ('EURUSD=X', "
                         f"'USDJPY=X'; 'EURUSD' is accepted), got {pair!r}")
    return s


def _fetch_forex_yahoo_raw(sym):
    """The whole daily history in one v8 chart answer → Open/High/Low/Close on naive London
    dates, Close = the next bar's Open (header above); attrs['null_days'] = the dates dropped:
    those Yahoo answered with no prices, and those whose next weekday has none (no Close). The
    last day has no next Open yet and is left out, uncounted."""
    res = _yahoo_chart(sym, _FX_MARKET)
    q = ((res.get('indicators') or {}).get('quote') or [{}])[0] or {}
    local = pd.to_datetime(res['timestamp'], unit='s', utc=True).tz_convert(_FX_TZ)
    df = pd.DataFrame({'Open': q.get('open'), 'High': q.get('high'), 'Low': q.get('low'),
                       'Close': q.get('close')}, index=local).astype(float)
    dates = local.normalize()
    first = df['Open'].groupby(dates).first()
    days = first.index
    # Close is the next weekday's first Open, only when that weekday is the next row and has
    # prices: the bar is published at that weekday's 01:00 (_fx_available). A day before an empty
    # one (25 Dec, Good Friday) has no such Open — dropped and counted, never closed at a later one
    nxt_day = pd.Series(days, index=days).shift(-1)
    due = pd.Series(_fx_available(days).normalize(), index=days)
    ok = (nxt_day == due) & first.shift(-1).notna()
    close = first.shift(-1).where(ok)
    df['Close'] = close.reindex(dates).to_numpy()
    df['Close'] = df['Close'].where(df['Open'].notna())
    unclosed = {str(d.date()) for d in days[:-1][first.notna().to_numpy()[:-1] & ~ok.to_numpy()[:-1]]}
    # Yahoo's daily High / Low miss that next Open on ~1 bar in 4 (median by 11 bp, 2026-11-30): widened to hold it here, as _sanity_check_ohlc would, without its ⚠️ on every fetch
    df['High'] = df[['High', 'Open', 'Close']].max(axis=1, skipna=False)
    df['Low'] = df[['Low', 'Open', 'Close']].min(axis=1, skipna=False)
    day = local == local.normalize()   # filter first: the running bar's date is a day's own date
    df = df[day]
    null_days = sorted({str(d.date()) for d in df.index[df['Open'].isna()]} | unclosed)
    df.index = df.index.tz_localize(None)
    out = _us_tidy(df)
    out.attrs['null_days'] = null_days
    return out


def _forex_daily(sym, end):
    _fx_refuse_live()
    return _yahoo_daily(sym, end, _FX_MARKET, (('yahoo', 'Yahoo', _fetch_forex_yahoo_raw),))


def fetch_forex_price(pair, start, end, headers=None):
    """Forex daily bars, BACKTEST ONLY. Returns Open/High/Low/Close (no Volume — Yahoo has none
    for currencies) on naive London dates (bar_tz='Europe/London' for align_feed).

    `pair` is Yahoo's spelling, 'EURUSD=X' ('EURUSD' is accepted); the price is the quote currency
    per unit of the base (USDJPY=X: yen per dollar). A bar runs 00:00 → 00:00 London — not the
    17:00 New York cut most FX charts use, so its levels will not match those charts. Close is
    the next weekday's Open (Yahoo's own daily close is a 00:00 print), so a day's bar appears at
    01:00 London on the next weekday (FEED_TIMING['forex_price']). Days Yahoo has no prices for,
    and the day before each (no next-weekday Open), are dropped, never filled; attrs['dropped_rows'] counts them in the window, with a ⚠️ line
    over 1 %.

    Desktop app and cloud machine alike, from Yahoo Finance's public chart endpoint (no
    fallback). A live tick never fetches it (ForexNotHere): no venue trades a currency pair, so
    a strategy calling this cannot be saved to 下單設定, as a filter on another market
    included. `headers` is accepted for a uniform fetch_data signature and never sent.
    df.attrs['source'] is the attribution line a reply or report showing these numbers carries.
    Raises ForexNotFound for a pair Yahoo does not have."""
    sym = _fx_symbol(pair)
    datetime.strptime(start, '%Y-%m-%d')
    if end:
        datetime.strptime(end, '%Y-%m-%d')
    raw = _forex_daily(sym, end)
    lo = pd.Timestamp(start)
    hi = pd.Timestamp(end) + pd.Timedelta(days=1) if end else None
    keep = raw.index >= lo
    if hi is not None:
        keep &= raw.index < hi
    df = _sanity_check_ohlc(raw.loc[keep, ['Open', 'High', 'Low', 'Close']], f'{sym} forex price')
    gone = [d for d in raw.attrs.get('null_days') or ()
            if pd.Timestamp(d) >= lo and (hi is None or pd.Timestamp(d) < hi)]
    df.attrs = {'source': _US_SOURCE_ZH, 'dropped_rows': len(gone)}
    if gone and len(gone) > 0.01 * (len(gone) + len(df)):
        print(f"  ⚠️  {sym}: {len(gone)} of {len(gone) + len(df)} weekdays "
              f"({len(gone) / (len(gone) + len(df)):.1%}) have no prices on Yahoo and were dropped, "
              f"not filled — last {gone[-1]}")
    return df


# ── Publication-time alignment for non-price feeds ────────────────────────────
# A feed row is stamped with the period it DESCRIBES (三大法人 for trading day D is stamped
# D 00:00; a Blave alpha row is stamped with its bucket's open). What a bar may use is what
# had been PUBLISHED by that bar's close. align_feed() re-stamps each row with its
# availability time from FEED_TIMING and attaches to every bar the latest row available by
# the bar's close (label + interval). Live (inside live_feeds()), a bar whose due row has
# not landed raises FeedNotPublished instead of quietly using the previous value; in a
# backtest those trailing bars are trimmed.
#
# Each time is the LATER of the official publication and the moment Blave serves it: the
# api caches most TW daily endpoints for 5 minutes (REDIS_TTL = 300), and the FinMind
# fundamental endpoints (_get_fundamental: 月營收, 財報, 外資持股) per UTC day — a copy
# fetched before the evening publish is served until the api's UTC date rolls over, 08:00
# Taipei the next day. The one remaining 待確認 per entry is named in its basis; those keep
# a conservative (late) time — never tighten one without a source.

_FINMIND_CHIP = 'https://finmind.github.io/tutor/TaiwanMarket/Chip/'
_FINMIND_FUND = 'https://finmind.github.io/tutor/TaiwanMarket/Fundamental/'
_FINMIND_TECH = 'https://finmind.github.io/tutor/TaiwanMarket/Technical/'
_FINMIND_DERIV = 'https://finmind.github.io/tutor/TaiwanMarket/Derivative/'
_TWSE_ESHOP = 'https://eshop.twse.com.tw/zh/product/detail/'
_FSC_FIN_RULES = 'https://law.fsc.gov.tw/LawContent.aspx?id=GL000593'
_API_CACHE = pd.Timedelta(minutes=5)          # api REDIS_TTL = 300 on the TW daily endpoints


def _same_day_at(hour, minute=0):
    """Daily row stamped with its trading date → that date at HH:MM (feed tz)."""
    return lambda stamps: stamps.normalize() + pd.Timedelta(hours=hour, minutes=minute)


def _next_day_at(hour, minute=0):
    return lambda stamps: stamps.normalize() + pd.Timedelta(days=1, hours=hour, minutes=minute)


def _next_day_start(stamps):
    return stamps.normalize() + pd.Timedelta(days=1)


def _taifex_open_data_out(stamps):
    return stamps.normalize() + _TAIFEX_OPEN_DATA_LAG


# align_feed calendars that are "the weekdays the bars span" → the ⚠️ wording for a weekday without a row
_WEEKDAY_CALENDARS = {
    'us_trading_days': "no US row for weekday(s) {names}: most likely a US market holiday (align_feed "
                       "does not apply the NYSE calendar), else a day missing from the data",
    'fx_weekdays': "no forex row for weekday(s) {names}: Yahoo has no prices that day, or none the next "
                   "weekday to close it (25 Dec, 1 Jan, Good Friday, Easter Monday and the days before them)",
}


def _fx_available(stamps):
    """Forex day D (London) → 01:00 London on the next weekday (Friday → Monday)."""
    d = stamps.tz_convert(_FX_TZ).tz_localize(None).normalize()
    step = np.where(d.dayofweek == 4, 3, np.where(d.dayofweek == 5, 2, 1))
    return (d + pd.to_timedelta(step, unit='D') + pd.Timedelta(hours=1)).tz_localize(_FX_TZ)


def _after_own_period(stamps, period):
    return stamps + period


def _weekday_on_or_after(days):
    """Saturday / Sunday → the following Monday (FinMind's fundamental refresh is weekdays)."""
    return days + pd.to_timedelta(np.where(days.dayofweek == 5, 2, np.where(days.dayofweek == 6, 1, 0)),
                                  unit='D')


def _revenue_available(stamps, due_day=10):
    """FinMind TaiwanStockMonthRevenue stamps March revenue 2019-04-01 (the month it is filed
    in). Filed by the `due_day` (證券交易法 §36: the 10th; 保險業 the 15th from FY2026, see
    _revenue_available_insurance) → FinMind refreshes weekdays 18:00 → the api's UTC-day
    cache serves it from 08:00 Taipei the next day."""
    due = stamps.normalize() - pd.to_timedelta(stamps.day - due_day, unit='D')
    return _weekday_on_or_after(due) + pd.Timedelta(days=1, hours=8)


def _revenue_available_insurance(stamps):
    """公開發行公司財務報告及營運情形公告申報特殊適用範圍辦法 §3(5): 保險業 may file monthly
    revenue by the 15th from FY 115 (2026) on — January 2026 revenue is stamped 2026-02-01."""
    from_2026 = stamps.tz_localize(None) >= pd.Timestamp('2026-02-01') if stamps.tz is not None \
        else stamps >= pd.Timestamp('2026-02-01')
    return _revenue_available(stamps, 15).where(from_2026, _revenue_available(stamps, 10))


def _quarterly_report_available(stamps, q2_deadline=(8, 14)):
    """Filing deadlines (證券交易法 §36): Q1/Q3 45 days after quarter end (5/15, 11/14), Q2
    8/14 (金融控股·銀行·證券·期貨·保險 listed issuers: 8/31, see
    _quarterly_report_available_finance), annual 3/31. FinMind then serves it; the api's
    UTC-day cache → 08:00 Taipei the day after the deadline. Keyed on the stamp's quarter,
    so it holds whether the row is stamped at quarter start or end."""
    q, y = stamps.quarter, stamps.year
    month = np.select([q == 1, q == 2, q == 3], [5, q2_deadline[0], 11], 3)
    day = np.select([q == 1, q == 2, q == 3], [15, q2_deadline[1], 14], 31)
    year = np.where(q == 4, y + 1, y)
    deadline = pd.DatetimeIndex(pd.to_datetime({'year': year, 'month': month, 'day': day}))
    return deadline.tz_localize(stamps.tz) + pd.Timedelta(days=1, hours=8)


def _quarterly_report_available_finance(stamps):
    return _quarterly_report_available(stamps, q2_deadline=(8, 31))


# CFTC COT releases moved by a government shutdown: report date → publication date (15:30 ET).
# 2018-19: CFTC Release 7864-19 — the 2018-12-24 report on 2019-02-01, then one report every
# Tuesday and Friday until current (the 2019-03-05 report came out on its normal Friday, 03-08).
# 2025: CFTC Release 9138-25, revised schedule. Some 2025 reports actually came out earlier than
# this schedule; the later date is kept.
_COT_SHUTDOWN_RELEASES = {
    '2018-12-24': '2019-02-01', '2018-12-31': '2019-02-05', '2019-01-08': '2019-02-08',
    '2019-01-15': '2019-02-12', '2019-01-22': '2019-02-15', '2019-01-29': '2019-02-19',
    '2019-02-05': '2019-02-22', '2019-02-12': '2019-02-26', '2019-02-19': '2019-03-01',
    '2019-02-26': '2019-03-05',
    '2025-09-30': '2025-11-19', '2025-10-07': '2025-11-21', '2025-10-14': '2025-11-25',
    '2025-10-21': '2025-12-02', '2025-10-28': '2025-12-05', '2025-11-04': '2025-12-09',
    '2025-11-10': '2025-12-12', '2025-11-18': '2025-12-16', '2025-11-25': '2025-12-19',
    '2025-12-02': '2025-12-23', '2025-12-09': '2025-12-30', '2025-12-16': '2026-01-06',
    '2025-12-23': '2026-01-09', '2025-12-30': '2026-01-13', '2026-01-06': '2026-01-16',
    '2026-01-13': '2026-01-20', '2026-01-20': '2026-01-23',
}
# Federal offices closed by executive order / national day of mourning (not in the holiday calendar).
_US_FED_CLOSURES = ('2018-12-05', '2018-12-24', '2019-12-24', '2020-12-24', '2024-12-24',
                    '2025-01-09', '2025-12-24', '2025-12-26')


def _us_fed_closed_days(start, end):
    from pandas.tseries.holiday import USFederalHolidayCalendar
    days = set(USFederalHolidayCalendar().holidays(start, end).normalize())
    for y in range(start.year, end.year + 1):   # Juneteenth, missing from older pandas calendars
        if y >= 2021:
            j = pd.Timestamp(y, 6, 19)
            days.add(j - pd.Timedelta(days=1) if j.dayofweek == 5 else
                     j + pd.Timedelta(days=1) if j.dayofweek == 6 else j)
    days.update(pd.Timestamp(d) for d in _US_FED_CLOSURES)
    return days


def _cot_available(stamps):
    """COT row (stamped with its report date, normally a Tuesday) → its publication time, New York."""
    tz = stamps.tz
    days = pd.DatetimeIndex(stamps.tz_localize(None) if tz is not None else stamps).normalize()
    if len(days) == 0:
        return stamps
    closed = _us_fed_closed_days(days.min() - pd.Timedelta(days=7), days.max() + pd.Timedelta(days=21))
    out = []
    for d in days:
        moved = _COT_SHUTDOWN_RELEASES.get(d.strftime('%Y-%m-%d'))
        if moved:
            out.append(pd.Timestamp(moved))
            continue
        friday = d + pd.Timedelta(days=(4 - d.dayofweek) % 7)
        release = friday
        if any(friday - pd.Timedelta(days=k) in closed for k in range(3)):   # Wed–Fri
            release = friday + pd.Timedelta(days=3)
            while release in closed or release.dayofweek >= 5:
                release += pd.Timedelta(days=1)
        out.append(release)
    avail = pd.DatetimeIndex(out) + pd.Timedelta(hours=16, minutes=30)
    return avail.tz_localize(tz) if tz is not None else avail


def _weekly_shareholding_available(stamps):
    return stamps.normalize() + pd.Timedelta(days=3, hours=8)


def _econ_available(stamps, frame):
    """Event rows: `real` is known at the release time plus the api's 5-minute cache of the
    upstream calendar. An event with no published time (time None, stamped 00:00) is taken
    as known only from the next day."""
    no_time = frame['time'].isna().to_numpy() if 'time' in frame.columns else np.zeros(len(stamps), bool)
    return (stamps + _API_CACHE).where(~no_time, _next_day_start(stamps))


def _alpha():
    return {'tz': 'UTC', 'period': 'infer', 'available': 'after_period', 'calendar': 'bars',
            'fresh': 'raise',
            'basis': "api enterprise/crypto/routes.py passes only_finalized_data=True and "
                     "crypto/basic.py resamples label-left: a bucket's row exists only once its "
                     "last base bar is collected, so it is final at the bucket's close. Arrival lag "
                     "after that is unconfirmed (local cache files: present 5–57 min after close, "
                     "upper bounds only); the live gate waits for the row."}


def _tw_daily(available, basis, fresh='raise'):
    return {'tz': 'Asia/Taipei', 'period': pd.Timedelta(days=1), 'available': available,
            'calendar': 'tw_trading_days', 'fresh': fresh, 'basis': basis}


# TAIFEX open data (openapi.taifex.com.tw) holds one file, the latest trading day's, regenerated
# ~06:36 Taipei; Blave archives it 06:45, imports 06:55, and once more at 07:30 / 07:40; + api or CDN
# cache → the next calendar day 07:50. Counted from the trading date's Taipei midnight. The one place to
# change when the real time is known: FEED_TIMING, the futures CDN and wait_for_bar's daily bar all read
# it. A daily bar landing later is computed when it arrives (wait_for_bar _tw_free_daily_ready).
# Unconfirmed: whether a trading day also gets an afternoon file.
_TAIFEX_OPEN_DATA_LAG = pd.Timedelta(days=1, hours=7, minutes=50)


FEED_TIMING = {
    **{name: _alpha() for name in (
        'holder_concentration', 'funding_rate', 'taker_intensity', 'whale_hunter',
        'unusual_movement', 'squeeze_momentum', 'liquidation', 'market_direction',
        'capital_shortage', 'market_sentiment', 'top_trader_exposure')},
    'supertrend': {**_alpha(), 'basis': "a bucket's row is final at the bucket's close; "
                   "fetch_supertrend drops the forming bucket's row. Arrival lag after the close is "
                   "the same as a kline bar's; the live gate waits for the row."},
    'twstock_price': _tw_daily(
        _same_day_at(17, 35), f"TWSE 每日收盤行情 is produced 14:00 / 15:30 / 17:30 ({_TWSE_ESHOP}"
        "cfec9a1470e448ec91bfde006db361e8); the STOCK_DAY page, TPEx tradingStock and FinMind all "
        "showed the day's bar at 15:33 (2026-09-24), but whether the 14:00 version is already "
        "final is unconfirmed (盤後定價 trades 14:00–14:30), so the third version + 5 min is kept. "
        "The openapi.twse.com.tw / TPEx OpenAPI mirrors lag the sites (still the previous day at "
        "15:51) and are not a time basis"),
    'twstock_institutional': _tw_daily(
        _same_day_at(20, 5), f"TWSE 三大法人買賣超 final (incl. 鉅額) 20:00 ({_TWSE_ESHOP}"
        f"c4c87ac184e44896a05fcab5a9d544ec); FinMind 20:00 ({_FINMIND_CHIP}); + api cache 5 min"),
    'twstock_per': _tw_daily(
        _same_day_at(18, 5), f"TWSE 個股日本益比 18:00 ({_TWSE_ESHOP}8a82e9e697fc5f620198abeec9830097); "
        f"FinMind TaiwanStockPER 18:00 ({_FINMIND_TECH}); + api cache 5 min. TPEx publishes later — "
        "an OTC stock's row can land after this, which the live gate waits for"),
    'twstock_foreign_shareholding': _tw_daily(
        _next_day_at(8), f"TWSE 外資投資持股統計 final 21:30 ({_TWSE_ESHOP}fc2ca33908244644b066e0f12cb8efe5), "
        f"FinMind 21:00 ({_FINMIND_CHIP}), but the api serves it from the UTC-day cache "
        "(tw/twstock/services.py _get_fundamental) → next day 08:00"),
    'twstock_broker': _tw_daily(
        _next_day_start, f"TWSE 買賣日報表 16:00 ({_TWSE_ESHOP}c862b8472d7d46ccafbecca13c0336b0), FinMind "
        f"21:00 ({_FINMIND_CHIP}); Blave's store is written only by apijob@tw.twstock.broker_daily_update "
        "(21:30, retry 23:30 Taipei; one run observed: 2026-09-23 wrote the day at 21:31) → next "
        "day 00:00 covers the retry"),
    'twstock_broker_sparse': _tw_daily(_next_day_start, "as twstock_broker; one broker has no row "
                                       "on a day it did not trade, so freshness cannot be checked",
                                       fresh=None),
    'twstock_alerts': _tw_daily(
        _next_day_at(7, 30), "row = announcement day (a disposal takes effect the next trading day). "
        "TWSE / TPEx announce after the close and publish no time; Blave's store is rewritten only "
        "by apijob@tw.twstock.daily_bulk_update (17:45 / 21:30 / 07:00 Taipei, alerts last), and a "
        "TPEx evening announcement may first land in the 07:00 run → next day 07:30 kept "
        "(unconfirmed). Sparse per stock, so freshness cannot be checked", fresh=None),
    'twmarket_institutional': _tw_daily(
        _same_day_at(19, 45), f"TWSE 三大法人買賣金額統計表 14:50 without, 約19:40 with 綜合帳戶/鉅額 "
        f"({_TWSE_ESHOP}d31c1b9570ae47058ec83a0bb1ffa419); FinMind 15:00 ({_FINMIND_CHIP}); + api "
        "cache 5 min. Assumes the stored history is the 19:40 version (unconfirmed) — if it is the "
        "14:50 one this is late, never early"),
    'twstock_margin': _tw_daily(
        _same_day_at(21, 5), f"TWSE 融資融券 per stock, same 約21:00 report as twmarket_margin "
        f"({_TWSE_ESHOP}388dd3a09824427d8c01a9d2b21e820b); + api cache 5 min"),
    'twmarket_margin': _tw_daily(
        _same_day_at(21, 5), f"TWSE 融資融券餘額 約21:00 ({_TWSE_ESHOP}388dd3a09824427d8c01a9d2b21e820b); "
        f"FinMind 21:00 ({_FINMIND_CHIP}); + api cache 5 min"),
    'twmarket_turnover': _tw_daily(
        _next_day_start, "TWSE FMTQIK, fetched on request (+ api cache 5 min). TWSE publishes no time "
        f"for FMTQIK itself (its 每日收盤行情 product runs 14:00 / 15:30 / 17:30, {_TWSE_ESHOP}"
        "cfec9a1470e448ec91bfde006db361e8) — unconfirmed, next day 00:00 kept"),
    'twfutures_institutional': _tw_daily(
        _same_day_at(18, 5), f"FinMind TaiwanFuturesInstitutionalInvestors 18:00 ({_FINMIND_DERIV}); "
        "TAIFEX itself ~15:00 (api tw/twfutures/services.py _DAILY_PUBLISH_HOUR_TWN); + api cache 5 min"),
    'twfutures_pcr': _tw_daily(
        _taifex_open_data_out, "TAIFEX open data, written by Blave's openapi_import job the next morning "
        "(_TAIFEX_OPEN_DATA_LAG)"),
    'twfutures_carrying_cost': _tw_daily(
        _taifex_open_data_out, "computed from TAIFEX open data by Blave's openapi_import job the next "
        "morning (_TAIFEX_OPEN_DATA_LAG)"),
    'cme_cot': {'tz': _US_TZ, 'period': pd.Timedelta(days=7), 'available': _cot_available,
                'calendar': None, 'fresh': 'warn',
                'basis': "CFTC: 'generally published each Friday at 3:30 pm Eastern Time (US), using the "
                         "data from the immediately preceding Tuesday' (cftc.gov/MarketReports/"
                         "CommitmentsofTraders) → the Friday of the report date's week (a Monday report "
                         "date when Tuesday is a holiday); a federal holiday / closure Wed–Fri of that "
                         "week → the next business day (2026 schedule: every such week moves to Monday); "
                         "shutdown catch-ups from _COT_SHUTDOWN_RELEASES; + api cache 1 h (crypto/cme_cot "
                         "_CACHE_TTL). Live only warns, the previous report is what was known"},
    'twstock_shareholding': {'tz': 'Asia/Taipei', 'period': pd.Timedelta(days=7),
                             'available': _weekly_shareholding_available, 'calendar': None,
                             'fresh': 'warn', 'basis': "TDCC weekly 集保戶股權分散表 (data = the week's "
                             "last business day, https://www.tdcc.com.tw/portal/zh/smWeb/qryStock) via "
                             "FinMind TaiwanStockHoldingSharesPer; neither publishes a time — "
                             "unconfirmed, data date + 3 days 08:00 kept"},
    'twstock_monthly_revenue': {'tz': 'Asia/Taipei', 'period': 'month',
                                'available': _revenue_available, 'calendar': None, 'fresh': 'warn',
                                'basis': f"證券交易法 §36 deadline the 10th; FinMind weekdays 18:00 "
                                         f"({_FINMIND_FUND}; stamp 2019-04-01 = March revenue); api "
                                         "UTC-day cache → next day 08:00. FSC may extend a holiday "
                                         f"month ({_FSC_FIN_RULES} §4-1)"},
    'twstock_monthly_revenue_insurance': {
        'tz': 'Asia/Taipei', 'period': 'month', 'available': _revenue_available_insurance,
        'calendar': None, 'fresh': 'warn',
        'basis': f"保險業: the 15th from FY2026 ({_FSC_FIN_RULES} §3(5)), else as twstock_monthly_revenue"},
    'twstock_financials': {'tz': 'Asia/Taipei', 'period': 'quarter',
                           'available': _quarterly_report_available, 'calendar': None,
                           'fresh': 'warn', 'basis': "證券交易法 §36 deadlines (5/15, 8/14, 11/14, 3/31); "
                           "api UTC-day cache → the next day 08:00. FinMind's own ingest time is "
                           "undocumented (待確認) — the live warning surfaces a late one"},
    'twstock_financials_finance': {
        'tz': 'Asia/Taipei', 'period': 'quarter', 'available': _quarterly_report_available_finance,
        'calendar': None, 'fresh': 'warn',
        'basis': f"金融控股·銀行·證券·期貨·保險 listed issuers: Q2 within two months (8/31, "
                 f"{_FSC_FIN_RULES} §3(3)); Q1/Q3/annual as twstock_financials"},
    'twfutures_bid_ask_vol': {'tz': 'UTC', 'period': 'infer', 'available': 'after_period',
                              'delay': pd.Timedelta(seconds=30), 'calendar': 'bars', 'fresh': 'raise',
                              'bars_label': 'close',
                              'basis': "api snapshot/run_sinopac_backfill.py _aggregate_ticks floors "
                                       "ticks to the minute (row = minute open); today's minutes are "
                                       "fetched on request and cached 30 s (tw/sinopac/services.py), "
                                       "so a row is final 30 s after its minute closes. TXF 1m bars "
                                       "are stamped at their close minute (bars_label)"},
    'fear_greed': {'tz': 'UTC', 'period': pd.Timedelta(days=1), 'available': _same_day_at(1),
                   'calendar': 'days', 'fresh': 'raise',
                   'basis': "alternative.me publishes one row a day at 00:00 UTC: on 2026-09-24 "
                            "08:16 UTC the API's time_until_update was 56,644 s = exactly 00:00 "
                            "UTC, and the row stamped that day was the one it had just published. "
                            "How long the API takes to actually serve the new row after 00:00 is "
                            "unconfirmed — +1 h kept; the live gate waits for it"},
    'usstock_price': {'tz': _US_TZ, 'period': pd.Timedelta(days=1), 'available': _same_day_at(17),
                      'calendar': 'us_trading_days', 'fresh': 'raise',
                      'basis': "NYSE / Nasdaq regular session ends 16:00 New York time (13:00 on "
                               "early-close days); Yahoo publishes no time for its final daily bar "
                               "and its consolidated volume keeps settling after the close — "
                               "unconfirmed, 17:00 New York kept. The zone carries daylight saving "
                               "(05:00 Taipei in summer, 06:00 in winter). fetch_usstock_price drops "
                               "a day's bar before this time, so a session still running never "
                               "reaches the cache or a backtest"},
    'forex_price': {'tz': _FX_TZ, 'period': pd.Timedelta(days=1), 'available': _fx_available,
                    'calendar': 'fx_weekdays', 'fresh': 'raise',
                    'basis': "Yahoo stamps a currency's daily bar 00:00 Europe/London and its Close is "
                             "the next bar's Open (fetch_forex_price), so day D is complete once the "
                             "next weekday's bar has opened at 00:00 London — +1 h kept. How soon after "
                             "00:00 Yahoo's answer carries the new bar is unconfirmed (one reading, "
                             "2026-11-30 02:57 London: Monday's running bar was there). Backtest only"},
    'economic_calendar': {'tz': 'Asia/Taipei', 'period': None, 'available': 'econ',
                          'calendar': 'self', 'fresh': 'raise', 'columns': ['real'],
                          'basis': "`real` at the release time + api cache 5 min (market/anue/"
                                   "services.py _CACHE_TTL); how long the upstream (鉅亨) takes to "
                                   "fill `real` is unconfirmed — the live gate waits for it"},
}
# fetcher-name aliases → the timing entry they share
for _alias, _key in (('twstock_price_adj', 'twstock_price'),
                     ('twstock_price_batch', 'twstock_price'),
                     ('twstock_price_adj_batch', 'twstock_price'),
                     ('twstock_institutional_batch', 'twstock_institutional'),
                     ('twstock_per_batch', 'twstock_per'),
                     ('twstock_foreign_shareholding_batch', 'twstock_foreign_shareholding'),
                     ('twstock_all_broker_net', 'twstock_broker'),
                     ('twstock_branch_daily_net', 'twstock_broker'),
                     ('twstock_trader_flows', 'twstock_broker'),
                     ('twstock_broker_net', 'twstock_broker_sparse'),
                     ('twstock_shareholding_batch', 'twstock_shareholding'),
                     ('twstock_monthly_revenue_batch', 'twstock_monthly_revenue'),
                     ('twstock_balance_sheet', 'twstock_financials'),
                     ('twstock_cashflow', 'twstock_financials'),
                     ('twstock_financials_batch', 'twstock_financials'),
                     ('twstock_balance_sheet_batch', 'twstock_financials'),
                     ('twstock_ratios', 'twstock_financials'),
                     ('twstock_ratios_batch', 'twstock_financials')):
    FEED_TIMING[_alias] = FEED_TIMING[_key]


class FeedNotPublished(RuntimeError):
    """Live: the feed row this bar needs was due by `due_at` and is not in the data."""

    def __init__(self, source, need, due_at, last_bar):
        self.source, self.need, self.due_at, self.last_bar = source, need, due_at, last_bar
        super().__init__(
            f"❌ {source}: the row for {need} was due by {due_at} and is not in the data yet — "
            f"refusing to compute the signal for bar {last_bar} on the previous value. "
            f"wait_for_bar keeps retrying; if it never lands, the source is late.")


_live_feeds = 0   # >0 while a LIVE tick's fetch_data runs (runner / wait_for_bar)
_feed_trims = None   # a list while lib.runner's look-ahead replay listens: the bars align_feed cut
_feed_refused = None   # the first FeedNotPublished raised in the current live scope, or a FeedDiscontinued


class live_feeds:
    """Scope marking a live tick: align_feed raises FeedNotPublished instead of trimming.

    A strategy that swallows it (a per-symbol try/except → skip) would trade a partial
    universe, so the outermost exit re-raises the first one a clean scope left behind."""
    def __enter__(self):
        global _live_feeds, _feed_refused
        if not _live_feeds:
            _feed_refused = None
        _live_feeds += 1
        return self

    def __exit__(self, exc_type, *exc):
        global _live_feeds, _feed_refused
        _live_feeds -= 1
        if _live_feeds:
            return False
        refused, _feed_refused = _feed_refused, None
        if refused is not None and exc_type is None:
            raise refused
        return False


def _utc_ns(idx):
    return idx.tz_convert('UTC').as_unit('ns').asi8


def _latest_by(avail_ns, stamp_ns, at_ns):
    """For each `at`: position (into the inputs) of the row with the greatest stamp among rows
    with avail <= at, or -1."""
    order = np.argsort(avail_ns, kind='stable')
    a, s = avail_ns[order], stamp_ns[order]
    run_max = np.maximum.accumulate(s) if len(s) else s
    best = np.maximum.accumulate(np.where(s == run_max, np.arange(len(s)), 0)) if len(s) else s
    k = np.searchsorted(a, at_ns, side='right') - 1
    out = np.full(len(at_ns), -1)
    has = k >= 0
    out[has] = order[best[k[has]]]
    return out


def _feed_times(frame, source, default_period=None):
    """→ (stamps, available_at, period) for a FEED_TIMING feed frame, both indexes tz-aware
    (naive stamps are read in the entry's tz). Raises ValueError on a frame without a time
    axis (long formats: pivot / unstack first)."""
    spec = FEED_TIMING[source]
    if len(frame) == 0:
        raise ValueError(f"{source}: the feed has no rows at all — the fetch returned nothing, so "
                         f"there is no way to tell which bars it covers")
    if spec['available'] == 'econ':
        stamps = pd.DatetimeIndex(frame['datetime'])
    else:
        stamps = frame.index
    if not isinstance(stamps, pd.DatetimeIndex):
        raise ValueError(f"{source}: needs a DatetimeIndex (long formats: pivot / unstack first)")
    if stamps.tz is None:
        stamps = stamps.tz_localize(spec['tz'])
    period = spec['period']
    if period == 'infer':
        d = pd.Series(stamps.sort_values()).diff().dropna()
        d = d[d > pd.Timedelta(0)]
        period = d.mode().iloc[0] if len(d) else default_period
        if period is None:
            raise ValueError(f"{source}: cannot infer the row period from a single row")
    if spec['available'] == 'after_period':
        avail = _after_own_period(stamps, period) + spec.get('delay', pd.Timedelta(0))
    elif spec['available'] == 'econ':
        avail = _econ_available(stamps, frame)
    else:
        avail = spec['available'](stamps)
    return stamps, avail, period


def feed_available_at(frame, source):
    """Per-row availability time (tz-aware) of a FEED_TIMING feed frame — what align_feed
    attaches by, and what the runner's look-ahead replay truncates a recorded feed by."""
    if source in _BROKER_SOURCES:   # a table saved earlier is as stale as the feed
        _broker_gone(f'feed_available_at {source}')
    return _feed_times(frame.to_frame() if isinstance(frame, pd.Series) else frame, source)[1]


def align_feed(bars, feed, source, interval, bar_tz=None, columns=None):
    """Attach `feed` to `bars` by publication time. → DataFrame on the bars' index (trailing
    not-yet-published bars trimmed in a backtest) with the feed's value columns.

    bars:     DataFrame / Series / DatetimeIndex of the strategy's bars (label = bar open).
    feed:     the fetcher's frame, wide (one row per stamp; pivot long formats first). The
              economic calendar goes in as fetch_economic_calendar returned it, filtered to
              ONE indicator (`real` is the value).
    source:   FEED_TIMING key = the fetcher name without `fetch_` ('twstock_institutional').
    interval: the bars' interval ('1h', '60m', '1d', …); a bar may use a row only if the row
              was available by label + interval.
    bar_tz:   required when the bars' index is naive: 'UTC' for fetch_kline / intraday
              fetch_twfutures_ohlcv, 'Asia/Taipei' for fetch_twstock_price* daily bars,
              'America/New_York' for fetch_usstock_price, 'Europe/London' for fetch_forex_price.

    A bar whose due row is missing while an older one exists (a late source, a hole) gets
    NaN, not the older value. Live (live_feeds()) the LAST bar being in that state raises
    FeedNotPublished. Monthly / quarterly / weekly filings only warn: a late or delinquent
    filer must not halt a strategy, and the previous filing is what was actually known.
    """
    if source in _BROKER_SOURCES:   # a table saved earlier is as stale as the feed
        _broker_gone(f'align_feed {source}')
    if source not in FEED_TIMING:
        raise ValueError(f"align_feed: unknown source {source!r} — one of {sorted(FEED_TIMING)}")
    spec = FEED_TIMING[source]
    index = bars if isinstance(bars, pd.DatetimeIndex) else bars.index
    if index.tz is None:
        if not bar_tz:
            raise ValueError("align_feed: the bars' index is naive — pass bar_tz ('UTC' for "
                             "fetch_kline and intraday fetch_twfutures_ohlcv, 'Asia/Taipei' for "
                             "fetch_twstock_price* daily bars, 'America/New_York' for "
                             "fetch_usstock_price, 'Europe/London' for fetch_forex_price)")
        index = index.tz_localize(bar_tz)
    bar_close = index + pd.Timedelta(interval)

    frame = feed.to_frame() if isinstance(feed, pd.Series) else feed
    stamps, avail, period = _feed_times(frame, source, default_period=pd.Timedelta(interval))
    if stamps.has_duplicates:
        raise ValueError(f"align_feed: {source} feed has repeated stamps — pivot it to one row per stamp first")
    cols = columns or spec.get('columns') or list(frame.columns)
    values = frame[cols].reset_index(drop=True)

    present = values.notna().any(axis=1).to_numpy()
    close_ns = _utc_ns(bar_close)
    s_ns, a_ns = _utc_ns(stamps), _utc_ns(avail)
    live_rows = np.flatnonzero(present)
    row = _latest_by(a_ns[present], s_ns[present], close_ns)
    row = np.where(row >= 0, live_rows[np.maximum(row, 0)] if len(live_rows) else -1, -1)
    out_index = bars if isinstance(bars, pd.DatetimeIndex) else bars.index
    if len(values):
        out = values.iloc[np.maximum(row, 0)].set_axis(out_index)
    else:
        out = pd.DataFrame(np.nan, index=out_index, columns=cols)
    out.loc[row < 0] = np.nan

    stale = np.zeros(len(index), dtype=bool)
    need_ns = np.full(len(index), -1, dtype=np.int64)
    if spec['fresh'] == 'raise' and spec['calendar']:
        local = index.tz_convert(stamps.tz)
        if spec['calendar'] == 'self':
            cand = stamps
        elif spec['calendar'] == 'tw_trading_days':
            # the dates a TW daily feed can have a row for: weekdays with a DAY-session bar.
            # TXF's night session labels Friday-night bars Saturday 00:00–05:00 (and the night
            # before a holiday, the holiday) — those dates never get a row.
            if pd.Timedelta(interval) < pd.Timedelta(days=1):
                local = local[(local.hour >= 8) & (local.hour < 14)]
            days = pd.DatetimeIndex(local.floor('D').unique())
            cand = days[days.dayofweek < 5]
        elif spec['calendar'] in _WEEKDAY_CALENDARS:
            # weekdays the bars span in the feed's zone; the NYSE calendar (us_market_closed) is not applied, so on a holiday
            # a live tick waits for a row that never comes (as a TW holiday does for the TW feeds)
            days = pd.DatetimeIndex(local.floor('D').unique())
            cand = days[days.dayofweek < 5]
        else:
            cand = pd.DatetimeIndex(local.floor(period).unique())
        if spec['available'] == 'after_period':
            c_avail = _after_own_period(cand, period) + spec.get('delay', pd.Timedelta(0))
        elif spec['available'] == 'econ':
            c_avail = avail
        else:
            c_avail = spec['available'](cand)
        c_s = _utc_ns(cand)
        req = _latest_by(_utc_ns(c_avail), c_s, close_ns)
        if len(c_s):   # bars that span no trading day (a weekend) have no row to wait for
            need_ns = np.where(req >= 0, c_s[np.maximum(req, 0)], -1)
        if spec.get('bars_label') == 'close' and len(c_s) and pd.Timedelta(interval) == period \
                == pd.Timedelta(minutes=1):
            # 1m only: 5m and longer TXF bars are resampled label-left (08:45 opens the day), so
            # their session-open need is not handled here and stays as it was.
            # Bars stamped at their close minute, rows at their open minute: the first bar of a
            # session (08:46, 15:01) would wait for a row stamped like the last bar of the one
            # before (05:00, 13:45), which does not exist, instead of its own (08:45, 15:00).
            # Such a need moves to the bar's own open minute. In history a need the feed does hold
            # stays: the store's minute-END days (through 2026-06-10, see
            # _drop_txf_settlement_window) stamp rows like the bars, and there the old need is what
            # the bar can use; the row's presence is read at a stamp due by the bar's close, so the
            # look-ahead replay sees the same need. A live tick's last bar always waits for its own
            # minute — today's rows are tick aggregates stamped at the minute open, and the 13:45
            # or 05:00 row some days carry must not stand in for 15:00 / 08:45.
            opens = cand - period
            o_avail = _after_own_period(opens, period) + spec.get('delay', pd.Timedelta(0))
            o_s = _utc_ns(opens)
            o_req = _latest_by(_utc_ns(o_avail), o_s, close_ns)
            o_need = np.where(o_req >= 0, o_s[np.maximum(o_req, 0)], -1)
            phantom = (need_ns >= 0) & ~np.isin(need_ns, s_ns[present])
            if _live_feeds:
                phantom[-1] = need_ns[-1] >= 0
            need_ns = np.where(phantom, o_need, need_ns)
            cand, c_avail, c_s = cand.append(opens), c_avail.append(o_avail), np.concatenate([c_s, o_s])
        used_ns = np.where(row >= 0, s_ns[np.maximum(row, 0)], -1)
        stale = (need_ns >= 0) & (used_ns < need_ns)
        out.loc[stale] = np.nan
        if spec['calendar'] in _WEEKDAY_CALENDARS:
            mid = stale.copy()
            if len(mid) and mid[-1]:       # the trailing run is reported (and cut) below
                mid[np.flatnonzero(~mid)[-1] + 1 if (~mid).any() else 0:] = False
            if mid.any():
                days = pd.DatetimeIndex(np.unique(need_ns[mid])).tz_localize('UTC').tz_convert(stamps.tz)
                names = ', '.join(str(d.date()) for d in days[:5]) + ('' if len(days) <= 5 else f' (+{len(days) - 5} more)')
                print(f"  ⚠️  {source}: {int(mid.sum())} bar(s) set to NaN, {index[mid][0]} → "
                      f"{index[mid][-1]} — {_WEEKDAY_CALENDARS[spec['calendar']].format(names=names)}")
        if len(stale) and stale[-1]:
            k = int(np.flatnonzero(c_s == need_ns[-1])[0])
            need, due = cand[k], c_avail[k]
            if _live_feeds:
                global _feed_refused
                err = FeedNotPublished(source, need, due, index[-1])
                if _feed_refused is None:
                    _feed_refused = err
                raise err
            tail = len(stale) - (np.flatnonzero(~stale)[-1] + 1 if (~stale).any() else 0)
            print(f"  ⚠️  {source}: the last {tail} bar(s) are cut — the row for {need} was due by "
                  f"{due} and is not in the data yet (live refuses these bars until it lands)")
            if _feed_trims is not None:
                _feed_trims.extend(out.index[len(out) - tail:])
            out = out.iloc[:len(out) - tail]
    elif spec['fresh'] == 'warn' and len(stamps) and present.any():
        last = stamps[present].max()
        nxt = (last + pd.DateOffset(months=1) if period == 'month' else
               last + pd.DateOffset(months=3) if period == 'quarter' else last + period)
        nxt_idx = pd.DatetimeIndex([nxt])
        due = spec['available'](nxt_idx)[0]
        if bar_close[-1] >= due:
            msg = (f"{source}: the next filing after {last.date()} was due by {due} and is not in "
                   f"the data — using the {last.date()} one (late filer, or a cached copy)")
            logging.warning(msg)
            print(f"  ⚠️  {msg}")
    return out


# ── the user's own manually updated data (資料頁 › 手動更新; lib/userdata.py writes it) ──
try:
    from lib.userdata import UserDataNotHere as _UserDataNotHere
except ImportError:   # half-updated workspace (lib/userdata.py not landed)
    class _UserDataNotHere(RuntimeError):
        pass
UserDataNotHere = _UserDataNotHere
_userdata_used = None   # {'assumed': {id: [days]}, 'forced': {id: [days]}} while lib.runner's backtest listens


def fetch_userdata(data_id):
    """The user's manual data set `data_id` (write the id as a literal 'ud_…' string — the app
    finds the strategies that use it by that string). → DataFrame indexed by known_at (when the
    value was known, tz-aware), sorted, columns: date, one per field, assumed, forced. Every
    version is a row: a changed value is a later row of the same date. Attach it with
    align_userdata, never reindex it yourself. Desktop app's own computer only (UserDataNotHere
    elsewhere); never raises FeedNotPublished — live keeps using the last value."""
    try:
        from lib import userdata as _ud
    except ImportError:
        raise UserDataNotHere("lib/userdata.py is missing — update the workspace")
    return _ud.read_frame(data_id)


def align_userdata(bars, frame, interval, bar_tz=None, columns=None):
    """Attach fetch_userdata's frame to `bars`: each bar gets, among the versions known by its
    close (label + interval), the latest version of the newest date. → DataFrame on the bars'
    index with the field columns (NaN before the first known row); a missing day keeps the last
    value — never raises FeedNotPublished (a strategy keeps running on a stale manual value).

    interval: the bars' interval ('1h', '1d', …), required.
    bar_tz:   required when the bars' index is naive: 'UTC' for fetch_kline and intraday
              fetch_twfutures_ohlcv, 'Asia/Taipei' for fetch_twstock_price* daily bars."""
    index = bars if isinstance(bars, pd.DatetimeIndex) else bars.index
    if index.tz is None:
        if not bar_tz:
            raise ValueError("align_userdata: the bars' index is naive — pass bar_tz ('UTC' for "
                             "fetch_kline and intraday fetch_twfutures_ohlcv, 'Asia/Taipei' for "
                             "fetch_twstock_price* daily bars)")
        index = index.tz_localize(bar_tz)
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is None or 'date' not in frame.columns:
        raise ValueError("align_userdata: pass the frame fetch_userdata returned (known_at index, date column)")
    fields = [c for c in frame.columns if c not in ('date', 'assumed', 'forced')]
    cols = list(columns) if columns else fields
    out_index = bars if isinstance(bars, pd.DatetimeIndex) else bars.index
    close_ns = _utc_ns(index + pd.Timedelta(interval))
    if len(frame):
        stamp_ns = pd.DatetimeIndex(frame['date']).tz_localize('UTC').as_unit('ns').asi8
        row = _latest_by(_utc_ns(frame.index), stamp_ns, close_ns)
        out = frame[cols].reset_index(drop=True).iloc[np.maximum(row, 0)].set_axis(out_index)
        out.loc[row < 0] = np.nan
        if _userdata_used is not None:
            used = np.unique(row[row >= 0])
            data_id = frame.attrs.get('userdata_id', '?')
            for flag in ('assumed', 'forced'):
                if flag in frame.columns:
                    hit = used[frame[flag].to_numpy(dtype=bool)[used]]
                    if len(hit):
                        days = _userdata_used[flag].setdefault(data_id, set())
                        days.update(pd.DatetimeIndex(frame['date'].iloc[hit]).strftime('%Y-%m-%d'))
    else:
        out = pd.DataFrame(np.nan, index=out_index, columns=cols)
    return out


# ── the user's MultiCharts history (lib/mc_data.py reads it into mcdata/) ──
_mc_used = None   # {id: attrs} while lib.runner's backtest listens


_mc_refused = False   # a live tick was refused: lib.runner stops there even when the strategy caught the error


class McDataNotLive(RuntimeError):
    """A live tick asked for the user's MultiCharts history, which does not move on by itself."""


def _mc_refuse():
    global _mc_refused
    _mc_refused = True
    raise McDataNotLive("This live tick may not read MultiCharts history: it does not update itself. The position "
                        "is left as it is. Stop here and tell the user in one sentence: "
                        "這支策略用到 MultiCharts 的歷史資料，不會自動更新，只能回測。")


def _mc_live_gate():
    if _us_live_tick():
        _mc_refuse()


def fetch_mc_bars(symbol):
    """1-minute bars of a product in the user's own MultiCharts, as `python3 -m lib.mc_data import` read them
    (local file, no request, no headers; the Blave desktop app's own computer only). → DataFrame Open / High / Low /
    Close / Volume on the bars' END labels, naive UTC index `time`: the same labels as fetch_twfutures_ohlcv('TXF',
    '1m', …), so join on the index (`mc['Close'].reindex(df.index)`), never through align_feed.

    symbol: the name in MultiCharts ('TWF.TA'), or '#<id>' when two products share one.
    Not adjusted for contract rolls, nothing filled in: attrs['refused'] = the 30-day blocks that could not be read.
    Raises when the product has not been imported; the data does not move on by itself, so a live tick is refused."""
    _mc_live_gate()
    try:
        from lib import mc_data as _mc
    except ImportError:
        raise RuntimeError("lib/mc_data.py is missing — update the workspace")
    df = _mc.read_frame(symbol)
    if _mc_used is not None:
        _mc_used[df.attrs['mc_id']] = dict(df.attrs)
    return df


# kind → (fetcher name, FEED_TIMING source, needs an id, default column prefix)
TW_FLOWS = {
    'futures_institutional': ('fetch_twfutures_institutional', 'twfutures_institutional', True, 'fut_'),
    'stock_institutional':   ('fetch_twstock_institutional',   'twstock_institutional',   True, 'inst_'),
    'market_institutional':  ('fetch_twmarket_institutional',  'twmarket_institutional',  False, 'mkt_'),
    'margin':                ('fetch_twmarket_margin',         'twmarket_margin',         False, ''),
    'stock_margin':          ('fetch_twstock_margin',          'twstock_margin',          True, 'sm_'),
    'pcr':                   ('fetch_twfutures_pcr',           'twfutures_pcr',           False, ''),
    'carrying_cost':         ('fetch_twfutures_carrying_cost', 'twfutures_carrying_cost', True, 'cc_'),
    'per':                   ('fetch_twstock_per',             'twstock_per',             True, ''),
    'broker_total':          ('fetch_twstock_all_broker_net',  'twstock_all_broker_net',  True, 'broker_'),
    'broker_branch':         ('fetch_twstock_branch_daily_net', 'twstock_branch_daily_net', True, 'br_'),
}


def join_tw_flow(df, kind, interval, start, end, headers, id=None, prefix=None):
    """The common case in one call: fetch a Taiwan daily flow feed and attach it to `df`'s
    bars by publication time (align_feed). → `df` cut to the bars whose flow row is
    published, with the flow columns joined (named `prefix + column`).

    kind   id                    columns (before the prefix)
    futures_institutional  'TX' / 'MTX' / 'TMF' (TXF/MXF accepted)   {foreign|investment_trust|dealer}_{net_oi|long_oi|short_oi|net_deal}
    stock_institutional    stock id        foreign_net + the raw buy/sell columns
    market_institutional   —               foreign, investment_trust, dealer, total (元)
    margin                 —               WHOLE MARKET: margin_balance(_prev), margin_balance_value, short_balance(_prev)
    stock_margin           stock id        one stock's 融資融券 (lots): margin_/short_{buy|sell|cash_repay|balance|prev_balance|limit}, offset_loan_short
    pcr                    —               pcr
    carrying_cost          'foreign' / 'investment_trust' / 'dealer'   net_open_interest(_change), cost, mark_price, txf_close, {unrealized|realized|total}_pnl, cycle_start
    per                    stock id        dividend_yield, PER, PBR
    broker_total           stock id        net (all branches summed)
    broker_branch          stock id        one column per branch id
    (both broker kinds are discontinued: FeedDiscontinued from 2027-01-02)

    Bars from any TW price fetcher work as they come: a naive intraday index is UTC
    (fetch_twfutures_ohlcv / fetch_twstock_ohlcv minute bars), a naive daily index is the
    Taipei date (fetch_twstock_price*), an aware index is used as is. Not for crypto bars:
    fetch_kline '1d' is naive UTC and would be read as Taipei dates — use align_feed. A row missing on a
    day it should exist is NaN on the bars it covers — never the previous day's value — and
    live, the tick refuses (FeedNotPublished) until it lands."""
    if kind in _BROKER_KINDS:
        _broker_gone(f'join_tw_flow {kind}')
    if kind not in TW_FLOWS:
        raise ValueError(f"join_tw_flow: kind must be one of {sorted(TW_FLOWS)}")
    fetcher, source, needs_id, default_prefix = TW_FLOWS[kind]
    if needs_id and not id:
        raise ValueError(f"join_tw_flow: kind {kind!r} needs id= (see the docstring table)")
    fetch = globals()[fetcher]              # looked up per call so the backtest recorder sees it
    args = (id, start, end, headers) if needs_id else (start, end, headers)
    flow = fetch(*args)
    if isinstance(flow, pd.Series):
        flow = flow.to_frame(flow.name or 'net')
    bar_tz = None
    if df.index.tz is None:
        bar_tz = 'UTC' if pd.Timedelta(interval) < pd.Timedelta(days=1) else 'Asia/Taipei'
    aligned = align_feed(df, flow, source, interval, bar_tz=bar_tz)
    pre = default_prefix if prefix is None else prefix
    return df.loc[aligned.index].join(aligned.add_prefix(pre))


# ── Which fetchers return a market's PRICES ───────────────────────────────────
# lib.runner picks a Type C's buy-and-hold benchmark from the markets its price fetchers
# cover (all crypto → BTC, all US → SPY); a signal feed (funding rate, institutional flows,
# a symbol list) says nothing about the universe. Every fetch_* in this module is in exactly
# one of the two — tests/check_price_fetchers.py fails on a new one left out.
_PRICE_FETCHERS = {
    'fetch_kline': 'crypto', 'fetch_kline_batch': 'crypto', 'fetch_bingx_kline': 'crypto',
    'fetch_okx_kline': 'crypto', 'fetch_bitunix_kline': 'crypto', 'fetch_hyperliquid_kline': 'crypto',
    'fetch_binance_ticker_24h': 'crypto',
    'fetch_twstock_price': 'tw', 'fetch_twstock_price_adj': 'tw',
    'fetch_twstock_price_batch': 'tw', 'fetch_twstock_price_adj_batch': 'tw', 'fetch_twstock_wide': 'tw',
    'fetch_twstock_ohlcv': 'tw', 'fetch_twstock_quote': 'tw', 'fetch_twstock_quote_batch': 'tw',
    'fetch_twstock_quote_all': 'tw',
    'fetch_twse_day_all_public': 'tw', 'fetch_twmarket_index': 'tw',
    'fetch_twmarket_index_public': 'tw',
    'fetch_twfutures_ohlcv': 'twfutures', 'fetch_twfutures_ohlcv_batch': 'twfutures',
    'fetch_stock_futures_batch_daily': 'twfutures', 'fetch_txf_daily_public': 'twfutures',
    'fetch_usstock_price': 'us',
    'fetch_forex_price': 'forex',
    'fetch_db_kline': 'cme',
}
_NON_PRICE_FETCHERS = frozenset({
    'fetch_capital_shortage', 'fetch_cme_cot', 'fetch_cvd_coin', 'fetch_cvd_spot_perp',
    'fetch_cvd_table', 'fetch_economic_calendar', 'fetch_fear_greed', 'fetch_funding_rate',
    'fetch_holder_concentration', 'fetch_liquidation', 'fetch_liquidation_coin',
    'fetch_liquidation_exchanges', 'fetch_liquidation_map', 'fetch_long_short_ratio_coin',
    'fetch_long_short_ratio_table', 'fetch_market_direction', 'fetch_market_sentiment',
    'fetch_news', 'fetch_open_interest_coin', 'fetch_open_interest_history',
    'fetch_open_interest_table', 'fetch_squeeze_momentum', 'fetch_supertrend',
    'fetch_stock_futures_ohlcv_symbols',
    'fetch_taker_intensity', 'fetch_top_trader_exposure', 'fetch_unusual_movement',
    'fetch_whale_hunter',
    'fetch_userdata',   # the user's own data (資料頁): signal side only, never a trading price
    'fetch_mc_bars',    # the user's MultiCharts history: any product, so no market of its own
    'fetch_tw_announcements_public', 'fetch_tw_breadth_public', 'fetch_tw_sector_breadth',
    'fetch_twfutures_bid_ask_vol', 'fetch_twfutures_carrying_cost', 'fetch_twfutures_touchance_chips',
    'fetch_twfutures_institutional', 'fetch_twfutures_institutional_public',
    'fetch_twfutures_pcr', 'fetch_twmarket_dividend_points', 'fetch_twmarket_institutional',
    'fetch_twmarket_institutional_public', 'fetch_twmarket_margin',
    'fetch_twmarket_margin_public', 'fetch_twmarket_turnover', 'fetch_twmarket_turnover_public',
    'fetch_twstock_alerts', 'fetch_twstock_all_broker_net', 'fetch_twstock_balance_sheet',
    'fetch_twstock_balance_sheet_batch', 'fetch_twstock_branch_daily_net',
    'fetch_twstock_broker_net', 'fetch_twstock_broker_search', 'fetch_twstock_cashflow',
    'fetch_twstock_dividend', 'fetch_twstock_dividend_batch',
    'fetch_twstock_financials', 'fetch_twstock_financials_batch',
    'fetch_twstock_foreign_shareholding_batch', 'fetch_twstock_holidays', 'fetch_twstock_info',
    'fetch_twstock_institutional', 'fetch_twstock_institutional_batch', 'fetch_twstock_list',
    'fetch_twstock_margin',
    'fetch_twstock_market_value_all', 'fetch_twstock_monthly_revenue',
    'fetch_twstock_monthly_revenue_batch', 'fetch_twstock_ohlcv_symbols', 'fetch_twstock_per',
    'fetch_twstock_per_batch', 'fetch_twstock_ratios', 'fetch_twstock_ratios_batch',
    'fetch_twstock_shareholding', 'fetch_twstock_shareholding_batch',
    'fetch_twstock_trader_flows',
    # fetch_twfutures_daily is per contract month with no roll: not a series to trade on
    'fetch_stock_futures_liquidity_ranking', 'fetch_stock_futures_list', 'fetch_twfutures_daily',
    'fetch_twfutures_large_traders', 'fetch_twfutures_retail_long_short_ratio',
    'fetch_twfutures_retail_long_short_ratio_history',
    'fetch_twoption_institutional', 'fetch_twoption_large_traders', 'fetch_twstock_gov_bank',
    'fetch_twstock_lending', 'fetch_twstock_market_value', 'fetch_twstock_news',
    'fetch_twstock_screener', 'fetch_twstock_sector_constituents', 'fetch_twstock_sector_overview',
    'fetch_twstock_sector_up_share',
    'fetch_twmarket_margin_maintenance', 'fetch_twstock_chip_breadth',
    'fetch_twstock_chip_breadth_constituents', 'fetch_twstock_theme_constituents',
    'fetch_twstock_theme_index', 'fetch_twstock_theme_overview',
})


def _price_fetcher_scan(src, ticker_fetcher="fetch_usstock_price"):
    """(the _PRICE_FETCHERS names strategy source `src` uses as code, the tickers its
    `ticker_fetcher` calls pass) — read with `ast`, so a comment, a docstring or a string
    that mentions a fetcher does not count (a name inside an f-string's {…} does). An import
    alias counts as the fetcher it names. A ticker is the first argument (or symbol=) when it
    is a string literal or a module-level name whose LAST assignment is one (plain, annotated,
    tuple-unpacked); anything else (a loop variable over UNIVERSE, a function parameter) is
    None in the set. Raises SyntaxError / ValueError on a file that does not parse. Known blind
    spot: fetches inside a helper module it imports."""
    import ast
    tree = ast.parse(src)

    def text(node):
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None

    consts = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            pairs = [(t, node.value) for t in node.targets]
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            pairs = [(node.target, node.value)]
        else:
            continue
        for t, v in pairs:
            if isinstance(t, ast.Tuple) and isinstance(v, ast.Tuple) and len(t.elts) == len(v.elts):
                pairs += list(zip(t.elts, v.elts))
            elif isinstance(t, ast.Name):
                consts[t.id] = text(v)
            elif isinstance(t, ast.Tuple):   # unpacked from something computed
                consts.update((e.id, None) for e in t.elts if isinstance(e, ast.Name))
    alias = {a.asname or a.name: a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
             for a in n.names}

    def name_of(node):
        n = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
        return alias.get(n, n)

    names, tickers = set(), set()
    for node in ast.walk(tree):
        n = name_of(node) if isinstance(node, (ast.Name, ast.Attribute)) else None
        if isinstance(node, ast.ImportFrom):
            names.update(a.name for a in node.names if a.name in _PRICE_FETCHERS)
        elif n in _PRICE_FETCHERS:
            names.add(n)
        if isinstance(node, ast.Call) and name_of(node.func) == ticker_fetcher:
            arg = node.args[0] if node.args else next(
                (k.value for k in node.keywords if k.arg in ("symbol", "pair")), None)
            tickers.add(text(arg) if isinstance(arg, ast.Constant)
                        else consts.get(arg.id) if isinstance(arg, ast.Name) else None)
    return names, tickers
