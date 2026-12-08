"""Minimal check: a workspace whose lib/analysis.py predates count_round_trips (the user kept it
back in an update, or its write was refused) still imports lib/runner and runs both a backtest and
a live tick — a top-level ImportError there stops every strategy on the machine.

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_runner_old_analysis.py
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

import lib.analysis as analysis

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


real = analysis.__dict__.pop("count_round_trips", None)   # the old analysis.py had no such name
try:
    import lib.runner as runner
    check(True, "lib.runner imports with an analysis.py that has no count_round_trips")
except ImportError as e:
    check(False, f"lib.runner imports with an old analysis.py ({e})")
    print(f"FAILED: {fails}")
    sys.exit(1)
check(real is not None and runner.count_round_trips([0, 1, -1, 0, 1]) == real([0, 1, -1, 0, 1]) == 2,
      "the fallback counts round trips the same way")

runner.dotenv_values = lambda *a, **k: {}
WS = Path(tempfile.mkdtemp(prefix="old-analysis-", dir=os.environ.get("SCRATCHPAD") or None))
os.chdir(WS)
runner._REPO_ROOT = WS
IDX = pd.date_range("2024-01-01", periods=60, freq="D")
C = 100 * np.exp(np.cumsum(np.random.default_rng(1).normal(0, 0.02, 60)))
DF = pd.DataFrame({"Open": C, "High": C * 1.01, "Low": C * 0.99, "Close": C, "Volume": 1.0}, index=IDX)
SIG = pd.Series((([0.0] * 4 + [1.0] * 4) * 8)[:60], index=IDX)
cfg = {"STRATEGY_NAME": "old_an", "SYMBOL": "BTCUSDT", "INTERVAL": "1d", "START": "2024-01-01", "MCPT": False}

for mode in ("backtest", "live"):
    os.environ["BLAVE_MODE"] = mode
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            runner.run(dict(cfg), lambda h: DF.copy(), lambda df: SIG.reindex(df.index).fillna(0.0))
        ok = True
    except Exception as e:
        ok, err = False, e
    check(ok, f"{mode} runs" + ("" if ok else f" ({type(err).__name__}: {err})"))
st = json.loads((WS / "strategies" / "old_an" / "stats.json").read_text())
check(isinstance(st.get("Round Trips"), int), f"the backtest still writes Round Trips ({st.get('Round Trips')})")
check((WS / "strategies" / "old_an" / "state.json").exists(), "the live tick wrote state.json")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
