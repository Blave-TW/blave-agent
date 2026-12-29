"""Minimal check: the backtest output says what its numbers are (spec blave-vs-general-fixes §4–§5).

  1. lib.analysis.count_round_trips: long-only 0/1 → position changes // 2; scaling in and out is
     one round trip; a long→short flip closes one and opens the next; a position still open at
     the end is not counted.
  2. Type A with WARMUP: stats `start` stays the configured START (web, desktop and hoCompare read
     it), `daily_dates[0]` is the first bar after warm-up, and the stdout Benchmark line carries
     that first and the last date.
  3. Type A stdout and stats.json: `Round Trips` is written and printed next to the position-change
     count; `Trades` keeps its value and no line says a bare "Trades:".
  4. The cost line names the per-side cost and whether it is the market default or the strategy's
     own FEE (with the default beside it); no "Fee Rate:" / "Total Fees:" label. Type C the same,
     and its change count is not called trades.

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_backtest_report_fields.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")

import numpy as np
import pandas as pd

import lib.runner as runner
from lib import analysis

runner.dotenv_values = lambda *a, **k: {}   # never read the workspace .env

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


# ── 1. round trips ──────────────────────────────────────────────────────────
rt = getattr(analysis, "count_round_trips", None)
check(rt is not None, "lib.analysis.count_round_trips exists")
if rt:
    long_only = [0, 1, 1, 0, 0, 1, 0, 1, 1]           # 5 changes, ends open → 2
    changes = analysis.count_trades(np.diff(np.r_[0.0, long_only]))
    check(rt(long_only) == changes // 2 == 2, f"long-only 0/1: {rt(long_only)} = {changes} // 2")
    ladder = [0, 0.5, 1, 0.5, 0, 0.5, 1, 0]            # 6 changes, 2 round trips
    check(rt(ladder) == 2 < analysis.count_trades(np.diff(np.r_[0.0, ladder])) / 2,
          f"scaling in and out: {rt(ladder)} round trips, fewer than changes / 2")
    check(rt([0, 1, -1, -1, 0]) == 2, "a long→short flip closes one and opens the next")
    check(rt([0, -1, 1]) == 1, "the position open at the end is not counted")
    check(rt([0, 0, 0]) == 0 and rt([]) == 0, "never in a position → 0")
    check(rt([0, 1, np.nan, 0]) == 1, "a nan reads as flat, like the engine's nan_to_num")

# ── 2–4. Type A run ─────────────────────────────────────────────────────────
WS = Path(tempfile.mkdtemp(prefix="bt-fields-", dir=os.environ.get("SCRATCHPAD") or None))
os.chdir(WS)
runner._REPO_ROOT = WS
os.environ["BLAVE_MODE"] = "backtest"

IDX = pd.date_range("2021-01-01", periods=90, freq="D")
rng = np.random.default_rng(3)
CLOSE = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, len(IDX))))
DF = pd.DataFrame({"Open": CLOSE * 0.999, "High": CLOSE * 1.01, "Low": CLOSE * 0.99,
                   "Close": CLOSE, "Volume": 1.0}, index=IDX)
SIG = pd.Series((([0.0] * 3 + [1.0] * 4) * 13)[:90], index=IDX)   # 0/1 blocks: entries and exits


def run_a(name, fee=None):
    cfg = {"STRATEGY_NAME": name, "SYMBOL": "BTCUSDT", "INTERVAL": "1d", "START": "2021-01-01",
           "WARMUP": 7, "MCPT": False}
    if fee is not None:
        cfg["FEE"] = fee
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        runner.run(cfg, lambda hdrs: DF.copy(), lambda df: SIG.reindex(df.index).fillna(0.0))
    return out.getvalue(), json.loads((WS / "strategies" / name / "stats.json").read_text())


txt, st = run_a("fields_default")
first = IDX[7].strftime("%Y-%m-%d")
check(st.get("start") == "2021-01-01", f"stats start stays the configured START ({st.get('start')})")
check((st.get("daily_dates") or [None])[0] == first, f"daily_dates[0] is the first bar after warm-up ({first})")
bench = [l for l in txt.splitlines() if "Benchmark" in l]
check(bench and first in bench[0] and st["end"] in bench[0],
      f"stdout Benchmark line carries {first} and {st['end']}: {bench[:1]}")
check(bench and f"Sharpe: {st['Benchmark Sharpe Ratio']:.2f}" in bench[0] and f"{st['Benchmark Return [%]']:.2f}%" in bench[0],
      f"…and this run's own buy-and-hold return and Sharpe ({st['Benchmark Sharpe Ratio']})")
check(isinstance(st.get("Round Trips"), int) and st["Round Trips"] == rt(SIG.iloc[7:].values),
      f"stats Round Trips = count_round_trips of the traded positions ({st.get('Round Trips')})")
check(st.get("Trades") == analysis.count_trades(np.diff(np.r_[0.0, SIG.iloc[7:].values])),
      f"stats Trades keeps counting position changes ({st.get('Trades')})")
lines = txt.splitlines()
check(not any("Trades:" in l for l in lines), "no bare 'Trades:' label on stdout")
check(any(f"Position changes: {st['Trades']}" in l and f"Round trips: {st['Round Trips']}" in l for l in lines),
      "stdout prints position changes and round trips on one line")
cost = [l for l in lines if "Cost per side" in l]
check(bool(cost) and "market default" in cost[0] and "0.1000%" in cost[0],
      f"no FEE → the per-side cost is labelled the market default: {cost[:1]}")
check(not any("Fee Rate" in l or "Total Fees:" in l for l in lines), "no 'Fee Rate' / 'Total Fees:' label")

txt2, _ = run_a("fields_own", fee=0.0004)
cost2 = [l for l in txt2.splitlines() if "Cost per side" in l]
check(bool(cost2) and "0.0400%" in cost2[0] and "strategy's own FEE" in cost2[0] and "0.1000%" in cost2[0],
      f"own FEE → labelled the strategy's own, with the market default beside it: {cost2[:1]}")

# ── Type C ──────────────────────────────────────────────────────────────────
CIDX = pd.bdate_range("2023-01-02", periods=120)
C = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.01, (120, 3)), axis=0)), index=CIDX, columns=list("ABC"))


def compute_c(data):
    c, o = data
    w = np.zeros(c.shape)
    w[::10, 0] = 0.5
    w = pd.DataFrame(w, index=c.index).replace(0.0, np.nan)
    w.iloc[5::10] = 0.0
    return w.ffill().fillna(0.0).values, pd.concat({"close": c, "open": o}, axis=1)


out = io.StringIO()
with contextlib.redirect_stdout(out):
    runner.run({"STRATEGY_NAME": "fields_c", "INTERVAL": "1d", "START": "2023-01-02", "FEE": 0.003},
               lambda h: (C.copy(), C.copy()), compute_c)
lc = out.getvalue().splitlines()
check(any("Cost per side: 0.3000%" in l for l in lc), "Type C prints the per-side cost label")
check(not any("Trades:" in l or "Fee Rate" in l for l in lc), "Type C: no bare 'Trades:' / 'Fee Rate' label")
check(any("Weight changes:" in l for l in lc), "Type C names its count weight changes")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
