"""Minimal check: the key-free TAIEX-brief series in lib.data — TWSE MI_5MINS_HIST / FMTQIK /
BFI82U / MI_MARGN and TAIFEX's open data (三大法人-區分各期貨契約). No network: the exchange session is stubbed
and replays answers recorded once each on 2026-09-26 (tests/fixtures/tw_market_public/); the
clock is frozen at 2026-09-26 10:00 Taipei so "today" and the current month never drift.

  - gate: without BLAVE_AGENT_LOCAL=1 every *_public fetch raises and makes no request
  - index / turnover: one request per month, ROC dates, same columns and units as Blave
  - 三大法人 / 融資: one request per trading day taken from the index (holidays cost nothing);
    foreign + trust + dealer = 合計 (外資自營商 already inside 自營商), 融資 in 張 and
    融資金額 仟元 × 1,000 = 元
  - a no-data answer for a past trading day raises instead of caching a hole
  - TAIFEX: the open data is the latest day alone; days are collected one by one, an unsettled or
    incomplete one is not kept, a missed one starts the frame over, a failure is not asked again
    at once
  - attrs['source'] names the exchange; lang=en attribution has an English twin

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_tw_market_public.py
"""
import json
import os
import sys
import tempfile
from datetime import datetime as _real_dt
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")

import pandas as pd
import requests

import lib.data as D

FIX = Path(ROOT) / "tests" / "fixtures" / "tw_market_public"
fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


NOW = _real_dt(2026, 9, 26, 10, 0, tzinfo=D._TPE)


class Frozen(_real_dt):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)

    @classmethod
    def utcnow(cls):
        return NOW.astimezone(D.timezone.utc).replace(tzinfo=None)


D.datetime = Frozen


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.content = status, body

    def json(self):
        return json.loads(self.content.decode("utf-8-sig"))

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code), response=self)


def fx(name):
    body = (FIX / name).read_bytes()
    fn = getattr(D._TW_PUBLIC_SESSION, "patch", {}).get(name)
    return json.dumps(fn(json.loads(body)), ensure_ascii=False).encode() if fn else body


NO_DATA = json.dumps({"stat": "很抱歉，沒有符合條件的資料!"}, ensure_ascii=False).encode()


class Session:
    """GET → TWSE fixtures (BFI82U / MI_MARGN answer the recorded 09-24 day for any day unless
    listed in `holes`)."""
    def __init__(self, holes=(), patch=None):
        self.gets, self.holes = [], set(holes)
        self.patch = patch or {}   # fixture name → fn(payload dict) → payload dict

    def get(self, url, params=None, headers=None, timeout=None):
        p = dict(params or {})
        self.gets.append((url, p))
        if url == D._TWSE_INDEX_HIST and p.get("date") == "20260901":
            return Resp(fx("twse_mi_5mins_hist_2026-09.json"))
        if url == D._TWSE_FMTQIK and p.get("date") == "20260901":
            return Resp(fx("twse_fmtqik_2026-09.json"))
        if url in (D._TWSE_INDEX_HIST, D._TWSE_FMTQIK) and p.get("date") in ("20260801", "20261001"):
            return Resp(NO_DATA)   # August left empty, so a stray 08-31 row could only come from September's answer
        day = p.get("dayDate") or p.get("date")
        if url in (D._TWSE_BFI82U, D._TWSE_MI_MARGN):
            if day in self.holes:
                return Resp(NO_DATA)
            return Resp(fx("twse_bfi82u_20260924.json" if url == D._TWSE_BFI82U else "twse_mi_margn_20260924.json"))
        raise requests.exceptions.ConnectionError(f"no fixture for {url} {p}")


class NoWait:
    def acquire(self):
        pass


def fresh(**kw):
    D._CACHE_DIR = Path(tempfile.mkdtemp(prefix="twmkt-"))
    D._TW_PUBLIC_SESSION = Session(**kw)
    D._TW_PUBLIC_LIMITER = NoWait()
    D._TWSE_LIMITER = NoWait()
    return D._TW_PUBLIC_SESSION


# ── gate ──
os.environ.pop("BLAVE_AGENT_LOCAL", None)
s = fresh()
for fn, args in ((D.fetch_twmarket_index_public, ()), (D.fetch_twmarket_margin_public, ()),
                 (D.fetch_twfutures_institutional_public, ("TX",))):
    try:
        fn(*args, "2026-09-01", "2026-09-26")
        check(False, f"{fn.__name__}: no BLAVE_AGENT_LOCAL → raises")
    except D.TwPublicUnavailable:
        check(not s.gets, f"{fn.__name__}: no BLAVE_AGENT_LOCAL → raises, zero requests")
os.environ["BLAVE_AGENT_LOCAL"] = "1"

# ── index / turnover ──
s = fresh()
idx = D.fetch_twmarket_index_public("2026-09-01", "2026-09-26")
raw = json.loads(fx("twse_mi_5mins_hist_2026-09.json"))["data"]
check(list(idx.columns) == ["Open", "High", "Low", "Close"] and len(idx) == len(raw)
      and idx.index[0] == pd.Timestamp("2026-09-01") and idx.index.tz is None
      and idx.loc["2026-09-01", "Close"] == 46948.72 and idx.attrs.get("source") == "TWSE",
      f"TAIEX from MI_5MINS_HIST: {len(idx)} rows, naive ROC→AD dates, 09-01 close 46,948.72, source TWSE")
check(len(s.gets) == 1, "one request for the month")
turn = D.fetch_twmarket_turnover_public("2026-09-01", "2026-09-26")
check(list(turn.columns) == D._TWMARKET_TURNOVER_COLUMNS and turn.loc["2026-09-01", "value"] == 1187571567117.0
      and turn.loc["2026-09-01", "volume"] == 13000849196.0 and turn.loc["2026-09-01", "trades"] == 5301801.0,
      "turnover from FMTQIK: volume 股 / value 元 / trades, as recorded")

# ── 三大法人 / 融資: one request per index trading day ──
s = fresh()
inst = D.fetch_twmarket_institutional_public("2026-09-01", "2026-09-26")
bfi = [(u, p) for u, p in s.gets if u == D._TWSE_BFI82U]
check(len(bfi) == len(raw) and {p["dayDate"] for _, p in bfi} == {d.strftime("%Y%m%d") for d in idx.index},
      f"BFI82U asked once per trading day in the index ({len(bfi)}), no holiday requests")
last = inst.loc["2026-09-24"]
check(list(inst.columns) == D._TWMARKET_INST_COLUMNS and last["foreign"] == -32964613655.0
      and last["investment_trust"] == -12823263300.0 and last["dealer"] == 4235536088.0 - 2897105667.0
      and last["total"] == -44449446534.0 and inst.attrs.get("source") == "TWSE",
      "BFI82U: net 元, foreign / trust / dealer as printed, 合計 as TWSE prints it")
mg = D.fetch_twmarket_margin_public("2026-09-01", "2026-09-26")
m = mg.loc["2026-09-24"]
check(list(mg.columns) == D._TWMARKET_MARGIN_COLUMNS and m["margin_balance"] == 9279712.0
      and m["margin_balance_prev"] == 9282262.0 and m["margin_balance_value"] == 615103402000.0
      and m["short_balance"] == 202008.0 and m["short_balance_prev"] == 213059.0,
      "MI_MARGN 信用交易統計: balances in 張, 融資金額 仟元 × 1,000 = 元")
s = fresh(holes={"20260922"})
try:
    D.fetch_twmarket_institutional_public("2026-09-01", "2026-09-26")
    check(False, "no-data answer for a past trading day raises")
except D.TwPublicUnavailable as e:
    check("2026-09-22" in str(e), f"no-data answer for a past trading day raises, not cached as a hole ({e})")

# ── mutations the recorded day does not exercise ──
def foreign_dealer(j):
    j["data"] = [["外資自營商", "100", "40", "60"] if r[0] == "外資自營商" else r for r in j["data"]]
    return j
s = fresh(patch={"twse_bfi82u_20260924.json": foreign_dealer})
inst2 = D.fetch_twmarket_institutional_public("2026-09-01", "2026-09-26").loc["2026-09-24"]
check(inst2["foreign"] == -32964613655.0 and inst2["dealer"] == 4235536088.0 - 2897105667.0,
      "外資自營商 non-zero: already inside 自營商, added to neither foreign nor dealer")
def neighbour(j):
    j["data"] = [["115/08/31", "1.00", "2.00", "0.50", "1.50"]] + j["data"]
    return j
Frozen_now = NOW
NOW = _real_dt(2026, 10, 5, 10, 0, tzinfo=D._TPE)   # Aug + Sep are one past span → one raw call
s = fresh(patch={"twse_mi_5mins_hist_2026-09.json": neighbour})
idx2 = D.fetch_twmarket_index_public("2026-08-01", "2026-09-30")
check(pd.Timestamp("2026-08-31") not in idx2.index and len(idx2) == len(raw),
      "a neighbour month's row in the September answer is dropped, not stored as August")
NOW = _real_dt(2026, 9, 24, 16, 0, tzinfo=D._TPE)   # a trading day, index already has it
s = fresh(holes={"20260924"})
inst3 = D.fetch_twmarket_institutional_public("2026-09-01", "2026-09-24")
check(inst3.index[-1] == pd.Timestamp("2026-09-23"), "today not published yet: skipped, frame ends the day before")
s = fresh(holes={"20260923"})
mg3 = D.fetch_twmarket_margin_public("2026-09-01", "2026-09-24")
check(pd.Timestamp("2026-09-23") not in mg3.index and mg3.index[-1] == pd.Timestamp("2026-09-24"),
      "yesterday in the same month not out yet (MI_MARGN past midnight): skipped, not a failure")
s = fresh(holes={"20260922"})
try:
    D.fetch_twmarket_margin_public("2026-09-01", "2026-09-24")
    check(False, "two days back with no data raises")
except D.TwPublicUnavailable:
    check(True, "two days back with no data raises")
NOW = Frozen_now

# ── TAIFEX open data: the latest trading day only, collected day by day ──
def inst(day, bump=0, drop=None, oi=None):
    """The open-data answer of one day (2026-12-24's fields and TX numbers, `bump` added to every OI)."""
    out = []
    for name in ("臺股期貨", "小型臺指期貨", "微型臺指期貨", "電子期貨"):
        for who, v in (("自營商", (1875, 2521, 1749, 4420)), ("投信", (2283, 31, 102353, 3736)), ("外資及陸資", (50158, 51625, 6071, 105555))):
            if (name, who) != drop:
                out.append({"Date": day, "ContractCode": name, "Item": who, "TradingVolume(Long)": str(v[0]), "TradingVolume(Short)": str(v[1]),
                            "OpenInterest(Long)": str(v[2] + bump if oi is None else oi), "OpenInterest(Short)": str(v[3] if oi is None else oi)})
    return out


class OpenData(Session):
    """TWSE as above + the TAIFEX open-data endpoint answering `day` (None = down)."""
    day = None

    def get(self, url, params=None, headers=None, timeout=None):
        if url != D._TAIFEX_OPENAPI_INST:
            return super().get(url, params, headers, timeout)
        self.gets.append((url, {}))
        if self.day is None:
            raise requests.exceptions.ConnectionError(url)
        return Resp(json.dumps(self.day).encode())


def asked():
    return sum(u == D._TAIFEX_OPENAPI_INST for u, _ in s.gets)


def later(day):
    """TAIFEX serves `day` and the last ask is over _TW_CDN_RECHECK_S old."""
    s.day = day
    os.utime(D._CACHE_DIR / "taifex_open_inst" / "asked", (0, 0))


get = lambda fid="TX", end="2026-09-26": D.fetch_twfutures_institutional_public(fid, "2026-09-01", end, partial=True)


def strat(start):
    """What a strategy gets: the frame's days, or the refusal's words."""
    try:
        return list(D.fetch_twfutures_institutional_public("TX", start, "2026-09-26").index.day)
    except D.TwHistoryShort as e:
        return str(e)


fresh()
s = D._TW_PUBLIC_SESSION = OpenData()
tries = []
for _ in range(2):
    try:
        get()
        check(False, "down with nothing collected → raises")
    except D.TwPublicUnavailable:
        tries.append(asked())
check(len(tries) == 2 and tries[0] == tries[1] <= 3, f"down with nothing collected → TwPublicUnavailable; a second call does not ask again {tries}")
later(inst("20260922"))
fut = get("TXF")
check(list(fut.columns) == D._TWFUT_INST_COLUMNS and list(fut.index) == [pd.Timestamp("2026-09-22")] and fut.attrs["source"] == "TAIFEX"
      and fut.iloc[0]["foreign_net_oi"] == -99484 and fut.iloc[0]["foreign_net_deal"] == -1467 and fut.iloc[0]["dealer_net_oi"] == -2671,
      "first use: the latest day alone, TAIFEX's own net numbers, source TAIFEX")
check("資料不足" in strat("2026-09-01"), "…and a strategy is refused from the first day on this version (the history older versions kept is not read)")
n = asked()
check(len(get("MTX")) == len(get("TMF")) == 1 and asked() == n, "one request serves all three contracts")
s.day = inst("20260923", bump=10)
get()
check(asked() == n, "…and none again within _TW_CDN_RECHECK_S")
later(s.day)
check(list(get()["foreign_net_oi"]) == [-99484, -99474], "the next day is added")
later(inst("20260924", oi=0))
check(len(get()) == 2, "a day with no open interest yet (not settled) is not kept")
later(inst("20260924", drop=("臺股期貨", "投信")))
check(len(get()) == 2 and len(get("MTX")) == 3, "an investor missing: that contract's day is not kept, the others are")
later(inst("20260924", bump=20))
check(list(get().index.day) == [22, 23, 24], "…and is once it is whole")
check(list(get(end="2026-09-23").index.day) == [22, 23], "end cuts the frame")
said = strat("2026-09-01")
check("資料不足" in said and "3 個交易日" in said and "2026-09-22" in said, "a strategy asking further back than was collected: refused, never served short")
os.environ["BLAVE_UI_LANG"] = "en"
said_en = strat("2026-09-01")
del os.environ["BLAVE_UI_LANG"]
check(all("lib.data.TwHistoryShort: " + x + "\n" == ("Traceback" * 80 + "\nlib.data.TwHistoryShort: " + x + "\n")[-500:][-len(x) - 26:] for x in (said, said_en))
      and "3 trading days in a row" in said_en, "zh and en: the whole sentence and its class name fit the 500 characters an event keeps")
check(strat("2026-09-22") == [22, 23, 24], "…and served from the first day held")
check("資料不足" in strat("2026-09-21") and "資料不足" in strat("2010-01-04"), "…one trading day short, or years: refused")
s.day = None
later(None)
check(len(get()) == 3, "down later: what was collected")
D._CACHE_DIR = Path(tempfile.mkdtemp(prefix="twmkt-"))
s.day = inst("20260922")
get()
later(inst("20260924"))
check(list(get().index.day) == [24], "a trading day missed (09-23): the frame starts over, no change across the hole")
check("資料不足" in strat("2026-09-22") and strat("2026-09-24") == [24], "…a strategy that was served 09-22 is refused, not handed one row")
real, D.fetch_twmarket_index_public = D.fetch_twmarket_index_public, lambda *a: (_ for _ in ()).throw(D.TwPublicUnavailable("x"))
later(inst("20260923"))
check(list(get().index.day) == [24], "trading days not known: the newest row alone")
from manager import wait_for_bar as wfb  # noqa: E402
try:
    strat("2026-09-23")
    e = None
except D.TwCalendarUnavailable as x:
    e = x
check(e is not None and not isinstance(e, D.TwHistoryShort) and "暫時不能算" in str(e) and wfb._source_did_not_answer(e) == str(e)
      and strat("2026-09-24") == [24], "…and a strategy asking for more: its own error, transient (the next run asks again)")
check(wfb._source_did_not_answer(D.TwHistoryShort("x")) is None, "too few days is not transient")
D.fetch_twmarket_index_public = real

# a live tick of a 3-day-mean strategy holding 1.0: with the window it needs it computes; after a missed day it does not run
import lib.runner as runner  # noqa: E402
cwd, ws = os.getcwd(), Path(tempfile.mkdtemp(prefix="inst-live-"))
os.chdir(ws)
runner._REPO_ROOT = ws
state = ws / "strategies" / "inst3" / "state.json"
state.parent.mkdir(parents=True)
bars = pd.date_range("2026-09-21", "2026-09-24", freq="D")
px = pd.DataFrame({"Open": 100.0, "Close": 100.0}, index=bars)


def tick():
    state.write_text(json.dumps({"position": 1.0}))
    def fetch(hdrs):
        oi = D.fetch_twfutures_institutional_public("TX", "2026-09-22", "2026-09-26")["foreign_net_oi"]
        return px.assign(oi=oi.reindex(px.index))
    os.environ["BLAVE_MODE"] = "live"
    try:
        runner.run({"STRATEGY_NAME": "inst3", "SYMBOL": "TXF", "MARKET": "twfutures", "INTERVAL": "1d", "START": "2026-09-22",
                    "FEE": 0.0001, "MCPT": False}, fetch, lambda d: (d["oi"].rolling(3).mean() < 0).astype(float), send_telegram_fn=None)
        return "ran", json.loads(state.read_text())["position"]
    except D.TwHistoryShort:
        return "refused", json.loads(state.read_text())["position"]
    finally:
        os.environ.pop("BLAVE_MODE", None)


for days, want, label in (((22, 24), ("refused", 1.0), "09-23 missed: the tick is refused and the position stays"),
                          ((22, 23, 24), ("ran", 1.0), "all three days held: computed")):
    D._CACHE_DIR = Path(tempfile.mkdtemp(prefix="twmkt-"))
    for d in days:
        s.day = inst(f"202609{d}")
        get()
        later(s.day)
    got = tick()
    check(got == want, f"live, {label} (got {got})")
os.chdir(cwd)
check(not any("www.taifex" in u for u, _ in s.gets), "www.taifex.com.tw is never asked")
try:
    D.fetch_twfutures_institutional_public("TE", "2026-09-01", "2026-09-26")
    check(False, "unsupported id raises")
except D.TwPublicUnavailable:
    check(True, "unsupported futures id raises TwPublicUnavailable")

check(D.PUBLIC_SOURCE_EN[D._TWSE_SOURCE_ZH] == D._TWSE_SOURCE_EN
      and D.PUBLIC_SOURCE_EN[D._TAIFEX_SOURCE_ZH] == D._TAIFEX_SOURCE_EN
      and D.PUBLIC_SOURCE_EN[D._TAIFEX_OPENDATA_SOURCE_ZH] == D._TAIFEX_OPENDATA_SOURCE_EN
      and D.PUBLIC_SOURCE_EN[D._TW_PUBLIC_SOURCE_ZH] == D._TW_PUBLIC_SOURCE_EN, "each zh attribution has an en twin")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
