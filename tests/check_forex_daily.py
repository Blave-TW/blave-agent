"""Minimal check: lib.data.fetch_forex_price — forex daily bars from Yahoo's chart endpoint, BACKTEST
ONLY, desktop app and cloud machine — and the shared Yahoo plumbing it moved the US bars onto. No
network: the Yahoo session is stubbed and replays answers recorded 2026-11-30 03:00 UTC
(tests/fixtures/forex_daily/, trimmed: EURUSD=X and USDJPY=X from 2026-10-13 with Monday's running
bar as the tail, USDTWD=X 2025-12-15..2026-01-09 with its two empty days).

  - dates: a bar stamped 00:00 London (23:00 UTC under BST) is that London date, never the day before
  - Close is the next bar's Open (Yahoo's own daily close is a 00:00 print); High / Low hold it
  - the running bar (stamp not 00:00 London) never reaches the frame, and cannot overwrite the
    day's own 00:00 bar; a day is final at 01:00 London on the next weekday (Friday → Monday)
  - no Volume column; Yahoo's empty days are dropped and counted (attrs, ⚠️ over 1 %), the count
    survives a cache hit
  - an answer whose meta is not CURRENCY + Europe/London is refused, never cached; 404 → ForexNotFound
  - symbols: EURUSD → EURUSD=X; other spellings refused; fetch_usstock_price points A-shares and
    pairs elsewhere instead of calling them Taiwan ids
  - live: every live tick (desktop and cloud, BLAVE_MODE=live, a us_live_strategy scope, the private
    _forex_daily) refused before any request; a scheduled report fetches
  - paper: EURUSD=X, and a bare EURUSD a forex strategy trades, never priced; a bare six letters no
    forex strategy trades is not judged forex; quote_ccy = the pair's quote currency
  - cost: fee_of / default_fee give the forex rate for EURUSD=X and for a bare EURUSD in a strategy that
    calls the fetcher, with no uncovered-market warning
  - registered: _PRICE_FETCHERS, FEED_TIMING (the runner's replay key), quality_check's three lists,
    error_report.EXPECTED, align_feed's ⚠️ wording on a missing forex day
  - shared fixes, both markets: a snapshot lacking the latest final bar is asked again after
    _YAHOO_RECHECK (B-2; a NYSE holiday is not); an answer that starts later keeps the cached head, rescaled, and takes the newer bars (B-4)
  - US unchanged: the cache file name, the raw fetcher replaced as a module attribute is the one
    called, the meta check never runs on US answers, the 17:00 New York in three places agrees

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_forex_daily.py
"""
import contextlib
import io
import json
import logging
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")
for k in ("BLAVE_MODE", "BLAVE_SCHEDULED_RUN"):
    os.environ.pop(k, None)

import pandas as pd
import requests

import lib.data as D

FIX = Path(ROOT) / "tests" / "fixtures" / "forex_daily"
US_FIX = Path(ROOT) / "tests" / "fixtures" / "usstock_daily"
LDN = "Europe/London"
fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


def capture(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        out = fn(*a, **k)
    return out, buf.getvalue()


def chart(name):
    return json.loads((FIX / f"yahoo_chart_{name}.json").read_text())


class FakeResponse:
    def __init__(self, body, status=200):
        self.status_code, self._body = status, body

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)


class FakeYahoo:
    def __init__(self, bodies=None):
        self.calls, self.bodies = [], dict(bodies or {})

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(url)
        sym = url.rsplit("/", 1)[-1]
        if sym in self.bodies:
            return FakeResponse(self.bodies[sym])
        for d, name in ((FIX, sym.replace("=X", "")), (US_FIX, sym)):
            p = d / f"yahoo_chart_{name}.json"
            if p.exists():
                return FakeResponse(json.loads(p.read_text()))
        return FakeResponse(json.loads((US_FIX / "yahoo_chart_404.json").read_text()), 404)


D.time.sleep = lambda s: None


def fresh(bodies=None, local="1"):
    D._CACHE_DIR = Path(tempfile.mkdtemp())
    D._YAHOO_SESSION = FakeYahoo(bodies)
    D._YAHOO_LIMITER = D._RateLimiter(1000, 1.0)
    D._US_BLOCKED.update(yahoo=0.0, yfinance=0.0)
    if local is None:
        os.environ.pop("BLAVE_AGENT_LOCAL", None)
    else:
        os.environ["BLAVE_AGENT_LOCAL"] = local
    return D._YAHOO_SESSION


def t_dates_and_close():
    s = fresh()
    df, out = capture(D.fetch_forex_price, "EURUSD=X", "2026-10-01", None)
    raw = chart("EURUSD")["chart"]["result"][0]
    stamps = pd.to_datetime(raw["timestamp"], unit="s", utc=True)
    opens = raw["indicators"]["quote"][0]["open"]
    check(stamps[0] == pd.Timestamp("2026-10-12 23:00", tz="UTC") and df.index[0] == pd.Timestamp("2026-10-13"),
          f"BST: the bar stamped 2026-10-12 23:00 UTC is London 2026-10-13, not a day early ({df.index[0].date()})")
    check(pd.Timestamp("2026-10-26") in df.index and pd.Timestamp("2026-10-25") not in df.index,
          "GMT after the switch: 2026-10-26 00:00 UTC is 2026-10-26; Sunday 10-25 has no bar")
    check(list(df.columns) == ["Open", "High", "Low", "Close"], f"no Volume column ({list(df.columns)})")
    check(df.index[-1] == pd.Timestamp("2026-11-27") and pd.Timestamp("2026-11-30") not in df.index,
          "Monday's running bar (02:56 London) is not a bar; Friday is the last one")
    check(abs(df.loc["2026-11-27", "Close"] - opens[-1]) < 1e-12 and abs(df.loc["2026-11-26", "Close"] - opens[-2]) < 1e-12,
          "Close is the next bar's Open — Friday's is Monday's running bar's Open")
    check(((df["High"] >= df[["Open", "Close"]].max(axis=1)) & (df["Low"] <= df[["Open", "Close"]].min(axis=1))).all()
          and "widened" not in out, "High / Low hold Open and Close, with no ⚠️ on every fetch")
    check(df.attrs.get("source") == D._US_SOURCE_ZH and df.attrs.get("dropped_rows") == 0,
          f"attrs: the full attribution line, 0 dropped ({df.attrs})")
    check(s.calls == [D._YAHOO_CHART + "EURUSD=X"], f"one request, Yahoo's spelling ({s.calls})")
    path = D._single_path(D._FX_PREFIX, {"symbol": "EURUSD", "src": "yahoo"})
    check(path.exists() and path.name == "forex_daily_yahoo_EURUSD.parquet", "cached as forex_daily_yahoo_EURUSD.parquet (no '=')")
    capture(D.fetch_forex_price, "eurusd", "2026-11-01", "2026-11-20")
    check(len(s.calls) == 1, "'eurusd' is EURUSD=X, served from the snapshot")

    # a 00:00 bar and a running bar on the same London date: the running one is dropped first
    body = chart("USDJPY")
    r = body["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    mon = int(pd.Timestamp("2026-11-30", tz=LDN).timestamp())
    r["timestamp"] = r["timestamp"][:-1] + [mon, mon + 5 * 3600 + 20 * 60]
    for k in q:
        q[k] = q[k][:-1] + [q[k][-1], 999.0 if k != "volume" else 0]
    r["timestamp"].append(int(pd.Timestamp("2026-12-01", tz=LDN).timestamp()))
    for k in q:
        q[k].append(q[k][-2])
    fresh({"USDJPY=X": body})
    got = D._fetch_forex_yahoo_raw("USDJPY=X")
    check(pd.Timestamp("2026-11-30") in got.index and got.loc["2026-11-30", "Open"] != 999.0
          and got.loc["2026-11-30", "High"] < 999.0,
          "a running 05:20 bar on the same date as the day's 00:00 bar does not overwrite it")


def t_final_and_breakout():
    # the last 00:00 bar with no later date in the answer has no Close yet: not a bar (data side;
    # FEED_TIMING is the clock side, t_publication)
    s = fresh()
    got = D._fetch_forex_yahoo_raw("USDTWD=X")
    check(got.index[-1] == pd.Timestamp("2026-01-08") and pd.Timestamp("2026-01-09") not in got.index,
          "the answer's last day (09 Jan, no next Open in it) is left out, not closed at its own print")
    check(s.calls == [D._YAHOO_CHART + "USDTWD=X"], "one chart request per pair — no second (hourly) series fetched to build Close")
    import inspect
    src = inspect.getsource(D._fetch_forex_yahoo_raw) + inspect.getsource(D._yahoo_chart)
    check("'1d'" in inspect.getsource(D._yahoo_chart) and "1h" not in src and "60m" not in src,
          "Close never comes from intraday bars (the fetch asks interval=1d only)")
    # logic-broke check: High above the previous High, buy at Close, hold one bar. On Yahoo's own
    # close (a 00:00 print, before the day's range) this "earns" ~+15 bp a day; on real closes ≈ 0
    body = json.loads((FIX / "yahoo_chart_EURUSD_2y.json").read_text())
    fresh({"EURUSD=X": body})
    df = D._fetch_forex_yahoo_raw("EURUSD=X")
    r = body["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    raw = pd.DataFrame({"High": q["high"], "Close": q["close"]},
                       index=pd.to_datetime(r["timestamp"], unit="s", utc=True)).dropna()

    def edge(x):
        sig = x["High"] > x["High"].shift(1)
        return float((x["Close"].shift(-1) / x["Close"] - 1)[sig].mean() * 1e4)
    check(len(df) > 500 and abs(edge(df)) < 5 and edge(raw) > 8,
          f"breakout-on-High, buy at Close, hold one: {edge(df):+.1f} bp a day on these bars vs "
          f"{edge(raw):+.1f} bp on Yahoo's own close (2024-11..2026-11 EURUSD=X)")


def t_no_lookahead_over_holidays():
    # every Close is the Open of the very next weekday's bar — the one _fx_available publishes it by
    def opens(body):
        r = body["chart"]["result"][0]
        loc = pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert(LDN)
        o = pd.Series(r["indicators"]["quote"][0]["open"], index=loc.tz_localize(None).normalize())
        return o.groupby(level=0).first()   # a date's own first Open (the running bar's on the last date)
    good = chart("EURUSD")
    r = good["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    days = [str(pd.Timestamp(t, unit="s", tz="UTC").tz_convert(LDN).date()) for t in r["timestamp"]]
    for d in ("2026-11-13", "2026-11-16"):   # an Easter-style Friday + Monday with no prices
        for k in q:
            q[k][days.index(d)] = None
    for name, body in (("USDTWD", chart("USDTWD")), ("EURUSD with a Friday + Monday empty", good)):
        fresh({"USDTWD=X": body, "EURUSD=X": body})
        sym = "USDTWD=X" if name == "USDTWD" else "EURUSD=X"
        df = D._fetch_forex_yahoo_raw(sym)
        o = opens(body)
        due = D._fx_available(pd.DatetimeIndex(df.index).tz_localize(LDN)).tz_localize(None).normalize()
        bad = [str(d.date()) for d, n in zip(df.index, due) if not (n in o.index and o[n] == df.at[d, "Close"])]
        check(not bad, f"{name}: every Close is the next weekday's own Open, never a later day's ({bad})")
    df = D._fetch_forex_yahoo_raw("EURUSD=X")
    check(pd.Timestamp("2026-11-12") not in df.index and pd.Timestamp("2026-11-13") not in df.index,
          "Thursday before an empty Friday + Monday is dropped, not closed at Tuesday's open (4 days early)")
    # the gate the audit asked for: 1h bars across 25 Dec never see 26 Dec's Open before 26 Dec 01:00 London
    fresh()
    fx, _ = capture(D.fetch_forex_price, "USDTWD=X", "2025-12-15", None)
    o26 = opens(chart("USDTWD"))[pd.Timestamp("2025-12-26")]
    bars = pd.DatetimeIndex(pd.date_range("2025-12-23", "2025-12-29", freq="1h"))
    out, _ = capture(D.align_feed, bars, fx[["Close"]], "forex_price", "1h", bar_tz="UTC")
    seen = out["Close"]
    early = seen[(bars + pd.Timedelta("1h") < pd.Timestamp("2025-12-26 01:00", tz=LDN).tz_convert("UTC").tz_localize(None))
                 & (seen == o26)]
    check(len(early) == 0, f"1h bars across 25 Dec: 26 Dec's Open ({o26}) is not seen before 26 Dec 01:00 London ({list(early.index[:3])})")


def t_publication():
    spec = D.FEED_TIMING["forex_price"]
    due = lambda d: spec["available"](pd.DatetimeIndex([d], tz=LDN))[0]
    check(spec["tz"] == LDN and spec["calendar"] == "fx_weekdays" and spec["fresh"] == "raise"
          and due("2026-11-26") == pd.Timestamp("2026-11-27 01:00", tz=LDN)
          and due("2026-11-27") == pd.Timestamp("2026-11-30 01:00", tz=LDN)
          and due("2026-10-23") == pd.Timestamp("2026-10-26 01:00", tz=LDN),
          "FEED_TIMING forex_price: 01:00 London on the next weekday (Friday → Monday, across the October switch)")
    from lib.runner import _feed_source
    check(_feed_source("fetch_forex_price") == "forex_price", "the runner's look-ahead replay knows fetch_forex_price")
    raw = pd.DataFrame({c: [1.0, 1.0] for c in ("Open", "High", "Low", "Close")},
                       index=pd.DatetimeIndex(["2026-11-26", "2026-11-27"], name="date"))
    at = lambda s: pd.Timestamp(s, tz=LDN).tz_convert("UTC")
    check(len(D._published(raw, at("2026-11-30 00:59"), D._FX_MARKET)) == 1
          and len(D._published(raw, at("2026-11-30 01:00"), D._FX_MARKET)) == 2,
          "Friday's bar is not returned until Monday 01:00 London (its Close is Monday's open)")
    sat = at("2026-11-28 10:00")
    check(D._stale(at("2026-11-27 00:30"), None, sat, D._FX_MARKET)
          and not D._stale(at("2026-11-27 02:00"), None, sat, D._FX_MARKET),
          "Saturday: a snapshot from before Thursday's bar was final is stale, one after it is not")


def t_dropped():
    s = fresh()
    df, out = capture(D.fetch_forex_price, "USDTWD=X", "2025-12-15", "2026-01-09")
    gone = ["2025-12-24", "2025-12-25", "2025-12-31", "2026-01-01"]
    check(all(pd.Timestamp(d) not in df.index for d in gone) and df.attrs["dropped_rows"] == 4,
          f"Yahoo's two empty days, and the two days before them (no next-weekday Open to close at), are dropped "
          f"and counted ({df.attrs.get('dropped_rows')})")
    check("4 of" in out and "%" in out and "2026-01-01" in out, f"over 1 %: a ⚠️ line with the share ({out.strip()[:120]})")
    again, out2 = capture(D.fetch_forex_price, "USDTWD=X", "2025-12-15", "2026-01-09")
    check(len(s.calls) == 1 and again.attrs["dropped_rows"] == 4 and "4 of" in out2,
          "a cache hit reads the dropped days back from the parquet metadata")
    part, _ = capture(D.fetch_forex_price, "USDTWD=X", "2025-12-26", "2025-12-30")
    check(part.attrs["dropped_rows"] == 0, "the count is the window's, not the history's")


def t_refusals():
    for bad in ("EUR/USD", "EURUSD.FX", "EURUSDX", "USDUSD", "", "EUR"):
        try:
            D._fx_symbol(bad)
            check(False, f"{bad!r} is refused")
        except ValueError as e:
            check("EURUSD=X" in str(e), f"{bad!r} is refused, naming Yahoo's spelling")
    check(D._fx_symbol(" eurusd ") == "EURUSD=X" and D._fx_symbol("usdjpy=x") == "USDJPY=X", "EURUSD → EURUSD=X")
    for bad, hint in (("600519.SS", "A-share"), ("000001.SZ", "A-share"), ("EURUSD=X", "fetch_forex_price"),
                      ("EURUSD", "fetch_forex_price"), ("2330", "fetch_twstock_price")):
        try:
            D._us_symbol(bad)
            check(False, f"fetch_usstock_price refuses {bad!r}")
        except ValueError as e:
            check(hint in str(e) and (hint == "fetch_twstock_price" or "Taiwan" not in str(e)),
                  f"fetch_usstock_price on {bad!r}: points at {hint}, not at a Taiwan id")
    for meta, why in (({"instrumentType": "EQUITY"}, "instrumentType"), ({"exchangeTimezoneName": "America/New_York"}, "zone")):
        body = chart("EURUSD")
        body["chart"]["result"][0]["meta"].update(meta)
        s = fresh({"EURUSD=X": body})
        try:
            capture(D.fetch_forex_price, "EURUSD=X", "2026-10-01", None)
            check(False, f"meta {why} not a London currency: refused")
        except D.ForexUnavailable as e:
            check("instrumentType / exchangeTimezoneName" in str(e) and not D._single_path(D._FX_PREFIX, {"symbol": "EURUSD", "src": "yahoo"}).exists(),
                  f"meta {why} not a London currency: ForexUnavailable, nothing cached")
    fresh()
    try:
        capture(D.fetch_forex_price, "XXXYYY", "2026-01-01", None)
        check(False, "a pair Yahoo does not have: ForexNotFound")
    except D.ForexNotFound as e:
        check("currency pair" in str(e), "a pair Yahoo does not have: ForexNotFound")
    D._US_BLOCKED["yahoo"] = 1e12
    try:
        capture(D.fetch_forex_price, "EURUSD=X", "2026-10-01", None)
        check(False, "Yahoo's 429 breaker open: refused")
    except D.ForexUnavailable as e:
        check("no forex daily bars" in str(e), "Yahoo's 429 breaker open: ForexUnavailable (not a US-stock error)")
    D._US_BLOCKED["yahoo"] = 0.0


def t_live():
    for local in ("1", None):
        where = "desktop" if local else "cloud"
        s = fresh(local=local)
        os.environ["BLAVE_MODE"] = "live"
        for fn, args in ((D.fetch_forex_price, ("EURUSD=X", "2026-10-01", None)), (D._forex_daily, ("EURUSD=X", None))):
            try:
                fn(*args)
                check(False, f"{where} live tick: {fn.__name__} refused")
            except D.ForexNotHere as e:
                check("外匯目前只能回測" in str(e) and s.calls == [], f"{where} live tick: {fn.__name__} refused before any request")
        os.environ.pop("BLAVE_MODE")
        with D.us_live_strategy("fx_strat", "EURUSD=X"):
            try:
                D.fetch_forex_price("EURUSD=X", "2026-10-01", None)
                check(False, f"{where}: a runner live fetch (us_live_strategy scope) is refused")
            except D.ForexNotHere:
                check(s.calls == [], f"{where}: a runner live fetch (us_live_strategy scope, no BLAVE_MODE) is refused")
        os.environ["BLAVE_MODE"], os.environ["BLAVE_SCHEDULED_RUN"] = "live", "1"
        df, _ = capture(D.fetch_forex_price, "EURUSD=X", "2026-10-01", None)
        check(len(df) > 0 and len(s.calls) == 1, f"{where}: a scheduled report (BLAVE_SCHEDULED_RUN=1) fetches")
        with D.us_live_strategy("fx_strat", "EURUSD=X"):
            try:
                D.fetch_forex_price("EURUSD=X", "2026-10-01", None)
                check(False, f"{where}: a scheduled report running lib.runner.run live is refused")
            except D.ForexNotHere:
                check(True, f"{where}: a scheduled report running lib.runner.run live (scope) is refused")
        for k in ("BLAVE_MODE", "BLAVE_SCHEDULED_RUN"):
            os.environ.pop(k)
    from lib.error_report import EXPECTED
    from lib.quality_check import _DATA_INERT, _DESKTOP_PUBLIC_DATA, _PRICE_OR_META_FETCHERS
    check({"ForexUnavailable", "ForexNotHere", "ForexNotFound"} <= EXPECTED & _DATA_INERT,
          "the three forex exceptions are expected (not reported as bugs) and inert for quality_check")
    check("fetch_forex_price" in _DESKTOP_PUBLIC_DATA and "fetch_forex_price" in _PRICE_OR_META_FETCHERS
          and D._PRICE_FETCHERS.get("fetch_forex_price") == "forex",
          "fetch_forex_price: a price fetcher (market forex) needing no Blave key")


def t_paper_and_cost():
    import lib.paper_data as P
    import lib.costs as C
    ws = Path(tempfile.mkdtemp())
    cwd = os.getcwd()
    os.chdir(ws)
    try:
        def strat(name, src, state=None):
            d = ws / "strategies" / name
            d.mkdir(parents=True)
            (d / "strategy.py").write_text(src)
            if state:
                (d / "state.json").write_text(json.dumps(state))
            return str(d / "strategy.py")
        fx_bare = strat("fx_bare", "from lib.data import fetch_forex_price\nSYMBOL = 'EURUSD'\nFEE_NOTE = 1\n"
                        "def fetch_data(h):\n    return fetch_forex_price(SYMBOL, '2020-01-01', None)\n")
        btc = strat("btc_usd", "from lib.data import fetch_kline\nSYMBOL = 'GBPUSD'\n")
        for local in ("1", None):
            os.environ.pop("BLAVE_AGENT_LOCAL", None) if local is None else os.environ.__setitem__("BLAVE_AGENT_LOCAL", local)
            where = "desktop" if local else "cloud"
            os.environ["BLAVE_MODE"] = "live"
            for sym in ("EURUSD=X", "EURUSD", "eurusd"):
                try:
                    P._resolve_price(sym, {})
                    check(False, f"{where} paper: {sym} is never priced")
                except P.PaperNoPrice as e:
                    check("backtest-only" in str(e), f"{where} paper: {sym} refused as forex (PaperNoPrice), no fill")
            os.environ.pop("BLAVE_MODE")
        check(P._fx_owned("EURUSD") and not P._fx_owned("GBPUSD") and P._fx_owned("GBPUSD=X"),
              "a bare six letters is forex only when a forex strategy trades it (GBPUSD here is a kline strategy's)")
        check(P.quote_ccy("USDJPY=X") == "JPY" and P.quote_ccy("EURUSD") == "USD" and P.quote_ccy("GBPUSD") == "USD"
              and P.quote_ccy("2330") == "TWD" and P.quote_ccy("BTCUSDT") == "USD",
              "paper quote_ccy: a pair's quote currency; others unchanged")

        buf = io.StringIO()
        h = logging.StreamHandler(buf)
        logging.getLogger().addHandler(h)
        try:
            a = C.fee_of({"SYMBOL": "EURUSD=X", "__file__": fx_bare})
            b = C.fee_of({"SYMBOL": "EURUSD", "__file__": fx_bare})
            c = C.fee_of({"UNIVERSE": ["EURUSD=X", "USDJPY=X"], "__file__": fx_bare})
        finally:
            logging.getLogger().removeHandler(h)
        check(a == b == c == C.DEFAULT_FEES["forex"] == 0.0001 and "[costs]" not in buf.getvalue(),
              f"Type A EURUSD=X / bare EURUSD in a forex strategy / a Type C of pairs: the forex rate, no warning ({a}, {b}, {c})")
        check(C.market_of("EURUSD=X") == "forex" and C.market_of("EURUSD") is None and C.market_of("EURUSD", fx=True) == "forex"
              and C.default_fee("GBPUSD", universe=None) is None and C.market_of("BTCUSDT") == "crypto_perp",
              "market_of: =X is forex on its own; a bare pair needs the fetcher; others unchanged")
        check(C.fx_members(D._price_fetcher_scan(open(btc).read(), "fetch_forex_price"), ["GBPUSD"]) == set(),
              "a strategy without fetch_forex_price has no forex members")
        scan = lambda src: D._price_fetcher_scan(src, "fetch_forex_price")
        flt = ("from lib.data import fetch_kline, fetch_forex_price\nSYMBOL = 'ETHBTC'\n"
               "def fetch_data(h):\n    fetch_forex_price('USDJPY=X', '2020-01-01', None)\n")
        loop = "from lib.data import fetch_forex_price\nUNIVERSE = ['EURUSD=X', 'GBPUSD']\nfor p in UNIVERSE:\n    fetch_forex_price(p, '2020-01-01', None)\n"
        mixed_loop = loop.replace("fetch_forex_price\n", "fetch_forex_price, fetch_kline\n", 1)
        check(C.fx_members(scan(flt), ["ETHBTC"]) == set() and C.fx_members(scan(flt), ["USDJPY"]) == {"USDJPY"}
              and C.fx_members(scan(loop), ["EURUSD=X", "GBPUSD"]) == {"EURUSD=X", "GBPUSD"}
              and C.fx_members(scan(mixed_loop), ["EURUSD=X", "GBPUSD"]) == set(),
              "fx_members like us_members: only the pairs the calls name (ETHBTC beside a USDJPY=X filter is not forex); "
              "an unreadable pair means every pair-shaped member only when forex is the only price market")
        eth = strat("eth_fx", flt)
        logging.getLogger().addHandler(h := logging.StreamHandler(io.StringIO()))
        check(C.fee_of({"SYMBOL": "ETHBTC", "MARKET": "spot", "__file__": eth}) == C.UNCOVERED_FEE != C.DEFAULT_FEES["forex"],
              "fee_of: an ETHBTC strategy filtering on USDJPY=X is not charged the forex rate (an uncovered market, as before)")
        logging.getLogger().removeHandler(h)
    finally:
        os.chdir(cwd)


def t_align_feed():
    fresh()
    fx, _ = capture(D.fetch_forex_price, "USDTWD=X", "2025-12-15", None)
    bars = pd.DatetimeIndex(pd.date_range("2025-12-22", "2025-12-31", freq="1h"))
    out, printed = capture(D.align_feed, bars, fx[["Close"]], "forex_price", "1h", bar_tz="UTC")
    check("no forex row for weekday(s) 2025-12-24, 2025-12-25" in printed and "Yahoo has no prices" in printed,
          f"align_feed on crypto bars: the empty day is a ⚠️ in forex words ({printed.strip()[:160]})")
    check(out["Close"].loc["2025-12-23 23:00"] == fx.loc["2025-12-22", "Close"]
          and out["Close"].loc["2025-12-24 00:00"] == fx.loc["2025-12-23", "Close"],
          "a 1h bar sees a day's row only once its close reaches 01:00 London the next weekday (23 Dec's: the 00:00 bar)")


def t_shared_cache_fixes():
    # B-2: a snapshot taken after the bar was due but without it is asked again after _YAHOO_RECHECK
    NY = "America/New_York"
    at = lambda s: pd.Timestamp(s, tz=NY).tz_convert("UTC")
    thu = pd.Timestamp("2026-09-24")
    now = at("2026-09-25 09:00")
    check(not D._us_stale(at("2026-09-24 17:05"), None, now, last=thu),
          "US: a snapshot holding Thursday's bar, taken after it was final, is fresh")
    check(D._us_stale(at("2026-09-24 17:05"), None, now, last=pd.Timestamp("2026-09-23"))
          and not D._us_stale(at("2026-09-25 08:30"), None, now, last=pd.Timestamp("2026-09-23")),
          "US (B-2): without Thursday's bar it is stale once _YAHOO_RECHECK old, not before")
    check(not D._us_stale(at("2025-11-27 18:00"), None, at("2025-11-28 09:00"), last=pd.Timestamp("2025-11-26")),
          "US (B-2): Thanksgiving has no bar to wait for (us_market_closed)")
    check(D._us_stale(at("2026-09-24 16:00"), None, now), "US: the old rule is unchanged (taken before the bar was final)")
    check(D._stale(pd.Timestamp("2026-11-27 02:00", tz=LDN), None, pd.Timestamp("2026-11-27 04:00", tz=LDN),
                   D._FX_MARKET, last=pd.Timestamp("2026-11-25")),
          "forex (B-2): the same rule")

    check(not D._us_stale(at("2021-07-01 09:00"), "2021-06-30", now, last=pd.Timestamp("2021-03-01")),
          "US (B-2): only the last few days count — an old end past a delisted ticker's last bar is not refetched")

    def cut(body, lo=None, hi=None, scale=1.0):
        r = body["chart"]["result"][0]
        r["timestamp"] = r["timestamp"][lo:hi]
        for k, v in r["indicators"]["quote"][0].items():
            r["indicators"]["quote"][0][k] = [None if x is None else (x * scale if k != "volume" else x) for x in v[lo:hi]]
        if r["indicators"].get("adjclose"):
            r["indicators"]["adjclose"][0]["adjclose"] = [x * scale for x in r["indicators"]["adjclose"][0]["adjclose"][lo:hi]]
        return body

    def stale_cache(prefix, sym):
        D._write_single(prefix, {"symbol": sym, "src": "yahoo"}, D._yahoo_cache_read(prefix, sym, "yahoo")[0],
                        {"fetched_at": "2020-01-01T00:00:00", "null_days": []})

    # B-4, forex: an answer missing the first 10 bars keeps the cached ones before it
    s = fresh()
    full, _ = capture(D.fetch_forex_price, "EURUSD=X", "2026-10-01", None)
    stale_cache(D._FX_PREFIX, "EURUSD")
    s.bodies["EURUSD=X"] = cut(chart("EURUSD"), lo=10)
    again, out = capture(D.fetch_forex_price, "EURUSD=X", "2026-10-01", None)
    check(len(s.calls) == 2 and len(again) == len(full) and (again == full).all().all() and "earlier cached bars are kept" in out,
          f"forex (B-4): a truncated answer keeps the cached head, identical bars ({len(again)} vs {len(full)})")

    # B-4, US: cached SPY without its last 2 bars; a fresh answer = the second half, with them
    spy = lambda: json.loads((US_FIX / "yahoo_chart_SPY.json").read_text())
    n = len(spy()["chart"]["result"][0]["timestamp"])
    s = fresh({"SPY": cut(spy(), hi=n - 2)})
    capture(D.fetch_usstock_price, "SPY", "2024-03-01", None)
    before = D._us_cache_read("SPY", "yahoo")[0]
    stale_cache(D._US_PREFIX, "SPY")
    s.bodies["SPY"] = cut(spy(), lo=n // 2, scale=0.5)   # a 2:1 split since: every price halves
    _, out = capture(D.fetch_usstock_price, "SPY", "2024-03-01", None)
    after = D._us_cache_read("SPY", "yahoo")[0]
    check(len(s.calls) == 2 and after.index[0] == before.index[0] and len(after) == len(before) + 2
          and abs(after["Close"].iloc[0] / before["Close"].iloc[0] - 0.5) < 1e-9
          and abs(after["Volume"].iloc[0] / before["Volume"].iloc[0] - 2) < 1e-9
          and abs(after["AdjClose"].iloc[0] / before["AdjClose"].iloc[0] - 0.5) < 1e-9 and "earlier cached bars are kept" in out,
          "US (B-4): a later-starting answer with newer bars: the cached head kept, rescaled to the new split / dividend factors, and the newer bars taken")
    # Yahoo revises the first shared day by 0.8 %: the median ratio ignores it — no jump at the seam,
    # the old history not inflated by 0.8 %
    stale_cache(D._US_PREFIX, "SPY")
    rev = cut(spy(), lo=n // 2)
    rq = rev["chart"]["result"][0]["indicators"]
    for k in ("open", "high", "low", "close"):
        rq["quote"][0][k][0] *= 1.008
    rq["adjclose"][0]["adjclose"][0] *= 1.008
    s.bodies["SPY"] = rev
    _, out = capture(D.fetch_usstock_price, "SPY", "2024-03-01", None)
    after = D._us_cache_read("SPY", "yahoo")[0]
    seam = pd.Timestamp(pd.to_datetime(rev["chart"]["result"][0]["timestamp"][0], unit="s", utc=True).tz_convert("America/New_York").date())
    head = after[after.index < seam]
    check(len(head) > 0 and all((head[c] / before.loc[head.index, c] - 1).abs().max() < 1e-9 for c in ("Open", "Close", "AdjClose"))
          and "earlier cached bars are kept" in out,
          f"US (B-4): a 0.8 % revision of the first shared day does not rescale the {len(head)} kept bars (median ratio, no jump at the seam)")
    stale_cache(D._US_PREFIX, "SPY")
    other = cut(spy(), lo=n // 2)   # another company's path: shared days off by a varying 0–20 %
    oq = other["chart"]["result"][0]["indicators"]
    for k in ("open", "high", "low", "close"):
        oq["quote"][0][k] = [x * (1 + 0.2 * (i % 2)) for i, x in enumerate(oq["quote"][0][k])]
    oq["adjclose"][0]["adjclose"] = list(oq["quote"][0]["close"])
    s.bodies["SPY"] = other
    _, out = capture(D.fetch_usstock_price, "SPY", "2024-03-01", None)
    after = D._us_cache_read("SPY", "yahoo")[0]
    check(after.index[0] > before.index[0] and "replaces the cache" in out,
          "US (B-4): when the shared days disagree (a reassigned ticker) the new history replaces the cache")


def t_us_unchanged():
    s = fresh()
    capture(D.fetch_usstock_price, "AAPL", "2020-08-03", "2020-09-04")
    check(D._single_path(D._US_PREFIX, {"symbol": "AAPL", "src": "yahoo"}).name == "usstock_daily_yahoo_AAPL.parquet",
          "US cache file name unchanged")
    seen = []
    orig = D._fetch_usstock_yahoo_raw
    D._fetch_usstock_yahoo_raw = lambda sym: (seen.append(sym), orig(sym))[1]
    try:
        fresh()
        capture(D.fetch_usstock_price, "SPY", "2024-03-11", None)
    finally:
        D._fetch_usstock_yahoo_raw = orig
    check(seen == ["SPY"], "a test replacing lib.data._fetch_usstock_yahoo_raw is the fetcher called (read at call time)")
    body = json.loads((US_FIX / "yahoo_chart_SPY.json").read_text())
    body["chart"]["result"][0]["meta"].update(instrumentType="MUTUALFUND", exchangeTimezoneName="Europe/London")
    fresh({"SPY": body})
    df, _ = capture(D.fetch_usstock_price, "SPY", "2024-03-11", None)
    check(len(df) > 0, "the meta check never runs on a US answer (a MUTUALFUND / odd zone still served)")
    import importlib.util
    spec = importlib.util.spec_from_file_location("wfb", os.path.join(ROOT, "manager", "wait_for_bar.py"))
    wfb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wfb)
    sys.path.insert(0, os.path.join(ROOT, "runtime"))
    import portfolio_reporter as pr
    due = D.FEED_TIMING["usstock_price"]["available"](pd.DatetimeIndex(["2026-03-06"], tz="America/New_York"))[0]
    check(wfb._US_FINAL_HOUR == pr._US_FINAL_HOUR == due.hour == 17,
          f"US 17:00 New York agrees in wait_for_bar, portfolio_reporter and FEED_TIMING ({wfb._US_FINAL_HOUR}, {pr._US_FINAL_HOUR}, {due.hour})")


for t in (t_dates_and_close, t_final_and_breakout, t_no_lookahead_over_holidays, t_publication, t_dropped, t_refusals, t_live, t_paper_and_cost, t_align_feed,
          t_shared_cache_fixes, t_us_unchanged):
    print(t.__name__)
    t()
print("FAIL" if fails else "OK", f"({fails} failed)")
sys.exit(1 if fails else 0)
