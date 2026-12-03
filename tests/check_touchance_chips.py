"""達錢 TOUCHANCE chips (spec touchance-live-tail-2026-12-03 › 籌碼, Wei 12-03): the 1K bar's up / down split and the
REALTIME book totals, written per minute by lib/touchance_quote and read by lib/data.fetch_twfutures_touchance_chips.
Offline, invented numbers in TOUCHANCE's shape (never real TOUCHANCE or Blave data).

  1 flow: the five 1K fields go with the bars the cache keeps — volume-0, forming, closing-match bars dropped the same
    way; an unreadable field is None, a bar with none of the five is left out
  2 book: the minute's last push; a push resent (same PreciseTime and values) never overwrites a newer one; another
    symbol or an unreadable field is skipped; a minute closes only once the clock passed it
  3 book minutes: only those the cache has room for; the session label (day / night, early hours = the day before)
  4 the files: one per UTC day, flow and book merged per minute, a later write never wipes the other half
  5 the reader: no files → empty frame with the columns; NaN where a field is missing; per-session deltas restart at
    every session open (and on a total that went down), skip minutes with no push; start / end; the column order is
    lib/touchance_quote's

Run: cd blave-agent && .venv/bin/python tests/check_touchance_chips.py
"""
import json
import math
import os
import re
import shutil
import socket
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError("no network in this test"))

from lib import touchance_quote as tq, data as d, president_contracts as pc  # noqa: E402

TMP = tempfile.mkdtemp(prefix="touchance-chips-")
tq.STATE = os.path.join(TMP, "state")
d._STATE_DIR = Path(TMP) / "state"
UTC, TPE = timezone.utc, pc.TAIPEI
fails = []


def check(cond, msg, detail=None):
    print(("PASS  " if cond else "FAIL  ") + msg + ("" if cond or detail is None else f"\n      {detail}"))
    if not cond:
        fails.append(msg)


def U(*a):
    return datetime(*a, tzinfo=UTC)


def ep(*a):
    return int(U(*a).timestamp())


def rec(t, v="10", up="6", dn="3", un="1", ut="4", dt="2", **extra):
    r = {"Date": "20261124", "Time": t, "Open": "100", "High": "101", "Low": "99", "Close": "100", "Volume": v,
         "UpVolume": up, "DownVolume": dn, "UnchVolume": un, "UpTick": ut, "DownTick": dt}
    r.update(extra)
    return {k: v for k, v in r.items() if v is not None}


PID = "TXFL6"   # 2026-11-24: the December contract is the series month
NOW = U(2026, 11, 24, 3, 0)

# ── 1 flow ──
f = tq.flow_items([rec("20000"), rec("20100", v="0", up="0", dn="0", un="0"), rec("20200", up="x"),
                   rec("20300", up=None, dn=None, un=None, ut=None, dt=None), rec("54600"), rec("30000")], PID, U(2026, 11, 24, 2, 59, 58))
check(f == {ep(2026, 11, 24, 2, 0): [6, 3, 1, 4, 2], ep(2026, 11, 24, 2, 2): [None, 3, 1, 4, 2]},
      "1 flow: the five fields by END label; volume-0 bar dropped (like the bars), unreadable field None, a bar with "
      "none of the five left out, closing-match (13:46) and forming (03:00 at 02:59:58) bars dropped", f)
check(tq.FLOW_KEYS == ("UpVolume", "DownVolume", "UnchVolume", "UpTick", "DownTick")
      and tq.BOOK_KEYS == ("TotalBidCount", "TotalBidVolume", "TotalAskCount", "TotalAskVolume"),
      "1 only the agreed fields: the five 1K fields and the four book totals (no depth, no buy/sell flag, no OI)")
SRC = open(os.path.join(ROOT, "lib", "touchance_quote.py"), encoding="utf-8").read()
check(not any(k in SRC for k in ('"FlagOfBuySell"', '"OpenInterest"', '"Bid1"', '"BidVolume"', '"BidSize"')),
      "1 the worker never reads FlagOfBuySell, OpenInterest, depth or BidSize")


# ── 2 book ──
def q(bc, bv, ac, av, pt, sym="TC.F.TWF.FITX.202612"):
    return {"Symbol": sym, "TotalBidCount": str(bc), "TotalBidVolume": str(bv), "TotalAskCount": str(ac),
            "TotalAskVolume": str(av), "PreciseTime": pt}


b = tq.Book()
b.symbol = "TC.F.TWF.FITX.202612"
t0 = U(2026, 11, 24, 2, 0, 5)
b.on_quote(q(10, 20, 30, 40, "020005000"), t0)
b.on_quote(q(11, 21, 31, 41, "020030000"), t0 + timedelta(seconds=25))
b.on_quote(q(10, 20, 30, 40, "020005000"), t0 + timedelta(seconds=40))   # TOUCHANCE resends the old push
b.on_quote(q(99, 99, 99, 99, "020045000", sym="TC.F.TWF.FITX.202701"), t0 + timedelta(seconds=45))
b.on_quote({"Symbol": "TC.F.TWF.FITX.202612", "TotalBidCount": "", "PreciseTime": "020050000"}, t0 + timedelta(seconds=50))
check(b.take(U(2026, 11, 24, 2, 0, 59)) == [], "2 the minute is not closed before its end")
got = b.take(U(2026, 11, 24, 2, 1, 0))
check(got == [(U(2026, 11, 24, 2, 0), [11, 21, 31, 41])],
      "2 the minute's last push wins; the old push resent after it is dropped (dedup); another symbol and an unreadable "
      "push are skipped", got)
b.on_quote(q(12, 22, 32, 42, "020110000"), U(2026, 11, 24, 2, 1, 10))
b.on_quote(q(13, 23, 33, 43, "020210000"), U(2026, 11, 24, 2, 2, 10))
check(b.take(U(2026, 11, 24, 2, 2, 30)) == [(U(2026, 11, 24, 2, 1), [12, 22, 32, 42])],
      "2 a push in the next minute closes the previous one")

# ── 3 book minutes ──
closed = [(U(2026, 11, 24, 0, 45), [1, 1, 1, 1]), (U(2026, 11, 24, 5, 44), [2, 2, 2, 2]), (U(2026, 11, 24, 5, 45), [3, 3, 3, 3]),
          (U(2026, 11, 24, 7, 0), [4, 4, 4, 4]), (U(2026, 11, 24, 16, 30), [5, 5, 5, 5]), (U(2026, 11, 24, 21, 30), [6, 6, 6, 6])]
bi = tq.book_items(closed, PID)
check(bi == {ep(2026, 11, 24, 0, 46): ([1, 1, 1, 1], "20261124D"), ep(2026, 11, 24, 5, 45): ([2, 2, 2, 2], "20261124D"),
             ep(2026, 11, 24, 7, 1): ([4, 4, 4, 4], "20261124N"), ep(2026, 11, 24, 16, 31): ([5, 5, 5, 5], "20261124N")},
      "3 book minutes: 08:46 / 13:45 day, 15:01 night, 00:31 Taipei is the night that opened the day before; the closing "
      "match (13:46) and 05:31 (no session) dropped", bi)
check(tq.book_items([(U(2026, 12, 16, 5, 31), [1, 1, 1, 1])], PID) == {}, "3 settlement day 13:31+ of the expiring month dropped")

# ── 4 files ──
tq.write_chips(flow={ep(2026, 11, 24, 2, 0): [6, 3, 1, 4, 2]})
tq.write_chips(book={ep(2026, 11, 24, 2, 0): ([11, 21, 31, 41], "20261124D")})
tq.write_chips(flow={ep(2026, 11, 24, 2, 0): [7, 2, 1, 5, 1]})
doc = json.load(open(tq.chip_path(U(2026, 11, 24).date()), encoding="utf-8"))
check(doc["rows"] == [[ep(2026, 11, 24, 2, 0), 7, 2, 1, 5, 1, 11, 21, 31, 41, "20261124D"]]
      and doc["columns"] == ["ts"] + list(tq.CHIP_COLUMNS),
      "4 one row per minute: flow and book merged; a later flow write keeps the book half", doc)

# ── 5 reader ──
shutil.rmtree(os.path.join(tq.STATE, "touchance_chips_TXF"))
e = d.fetch_twfutures_touchance_chips()
check(e.empty and list(e.columns) == list(d._TOUCHANCE_CHIP_COLUMNS) + [c + "_delta" for c in d._TOUCHANCE_BOOK]
      and e.attrs.get("source") == "TOUCHANCE", "5 no files → an empty frame with the columns (no crash, no request)")
check(tuple(d._TOUCHANCE_CHIP_COLUMNS) == tq.CHIP_COLUMNS, "5 lib/data's column order = lib/touchance_quote.CHIP_COLUMNS")
# night (11-23 N) ends 05:00 Taipei 11-24 = 21:00 UTC 11-23; day session 11-24 opens 08:45
tq.write_chips(book={ep(2026, 11, 23, 20, 59): ([900, 900, 900, 900], "20261123N"),
                     ep(2026, 11, 23, 21, 0): ([950, 960, 970, 980], "20261123N"),
                     ep(2026, 11, 24, 0, 46): ([5, 6, 7, 8], "20261124D"),
                     ep(2026, 11, 24, 0, 47): ([9, 10, 11, 12], "20261124D"),
                     ep(2026, 11, 24, 0, 49): ([12, 14, 16, 18], "20261124D"),
                     ep(2026, 11, 24, 0, 50): ([3, 3, 3, 3], "20261124D")},
               flow={ep(2026, 11, 24, 0, 48): [6, 3, 1, 4, 2]})
r = d.fetch_twfutures_touchance_chips()
D = r["total_bid_count_delta"].tolist()
check(D[:2] == [900, 50] and D[2] == 5 and D[3] == 4 and math.isnan(D[4]) and D[5] == 3 and D[6] == 3,
      "5 deltas per session: the day's first minute is its total (not 5 − 950), a minute with no push stays NaN and the "
      "next one is measured from the last known total (12 − 9), a total that went down restarts (3)", D)
check(math.isnan(r.loc["2026-11-24 00:48", "total_bid_count"]) and r.loc["2026-11-24 00:48", "up_volume"] == 6
      and math.isnan(r.loc["2026-11-24 00:46", "up_volume"]) and r.index.name == "time" and r.index.tz is None,
      "5 NaN where a field was not sent; naive UTC END labels like fetch_twfutures_ohlcv")
check(len(d.fetch_twfutures_touchance_chips("2026-11-24", "2026-11-24")) == 5
      and len(d.fetch_twfutures_touchance_chips(None, "2026-11-23")) == 2, "5 start / end are UTC days, inclusive")
# a session that opens above where the last one closed: still its own total, not the difference
shutil.rmtree(os.path.join(tq.STATE, "touchance_chips_TXF"))
tq.write_chips(book={ep(2026, 11, 24, 5, 45): ([100, 100, 100, 100], "20261124D"),
                     ep(2026, 11, 24, 7, 1): ([150, 160, 170, 180], "20261124N")})
D2 = d.fetch_twfutures_touchance_chips()["total_ask_volume_delta"].tolist()
check(D2 == [100, 180], "5 the night's first minute is its own total even when it is above the day's last (180, not 80)", D2)
tq.write_chips(book={ep(2026, 11, 23, 20, 59): ([900, 900, 900, 900], "20261123N"), ep(2026, 11, 23, 21, 0): ([950, 960, 970, 980], "20261123N"),
                     ep(2026, 11, 24, 0, 46): ([5, 6, 7, 8], "20261124D"), ep(2026, 11, 24, 0, 47): ([9, 10, 11, 12], "20261124D"),
                     ep(2026, 11, 24, 0, 49): ([12, 14, 16, 18], "20261124D"), ep(2026, 11, 24, 0, 50): ([3, 3, 3, 3], "20261124D")},
               flow={ep(2026, 11, 24, 0, 48): [6, 3, 1, 4, 2]})
with open(tq.chip_path(U(2026, 11, 25).date()), "w", encoding="utf-8") as fh:
    fh.write("{not json")
check(len(d.fetch_twfutures_touchance_chips()) == 9, "5 an unreadable day file is skipped, never fatal")

# ── 6 history backfill (Wei 12-03: the whole up / down history; audit 12-03 M1–M6) ──
class FakeClient:
    """TOUCHANCE's 1K history: `bars(symbol, start, end)` → records (50 a page by QryIndex), or None = refuse."""

    def __init__(self, bars, empty_first=0):
        self.bars, self.log, self.empty_first, self.served = bars, [], empty_first, {}

    def call(self, obj, timeout_ms=None):
        self.log.append(obj)
        p = obj.get("Param", {})
        if obj["Request"] == "SUBQUOTE" and self.bars(p["Symbol"], p["StartTime"], p["EndTime"]) is None:
            return {"Reply": "SUBQUOTE", "Success": "Fail", "ErrMsg": "refused"}
        if obj["Request"] == "GETHISDATA":
            key = (p["Symbol"], p["StartTime"])
            self.served[key] = self.served.get(key, 0) + 1
            if self.served[key] <= self.empty_first:   # TOUCHANCE still loading an old range: empty first pages
                return {"Reply": "GETHISDATA", "HisData": []}
            allb = self.bars(p["Symbol"], p["StartTime"], p["EndTime"]) or []
            i = 0 if not p["QryIndex"] else next((k + 1 for k, b in enumerate(allb) if b["QryIndex"] == p["QryIndex"]), len(allb))
            return {"Reply": "GETHISDATA", "HisData": allb[i:i + 50]}
        return {"Reply": obj["Request"], "Success": "OK"}


def day_bars(sym, start, end, hot_from=None, up=None):
    """A few bars on each UTC day in [start, end): 01:00, 05:30 (13:30 Taipei), 05:31, 07:01 (15:01 Taipei)."""
    d0 = datetime.strptime(start, "%Y%m%d%H").replace(tzinfo=UTC)
    if sym.endswith(".HOT") and hot_from and d0 < hot_from:
        return []
    suf = sym.split(".")[-1]
    u = up or ("9" if suf == "HOT" else str(int(suf[-2:])))   # a month contract's UpVolume = its month number
    out = []
    for k, (h, mi) in enumerate(((1, 0), (5, 30), (5, 31), (7, 1))):
        t = d0 + timedelta(hours=h, minutes=mi)
        out.append({"Date": t.strftime("%Y%m%d"), "Time": str(int(t.strftime("%H%M%S"))), "Open": "1", "High": "1", "Low": "1",
                    "Close": "1", "Volume": "5", "UpVolume": u, "DownVolume": "1", "UnchVolume": "1", "UpTick": "1", "DownTick": "1",
                    "QryIndex": str(k)})
    return out


def fresh_chips():
    shutil.rmtree(os.path.join(tq.STATE, "touchance_chips_TXF"), ignore_errors=True)


def prog(**kw):
    os.makedirs(os.path.dirname(tq.backfill_path()), exist_ok=True)
    json.dump(kw, open(tq.backfill_path(), "w"))


def saved():
    return json.load(open(tq.backfill_path()))


def rows_of(day):
    try:
        return {r[0]: r for r in json.load(open(tq.chip_path(day), encoding="utf-8"))["rows"]}
    except OSError:
        return {}


class Clk:
    def __init__(self):
        self.t = 5000.0

    def __call__(self):
        return self.t


def run_until(bf, fc, pred, n=400):
    for _ in range(n):
        if pred():
            return True
        clk.t = max(clk.t, bf.next_at)
        bf.step(fc)
    return pred()


clk = Clk()
NOWB = U(2026, 11, 21, 12, 0)
fresh_chips()
prog(oldest="2026-11-19", newest="2026-11-20", mode="cont", done=False)
bf = tq.Backfill(clock=clk, now=lambda: NOWB)
fc = FakeClient(lambda sym, a, b: day_bars(sym, a, b))
bf.step(fc)
check(len(fc.log) == 1 and fc.log[0]["Request"] == "SUBQUOTE" and fc.log[0]["Param"]["Symbol"] == "TC.F.TWF.FITX.HOT"
      and fc.log[0]["Param"]["StartTime"] == "2026111800",
      "6 resume: oldest 11-19 / newest 11-20 (= yesterday) → the next request is 11-18 on the HOT alias", fc.log)
check(not bf.due(clk.t + tq.HIST_GAP_S - 0.01) and bf.due(clk.t + tq.HIST_GAP_S), "6 rate: the next request is due HIST_GAP_S (0.3 s) later")
run_until(bf, fc, lambda: bf.oldest.strftime("%Y-%m-%d") == "2026-11-18")
check([r["Request"] for r in fc.log] == ["SUBQUOTE", "GETHISDATA", "GETHISDATA", "UNSUBQUOTE"],
      "6 one request per step: SUBQUOTE, the pages, UNSUBQUOTE", [r["Request"] for r in fc.log])
r18 = rows_of(U(2026, 11, 18).date())
check(sorted(r18) == [ep(2026, 11, 18, 1, 0), ep(2026, 11, 18, 5, 30), ep(2026, 11, 18, 7, 1)] and r18[ep(2026, 11, 18, 1, 0)][6:10] == [None] * 4,
      "6 settlement day on the alias: 13:31 dropped, 15:01 kept, book fields null", r18)
check(saved()["oldest"] == "2026-11-18" and saved()["newest"] == "2026-11-20", "6 progress saved after each day (oldest / newest)")

# M1: any year — 2016, 2019, 2023 (2023-11-15 a settlement day) all write rows, cut by that year's roll
for y, mth, dd in ((2016, 10, 5), (2019, 6, 4), (2023, 11, 15)):
    fresh_chips()
    nxt = U(y, mth, dd) + timedelta(days=1)
    prog(oldest=nxt.strftime("%Y-%m-%d"), newest="2026-11-20", mode="cont", done=False)
    b1 = tq.Backfill(clock=clk, now=lambda: NOWB)
    f1 = FakeClient(lambda sym, a, b: day_bars(sym, a, b))
    run_until(b1, f1, lambda: b1.oldest == U(y, mth, dd))
    rr = rows_of(U(y, mth, dd).date())
    want = [ep(y, mth, dd, 1, 0), ep(y, mth, dd, 5, 30), ep(y, mth, dd, 7, 1)] if (y, mth, dd) == (2023, 11, 15) \
        else [ep(y, mth, dd, 1, 0), ep(y, mth, dd, 5, 30), ep(y, mth, dd, 5, 31), ep(y, mth, dd, 7, 1)]
    check(sorted(rr) == want and all(r[1] == 9 for r in rr.values()) and not any(x["Param"]["Symbol"][-6:].isdigit() for x in f1.log if "Param" in x),
          f"6 M1: {y}-{mth:02d}-{dd:02d} writes its rows from HOT itself (series month from the time, not a one-digit code; no "
          "fallback to month contracts needed)", (sorted(rr), [r[1] for r in rr.values()]))
check(tq.day_months(U(2016, 10, 19).date()) == [(2016, 10), (2016, 11)] and tq.symbol_ym((2016, 11)) == "TC.F.TWF.FITX.201611",
      "6 M1: month contracts of a 2016 roll day are 201610 / 201611")

# M3: an empty first page is retried 3 times, 2 s apart, before the day counts as empty
fresh_chips()
prog(oldest="2026-11-19", newest="2026-11-20", mode="cont", done=False)
b3 = tq.Backfill(clock=clk, now=lambda: NOWB)
f3 = FakeClient(lambda sym, a, b: day_bars(sym, a, b), empty_first=2)
gaps = []
for _ in range(12):
    t0 = clk.t
    clk.t = max(clk.t, b3.next_at)
    b3.step(f3)
    gaps.append(round(b3.next_at - clk.t, 2))
    if b3.oldest.strftime("%Y-%m-%d") == "2026-11-18":
        break
check(rows_of(U(2026, 11, 18).date()) and b3.mode == "cont" and gaps[1] == 2.0 and gaps[2] == 2.0 and b3.empty_run == 0,
      "6 M3: two empty first pages (TOUCHANCE loading) are retried 2 s apart; the day's bars arrive, alias kept, not empty", (gaps, b3.mode))
# refused / failed / unwritten are failures: retried later, day not marked, no exception to the caller
fresh_chips()
prog(oldest="2026-11-19", newest="2026-11-20", mode="cont", done=False)
b4 = tq.Backfill(clock=clk, now=lambda: NOWB)
f4 = FakeClient(lambda sym, a, b: None)
clk.t = b4.next_at
b4.step(f4)
check(saved()["oldest"] == "2026-11-19" and b4.empty_run == 0 and b4.next_at - clk.t == tq.HIST_RETRY_S[0],
      "6 M3: SUBQUOTE refused → a failure: no exception, day not marked empty, retry after 60 s", (b4.status(), b4.next_at - clk.t))
clk.t = b4.next_at
b4.step(f4)
check(b4.next_at - clk.t == tq.HIST_RETRY_S[1], "6 M2: failures back off (60 → 120 s)")


class BadPage(FakeClient):
    def call(self, obj, timeout_ms=None):
        if obj["Request"] == "GETHISDATA":
            self.log.append(obj)
            return {"Reply": "GETHISDATA", "Success": "Fail"}
        return super().call(obj)


class Boom(FakeClient):
    def call(self, obj, timeout_ms=None):
        if obj["Request"] == "GETHISDATA":
            raise tq.Timeout("GETHISDATA")
        return super().call(obj)


class Junk(FakeClient):
    def call(self, obj, timeout_ms=None):
        if obj["Request"] == "GETHISDATA":
            raise ValueError("reply has no JSON")
        return super().call(obj)


for cls, what in ((BadPage, "GETHISDATA Success≠OK"), (Boom, "a timeout"), (Junk, "an unreadable reply")):
    fresh_chips()
    prog(oldest="2026-11-19", newest="2026-11-20", mode="cont", done=False)
    b5 = tq.Backfill(clock=clk, now=lambda: NOWB)
    f5 = cls(lambda sym, a, b: day_bars(sym, a, b))
    for _ in range(3):
        clk.t = max(clk.t, b5.next_at)
        b5.step(f5)
        if b5.fails:
            break
    check(saved()["oldest"] == "2026-11-19" and b5.empty_run == 0 and b5.next_at - clk.t >= 60,
          f"6 M2/M3: {what} is caught inside the backfill (never reaches the live loop), day untouched, paused", b5.status())
fresh_chips()
prog(oldest="2026-11-19", newest="2026-11-20", mode="cont", done=False)
bb = tq.Backfill(clock=clk, now=lambda: NOWB)
fb_ = Boom(lambda sym, a, b: day_bars(sym, a, b))
delays = []
for _ in range(6):
    clk.t = max(clk.t, bb.next_at)
    f0 = bb.fails
    bb.step(fb_)
    if bb.fails > f0:
        delays.append(round(bb.next_at - clk.t))
check(delays[:3] == [60, 120, 300], "6 M2: a day that keeps failing backs off 60 → 120 → 300 s (a good SUBQUOTE in between does not reset it)", delays)
real_write = tq.write_chips
tq.write_chips = lambda **kw: False
fresh_chips()
prog(oldest="2026-11-19", newest="2026-11-20", mode="cont", done=False)
b6 = tq.Backfill(clock=clk, now=lambda: NOWB)
run_until(b6, FakeClient(lambda sym, a, b: day_bars(sym, a, b)), lambda: b6.fails > 0, n=10)
tq.write_chips = real_write
check(saved()["oldest"] == "2026-11-19" and b6.fails > 0, "6 M3: a chips file not written is a failure — oldest does not move")
# a day failing HIST_DAY_FAILS times is listed in `failed` (a gap), passed over and retried at the next start
fresh_chips()
prog(oldest="2026-11-19", newest="2026-11-20", mode="cont", done=False)
b7 = tq.Backfill(clock=clk, now=lambda: NOWB)
f7 = Boom(lambda sym, a, b: day_bars(sym, a, b))
run_until(b7, f7, lambda: b7.oldest.strftime("%Y-%m-%d") == "2026-11-18", n=40)
check(saved()["failed"] == ["2026-11-18"] and saved()["oldest"] == "2026-11-18",
      "6 M3: a day failing 5 times in a row is listed in failed and passed over", saved())
# N1: the poisoned day is not tried again in this run — the next older day is written right after it
class Poison(FakeClient):
    def call(self, obj, timeout_ms=None):
        if obj["Request"] == "GETHISDATA" and obj["Param"]["StartTime"] == "2026111800":
            raise tq.Timeout("GETHISDATA")
        return super().call(obj)


fresh_chips()
prog(oldest="2026-11-19", newest="2026-11-20", mode="cont", done=False)
b7b = tq.Backfill(clock=clk, now=lambda: NOWB)
f7b = Poison(lambda sym, a, b: day_bars(sym, a, b))
run_until(b7b, f7b, lambda: b7b.oldest.strftime("%Y-%m-%d") == "2026-11-16", n=200)
starts7 = [r["Param"]["StartTime"][:8] for r in f7b.log if r["Request"] == "SUBQUOTE"]
check(rows_of(U(2026, 11, 17).date()) and rows_of(U(2026, 11, 16).date()) and starts7.count("20261118") == tq.HIST_DAY_FAILS
      and saved()["failed"] == ["2026-11-18"],
      "6 N1: after the poisoned day (11-18) is passed over, 11-17 and 11-16 are written in the same run; 11-18 tried 5 times, no more", starts7[-6:])
# …and the run does not come back to it: gap 11-18 (poisoned) .. 11-20 with nothing older left
prog(oldest="2016-10-01", newest="2026-11-17", mode="cont", done=True)
b7c = tq.Backfill(clock=clk, now=lambda: NOWB)
f7c = Poison(lambda sym, a, b: day_bars(sym, a, b))
run_until(b7c, f7c, lambda: not b7c.pending(), n=200)
for _ in range(30):
    clk.t = max(clk.t, b7c.next_at)
    if b7c.due(clk.t):
        b7c.step(f7c)
starts7c = [r["Param"]["StartTime"][:8] for r in f7c.log if r["Request"] == "SUBQUOTE"]
check(not b7c.pending() and starts7c.count("20261118") == tq.HIST_DAY_FAILS and "20261120" in starts7c and saved()["newest"] == "2026-11-20",
      "6 N1: the gap goes on past the poisoned day (11-19, 11-20) and this run never asks 11-18 again", starts7c)
# the next start retries it — after the older days (done here, so at once)
prog(oldest="2016-10-01", newest="2026-11-20", mode="cont", done=True, failed=["2026-11-18"])
b8 = tq.Backfill(clock=clk, now=lambda: NOWB)
f8 = FakeClient(lambda sym, a, b: day_bars(sym, a, b))
check(b8.pending(), "6 N1: a new run has the failed day pending again")
run_until(b8, f8, lambda: not b8.failed, n=20)
check(f8.log[0]["Param"]["StartTime"] == "2026111800" and saved()["failed"] == [] and rows_of(U(2026, 11, 18).date()) and not b8.pending(),
      "6 N1: the next start retries the failed day (last in the order), it leaves the list once done")
# P3: a progress file from before `newest` (done=True, no newest) is treated as a gap to fill
prog(oldest="2026-11-17", mode="cont", done=True)
b8b = tq.Backfill(clock=clk, now=lambda: NOWB)
f8b = FakeClient(lambda sym, a, b: day_bars(sym, a, b))
clk.t = b8b.next_at
b8b.step(f8b)
check(b8b.pending() and b8b.done is False and b8b.newest.strftime("%Y-%m-%d") == "2026-11-17"
      and f8b.log[0]["Param"]["StartTime"] == "2026111800",
      "6 P3: an old progress file (done, no newest) → not done, the days above its oldest are filled first", (b8b.status(), f8b.log[:1]))

# M3: one alias-empty weekday does not switch modes; HIST_MODE_SWITCH weekdays in a row with month data do
fresh_chips()
prog(oldest="2026-11-20", newest="2026-11-20", mode="cont", done=False)
b9 = tq.Backfill(clock=clk, now=lambda: NOWB)
f9 = FakeClient(lambda sym, a, b: day_bars(sym, a, b, hot_from=U(2026, 11, 20)))   # HOT empty from 11-19 down
run_until(b9, f9, lambda: b9.oldest.strftime("%Y-%m-%d") == "2026-11-19")
r19 = rows_of(U(2026, 11, 19).date())
check(b9.mode == "cont" and r19 and r19[ep(2026, 11, 19, 1, 0)][1] == 12,
      "6 M3: one weekday the alias is empty: that day from the month contract (201612 → UpVolume 12), still cont mode", (b9.mode, r19))
run_until(b9, f9, lambda: b9.oldest.strftime("%Y-%m-%d") == "2026-11-17")
check(b9.mode == "month" and saved()["mode"] == "month", "6 M3: three weekdays in a row → month mode (kept across a restart)")
syms9 = {r["Param"]["Symbol"] for r in f9.log if "Param" in r}
check(all(re.fullmatch(r"TC\.F\.TWF\.FITX\.(HOT|\d{6})", x) for x in syms9) and "TC.F.TWF.FITX.202611" in syms9,
      "6 M11: never the bare root; the 2026-11-18 roll day asked both months", syms9)
# M6: the month the live feed uses right now is never unsubscribed — judged at each UNSUBQUOTE
fresh_chips()
prog(oldest="2026-11-21", newest="2026-11-21", mode="month", done=False)
live = {"syms": set()}
b10 = tq.Backfill(clock=clk, now=lambda: NOWB, live_symbols=lambda: live["syms"])
f10 = FakeClient(lambda sym, a, b: day_bars(sym, a, b))
clk.t = b10.next_at
b10.step(f10)                       # SUBQUOTE 202612 while the live feed has nothing yet
live["syms"] = {"TC.F.TWF.FITX.202612"}   # …the live feed subscribes it meanwhile
run_until(b10, f10, lambda: b10.oldest.strftime("%Y-%m-%d") == "2026-11-20")
check(("UNSUBQUOTE", "TC.F.TWF.FITX.202612") not in [(r["Request"], r["Param"]["Symbol"]) for r in f10.log],
      "6 M6: the live month is judged right before UNSUBQUOTE (it became live after the backfill started): not unsubscribed")

# M4: a computer off for days — the gap above `newest` is filled first, oldest first, newest moves up contiguously
fresh_chips()
prog(oldest="2026-11-10", newest="2026-11-16", mode="cont", done=True)
b11 = tq.Backfill(clock=clk, now=lambda: NOWB)
check(b11.pending(), "6 M4: done, but newest (11-16) is behind yesterday (11-20) → still pending")
f11 = FakeClient(lambda sym, a, b: day_bars(sym, a, b))
run_until(b11, f11, lambda: b11.newest.strftime("%Y-%m-%d") == "2026-11-20")
starts = [r["Param"]["StartTime"][:8] for r in f11.log if r["Request"] == "SUBQUOTE"]
check(starts[:4] == ["20261117", "20261118", "20261119", "20261120"] and not b11.pending(),
      "6 M4: the gap 11-17..11-20 is filled first, oldest first; nothing pending after", starts)
# the end: TOUCHANCE's first day, or 30 confirmed-empty days
fresh_chips()
prog(oldest="2016-10-02", newest="2026-11-20", mode="month", done=False)
b12 = tq.Backfill(clock=clk, now=lambda: NOWB)
run_until(b12, FakeClient(lambda sym, a, b: day_bars(sym, a, b)), lambda: b12.done, n=20)
check(b12.done and saved()["oldest"] == "2016-10-01" and rows_of(U(2016, 10, 1).date()), "6 done at 2016-10-01 (and that day's rows written)")
fresh_chips()
prog(oldest="2020-03-01", newest="2026-11-20", mode="month", done=False)
b13 = tq.Backfill(clock=clk, now=lambda: NOWB)
run_until(b13, FakeClient(lambda sym, a, b: []), lambda: b13.done, n=600)
check(b13.done and b13.oldest.strftime("%Y-%m-%d") == "2020-01-31" and "2020-02-28" in saved()["empty_weekdays"],
      "6 30 confirmed-empty days → done; empty weekdays recorded (not gaps)", b13.status())

# the reader: coverage, gaps, history_complete
fresh_chips()
tq.write_chips(flow={ep(2026, 11, d_, 1, 0): [1, 1, 1, 1, 1] for d_ in (16, 17, 19, 20)})
prog(oldest="2026-11-16", newest="2026-11-20", mode="cont", done=True, empty_weekdays=[], failed=[])
r = d.fetch_twfutures_touchance_chips("2026-11-01")
check(r.attrs["covered_from"] == "2026-11-16" and r.attrs["covered_to"] == "2026-11-20" and "2026-11-18" in r.attrs["gaps"]
      and r.attrs["history_complete"] is False, "6 M4 lib: covered range, gaps (11-18 has no file), not complete", r.attrs)
prog(oldest="2026-11-16", newest="2026-11-20", mode="cont", done=True, empty_weekdays=["2026-11-18"], failed=[])
d._touchance_today = None
r = d.fetch_twfutures_touchance_chips("2026-11-01")
tail_gaps = [g for g in r.attrs["gaps"] if g > "2026-11-20"]
check("2026-11-18" not in r.attrs["gaps"] and tail_gaps and r.attrs["history_complete"] is False,
      "6 M4 lib: a confirmed-empty weekday is no gap; weekdays after newest up to yesterday are gaps (worker not caught up)", r.attrs)

# M5: the reader's peak memory — file by file into float32 vs the old list-of-lists into float64
import tracemalloc  # noqa: E402
import pandas as pd  # noqa: E402
fresh_chips()
base_day = U(2026, 9, 1)
for k in range(40):
    dd = base_day + timedelta(days=k)
    tq.write_chips(flow={int((dd + timedelta(minutes=m)).timestamp()): [m, m, 1, 2, 3] for m in range(1, 1141)})


def old_way():
    rows = []
    for n in sorted(os.listdir(os.path.join(tq.STATE, "touchance_chips_TXF"))):
        if n.endswith(".json") and not n.startswith("_"):
            rows += json.load(open(os.path.join(tq.STATE, "touchance_chips_TXF", n)))["rows"]
    df = pd.DataFrame(rows, columns=["ts"] + list(tq.CHIP_COLUMNS))
    return df.apply(pd.to_numeric, errors="coerce")


tracemalloc.start()
a = old_way()
peak_old = tracemalloc.get_traced_memory()[1]
del a
tracemalloc.stop()
tracemalloc.start()
b_ = d.fetch_twfutures_touchance_chips("2026-09-01")
peak_new = tracemalloc.get_traced_memory()[1]
tracemalloc.stop()
check(len(b_) == 40 * 1140 and b_["up_volume"].dtype == "float32" and peak_new < 0.6 * peak_old,
      f"6 M5: 45,600 rows read file by file into float32 — peak {peak_new / 1e6:.0f} MB vs {peak_old / 1e6:.0f} MB the old way")
check(len(d.fetch_twfutures_touchance_chips()) == 40 * 1140 and len(d.fetch_twfutures_touchance_chips(None, "2026-09-10")) == 10 * 1140,
      "6 M5: start=None reads the last 365 days only; end still cuts")
tq.write_chips(flow={ep(2024, 1, 3, 1, 0): [1, 1, 1, 1, 1]})
check(len(d.fetch_twfutures_touchance_chips()) == 40 * 1140 and len(d.fetch_twfutures_touchance_chips("2016-10-01")) == 40 * 1140 + 1,
      "6 M5: a day older than a year is read only when start asks for it")

# P2: the progress file and the chips files are flushed to disk before the replace
fs_calls = []
real_fsync = os.fsync
os.fsync = lambda fd: (fs_calls.append(fd), real_fsync(fd))[1]
tq.write_chips(book={ep(2026, 11, 24, 2, 1): ([1, 2, 3, 4], "20261124D")})
b14 = tq.Backfill(clock=clk, now=lambda: NOWB)
b14._save()
os.fsync = real_fsync
check(len(fs_calls) == 2, "6 P2: chips file and progress file are fsynced", fs_calls)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'FAIL' if fails else 'OK'}: {len(fails)} failing")
sys.exit(1 if fails else 0)
