"""stats.json says when a TXF daily backtest ran on the key-free bars (`txf_daily_free`), which reach a live run
the next morning: lib.data._txf_daily_free → lib/runner.py. The desktop's backtest page reads it.

  - desktop with no Blave data: marked (TXF / MXF), also when fetch_txf_daily_public is called directly
  - with Blave data: not marked, also when only the bars before 2011 come from TAIFEX
  - not marked: the free 股票期貨 rows' lag alone, an intraday INTERVAL, another SYMBOL, an older lib.data
  - a performance refresh follows its own fetch: data access back → the mark is gone

No network: the CDN and the Blave series are stubbed.
Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_txf_daily_free_mark.py
"""
import atexit, contextlib, io, json, os, shutil, sys, tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASE = Path(tempfile.mkdtemp(prefix="txf-free-"))
atexit.register(shutil.rmtree, BASE, ignore_errors=True)
WS = BASE / "ws"
WS.mkdir()
os.environ["BLAVE_MODE"] = "backtest"
import lib.data as D  # noqa: E402
import lib.runner as runner  # noqa: E402
import lib.strategy as strategy  # noqa: E402
runner._REPO_ROOT = strategy._REPO_ROOT = WS
os.chdir(WS)
fails = 0


def check(ok, msg):
    global fails
    fails += not ok
    print(("  ok   " if ok else "  FAIL ") + msg)


def series(start, end):
    days = pd.bdate_range(start, end)
    px = 9000 * np.exp(np.cumsum(np.random.default_rng(3).normal(2e-4, 0.01, len(days))))
    return pd.DataFrame({"Open": px, "High": px * 1.002, "Low": px * 0.998, "Close": px * 1.001, "Volume": 1000.0},
                        index=pd.DatetimeIndex(days - pd.Timedelta(hours=8), name="time"))


ALL = series("2010-01-04", "2012-06-29")


def cut(start, end):
    return ALL[(ALL.index >= pd.Timestamp(start) - pd.Timedelta(hours=8)) & (ALL.index <= pd.Timestamp(end))]


D._txf_daily_cdn = lambda s, e: cut(s, e or "2012-06-29")
D._fetch_twfutures_raw_smart = lambda sym, schema, s, e, h: cut(max(s, "2011-01-03"), e)


def weights(x):
    """A Type C's answer: the index future beside one made-up column."""
    c = pd.DataFrame({"TXF": x["Close"], "ZZZ": x["Open"]})
    w = np.full(c.shape, 0.5)
    w[::2] = 0.4
    return w, pd.concat({"close": c, "open": c}, axis=1)


def run(name, fetch, access, symbol="TXF", interval="1d", mode="backtest", compute=None):
    D._CACHE_DIR = Path(tempfile.mkdtemp(prefix="c-", dir=BASE))
    d = WS / "strategies" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "strategy.py").write_text(
        f'from lib.data import fetch_twfutures_ohlcv, txf_settlement_mask\nSYMBOL = "{symbol}"\n\n\ndef compute_signals(df):\n'
        '    settle = txf_settlement_mask(df.index)\n    s = df["Close"] * 0 + 1.0\n    s[settle] = 0.0\n    return s, settle\n')
    cfg = {"STRATEGY_NAME": name, "SYMBOL": symbol, "INTERVAL": interval, "START": "2010-06-01", "FEE": 0.0001, "WARMUP": 0,
           "MCPT": False, "__file__": str(d / "strategy.py")}

    def sig(x):
        m = D.txf_settlement_mask(x.index)
        s = x["Close"] * 0 + 1.0
        s[m] = 0.0
        return s, m
    os.environ.update({"BLAVE_AGENT_LOCAL": "1", "BLAVE_DATA_ACCESS": "1" if access else "0", "BLAVE_MODE": mode})
    os.environ[runner.STATS_REFRESH_ENV] = "0" if mode == "backtest" else "1"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        runner.run(cfg, lambda h: fetch(), compute or sig)
    st = json.loads((d / "stats.json").read_text())
    check(st["Trades"] > 0, f"{name}: the run wrote its stats")
    return st.get("txf_daily_free")


KEY = {"api-key": "k", "secret-key": "s"}
free = lambda sym="TXF": lambda: D.fetch_twfutures_ohlcv(sym, "1d", "2010-06-01", "2012-06-29", {})
paid = lambda start="2011-02-01": lambda: D.fetch_twfutures_ohlcv("TXF", "1d", start, "2012-06-29", KEY)

check(run("free", free(), False) is True, "no Blave data: marked")
check(run("free_mxf", free("MXF"), False, symbol="MXFR1") is True, "MXFR1: marked")
check(run("direct", lambda: D.fetch_txf_daily_public("2010-06-01", "2012-06-29"), True) is True, "fetch_txf_daily_public called directly: marked")
check(run("type_c", free(), False, compute=weights) is True and run("type_c", paid(), True, compute=weights) is None,
      "Type C with SYMBOL TXF: marked on the free bars only")
check(run("paid", paid(), True) is None, "with Blave data: no key at all")
seen = []


def with_head():
    df = paid("2010-06-01")()
    seen.append(df.attrs.get("source"))
    return df


check(run("head", with_head, True) is None and set(seen) == {"TAIFEX/Blave"}, "with Blave data and the head before 2011 from TAIFEX: not marked")


def stock_rows_too():
    df = paid()()
    D._tw_bars["daily_lag"] = D._TAIFEX_OPEN_DATA_LAG   # what _stock_futures_batch_free leaves
    return df


check(run("stock_rows", stock_rows_too, True) is None, "the free 股票期貨 rows' lag alone: not marked")
check(run("hourly", free(), False, interval="1h") is None, "an intraday INTERVAL: not marked")
check(run("other", free(), False, symbol="CDF") is None, "SYMBOL is not the index future: not marked")
check(run("free", paid(), True, mode="live") is None, "a performance refresh with data access back: the mark is gone")
check(run("free", free(), False, mode="live") is True, "…and a refresh on the free bars writes it again")
check(runner._on_free_txf_daily(object(), {"SYMBOL": "TXF", "INTERVAL": "1d"}) is False, "an older lib.data without the flag: not marked")

print(f"\n{'ALL PASS' if not fails else f'{fails} FAIL'}")
sys.exit(1 if fails else 0)
