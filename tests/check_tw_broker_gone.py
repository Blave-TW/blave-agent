"""Minimal check: Taiwan broker-branch (分點) data is discontinued from 2027-01-02 — until then
lib/data.py serves it as before, from 00:00 Taipei time it refuses it, and a strategy that used it
stops computing instead of trading on something else. No network: requests.get is a trap.

  - the day: 2027-01-02 00:00 in Taipei, whatever the machine's time zone, read on every call (a
    process that runs over that midnight stops there); before it every way in answers as before
  - from it, the five fetchers raise FeedDiscontinued at once: no request, and the per-day files in
    cache/ are not read
  - join_tw_flow's two broker kinds and align_feed's broker sources (a table the user saved) raise it too
  - live: swallowed by the strategy's own try/except it still surfaces when the live scope exits,
    ahead of a FeedNotPublished recorded in the same scope
  - runner: swallowed in fetch_data, in compute_signals or at import, the run is refused and
    state.json keeps the last target (never 0, never the opposite side); a backtest is refused too
  - wait_for_bar: a failed attempt (alert, back off, the target ages), not "the row is late"

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_tw_broker_gone.py
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")

import dotenv
dotenv.dotenv_values = lambda *a, **k: {}   # never read the workspace .env

import numpy as np
import pandas as pd

import lib.data as D
import lib.runner as runner

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


Gone = getattr(D, "FeedDiscontinued", None)
check(Gone is not None, "lib.data has FeedDiscontinued")
if Gone is None:   # keep going: every check below must then fail, not stop the file
    class Gone(Exception):
        pass
check(not issubclass(Gone, D.FeedNotPublished), "it is not a FeedNotPublished: nothing waits for the row to land")

WS = Path(tempfile.mkdtemp(prefix="broker-gone-", dir=os.environ.get("SCRATCHPAD") or None))
os.chdir(WS)
D._CACHE_DIR = WS / "cache"
runner._REPO_ROOT = WS
asked = []


def trap(url, *a, **k):
    asked.append(url)
    raise AssertionError(f"request sent: {url}")


D.requests.get = trap
D.time.sleep = lambda s: None

# what an older lib left on the machine: complete per-day files for the whole span
DAYS = pd.bdate_range("2025-01-01", "2025-12-31")
for folder, key in (("twstock_broker_stock_2317", "stock"), ("twstock_broker_trader_9217", "trader")):
    (D._CACHE_DIR / folder).mkdir(parents=True)
    for day in DAYS:
        pd.DataFrame({"date": [str(day.date())], "stock_id": ["2317"], "broker_id": ["9217"], "broker_name": ["x"],
                      "price": [1.0], "buy": [500], "sell": [100]}).to_parquet(
            D._CACHE_DIR / folder / f"{day.date()}.parquet", index=False)
SPAN = ("2025-01-01", "2025-12-31", {})


TPE = timezone(timedelta(hours=8))
LONG_AGO, FAR_OFF = datetime(2020, 1, 1, tzinfo=TPE), datetime(2099, 1, 1, tzinfo=TPE)
REAL_FROM = getattr(D, "_BROKER_GONE_FROM", None)
check(REAL_FROM == datetime(2027, 1, 2, tzinfo=TPE), f"it stops at 2027-01-02 00:00 Taipei time ({REAL_FROM})")


def reset():
    D._feed_gone = None
    D._feed_refused = None


def raised(fn):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fn()
    except Exception as e:
        return e
    return None


# ── the fetchers ─────────────────────────────────────────────────────────────────
CALLS = {
    "fetch_twstock_broker_net": ("2317", "9217") + SPAN,
    "fetch_twstock_all_broker_net": ("2317",) + SPAN,
    "fetch_twstock_branch_daily_net": ("2317",) + SPAN,
    "fetch_twstock_trader_flows": ("9217",) + SPAN,
    "fetch_twstock_broker_search": ("松山", {}),
}
JOINS = ("broker_total", "broker_branch")
SOURCES = ("twstock_all_broker_net", "twstock_branch_daily_net", "twstock_trader_flows", "twstock_broker_net",
           "twstock_broker", "twstock_broker_sparse")
rng = np.random.default_rng(5)
close = 100 + rng.normal(0, 1, len(DAYS)).cumsum()
STOCK = pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1.0}, index=DAYS)
SAVED = pd.DataFrame({"net": rng.normal(0, 1e3, len(DAYS))}, index=DAYS)
WEEK = ("2025-12-22", "2025-12-26")   # a few files: every way in is asked many times below
WAYS = {**{n: (lambda n=n, a=a: getattr(D, n)(*(a[:-3] + WEEK + ({},) if a[-3:] == SPAN else a)))
           for n, a in CALLS.items()},
        **{f"join_tw_flow {k}": (lambda k=k: D.join_tw_flow(STOCK, k, "1d", *WEEK, {}, id="2317"))
           for k in JOINS},
        **{f"align_feed {x}": (lambda x=x: D.align_feed(STOCK, SAVED, x, "1d", bar_tz="Asia/Taipei")) for x in SOURCES},
        **{f"feed_available_at {x}": (lambda x=x: D.feed_available_at(SAVED, x)) for x in SOURCES}}
real_get, D._retry_get = D._retry_get, lambda url, **k: types.SimpleNamespace(
    json=lambda: {"data": [{"broker_id": "9217", "broker_name": "凱基-松山", "asked": k["params"]["name"]}]})

# ── the day ──────────────────────────────────────────────────────────────────────


class Clock(datetime):
    at = None   # seconds since the epoch

    @classmethod
    def now(cls, tz=None):
        return cls.fromtimestamp(cls.at, tz)


MIDNIGHT = datetime(2027, 1, 2, tzinfo=TPE).timestamp()
real_datetime, had_tz = D.datetime, os.environ.get("TZ")
for zone in ("Asia/Taipei", "UTC", "America/Los_Angeles"):
    os.environ["TZ"] = zone
    time.tzset()
    D.datetime = Clock
    try:
        got = {}
        for label, at in (("the day before", MIDNIGHT - 86400), ("a second before", MIDNIGHT - 1),
                          ("00:00", MIDNIGHT), ("a day later", MIDNIGHT + 86400)):   # one process, its clock moving on
            Clock.at = at
            reset()
            got[label] = {type(raised(fn)).__name__ for fn in WAYS.values()}
            held = raised(lambda: runner._refuse_discontinued(D))
            check(got[label] == {"NoneType"} and held is None if at < MIDNIGHT else
                  got[label] == {"FeedDiscontinued"} and isinstance(held, Gone),
                  f"machine in {zone}, {label}: {'every way in answers' if at < MIDNIGHT else 'every way in and the runner refuse'} "
                  f"({got[label]}, {type(held).__name__})")
    finally:
        D.datetime = real_datetime
        os.environ.pop("TZ") if had_tz is None else os.environ.__setitem__("TZ", had_tz)
        time.tzset()

# ── before it: the answers of the lib before the date was set ────────────────────
D._BROKER_GONE_FROM = FAR_OFF
reset()
one = D.fetch_twstock_broker_net("2317", "9217", *SPAN)
check(list(one.columns) == ["net"] and one.index.equals(DAYS.rename("date")) and set(one["net"]) == {400.0}, "before: one branch, day by day")
total = D.fetch_twstock_all_broker_net("2317", *SPAN)
check(total.name == "net" and total.index.equals(DAYS.rename("date")) and set(total) == {400.0}, "before: every branch summed")
check(list(D.fetch_twstock_branch_daily_net("2317", *SPAN).columns) == ["9217"], "before: one column per branch")
flows = D.fetch_twstock_trader_flows("9217", *SPAN)
check(flows.index.names == ["date", "stock_id"] and len(flows) == len(DAYS) and set(flows["net"]) == {400.0}, "before: one branch over every stock")
check(D.fetch_twstock_broker_search(" 松山 ", {})[0] == {"broker_id": "9217", "broker_name": "凱基-松山", "asked": "松山"}
      and isinstance(raised(lambda: D.fetch_twstock_broker_search("  ", {})), ValueError), "before: the branch search, an empty name refused")
joined = [D.join_tw_flow(STOCK, k, "1d", "2025-01-01", "2025-12-31", {}, id="2317") for k in JOINS]
check(set(joined[0]["broker_net"]) == {400.0} and set(joined[1]["br_9217"]) == {400.0}, "before: join_tw_flow's two kinds")
check(all(D.align_feed(STOCK, SAVED, x, "1d", bar_tz="Asia/Taipei")["net"].equals(SAVED["net"]) for x in SOURCES), "before: align_feed's sources")
check(all(D.feed_available_at(SAVED, x).equals(D._feed_times(SAVED, x)[1]) and len(D.feed_available_at(SAVED, x)) == len(SAVED) for x in SOURCES),
      "before: feed_available_at's sources")
check(D._feed_gone is None and D._feed_refused is None and not asked, "before: nothing is noted, no request for days already kept")

# ── from it (every check below) ──────────────────────────────────────────────────
D._BROKER_GONE_FROM = LONG_AGO
D._retry_get = real_get
reset()
opened = []
real_read, D._read_parquet = D._read_parquet, lambda p, *a, **k: opened.append(p) or real_read(p, *a, **k)
for name, args in CALLS.items():
    e = raised(lambda: getattr(D, name)(*args))
    check(isinstance(e, Gone) and "分點資料 2027-01-02 起停止提供，請改用別的資料" in str(e) and name in str(e),
          f"{name}: raises FeedDiscontinued with the files on disk (got {type(e).__name__})")
e = raised(lambda: D.fetch_twstock_all_broker_net("2317", "2025-01-01", None, headers={}, max_workers=4))
check(isinstance(e, Gone), f"an older call form (max_workers=) gets the same error (got {type(e).__name__})")
check(not asked, f"no request is sent ({asked[:1]})")
check(not opened, f"no per-day file is read ({opened[:1]})")
D._read_parquet = real_read

# ── join_tw_flow / align_feed ────────────────────────────────────────────────────
for kind in JOINS:
    e = raised(lambda: D.join_tw_flow(STOCK, kind, "1d", "2025-01-01", None, {}, id="2317"))
    check(isinstance(e, Gone), f"join_tw_flow({kind!r}) raises it (got {type(e).__name__})")
for source in SOURCES:
    e = raised(lambda: D.feed_available_at(SAVED, source))
    check(isinstance(e, Gone), f"feed_available_at(…, {source!r}) on a saved table raises it (got {type(e).__name__})")
others = sorted(set(D.FEED_TIMING) - set(SOURCES))
D._feed_gone = None
no = [x for x in others if isinstance(raised(lambda: D.feed_available_at(SAVED, x)), Gone)]
check(len(others) > 20 and not no and D._feed_gone is None and D.feed_available_at(SAVED, "twstock_institutional").tz is not None,
      f"every other source of feed_available_at is as before ({len(others)} asked, refused: {no})")
for source in SOURCES:
    e = raised(lambda: D.align_feed(STOCK, SAVED, source, "1d", bar_tz="Asia/Taipei"))
    check(isinstance(e, Gone), f"align_feed(…, {source!r}) on a saved table raises it (got {type(e).__name__})")

# ── the live scope ───────────────────────────────────────────────────────────────


def swallow(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except Exception:
        return None


def swallowed_scope(late_first=False):
    with D.live_feeds():
        if late_first:
            swallow(D.align_feed, STOCK, SAVED.iloc[:-1], "twstock_institutional", "1d", bar_tz="Asia/Taipei")
        swallow(D.fetch_twstock_all_broker_net, "2317", *SPAN)


reset()
e = raised(swallowed_scope)
check(isinstance(e, Gone), f"live: a swallowed refusal is raised again when the scope exits (got {type(e).__name__})")
reset()
e = raised(lambda: swallowed_scope(late_first=True))
check(isinstance(e, Gone), f"live: it wins over a late row refused in the same scope (got {type(e).__name__})")

# ── the runner ───────────────────────────────────────────────────────────────────


def sig(df):
    flow = df["flow"] if "flow" in df else pd.Series(0.0, index=df.index)
    return (flow.fillna(0) > 0).astype(float)


def fetch_plain(hdrs):
    return STOCK.copy()


def fetch_swallows(hdrs):   # the feed is gone → the column is 0 → the position would go to 0
    df = STOCK.copy()
    got = swallow(D.fetch_twstock_all_broker_net, "2317", "2025-01-01", None, hdrs)
    df["flow"] = 0.0 if got is None else got.reindex(df.index)
    return df


def compute_swallows(df):
    swallow(D.join_tw_flow, df, "broker_total", "1d", "2025-01-01", None, {}, id="2317")
    return sig(df)


def run(name, fetch, compute, env, at_import=False):
    reset()
    if at_import:   # a module-level call: before run(), outside every scope
        swallow(D.fetch_twstock_broker_search, "松山", {})
    state = WS / "strategies" / name / "state.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"position": 0.5}))
    os.environ["BLAVE_MODE"] = env
    err = None
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            runner.run({"STRATEGY_NAME": name, "SYMBOL": "2317", "INTERVAL": "1d", "START": "2025-01-01",
                        "FEE": 0.005, "MCPT": False}, fetch, compute)
    except (Exception, SystemExit) as e:
        err = e
    finally:
        os.environ.pop("BLAVE_MODE", None)
    return err, json.loads(state.read_text()).get("position"), state.parent


err, pos, _ = run("plain", fetch_plain, sig, "live")
check(err is None and pos == 0.0, f"control: a strategy without it still runs and writes its target ({err!r}, {pos})")
for name, fetch, compute, at_import, where in (
        ("in_fetch", fetch_swallows, sig, False, "fetch_data"),
        ("in_compute", fetch_plain, compute_swallows, False, "compute_signals"),
        ("at_import", fetch_plain, sig, True, "the module body")):
    err, pos, _ = run(name, fetch, compute, "live", at_import)
    check(isinstance(err, Gone) and pos == 0.5,
          f"live, swallowed in {where}: refused, the last target stays ({type(err).__name__}, position {pos})")
    err, _, folder = run(name + "_bt", fetch, compute, "backtest", at_import)
    check(isinstance(err, Gone) and not (folder / "stats.json").exists(),
          f"backtest, swallowed in {where}: refused, no stats.json ({type(err).__name__})")

def fetch_uses(hdrs):
    df = STOCK.copy()
    df["flow"] = D.fetch_twstock_all_broker_net("2317", "2025-01-01", "2025-12-31", hdrs).reindex(df.index)
    return df


D._BROKER_GONE_FROM = FAR_OFF
err, pos, _ = run("before", fetch_uses, sig, "live")
check(err is None and pos == 1.0, f"before the day: a strategy on it computes and writes its target ({err!r}, {pos})")
D._BROKER_GONE_FROM = LONG_AGO
err, pos, _ = run("before", fetch_uses, sig, "live")
check(isinstance(err, Gone) and pos == 0.5, f"…and from the day the same one is refused, its last target stays ({type(err).__name__}, {pos})")

# ── wait_for_bar ─────────────────────────────────────────────────────────────────
spec = importlib.util.spec_from_file_location("wfb", os.path.join(ROOT, "manager", "wait_for_bar.py"))
wfb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wfb)
wfb.STATE_DIR = str(WS / "state" / "bar_wait")
wfb._platform_env = lambda: {}
seen = {"alert": [], "ran": 0}
wfb._alert_failure = lambda: types.SimpleNamespace(alert=lambda *a, **k: seen["alert"].append(a))
wfb._run_strategy_protected = lambda name: seen.__setitem__("ran", seen["ran"] + 1) or True
wfb._load_strategy_module = lambda name: types.SimpleNamespace(INTERVAL="1h", SYMBOL="2317", fetch_data=fetch_swallows)
reset()
e = raised(lambda: wfb._check_freshness(wfb._load_strategy_module("x"), DAYS[-1].to_pydatetime()))
check(isinstance(e, Gone) and not wfb._is_feed_wait(e),
      f"wait_for_bar: the probe raises it and it is not a wait for a late row ({type(e).__name__})")
reset()
with contextlib.redirect_stdout(io.StringIO()):
    wfb._tick("gone_wait")
st = json.loads(next(Path(wfb.STATE_DIR).glob("gone_wait*.json")).read_text()) if Path(wfb.STATE_DIR).is_dir() and list(
    Path(wfb.STATE_DIR).glob("gone_wait*.json")) else {}
check(len(seen["alert"]) == 1 and seen["alert"][0][1] == "fetch_error" and "停止提供" in seen["alert"][0][2]
      and seen["ran"] == 0 and st.get("last_attempt_failed_at"),
      f"wait_for_bar: alerted as a failure, not run, last_attempt_failed_at set ({len(seen['alert'])}, {seen['ran']})")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
