"""lib/iterate.py — the auto-iterate counters and brakes (spec agent-auto-iterate-2026-11-16 §3–§5, 11-18 rulings;
audit M1, M2, S1–S6, S11, S12). Real runner backtests in a temp workspace; the quiet rerun is recorded, not spawned.

  - outside a turn nothing is counted or refused
  - a turn id without a ledger is a basic turn (fail-closed)
  - only a successful backtest whose code changed counts; same code never counts, never refused
  - basic: baseline + 1 round, then refused; 3 rounds when the user asked; full: 10, and refused past the deadline
  - sizing / MCPT constants are locked inside a session
  - walk-forward refused while a full session is open; finish puts the best round back and closes
  - another live turn's session refuses; a dead one is closed as it stands
  - paired bootstrap > 1 SE; the good-enough rule per type; params_evaluated accumulates
  - close_turn reports the sessions for telemetry; a baseline-only session is dropped, a stopped one closed as it stands
  - pinned (spec canary-1196 §1-A): round 0 stays current on finish (both tiers), Stop (restore, no rerun, an iterate_pin_restore
    version event, `restored` on the close-turn line), a fault (restore, else pin_missed); a dead session: file untouched
  - the Iteration line carries the stop rule with the numbers, the rounds / minutes left and, on round 0, the scan hint
  - no scan yet this turn: the later rounds' Iteration line and finish say so (a scan before the session counts);
    finish puts the version's own DISPLAY_NAME back, the user's when they renamed it (spec agent-iterate-honesty-2026-12-23)
  - finish restores an untested edit and skips the rerun when the exec test is there; no second session after finish
  - exposure is measured inside iterate (empty / NaN weights never fail the run or block every round)
  - finish putting a version back pushes that version's chart into the chat last, and so does finish's exec-test
    rerun (the closing 「留下第 n 版」 chart, spec clarify-form-v2 A3); the restore button's quiet rerun, a finish
    that skips the rerun and close_turn push none; the pushed copy is a temp file, never strategies/<name>/pnl.png

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_iterate.py
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")
for k in ("BLAVE_TURN_ID", "BLAVE_TURN_PID", "BLAVE_MODE", "BLAVE_QUIET"):
    os.environ.pop(k, None)

import numpy as np
import pandas as pd

import lib.iterate as it
import lib.runner as runner
import lib.strategy as strategy

runner.dotenv_values = lambda *a, **k: {}
fails = 0


def check(cond, msg, detail=""):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg + ("" if cond or not detail else f"  → {detail}"))
    fails += (not cond)


WS = Path(tempfile.mkdtemp(prefix="iterate-"))
os.chdir(WS)
runner._REPO_ROOT = WS
strategy._REPO_ROOT = WS
NAME = "itcheck"
SRC = WS / "strategies" / NAME / "strategy.py"
SRC.parent.mkdir(parents=True)
(WS / "manager").mkdir()
(WS / "manager" / "portfolio_config.json").write_text(json.dumps({"amounts": {}, "exchanges": {}}))   # restore's funded gate reads it

n = 2000
idx = pd.date_range("2024-01-01", periods=n, freq="h")
close = pd.Series(100 + np.cumsum(np.sin(np.arange(n) / 7.0) + 0.05), index=idx)
DF = pd.DataFrame({"Open": close, "High": close * 1.001, "Low": close * 0.999, "Close": close, "Volume": 1.0}, index=idx)


def signals(period):
    return pd.Series(np.where(np.arange(n) % period < period // 2, 1.0, 0.0), index=idx)


def backtest(code, period=40, size=1.0):
    SRC.write_text(code, encoding="utf-8")
    config = {"STRATEGY_NAME": NAME, "SYMBOL": "BTCUSDT", "INTERVAL": "1h", "START": "2024-01-01", "FEE": 0.0005,
              "MCPT": False, "__file__": str(SRC)}
    try:
        runner.run(config, lambda hdrs: DF, lambda d: signals(period) * size)
        return None
    except SystemExit as e:
        return str(e)


def state():
    return json.loads((SRC.parent / "iterate.json").read_text()) if (SRC.parent / "iterate.json").exists() else {}


def ledger(tid, tier, max_rounds, deadline=None, asked=False):
    d = WS / "state" / "iterate"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tid}.json").write_text(json.dumps({"v": 1, "turn": tid, "tier": tier, "started": time.time(),
                                               "deadline": deadline, "max_rounds": max_rounds, "user_asked": asked,
                                               "pid": None, "strategies": []}))
    os.environ["BLAVE_TURN_ID"] = tid


reruns = []
_real_quiet_rerun = it._quiet_rerun
it._quiet_rerun = lambda name, chart=False: reruns.append(name)

# ── outside a turn ──
check(backtest("# a\nMCPT = False\n") is None and not state().get("open"), "outside a turn: nothing counted")
check(it.turn() is None, "turn() is None without BLAVE_TURN_ID")

# ── a turn id without a ledger = basic ──
os.environ["BLAVE_TURN_ID"] = "0" * 16
t = it.turn()
check(t["tier"] == "basic" and t["max_rounds"] == 1 and t.get("unread"), "no ledger → basic (fail-closed)", t)
os.environ["BLAVE_TURN_ID"] = "../../etc"
check(it.turn()["tier"] == "basic", "a malformed turn id → basic")

# ── basic: baseline + 1 round ──
T1 = "a" * 16
ledger(T1, "basic", 1)
check(backtest("# a\nMCPT = False\n") is None and state().get("open") is None, "same code as the current version: not counted")
check(backtest("# b\nMCPT = False\n", period=30) is None and len(state()["open"]["rounds"]) == 1, "first changed-code run opens the session (round 0)")
check(backtest("# b\nMCPT = False\n", period=30) is None and len(state()["open"]["rounds"]) == 1, "rerun of the same code: not counted, not refused")
SRC.write_text("# e\nMCPT = False\n", encoding="utf-8")
try:
    runner.run({"STRATEGY_NAME": NAME, "SYMBOL": "BTCUSDT", "INTERVAL": "1h", "START": "2024-01-01", "FEE": 0.0005,
                "MCPT": False, "__file__": str(SRC)}, lambda hdrs: DF, lambda d: 1 / 0)
except ZeroDivisionError:
    pass
check(len(state()["open"]["rounds"]) == 1, "a backtest that crashed is not counted")
check(backtest("# c\nMCPT = False\n", period=50) is None and len(state()["open"]["rounds"]) == 2, "one round (the adopted parameters) allowed")
msg = backtest("# d\nMCPT = False\n", period=60)
check(msg is not None and "Round limit" in msg and len(state()["open"]["rounds"]) == 2, "basic: a second round is refused, nothing run", msg)
check(backtest("# c\nMCPT = False\n", period=50) is None, "after the cap a same-code rerun still runs")

# ── finish (basic): quiet rerun, closes ──
reruns.clear()
last = it.finish(NAME)
check(reruns == [NAME] and state()["open"] is None and last["tier"] == "basic" and last["rounds"] == 1,
      "finish (basic): one quiet rerun for the exec test, session closed", (reruns, last))

# ── user asked: 3 rounds ──
T2 = "b" * 16
ledger(T2, "basic", 3, asked=True)
for i, p in enumerate((32, 34, 36, 38)):
    backtest(f"# asked {i}\nMCPT = False\n", period=p)
check(len(state()["open"]["rounds"]) == 4, "user asked to optimise: baseline + 3 rounds")
check("Round limit" in (backtest("# asked x\nMCPT = False\n", period=44) or ""), "…and the 4th round is refused")
it.finish(NAME)

# ── full: locked constants, deadline, walk-forward, best round back ──
T3 = "c" * 16
ledger(T3, "full", 10, deadline=time.time() + 600)
backtest("# full 0\nMCPT = False\nLEVERAGE = 1\n", period=40)
msg = backtest("# full 1\nMCPT = False\nLEVERAGE = 2\n", period=42)
check(msg is not None and "LEVERAGE" in msg, "full: leverage changed inside the session → refused", msg)
msg = backtest("# full 1\nMCPT = True\nLEVERAGE = 1\n", period=42)
check(msg is not None and "MCPT" in msg, "MCPT switched on/off inside the session → refused", msg)
backtest("# full 1\nMCPT = False\nLEVERAGE = 1\n", period=42, size=2.0)
op = state()["open"]
check(op["rounds"][-1]["eligible"] is False and op["best"] == op["rounds"][0]["n"],
      "exposure went up (sizing in compute_signals): the round is not eligible as best", op["rounds"][-1])
try:
    import lib.walk_forward as wf
    wf.run_walk_forward(DF, lambda d, a=1, b=1: signals(40), [1], [1], f"strategies/{NAME}", "A", "B", fee=0.0005)
    check(False, "walk-forward refused while the full session is open")
except SystemExit as e:
    check("finish" in str(e), "walk-forward refused while the full session is open")
best = op["best"]
cur_before = strategy.load_index(NAME)["current"]
reruns.clear()
it.finish(NAME)
check(strategy.load_index(NAME)["current"] == best and reruns == [NAME] and state()["open"] is None,
      "finish (full): the best round's code is back (current = best), rerun once, closed",
      (best, cur_before, strategy.load_index(NAME)["current"], reruns))
T4 = "d" * 16
ledger(T4, "full", 10, deadline=time.time() - 1)
backtest("# late 0\nMCPT = False\n", period=46)
check("iteration time is used up" in (backtest("# late 1\nMCPT = False\n", period=48) or ""), "full: past the deadline a new round is refused")
it.finish(NAME)

# ── another turn's session ──
T5, T6 = "e" * 16, "f" * 16
ledger(T5, "full", 10)
backtest("# other 0\nMCPT = False\n", period=52)
st = state()
st["open"]["pid"] = f"{os.getpid()}:"   # this process: alive
(SRC.parent / "iterate.json").write_text(json.dumps(st))
ledger(T6, "full", 10)
msg = backtest("# other 1\nMCPT = False\n", period=54)
check(msg is not None and "Another conversation" in msg, "another live turn iterating the strategy → refused", msg)
st = state()
st["open"]["started"] = time.time() - it.STALE_S - 5
(SRC.parent / "iterate.json").write_text(json.dumps(st))
check(backtest("# other 1\nMCPT = False\n", period=54) is None and state()["open"]["turn"] == T6
      and state()["last"]["turn"] == T5 and state()["last"]["stop"] == "fault",
      "a dead turn's session is closed as it stands (fault) and this turn opens its own")

# ── close_turn: what the runtime calls at turn end ──
import contextlib, io


def closed(tid, stop):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        out = it.close_turn(tid, stop)
    return out, json.loads(buf.getvalue().strip().splitlines()[-1])


reruns.clear()
out, printed = closed(T6, "done")
check(out == [] and printed == [] and state()["open"] is None and reruns == [] and state()["last"]["turn"] == T5,
      "close_turn: a baseline-only session (no round, no scan: Adopt, library as is, just a backtest) is dropped — no rerun, "
      "no telemetry line (audit 0.1.59 B-4)", (out, reruns, state().get("last")))
T7 = "1" * 16
ledger(T7, "full", 10, deadline=time.time() + 600)
backtest("# stop 0\nMCPT = False\n", period=40)
backtest("# stop 1\nMCPT = False\n", period=44)
cur7 = strategy.load_index(NAME)["current"]
SRC.write_text("# stop 2, edited, never run\nMCPT = False\n", encoding="utf-8")
reruns.clear()
out, printed = closed(T7, "user")
check(out == [{"tier": "full", "stop": "user", "rounds": 1, "pinned": 0, "scanned": 0}] and printed == out and state()["open"] is None and reruns == []
      and strategy.load_index(NAME)["current"] == cur7 and SRC.read_text().startswith("# stop 2"),
      "close_turn after Stop: closed as it stands — no revert, no quiet rerun, the file untouched (audit 0.1.59 M1)",
      (out, reruns, strategy.load_index(NAME)["current"], cur7))

# ── B-4: a scan is the flow running; a baseline alone does not hold walk-forward back ──
T8 = "2" * 16
ledger(T8, "full", 10, deadline=time.time() + 600)
backtest("# scan 0\nMCPT = False\n", period=40)
try:
    it.before_walk_forward(NAME)
    wf_ok = True
except SystemExit:
    wf_ok = False
check(wf_ok and not state()["open"].get("scanned"), "full, baseline only: walk-forward is not held back (no flow running)")
it.note_params(NAME, 4)
try:
    it.before_walk_forward(NAME)
    wf_held = False
except SystemExit as e:
    wf_held = "finish" in str(e)
check(state()["open"].get("scanned") is True and wf_held, "…a scan in the session marks the flow running: walk-forward held until finish")
stats_path = SRC.parent / "stats.json"
st_json = json.loads(stats_path.read_text())
st_json["exec_test"] = {"code_hash": strategy.code_hash(SRC.read_bytes()), "lags": {}}
stats_path.write_text(json.dumps(st_json))
reruns.clear()
out, _ = closed(T8, "done")
check(out == [{"tier": "full", "stop": "done", "rounds": 0, "pinned": 0, "scanned": 1}] and reruns == [],
      "close-out (finish): stats.json already has the 成交測試 block for this code → no rerun (audit 0.1.59 B-4)", (out, reruns))

# ── B-3: finish puts an edit nobody backtested back to the current version ──
T9 = "3" * 16
ledger(T9, "basic", 1)
backtest("# edit 0\nMCPT = False\n", period=40)
cur9 = strategy.load_index(NAME)["current"]
SRC.write_text("# edit 1, never run\nMCPT = False\n", encoding="utf-8")
reruns.clear()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    it.finish(NAME)
pre = strategy.versions_dir(NAME) / "pre-restore.py"
check(SRC.read_text().startswith("# edit 0") and strategy.load_index(NAME)["current"] == cur9 and reruns == [NAME]
      and pre.is_file() and pre.read_text().startswith("# edit 1") and f"final version v{cur9}" in buf.getvalue(),
      "finish: strategy.py edited after the last backtest → the current version's code back (the edit kept in pre-restore.py), then the rerun (audit 0.1.59 B-3)",
      (SRC.read_text()[:20], cur9, reruns, buf.getvalue()))

# ── a scan on that edit (compute_signals given defaults only to be scannable) stays on the page ──
TS = "3a" * 8
ledger(TS, "full", 10, deadline=time.time() + 600)
backtest("# scan base\nFAST = 20\nMCPT = False\n", period=42)
curs, live_scan = strategy.load_index(NAME)["current"], SRC.parent / "scan.json"
SRC.write_text("# scan edit\nFAST = 20\nMCPT = False\n", encoding="utf-8")
live_scan.write_text(json.dumps({"code_hash": strategy.code_hash(SRC.read_bytes()), "generated_at": 1}), encoding="utf-8")
it.note_params(NAME, 4)   # what write_scan does
with contextlib.redirect_stdout(io.StringIO()):
    it.finish(NAME)
kept_scan = json.loads(live_scan.read_text()) if live_scan.is_file() else None
check(SRC.read_text().startswith("# scan base") and strategy.load_index(NAME)["current"] == curs and kept_scan is not None
      and not (strategy.versions_dir(NAME) / "pre-restore" / "scan.json").exists(),
      "finish: the edit is put back, the scan it was made for stays in strategies/<name>/ (the reply points at the 參數掃描 tab)", kept_scan)
check(kept_scan is not None and not strategy.hash_matches(SRC.read_bytes(), kept_scan["code_hash"]),
      "…its code_hash is left as scanned, so the desktop still says it ran on other code (the same as after revert_to)")
# a scan of another turn: kept only when it ran on the code put back
for ran_on, stays in (("# another logic\n", False), ("# scan base\nFAST = 20\nMCPT = False\n", True)):
    ledger("3b" * 7 + ("0a" if stays else "0b"), "full", 10, deadline=time.time() + 600)
    SRC.write_text("# scan edit 1\nFAST = 20\nMCPT = False\n", encoding="utf-8")
    live_scan.write_text(json.dumps({"code_hash": strategy.code_hash(ran_on.encode()), "generated_at": 1}), encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        it.finish(NAME)
    put_aside = (strategy.versions_dir(NAME) / "pre-restore" / "scan.json").is_file()
    check(SRC.read_text().startswith("# scan base") and (live_scan.is_file(), put_aside) == (stays, not stays),
          f"…last turn's scan, {'on the code put back: stays' if stays else 'on other code: goes to pre-restore/, not shown as this version'}",
          (live_scan.is_file(), put_aside))
live_scan.unlink()
slot = strategy.versions_dir(NAME) / "pre-restore"
for f in strategy.RESTORE_STASHED:
    (SRC.parent / f).unlink(missing_ok=True)
slot.mkdir(parents=True, exist_ok=True)
(slot / "scan.json").write_text("{}", encoding="utf-8")
SRC.write_text("# scan edit 2\nFAST = 20\nMCPT = False\n", encoding="utf-8")
with contextlib.redirect_stdout(io.StringIO()):
    it.finish(NAME)
check(SRC.read_text().startswith("# scan base") and not live_scan.exists(), "…an older restore's scan.json is not brought back when there was none")
shutil.rmtree(slot, ignore_errors=True)

# ── B-7: exposure measured inside iterate, never NaN ──
check(it._exposure(np.array([0.5, -1.0, np.nan])) == 1.0 and it._exposure(np.array([[0.5, -0.5], [1.0, np.nan]])) == 1.0
      and it._exposure(np.array([])) is None and it._exposure(np.array([np.nan, np.nan])) is None and it._exposure(None) is None,
      "_exposure: 1-D peak |w|, 2-D peak row sum, empty / all-NaN → None (no ValueError out of the runner)")
RUN_SRC = Path(ROOT, "lib", "runner.py").read_text()
check(RUN_SRC.count("_iterate('after_backtest', strategy_name, src0, stats, ver, w_curr)") == 2 and "nanmax(np.abs(w_curr))" not in RUN_SRC,
      "runner hands the raw weights to after_backtest (both Type A and Type C), computes no exposure itself")
T11 = "5" * 16
ledger(T11, "full", 10, deadline=time.time() + 600)
backtest("# nan 0\nMCPT = False\n", period=40)
st = state()
st["open"]["exposure0"] = float("nan")
(SRC.parent / "iterate.json").write_text(json.dumps(st))
backtest("# nan 1\nMCPT = False\n", period=44)
check(state()["open"]["turn"] == T11 and len(state()["open"]["rounds"]) == 2 and state()["open"]["rounds"][-1]["eligible"] is True, "a session whose baseline exposure is NaN does not mark every later round 'exposure went up'",
      state()["open"]["rounds"][-1])
with contextlib.redirect_stdout(io.StringIO()):
    it.close_turn(T11, "done")

# ── B-2: finished this turn → a new changed-code run does not open a second session ──
T10 = "4" * 16
ledger(T10, "basic", 1)
backtest("# again 0\nMCPT = False\n", period=40)
backtest("# again 1\nMCPT = False\n", period=44)
with contextlib.redirect_stdout(io.StringIO()):
    it.finish(NAME)
msg = backtest("# again 2\nMCPT = False\n", period=48)
check(msg is not None and "already finished this turn" in msg and state()["open"] is None,
      "basic: after finish, another changed-code backtest in the same turn is refused, not a fresh round count (audit 0.1.59 B-2)", msg)
check(backtest("# again 1\nMCPT = False\n", period=44) is None, "…the finished version's same-code rerun still runs")

# ── params_evaluated ──
before = state()["params_evaluated"]
it.note_params(NAME, 120)
check(state()["params_evaluated"] == before + 120, "write_scan cells add to params_evaluated")
import lib.param_scan as ps
from lib.param_scan import write_scan
ps._IMPORTED_AT = time.time() + 1   # a scan process started after the last edit (the stale-scan guard is not under test)
g = np.full((2, 2), 1.0)
write_scan(g, [1, 2], [1, 2], g, (0, 0), f"strategies/{NAME}", "A", "B", 0.0005, None, None)
check(state()["params_evaluated"] == before + 124, "…counted from write_scan itself (4 cells)")

# ── bootstrap, good enough, plan ──
vd = strategy.versions_dir(NAME)
days = [f"2024-{m:02d}-{d:02d}" for m in range(1, 7) for d in range(1, 29)]
rng = np.random.default_rng(1)
base = rng.normal(0.0005, 0.01, len(days))
for v, r in ((901, base), (902, base + 0.002), (903, base + rng.normal(0, 0.0001, len(days)))):
    (vd / f"v{v}.json").write_text(json.dumps({"daily_dates": days, "daily_returns": list(map(float, r))}))
check(it.improved(NAME, 902, 901)[0] is True, "a clearly better curve beats one SE")
check(it.improved(NAME, 903, 901)[0] is False, "noise around the same curve does not")
check(it.good_enough({"Sharpe Ratio": 1.2, "Benchmark Sharpe Ratio": 0.8, "MCPT p-value": 0.01}), "Type A: beats B&H Sharpe and p < 0.05 → good")
check(not it.good_enough({"Sharpe Ratio": 1.2, "Benchmark Sharpe Ratio": 0.8}), "Type A without a p-value → not good")
check(not it.good_enough({"Sharpe Ratio": 0.5, "Benchmark Sharpe Ratio": 0.8, "MCPT p-value": 0.01}), "Type A under the B&H Sharpe → not good")
check(it.good_enough({"Sharpe Ratio": 1.0, "Total Return [%]": 90.0, "benchmark_bh": {"sharpe_ratio": 0.7, "ret_pct": 80.0}}),
      "Type C: beats the B&H benchmark's Sharpe (and its return)")
check(it.good_enough({"Sharpe Ratio": 1.0, "benchmark_strategy_sharpe_pct": 80, "benchmark_strategy_ret_pct": 80})
      and not it.good_enough({"Sharpe Ratio": 1.0, "benchmark_strategy_sharpe_pct": 79.9, "benchmark_strategy_ret_pct": 80}),
      "mixed Type C: ≥ 80th percentile of random portfolios")
stats = json.loads((SRC.parent / "stats.json").read_text())
check(isinstance(stats.get("Benchmark Sharpe Ratio"), (int, float)), "Type A stats.json carries the B&H Sharpe")
os.environ["BLAVE_TURN_ID"] = T1
(SRC.parent / "source.json").write_text("{}")
check(it.plan(NAME)["checks_only"] in (None, "library") and it.plan(NAME)["tier"] == "basic", "plan(): tier from the ledger", it.plan(NAME))
os.environ.pop("BLAVE_TURN_ID", None)
check(it.plan(NAME)["tier"] == "full", "plan() outside a turn (BYO): full")

# ── Type C: the return floor (spec typec-iterate-return-floor-2026-11-27 §4.1, §5) ──
def tc_stats(ret, sharpe=1.0, bench_ret=50.0, bench_sharpe=0.5, trades=40, mixed=None):
    st = {"Sharpe Ratio": sharpe, "Total Return [%]": ret, "Trades": trades}
    if mixed is not None:
        st.update({"benchmark_strategy_sharpe_pct": mixed[0], "benchmark_strategy_ret_pct": mixed[1]})
    else:
        st["benchmark_bh"] = None if bench_ret is None else {"ret_pct": bench_ret, "sharpe_ratio": bench_sharpe}
    return st


def judged(name, tid, base_ret, round_ret, curve, bench_ret=50.0, drop_best_ret=False):
    """A Type C session through after_backtest itself: baseline v1 (return base_ret), then v2 whose daily curve is
    `curve` ('better' beats one SE, 'noise' does not) and whose return is round_ret. Returns (round, op, printed)."""
    ledger(tid, "full", 10, deadline=time.time() + 600)
    vdir = strategy.versions_dir(name)
    vdir.mkdir(parents=True, exist_ok=True)
    r2 = base + 0.002 if curve == "better" else base + rng.normal(0, 0.0001, len(days))
    for v, r in ((1, base), (2, r2)):
        (vdir / f"v{v}.json").write_text(json.dumps({"daily_dates": days, "daily_returns": list(map(float, r))}))
    with contextlib.redirect_stdout(io.StringIO()):
        it.after_backtest(name, b"# base\n", tc_stats(base_ret, bench_ret=bench_ret), 1)
    if drop_best_ret:
        st_ = json.loads((WS / "strategies" / name / "iterate.json").read_text())
        st_["open"]["rounds"][0].pop("ret", None)
        (WS / "strategies" / name / "iterate.json").write_text(json.dumps(st_))
    buf_ = io.StringIO()
    with contextlib.redirect_stdout(buf_):
        it.after_backtest(name, b"# round\n", tc_stats(round_ret, bench_ret=bench_ret), 2)
    op_ = json.loads((WS / "strategies" / name / "iterate.json").read_text())["open"]
    return op_["rounds"][-1], op_, buf_.getvalue()


# must be red on the old code
check(not it.good_enough(tc_stats(40.0, sharpe=1.0, bench_ret=80.0, bench_sharpe=0.7)),
      "Type C: Sharpe beats the benchmark but the return trails it → not good enough")
check(not it.good_enough(tc_stats(40.0, mixed=(80, 79.9))), "mixed Type C: Sharpe at the 80th percentile, return at 79.9 → not good enough")
r, op, out = judged("tc3", "6" * 16, 100.0, 50.0, "better", bench_ret=80.0)
check(r.get("kept") is False and r.get("floor") is False and op["best"] == 1
      and "return fell below the best round's and trails the benchmark" in out,
      "Type C round: Sharpe beats one SE but the return fell below the best round's and trails the benchmark → not kept", (r, out))
floor_rounds = []
r, _, _ = judged("tc10", "7" * 16, 100.0, 90.0, "better", bench_ret=80.0)
floor_rounds.append(r)
check(r.get("kept") is True, "Type C round: return below the best round's but still above the benchmark → kept", r)
r, _, _ = judged("tc12", "8" * 16, 100.0, 10.0, "better", bench_ret=80.0, drop_best_ret=True)
floor_rounds.append(r)
check(r.get("kept") is True, "an open session from before the floor (best round has no ret) is not compared", r)
check(not it.good_enough(tc_stats(200.0, bench_ret=None)), "benchmark_bh None (fetch failed, key kept) → not good enough")
r, _, _ = judged("tc13", "9" * 16, 100.0, 120.0, "better", bench_ret=None)
floor_rounds.append(r)
check(r.get("kept") is True, "benchmark_bh None: a return not below the best round's → kept", r)
for nm, tid, bad in (("tc14a", "a1" * 8, None), ("tc14b", "a2" * 8, float("nan"))):
    r, _, _ = judged(nm, tid, 100.0, bad, "better", bench_ret=80.0)
    floor_rounds.append(r)
    check(r.get("kept") is True, f"this round's Total Return is {bad!r} → not compared, kept follows improved", r)
check(len(floor_rounds) == 5 and all(x.get("floor") is True for x in floor_rounds),
      "Type C rounds that pass (or are not compared) record floor True", [x.get("floor") for x in floor_rounds])

# green on the old code too
check(it.good_enough(tc_stats(90.0, sharpe=1.0, bench_ret=80.0, bench_sharpe=0.7))
      and it.good_enough(tc_stats(90.0, mixed=(80, 80))), "Type C / mixed: both beat the benchmark → good enough")
check("benchmark_bh" not in stats and "benchmark_strategy_sharpe_pct" not in stats,
      "a Type A stats.json carries neither benchmark_bh nor benchmark_strategy_sharpe_pct (the Type C split keys)")
ledger("a3" * 8, "full", 10)
(strategy.versions_dir("ta9")).mkdir(parents=True, exist_ok=True)
for v, rr in ((1, base), (2, base + 0.002)):
    (strategy.versions_dir("ta9") / f"v{v}.json").write_text(json.dumps({"daily_dates": days, "daily_returns": list(map(float, rr))}))
with contextlib.redirect_stdout(io.StringIO()):
    it.after_backtest("ta9", b"# a\n", {"Sharpe Ratio": 1.0, "Total Return [%]": 100.0, "Trades": 40, "Benchmark Sharpe Ratio": 0.5}, 1)
    it.after_backtest("ta9", b"# b\n", {"Sharpe Ratio": 1.2, "Total Return [%]": 10.0, "Trades": 40, "Benchmark Sharpe Ratio": 0.5}, 2)
r = json.loads((WS / "strategies" / "ta9" / "iterate.json").read_text())["open"]["rounds"][-1]
check("floor" not in r and r["kept"] is True, "Type A round: no floor key, kept by improved alone (a lower return does not matter)", r)
ledger("a4" * 8, "basic", 1)
with contextlib.redirect_stdout(io.StringIO()):
    it.after_backtest("tc15", b"# a\n", tc_stats(100.0, trades=5), None)
    it.after_backtest("tc15", b"# b\n", tc_stats(10.0, trades=5), None)
    try:
        it.finish("tc15")
        ok15 = True
    except Exception as e:
        ok15 = repr(e)
check(ok15 is True, "no eligible round (best is None) → finish does not revert or raise", ok15)

# real Type C backtests for finish / close_turn
CN = 600
CIDX = pd.bdate_range("2023-01-02", periods=CN)
crng = np.random.default_rng(11)
CCLOSE = pd.DataFrame(100 * np.exp(np.cumsum(crng.normal(0.0006, 0.012, (CN, 5)), axis=0)), index=CIDX,
                      columns=["2330", "2317", "2454", "2303", "1301"])
COPEN = CCLOSE.shift(1).fillna(CCLOSE.iloc[0])
BENCH = {"close": None}
runner._pick_benchmark = lambda *a, **k: ("0050", "0050_bh", True, lambda s, e: BENCH["close"][s:e])


def set_bench(total_pct):
    b_idx = pd.bdate_range("2022-12-01", "2025-12-31")
    BENCH["close"] = pd.Series(np.linspace(100, 100 * (1 + total_pct / 100), len(b_idx)), index=b_idx)


def tc_weights(c, scale):
    mom = c.pct_change(20, fill_method=None)
    rank = mom.rank(axis=1, ascending=False, method="first", na_option="bottom")
    w = pd.DataFrame(np.where((rank <= 2) & mom.notna(), 0.5, 0.0), index=c.index, columns=c.columns)
    wk = pd.Series(c.index.to_period("W"), index=c.index)
    w[~(wk != wk.shift(1)).to_numpy()] = np.nan
    return w.ffill().fillna(0.0).values * scale


def tc_backtest(name, code, scale=1.0):
    src = WS / "strategies" / name / "strategy.py"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(code, encoding="utf-8")
    cfg = {"STRATEGY_NAME": name, "INTERVAL": "1d", "START": "2023-01-02", "FEE": 0.001, "WARMUP": 20, "__file__": str(src)}
    with contextlib.redirect_stdout(io.StringIO()) as b:
        try:
            runner.run(cfg, lambda h: (CCLOSE.copy(), COPEN.copy()),
                       lambda d: (tc_weights(d[0], scale), pd.concat({"close": d[0], "open": d[1]}, axis=1)))
        except SystemExit as e:
            return str(e)
    return None


def tc_state(name):
    return json.loads((WS / "strategies" / name / "iterate.json").read_text())


def finish_out(name, stop=None, skip_scan="slow"):   # most sessions here never scan; the refusal has its own section
    b = io.StringIO()
    with contextlib.redirect_stdout(b):
        it.finish(name, stop, skip_scan=skip_scan)
    return b.getvalue()


set_bench(5000.0)   # every version trails the benchmark
ledger("b1" * 8, "basic", 1)
tc_backtest("tcf4", "# c0\n")
tc_backtest("tcf4", "# c1 half\n", scale=0.5)
rr = tc_state("tcf4")["open"]["rounds"]
base4 = rr[0]["n"]
check(len(rr) == 2 and rr[0].get("eligible") and rr[1].get("eligible") and rr[1].get("floor") is False,
      "real Type C: the half-size round trails the benchmark and the baseline's return (floor False)", rr)
reruns.clear()
out4 = finish_out("tcf4")
check(strategy.load_index("tcf4")["current"] == base4 and (WS / "strategies" / "tcf4" / "strategy.py").read_text().startswith("# c0")
      and "put back:" in out4 and f"final version v{base4}" in out4,
      "basic Type C, floor False → finish puts the baseline back and says why", (strategy.load_index("tcf4")["current"], out4))

ledger("b2" * 8, "basic", 3, asked=True)
tc_backtest("tcf5", "# c0\n")
tc_backtest("tcf5", "# c1\n", scale=0.6)
tc_backtest("tcf5", "# c2\n", scale=0.4)
base5 = tc_state("tcf5")["open"]["rounds"][0]["n"]
finish_out("tcf5")
check(strategy.load_index("tcf5")["current"] == base5, "basic + 「幫我優化」 (3 rounds): the last round below the floor → put back to the best round (Wei 11-27)")

T_C6 = "b3" * 8
ledger(T_C6, "basic", 1)
tc_backtest("tcf6", "# c0\n")
tc_backtest("tcf6", "# c1\n", scale=0.5)
base6 = tc_state("tcf6")["open"]["rounds"][0]["n"]
open6 = [{k: r[k] for k in ("n", "kept", "eligible", "floor") if k in r} for r in tc_state("tcf6")["open"]["rounds"]]
with contextlib.redirect_stdout(io.StringIO()):
    it.close_turn(T_C6, "time")
check(tc_state("tcf6")["last"].get("round_log") == open6 and "floor" in open6[1] and "floor" not in open6[0],
      "last.round_log of a close_turn-closed Type C session = open.rounds' verdict fields, floor kept where it was set",
      (tc_state("tcf6")["last"].get("round_log"), open6))
check(strategy.load_index("tcf6")["current"] == base6, "a turn that ends without finish: close_turn puts the floor-failing round back too")

ledger("b4" * 8, "full", 10, deadline=time.time() + 600)
tc_backtest("tcf16", "# c0\n")
tc_backtest("tcf16", "# c1\n", scale=0.5)
reverts = []
_orig_revert = it.revert_to
it.revert_to = lambda name, n, chart=True: reverts.append((name, n))
try:
    finish_out("tcf16")
finally:
    it.revert_to = _orig_revert
check(len(reverts) == 1, "full Type C, floor False: put back once (not once per reason)", reverts)

T_C17 = "b5" * 8
ledger(T_C17, "full", 10, deadline=time.time() + 600)
tc_backtest("tcf17", "# c0\n")
tc_backtest("tcf17", "# c1\n", scale=0.5)
cur17 = strategy.load_index("tcf17")["current"]
reruns.clear()
with contextlib.redirect_stdout(io.StringIO()):
    it.close_turn(T_C17, "user")
check(strategy.load_index("tcf17")["current"] == cur17 and reruns == [] and tc_state("tcf17")["last"]["stop"] == "user",
      "Stop: closed as it stands even when the round failed the floor (no put back, no rerun)")

set_bench(-50.0)   # every version beats the benchmark
ledger("b6" * 8, "basic", 1)
tc_backtest("tcf18", "# c0\n")
tc_backtest("tcf18", "# c1\n", scale=0.5)
rr = tc_state("tcf18")["open"]["rounds"]
cur18 = strategy.load_index("tcf18")["current"]
out18 = finish_out("tcf18")
check(rr[1].get("kept") is False and strategy.load_index("tcf18")["current"] == cur18 != rr[0]["n"] and "put back" not in out18,
      "basic Type C, floor True and not better beyond noise → kept as adopted, no put back (§11)", (rr, out18))
check(f"final version v{cur18}" in out18, "finish names the version the file actually holds (not the best round)", out18)

# ── the chart put back reaches the chat (uid 29026 12-11: v2's chart was the chat's last, the reply said v1) ──
import subprocess
import types
import lib.notify as notify

PH = "itphoto"
PH_SRC = WS / "strategies" / PH / "strategy.py"
PH_SIZE = {"# ph 0\nMCPT = False\n": 1.0, "# ph 1\nMCPT = False\n": 0.5,
           "# ph 2\nMCPT = False\n": 0.8, "# ph 3\nMCPT = False\n": 0.4, "# ph 4\nMCPT = False\n": 0.6}


def ph_backtest(code):
    PH_SRC.parent.mkdir(parents=True, exist_ok=True)
    PH_SRC.write_text(code, encoding="utf-8")
    cfg = {"STRATEGY_NAME": PH, "SYMBOL": "BTCUSDT", "INTERVAL": "1h", "START": "2024-01-01", "FEE": 0.0005,
           "MCPT": False, "__file__": str(PH_SRC)}
    with contextlib.redirect_stdout(io.StringIO()):
        runner.run(cfg, lambda hdrs: DF, lambda d: signals(40) * PH_SIZE[code], send_telegram_fn=lambda m: None)


def ph_ret():
    return json.loads((PH_SRC.parent / "stats.json").read_text())["Total Return [%]"]


ENV_KEYS = ("BLAVE_QUIET", "BLAVE_MODE", "BLAVE_PUSH_CHART", "BLAVE_EXEC_TEST")


def inproc_run(argv, cwd, env, **kw):
    """_quiet_rerun's subprocess, run in this process with the env it built (the temp workspace has no lib/)"""
    saved = {k: os.environ.get(k) for k in ENV_KEYS}
    for k in ENV_KEYS:
        if k in env:
            os.environ[k] = env[k]
        else:
            os.environ.pop(k, None)
    try:
        ph_backtest((Path(cwd) / argv[1]).read_text(encoding="utf-8"))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return subprocess.CompletedProcess(argv, 0, "", "")


pushes, tg, push_dirs = [], [], []
_real_push, _real_tg = notify.report_photo_web, notify.send_photo
notify.send_photo = lambda path, caption=None: tg.append(Path(path).name)
notify.report_photo_web = lambda path, caption=None: (push_dirs.append(Path(path).parent), pushes.append(
    (Path(path).name, it.S.load_index(PH)["current"], ph_ret())))
it._quiet_rerun, _stub_rerun = _real_quiet_rerun, it._quiet_rerun
it.subprocess = types.SimpleNamespace(run=inproc_run)
try:
    ledger("c1" * 8, "full", 10, deadline=time.time() + 600)
    ph_backtest("# ph 0\nMCPT = False\n")
    v1, ret1 = strategy.load_index(PH)["current"], ph_ret()
    ph_backtest("# ph 1\nMCPT = False\n")
    op = json.loads((PH_SRC.parent / "iterate.json").read_text())["open"]
    v2, ret2 = strategy.load_index(PH)["current"], ph_ret()
    check(op["best"] == v1 != v2 and ret1 != ret2 and pushes[-1] == ("pnl.png", v2, ret2),
          "setup: v1 → v2 not better beyond noise, v2's chart is the chat's last", (op["best"], v1, v2, pushes))
    pushes.clear()
    tg.clear()
    out_ph = finish_out(PH)
    check(strategy.load_index(PH)["current"] == v1 and pushes == [("pnl.png", v1, ret1)] and f"final version v{v1}" in out_ph,
          "finish puts v1 back in a turn: v1's redrawn chart is pushed once, after v2's (the chat's last chart is v1)",
          (pushes, ret1, ret2))
    check(tg == ["pnl.png"], "…and Telegram gets that chart too, like any backtest's", tg)

    pushes.clear()
    tg.clear()
    os.environ.update({"BLAVE_QUIET": "1", "BLAVE_MODE": "backtest"})
    try:
        ph_backtest(PH_SRC.read_text(encoding="utf-8"))
    finally:
        os.environ.pop("BLAVE_QUIET", None)
        os.environ.pop("BLAVE_MODE", None)
    cl_src = Path(ROOT, "runtime", "command_listener.py").read_text(encoding="utf-8")
    check(pushes == [] and tg == [] and "BLAVE_PUSH_CHART" not in cl_src,
          "the restore button's rerun (runtime: BLAVE_QUIET=1, no BLAVE_PUSH_CHART) still pushes nothing", pushes)
    ledger("c3" * 8, "full", 10, deadline=time.time() + 600)
    ph_backtest("# ph 4\nMCPT = False\n")
    it.note_params(PH, 4)
    v5 = strategy.load_index(PH)["current"]
    no_xt = "exec_test" not in json.loads((PH_SRC.parent / "stats.json").read_text())
    pushes.clear()
    tg.clear()
    finish_out(PH)
    xt = json.loads((PH_SRC.parent / "stats.json").read_text()).get("exec_test")
    check(no_xt and strategy.load_index(PH)["current"] == v5 and pushes == [("pnl.png", v5, ph_ret())] and tg == ["pnl.png"]
          and isinstance(xt, dict) and strategy.hash_matches(PH_SRC.read_bytes(), xt.get("code_hash")),
          "finish with nothing to put back: the exec-test rerun fills 成交測試 and pushes the closing chart once",
          (no_xt, pushes, tg, xt and xt.get("code_hash")))
    pushes.clear()
    tg.clear()
    finish_out(PH)
    check(pushes == [] and tg == [], "finish again: the exec test is there, no rerun, no chart", (pushes, tg))
    check(push_dirs and PH_SRC.parent not in push_dirs and all(not d.exists() for d in push_dirs),
          "every pushed chart was a temp copy outside the strategy folder, removed after the run", push_dirs)

    T_PH2 = "c2" * 8
    ledger(T_PH2, "full", 10, deadline=time.time() + 600)
    ph_backtest("# ph 2\nMCPT = False\n")
    v3 = strategy.load_index(PH)["current"]
    ph_backtest("# ph 3\nMCPT = False\n")
    pushes.clear()
    with contextlib.redirect_stdout(io.StringIO()):
        it.close_turn(T_PH2, "time")
    check(strategy.load_index(PH)["current"] == v3 and pushes == [],
          "close_turn puts the best round back without a chart (the reply is already written)", pushes)
finally:
    notify.report_photo_web, notify.send_photo = _real_push, _real_tg
    it._quiet_rerun = _stub_rerun
    it.subprocess = subprocess

# ── pinned: the user's rules stay current however the session ends (spec canary-1196-agent-issues-2026-12-18 §1-A) ──
def pa_backtest(name, code, period=40):
    src = WS / "strategies" / name / "strategy.py"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(code, encoding="utf-8")
    cfg = {"STRATEGY_NAME": name, "SYMBOL": "BTCUSDT", "INTERVAL": "1h", "START": "2024-01-01", "FEE": 0.0005,
           "MCPT": False, "__file__": str(src)}
    note = __import__("re").search(r"VERSION_NOTE = '([^']*)'", code)
    if note:
        cfg["VERSION_NOTE"] = note.group(1)
    with contextlib.redirect_stdout(io.StringIO()) as b:
        try:
            runner.run(cfg, lambda hdrs: DF, lambda d: signals(period))
        except SystemExit as e:
            return str(e), b.getvalue()
    return None, b.getvalue()


def pst(name):
    return json.loads((WS / "strategies" / name / "iterate.json").read_text())


def code_of(name):
    return (WS / "strategies" / name / "strategy.py").read_text()


def set_best(name, n):
    st = pst(name)
    st["open"]["best"] = n
    (WS / "strategies" / name / "iterate.json").write_text(json.dumps(st))


def cur_of(name):
    return strategy.load_index(name)["current"]


def pin_out(name):
    b = io.StringIO()
    with contextlib.redirect_stdout(b):
        try:
            r = it.pin(name)
        except SystemExit as e:
            return False, str(e)
    return r, b.getvalue()


EV = WS / "state" / "version_events.jsonl"


def events():
    return [json.loads(x) for x in EV.read_text().splitlines()] if EV.exists() else []


def three_rounds(name, tid, tier="full", max_rounds=10, do_pin=True):
    ledger(tid, tier, max_rounds, deadline=time.time() + 600 if tier == "full" else None)
    if do_pin:
        pin_out(name)
    _, out0 = pa_backtest(name, f"# {name} r0\nVERSION_NOTE = 'user rules'\nMCPT = False\n", period=40)
    r0 = cur_of(name)
    pa_backtest(name, f"# {name} r1\nVERSION_NOTE = 'slower'\nMCPT = False\n", period=46)
    r1 = cur_of(name)
    if max_rounds > 1:
        pa_backtest(name, f"# {name} r2\nVERSION_NOTE = 'faster'\nMCPT = False\n", period=36)
    return r0, r1, cur_of(name), out0


# outside a turn, a bad name
os.environ.pop("BLAVE_TURN_ID", None)
r, o = pin_out("pinx")
check(r is False and "Not pinned" in o and not (WS / "strategies" / "pinx").exists(),
      "pin outside a turn: nothing pinned, nothing created, exit normally", o)
ledger("e1" * 8, "full", 10)
r, o = pin_out("../etc")
check(r is False and "not a strategy folder name" in o, "pin: a name that is not a folder name is refused", o)
r, o = pin_out("pin_new")
check(r is True and not (WS / "strategies" / "pin_new").exists()
      and json.loads((WS / "state" / "iterate" / ("e1" * 8 + ".json")).read_text()).get("pinned") == ["pin_new"],
      "pin before the strategy folder exists: kept in the turn ledger, no folder created (6-A's test -e stays honest)", o)

WHOSE = "only what the user gave is theirs: typed (in a form too), pasted, linked, attached, or already in their strategy or preferences; an option they only picked in a form is yours."
# full: finish puts round 0 back (not the best round), says both versions, walk-forward then runs on round 0
P1 = "pin_full"
r0, r1, r2, out0 = three_rounds(P1, "e2" * 8)
set_best(P1, r2)
check(pst(P1)["open"].get("pinned") is True, "pin before the first backtest → the session opens pinned")
check("parameter scan is next" in out0 and "round(s) or" in out0 and "min left" in out0 and "MCPT is off" in out0,
      "round 0's Iteration line: the stop rule, rounds and minutes left, and the scan as the flow's next step", out0)
_, out3 = pa_backtest(P1, f"# {P1} r3\nMCPT = False\n", period=38)
check("parameter scan is next" not in out3 and "7 round(s) or" in out3 and f"pinned: the user's v{r0} stays current" in out3
      and "good enough: no" in out3, "a later round's line: no scan hint, rounds left counted down, the pin restated", out3)
reruns.clear()
o = finish_out(P1)
last = pst(P1)["last"]
check(cur_of(P1) == r0 and code_of(P1).startswith(f"# {P1} r0") and reruns == [P1],
      "pinned + full: finish puts round 0 back (current = round 0, its code in the file), one quiet rerun",
      (cur_of(P1), r0, r2, reruns))
check("the user's rules" not in o and f"kept v{r0} (the version written from the user's request) as current; best changed round v{r2} (faster) saved as a version." in o
      and "stop=" in o and "Out-of-sample validation may run now" in o and "final version" not in o,
      "pinned finish prints the user's version and the best changed one with its note", o)
check(last["pinned"] is True and last["best_changed"] == r2 and last["pin_missed"] is False and last["best"] == r2,
      "last records pinned / best_changed / pin_missed", last)
_rl = last.get("round_log")
check(isinstance(_rl, list) and [x["n"] for x in _rl] == [r0, r1, r2, r2 + 1]
      and _rl[0]["n"] == r0 and all(set(x) <= {"n", "kept", "eligible", "floor"} and {"n", "kept", "eligible"} <= set(x) for x in _rl)
      and _rl[0]["kept"] is True,
      "last.round_log: every round in order, {n, kept, eligible[, floor]} only (the runtime's iter_round source once closed)", _rl)
check(any(i.get("n") == r2 for i in strategy.load_index(P1)["items"]), "the best changed round stays in the version list")
try:
    it.before_walk_forward(P1)
    wf_ok = True
except SystemExit:
    wf_ok = False
check(wf_ok and code_of(P1).startswith(f"# {P1} r0"), "walk-forward after a pinned finish runs on round 0's code")

# best is round 0 itself: no "best changed" version
P1b = "pin_nochange"
r0, r1, r2, _ = three_rounds(P1b, "e3" * 8)
set_best(P1b, r0)
o = finish_out(P1b)
check(WHOSE in o, "pinned: finish says a number the agent filled in is not the user's rule", o)
check(cur_of(P1b) == r0 and "no changed round beat it." in o and pst(P1b)["last"]["best_changed"] is None,
      "pinned, no round beat round 0: the line says so, best_changed is null", o)

# basic: the adopted-parameters round is put back too
P2 = "pin_basic"
r0, r1, _, _ = three_rounds(P2, "e4" * 8, tier="basic", max_rounds=1)
reruns.clear()
o = finish_out(P2)
check(r1 != r0 and cur_of(P2) == r0 and code_of(P2).startswith(f"# {P2} r0") and reruns == [P2],
      "pinned + basic: finish after the adopted round puts round 0 back", (r0, r1, cur_of(P2), o))
P2n = "nopin_basic"
r0n, r1n, _, _ = three_rounds(P2n, "e5" * 8, tier="basic", max_rounds=1, do_pin=False)
finish_out(P2n)
check(cur_of(P2n) == r1n and pst(P2n)["last"]["pinned"] is False, "not pinned, basic: the adopted round stays (unchanged)")

# not pinned, full: the best round stays (unchanged)
P3n = "nopin_full"
r0n, r1n, r2n, _ = three_rounds(P3n, "e6" * 8, do_pin=False)
set_best(P3n, r1n)
o = finish_out(P3n)
check(cur_of(P3n) == r1n and f"final version v{r1n}" in o and "user's request" not in o,
      "not pinned, full: finish keeps the best round as before", o)

# Stop: round 0 back without a rerun, an iterate_pin_restore event, `restored` in the close-turn line
P4 = "pin_stop"
T_P4 = "e7" * 8
r0, r1, r2, _ = three_rounds(P4, T_P4)
(WS / "strategies" / P4 / "strategy.py").write_text(f"# {P4} edited, never run\nMCPT = False\n", encoding="utf-8")
reruns.clear()
t_before = time.time()
out, printed = closed(T_P4, "user")
ev = (events() or [{}])[-1]
check(cur_of(P4) == r0 and code_of(P4).startswith(f"# {P4} r0") and reruns == [] and not (WS / "strategies" / P4 / "stats.json").exists(),
      "pinned + Stop: round 0's code back and current = round 0, no rerun (stats.json moved aside until one)",
      (cur_of(P4), r0, reruns))
check(printed == [{"tier": "full", "stop": "user", "rounds": 2, "pinned": 1, "scanned": 0, "name": P4, "restored": r0}] and printed == out,
      "close-turn's line is still a list; the restored session adds name and restored", printed)
check(set(ev) == {"at", "name", "n", "prev", "backed_up", "kind"} and ev["kind"] == "iterate_pin_restore"
      and ev["name"] == P4 and ev["n"] == r0 and ev["prev"] == r2 and ev["backed_up"] is True and ev["at"] >= t_before,
      "the stop writes one iterate_pin_restore event (n = round 0, prev = current, the untested edit backed up)", ev)
last = pst(P4)["last"]
check(last["stop"] == "user" and last["pinned"] is True and last["pin_missed"] is False and pst(P4)["open"] is None,
      "…closed with stop=user", last)
sys.modules.setdefault("claude_agent_sdk", __import__("types").ModuleType("claude_agent_sdk"))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.environ.setdefault("BLAVE_AGENT_WORKSPACE", str(WS))
import agent_turn as _at   # noqa: E402
_at.VERSION_EVENTS_PATH = str(EV)
_restore_note_p4 = _at.version_restore_note(t_before - 1)
if "iterate_pin_restore" in getattr(_at, "VERSION_EVENT_KINDS", ()):   # runtime 1.1.198+: told in its own line
    check(_restore_note_p4 and f"「{P4}」放回用戶給的規則 v{r0}" in _restore_note_p4 and "版本選單把" not in _restore_note_p4,
          "this tree's runtime tells the iterate_pin_restore kind in its own line (not the version-menu restore)", _restore_note_p4)
else:
    check(_restore_note_p4 is None,
          "this tree's runtime skips the iterate_pin_restore kind (no 「版本選單還原」 sentence for a pin close)")


def rt1198_dir():
    """A runtime whose version_restore_note knows the pin kinds: this tree's, else BLAVE_RT1198_RUNTIME, else the
    feat/rt-1198 worktree beside this one. None when none is readable."""
    for d in (os.path.join(ROOT, "runtime"), os.environ.get("BLAVE_RT1198_RUNTIME"),
              os.path.expanduser("~/blave-wt/ba-rt-1198/runtime")):
        try:
            if d and "iterate_pin_restore" in Path(d, "agent_turn.py").read_text(encoding="utf-8"):
                return d
        except OSError:
            pass
    return None


_RT_PROBE = r"""
import json, os, sqlite3, sys, types
rt, events, db, sid, t_user, t_asst = sys.argv[1:7]
os.environ["BLAVE_AGENT_DB"] = db
sys.modules.setdefault("claude_agent_sdk", types.ModuleType("claude_agent_sdk"))
sys.path.insert(0, rt)
import session_store as ss
import agent_turn as at
at.VERSION_EVENTS_PATH = events
conn = ss._conn()
conn.execute("INSERT INTO turns (session_id, role, content, created_at) VALUES (?, 'user', 'u', ?)", (sid, float(t_user)))
conn.execute("INSERT INTO turns (session_id, role, content, created_at) VALUES (?, 'assistant', 'a', ?)", (sid, float(t_asst)))
conn.commit()
conn.close()
print(json.dumps({"user": at.version_restore_note(ss.last_turn_at(sid, role="user")),
                  "any": at.version_restore_note(ss.last_turn_at(sid))}))
"""
RT = rt1198_dir()
if RT is None:
    print("  SKIP  runtime 1.1.198's version_restore_note: no runtime with the pin kinds found (this tree, "
          "BLAVE_RT1198_RUNTIME, ~/blave-wt/ba-rt-1198/runtime)")
else:
    import subprocess as _sp
    _db = WS / "probe-session.db"
    r = _sp.run([sys.executable, "-c", _RT_PROBE, RT, str(EV), str(_db), "s1", str(t_before - 0.5), str(time.time())],
                cwd=str(WS), env={**os.environ, "BLAVE_AGENT_WORKSPACE": str(WS)}, capture_output=True, text=True, timeout=120)
    try:
        notes = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        notes = {}
    nu = notes.get("user") or ""
    check(f"「{P4}」放回用戶給的規則 v{r0}(收場前停在 v{r2})" in nu and "先重讀檔案" in nu and "pre-restore.py" in nu
          and "版本選單" not in nu,
          f"runtime 1.1.198 ({RT}), real order (user row → close-turn event → assistant row), since = the user row: "
          "the pin-restore sentence reaches the next turn", (nu[:300], r.stderr[-300:]))
    check(notes.get("any") is None or P4 not in (notes.get("any") or ""),
          "…and with since = the assistant row (the old query) it would have been dropped: the user-row since is what fixes it",
          notes.get("any"))
check(_at._VERSION_EVENT_NAME_RE.pattern == it._NAME_RE.pattern,
      "pin's name check = the runtime's version-event name check (an event the note drops would be no reminder)")
import re as _re
cl_keep = _re.search(r"^VERSION_EVENTS_KEEP = (\d+)", Path(ROOT, "runtime", "command_listener.py").read_text(encoding="utf-8"), _re.M)
check(cl_keep and int(cl_keep.group(1)) == it.VERSION_EVENTS_KEEP, "VERSION_EVENTS_KEEP = command_listener's (two writers, one file)")
for i in range(it.VERSION_EVENTS_KEEP + 5):
    it._record_version_event("pad", 1, None, False)
check(len(events()) == it.VERSION_EVENTS_KEEP, "the events file keeps the newest VERSION_EVENTS_KEEP lines")
_before = EV.read_text()
it._record_pin_missed("pin_none", {"rounds": [{"n": None}]})
it._record_pin_missed("pin_none", {"rounds": []})
check(EV.read_text() == _before, "iterate_pin_missed is written only with an int round 0 (n None → no line)")

# Stop while round 0 is already current and untouched: nothing moved, no event, no `restored`
P4b = "pin_stop_noop"
T_P4b = "e8" * 8
ledger(T_P4b, "full", 10, deadline=time.time() + 600)
pin_out(P4b)
pa_backtest(P4b, f"# {P4b} r0\nMCPT = False\n", period=40)
r0b = cur_of(P4b)
it.note_params(P4b, 4)   # a scan: the flow is running, no round minted
out, printed = closed(T_P4b, "user")
check(cur_of(P4b) == r0b and (WS / "strategies" / P4b / "stats.json").exists() and not any(e["name"] == P4b for e in events())
      and printed == [{"tier": "full", "stop": "user", "rounds": 0, "pinned": 1, "scanned": 1}],
      "pinned Stop with round 0 still current and the file unchanged: stats.json stays, no event, no restored", printed)

# fault: finish raises → round 0 restored anyway; restore failing as well → pin_missed
P5 = "pin_fault"
T_P5 = "e9" * 8
r0, r1, r2, _ = three_rounds(P5, T_P5)
_real_finish = it.finish
it.finish = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    out, printed = closed(T_P5, "done")
finally:
    it.finish = _real_finish
last = pst(P5)["last"]
check(cur_of(P5) == r0 and code_of(P5).startswith(f"# {P5} r0") and last["stop"] == "fault" and last["pin_missed"] is False
      and printed[0].get("restored") == r0, "pinned + fault: finish failed, round 0 restored anyway (stop=fault)", (last, printed))
P5b = "pin_fault2"
T_P5b = "ea" * 8
r0, r1, r2, _ = three_rounds(P5b, T_P5b)
_real_restore = strategy.restore
it.finish = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
strategy.restore = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("restore boom"))
try:
    out, printed = closed(T_P5b, "done")
finally:
    it.finish, strategy.restore = _real_finish, _real_restore
last = pst(P5b)["last"]
ev = events()[-1]
check(ev.get("kind") == "iterate_pin_missed" and ev["name"] == P5b and ev["n"] == r0 and ev["prev"] == r2,
      "fault + restore failing writes an iterate_pin_missed event (round 0's number, current as prev)", ev)
_missed_note = _at.version_restore_note(ev["at"] - 1e-6)
if "iterate_pin_missed" in getattr(_at, "VERSION_EVENT_KINDS", ()):   # runtime 1.1.198+: told in its own line
    check(_missed_note and f"「{P5b}」放回用戶給的規則 v{r0}" in _missed_note and "版本選單把" not in _missed_note,
          "this tree's runtime tells the iterate_pin_missed kind in its own line (not the version-menu restore)", _missed_note)
else:
    check(_missed_note is None,
          "the current runtime skips the iterate_pin_missed kind (says nothing rather than something wrong)")
check(cur_of(P5b) == r2 and last["stop"] == "fault" and last["pin_missed"] is True and "restored" not in printed[0],
      "pinned + fault + restore failing: recorded as pin_missed, nothing claimed restored", (last, printed))
P5c = "pin_stop_fail"
T_P5c = "eb" * 8
r0, r1, r2, _ = three_rounds(P5c, T_P5c)
strategy.restore = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("restore boom"))
try:
    out, printed = closed(T_P5c, "user")
finally:
    strategy.restore = _real_restore
last = pst(P5c)["last"]
check(last["stop"] == "user" and last["pin_missed"] is True and "restored" not in printed[0]
      and events()[-1].get("kind") == "iterate_pin_missed" and events()[-1]["name"] == P5c,
      "pinned + Stop + restore failing: still stop=user, pin_missed recorded, iterate_pin_missed event", (last, printed))

P5d = "pin_stop_notinplace"
T_P5d = "f4" * 8
r0, r1, r2, _ = three_rounds(P5d, T_P5d)
strategy.restore = lambda name, v: {"path": "", "version": v, "inplace": False, "backed_up": False, "stuck": []}
t5d = time.time()
try:
    out, printed = closed(T_P5d, "user")
finally:
    strategy.restore = _real_restore
last = pst(P5d)["last"]
new5d = [e for e in events() if e["at"] >= t5d]
check(last["pin_missed"] is True and "restored" not in printed[0] and [e.get("kind") for e in new5d] == ["iterate_pin_missed"],
      "restore that did not land in place (current unmoved): pin_missed, only the pin_missed event, nothing claimed restored", (last, printed))

# a dead session found by another turn: the file is left alone, pin_missed recorded
P6 = "pin_stale"
r0, r1, r2, _ = three_rounds(P6, "ec" * 8)
st = pst(P6)
st["open"]["started"] = time.time() - it.STALE_S - 5
(WS / "strategies" / P6 / "iterate.json").write_text(json.dumps(st))
ledger("ed" * 8, "full", 10, deadline=time.time() + 600)
pa_backtest(P6, f"# {P6} new turn's code\nMCPT = False\n", period=50)
last = pst(P6)["last"]
ev6 = events()[-1]
check(ev6.get("kind") == "iterate_pin_missed" and ev6["name"] == P6 and ev6["n"] == r0,
      "dead pinned session off round 0: iterate_pin_missed event", ev6)
check(code_of(P6).startswith(f"# {P6} new turn's code") and last["turn"] == "ec" * 8 and last["pin_missed"] is True
      and last["stop"] == "fault" and pst(P6)["open"]["turn"] == "ed" * 8 and pst(P6)["open"]["pinned"] is False,
      "pinned session found dead by another turn: the file untouched (it holds the new turn's code), pin_missed", last)

P6b = "pin_stale_r0"
ledger("f2" * 8, "full", 10, deadline=time.time() + 600)
pin_out(P6b)
pa_backtest(P6b, f"# {P6b} r0\nMCPT = False\n", period=40)
st = pst(P6b)
st["open"]["started"] = time.time() - it.STALE_S - 5
(WS / "strategies" / P6b / "iterate.json").write_text(json.dumps(st))
ledger("f3" * 8, "full", 10, deadline=time.time() + 600)
pa_backtest(P6b, f"# {P6b} next turn\nMCPT = False\n", period=50)
check(pst(P6b)["last"]["pinned"] is True and pst(P6b)["last"]["pin_missed"] is False
      and not any(e.get("name") == P6b for e in events()),
      "dead pinned session whose current was still round 0: not a missed pin", pst(P6b)["last"])

# an existing strategy: round 0 is the version the session starts from (v4 here), not v1
P7 = "pin_existing"
os.environ.pop("BLAVE_TURN_ID", None)
for i, per in enumerate((30, 32, 34)):
    pa_backtest(P7, f"# {P7} old {i}\nMCPT = False\n", period=per)
r0, r1, r2, _ = three_rounds(P7, "ee" * 8)
set_best(P7, r2)
o = finish_out(P7)
check(r0 == 4 and cur_of(P7) == 4 and "kept v4 (the version written from the user's request) as current" in o,
      "existing strategy: round 0 is v4 and the line says v4", (r0, o))

# pin on an open session: fine while round 0 is current, refused once a round moved current
P8 = "pin_late"
ledger("ef" * 8, "full", 10, deadline=time.time() + 600)
pa_backtest(P8, f"# {P8} r0\nMCPT = False\n", period=40)
r, o = pin_out(P8)
check(r is True and pst(P8)["open"]["pinned"] is True, "pin after round 0 while it is still current: pinned", o)
P9 = "pin_too_late"
ledger("f1" * 8, "full", 10, deadline=time.time() + 600)
pa_backtest(P9, f"# {P9} r0\nMCPT = False\n", period=40)
pa_backtest(P9, f"# {P9} r1\nMCPT = False\n", period=44)
r, o = pin_out(P9)
check(r is False and "can no longer be pinned" in o and pst(P9)["open"].get("pinned") is False,
      "pin after a round already changed the code: refused", o)
finish_out(P9)
r, o = pin_out(P9)
check(r is False and "already finished this turn" in o, "pin after this turn's finish: refused", o)

# restore landed but the event write failed: still restored, not a missed pin (audit P3-1)
P10 = "pin_evfail"
T_P10 = "f5" * 8
r0, r1, r2, _ = three_rounds(P10, T_P10)
_real_append = it._append_event
it._append_event = lambda *a, **k: (_ for _ in ()).throw(OSError("disk"))
try:
    out, printed = closed(T_P10, "user")
finally:
    it._append_event = _real_append
last = pst(P10)["last"]
check(cur_of(P10) == r0 and last["stop"] == "user" and last["pin_missed"] is False and printed[0].get("restored") == r0,
      "Stop: round 0 restored but the event write failed → still restored, not pin_missed", (last, printed))

# finish put round 0 back but its rerun failed: the fault path still reports it for a rerun (audit P3-2)
P11 = "pin_rerunfail"
T_P11 = "f6" * 8
r0, r1, r2, _ = three_rounds(P11, T_P11)
set_best(P11, r2)
it._quiet_rerun = lambda name, chart=False: (_ for _ in ()).throw(RuntimeError("rerun failed"))
try:
    out, printed = closed(T_P11, "done")
finally:
    it._quiet_rerun = lambda name, chart=False: reruns.append(name)
last = pst(P11)["last"]
check(cur_of(P11) == r0 and last["stop"] == "fault" and last["pin_missed"] is False and printed[0].get("restored") == r0
      and not (WS / "strategies" / P11 / "stats.json").exists(),
      "finish reverted to round 0, rerun failed: stop=fault, restored = round 0 so the runtime reruns it", (last, printed))

# pinned finish whose revert did not land in place (audit P3-3)
P12 = "pin_finish_notinplace"
r0, r1, r2, _ = three_rounds(P12, "f7" * 8)
set_best(P12, r2)
_real_revert = it.revert_to
it.revert_to = lambda name, n, chart=True: {"path": "", "version": n, "inplace": False, "backed_up": False, "stuck": []}
try:
    o = finish_out(P12)
finally:
    it.revert_to = _real_revert
last = pst(P12)["last"]
check(last["pin_missed"] is True and "could not be put back" in o and "kept v" not in o
      and events()[-1].get("kind") == "iterate_pin_missed" and events()[-1]["name"] == P12,
      "pinned finish, revert not in place: no 'kept' claim, pin_missed and its event", (last, o))

# the stop rule printed with this run's numbers (2-C)
g = it._gap({"Sharpe Ratio": 0.67, "Benchmark Sharpe Ratio": 0.66, "MCPT p-value": 0.13})
check(g == "good enough needs MCPT p < 0.05 and Sharpe above buy-and-hold (now p=0.13, Sharpe 0.67 vs 0.66)", "2-C Type A", g)
g = it._gap({"Sharpe Ratio": 0.8, "Total Return [%]": 30.0, "benchmark_bh": {"sharpe_ratio": 0.5, "ret_pct": 50.0}})
check(g == "good enough needs Sharpe and return above the benchmark's (now Sharpe 0.80 vs 0.50, return 30.0% vs 50.0%)", "2-C Type C", g)
g = it._gap({"Sharpe Ratio": 0.8, "benchmark_strategy_sharpe_pct": 72.0, "benchmark_strategy_ret_pct": 85.4})
check(g == "good enough needs ≥ 80% of random portfolios on Sharpe and on return (now 72%, 85%)", "2-C mixed Type C", g)
check(it._left({"max_rounds": 1}, 1) == "0 round(s) left", "basic (no deadline): rounds only, no minutes")
g = it._gap({"Sharpe Ratio": 0.8, "Total Return [%]": 30.0, "benchmark_bh": None})
check("benchmark" in g and "unavailable" in g and "MCPT" not in g, "2-C Type C with benchmark_bh null: the benchmark is the reason, not MCPT", g)

# ── honest about the scan (spec agent-iterate-honesty-2026-12-23 §4-1, §5) ──
HINT, NONE_RAN = "no parameter scan yet this turn", "No parameter scan ran this turn."
S1 = "scan_none"
r0, r1, r2, out0 = three_rounds(S1, "f1" * 8, do_pin=False)
_, o = pa_backtest(S1, f"# {S1} r3\nMCPT = False\n", period=38)
check("skip_scan='slow'" in o and HINT not in out0 and HINT in o and "parameter scan is next" not in o, "full, no scan: rounds after round 0 carry the reminder", (out0, o))
o = finish_out(S1)
check(WHOSE not in o, "finish, not pinned: nothing about whose numbers they are", o)
check(NONE_RAN in o and pst(S1)["last"]["scanned"] == 0 and "so far: 4 (a p-value is not adjusted for picking among them). Out-of-sample" in o,
      "finish says no scan ran, and that a p-value is not adjusted for the 4 sets tried", o)
S2 = "scan_first"
ledger("f2" * 8, "full", 10, deadline=time.time() + 600)
(WS / "strategies" / S2).mkdir()
it.note_params(S2, 120)   # a scan before the first backtest: no session is open yet
pa_backtest(S2, f"# {S2} r0\nMCPT = False\n", period=40)
_, o = pa_backtest(S2, f"# {S2} r1\nMCPT = False\n", period=46)
check(not pst(S2)["open"].get("scanned") and HINT not in o, "a scan before the session opened counts: no reminder", o)
b = io.StringIO()
with contextlib.redirect_stdout(b):
    out = it.close_turn("f2" * 8, "done")
o = b.getvalue()
check(NONE_RAN not in o and "122 (a p-value is not adjusted for picking among them). Out-of-sample" in o and out[0]["scanned"] == 1
      and json.loads(o.strip().splitlines()[-1]) == out, "…nor in finish, telemetry scanned 1, the JSON is still the last line; the p-value note", (o, out))
S3 = "scan_nextturn"
three_rounds(S3, "f3" * 8, do_pin=False)
it.note_params(S3, 9)
finish_out(S3)
ledger("f4" * 8, "full", 10, deadline=time.time() + 600)
pa_backtest(S3, f"# {S3} r5\nMCPT = False\n", period=52)
check(HINT in pa_backtest(S3, f"# {S3} r6\nMCPT = False\n", period=54)[1] and NONE_RAN in finish_out(S3), "last turn's scan does not count for this turn")
S4 = "scan_basic"
ledger("f6" * 8, "basic", 1)
pa_backtest(S4, f"# {S4} r3\nMCPT = False\n", period=52)
check(HINT not in pa_backtest(S4, f"# {S4} r4\nMCPT = False\n", period=54)[1], "basic: no reminder")
finish_out(S4)
S5 = "scan_last_round"
ledger("f7" * 8, "full", 1, deadline=time.time() + 600)
pa_backtest(S5, f"# {S5} r0\nMCPT = False\n", period=40)
check(HINT not in pa_backtest(S5, f"# {S5} r1\nMCPT = False\n", period=46)[1], "no round left: no reminder")
finish_out(S5)
b = io.StringIO()
with contextlib.redirect_stdout(b):
    it.finish(S5)
check(NONE_RAN not in b.getvalue(), "finish without a session says nothing about scanning", b.getvalue())


# ── a flow is not closed without its parameter scan, good enough or not ──
def held(name, **kw):
    """finish()'s refusal, or None when it closed the session."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            it.finish(name, **kw)
        return None
    except SystemExit as e:
        return str(e)


def is_open(name):
    return bool(pst(name)["open"])


G1 = "scan_owed"
ledger("c1" * 8, "full", 10, deadline=time.time() + 600)
_real_good, it.good_enough = it.good_enough, lambda stats: True
try:
    _, o = pa_backtest(G1, "# g\nFAST = 20\nMCPT = False\ny = FAST > 3\n", period=40)
finally:
    it.good_enough = _real_good
check("good enough: yes" in o and "parameter scan is next, good enough or not" in o, "round 0 good enough: the line still sends it to the scan", o)
check(all(f"'{k}'" in o for k in it.SCAN_SKIP) and "finish(name, skip_scan=" in o, "…and gives the call for a strategy that cannot be scanned", o)
reruns.clear()
msg = held(G1)
check(msg and "No parameter scan" in msg and "skip_scan" in msg and is_open(G1) and reruns == [],
      "a new strategy, good at once, never scanned: finish refuses, the session stays open, nothing runs", msg)
check("not a reason" in (held(G1, skip_scan="because") or "") and is_open(G1), "an unlisted reason closes nothing")
it.note_params(G1, 50)
check(held(G1) is None and not is_open(G1), "after the scan finish closes")

ledger("c2" * 8, "full", 10, deadline=time.time() + 600)
_, o = pa_backtest(G1, "# g, other values\nFAST = 30\nSTART = '2020-01-01'\nMCPT = False\ny = FAST > 3\n", period=44)
check("skip_scan" not in o, "only values changed: the line does not ask for a reason", o)
check(is_open(G1) and held(G1) is None and not is_open(G1), "only a parameter value and the start date changed: finish closes, no scan asked for")
ledger("c3" * 8, "basic", 1)
pa_backtest(G1, "# g\nFAST = 30\nMCPT = False\ny = FAST >= 3\n", period=46)
check(held(G1) is not None and is_open(G1), "a logic change on the basic tier: held too")
check(held(G1, skip_scan="nothing_tunable") is None and not is_open(G1), "…a listed reason closes it")
ledger("c4" * 8, "full", 10, deadline=time.time() + 600)
pa_backtest(G1, "FAST = 30\nMCPT = False\ny = FAST < 3\n", period=48)
st = pst(G1)
st["open"]["deadline"] = time.time() - 1
(WS / "strategies" / G1 / "iterate.json").write_text(json.dumps(st))
check(held(G1) is None and not is_open(G1), "past the time limit: not held")
ledger("c5" * 8, "full", 10, deadline=time.time() + 600)
pa_backtest(G1, "FAST = 30\nMCPT = False\ny = FAST != 3\n", period=50)
_real_plan, it.plan = it.plan, lambda name: {"checks_only": "live"}
try:
    check(held(G1) is None and not is_open(G1), "a checks-only strategy: not held")
finally:
    it.plan = _real_plan
ledger("c6" * 8, "full", 10, deadline=time.time() + 600)
for i in range(2):
    pa_backtest(G1, f"FAST = 30\nMCPT = False\ny = FAST * {i} > 3\n", period=52 + 2 * i)
with contextlib.redirect_stdout(io.StringIO()):
    out = it.close_turn("c6" * 8, "done")
check(not is_open(G1) and out[0]["stop"] == "done" and out[0]["scanned"] == 0, "the turn ended without a scan: the runtime's close still closes it", out)

VO = lambda a, b: it._values_only(a, b.encode())
check(VO("A = 1\nN = [1, 2.5]\nLOGIC = 'x'\nf(A)\n", "# note\nA = -2\nN = [3, 4]\nLOGIC = 'y'\nf(A)\n"), "values and their wording: a values-only change")
check(VO("START = '2024-01-01'\nEND = None\nFEE = 0.001\nrun()\n", "START = '2020-01-01'\nEND = '2023-12-31'\nFEE = 0.05 / 100\nrun()\n"),
      "the backtest dates and a fee written as arithmetic: values too (lib.md › Adopt)")
check(not VO("INTERVAL = '1h'\n", "INTERVAL = '4h'\n") and not VO("N = 2 * 3\n", "N = 2 * M\n")
      and not VO("START = '2024-01-01'\n", "START = first_day()\n"), "an interval, arithmetic on a name, a computed date: not values-only")
check(not VO("A = 1\nf(A)\n", "A = 1\ng(A)\n") and not VO("USE = True\nf(USE)\n", "USE = False\nf(USE)\n")
      and not VO("SYMBOL = 'A'\n", "SYMBOL = 'B'\n") and not VO(None, "A = 1\n") and not VO("A = 1\n", "A = (\n"),
      "code, a switch, a symbol, no earlier version, a file that does not parse: not values-only")


# ── finish and the name (same spec §3): r0 多空, r1 只做多 ──
def shown(name):
    return strategy.literal_name(code_of(name))


def named(name, tid, best, user=None, do_pin=False):
    """r0 and r1 under different names → (current, name) after finish. `best`: 0 / 1."""
    ledger(tid, "full", 10, deadline=time.time() + 600)
    if do_pin:
        pin_out(name)
    ns = []
    for i, (disp, period) in enumerate((("多空", 40), ("只做多", 46))):
        pa_backtest(name, f'# {name} r{i}\nDISPLAY_NAME = "{disp}"\nMCPT = False\n', period=period)
        ns.append(cur_of(name))
    if user:
        os.environ.pop("BLAVE_TURN_ID")   # the sidebar, not the turn
        for k, fd in list(runner._held_backtest_locks.items()):
            os.close(fd)
            del runner._held_backtest_locks[k]
        strategy.rename(name, user)
        os.environ["BLAVE_TURN_ID"] = tid
    set_best(name, ns[best])
    at_rerun = []
    it._quiet_rerun = lambda nm, chart=False: at_rerun.append(shown(nm))
    finish_out(name)
    it._quiet_rerun = lambda nm, chart=False: reruns.append(nm)
    return cur_of(name) == ns[0 if do_pin else best], shown(name), at_rerun, len(strategy.load_index(name)["items"])


check(named("nm_back", "a1" * 8, 0) == (True, "多空", ["多空"], 2), "finish puts r0 back: r0's own name, already there when the rerun starts, no new version")
check(named("nm_pin", "a2" * 8, 1, do_pin=True) == (True, "多空", ["多空"], 2), "…a pinned session too")
check(named("nm_keep", "a3" * 8, 1) == (True, "只做多", ["只做多"], 2), "finish keeps r1: r1's name")
check(named("nm_user", "a4" * 8, 0, user="我的") == (True, "我的", ["我的"], 2), "the user renamed it meanwhile: their name stays on the version put back")

# ── fault: a finished run had a bug, the corrected one stays however the turn ends ──
def cli(*argv):
    b = io.StringIO()
    with contextlib.redirect_stdout(b):
        try:
            it._main(list(argv))
        except SystemExit as e:
            return str(e), b.getvalue()
    return None, b.getvalue()


def tc_printed(name, code, scale=1.0):
    """tc_backtest, returning after_backtest's own Iteration line."""
    got, real = [], it.after_backtest

    def spy(*a, **k):
        b = io.StringIO()
        with contextlib.redirect_stdout(b):
            real(*a, **k)
        got.append(b.getvalue())
    it.after_backtest = spy
    try:
        tc_backtest(name, code, scale)
    finally:
        it.after_backtest = real
    return "".join(got)


def file_of(name):
    return (WS / "strategies" / name / "strategy.py").read_text()


set_bench(5000.0)
for tag, tid, mark in (("ft_no", "d1" * 8, False), ("ft_yes", "d2" * 8, True)):
    ledger(tid, "full", 10, deadline=time.time() + 600)
    tc_backtest(tag, "# r0 cost missing\n")
    wrong = cur_of(tag)
    said = tc_printed(tag, "# r1 cost added\n", scale=0.5)   # the correction lowers the result
    check(f"; only if this run fixed a bug in the one before: python3 -m lib.iterate fault {tag}" in said and "this run only fixed" not in said,
          "the second run's line names fault as a condition, not as what happened", said)
    fixed, reruns[:] = cur_of(tag), []
    if mark:
        err, o = cli("fault", tag)
        op = pst(tag)["open"]
        check(err is None and [r["n"] for r in op["rounds"]] == [fixed] and op["best"] == fixed and op["max_rounds"] == 9
              and pst(tag)["faulty"] == [wrong], "fault: the corrected version is round 0, the wrong run still counts toward the limit", (err, o, op))
    out, _ = closed(tid, "done")
    if mark:
        check(cur_of(tag) == fixed and file_of(tag).startswith("# r1") and reruns == [] and out == [],
              "cost missing → corrected → no finish → the turn ends: the corrected version is current", (cur_of(tag), out))
        check("marked as wrong" in (cli("revert", tag, str(wrong))[0] or "") and cur_of(tag) == fixed, "a version marked wrong is never put back")
    else:
        check(cur_of(tag) == wrong, "without the mark the turn's end puts the first run back (why the mark is needed)", cur_of(tag))

ledger("d3" * 8, "full", 10, deadline=time.time() + 600)
tc_backtest("ft_mid", "# r0\n")
m0 = cur_of("ft_mid")
check("corrected" in (cli("fault", "ft_mid")[0] or "") and len(pst("ft_mid")["open"]["rounds"]) == 1, "nothing corrected yet: refused, nothing changed")
tc_backtest("ft_mid", "# r1 wrong\n", scale=0.9)
m1 = cur_of("ft_mid")
set_best("ft_mid", m1)
tc_backtest("ft_mid", "# r2 corrected\n", scale=0.5)
m2 = cur_of("ft_mid")
err, o = cli("fault", "ft_mid", str(m1))
op = pst("ft_mid")["open"]
check(err is None and [r["n"] for r in op["rounds"]] == [m0, m2] and op["best"] == m0 and op["rounds"][-1]["floor"] is False,
      "fault with a version: the runs before it stay and the corrected one is compared with them again", (err, o, op))
finish_out("ft_mid")
check(cur_of("ft_mid") == m0, "…finish then puts the best of what is left back", cur_of("ft_mid"))

# ── base: going on from the version the user has; a worse change never replaces it, whatever ends the turn ──
def going_on(name, tid_first, tid, tier="full", rounds=10):
    """A first version in one turn, then `base` and one worse change in the next. Returns (first, changed)."""
    ledger(tid_first, "full", 10, deadline=time.time() + 600)
    tc_backtest(name, "# first\n")
    closed(tid_first, "done")
    ledger(tid, tier, rounds, deadline=time.time() + 600 if tier == "full" else None)
    err, o = cli("base", name)
    op = pst(name)["open"]
    check(err is None and op["based"] is True and op["best"] == cur_of(name) and len(op["rounds"]) == 1 and op["max_rounds"] == rounds
          and op["exposure0"] == 1.0, f"{name}: base opens the session with the version they have", (err, o, op))
    first = cur_of(name)
    tc_backtest(name, "# worse\n", scale=0.5)
    return first, cur_of(name)


for how, a_, b_ in (("finish", "d4", "d5"), ("user", "d6", "d7"), ("time", "d8", "d9"), ("credit", "da", "db")):
    name_ = f"bs_{how}"
    first, worse = going_on(name_, a_ * 8, b_ * 8)
    reruns.clear()
    if how == "finish":
        o = finish_out(name_)
        check(f"No change beat v{first}" in o, "finish says that no change beat it", o)
    else:
        out, _ = closed(b_ * 8, how)
        check(out[0]["stop"] == how and (how != "user" or reruns == [] and out[0].get("restored") == first), f"closed with {how}; Stop reruns nothing", (out, reruns))
    check(worse != first and cur_of(name_) == first and file_of(name_).startswith("# first") and pst(name_)["open"] is None,
          f"going on, then {how}: the worse change does not replace the first version", (first, worse, cur_of(name_)))
ev_ = [e for e in events() if e["name"] == "bs_user"][-1]
check(ev_["kind"] == "iterate_pin_restore" and ev_["based"] is True, "the Stop's event says it is not the user's rules", ev_)

first, worse = going_on("bs_basic", "dc" * 8, "dd" * 8, tier="basic", rounds=1)
finish_out("bs_basic")
check(cur_of("bs_basic") == first, "basic tier too")
first, better = going_on("bs_better", "de" * 8, "df" * 8)
set_best("bs_better", better)
closed("df" * 8, "user")
check(cur_of("bs_better") == better, "a change that beat it stays on Stop")
ledger("ca" * 8, "full", 10, deadline=time.time() + 600)
cli("base", "bs_better")
(WS / "strategies" / "bs_better" / "strategy.py").write_text("# edited, never run\n", encoding="utf-8")
closed("ca" * 8, "user")
check(cur_of("bs_better") == better and file_of("bs_better").startswith("# worse"), "Stop during the first change: the edit nobody backtested is put aside")
ledger("cb" * 8, "full", 10, deadline=time.time() + 600)
tc_backtest("bs_better", "# changed first\n", scale=0.7)
check("too late" in (cli("base", "bs_better")[0] or ""), "base after a change of this turn: refused")

# ── fault without a number, base on a version once marked wrong, a based restore that fails, plan's go_on ──
ledger("cc" * 8, "full", 10, deadline=time.time() + 600)
for k_, scale_ in enumerate((1.0, 0.9, 0.5)):
    tc_backtest("ft_many", f"# r{k_}\n", scale=scale_)
ns_ = [r["n"] for r in pst("ft_many")["open"]["rounds"]]
before_ = pst("ft_many")
msg = cli("fault", "ft_many")[0] or ""
check(f"v{ns_[0]}, v{ns_[1]}" in msg and "fault ft_many <n>" in msg and pst("ft_many") == before_, "two runs before it, no number: refused, listed, nothing changed", msg)
check(cli("fault", "ft_many", str(ns_[0]))[0] is None and pst("ft_many")["faulty"] == ns_[:2] and [r["n"] for r in pst("ft_many")["open"]["rounds"]] == [ns_[2]],
      "…with the number both are marked", pst("ft_many"))
closed("cc" * 8, "done")

os.environ.pop("BLAVE_TURN_ID", None)
strategy.restore("ft_many", ns_[0])   # the version menu
tc_backtest("ft_many", "# r0\n")      # its background rerun
ledger("cd" * 8, "full", 10, deadline=time.time() + 600)
p_ = it.plan("ft_many")
check(p_.get("go_on") == f"v{ns_[0]} is from an earlier turn. Only if the user just asked to keep improving it (「繼續改」, 「幫我優化」): "
      "python3 -m lib.iterate base ft_many before the scan or any change. Values, a change or an Adopt they asked for: no base.",
      "plan: a version from an earlier turn → base, as a condition, never as what the user said", p_)
err, o = cli("base", "ft_many")
check(err is None and pst("ft_many")["faulty"] == [ns_[1]] and "go_on" not in it.plan("ft_many"), "base on it takes the mark off that version only; plan stops saying so", (err, pst("ft_many")))
tc_backtest("ft_many", "# worse\n", scale=0.4)
finish_out("ft_many")
check(cur_of("ft_many") == ns_[0], "…so finish can put it back", cur_of("ft_many"))
check("go_on" not in it.plan("ft_many"), "plan after this turn's finish: no go_on")

first, worse = going_on("bs_stuck", "ce" * 8, "cf" * 8)
n_missed = sum(e.get("kind") == "iterate_pin_missed" for e in events())
_real_restore, strategy.restore = strategy.restore, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("restore failed"))
try:
    closed("cf" * 8, "time")
finally:
    strategy.restore = _real_restore
last = pst("bs_stuck")["last"]
check(pst("bs_stuck")["open"] is None and last["stop"] == "fault" and last["pin_missed"] is False and cur_of("bs_stuck") == worse
      and sum(e.get("kind") == "iterate_pin_missed" for e in events()) == n_missed,
      "a based session that cannot be put back is not reported as the user's rules", last)

print()
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
