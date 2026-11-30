"""Saving the 下單設定 (command_listener._cmd_amounts): STALE_BACKTEST (spec agent-no-synthetic-klines-deployable §4.3,
acceptance 7). A strategy that goes from no amount to an amount is refused when its strategy.py is not the code of
its last successful backtest — the versions index's current version (or any stored one). A refused backtest
(look-ahead here) leaves the old stats.json in the picker; funding it would trade the refused code.

Real backtests: a temp workspace with this repo's lib/, each strategy run as its own `python strategy.py`.
  refused: v1 passed, v2 refused for look-ahead → paper and a real venue (OKX) both; after an 更新績效 run of the
    unfunded member rewrote stats.json with v2 → still refused; a version write that failed (stats.json written,
    current still v1) → refused, and passes after a rerun mints it
  saves: v1 as backtested; a fork-and-switch (new strategy, one passing backtest); a version restore back to v1;
    a DISPLAY_NAME-only rename (with and without a renaming lib); never versioned; Type B (no INTERVAL);
    an already-funded member; a member picked at 0
  the save path imports no lib.strategy and runs no workspace code (_in_workspace)
No network: the strategies make their own bars (the runner's no-lib-data warning is expected and ignored).

Run: cd blave-agent && .venv/bin/python tests/check_stale_backtest_gate.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="stale-backtest-gate-")
WS = os.path.join(BASE, "workspace")
shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
os.makedirs(os.path.join(WS, "manager"))
os.makedirs(os.path.join(WS, "state"))
with open(os.path.join(WS, "manager", "wait_for_bar.py"), "w") as f:
    f.write("# present\n")
open(os.path.join(WS, ".env"), "w").close()
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
os.chdir(WS)
import command_listener as cl  # noqa: E402

cl._sync_strategy_crons = lambda names: None
cl._portfolio_trading_supported = lambda: True

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


V1 = 'return (df["Close"] > df["Close"].rolling(20).mean()).astype(float)'
LEAK = 'return (df["Close"].shift(-1) > df["Close"]).astype(float)'
V3 = 'return (df["Close"] > df["Close"].rolling(30).mean()).astype(float)'


def source(name, signal, display="BTC 均線", interval='"1h"'):
    return textwrap.dedent(f'''\
        # Type:     A
        STRATEGY_NAME = "{name}"
        DISPLAY_NAME = "{display}"
        SYMBOL = "BTCUSDT"
        INTERVAL = {interval}
        START = "2025-01-01"
        END = None
        FEE = 0.0005
        MCPT = False
        import numpy as np
        import pandas as pd
        from lib.runner import run


        def fetch_data(hdrs):
            r = np.random.default_rng(3)
            idx = pd.date_range("2025-01-01", periods=600, freq="1h")
            c = 100 * np.exp(np.cumsum(r.normal(0, 0.01, 600)))
            return pd.DataFrame({{"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1.0}}, index=idx)


        def compute_signals(df):
            {signal}


        if __name__ == "__main__":
            run(globals(), fetch_data, compute_signals)
        ''')


def path(name):
    return os.path.join(WS, "strategies", name, "strategy.py")


def write(name, src):
    os.makedirs(os.path.dirname(path(name)), exist_ok=True)
    with open(path(name), "w", encoding="utf-8") as f:
        f.write(src)


def backtest(name, env=None):
    stats = os.path.join(WS, "strategies", name, "stats.json")
    r = subprocess.run([sys.executable, path(name)], cwd=WS, capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "BLAVE_MODE": "backtest", "MPLBACKEND": "Agg", "PYTHONPATH": WS, **(env or {})},
                       timeout=600)
    return r.returncode, r.stdout + r.stderr, os.path.exists(stats)


def current(name):
    try:
        with open(os.path.join(WS, "strategies", name, "versions", "index.json"), encoding="utf-8") as f:
            return json.load(f).get("current")
    except OSError:
        return None


def bind(lines):
    with open(os.path.join(WS, ".env"), "w") as f:
        f.write(lines)
    for p in ("portfolio_config.json", "amounts.ui.json"):
        try:
            os.remove(os.path.join(WS, "manager", p))
        except OSError:
            pass


def save(amounts):
    try:
        cl._cmd_amounts({"amounts": amounts})
    except ValueError as e:
        return str(e)
    return None


PAPER = "PAPER_API_KEY=paper\nPAPER_SECRET_KEY=paper\n"
OKX = "OKX_API_KEY=a\nOKX_SECRET_KEY=b\nOKX_PASSPHRASE=c\n"
import lib.order_okx as okx  # noqa: E402   (this repo's lib; the save looks the symbol up there)
okx.get_contract_rules = lambda env, sym: {"active": True}


def stale(err, name):
    return (err is not None and err.startswith(f"STALE_BACKTEST: 「{name}」")
            and "取消勾選" in err and "重跑回測" in err)


# v1 passes, v2 is refused for look-ahead: stats.json still v1's, the file v2
write("s_edit", source("s_edit", V1))
rc, out, has = backtest("s_edit")
check(rc == 0 and has and current("s_edit") == 1, f"v1 backtest passes and mints v1 ({rc}, {out[-200:]!r})")
for env, label in ((PAPER, "paper"), (OKX, "OKX")):
    bind(env)
    check(save({"s_edit": 100}) is None, f"v1 as backtested saves ({label})")
write("s_edit", source("s_edit", LEAK))
rc, out, has = backtest("s_edit")
check(rc != 0 and "偷看未來" in out and has and current("s_edit") == 1,
      "v2 is refused for look-ahead; v1's stats.json stays, current stays v1")
for env, label in ((PAPER, "paper"), (OKX, "OKX")):
    bind(env)
    err = save({"s_edit": 100})
    check(stale(err, "s_edit"), f"v2 funded → STALE_BACKTEST naming it ({label}): {err!r}")
    check(not os.path.exists(os.path.join(WS, "manager", "portfolio_config.json")), f"…nothing written ({label})")
bind(PAPER)
check(save({"s_edit": 0}) is None, "picked at 0 is not judged (no amount, no order)")
rc, out, _ = backtest("s_edit", {"BLAVE_MODE": "live", "BLAVE_STATS_REFRESH": "1"})
check(rc == 0 and current("s_edit") == 1, f"更新績效 of the unfunded member runs v2 and mints nothing ({rc})")
check(stale(save({"s_edit": 100}), "s_edit"), "…then funding it is still refused (the index is compared, not stats.json)")

# restore back to v1 through lib (as the 還原 button does) → saves
r = subprocess.run([sys.executable, "-c", "import lib.strategy as S, sys; S.restore('s_edit', 1)"], cwd=WS,
                   capture_output=True, text=True, env={**os.environ, "PYTHONPATH": WS})
check(r.returncode == 0, f"restore to v1 ran ({r.stderr[-200:]!r})")
bind(PAPER)
check(save({"s_edit": 100}) is None, "after a restore to v1 the save goes through")
check(save({"s_edit": 100}) is None, "an already-funded member saves again unjudged")

# fork-and-switch: a new strategy with one passing backtest
write("s_fork", source("s_fork", V3))
rc, _, has = backtest("s_fork")
bind(PAPER)
check(rc == 0 and has and save({"s_fork": 100}) is None, "fork-and-switch: the new strategy's first passing backtest saves")

# rename in chat: only DISPLAY_NAME changed — with an old lib and with a renaming lib
write("s_fork", source("s_fork", V3, display="改名後"))
bind(PAPER)
check(save({"s_fork": 100}) is None, "a DISPLAY_NAME-only change is not an edit (index still on the old name)")
lib_strategy = os.path.join(WS, "lib", "strategy.py")
with open(lib_strategy, encoding="utf-8") as f:
    lib_src = f.read()
with open(lib_strategy, "a", encoding="utf-8") as f:
    f.write("\nSTRATEGY_RENAME = 1\n")
bind(PAPER)
check(save({"s_fork": 100}) is None, "…also on a lib that renames (name-blind hash of the stored code)")
with open(lib_strategy, "w", encoding="utf-8") as f:
    f.write(lib_src)

# a version write that failed: stats.json written, current still the old version → refused; a rerun mints it
write("s_mintfail", source("s_mintfail", V1))
backtest("s_mintfail")
write("s_mintfail", source("s_mintfail", V3))
hook = os.path.join(WS, "sitecustomize.py")
with open(hook, "w") as f:
    f.write("import lib.runner as R\n"
            "def _boom(*a, **k):\n    raise OSError('disk full')\n"
            "R._mint_version = _boom\n")
rc, out, has = backtest("s_mintfail")
os.remove(hook)
check(rc == 0 and current("s_mintfail") == 1, f"a backtest whose version write failed still succeeds, current stays v1 ({rc})")
bind(PAPER)
check(stale(save({"s_mintfail": 100}), "s_mintfail"), "…funding it is refused (known, accepted false block)")
rc, _, _ = backtest("s_mintfail")
bind(PAPER)
check(rc == 0 and current("s_mintfail") == 2 and save({"s_mintfail": 100}) is None, "…a rerun mints v2 and the save goes through")

# not judged: never versioned, Type B
write("s_never", source("s_never", V1))
with open(os.path.join(WS, "strategies", "s_never", "stats.json"), "w") as f:
    json.dump({"symbol": "BTCUSDT"}, f)
bind(PAPER)
check(save({"s_never": 100}) is None, "never versioned (an old machine's strategy): not judged")
write("s_typeb", source("s_typeb", V1, interval="None").replace('INTERVAL = None\n', ''))
os.makedirs(os.path.join(WS, "strategies", "s_typeb", "versions"), exist_ok=True)
shutil.copy(os.path.join(WS, "strategies", "s_edit", "versions", "index.json"),
            os.path.join(WS, "strategies", "s_typeb", "versions", "index.json"))
check(save({"s_typeb": 100}) is None, "Type B (no INTERVAL): not judged")
os.makedirs(os.path.join(WS, "strategies", "s_broken", "versions"), exist_ok=True)
write("s_broken", source("s_broken", V1))
with open(os.path.join(WS, "strategies", "s_broken", "versions", "index.json"), "w") as f:
    f.write("{not json")
check(save({"s_broken": 100}) is None, "an unreadable index: not judged (fail-open)")

# the save path never loads workspace code: no lib.strategy import, no _in_workspace
write("s_edit", source("s_edit", LEAK))
probe = textwrap.dedent(f'''\
    import importlib.abc, os, sys
    sys.path.insert(0, {os.path.join(ROOT, "runtime")!r})
    class Block(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name == "lib.strategy" or name.startswith("lib.strategy."):
                raise ImportError("workspace lib.strategy imported by the save")
    import command_listener as cl
    cl._sync_strategy_crons = lambda names: None
    cl._in_workspace = lambda *a, **k: (_ for _ in ()).throw(AssertionError("_in_workspace called"))
    sys.meta_path.insert(0, Block())
    before = "lib.strategy" in sys.modules
    try:
        cl._cmd_amounts({{"amounts": {{"s_edit": 100}}}})
        print("SAVED")
    except ValueError as e:
        print("REFUSED", str(e).split(":")[0])
    print("IMPORTED" if "lib.strategy" in sys.modules and not before else "CLEAN")
    ''')
bind(PAPER)
r = subprocess.run([sys.executable, "-c", probe], cwd=BASE, capture_output=True, text=True, encoding="utf-8",
                   env={**os.environ, "PYTHONPATH": ""})
check(r.stdout.split() == ["REFUSED", "STALE_BACKTEST", "CLEAN"],
      f"the save path imports no lib.strategy and calls no _in_workspace ({r.stdout!r} {r.stderr[-300:]!r})")

shutil.rmtree(BASE, ignore_errors=True)
print("all ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
