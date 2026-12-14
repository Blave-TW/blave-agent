"""Minimal check for the OOS dedicated machine's three runner switches (lib/runner.py):
BLAVE_LOOKAHEAD_VERDICT (verdict file), BLAVE_LOOKAHEAD_FROM (cuts after the listing date,
20 of them on a 120 s budget) and BLAVE_SKIP_MCPT.

  unset (the fleet): no verdict file anywhere, LOOKAHEAD_CUTS cuts drawn from the usual pool,
    MCPT written — the same backtest as before these switches existed
  verdict file: pass / partial / skip / fail / guard_refused (both guards) each written, fixed fields only;
    fail and guard_refused leave no stats.json; a relative path lands under the workspace root
  FROM: 20 cuts, all but "drop the last bar" on or after the listing date when that segment is
    long enough, topped up from the earlier pool when it is not; a malformed date → skip
  SKIP_MCPT=1: no MCPT keys, every other stats.json field identical to the run with MCPT

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_oos_lookahead_env.py
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")

import numpy as np
import pandas as pd

import lib.runner as runner

runner.dotenv_values = lambda *a, **k: {}   # never read the workspace .env

ENVS = (runner.LOOKAHEAD_VERDICT_ENV, runner.LOOKAHEAD_FROM_ENV, runner.SKIP_MCPT_ENV)
for k in ENVS:
    os.environ.pop(k, None)

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


WS = Path(tempfile.mkdtemp(prefix="oos-b1-", dir=os.environ.get("SCRATCHPAD") or None))
os.chdir(WS)
runner._REPO_ROOT = WS
os.environ["BLAVE_MODE"] = "backtest"

rng = np.random.default_rng(5)
N = 1500
IDX = pd.date_range("2025-01-01", periods=N, freq="1h")
close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, N)))
BARS = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99,
                     "Close": close, "Volume": 1.0}, index=IDX)
LEN = []   # len(df) of every compute call: the truncated ones are the cuts


def fetch(hdrs):
    return BARS.copy()


def sma(df):
    LEN.append(len(df))
    f, s = df["Close"].rolling(10).mean(), df["Close"].rolling(50).mean()
    return (f > s).astype(float)


def leak(df):
    return (df["Close"].shift(-1) > df["Close"]).astype(float)


def noisy(df):
    return pd.Series(np.random.default_rng().integers(0, 2, len(df)).astype(float), index=df.index)


def backtest(name, compute, fetch_fn=fetch, **cfg):
    """→ (refusal or None, stdout, stats dict or None)"""
    config = {"STRATEGY_NAME": name, "SYMBOL": "SYN", "INTERVAL": "1h",
              "START": "2025-01-01", "FEE": 0.0005, "WARMUP": 50, **cfg}
    out, refused = io.StringIO(), None
    with contextlib.redirect_stdout(out):
        try:
            runner.run(config, fetch_fn, compute, send_telegram_fn=None)
        except SystemExit as e:
            refused = str(e)
    p = WS / "strategies" / name / "stats.json"
    return refused, out.getvalue(), (json.loads(p.read_text()) if p.exists() else None)


VERDICT = WS / "state" / "oos_verdict.json"


def verdict():
    v = json.loads(VERDICT.read_text())
    VERDICT.unlink()
    return v


def cuts_of(lens):
    return [k for k in lens if k < N]


# ── unset: the fleet ────────────────────────────────────────────────────────────
LEN.clear()
refused, out, st = backtest("fleet", sma)
fleet_cuts = cuts_of(LEN)
check(refused is None and st is not None and all(k in st for k in runner.MCPT_KEYS),
      "unset: backtest writes stats.json with the MCPT keys")
check(len(fleet_cuts) == runner.LOOKAHEAD_CUTS == 5 and f"{runner.LOOKAHEAD_CUTS} truncation point(s)" in out,
      f"unset: {runner.LOOKAHEAD_CUTS} cuts → {fleet_cuts}")
check(min(fleet_cuts) >= N // 3, "unset: cuts drawn from the usual pool (after the first third)")
check(not any(p.name.endswith(".json") for p in WS.rglob("*") if "strategies" not in p.parts),
      "unset: no verdict file written anywhere")

# ── verdict file, five values ───────────────────────────────────────────────────
os.environ[runner.LOOKAHEAD_VERDICT_ENV] = str(VERDICT)

refused, _, st = backtest("v_pass", sma)
v = verdict()
check(st is not None and set(v) == {"verdict", "guard", "cuts", "compute_s", "from"}
      and v["verdict"] == "pass" and v["cuts"] == 5 and v["guard"] is None and v["from"] is None
      and isinstance(v["compute_s"], float), f"pass → {v}")
check(not (VERDICT.parent / (VERDICT.name + ".tmp")).exists(), "verdict written atomically: no .tmp left")

refused, _, st = backtest("v_fail", leak)
v = verdict()
check(refused and "偷看未來" in refused and st is None and v["verdict"] == "fail" and v["cuts"] >= 1,
      f"leak → fail, no stats.json → {v}")

refused, _, st = backtest("v_skip", noisy)
v = verdict()
check(refused is None and st is not None and v["verdict"] == "skip" and v["cuts"] == 0,
      f"nondeterministic → skip → {v}")

# Type C, a symbol with fundamentals before its first price; rows truncate, columns stay → partial
DIDX = pd.bdate_range("2022-01-03", periods=600)
PX = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.01, (600, 4)), axis=0)),
                  index=DIDX, columns=list("ABCD"))
PX.iloc[:400, 3] = np.nan
FA = pd.DataFrame(rng.normal(0, 1, (600, 4)), index=DIDX, columns=list("ABCD"))


def typec_fetch(hdrs):
    return PX.copy(), PX.copy(), FA.copy()


def typec(data):
    close_df, open_df, fa = data
    sig = close_df.pct_change(20, fill_method=None).where(close_df.notna())
    rank = sig.rank(axis=1, ascending=False, method="first", na_option="bottom")
    w = pd.DataFrame(np.where((rank <= 2) & sig.notna(), 0.5, 0.0), index=sig.index, columns=sig.columns)
    return w.values, pd.concat({"close": close_df, "open": open_df}, axis=1)


refused, out, st = backtest("v_partial", typec, typec_fetch, INTERVAL="1d", WARMUP=20)
v = verdict()
check(refused is None and v["verdict"] == "partial" and v["cuts"] >= 1, f"Type C, columns kept → partial → {v}")

pinned = WS / "pinned.py"
pinned.write_text('END = "2025-02-01"\n')
refused, _, st = backtest("v_guard", sma, __file__=str(pinned))
v = verdict()
check(refused and "END = None" in refused and st is None
      and v == {"verdict": "guard_refused", "guard": "end_pinned", "cuts": 0, "compute_s": None, "from": None},
      f"pinned END → guard_refused / end_pinned → {v}")

unmasked = WS / "unmasked.py"
unmasked.write_text('SYMBOL = "TXF"\n')
refused, _, st = backtest("v_txf", sma, __file__=str(unmasked))
v = verdict()
check(refused and "txf_settlement_mask" in refused and st is None
      and v == {"verdict": "guard_refused", "guard": "txf_settlement", "cuts": 0, "compute_s": None, "from": None},
      f"TAIFEX without the mask → guard_refused / txf_settlement → {v}")

os.environ[runner.LOOKAHEAD_VERDICT_ENV] = "state/rel_verdict.json"
backtest("v_rel", sma)
check((WS / "state" / "rel_verdict.json").is_file(), "relative path → under the workspace root")
(WS / "state" / "rel_verdict.json").unlink()
os.environ[runner.LOOKAHEAD_VERDICT_ENV] = str(VERDICT)

# ── FROM ────────────────────────────────────────────────────────────────────────
k_list = 1200
os.environ[runner.LOOKAHEAD_FROM_ENV] = str(IDX[k_list].date())
k0 = int(IDX.searchsorted(pd.Timestamp(str(IDX[k_list].date()))))
LEN.clear()
backtest("from_long", sma)
cuts, v = cuts_of(LEN), verdict()
check(len(cuts) == runner.LOOKAHEAD_FROM_CUTS == 20 and v["cuts"] == 20 and v["verdict"] == "pass"
      and v["from"] == str(IDX[k_list].date()), f"FROM: 20 cuts, verdict records the date → {v}")
check(all(k >= k0 for k in cuts), f"FROM: every cut on or after the listing date (bar {k0}) → min {min(cuts)}")

os.environ[runner.LOOKAHEAD_FROM_ENV] = str(IDX[-1].date())
k0 = int(IDX.searchsorted(pd.Timestamp(str(IDX[-1].date()))))
LEN.clear()
backtest("from_short", sma)
cuts = cuts_of(LEN)
verdict()
after = [k for k in cuts if k >= k0]
check(len(cuts) == 20 and len(after) == N - k0 and min(cuts) >= N // 3,
      f"FROM near the end: the {N - k0} bars after it all cut, topped up from the usual pool to 20")

os.environ[runner.LOOKAHEAD_FROM_ENV] = "not-a-date"
backtest("from_bad", sma)
check(verdict()["verdict"] == "skip", "malformed FROM → skip (never a pass)")
os.environ.pop(runner.LOOKAHEAD_FROM_ENV)
os.environ.pop(runner.LOOKAHEAD_VERDICT_ENV)

# ── SKIP_MCPT ───────────────────────────────────────────────────────────────────
_, _, with_mcpt = backtest("mcpt_on", sma)
os.environ[runner.SKIP_MCPT_ENV] = "1"
_, out, no_mcpt = backtest("mcpt_off", sma)
os.environ.pop(runner.SKIP_MCPT_ENV)
strip = lambda d: {k: v for k, v in d.items() if k not in runner.MCPT_KEYS + (runner.GENERATED_AT_KEY, 'strategy')}
check(not any(k in no_mcpt for k in runner.MCPT_KEYS) and "MCPT p-value" not in out,
      "SKIP_MCPT=1: no MCPT keys, no MCPT line")
check(json.dumps(strip(no_mcpt), sort_keys=True) == json.dumps(strip(with_mcpt), sort_keys=True),
      "SKIP_MCPT=1: every other stats.json field identical")

os.chdir(ROOT)
shutil.rmtree(WS, ignore_errors=True)
print(f"\n{'ALL PASS' if not fails else f'{fails} FAIL'}")
sys.exit(1 if fails else 0)
