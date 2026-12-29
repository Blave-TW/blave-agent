"""Minimal check: TXF and 股票期貨 daily bars from the Blave CDN (lib.data _txf_daily_cdn,
_stock_futures_batch_free). No network: the CDN serves files built from a synthetic month set, Blave
is a stub, any exchange request fails.

  - TXF: fetch_txf_daily_public is the near-month series of those rows (values, index, dtypes,
    attrs['source']), TXF / MXF / TMF, any window
  - the CDN cannot serve (down, enabled:false, unreadable file) → TwPublicUnavailable, the exchange never asked
  - expected day: a trading day is due the next calendar day (_TAIFEX_OPEN_DATA_LAG); a manifest behind it
    is re-asked, one that is not is left alone
  - TXF cache: a second call downloads nothing (manifest fresh, txf.parquet sha matches)
  - 股票期貨 without Blave access (desktop): CDN rows in the Blave API's columns and dtypes; an id
    the CDN does not list is skipped
  - with Blave access, and on a cloud machine: the Blave endpoint only, the CDN never asked

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_twfut_cdn_daily.py
"""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests

import lib.data as D

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


HEADER = ("交易日期,契約,到期月份(週別),開盤價,最高價,最低價,收盤價,漲跌價,漲跌%,成交量,結算價,未沖銷契約數,"
          "最後最佳買價,最後最佳賣價,歷史最高價,歷史最低價,是否因訊息面暫停交易,交易時段,價差對單式委託成交量")


def _line(d, code, month, o, h, lo, c, vol, session, settle="-", oi="-", chg="-", pct="-"):
    return f"{d},{code},{month}  ,{o},{h},{lo},{c},{chg},{pct},{vol},{settle},{oi},-,-,-,-,,{session},,"


def _rows():
    """Every weekday 2024-01-02 … 2024-03-29: TX near + next month, both sessions, a spread row;
    CDF the same; a single-trade 盤後 print on 2024-02-01."""
    out = []
    d, i = datetime(2024, 1, 2), 0
    while d <= datetime(2024, 3, 29):
        if d.weekday() < 5:
            ds = d.strftime("%Y/%m/%d")
            third_wed = [x for x in pd.date_range(d.replace(day=1), periods=31) if x.weekday() == 2][2]
            near = d.strftime("%Y%m") if d <= third_wed else (d + pd.offsets.MonthBegin(1)).strftime("%Y%m")
            nxt = (pd.Timestamp(near + "01") + pd.offsets.MonthBegin(1)).strftime("%Y%m")
            p = 17000 + 7 * i
            out += [_line(ds, "TX", near, p, p + 50, p - 40, p + 10, 90000 + i, "一般", settle=p + 10, oi=80000),
                    _line(ds, "TX", near, p - 5, p + 60 if i % 7 else "-", p - 50 if i % 7 else "-", p,
                          30000 + i, "盤後"),
                    _line(ds, "TX", nxt, p + 30, p + 70, p - 10, p + 40, 3000, "一般", settle=p + 40, oi=9000),
                    _line(ds, "TX", f"{near}/{nxt}", 30, 31, 29, 30, 500, "一般"),
                    _line(ds, "CDF", near, 600 + i, 610 + i, 590 + i, 605 + i, 1000 + i, "一般", settle=605 + i,
                          oi=20000 + i, chg="5", pct="0.83%"),
                    _line(ds, "CDF", near, 604 + i, 606 + i, 601 + i, 603 + i, 50, "盤後"),
                    _line(ds, "CDF", nxt, "-", "-", "-", "-", 0, "一般", settle=606 + i, oi=10),
                    _line(ds, "CDF", f"{near}/{nxt}", 1, 1, 1, 1, 5, "一般"),
                    _line(ds, "DHF", near, 30, 31, 29, 30, 7, "一般", settle=30, oi=300)]
            i += 1
        d += timedelta(days=1)
    return out


ROWS = _rows()


class FakeTaifex:
    """The exchange: every request is recorded and fails."""

    def __init__(self):
        self.calls = []

    def _refuse(self, url, **kw):
        self.calls.append(url)
        raise requests.exceptions.ConnectionError(url)

    get = post = _refuse


def _num0(v, as_int=False):
    v = v.strip().replace("%", "")
    f = 0.0 if v in ("", "-") else float(v)
    return int(f) if as_int else f


def _stock_rows(rows, col):
    """TAIFEX rows → the 股票期貨 rows the api job publishes (no calendar spreads)."""
    session_of = {"一般": "position", "盤後": "after_market"}
    return [(x[col["交易日期"]].replace("/", "-"), x[col["契約"]], x[col["到期月份(週別)"]].strip(),
             *(_num0(x[col[k]]) for k in ("開盤價", "最高價", "最低價", "收盤價", "漲跌價", "漲跌%")),
             _num0(x[col["成交量"]], True), _num0(x[col["結算價"]]), _num0(x[col["未沖銷契約數"]], True),
             session_of[x[col["交易時段"]]]) for x in rows if "/" not in x[col["到期月份(週別)"]]]


def _parquet(df):
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pandas(df, preserve_index=False), buf)
    return buf.getvalue()


def build_cdn(asof, enabled=True):
    """The files the api job publishes, built from ROWS through the lib's own parsers."""
    rows = [r.split(",") for r in ROWS if r.split(",")[0].replace("/", "-") <= asof]
    col = {n: i for i, n in enumerate(HEADER.split(","))}
    bars = D._taifex_near_month_bars([r for r in rows if r[1] == "TX"], col)
    txf = pd.DataFrame({"date": (bars.index + pd.Timedelta(hours=8)).date, "open": bars["Open"].values,
                        "high": bars["High"].values, "low": bars["Low"].values, "close": bars["Close"].values,
                        "volume": bars["Volume"].values})
    sf = D._stock_futures_frame(_stock_rows([r for r in rows if r[1] in ("CDF", "DHF")], col))
    sf["date"] = pd.to_datetime(sf["date"]).dt.date
    files = {"txf.parquet": _parquet(txf), "year/2024.parquet": _parquet(sf[sf["date"] < datetime(2024, 3, 1).date()]),
             "recent.parquet": _parquet(sf[sf["date"] >= datetime(2024, 2, 15).date()])}
    manifest = {"schema": "twfutures-daily-v1", "asof": asof, "enabled": enabled, "first_day": "1998-07-21",
                "recent_from": "2024-02-15", "txf": [str(txf["date"].iloc[0]), asof],
                "years": {"2024": {"immutable": False, "last": asof}},
                "stock_futures": {"CDF": ["2024-01-02", asof], "DHF": ["2024-01-02", asof]},
                "files": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}
    files["manifest.json"] = json.dumps(manifest).encode()
    return files


class FakeCdn:
    def __init__(self, files, down=False):
        self.files, self.down, self.calls = files, down, []

    def get(self, key, etag=None):
        self.calls.append(key)
        if self.down:
            raise D.TwCdnUnavailable(f"{key}: ConnectionError")
        if key not in self.files:
            raise D.TwCdnUnavailable(f"{key}: HTTP 404")
        tag = hashlib.md5(self.files[key]).hexdigest()
        return (None, etag) if etag == tag else (self.files[key], tag)


blave_calls = []


def blave_ok(url, **kw):
    blave_calls.append(url)

    class R:
        def json(self):
            ids = kw.get("params", {}).get("futures_ids", "").split(",")
            return {"data": {i: [{"date": "2024-01-02", "futures_id": i}] for i in ids}, "failed": []}
    return R()


_TPE = timezone(timedelta(hours=8))
_real_expected = D._twfut_cdn_expected_asof
def env(files=None, down=False, local=True, access=False, now_day="2024-03-29"):
    D._CACHE_DIR = Path(tempfile.mkdtemp())
    cdn = FakeCdn(files or build_cdn("2024-03-29"), down)
    D._twfut_cdn_get = cdn.get
    tx = FakeTaifex()
    D._TW_PUBLIC_SESSION = tx
    D._tw_public_session = lambda: tx
    D._retry_get = blave_ok
    blave_calls.clear()
    D._twfut_cdn_expected_asof = lambda now=None: now_day
    if local:
        os.environ["BLAVE_AGENT_LOCAL"] = "1"
    else:
        os.environ.pop("BLAVE_AGENT_LOCAL", None)
    if access:
        os.environ.pop("BLAVE_DATA_ACCESS", None)
    else:
        os.environ["BLAVE_DATA_ACCESS"] = "0"
    return cdn, tx


def series(start, end):
    """The near-month series of ROWS in [start, end], as fetch_txf_daily_public serves it."""
    col = {n: i for i, n in enumerate(HEADER.split(","))}
    df = D._taifex_near_month_bars([r.split(",") for r in ROWS if ",TX," in r], col)
    df = df[(df.index >= pd.Timestamp(start)) & (df.index < pd.Timestamp(end) + pd.Timedelta(days=1))]
    df.index = pd.to_datetime(df.index, utc=True).tz_convert("Asia/Taipei")
    df.attrs["source"] = "TAIFEX"
    return df


def same(a, b):
    return (a.equals(b) and a.index.equals(b.index) and a.index.dtype == b.index.dtype
            and list(a.dtypes) == list(b.dtypes) and a.attrs.get("source") == b.attrs.get("source"))


D.time.sleep = lambda s: None
HDR = {"api-key": "k", "secret-key": "s"}

print("TXF series")
for start, end in (("2024-01-02", "2024-03-29"), ("2024-01-01", "2024-03-31"), ("2024-02-05", "2024-02-20"),
                   ("2024-03-04", "2024-03-05")):
    want = series(start, end)
    cdn, tx = env()
    got = D.fetch_txf_daily_public(start, end)
    check(same(got, want) and not tx.calls and len(got) >= 1, f"{start}→{end}: the near-month series ({len(got)} bars), exchange not asked")
env()
check(same(D.fetch_txf_daily_public("2024-01-02", "2024-03-29", "MXF"), series("2024-01-02", "2024-03-29")), "MXF: the same bars")
check(D.fetch_txf_daily_public("2024-01-02", "2024-03-29", "TMF").empty, "TMF: none before its listing day (2024-07-29)")

print("the CDN cannot serve")
broken = build_cdn("2024-03-29")
broken["txf.parquet"] = b"not a parquet"
m = json.loads(broken["manifest.json"])
m["files"]["txf.parquet"] = hashlib.sha256(b"not a parquet").hexdigest()
broken["manifest.json"] = json.dumps(m).encode()
for label, files, down in (("CDN down", None, True), ("enabled:false", build_cdn("2024-03-29", enabled=False), False),
                           ("an unreadable txf.parquet", broken, False)):
    cdn, tx = env(files, down)
    try:
        D.fetch_txf_daily_public("2024-01-02", "2024-03-29")
        check(False, f"{label} → raises")
    except D.TwPublicUnavailable as e:
        check("Blave CDN unavailable" in str(e) and not tx.calls, f"{label} → TwPublicUnavailable, exchange not asked")
for label, files, down in (("CDN down", None, True), ("enabled:false", build_cdn("2024-03-29", enabled=False), False)):
    cdn, tx = env(files, down)
    try:
        D.fetch_stock_futures_batch_daily(["CDF"], "2024-01-15", "2024-03-20", HDR)
        check(False, f"股票期貨, {label} → raises")
    except D.TwPublicUnavailable as e:
        check("Blave CDN unavailable" in str(e) and not tx.calls, f"股票期貨, {label} → TwPublicUnavailable, never an empty dict")

# a newer publication whose file does not come down: the cached copy, its last day said
import contextlib, io  # noqa: E401,E402
cdn, tx = env(now_day="2024-04-01")
old_txf, old_sf = D.fetch_txf_daily_public("2024-01-02", None), D.fetch_stock_futures_batch_daily(["CDF"], "2024-01-15", None, HDR)
newer = json.loads(cdn.files["manifest.json"])
newer["asof"] = "2024-04-01"
newer["files"].update({"txf.parquet": "0" * 64, "recent.parquet": "0" * 64})
cdn.files = {k: v for k, v in cdn.files.items() if k not in ("txf.parquet", "recent.parquet")}
cdn.files["manifest.json"] = json.dumps(newer).encode()
def again(down):
    cdn.down = down
    meta = D._CACHE_DIR / "twfutures_cdn" / "manifest.json.meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "checked_at": 0}))
    with contextlib.redirect_stdout(io.StringIO()) as out:
        got = (D.fetch_txf_daily_public("2024-01-02", None), D.fetch_stock_futures_batch_daily(["CDF"], "2024-01-15", None, HDR)["CDF"])
    return got, out.getvalue()
for down, label in ((True, "the CDN is down"), (False, "the manifest is newer, the files do not come down")):
    (txf, sf), out = again(down)
    check(txf.equals(old_txf) and sf.equals(old_sf["CDF"]) and sf.attrs["asof"] == "2024-03-29" and not tx.calls, f"{label}: the cached copies {sf.attrs}")
    check(out.count("只到 2024-03-29。") == 2, f"{label}: says through which day, both series {out!r}")

print("TXF expected day and cache")
at = lambda *a: datetime(*a, tzinfo=_TPE)
lag = D._TAIFEX_OPEN_DATA_LAG
for now, want in ((at(2024, 3, 26, 0) + lag - timedelta(minutes=1), "2024-03-25"), (at(2024, 3, 26, 0) + lag, "2024-03-26"),
                  (at(2024, 3, 29, 0) + lag, "2024-03-29"), (at(2024, 4, 1, 0, 30), "2024-03-29")):
    check(_real_expected(now) == want, f"{now:%a %m-%d %H:%M}: the CDN is expected to hold {want} ({_real_expected(now)})")
want = series("2024-01-02", "2024-03-29")
cdn, tx = env()
D.fetch_txf_daily_public("2024-01-02", "2024-03-29")
n = len(cdn.calls)
again = D.fetch_txf_daily_public("2024-01-02", "2024-03-29")
check(len(cdn.calls) == n and not tx.calls and same(again, want), "a second call downloads nothing")
cdn, tx = env(build_cdn("2024-03-28"))
D._TW_CDN_RECHECK_S, was = -1, D._TW_CDN_RECHECK_S
D.fetch_txf_daily_public("2024-01-02", "2024-03-29")
cdn.files = build_cdn("2024-03-29")
check(same(D.fetch_txf_daily_public("2024-01-02", "2024-03-29"), want), "a manifest behind the expected day is re-asked: the late day arrives")
D._TW_CDN_RECHECK_S = was
cdn, tx = env(build_cdn("2024-03-28"), now_day="2024-03-28")   # before D+1 07:50: 03-29 is not expected yet
D.fetch_txf_daily_public("2024-01-02", "2024-03-29")
cdn.files, n = build_cdn("2024-03-29"), len(cdn.calls)
side = D._CACHE_DIR / "twfutures_cdn" / "manifest.json.meta.json"
aged = lambda s: side.write_text(json.dumps({**json.loads(side.read_text()), "checked_at": D.time.time() - s}))
aged(1800)
D.fetch_txf_daily_public("2024-01-02", "2024-03-29")
check(len(cdn.calls) == n, "a day published early: not looked for within the hour…")
D._twfut_cdn_expected_asof = lambda now=None: "2024-03-29"   # 07:50
check(same(D.fetch_txf_daily_public("2024-01-02", "2024-03-29"), want), "…and picked up by the first call at 07:50")

print("股票期貨 without Blave access")
cdn, tx = env()
out = io.StringIO()
with contextlib.redirect_stdout(out):
    got = D.fetch_stock_futures_batch_daily(["CDF", "DHF", "ZZF"], "2024-01-15", "2024-03-20", HDR)
api_like = pd.DataFrame([dict(date="2024-01-15", futures_id="CDF", contract_date="202401", open=1.0, max=1.0,
                              min=1.0, close=1.0, spread=0.0, spread_per=0.0, volume=1, settlement_price=1.0,
                              open_interest=1, trading_session="position")])
cdf = got.get("CDF")
check(set(got) == {"CDF", "DHF"} and "ZZF" in out.getvalue() and not tx.calls and not blave_calls,
      "CDN rows for listed ids, an unlisted id skipped, no TAIFEX / Blave request")
check(cdf is not None and list(cdf.columns) == list(api_like.columns) and list(cdf.dtypes) == list(api_like.dtypes),
      f"Blave API columns and dtypes ({None if cdf is None else dict(cdf.dtypes)})")
check(cdf["date"].min() == "2024-01-15" and cdf["date"].max() == "2024-03-20"
      and not cdf["contract_date"].str.contains("/").any() and set(cdf["trading_session"]) == {"position", "after_market"}
      and cdf.attrs.get("source") == "TAIFEX", "window, no spreads, both sessions, attrs['source'] = TAIFEX")
print("with Blave access / cloud")
cdn, tx = env(access=True)
got = D.fetch_stock_futures_batch_daily(["CDF"], "2024-01-15", "2024-03-20", HDR)
check(blave_calls and not cdn.calls and not tx.calls, "desktop with access: the Blave endpoint, CDN never asked")
cdn, tx = env(local=False, access=True)
got = D.fetch_stock_futures_batch_daily(["CDF"], "2024-01-15", "2024-03-20", HDR)
check(blave_calls and not cdn.calls and not tx.calls, "cloud machine: the Blave endpoint, CDN never asked")
try:
    D.fetch_txf_daily_public("2024-01-02", "2024-03-29")
    check(False, "cloud machine: the TXF key-free path refuses")
except D.TwPublicUnavailable:
    check(not cdn.calls, "cloud machine: the TXF key-free path refuses before the CDN")

D._twfut_cdn_expected_asof = _real_expected
print(f"\n{'OK' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
