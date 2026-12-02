"""fetch_kline / fetch_kline_batch take start / end as a date, datetime or Timestamp as well as
'YYYY-MM-DD' — a datetime used to die in _iter_months with `'datetime.datetime' object is not
subscriptable` before any request (desktop error report f67078d8). No network: the raw fetch and
the batch GET are stand-ins, each call gets its own empty cache dir.

Run: cd blave-agent && .venv/bin/python tests/check_kline_date_args.py
"""
import os
import socket
import sys
import tempfile
from datetime import date, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network
os.environ.pop("BLAVE_KLINE_SOURCE", None)

from pathlib import Path  # noqa: E402
import pandas as pd  # noqa: E402
from lib import data as d  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


def _bars(s, e):
    idx = pd.date_range(max(pd.Timestamp(s), pd.Timestamp("2025-01-01")),
                        min(pd.Timestamp(e), pd.Timestamp("2025-03-01")), freq="1h", inclusive="left", tz="UTC")
    return pd.DataFrame({"Open": 1.0, "High": 2.0, "Low": 0.5, "Close": 1.5, "Volume": 3.0}, index=idx)


spans = []
d._fetch_kline_raw = lambda sym, itv, s, e, hdrs, max_retries=6: (spans.append((s, e)), _bars(s, e))[1]


class _Resp:
    def __init__(self, params):
        self.params = params

    def json(self):
        b = _bars(self.params["start_date"], pd.Timestamp(self.params["end_date"]) + pd.Timedelta(days=1))
        recs = [{"time": int(t.timestamp()), "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 3.0}
                for t in b.index]
        return {"data": {sym: recs for sym in self.params["symbols"].split(",")}}


d._retry_get = lambda url, headers=None, params=None, **kw: _Resp(params)


def fresh(fn, *a):
    d._CACHE_DIR = Path(tempfile.mkdtemp(prefix="kline-date-", dir=os.environ.get("SCRATCHPAD") or None))
    try:
        return fn(*a)
    except Exception as e:  # noqa: BLE001 — the check reports what came back
        return e


ref = fresh(d.fetch_kline, "BTCUSDT", "1h", "2025-01-01", "2025-02-15", {})
check(isinstance(ref, pd.DataFrame) and len(ref) > 0, f"string dates → bars ({type(ref).__name__})")
for label, s, e in (("datetime", datetime(2025, 1, 1), datetime(2025, 2, 15)),
                    ("date", date(2025, 1, 1), date(2025, 2, 15)),
                    ("Timestamp", pd.Timestamp("2025-01-01"), pd.Timestamp("2025-02-15"))):
    got = fresh(d.fetch_kline, "BTCUSDT", "1h", s, e, {})
    check(isinstance(got, pd.DataFrame) and got.equals(ref), f"fetch_kline({label}, {label}) = the string call → "
          f"{got if isinstance(got, Exception) else len(got)}")
ref_open = fresh(d.fetch_kline, "BTCUSDT", "1h", "2025-01-01", None, {})
got_open = fresh(d.fetch_kline, "BTCUSDT", "1h", datetime(2025, 1, 1), None, {})
check(isinstance(got_open, pd.DataFrame) and got_open.equals(ref_open),
      f"fetch_kline(datetime, None) = fetch_kline('2025-01-01', None) → {type(got_open).__name__}")

bref = fresh(d.fetch_kline_batch, ["BTCUSDT", "ETHUSDT"], "1h", "2025-01-01", "2025-02-15", {})
bgot = fresh(d.fetch_kline_batch, ["BTCUSDT", "ETHUSDT"], "1h", datetime(2025, 1, 1), pd.Timestamp("2025-02-15"), {})
check(isinstance(bref, dict) and isinstance(bgot, dict) and bref.keys() == bgot.keys() and len(bref) == 2
      and all(bgot[k].equals(bref[k]) and len(bref[k]) > 0 for k in bref),
      f"fetch_kline_batch(datetime, Timestamp) = the string call → {bgot if isinstance(bgot, Exception) else sorted(bgot)}")

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
