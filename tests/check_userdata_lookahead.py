"""The user's manual data inside a backtest (spec agent-data-sources-2026-12-03 §6, acceptance A2, A4, A6 and
the §8.4 / §9.5 report lines). Drives the real lib/runner.run() in backtest mode in a temp workspace; no
network — fetch_kline is synthetic, the user data lives in the temp workspace's userdata/.

  A2  (all through run(), never "skipped")
      passes:  crypto daily bars (naive, really UTC) + assumed rows (known the next day 00:00 Taipei)
               attached with align_userdata — the replay must not pick the Taipei reading and invent a leak
      refused: hourly UTC bars entering at the day's open on a number known only at 10:00 that day
      refused: the strategy re-indexes the frame by `date` and reindexes it onto the bars
  A4  a missing Blave feed row still raises FeedNotPublished live — with user data aligned in the same tick,
      and when the strategy swallows it; user data alone never raises
  A6  user data as the trading Close → the nomatch line; only user data and no lib fetch → the No lib data line
  §9.5 / §8.4  a backtest that used assumed / forced rows prints the fixed line with the name and span; one that
      used none prints neither
  the run flag: lib.userdata refuses to write from inside a strategy run

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_userdata_lookahead.py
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

import lib.data as D
import lib.runner as runner
import lib.userdata as U

runner.dotenv_values = lambda *a, **k: {}

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


WS = Path(tempfile.mkdtemp(prefix="ud-lookahead-", dir=os.environ.get("SCRATCHPAD") or None))
os.chdir(WS)
runner._REPO_ROOT = WS
U.ROOT = WS
U.ENABLED = True   # the look-ahead rules are the switch-on behaviour (the switch itself: check_userdata.py)
os.environ["BLAVE_MODE"] = "backtest"
os.environ["BLAVE_AGENT_LOCAL"] = "1"
for k in ("BLAVE_SCHEDULED_RUN", "BLAVE_SCHEDULED_JOB", "BLAVE_STRATEGY_RUN", "BLAVE_TURN_ID"):
    os.environ.pop(k, None)

rng = np.random.default_rng(11)
NDAY = 400
DIDX = pd.date_range("2025-01-01", periods=NDAY, freq="1D")              # naive, really UTC (fetch_kline)
HIDX = pd.date_range("2025-01-01", periods=NDAY * 24, freq="1h")


def ohlc(idx):
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx))))
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1.0}, index=idx)


DBARS, HBARS = ohlc(DIDX), ohlc(HIDX)
# TXF night session as intraday fetch_twfutures_ohlcv gives it: naive UTC, 15:00–05:00 Taipei = 07:00–20:00 UTC labels
NIDX = pd.DatetimeIndex([d + pd.Timedelta(hours=h) for d in pd.bdate_range("2025-01-02", periods=NDAY - 40) for h in range(7, 21)])
NBARS = ohlc(NIDX)


# defined into lib.data as if lib/data.py defined it, so it counts as lib data (runner._official_fetcher)
vars(D)["_UD_BARS"] = {"1d": DBARS, "1h": HBARS, "60m": NBARS}
exec(compile("def fetch_kline(symbol, interval, start, end, headers, max_retries=6):\n"
             "    return _UD_BARS[interval].copy()\n", D.__file__, "exec"), vars(D))


def write_rows(data_id, rows):
    p = WS / "userdata" / data_id / "rows.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def make(name, field, known_of, assumed, forced=False, base=0.0):
    """One row per day: known_of(day) → ISO known_at."""
    data_id = U.create(name, "daily", [f"{field}:{name}"])["id"]
    vals = base + rng.normal(0, 1, NDAY)
    write_rows(data_id, [{"date": d.strftime("%Y-%m-%d"), "values": {field: float(v)}, "known_at": known_of(d),
                          "seq": i + 1, "src": "file:ud_test0001", "assumed": assumed, "forced": forced, "turn": None}
                         for i, (d, v) in enumerate(zip(DIDX, vals))])
    return data_id


NEXT_DAY = lambda d: (d + pd.Timedelta(days=1)).strftime("%Y-%m-%dT00:00:00+08:00")
SAME_DAY_22 = lambda d: d.strftime("%Y-%m-%dT22:00:00+08:00")                # 14:00 UTC the same day
NEXT_DAY_10 = lambda d: (d + pd.Timedelta(days=1)).strftime("%Y-%m-%dT10:00:00+08:00")   # typed the next morning
ASSUMED = make("每日分數", "score", NEXT_DAY, True)
INTRADAY = make("盤中分數", "score", SAME_DAY_22, False)
MORNING = make("隔天早上填", "score", NEXT_DAY_10, False)
FORCED = make("照補分數", "close", NEXT_DAY, False, forced=True, base=100.0)


def backtest(name, interval, fetch, compute):
    config = {"STRATEGY_NAME": name, "SYMBOL": "SYN", "INTERVAL": interval, "START": "2025-01-01",
              "FEE": 0.0005, "MCPT": False}
    out, refused = io.StringIO(), None
    with contextlib.redirect_stdout(out):
        try:
            runner.run(config, fetch, compute, send_telegram_fn=None)
        except SystemExit as e:
            refused = str(e)
    # the closing Timing line says `mcpt skipped` on every run here (MCPT = False); "skipped" below is the check's word
    return refused, "".join(x for x in out.getvalue().splitlines(True) if not x.startswith("  Timing: "))


def kline(interval):
    def fetch(hdrs):
        from lib.data import fetch_kline
        return fetch_kline("SYN", interval, "2025-01-01", None, hdrs)
    return fetch


# ── A2 passes: crypto daily bars + assumed rows, aligned properly ─────────────
def fetch_daily_ud(hdrs):
    from lib.data import fetch_kline, fetch_userdata, align_userdata
    df = fetch_kline("SYN", "1d", "2025-01-01", None, hdrs)
    df["s"] = align_userdata(df, fetch_userdata(ASSUMED), "1d", bar_tz="UTC")["score"]
    return df


refused, out = backtest("ud_daily_ok", "1d", fetch_daily_ud, lambda df: (df["s"] > 0).astype(float))
check(refused is None and "Look-ahead check: passed" in out and "skipped" not in out,
      "A2: crypto daily (naive UTC) + assumed rows via align_userdata → passed, not skipped"
      + (f" — got {refused!r}" if refused else ""))
check("User data assumed: 每日分數 rows 2025/01/01–" in out, "§9.5: the assumed line names the data set and the span it used")
check("User data forced" not in out, "§8.4: no forced line when no forced row was used")


# ── A2 passes: TXF night-session bars (naive UTC across Taipei midnight) + assumed rows ──
def fetch_night_ud(hdrs):
    from lib.data import fetch_kline, fetch_userdata, align_userdata
    df = fetch_kline("SYN", "60m", "2025-01-01", None, hdrs)
    df["s"] = align_userdata(df, fetch_userdata(ASSUMED), "60m", bar_tz="UTC")["score"]
    return df


refused, out = backtest("ud_night_ok", "60m", fetch_night_ud, lambda df: (df["s"] > 0).astype(float))
check(refused is None and "Look-ahead check: passed" in out and "skipped" not in out,
      "A2: TXF night-session bars (naive UTC, across Taipei midnight) + assumed rows via align_userdata → passed"
      + (f" — got {refused!r}" if refused else ""))
jan2 = D.fetch_userdata(ASSUMED).set_index("date")["score"].loc["2025-01-02"]
check(D.align_userdata(NBARS.loc["2025-01-02 14:00":"2025-01-02 15:00"], D.fetch_userdata(ASSUMED), "60m", bar_tz="UTC")["score"]
      .tolist() == [D.fetch_userdata(ASSUMED).set_index("date")["score"].loc["2025-01-01"], jan2],
      "night: the 23:00 Taipei bar (closes 00:00 Taipei) carries that day's assumed row, the 22:00 bar the day before's")


# ── A2 refused: same-day number at the day's open on hourly UTC bars ──────────
def fetch_open_leak(hdrs):
    from lib.data import fetch_kline, fetch_userdata
    df = fetch_kline("SYN", "1h", "2025-01-01", None, hdrs)
    f = fetch_userdata(INTRADAY)
    by_day = f.set_index("date")["score"]
    df["s"] = by_day.reindex(df.index.floor("D"), method="ffill").to_numpy()
    return df


refused, out = backtest("ud_open_leak", "1h", fetch_open_leak, lambda df: (df["s"] > 0).astype(float))
check(bool(refused) and "偷看未來" in refused and "skipped" not in out,
      "A2: hourly UTC bars entering at the open on a value known at 22:00 Taipei that day → ❌ 偷看未來")


# ── A2 refused: re-index by date, reindex onto the bars ───────────────────────
def fetch_reindex(hdrs):
    from lib.data import fetch_kline, fetch_userdata
    df = fetch_kline("SYN", "1d", "2025-01-01", None, hdrs)
    f = fetch_userdata(MORNING).set_index("date")
    df["s"] = f["score"].reindex(df.index)
    return df


refused, out = backtest("ud_reindex", "1d", fetch_reindex, lambda df: (df["s"].shift(0) > 0).astype(float))
check(bool(refused) and "偷看未來" in refused,
      "A2: values typed the next morning, re-indexed by date onto daily UTC bars → ❌ 偷看未來")


def fetch_morning_ok(hdrs):
    from lib.data import fetch_kline, fetch_userdata, align_userdata
    df = fetch_kline("SYN", "1d", "2025-01-01", None, hdrs)
    df["s"] = align_userdata(df, fetch_userdata(MORNING), "1d", bar_tz="UTC")["score"]
    return df


refused, out = backtest("ud_morning_ok", "1d", fetch_morning_ok, lambda df: (df["s"] > 0).astype(float))
check(refused is None and "Look-ahead check: passed" in out, "A2: the same data through align_userdata → passed")


# ── A6: user data as the trading Close / only user data ───────────────────────
def fetch_ud_close(hdrs):
    from lib.data import fetch_kline, fetch_userdata, align_userdata
    df = fetch_kline("SYN", "1d", "2025-01-01", None, hdrs)
    al = align_userdata(df, fetch_userdata(FORCED), "1d", bar_tz="UTC")
    df["Close"] = al["close"].ffill().bfill()
    df["Open"] = df["Close"]
    return df


refused, out = backtest("ud_as_close", "1d", fetch_ud_close, lambda df: (df["Close"] > 100).astype(float))
check("No lib data" not in out, "A6: the kline fetch still counts as lib data")
check(runner.NOMATCH_LINE in out, "A6: user data used as Close (field named close) → the nomatch line")
check("User data forced: 照補分數 rows 2025/01/01–" in out, "§8.4: forced rows used → the forced line with name and span")


def fetch_only_ud(hdrs):
    from lib.data import fetch_userdata, align_userdata
    f = fetch_userdata(ASSUMED)
    df = DBARS.copy()
    df["s"] = align_userdata(df, f, "1d", bar_tz="UTC")["score"]
    return df


refused, out = backtest("ud_only", "1d", fetch_only_ud, lambda df: (df["s"] > 0).astype(float))
check(runner.NO_LIB_DATA_LINE in out, "A6: only user data, no lib fetch → the No lib data line")


# ── B12 / B15 (spec data-sources-scripts §19): the same rules on a collection script's rows (src script) ──
def make_script(name, field, known_of, base=0.0):
    data_id = U._create(name, "daily", [f"{field}:{name}"], kind="script")["id"]
    vals = base + rng.normal(0, 1, NDAY)
    write_rows(data_id, [{"date": d.strftime("%Y-%m-%d"), "values": {field: float(v)}, "known_at": known_of(d),
                          "seq": i + 1, "src": "script", "assumed": False, "forced": False, "turn": None, "sid": None}
                         for i, (d, v) in enumerate(zip(DIDX, vals))])
    return data_id


SC_EVENING = make_script("腳本收盤後", "score", SAME_DAY_22)
SC_CLOSE = make_script("腳本當收盤價", "close", NEXT_DAY, base=100.0)


def fetch_sc_ok(hdrs):
    from lib.data import fetch_kline, fetch_userdata, align_userdata
    df = fetch_kline("SYN", "1d", "2025-01-01", None, hdrs)
    df["s"] = align_userdata(df, fetch_userdata(SC_EVENING), "1d", bar_tz="UTC")["score"]
    return df


refused, out = backtest("sc_daily_ok", "1d", fetch_sc_ok, lambda df: (df["s"] > 0).astype(float))
check(refused is None and "Look-ahead check: passed" in out and "skipped" not in out,
      "B12: script rows (collected 22:00 Taipei) on crypto daily bars via align_userdata → passed"
      + (f" — got {refused!r}" if refused else ""))


def fetch_sc_leak(hdrs):
    from lib.data import fetch_kline, fetch_userdata
    df = fetch_kline("SYN", "1h", "2025-01-01", None, hdrs)
    by_day = fetch_userdata(SC_EVENING).set_index("date")["score"]
    df["s"] = by_day.reindex(df.index.floor("D"), method="ffill").to_numpy()
    return df


refused, out = backtest("sc_open_leak", "1h", fetch_sc_leak, lambda df: (df["s"] > 0).astype(float))
check(bool(refused) and "偷看未來" in refused,
      "B12: script rows collected that evening, entered at the day's open on hourly bars → ❌ 偷看未來")


def fetch_sc_close(hdrs):
    from lib.data import fetch_kline, fetch_userdata, align_userdata
    df = fetch_kline("SYN", "1d", "2025-01-01", None, hdrs)
    df["Close"] = align_userdata(df, fetch_userdata(SC_CLOSE), "1d", bar_tz="UTC")["close"].ffill().bfill()
    df["Open"] = df["Close"]
    return df


refused, out = backtest("sc_as_close", "1d", fetch_sc_close, lambda df: (df["Close"] > 100).astype(float))
check(runner.NOMATCH_LINE in out, "B15: a collection script's rows used as Close → the nomatch line")


# ── the strategy-run flag ─────────────────────────────────────────────────────
seen = {}


def fetch_writes(hdrs):
    try:
        U.add_rows(ASSUMED, [{"date": "2025-01-01", "values": {"score": 1}}], "chat")
        seen["wrote"] = True
    except U.UserDataError as e:
        seen["code"] = e.code
    return kline("1d")(hdrs)


backtest("ud_writes", "1d", fetch_writes, lambda df: (df["Close"] > 0).astype(float))
check(seen.get("code") == "STRATEGY_RUN" and os.environ.get("BLAVE_STRATEGY_RUN") is None,
      "A5: a write from inside run() → STRATEGY_RUN; the flag is gone after run() returns")


# ── A4: Blave feed refusals untouched ─────────────────────────────────────────
DAYS = pd.bdate_range("2026-09-14", "2026-09-23")
INST = pd.DataFrame({"foreign_net": np.arange(len(DAYS), dtype=float)}, index=DAYS)
DAILY = pd.DataFrame({"Close": 1.0}, index=DAYS)
late = INST.iloc[:-1]
stale = U.create("沒填的", "daily", ["v:v"])["id"]
write_rows(stale, [{"date": "2026-09-14", "values": {"v": 1.0}, "known_at": "2026-09-14T09:00:00+08:00", "seq": 1,
                    "src": "form", "assumed": False, "forced": False, "turn": None}])
with D.live_feeds():
    got = D.align_userdata(DAILY, D.fetch_userdata(stale), "1d", bar_tz="Asia/Taipei")
check(got["v"].iloc[-1] == 1.0, "A4: live, user data 9 days unfilled → no raise, keeps the last value")
for label, swallow in (("mixed", False), ("mixed, swallowed", True)):
    try:
        with D.live_feeds():
            D.align_userdata(DAILY, D.fetch_userdata(stale), "1d", bar_tz="Asia/Taipei")
            try:
                D.align_feed(DAILY, late, "twstock_institutional", "1d", bar_tz="Asia/Taipei")
            except D.FeedNotPublished:
                if not swallow:
                    raise
        check(False, f"A4 ({label}): the missing Blave row must raise FeedNotPublished")
    except D.FeedNotPublished as e:
        check(e.source == "twstock_institutional", f"A4 ({label}): the missing Blave row still raises FeedNotPublished")

os.chdir(ROOT)
import shutil
shutil.rmtree(WS, ignore_errors=True)
print(f"\n{'all ok' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
