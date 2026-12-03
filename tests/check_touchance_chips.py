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

# ── 6 history backfill (Wei 12-03: the whole up / down history) ──
class FakeClient:
    """TOUCHANCE's 1K history: `bars(symbol, start, end)` → records (50 a page by QryIndex)."""

    def __init__(self, bars):
        self.bars, self.log = bars, []

    def call(self, obj, timeout_ms=None):
        self.log.append(obj)
        p = obj.get("Param", {})
        if obj["Request"] == "GETHISDATA":
            allb = self.bars(p["Symbol"], p["StartTime"], p["EndTime"])
            i = 0 if not p["QryIndex"] else next((k + 1 for k, b in enumerate(allb) if b["QryIndex"] == p["QryIndex"]), len(allb))
            return {"Reply": "GETHISDATA", "HisData": allb[i:i + 50]}
        return {"Reply": obj["Request"], "Success": "OK"}


def day_bars(sym, start, end, hot_from=None, up=None):
    """A few bars on each UTC day in [start, end): 01:00, 05:30 (13:30 Taipei), 05:31, 07:01 (15:01 Taipei)."""
    d0 = datetime.strptime(start, "%Y%m%d%H").replace(tzinfo=UTC)
    if sym.endswith(".HOT") and hot_from and d0 < hot_from:
        return []
    u = {"HOT": "9", "202611": "1", "202612": "2"}.get(sym.split(".")[-1], "7") if up is None else up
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


NOWB = U(2026, 11, 21, 12, 0)
fresh_chips()
prog(oldest="2026-11-19", mode="cont", done=False)
clk = Clk()
bf = tq.Backfill(clock=clk, now=lambda: NOWB)
fc = FakeClient(lambda sym, a, b: day_bars(sym, a, b))
bf.step(fc, None)
check(len(fc.log) == 1 and fc.log[0]["Request"] == "SUBQUOTE" and fc.log[0]["Param"]["Symbol"] == "TC.F.TWF.FITX.HOT"
      and fc.log[0]["Param"]["StartTime"] == "2026111800" and fc.log[0]["Param"]["EndTime"] == "2026111900",
      "6 resume: progress says 2026-11-19 is done → the next request is the day before (11-18), on the continuous alias", fc.log)
check(not bf.due(clk.t) and not bf.due(clk.t + tq.HIST_GAP_S - 0.01) and bf.due(clk.t + tq.HIST_GAP_S),
      "6 rate: the next request is due only HIST_GAP_S (0.3 s) after the last")
n = 1
while bf.oldest.strftime("%Y-%m-%d") != "2026-11-18":
    clk.t += tq.HIST_GAP_S
    before = len(fc.log)
    bf.step(fc, None)
    n += 1
    if len(fc.log) - before != 1:
        break
check(len(fc.log) == n and [r["Request"] for r in fc.log] == ["SUBQUOTE", "GETHISDATA", "GETHISDATA", "UNSUBQUOTE"],
      "6 exactly one request per step: SUBQUOTE, the pages, UNSUBQUOTE", [r["Request"] for r in fc.log])
r18 = rows_of(U(2026, 11, 18).date())
check(sorted(r18) == [ep(2026, 11, 18, 1, 0), ep(2026, 11, 18, 5, 30), ep(2026, 11, 18, 7, 1)]
      and r18[ep(2026, 11, 18, 1, 0)][1:6] == [9, 1, 1, 1, 1] and r18[ep(2026, 11, 18, 1, 0)][6:10] == [None] * 4,
      "6 settlement day on the alias: each bar judged by its own series month — 13:31 (05:31 UTC) dropped, 15:01 kept; "
      "the book fields of history days are null", r18)
saved = json.load(open(tq.backfill_path()))
check(saved["oldest"] == "2026-11-18" and saved["done"] is False and saved["mode"] == "cont", "6 progress saved after each day", saved)
# a restart resumes where it stopped
bf2 = tq.Backfill(clock=clk, now=lambda: NOWB)
fc2 = FakeClient(lambda sym, a, b: day_bars(sym, a, b))
bf2.step(fc2, None)
check(fc2.log[0]["Param"]["StartTime"] == "2026111700", "6 a restarted worker resumes at the next older day (11-17)", fc2.log[0])
# the alias stops short: stitched from the month contracts by Blave's roll, and month mode from then on
fresh_chips()
prog(oldest="2026-11-19", mode="cont", done=False)
bf3 = tq.Backfill(clock=clk, now=lambda: NOWB)
fc3 = FakeClient(lambda sym, a, b: day_bars(sym, a, b, hot_from=U(2026, 11, 19)))
for _ in range(40):
    clk.t += 1
    bf3.step(fc3, "TC.F.TWF.FITX.202612")
    if bf3.oldest.strftime("%Y-%m-%d") == "2026-11-17":
        break
syms = [(r["Request"], r["Param"]["Symbol"].split(".")[-1]) for r in fc3.log]
r18 = rows_of(U(2026, 11, 18).date())
check(bf3.mode == "month" and ("SUBQUOTE", "202611") in syms and ("SUBQUOTE", "202612") in syms
      and r18.get(ep(2026, 11, 18, 5, 30), [0, 0])[1] == 1 and r18.get(ep(2026, 11, 18, 7, 1), [0, 0])[1] == 2
      and ep(2026, 11, 18, 5, 31) not in r18,
      "6 alias empty on a weekday → stitched from the two month contracts: the expiring one to 13:30, the next from 15:01 "
      "(Blave's roll), then month mode", (bf3.mode, r18))
check(("UNSUBQUOTE", "202611") in syms and ("UNSUBQUOTE", "202612") not in syms,
      "6 the live series month is never unsubscribed by the backfill")
check(json.load(open(tq.backfill_path()))["mode"] == "month", "6 month mode is kept across a restart")
# M11: HOT1 / 00 answer the instrument query OK yet give 0 bars — "OK but empty" on the alias must fall back to the
# month contracts, and the fallback is only ever TC.F.TWF.FITX.<YYYYMM> (the bare root is not the near month)
check(tq.HIST_CONT_SYMBOL == "TC.F.TWF.FITX.HOT", "6 M11: the continuous alias is TC.F.TWF.FITX.HOT")
fresh_chips()
prog(oldest="2026-11-21", mode="cont", done=False)
bf7 = tq.Backfill(clock=clk, now=lambda: NOWB)


class OkButEmpty(FakeClient):
    def call(self, obj, timeout_ms=None):
        if obj["Request"] == "QUERYINSTRUMENTINFO":
            self.log.append(obj)
            return {"Reply": "QUERYINSTRUMENTINFO", "Success": "OK"}
        return super().call(obj)


fc7 = OkButEmpty(lambda sym, a, b: [] if sym.endswith(".HOT") else day_bars(sym, a, b))
for _ in range(30):
    clk.t += 1
    bf7.step(fc7, None)
    if bf7.oldest.strftime("%Y-%m-%d") == "2026-11-20":
        break
syms7 = {r["Param"]["Symbol"] for r in fc7.log if "Param" in r}
check(bf7.mode == "month" and "TC.F.TWF.FITX.202612" in syms7 and rows_of(U(2026, 11, 20).date())
      and all(re.fullmatch(r"TC\.F\.TWF\.FITX\.(HOT|\d{6})", x) for x in syms7),
      "6 M11: alias SUBQUOTE OK but 0 bars on a weekday → month contract used, month mode; never the bare root", syms7)
src = open(os.path.join(ROOT, "lib", "touchance_quote.py"), encoding="utf-8").read()
check(tq.symbol_for("TXFL6") == "TC.F.TWF.FITX.202612" and re.search(r'return f"\{SYMBOL_ROOT\}\.\{y:04d\}\{m:02d\}"', src),
      "6 M11: month symbols are always TC.F.TWF.FITX.<YYYYMM> (symbol_for), the bare root is never built")

# the end: TOUCHANCE's first day, or 30 empty days
fresh_chips()
prog(oldest="2016-10-02", mode="month", done=False)
bf4 = tq.Backfill(clock=clk, now=lambda: NOWB)
fc4 = FakeClient(lambda sym, a, b: day_bars(sym, a, b))
for _ in range(20):
    clk.t += 1
    bf4.step(fc4, None)
check(bf4.done and json.load(open(tq.backfill_path()))["done"] is True and json.load(open(tq.backfill_path()))["oldest"] == "2016-10-01"
      and not bf4.due(clk.t + 99), "6 done at TOUCHANCE's first day (2016-10-01); nothing more is asked")
fresh_chips()
prog(oldest="2020-03-01", mode="month", done=False)
bf5 = tq.Backfill(clock=clk, now=lambda: NOWB)
fc5 = FakeClient(lambda sym, a, b: [])
for _ in range(400):
    clk.t += 1
    bf5.step(fc5, None)
    if bf5.done:
        break
check(bf5.done and bf5.oldest.strftime("%Y-%m-%d") == "2020-01-31", "6 30 calendar days with no bar → done (before the data starts)", bf5.status())
# a failing request: the day restarts, progress untouched
fresh_chips()
prog(oldest="2026-11-19", mode="cont", done=False)
bf6 = tq.Backfill(clock=clk, now=lambda: NOWB)


class Boom(FakeClient):
    def call(self, obj, timeout_ms=None):
        if obj["Request"] == "GETHISDATA":
            raise tq.Timeout("GETHISDATA")
        return super().call(obj)


try:
    bf6.step(Boom(lambda *a: []), None)
    clk.t += 1
    bf6.step(Boom(lambda *a: []), None)
    raised = False
except tq.Timeout:
    raised = True
fc6 = FakeClient(lambda sym, a, b: day_bars(sym, a, b))
bf6.step(fc6, None)
check(raised and json.load(open(tq.backfill_path()))["oldest"] == "2026-11-19" and fc6.log[0]["Request"] == "SUBQUOTE"
      and fc6.log[0]["Param"]["StartTime"] == "2026111800", "6 a timeout goes to the caller; the day starts over, progress untouched")
# the reader says how far it got
r = d.fetch_twfutures_touchance_chips()
check(r.attrs.get("history_from") == "2026-11-19" and r.attrs.get("history_complete") is False,
      "6 lib: attrs history_from / history_complete from the progress file", r.attrs)
prog(oldest="2016-10-01", mode="month", done=True)
check(d.fetch_twfutures_touchance_chips().attrs.get("history_complete") is True, "6 lib: history_complete once it reached the start")

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'FAIL' if fails else 'OK'}: {len(fails)} failing")
sys.exit(1 if fails else 0)
