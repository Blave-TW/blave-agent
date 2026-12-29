import ast
import contextlib
import difflib
import hashlib
import json
import logging
import math
import os
import re
import shutil
import stat
import threading
import time
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

try:
    import fcntl
except ImportError:  # Windows — versions_lock goes through msvcrt instead
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None
try:
    from lib.winreplace import load_json
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)

_REPO_ROOT = Path(__file__).parent.parent


def add_realized_vol(df, lookback=720, periods_per_year=8760):
    """Compute rolling realized volatility and add as df['realized_vol'] in-place."""
    log_ret = np.log(df['Close'] / df['Close'].shift(1))
    df['realized_vol'] = log_ret.rolling(lookback).std() * np.sqrt(periods_per_year)


def apply_vol_scaling(signal, df, target_vol=0.30, vol_cap=2.0):
    """Scale signal by vol targeting. signal × (target_vol / realized_vol)."""
    vol = df.get('realized_vol', pd.Series(np.nan, index=df.index))
    scale = (target_vol / vol).clip(upper=vol_cap)
    return signal * scale


def hysteresis(x, enter, exit, side=1):
    """One-sided threshold hysteresis, vectorized (no per-bar loop).

    side=+1 → long (1.0) once x > enter, flat (0.0) once x < exit, position held in
    between; side=-1 → short (-1.0) once x < enter, flat once x > exit. NaN bars hold
    the previous position; bars before the first signal are flat. Bar-for-bar identical
    to threshold_position() with the other side switched off; threshold_position()
    dispatches here itself whenever one side can never trigger, so a per-side scan
    gets the vectorized path without the caller knowing about this function.
    """
    x = pd.Series(x)
    if side >= 0:
        raw = np.where(x > enter, 1.0, np.where(x < exit, 0.0, np.nan))
    else:
        raw = np.where(x < enter, -1.0, np.where(x > exit, 0.0, np.nan))
    return pd.Series(raw, index=x.index).ffill().fillna(0.0)


def threshold_position(x, buy_th, sell_th, cover_th, short_th):
    """Two-sided four-threshold state machine → position Series of 1 / 0 / -1.

    long  when x > buy_th, exits to flat once x < sell_th;
    short when x < short_th, exits to flat once x > cover_th.
    Exit is checked before entry, so a bar that leaves one side's hold band and crosses
    the opposite entry flips in one bar. The flat band is bounded on both sides, which
    makes the position history-dependent — a vectorized where/ffill cannot express it
    (a gap across the band would keep the stale side), hence the loop. NaN holds.

    The loop costs ~0.5 s per 390k bars (5-min since 2023, Lightsail medium) — fine once
    per backtest, not per scan_grid cell. A side whose entry no bar ever reaches (the
    scan idiom: short_th=-1e9 / buy_th=1e9) can never hold a position, so the other side
    is a plain one-sided hysteresis and takes the vectorized path (~5 ms).
    """
    x = pd.Series(x)
    if not (x < short_th).any():         # short can never enter → long-only hysteresis
        return hysteresis(x, buy_th, sell_th, side=1)
    if not (x > buy_th).any():           # long can never enter → short-only hysteresis
        return hysteresis(x, short_th, cover_th, side=-1)
    vals = x.tolist()                    # Python floats: 4-5× faster than np.float64 scalars
    out = np.zeros(len(vals))
    pos = 0
    for i, xi in enumerate(vals):
        if xi != xi:                     # NaN
            out[i] = pos
            continue
        if pos == 1 and xi < sell_th:
            pos = 0
        elif pos == -1 and xi > cover_th:
            pos = 0
        if pos == 0:
            if xi > buy_th:
                pos = 1
            elif xi < short_th:
                pos = -1
        out[i] = pos
    return pd.Series(out, index=x.index)


def ladder_position(entry, df, devs, mult=1.0, tp_pct=0.03, settle=None):
    """Scale-in (DCA) ladder state machine → long position Series in [0, 1].

    A bar where `entry` is True while flat buys the base order; layer k is added once a Close
    is at or below base_fill × (1 − devs[k]) — every rung measured from the base fill, several
    in one bar if price gaps through them. Order k costs mult**k base orders, and the signal is
    cost bought so far ÷ cost of the full ladder, so a full ladder is 1.0. Every order fills at
    the next valid bar's Open, and the average cost is built from those fills; the position
    exits to 0.0 on the first Close ≥ average × (1 + tp_pct). The exit bar never re-checks
    `entry`: a level trigger still true on the next bar re-enters then — pass an edge
    (`cond & ~cond.shift(1, fill_value=False)`) for one cycle per dip. A bar the runner drops
    (Open or Close not finite and > 0) holds and is not looked at.
    A contract roll ends the cycle: a True bar of `settle` (TAIFEX: txf_settlement_mask(df.index),
    whose series has no instrument_id) is flat and the ladder starts over, and so is the first
    bar of a new `instrument_id` (orders signalled on the old contract are dropped). The
    settlement exit already flattens the real position there, so the old fills are gone and
    the spread to the next contract must not read as a dip or a take-profit; only a trigger
    enters again.
    A loop, not vectorizable: the TP level moves with every fill.
    The result's attrs["ladder"] carries devs / mult for the runner's sizing line.
    """
    devs = [float(d) for d in devs]
    if not devs or any(d <= 0 for d in devs) or any(b <= a for a, b in zip(devs, devs[1:])):
        raise ValueError("ladder_position: devs must be positive and strictly increasing")
    if mult <= 0 or tp_pct <= 0:
        raise ValueError("ladder_position: mult and tp_pct must be > 0")
    if isinstance(entry, pd.Series):
        if not entry.index.equals(df.index):
            raise ValueError("ladder_position: entry must be on df's index")
        trig = entry.eq(True).tolist()
    else:
        trig = (np.asarray(entry) == True).tolist()  # noqa: E712 — NaN / None count as False
        if len(trig) != len(df):
            raise ValueError("ladder_position: entry must have one value per df row")
    if settle is None:
        roll = [False] * len(df)
    elif isinstance(settle, pd.Series):
        if not settle.index.equals(df.index):
            raise ValueError("ladder_position: settle must be on df's index")
        roll = settle.eq(True).tolist()
    else:
        roll = (np.asarray(settle) == True).tolist()  # noqa: E712
        if len(roll) != len(df):
            raise ValueError("ladder_position: settle must have one value per df row")
    costs = [mult ** k for k in range(len(devs) + 1)]
    total = sum(costs)
    close, opn = df['Close'].tolist(), df['Open'].tolist()
    inst = df['instrument_id'].tolist() if 'instrument_id' in df.columns else None

    def ok(v):
        return v == v and 0 < v < float("inf")

    out = np.zeros(len(close))
    filled = 0        # orders signalled (base = 1)
    booked = 0        # orders whose fill price is known
    base = cost = qty = 0.0
    contract = None   # instrument_id of the last valid bar
    for t, c in enumerate(close):
        if not (ok(c) and ok(opn[t])):       # same bars lib.runner drops
            if roll[t]:
                filled = booked = 0
            out[t] = sum(costs[:filled]) / total
            continue
        if inst is not None and not pd.isna(inst[t]):
            if contract is not None and inst[t] != contract:
                filled = booked = 0
            contract = inst[t]
        if filled > booked:                  # orders signalled on the last valid bar fill at this Open
            fill = opn[t]
            if booked == 0:
                base, cost, qty = fill, 0.0, 0.0
            for k in range(booked, filled):
                cost += costs[k]
                qty += costs[k] / fill
            booked = filled
        if roll[t]:
            filled = booked = 0
        elif filled == 0:
            if trig[t]:
                filled = 1
        elif c >= cost / qty * (1 + tp_pct):
            filled = booked = 0
        else:
            while filled <= len(devs) and c <= base * (1 - devs[filled - 1]):
                filled += 1
        out[t] = sum(costs[:filled]) / total
    res = pd.Series(out, index=df.index)
    res.attrs["ladder"] = {"devs": devs, "mult": float(mult)}
    return res


TXF_SESSIONS = ((525, 825), (900, 1740))   # Taipei minutes: day 08:45–13:45, night 15:00–05:00


def _txf_session(index):
    """(Taipei wall clock of each trading minute's start, its session's open, its session's close, inside a session)
    for END-labelled 1m bars."""
    tpe = index.tz_convert('Asia/Taipei').tz_localize(None) if index.tz is not None else index + pd.Timedelta(hours=8)
    start = tpe - pd.Timedelta(minutes=1)
    m = start.hour * 60 + start.minute
    (d0, d1), (n0, n1) = TXF_SESSIONS
    day, night = (m >= d0) & (m < d1), (m >= n0) | (m < n1 - 1440)
    base = start.normalize() - pd.to_timedelta(np.where(m < n1 - 1440, 1, 0), unit='D')
    opened = base + pd.to_timedelta(np.where(day, d0, n0), unit='min')
    closed = base + pd.to_timedelta(np.where(day, d1, n1), unit='min')
    return start, opened, closed, day | night


def session_bars(df, minutes):
    """TAIFEX index futures 1m bars → bars of `minutes`, cut from each session's open (08:45, 15:00 Taipei) the way
    MultiCharts cuts them, not on the clock like the 5m–60m bars lib.data serves.

    `df` is END-labelled 1m bars (fetch_twfutures_ohlcv(…, '1m'), lib.data.fetch_mc_bars). Every bar is labelled at
    its END, so the 60-minute bar 08:45–09:45 is labelled 09:45; a session's last bar is short when `minutes` does
    not divide it. A bar still open at df's last minute is left out: what comes back never changes later.
    lib.data's own 5m and longer bars group the END labels as if they were starts, so each holds a different minute
    from the MultiCharts bar of the same time — signals moved from there need these. Place a result back on the 1m
    index with `on_minutes`.
    """
    if isinstance(minutes, bool) or int(minutes) != minutes or not 1 <= minutes <= 840:
        raise ValueError("session_bars: minutes must be a whole number from 1 to 840 (the night session)")
    idx = df.index
    if not isinstance(idx, pd.DatetimeIndex) or not idx.is_monotonic_increasing or idx.has_duplicates:
        raise ValueError("session_bars: df needs a sorted time index without repeats")
    cols = {c: how for c, how in (('Open', 'first'), ('High', 'max'), ('Low', 'min'), ('Close', 'last'), ('Volume', 'sum')) if c in df}
    if df.empty:
        return df[list(cols)].copy()
    if len(idx) > 1 and (np.median(np.diff(idx.values)) != np.timedelta64(1, 'm')):
        raise ValueError("session_bars: df must be 1m bars")
    start, opened, closed, inside = _txf_session(idx)
    if (~inside).mean() > 0.01:
        raise ValueError("session_bars: more than 1% of the bars are outside 08:46–13:45 and 15:01–05:00 Taipei — "
                         "not TAIFEX index futures, or labelled at the start of the minute")
    step = pd.Timedelta(minutes=int(minutes))
    end = np.minimum(opened + step * ((start - opened) // step + 1), closed)
    late = end - (start + pd.Timedelta(minutes=1))          # how long after this minute its bar closes
    label = idx + late
    keep = inside & (label <= idx[-1])
    out = df[keep].groupby(label[keep]).agg(cols)
    out.index.name = idx.name
    return out


def on_minutes(values, df):
    """`values` (one per session_bars bar, at its END label) → a Series on df's 1m index: each value on the first
    minute at or after its bar closed, NaN on every other minute (a NaN signal holds the position). The runner fills
    a signal at the next bar's Open, here the next minute's: the Open of the next `minutes` bar, MultiCharts'
    `next bar at market`. When minutes are missing and two bars land on the same one, the newer value stands."""
    values = pd.Series(values, dtype=float)
    out = pd.Series(np.nan, index=df.index)
    at = df.index.searchsorted(values.index, side='left')
    ok = at < len(df)
    out.iloc[at[ok]] = values.to_numpy()[ok]
    return out


def ladder_sizing(amount, devs, mult=1.0, min_order=None, lots=False, lot=None, lot_floor=False):
    """What live actually sends for a ladder_position strategy funded with `amount`.

    Live trades the gap between the cumulative target and what it already holds; a gap under
    the entry gate is not sent and merges into the next rung. Notional (`lots=False`):
    `min_order` is the entry gate in the amount's currency (the reconciler's max($10, venue
    minimum)); `lot`, when the venue has one, is a lot's value — an entry rounds half-up to whole
    lots (lib.venue_wiring._entry_qty), so a rung can land up to half a lot over its target and
    shrink the next gap; `lot_floor=True` floors instead (paper TW stocks: whole shares, floored). Both are valued at the current mark for every rung: an approximation,
    deeper rungs trade lower. Lots (`lots=True`, TAIFEX / shares — the amount is whole units):
    each cumulative target rounds half-up like lib.portfolio.aggregate_portfolio. Sized per
    strategy, before netting with others on the symbol, on the self_ledger book.

    Returns {'orders': planned size per order (base first), 'targets': cumulative target after
    each order, 'trades': what live sends at each rung (0 = nothing), 'skipped': indices whose
    trade is 0, 'base_frac': base order ÷ full ladder, 'min_amount': an amount at which every
    order trades with every gap at least 0.1% over the gate, re-checked 0.5% above (None if not found)}.
    """
    devs = [float(d) for d in devs]
    if not devs or mult <= 0:
        raise ValueError("ladder_sizing: devs must be non-empty and mult > 0")
    if not lots and not (min_order and min_order > 0):
        raise ValueError("ladder_sizing: pass min_order (the venue minimum) for a notional amount")
    lot = float(lot) if lot and lot > 0 and not lots else None
    costs = [mult ** k for k in range(len(devs) + 1)]
    total = sum(costs)
    cum = [sum(costs[:k + 1]) / total for k in range(len(costs))]

    def plan(a, edge=1.0):
        if lots:
            targets = [math.floor(abs(a) * f + 0.5 + 1e-9) for f in cum]
            return targets, [t - p for t, p in zip(targets, [0] + targets[:-1])]
        targets, trades, held = [a * f for f in cum], [], 0.0
        for t in targets:
            gap = t - held
            if gap < min_order * edge:               # lib.portfolio.compute_diff: abs(diff) < gate → skip
                trades.append(0.0)
                continue
            if not lot:
                q = gap
            elif lot_floor:
                q = math.floor(gap / lot + 1e-9) * lot     # lib.order_paper: whole shares, floored
            else:
                q = math.floor(gap / lot + 0.5) * lot      # lib.venue_wiring._entry_qty
            if not q:
                trades.append(0.0)
                continue
            trades.append(q)
            held += q
        return targets, trades

    def every(a):
        # 0.1% over the gate on every rung: lot rounding can squeeze a later gap onto the gate itself
        return all(plan(a, 1.001)[1])

    if lots:
        min_amount = next((a for a in range(1, 10001) if every(a)), None)
    else:
        a = math.ceil(min_order * total / min(costs) * 100) / 100   # no amount below this can pass
        step = max(0.01, (lot or 0) / 100)
        min_amount = None
        for _ in range(100000):
            # 0.5% above passes too: an amount a hair over a merge point is not reported
            if every(a) and every(math.ceil(a * 1.005 * 100) / 100):
                min_amount = a
                break
            a = math.ceil((a + step) * 100) / 100
    targets, trades = plan(amount)
    return {'orders': [amount * c / total for c in costs], 'targets': targets, 'trades': trades,
            'skipped': [k for k, x in enumerate(trades) if not x], 'base_frac': costs[0] / total,
            'min_amount': min_amount}


def twstock_universe_by_sector(stock_list, total=100, seed=42, industries=None):
    """A Taiwan stock universe drawn evenly across industries (references/twstock.md › Universe):
    codes are grouped by industry, so a head slice of the list is a few sectors only.
    `stock_list` is lib.data.fetch_twstock_list(hdrs) — taken, not fetched, so importing
    lib.strategy never makes a strategy need Blave data (quality_check.blave_data_need).
    Common stocks only (ETFs carry no industry_code); `industries` keeps those codes (['24', '25']).
    Equal draw per industry, the shortfall topped up at random from the rest; fewer slots than
    industries → `total` industries drawn, one stock each. Same seed + same list → same ids.
    Returns sorted ids: print them once and paste them into UNIVERSE (frozen at backtest start)."""
    import random

    def code(c):
        c = str(c).strip()
        return c.zfill(2) if c.isdigit() else c

    if stock_list is None or stock_list.empty:
        raise RuntimeError("stock_list is empty — pass fetch_twstock_list(hdrs)")
    codes = stock_list['industry_code'][stock_list['industry_code'].notna()].map(code)
    if industries is not None:
        codes = codes[codes.isin({code(c) for c in industries})]
    groups = {}
    for sid, c in sorted(codes.items(), key=lambda kv: str(kv[0])):
        groups.setdefault(c, []).append(str(sid))
    if not groups:
        raise RuntimeError(f"no common stocks in industries {industries}")
    rng = random.Random(seed)
    keys = sorted(groups)
    if total < len(keys):
        keys, per = sorted(rng.sample(keys, total)), 1
    else:
        per = total // len(keys)
    picked = [s for k in keys for s in rng.sample(groups[k], min(per, len(groups[k])))]
    taken = set(picked)
    rest = [s for k in keys for s in groups[k] if s not in taken]
    rng.shuffle(rest)
    return sorted(picked + rest[:max(0, total - len(picked))])


# ── Strategy versions (.claude/docs/strategy-versions.md) ─────────────────────
# One version = one BACKTEST of one STRATEGY_NAME. lib/runner.py mints them into
# strategies/<name>/versions/; the functions below read them back for the agent
# ("which version had the best Sharpe") and for the workspace's 還原 flow.

VERSIONS_KEEP = 30  # canon §8 (20 → 30 for auto-iterate, Wei 11-16) — the api sweeps its own copy (api first), the machine sends no DELETE

# Capability flag, read as TEXT by the runtime (strategy_reporter.lib_restore_in_place) — the
# runtime never imports lib. The runtime updates itself; lib only updates when the user asks,
# so a new runtime next to an old lib is a normal, long-lived state, and an old restore()
# neither moves `current` nor keeps the re-run from minting a new version. The runtime refuses
# the workspace's direct restore command unless this line is here. It stands for restore()'s
# in-place semantics and the runner's same-code rule: remove those, remove it.
RESTORE_IN_PLACE = 1

VERSIONS_LOCK_TIMEOUT_S = 30
# Results computed from some other code, moved aside by restore() (canon §5). pnl.png is one of
# them: the workspace shows it on the backtest tab, and the background re-run is the only thing
# that redraws it.
RESTORE_STASHED = ('stats.json', 'scan.json', 'wf.json', 'pnl.png', 'backtest_state.json')
PRE_RESTORE_KEEP = 3   # versions/pre-restore.py (newest), pre-restore.1.py, pre-restore.2.py
_lock_held = threading.local()


def versions_dir(name):
    """strategies/<name>/versions/ — index.json + v<N>.json + drift.json live here."""
    return _REPO_ROOT / 'strategies' / str(name) / 'versions'


# Capability flag, read as TEXT like RESTORE_IN_PLACE (strategy_reporter.lib_renames, shell
# main.js): code_hash ignores the DISPLAY_NAME line, restore() keeps a name the user gave and
# rename() exists. The runtime refuses rename_strategy without it — an older runner would flag
# a renamed live strategy as edited and mint a copy of it on the next backtest.
STRATEGY_RENAME = 1

# Canon strategy-versions §2 改名不算改碼: a column-0 `DISPLAY_NAME = "…"` line, terminator and
# all, is left out of the hash. Only the shape rename() writes (one string literal, optional
# comment): anything else on that line (`; LEVERAGE = 3`, `if … else`) is real code and must
# still move the hash, or a live strategy runs changed code under a "file unchanged" badge. Deleted rather than blanked so adding the line where there was
# none (rename() on a file without one) hashes the same too. Byte-level and spelled the same in
# runtime/strategy_reporter.py and shell/main.js — tests/fixtures/code_hash_name.json pins all three.
_HASH_NAME_LINE_RE = re.compile(
    rb'(?:^|(?<=\n))DISPLAY_NAME[ \t]*=[ \t]*(?:"[^"\\\r\n]*"|\'[^\'\\\r\n]*\')[ \t]*(?:#[^\r\n]*)?(?:\r\n|\n|\r|\Z)')


def raw_code_hash(src_bytes):
    """The pre-rename-era hash (raw bytes). Entries minted before it, and the runtime's and
    shell's stored stamps from an older lib, still carry it — compare with hash_matches()."""
    return hashlib.sha256(src_bytes).hexdigest()[:16]


def code_hash(src_bytes):
    """An index entry's `code_hash`: sha256 of the strategy file's bytes without the
    DISPLAY_NAME line, first 16 hex chars. Truncated because the whole entry is budgeted at
    ~200 bytes (canon §9) and 64 bits is far more than "is this file still what v<N> stored"
    needs."""
    if not isinstance(src_bytes, (bytes, bytearray)):
        raise TypeError("code_hash takes the file's bytes — Path(...).read_bytes(), not read_text(): text "
                        "mode turns CRLF into LF on Windows and the hash no longer matches the file. To ask "
                        "whether a strategy file is still version N, call lib.strategy.is_version(name, N)")
    return hashlib.sha256(_HASH_NAME_LINE_RE.sub(b'', src_bytes)).hexdigest()[:16]


def hash_matches(src_bytes, stored):
    """Is `stored` (an index entry's, a preview's, a scan's code_hash) the hash of this code?
    Either form: a stamp written before the name stopped counting is the raw hash."""
    return isinstance(stored, str) and stored in (code_hash(src_bytes), raw_code_hash(src_bytes))


def is_version(name, n):
    """Does strategies/<name>'s file hold exactly version n's code right now (DISPLAY_NAME aside)?
    False when there is no version n or the index is unreadable."""
    entry = next((v for v in list_versions(name) if v.get('n') == n), None)
    return entry is not None and hash_matches(_source(name), entry.get('code_hash'))


def load_index(name):
    """versions/index.json as a dict, or None when absent / unreadable / not an object.
    Fail-soft on purpose: both callers (the runner minting the next version, the live
    tick's drift check) must treat a missing or half-written index as "no versions yet"
    rather than fail the run."""
    try:
        idx = load_json(versions_dir(name) / 'index.json', encoding='utf-8')
    except (OSError, ValueError):
        return None
    return idx if isinstance(idx, dict) else None


@contextlib.contextmanager
def versions_lock(name, timeout=VERSIONS_LOCK_TIMEOUT_S):
    """Exclusive hold over a strategy's results: versions/index.json's read-modify-write, and
    the runner's whole "file still what I ran → stats.json → version → rerun.json" tail. Two
    writers: the runner, and restore() — and a restore starts a background re-run, which is
    exactly when both are live. A lock FILE, because every write os.replaces index.json's inode.
    Re-entrant within a thread (the runner holds it around _mint_version, which takes it too;
    flock on a second fd of the same process would deadlock). Gives up with TimeoutError
    instead of waiting forever: a wedged holder must not hang every later backtest."""
    held = getattr(_lock_held, 'names', None)
    if held is None:
        held = _lock_held.names = set()
    if str(name) in held:
        yield
        return
    vdir = versions_dir(name)
    os.makedirs(vdir, exist_ok=True)
    fd = os.open(vdir / '.lock', os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                elif msvcrt is not None:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"{name}: versions/.lock still held after {timeout}s") from None
                time.sleep(0.05)
        held.add(str(name))
        try:
            yield
        finally:
            held.discard(str(name))
    finally:
        if fcntl is None and msvcrt is not None:
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        os.close(fd)  # POSIX: closing releases the flock


def version_note_of(code):
    """The VERSION_NOTE a piece of stored code declares (last module-level string assignment,
    as exec would leave it), stripped; '' when absent or unparsable. ast, never exec."""
    try:
        tree = ast.parse(code.lstrip('\ufeff'))   # stored code keeps a BOM (the bytes are hashed as-is)
    except (SyntaxError, ValueError):
        return ''
    note = ''
    for node in tree.body:
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
                and any(isinstance(t, ast.Name) and t.id == 'VERSION_NOTE' for t in node.targets)):
            note = node.value.value.strip()
    return note


# ── Version guide (canon strategy-versions §4 › 導讀) ─────────────────────────
# What a version changed against the one it was edited from, item by item, each tied to its
# changed lines. Written by the agent after its last edit (write_guide), bound to that file's
# code_hash, taken into the version blob by the next mint. Never in index.json (canon §9 budget).
GUIDE_MAX_ITEMS = 6
GUIDE_TITLE_MAX = 60    # characters — the writing rule is far shorter; the api compare (0.1.64) is to cut at the same lengths
GUIDE_BODY_MAX = 200
GUIDE_MAX_RANGES = 20
GUIDE_PENDING = 'guide.pending.json'
GUIDE_PENDING_MAX_BYTES = 64 * 1024


def _meta_lines(code):
    """Line numbers of module-level VERSION_NOTE assignments: rewording the note is not a change
    a guide has to explain."""
    try:
        tree = ast.parse(code.lstrip('\ufeff'))
    except (SyntaxError, ValueError):
        return set()
    out = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == 'VERSION_NOTE' for t in node.targets):
            out.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return out


def _changes(old_code, new_code):
    """The changed lines between two stored codes: one (deleted, added) pair of 1-based line
    numbers per difflib opcode, old-file and new-file numbering. The api's compare diff runs the
    same SequenceMatcher over the same str.splitlines(), so both sides see the same lines."""
    a, b = old_code.splitlines(), new_code.splitlines()
    ma, mb = _meta_lines(old_code), _meta_lines(new_code)
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
        if tag == 'equal':
            continue
        dels = [i for i in range(i1 + 1, i2 + 1) if i not in ma]
        adds = [j for j in range(j1 + 1, j2 + 1) if j not in mb]
        if dels or adds:
            out.append((dels, adds))
    return out


def _claim(changes, items):
    """Which changed lines each item owns. An added line goes to the first item whose `lines`
    hold it; a deleted line to the first item whose `old_lines` hold it, else to the item that
    owns every added line of the same opcode (no such single owner → unclaimed). Returns
    (per item (deleted, added) sets, unclaimed (deleted, added) sets)."""
    def owner(n, key):
        for k, it in enumerate(items):
            if any(s <= n <= e for s, e in it.get(key) or ()):
                return k
        return None
    per = [(set(), set()) for _ in items]
    rest = (set(), set())
    for dels, adds in changes:
        on_new = set()
        for j in adds:
            k = owner(j, 'lines')
            on_new.add(k)
            (rest[1] if k is None else per[k][1]).add(j)
        implicit = next(iter(on_new)) if len(on_new) == 1 else None
        for i in dels:
            k = owner(i, 'old_lines')
            k = implicit if k is None else k
            (rest[0] if k is None else per[k][0]).add(i)
    return per, rest


def _guide_text(value):
    """One line of plain text: control and format characters dropped, whitespace collapsed."""
    if not isinstance(value, str):
        return ''
    kept = ''.join(c for c in value if c.isspace() or unicodedata.category(c)[0] != 'C')
    return ' '.join(kept.split())


def _line_no(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _line_ranges(nums):
    """Sorted line numbers → [[start, end], …], consecutive numbers merged."""
    out = []
    for n in sorted(nums):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def _guide_ranges(value, top, what):
    """[[start, end], …] — 1-based, inclusive, inside a file of `top` lines."""
    if value is None or value == []:
        return []
    if not isinstance(value, list):
        one = f" (line {value} alone is [[{value}, {value}]])" if _line_no(value) else ""
        raise ValueError(f"{what}: a list of [start, end] line ranges, at most {GUIDE_MAX_RANGES}, got a "
                         f"{type(value).__name__}{one} — copy a change's `lines` / `old_lines` from "
                         f"version_changes()")
    if len(value) > GUIDE_MAX_RANGES:
        raise ValueError(f"{what}: {len(value)} ranges, at most {GUIDE_MAX_RANGES} — merge neighbours into "
                         f"one wider [start, end] (unchanged lines inside it are fine, but a changed line "
                         f"belongs to the first item listing it, and a later item left with none of its "
                         f"own is refused), or leave the rest uncovered: they show in `unexplained`")
    for r in value:
        if not (isinstance(r, list) and len(r) == 2 and all(map(_line_no, r))
                and 1 <= r[0] <= r[1] <= top):
            one = f"; a single line n is [n, n], here [{r}, {r}]" if _line_no(r) else ""
            raise ValueError(f"{what}: {r!r} is not a [start, end] range inside 1–{top}{one}")
    return [list(r) for r in value]


def _guide_items(items, new_top, old_top):
    if not isinstance(items, list) or not items:
        raise ValueError("items: a non-empty list of {title, body, lines}")
    if len(items) > GUIDE_MAX_ITEMS:
        raise ValueError(f"{len(items)} items — at most {GUIDE_MAX_ITEMS}; merge the small ones")
    out = []
    for x, it in enumerate(items, 1):
        if not isinstance(it, dict):
            raise ValueError(f"item {x}: an object with title, body, lines")
        title, body = _guide_text(it.get('title')), _guide_text(it.get('body'))
        if not title:
            raise ValueError(f"item {x}: title is empty")
        if len(title) > GUIDE_TITLE_MAX or len(body) > GUIDE_BODY_MAX:
            raise ValueError(f"item {x}: title over {GUIDE_TITLE_MAX} or body over "
                             f"{GUIDE_BODY_MAX} characters")
        entry = {'title': title, 'body': body,
                 'lines': _guide_ranges(it.get('lines'), new_top, f"item {x} lines")}
        old = _guide_ranges(it.get('old_lines'), old_top, f"item {x} old_lines")
        if old:
            entry['old_lines'] = old
        if not entry['lines'] and not old:
            raise ValueError(f"item {x}: give the changed lines it covers (lines / old_lines)")
        out.append(entry)
    return out


def _checked_guide(old_code, new_code, items):
    """(items, unclaimed) or ValueError: the shape, then every item must own a changed line —
    an item describing something the diff does not show is worse than no item."""
    items = _guide_items(items, len(new_code.splitlines()), len(old_code.splitlines()))
    changes = _changes(old_code, new_code)
    per, rest = _claim(changes, items)
    empty = [x for x, (d, a) in enumerate(per, 1) if not d and not a]
    if empty:
        added = {j for _, adds in changes for j in adds}
        removed = {i for dels, _ in changes for i in dels}
        def listed(it, key, changed):
            return any(s <= n <= e for n in changed for s, e in it.get(key) or ())
        taken = [x for x in empty if listed(items[x - 1], 'lines', added)
                 or listed(items[x - 1], 'old_lines', removed)]
        idle = [x for x in empty if x not in taken]
        why = []
        if idle:
            why.append(f"item(s) {idle} cover no changed line")
        if taken:
            why.append(f"item(s) {taken} list only changed lines an earlier item already lists — a "
                       f"line belongs to the first item that lists it; merge them into one item")
        raise ValueError("; ".join(why) + f". Changed lines: lines {_line_ranges(added)}, "
                         f"old_lines {_line_ranges(removed)} (version_changes())")
    return items, rest


def _guide_base(name):
    """(current version number, its stored code): what the next mint is compared with."""
    idx = load_index(name)
    if idx is None and (versions_dir(name) / 'index.json').exists():
        raise ValueError(f"{name}: versions/index.json cannot be read — run one backtest to "
                         f"rebuild it, then write the guide for the next edit")
    idx = idx or {}
    base = idx.get('current')
    if not any(isinstance(i, dict) and i.get('n') == base for i in idx.get('items') or []):
        raise ValueError(f"{name} has no version yet — the first version needs no guide")
    try:
        code = load_json(versions_dir(name) / f'v{base}.json', encoding='utf-8').get('code')
    except (OSError, ValueError, AttributeError):
        code = None
    if not isinstance(code, str):
        raise ValueError(f"{name} v{base} is unreadable on this machine")
    return base, code


def _source(name):
    path = strategy_source_path(name)
    if path is None:
        raise FileNotFoundError(f"strategy {name} has no source file")
    return path.read_bytes()


def version_changes(name):
    """The strategy file's changed lines against its current version, numbered the way
    write_guide() takes them: {"base": n, "changes": [{"del": [[old line, text], …],
    "add": [[line, text], …], "lines": [[start, end], …], "old_lines": [[start, end], …]}, …]}
    — `lines` / `old_lines` are the same lines as ranges, ready for a write_guide item.
    VERSION_NOTE lines are left out. No version yet → {"base": None, "changes": []} (the first
    backtest needs no guide); an unreadable index still raises."""
    if list_versions(name) == []:
        return {'base': None, 'changes': []}
    base, old = _guide_base(name)
    new = _source(name).decode('utf-8', 'replace')
    a, b = old.splitlines(), new.splitlines()
    return {'base': base,
            'changes': [{'del': [[i, a[i - 1]] for i in dels], 'add': [[j, b[j - 1]] for j in adds],
                         'lines': _line_ranges(adds), 'old_lines': _line_ranges(dels)}
                        for dels, adds in _changes(old, new)]}


def write_guide(name, items):
    """Store the guide the next backtest of `name` freezes into its version. Call it after the
    LAST edit: it is bound to the file as it is now, and a later edit voids it (that mint stores
    no guide rather than one describing other code). Raises ValueError on a bad item.
    Returns {"base", "items", "unexplained": {"del", "add"}} — the changed lines no item covers,
    which the user sees listed as undescribed differences."""
    with versions_lock(name):   # the mint reads base and consumes the pending file under it
        src = _source(name)
        base, old = _guide_base(name)
        items, rest = _checked_guide(old, src.decode('utf-8', 'replace'), items)
        _replace_bytes(versions_dir(name) / GUIDE_PENDING, json.dumps(
            {'v': 1, 'base': base, 'code_hash': code_hash(src), 'items': items},
            ensure_ascii=False).encode('utf-8'))
    return {'base': base, 'items': len(items),
            'unexplained': {'del': sorted(rest[0]), 'add': sorted(rest[1])}}


def take_guide(vdir, src, base):
    """The mint's side, under the versions lock: the pending guide's items when it was written
    for exactly this code against exactly this base, else None. Never raises — a pending file
    nobody can read must not stop every later backtest from minting — and the file is consumed
    whatever happens: one guide, one mint."""
    path = Path(vdir) / GUIDE_PENDING
    try:
        st = os.lstat(path)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(st.st_mode) or st.st_size > GUIDE_PENDING_MAX_BYTES:
            print("  ⚠️ Version guide not stored — the pending guide file is not a small regular file.")
            return None
        return _pending_items(path, src, base)
    except Exception as e:   # deep nesting (RecursionError), bad bytes, anything: no guide, mint goes on
        print(f"  ⚠️ Version guide not stored — the pending guide could not be read ({type(e).__name__}).")
        return None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _pending_items(path, src, base):
    pending = load_json(path, encoding='utf-8')
    if not isinstance(pending, dict) or base is None:
        return None
    base_code = load_json(Path(path).parent / f'v{base}.json', encoding='utf-8').get('code')
    if not isinstance(base_code, str):
        return None
    if pending.get('base') != base or not hash_matches(src, pending.get('code_hash')):
        print("  ⚠️ Version guide not stored — it was written for other code. Call "
              "write_guide() after the last edit, then backtest.")
        return None
    try:
        items, _rest = _checked_guide(base_code, src.decode('utf-8', 'replace'), pending.get('items'))
    except ValueError as e:
        print(f"  ⚠️ Version guide not stored — {e}")
        return None
    return items


def list_versions(name):
    """Every stored version of `name`, oldest first — the summary entries, no code and no
    equity curve (open versions/v<N>.json for those). This is what answers 「這支策略有
    哪些版本 / 哪一版 Sharpe 最好」 from one small file instead of reading 20 blobs.

    The entry index.json's `current` points at carries `current: True` (added here, never
    stored): after a restore the current version is an older number, not the last entry.

    Same shape contract as lib.report.list_schedules: a list of dicts, [] when the
    strategy has no versions, and one {"error": …} entry when the index is unreadable —
    never an exception, never a silent [] for a broken file (that reads as "no versions"
    and the agent would tell the user something false)."""
    path = versions_dir(name) / 'index.json'
    if not path.exists():
        return []
    try:
        idx = load_json(path, encoding='utf-8')
        items = idx['items']
        if not isinstance(items, list):
            raise ValueError('items is not a list')
    except (OSError, ValueError, KeyError, TypeError) as e:
        return [{'error': f'bad index.json: {e}'}]
    cur = idx.get('current')
    return [dict(i, current=True) if i.get('n') == cur else i for i in items if isinstance(i, dict)]


def strategy_source_path(name):
    """The file a strategy's code lives in — strategies/<name>/strategy.py (dir layout)
    or strategies/<name>.py (single file), the two layouts the workspace enumerates —
    or None when neither exists."""
    for p in (_REPO_ROOT / 'strategies' / str(name) / 'strategy.py',
              _REPO_ROOT / 'strategies' / f'{name}.py'):
        if p.is_file():
            return p
    return None


# ── Renaming (spec strategy-rename-2026-11-05 §3/§5) ──────────────────────────
# The rules the sidebar's name box enforces — shell/renderer and web carry the same three, and
# runtime agent_turn._display_name is why: a name it would drop back to the code (_NAME_UNSAFE,
# Unicode line/format characters, a template's [placeholder]) or cut (60) is not offered. `"`
# and `\` because the shell reads the line with a one-line regex and rename writes it in "".
NAME_MAX = 60
_NAME_BAD_RE = re.compile('[、;:；：「」"\\\\\r\n\x0b\x0c\x85\u2028\u2029]')
_EOL_SPLIT_RE = re.compile(r'(\r\n|\r|\n)')   # ast's own line breaks, so lineno indexes this split
_NAME_LITERAL_LINE_RE = re.compile(
    r'DISPLAY_NAME[ \t]*=[ \t]*(?P<lit>"[^"\\\r\n]*"|\'[^\'\\\r\n]*\')[ \t]*(?:#.*)?')
_BOM = b'\xef\xbb\xbf'


def name_problem(value):
    """None when `value` (already stripped) may be a DISPLAY_NAME, else EMPTY / TOO_LONG / CHAR /
    WRAPPED. Counted in code points, like the runtime's v[:60]."""
    if not isinstance(value, str) or not value:
        return 'EMPTY'
    if len(value) > NAME_MAX:
        return 'TOO_LONG'
    if _NAME_BAD_RE.search(value) or any(unicodedata.category(c) in ('Cc', 'Cf', 'Zl', 'Zp')
                                         for c in value):
        return 'CHAR'
    if value.startswith('[') and value.endswith(']'):
        return 'WRAPPED'
    return None


def _name_fold(value):
    return unicodedata.normalize('NFKC', value.strip()).lower()


def _literal_name_line(tree, lines):
    """(line index, match) of the file's one DISPLAY_NAME assignment when it is a plain one-line
    string at column 0, None when there is no assignment at all; raises ValueError when there is
    one rename cannot rewrite (an expression, an annotation, several of them, an f-string)."""
    stores = [n for n in ast.walk(tree)
              if isinstance(n, ast.Name) and n.id == 'DISPLAY_NAME' and isinstance(n.ctx, ast.Store)]
    if not stores:
        return None
    if len(stores) > 1:
        raise ValueError('DISPLAY_NAME is assigned more than once')
    node = next((a for a in tree.body if isinstance(a, ast.Assign) and a.targets == [stores[0]]), None)
    if (node is None or not isinstance(node.value, ast.Constant) or not isinstance(node.value.value, str)
            or node.lineno != node.end_lineno or node.col_offset != 0):
        raise ValueError('DISPLAY_NAME is not a one-line string')
    m = _NAME_LITERAL_LINE_RE.fullmatch(lines[node.lineno - 1])
    if m is None:
        raise ValueError('DISPLAY_NAME is not a plain "…" string')
    return node.lineno - 1, m


def _split_lines(text):
    parts = _EOL_SPLIT_RE.split(text)
    return parts[0::2], parts[1::2] + ['']


def literal_name(text):
    """The name a one-line DISPLAY_NAME assignment holds, or None (none, or not rewritable)."""
    try:
        hit = _literal_name_line(ast.parse(text), _split_lines(text)[0])
    except (SyntaxError, ValueError):
        return None
    return hit[1].group('lit')[1:-1] if hit else None


def set_display_name(text, value):
    """`text` (a strategy file, BOM already stripped) with its DISPLAY_NAME set to `value`; only
    that string changes, a trailing comment stays. Without a DISPLAY_NAME the line goes under
    STRATEGY_NAME, else under the docstring and __future__ imports. ValueError when the file does
    not parse, holds a DISPLAY_NAME rename cannot rewrite, or `value` cannot sit in "…"."""
    if '"' in value or '\\' in value or _EOL_SPLIT_RE.search(value):
        raise ValueError('the name cannot be written as a plain "…" string')
    tree = ast.parse(text)
    lines, eols = _split_lines(text)
    hit = _literal_name_line(tree, lines)
    if hit:
        i, m = hit
        lines[i] = lines[i][:m.start('lit')] + '"' + value + '"' + lines[i][m.end('lit'):]
    else:
        after = 0
        for node in tree.body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name) and node.targets[0].id == 'STRATEGY_NAME'
                    and node.col_offset == 0 and node.lineno == node.end_lineno):
                after = node.end_lineno
                break
        else:
            for k, node in enumerate(tree.body):
                is_doc = (k == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                          and isinstance(node.value.value, str))
                if is_doc or (isinstance(node, ast.ImportFrom) and node.module == '__future__'):
                    after = node.end_lineno
                else:
                    break
        if after and not eols[after - 1]:
            raise ValueError('nowhere to put DISPLAY_NAME without touching another line')
        eol = (eols[after - 1] if after else '') or next((e for e in eols if e), '\n')
        lines.insert(after, 'DISPLAY_NAME = "' + value + '"')
        eols.insert(after, eol)
    return ''.join(a + b for a, b in zip(lines, eols))


def _shown_names(skip):
    """What the sidebar shows for every other strategy: its DISPLAY_NAME, or its code (folder /
    file stem and STRATEGY_NAME — the desktop shows the one, the web the other)."""
    sdir = _REPO_ROOT / 'strategies'
    try:
        entries = sorted(os.listdir(sdir))
    except OSError:
        return
    for entry in entries:
        if entry.startswith('.') or entry == '__pycache__' or entry.startswith('TEMPLATE'):
            continue
        full = sdir / entry
        p = full / 'strategy.py' if full.is_dir() else (full if entry.endswith('.py') else None)
        if p is None or not p.is_file() or p.resolve() == skip:
            continue
        try:
            with open(p, encoding='utf-8-sig', errors='replace') as f:
                src = f.read(65536)
        except OSError:
            continue
        found = {}
        try:
            for node in ast.walk(ast.parse(src)):
                if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                        and isinstance(node.value.value, str)):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id in ('DISPLAY_NAME', 'STRATEGY_NAME'):
                            found.setdefault(t.id, node.value.value)
        except (SyntaxError, ValueError):
            pass
        shown = (found.get('DISPLAY_NAME') or '').strip()
        if shown:
            yield shown
        else:
            yield entry[:-3] if p == full else entry
            if found.get('STRATEGY_NAME'):
                yield found['STRATEGY_NAME']


def _rekey_versions(vdir, items, *codes):
    """Entries still holding the raw-bytes hash get the name-blind one, when their code is at
    hand (the given bytes, or the entry's own blob). The stored code is unchanged — only how its
    hash is spelled — and without this a version minted before the rule would read as edited
    the moment its strategy is renamed or restored under another name. True when any changed."""
    known = {raw_code_hash(b): code_hash(b) for b in codes}
    changed = False
    for i in items:
        h = i.get('code_hash')
        if not isinstance(h, str):
            continue
        if h not in known:
            try:
                code = load_json(vdir / f"v{i.get('n')}.json", encoding='utf-8').get('code')
            except (OSError, ValueError, AttributeError):
                code = None
            if isinstance(code, str):
                b = code.encode('utf-8')
                known.setdefault(raw_code_hash(b), code_hash(b))
        if known.get(h, h) != h:
            i['code_hash'] = known[h]
            changed = True
    return changed


def rekey_current(name, src):
    """The live tick's drift check, once per new file content: is the file the `current`
    version's code under another DISPLAY_NAME, with an entry still on the raw-bytes hash (a
    rename made in chat)? Then that entry is re-spelled name-blind and True comes back — no
    drift. Reads one blob, never waits for the lock (the tick must not stall)."""
    vdir = versions_dir(name)
    try:
        with versions_lock(name, timeout=0):
            idx = load_index(name) or {}
            items = [i for i in (idx.get('items') or []) if isinstance(i, dict)]
            cur = next((i for i in items if i.get('n') == idx.get('current')), None)
            if cur is None:
                return False
            code = load_json(vdir / f"v{cur.get('n')}.json", encoding='utf-8').get('code')
            if not isinstance(code, str):
                return False
            b = code.encode('utf-8')
            if code_hash(b) != code_hash(src) or not hash_matches(b, cur.get('code_hash')):
                return False
            if cur.get('code_hash') != code_hash(b):
                cur['code_hash'] = code_hash(b)
                idx['items'] = items
                _write_index(vdir, idx)
            return True
    except (TimeoutError, OSError, ValueError, AttributeError):
        return False


def _write_index(vdir, idx):
    _replace_bytes(vdir / 'index.json', json.dumps(idx, indent=2).encode('utf-8'))


def _backtest_running(name):
    """Does a backtest of `name` hold lib/runner's per-strategy lock (BACKTEST_LOCK) right now —
    the agent's, a scan's, a restore's re-run, 更新績效? Probed, never waited for."""
    p = _REPO_ROOT / 'strategies' / str(name) / '.backtest.lock'
    try:
        fd = os.open(p, os.O_RDWR)
    except OSError:
        return False
    try:
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif msvcrt is not None:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return True
        if fcntl is None and msvcrt is not None:
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        return False
    finally:
        os.close(fd)


def rename(name, display_name):
    """Set strategy `name`'s DISPLAY_NAME — the sidebar's 改名, no agent turn. Only that one
    string changes: the folder, STRATEGY_NAME and every version stay as they are, and the code
    hash ignores the line (canon strategy-versions §2), so a live strategy is not flagged as
    edited and the next backtest mints nothing. Returns {"path", "display_name", "changed"}.
    The name is recorded as the user's (USER_NAME) and stays on when a version is restored, so the
    agent calls this only for a name the user asked for.

    Raises with a code (same attribute as restore()): BAD_NAME (name_problem), DUPLICATE
    (another strategy on this machine already shows that name), NOT_FOUND, JOB_RUNNING (a
    backtest of it is running: the spec locks the menu item then), NOT_LITERAL (the
    file's DISPLAY_NAME is not a line rename can rewrite, the file is not UTF-8 or does not
    parse — the agent can still change it in chat)."""
    value = display_name.strip() if isinstance(display_name, str) else None
    why = name_problem(value)
    if why:
        raise _coded(ValueError(f"bad name ({why})"), 'BAD_NAME')
    path = strategy_source_path(name)
    if path is None:
        raise _coded(FileNotFoundError(f"strategy {name} has no source file"), 'NOT_FOUND')
    if _backtest_running(name):
        raise _coded(RuntimeError(f"a backtest of {name} is running"), 'JOB_RUNNING')
    want = _name_fold(value)
    if any(_name_fold(s) == want for s in _shown_names(path.resolve())):
        raise _coded(ValueError("another strategy already has this name"), 'DUPLICATE')
    vdir = versions_dir(name)
    # versions_lock creates versions/; a never-backtested strategy has no index to rewrite
    lock = versions_lock(name) if vdir.is_dir() else contextlib.nullcontext()
    with lock:
        st0 = path.stat()
        before = path.read_bytes()
        bom = _BOM if before.startswith(_BOM) else b''
        try:
            text = before[len(bom):].decode('utf-8')
            if literal_name(text) == value:
                _note_user_name(name, value)
                return {'path': str(path), 'display_name': value, 'changed': False}
            after = bom + set_display_name(text, value).encode('utf-8')
        except (UnicodeDecodeError, SyntaxError, ValueError) as e:
            raise _coded(ValueError(f"cannot rename here: {e}"), 'NOT_LITERAL') from None
        if code_hash(after) != code_hash(before) or literal_name(after[len(bom):].decode('utf-8')) != value:
            raise _coded(ValueError("cannot rename here: the rewrite would change the code"),
                         'NOT_LITERAL')
        idx = load_index(name) if vdir.is_dir() else None
        if idx is not None:
            items = [i for i in (idx.get('items') or []) if isinstance(i, dict)]
            # before the file: a crash in between leaves name-blind entries over the old file,
            # which still match it
            if _rekey_versions(vdir, items, before):
                idx['items'] = items
                _write_index(vdir, idx)
        _replace_bytes(path, after)
        _note_user_name(name, value)
        # Wei: a renamed strategy keeps its place. The desktop sorts by "touched last" from this
        # file's mtime; a rename is not touching the code, so the old mtime goes back on
        try:
            os.utime(path, ns=(st0.st_atime_ns, st0.st_mtime_ns))
        except OSError:
            pass
    return {'path': str(path), 'display_name': value, 'changed': True}


# versions/user_name.json {"name", "at"}: the name the user gave, and when. Not in index.json: the
# runner writes that file whole on every mint and would drop it. Not uploaded, not copied to a cloud machine.
USER_NAME = 'user_name.json'


def _note_user_name(name, value):
    """Never raises: the rename or restore around it has to land without this record too."""
    try:
        os.makedirs(versions_dir(name), exist_ok=True)
        _replace_bytes(versions_dir(name) / USER_NAME,
                       json.dumps({'name': value, 'at': int(time.time())}, ensure_ascii=False).encode('utf-8'))
    except OSError as e:
        logging.warning("user name of %s not recorded: %s", name, e)


def _user_name(name):
    """(name, at) the user gave, or None: never renamed, or a record that does not read as one."""
    try:
        doc = load_json(versions_dir(name) / USER_NAME, encoding='utf-8')
        value, at = doc.get('name'), doc.get('at')
    except (OSError, ValueError, AttributeError):
        return None
    ok = not name_problem(value) and isinstance(at, (int, float)) and not isinstance(at, bool)
    return (value, at) if ok else None


def _restore_name(name, items, current, before, st, code, entry):
    """The name to put over the one in the version's own code, or None to leave that one.
    The user's name wins, except over a version backtested after the rename under another name:
    that name came later. Never renamed → the version's own, so a long-only name does not stay
    on code that also shorts."""
    own = literal_name(code.lstrip('\ufeff'))
    user = _user_name(name)
    if user:
        return None if own is not None and (entry.get('at') or 0) > user[1] else user[0]
    try:
        shown = literal_name(before.decode('utf-8-sig'))
    except UnicodeDecodeError:
        return None
    if shown is None or own is None:
        return shown
    # Renamed in the sidebar before USER_NAME existed. rename() puts the old mtime back (an agent's
    # write does not), so the file is older than its version's backtest (`at` is whole seconds), its
    # ctime is later, and it shows another name than that version. ctime: a name the agent fixed
    # while the backtest ran also predates `at`, with mtime = ctime.
    cur = next((i for i in items if i.get('n') == current), None)
    if (cur is None or not hash_matches(before, cur.get('code_hash'))
            or st.st_mtime >= (cur.get('at') or 0) + 1 or st.st_ctime < st.st_mtime + 1):
        return None
    try:
        stored = load_json(versions_dir(name) / f"v{cur['n']}.json", encoding='utf-8').get('code')
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(stored, str) or literal_name(stored.lstrip('\ufeff')) == shown:
        return None
    if not name_problem(shown):
        _note_user_name(name, shown)   # the restore gives the file a new mtime: not recognisable again
    return shown


def _with_name(code, name):
    """v's code showing `name`; unchanged when its DISPLAY_NAME is not a line rename can rewrite."""
    bom = '\ufeff' if code.startswith('\ufeff') else ''
    body = code[len(bom):]
    if literal_name(body) == name:
        return code
    try:
        return bom + set_display_name(body, name)
    except (SyntaxError, ValueError):
        return code


def _coded(exc, code):
    """Tag a refusal with a stable code for the runtime's direct command (UPDATE_REQUIRED /
    LIVE / NO_VERSION …), keeping the exception type the agent-facing contract names."""
    exc.restore_code = code
    return exc


def _replace_bytes(path, data, attempts=5):
    """tmp + os.replace, retried: on Windows the replace loses to a reader holding the target
    open (a live tick importing strategy.py, the reporter reading stats.json)."""
    path = Path(path)
    tmp = path.with_name(path.name + '.restore.tmp')
    with open(tmp, 'wb') as f:
        f.write(data)
    for i in range(attempts):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == attempts - 1:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            time.sleep(0.2)


def _stash_results(name):
    """Move RESTORE_STASHED out of strategies/<name>/ into versions/pre-restore/ (one slot:
    replaced as a whole when there is something to move, left alone when there is not — a
    second restore after a failed re-run must not wipe the first one's copies). Best-effort
    per file: the code is already restored, and the re-run overwrites a straggler anyway."""
    out = _REPO_ROOT / 'strategies' / str(name)
    present = [f for f in RESTORE_STASHED if (out / f).is_file()]
    if not present:
        return []
    slot = versions_dir(name) / 'pre-restore'
    shutil.rmtree(slot, ignore_errors=True)
    slot.mkdir(parents=True, exist_ok=True)
    stuck = []
    for f in present:
        for i in range(5):
            try:
                os.replace(out / f, slot / f)
                break
            except FileNotFoundError:
                break
            except OSError:
                time.sleep(0.2)
        else:
            # could not move it (Windows: a reader holds it open) — delete rather than leave
            # another version's numbers beside the restored code; the re-run rewrites it
            try:
                os.remove(out / f)
            except FileNotFoundError:
                pass
            except OSError:
                stuck.append(f)
    return stuck


def _save_unversioned(vdir, data):
    """The current file before it is overwritten: versions/pre-restore.py is the newest, older
    ones shift to pre-restore.1.py / .2.py (PRE_RESTORE_KEEP in all) — two restores over two
    different unbacktested edits keep both."""
    names = ['pre-restore.py'] + [f'pre-restore.{i}.py' for i in range(1, PRE_RESTORE_KEEP)]
    for i in range(len(names) - 1, 0, -1):
        try:
            os.replace(vdir / names[i - 1], vdir / names[i])
        except FileNotFoundError:
            pass
    _replace_bytes(vdir / names[0], data)


def restore(name, v):
    """Make version v the current one again, in place (canon §3/§5): its code goes back into
    the strategy file and index.json's `current` points at v — no new version number.
    Returns {"path", "version", "inplace", "backed_up", "stuck"} (stuck: result files that
    could neither be moved aside nor deleted — Windows sharing violations; normally []).

    It does not re-run the backtest; the caller must (the workspace's direct command does it
    in the background with BLAVE_QUIET=1; the agent runs BLAVE_MODE=backtest itself —
    references/strategy-code.md › Restoring a version). That run mints nothing: its code
    equals v's, and the runner's same-code rule keeps `current` on v.

    REFUSES, before touching any file, when the strategy is funded: a live strategy
    re-imports strategy.py every bar, so an in-place restore flips a real position with
    no warning (the 2026-08-05 incident's shape). Raises instead of returning a message
    so the refusal cannot be read as success, and reads the amounts through
    lib.portfolio.strategy_amounts() so the UI-authoritative mirror applies here too.
    An unreadable config raises out of here as well — the gate fails closed.

    Then, inside the index lock:
      - the amounts are read again: the first read happened before waiting for the lock.
      - v must be in the index, not only have a blob on disk (a half-pruned version would
        otherwise restore as "not in place" and mint a copy of itself).
      - the file's current code matches no stored version (an edit nobody backtested, a hand
        edit) → saved to versions/pre-restore.py first (older saves shift to .1 / .2),
        backed_up=True. No version holds that code, so overwriting it would lose it for good.
      - v's code is written back byte for byte, its DISPLAY_NAME included, unless the user
        renamed the strategy (_restore_name; the hash ignores that line) — tmp +
        os.replace, an amount-0 strategy still in the order settings imports this file on its
        next bar.
      - the written bytes hash to v's code_hash → current = v, last_note = v's VERSION_NOTE,
        entries still on the raw-bytes hash re-spelled name-blind (_rekey_versions)
        (otherwise the next edit that forgets to update the note stores v's old line as its
        summary), drift.json removed. They don't (a non-UTF-8 original, decoded with
        'replace' when minted) → current untouched, inplace=False, and the re-run mints a
        new version as it always did.
      - stats.json / scan.json / wf.json / pnl.png / backtest_state.json move to versions/pre-restore/: they came
        from other code, and until the re-run finishes every reader must see "no backtest",
        never v's code beside another version's numbers."""
    from lib.portfolio import strategy_amounts   # lazy: heavy module, only needed here
    # The gate below reads manager/ CWD-RELATIVE (load_portfolio_config, the UI-mirror
    # choke point). Called from anywhere else — an SSH BYO agent sitting in strategies/,
    # exactly the divergence canon §6 names — that read returns the empty default, the
    # gate passes, and a live strategy's file gets overwritten. Refuse instead.
    if Path.cwd().resolve() != _REPO_ROOT.resolve():
        raise _coded(RuntimeError(
            f"restore() must run from the workspace root ({_REPO_ROOT}) — the live-strategy "
            f"gate reads manager/portfolio_config.json relative to the working directory"), 'CWD')
    try:
        amount = float(strategy_amounts().get(name) or 0)
    except Exception as e:
        raise _coded(e, 'CONFIG_UNREADABLE')
    if amount > 0:
        raise _coded(ValueError(
            f"{name} is live (amount {amount:g} > 0) — restoring its code in place would "
            f"flip a real position on the next bar. Build the change as a new strategy "
            f"instead: references/strategy-code.md › Editing a live strategy."), 'LIVE')
    v = int(v)
    vdir = versions_dir(name)
    if not (vdir / f'v{v}.json').is_file():   # checked before the lock creates versions/
        have = [i.get('n') for i in list_versions(name) if 'n' in i]
        raise _coded(FileNotFoundError(
            f"{name} has no v{v} on this machine — only the last {VERSIONS_KEEP} versions "
            f"are kept (have: {have or 'none'})"), 'NO_VERSION')
    path = strategy_source_path(name)
    if path is None:
        raise _coded(FileNotFoundError(f"strategy {name} has no source file to restore into"),
                     'NO_SOURCE')
    with versions_lock(name):
        try:
            blob = load_json(vdir / f'v{v}.json', encoding='utf-8')
            code = blob['code']
            if not isinstance(code, str) or not code:
                raise ValueError('no code stored')
        except FileNotFoundError:   # pruned between the check above and the lock
            raise _coded(FileNotFoundError(
                f"{name} has no v{v} on this machine — only the last {VERSIONS_KEEP} versions "
                f"are kept"), 'NO_VERSION') from None
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise _coded(ValueError(f"{name} v{v} is unreadable: {e}"), 'NO_VERSION') from None
        try:
            amount = float(strategy_amounts().get(name) or 0)
        except Exception as e:
            raise _coded(e, 'CONFIG_UNREADABLE')
        if amount > 0:
            raise _coded(ValueError(
                f"{name} is live (amount {amount:g} > 0) — restoring its code in place would "
                f"flip a real position on the next bar. Build the change as a new strategy "
                f"instead: references/strategy-code.md › Editing a live strategy."), 'LIVE')
        idx   = load_index(name)
        if idx is None and (vdir / 'index.json').exists():
            raise _coded(FileNotFoundError(
                f"{name}: the version list (versions/index.json) cannot be read — run one "
                f"backtest to rebuild it from the stored versions, then restore v{v}"), 'NO_VERSION')
        idx   = idx or {}
        items = [i for i in (idx.get('items') or []) if isinstance(i, dict)]
        entry = next((i for i in items if i.get('n') == v), None)
        if entry is None:
            raise _coded(FileNotFoundError(
                f"{name} v{v} is no longer in the version list — only the last "
                f"{VERSIONS_KEEP} versions are kept"), 'NO_VERSION')
        before = path.read_bytes()
        backed_up = not any(hash_matches(before, i.get('code_hash')) for i in items)
        if backed_up:
            _save_unversioned(vdir, before)
        stored_code = code.encode('utf-8')
        shown = _restore_name(name, items, idx.get('current'), before, path.stat(), code, entry)
        want = (_with_name(code, shown) if shown else code).encode('utf-8')
        try:
            if before != want:
                _replace_bytes(path, want)
            stored = blob.get('code_hash') or entry.get('code_hash')
            inplace = (hash_matches(stored_code, stored)
                       and code_hash(path.read_bytes()) == code_hash(stored_code))
            if inplace:
                _rekey_versions(vdir, items, stored_code)
                idx.update({'v': idx.get('v', 1), 'current': v, 'last_note': version_note_of(code),
                            'items': items})
                _replace_bytes(vdir / 'index.json', json.dumps(idx, indent=2).encode('utf-8'))
        except BaseException:
            # the file must not stay on v's code while current still points elsewhere
            # (another version's numbers beside it, a drift flag on the next bar)
            if before != want:
                try:
                    _replace_bytes(path, before)
                except OSError:
                    pass
            raise
        if inplace:
            try:
                os.remove(vdir / 'drift.json')
            except OSError:
                pass
        stuck = _stash_results(name)
    return {'path': str(path), 'version': v, 'inplace': inplace, 'backed_up': backed_up,
            'stuck': stuck}
