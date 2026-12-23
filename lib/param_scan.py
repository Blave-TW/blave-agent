"""
Utilities for 2D parameter scanning and plateau detection.

Usage:
    from lib.param_scan import nice_grid, percentile_thresholds, scan_until_interior, write_scan, plot_heatmap

Canonical scan flow: nice_grid / percentile_thresholds (axes anchored on the current
constants) → scan_until_interior (scan_grid → find_plateau, then on_edge → extend_axis →
rescan until the plateau is interior or a stop is hit) → write_scan → plot_heatmap.
scan_grid / find_plateau / on_edge / extend_axis stay public for hand-built loops.

Grid size: every axis targets ~15 cells (GRID_N; ≈ 11–21 after nice-step rounding), i.e.
100–400 combos — ≤ 10 s with a vectorized compute_signals (scan time is linear in
combos × bars × one signal pass; 40×40 on two years of 5-min bars is ~45 s; a per-bar
Python loop in compute_signals costs ~0.5 s per cell on 390k bars — vectorize first). A finer step has no trading meaning, and the 3×3
neighbourhood mean degenerates into a single cell when neighbours differ by noise only.
"""

import json
import math
import os
import time

import numpy as np

try:
    from lib.winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace


# api-side cap on each scan.json axis (api/openclaw/agent_strategies.py ingest) — a longer
# axis is refused there and the web 穩健參數 tab stays blank, so refuse it here first
# (write_scan) and never build one (nice_grid coarsens its step instead).
SCAN_MAX_AXIS = 40

# Default target cells per axis (nice_grid n / percentile_thresholds n_parts derive from it).
# 15 → 100–400 combos per grid (≤ 10 s when compute_signals is vectorized); finer steps have no trading meaning
# and turn the plateau's neighbourhood mean into a single-cell pick. 40 stays the hard cap.
GRID_N = 15

# Cells added on the edge side per extension when the plateau lands on a grid border.
EDGE_EXTEND = 5

# scan_until_interior stops extending after this many rounds (Wei 11-23: extend until interior).
# 6 × 5 cells takes a 15-cell axis past the 40 cap, so the coarsened step has had its turn too.
EDGE_MAX_EXTENSIONS = 6

# Whole-scan time budget, first pass included: AGENTS.md › Iteration Brakes skips a scan over ~5 minutes.
SCAN_BUDGET_S = 300


def _nice_candidates(integer=False):
    """Nice-number mantissas within one decade; 2.5 is dropped for integer axes at the
    unit decade (2.5 is not an int; 25 / 250 are fine)."""
    return (1.0, 2.0, 2.5, 5.0, 10.0) if not integer else (1.0, 2.0, 5.0, 10.0)


def nice_step(span, n, integer=False):
    """Round span/(n-1) to the nearest {1, 2, 2.5, 5}×10^k (nearest in ratio, so it is
    scale-free). integer=True → at least 1 and always an int (SMA lengths, hold bars…)."""
    if n < 2 or not np.isfinite(span) or span <= 0:
        return 1 if integer else 1.0
    raw   = float(span) / (n - 1)
    if integer and raw < 1:
        return 1
    k     = np.floor(np.log10(raw))
    base  = 10.0 ** k
    cands = [m * base for m in _nice_candidates(integer and base < 10)]
    step  = min(cands, key=lambda c: abs(np.log10(c / raw)))
    return int(round(step)) if integer else float(step)


def _coarser(step, integer=False):
    """Next nice step above `step` (used when an axis would exceed SCAN_MAX_AXIS)."""
    k     = np.floor(np.log10(step))
    base  = 10.0 ** k
    cands = [m * base for m in _nice_candidates(integer and base < 10)]
    nxt   = min((c for c in cands if c > step * (1 + 1e-9)), default=10.0 * base)
    return int(round(nxt)) if integer else float(nxt)


def nice_grid(lo, hi, n=GRID_N, current=0.0, integer=False, step=None, max_axis=SCAN_MAX_AXIS, floor=None):
    """
    Build one scan axis whose cells are `current + k*step` (k integer) — so the
    strategy's current value is ALWAYS a grid cell and every neighbour sits a clean
    multiple of a nice step away (0.5 → 0, 0.25, 0.5, 0.75, 1.0 …).

    Why: the web 穩健參數 tab marks "you are here" by locating `current` on the axis;
    a percentile linspace (0.065, 0.543, 1.022 …) never contains the file's constant, so
    the tab shows 「不在掃描範圍」 and cannot highlight the current cell.

    Parameters
    ----------
    lo, hi   : range the axis must cover (typically the indicator's p5 / p95, or the
               current value ± a sensible span). `current` is always covered too.
    n        : target number of cells (default GRID_N = 15 → ≈ 11–21 after rounding) —
               the step is (hi-lo)/(n-1) rounded to the nearest {1, 2, 2.5, 5}×10^k.
               Actual length differs a little (nice step + the ends rounded outward, at
               most one extra cell each side). 10–20 cells per axis is the sweet spot:
               100–400 combos (≤ 10 s with vectorized signals), and every neighbour is a step
               that means something in trading terms — a finer grid only makes the
               plateau's neighbourhood mean collapse into a single cell.
    current  : the constant the strategy file holds RIGHT NOW (anchor). Default 0.
    integer  : True for bar-count parameters (SMA period, hold bars): step ≥ 1, int cells.
    step     : override the step (still anchored on current; must be a nice number;
               an integer axis raises on a non-integer step rather than truncating it).
    max_axis : cap on the axis length (api limit 40) — a finer step is coarsened until
               the axis fits, never truncated (truncating would drop `current` or the ends).
    floor    : the smallest value the parameter can take (1 for a bar count, 2 for a window that
               must exceed 1): cells below it are dropped, `current` below it raises. The lattice
               rounds outward from `current`, so a bar-count axis can otherwise start at 0 or -1.

    Returns
    -------
    list of float (or int when integer=True), ascending, containing `current`.
    """
    if not (np.isfinite(lo) and np.isfinite(hi) and np.isfinite(current)):
        raise ValueError(f"nice_grid: lo/hi/current must be finite, got {lo}, {hi}, {current}")
    if integer and not float(current).is_integer():
        raise ValueError(f"nice_grid: integer axis but current={current} is not an integer")
    if floor is not None and current < floor:
        raise ValueError(f"nice_grid: current={current} is below floor={floor}")
    lo, hi = min(lo, hi, current), max(lo, hi, current)
    if step is None:
        step = nice_step(hi - lo, n, integer)
    elif integer:
        if not float(step).is_integer():  # int(2.5) → 2 would silently move every cell
            raise ValueError(f"nice_grid: integer axis but step={step} is not an integer")
        step = int(step)
    else:
        step = float(step)
    if step <= 0:
        raise ValueError(f"nice_grid: step must be positive, got {step}")
    while True:
        k_lo = int(np.floor((lo - current) / step + 1e-9))
        k_hi = int(np.ceil((hi - current) / step - 1e-9))
        if k_hi - k_lo + 1 <= max_axis:
            break
        step = _coarser(step, integer)
    if floor is not None:
        k_lo = max(k_lo, int(np.ceil((floor - current) / step - 1e-9)))
    if integer:
        return [int(round(current + k * step)) for k in range(k_lo, k_hi + 1)]
    # + 0.0 turns a -0.0 cell (current=0.25, k=-1, step 0.25) into 0.0 — the web shows the
    # label verbatim. round(10) matches write_scan / extend_axis so the lattice survives
    # a round-trip through scan.json and _locate.
    return [round(float(current + k * step), 10) + 0.0 for k in range(k_lo, k_hi + 1)]


def percentile_thresholds(series, n_parts=17, current=None):
    """
    Threshold-pair scan axes from an indicator's distribution, on a nice grid anchored
    at the strategy's current constants.
    Returns (entry_vals, exit_vals) — entry covers the upper half [mid, p95], exit the
    lower half [p5, mid] (dead-zone momentum: entry > exit). Both use ONE step =
    (p95-p5)/(n_parts-1) rounded to {1, 2, 2.5, 5}×10^k, each anchored so the current
    ENTRY / EXIT value is a cell (see nice_grid — the web cannot mark an off-grid current).

    Example (n_parts=17, p5=0.065, p95=1.979, current=(0.5, 0.0)):
        step 0.1 → entry_vals [0.5, 0.6, …, 2.0] (current 0.5 < mid, so the axis
        stretches down to cover it), exit_vals [0.0, 0.1, …, 1.1]

    Parameters
    ----------
    series   : pd.Series — indicator values (NaNs ignored)
    n_parts  : int — target cells across p5..p95 (default 17 → each half ≈ 9 cells, so
               the pair is ~100 combos; see GRID_N for why not finer)
    current  : (ENTRY, EXIT) the strategy file holds now — pass `(s.ENTRY_TH, s.EXIT_TH)`.
               None → both anchored at 0 (legacy callers; only right if 0 is on the lattice
               you want).

    Returns
    -------
    entry_vals : list[float] — ENTRY_TH candidates (ascending, contains current entry)
    exit_vals  : list[float] — EXIT_TH candidates (ascending, contains current exit)
    """
    s  = series.dropna()
    lo = float(np.percentile(s, 5))
    hi = float(np.percentile(s, 95))
    mid = (lo + hi) / 2
    cur_entry, cur_exit = (0.0, 0.0) if current is None else (float(current[0]), float(current[1]))
    step = nice_step(hi - lo, n_parts)
    entry_vals = nice_grid(mid, hi, current=cur_entry, step=step)
    exit_vals  = nice_grid(lo, mid, current=cur_exit,  step=step)

    p = np.percentile(s, [0, 5, 25, 50, 75, 95, 100])
    print(f"指標分佈 (n={len(s):,}): "
          f"min={p[0]:.3f}  p5={p[1]:.3f}  p25={p[2]:.3f}  median={p[3]:.3f}  "
          f"p75={p[4]:.3f}  p95={p[5]:.3f}  max={p[6]:.3f}  → step={step}")
    print(f"ENTRY_TH 候選 ({len(entry_vals)}): {entry_vals}")
    print(f"EXIT_TH  候選 ({len(exit_vals)}):  {exit_vals}")
    return entry_vals, exit_vals


def scan_grid(data, compute_signals_fn, row_vals, col_vals,
              row_param='entry_th', col_param='exit_th',
              fee=None, valid_fn=None, warmup=0, skip=None, **_):
    """
    Run a 2D parameter scan and return a Sharpe grid.
    Supports both Type A (single-symbol) and Type C (portfolio) strategies —
    auto-detected from compute_signals_fn's return type.

    Parameters
    ----------
    data              : Type A → DataFrame (OHLCV); Type C → tuple from fetch_data().
                        compute_signals_fn is called on the FULL data so rolling
                        windows are accurate; warmup trims the PnL only.
    compute_signals_fn: compute_signals(data, **kwargs) — must accept row_param and
                        col_param as keyword arguments.
                        Type A: returns pd.Series or (pd.Series, exec_at_close)
                        Type C: returns (weights_mat np.ndarray, price_df[, exec_at_close])
    row_vals          : iterable of row parameter values
    col_vals          : iterable of col parameter values
    row_param         : kwarg name for row values (default 'entry_th')
    col_param         : kwarg name for col values (default 'exit_th')
    fee               : per-side (one-way) fee rate, charged on every |Δw| — required: fee=lib.costs.fee_of(s)
    valid_fn          : (row_val, col_val) → bool; skips invalid combos.
                        Type A threshold default: row > col (entry > exit).
                        Type C default: all combos valid (lambda r, c: True).
                        Pass explicitly to override.
    warmup            : leading bars to skip from PnL (= the longest rolling window in the
                        grid): int, or callable(row_vals, col_vals) → int when a window is
                        an axis — same in scan_until_interior and run_walk_forward
    skip              : set of _cell_key(row, col) left NaN without running them
                        (scan_until_interior's already-scanned cells)

    Returns
    -------
    grid : 2D np.ndarray of Sharpe ratios (NaN for skipped/invalid combos and for
           combos that never traded — a do-nothing cell's Sharpe 0.0 would otherwise
           beat every losing cell and win the plateau in a bear period)
    """
    if fee is None:
        raise ValueError("fee is required: pass fee=lib.costs.fee_of(s) — the strategy's FEE, "
                         "else its market default (references/trading-costs.md)")
    import warnings
    warnings.filterwarnings('ignore', category=FutureWarning)
    import pandas as pd
    from lib.analysis import precise_pnl, compute_stats
    try:
        from lib.progress import Progress
    except ImportError:  # half-updated workspace (lib/progress.py not copied yet) — fail open, no progress lines
        class Progress:
            def __init__(self, *a, **k): pass
            def tick(self, n=1): pass

    row_vals = list(row_vals)
    col_vals = list(col_vals)
    warmup   = _warmup_bars(warmup, row_vals, col_vals)
    grid     = np.full((len(row_vals), len(col_vals)), np.nan)

    # an explicit valid_fn is checked BEFORE compute_signals — an invalid combo
    # (entry ≤ exit) used to pay the full signal pass and then be dropped; that is
    # ~40% of a threshold grid. Without one, the default depends on the result's
    # type (Type A: row > col; Type C: all valid). Cells are listed up front (valid_fn
    # called once per cell) so the progress total matches the cells actually run.
    cells    = [(i, rv, j, cv) for i, rv in enumerate(row_vals) for j, cv in enumerate(col_vals)
                if (valid_fn is None or valid_fn(rv, cv)) and not (skip and _cell_key(rv, cv) in skip)]
    # Progress lines (stdout, every 10 % of the cells) so a long scan shows an ETA in
    # its log and a call cut short by its timeout still shows where it got to.
    progress = Progress('scan', len(cells), 'cells')
    if cells:
        _check_kwargs(compute_signals_fn, row_param, col_param, ('row_param', 'col_param'), 'scan_grid')

    for i, rv, j, cv in cells:
        result = compute_signals_fn(data, **{row_param: rv, col_param: cv})
        progress.tick()

        # ── Type C: (weights_mat, price_df[, exec_at_close]) ──────────────
        if isinstance(result, tuple) and isinstance(result[0], np.ndarray):
            weights_orig, price_df, *_opt = result
            w_orig = weights_orig[warmup:]
            pf     = price_df.iloc[warmup:]
            cl     = pf['close'].values
            op     = pf['open'].values
            n, k   = w_orig.shape
            w_curr = np.vstack([np.zeros((1, k)), w_orig[:-1]])
            w_prev = np.vstack([np.zeros((2, k)), w_orig[:-2]])
            exec_s = np.zeros(n, dtype=bool)
            if _opt:  # honour exec_at_close, same shift as lib/runner.py
                ea = np.asarray(_opt[0], dtype=bool)[warmup:]
                exec_s[1:] = ea[:-1]
            pf_ret, _, delta_w, _ = precise_pnl(cl, op, w_curr, w_prev, exec_s, fee)
            if not np.count_nonzero(np.nan_to_num(delta_w)):
                continue  # 0 trades → leave NaN; Sharpe 0.0 would beat losing cells
            sharpe, *_ = compute_stats(pf_ret, pf['close'].index)

        # ── Type A: pd.Series or (pd.Series, exec_at_close) ──────────────
        else:
            if valid_fn is None and not rv > cv:
                continue
            if isinstance(result, tuple):
                sig, settle = result[0], result[1]
            else:
                sig, settle = result, None
            df_scan = data.iloc[warmup:] if warmup else data
            cl      = df_scan['Close'].values
            op      = df_scan['Open'].values
            n       = len(df_scan)
            sig_s   = sig.iloc[warmup:] if warmup else sig
            pos     = sig_s.ffill().fillna(0).values
            w_curr  = np.empty(n); w_curr[0] = 0.0; w_curr[1:] = pos[:-1]
            w_prev  = np.zeros(n)
            if n >= 2: w_prev[2:] = pos[:-2]
            if settle is not None:
                settle_s = settle.iloc[warmup:] if warmup else settle
                exec_s   = np.zeros(n, dtype=bool)
                exec_s[1:] = settle_s.values.astype(bool)[:-1]
            else:
                exec_s = np.zeros(n, dtype=bool)
            pf_ret, _, delta_w, _ = precise_pnl(cl, op, w_curr, w_prev, exec_s, fee)
            if not np.count_nonzero(np.nan_to_num(delta_w)):
                continue  # 0 trades → leave NaN; Sharpe 0.0 would beat losing cells
            sharpe, *_ = compute_stats(pf_ret, df_scan.index)

        if np.isfinite(sharpe):
            grid[i, j] = sharpe

    return grid


def find_plateau(grid, row_vals=None, col_vals=None, window=1):
    """
    Find the most robust cell in a 2D Sharpe grid by neighbourhood-average.

    Parameters
    ----------
    grid      : 2D np.ndarray of Sharpe ratios (NaN for invalid combos)
    row_vals  : list of row parameter values (optional, returned for convenience)
    col_vals  : list of col parameter values (optional, returned for convenience)
    window    : neighbourhood radius (default 1 = 3×3 neighbourhood)

    Returns
    -------
    best_idx   : (row, col) tuple of best plateau cell
    nbr_mean   : 2D array of neighbourhood-average Sharpe  ← array, NOT a scalar
    best_row   : row_vals[best_idx[0]] if row_vals provided, else None
    best_col   : col_vals[best_idx[1]] if col_vals provided, else None
    best_sharpe: float — neighbourhood-average Sharpe at the best cell (use this for printing)

    Typical usage:
        best_idx, _, best_row, best_col, best_sharpe = find_plateau(grid, ROW_VALS, COL_VALS)
        print(f"Best: row={best_row}  col={best_col}  plateau_sharpe={best_sharpe:.3f}")
    """
    rows, cols = grid.shape
    nbr_mean   = np.full((rows, cols), np.nan)

    for i in range(rows):
        for j in range(cols):
            if np.isnan(grid[i, j]):
                continue
            nb = [
                grid[i + di, j + dj]
                for di in range(-window, window + 1)
                for dj in range(-window, window + 1)
                if 0 <= i + di < rows and 0 <= j + dj < cols
                and not np.isnan(grid[i + di, j + dj])
            ]
            if nb:
                nbr_mean[i, j] = np.mean(nb)

    if np.all(np.isnan(nbr_mean)):
        raise ValueError(
            "find_plateau: every grid cell is NaN — no parameter combo produced a single "
            "trade (or all were invalid). Widen the scan ranges toward the indicator's "
            "actual value range instead of picking from this grid."
        )
    best_idx    = np.unravel_index(np.nanargmax(nbr_mean), nbr_mean.shape)
    best_row    = row_vals[best_idx[0]] if row_vals is not None else None
    best_col    = col_vals[best_idx[1]] if col_vals is not None else None
    best_sharpe = float(nbr_mean[best_idx])
    return best_idx, nbr_mean, best_row, best_col, best_sharpe


def on_edge(best_idx, shape):
    """
    Which grid borders the plateau cell sits on — a plateau on a border was only
    measured on a truncated neighbourhood and the real optimum may lie outside the
    scanned range, so the axis is extended on that side and scanned again
    (scan_until_interior repeats this until the plateau is interior).

    Parameters
    ----------
    best_idx : (i, j) from find_plateau
    shape    : grid.shape — (len(row_vals), len(col_vals))

    Returns
    -------
    list of (axis, side): axis 0 = rows (row_vals), 1 = cols (col_vals);
    side 'lo' = first cell, 'hi' = last cell. Empty list (falsy) when the plateau is
    interior; a corner returns two entries. An axis of length 1 (a 1×N scan) is never
    reported — its only cell is both ends, and there is no step to extend it by.

        for axis, side in on_edge(best_idx, grid.shape):
            ...extend row_vals (axis 0) or col_vals (axis 1) with extend_axis(vals, side)
    """
    edges = []
    for axis in (0, 1):
        k, n = int(best_idx[axis]), int(shape[axis])
        if not 0 <= k < n:
            raise ValueError(f"on_edge: best_idx {tuple(best_idx)} is off a grid of shape {tuple(shape)}")
        if n < 2:
            continue
        if k == 0:
            edges.append((axis, 'lo'))
        if k == n - 1:
            edges.append((axis, 'hi'))
    return edges


def extend_axis(vals, side, k=EDGE_EXTEND, floor=None, max_axis=SCAN_MAX_AXIS, ceil=None):
    """
    Add k cells beyond one end of a nice_grid axis, at the axis's own step, so the
    lattice (and the current cell on it) stays intact. One extension step of
    scan_until_interior, which repeats it until the plateau is interior; the rescans
    stay inside the same scan step under AGENTS.md › Iteration Brakes.

    Parameters
    ----------
    vals     : ascending, uniform-step axis (nice_grid / percentile_thresholds output;
               a plain range() works too)
    side     : 'lo' → prepend below vals[0]; 'hi' → append above vals[-1]
    k        : cells to add (default EDGE_EXTEND = 5); clipped so the axis never exceeds
               max_axis (api cap 40) — at 40 the axis comes back unchanged
    floor    : optional lower bound; cells below it are dropped (bar counts: floor=1,
               so a 'lo' extension never asks for a negative window)
    max_axis : api cap on the axis length
    ceil     : optional upper bound; cells above it are dropped (a percentile 100, an RSI 100)

    Returns
    -------
    list — same element type as vals (int axis stays int), ascending, step unchanged
    """
    vals = list(vals)
    if len(vals) < 2:
        raise ValueError(f"extend_axis: need at least 2 cells to infer the step, got {vals}")
    if side not in ('lo', 'hi'):
        raise ValueError(f"extend_axis: side must be 'lo' or 'hi', got {side!r}")
    integer = all(isinstance(v, (int, np.integer)) and not isinstance(v, (bool, np.bool_)) for v in vals)
    diffs   = np.diff(np.asarray(vals, dtype=float))
    step    = float(diffs[0])
    if step <= 0 or not np.allclose(diffs, step, rtol=1e-6, atol=1e-12):
        raise ValueError(f"extend_axis: axis must be ascending with one uniform step, got {vals}")
    k = max(0, min(int(k), max_axis - len(vals)))
    if side == 'lo':
        new = [vals[0] - m * step for m in range(k, 0, -1)]
    else:
        new = [vals[-1] + m * step for m in range(1, k + 1)]
    new = [int(round(v)) for v in new] if integer else [round(float(v), 10) for v in new]
    if floor is not None:
        new = [v for v in new if v >= floor]
    if ceil is not None:
        new = [v for v in new if v <= ceil]
    return new + vals if side == 'lo' else vals + new


def _cell_key(row, col):
    return (round(float(row), 10), round(float(col), 10))


def _is_int_axis(vals):
    return all(isinstance(v, (int, np.integer)) and not isinstance(v, (bool, np.bool_)) for v in vals)


def _grow(vals, side, anchor, floor, ceil, k=EDGE_EXTEND, max_axis=SCAN_MAX_AXIS):
    """One extension of one side. Room for k more cells → k cells at that end's step. No room
    (40 cap) → the next nice step, anchored on `anchor` and k of the new steps past that end,
    the way nice_grid coarsens rather than truncates. When the step would jump past floor /
    ceil, the bound itself becomes the last cell, so a plateau is only called 'bound' once the
    bound was scanned. Returns the old list when the side cannot grow."""
    vals = list(vals)
    integer = _is_int_axis(vals)
    if (side == 'lo' and floor is not None and vals[0] <= floor) or \
       (side == 'hi' and ceil is not None and vals[-1] >= ceil):
        return vals
    # the far end's own step: the other end may hold a bound cell off the lattice
    step = vals[1] - vals[0] if side == 'lo' else vals[-1] - vals[-2]
    if len(vals) + k <= max_axis:
        new = [vals[0] - m * step for m in range(k, 0, -1)] if side == 'lo' else \
              [vals[-1] + m * step for m in range(1, k + 1)]
        new = [int(round(v)) for v in new] if integer else [round(float(v), 10) for v in new]
        out = new + vals if side == 'lo' else vals + new
    else:
        step = _coarser(float(step), integer)
        lo, hi = (vals[0] - k * step, vals[-1]) if side == 'lo' else (vals[0], vals[-1] + k * step)
        out = nice_grid(lo, hi, current=anchor, integer=integer, step=step, max_axis=max_axis)
    out = [v for v in out if (floor is None or v >= floor) and (ceil is None or v <= ceil)]
    if len(out) < 2:
        return vals
    if side == 'lo' and floor is not None and out[0] > floor and len(out) < max_axis:
        out = [int(math.ceil(floor)) if integer else round(float(floor), 10)] + out
    if side == 'hi' and ceil is not None and out[-1] < ceil and len(out) < max_axis:
        out = out + [int(math.floor(ceil)) if integer else round(float(ceil), 10)]
    grew = out[0] < vals[0] if side == 'lo' else out[-1] > vals[-1]
    return out if grew else vals


def _budget_s(max_seconds, started):
    """max_seconds, cut to the agent turn's iteration deadline when lib/iterate has one."""
    try:
        from lib.iterate import turn
        t = turn() or {}
    except Exception:
        t = {}
    if t.get("deadline"):
        return min(max_seconds, max(t["deadline"] - started, 0))
    return max_seconds


def scan_until_interior(data, compute_signals_fn, row_vals, col_vals, current=None,
                        row_floor=None, row_ceil=None, col_floor=None, col_ceil=None,
                        max_extensions=EDGE_MAX_EXTENSIONS, max_seconds=SCAN_BUDGET_S,
                        window=1, warmup=0, **scan_kw):
    """
    The scan step in one call: scan_grid → find_plateau, and while the plateau sits on a
    grid border, extend that side (EDGE_EXTEND cells, same step; an axis at the 40 cap is
    coarsened to the next nice step instead), rescan and find the plateau again. Cells
    already scanned are not run again. All of it is one scan step under AGENTS.md ›
    Iteration Brakes.

    Stops (the first that holds):
      'interior'   the plateau is off every border → adopt it
      'bound'      every border it sits on is row_/col_floor or ceil itself, already scanned
                   (bar count 1, a percentile 100); a step that would jump past the bound
                   adds the bound as the last cell first
      'extensions' max_extensions (EDGE_MAX_EXTENSIONS = 6) extensions done
      'time'       the next rescan's estimate (seconds per cell so far × new cells) would end
                   past max_seconds (SCAN_BUDGET_S = 300, first pass included; cut to the
                   turn's iteration deadline when there is one)
    Anything but 'interior' leaves the plateau on a border: do not adopt it on your own.

    Parameters
    ----------
    data, compute_signals_fn, row_vals, col_vals : as scan_grid (start axes from
               nice_grid / percentile_thresholds)
    current  : (row, col) the strategy file holds — anchors a coarsened axis so the
               current cell stays on it; None → the plateau's value on that axis
    row_floor, row_ceil, col_floor, col_ceil : physical bounds per axis (bar counts:
               floor=1; a window that must exceed 1: floor=2; a percentile: 0 / 100)
    max_extensions, max_seconds : the stops above
    window   : find_plateau neighbourhood radius
    warmup   : int, or callable(row_vals, col_vals) → int when it follows the axes (the
               longest window grows with the axis); a changed warmup rescans every cell
    **scan_kw: row_param, col_param, fee (required), valid_fn → scan_grid

    Returns
    -------
    dict: grid, row_vals, col_vals, nbr_mean, best_idx, best_row, best_col, best_sharpe
          (the last full grid — write_scan it), edges (on_edge of the last plateau; [] when
          interior), interior, stop, extensions, evaluated (combos with a Sharpe across every
          pass — pass it to write_scan(evaluated=…)), seconds, path (per pass: best_row,
          best_col, best_sharpe, edges, shape)
    """
    started = time.time()
    budget = _budget_s(max_seconds, started)
    rows, cols = list(row_vals), list(col_vals)
    bounds = {0: (row_floor, row_ceil), 1: (col_floor, col_ceil)}
    valid_fn = scan_kw.get('valid_fn')
    cache, seen = {}, set()
    cache_warmup = None
    scan_s, cells_run = 0.0, 0
    extensions, path, grown = 0, [], []
    names = (scan_kw.get('row_param', 'entry_th'), scan_kw.get('col_param', 'exit_th'))
    while True:
        w = _warmup_bars(warmup, rows, cols)
        if w != cache_warmup:
            cache, cache_warmup = {}, w
        todo = [(r, c) for r in rows for c in cols
                if _cell_key(r, c) not in cache and (valid_fn is None or valid_fn(r, c))]
        t1 = time.time()
        try:
            part = scan_grid(data, compute_signals_fn, rows, cols, warmup=w, skip=set(cache), **scan_kw)
        except ValueError as e:
            # same object re-raised: its type and traceback (the error report's fingerprint) stay
            if extensions and type(e) is ValueError and len(e.args) == 1 and isinstance(e.args[0], str):
                e.args = (f"{e.args[0]} — {_grown_hint(grown, names)}",)
            raise
        scan_s += time.time() - t1
        cells_run += len(todo)
        grid = np.full((len(rows), len(cols)), np.nan)
        for i, r in enumerate(rows):
            for j, c in enumerate(cols):
                key = _cell_key(r, c)
                if key not in cache:
                    cache[key] = part[i, j]
                grid[i, j] = cache[key]
                if np.isfinite(grid[i, j]):
                    seen.add(key)
        best_idx, nbr_mean, best_row, best_col, best_sharpe = find_plateau(grid, rows, cols, window)
        edges = on_edge(best_idx, grid.shape)
        path.append({'best_row': best_row, 'best_col': best_col, 'best_sharpe': round(best_sharpe, 4),
                     'edges': edges, 'shape': grid.shape})
        if not edges:
            stop = 'interior'
            break
        if extensions >= max_extensions:
            stop = 'extensions'
            break
        new = {0: rows, 1: cols}
        for axis, side in edges:
            anchor = current[axis] if current is not None else (best_row, best_col)[axis]
            new[axis] = _grow(new[axis], side, anchor, *bounds[axis])
        if new[0] == rows and new[1] == cols:
            stop = 'bound'
            break
        w_next = _warmup_bars(warmup, new[0], new[1]) if callable(warmup) else w
        pending = sum(1 for r in new[0] for c in new[1]
                      if (w_next != w or _cell_key(r, c) not in cache) and (valid_fn is None or valid_fn(r, c)))
        if time.time() - started + scan_s / max(cells_run, 1) * pending > budget:
            stop = 'time'
            break
        old = {0: rows, 1: cols}
        grown = [(axis, side, new[axis][0] if side == 'lo' else new[axis][-1]) for axis, side in edges
                 if (new[axis][0] < old[axis][0] if side == 'lo' else new[axis][-1] > old[axis][-1])]
        rows, cols = new[0], new[1]
        extensions += 1
    out = {'grid': grid, 'row_vals': rows, 'col_vals': cols, 'nbr_mean': nbr_mean, 'best_idx': best_idx,
           'best_row': best_row, 'best_col': best_col, 'best_sharpe': best_sharpe, 'edges': edges,
           'interior': not edges, 'stop': stop, 'extensions': extensions, 'evaluated': len(seen),
           'seconds': round(time.time() - started, 1), 'path': path}
    where = "interior" if not edges else "still on the " + ", ".join(
        f"{names[a]} {s} border" for a, s in edges) + f" (stop: {stop})"
    print(f"Scan: {extensions} extension(s), plateau {names[0]}={best_row}, {names[1]}={best_col} "
          f"nbr Sharpe={best_sharpe:.2f}, {where}; grid {len(rows)}×{len(cols)}; "
          f"parameter sets evaluated in this scan: {len(seen)}; {out['seconds']}s")
    return out


def _grown_hint(grown, names):
    """What the failing extension pass added, per side, and the bound that keeps it out."""
    out = []
    for axis, side, end in grown:
        name, which = names[axis], ('row', 'col')[axis]
        if side == 'lo':
            out.append(f"this extension pass grew {name} down to {end}; if {name} cannot go that low, "
                       f"pass {which}_floor= its lowest valid value (a bar count: {which}_floor=1)")
        else:
            out.append(f"this extension pass grew {name} up to {end}; if {name} cannot go that high, "
                       f"pass {which}_ceil= its highest valid value (a percentile: {which}_ceil=100)")
    return "; ".join(out) or "this extension pass added cells beyond the axes you gave"


def _grid_json(a):
    """2D array → nested lists, NaN/inf → None (JSON null), rounded to 4 dp."""
    return [[None if not np.isfinite(v) else round(float(v), 4) for v in row]
            for row in np.asarray(a, dtype=float)]


def _locate(val, vals):
    """Index of the grid value closest to val, or None if even that one is not
    (tightly) equal — so a fine step on large values can never match several cells."""
    val = round(float(val), 10)  # same rounding as the axis (nice_grid / write_scan)
    arr = np.asarray(vals, dtype=float)
    k   = int(np.argmin(np.abs(arr - val)))
    return k if np.isclose(arr[k], val, rtol=1e-9, atol=1e-12) else None


def _finite_numbers(x, what):
    """Reject NaN/inf/bool/non-numeric axis or current values — a bool would serialise
    as true/false and a NaN would 400 the api upload, both leave the web tab blank."""
    items = list(np.ravel(np.asarray(x, dtype=object)))  # object: keep a stray bool as bool
    if any(isinstance(v, (bool, np.bool_)) or not isinstance(v, (int, float, np.integer, np.floating))
           for v in items) or not np.isfinite(np.asarray(items, dtype=float)).all():
        raise ValueError(f"write_scan: {what} must be finite numbers, got {items}")


def _check_kwargs(fn, row_kw, col_kw, names, who):
    """Raise ValueError before the first cell when fn cannot take row_kw= / col_kw= — Python's own
    TypeError ("unexpected keyword argument") never says which argument of `who` set the name.
    `names` are that function's arguments holding them ('row_param', 'col_param' for scan_grid).
    A signature inspect cannot read, or a **kwargs, passes."""
    import inspect
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return
    ps = sig.parameters.values()
    if any(p.kind is p.VAR_KEYWORD for p in ps):
        return
    takes = {p.name for p in ps if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)}
    missing = [k for k in (row_kw, col_kw) if k not in takes]
    if not missing:
        return
    head = (f"{who}: compute_signals_fn{sig} has no argument {', '.join(map(repr, missing))} — each cell is "
            f"called as compute_signals_fn(data, {row_kw}=<row value>, {col_kw}=<col value>), the names "
            f"coming from {names[0]} / {names[1]}. ")
    real = [k for k in (row_kw, col_kw) if k not in missing]
    if real and all(k in ('_none', '_') for k in missing):
        raise ValueError(
            head + f"{missing[0]!r} is the one-cell placeholder axis of a single-parameter scan: wrap the "
            f"strategy in a lambda that swallows it, lambda df, {real[0]}, {missing[0]}=0: "
            f"s.compute_signals(df, <its name>={real[0]}), and pass valid_fn=lambda r, c: True")
    raise ValueError(
        head + f"Either set {names[0]} / {names[1]} to the function's own "
        f"argument names, or wrap it so those names reach the strategy, e.g. "
        f"lambda df, {row_kw}, {col_kw}: s.compute_signals(df, <its name>={row_kw}, <its name>={col_kw})")


def _warmup_bars(warmup, row_vals, col_vals):
    """warmup (int, or callable(row_vals, col_vals) → int) → bars to skip, the same for
    scan_grid, scan_until_interior and run_walk_forward. warmup=None → 0 (as lib/runner);
    a fractional bar count rounds up; a negative, bool or non-number raises, as does a
    function returning None (a missing return) — a negative slice would price only the
    last few bars and still look like a result."""
    if warmup is None:
        return 0
    got = warmup(row_vals, col_vals) if callable(warmup) else warmup
    if (not isinstance(got, (bool, np.bool_)) and isinstance(got, (int, float, np.integer, np.floating))
            and np.isfinite(got) and got >= 0):
        return int(math.ceil(got))
    shown = f"{warmup!r} returned {got!r}" if callable(warmup) else repr(got)
    raise ValueError(f"warmup must be a bar count ≥ 0 (int) or a function (row_vals, col_vals) → "
                     f"that count; got {shown}")


_IMPORTED_AT = time.time()  # stand-in for "when this run started": scan scripts import this first
_TMP_STALE_S = 3600


def _strategy_code_hash(output_dir):
    """code_hash of <output_dir>/strategy.py, or None when there is no such file."""
    from lib.strategy import code_hash
    try:
        with open(os.path.join(str(output_dir), 'strategy.py'), 'rb') as f:
            return code_hash(f.read())
    except OSError:
        return None


def _scan_code_hash(output_dir):
    """The hash scan.json carries. strategy.py changing after this process started means the
    grid came from older code, so nothing is written: another turn may have edited or restored
    the file, and a late scan.json would read as the conclusion for the new code."""
    try:
        changed = os.path.getmtime(os.path.join(str(output_dir), 'strategy.py')) > _IMPORTED_AT
    except OSError:
        return None
    if changed:
        raise SystemExit(f"❌ Scan discarded: {output_dir}/strategy.py changed while it ran; "
                         "nothing was written. Re-run it.")
    return _strategy_code_hash(output_dir)


def _clear_stale_tmp(path):
    """A process killed mid-write (Stop kills after 5s) leaves <path>.<pid>.tmp behind for good."""
    folder, base = os.path.split(path)
    try:
        names = os.listdir(folder or '.')
    except OSError:
        return
    for n in names:
        if n.startswith(base + '.') and n.endswith('.tmp'):
            p = os.path.join(folder, n)
            try:
                if time.time() - os.path.getmtime(p) > _TMP_STALE_S:
                    os.remove(p)
            except OSError:
                pass


def write_scan(grid, row_vals, col_vals, nbr_mean, best_idx, output_dir,
               row_param, col_param, fee, start, end, current=None, window=1, evaluated=None):
    """
    Write the scan result to `strategies/<name>/scan.json` — the web workspace's
    穩健參數 (robust parameters) tab reads this file. **Call it after every
    scan_grid → find_plateau**, before plot_heatmap; a scan without scan.json is
    invisible to the web user.

    Parameters
    ----------
    grid       : 2D Sharpe grid from scan_grid (NaN = invalid / never traded)
    row_vals   : row parameter values (y-axis), same order as grid rows — max 40
    col_vals   : col parameter values (x-axis), same order as grid cols — max 40
                 (api cap; a bigger grid raises here instead of vanishing on the web)
    nbr_mean   : 2D neighbourhood-average grid returned by find_plateau
    best_idx   : (i, j) plateau cell returned by find_plateau
    output_dir : REQUIRED — 'strategies/{strategy_name}' (scan.json lands inside it)
    row_param  : the strategy CONSTANT name swept along rows, e.g. 'ENTRY_TH'
                 (the web builds "把 ENTRY_TH 改成 …" prompts from it — use the
                 module constant name, not the compute_signals kwarg)
    col_param  : the strategy constant name swept along cols, e.g. 'EXIT_TH'
    fee        : per-side (one-way) fee rate used for the scan (fee_of(s))
    start, end : scan data range as 'YYYY-MM-DD' strings (end = df.index[-1] date;
                 pass None if unknown)
    current    : (row_val, col_val) — the constants the strategy file holds RIGHT
                 NOW, so the web can mark "you are here". Located on the grid by
                 np.isclose; off-grid values keep their vals with i/j = null.
                 None → written as null.
    window     : neighbourhood radius passed to find_plateau (default 1)
    evaluated  : scan_until_interior's `evaluated` — combos scanned across every extension,
                 counted toward params_evaluated instead of this grid's cells (never fewer)

    Returns
    -------
    path of the written scan.json

    File shape (shared contract with api/web — do NOT rename keys):
      row_param, col_param, row_vals, col_vals,
      grid[rows][cols]      Sharpe, NaN → null
      nbr_mean[rows][cols]  neighbourhood mean, NaN → null
      peak     {i, j, sharpe}  global max of grid (the fragile optimum)
      plateau  {i, j, sharpe}  find_plateau best cell; sharpe = neighbourhood mean
      current  {i, j, vals} | null
      fee, start, end, window, generated_at (epoch seconds)
    """
    # inf is as unusable as NaN for the web (and for nanargmax) — treat it as a hole.
    grid     = np.where(np.isfinite(grid), np.asarray(grid, dtype=float), np.nan)
    nbr_mean = np.where(np.isfinite(nbr_mean), np.asarray(nbr_mean, dtype=float), np.nan)
    _finite_numbers(row_vals, 'row_vals')
    _finite_numbers(col_vals, 'col_vals')
    if current is not None:
        _finite_numbers(current, 'current')
    # round(10): keep the axis labels the web shows free of float noise (0.30000000000000004)
    # — the same rounding nice_grid / extend_axis / _locate use, so a fine threshold like
    # 0.00012345 survives the trip and is still found on the axis.
    row_list = [round(v, 10) if isinstance(v, float) else v for v in np.asarray(row_vals).tolist()]
    col_list = [round(v, 10) if isinstance(v, float) else v for v in np.asarray(col_vals).tolist()]
    if len(row_list) > SCAN_MAX_AXIS or len(col_list) > SCAN_MAX_AXIS:
        raise ValueError(
            f"write_scan: grid {len(row_list)}×{len(col_list)} exceeds the api limit of "
            f"{SCAN_MAX_AXIS}×{SCAN_MAX_AXIS} — the web would show nothing. Use a coarser "
            "step or a narrower range and rescan."
        )
    if grid.shape != (len(row_list), len(col_list)) or nbr_mean.shape != grid.shape:
        raise ValueError(
            f"write_scan: grid {grid.shape} / nbr_mean {nbr_mean.shape} must be "
            f"({len(row_list)}, {len(col_list)}) = (len(row_vals), len(col_vals))"
        )
    # Contract: peak/plateau are always complete objects with finite sharpe. An all-NaN
    # grid (no combo ever traded) therefore writes NOTHING — find_plateau already raised
    # upstream; never write a scan.json with null peak/plateau.
    if np.all(np.isnan(grid)):
        raise ValueError("write_scan: every grid cell is NaN — nothing to write")

    pi, pj = np.unravel_index(np.nanargmax(grid), grid.shape)
    bi, bj = int(best_idx[0]), int(best_idx[1])
    if not (0 <= bi < grid.shape[0] and 0 <= bj < grid.shape[1]) or not np.isfinite(nbr_mean[bi, bj]):
        raise ValueError(f"write_scan: best_idx {best_idx} is off-grid or has no neighbourhood mean")
    doc = {
        'row_param': row_param, 'col_param': col_param,
        'row_vals': row_list, 'col_vals': col_list,
        'grid':     _grid_json(grid),
        'nbr_mean': _grid_json(nbr_mean),
        'peak':     {'i': int(pi), 'j': int(pj), 'sharpe': round(float(grid[pi, pj]), 4)},
        'plateau':  {'i': bi, 'j': bj, 'sharpe': round(float(nbr_mean[bi, bj]), 4)},
        'current':  None,
        'fee': float(fee), 'start': start, 'end': end, 'window': int(window),
        'generated_at': int(time.time()),
    }
    code_hash = _scan_code_hash(output_dir)
    if code_hash:
        doc['code_hash'] = code_hash
    if current is not None:
        rv, cv = current  # exactly two values — (row_val, col_val); vals is always length 2
        i, j = _locate(rv, row_list), _locate(cv, col_list)
        doc['current'] = {'i': i if (i is not None and j is not None) else None,
                          'j': j if (i is not None and j is not None) else None,
                          'vals': [np.asarray(rv).item(), np.asarray(cv).item()]}

    os.makedirs(str(output_dir), exist_ok=True)
    path = os.path.join(str(output_dir), 'scan.json')
    # Atomic (same pattern as lib/report.py): the uploader may read mid-write, and a
    # half-written scan.json would break the web tab until the next scan. allow_nan=False
    # so a NaN that slipped past _grid_json fails here with a stack trace, not in the api.
    # Per-process tmp: two turns can write the same strategy's result at once.
    _clear_stale_tmp(path)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(doc, f, ensure_ascii=False, allow_nan=False)
        atomic_replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    print(f"Scan written: {path}  (peak {row_param}={row_list[pi]}, {col_param}={col_list[pj]} "
          f"Sharpe={grid[pi, pj]:.2f}; plateau {row_param}={row_list[bi]}, {col_param}={col_list[bj]} "
          f"nbr Sharpe={nbr_mean[bi, bj]:.2f})")
    try:   # parameter sets evaluated, cumulative per strategy (auto-iterate ruling S3); old workspace: none
        from lib.iterate import note_params
        cells = int(np.count_nonzero(~np.isnan(grid)))
        note_params(os.path.basename(os.path.normpath(str(output_dir))),
                    max(cells, int(evaluated)) if isinstance(evaluated, (int, np.integer)) else cells)
    except ImportError:
        pass
    return path


def plot_heatmap(
    grid,
    row_vals,
    col_vals,
    best_idx,
    row_label="ENTRY_TH",
    col_label="EXIT_TH",
    title="Sharpe Heatmap",
    output_path=None,
    send_telegram=True,
):
    """
    Plot a Sharpe heatmap with the plateau cell highlighted.

    Parameters
    ----------
    grid       : 2D np.ndarray of Sharpe ratios
    row_vals   : list of row parameter values (y-axis labels)
    col_vals   : list of col parameter values (x-axis labels)
    best_idx   : (row, col) tuple from find_plateau
    row_label  : y-axis label (default 'ENTRY_TH')
    col_label  : x-axis label (default 'EXIT_TH')
    title      : chart title
    output_path: REQUIRED — use 'strategies/{strategy_name}/heatmap.png'
    send_telegram: if True (default), broadcast the saved heatmap to Telegram
                 via lib.notify.send_photo — mirrors run()'s auto-send of
                 pnl.png so scan charts reach the user without manual sending

    Returns
    -------
    output_path
    """
    plt = _pyplot()
    from matplotlib.patches import Rectangle
    if output_path is None:
        raise ValueError(
            "plot_heatmap() requires output_path — "
            "use output_path='strategies/{strategy_name}/heatmap.png'"
        )
    n_rows, n_cols = len(row_vals), len(col_vals)
    bi, bj         = best_idx
    # One-cell second axis ('_' + [0], references/lib.md › Parameter scan workflow): the column
    # is a placeholder, so no x ticks / xlabel, the title names only the real parameter and the
    # figure stays one-column narrow (the 參數掃描 tab draws the same single column).
    single = n_cols == 1 and col_label == "_"

    fig, ax = plt.subplots(figsize=(4 if single else max(8, n_cols * 1.2), max(6, n_rows * 1.0)))

    from matplotlib.colors import TwoSlopeNorm
    masked = np.ma.masked_invalid(grid)
    valid  = grid[~np.isnan(grid)]
    vmin   = min(np.nanmin(valid), -0.01) if len(valid) else -1
    vmax   = max(np.nanmax(valid),  0.01) if len(valid) else  1
    norm   = TwoSlopeNorm(vmin=vmin, vcenter=0, vmax=vmax)
    im     = ax.imshow(masked, aspect="auto", cmap="RdYlGn",
                       origin="upper", norm=norm)
    plt.colorbar(im, ax=ax, label="Sharpe")

    if single:
        ax.set_xticks([])
    else:
        ax.set_xticks(range(n_cols)); ax.set_xticklabels([str(v) for v in col_vals], fontsize=8)
        ax.set_xlabel(col_label, fontsize=9)
    ax.set_yticks(range(n_rows)); ax.set_yticklabels([str(v) for v in row_vals], fontsize=8)
    ax.set_ylabel(row_label, fontsize=9)

    for i in range(n_rows):
        for j in range(n_cols):
            v = grid[i, j]
            if not np.isnan(v):
                ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=7)

    ax.add_patch(Rectangle((bj - 0.5, bi - 0.5), 1, 1,
                            linewidth=2.5, edgecolor="white", facecolor="none"))
    ax.set_title(
        f"{title} — plateau: {row_label}={row_vals[bi]}"
        + ("" if single else f", {col_label}={col_vals[bj]}")
        + f" (Sharpe={grid[bi, bj]:.2f})",
        fontsize=10,
    )

    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Heatmap saved: {output_path}")

    # Mirror the heatmap into the web workspace chat (no-op off web), regardless of
    # the Telegram gate below — this is the chart the user asked to see.
    from lib.notify import report_photo_web
    report_photo_web(output_path)

    if send_telegram:
        try:
            from lib.notify import send_photo
            send_photo(output_path)
        except Exception as e:
            print(f"Error: heatmap saved but Telegram send failed: {e}")

    return output_path


def _pyplot():
    try:
        from lib.analysis import _plt
    except ImportError:  # half-updated workspace: the old lib/analysis.py set Agg + fonts on import
        import matplotlib.pyplot as plt
        return plt
    return _plt()


def __getattr__(name):
    # `from lib.param_scan import plt` (a module attribute until the import went lazy) keeps working
    if name == 'plt':
        return _pyplot()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
