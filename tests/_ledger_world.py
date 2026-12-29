"""One workspace, several exchange accounts, a fake venue: for check_ledger_seed_accounts.py and check_order_log_torn.py.

Each account's rounds run in their own process (BLAVE_ACCOUNT decides the per-account paths at import), as on a machine:
`rounds(ws, account, n)` runs the real lib.portfolio.reconcile n times and returns what it did. The venue is a file per
account (acct_<id>.json, USD at a price of 100,000). No network; an exception out of reconcile() is reported, never hidden.
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import _own_tmp  # noqa: E402

_own_tmp.use()
SEED = "manager/ledger_seed.json"
LOG = "manager/orders.jsonl"
OLD = {"seeded_at": "2026-12-01T00:00:00", "own_only_basis": 1, "symbols": {}}
PX = 100000.0

CHILD = r'''
import json, logging, os, socket, sys
root, ws, code = sys.argv[1:4]
def _off(*a, **k): raise OSError("no network in this test")
socket.socket.connect = _off
sys.path.insert(0, root); os.chdir(ws); logging.disable(logging.CRITICAL)
from lib import guard, portfolio as pf
PX = 100000.0
A = os.environ.get("BLAVE_ACCOUNT") or "binance"
F = f"acct_{A}.json"
def acct():
    return json.load(open(F)) if os.path.exists(F) else 0.0
sent = []
def place(symbol, signed_diff, asset_spec, reduce_only=False, exchange=None, contributors=None):
    sent.append(round(signed_diff, 2)); json.dump(acct() + signed_diff, open(F, "w"))
    return {"avg_price": PX, "executed_qty": abs(signed_diff) / PX, "exchange": exchange}
def positions():
    v = acct()
    return {"BTCUSDT": {"side": "long" if v > 0 else "short", "size": abs(v), "qty": abs(v) / PX}} if v else {}
pf._qty_reader = lambda: (lambda k: acct() / PX)
import time
CLOCK, _now = "clock.json", time.time   # seconds ahead of the machine, kept over a restart
ahead = [json.load(open(CLOCK)) if os.path.exists(CLOCK) else 0]
time.time = lambda: _now() + ahead[0]
def later(dt):
    ahead[0] += dt; json.dump(ahead[0], open(CLOCK, "w"))
def rounds(n, dt=0):
    out = []
    for _ in range(n):
        if dt: later(dt)
        try:
            pf.reconcile(positions, place); out.append(None)
        except Exception as e:
            out.append(f"{type(e).__name__}: {e}")
    return out
def book():
    try:
        return {k: round(v["size"] if v["side"] == "long" else -v["size"], 2) for k, v in pf.ledger_positions().items()}
    except Exception as e:
        return f"{type(e).__name__}: {e}"
def torn(cut):
    """From here on a fill reaches the log as its first `cut` characters: the write was cut (power cut, killed process)."""
    def half(order, strict=False):
        with open("manager/orders.jsonl", "a") as f:
            f.write(json.dumps({"ts": pf.datetime.utcnow().isoformat(), **order})[:cut])
    pf._append_reconciler_log = half
def refuse(cut):
    """From here on the disk takes `cut` characters of a fill's line, then none (full); the rest of the disk works."""
    class Full:
        def __init__(self, f): self.f, self.room = f, cut
        def __enter__(self): return self
        def __exit__(self, *a): self.f.close()
        def __getattr__(self, name): return getattr(self.f, name)
        def write(self, data):
            if not self.room: raise OSError(28, "No space left on device")
            n = self.f.write(data[:self.room]); self.room -= n
            return n
    pf.open = lambda path, *a, **k: Full(open(path, *a, **k)) if path == pf._ORDERS_LOG_PATH and a[:1] == ("a+b",) else open(path, *a, **k)
def move(usd):   # the user's own trade
    json.dump(acct() + usd, open(F, "w"))
def resume():
    guard.clear_halt("user", A if os.path.exists(guard.account_halt_path(A)) else None); guard.release_memory_halt()
ns = dict(globals()); ns["result"] = None
exec(code, ns)
halt = guard.halt_info()
print("@@" + json.dumps({"result": ns["result"], "sent": sent, "acct": round(acct(), 2), "book": book(),
                         "halt": (halt or {}).get("reason")}))
'''


def make(accounts=("binance", "binance__a2"), alloc=300, amount=100, seed=OLD):
    ws = os.path.join(tempfile.mkdtemp(prefix="ledger-world-"), "ws")
    for d in ("manager", "state", "strategies/good"):
        os.makedirs(os.path.join(ws, d))
    os.symlink(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"))   # the bound venue is told by lib/order_*.py
    env = ""
    for a in accounts:
        env += f"{a.upper()}_API_KEY=k-{a}\n{a.upper()}_SECRET_KEY=s-{a}\n"
    put(ws, ".env", env)
    cfg = {"amounts": {"good": amount}, "exchanges": {"good": "binance"}, "asset_specs": {}}
    scoped = [a for a in accounts if "__" in a]
    if scoped:
        cfg["allocations"] = {"good": {a: alloc for a in scoped}}
    put(ws, "manager/portfolio_config.json", cfg)
    put(ws, "strategies/good/state.json", {"symbol": "BTCUSDT", "position": 1})
    if seed is not None:
        put(ws, SEED, seed)
    return ws


def put(ws, path, body):
    with open(os.path.join(ws, path), "w") as f:
        f.write(body if isinstance(body, str) else json.dumps(body))


def raw(ws, path):
    try:
        with open(os.path.join(ws, path), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def seed(ws):
    return json.loads(raw(ws, SEED))


def run(ws, account, code):
    """`code` in one process of `account` (None = a machine with one account, no BLAVE_ACCOUNT)."""
    env = {k: v for k, v in os.environ.items() if k != "BLAVE_ACCOUNT"}
    if account:
        env["BLAVE_ACCOUNT"] = account
    r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, ROOT, ws, code], env=env, capture_output=True,
                       text=True, timeout=120)
    line = next((ln for ln in r.stdout.splitlines() if ln.startswith("@@")), None)
    assert line, f"child died: {r.stdout[-400:]} {r.stderr[-800:]}"
    return json.loads(line[2:])


def rounds(ws, account, n):
    return run(ws, account, f"result = rounds({n})")
