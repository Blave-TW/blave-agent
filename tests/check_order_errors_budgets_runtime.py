"""manager/order_errors.json keeps four budgets of 5 (lib/portfolio._keep_order_error_rows): reconcile's
rejection rows (`leg`), parked orders waited for, those of symbols that send nothing, and every other row; the last two keep
more while the platform may not have read them (_said_here_only). The runtime's manual-close writer
(command_listener._record_manual_close_row) used to trim by position (rows[-5:]): after a parked row,
a close-all failure and 5 rejection rows, its row pushed the parked and the close-all rows out.
It now keeps the same budgets through the same function, looked up at call time on the workspace
module as it is on disk (_ws_portfolio): the listener is long-lived, and a workspace update replaces
lib/portfolio.py under it. A workspace without the function keeps its newest 5, as before.

Run: cd blave-agent && .venv/bin/python tests/check_order_errors_budgets_runtime.py
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "runtime")
BASE = tempfile.mkdtemp(prefix="oe-budgets-", dir=os.environ.get("SCRATCHPAD") or None)
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "manager"))
with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
    f.write("{}")
# the workspace's own lib, so an update can replace lib/portfolio.py under the listener
shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
PF = os.path.join(WS, "lib", "portfolio.py")
NEW = open(os.path.join(ROOT, "lib", "portfolio.py"), encoding="utf-8").read()
OLD = NEW.replace("def _keep_order_error_rows(", "def _keep_order_error_rows_not_yet(")   # a pre-update lib
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, RUNTIME)
os.chdir(WS)

spec = importlib.util.spec_from_file_location("command_listener", os.path.join(RUNTIME, "command_listener.py"))
cl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cl)

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


OE = os.path.join(WS, "manager", "order_errors.json")
ERR = "[order_reject:insufficient_margin] margin short"


def seed():
    rows = [{"kind": "order_unconfirmed", "park_id": "P1", "ts": "2026-11-20T00:00:00", "symbol": "BTCUSDT",
             "exchange": "okx", "error": "order P1 sent, no answer"},
            {"ts": "2026-11-20T00:00:01", "symbol": "ETHUSDT", "exchange": "okx",
             "error": "close-all: ETHUSDT not closed (reduce-only refused)"}]
    rows += [{"ts": f"2026-11-20T00:00:1{i}", "symbol": f"R{i}USDT", "exchange": "okx", "error": ERR,
              "leg": "entry", "silent": True} for i in range(5)]   # a rejection every round after them
    json.dump(rows, open(OE, "w"))


def syms():
    return [r["symbol"] for r in json.load(open(OE))]


def write_pf(text, mtime):
    with open(PF, "w", encoding="utf-8") as f:
        f.write(text)
    os.utime(PF, (mtime, mtime))


# ── the listener started on a workspace from before the two budgets ─────────
write_pf(OLD, time.time() - 100)
cl._in_workspace(cl._ws_portfolio)   # imported once, as a long-lived listener would have
seed()
try:
    cl._record_manual_close_row(["TXF"])
    raised = None
except Exception as e:  # noqa: BLE001
    raised = e
check(raised is None and syms() == ["R1USDT", "R2USDT", "R3USDT", "R4USDT", "*"],
      f"a workspace without the function: its newest 5, as before, nothing raised ({syms()}, {raised!r})")

# ── an update replaces lib/portfolio.py under the running listener ───────────
write_pf(NEW, time.time())
seed()
cl._record_manual_close_row(["TXF"])
s = syms()
check(json.load(open(OE))[-1].get("kind") == "manual_close_required", f"the manual-close row is written ({s})")
check("BTCUSDT" in s and "ETHUSDT" in s,
      f"after the update, same process: the parked and the close-all rows are still there ({s})")
check([x for x in s if x.startswith("R")] == [f"R{i}USDT" for i in range(5)],
      f"…and so are the 5 rejection rows: each budget keeps its own ({s})")

for i in range(3):
    cl._record_manual_close_row([f"TX{i}"])
other = [r for r in json.load(open(OE)) if not r.get("leg")]
check([r["symbol"] for r in other] == ["BTCUSDT", "ETHUSDT", "*", "*", "*", "*"] and len(syms()) == 11,
      f"more manual-close rows: the other budget keeps its newest 5, the rejection rows and the parked one untouched ({syms()})")
cl._record_manual_close_row(["TX4"])
check(syms()[0] == "BTCUSDT" and "ETHUSDT" not in syms() and len(syms()) == 11, f"…one more: the oldest other row goes, the parked one stays ({syms()})")

# ── a parked order waited for, and one just released: 5 of their own ────────────────────────────
from datetime import datetime, timedelta  # noqa: E402
import types  # noqa: E402
pf = types.SimpleNamespace(keep=cl._in_workspace(cl._ws_portfolio)._keep_order_error_rows)
ago = lambda s: (datetime.utcnow() - timedelta(seconds=s)).isoformat()  # noqa: E731
park = lambda n, **k: {"kind": "order_unconfirmed", "park_id": n, "ts": ago(900), "symbol": n, "exchange": "president", **k}  # noqa: E731
fail = lambda n, s=1: {"kind": "close_unconfirmed", "park_id": f"c{n}", "ts": ago(s), "symbol": f"C{n}", "exchange": "president"}  # noqa: E731
names = lambda rows: [r["symbol"] for r in pf.keep(rows, rows[-1])]  # noqa: E731
C = [f"C{i}" for i in range(9)]   # each says of one symbol that it is still open: none makes way for another inside 20 minutes
check(names([park("E")] + [fail(i, 1300) for i in range(9)]) == ["E"] + C[4:], "an entry waited for outlasts any number of close-all rows, which keep 5 too once over 20 minutes old")
check(names([park("E")] + [fail(i) for i in range(9)]) == ["E"] + C, "…all of them before that")
check(names([park("E", released=True, released_at=ago(10), filled=True, after_close_all=True)] + [fail(i) for i in range(9)]) == ["E"] + C, "…so does one told as left open a moment ago")
check(names([park("E", released=True, released_at=ago(400), filled=True, after_close_all=True)] + [fail(i) for i in range(9)]) == C, "…over 5 minutes ago: one row like any other")
M = [f"M{i}" for i in range(6)]
manual = [{"kind": "manual_close_required", "ts": ago(1), "symbol": f"M{i}", "exchange": "president"} for i in range(6)]
check(names([dict(fail(0), ts=ago(1140))] + manual) == ["C0"] + M, "a close without a report stays 20 minutes: its row is what says the position is still open")
check(names([dict(fail(0), ts=ago(1260))] + manual) == M, "…over that: it goes first")
check(names([dict(m, ts=ago(400)) for m in manual]) == M[1:], "a row of another kind over 5 minutes old: 5 of them")
check([names([dict(fail(0), kind="close_quota_out", ts=ago(s))] + manual)[0] for s in (10, 1260)] == ["C0", "M0"], "a close not sent again before midnight (close_quota_out) is said once: not pushed out while it is new")
why = lambda n, s=1, **k: {"ts": ago(s), "symbol": n, "exchange": "coinw", "error": "[order_reject:reduce_only_rejected] x", **k}  # noqa: E731
Q = [why(f"Q{i}", still_booked="occupied") for i in range(3)]
check(names(Q + manual) == ["Q0", "Q1", "Q2"] + M, "a close-all's failure that a closing order of the user's is behind: said once, not pushed out while it is new")
check(names([dict(q, still_booked="settling") for q in Q] + manual) == ["Q0", "Q1", "Q2"] + M, "…one that the exchange took no order of while it settled too")
check(names([dict(q, still_booked="region") for q in Q] + manual) == ["Q0", "Q1", "Q2"] + M, "…or for the region")
check(names([dict(q, ts=ago(400)) for q in Q] + manual) == M, "…over 5 minutes old: it goes first")
check(names([why("Q0")] + manual) == M, "…any other of a close-all's without a kind makes way: state/last_flatten.json lists it")
check(names([park("U", park_id=None)] + [fail(i) for i in range(9)]) == C, "a row nothing will release (no id) is not waited for")
check(names([park("E0"), park("A", released=True, released_at=ago(10), after_close_all=True), park("K", close_waits=True), park("R", released=True, released_at=ago(10)), park("Z", close_all=True), park("E1"), park("E2")])
      == ["E0", "A", "Z", "E1", "E2"], "more than 5 of them: a released one goes first, then a close, the older first")
check(names([park("E0"), park("K", reduce_only=True)] + [park(f"E{i}") for i in range(1, 5)]) == [f"E{i}" for i in range(5)], "…a close that keeps no other waiting (reduce_only alone) is a close too")
_ws = cl._in_workspace(cl._ws_portfolio)
_was = _ws._close_all_ahead, _ws._closed_all_since, _ws.ledger_positions
_ws._close_all_ahead, _ws._closed_all_since, _ws.ledger_positions = lambda *a: False, lambda *a: True, lambda *a: {"E": {"qty": 2.0}}
check([_ws._left_by_close_all(park("E", sent_at=time.time(), **k), "E@1") for k in ({"entry_waits": True}, {"reduce_only": True}, {"close_waits": True})] == [True, False, False],
      "a fill found after a close-all: an entry is told as left open, a close never")
_ws._close_all_ahead, _ws._closed_all_since, _ws.ledger_positions = _was
with open(OE, "w") as f:
    json.dump([], f)
sent, _was = [], (_ws._notify_best_effort, _ws.platform_tells)
_ws._notify_best_effort, _ws.platform_tells = lambda m, *a, **k: sent.append(m), lambda written: True
for q in Q:
    _ws._record_order_error(q["symbol"], "coinw", q["error"], {"still_booked": "occupied"})
for m in manual[:4]:
    _ws._record_order_error(m["symbol"], "president", "x", {"kind": m["kind"]})
time.sleep(0.3)   # what is pushed out is said from a thread
check(syms() == ["Q0", "Q1", "Q2"] + M[:4] and not sent, f"…three symbols at once and four other rows: all in the file, and this machine sends nothing in their place ({syms()}, {sent})")
_ws._notify_best_effort, _ws.platform_tells = _was
check(names([park(f"E{i}") for i in range(7)]) == [f"E{i}" for i in range(2, 7)], "…entries only: the oldest")

# ── a fresh listener that imported the old lib the normal way (e.g. _capital_open_book_keys, one line
#    before the manual-close write), then the update: _ws_portfolio's first look records the new mtime
#    on the stale module, so the function is not on it — read once more ──────────────────────────────
sys.modules.pop("lib.portfolio", None)
cl._ws_portfolio_mtime.clear()
write_pf(OLD, time.time() - 50)
cl._in_workspace(lambda: __import__("lib.portfolio"))
write_pf(NEW, time.time() + 5)
seed()
cl._record_manual_close_row(["TXF"])
s = syms()
check("BTCUSDT" in s and "ETHUSDT" in s and len([x for x in s if x.startswith("R")]) == 5,
      f"imported the normal way before the update: the parked and the close-all rows are still there ({s})")

shutil.rmtree(BASE, ignore_errors=True)
print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
