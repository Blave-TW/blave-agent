"""An added account's files under manager/accounts/<id>/ are written on a machine where that folder does not exist
yet: nothing else ever makes it (uid 29026, 12-22: 439 failed last_reconcile writes in 18 hours). No network, no order.

Run: cd blave-agent && .venv/bin/python tests/check_account_files_dir.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="acct-files-dir-")
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


# one account's process, its strategies on a fake account read: a long the bot holds, then the reads the guard makes
CHILD = r'''
import json, os, socket, sys
os.environ["BLAVE_ACCOUNT"] = sys.argv[1]
sys.path.insert(0, os.getcwd())
def _no_network(*a, **k):
    raise OSError("no network in this test")
socket.socket.connect = _no_network
from lib import portfolio
from manager import reconciler as rec
HELD = {"BTCUSDT": {"side": "long", "size": 200.0, "qty": 2.0, "exchange": "binance"}}
if len(sys.argv) > 2:   # only the spot scope: the folder is not made by the round's snapshot before it
    portfolio.spot_symbols = lambda: {"ETHUSDT"}
    portfolio.spot_scope(lambda s: 500.0)
    print("RESULT " + json.dumps(os.path.exists(portfolio._SPOT_SCOPE_PATH)))
    sys.exit(0)
portfolio.reconcile(lambda: dict(HELD), lambda *a, **k: None, threshold=1)
prev = rec._last_actual()
# the key now reads an empty account, three reads over a minute, while the strategy still holds its target
state = {}
for at in (1000, 1030, 1061):
    state, reason, fresh = rec.account_guard_decide(state, "binance", None, prev, portfolio.aggregate_portfolio(), {}, False, now=at)
# a spot strategy's coin stays in scope after the strategy leaves, until it is sold
portfolio.spot_symbols = lambda: {"ETHUSDT"}
portfolio.spot_scope(lambda s: 500.0)
portfolio.spot_symbols = lambda: set()
print("RESULT " + json.dumps({"prev": prev, "tripped": bool(reason) and fresh, "scope": sorted(portfolio.spot_scope(lambda s: 500.0))}))
'''


for acct, folder in (("binance__a2", "manager/accounts/binance__a2"), ("binance", "manager")):
    ws = os.path.join(BASE, acct)
    for d in ("manager", "state", "strategies/btc_trend"):
        os.makedirs(os.path.join(ws, d))
    os.symlink(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"))
    shutil.copy(os.path.join(ROOT, "manager", "reconciler.py"), os.path.join(ws, "manager"))
    doc = {"amounts": {"btc_trend": 200}, "exchanges": {"btc_trend": "binance"}, "allocations": {"btc_trend": {"binance": 200, "binance__a2": 200}}}
    for rel, text in ((".env", "BINANCE_API_KEY=k\nBINANCE_SECRET_KEY=s\nBINANCE__A2_API_KEY=k2\nBINANCE__A2_SECRET_KEY=s2\n"),
                      ("strategies/btc_trend/strategy.py", "SYMBOL = 'BTCUSDT'\n"),
                      ("strategies/btc_trend/state.json", json.dumps({"symbol": "BTCUSDT", "position": 1})),
                      ("manager/portfolio_config.json", json.dumps(doc)), ("manager/amounts.ui.json", json.dumps(doc))):
        with open(os.path.join(ws, rel), "w") as f:
            f.write(text)
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}
    env.update({"BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE, "BLAVE_AGENT_WORKSPACE": ws, "BLAVE_CLOCK_PROBE": "0"})
    r = subprocess.run([sys.executable, "-c", CHILD, acct], cwd=ws, env=env, capture_output=True, text=True, timeout=120)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT ")), None)
    if line is None:
        check(False, f"{acct}: the process ran", r.stderr[-1500:])
        continue
    got = json.loads(line[7:])
    check(os.path.exists(os.path.join(ws, folder, "last_reconcile.json")) and "failed to write" not in r.stderr,
          f"{acct}: the round's snapshot is written", r.stderr[-600:])
    check((got["prev"].get("BTCUSDT") or {}).get("size") == 200.0, f"{acct}: the reconciler reads its last positions back", got["prev"])
    check(got["tripped"], f"{acct}: empty reads while a target is held stop the account (the guard needs those)", got)
    check(got["scope"] == ["ETHUSDT"], f"{acct}: a removed spot strategy's coin stays in scope until it is sold", got["scope"])
    shutil.rmtree(os.path.join(ws, "manager", "accounts"), ignore_errors=True)
    if os.path.exists(os.path.join(ws, "manager", "spot_scope.json")):
        os.remove(os.path.join(ws, "manager", "spot_scope.json"))
    alone = subprocess.run([sys.executable, "-c", CHILD, acct, "scope"], cwd=ws, env=env, capture_output=True, text=True, timeout=120)
    check("RESULT true" in alone.stdout, f"{acct}: the spot scope is written by a round that wrote nothing else there", alone.stderr[-600:])

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
