"""The `Timing:` line a backtest ends with (lib/runner._StageClock): stages carry their own time, add up to
the total, and the stages that did not run say so. No network, no api.

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_runner_timing.py
"""
import contextlib
import io
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = Path(tempfile.mkdtemp(prefix="timing-", dir=os.environ.get("SCRATCHPAD") or None))
os.environ["BLAVE_AGENT_WORKSPACE"] = os.environ["BLAVE_AGENT_BASE"] = str(WS)
os.environ.setdefault("MPLBACKEND", "Agg")
for k in ("BLAVE_QUIET", "BLAVE_EXEC_TEST", "BLAVE_STATS_REFRESH", "BLAVE_SKIP_MCPT", "BLAVE_PUSH_CHART"):
    os.environ.pop(k, None)
sys.path.insert(0, ROOT)

import dotenv
dotenv.dotenv_values = lambda *a, **k: {}   # never read the workspace .env

import numpy as np
import pandas as pd

import lib.runner as runner
import lib.strategy

runner.dotenv_values = lambda *a, **k: {}
os.chdir(WS)
runner._REPO_ROOT = lib.strategy._REPO_ROOT = WS
runner._pick_benchmark = lambda *a, **k: None   # the real one may reach the network

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


FETCH_S, COMPUTE_S, MCPT_S, WRITE_S, FILLS_S = 0.3, 0.2, 0.4, 0.5, 0.3


def slowed(fn, seconds):
    def run(*a, **k):
        time.sleep(seconds)
        return fn(*a, **k)
    return run


runner._auto_mcpt = slowed(runner._auto_mcpt, MCPT_S)
runner._write_stats = slowed(runner._write_stats, WRITE_S)
runner._exec_test = slowed(runner._exec_test, FILLS_S)
N = 600
idx = pd.date_range("2025-01-01", periods=N, freq="1h")
close = 100 * np.exp(np.cumsum(np.random.default_rng(3).normal(0, 0.01, N)))
DF = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Volume": 1.0},
                  index=idx)


def fetch_a(hdrs):
    time.sleep(FETCH_S)
    return DF.copy()


def compute_a(df):
    time.sleep(COMPUTE_S)
    return (df["Close"] > df["Close"].rolling(20).mean()).astype(float)


def fetch_c(hdrs):
    time.sleep(FETCH_S)
    return pd.concat({"close": pd.DataFrame({"AAA": close, "BBB": close[::-1]}, index=idx)}, axis=1)


def compute_c(px):
    time.sleep(COMPUTE_S)
    w = np.zeros((len(px), 2))
    w[np.arange(len(px)), (np.arange(len(px)) // 24) % 2] = 1.0
    return w, px


def backtest(name, fetch, compute, env=None, **cfg):
    env = {"BLAVE_MODE": "backtest", **(env or {})}
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    out = io.StringIO()
    t0 = time.monotonic()
    try:
        with contextlib.redirect_stdout(out):
            runner.run({"STRATEGY_NAME": name, "SYMBOL": "SYN", "INTERVAL": "1h", "START": "2025-01-01",
                        "FEE": 0.0005, **cfg}, fetch, compute)
    finally:
        for k, v in old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return out.getvalue(), time.monotonic() - t0


def timing(text):
    lines = [x.strip() for x in text.splitlines() if x.strip().startswith("Timing: ")]
    if len(lines) != 1:
        return None, {}
    got = {}
    for part in lines[0][len("Timing: "):].split(" · "):
        m = re.fullmatch(r"([a-z]+) (?:([0-9]+\.[0-9])s(?: \((.+)\))?|(skipped))", part)
        if m is None:
            return None, {"unreadable": part}
        got[m[1]] = ("skipped", None) if m[4] else (float(m[2]), m[3])
    return lines[0], got


def adds_up(got):
    rest = [v[0] for k, v in got.items() if k != "total" and v[0] != "skipped"]
    return abs(sum(rest) - got["total"][0]) <= 0.1 * len(rest)


# ── Type A, the agent's own backtest ─────────────────────────────────────────
out, wall = backtest("timing_a", fetch_a, compute_a, MCPT_N=200)
line, got = timing(out)
check(line is not None, f"one readable Timing line ({got.get('unreadable') or line})")
check(list(got) == ["fetch", "compute", "lookahead", "pnl", "mcpt", "write", "other", "total"],
      f"stages in order, no fills on an ordinary backtest: {list(got)}")
check(out.strip().splitlines()[-1].strip() == line, "it is the last line of the output")
check(FETCH_S <= got["fetch"][0] < FETCH_S + 1.0, f"fetch holds its own {FETCH_S}s and nobody else's: {got['fetch']}")
check(COMPUTE_S <= got["compute"][0] < COMPUTE_S + 1.0, f"compute holds its own {COMPUTE_S}s: {got['compute']}")
cuts = re.fullmatch(r"([0-9]+) cuts?", got["lookahead"][1] or "")
said = re.search(r"\((\d+) truncation point", out)
check(cuts and said and cuts[1] == said[1], f"lookahead says how many cuts ran: {got['lookahead']}")
check(cuts and got["lookahead"][0] >= COMPUTE_S * int(cuts[1]), "lookahead carries the re-runs it made")
check(got["mcpt"][1] == "n=200" and got["mcpt"][0] >= MCPT_S, f"mcpt says its n and holds its own time: {got['mcpt']}")
check(got["write"][0] >= WRITE_S, f"write holds the stats write: {got['write']}")
check(got["pnl"][0] < MCPT_S, f"pnl holds nobody else's: {got['pnl']}")
check(adds_up(got), f"stages + other = total: {got}")
check(wall - 0.3 <= got["total"][0] <= wall + 0.1, f"total is the whole run: {got['total'][0]} vs {wall:.2f}")
log = (WS / "strategies" / "timing_a" / "strategy.log").read_text(encoding="utf-8")
check(line in log, "strategy.log carries the same line")

# ── the quiet rerun fills the 成交測試 grid; MCPT switched off ─────────────────────────
line, got = timing(backtest("timing_a", fetch_a, compute_a, env={"BLAVE_QUIET": "1", "BLAVE_SKIP_MCPT": "1"})[0])
check(line is not None and "fills" in got and got["fills"][0] >= FILLS_S, f"quiet rerun has fills: {line}")
check(line is not None and got["mcpt"][0] == "skipped", "MCPT switched off prints mcpt skipped")
check(line is not None and adds_up(got), "still adds up")

# ── Type C ───────────────────────────────────────────────────────────────────
line, got = timing(backtest("timing_c", fetch_c, compute_c)[0])
check(line is not None and got["mcpt"][0] == "skipped" and "fills" not in got, f"Type C: mcpt skipped: {line}")
check(line is not None and got["fetch"][0] >= FETCH_S and got["compute"][0] >= COMPUTE_S and adds_up(got),
      "Type C stages carry their own time and add up")

# ── a signal tick is not a backtest ──────────────────────────────────────────
out, _ = backtest("timing_a", fetch_a, compute_a, env={"BLAVE_MODE": "live"})
check("Timing:" not in out, "a live tick prints no Timing line")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
