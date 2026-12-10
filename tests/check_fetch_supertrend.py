"""lib/data.py › fetch_supertrend — the Supertrend direction Blave serves. No network.

  1. Every request goes to supertrend/get_alpha with symbol / variant and nothing else but the
     dates; a span longer than a year is one request; the frame carries `trend` only.
  2. The forming bar's row is dropped even outside closed_bars_only() — rows are closed bars only;
     a row cached while its bar was forming is replaced by the next read.
  3. The other alpha fetchers still return only `alpha` (the extra column is opt-in).
  4. A strategy calling it classifies as needing Blave data; the month-seam grace, the feed
     timing table, the price / non-price split and the unknown-fetcher hint know it; the cache
     directory carries the series version and the variant.
  5. align_feed: each bar gets its own row; live, the newest bar without its row raises.
Run: cd blave-agent && .venv/bin/python tests/check_fetch_supertrend.py
"""
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import pandas as pd
from lib import data as D
from lib import quality_check as qc

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


TODAY = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
calls = []
FORMING = {"trend": None}   # what the api answers for today's still-forming row


class Resp:
    def __init__(self, data):
        self._data = data

    def json(self):
        return {"data": self._data}


def fake_get(url, **kw):
    p = kw["params"]
    calls.append((url, p))
    s, e = (datetime.strptime(p[k], "%Y-%m-%d") for k in ("start_date", "end_date"))
    days = [s + timedelta(days=i) for i in range((e - s).days + 1) if s + timedelta(days=i) <= TODAY]
    ts = [(d - datetime(1970, 1, 1)).total_seconds() for d in days]
    if "supertrend" not in url:
        return Resp({"timestamp": ts, "alpha": [0.5] * len(ts), "trend": [9] * len(ts)})
    trend = [1 if int(t // 86400) % 2 else -1 for t in ts]
    if FORMING["trend"] is not None and days and days[-1] == TODAY:
        trend[-1] = FORMING["trend"]
    return Resp({"timestamp": ts, "trend": trend})


D._retry_get = fake_get
D._CACHE_DIR = Path(tempfile.mkdtemp(prefix="st_check_"))
start = (TODAY - timedelta(days=500)).strftime("%Y-%m-%d")

st = D.fetch_supertrend("SOL/USDT", start, None, {"api-key": "k"}, variant="t1")
urls = {u for u, _ in calls}
check(urls == {f"{D.BASE}/supertrend/get_alpha"}, f"endpoint: {urls}")
check(calls and all(set(p) == {"symbol", "variant", "start_date", "end_date"}
                    and (p["symbol"], p["variant"]) == ("SOLUSDT", "t1") for _, p in calls),
      f"each request carries symbol, variant and the dates only: {calls[:1]} × {len(calls)}")
spans = [(datetime.strptime(p["end_date"], "%Y-%m-%d") - datetime.strptime(p["start_date"], "%Y-%m-%d")).days for _, p in calls]
check(max(spans) > 365, f"a span longer than a year is one request, not year chunks: {spans}")
check(list(st.columns) == ["trend"] and set(st["trend"]) == {1, -1}, f"columns: {list(st.columns)}")
check(st.index.is_unique and st.index.is_monotonic_increasing and len(st) == 500,
      f"one row per day, overlap merged: {len(st)}")
last = st.index[-1].tz_localize(None) if st.index.tz is not None else st.index[-1]
check(last == TODAY - timedelta(days=1), f"today's forming bar is not a row (last row {last})")
calls.clear()
D.fetch_supertrend("SOLUSDT", start, None, {"api-key": "k"})
check(calls and calls[-1][1]["variant"] == "std", f"default variant is std: {calls[-1][1] if calls else None}")

# a row first read while its bar was forming is replaced by the next read's value
PARAMS = {"symbol": "SOLUSDT", "variant": "t1"}
seen = []
for value in (5, -5):
    FORMING["trend"] = value
    raw = D._fetch_alpha("supertrend/get_alpha", PARAMS, {"api-key": "k"}, start, None, cols=("trend",),
                         chunk_days=None, cache_name=D._SUPERTREND_CACHE)
    seen.append(int(raw["trend"].iloc[-1]))
check(seen == [5, -5], f"the cached forming row does not outlive the next read: {seen}")
FORMING["trend"] = None
one = D.fetch_supertrend("NEWUSDT", TODAY.strftime("%Y-%m-%d"), None, {"api-key": "k"})
check(one.empty and list(one.columns) == ["trend"], f"a single (forming) row is no closed bar: {len(one)} rows")

calls.clear()
tx = D.fetch_supertrend("TXF", start, None, {"api-key": "k"}, "t2")
check(calls and all((p["symbol"], p["variant"]) == ("TXF", "t2") for _, p in calls) and len(tx) == 500
      and (D._CACHE_DIR / f"{D._SUPERTREND_CACHE}_TXF_t2").is_dir(),
      f"TXF + t2: symbol sent as is, its own cache dir: {calls[:1]}")

calls.clear()
hc = D.fetch_holder_concentration("BTCUSDT", "1d", start, None, {"api-key": "k"})
check(list(hc.columns) == ["alpha"], f"other alpha fetchers keep only alpha: {list(hc.columns)}")

code = ("from lib.data import fetch_kline, fetch_supertrend\n"
        "def fetch_data(h):\n    return fetch_supertrend('SOLUSDT', '2020-01-01', None, h, 't1')\n")
check(qc.blave_data_need(code) is True, "a strategy calling fetch_supertrend needs Blave data")
dirs = sorted(p.name for p in D._CACHE_DIR.iterdir() if "SOLUSDT" in p.name)
check(dirs == [f"{D._SUPERTREND_CACHE}_SOLUSDT_std", f"{D._SUPERTREND_CACHE}_SOLUSDT_t1"]
      and D._SUPERTREND_CACHE[len("supertrend"):].isdigit(), f"cache dirs carry the series version and the variant: {dirs}")
check(D._settle_delay(D._SUPERTREND_CACHE) == D._CRYPTO_GRACE, "month seam: re-asked inside the crypto grace")
check(D.FEED_TIMING["supertrend"]["available"] == "after_period" and D.FEED_TIMING["supertrend"]["fresh"] == "raise",
      "align_feed knows the source: a row is usable from its bucket's close, a missing newest row raises live")
check("fetch_supertrend" in D._ALPHA_FETCHERS and "fetch_supertrend" in D._NON_PRICE_FETCHERS,
      "listed in the unknown-fetcher hint and as a non-price fetcher")

bars = pd.DataFrame({"Close": 1.0}, index=pd.date_range(end=TODAY - timedelta(days=1), periods=30, freq="D", tz="UTC"))
out = D.align_feed(bars, st, "supertrend", "1d", bar_tz="UTC", columns=["trend"])
check(out.index.equals(bars.index) and (out["trend"].to_numpy() == st["trend"].iloc[-30:].to_numpy()).all(),
      "align_feed: each bar gets its own row (no shift)")
D._live_feeds += 1
try:
    try:
        D.align_feed(bars, st.iloc[:-1], "supertrend", "1d", bar_tz="UTC", columns=["trend"])
        raised = False
    except D.FeedNotPublished:
        raised = True
    D._feed_refused = None
finally:
    D._live_feeds -= 1
check(raised, "live: the newest bar without its row raises FeedNotPublished instead of reusing the previous direction")

print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
