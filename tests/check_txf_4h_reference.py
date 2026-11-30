"""references/strategy-code.md › Building 4h bars from 60m (TXF): the helper agents copy, run as written (acceptance 8).
On TXF-shaped 60m bars (day 08:00–13:00, night 15:00–05:00 Taipei, labelled at the open, naive UTC as lib returns them,
and the same bars Taipei-aware): no bucket mixes day and night; every 4h bar is labelled at or after its last 60m bar's
close; replayed hour by hour, the newest 4h bar always equals its final value (an unfinished bucket never shows); every
60m bar txf_settlement_mask marks lies in a bucket whose `settle` is True.
Run: cd blave-agent && .venv/bin/python tests/check_txf_4h_reference.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from lib.data import txf_settlement_mask  # noqa: E402

doc = open(os.path.join(ROOT, "references", "strategy-code.md"), encoding="utf-8").read()
sec = doc[doc.index("### Building 4h bars from 60m (TXF)"):]
code = re.search(r"```python\n(.*?)```", sec, re.S).group(1)
helper = code[:code.index("def fetch_data")]
ns = {}
exec(helper, ns)
txf_4h = ns["txf_4h"]
fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


idx = []
for d in pd.bdate_range("2026-09-01", "2026-11-27"):
    idx += [d + pd.Timedelta(hours=h) for h in list(range(8, 14)) + list(range(15, 30))]
idx = pd.DatetimeIndex(idx) - pd.Timedelta("8h")
c = 22000 + np.cumsum(np.random.default_rng(1).normal(0, 20, len(idx)))
BARS = pd.DataFrame({"Open": c, "High": c + 5, "Low": c - 5, "Close": c, "Volume": 1.0}, index=idx)

for label, bars in (("naive UTC", BARS), ("Asia/Taipei", BARS.tz_localize("UTC").tz_convert("Asia/Taipei"))):
    out = txf_4h(bars)
    owner = pd.Series(out.index[out.index.searchsorted(bars.index, side="right")[:len(bars)].clip(max=len(out) - 1)], index=bars.index)
    tpe = (bars.index.tz_convert("Asia/Taipei").tz_localize(None) if bars.index.tz is not None else bars.index + pd.Timedelta("8h"))
    sess = pd.Series(np.where((tpe.hour >= 8) & (tpe.hour <= 13), "day", "night"), index=bars.index)
    kept = owner[owner.index + pd.Timedelta("1h") <= out.index[-1]]
    check(int((sess[kept.index].groupby(pd.DatetimeIndex(kept)).nunique() > 1).sum()) == 0, f"{label}: no 4h bar mixes day and night")
    check(bool((kept >= pd.Series(kept.index + pd.Timedelta("1h"), index=kept.index)).all()), f"{label}: every 4h bar is labelled at or after its 60m bars' close")
    filling = 0
    for n in range(len(bars) - 120, len(bars) + 1):
        live = txf_4h(bars.iloc[max(0, n - 60):n])
        if len(live) and live.index[-1] in out.index:
            ohlc = ["Open", "High", "Low", "Close"]
            filling += not (live.iloc[-1][ohlc].astype(float).values == out.loc[live.index[-1], ohlc].astype(float).values).all()
    check(filling == 0, f"{label}: replayed hour by hour, the newest 4h bar is never a bucket still filling ({filling})")
    m60 = pd.Series(txf_settlement_mask(bars.index), index=bars.index)
    masked = kept[m60[kept.index].values]
    check(len(masked) > 0 and bool(out.loc[pd.DatetimeIndex(masked), "settle"].all()), f"{label}: every masked 60m bar sits in a settle bucket ({len(masked)})")

print("all ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
