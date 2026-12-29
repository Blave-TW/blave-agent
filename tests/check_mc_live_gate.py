"""A strategy on the user's MultiCharts history is backtest-only (lib/mc_data.py: it does not update itself):

  - save (command_listener._cmd_amounts): refused MC_DATA, naming it, on any venue (paper and none included), at any
    amount, whether strategy.py or a helper beside it reads the data; nothing is written
  - already funded, then the code changed to read it: the next live tick raises before anything is computed, and
    state.json, which the reconciler trades, keeps its bytes
  - sent to the cloud: a cloud machine refuses the files (NOT_PORTABLE); the desktop receiving takes them

Run: python tests/check_mc_live_gate.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="mc-live-gate-")
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "manager"))
os.makedirs(os.path.join(WS, "state"))
os.environ.update(BLAVE_AGENT_BASE=BASE, BLAVE_AGENT_WORKSPACE=WS, BLAVE_AGENT_LOCAL="1", MPLBACKEND="Agg")
for k in ("BLAVE_MODE", "BLAVE_SCHEDULED_RUN", "BLAVE_TURN_ID"):
    os.environ.pop(k, None)
sys.path[:0] = [ROOT, os.path.join(ROOT, "runtime")]
os.chdir(WS)
import command_listener as cl  # noqa: E402
import lib.data as D  # noqa: E402
import lib.order_binance as ob  # noqa: E402
import lib.runner as R  # noqa: E402
import lib.stock_perps as sp  # noqa: E402
import lib.strategy as S  # noqa: E402
import strategy_transfer as T  # noqa: E402

fails = 0
CONFIG, MIRROR = (os.path.join(WS, "manager", f) for f in ("portfolio_config.json", "amounts.ui.json"))
sp.binance_rows = lambda: {}
ob.get_contract_rules = lambda env, sym: {"equity": False}
Path(WS, "manager", "wait_for_bar.py").write_text("# present\n")
cl._sync_strategy_crons = lambda names: None
cl._portfolio_trading_supported = lambda: True


def check(ok, what, got=""):
    global fails
    print(("  PASS  " if ok else "  FAIL  ") + what + ("" if ok else f"  → {got}"))
    fails += not ok


def strat(name, body, helper=None):
    d = Path(WS, "strategies", name)
    d.mkdir(parents=True, exist_ok=True)
    (d / "strategy.py").write_text(f'# Type:     A\nSTRATEGY_NAME = "{name}"\nINTERVAL = "1h"\nSYMBOL = "BTCUSDT"\n{body}', encoding="utf-8")
    if helper:
        (d / helper[0]).parent.mkdir(exist_ok=True)
        (d / helper[0]).write_text(helper[1], encoding="utf-8")


KLINE = "from lib.data import fetch_kline\n"
strat("direct", "from lib.data import fetch_mc_bars, fetch_kline\n")
strat("dotted", "import lib.data as D\nx = lambda: D.fetch_mc_bars('A')\n")
strat("module", "from lib import mc_data\n")
strat("file", "import pandas as pd\nx = lambda: pd.read_parquet('mcdata/10.parquet')\n")
strat("helper", KLINE + "import bars\n", ("bars.py", "from lib.data import fetch_mc_bars\n"))
strat("plain", KLINE + "# fetch_mc_bars is only named here\nNOTE = 'used to call fetch_mc_bars, now lib bars'\n")
strat("lookalike", KLINE + "import pandas as pd\nfrom bars import mc_data\ndef f(df, a):\n    df['mc_data'] = df['mcdata'] = a.mc_data\n    return df.rename(columns={'x': 'mc_data'})\n", ("bars.py", "mc_data = [1]   # Monte Carlo\n"))
strat("pathjoin", "import os\nx = lambda: os.path.join('mcdata', '10.parquet')\n")
strat("byname", "import importlib\nm = importlib.import_module('lib.mc_data')\n")
strat("old", KLINE)
Path(WS, "strategies", "old", "versions").mkdir()
Path(WS, "strategies", "old", "versions", "strategy.py").write_text("from lib.data import fetch_mc_bars\n")

print("save")
read = lambda p: open(p, encoding="utf-8").read() if os.path.exists(p) else None


def save(lines, amounts):
    Path(WS, ".env").write_text(lines)
    for p in (CONFIG, MIRROR):
        if os.path.exists(p):
            os.remove(p)
    try:
        cl._cmd_amounts({"amounts": amounts})
    except ValueError as e:
        return str(e), read(CONFIG)
    return None, read(CONFIG)


for venue, lines in (("binance", "BINANCE_API_KEY=a\nBINANCE_SECRET_KEY=b\n"), ("paper", "PAPER_API_KEY=paper\nPAPER_SECRET_KEY=paper\n"), ("no venue", "")):
    bad = [(n, amt, r) for n in ("direct", "dotted", "module", "file", "helper", "pathjoin", "byname") for amt in (100, 0)
           for r in [save(lines, {n: amt})] if not (r[0] or "").startswith(f"MC_DATA: 「{n}」") or not r[0].endswith("用到 MultiCharts 的歷史資料，只能回測。到「選擇策略」取消勾選後再儲存。") or r[1] is not None]
    check(not bad, f"{venue}: direct, through D., the module, the file and a helper beside it, at 100 and 0 → MC_DATA, nothing written", bad[:2])
    err, cfg = save(lines, {"plain": 100, "direct": 10})
    check((err or "").startswith("MC_DATA: 「direct」") and cfg is None, f"{venue}: one of two refuses the whole save", err)
    err, cfg = save(lines, {"lookalike": 100})
    check(err is None and cfg, f"{venue}: a column, an attribute or another module that is only called mc_data saves", err)
    err, cfg = save(lines, {"plain": 100, "old": 50})
    check(err is None and cfg, f"{venue}: a mention in a comment or text, and an old version that used it, save", err)

print("already funded, then the code changed")
R._REPO_ROOT = S._REPO_ROOT = Path(WS)
R.platform_env = lambda: {}
state = Path(WS, "strategies", "direct", "state.json")
state.write_text(json.dumps({"position": 1.0, "strategy": "direct"}))
before, called = state.read_bytes(), []
os.environ["BLAVE_MODE"] = "live"
cfg = {"STRATEGY_NAME": "direct", "SYMBOL": "BTCUSDT", "INTERVAL": "1h", "FEE": 0.0005, "START": "2026-01-01", "MCPT": False}
import pandas as pd  # noqa: E402
from lib import mc_data as M  # noqa: E402

bars = pd.DataFrame({c: 1.0 for c in ("Open", "High", "Low", "Close")}, index=pd.date_range("2026-01-01", periods=300, freq="1h"))


def caught(read):
    try:
        read()
    except Exception:
        pass
    return bars


def tick(fetch, compute=lambda df: called.append(1)):
    called.clear()
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            R.run(cfg, fetch, compute, send_telegram_fn=None)
        except D.McDataNotLive as e:
            return str(e)


for what, read in (("fetch_mc_bars", lambda: D.fetch_mc_bars("A")), ("lib.mc_data.read_frame", lambda: M.read_frame("A"))):
    err = tick(lambda h: read())
    check(err and "只能回測" in err and not called and state.read_bytes() == before, f"{what}: the live tick stops at the read; state.json keeps its bytes", (err, called))
    err = tick(lambda h: caught(read), lambda df: (df["Close"] > 0).astype(float))
    check(err and state.read_bytes() == before, f"{what}: the strategy catches the error: still stopped, nothing saved", err)
    err = tick(lambda h: bars, lambda df: (caught(read)["Close"] > 0).astype(float))
    check(err and state.read_bytes() == before, f"{what}: …and when it is read while computing", err)
    os.environ["BLAVE_SCHEDULED_RUN"] = "1"
    for how, args in (("caught while fetching", (lambda h: caught(read), lambda df: (df["Close"] > 0).astype(float))),
                      ("read while computing", (lambda h: bars, lambda df: (caught(read)["Close"] > 0).astype(float)))):
        err = tick(*args)
        check(err and state.read_bytes() == before, f"{what}: run live inside a scheduled report, {how}: stopped, nothing saved", err)
    os.environ.pop("BLAVE_SCHEDULED_RUN")
import lib.quality_check as Q  # noqa: E402

READS = ("pd.read_parquet('mcdata/10.parquet')", "f = f'{ROOT}/mcdata/{i}.parquet'", "p = Path('mcdata') / x", "p = ROOT / 'mcdata' / x",
         "os.path.join(ROOT, 'mcdata', x)", r"p = r'C:\Blave\mcdata\10.parquet'")
NOT = ("df['mcdata'] = df.pop('mcdata')", "df.rename(columns={'x': 'mcdata'}).get('mcdata')", "'''\nmcdata/10.parquet'''\n'mcdata/x'", "# mcdata/10.parquet", "x = 'mcdata'", "def f(:")
check(all(map(Q.reads_mcdata_path, READS)) and not any(map(Q.reads_mcdata_path, NOT)), "a path into mcdata/ is told from a column of that name",
      [s for s in READS if not Q.reads_mcdata_path(s)] + [s for s in NOT if Q.reads_mcdata_path(s)])
for body, stops in (("x = lambda: pd.read_parquet('mcdata/10.parquet')\n", True), ("def f(df):\n    df['mcdata'] = 1.0\n", False)):
    strat("direct", "import pandas as pd\n" + body)
    cfg["__file__"] = str(Path(WS, "strategies", "direct", "strategy.py"))
    state.write_bytes(before)
    err = tick(lambda h: called.append("fetch") or bars, lambda df: called.append("compute") or (df["Close"] > 0).astype(float))
    check((err and state.read_bytes() == before and not called) if stops else (err is None and called and state.read_bytes() != before),
          "strategy.py opens the file itself: stopped before the fetch, state.json keeps its bytes" if stops else "a column called mcdata: the live tick runs and saves", (err, called))
del cfg["__file__"]
strat("direct", "from lib.data import fetch_mc_bars, fetch_kline\n")
os.environ.pop("BLAVE_MODE")
try:
    D.fetch_mc_bars("A")
    err = None
except D.McDataNotLive:
    err = "live"
except RuntimeError as e:
    err = str(e)
check(err and "has not been read" in err, "outside a live tick it reads as before", err)

print("send to the cloud")
os.makedirs(os.path.join(WS, "lib"))
for f in ("data.py", "mc_data.py", "__init__.py"):
    Path(WS, "lib", f).write_text("")
texts = lambda n: [p.read_text(encoding="utf-8") for p in Path(WS, "strategies", n).glob("*.py")]
bad = [n for n in ("direct", "dotted", "module", "file", "helper") if "lib.mc_data" not in T.missing_modules(texts(n), WS, local=False)]
check(not bad, "a cloud machine refuses the files, helper included", bad)
check(T.missing_modules(texts("plain"), WS, local=False) == [] and T.missing_modules(texts("direct"), WS, local=True) == [], "ordinary strategies pass; the desktop receiving takes them")

print("FAILED" if fails else "ok")
sys.exit(1 if fails else 0)
