"""lib/data.py › fetch_hyperliquid_kline against candleSnapshot replies synthesised in the live
reply's shape (measured 2026-12-12), no network.

  - lib intervals map to Hyperliquid's; 6h / 3d / 1w refused before any request
  - SYMBOL → coin through `meta`: BTCUSDT → BTC, 1000PEPEUSDT → kPEPE; an unlisted name (and
    NEIROUSDT, where only the 1000× kNEIRO exists) or a delisted coin raises without asking for
    candles (an unknown coin is HTTP 500, which _retry_get would retry for a minute)
  - a reply starts at the bar holding startTime and can hold fewer bars than asked: paging goes
    on from the newest bar, rows outside [start, end) are cut, no duplicate
  - only the latest 5,000 bars exist: an older start is a shorter series, logged once; a window
    wholly before them is an empty frame, logged too
  - every page waits on the limiter for its weight (20 + 1 per 60 bars); the limiter itself, shared by
    every process on the machine: tests/check_hl_rate_shared.py
  - fetch_hyperliquid_kline goes through the monthly cache under the dashless SYMBOL
  - nothing is asked past now: bringing the cached month up to date is one request, whether the forming bar is there yet
    or not (the cache asks to tomorrow)
  - a live tick fetches twice (wait_for_bar's check, then the strategy's process): the second is served from the cache
    when it holds the bar now forming, and never otherwise — a bar cached while it was forming is not a closed bar

Run: cd blave-agent && .venv/bin/python tests/check_hyperliquid_kline.py
"""
import logging
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")

import pandas as pd

import lib.data as D

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


H = 3600_000
ms = lambda s: int(pd.Timestamp(s, tz="UTC").timestamp() * 1000)
WINDOW_START = ms("2026-08-20")   # oldest bar Hyperliquid still serves
NOW = ms("2026-10-15")
PAGE = [5000]                     # bars per reply (docs say 500, measured 5000)


class Resp:
    status_code = 200
    text = ""

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body

    def raise_for_status(self):
        pass


calls = []
META = {"universe": [{"name": "BTC", "szDecimals": 5}, {"name": "kPEPE", "szDecimals": 0},
                     {"name": "kNEIRO", "szDecimals": 0}, {"name": "MATIC", "isDelisted": True}]}


def fake_post(url, json=None, **k):
    if url != "https://api.hyperliquid.xyz/info":
        raise AssertionError(f"unexpected request {url}")
    calls.append(json)
    if json["type"] == "meta":
        return Resp(META)
    assert json["type"] == "candleSnapshot", json
    req = json["req"]
    step = {"1m": H // 60, "1h": H, "1d": 24 * H}[req["interval"]]
    t = max(req["startTime"] // step * step, WINDOW_START)   # the bar holding startTime
    page = []
    while t <= min(req["endTime"], NOW) and len(page) < PAGE[0]:
        page.append({"t": t, "T": t + step - 1, "s": req["coin"], "i": req["interval"], "o": "100.0",
                     "c": "101.0" if t + step <= NOW else "100.5", "h": "102.0", "l": "99.0", "v": "5.5", "n": 7})
        t += step
    return Resp(page)


def fake_get(url, *a, **k):
    raise AssertionError(f"unexpected GET {url}")


D.requests.post = fake_post
D.requests.get = fake_get
D.time.sleep = lambda s: None
D._CACHE_DIR = Path(tempfile.mkdtemp())


class Count:
    n = 0

    def acquire(self, weight):
        Count.n += weight


D._HL_LIMITER = Count()

# ── intervals ──
check(D._HL_INTERVALS["1min"] == "1m" and D._HL_INTERVALS["1h"] == "1h" and D._HL_INTERVALS["1d"] == "1d",
      "lib intervals → Hyperliquid's")
for iv in ("6h", "3d", "1w"):
    calls.clear()
    try:
        D._fetch_hyperliquid_kline_raw("BTC", iv, "2026-09-01", "2026-09-02")
        check(False, f"{iv} refused")
    except ValueError as e:
        check(iv in str(e) and not calls, f"{iv} refused before any request")

# ── SYMBOL → coin ──
calls.clear()
check(D._hl_coin("BTCUSDT") == "BTC" and D._hl_coin("btc-usdt") == "BTC", "BTCUSDT / btc-usdt → BTC")
check(D._hl_coin("1000PEPEUSDT") == "kPEPE", "1000PEPEUSDT → kPEPE (k = 1000 units)")
check(D._hl_coin("1000NEIROUSDT") == "kNEIRO", "1000NEIROUSDT → kNEIRO")
check([c["type"] for c in calls] == ["meta"], "meta read once per process")
check(Count.n == 20, f"…and it waited for its weight too ({Count.n})")
for bad, word in (("NEIROUSDT", "kNEIRO"), ("PEPEUSDT", "kPEPE"), ("NOPEUSDT", "not listed"),
                  ("MATICUSDT", "delisted"), ("BTC", "dashless"), ("kPEPE", "dashless")):
    calls.clear()
    try:
        D.fetch_hyperliquid_kline(bad, "1h", "2026-09-01", "2026-09-02")
        check(False, f"{bad} refused")
    except ValueError as e:
        check(word in str(e) and not calls, f"{bad} refused without asking for candles ({e})")

# ── paging and cuts ──
calls.clear()
Count.n = 0
df = D._fetch_hyperliquid_kline_raw("BTC", "1h", "2026-09-01", "2026-10-01")
want = pd.date_range("2026-09-01", "2026-09-30 23:00", freq="1h", tz="UTC")
check(df.index.equals(want), f"one reply, cut to [start, end) ({df.index[0]} … {df.index[-1]})")
check(len(calls) == 1 and calls[0]["req"] == {"coin": "BTC", "interval": "1h", "startTime": ms("2026-09-01"),
                                              "endTime": ms("2026-10-01") - 1},
      f"asks for [start, end − 1 ms] in one request ({calls})")
check(list(df.columns) == ["Open", "High", "Low", "Close", "Volume"] and (df.dtypes == float).all()
      and (df["Volume"] == 5.5).all(), "the five float columns; Volume = v (coins)")
check(Count.n == 20 + 721 // 60, f"the request waited for its weight: 20 + 1 per 60 bars ({Count.n})")

calls.clear()
PAGE[0] = 500
df = D._fetch_hyperliquid_kline_raw("BTC", "1h", "2026-09-01", "2026-10-01")
PAGE[0] = 5000
check(df.index.equals(want) and len(calls) == 2
      and calls[1]["req"]["startTime"] == ms("2026-09-01") + 500 * H,
      f"500-bar replies: the next page starts one bar after the newest, stitched without a gap ({len(calls)})")

calls.clear()
mid = D._fetch_hyperliquid_kline_raw("BTC", "1h", "2026-09-01", "2026-09-02")
check(len(mid) == 24, f"end day exclusive in the raw fetch ({len(mid)})")

calls.clear()
old = D._fetch_hyperliquid_kline_raw("BTC", "1h", "2026-01-01", "2026-02-01")
check(old.empty and list(old.columns) == ["Open", "High", "Low", "Close", "Volume"] and len(calls) == 1,
      "a window older than the 5,000 bars: one empty reply, an empty frame")

# ── through the cache ──
seen = []
handler = logging.Handler()
handler.emit = lambda rec: seen.append(rec.getMessage())
logging.getLogger().addHandler(handler)
got = D.fetch_hyperliquid_kline("BTCUSDT", "1d", "2026-01-01", "2026-09-30")
check(got.index[0] == pd.Timestamp("2026-08-20") and got.index[-1] == pd.Timestamp("2026-09-30"),
      f"a start before the window returns the bars that exist ({got.index[0]} … {got.index[-1]})")
check(len(seen) == 1 and "2026-08-20" in seen[0] and "5,000" in seen[0],
      f"…and logs where they start ({seen})")
D.fetch_hyperliquid_kline("BTCUSDT", "1d", "2026-01-01", "2026-09-30")
check(len(seen) == 1, "logged once per process")
check((D._CACHE_DIR / "hyperliquid_kline_1d_BTCUSDT" / "2026-09.parquet").exists(),
      "cached under the dashless SYMBOL")
check(D._settle_delay("hyperliquid_kline_1d_BTCUSDT") == D._CRYPTO_GRACE, "on the crypto month-settle clock")
seen.clear()
none = D.fetch_hyperliquid_kline("BTCUSDT", "1h", "2026-01-01", "2026-03-01")
check(none.empty and len(seen) == 1 and "nowhere" in seen[0],
      f"a window wholly before the 5,000 bars: an empty frame and the log says so ({seen})")
seen.clear()
D.fetch_hyperliquid_kline("1000PEPEUSDT", "1h", "2026-09-01", "2026-09-03")
check(not seen and (D._CACHE_DIR / "hyperliquid_kline_1h_1000PEPEUSDT").exists(),
      "a start inside the window logs nothing")


# ── a live tick, on a clock of its own ──
class Datetime(D.datetime):
    @classmethod
    def now(cls, tz=None):
        return real_datetime.fromtimestamp(NOW / 1000, tz)

    @classmethod
    def utcnow(cls):
        return real_datetime.utcfromtimestamp(NOW / 1000)


class Timestamp(pd.Timestamp):
    @classmethod
    def now(cls, tz=None):
        return pd.Timestamp(NOW, unit="ms", tz="UTC")


import types  # noqa: E402

real_datetime = D.datetime
D.datetime = Datetime
D.pd = types.SimpleNamespace(**{**vars(pd), "Timestamp": Timestamp})


def fetch(interval, live=True, start="2026-12-10"):
    """One process's fetch → (its frame, requests for candles, weight)."""
    D._hl_universe.clear()
    calls.clear()
    Count.n = 0
    with D.closed_bars_only() if live else open(os.devnull):
        got = D.fetch_hyperliquid_kline("BTCUSDT", interval, start, None)
    return got, sum(c["type"] == "candleSnapshot" for c in calls), Count.n


def last(df):
    return f"{df.index[-1]:%d %H:%M}", df["Close"].iloc[-1]


WINDOW_START = ms("2026-12-10")
D._CACHE_DIR = Path(tempfile.mkdtemp())
for iv, before, at, want, most in (("1h", "2026-12-23 09:00:04", "2026-12-23 10:00:04", "23 09:00", 40),
                                   ("1min", "2026-12-23 23:57:04", "2026-12-23 23:58:04", "23 23:57", 64)):
    NOW = ms(before)
    fetch(iv)
    NOW = ms(at)
    first, n1, w1 = fetch(iv)
    second, n2, w2 = fetch(iv)
    print(f"     measured: a {iv} strategy's tick at {at}: {w1} + {w2} = {w1 + w2} weight, {n1 + n2} request(s) for candles")
    check((n1, n2) == (1, 0) and w1 + w2 <= most and last(first) == last(second) == (want, 101.0) and second.equals(first),
          f"{iv}: one request for the whole tick, at most {most} weight; both processes see the bar just closed ({n1, n2, w1, w2, last(first), last(second)})")
NOW = ms("2026-12-23 10:59:58")
fetch("1h")
NOW = ms("2026-12-23 11:00:02")
got, n, _ = fetch("1h")
check(n == 1 and last(got) == ("23 10:00", 101.0), f"cached two seconds before the hour, read after it: asked again, the closed bar's final price ({n, last(got)})")
NOW = ms("2026-12-23 11:20:00")
got, n, _ = fetch("1h", live=False)
check(n == 1 and last(got) == ("23 11:00", 100.5), f"a caller that keeps the forming bar asks for it ({n, last(got)})")
sane = D._sanity_check_ohlc


def hour_turns(df, *a):   # between reading the cache and dropping the forming bar
    global NOW
    NOW = ms("2026-12-23 12:00:00")
    return sane(df, *a)


D._sanity_check_ohlc = hour_turns
got, n, _ = fetch("1h")
D._sanity_check_ohlc = sane
check(n == 0 and last(got) == ("23 10:00", 101.0), f"the hour turns while the cached bars are read: the forming one is still dropped ({n, last(got)})")
serve, D.requests.post = D.requests.post, lambda url, json=None, **k: Resp([r for r in serve(url, json=json)._body if r["T"] < NOW]
                                                                         if json["type"] != "meta" else META)
NOW = ms("2026-12-23 12:00:01")
got, n, _ = fetch("1h")
again, m, _ = fetch("1h")
check((n, m) == (1, 1) and last(got) == last(again) == ("23 11:00", 101.0), f"nobody has traded in the new hour yet: one request each, not two ({n, m, last(got)})")
NOW = ms("2027-01-01 00:00:03")
D.requests.post = serve
got, n, _ = fetch("1h")
again, m, _ = fetch("1h")
check(m <= 1 and last(got) == last(again) == ("31 23:00", 101.0) and again.equals(got), f"the first tick of a month ({n, m, last(got), last(again)})")

sys.exit(1 if fails else 0)
