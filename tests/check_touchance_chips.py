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

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'FAIL' if fails else 'OK'}: {len(fails)} failing")
sys.exit(1 if fails else 0)
