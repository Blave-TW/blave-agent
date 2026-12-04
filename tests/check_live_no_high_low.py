"""Minimal check: a Type A live tick runs on a df with only Open / Close, the same df the backtest accepts.

The live tick used to read High / Low into a candle nobody consumes (update_state only reads close),
so a strategy that backtested fine raised KeyError: 'High' on every live tick and never traded.
An intrabar stop that truly needs High / Low raises the same ValueError in both modes (compute_fn is shared).

Run: cd blave-agent && .venv/bin/python tests/check_live_no_high_low.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np
import pandas as pd

import lib.runner as runner
from lib.exits import apply_exits

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


NAME = "nohlcheck"
WS = Path(tempfile.mkdtemp(prefix="live-nohl-"))
os.chdir(WS)                    # load_state/save_state are cwd-relative
runner._REPO_ROOT = WS
STATE = WS / "strategies" / NAME / "state.json"
STATE.parent.mkdir(parents=True)

n = 200
idx = pd.date_range("2024-01-01", periods=n, freq="D")
close = pd.Series(100 + np.cumsum(np.sin(np.arange(n) / 7.0)), index=idx)
DF = pd.DataFrame({"Open": close, "Close": close}, index=idx)   # like fetch_twstock_wide's default fields
SIG = pd.Series(np.nan, index=idx)
SIG.iloc[150] = 1.0


def live_tick(compute_fn):
    STATE.write_text(json.dumps({"position": 0.0}))
    config = {"STRATEGY_NAME": NAME, "SYMBOL": "2330", "MARKET": "twstock",
              "INTERVAL": "1d", "START": "2024-01-01", "FEE": 0.0005, "MCPT": False}
    os.environ["BLAVE_MODE"] = "live"
    try:
        runner.run(config, lambda hdrs: DF, compute_fn, send_telegram_fn=None)
    finally:
        os.environ.pop("BLAVE_MODE", None)
    return json.loads(STATE.read_text())["position"]


try:
    got = live_tick(lambda d: SIG)
    check(got == 1.0, f"Open/Close-only df → live tick saves the signal (got {got})")
except Exception as e:
    check(False, f"Open/Close-only df → live tick raised {type(e).__name__}: {e}")

try:
    live_tick(lambda d: apply_exits(SIG, d, stop_pct=0.05, trigger="intrabar"))
    check(False, "intrabar stop without High/Low → live tick should raise")
except ValueError as e:
    check("High and Low" in str(e), f"intrabar stop without High/Low → same ValueError as the backtest ({e})")
except Exception as e:
    check(False, f"intrabar stop without High/Low → {type(e).__name__}: {e}, not the backtest's ValueError")

print("all checks passed" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
