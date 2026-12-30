"""Bad files and bad numbers in reconcile (spec reconciler-bad-files-2026-12-09, batch 1). Numbers = the
spec's §八 acceptance rows.

A funded, routed strategy whose state.json cannot be traded from (half-written, empty, unreadable after
the retry, not an object, a field of the wrong type) or whose amount is not a number ≥ 0 keeps the share
it had in the previous snapshot as a stale share — the others on the key trade (1–2 below the
snapshot's own rules: a key the snapshot does not give holds what the book has beyond the others; no
snapshot and no key at all HALTs, never over a HALT already on). Nothing unreadable raises for the
machine. A fill whose quantity is not a number parks as manual + HALT; a price that is not a number is
no price; nothing non-finite reaches orders.jsonl or an order.

Fake order and account functions, the real lib.portfolio.reconcile(), no network. Every strategy has
stats.json `symbol` and strategy.py SYMBOL / INTERVAL unless a case is about having none; a first round
writes the previous snapshot unless a case is about not having one. Part M runs in a child process
started for one exchange account of a machine with several (BLAVE_ACCOUNT, per-account paths).

Run: cd blave-agent && .venv/bin/python tests/check_reconcile_bad_files.py
"""
import json
import logging
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.join(ROOT, "manager"))
ACCOUNT = "binance__a2" if "--account" in sys.argv else None
BASE = tempfile.mkdtemp(prefix="reconcile-bad-files-", dir=os.environ.get("SCRATCHPAD") or None)
os.chdir(BASE)
os.environ.pop("BLAVE_AGENT_LOCAL", None)
if ACCOUNT:
    os.environ["BLAVE_ACCOUNT"] = ACCOUNT   # before any lib import: paths are fixed at import
else:
    os.environ.pop("BLAVE_ACCOUNT", None)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

from lib import events, guard  # noqa: E402
from lib import portfolio as pf  # noqa: E402
from lib import unconfirmed as uc  # noqa: E402
from lib import execute as ex  # noqa: E402
import lib.venue_wiring as vw  # noqa: E402
import close_symbol as cs  # noqa: E402
import flatten as _sibling  # noqa: E402,F401  (close_symbol's own import of it: chdirs to the repo root)
os.chdir(BASE)

cs.wait_inflight = lambda ctx: []

fails = 0
NAN, INF = float("nan"), float("inf")
LONG = {"symbol": "BTCUSDT", "position": 1}
FLAT = {"symbol": "BTCUSDT", "position": 0}
HALF = '{"symbol":"BTCUSDT","posi'


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  -- {detail}"))
    fails += 0 if cond else 1


class _Cap(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


CAP = _Cap()
logging.getLogger().addHandler(CAP)
logging.getLogger().setLevel(logging.WARNING)
EVENTS = []
events.emit_target_stale = lambda strategy, keys, age_s: EVENTS.append((strategy, list(keys), age_s))


def _reset_process():
    guard._halt_flag = False
    for name, value in (("_stale_share_unsaved", None), ("_stale_share_last", {}),
                        ("_first_signal_unsaved", None), ("_baseline_seen", None), ("_baseline_wait", None),
                        ("_wait_state_loaded", False), ("_unconfigured_logged", False)):
        setattr(pf, name, value)
    for name in ("_stale_targets_logged", "_wake_hold_logged", "_pending_seen", "_order_error_notified",
                 "_unreadable_streak", "_unreadable_logged"):
        if hasattr(pf, name):
            getattr(pf, name).clear()
    pf._park_retry[:] = []
    EVENTS.clear()
    CAP.lines.clear()


def fresh(name, members, cfg=None, seed=True):
    """members: {strategy: (symbol | None, state[, amount])} — state an object written as JSON, a str as is.
    symbol None = no stats.json symbol, no SYMBOL (a strategy whose key cannot be told)."""
    w = os.path.join(BASE, name)
    shutil.rmtree(w, ignore_errors=True)
    for d in ("manager", "state", "strategies"):
        os.makedirs(os.path.join(w, d))
    os.chdir(w)
    if ACCOUNT:
        for d in ("manager", "state"):
            os.makedirs(os.path.join(d, "accounts", ACCOUNT))
    _reset_process()
    if cfg is None:
        cfg = {"amounts": {n: (m[2] if len(m) > 2 else 100) for n, m in members.items()},
               "exchanges": {n: "paper" for n in members}, "asset_specs": {}}
    json.dump(cfg, open("manager/portfolio_config.json", "w"))
    if seed:
        json.dump({"seeded_at": "2026-12-01T00:00:00", "own_only_basis": 1, "symbols": {}},
                  open("manager/ledger_seed.json", "w"))
    for n, (sym, state, *_) in members.items():
        os.makedirs(f"strategies/{n}")
        if sym:
            json.dump({"symbol": sym}, open(f"strategies/{n}/stats.json", "w"))
            open(f"strategies/{n}/strategy.py", "w").write(f'SYMBOL = "{sym}"\nINTERVAL = "1h"\n')
        else:
            open(f"strategies/{n}/strategy.py", "w").write('INTERVAL = "1h"\n')
        put(n, state)


def put(name, state):
    os.makedirs(f"strategies/{name}", exist_ok=True)
    with open(f"strategies/{name}/state.json", "w") as f:
        f.write(state if isinstance(state, str) else json.dumps(state))


def set_cfg(**kw):
    cfg = json.load(open("manager/portfolio_config.json"))
    cfg.update(kw)
    json.dump(cfg, open("manager/portfolio_config.json", "w"))


class Venue:
    """The account: fills what is sent at `price` (lots: executed_qty is the lot count).
    bad = {call number: {field: value}} overrides that reply."""

    def __init__(self, bad=None, price=100000.0, lots=False):
        self.held, self.sent, self.bad, self.n, self.price, self.lots = {}, [], bad or {}, 0, price, lots

    def positions(self):
        return {k: dict({"side": "long" if v > 0 else "short", "size": abs(v)},
                        **({"unit": "contracts"} if self.lots else {}))
                for k, v in self.held.items() if abs(v) > 1e-9}

    def place(self, symbol, signed_diff, asset_spec, reduce_only=False, exchange=None, contributors=None):
        self.n += 1
        self.sent.append((symbol, signed_diff, reduce_only))
        self.held[symbol] = self.held.get(symbol, 0.0) + signed_diff
        qty = abs(signed_diff) if self.lots else abs(signed_diff) / self.price
        reply = {"avg_price": self.price, "executed_qty": qty, "exchange": exchange}
        reply.update(self.bad.get(self.n, {}))
        return reply


def rounds(v, k=1, positions=None):
    for _ in range(k):
        pf.reconcile(positions or v.positions, v.place)


def orders_rows():
    try:
        lines = open("manager/orders.jsonl").read().splitlines()
    except OSError:
        return []
    return [json.loads(ln) for ln in lines if ln.strip()]


def strip_ts(rows):
    return [{k: v for k, v in r.items() if k != "ts"} for r in rows]


def _is_bad(x):
    if x is None:
        return False
    if isinstance(x, bool):
        return False
    try:
        return not math.isfinite(float(x))
    except (TypeError, ValueError):
        return True


def legs_finite():
    return all(not _is_bad(leg.get(f)) for r in orders_rows() for leg in r.get("legs") or []
               for f in ("signed_diff", "signed_qty", "fill_price", "executed_qty", "netted_qty"))


def sent_finite(v):
    return all(math.isfinite(s[1]) for s in v.sent)


def snap_row(key):
    try:
        return (json.load(open(pf._LAST_RECONCILE_PATH)).get("target") or {}).get(key) or {}
    except (OSError, ValueError):
        return {}


def halt_path():
    return guard.account_halt_path(ACCOUNT) if ACCOUNT else guard.HALT_PATH


def parked():
    try:
        return uc.load()
    except Exception:
        return None


def book(key="BTCUSDT"):
    row = pf.ledger_positions().get(key) or {}
    return (1 if row.get("side") == "long" else -1 if row.get("side") == "short" else 0) * float(row.get("size") or 0)


def entries(v, key="BTCUSDT", since=0):
    return [s for s in v.sent[since:] if s[0] == key and not s[2]]


def case(fn):
    try:
        fn()
    except Exception as e:  # one broken case reports, the others still run
        import traceback
        check(False, f"{fn.__name__} raised {type(e).__name__}: {e}", traceback.format_exc()[-800:])


def _perm_error_on(name):
    real = pf.load_json

    def load(path, **kw):
        if str(path).replace("\\", "/").endswith(f"strategies/{name}/state.json"):
            raise PermissionError(13, "Permission denied", path)
        return real(path, **kw)
    return real, load


if ACCOUNT:
    # ── M  one exchange account's process on a machine with several ─────────────────────────────
    def cfg_m(a, b):
        return {"amounts": {"a": 0, "b": 0}, "exchanges": {"a": "binance", "b": "binance"}, "asset_specs": {},
                "allocations": {"a": {ACCOUNT: a}, "b": {ACCOUNT: b}}}

    for bad in (NAN, INF, "x", -50, None):
        fresh("m21a", {"a": ("BTCUSDT", LONG), "b": ("BTCUSDT", LONG)}, cfg=cfg_m(100, 100))
        v = Venue()
        rounds(v)
        set_cfg(allocations={"a": {ACCOUNT: bad}, "b": {ACCOUNT: 100}})
        put("b", FLAT)
        n = len(v.sent)
        rounds(v, 3)
        row = snap_row("BTCUSDT")
        check(v.sent[n:] == [("BTCUSDT", -100.0, True)] and sent_finite(v) and row.get("stale_held") == 100
              and row.get("amount_unreadable") == ["a"],
              f"M 21a this account's allocations cell {bad!r}: its share held, the other member's exit goes",
              (v.sent[n:], row.get("stale_held"), row.get("amount_unreadable")))
    fresh("m10", {"a": (None, HALF)}, cfg=cfg_m(100, 0))
    rounds(Venue())
    check(os.path.exists(halt_path()) and not os.path.exists(guard.HALT_PATH)
          and " a " in str(json.load(open(halt_path())).get("reason")),
          "M 10 no snapshot, no key: this account's HALT, not the machine's", os.listdir("state"))
    fresh("m2", {"a": ("BTCUSDT", LONG)}, cfg=cfg_m(100, 0))
    v = Venue(bad={1: {"executed_qty": NAN}})
    rounds(v)
    check(os.path.exists(halt_path()) and not os.path.exists(guard.HALT_PATH) and legs_finite()
          and any(e.get("manual") and e.get("key") == "BTCUSDT" for e in (parked() or {}).values()),
          "M 2 a fill quantity that is not a number: manual park + this account's HALT")
    print(f"\n{fails} failure(s)")
    sys.exit(1 if fails else 0)


# ── 22  control: nothing unreadable — every order and orders.jsonl line as before ────────────
def item_22():
    GOLDEN22 = json.loads(r'''[[["BTCUSDT", 125.0, false], ["ETHUSDT", -30.0, false], ["BTCUSDT", -125.0, true], ["BTCUSDT", -75.0, false], ["ETHUSDT", 30.0, true], ["BTCUSDT", 25.0, true]], [{"action": "BUY", "symbol": "BTCUSDT", "signed_diff": 125.0, "exchange": "paper", "asset_spec": null, "contributors": [{"strategy": "a", "position": 1.0, "amount": 100.0, "contribution": 100.0}, {"strategy": "b", "position": 0.5, "amount": 50.0, "contribution": 25.0}], "legs": [{"signed_diff": 125.0, "reduce_only": false, "fill_price": 100000.0, "executed_qty": 0.00125, "exchange": "paper", "signed_qty": 0.00125}]}, {"action": "SELL", "symbol": "ETHUSDT", "signed_diff": -30.0, "exchange": "paper", "asset_spec": null, "contributors": [{"strategy": "c", "position": -1.0, "amount": 30.0, "contribution": -30.0}], "legs": [{"signed_diff": -30.0, "reduce_only": false, "fill_price": 100000.0, "executed_qty": 0.0003, "exchange": "paper", "signed_qty": -0.0003}]}, {"action": "SELL", "symbol": "BTCUSDT", "signed_diff": -200.0, "exchange": "paper", "asset_spec": null, "contributors": [{"strategy": "a", "position": -1.0, "amount": 100.0, "contribution": -100.0}, {"strategy": "b", "position": 0.5, "amount": 50.0, "contribution": 25.0}], "legs": [{"signed_diff": -125.0, "reduce_only": true, "fill_price": 100000.0, "executed_qty": 0.00125, "exchange": "paper", "signed_qty": -0.00125}, {"signed_diff": -75.0, "reduce_only": false, "fill_price": 100000.0, "executed_qty": 0.00075, "exchange": "paper", "signed_qty": -0.00075}]}, {"action": "BUY", "symbol": "ETHUSDT", "signed_diff": 30.0, "exchange": "paper", "asset_spec": null, "contributors": [{"strategy": "c", "position": 0.0, "amount": 30.0, "contribution": 0.0}], "legs": [{"signed_diff": 30.0, "reduce_only": true, "fill_price": 100000.0, "executed_qty": 0.0003, "exchange": "paper", "signed_qty": 0.0003}]}, {"action": "BUY", "symbol": "BTCUSDT", "signed_diff": 25.0, "exchange": "paper", "asset_spec": null, "contributors": [{"strategy": "a", "position": -1.0, "amount": 100.0, "contribution": -100.0}, {"strategy": "b", "position": 1.0, "amount": 50.0, "contribution": 50.0}], "legs": [{"signed_diff": 25.0, "reduce_only": true, "fill_price": 100000.0, "executed_qty": 0.00025, "exchange": "paper", "signed_qty": 0.00025}]}]]''')
    fresh("c22", {"a": ("BTCUSDT", LONG), "b": ("BTCUSDT", {"symbol": "BTCUSDT", "position": 0.5}),
                  "c": ("ETHUSDT", {"symbol": "ETHUSDT", "position": -1})},
          cfg={"amounts": {"a": 100, "b": 50, "c": 30}, "exchanges": {"a": "paper", "b": "paper", "c": "paper"},
               "asset_specs": {}})
    v = Venue()
    rounds(v)
    put("a", {"symbol": "BTCUSDT", "position": -1})
    rounds(v)
    put("c", {"symbol": "ETHUSDT", "position": 0})
    rounds(v, 2)
    put("b", {"symbol": "BTCUSDT", "position": 1})
    rounds(v)
    got22 = [v.sent, strip_ts(orders_rows())]
    if os.environ.get("PRINT_GOLDEN"):
        print(json.dumps(got22))
    got, want = json.loads(json.dumps(got22)), GOLDEN22

    def same(a, b):   # one round's orders across symbols come in no fixed order
        return sorted(json.dumps(x, sort_keys=True) for x in a) == sorted(json.dumps(x, sort_keys=True) for x in b)
    check(same(got[0], want[0]) and same(got[1], want[1]) and len(got[1]) == len(want[1]) == 5,
          "22 control: orders and orders.jsonl as before", got22)


case(item_22)


# ── 1  a price that is not a number: one entry, no non-finite anywhere ───────────────────────
def item_1():
    for bad in (NAN, "NaN", INF):
        fresh("c1", {"good": ("BTCUSDT", LONG)})
        v = Venue(bad={1: {"avg_price": bad}})
        rounds(v, 4)
        b = pf.ledger_positions().get("BTCUSDT") or {}
        check(len(entries(v)) == 1 and sent_finite(v) and legs_finite() and b.get("side") == "long"
              and abs(float(b.get("qty") or 0) - 0.001) < 1e-12,
              f"1 avg_price {bad!r} on the first fill: one entry in four rounds, the book has it",
              (v.sent, b))


case(item_1)


# ── 2  a fill quantity that is not a number: manual park + HALT, held after 啟動下單 ──────────
def item_2():
    fresh("c2", {"good": ("BTCUSDT", LONG)})
    v = Venue(bad={1: {"executed_qty": NAN}})
    rounds(v)
    rows = parked() or {}
    check(os.path.exists(halt_path()) and legs_finite()
          and any(e.get("manual") and e.get("key") == "BTCUSDT" for e in rows.values()),
          "2 executed_qty NaN: parked as manual, HALT, nothing non-finite in orders.jsonl", (rows, orders_rows()))
    guard.clear_halt("user")
    n = len(v.sent)
    rounds(v, 2)
    check(entries(v, since=n) == [], "2 after clear_halt two more rounds: no entry on the symbol", v.sent[n:])

    for field in ("book_qty", "netted_qty"):
        fresh("c2b", {"good": ("BTCUSDT", LONG)})
        v = Venue(bad={1: {field: NAN}})
        rounds(v)
        check(guard.halted() and legs_finite()
              and any(e.get("manual") for e in (parked() or {}).values()),
              f"2 {field} NaN: parked as manual + HALT too")
    fresh("c2l", {"good": ("BTCUSDT", LONG)})
    try:
        pf.book_late_fill("TXF", "capital", "TX2612", NAN, park_id="p1")
        got = None
    except Exception as e:
        got = e
    check(isinstance(got, ValueError) and orders_rows() == [] and not guard.halted(),
          "2 book_late_fill with lots that are not a number: refused before the append (the caller HALTs)",
          repr(got))


case(item_2)



# ── 2.1 / 2.2  a size that is not a number is never sent; orders.jsonl takes no non-finite leg ──
def item_2_1():
    fresh("c21g", {"good": ("BTCUSDT", LONG)})
    with open("manager/orders.jsonl", "w") as f:   # a book row from before: its cost is inf
        f.write('{"ts": "2026-12-08T00:00:00", "symbol": "BTCUSDT", "legs": [{"signed_diff": Infinity, '
                '"signed_qty": 0.001, "executed_qty": 0.001}]}\n')
    v = Venue()
    rounds(v, 2)
    check(sent_finite(v) and not [s for s in v.sent if s[0] == "BTCUSDT"],
          "2.1 a diff that is not a number (an inf book row) is never sent", v.sent)
    fresh("c22g", {"good": ("BTCUSDT", LONG)})
    pf._append_reconciler_log({"symbol": "BTCUSDT", "legs": [{"signed_diff": 100.0, "signed_qty": NAN}]})
    check(orders_rows() == [] and guard.halted(),
          "2.2 orders.jsonl refuses a leg with a NaN: not written, HALT as a failed append")


case(item_2_1)

# ── 3  a parked order read back with a number that is not one: stays parked, nothing booked ──
def item_3():
    for o in ({"status": "filled", "executed_qty": NAN, "avg_price": 100.0},
              {"status": "filled", "executed_qty": 0.001, "avg_price": NAN},
              {"status": "filled", "executed_qty": 0.001, "avg_price": INF},
              {"status": "filled", "executed_qty": INF, "avg_price": 100.0}):
        check(uc.outcome(o, ("filled",)) is None, f"3 outcome({o}) is not known")
    def park():
        fresh("c3", {"good": ("BTCUSDT", LONG)})
        err = uc.OrderOutcomeUnknown("timeout", venue="paper", venue_symbol="BTCUSDT", order_id="O1")
        return uc.park("BTCUSDT", err, 100.0, False, venue="paper")

    for res in ((NAN, 100000.0), (0.001, INF), (INF, 100000.0)):
        pid = park()
        pf._settle_parked(query=lambda e, res=res: res, cancel=lambda e: False)
        check(pid in (parked() or {}) and orders_rows() == [],
              f"3 _settle_parked: a query answering {res} keeps it parked, books nothing")
    for qty, px in ((NAN, 100000.0), (0.001, NAN), (INF, 100000.0), (0.001, INF)):
        pid = park()
        try:
            uc.resolve("BTCUSDT", qty, px)
            got = None
        except Exception as e:
            got = e
        check(isinstance(got, ValueError) and pid in (parked() or {}) and orders_rows() == [],
              f"3 resolve({qty}, {px}) refused, the park stays", repr(got))
    pid = park()
    try:
        pf.book_unconfirmed("BTCUSDT", (parked() or {})[pid], NAN, 100000.0, "user", pid=pid)
        got = None
    except Exception as e:
        got = e
    check(isinstance(got, ValueError) and orders_rows() == [] and not guard.halted(),
          "3 book_unconfirmed with a quantity that is not a number: refused before the append (no HALT)",
          repr(got))


case(item_3)


# ── 4  TWAP / chase finish, a slice, close_symbol's partial close ─────────────────────────────
def _close_ctx(reply, held=0.003):
    acct, order = types.ModuleType("lib.account_bingx"), types.ModuleType("lib.order_bingx")
    pos = [{"symbol": "BTCUSDT", "side": "long", "size": held, "mark_price": 100000.0}]
    acct.get_positions = lambda env: list(pos)
    acct.get_equity = lambda env: {"equity": 1000}
    order.get_open_orders = lambda env, sym: []
    order.cancel_all_orders = lambda env, sym: True
    order.format_qty = lambda env, sym, size: size

    def close(env, sym, side, size, client_order_id=None):
        pos[:] = [dict(pos[0], size=held - 0.001)]
        return reply
    order.close_position_partial = close
    return cs.Ctx(venue="bingx", sym="BTCUSDT", side="long", env={}, key="k", generic=True, acct=acct, order=order)


def item_4():
    for kw in ({"filled_usd": NAN, "vwap": 100000.0, "filled_base": 0.001},
               {"filled_usd": 100.0, "vwap": NAN, "filled_base": 0.001},
               {"filled_usd": 100.0, "vwap": 100000.0, "filled_base": NAN},
               {"filled_usd": INF, "vwap": 100000.0, "filled_base": 0.001}):
        fresh("c4", {"good": ("BTCUSDT", LONG)})
        ex._finish("BTCUSDT", 100.0, None, False, "paper", [], "twap", kw["filled_usd"], kw["vwap"], False,
                   filled_base=kw["filled_base"])
        rows = parked() or {}
        check(orders_rows() == [] and os.path.exists(halt_path())
              and any(e.get("manual") and e.get("key") == "BTCUSDT" for e in rows.values()),
              f"4 _finish {kw}: not written, parked as manual + HALT", (orders_rows(), rows))
    fresh("c4s", {"good": ("BTCUSDT", LONG)})
    _real_apo = vw.auto_place_order
    vw.auto_place_order = lambda *a, **k: {"avg_price": 100000.0, "executed_qty": NAN, "exchange": "paper"}
    stop, why = threading.Event(), {}
    try:
        ex._place_or_park("BTCUSDT", 100.0, None, False, "paper", [], stop, why)
        raised = False
    except RuntimeError:
        raised = True
    vw.auto_place_order = _real_apo
    check(raised and stop.is_set() and why.get("stop") == "unknown"
          and any(e.get("manual") for e in (parked() or {}).values()),
          "4 a slice whose fill quantity is not a number stops the execution and parks it")



    for reply, label in (({"executed_qty": NAN, "avg_price": 100000.0}, "executed_qty NaN"),
                         ({"executed_qty": INF, "avg_price": 100000.0}, "executed_qty inf")):
        fresh("c4c", {"good": ("BTCUSDT", LONG)})
        with open("manager/orders.jsonl", "w") as f:
            f.write(json.dumps({"ts": "2026-12-08T00:00:00", "symbol": "BTCUSDT", "exchange": "bingx",
                                "legs": [{"signed_diff": 300.0, "signed_qty": 0.003, "executed_qty": 0.003,
                                          "exchange": "bingx"}]}) + "\n")
        cs.run_close(_close_ctx(reply))
        rows = parked() or {}
        check(legs_finite() and len(orders_rows()) == 1 and abs(book() - 300.0) < 1e-6
              and any(e.get("manual") and e.get("key") == "BTCUSDT" for e in rows.values()),
              f"4 close_symbol partial close, {label}: no leg written, parked as manual, the book not zeroed",
              (orders_rows()[1:], book(), rows))
    fresh("c4p", {"good": ("BTCUSDT", LONG)})
    with open("manager/orders.jsonl", "w") as f:
        f.write(json.dumps({"ts": "2026-12-08T00:00:00", "symbol": "BTCUSDT", "exchange": "bingx",
                            "legs": [{"signed_diff": 300.0, "signed_qty": 0.003, "executed_qty": 0.003,
                                      "exchange": "bingx"}]}) + "\n")
    cs.run_close(_close_ctx({"executed_qty": 0.001, "avg_price": NAN}))
    last = (orders_rows()[1:] or [{}])[-1]
    leg = (last.get("legs") or [{}])[0]
    check(legs_finite() and "fill_price" not in leg and leg.get("signed_qty") == -0.001
          and abs(book() - 200.0) < 1e-6,
          "4 close_symbol partial close, avg_price NaN: booked as no price (mark), the rest stays", (leg, book()))


case(item_4)


# ── 5  a funded strategy's state.json unreadable: its share held, another strategy's exit goes ──
def item_5():
    for bad in (HALF, "", PermissionError):
        fresh("c5", {"good": ("BTCUSDT", LONG), "other": ("ETHUSDT", {"symbol": "ETHUSDT", "position": 1})})
        v = Venue()
        rounds(v)
        put("other", {"symbol": "ETHUSDT", "position": 0})
        real = None
        if bad is PermissionError:
            real, pf.load_json = _perm_error_on("good")
        else:
            put("good", bad)
        n = len(v.sent)
        rounds(v, 3)
        if real:
            pf.load_json = real
        row = snap_row("BTCUSDT")
        check([s for s in v.sent[n:] if s[0] == "BTCUSDT"] == [] and ("ETHUSDT", -100.0, True) in v.sent[n:]
              and row.get("stale_target") == ["good"] and row.get("stale_held") == 100
              and row.get("state_unreadable") == ["good"],
              f"5 {'PermissionError' if bad is PermissionError else repr(bad)}: no order on BTCUSDT, "
              f"stale_held 100 + state_unreadable, ETHUSDT's exit goes", (v.sent[n:], row))


case(item_5)


# ── 6 / 7 / 8  one key, two members: the bad one's share stays, the good one trades ──────────
def item_6_7_8():
    fresh("c6", {"a": ("BTCUSDT", LONG), "b": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    put("a", HALF)
    put("b", FLAT)
    n = len(v.sent)
    rounds(v, 3)
    row = snap_row("BTCUSDT")
    check(v.sent[n:] == [("BTCUSDT", -100.0, True)] and row.get("size") == 100 and row.get("stale_held") == 100,
          "6 one bad, one good going flat: the good one's 100 closes, the bad one's 100 stays", (v.sent[n:], row))
    check(row.get("stale_held") == 100 and {c["strategy"]: c["contribution"] for c in row.get("contributors") or []}
          .get("a") == 100,
          "8 the bad member's held share is its previous contribution (100), not 0", row.get("contributors"))
    fresh("c7", {"a": ("BTCUSDT", LONG), "b": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    put("a", HALF)
    put("b", {"symbol": "BTCUSDT", "position": 2})
    rounds(v)
    put("b", LONG)
    rounds(v)
    put("b", FLAT)
    rounds(v)
    row = snap_row("BTCUSDT")
    check(abs(book() - 100.0) < 1e-6 and row.get("stale_held") == 100 and sent_finite(v),
          "7 the good one adds then cuts then exits: the bad one's 100 unchanged", (v.sent, book(), row))


case(item_6_7_8)


# ── 9  no previous snapshot, the key known (stats.json): what the book has beyond the others ──
def item_9():
    fresh("c9", {"a": ("BTCUSDT", LONG), "b": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    os.remove(pf._LAST_RECONCILE_PATH)
    put("a", HALF)
    n = len(v.sent)
    rounds(v, 3)
    row = snap_row("BTCUSDT")
    check(v.sent[n:] == [] and row.get("size") == 200 and row.get("stale_held") == 100,
          "9 no snapshot: the bad one holds the book beyond the other's target (100), nothing closes",
          (v.sent[n:], row))


case(item_9)


# ── 10  no snapshot and no key at all: HALT naming the strategy, never over a HALT already on ──
def item_10():
    fresh("c10", {"x": (None, HALF), "good": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    info = guard.halt_info() or {}
    check(os.path.exists(halt_path()) and "x" in str(info.get("reason")) and info.get("source") == "reconciler"
          and "修好或刪掉" in str(info.get("reason")),
          "10 no snapshot, x's key unknown: HALT, reason names x and says fix or delete the file", info)
    guard.clear_halt("user")
    rounds(v)
    check(guard.halted(), "10 still unknown on the next round (its snapshot is no source for x): HALT again")
    long_names = ["btc_trend_follow_v2", "eth_mean_revert_4h", "sol_breakout_daily", "x" * 80]
    real_lang = pf._machine_lang
    try:
        for lang, says in (("en", "Ask the agent to fix or delete that file, then press Start Trading."),
                           ("zh", "請 agent 修好或刪掉那個檔，再按「啟動下單」。")):
            pf._machine_lang = lambda _l=lang: _l
            for names in (["x"], long_names[:3], long_names, ["y" * 300]):
                got = pf._unplaced_reason(names)
                check(got.endswith(says) and len(got) <= 200 and names[0][:5] in got,
                      f"10 the {lang} reason for {len(names)} name(s) keeps its instruction whole", got)
    finally:
        pf._machine_lang = real_lang
    fresh("c10u", {"x": (None, HALF), "good": ("BTCUSDT", LONG)})
    guard.trip_halt("user request", "user")
    before = (open(guard.HALT_PATH).read(), os.stat(guard.HALT_PATH).st_mtime_ns)
    rounds(Venue(), 2)
    check((open(guard.HALT_PATH).read(), os.stat(guard.HALT_PATH).st_mtime_ns) == before,
          "10 the user's own HALT already on: not rewritten (source, reason, mtime)")


case(item_10)


# ── 11  snapshot readable, the bad one in no key, no other source: skipped, no HALT ───────────
def item_11():
    fresh("c11", {"x": (None, {"symbol": "SOLUSDT", "position": 1}, 0), "good": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    set_cfg(amounts={"x": 100, "good": 100})
    put("x", HALF)
    put("good", FLAT)
    n = len(v.sent)
    rounds(v)
    check(not guard.halted() and v.sent[n:] == [("BTCUSDT", -100.0, True)]
          and any("x" in ln for ln in CAP.lines),
          "11 x in no key of a readable snapshot: no HALT, logged, BTCUSDT's exit goes", (v.sent[n:], CAP.lines[-3:]))


case(item_11)


# ── 12  lib.execute.load_state: half, empty, not an object → None ────────────────────────────
def item_12():
    fresh("c12", {"good": ("BTCUSDT", LONG)})
    for text in (HALF, "", "[]", '"x"', "7", '{"symbol":"BTCUSDT","position":"long"}',
                 '{"symbol":"BTCUSDT","position":null}', '{"symbol":2330,"position":1}', '{"weights":{"BTCUSDT":"a"}}'):
        put("good", text)
        try:
            got = ex.load_state("good")
        except Exception as e:
            got = e
        check(got is None, f"12 load_state({text!r}) is None", got)
    put("good", LONG)
    check(ex.load_state("good") == LONG, "12 a good state still loads")


case(item_12)


# ── 13 / 14  back to readable: released at once; one bad round sends nothing, tells nothing ──
def item_13_14():
    fresh("c13", {"good": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    put("good", HALF)
    rounds(v, 3)
    check(EVENTS == [], "14 three bad rounds inside a minute: no event yet", EVENTS)
    pf._unreadable_streak["good"]["since"] -= pf.STATE_UNREADABLE_NOTIFY_S + 1
    rounds(v)
    check(len(EVENTS) == 1 and EVENTS[0][0] == "good", "14 past 3 rounds and a minute: one target_stale event", EVENTS)
    rounds(v, 2)
    check(len(EVENTS) == 1, "14 and not again while it stays bad", EVENTS)
    put("good", LONG)
    n = len(v.sent)
    rounds(v)
    check(v.sent[n:] == [] and not snap_row("BTCUSDT").get("stale_target"),
          "13 readable again, same signal: no order, no stale_target", (v.sent[n:], snap_row("BTCUSDT")))
    put("good", HALF)
    rounds(v)
    put("good", FLAT)
    n = len(v.sent)
    rounds(v)
    check(v.sent[n:] == [("BTCUSDT", -100.0, True)], "13 readable again, now flat: the exit goes", v.sent[n:])
    fresh("c14", {"good": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    put("good", HALF)
    # what a real machine has then: the tick that read it failed a minute ago, the file hours old
    os.makedirs("state/bar_wait", exist_ok=True)
    json.dump({"last_attempt_failed_at": time.time() - 60}, open("state/bar_wait/good.json", "w"))
    os.utime("strategies/good/state.json", (time.time() - 3 * 3600, time.time() - 3 * 3600))
    n = len(v.sent)
    rounds(v)
    put("good", LONG)
    rounds(v)
    check(v.sent[n:] == [] and EVENTS == [], "14 bad for one round (a lock): no order, no event", (v.sent[n:], EVENTS))
    fresh("c14b", {"good": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    put("good", HALF)
    rounds(v)
    pf._unreadable_streak["good"]["since"] -= pf.STATE_UNREADABLE_NOTIFY_S + 1
    rounds(v)
    check(EVENTS == [], "14 two bad rounds past a minute: no event yet", EVENTS)
    rounds(v)
    check(len(EVENTS) == 1, "14 the third bad round past a minute: one event", EVENTS)


case(item_13_14)


# ── 15  Type C unreadable: every key it held stays ────────────────────────────────────────────
def item_15():
    fresh("c15", {"pc": (None, {"type": "portfolio", "weights": {"BTCUSDT": 0.5, "ETHUSDT": 0.5}, "rebalance_at": 1}, 200),
                  "other": ("SOLUSDT", {"symbol": "SOLUSDT", "position": 1})})
    v = Venue()
    rounds(v)
    put("pc", HALF)
    put("other", {"symbol": "SOLUSDT", "position": 0})
    n = len(v.sent)
    rounds(v, 3)
    check([s for s in v.sent[n:] if s[0] in ("BTCUSDT", "ETHUSDT")] == [] and ("SOLUSDT", -100.0, True) in v.sent[n:]
          and snap_row("BTCUSDT").get("stale_held") == 100 and snap_row("ETHUSDT").get("stale_held") == 100,
          "15 Type C unreadable: BTCUSDT and ETHUSDT both held, SOLUSDT's exit goes", v.sent[n:])


case(item_15)


# ── 16  a contract rollover in progress, the strategy unreadable ──────────────────────────────
def item_16():
    spec = {"type": "futures_contracts", "contract_value": 200, "currency": "TWD", "lot_size": 1, "margin": 1}
    fresh("c16", {"s": ("TXF", {"symbol": "TXF", "position": 1})},
          cfg={"self_ledger": False, "amounts": {"s": 1}, "exchanges": {"s": "capital"}, "asset_specs": {"s": spec}})
    v = Venue(lots=True)
    v.held["TXF"] = 1.0
    rounds(v)
    first = list(v.sent)
    set_cfg(contracts={"s": "MXF"}, asset_specs={"s": dict(spec, contract_value=50)})
    json.dump({"s": {"from": "TXF", "to": "MXF", "at": "t0", "id": "r1"}}, open(pf._ROLLOVER_PATH, "w"))
    put("s", HALF)
    rounds(v, 3)
    done = pf._read_json_state(pf._ROLLOVER_DONE_PATH) or {}
    check(first == [] and v.sent == [] and done.get("s") != "r1",
          "16 rollover TXF→MXF with s unreadable: TXF not closed, MXF not entered, the record not done",
          (first, v.sent, done))


case(item_16)


# ── 17  an unfunded strategy's state of the wrong shape never raises for the machine ─────────
def item_17():
    for junk in ('{"symbol":"ETHUSDT","position":null}', "[]", "[1]", '"x"', "7", "null",
                 '{"symbol": 2330, "position": 1}', '{"symbol": ["a"], "position": 1}',
                 '{"symbol":"ETHUSDT","position":"long"}'):
        fresh("c17", {"good": ("BTCUSDT", LONG)},
              cfg={"amounts": {"good": 100, "junk": 0}, "exchanges": {"good": "paper", "junk": ""},
                   "asset_specs": {"junk": {"type": "futures_contracts"}}})
        v = Venue()
        rounds(v)
        put("good", FLAT)
        put("junk", junk)
        n = len(v.sent)
        try:
            rounds(v)
            cfg = pf.load_portfolio_config()
            pf.removed_asset_specs(cfg, {})
            pf._unrouted_member_keys(pf.strategy_amounts(cfg), cfg["exchanges"], pf.load_all_states(), cfg)
            pf.spot_symbols()
            err = None
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
        check(err is None and v.sent[n:] == [("BTCUSDT", -100.0, True)] and EVENTS == []
              and not os.path.exists("manager/order_errors.json") and not guard.halted(),
              f"17 unfunded junk state {junk}: nothing raises, the exit goes, nothing told", (err, v.sent[n:]))


case(item_17)


# ── 18  funded, unrouted, unreadable: the unrouted hold as before ────────────────────────────
def item_18():
    fresh("c18", {"x": ("ETHUSDT", {"symbol": "ETHUSDT", "position": 1})})
    v = Venue()
    rounds(v)
    set_cfg(exchanges={"x": ""})
    put("x", HALF)
    n = len(v.sent)
    rounds(v, 2)
    row = snap_row("ETHUSDT")
    check(v.sent[n:] == [] and row.get("gated") is True and row.get("unrouted") == ["x"],
          "18 funded, unrouted, unreadable: held as unrouted", (v.sent[n:], row))


case(item_18)


# ── 19  no baseline yet, the account holds it, the strategy unreadable: never bought twice ───
def item_19():
    for bad in (HALF, '{"symbol":"BTCUSDT","position":"long"}'):
        fresh("c19", {"good": ("BTCUSDT", LONG)}, seed=False)
        put("good", bad)
        v = Venue()
        v.held["BTCUSDT"] = 100.0
        for i in range(8):
            if i == 4:
                put("good", LONG)
            try:
                rounds(v)
            except Exception:
                pass   # manager/reconciler catches a round that raises: nothing was sent
        check(entries(v) == [] and abs(v.held["BTCUSDT"] - 100.0) < 1e-9,
              f"19 baseline + unreadable state {bad}: nothing bought on top of the account's 100", v.sent)


case(item_19)


# ── 20  account-read mode (self_ledger false): an unreadable state does not close the account ─
def item_20():
    fresh("c20", {"good": ("BTCUSDT", LONG)},
          cfg={"self_ledger": False, "amounts": {"good": 100}, "exchanges": {"good": "paper"}, "asset_specs": {}})
    v = Venue()
    rounds(v)
    v.held["BTCUSDT"] = 150.0
    put("good", HALF)
    n = len(v.sent)
    rounds(v, 3)
    row = snap_row("BTCUSDT")
    check(("BTCUSDT", -150.0, True) not in v.sent[n:] and row.get("stale_held") == 100,
          "20 self_ledger false, account 150, state unreadable: no -150, its share (100) held", (v.sent[n:], row))


case(item_20)


# ── 21  the bad one's amount set to 0: closed as ever ────────────────────────────────────────
def item_21():
    fresh("c21", {"good": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    put("good", HALF)
    set_cfg(amounts={"good": 0})
    n = len(v.sent)
    rounds(v)
    check(v.sent[n:] == [("BTCUSDT", -100.0, True)], "21 unreadable at amount 0: closed", v.sent[n:])


case(item_21)


# ── 21a  an amount that is not a number ≥ 0: held like an unreadable state ─────────────────────
def item_21a():
    for bad in (NAN, INF, "x", -50, None):
        fresh("c21a", {"a": ("BTCUSDT", LONG), "b": ("BTCUSDT", LONG)})
        v = Venue()
        rounds(v)
        set_cfg(amounts={"a": bad, "b": 100})
        put("b", FLAT)
        n = len(v.sent)
        try:
            rounds(v, 3)
            err = None
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
        row = snap_row("BTCUSDT")
        check(err is None and v.sent[n:] == [("BTCUSDT", -100.0, True)] and sent_finite(v)
              and row.get("stale_held") == 100 and row.get("amount_unreadable") == ["a"],
              f"21a amount {bad!r}: a's share held, b's exit goes, nothing non-finite",
              (err, v.sent[n:], row.get("stale_held"), row.get("amount_unreadable")))

    fresh("c21m", {"a": ("BTCUSDT", LONG), "b": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    json.dump({"amounts": {"a": NAN, "b": 100}, "exchanges": {"a": "paper", "b": "paper"}},
              open("manager/amounts.ui.json", "w"))
    put("b", FLAT)
    n = len(v.sent)
    rounds(v, 2)
    row = snap_row("BTCUSDT")
    check(v.sent[n:] == [("BTCUSDT", -100.0, True)] and row.get("amount_unreadable") == ["a"]
          and pf._funded_states_unreadable(pf.load_portfolio_config()) == ["a"],
          "21a NaN in the UI mirror (what machines read): held the same; the baseline counts it unreadable",
          (v.sent[n:], row.get("amount_unreadable")))

    fresh("c21f", {"a": ("BTCUSDT", LONG), "b": ("BTCUSDT", LONG)})
    v = Venue()
    rounds(v)
    set_cfg(amounts={"a": NAN, "b": 100})
    put("a", FLAT)
    n = len(v.sent)
    rounds(v, 2)
    row = snap_row("BTCUSDT")
    check(v.sent[n:] == [("BTCUSDT", -100.0, True)] and not row.get("amount_unreadable"),
          "21a amount NaN but its signal flat: the target is 0 whatever the amount — its 100 closes",
          (v.sent[n:], row.get("amount_unreadable")))

    fresh("c21fc", {"pc": (None, {"type": "portfolio", "weights": {"BTCUSDT": 0.5, "ETHUSDT": 0.5}, "rebalance_at": 1}, 200)})
    v = Venue()
    rounds(v)
    set_cfg(amounts={"pc": NAN})
    put("pc", {"type": "portfolio", "weights": {"BTCUSDT": 0, "ETHUSDT": 0}, "rebalance_at": 2})
    n = len(v.sent)
    rounds(v, 2)
    check(sorted(v.sent[n:]) == [("BTCUSDT", -100.0, True), ("ETHUSDT", -100.0, True)],
          "21a Type C amount NaN, every weight 0: both its keys close", v.sent[n:])


case(item_21a)

# ── M  one exchange account's process (child) ─────────────────────────────────────────────────
child = subprocess.run([sys.executable, os.path.abspath(__file__), "--account"], capture_output=True, text=True,
                       env=dict(os.environ, SCRATCHPAD=BASE), timeout=600)
for ln in child.stdout.splitlines():
    if ln.startswith(("ok ", "FAIL ")):
        print(ln)
        fails += ln.startswith("FAIL ")
if child.returncode not in (0, 1) or "failure(s)" not in child.stdout:
    check(False, "M the account process ran", (child.returncode, child.stderr[-2000:]))

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
