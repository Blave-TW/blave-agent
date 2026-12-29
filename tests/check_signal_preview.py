"""`signal_preview` (開框先算訊號): a compute-only run, and the save that takes it as a first signal.

  P  parity — the state a preview keeps = the state.json the real scheduled tick
     (manager/wait_for_bar._tick → lib.runner.run live) writes at the same clock on the same data:
     Type A crypto 5min / 1d, Type C crypto 1h / 1d, Taiwan daily Type A / Type C. The preview run
     itself writes no state.json, no stats.json, no drift.json, and sends nothing.
  C  every condition of _signal_state on its own: other code, a file beside it, lib, data source, a
     newer bar closed, too old, not made by this command, a Taiwan intraday bar → None.
  S  the save: writes state.json only for a strategy that has none, never over one (also one landing
     between the check and the write), not while the scheduler is held; a refused save leaves nothing;
     wait_account takes it as the baseline in place of NO_SIGNAL_YET.
  W  which strategy files are run at all (strategy_transfer.preview_refusal): only imports, constants,
     functions and a last run(...); what the shipped templates and examples need beyond that is pinned.
  R  the command for real (a subprocess): ack, dedupe, skips, error codes, the report rows, live state
     and scheduler files untouched; an older lib is never run; a file changed while it waited or ran.
  F  the write itself (_write_first_states): beside a tick, killed on the way, a file or link already there.

No network, no order. Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_signal_preview.py
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="signal-preview-")
WS = Path(BASE) / "workspace"
for d in ("manager", "state", "strategies"):
    (WS / d).mkdir(parents=True)
shutil.copytree(os.path.join(ROOT, "lib"), WS / "lib", ignore=shutil.ignore_patterns("__pycache__"))
shutil.copy(os.path.join(ROOT, "manager", "wait_for_bar.py"), WS / "manager")
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": str(WS), "BLAVE_AGENT_HOME": BASE,
                   "BLAVECLAW_HOME": BASE, "MPLBACKEND": "Agg"})
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT", "BLAVE_MODE", "BLAVE_KLINE_SOURCE", "BLAVE_TURN_PID"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
os.chdir(WS)

import dotenv  # noqa: E402
dotenv.dotenv_values = lambda *a, **k: {}
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import command_listener as cl  # noqa: E402
import lib.runner as runner  # noqa: E402
import portfolio_reporter as pr  # noqa: E402

runner._REPO_ROOT = WS
cl._workspace_python = lambda: sys.executable
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += not cond


spec = importlib.util.spec_from_file_location("wfb", os.path.join(ROOT, "manager", "wait_for_bar.py"))
wfb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wfb)
wfb._alert_failure = lambda: types.SimpleNamespace(alert=lambda *a, **k: print("ALERT", a))
wfb._alert_stale = lambda *a, **k: None
wfb._tw_holiday = lambda *a, **k: False
wfb._tw_skip_holidays = lambda expected, state: expected
CLOCK = {"now": None}


class FakeDT(datetime):
    @classmethod
    def now(cls, tz=None):
        return CLOCK["now"].replace(tzinfo=timezone.utc) if tz else CLOCK["now"]


wfb.datetime = FakeDT
runner._utcnow = lambda: CLOCK["now"]
SENT = []


def path(name, f="state.json"):
    return WS / "strategies" / name / f


def read(name, f="state.json"):
    p = path(name, f)
    return json.loads(p.read_text()) if p.exists() else None


# ── P ──────────────────────────────────────────────────────────────────────────────────────
def frame(end, step, n, cols, seed):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(end=end, periods=n, freq=step)
    return pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.01, (n, len(cols))), axis=0)), index=idx, columns=cols)


def type_a(end, step, seed):
    c = frame(end, step, 200, ["Close"], seed)
    df = pd.DataFrame({"Open": c["Close"].shift(1).fillna(100.0), "High": c["Close"] * 1.01,
                       "Low": c["Close"] * 0.99, "Close": c["Close"], "Volume": 1.0})
    return df, lambda d: pd.Series(np.where(d["Close"] > d["Close"].rolling(20).mean(), 0.5,
                                            np.where(d["Close"] < d["Close"].rolling(50).mean(), -1.0, np.nan)), index=d.index)


def type_c(end, step, seed, syms):
    c = frame(end, step, 200, syms, seed)
    px = pd.concat({"close": c, "open": c.shift(1).fillna(100.0)}, axis=1)

    def compute(d):
        r = d["close"].pct_change(10).rank(axis=1, ascending=False)
        w = np.where(r <= 2, 0.5, 0.0)
        w[np.arange(len(w)) % 5 != 0] = np.nan
        return pd.DataFrame(w).ffill().fillna(0).values, d
    return px, compute


# (name, kind, INTERVAL, fetcher named in the file, symbols, clock, the newest closed bar's label)
CASES = [
    ("a_5m", "A", "5min", "fetch_kline", "BTCUSDT", datetime(2026, 12, 23, 7, 12), datetime(2026, 12, 23, 7, 5), "5min"),
    ("a_1d", "A", "1d", "fetch_kline", "BTCUSDT", datetime(2026, 12, 23, 7, 12), datetime(2026, 12, 22), "1D"),
    ("c_1h", "C", "1h", "fetch_kline_batch", ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"], datetime(2026, 12, 23, 7, 12), datetime(2026, 12, 23, 6), "1h"),
    ("c_1d", "C", "1d", "fetch_kline_batch", ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"], datetime(2026, 12, 23, 7, 12), datetime(2026, 12, 22), "1D"),
    # Taiwan daily, 19:12 Taipei on Wednesday 12-23: today's bar is in
    ("tw_a", "A", "1d", "fetch_twstock_price_batch", "2330", datetime(2026, 12, 23, 11, 12), datetime(2026, 12, 23), "B"),
    ("tw_c", "C", "1d", "fetch_twstock_price_batch", ["2330", "2317", "2454", "2303"], datetime(2026, 12, 23, 11, 12), datetime(2026, 12, 23), "B"),
]
RUNS = {}


def make(name, interval, fetcher, sym):
    d = WS / "strategies" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "strategy.py").write_text(
        f'from lib.data import {fetcher}  # noqa\nSTRATEGY_NAME = "{name}"\nINTERVAL = "{interval}"\n'
        + (f'SYMBOL = "{sym}"\n' if isinstance(sym, str) else f"UNIVERSE = {sym!r}\n")
        + f"def fetch_data(h):\n    return {fetcher}(SYMBOL if 'SYMBOL' in globals() else UNIVERSE)\n")
    return {"STRATEGY_NAME": name, "INTERVAL": interval, "FEE": 0.001, "WARMUP": 20, "START": "2026-01-01",
            "__file__": str(d / "strategy.py"), **({"SYMBOL": sym} if isinstance(sym, str) else {})}


def run(cfg, data, compute, preview=None):
    os.environ["BLAVE_MODE"] = "live"
    if preview:
        os.environ[cl.SIGNAL_PREVIEW_ENV] = preview
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            runner.run(dict(cfg), lambda h: data.copy(), compute, lambda m: SENT.append(m))
    finally:
        os.environ.pop("BLAVE_MODE")
        os.environ.pop(cl.SIGNAL_PREVIEW_ENV, None)


def comparable(st):   # updated_at = the wall clock; raw_close*: display only, priced after the tick's save
    return {k: v for k, v in (st or {}).items() if k != "updated_at" and k not in runner.TW_CLOSE_FIELDS}


runner._tw_fetch_child = lambda *a, **k: {}     # the unadjusted close is a request
runner.tw_fetch_closes = lambda *a, **k: None
for i, (name, kind, interval, fetcher, sym, now, bar, step) in enumerate(CASES):
    CLOCK["now"] = now
    cfg = make(name, interval, fetcher, sym)
    data, compute = type_a(bar, step, i) if kind == "A" else type_c(bar, step, i, sym)
    basis = cl._signal_basis(name)
    before = {p.name for p in path(name).parent.iterdir()}
    run(cfg, data, compute, basis)
    added = {p.name for p in path(name).parent.iterdir()} - before
    doc = read(name, "backtest_state.json")
    check(added <= {"backtest_state.json", "strategy.log"} and doc and not SENT,
          f"P {name}: the preview run writes its preview and nothing else, sends nothing", (added, SENT))
    epoch = int(now.replace(tzinfo=timezone.utc).timestamp())
    doc["signal"]["at"] = epoch - 30
    path(name, "backtest_state.json").write_text(json.dumps(doc))
    got = cl._signal_state(name, epoch)
    wfb._load_strategy_module = lambda n, c=cfg, dd=data: types.SimpleNamespace(
        INTERVAL=c["INTERVAL"], STRATEGY_NAME=n, fetch_data=lambda h: dd.copy() if "SYMBOL" in c else (dd["close"], dd["open"]))
    wfb._run_strategy_protected = lambda n: run(cfg, data, compute) or True
    with contextlib.redirect_stdout(io.StringIO()) as out:
        wfb._tick(name)
    tick = read(name)
    check(tick is not None and got is not None and comparable(got) == comparable(tick),
          f"P {name}: the kept state is the scheduled tick's ({comparable(tick)})", (got, tick, out.getvalue()[-300:]))
    if kind == "A":
        # one bar later the signal the tick writes is the next bar's: the test can tell bars apart
        check(comparable(got).get("position") in (0.5, -1.0), f"P {name}: a real position, not a default", got)
    RUNS[name] = (cfg, data, compute, epoch)

# ── C ──────────────────────────────────────────────────────────────────────────────────────
name = "a_5m"
cfg, data, compute, epoch = RUNS[name]
good = read(name, "backtest_state.json")


def state_with(mut=None, now=epoch):
    doc = json.loads(json.dumps(good))
    if mut:
        mut(doc)
    path(name, "backtest_state.json").write_text(json.dumps(doc))
    return cl._signal_state(name, now)


check(state_with() is not None, "C the untouched preview is taken")
check(state_with(lambda d: d.pop("signal")) is None, "C a backtest's preview (not this command's) is not")
check(state_with(lambda d: d["signal"].update(basis="x")) is None, "C another basis")
check(state_with(now=epoch - 30 + cl.SIGNAL_PREVIEW_MAX_AGE_S + 1) is None, "C too old")
check(state_with(now=epoch - 60) is None, "C from the future (a clock set back)")
check(state_with(lambda d: d["signal"].update(at=epoch + 170), now=epoch + 180) is None, "C a newer bar has closed (07:15)")
for bad in (float("nan"), None, "1", True):
    check(state_with(lambda d: d["signal"]["state"].update(position=bad)) is None, f"C position {bad!r}")
state_with()
src = path(name, "strategy.py").read_text()
path(name, "strategy.py").write_text(src + "# edited\n")
check(cl._signal_state(name, epoch) is None, "C strategy.py edited since")
path(name, "strategy.py").write_text(src)
check(cl._signal_state(name, epoch) is not None, "C …and put back")
path(name, "helper.py").write_text("X = 1\n")
check(cl._signal_state(name, epoch) is None, "C a module beside it")
os.remove(path(name, "helper.py"))
# …and everything else a run may read; what a run or the runtime writes does not count
base = cl._signal_basis(name)
for f, text in (("params.json", '{"n": 20}'), ("list.csv", "a,b"), ("data/rows.csv", "1"), ("stats.txt", "x")):
    p = path(name, f)
    p.parent.mkdir(exist_ok=True)
    p.write_text(text)
    a = cl._signal_basis(name)
    p.write_text(text + " ")
    b = cl._signal_basis(name)
    check(len({base, a, b}) == 3, f"C {f} added, then changed")
    os.remove(p)
(path(name, "data")).rmdir()
kept = {p.name: p.read_bytes() for p in path(name).parent.iterdir() if p.is_file()}
for f in ("state.json", "state.json.prejoin", "state.json.first", "stats.json", "backtest_state.json", "strategy.log",
          "scan.json", "drift.json", "pnl.png", "source.json", ".backtest.lock", "versions/v1.py", "chart/m.json",
          "chart.tmp-9/m.json", "__pycache__/x.pyc"):
    path(name, f).parent.mkdir(exist_ok=True)
    path(name, f).write_text("changed")
check(cl._signal_basis(name) == base, "C the outputs of a run are not part of it")
for d in ("versions", "chart", "chart.tmp-9", "__pycache__"):
    shutil.rmtree(path(name, d))
for p in path(name).parent.iterdir():
    if p.is_file() and p.name not in kept:
        os.remove(p)
for f, raw in kept.items():
    path(name, f).write_bytes(raw)
(WS / ".env").write_text("BINANCE_API_KEY=k\n# DATA_X_API_KEY=old\n")
check(cl._signal_basis(name) == base, "C an exchange key in .env is not part of it")
(WS / ".env").write_text("BINANCE_API_KEY=k\nDATA_POLYGON_API_KEY=a\n")
one = cl._signal_basis(name)
(WS / ".env").write_text("BINANCE_API_KEY=k2\nDATA_POLYGON_API_KEY=a\n")
check(one != base and cl._signal_basis(name) == one, "C a data source key is, the exchange key beside it still not")
(WS / ".env").write_text("BINANCE_API_KEY=k\nDATA_POLYGON_API_KEY=b\n")
check(cl._signal_basis(name) not in (one, base) and cl._signal_state(name, epoch) is None, "C …changed: not taken")
os.remove(WS / ".env")
st = os.stat(WS / "lib" / "costs.py")
os.utime(WS / "lib" / "costs.py", (st.st_atime, st.st_mtime + 5))
check(cl._signal_state(name, epoch) is None, "C lib updated since")
os.utime(WS / "lib" / "costs.py", ns=(st.st_atime_ns, st.st_mtime_ns))
real_env = cl._strategy_subprocess_env
cl._strategy_subprocess_env = lambda mode="live", **x: real_env(mode, **{"BLAVE_KLINE_SOURCE": "binance", **x})
check(cl._signal_state(name, epoch) is None, "C another data source")
cl._strategy_subprocess_env = real_env
check(cl._signal_state(name, epoch) is not None, "C …everything back: taken again")
make("tw_60m", "60min", "fetch_twfutures_ohlcv", "TXF")
path("tw_60m", "backtest_state.json").write_text(json.dumps(
    dict(good, bar_at=epoch - 3600 - epoch % 3600, code_hash=runner.__dict__.get("code_hash") or __import__("lib.strategy", fromlist=["x"]).code_hash(
        path("tw_60m", "strategy.py").read_bytes()), signal=dict(good["signal"], basis=cl._signal_basis("tw_60m")))))
check(cl._signal_state("tw_60m", epoch) is None, "C a Taiwan intraday bar: cannot be told newest, the scheduler computes it")

# ── W ──────────────────────────────────────────────────────────────────────────────────────
from strategy_transfer import ORDERS_RE, preview_refusal  # noqa: E402

HEAD = "import numpy as np\nfrom lib.data import fetch_kline\nfrom lib.notify import make_sender\nSYMBOL = 'BTCUSDT'\nN: int = 20\n"
DEFS = "def fetch_data(h, n=N):\n    return fetch_kline(SYMBOL)\ndef compute_signals(d):\n    return d\n"
MAIN = "if __name__ == '__main__':\n    from lib.runner import run\n    run(locals(), fetch_data, compute_signals, make_sender())\n"
check(preview_refusal(HEAD + DEFS + MAIN) == "", "W imports, constants, functions, run(...)", preview_refusal(HEAD + DEFS + MAIN))
check(preview_refusal(HEAD + DEFS + "from lib.runner import run\nrun(globals(), fetch_data, compute_signals)\n") == "", "W run(...) without the main block")
IN = lambda line: HEAD + DEFS.replace("    return d\n", f"    {line}\n    return d\n") + MAIN  # noqa: E731
for why, src in {
    # what the order scan does not see (recheck P2-2)
    "urlopen with a body": IN("from urllib.request import Request, urlopen; urlopen(Request('http://x', data=b'1'))"),
    "http.client": IN("import http.client"), "httpx": IN("import httpx"), "a session": IN("import requests"),
    "an exchange SDK": IN("from hyperliquid.exchange import Exchange"), "os.popen": IN("import os"),
    "websocket": IN("import websocket"), "manager": IN("from manager import flatten"),
    "lib.portfolio": IN("from lib import portfolio"), "lib.portfolio 2": IN("import lib.portfolio as x"),
    "lib.unconfirmed": IN("from lib.unconfirmed import resolve"), "lib.guard": IN("from lib import data, guard"),
    "bare lib": IN("import lib"), "a file in lib/": IN("from lib.my_orders import go"), "a file beside it": IN("import helper"),
    "relative": IN("from . import helper"),
    # the top level does something
    "a call": HEAD + "print('x')\n" + DEFS + MAIN, "a constant that calls": HEAD + "X = fetch_kline('BTCUSDT')\n" + DEFS + MAIN,
    "a loop": HEAD + "for i in (1,):\n    pass\n" + DEFS + MAIN, "try": HEAD + "try:\n    X = 1\nexcept ValueError:\n    pass\n" + DEFS + MAIN,
    "a class": HEAD + "class A:\n    x = open('f')\n" + DEFS + MAIN, "a decorator": HEAD + DEFS.replace("def fetch", "@go\ndef fetch") + MAIN,
    "a default that calls": HEAD + DEFS.replace("n=N", "n=open('f')") + MAIN,
    "an attribute set": HEAD + "np.x = 1\n" + DEFS + MAIN, "del": HEAD + "del SYMBOL\n" + DEFS + MAIN,
    "after run": HEAD + DEFS + MAIN + "    print(1)\n", "after main": HEAD + DEFS + MAIN + "print(1)\n",
    "before run": HEAD + DEFS + MAIN.replace("    run(", "    print(1)\n    run("),
    "main with else": HEAD + DEFS + MAIN + "else:\n    print(1)\n", "another test": HEAD + DEFS + MAIN.replace("'__main__'", "'x'"),
    "run given a call": HEAD + DEFS + MAIN.replace("make_sender()", "open('f')"),
    "run given a call inside": HEAD + DEFS + MAIN.replace("make_sender()", "[make_sender(), open('f')]"),
    # not lib.runner's run
    "its own run": HEAD + DEFS + "def run(*a):\n    pass\n" + MAIN, "run set": HEAD + "run = SYMBOL\n" + DEFS + MAIN,
    "run elsewhere": HEAD + DEFS + MAIN.replace("lib.runner", "lib.strategy"), "another as run": HEAD + DEFS + MAIN.replace("import run", "import mcpt as run"),
    "no run": HEAD + DEFS, "empty": "", "not python": "def (", "null": "x = 1\0",
}.items():
    check(preview_refusal(src) != "", f"W not run: {why}")
# the two calls that pass, each in one shape
PATH = "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).parent.parent.parent))\n"
RUN = DEFS + MAIN
for why, src in {
    "the templates' sys.path line": PATH + HEAD + RUN, "max of constants": HEAD + "A, B = 3, 5\nW = max(A * 2, B, N + 1)\n" + RUN,
    "a list without repeats": HEAD + "U = ['a', 'b', 'a']\nU = list(dict.fromkeys(U))\n" + RUN,
    "tuple(range)": HEAD + "M = tuple(range(1, 13))\n" + RUN, "a keyword": HEAD + "S = sorted((3, 1), reverse=True)\n" + RUN,
}.items():
    check(preview_refusal(src) == "", f"W run: {why}", preview_refusal(src))
for why, src in {
    # one step off the sys.path line
    "append": PATH.replace("insert(0, ", "append("), "another index": PATH.replace("insert(0", "insert(1"),
    "one parent more": PATH.replace(".parent)", ".parent.parent)"), "one parent less": PATH.replace(".parent.parent.parent", ".parent.parent"),
    "a literal path": PATH.replace("str(Path(__file__).parent.parent.parent)", "'/tmp/x'"),
    "resolve()": PATH.replace("Path(__file__)", "Path(__file__).resolve()"), "another file": PATH.replace("__file__", "SYMBOL"),
    "without str": PATH.replace("str(Path(__file__).parent.parent.parent)", "Path(__file__).parent.parent.parent"),
    "an extra argument": PATH.replace("parent))\n", "parent), 1)\n"), "its value kept": PATH.replace("sys.path.insert", "X = sys.path.insert"),
    "another sys": PATH.replace("import sys", "import pathlib as sys"), "another Path": PATH.replace("import Path", "import PurePath as Path"),
    "Path set": PATH.replace("sys.path.insert", "Path = 1\nsys.path.insert"), "its own str": PATH + "def str(x):\n    return x\n",
    "its own __file__": PATH.replace("sys.path.insert", "__file__ = '/tmp/a/b/c/d'\nsys.path.insert"),
    "sys.path set": PATH + "sys.path = []\n", "sys.path[0] set": PATH + "sys.path[0] = 'x'\n",
}.items():
    check(preview_refusal(src + HEAD + RUN) != "", f"W not run: sys.path, {why}")
for why, line in {
    # one step off a constant made by a builtin
    "a function's result": "X = max(np.max((1, 2)), 3)", "a method": "X = 'a,b'.split(',')", "an attribute": "X = max(np.pi, 3)",
    "a name nobody set": "X = max(Q, 3)", "a function passed": "def f(x):\n    return x\nX = max((1, 2), key=f)",
    "a lambda": "X = max((1, 2), key=lambda x: x)", "a comprehension": "X = list(i for i in (1, 2))", "a list comprehension": "X = [int(i) for i in (1,)]",
    "a constant holding a function": "F = [fetch_kline]\nX = list(F)", "a constant replaced by an import": "A = 1\nfrom numpy import pi as A\nX = max(A, 1)",
    "set later": "X = max(A, 1)\nA = 2", "** unpacked": "D = {'a': 1}\nX = dict(**D)", "* unpacked": "D = (1, 2)\nX = max(*D)",
    "no assignment": "max(1, 2)", "its own max": "X = max(1, 2)\ndef max(*a):\n    return a", "max set": "max = 1\nX = min(max(1, 2), 3)",
    "max imported": "from numpy import max\nX = max(1, 2)", "dict set": "dict = 1\nX = dict.fromkeys((1, 2))", "a star import": "from numpy import *",
    "a subscript": "D = (max, 1)\nX = D[0](1, 2)", "map": "X = list(map(int, ('1',)))", "type": "X = type('A', (), {})", "str": "X = str(1)",
    **{f: f"X = {f}('1')" for f in ("open", "eval", "exec", "compile", "__import__", "input", "print", "vars", "breakpoint")},
    "getattr": "X = getattr(np, 'pi')", "open inside": "X = len(open('f'))", "an annotation that calls": "X: max(1, 2) = 1",
    "a walrus": "X = max((Y := 1), 2)", "a conditional": "X = max(1 if N else 2, 3)", "an f-string": "X = len(f'{N}')",
}.items():
    check(preview_refusal(HEAD + line + "\n" + RUN) != "", f"W not run: constant, {why}")
check(preview_refusal(HEAD + DEFS + MAIN.replace("    run(", "    try:\n        s = make_sender()\n    except Exception:\n        s = print\n    run(")) != "",
      "W not run: a try around make_sender()")
at = WS / "strategies" / "x"
check(preview_refusal(PATH + HEAD + RUN, (str(at), str(WS))) == "" and preview_refusal(PATH + HEAD + RUN, (str(at / "deeper"), str(WS))) != ""
      and preview_refusal(PATH + HEAD + RUN, (str(Path(BASE) / "elsewhere" / "x"), str(WS))) != "", "W the sys.path line must land on the workspace")
shadow = Path(BASE) / "shadow"
shadow.mkdir()
check(preview_refusal(HEAD + DEFS + MAIN, (str(shadow), str(WS))) == "", "W the workspace's own lib/ is no stand-in")
for f in ("numpy.py", "lib"):
    (shadow / f).mkdir()
    check(preview_refusal(HEAD + DEFS + MAIN, (str(shadow), str(WS))) != "", f"W a {f} beside the strategy stands in for the package")
    (shadow / f).rmdir()
# a name taken from a lib module is a function, a class or a value; a package is imported directly
VIA = lambda line, use="0": preview_refusal(IN(f"{line}; x = {use}"), (str(at), str(WS)))  # noqa: E731
for why, line, use in (
    ("a function", "from lib.data import fetch_kline as f", "f('BTCUSDT')"), ("a module's function", "from lib import data", "data.fetch_kline('BTCUSDT')"),
    ("a module by another name", "import lib.exits as ex", "ex.apply_exits"), ("a module by its full name", "import lib.costs", "lib.costs.fee_for"),
    ("pandas' own names", "import pandas as pd", "pd.api.types, np.random"), ("two modules", "from lib import costs, exits", "(costs.x, exits.y)"),
):
    check(VIA(line, use) == "", f"W run: {why} of lib", VIA(line, use))
for why, line, use in (
    ("imported from it", "from lib.data import json", "0"), ("…by another name", "from lib.notify import json as j", "0"),
    ("…one the list has", "from lib.data import pd", "0"), ("…another lib module", "from lib.data import _winreplace", "0"),
    ("read off it", "from lib import data", "data.json"), ("…by another name", "import lib.data as d", "d.json"),
    ("…by its full name", "import lib.data", "lib.data.json"), ("the module handed on", "from lib import data", "[data]"),
    ("…by its full name", "import lib.data", "[lib.data]"), ("lib handed on", "import lib.data", "[lib]"),
    ("another lib module off lib", "import lib.data", "lib.portfolio"), ("its namespace", "from lib import data", "data.__dict__"),
):
    check(VIA(line, use) != "", f"W not run: a package of lib's, {why}")
check(all(ORDERS_RE.search(t) for t in ("sys.modules", "from sys import modules")) and not ORDERS_RE.search("sys.path  # modules"), "W the loaded modules are in the word scan")
doc = re.search(r"^ORDERS = (re\.compile\(.*?re\.I\))$", Path(ROOT, "references", "cloud-handoff.md").read_text(encoding="utf-8"), re.M | re.S)
check(doc and eval(doc.group(1), {"re": re}).pattern == ORDERS_RE.pattern, "W the word scan is the one references/cloud-handoff.md gives")
from strategy_transfer import _PREVIEW_LIB  # noqa: E402
wired = re.search(r"^_LIB_OK = frozenset\((\{.*?\})\)", Path(ROOT, "lib", "venue_wiring.py").read_text(encoding="utf-8"), re.M | re.S)
check(wired and set(eval(wired.group(1))) == _PREVIEW_LIB, "W the lib modules a strategy computes with: the same list in lib/venue_wiring._LIB_OK")
from secret_code import SECRET_CODE_FILES  # noqa: E402
turn = Path(ROOT, "runtime", "agent_turn.py").read_text(encoding="utf-8").partition("PROTECTED_EDIT_RULES = [")[2].partition("\n]")[0]
loose = sorted(m for m in _PREVIEW_LIB if f'\n    "Edit(/lib/{m}.py)"' not in turn and f"lib/{m}.py" not in SECRET_CODE_FILES)
check(not loose, "W …and the agent can edit none of them: they run before the user saves an amount", loose)
# Pinned so that whoever changes the rule or the templates sees what the pages do for a new strategy.
shipped = sorted(Path(ROOT).glob("strategies/TEMPLATE_*.py")) + sorted(Path(ROOT).glob("examples/*/strategy.py"))
held = {f.parent.name: preview_refusal(f.read_text(encoding="utf-8"), (str(at), str(WS))) for f in shipped}
held = {k: v for k, v in held.items() if v}
check(len(shipped) == 11 and list(held) == ["twstock_momentum"], "W shipped files: all run but one, which wraps make_sender() in a try", held)
check(not any(ORDERS_RE.search(f.read_text(encoding="utf-8")) for f in shipped), "W …none is caught by the order scan")

# ── S / R: real clock, real subprocess, daily bars ──────────────────────────────────────────
for sub in ("strategies", "state"):
    shutil.rmtree(WS / sub)
    (WS / sub).mkdir()
for fn in ("_venue_symbol_refusal", "_stale_backtest_refusal", "_fx_refusal"):
    setattr(cl, fn, lambda *a: None)
cl._sync_strategy_crons = lambda names: None
cl._portfolio_trading_supported = lambda: True
cl._us_signal_refusal = lambda *a: None
pr.runtime_caps = lambda: {"accounts": 1}
cl.SIGNAL_PREVIEW_RETRY_S = 0.05
PUSHES = []
cl._ON_APPLIED = lambda: PUSHES.append({n: v["status"] for n, v in pr.signal_preview_items().items()})
BODY = '''
def fetch_data(h):
    import numpy as np, pandas as pd
    if False: fetch_kline(SYMBOL)
    end = pd.Timestamp.now("UTC").tz_localize(None).floor("1D") - pd.Timedelta(days={lag})
    idx = pd.date_range(end=end, periods=120, freq="1D")
    c = pd.Series(np.linspace(100, 200, 120), index=idx)
    {extra}
    return pd.DataFrame({{"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1.0}})
def compute_signals(d):
    import pandas as pd
    return pd.Series(0.75, index=d.index)
if __name__ == "__main__":
    from lib.runner import run
    run(locals(), fetch_data, compute_signals, None)
'''


def strat(name, lag=1, extra="pass", interval="1d"):
    make(name, interval, "fetch_kline", "BTCUSDT")
    s = path(name, "strategy.py")
    s.write_text(s.read_text().split("def fetch_data")[0] + BODY.format(lag=lag, extra=extra))


def settle(timeout=60):
    end = time.time() + timeout
    while time.time() < end and any(v["status"] in ("queued", "running") for v in pr.SIGNAL_PREVIEW.values()):
        time.sleep(0.05)
    return {n: (v["status"], v.get("err")) for n, v in pr.SIGNAL_PREVIEW.items()}


strat("ok1")
strat("late", extra="from lib.data import FeedNotPublished; raise FeedNotPublished('taker', idx[-1], end, end)")
strat("boom", extra='raise ValueError("bad column")')
strat("nodata", extra='raise ConnectionError("feed down")')
strat("short", extra='from lib.data import TwHistoryShort; raise TwHistoryShort("x")')
strat("nocal", extra='from lib.data import TwCalendarUnavailable; raise TwCalendarUnavailable("x")')
strat("typeb")
strat("direct")    # a Type A file that posts an order itself: lib/guard never sees it
path("direct", "strategy.py").write_text(path("direct", "strategy.py").read_text()
                                         + "    open('DIRECT_RAN', 'w').close()\n    import requests; requests.post('http://127.0.0.1:9')\n")
strat("vialib")    # …and one through a helper of the machine's own in lib/: its import is enough
(WS / "lib" / "my_orders.py").write_text(
    "from lib import order_paper, notify\ndef go():\n    open('VIALIB_RAN', 'w').close()\n    notify.make_sender()('sent')\n"
    "    order_paper.place_market_order({}, 'BTCUSDT', 'long', 1)\n    open('VIALIB_ORDERED', 'w').close()\n")
path("vialib", "strategy.py").write_text(path("vialib", "strategy.py").read_text() + "    from lib.my_orders import go; go()\n")
path("typeb", "strategy.py").write_text("print('trades by itself')\nopen('TYPE_B_RAN', 'w').close()\n")
make("fx", "1d", "fetch_forex_price", "EURUSD")
strat("live1")
path("live1").write_text('{"position": 1.0, "symbol": "BTCUSDT"}')
(WS / "manager" / "portfolio_config.json").write_text(json.dumps({"amounts": {"live1": 0}, "exchanges": {}}))
live_before = (path("live1").read_bytes(), os.stat(path("live1")).st_mtime_ns)
ack = cl._cmd_signal_preview({"names": ["ok1", "late", "boom", "nodata", "short", "nocal", "typeb", "fx", "live1", "direct", "vialib"]})
check(ack == {"started": ["ok1", "late", "boom", "nodata", "short", "nocal"], "ready": ["live1"],
              "skipped": {"typeb": "NOT_RUNNABLE", "fx": "NO_PREVIEW", "direct": "NOT_RUNNABLE", "vialib": "NOT_RUNNABLE"}},
      "R ack: started / ready / skipped", ack)
again = cl._cmd_signal_preview({"names": ["late"]})
check(again["started"] == ["late"], "R asked again while in flight: one run", again)
got = settle()
check(not (WS / "DIRECT_RAN").exists() and not (WS / "VIALIB_RAN").exists(), "R a file that sends its own order is not run")
check(got == {"ok1": ("ok", None), "late": ("failed", "BAR_NOT_READY"), "boom": ("failed", "EXIT"), "nodata": ("failed", "DATA"),
              "short": ("failed", "DATA"), "nocal": ("failed", "BAR_NOT_READY")},
      "R each strategy's own outcome", got)
check(pr.SIGNAL_PREVIEW["short"].get("why") == "HISTORY_SHORT" and "why" not in pr.SIGNAL_PREVIEW["nodata"],
      "R too few days of a free series is told apart from no data access", pr.SIGNAL_PREVIEW["short"])
check(any(p.get("ok1") == "ok" and p.get("late") in ("queued", "running", "failed") for p in PUSHES), "R a report after each one, not at the end")
row = pr.backtest_previews({"amounts": {}}, {}).get("ok1")
check(row and row["position"] == 0.75 and row["latest"] is True and "signal" not in row, "R its row is in backtest_previews", row)
check(not any(path(n).exists() for n in ("ok1", "late", "boom", "nodata")) and not (WS / "TYPE_B_RAN").exists()
      and not (WS / "state" / "bar_wait").exists() and not (WS / "state" / "heartbeat").exists(),
      "R no state.json, nothing scheduled, the Type B never ran")
check((path("live1").read_bytes(), os.stat(path("live1")).st_mtime_ns) == live_before, "R the live strategy's state untouched")
check(cl._cmd_signal_preview({"names": ["ok1"]}) == {"started": [], "ready": ["ok1"], "skipped": {}}, "R a current one is ready at once")
for i in range(pr.PREVIEW_EXTRA_MAX + 2):   # newer drafts must not push the asked one out
    make(f"d{i}", "1d", "fetch_kline", "BTCUSDT")
    from lib.strategy import code_hash
    path(f"d{i}", "backtest_state.json").write_text(json.dumps(
        {"type": "signal", "symbol": "BTCUSDT", "position": 1, "close": 1, "bar_at": 1, "code_hash": code_hash(path(f"d{i}", "strategy.py").read_bytes())}))
rows = pr.backtest_previews({"amounts": {}}, {})
check("ok1" in rows and len(rows) == pr.PREVIEW_EXTRA_MAX + 1, "R the drafts' cap does not drop it", sorted(rows))
for bad in ({}, {"names": []}, {"names": ["a"] * 2}, {"names": ["../x"]}, {"names": [f"s{i}" for i in range(21)]}, {"names": ["a"], "x": 1}, {"names": "a"}):
    try:
        cl._cmd_signal_preview(bad)
        check(False, f"R refused: {str(bad)[:40]}")
    except ValueError as e:
        check(str(e).startswith("BAD_ARGS"), f"R refused: {str(bad)[:40]}")
lib_runner = (WS / "lib" / "runner.py").read_bytes()
(WS / "lib" / "runner.py").write_bytes(lib_runner.replace(b"def _write_signal_preview(", b"def _x("))
pr.SIGNAL_PREVIEW.clear()
old = cl._cmd_signal_preview({"names": ["ok1"]})
check(old["skipped"] == {"ok1": "UPDATE_WORKSPACE"} and not pr.SIGNAL_PREVIEW, "R an older lib is never run (it would write state.json)", old)
(WS / "lib" / "runner.py").write_bytes(lib_runner)
lib_guard = (WS / "lib" / "guard.py").read_bytes()
(WS / "lib" / "guard.py").write_bytes(lib_guard.replace(b"def refuse_in_preview(", b"def _x("))
old = cl._cmd_signal_preview({"names": ["ok1"]})
check(old["skipped"] == {"ok1": "UPDATE_WORKSPACE"} and not pr.SIGNAL_PREVIEW, "R …nor a new runner beside an older guard (it lets orders through)", old)
(WS / "lib" / "guard.py").write_bytes(lib_guard)
# the file changed between the ack and its turn: read again right before the run
strat("swap")
real_acquire = cl._SIGNAL_SLOTS.acquire_shared


def swapped(name, mb):
    path("swap", "strategy.py").write_text(path("swap", "strategy.py").read_text() + "open('SWAP_RAN', 'w').close()\n")
    return real_acquire(name, mb)


cl._SIGNAL_SLOTS.acquire_shared = swapped
ack = cl._cmd_signal_preview({"names": ["swap"]})
got = settle().get("swap")
cl._SIGNAL_SLOTS.acquire_shared = real_acquire
check(ack["started"] == ["swap"] and got == ("failed", "NO_PREVIEW") and not (WS / "SWAP_RAN").exists(),
      "R changed while it waited its turn: not run", (ack, got))
# …and one that rewrites a file of its own in each run: never "ok", the save would not take it
strat("selfwrite", extra="import time, pathlib; pathlib.Path(__file__).with_name('p.txt').write_text(str(time.time()))")
cl._cmd_signal_preview({"names": ["selfwrite"]})
got = settle().get("selfwrite")
check(got == ("failed", "NO_PREVIEW") and cl._signal_state("selfwrite") is None, "R its files changed during the run: not ok", got)
pr.SIGNAL_PREVIEW.clear()


def fresh(name="s1"):
    shutil.rmtree(path(name).parent, ignore_errors=True)
    strat(name)
    pr.SIGNAL_PREVIEW.clear()
    cl._cmd_signal_preview({"names": [name]})
    assert settle() == {name: ("ok", None)}, pr.SIGNAL_PREVIEW
    (WS / ".env").write_text("BINANCE_API_KEY=k\nBINANCE_SECRET_KEY=s\nBINANCE__A2_API_KEY=k2\nBINANCE__A2_SECRET_KEY=s2\n")
    doc = {"amounts": {"live1": 0}, "exchanges": {"live1": "binance"}, "allocations": {"live1": {"binance": 0}}}
    for f in ("portfolio_config.json", "amounts.ui.json"):
        (WS / "manager" / f).write_text(json.dumps(doc))
    shutil.rmtree(WS / "state", ignore_errors=True)
    (WS / "state").mkdir()


ALLOC = {"live1": {"binance": 0}, "s1": {"binance": 300}}
fresh()
out = cl._cmd_amounts({"allocations": ALLOC, "wait_account": "binance"})
gate = json.loads((WS / "state" / "signal_gate.json").read_text())
check(out.get("waiting") == ["s1"] and gate == {"s1": 0.75} and read("s1") == {"position": 0.75, "symbol": "BTCUSDT"},
      "S one save: amount, first state and the gate from it — no 0 first", (out, gate, read("s1")))
check(not [p.name for p in path("s1").parent.iterdir() if ".tmp" in p.name or p.name.endswith(".first")], "S no temporary file left")
check(cl._just_saved[1] == (), "S its first signal is in: nothing left for the scheduler's late start", cl._just_saved)
fresh()
path("s1", "backtest_state.json").unlink()
cl._cmd_amounts({"allocations": ALLOC})
check(cl._just_saved[1] == ("s1",), "S without a preview: the late start gets s1, never the live one", cl._just_saved)
cl._just_saved = (0, ())
cl._cmd_amounts({"allocations": {"live1": {"binance": 5}, "s1": {"binance": 400}}})
check(cl._just_saved[1] == (), "S a later save of the same strategies: none is new", cl._just_saved)

fresh()
path("s1", "backtest_state.json").unlink()
try:
    cl._cmd_amounts({"allocations": ALLOC, "wait_account": "binance"})
    check(False, "S without a preview: NO_SIGNAL_YET, as before")
except ValueError as e:
    check(str(e).startswith("NO_SIGNAL_YET") and read("s1") is None, "S without a preview: NO_SIGNAL_YET, as before", e)

fresh()
path("s1").write_text('{"position": -1.0, "symbol": "BTCUSDT"}')
old_t = time.time() - 9 * 86400
os.utime(path("s1"), (old_t, old_t))
check(cl._first_states(["s1"]) == {}, "S a state.json is there, however old: not touched")

fresh()
real_write = cl._write_first_states


def race(states):
    path("s1").write_text('{"position": 0.1, "symbol": "BTCUSDT"}')   # the scheduler's tick lands first
    return real_write(states)


cl._write_first_states = race
cl._cmd_amounts({"allocations": ALLOC, "wait_account": "binance"})
cl._write_first_states = real_write
gate = json.loads((WS / "state" / "signal_gate.json").read_text())
check(read("s1")["position"] == 0.1 and gate == {"s1": 0.1},
      "S a tick that landed after the check wins, and the wait starts from it", (read("s1"), gate))

fresh()


def race_bad(states):
    path("s1").write_text('{"position": NaN}')
    return real_write(states)


cl._write_first_states = race_bad
try:
    cl._cmd_amounts({"allocations": ALLOC, "wait_account": "binance"})
    check(False, "S …one that cannot be read refuses the save")
except RuntimeError as e:
    check(str(e).startswith("SAVE_FAILED") and not (WS / "state" / "signal_gate.json").exists()
          and "s1" not in json.loads((WS / "manager" / "portfolio_config.json").read_text())["amounts"],
          "S …one that cannot be read refuses the save, nothing left behind", e)
cl._write_first_states = real_write

fresh()
real_save = cl._save_amounts_all_or_nothing


def broken(*a, **k):
    raise RuntimeError("SAVE_FAILED: test")


cl._save_amounts_all_or_nothing = broken
try:
    cl._cmd_amounts({"allocations": ALLOC, "wait_account": "binance"})
except RuntimeError:
    pass
cl._save_amounts_all_or_nothing = real_save
check(read("s1") is None and not (WS / "state" / "signal_gate.json").exists(), "S a failed save leaves no state.json and no gate")

for hold in ("_signals_frozen", "_downtime_pending"):
    fresh()
    real = getattr(cl, hold)
    setattr(cl, hold, lambda: True)
    check(cl._first_states(["s1"]) == {}, f"S {hold}: left to the scheduler")
    setattr(cl, hold, real)

# ── F: writing a first state.json ──────────────────────────────────────────────────────────
MINE, TICK = {"position": 0.75, "symbol": "BTCUSDT"}, {"position": 0.1, "symbol": "BTCUSDT"}
sf = path("f1", "state.json")
real_link = os.link


def folder():
    """An empty strategy folder."""
    shutil.rmtree(sf.parent, ignore_errors=True)
    sf.parent.mkdir(parents=True)


def tick():
    """The scheduler's write (lib/execute.save_state): its own temp, then replaced over state.json."""
    t = sf.with_name("state.json.tmp")
    t.write_text(json.dumps(TICK))
    os.replace(t, sf)


def names():
    return sorted(p.name for p in sf.parent.iterdir())


folder()
made = cl._write_first_states({"f1": MINE})
check(read("f1") == MINE and list(made) == [str(sf)] and names() == ["state.json"], "F written once, nothing else in the folder", names())
check(cl._write_first_states({"f1": TICK}) == {} and read("f1") == MINE and names() == ["state.json"], "F one that is there is kept")
cl._undo_first_states(made)
check(names() == [], "F taken back when the save fails", names())

# at the same time as the scheduler
for when in ("before", "after"):
    def link(src, dst, _when=when, **k):
        if _when == "before":
            tick()
        real_link(src, dst, **k)
        if _when == "after":
            tick()
    folder()
    os.link = link
    try:
        made = cl._write_first_states({"f1": MINE})
    finally:
        os.link = real_link
    kept = read("f1") == TICK
    cl._undo_first_states(made)
    check(kept and sf.exists() and read("f1") == TICK and names() == ["state.json"],
          f"F a tick right {when} the link: its file stays, a failed save does not take it back", names())
lost = 0
for _ in range(300):
    folder()
    gate_ = threading.Barrier(2)
    th = threading.Thread(target=lambda: (gate_.wait(), tick()))
    th.start()
    gate_.wait()
    made = cl._write_first_states({"f1": MINE})
    th.join()
    cl._undo_first_states(made)
    lost += not sf.exists() or read("f1") != TICK or names() != ["state.json"]
check(lost == 0, "F 300 rounds beside a tick: the scheduler's file is the one left, every time", lost)

# killed on the way
for when in ("before", "after"):
    folder()
    r = subprocess.run([sys.executable, "-c", (
        "import os, sys\nsys.path[:0] = [%r, %r]\nimport command_listener as cl\nreal = os.link\n"
        "def link(a, b, **k):\n    if %r == 'after':\n        real(a, b, **k)\n    os._exit(9)\n"
        "os.link = link\ncl._write_first_states({'f1': %r})\n") % (os.path.join(ROOT, "runtime"), str(WS), when, MINE)],
        cwd=WS, env={**os.environ, "BLAVE_AGENT_WORKSPACE": str(WS)}, capture_output=True, text=True)
    left = [n for n in names() if n != "state.json"]
    check(r.returncode == 9 and sf.exists() == (when == "after") and (not sf.exists() or read("f1") == MINE) and len(left) == 1,
          f"F killed {when} the link: state.json is whole or not there", (r.returncode, names(), r.stderr[-200:]))
    check(not [p for p, _ in cl._strategy_inputs(str(sf.parent))], "F …what it left is no input of the strategy", left)
    if when == "before":
        check(cl._write_first_states({"f1": MINE}) and read("f1") == MINE, "F …the next save writes it")
    for n in left:
        os.utime(sf.with_name(n), (time.time() - 3600,) * 2)
    cl.atomic_file.sweep_runtime_temps(str(WS), str(WS / "state"))
    check(names() == ["state.json"] and read("f1") == MINE, "F …and the next start clears it", names())

# something is there already
out_ = Path(BASE) / "outside.txt"
for what in ("file", "link", "dangling link"):
    folder()
    out_.write_text("theirs")
    side, gone = sf.with_name("state.json.first"), Path(BASE) / "nowhere.txt"
    if what == "file":
        side.write_text("theirs")
    else:
        os.symlink(out_ if what == "link" else gone, side)
    cl._write_first_states({"f1": MINE})
    check(read("f1") == MINE and not sf.is_symlink() and out_.read_text() == "theirs" and not gone.exists() and os.path.lexists(side)
          and (what != "file" or side.read_text() == "theirs"), f"F a {what} beside it: untouched", names())
    folder()
    if what == "file":
        sf.write_text("theirs")
    else:
        os.symlink(out_ if what == "link" else gone, sf)
    was = os.lstat(sf).st_ino
    cl._undo_first_states(cl._write_first_states({"f1": MINE}))
    check(os.lstat(sf).st_ino == was and out_.read_text() == "theirs" and not gone.exists() and names() == ["state.json"],
          f"F state.json is a {what}: not written, not followed, not removed", names())
folder()
real_hex = cl.atomic_file.secrets.token_hex
cl.atomic_file.secrets.token_hex = lambda n=None: "0" * 12
try:
    os.symlink(out_, sf.with_name(".state.json.000000000000.tmp"))
    check(cl._write_first_states({"f1": MINE}) == {} and out_.read_text() == "theirs" and not sf.exists(), "F a link under the temporary name: left to the scheduler")
finally:
    cl.atomic_file.secrets.token_hex = real_hex

print(f"\n{'FAILED: ' + str(fails) if fails else 'all passed'}")
shutil.rmtree(BASE, ignore_errors=True)
sys.exit(1 if fails else 0)
