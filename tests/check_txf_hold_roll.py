"""Minimal check: a TXF Type A's buy-and-hold leaves the monthly roll gap out (lib.data._txf_roll_bars,
lib/runner.py). Every new month opens 2% lower than the last one closed; the rest is a random walk.

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_txf_hold_roll.py
"""
import contextlib, io, json, os, sys, tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
WS = Path(tempfile.mkdtemp(prefix="txf-hold-"))
os.environ["BLAVE_MODE"] = "backtest"
import lib.runner as runner  # noqa: E402
import lib.strategy as strategy  # noqa: E402
from lib.analysis import compute_stats  # noqa: E402
from lib.data import txf_settlement_mask  # noqa: E402
runner._REPO_ROOT = strategy._REPO_ROOT = WS
os.chdir(WS)
fails = 0


def check(ok, msg):
    global fails
    fails += not ok
    print(("  ok   " if ok else "  FAIL ") + msg)


SETTLE = {"2022-11-16", "2022-12-21", "2023-01-30", "2023-02-15", "2023-03-15"}   # 01-18 was a holiday


def minutes(start, end):
    """END-labelled 1m Taipei bars as the Blave series has them: 08:46–13:45 (settlement day to 13:30),
    15:01–05:00; closed 2023-01-18 … 01-29, the night into 01-18 traded. `m` = contract number."""
    out = []
    for d in pd.date_range(start, end, freq="B", tz="Asia/Taipei"):
        s = str(d.date())
        if "2023-01-18" <= s < "2023-01-30":
            continue
        out.append(pd.date_range(d + pd.Timedelta("8h46min"), d + pd.Timedelta("13h30min" if s in SETTLE else "13h45min"), freq="1min"))
        out.append(pd.date_range(d + pd.Timedelta("15h1min"), d + pd.Timedelta("29h"), freq="1min"))
    idx = out[0].append(out[1:])
    m = sum(np.asarray(idx >= pd.Timestamp(s + " 14:00", tz="Asia/Taipei"), int) for s in SETTLE)
    px = 15000 * np.exp(np.concatenate([[0.0], np.cumsum(np.random.default_rng(7).normal(2e-7, 2e-4, len(idx)))]))
    df = pd.DataFrame({"Open": px[:-1] * 0.98 ** m, "Close": px[1:] * 0.98 ** m, "m": m}, index=idx.tz_convert("UTC").tz_localize(None))
    df["High"], df["Low"], df["Volume"] = df[["Open", "Close"]].max(axis=1), df[["Open", "Close"]].min(axis=1), 1.0
    return df


def bars(df, rule):
    if rule == "1m":
        return df
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum", "m": "last"}
    if rule != "1d":
        return df.resample(rule).agg(agg).dropna(subset=["Open"])
    t = df.index.tz_localize("UTC").tz_convert("Asia/Taipei")   # a night belongs to the next day that has a day session
    days = t[(t.hour >= 8) & (t.hour < 14)].normalize().unique()
    night = np.asarray(t.hour >= 14) | np.asarray(t.hour < 8)
    pos = np.where(night, days.searchsorted((t - pd.Timedelta("9h")).normalize(), side="right"), days.searchsorted(t.normalize()))
    df, day = df[pos < len(days)], days[pos[pos < len(days)]]
    return df.groupby(day).agg(agg)


def run(name, df, symbol="TXF", fetcher="fetch_twfutures_ohlcv", warmup=0, unread=False):
    d = WS / "strategies" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "strategy.py").write_text(
        f'from lib.data import {fetcher}, txf_settlement_mask\nSYMBOL = "{symbol}"\n\n\ndef fetch_data(h):\n'
        f'    return {fetcher}("{symbol}", "x", "2022-11-01", None, h)\n\n\ndef compute_signals(df):\n'
        f'    settle = txf_settlement_mask(df.index)\n    s = df["Close"] * 0 + 1.0\n    s[settle] = 0.0\n    return s, settle\n')
    cfg = {"STRATEGY_NAME": name, "SYMBOL": symbol, "INTERVAL": "1h", "START": "2022-11-01", "FEE": 0.0001,
           "WARMUP": warmup, "MCPT": False, "__file__": str(d / "strategy.py")}
    if unread:
        del cfg["__file__"]

    def sig(x):
        m = txf_settlement_mask(x.index)
        s = x["Close"] * 0 + 1.0
        s[m] = 0.0
        return s, m
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        runner.run(cfg, lambda h: df.copy(), sig)
    return {**json.loads((d / "stats.json").read_text()), "out": buf.getvalue()}


def held(df, name, **kw):
    """The run's buy-and-hold is the bars' own returns with the 2% each new contract opened lower put back."""
    x = df.iloc[kw.get("warmup", 0):]
    r = (x["Close"] / x["Close"].shift() / 0.98 ** x["m"].diff() - 1).fillna(0.0).to_numpy()
    want, sharpe, n = (np.prod(1 + r) - 1) * 100, compute_stats(r, x.index)[0], int(x["m"].iloc[-1] - x["m"].iloc[0])
    st = run(name.replace(" ", "_"), df, **kw)
    got = (st["Benchmark Return [%]"], st["Benchmark Sharpe Ratio"], st.get("Rolls Left Out"))
    check(abs(got[0] - want) < 1e-3 and abs(got[1] - sharpe) < 1e-3 and got[2] == n and (f"{n} monthly roll gaps left out" in st["out"]) == (n > 0),
          f"{name}: {got[0]:.3f}% / {got[1]:.3f} / {got[2]} rolls (want {want:.3f}% / {sharpe:.3f} / {n})")
    return st


full = minutes("2022-11-01", "2023-03-31")
for rule in ("1m", "5min", "15min", "30min", "60min", "2h", "1d"):
    held(bars(full, rule), rule)
h1 = bars(full, "60min")

doc = (ROOT / "references" / "strategy-code.md").read_text(encoding="utf-8")     # the 4h bars agents are told to copy
ns = {}
exec(doc[doc.index("import numpy as np\nimport pandas as pd\nfrom lib.data import txf_settlement_mask"):doc.index("def fetch_data(hdrs):\n    from lib.data import fetch_twfutures_ohlcv\n    return txf_4h")], ns)
h4 = ns["txf_4h"](h1)
h4["m"] = h1["m"].groupby(h4.index.searchsorted(h1.index, side="right").clip(max=len(h4) - 1)).last().reindex(range(len(h4))).to_numpy()
held(h4, "documented 4h")

held(h1.tz_localize("UTC"), "60min tz aware")
held(h1, "60min warmup", warmup=200)
held(bars(full[full.index >= "2022-11-16 16:30"], "1d"), "1d starting just after a settlement")
held(bars(full[full.index >= "2022-11-16 07:00"], "60min"), "60min starting the settlement night")

cny = full.copy()
cny.loc[cny.index >= "2023-01-29", ["Open", "High", "Low", "Close"]] *= 1.04     # a real 4% over the holiday stays
held(bars(cny, "5min"), "5min holiday move")
held(bars(cny, "1d"), "1d holiday move")

held(h1[(h1.index >= "2022-11-18") & (h1.index < "2022-12-15")], "60min no roll inside")     # 0, not absent

ref = held(h1, "ref")
for sym in ("MXF", "TMF", "TXFR1", "TMFR2"):
    check(run("al_" + sym, h1, sym)["Benchmark Return [%]"] == ref["Benchmark Return [%]"], f"{sym}: same as TXF")
raw = round(float((h1["Close"].iloc[-1] / h1["Close"].iloc[0] - 1) * 100), 4)
for sym, f in (("CDF", "fetch_twfutures_ohlcv"), ("TMF", "fetch_usstock_price"), ("BTCUSDT", "fetch_kline")):
    st = run("no_" + sym, h1, sym, f)
    check(st["Benchmark Return [%]"] == raw and "Rolls Left Out" not in st and "roll gaps" not in st["out"], f"{sym} via {f}: close to close as before")
    if sym == "CDF":
        check(all(st[k] == ref[k] for k in ("Total Return [%]", "Sharpe Ratio", "Max Drawdown [%]")), "the strategy's own numbers do not move")

st = run("no_src", h1, "TMF", unread=True)
check(st["Benchmark Return [%]"] == raw and "Rolls Left Out" not in st, "TMF with its source unread: may be the ETF, left alone")

print(f"\n{'ALL PASS' if not fails else f'{fails} FAIL'}")
sys.exit(1 if fails else 0)
