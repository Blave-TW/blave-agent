"""lib.strategy.session_bars / on_minutes: TXF bars cut from the session open, as MultiCharts cuts them.

A chart's 60-minute bar runs 08:45–09:45; lib.data's 60m bar 08:00 holds 08:46–08:59 and its 5m bars each hold a
different minute (END labels grouped as starts). A strategy moved over on those bars trades another signal, so the
cut, the label, the unfinished bar and the fill minute are pinned here.

Run: python tests/check_session_bars.py
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lib.strategy import on_minutes, session_bars  # noqa: E402

fails = 0


def check(ok, what, got=""):
    global fails
    print(("  PASS  " if ok else "  FAIL  ") + what + ("" if ok else f"  → {got}"))
    fails += not ok


def raises(fn, *a):
    try:
        fn(*a)
        return False
    except ValueError:
        return True


def tpe(s):
    return pd.Timestamp(s) - pd.Timedelta(hours=8)


def labels(day):
    """END labels of one trading day, naive UTC: day session, then the night to 05:00."""
    d = pd.Timestamp(day)
    return list(pd.date_range(d + pd.Timedelta("8h46min"), d + pd.Timedelta("13h45min"), freq="min") - pd.Timedelta("8h")) + \
        list(pd.date_range(d + pd.Timedelta("15h1min"), d + pd.Timedelta("29h"), freq="min") - pd.Timedelta("8h"))


idx = pd.DatetimeIndex(labels("2026-11-24") + labels("2026-11-25"))
rng = np.random.default_rng(7)
close = 40000 + rng.integers(-9, 10, len(idx)).cumsum().astype(float)
opened = np.r_[40000.0, close[:-1]] + 1
df = pd.DataFrame({"Open": opened, "High": np.maximum(opened, close) + 2, "Low": np.minimum(opened, close) - 2, "Close": close, "Volume": 1.0}, index=idx)
at = lambda out, s: out.loc[tpe(s)]

b60 = session_bars(df, 60)
first = df.loc[tpe("2026-11-24 08:46"):tpe("2026-11-24 09:45")]
check(b60.index[0] == tpe("2026-11-24 09:45") and b60["Volume"].iloc[0] == 60, "the first 60-minute bar is 08:45–09:45, labelled 09:45", b60.head(2))
check(tuple(b60.iloc[0]) == (first["Open"].iloc[0], first["High"].max(), first["Low"].min(), first["Close"].iloc[-1], 60.0), "open, high, low, close and volume of those 60 minutes")
check(len(b60) == 2 * (5 + 14) and b60["Volume"].eq(60).all(), "5 bars a day session, 14 a night, all full", len(b60))
b240 = session_bars(df, 240)
check([t.strftime("%H:%M") for t in (b240.index[:6] + pd.Timedelta("8h"))] == ["12:45", "13:45", "19:00", "23:00", "03:00", "05:00"] and list(b240["Volume"][:6]) == [240, 60, 240, 240, 240, 120],
      "a session's last bar is short, never carried into the next session", list(b240.index[:6]))
b5 = session_bars(df, 5)
check(at(b5, "2026-11-24 08:50")["Volume"] == 5 and at(b5, "2026-11-24 08:50")["Close"] == df["Close"].loc[tpe("2026-11-24 08:50")], "the 08:50 five-minute bar holds 08:46–08:50")
lib5 = df.resample("5min").agg({"Close": "last", "Volume": "sum"})
check(lib5["Volume"].iloc[0] == 4 and lib5["Close"].iloc[0] != b5["Close"].iloc[0], "…while the clock grouping lib.data serves holds 08:46–08:49: they are not interchangeable")
check(session_bars(df, 1).equals(df), "1 minute gives the same bars back")

for cut in (100, 333, 1500, len(df) - 1):
    part = session_bars(df.iloc[:cut], 60)
    if not part.equals(b60.iloc[:len(part)]) or part.index[-1] > df.index[cut - 1]:
        check(False, f"bars known at minute {cut} change later or are not closed yet")
        break
else:
    check(True, "no bar is given before it closed, and none changes later")
hole = df.drop(tpe("2026-11-24 09:45"))
h60 = session_bars(hole, 60)
check(h60.index[0] == tpe("2026-11-24 09:45") and h60["Volume"].iloc[0] == 59 and len(session_bars(hole.iloc[:59], 60)) == 0 and len(session_bars(hole.iloc[:60], 60)) == 1,
      "a missing closing minute: the bar keeps its label and closes when the next minute is in")
aware = df.tz_localize("UTC")
check((session_bars(aware, 60).index == b60.index.tz_localize("UTC")).all() and np.array_equal(session_bars(aware, 60).to_numpy(), b60.to_numpy()), "a UTC-aware index gives the same bars")

print("back on the minutes")
sig = pd.Series(np.arange(len(b60), dtype=float), index=b60.index)
m = on_minutes(sig, df)
at60 = np.flatnonzero(m.notna())
check(len(at60) == len(b60) and (df.index[at60] == b60.index).all(), "a value sits only on the minute its bar closed", len(at60))
fills = df["Open"].to_numpy()[at60[:-1] + 1]
check(np.array_equal(fills, b60["Open"].to_numpy()[1:]), "the next minute's Open is the next 60-minute bar's Open")
mh = on_minutes(pd.Series([1.0], index=h60.index[:1]), hole)
check(mh.first_valid_index() == tpe("2026-11-24 09:46"), "closing minute missing: placed on the next minute, not before", mh.first_valid_index())
check(on_minutes(pd.Series([1.0], index=[df.index[-1] + pd.Timedelta("1min")]), df).isna().all(), "a bar that closes after the data: nothing placed")

print("the example in references/multicharts-import.md")
doc = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "references", "multicharts-import.md"), encoding="utf-8").read()
ns = {"SYMBOL": "TXF", "START": None, "END": None}
exec(doc.split("```python")[1].split("```")[0], ns)
sig, settle = ns["compute_signals"](df, length=3, stop_points=10 ** 9)
want = (b60["Close"] > b60["Close"].rolling(3).mean()).astype(float)
moved = np.flatnonzero(np.diff(np.r_[0.0, sig.to_numpy()]))
roll = settle | settle.shift(1, fill_value=False)       # flat for the settlement minute, back on the next contract
check(len(moved) > 4 and set(df.index[moved]) <= set(b60.index) | set(df.index[roll]) and settle.sum() == 1 and (sig.loc[b60.index].to_numpy() == want.to_numpy()).all() and settle.index.equals(df.index),
      "runs as written: it changes only where a chart bar closed, to that bar's answer", len(moved))
part = ns["compute_signals"](df.iloc[:777], length=3, stop_points=10 ** 9)[0]
check(part.equals(sig.iloc[:777]), "…and earlier answers do not change when more minutes come in")
tight = ns["compute_signals"](df, length=3, stop_points=5)[0]
check((tight != sig).any() and ((tight == 0) | (tight == sig)).all(), "…with a stop it leaves inside the chart bar")

print("refused")
for label, a in (("0 minutes", (df, 0)), ("a fraction", (df, 2.5)), ("longer than the night", (df, 1440)), ("5m bars", (df.iloc[::5], 60)),
                 ("bars labelled at their start", (df.shift(freq="-30min"), 60)), ("repeats", (pd.concat([df, df]).sort_index(), 60)), ("unsorted", (df.iloc[::-1], 60))):
    check(raises(session_bars, *a), label)
check(len(session_bars(df.iloc[:0], 60)) == 0, "no rows in, no rows out")

print("FAILED" if fails else "ok")
sys.exit(1 if fails else 0)
