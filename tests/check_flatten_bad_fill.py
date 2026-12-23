"""全部平倉 (manager/flatten.flatten) when the venue answers a close with a number that is not one (spec
reconciler-bad-files-2026-12-09 §2.2):
  - executed_qty NaN / inf: how much closed is not known — parked as an order of unknown outcome with no ids
    (lib/portfolio.park_or_halt: manual + HALT), no orders.jsonl row, the book not zeroed, last_flatten
    ok false with the key under `unconfirmed` (a close that may or may not have filled);
  - avg_price NaN with a real quantity: no price — the row is valued at the mark, no fill_price, the
    book zeroed as for any full close.

Drives flatten() end to end with Binance's real format_qty on fake contract rules — no network
(the fixture of tests/check_flatten_dust.py).

Run: cd blave-agent && .venv/bin/python tests/check_flatten_bad_fill.py
"""
import json
import math
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REPO_ENV = os.path.join(ROOT, ".env")


def _no_repo_env(event, args):
    if event == "open" and args and isinstance(args[0], (str, bytes)):
        if os.path.abspath(os.fsdecode(args[0])) == _REPO_ENV:
            raise RuntimeError("test tried to open the repo .env")


sys.addaudithook(_no_repo_env)
BASE = tempfile.mkdtemp(prefix="flatten-bad-fill-", dir=os.environ.get("SCRATCHPAD") or None)
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = BASE
os.environ.pop("BLAVE_AGENT_LOCAL", None)
os.environ.pop("BLAVE_ACCOUNT", None)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "manager"))
import flatten  # noqa: E402  (chdir's to ROOT — everything that writes is patched below)
import lib.order_binance as real_binance  # noqa: E402
import lib.portfolio as lp  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  -- {detail}"))
    fails += 0 if cond else 1


flatten.LOCK_PATH = os.path.join(BASE, "flatten.lock")
flatten.LAST_PATH = os.path.join(BASE, "last_flatten.json")
lp._SEED_LOCK_PATH = os.path.join(BASE, "ledger_seed.lock")
errors, rows, zeroed, parks = [], [], set(), []
flatten._record_order_error = lambda sym, vid, err, extra=None: errors.append((sym, vid, err, extra))
flatten._append_reconciler_log = lambda row: rows.append(row)
flatten.zero_ledger_symbols = lambda syms, venue=None: zeroed.update(syms)
flatten._kick_reconciler = lambda: None
flatten._asleep = lambda: frozenset()   # reads .env
flatten._wait_for_inflight = lambda *a, **k: []
lp.park_or_halt = lambda key, vid, err, signed, reduce_only, **kw: parks.append((key, vid, err)) or "halted"
CFG = {"self_ledger": True}
LEDGER = {}
flatten.load_portfolio_config = lambda: CFG
flatten.ledger_positions = lambda vid=None: {k: v for k, v in LEDGER.items() if vid is None or v.get("venue") == vid}
flatten._load_ledger_seed = lambda: {"seeded_at": "2026-01-01T00:00:00", "symbols": {}}
lp.book_ready = lambda config=None: True
lp.claim_unvenued_rows = lambda: None
lp.book_account_check = lambda env, vid: ("ok", "")
flatten.guard = types.SimpleNamespace(
    halted=lambda: True, trip_halt=lambda *a: None, restart_stopped=lambda: False,
    grant_halt_closes=lambda *a: None, hold_turn_money=lambda: None,
    HALT_PATH=os.path.join(BASE, "HALT"), AUDIT_PATH=os.path.join(BASE, "audit.jsonl"), account_halted=lambda a: False,   # flatten._pauses
    TurnMoneyBusy=type("TurnMoneyBusy", (RuntimeError,), {}))
flatten._read_env = lambda path=".env": {"BINANCE_API_KEY": "x", "BINANCE_SECRET_KEY": "x"}
real_binance.get_contract_rules = lambda env, sym: {"active": True, "step": "0.00100000", "min_qty": 0.001,
                                                     "min_notional": 5}
REPLY = {}
acct, order = types.ModuleType("lib.account_binance"), types.ModuleType("lib.order_binance")
acct.get_positions = lambda env, **k: [{"symbol": "BTCUSDT", "side": "long", "size": 0.05, "mark_price": 60000}]
order.format_qty = real_binance.format_qty
order.close_position_partial = lambda env, sym, side, size, client_order_id=None, **k: dict(REPLY)
sys.modules["lib.account_binance"], sys.modules["lib.order_binance"] = acct, order


def run(reply):
    for b in (errors, rows, parks):
        b.clear()
    zeroed.clear()
    REPLY.clear()
    REPLY.update(reply)
    if os.path.exists(flatten.LAST_PATH):
        os.remove(flatten.LAST_PATH)
    flatten._RUN.update(unconfirmed=set(), why={}, err={}, reply={}, first_err=None, venues=[])
    LEDGER.clear()
    LEDGER["BTCUSDT"] = {"side": "long", "size": 3000.0, "qty": 0.05, "venue": "binance"}
    flatten._LOCK = None
    res = flatten.flatten()
    if flatten._LOCK is not None:
        flatten._LOCK.close()
    return res, (json.load(open(flatten.LAST_PATH)) if os.path.exists(flatten.LAST_PATH) else {})


def finite_rows():
    return all(v is None or (isinstance(v, (int, float)) and math.isfinite(v))
               for r in rows for leg in r.get("legs") or []
               for v in (leg.get(f) for f in ("signed_diff", "signed_qty", "fill_price", "executed_qty")))


for bad in (float("nan"), float("inf"), "NaN"):
    res, last = run({"status": "filled", "executed_qty": bad, "avg_price": 60000.0})
    check(rows == [] and "BTCUSDT" not in zeroed and last.get("ok") is False
          and last.get("unconfirmed") == ["BTCUSDT"]
          and len(parks) == 1 and parks[0][0] == "BTCUSDT" and not parks[0][2].parkable(),
          f"executed_qty {bad!r}: parked with no ids (manual + HALT), no row, not zeroed, unconfirmed",
          (rows, sorted(zeroed), last.get("ok"), last.get("unconfirmed"), parks))

res, last = run({"status": "filled", "executed_qty": 0.05, "avg_price": float("nan")})
leg = (rows[0]["legs"][0] if rows else {})
check(finite_rows() and "fill_price" not in leg and leg.get("signed_diff") == -3000.0
      and "BTCUSDT" in zeroed and not parks,
      "avg_price NaN with the whole quantity: valued at the mark, no fill_price, closed and zeroed", (rows, parks))

print("check_flatten_bad_fill: " + ("all ok" if not fails else f"{fails} FAILED"))
sys.exit(1 if fails else 0)
