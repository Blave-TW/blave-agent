"""Unbind empties that venue's book (Wei 2026-11-06, desktop 0.1.48).

A venue whose keys really leave .env — credentials_remove (〔自己處理並解除〕,
close_then_unbind's own finish) or a bind that evicts it — gets
lib.portfolio.reset_venue_book: seed `venue_reset`, its `venue_account` and
migration `pending` dropped, its parked unconfirmed orders released, 統一/群益
pending_sent files deleted; then the snapshot goes (and the account-guard state:
whole on a full unbind, only what names the venue on a partial one). Nothing is
parked any more. Other venues, `seeded_at` and `own_only_basis` never change, and
ledger_seed.json is edited, never rewritten fresh. A key rotation is not an unbind.
A workspace lib without reset_venue_book keeps today's behaviour.
群益 has no account id to compare: connected again beside a book an earlier connection
left, that book restarts before the keys land, or nothing is bound (12); the report says so (halt.book_restarted)
while paused, until 啟動下單.

Runtime + a workspace copy of lib, no network, no supervisor. Keys are
not-a-real-* strings.

Run: cd blave-agent && .venv/bin/python tests/check_unbind_clears_book.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="unbind-clears-")
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = BASE
WS = os.path.join(BASE, "workspace")
shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"),
                ignore=shutil.ignore_patterns("__pycache__"))
os.makedirs(os.path.join(WS, "state", "heartbeat"))
os.makedirs(os.path.join(WS, "manager"))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
os.chdir(WS)
sys.path.insert(0, os.path.join(ROOT, "runtime"))

import command_listener as cl  # noqa: E402

sys.path.insert(0, WS)
import lib.account_okx as _okx  # noqa: E402
import lib.account_binance as _binance  # noqa: E402
from lib import portfolio  # noqa: E402


def _no_account_id(env):
    raise RuntimeError("no network in this test")


_okx.get_account_id = _binance.get_account_id = _no_account_id
cl._binance_bind_check = lambda env: None
cl._stop_reconciler = lambda: True
cl._stray_reconciler_pids = lambda: []
cl._reconciler_supervised = lambda: False
cl._sync_strategy_crons = lambda names: None
cl._self_ordering_strategies = lambda: (set(), False)  # their own pause at the first account: tests/check_first_bind_pause.py
cl._cloud_key_check = lambda vid, env: None  # the exchange is never asked here (tests/check_cloud_key_check.py does)

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


ENV = os.path.join(WS, ".env")
SEED = os.path.join(WS, "manager", "ledger_seed.json")
ORDERS = os.path.join(WS, "manager", "orders.jsonl")
SNAP = os.path.join(WS, "manager", "last_reconcile.json")
GUARD = os.path.join(WS, "state", "venue_account.json")
PARK = os.path.join(WS, "state", "order_unconfirmed.json")
PRES_SENT = os.path.join(WS, "state", "president_pending_sent.json")
TODO = os.path.join(WS, "state", "venue_reset_todo.json")
BIN = {"BINANCE_API_KEY": "not-a-real-binance-key", "BINANCE_SECRET_KEY": "not-a-real-binance-secret"}
OKX = {"OKX_API_KEY": "not-a-real-okx-key", "OKX_SECRET_KEY": "not-a-real-okx-secret",
       "OKX_PASSPHRASE": "not-a-real-okx-pass"}
OKX2 = dict(OKX, OKX_API_KEY="not-a-real-okx-key-2")
SEEDED_AT = "2026-09-01T00:00:00"


def env_file(*envs):
    lines = ["BLAVE_API_KEY=not-a-real-blave"] + [f"{k}={v}" for e in envs for k, v in e.items()]
    open(ENV, "w").write("\n".join(lines) + "\n")


def fill(ts, symbol, venue, qty):
    return json.dumps({"ts": ts, "symbol": symbol, "exchange": venue,
                       "legs": [{"signed_diff": qty * 100000, "signed_qty": qty}]})


def machine(*venues):
    """A machine that has traded on these venues: seed rows, fills, parked orders,
    snapshot, account-guard state."""
    for p in (SNAP, GUARD, PARK, PRES_SENT, TODO, cl.PARKED_ACCOUNT_STATE, cl.RECONCILER_STOP_MARK,
              os.path.join(WS, "state", "HALT")):
        if os.path.exists(p):
            os.remove(p)
    seed = {"seeded_at": SEEDED_AT, "own_only_basis": 1, "symbols": {}, "pending": {},
            "venue_account": {}}
    fills, parked = [], {}
    for v in venues:
        seed["symbols"][f"{v}|BTCUSDT"] = {"size": 1000.0, "qty": 0.01, "ts": "2026-09-02T00:00:00", "venue": v}
        seed["pending"][f"{v}|ETHUSDT"] = {"strategy": "a1", "since": "2026-09-02T00:00:00"}
        seed["venue_account"][v] = {"id": f"{v}-acct", "fp": "x", "at": "2026-09-02T00:00:00"}
        fills.append(fill("2026-09-03T00:00:00", "BTCUSDT", v, 0.01))
        parked[f"park-{v}"] = {"key": "SOLUSDT", "venue": v, "sign": 1, "signed_diff": 50.0,
                               "parked_at": 0, "reads": 0, "manual": False}
    json.dump(seed, open(SEED, "w"))
    open(ORDERS, "w").write("\n".join(fills) + "\n")
    json.dump(parked, open(PARK, "w"))
    json.dump({"ts": "2026-09-03T00:00:00", "target": {}, "actual": {"BTCUSDT": {"side": "long", "size": 2000}}},
              open(SNAP, "w"))
    json.dump({"venue": venues[0], "account_id": "acct", "book_hold": {"venue": venues[0], "ask": True},
               "pending": {"venue": venues[-1], "reason": "r"}}, open(GUARD, "w"))
    json.dump({"amounts": {"a1": 1000}, "exchanges": {"a1": venues[0]}},
              open(os.path.join(WS, "manager", "portfolio_config.json"), "w"))
    return open(SEED).read()


def qty(venue):
    return portfolio.ledger_positions(venue).get("BTCUSDT", {}).get("qty")


def seed():
    return json.load(open(SEED))


def parked_ids():
    return set(json.load(open(PARK))) if os.path.exists(PARK) else set()


def unbind(env, clear=True):
    """clear=True: the page told the user (desktop ≥0.1.48 / web, `clear_book: true`)."""
    args = {"env": list(env), **({"clear_book": True} if clear else {})}
    return cl.dispatch({"cmd": "credentials_remove", "args": args})


try:
    # ── 1. partial unbind on a two-venue machine: only binance is emptied ─────
    machine("binance", "okx")
    env_file(BIN, OKX)
    check(qty("binance") == 0.02 and qty("okx") == 0.02, "setup: both books hold the seed row plus a fill")
    unbind(BIN)
    s = seed()
    check(qty("binance") is None, "binance unbound: its book reads empty (rows and fills before the reset excluded)")
    check(qty("okx") == 0.02 and "okx|BTCUSDT" in s["symbols"] and "okx" in s["venue_account"]
          and list(s["pending"]) == ["okx|ETHUSDT"],
          "…okx's rows, fills, account and pending migration untouched")
    check(s["seeded_at"] == SEEDED_AT and s["own_only_basis"] == 1 and "binance" in s["venue_reset"],
          "…seeded_at and own_only_basis unchanged (book_ready stays true), venue_reset written for binance only")
    check("binance" not in s["venue_account"], "…binance's recorded account dropped")
    check(parked_ids() == {"park-okx"}, f"…binance's parked order released, okx's kept ({parked_ids()})")
    g = json.load(open(GUARD))
    check(not os.path.exists(SNAP) and "book_hold" not in g and g.get("pending", {}).get("venue") == "okx"
          and "venue" not in g and "account_id" not in g,
          f"…snapshot deleted; guard state keeps only okx's entries ({g})")
    check(not os.path.exists(cl.PARKED_ACCOUNT_STATE), "…nothing parked")
    check(portfolio.book_ready({}), "…book_ready() still true: no auto-baseline on the next start")

    # ── 2. full unbind → same keys back: clean start, nothing restored ───────
    machine("binance")
    env_file(BIN)
    unbind(BIN)
    s = seed()
    check(qty("binance") is None and s["own_only_basis"] == 1 and s["seeded_at"] == SEEDED_AT,
          "full unbind: binance book empty, seed basis kept")
    check(not os.path.exists(SNAP) and not os.path.exists(GUARD) and not os.path.exists(cl.PARKED_ACCOUNT_STATE),
          "…snapshot and guard state deleted, nothing parked")
    check(os.path.exists(cl.RECONCILER_STOP_MARK) and os.path.exists(os.path.join(WS, "state", "HALT")),
          "…stop mark and HALT as before")
    cl.dispatch({"cmd": "credentials", "args": {"env": dict(BIN)}})
    check(not os.path.exists(SNAP) and not os.path.exists(cl.PARKED_ACCOUNT_STATE),
          "same keys back: no snapshot comes back")
    v = portfolio.book_account_check(dict(BIN), "binance", account=("binance-acct", None, False))
    check(v[0] == "ok" and qty("binance") is None, f"…book_account_check ok, the book stays empty {v}")
    spec = importlib.util.spec_from_file_location("_rec", os.path.join(ROOT, "manager", "reconciler.py"))
    rec = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rec)
    target = {"BTCUSDT": {"side": "long", "size": 1000}}
    _, reason, _ = rec.account_guard_decide({}, "binance", "binance-acct", rec._last_actual(), target, {}, False)
    check(rec._last_actual() == {} and reason is None,
          f"…first round reads no previous actual: the empty-read guard does not trip ({reason})")

    # ── 2b. the first round after 啟動並補齊部位 compares the target with the book, which is empty here: the
    # list the start box shows (shell trade.js trResetClean) ──
    os.makedirs(os.path.join(WS, "strategies", "a1"), exist_ok=True)
    json.dump({"symbol": "BTCUSDT", "position": 1}, open(os.path.join(WS, "strategies", "a1", "state.json"), "w"))
    ROUND = (
        "import json, socket, sys\n"
        "def _off(*a, **k): raise OSError('no network in this test')\n"
        "socket.socket.connect = _off\n"
        "sys.path.insert(0, '.'); from lib import portfolio as p\n"
        "held, sent = float(sys.argv[1]), []\n"
        "row = lambda: {'BTCUSDT': {'side': 'long' if held > 0 else 'short', 'size': abs(held), 'qty': abs(held) / 1e5}} if held else {}\n"
        "def place(symbol, signed_diff, asset_spec, reduce_only=False, exchange=None, contributors=None):\n"
        "    global held\n"
        "    sent.append([symbol, round(signed_diff)]); held += signed_diff\n"
        "    return {'avg_price': 1e5, 'executed_qty': abs(signed_diff) / 1e5, 'exchange': exchange}\n"
        "p._qty_reader = lambda: (lambda k: held / 1e5)\n"
        "p.reconcile(row, place)\n"
        "print('@@' + json.dumps(sent))\n")
    for on_account in (0, 500, -500):
        machine("binance")
        env_file(BIN)
        unbind(BIN)
        cl.dispatch({"cmd": "credentials", "args": {"env": dict(BIN)}})
        json.dump({"amounts": {"a1": 1000}, "exchanges": {"a1": "binance"}, "self_ledger": True},
                  open(os.path.join(WS, "manager", "portfolio_config.json"), "w"))
        os.remove(os.path.join(WS, "state", "HALT"))
        out = subprocess.run([sys.executable, "-c", ROUND, str(on_account)], cwd=WS, capture_output=True, text=True, timeout=120)
        got = [json.loads(x[2:]) for x in out.stdout.splitlines() if x.startswith("@@")]
        check(got == [[["BTCUSDT", 1000]]], f"unbound, connected again, {on_account} on the account: the first round goes by the empty book, 1000 ({got or out.stderr[-300:]})")

    # ── 3. 統一: its sent-but-unclaimed orders go with the book ──────────────
    PRES = {"president_account": "not-a-real-acct", "president_password": "not-a-real-pw"}
    machine("president")
    env_file(PRES)
    json.dump({"o1": {"symbol": "TXF", "qty": 1}}, open(PRES_SENT, "w"))
    json.dump({"o2": {"symbol": "TXF", "qty": 1}}, open(PRES_SENT + ".unsaved", "w"))
    json.dump({"root": "TXF"}, open(PRES_SENT + ".1-2.unparked", "w"))
    cl.president_connect.drop_vault = lambda *a, **k: None
    OE = os.path.join(WS, "manager", "order_errors.json")
    wait = lambda n, venue="president", **k: {"kind": "order_unconfirmed", "ts": "2026-01-02T03:04:05", "symbol": n, "exchange": venue, "error": "x", **k}  # noqa: E731
    json.dump([wait("IN", park_id="president:TMFK6@1", entry_waits=True), wait("OUT", unparked=True, close_waits=True),
               wait("ALL", kind="close_unconfirmed", park_id="president:TMFK6@2"), wait("DONE", park_id="president:TMFK6@3", released=True, filled=True),
               wait("LATER", park_id="president:TMFK6@4", ts="2099-01-01T00:00:00"), wait("OTHER", "capital", park_id="capital:TMF@1"),
               wait("A2", park_id="president:TMFK6@5", account="president__a2"), wait("QUOTA", kind="close_quota_out", lots=1, park_id="president:TMFK6@6")], open(OE, "w"))
    unbind(PRES)
    got = {r["symbol"]: (r.get("released"), r.get("filled"), r.get("unsure")) for r in json.load(open(OE))}
    none = (None, None, None)
    check(got == {"IN": (True, False, True), "OUT": (True, False, True), "QUOTA": (True, False, True), "ALL": (None, None, True), "DONE": (True, True, None),
                  "LATER": none, "OTHER": none, "A2": none},
          "…the rows of its orders sent before stop waiting, told as not known; another broker's, another account's and a later one stay" + f" ({got})")
    check(not os.path.exists(PRES_SENT) and qty("president") is None,
          "統一 unbound: president_pending_sent.json deleted (a rebind has nothing to claim), book empty")
    check(not os.path.exists(PRES_SENT + ".unsaved"),
          "…and its side file (the rows a refused save left out of it) with it")
    check(not os.path.exists(PRES_SENT + ".1-2.unparked"), "…and the sends it could not take")

    # ── 4. a bind never empties the venue it evicts (Wei 11-06): a clear_book sent with it is ignored ──
    machine("binance")
    env_file(BIN)
    cl.dispatch({"cmd": "credentials", "args": {"env": dict(OKX), "clear_book": True}})
    check(qty("binance") == 0.02 and "binance" not in seed().get("venue_reset", {}) and parked_ids() == {"park-binance"},
          "bind okx over binance with clear_book: ignored — binance's book and parked order kept")

    # ── 5. key rotation (same venue rewritten) is not an unbind ──────────────
    before = machine("okx")
    env_file(OKX)
    cl.dispatch({"cmd": "credentials", "args": {"env": dict(OKX2)}})
    s = seed()
    check("okx" not in s.get("venue_reset", {}) and qty("okx") == 0.02 and "okx|BTCUSDT" in s["symbols"]
          and parked_ids() == {"park-okx"} and os.path.exists(SNAP),
          "key rotation on okx: book, parked order and snapshot untouched")

    # ── 6. close_then_unbind still closing: refused, nothing cleared ─────────
    before = machine("okx")
    env_file(OKX)
    json.dump({"env": list(OKX), "venues": ["okx"]}, open(cl.UNBIND_AFTER_CLOSE_PATH, "w"))
    try:
        unbind(OKX)
        refused = False
    except RuntimeError:
        refused = True
    check(refused and open(SEED).read() == before and os.path.exists(SNAP) and parked_ids() == {"park-okx"},
          "close_then_unbind closing: the unbind is refused and book, snapshot, parked order stay")
    json.dump({"env": list(OKX), "venues": ["okx"], "held": True}, open(cl.UNBIND_AFTER_CLOSE_PATH, "w"))
    unbind(OKX)
    check(qty("okx") is None and not os.path.exists(cl.UNBIND_AFTER_CLOSE_PATH),
          "…held, then 自己處理並解除: unbound and emptied, the waiting request dropped")

    # ── 7. a stale second unbind (keys already gone) empties nothing ─────────
    machine("okx")
    env_file()
    before = open(SEED).read()
    unbind(OKX)
    check(open(SEED).read() == before and parked_ids() == {"park-okx"}
          and not os.path.exists(cl.PARKED_ACCOUNT_STATE),
          "unbind of a venue with no keys here: no book touched, nothing parked")

    # ── 8. corrupt seed: nothing written, other venues not wiped ─────────────
    machine("binance", "okx")
    env_file(BIN, OKX)
    open(SEED, "w").write("{not json")
    unbind(BIN)
    check(open(SEED).read() == "{not json" and os.path.exists(SNAP),
          "unreadable seed: reset_venue_book raises, the file is left as it was, and the snapshot stays with it")

    # ── 8b. a writer holding the seed lock: the reset waits, neither change is lost ──
    machine("binance", "okx")
    env_file(BIN, OKX)
    child = subprocess.Popen([sys.executable, "-c", (
        "import sys, time; sys.path.insert(0, '.'); from lib import portfolio as p\n"
        "with p._seed_lock():\n"
        "    s = p._load_ledger_seed()\n"
        "    print('locked', flush=True)\n"
        "    time.sleep(1.5)\n"
        "    s['symbols']['okx|BTCUSDT'] = dict(s['symbols']['okx|BTCUSDT'], size=0.0, qty=0.0, ts='2026-09-04T00:00:00')\n"
        "    p._save_ledger_seed(s)\n")], cwd=WS, stdout=subprocess.PIPE, text=True)
    child.stdout.readline()
    t0 = time.time()
    unbind(BIN)
    waited = time.time() - t0
    child.wait(timeout=30)
    s = seed()
    check(waited >= 1.0 and "binance" in s.get("venue_reset", {}) and s["symbols"]["okx|BTCUSDT"]["qty"] == 0.0,
          f"concurrent seed writer (reconciler): the unbind waits for its lock ({waited:.1f}s) — "
          "binance's reset and okx's zeroed row both survive")

    # ── 8c. a Windows file lock on pending_sent: committed, the cleanup owed and retried ──
    machine("president")
    env_file(PRES)
    os.makedirs(PRES_SENT)  # os.remove fails on it, as a held file does on Windows
    unbind(PRES)
    todo = json.load(open(TODO)) if os.path.exists(TODO) else {}
    check("president" in seed()["venue_reset"] and not os.path.exists(SNAP) and not os.path.exists(cl.PARKED_ACCOUNT_STATE)
          and "president" in todo,
          "pending_sent cannot be deleted: the reset still commits (snapshot gone, nothing parked), the cleanup stays owed")
    check(qty("president") is None and os.path.exists(TODO),
          "…the president book still reads (empty) while the cleanup is owed — no HALT loop")
    os.rmdir(PRES_SENT)
    json.dump({"o1": {"symbol": "TXF", "qty": 1}}, open(PRES_SENT, "w"))
    check(qty("president") is None and not os.path.exists(PRES_SENT) and not os.path.exists(TODO),
          "…next read finishes it: pending_sent deleted, todo cleared, book empty")

    # ── 8d. an unreadable park file: committed, released once it reads ───────
    machine("binance", "okx")
    env_file(BIN, OKX)
    good = open(PARK).read()
    open(PARK, "w").write("{not json")
    unbind(BIN)
    check("binance" in seed()["venue_reset"] and "binance" in json.load(open(TODO)),
          "park file unreadable: the reset commits, the release stays owed")
    open(PARK, "w").write(good)
    check(qty("binance") is None and parked_ids() == {"park-okx"} and not os.path.exists(TODO),
          "…readable again: the next binance read releases binance's park, okx's stays")

    # ── 8f. a reconcile round's own booking paths run before any book read ──
    # (_settle_parked, then the 統一／群益 claim's book_late_fill): what was sent before the
    # reset is never booked, whether or not the unbind's cleanup got to delete its record
    machine("binance", "okx")
    env_file(BIN, OKX)
    good = open(PARK).read()
    open(PARK, "w").write("{not json")
    unbind(BIN)
    open(PARK, "w").write(good)
    portfolio._settle_parked(query=lambda e: (0.5, 100.0), cancel=lambda e: False)
    check(qty("binance") is None and "SOLUSDT" not in portfolio.ledger_positions("binance"),
          "round order, park file back: _settle_parked drops binance's pre-reset park unbooked — book stays empty")
    check("SOLUSDT" in portfolio.ledger_positions("okx"),
          "…okx's park (never reset) is booked as before")
    machine("president")
    env_file(PRES)
    os.makedirs(PRES_SENT)
    sent_at = time.time() - 60
    unbind(PRES)
    r = portfolio.book_late_fill("TXF", "president", "TXF202611", 1, park_id=f"TXF202611@{sent_at}")
    check(r is None and qty("president") is None and portfolio.ledger_positions("president").get("TXF") is None,
          "round order, pending_sent still undeletable: the claim's late fill sent before the reset is not booked, no raise")
    os.rmdir(PRES_SENT)
    r = portfolio.book_late_fill("TXF", "president", "TXF202611", 1, park_id=f"TXF202611@{time.time() + 5}")
    check(r is True and (portfolio.ledger_positions("president").get("TXF") or {}).get("qty") == 1.0,
          "…a late fill sent after the reset (the rebound account's own) is booked")
    machine("president")
    env_file(PRES)
    os.makedirs(PRES_SENT)
    unbind(PRES)
    os.rmdir(PRES_SENT)
    good_seed = open(SEED).read()
    open(SEED, "w").write("{torn")
    try:
        portfolio.ledger_positions("president")
    except Exception:
        pass
    open(SEED, "w").write(good_seed)
    check(os.path.exists(TODO) and "president" in json.load(open(TODO)),
          "seed torn while the owed cleanup is checked: the todo is kept, not dropped")

    # ── 8e. a todo entry whose reset never landed is dropped, nothing cleaned ──
    machine("okx")
    env_file(OKX)
    json.dump({"okx": "2999-01-01T00:00:00"}, open(TODO, "w"))
    check(qty("okx") == 0.02 and parked_ids() == {"park-okx"} and not os.path.exists(TODO),
          "todo newer than the seed's venue_reset (the reset never committed): dropped, the park kept")

    # ── 10. the page decides (Wei 2026-11-06): no clear_book = an old page, the book is kept ──
    before = machine("okx")
    env_file(OKX)
    unbind(OKX, clear=False)
    check(open(SEED).read() == before and qty("okx") == 0.02 and parked_ids() == {"park-okx"}
          and os.path.exists(cl.PARKED_ACCOUNT_STATE) and not os.path.exists(TODO),
          "old page (no clear_book), full unbind: book and parked order kept, snapshot parked as before")
    cl.dispatch({"cmd": "credentials", "args": {"env": dict(OKX)}})
    check(os.path.exists(SNAP) and qty("okx") == 0.02,
          "…same keys back: the snapshot returns with the book (≤0.1.47 behaviour)")
    before = machine("binance", "okx")
    env_file(BIN, OKX)
    unbind(BIN, clear=False)
    check(open(SEED).read() == before and os.path.exists(SNAP) and parked_ids() == {"park-binance", "park-okx"},
          "old page, partial unbind: nothing cleared")
    before = machine("binance")
    env_file(BIN)
    cl.dispatch({"cmd": "credentials", "args": {"env": dict(OKX)}})
    check("binance" not in seed().get("venue_reset", {}) and qty("binance") == 0.02,
          f"binding okx over binance without clear_book (every page's bind, Wei 11-06): binance's book kept ({qty('binance')})")
    unbind(OKX)
    check("okx" in seed().get("venue_reset", {}) and qty("okx") is None,
          "…while unbinding okx afterwards (the unbind box, with clear_book) empties okx's book")
    machine("binance", "okx")
    env_file(BIN, OKX)
    unbind(BIN, clear=False)
    unbind(OKX, clear=True)
    s = seed()
    check("okx" in s.get("venue_reset", {}) and "binance" not in s.get("venue_reset", {})
          and qty("binance") == 0.02 and qty("okx") is None,
          "mixed: binance unbound by an old page (kept), okx by a new one (emptied) — each as its page said")
    for bad in (False, "true", 1):
        before = machine("okx")
        env_file(OKX)
        cl.dispatch({"cmd": "credentials_remove", "args": {"env": list(OKX), "clear_book": bad}})
        check(open(SEED).read() == before, f"clear_book={bad!r} is not true: the book is kept")

    # ── 11. the claim records a late fill dropped after an unbind as such, never as adopted ──
    seen = []
    real = {n: getattr(rec, n) for n in ("_pending_sent", "_president_nets", "_save_claimed", "_book_late_fill_or_halt")}
    real_audit = rec.guard.audit
    row = {"root": "TMF", "lots": 1, "net_expected": 0, "legs": [{"at": 1.0}]}
    try:
        rec._pending_sent = lambda *a, **k: {"TMFJ6": dict(row)}
        rec._president_nets = lambda: {"TMFJ6": 1.0}
        rec._save_claimed = lambda *a, **k: None
        rec.guard.audit = lambda ev, **f: seen.append(ev)
        for ret, want in ((None, "late_fill_dropped_after_reset"), (True, "late_fill_adopted")):
            del seen[:]
            rec._book_late_fill_or_halt = lambda *a, **k: ret
            rec._president_claim_pending(0.0)
            check(seen == [want], f"president claim, book_late_fill → {ret!r}: audit {want} ({seen})")
    finally:
        for n, f in real.items():
            setattr(rec, n, f)
        rec.guard.audit = real_audit

    # ── 12. 群益 connected again beside the book of an earlier connection: from zero ──
    CAP = {"capital_api_key": "A123456789", "capital_password": "not-a-real-pw"}
    CAP_SENT = os.path.join(WS, "state", "capital_pending_sent.json")
    HALT = os.path.join(WS, "state", "HALT")
    KICK = os.path.join(WS, "state", "execution", "kick")
    ENTRY = {"key": "TMF", "venue": "capital", "sign": 1, "signed_diff": 50.0, "parked_at": 0, "reads": 0, "manual": False}
    cc = cl.capital_connect

    def bind_cap(**over):
        return cl.dispatch({"cmd": "credentials", "args": {"env": dict(CAP, **over)}})

    def left_behind(*others):
        machine("capital", *others)
        env_file(CAP)
        json.dump({"o1": {"root": "TMF", "lots": 1}}, open(CAP_SENT, "w"))
        json.dump({"root": "TMF"}, open(CAP_SENT + ".1-2.unparked", "w"))
        open(CAP_SENT + ".lock", "w").close()
        unbind(CAP, clear=False)
        check(bool(qty("capital")) and "park-capital" in parked_ids() and os.path.exists(cl.PARKED_ACCOUNT_STATE),
              "setup: 群益 unbound by an old page — its book, its parked order and its snapshot are still here")

    def is_empty(name):
        s = seed()
        check(not portfolio.ledger_positions("capital") and "capital" in s.get("venue_reset", {})
              and not any(k.startswith("capital|") for k in s.get("pending", {})),
              f"{name}: 群益's book is empty — what is on the account is the user's")
        check(s["seeded_at"] == SEEDED_AT and s["own_only_basis"] == 1 and portfolio.book_ready({}),
              f"{name}: …the seed's basis is kept, so no baseline is taken from the account")
        check("park-capital" not in parked_ids() and not any(n.startswith("capital_pending_sent.json")
                                                             and not n.endswith(".lock") for n in os.listdir(os.path.join(WS, "state"))),
              f"{name}: …its parked order and its sent-but-unclaimed ones are gone")
        check(os.path.exists(HALT), f"{name}: …orders stay paused until 啟動下單")

    # close-and-unbind where all that is left has settled: it goes on, and what it was is not the bot's at the next connection
    for clear in (True, False):
        machine("capital")
        env_file(CAP)
        json.dump({"ts": "2027-01-20T07:00:00", "reason": "close all positions", "source": "web"}, open(HALT, "w"))
        cl._write_unbind_marker({"env": list(CAP), "venues": ["capital"], "closing": ["capital"], "manual": [], "at": time.time(), "request_id": "s1",
                                 "held": False, "halt_ts": "2027-01-20T07:00:00", **({"clear_book": True} if clear else {})})
        json.dump({"request_id": "s1", "venues": ["capital"], "started_at": 1.0, "done_at": 2.0, "ok": True, "closed": [], "unclosed": [], "unconfirmed": [],
                   "settled": [{"key": "TXF", "venue": "capital", "code": "TX2701", "month": "2027-01"}]}, open(cl.LAST_FLATTEN_PATH, "w"))
        cl._UNBIND_TICK.update({"next": 0.0, "probed": 0.0})
        said, kept = cl.unbind_after_close_tick(), bool(qty("capital"))
        check(str(said).startswith("credentials_remove=") and "capital_password" not in open(ENV).read() and cl._read_unbind_marker() is None and kept is not clear,
              f"only a settled month left, clear_book {clear}: unbound ({said}, book kept: {kept})")
        bind_cap()
        is_empty(f"…connected again, clear_book {clear}")
    os.remove(cl.LAST_FLATTEN_PATH)

    # connected before and nothing paused now: connects, and is paused by this step
    left_behind()
    os.remove(HALT)
    try:
        said = bind_cap() and ""
    except ValueError as e:
        said = str(e)
    check(said == "" and "capital_password" in open(ENV).read() and not qty("capital") and os.path.exists(HALT)
          and json.load(open(HALT))["reason"] == "exchange unbound (capital)", f"connected before, no pause on: connects, its book empty and trading paused ({said!r})")

    left_behind()
    sent_at = time.time() - 60
    bind_cap()
    is_empty("the same login again")
    check(not os.path.exists(SNAP) and not os.path.exists(GUARD) and not os.path.exists(cl.PARKED_ACCOUNT_STATE),
          "…the old snapshot does not come back with it")
    _, reason, _ = rec.account_guard_decide({}, "capital", None, rec._last_actual(), target, {}, False)
    check(rec._last_actual() == {} and reason is None, f"…first round: the empty-read guard does not trip ({reason})")
    check(portfolio.book_late_fill("TMF", "capital", "TMF202701", 1, park_id=f"TMF202701@{sent_at}") is None
          and not portfolio.ledger_positions("capital"), "…a fill of an order sent before is not booked")
    check(portfolio.book_late_fill("TMF", "capital", "TMF202701", 1, park_id=f"TMF202701@{time.time() + 5}") is True
          and bool(portfolio.ledger_positions("capital")), "…a fill of one sent since is")

    left_behind()
    bind_cap(capital_api_key="B223456789", capital_password="not-a-real-pw-2")
    is_empty("another login")

    machine("capital", "okx")
    env_file(CAP)
    cl.dispatch({"cmd": "credentials", "args": {"env": dict(OKX)}})
    check(bool(qty("capital")) and "park-capital" in parked_ids(), "okx in 群益's place: 群益's book is kept, as every evicted one")
    bind_cap()
    is_empty("back in okx's place")
    check(qty("okx") == 0.02 and "okx" not in seed()["venue_reset"] and parked_ids() == {"park-okx"},
          "…okx's book and parked order untouched")

    # nothing of the old connection but an order still looked for
    machine("okx")
    env_file()
    json.dump({"park-capital": ENTRY}, open(PARK, "w"))
    bind_cap()
    is_empty("a parked order alone")

    # the pause is on before the keys are
    left_behind()
    os.remove(HALT)
    from lib import guard  # noqa: E402
    real_trip, seen = guard.trip_halt, []
    guard.trip_halt = lambda *a, **k: (seen.append((a[1], qty("capital"), "capital_password" in open(ENV).read())), real_trip(*a, **k))[1]
    try:
        bind_cap()
    finally:
        guard.trip_halt = real_trip
    check(len(seen) == 1 and seen[0][0] == "web" and seen[0][1] and seen[0][2] is False and os.path.exists(HALT)
          and not qty("capital") and "capital_password" in open(ENV).read(),
          f"no pause on: one is set before the book is emptied and the keys land ({seen})")

    # any of it failing: nothing is bound
    def turned_down(name):
        os.path.exists(HALT) and os.remove(HALT)
        env_then, seed_then, parks = open(ENV).read(), open(SEED).read(), parked_ids()
        try:
            bind_cap()
            said = ""
        except ValueError as e:
            said = str(e)
        check(said.startswith("BOOK_NOT_RESET: ") and cc._BIND_REFUSED["WORKER_NOT_STOPPED"] in said, f"{name} → BOOK_NOT_RESET ({said})")
        check(open(ENV).read() == env_then and open(SEED).read() == seed_then and parked_ids() == parks and not os.path.exists(HALT),
              f"{name}: .env, the book, the parked orders and the pause as they were")

    left_behind()
    real_reset = portfolio.reset_venue_book

    def no_reset(*_a, **_k):
        raise OSError("disk full")

    portfolio.reset_venue_book = no_reset
    try:
        turned_down("the reset fails")
        del portfolio.reset_venue_book
        turned_down("a workspace lib without it")
        portfolio.reset_venue_book = no_reset
        halt_events = lambda: [json.loads(l)["event"] for l in open(guard.AUDIT_PATH) if '"halt_' in l]   # noqa: E731
        n = len(halt_events())
        turned_down("the reset fails again")
        check(halt_events()[n:] == ["halt_tripped", "halt_cleared"] and guard.halted() is False,
              f"the pause it set is off again, in this process too, and the log says so ({halt_events()[n:]})")
        # what the pause held back goes at the next look, not at the 5-minute heartbeat
        os.path.exists(KICK) and os.remove(KICK)
        turned_down("the reset fails, the reconciler not woken before")
        check(os.path.exists(KICK), "…its pause off again: the reconciler is woken")

        # the book's lock is somebody else's: nothing is paused while waiting for it
        entered, let_go = threading.Event(), threading.Event()

        def hold():
            with portfolio._seed_lock():
                entered.set()
                let_go.wait(30)

        portfolio.reset_venue_book = real_reset
        waits = portfolio._seed_lock.__wrapped__
        kept_wait, waits.__defaults__ = waits.__defaults__, (0.3,)
        holder = threading.Thread(target=hold)
        holder.start()
        try:
            check(entered.wait(10), "setup: the book's lock is held")
            n = len(halt_events())
            turned_down("the book's lock is not let go")
            check(halt_events()[n:] == [], f"…and nothing was paused meanwhile ({halt_events()[n:]})")
        finally:
            let_go.set()
            holder.join()
            waits.__defaults__ = kept_wait
        depth = []
        guard.trip_halt = lambda *a, **k: (depth.append(portfolio._seed_held["depth"]), real_trip(*a, **k))[1]

        def reset_seen(*_a, **_k):
            depth.append(portfolio._seed_held["depth"])
            raise OSError("disk full")

        portfolio.reset_venue_book = reset_seen
        try:
            turned_down("the reset fails once more")
        finally:
            guard.trip_halt = real_trip
        check(depth == [1, 0], f"the pause is set with the book's lock in hand, the reset starts with it let go ({depth})")

        # a pause that comes on while the lock is waited for is the user's: kept as it is, nothing taken off, nobody woken
        user = json.dumps({"ts": "2026-12-29T00:00:00", "reason": "stopped by the user", "source": "user", "close_id": "c1"})
        real_lock = portfolio._seed_lock

        def paused_while_waiting(*a, **k):
            open(HALT, "w").write(user)
            return real_lock(*a, **k)

        os.path.exists(KICK) and os.remove(KICK)
        n, said = len(halt_events()), ""
        portfolio.reset_venue_book, portfolio._seed_lock = no_reset, paused_while_waiting
        try:
            bind_cap()
        except ValueError as e:
            said = str(e)
        finally:
            portfolio._seed_lock = real_lock
        check(said.startswith("BOOK_NOT_RESET: ") and open(HALT).read() == user and halt_events()[n:] == [] and not os.path.exists(KICK),
              f"the user's pause comes on during the wait for the lock: it stays as it is ({said[:14]}, {halt_events()[n:]})")
        os.remove(HALT)

        # state/HALT cannot be read right after it was set (Windows): the pause still comes off
        real_load, resets = cl.atomic_file.load_json, []

        def locked_until_reset(path, *a, **k):
            if os.path.basename(str(path)) == "HALT" and not resets:
                raise PermissionError("in use")
            return real_load(path, *a, **k)

        def reset_then_fail(*_a, **_k):
            resets.append(1)
            raise OSError("disk full")

        portfolio.reset_venue_book, cl.atomic_file.load_json = reset_then_fail, locked_until_reset
        try:
            turned_down("HALT not readable until the reset has failed")
        finally:
            cl.atomic_file.load_json, portfolio.reset_venue_book = real_load, no_reset
        check(resets == [1], f"…the reset was tried ({resets})")

        # a pause that was on, or one put there meanwhile, is not its own
        for name, meanwhile in (("the user's pause was on", False), ("another pause lands meanwhile", True)):
            os.path.exists(HALT) and os.remove(HALT)
            user = json.dumps({"ts": "2026-12-29T00:00:00", "reason": "stopped by the user", "source": "user"})

            def reset_over(*_a, **_k):
                meanwhile and open(HALT, "w").write(user)
                raise OSError("disk full")

            portfolio.reset_venue_book = reset_over
            meanwhile or open(HALT, "w").write(user)
            try:
                bind_cap()
                said = ""
            except ValueError as e:
                said = str(e)
            check(said.startswith("BOOK_NOT_RESET: ") and open(HALT).read() == user, f"{name}: it stays as it is ({said[:14]})")
        os.remove(HALT)

        def reset_noted(*_a, **_k):
            guard.annotate_halt({"park_id": "p1", "venue": "okx", "symbol": "BTCUSDT", "at": 1, "reason": "x"})
            raise OSError("disk full")

        portfolio.reset_venue_book = reset_noted
        try:
            bind_cap()
        except ValueError:
            pass
        check(json.load(open(HALT)).get("unexplained"), "an order to check was put on its pause meanwhile: it stays")
        os.remove(HALT)
        guard.release_memory_halt()
    finally:
        portfolio.reset_venue_book = real_reset
    open(SEED, "w").write("{torn")
    turned_down("the book cannot be read")

    # emptied, then the bind failed: the next try still pauses before the keys land, and no old snapshot comes back
    def no_pause(*_a, **_k):
        raise OSError("disk full")

    def no_write(*_a, **_k):
        raise RuntimeError("not written")

    for name, where, attr, broken in (("the pause fails", guard, "trip_halt", no_pause),
                                      (".env is not written", cc, "divert_credentials", no_write)):
        left_behind()
        os.remove(HALT)
        kept_fn = getattr(where, attr)
        setattr(where, attr, broken)
        try:
            bind_cap()
            said = ""
        except Exception as e:
            said = type(e).__name__
        finally:
            setattr(where, attr, kept_fn)
        check(said and "capital_password" not in open(ENV).read(), f"{name}: nothing is bound ({said})")
        if broken is no_pause:
            check(bool(qty("capital")) and "park-capital" in parked_ids() and os.path.exists(CAP_SENT) and os.path.exists(cl.PARKED_ACCOUNT_STATE),
                  f"{name}: the book, the parked order, the sent ones and the snapshot are as they were")
        os.path.exists(HALT) and os.remove(HALT)
        bind_cap()
        is_empty(f"{name}, then bound again")
        check(not os.path.exists(SNAP) and not os.path.exists(cl.PARKED_ACCOUNT_STATE), f"{name}: …without the old snapshot")

    # the page's flag: only while paused, on a book that really started from zero, until 啟動下單
    import portfolio_reporter as pr  # noqa: E402
    flag = lambda: pr.halt_state(hb=1, last={}).get("book_restarted")  # noqa: E731
    pause = lambda: cl._in_workspace(guard.trip_halt, "stopped by the user", "user")  # noqa: E731
    kept_block, cl._routing_block = cl._routing_block, lambda: None
    kept_start, cl._ensure_reconciler_running = cl._ensure_reconciler_running, lambda *a, **k: None
    try:
        for cmd in ("resume", "resume_wait"):
            left_behind()
            before = flag()
            bind_cap()
            on = flag()
            pause()
            still = flag()
            cl.dispatch({"cmd": cmd, "args": {}})
            pause()
            check((before, on, still, flag()) == (None, "capital", "capital", None),
                  f"book_restarted: not before, on after the bind and under another pause, gone after {cmd} ({before}, {on}, {still}, {flag()})")
        left_behind()
        bind_cap()
        os.remove(HALT)   # taken off by lib/halt_release: no 啟動下單
        off = pr.halt_state(hb=1, last={})
        pause()
        check(off["halted"] is False and "book_restarted" not in off and flag() is None, "…gone too when the pause is taken off another way")
        left_behind()
        bind_cap()
        env_file(OKX)
        check(flag() is None, "…not while 群益 is not connected")
        left_behind()
        env_file(OKX)
        os.path.exists(HALT) and os.remove(HALT)
        bind_cap()
        check("okx" in json.load(open(HALT))["reason"] and flag() == "capital", "…on when it takes another exchange's place, whose pause is the one that stands")
        machine("capital")
        env_file(CAP)
        unbind(CAP)
        bind_cap()
        check(os.path.exists(HALT) and flag() is None, "…not when the unbind had emptied the book: its dialog said so")
        left_behind()
        bind_cap()
        on = flag()
        unbind(CAP)
        bind_cap()
        check((on, flag()) == ("capital", None), f"…an unbind takes an earlier connection's note with it ({on}, {flag()})")
        left_behind()
        bind_cap()
        on = flag()
        cl.dispatch({"cmd": "credentials", "args": {"env": dict(OKX)}})
        gone = not os.path.exists(cc._book_restarted_path())
        check(on == "capital" and gone, f"…and so does another exchange taking its place ({on}, {gone})")
        left_behind()
        bind_cap()
        kept_conn = cc.connected
        try:
            def unreadable():
                raise ValueError("not text")
            cc.connected = unreadable
            st = pr.halt_state(hb=1, last={})
            check(st["halted"] is True and "book_restarted" not in st, "…a note that cannot be judged leaves the rest of the pause report as it is")
        finally:
            cc.connected = kept_conn
        left_behind()
        portfolio.reset_venue_book = no_reset
        try:
            bind_cap()
        except ValueError:
            pass
        finally:
            portfolio.reset_venue_book = real_reset
        env_file(CAP)
        pause()
        check(flag() is None and bool(qty("capital")), "…not when the book was not emptied")
        # emptied, and what comes after that failed: said at the next connection
        left_behind()
        os.remove(HALT)

        def emptied_then_fails(*a, **k):
            real_reset(*a, **k)
            raise OSError("disk full")

        portfolio.reset_venue_book = emptied_then_fails
        said = ""
        try:
            bind_cap()
        except ValueError as e:
            said = str(e)
        finally:
            portfolio.reset_venue_book = real_reset
        check(said.startswith("BOOK_NOT_RESET: ") and not qty("capital") and flag() is None and not os.path.exists(HALT),
              f"setup: the book is empty, nothing is bound, nothing is paused ({said[:14]})")
        bind_cap()
        check(flag() == "capital", f"…on at the next connection when the book was emptied by one that failed after it ({flag()})")
    finally:
        cl._routing_block, cl._ensure_reconciler_running = kept_block, kept_start

    # connected all along: the new password keeps everything
    before = machine("capital")
    env_file(CAP)
    bind_cap(capital_password="not-a-real-pw-2")
    check(open(SEED).read() == before and bool(qty("capital")) and parked_ids() == {"park-capital"} and os.path.exists(SNAP)
          and not os.path.exists(HALT), "a new password while connected: book, parked order and snapshot untouched, no pause")

    # nothing of 群益's here: the bind writes no book and sets no pause
    for n in os.listdir(os.path.join(WS, "state")):
        if n.startswith("capital_pending_sent.json"):
            os.remove(os.path.join(WS, "state", n))
    machine("okx")
    env_file()
    before = open(SEED).read()
    bind_cap()
    check(open(SEED).read() == before and parked_ids() == {"park-okx"} and not os.path.exists(HALT),
          "群益 never here before, beside another exchange's book: nothing written")
    json.dump({}, open(CAP_SENT, "w"))   # what a claimed send leaves, with its lock file
    open(CAP_SENT + ".lock", "w").close()
    env_file()
    bind_cap()
    check(open(SEED).read() == before and not os.path.exists(HALT), "…nor over an empty sent file and its lock")

    # a workspace from before the files 群益's sends are kept in: nothing of the kind was ever written there
    from lib import president_vault  # noqa: E402
    def older(*gone, without=("unparked_files",), bind=bind_cap):
        """One bind on a lib without the modules `gone` and president_vault's `without`."""
        kept_fns, kept_mods = {n: getattr(president_vault, n) for n in without}, {m: sys.modules.get(m) for m in gone}
        for n in without:
            delattr(president_vault, n)
        sys.modules.update({m: None for m in gone})
        env_file()
        try:
            bind()
            return ""
        except ValueError as e:
            return str(e)
        finally:
            for n, f in kept_fns.items():
                setattr(president_vault, n, f)
            for m, mod in kept_mods.items():
                sys.modules.pop(m) if mod is None else sys.modules.__setitem__(m, mod)

    import lib.unconfirmed  # noqa: E402,F401
    for name, gone in (("without unparked_files", ()), ("without lib.unconfirmed", ("lib.unconfirmed",)),
                       ("without lib.president_vault either", ("lib.unconfirmed", "lib.president_vault"))):
        said = older(*gone)
        check(not said and "capital_password" in open(ENV).read() and open(SEED).read() == before and not os.path.exists(HALT),
              f"an older workspace {name}, nothing of 群益's here: connected as before ({said})")
    inner = ModuleNotFoundError("No module named 'lib.other'", name="lib.other")
    try:
        cl._ws_lib_or_none("lib.unconfirmed", lambda: (_ for _ in ()).throw(inner))
        said = None
    except ModuleNotFoundError as e:
        said = e
    check(said is inner, f"…the file is there and what it imports is not: raised, not taken for an older workspace ({said})")
    left_behind()
    os.path.exists(HALT) and os.remove(HALT)
    kept_reset, was = portfolio.reset_venue_book, open(SEED).read()
    del portfolio.reset_venue_book
    try:
        for local, code in (("1", "LIB_OUTDATED"), ("", "BOOK_NOT_RESET")):
            os.environ["BLAVE_AGENT_LOCAL"] = local
            said = older(bind=cl._restart_capital_book if local else bind_cap)   # the bind's own step: only paper binds through dispatch there
            check(said.startswith(code + ": ") and "capital_password" not in open(ENV).read() and open(SEED).read() == was
                  and not os.path.exists(HALT), f"…with an earlier book it cannot empty, {'this computer' if local else 'cloud'}: {code}, nothing changed ({said})")
    finally:
        os.environ.pop("BLAVE_AGENT_LOCAL")
        portfolio.reset_venue_book = kept_reset
    machine("okx")
    json.dump({}, open(CAP_SENT, "w"))
    for p in (SEED, ORDERS, PARK, CAP_SENT):
        os.remove(p)
    env_file()
    bind_cap()
    check(not os.path.exists(SEED) and not os.path.exists(HALT), "a first bind on a new machine: no seed file is made")

    # ── 9. workspace lib without reset_venue_book: today's behaviour ─────────
    real = portfolio.reset_venue_book
    del portfolio.reset_venue_book
    try:
        before = machine("okx")
        env_file(OKX)
        unbind(OKX)
        check(open(SEED).read() == before and qty("okx") == 0.02,
              "old lib: the book is kept, no raise")
        check(os.path.exists(cl.PARKED_ACCOUNT_STATE) and not os.path.exists(SNAP),
              "…full unbind parks the snapshot as before")
        cl.dispatch({"cmd": "credentials", "args": {"env": dict(OKX)}})
        check(os.path.exists(SNAP) and not os.path.exists(cl.PARKED_ACCOUNT_STATE),
              "…and the same keys back restore it (also how a pre-0.1.48 park is handled)")
    finally:
        portfolio.reset_venue_book = real
finally:
    os.chdir(ROOT)
    shutil.rmtree(BASE, ignore_errors=True)

print("\nFAILED" if fails else "\nall ok")
sys.exit(1 if fails else 0)
