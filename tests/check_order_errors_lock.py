"""manager/order_errors.json has one writer at a time (lib/portfolio._order_errors_lock). No network, no keys.

Its rows are what the platform sends its notices from: one written over by another thread's or process's is told by nobody.
- executions that fail in the same instant: each symbol is told, by its row or by this machine
- two exchange accounts' processes, and the runtime's own writers of the file: no row lost
- the lock held by something that hangs, or impossible to open: the row is written all the same, this machine sends the
  notice too, and what waits (a close may) waits 2 s at most, once a minute

Run: cd blave-agent && .venv/bin/python tests/check_order_errors_lock.py
"""
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHILD = len(sys.argv) > 2 and sys.argv[1] == "--account"
TOP = os.environ["LOCK_TOP"] if CHILD else tempfile.mkdtemp(prefix="order-errors-lock-")
WS, BASE = f"{TOP}/ws", f"{TOP}/runtime"
if not CHILD:
    for d in (f"{WS}/manager", f"{WS}/state", f"{BASE}/current"):
        os.makedirs(d)
    shutil.copy(os.path.join(ROOT, "runtime", "events.py"), f"{BASE}/current/events.py")
    json.dump({"self_ledger": False}, open(f"{WS}/manager/portfolio_config.json", "w"))
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT", "BLAVE_MODE", "BLAVE_SIGNAL_PREVIEW", "BLAVECLAW_HOME"):
    if not (CHILD and k == "BLAVE_ACCOUNT"):
        os.environ.pop(k, None)
os.environ.update(BLAVE_AGENT_BASE=BASE, BLAVE_AGENT_HOME=BASE, BLAVE_AGENT_WORKSPACE=WS)
sys.path.insert(0, ROOT)
os.chdir(WS)

from lib import execute, guard, notify, portfolio  # noqa: E402

PATH, LOCK = "manager/order_errors.json", "state/order_errors.lock"
rows = lambda: json.load(open(PATH)) if os.path.exists(PATH) else []   # noqa: E731

if CHILD:   # writes its rows at the same instants as the other account's process; prints what was gone right after
    account, t0, n, gone = sys.argv[2], float(sys.argv[3]), int(sys.argv[4]), 0
    for i in range(n):
        time.sleep(max(0.0, t0 + i * 0.2 - time.time()))
        portfolio._record_order_error(f"{account}#{i}", account, "no answer")
        time.sleep(max(0.0, t0 + i * 0.2 + 0.1 - time.time()))
        gone += f"{account}#{i}" not in [r.get("symbol") for r in rows()]
    print(gone)
    sys.exit(0)

logging.disable(logging.CRITICAL)
guard.check_account = lambda *a, **k: None
sent, direct = [], []
execute._notify_fn = sent.append
notify.send_text = sent.append
portfolio._notify_best_effort = direct.append
fails = 0


def check(ok, msg):
    global fails
    print(("ok   " if ok else "FAIL ") + msg, flush=True)
    fails += not ok


def fresh():
    for f in (PATH, LOCK):
        if os.path.isdir(f):
            os.rmdir(f)
        elif os.path.exists(f):
            os.remove(f)
    getattr(portfolio, "_order_errors_no_wait", [0])[0] = 0.0
    del sent[:], direct[:]


def crash(symbol, gate=None):
    """What a TWAP that crashed does: its row is written there and then, from its own thread."""
    if gate:
        gate.wait()
    execute._tell_failed(symbol, "binance", RuntimeError("connection lost"), "twap:30m", None, 100.0, False, [], f"⚠️ TWAP execution error {symbol}", now=True)


def at_once(n):
    """n TWAPs that crash, all at the same instant; the symbols nobody is told about."""
    fresh()
    gate, names = threading.Barrier(n), [f"S{i}USDT" for i in range(n)]
    ts = [threading.Thread(target=crash, args=(s, gate)) for s in names]
    [t.start() for t in ts]
    [t.join() for t in ts]
    for _ in range(100):
        if len(rows()) + len(direct) >= n:
            break
        time.sleep(0.02)
    have = [r["symbol"] for r in rows()]
    return [s for s in names if s not in have and not any(s in m for m in sent + direct)]


def chases_at_once(n):
    """n chases whose book cannot be read, all at the same instant: what they leave for the next round to write."""
    gate, names = threading.Barrier(n), [f"S{i}USDT" for i in range(n)]

    def bbo():
        gate.wait()
        raise RuntimeError("connection lost")
    tools = {"venue": "binance", "bbo": bbo, **{k: lambda *a, **kw: {} for k in ("place", "status", "cancel")}}
    ts = [threading.Thread(target=execute._chase_thread, args=(s, 100.0, None, False, "binance", [], tools, threading.Event())) for s in names]
    [t.start() for t in ts]
    [t.join() for t in ts]


for n in (2, 4, 8):
    lost = [at_once(n) for _ in range(12)]
    check(not any(lost), f"{n} TWAPs that crash at the same instant, 12 times: each is told ({lost})")
    check(not sent, f"…by the platform ({sent})")
fresh()
portfolio.aggregate_portfolio = lambda: {}
for told in ([], [], [f"S{i}USDT" for i in range(4)]):
    chases_at_once(4)
    portfolio.reconcile(lambda: {}, lambda *a, **k: False, threshold=10, send_telegram_fn=sent.append)
    said = sorted(r["symbol"] for r in rows() if not r.get("silent"))
    check(said == told and not sent and not direct, f"4 chases that fail at the same instant, three rounds running: each is counted, the third is told ({said}, {sent}, {direct})")

fresh()
t0 = time.time() + 6
kids = [subprocess.Popen([sys.executable, "-W", "ignore", os.path.abspath(__file__), "--account", a, str(t0), "25"], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, cwd=WS, env={**os.environ, "LOCK_TOP": TOP, "BLAVE_ACCOUNT": a})
        for a in ("okx__a2", "okx__a3")]
lost = [k.communicate(timeout=60)[0].strip() for k in kids]
check(lost == ["0", "0"], f"two accounts' processes, 25 rows each at the same instants: none gone ({lost})")

# the runtime's writers (runtime/command_listener.py), and the other ones of lib/portfolio.py
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import command_listener as cl  # noqa: E402

cl.WORKSPACE = WS
for name, writes in (("the row of a close to do by hand", lambda: cl._record_manual_close_row("TXF")),
                     ("a removed account's rows", lambda: cl._release_account_close_rows("okx__a2")),
                     ("a refusal's words", lambda: cl._word_refusals_lifted("c1")),
                     ("a settled order", lambda: portfolio.mark_park_released("p1", True)),
                     ("an order that got its record", lambda: portfolio.name_unparked_rows("p9", "OLD", "okx", 0)),
                     ("rows that are over", lambda: portfolio.mark_rows_released(lambda r: False if r["symbol"] == "OLD" else None)),
                     ("an exchange's book that starts again", lambda: portfolio._reset_order_rows("okx__a2", datetime(2031, 1, 1))),
                     ("an order whose marker is gone", lambda: portfolio.mark_inflight_released({"x"}))):
    fresh()
    seed = [{"symbol": "OLD", "ts": "2030-01-01T00:00:00", "exchange": "okx", "inflight_id": "x", "close_id": "c1", "error": "e", "kind": "order_unconfirmed"}]
    if "record" in name:
        seed[0]["unparked"] = True
    elif "settled" in name:
        seed[0]["park_id"] = "p1"
    elif "account" in name or "book" in name:
        seed[0]["account"] = "okx__a2"
    json.dump(seed, open(PATH, "w"))
    with portfolio._file_lock(LOCK, 1):   # another writer read the file before this one, and writes after it
        t = threading.Thread(target=writes)
        t.start()
        time.sleep(0.4)
        json.dump(seed + [{"symbol": "NEW", "ts": "2030-01-01T00:00:01", "error": "e"}], open(PATH, "w"))
    t.join()
    now = {r["symbol"]: r for r in rows()}
    check("NEW" in now and ("*" in now or any(now["OLD"].get(f) for f in ("released", "halt_lifted")) or now["OLD"].get("park_id") == "p9"), f"{name}: waits for the other writer ({list(now)})")
fresh()
with portfolio._file_lock(LOCK, 1):
    t = time.monotonic()
    cl._record_manual_close_row("TXF")
    took = time.monotonic() - t
check(1.5 < took < 3.5 and [r["kind"] for r in rows()] == ["manual_close_required"], f"…2 s at most ({took:.1f}), then it writes")


# something holds it for good
fresh()
with portfolio._file_lock(LOCK, 1):
    t = time.monotonic()
    crash("BTCUSDT")
    first = time.monotonic() - t
    for i in range(4):
        crash(f"S{i}USDT")
    all_of_them = time.monotonic() - t
    check(1.8 < first < 3 and all_of_them - first < 1, f"held for good: 2 s once, the next ones not at all ({first:.1f}, {all_of_them:.1f})")
    check(len(rows()) == 5 and len(sent) == 5, f"…the rows are written and this machine sends each ({len(rows())}, {len(sent)})")
    orders = []
    portfolio._order_errors_no_wait[0] = 0.0
    portfolio.aggregate_portfolio = lambda: {}
    refused = lambda s, d, spec, **kw: (orders.append((s, time.monotonic())), (_ for _ in ()).throw(RuntimeError("margin")))[1]   # noqa: E731
    t = time.monotonic()
    portfolio.reconcile(lambda: {f"X{i}USDT": {"side": "long", "size": 100.0} for i in range(6)}, refused, threshold=10, send_telegram_fn=sent.append)
    check(len(orders) == 6 and orders[-1][1] - t < 3.5, f"…six exits of a round, each refused: all sent, 2 s of waiting between them ({[round(x - t, 1) for _, x in orders]})")
    check(portfolio._record_order_error("AUSDT", "okx", "e"), "…a caller that writes it again until it is written does not")
    portfolio._order_errors_no_wait[0] = time.monotonic() - 1
    t = time.monotonic()
    crash("ZUSDT")
    check(time.monotonic() - t > 1.8, "…a minute on it is waited for again")
fresh()
crash("BTCUSDT")
check(len(rows()) == 1 and not sent, f"let go of: the platform's again ({len(rows())}, {sent})")
fresh()
os.makedirs(LOCK)
t = time.monotonic()
crash("BTCUSDT")
check(time.monotonic() - t < 1 and len(rows()) == 1 and len(sent) == 1, f"cannot be opened: no wait, written, this machine sends it ({len(rows())}, {sent})")
fresh()
portfolio._record_order_error("BTCUSDT", "binance", "a", extra={"park_id": "p1", "kind": "order_unconfirmed"})
with portfolio._file_lock(LOCK, 1):
    portfolio.mark_park_released("p1", True)
check(rows()[0].get("released") is True, "a settled order's row is released without the lock too")
left = [f for f in os.listdir("manager") if f.endswith(".tmp")]
check(not left, f"no half-written copy is left ({left})")

os.chdir(ROOT)
shutil.rmtree(TOP, ignore_errors=True)
print("ALL OK" if not fails else f"{fails} FAILED")
sys.exit(bool(fails))
