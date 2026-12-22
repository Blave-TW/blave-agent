"""CTPro send path (spec ctpro-desktop-2026-11-14 §5.1, §5.2, §5.6): while a TW broker is routed to
CTPro, no Blave order reaches that broker — the target goes to CTPro's signal file, through the same
gates an order would pass.

  S  every non-test file that imports the three TW order libs or their workers is listed here, as
     "writer" (routes through lib/ctpro_route itself) or "lib" (the lib entry refuses for it); every
     place a broker SDK sends an order is listed too
  L  routed: each futures entry point of order_capital / order_president / order_sinopac raises
     RoutedToCTPro before any login or broker call (a spy stands in for both); not routed: the same
     calls reach the spy (nothing refused by mistake); the 永豐 worker refuses a routed request too
  R  the reconciler's three TW send paths write the file and never call the lib
  W  the file: nine columns, atomic replace, a CTPro-held file retried then WriteFailed with its lag
     clock (never silent), read back
  G  each gate a write passes (HALT, the restart stop, the turn order lock, the account hold, the
     clock holds, a parked send, the wake hold): refused → file content and mtime unchanged; the
     intents run from the file's current target, not the book
  B  B_READY: shipped True; the interlock itself (set False here) writes no target (the entry points still refuse)
  T  a signal file changed outside Blave (any way the agent's shell guard misses): put back + HALT

No network, no broker, no Windows. Run: cd blave-agent && python3 tests/check_ctpro_route.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="ctpro-route-", dir=os.environ.get("SCRATCHPAD") or None)
os.chdir(TMP)
os.makedirs("manager", exist_ok=True)
os.makedirs("state", exist_ok=True)
FOLDER = os.path.join(TMP, "Blave-CTPro")
os.makedirs(FOLDER)

from lib import ctpro_route as cr  # noqa: E402
from lib import guard  # noqa: E402

cr.ROUTE_PATH = os.path.join(TMP, "credentials", "ctpro_route.json")
cr.STATE_PATH = os.path.join(TMP, "state", "ctpro_signal.json")
cr.LOCK_DIR = os.path.join(TMP, "state")
cr._sleep = lambda s: None
_clock = iter(range(10 ** 9))
cr._now = lambda: 4e9 + 100.0 * next(_clock)   # a window apart, after any real clock a child writes with: the throttle is check_ctpro_t5.py's
real_market_shut = cr.market_shut
cr.market_shut = lambda: False   # the session is open unless a check says otherwise

red = 0


def check(ok, name):
    global red
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        red += 1


def route(venue="capital", on=True, folder=FOLDER, raw=None):
    os.makedirs(os.path.dirname(cr.ROUTE_PATH), exist_ok=True)
    with open(cr.ROUTE_PATH, "w") as f:
        f.write(raw if raw is not None else json.dumps({"venue": venue, "on": on, "folder": folder}))


def unroute():
    if os.path.exists(cr.ROUTE_PATH):
        os.remove(cr.ROUTE_PATH)


def audits(event):
    try:
        return [r for r in map(json.loads, open(guard.AUDIT_PATH)) if r.get("event") == event]
    except OSError:
        return []


def sig(root):
    p = cr.signal_path(root, FOLDER)
    return (open(p).read(), os.stat(p).st_mtime_ns) if os.path.exists(p) else (None, None)


def clear_sig():
    for f in os.listdir(FOLDER):
        os.remove(os.path.join(FOLDER, f))
    if os.path.exists(cr.STATE_PATH):
        os.remove(cr.STATE_PATH)


# ── B: the interlock until the book side ships ───────────────────────────────
print("== B interlock")
check("\nB_READY = True\n" in open(os.path.join(ROOT, "lib", "ctpro_route.py"), encoding="utf-8").read()
      and cr.B_READY is True, "B0 lib/ctpro_route ships with B_READY = True (the switch is on)")
cr.B_READY = False   # the interlock itself, for a lib that has it off
route("capital")
try:
    cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
    b_refused = False
except RuntimeError as e:
    b_refused = "B_READY" in str(e)
check(b_refused and sig("TMF")[0] is None, "B1 B_READY False: write_target refuses, nothing written")
unroute()
cr.B_READY = True   # every write below tests the code B turns on

# ── S: who can reach a TW broker ─────────────────────────────────────────────
print("== S callers")
MODS = "order_capital|order_president|order_sinopac|capital_worker|president_worker|sinopac_worker"
IMPORT_RE = re.compile(
    r"^\s*(?:from\s+lib\.(?:%s)\b|import\s+lib\.(?:%s)\b|from\s+lib\s+import\s+[^\n#]*\b(?:%s)\b"
    r"|import\s+(?:%s)\b|from\s+(?:%s)\s+import)" % ((MODS,) * 5), re.M)
DYNAMIC_RE = re.compile(r"import_module\(\s*f?[\"']lib\.order_\{")
# the broker SDK's own send calls (SKCOM / unitrade / Shioaji)
SDK_SEND_RE = re.compile(r"\.SendFutureOrder\w*\(|\.SendStock\w*Order\w*\(|\.dtrade\.order\(|\bapi\.place_order\(")
CALLERS = {
    "manager/reconciler.py": "writer",      # _capital/_president/_sinopac_place_order → _ctpro_place
    "manager/flatten.py": "writer",         # close-all → _ctpro_flatten
    "manager/close_symbol.py": "writer",    # one product → _ctpro_close (TW refused unless routed)
    "lib/execute.py": "lib",                # by name: lib.order_<venue>
    "lib/venue_wiring.py": "lib",
    "lib/portfolio.py": "lib",
}
SDK_SENDERS = {
    "lib/order_capital.py": "lib",          # place_* refuse first
    "lib/order_president.py": "lib",
    "lib/sinopac_worker.py": "worker",      # execute() refuses a routed request; --sim-test is simulation only
    "runtime/president_test_order.py": "self",   # refuses while 統一 is routed (test host only)
}
found, senders = {}, set()
for base, dirs, files in os.walk(ROOT):
    dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__", "tests", ".venv", "venv")]
    for f in files:
        if not f.endswith(".py"):
            continue
        path = os.path.join(base, f)
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        src = open(path, encoding="utf-8", errors="replace").read()
        if rel not in ("lib/order_capital.py", "lib/order_president.py", "lib/order_sinopac.py") and (
                IMPORT_RE.search(src) or DYNAMIC_RE.search(src)):
            found[rel] = True
        if SDK_SEND_RE.search(src):
            senders.add(rel)
check(set(found) == set(CALLERS),
      f"S1 every importer of the TW order libs / workers is listed (new: {sorted(set(found) - set(CALLERS))}, "
      f"gone: {sorted(set(CALLERS) - set(found))})")
check(senders == set(SDK_SENDERS),
      f"S2 every broker SDK send site is listed (new: {sorted(senders - set(SDK_SENDERS))}, "
      f"gone: {sorted(set(SDK_SENDERS) - senders)})")
for rel, how in CALLERS.items():
    if how == "writer":
        check("ctpro_route" in open(os.path.join(ROOT, rel), encoding="utf-8").read(),
              f"S3 {rel} is a writer: it routes through lib/ctpro_route")

# ── L: the lib entry points ──────────────────────────────────────────────────
print("== L lib entry points")


class SpyReached(Exception):
    pass


spied = []


def spy(name):
    def _f(*a, **k):
        spied.append(name)
        raise SpyReached(name)
    return _f


_STATE_DIRS = [os.path.join(ROOT, "state", "execution", "money_pids"), os.path.join(ROOT, "state", "execution"), os.path.join(ROOT, "state")]
_HAD_STATE = [os.path.exists(d) for d in _STATE_DIRS]


def _drop_state_dirs():
    """The money-process markers (lib/guard anchors them to the checkout, not the cwd) leave empty dirs once their
    processes exit: take away the ones this run made, only while empty (R18: a run must not leave the repo's state/).
    Registered before anything marks, so it runs after every marker's own atexit removal."""
    for d, had in zip(_STATE_DIRS, _HAD_STATE):
        if not had:
            try:
                os.rmdir(d)
            except OSError:
                pass


import atexit  # noqa: E402
atexit.register(_drop_state_dirs)
import lib.order_capital as oc  # noqa: E402
import lib.order_president as op  # noqa: E402
import lib.order_sinopac as osj  # noqa: E402
from lib import guard as _g  # noqa: E402
# the order libs' snapshot-refresh flags and the money-pid dir are anchored to the repo, not the cwd: point them at TMP,
# or a run writes the checkout's own state/ (code-auditor round 9 R18, the same for this file)
oc._REFRESH_FLAG = os.path.join(TMP, "state", "capital_refresh")
op._REFRESH_FLAG = os.path.join(TMP, "state", "president_refresh")
osj.REFRESH_FLAG = os.path.join(TMP, "state", "sinopac_refresh")
_g.MONEY_PID_DIR = os.path.join(TMP, "state", "execution", "money_pids")
_g.TURN_MONEY_LOCK = os.path.join(TMP, "state", "execution", "turn_money.lock")
os.makedirs(os.path.join(TMP, "state", "execution"), exist_ok=True)

oc._get_session = spy("capital login")
oc.capital_vault.mark_order_sent = spy("capital mark")
op._place = spy("president place")
op._session = spy("president login")
op._check_window = lambda fields: None
osj.FUTURES_VERIFIED = True
osj.tw_clock = types.SimpleNamespace(entry_hold=lambda: None, queued_until=lambda: None)
osj._worker_alive = spy("sinopac worker")
osj._write_request = spy("sinopac request")

CALLS = {
    "capital.place entry": lambda: oc.place_futures_market_order({}, "TM0000", "buy", 1, "entry"),
    "capital.place reduce": lambda: oc.place_futures_market_order({}, "TM0000", "sell", 1, "reduce"),
    "capital.close_position_partial": lambda: oc.close_position_partial({}, "TM2612", "long", 1),
    "president.place entry": lambda: op.place_futures_market_order({}, "TMF", "buy", 1, "entry"),
    "president.place reduce": lambda: op.place_futures_market_order({}, "TMF", "sell", 1, "reduce"),
    "president.close_position_partial": lambda: op.close_position_partial({}, "TMF", "long", 1),
    "sinopac.place entry": lambda: osj.place_futures_market_order({}, "TMF", "buy", 1, "entry"),
    "sinopac.place reduce": lambda: osj.place_futures_market_order({}, "TMF", "sell", 1, "reduce"),
    "sinopac.close_position_partial": lambda: osj.close_position_partial({}, "TMF", "long", 1),
}
VENUE_OF = {"capital": "capital", "president": "president", "sinopac": "sinopac"}


def outcome(fn):
    try:
        fn()
        return "returned"
    except cr.RoutedToCTPro:
        return "routed"
    except SpyReached:
        return "spy"
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"


for name, fn in CALLS.items():
    venue = VENUE_OF[name.split(".")[0]]
    unroute()
    del spied[:]
    check(outcome(fn) == "spy" and spied, f"L1 not routed: {name} goes on to the broker ({outcome(fn)})")
    route(venue)
    del spied[:]
    n = len(audits("order_denied_ctpro"))
    got = outcome(fn)
    check(got == "routed" and not spied and len(audits("order_denied_ctpro")) == n + 1,
          f"L2 routed: {name} raises RoutedToCTPro, no login, no broker call, audited ({got}, {spied})")
    if name.endswith("close_position_partial"):
        check(audits("order_denied_ctpro")[-1].get("direction") == "long",
              f"L2b {name} refuses at its own entry, not only through place_futures_market_order")
    other = "president" if venue != "president" else "capital"
    route(other)
    del spied[:]
    check(outcome(fn) == "spy", f"L3 another venue routed: {name} still goes to its broker")
route(raw="{not json")
del spied[:]
check(outcome(CALLS["capital.place reduce"]) == "routed" and not spied,
      "L4 a route file that cannot be read refuses (fail closed)")
route("capital", on=False)
check(outcome(CALLS["capital.place reduce"]) == "spy", "L5 a route switched off sends as before")
route("capital")
check(outcome(lambda: oc.place_stock_order({}, "2330", "buy", 1)) == "spy",
      "L6 群益 stock orders are not CTPro's: not refused while its futures are routed")
unroute()

# the 永豐 worker refuses a routed request even if one reached it
import lib.sinopac_worker as sw  # noqa: E402
check(os.path.normpath(sw.CTPRO_ROUTE_PATH) == os.path.normpath(os.path.join(os.path.dirname(ROOT), "credentials",
                                                                             "ctpro_route.json")),
      f"L7a the 永豐 worker reads the same route file as lib/ctpro_route ({sw.CTPRO_ROUTE_PATH})")
sw.CTPRO_ROUTE_PATH = cr.ROUTE_PATH
twin = []
for raw in (None, '{"venue": "sinopac", "on": true, "folder": "x"}', '{"venue": "sinopac", "on": false}',
            '{"venue": "capital", "on": true}', '["sinopac"]', "{broken", '{"venue": "sinopac", "on": "yes"}',
            "{}", "null", "\ufeff" + '{"venue": "sinopac", "on": true}', "", "<dir>"):
    unroute()
    if raw == "<dir>":
        os.makedirs(cr.ROUTE_PATH)
    elif raw is not None:
        with open(cr.ROUTE_PATH, "w", encoding="utf-8") as f:
            f.write(raw)
    twin.append((raw, sw._ctpro_routed(), cr.routed("sinopac")))
    if raw == "<dir>":
        os.rmdir(cr.ROUTE_PATH)
check(all(a_ == b_ for _, a_, b_ in twin)
      and [a_ for _, a_, _ in twin] == [False, True, False, False, True, True, False, False, True, True, True, True],
      f"L7b the worker's own route read answers as ctpro_route.routed('sinopac') does, unreadable = routed ({twin})")
unroute()
route("sinopac")
req = {"venue": "sinopac", "market": "futures", "symbol": "TMF", "action": "buy", "qty": 1, "unit": "lots",
       "intent": "entry", "expires_at": time.time() + 60}
sent = []
fake_sj = types.ModuleType("shioaji")
sys.modules["shioaji"] = fake_sj
sw.read_account = lambda api, acct: sent.append("read") or {"positions": [], "listed": []}
resp = sw.execute(types.SimpleNamespace(place_order=lambda *a, **k: sent.append("place")), None, req, False)
check(resp.get("status") == "rejected" and "CTPro" in str(resp.get("error")) and "place" not in sent,
      f"L7 永豐 worker: a request for a routed 永豐 is rejected before any read or send ({resp}, {sent})")
unroute()

# ── R: the reconciler's TW send paths ────────────────────────────────────────
print("== R reconciler")
from manager import reconciler as rc  # noqa: E402
import lib.portfolio as pf  # noqa: E402

BOOK = {}
pf.own_positions_only = lambda cfg: True
pf.ledger_positions = lambda venue=None: {k: dict(v) for k, v in BOOK.get(venue, {}).items()}
pf.load_portfolio_config = lambda: {"amounts": {"s1": 2, "s2": 1}, "exchanges": {"s1": "capital", "s2": "capital"}}
pf._strategy_key = lambda name: "TMF"
rc.load_portfolio_config = pf.load_portfolio_config
rc._tw_entry_held = lambda sym, venue: False
rc._tw_close_held = lambda sym, venue: False
rc._tw_halt_close_held = lambda sym, venue: False
rc._capital_read_after_send = lambda root: True
rc._capital_nets = spy("capital account read for a send")
rc._president_nets = spy("president account read for a send")
rc._sinopac_nets = spy("sinopac account read for a send")
op.snapshot_caught_up = lambda productid=None: (True, 0, 0)
rc._sinopac_acct = lambda: types.SimpleNamespace(snapshot_caught_up=lambda: (True, 0, 0))
pf.book_months = lambda venue=None, config=None: {}
lib_sends = []
oc.place_futures_market_order = lambda *a, **k: lib_sends.append(("capital", a)) or {"status": "filled", "fill_qty": a[3]}
op.place_futures_market_order = lambda *a, **k: lib_sends.append(("president", a)) or {"status": "filled", "fill_qty": a[3]}
osj.place_futures_market_order = lambda *a, **k: lib_sends.append(("sinopac", a)) or {"status": "filled", "fill_qty": a[3]}
PLACE = {"capital": rc._capital_place_order, "president": rc._president_place_order,
         "sinopac": rc._sinopac_place_order}


def book(venue, lots):
    BOOK[venue] = {} if not lots else {"TMF": {"side": "long" if lots > 0 else "short", "size": float(abs(lots)),
                                                "qty": float(abs(lots))}}


def target_in_file(root="TMF"):
    content = sig(root)[0]
    return None if content is None else int(content.split(",")[4])


for venue, place in PLACE.items():
    clear_sig()
    route(venue)
    del lib_sends[:], spied[:]
    book(venue, 0)
    out = place("TMF", 2, {"type": "futures_contracts"})
    check(out is False and target_in_file() == 2 and not lib_sends and not spied,
          f"R1 {venue}: an entry of 2 from flat writes target 2, the lib is never called ({sig('TMF')[0]}, {lib_sends}, {spied})")
    out = place("TMF", 2, {"type": "futures_contracts"})
    check(target_in_file() == 2, f"R2 {venue}: the next round with the book unchanged writes the same target, never 4")
    book(venue, 2)
    place("TMF", -2, {"type": "futures_contracts"}, reduce_only=True)
    check(target_in_file() == 0 and not lib_sends, f"R3 {venue}: a close of the book's 2 writes 0")
    place("TMF", -1, {"type": "futures_contracts"})
    check(target_in_file() == 0 and not lib_sends,
          f"R4a {venue}: a flip's entry leg while CTPro has not filled the close (book still 2) waits (spec §5.2)")
    book(venue, 0)   # the account showed the close; the claim booked it
    place("TMF", -1, {"type": "futures_contracts"})
    check(target_in_file() == -1 and not lib_sends,
          f"R4 {venue}: a flip's entry leg (after its close leg) writes the new side's -1, not 1")
    book(venue, 2)
    cr.write_target(venue, "TMF", 2, base=2, source="reconciler")
    place("TMF", 1, {"type": "futures_contracts"})
    check(target_in_file() == 3, f"R5 {venue}: an add of 1 on a book of 2 (the file at 2) writes 3")
    book(venue, 2)
    place("TMF", -2, {"type": "futures_contracts"}, reduce_only=True)
    check(target_in_file() == 1, f"R5b {venue}: the diff starts at the file (3), not the book (2): a leg of -2 writes 1")
    unroute()
    clear_sig()
    del lib_sends[:]
    book(venue, 0)
    try:
        place("TMF", 2, {"type": "futures_contracts"})
    except SpyReached:
        pass
    check(sig("TMF")[0] is None and (lib_sends or spied),
          f"R6 {venue}: not routed — no file, the lib (or its account read) is reached as before ({lib_sends}, {spied})")
check(sig("TMF")[0] is None, "R7 nothing is written while no route is on")
route("capital")
pf.own_positions_only = lambda cfg: False
clear_sig()
try:
    rc._capital_place_order("TMF", 2, {"type": "futures_contracts"})
    refused = False
except RuntimeError:
    refused = True
check(refused and sig("TMF")[0] is None, "R8 no self ledger: refused, nothing written (the target needs the book)")
pf.own_positions_only = lambda cfg: True
real_replace = os.replace


def always_held(src, dst):
    if dst.endswith("Blave_TMF.txt"):
        raise PermissionError(32, "used by another process")
    return real_replace(src, dst)


book("capital", 0)
del lib_sends[:]
if os.path.exists("manager/order_errors.json"):
    os.remove("manager/order_errors.json")
os.replace = always_held
try:
    out = rc._capital_place_order("TMF", 1, {"type": "futures_contracts"})
finally:
    os.replace = real_replace
rows = json.load(open("manager/order_errors.json")) if os.path.exists("manager/order_errors.json") else []
check(out is False and not lib_sends and rows and rows[-1].get("kind") == "ctpro_lag" and rows[-1].get("p1") is False
      and rows[-1].get("target") == 1 and rows[-1].get("since") and "leg" not in rows[-1],
      f"R9 the file stays held: no fill, no lib send, a ctpro_lag row (P2, not a rejection) with target and since "
      f"({out}, {rows[-1:] if rows else rows})")
check(rows and not rows[-1].get("silent"), f"R9b the first failed write is a notice, never silent (§5.6) ({rows[-1:]})")
os.replace = always_held
try:
    rc._capital_place_order("TMF", 1, {"type": "futures_contracts"})
finally:
    os.replace = real_replace
rows2 = json.load(open("manager/order_errors.json"))
check(len([x for x in rows2 if x.get("kind") == "ctpro_lag" and not x.get("silent")]) == 1
      and rows2[-1].get("count") == 2,
      f"R9c the next failure of the same write counts on that row, no second notice ({rows2[-1:]})")
clear_sig()

# ── W: the file ──────────────────────────────────────────────────────────────
print("== W file")
clear_sig()
route("capital")
book("capital", 0)
r = cr.write_target("capital", "TMF", 2, base=0, source="reconciler")
content, m1 = sig("TMF")
check(r["written"] and content == "TMF1,Blave_TMF,0,0,2,0,0,6,0",
      f"W1 nine columns: code, name, 0, 0, target, 0, price 0, max lots 2×(2+1)=6, 0 ({content!r})")
check(not [f for f in os.listdir(FOLDER) if f != "Blave_TMF.txt"], "W2 nothing but the signal file is left in the folder")
r = cr.write_target("capital", "TMF", 2, base=0, source="reconciler")
check(not r["written"] and sig("TMF")[1] == m1, "W3 the same target again: not rewritten (mtime unchanged)")
cr.write_target("capital", "TMF", 0, base=2, source="flatten")
check(sig("TMF")[0] == "TMF1,Blave_TMF,0,0,0,0,0,6,0", "W4 a close to 0 keeps column 8 at the portfolio's 6, not 0")
real_replace = os.replace
tries = []


def held_open(src, dst):
    if dst.endswith("Blave_TMF.txt"):
        tries.append(dst)
        raise PermissionError(32, "The process cannot access the file because it is being used by another process")
    return real_replace(src, dst)


os.replace = held_open
before = sig("TMF")
n = len(audits("ctpro_write_failed"))
try:
    cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
    err = None
except cr.WriteFailed as e:
    err = e
os.replace = real_replace
st = json.load(open(cr.STATE_PATH))
check(err is not None and len(tries) >= 5 and sig("TMF") == before and len(audits("ctpro_write_failed")) == n + 1
      and st["TMF"].get("failed_since") and not [f for f in os.listdir(FOLDER) if f.endswith(".tmp")],
      f"W5 WinError 32 the whole 2 s: retried ({len(tries)}×), then WriteFailed with its lag clock, audited, "
      f"no temp file left ({err})")
since = st["TMF"]["failed_since"]
os.replace = held_open
try:
    cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
except cr.WriteFailed as e:
    err = e
os.replace = real_replace
check(err.since == since, "W6 a second failure keeps the first failure's time (the lag clock does not restart)")
del tries[:]
flaky = {"n": 0}


def held_twice(src, dst):
    if dst.endswith("Blave_TMF.txt") and flaky["n"] < 2:
        flaky["n"] += 1
        raise PermissionError(5, "Access is denied")
    return real_replace(src, dst)


os.replace = held_twice
r = cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
os.replace = real_replace
check(r["written"] and target_in_file() == 1 and "failed_since" not in json.load(open(cr.STATE_PATH))["TMF"],
      "W7 held for two tries, then free: written, the lag clock cleared")
orig = cr._replace


def lands_other(tmp, dst):
    orig(tmp, dst)
    with open(dst, "w") as f:
        f.write("TMF1,Blave_TMF,0,0,9,0,0,6,0")


cr._replace = lands_other
try:
    cr.write_target("capital", "TMF", 2, base=1, source="reconciler")
    rb = None
except cr.WriteFailed as e:
    rb = e
cr._replace = orig
check(rb is not None, "W8 a file that reads back different is a failed write")
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
replaced, real_read = [], cr._read_bytes
cr._replace = lambda tmp, dst: (replaced.append(os.path.basename(tmp)) if dst.endswith("Blave_TMF.txt") else None) or orig(tmp, dst)
cr._read_bytes = lambda path: b"garbage" if path.endswith(".tmp") else real_read(path)
before = sig("TMF")
try:
    cr.write_target("capital", "TMF", 2, base=1, source="reconciler")
    rb = None
except cr.WriteFailed as e:
    rb = e
cr._read_bytes = real_read
check(rb is not None and not replaced and sig("TMF") == before,
      "W11 the temp file is read back BEFORE it replaces the signal file: a bad one never lands")
cr.write_target("capital", "TMF", 2, base=1, source="reconciler")
cr._replace = orig
check(replaced and str(os.getpid()) in replaced[-1] and replaced[-1].startswith("~Blave_TMF"),
      f"W12 the temp file is this process's own (pid in its name: {replaced[-1:]})")
holder = subprocess.Popen([sys.executable, "-c", f"""
import os, sys, time
sys.path.insert(0, {ROOT!r})
from lib import guard
fd = os.open({os.path.join(cr.LOCK_DIR, "ctpro_TMF.lock")!r}, os.O_RDWR | os.O_CREAT, 0o600)
from lib import ctpro_route
assert ctpro_route._try_lock(fd)
print("held", flush=True)
time.sleep(30)
"""], stdout=subprocess.PIPE, text=True)
holder.stdout.readline()
cr.LOCK_WAIT_S, real_wait = 0.3, cr.LOCK_WAIT_S
real_sleep, cr._sleep = cr._sleep, time.sleep
before = sig("TMF")
try:
    cr.write_target("capital", "TMF", 3, base=2, source="close_symbol")
    lk = None
except cr.WriteFailed as e:
    lk = e
holder.kill()
holder.wait()
cr._sleep, cr.LOCK_WAIT_S = real_sleep, real_wait
check(lk is not None and sig("TMF") == before and lk.first
      and json.load(open(cr.STATE_PATH))["TMF"].get("failed_since") == lk.since,
      f"W13 another process writing the same product: this one waits, then WriteFailed (a notice, its lag clock "
      f"started), nothing written ({lk})")
for bad in (dict(source="agent"), dict(source="reconciler", root="BTCUSDT"), dict(source="reconciler", target=1.5)):
    kw = {"source": bad["source"]}
    try:
        cr.write_target("capital", bad.get("root", "TMF"), bad.get("target", 1), base=0, **kw)
        ok = False
    except ValueError:
        ok = True
    check(ok, f"W9 refused: {bad}")
route("president")
try:
    cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
    ok = False
except RuntimeError:
    ok = True
check(ok, "W10 a venue that is not the routed one: nothing written")
route("capital")

# ── G: gates ─────────────────────────────────────────────────────────────────
print("== G gates")


def unchanged_after(fn):
    before = sig("TMF")
    time.sleep(0.01)
    try:
        fn()
        raised = None
    except Exception as e:  # noqa: BLE001
        raised = e
    return sig("TMF") == before, raised


clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
guard.trip_halt("user request", "web")
same, e = unchanged_after(lambda: cr.write_target("capital", "TMF", 2, base=1, source="reconciler"))
check(same and isinstance(e, guard.Halted), f"G1 HALT: an entry write is refused, file untouched ({e})")
same, e = unchanged_after(lambda: cr.write_target("capital", "TMF", 0, base=1, source="reconciler"))
check(same and isinstance(e, guard.Halted), f"G2 HALT: a reduce without the user's close pass is refused too ({e})")
same, e = unchanged_after(lambda: cr.write_target("capital", "TMF", -1, base=1, source="reconciler"))
check(same and isinstance(e, guard.Halted), "G3 HALT: a flip (reduce + entry) is refused whole")
guard.clear_halt("test")
guard.trip_halt("user request", "web")
child = subprocess.run([sys.executable, "-c", f"""
import json, os, sys
sys.path.insert(0, {ROOT!r})
from lib import ctpro_route as cr, guard
cr.ROUTE_PATH, cr.STATE_PATH, cr.LOCK_DIR, cr.B_READY = {cr.ROUTE_PATH!r}, {cr.STATE_PATH!r}, {cr.LOCK_DIR!r}, True
import lib.portfolio as pf
pf.load_portfolio_config = lambda: {{"amounts": {{"s1": 2}}, "exchanges": {{"s1": "capital"}}}}
pf._strategy_key = lambda n: "TMF"
guard.grant_halt_closes("flatten")
out = []
for t, b in ((0, 1), (2, 0)):
    try:
        cr.write_target("capital", "TMF", t, base=b, source="flatten")
        out.append("written")
    except guard.Halted:
        out.append("halted")
print(" ".join(out))
"""], capture_output=True, text=True, cwd=TMP)
check(child.stdout.split() == ["written", "halted"] and target_in_file() == 0,
      f"G4 HALT + the user's close pass: writing 0 goes, an entry still does not ({child.stdout.strip()} "
      f"{child.stderr.strip()[-200:]})")
guard.clear_halt("test")
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
os.makedirs(os.path.dirname(guard.RESTART_STOP_PATH), exist_ok=True)
open(guard.RESTART_STOP_PATH, "w").write("{}")
same, e = unchanged_after(lambda: cr.write_target("capital", "TMF", 0, base=1, source="reconciler"))
check(same and isinstance(e, guard.Halted), f"G5 machine restarted: even a write of 0 is refused ({e})")
os.remove(guard.RESTART_STOP_PATH)
json.dump({"book_hold": {"venue": "capital"}}, open(guard.ACCOUNT_GUARD_PATH, "w"))
same, e = unchanged_after(lambda: cr.write_target("capital", "TMF", 0, base=1, source="reconciler"))
check(same and isinstance(e, guard.Halted), f"G6 account hold (key changed, account unconfirmed): refused ({e})")
os.remove(guard.ACCOUNT_GUARD_PATH)
cr.write_target("capital", "TMF", 2, base=0, source="reconciler")
json.dump({"book_hold": {"venue": "capital"}}, open(guard.ACCOUNT_GUARD_PATH, "w"))
same, e = unchanged_after(lambda: cr.write_target("capital", "TMF", 0, base=0, source="flatten"))
check(same and isinstance(e, guard.Halted),
      f"G6b the book says 0, the file says 2: writing 0 is a reduce of 2 for the gates — the account hold refuses it ({e})")
os.remove(guard.ACCOUNT_GUARD_PATH)
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
os.environ["BLAVE_TURN_INTERRUPT_FILE"] = os.path.join(TMP, "turn-a")
real_try = guard._try_lock
guard._try_lock = lambda fd: False
os.makedirs(os.path.dirname(guard.TURN_MONEY_LOCK), exist_ok=True)
open(guard.TURN_MONEY_LOCK + ".owner", "w").write(os.path.join(TMP, "turn-b"))
same, e = unchanged_after(lambda: cr.write_target("capital", "TMF", 2, base=1, source="reconciler"))
check(same and isinstance(e, guard.TurnMoneyBusy), f"G7 another chat holds the order lock: refused, nothing written ({e})")
guard._try_lock = real_try
os.remove(guard.TURN_MONEY_LOCK + ".owner")
del os.environ["BLAVE_TURN_INTERRUPT_FILE"]
# the reconciler's own holds sit before its CTPro write
book("capital", 1)
rc._tw_entry_held = lambda sym, venue: True
same, _ = unchanged_after(lambda: rc._capital_place_order("TMF", 1, {"type": "futures_contracts"}))
check(same, "G8 TAIFEX clock / session hold on an entry: nothing written")
rc._tw_entry_held = lambda sym, venue: False
rc._tw_close_held = lambda sym, venue: True
same, _ = unchanged_after(lambda: rc._capital_place_order("TMF", -1, {"type": "futures_contracts"}, reduce_only=True))
check(same, "G9 TAIFEX clock hold on a close: nothing written")
rc._tw_close_held = lambda sym, venue: False
json.dump({"TMF": {"legs": [{"lots": 1, "at": time.time()}]}}, open(rc.CAPITAL_PENDING_PATH, "w"))
same, _ = unchanged_after(lambda: rc._capital_place_order("TMF", 1, {"type": "futures_contracts"}))
check(same, "G10 a parked send on the product: no new exposure written")
os.remove(rc.CAPITAL_PENDING_PATH)
# woke from sleep: lib.portfolio holds the entry before any place_order is called
calls = []
pf.load_portfolio_config = lambda: {"self_ledger": False, "amounts": {"s1": 2}, "exchanges": {"s1": "capital"}}
json.dump(pf.load_portfolio_config(), open("manager/portfolio_config.json", "w"))
real_agg = pf.aggregate_portfolio
ROW = {"side": "long", "size": 2.0, "exchange": "capital", "asset_spec": {"type": "futures_contracts"},
       "market": "swap", "contributors": [{"strategy": "s1"}], "gated": False}
for held in (True, False):
    del calls[:]
    pf.aggregate_portfolio = lambda: {"TMF": dict(ROW, **({"stale_target": ["s1"], "wake_hold": ["s1"]} if held else {}))}
    try:
        pf.reconcile(get_positions_fn=lambda: {}, place_order_fn=lambda *a, **k: calls.append(a) or False, threshold=0)
    except Exception as e:  # noqa: BLE001
        calls.append(("raised", repr(e)))
    if held:
        check(not calls, f"G11 woke from sleep, not recomputed: the entry never reaches place_order ({calls})")
    else:
        asked = cr.recorded_targets("capital").get("TMF", 1)
        check(calls and calls[0][0] == "TMF" and calls[0][1] + asked == 2.0,
              f"G12 …and once recomputed it does, from what the file asks ({asked}) to 2 ({calls})")
pf.aggregate_portfolio = real_agg

# ── T: a signal file changed outside Blave ───────────────────────────────────
print("== T tamper")
clear_sig()
route("capital")
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
mine = sig("TMF")[0]
# what a shell command the guard misses would do (a name built at run time: tests/check_cred_guard CTPRO_KNOWN_GAPS)
with open(os.path.join(FOLDER, "Blave_" + "TM" + "F.txt"), "w") as f:
    f.write("TMF1,Blave_TMF,0,0,5,0,0,6,0")
n = len(audits("ctpro_tamper"))
hit = cr.check_tamper("capital")
info = guard.halt_info() or {}
check(hit == ["TMF"] and sig("TMF")[0] == mine and guard.halted() and info.get("source") == "reconciler"
      and "CTPro" in info.get("reason", "") and len(audits("ctpro_tamper")) == n + 1,
      f"T1 changed outside Blave: put back to Blave's line, HALT (source reconciler, CTPro reason), audited ({hit}, {info})")
guard.clear_halt("test")
os.remove(cr.signal_path("TMF", FOLDER))
t2 = cr.check_tamper("capital")
check(t2 == ["TMF"] and sig("TMF")[0] is None and guard.halted(),
      f"T2 deleted outside Blave: HALT only — what CTPro holds now is unknown, so nothing is written back "
      f"({t2}, {sig('TMF')[0]}, {guard.halted()})")
guard.clear_halt("test")
with open(cr.signal_path("TMF", FOLDER), "w") as f:
    f.write("TMF1,Blave_TMF,0,0,-3,0,0,6,0")
try:
    cr.write_target("capital", "TMF", 2, base=1, source="reconciler")
    te = None
except guard.Halted as e:
    te = e
check(te is not None and sig("TMF")[0] == "TMF1,Blave_TMF,0,0,-3,0,0,6,0" and guard.halted(),
      "T3 a write that finds the file changed to the other side: HALT only (putting 1 back would cross 0), "
      "the new target is not written")
guard.clear_halt("test")
with open(cr.signal_path("TMF", FOLDER), "w") as f:
    f.write(mine)
check(cr.check_tamper("capital") == [], "T4 untouched: nothing found, no HALT")
other = os.path.join(TMP, "Other-CTPro")
os.makedirs(other, exist_ok=True)
route("capital", folder=other)
check(cr.check_tamper("capital") == [] and not guard.halted(),
      "T5 the user picked another folder: Blave's record of the old one is not a tamper there")
route("capital")
with open(cr.signal_path("TMF", FOLDER), "w") as f:
    f.write("TMF1,Blave_TMF,0,0,4,0,0,6,0")
real_hw = rc._hand_wired_routed
rc._hand_wired_routed = lambda: "capital"
rc._ctpro_tamper_round()
rc._hand_wired_routed = real_hw
check(sig("TMF")[0] == mine and guard.halted(), "T6 the reconciler checks every round (_get_positions_guarded)")
guard.clear_halt("test")
check("_ctpro_tamper_round()" in open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read().split(
    "def _get_positions_guarded(")[1].split("def ")[0], "T7 …at the top of _get_positions_guarded")

# ── N: the record, and files Blave never wrote (re-audit N1–N3, P2-7, P3) ─────
print("== N record")
check('STATE_PATH = os.path.join(os.path.dirname(_WS), "credentials", "ctpro_signal.json")'
      in open(os.path.join(ROOT, "lib", "ctpro_route.py"), encoding="utf-8").read(),
      "N1a the record lives in <base>/credentials beside the route, out of the workspace")


def forge(content, file_content, folder=FOLDER):
    clear_sig()
    with open(cr.signal_path("TMF", folder), "w") as f:
        f.write(file_content)
    json.dump({"TMF": {"content": content, "folder": folder}}, open(cr.STATE_PATH, "w"))


forge("TMF1,Blave_TMF,0,0,5,0,0,6,0", "TMF1,Blave_TMF,0,0,1,0,0,6,0")
hit = cr.check_tamper("capital")
check(hit == ["TMF"] and target_in_file() == 1 and guard.halted(),
      f"N1b a record saying 5 against a file saying 1: never written out to 5 (farther from 0) — HALT only ({target_in_file()})")
guard.clear_halt("test")
forge("TMF1,Blave_TMF,0,0,1,0,0,6,0", "TMF1,Blave_TMF,0,0,3,0,0,6,0")
json.dump({"book_hold": {"venue": "capital"}}, open(guard.ACCOUNT_GUARD_PATH, "w"))
cr.check_tamper("capital")
os.remove(guard.ACCOUNT_GUARD_PATH)
check(target_in_file() == 3 and guard.halted(), "N1c putting 1 back is a reduce the account hold refuses: HALT only")
guard.clear_halt("test")
forge("TMF1,Blave_TMF,0,0,1,0,0,6,0", "TMF1,Blave_TMF,0,0,3,0,0,6,0")
cr.B_READY = False
cr.check_tamper("capital")
cr.B_READY = True
check(target_in_file() == 3 and guard.halted(), "N0 B_READY False: a tamper HALTs, nothing is written back")
guard.clear_halt("test")
# killed between the steps of a write
forge("TMF1,Blave_TMF,0,0,1,0,0,6,0", "TMF1,Blave_TMF,0,0,2,0,0,6,0")
json.dump({"TMF": {"content": "TMF1,Blave_TMF,0,0,1,0,0,6,0", "pending": "TMF1,Blave_TMF,0,0,2,0,0,6,0",
                   "folder": FOLDER}}, open(cr.STATE_PATH, "w"))
hit = cr.check_tamper("capital")
st = json.load(open(cr.STATE_PATH))["TMF"]
check(hit == [] and not guard.halted() and target_in_file() == 2 and st["content"].split(",")[4] == "2",
      f"N2a killed after the file landed, before its record: not a tamper, nothing written back, the record catches up ({st})")
forge("TMF1,Blave_TMF,0,0,1,0,0,6,0", "TMF1,Blave_TMF,0,0,1,0,0,6,0")
json.dump({"TMF": {"content": "TMF1,Blave_TMF,0,0,1,0,0,6,0", "pending": "TMF1,Blave_TMF,0,0,2,0,0,6,0",
                   "folder": FOLDER}}, open(cr.STATE_PATH, "w"))
check(cr.check_tamper("capital") == [] and not guard.halted() and target_in_file() == 1,
      "N2b killed after the record, before the file: not a tamper")
clear_sig()
json.dump({"TMF": {"content": None, "pending": "TMF1,Blave_TMF,0,0,2,0,0,6,0", "folder": FOLDER}},
          open(cr.STATE_PATH, "w"))
check(cr.check_tamper("capital") == [] and not guard.halted() and sig("TMF")[0] is None,
      "N2e the very first write killed before its file landed: no file is not a tamper")
real_save, saves = cr._save_state, []


def save_fails_on(n):
    def _s(state):
        saves.append(1)
        if len(saves) == n:
            raise OSError(28, "No space left on device")
        return real_save(state)
    return _s


clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
del saves[:]
cr._save_state = save_fails_on(1)
try:
    cr.write_target("capital", "TMF", 2, base=1, source="reconciler")
    sv = None
except cr.WriteFailed as e:
    sv = e
cr._save_state = real_save
check(sv is not None and sv.first and target_in_file() == 1,
      f"N2c the record cannot be saved before the write: WriteFailed (a notice), the file not touched ({sv})")
del saves[:]
cr._save_state = save_fails_on(2)
try:
    cr.write_target("capital", "TMF", 2, base=1, source="reconciler")
    sv = None
except cr.WriteFailed as e:
    sv = e
cr._save_state = real_save
check(sv is not None and target_in_file() == 2 and cr.check_tamper("capital") == [] and not guard.halted(),
      f"N2d the record cannot be saved after the write: WriteFailed, never swallowed; the landed file is not a tamper ({sv})")
# files Blave never wrote
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
with open(os.path.join(FOLDER, "Blave_TXF.txt"), "w") as f:
    f.write("TXF1,Blave_TXF,0,0,3,0,0,2,0")
with open(os.path.join(FOLDER, "Blave_MXF.txt"), "w") as f:
    f.write("MXF1,Blave_MXF,0,0,0,0,0,2,0")
with open(os.path.join(FOLDER, "Blave_FOO.txt"), "w") as f:
    f.write("x")
hit = cr.check_tamper("capital")
left_names = sorted(os.listdir(FOLDER))
check(sorted(hit) == ["Blave_FOO.txt", "TXF"] and guard.halted()
      and "Blave_TXF.txt" not in left_names and "Blave_FOO.txt" not in left_names
      and any(n.startswith("Blave_TXF.txt.quarantine-") for n in left_names)
      and any(n.startswith("Blave_FOO.txt.quarantine-") for n in left_names)
      and "Blave_MXF.txt" in left_names and target_in_file() == 1,
      f"N3 a Blave_*.txt Blave never wrote (a position, or any other name): set aside (kept), HALT; a 0 file "
      f"and Blave's own are left ({hit}, {left_names})")
guard.clear_halt("test")
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
with open(os.path.join(FOLDER, "Blave_TXF.txt"), "w") as f:
    f.write("TXF1,Blave_TXF,0,0,2,0,0,2,0")
try:
    cr.write_target("capital", "TXF", 0, base=0, source="flatten")
    nh = None
except guard.Halted as e:
    nh = e
check(nh is not None and guard.halted() and not os.path.exists(os.path.join(FOLDER, "Blave_TXF.txt")),
      "N3b a write that finds a position file Blave never wrote: not taken as the current target — set aside, HALT")
guard.clear_halt("test")
# P3: stale temp files, the reconciler's check inside try, the holiday table
clear_sig()
old_tmp, new_tmp = os.path.join(FOLDER, "~Blave_TMF.999991.tmp"), os.path.join(FOLDER, "~Blave_TMF.999992.tmp")
for p_ in (old_tmp, new_tmp):
    open(p_, "w").write("x")
os.utime(old_tmp, (time.time() - 3600, time.time() - 3600))
cr.check_tamper("capital")
check(not os.path.exists(old_tmp) and os.path.exists(new_tmp), "P3a a dead writer's old temp file is swept; a fresh one stays")
os.remove(new_tmp)
real_hw = rc._hand_wired_routed
rc._hand_wired_routed = lambda: (_ for _ in ()).throw(RuntimeError("venue lookup broke"))
try:
    rc._ctpro_tamper_round()
    tr = None
except Exception as e:  # noqa: BLE001
    tr = e
rc._hand_wired_routed = real_hw
check(tr is None, f"P3b the reconciler's tamper check never takes the round down ({tr})")
import lib.tw_clock as twc  # noqa: E402
import lib.data as ldata  # noqa: E402
real_q, real_closed = twc.queued_until, ldata._tw_feed_closed
twc.queued_until = lambda now=None: None
ldata._tw_feed_closed = lambda now, headers: True
holiday = real_market_shut()
ldata._tw_feed_closed = lambda now, headers: False
trading = real_market_shut()
twc.queued_until = lambda now=None: 123.0
night = real_market_shut()
twc.queued_until, ldata._tw_feed_closed = real_q, real_closed
check(holiday is True and trading is False and night is True,
      f"P3c market shut = outside the session, or a session hour on a holiday-table day ({holiday}, {trading}, {night})")

# ── Q: third re-audit R1–R6 ───────────────────────────────────────────────────
print("== Q re-audit 3")
TMF1 = "TMF1,Blave_TMF,0,0,1,0,0,6,0"
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
with open(os.path.join(FOLDER, "Blave_TXF.txt"), "wb") as f:
    f.write("\ufeffTXF1,Blave_TXF,0,0,5,0,0,2,0".encode("utf-8"))
with open(cr.signal_path("TMF", FOLDER), "w") as f:
    f.write("TMF1,Blave_TMF,0,0,5,0,0,6,0")
try:
    hit = cr.check_tamper("capital")
    qe = None
except Exception as e:  # noqa: BLE001
    hit, qe = None, e
check(qe is None and hit == ["TXF", "TMF"] and guard.halted() and target_in_file() == 1
      and any(n.startswith("Blave_TXF.txt.quarantine-") for n in os.listdir(FOLDER)),
      f"Q1 a BOM file (non-ASCII) is a tamper, never an error that stops the check: set aside, HALT, and the next "
      f"product is still checked (TMF found too and put back: the one HALT comes after every put-back, R14) ({hit}, {qe})")
guard.clear_halt("test")
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
with open(cr.signal_path("TMF", FOLDER), "wb") as f:
    f.write(TMF1.encode() + "\u00a0".encode("utf-8"))
try:
    hit = cr.check_tamper("capital")
except Exception as e:  # noqa: BLE001
    hit = repr(e)
check(hit == ["TMF"] and guard.halted(), f"Q1b Blave's line plus one non-ASCII byte: a tamper, HALT ({hit})")
guard.clear_halt("test")
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
open(cr.signal_path("TMF", FOLDER), "w").write("TMF1,Blave_TMF,0,0,3,0,0,6,0")
real_t = cr._tampered
cr._tampered = lambda row, current, folder: (_ for _ in ()).throw(RuntimeError("x")) if current is None else real_t(row, current, folder)
try:
    hit = cr.check_tamper("capital")
    qe = None
except Exception as e:  # noqa: BLE001
    hit, qe = None, e
cr._tampered = real_t
check(qe is None and hit and hit[0] == "TXF" and "TMF" in hit and guard.halted(),
      f"Q1c any error checking one product: that product HALTs, the rest are still checked ({hit}, {qe})")
guard.clear_halt("test")
# R2: two writers of different products, interleaved — neither loses the other's record
clear_sig()
cr.write_target("capital", "TMF", 2, base=0, source="reconciler")
real_w, fired = cr._write, []


def interleave(path, content):
    if path.endswith("Blave_TXF.txt") and not fired:
        fired.append(1)
        cr.write_target("capital", "TMF", 3, base=2, source="reconciler")   # the other process, mid-write
    return real_w(path, content)


cr._write = interleave
cr.write_target("capital", "TXF", 1, base=0, source="close_symbol")
cr._write = real_w
st = json.load(open(cr.STATE_PATH))
hit = cr.check_tamper("capital")
check(fired and st["TMF"]["content"].split(",")[4] == "3" and hit == [] and not guard.halted() and target_in_file() == 3,
      f"Q2 one record file for three products: another product's write in between is kept — no false tamper, "
      f"no 3 put back to 2 ({st.get('TMF')}, {hit})")
guard.clear_halt("test")
holder = subprocess.Popen([sys.executable, "-c", f"""
import os, sys, time
sys.path.insert(0, {ROOT!r})
from lib import ctpro_route
fd = os.open({os.path.join(cr.LOCK_DIR, "ctpro_signal.lock")!r}, os.O_RDWR | os.O_CREAT, 0o600)
assert ctpro_route._try_lock(fd)
print("held", flush=True)
time.sleep(30)
"""], stdout=subprocess.PIPE, text=True)
holder.stdout.readline()
cr.LOCK_WAIT_S, real_wait = 0.3, cr.LOCK_WAIT_S
real_sleep, cr._sleep = cr._sleep, time.sleep
before = sig("TMF")
try:
    cr.write_target("capital", "TMF", 4, base=3, source="reconciler")
    q2b = None
except cr.WriteFailed as e:
    q2b = e
holder.kill()
holder.wait()
cr._sleep, cr.LOCK_WAIT_S = real_sleep, real_wait
check(q2b is not None and sig("TMF") == before,
      f"Q2b the record's own lock held by another process: nothing written without it, WriteFailed ({q2b!r})")
# R3: a file CTPro holds open is not a missing file
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
real_rb = cr._read_bytes


def held_read(path):
    if path.endswith("Blave_TMF.txt"):
        raise PermissionError(32, "being used by another process")
    return real_rb(path)


cr._read_bytes = held_read
try:
    cr.write_target("capital", "TMF", 2, base=1, source="reconciler")
    q3 = None
except Exception as e:  # noqa: BLE001
    q3 = e
q3b = cr.check_tamper("capital")
cr._read_bytes = real_rb
check(isinstance(q3, cr.WriteFailed) and not guard.halted() and q3b == [] and target_in_file() == 1,
      f"Q3 the file held open past the retries: WriteFailed (the lag row), no tamper, no HALT ({q3!r}, {q3b})")
# R4: a tamper that cannot be put back — the user's close writes 0 and the product is Blave's again
for found in (None, "TMF1,Blave_TMF,0,0,-1,0,0,6,0"):
    clear_sig()
    cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
    if found is None:
        os.remove(cr.signal_path("TMF", FOLDER))
    else:
        open(cr.signal_path("TMF", FOLDER), "w").write(found)
    cr.check_tamper("capital")
    info = guard.halt_info() or {}
    halted_msg = "關閉部位" in info.get("reason", "")
    try:
        cr.write_target("capital", "TMF", 2, base=1, source="reconciler")
        blocked = False
    except guard.Halted:
        blocked = True
    guard.clear_halt("test")
    guard.trip_halt("user request", "web")
    child = subprocess.run([sys.executable, "-c", f"""
import sys
sys.path.insert(0, {ROOT!r})
from lib import ctpro_route as cr, guard
cr.ROUTE_PATH, cr.STATE_PATH, cr.LOCK_DIR, cr.B_READY = {cr.ROUTE_PATH!r}, {cr.STATE_PATH!r}, {cr.LOCK_DIR!r}, True
import lib.portfolio as pf
pf.load_portfolio_config = lambda: {{"amounts": {{"s1": 2}}, "exchanges": {{"s1": "capital"}}}}
pf._strategy_key = lambda n: "TMF"
guard.grant_halt_closes("flatten")
try:
    cr.write_target("capital", "TMF", 0, base=1, source="flatten")
    print("written")
except Exception as e:
    print(type(e).__name__)
"""], capture_output=True, text=True, cwd=TMP)
    guard.clear_halt("test")
    after = cr.check_tamper("capital")
    check(halted_msg and blocked and child.stdout.strip() == "written" and target_in_file() == 0 and after == []
          and not guard.halted(),
          f"Q4 file {'removed' if found is None else 'on the other side'}: the HALT names the way out; a strategy "
          f"write stays blocked; 關閉部位 writes 0 under HALT and the product is Blave's again "
          f"({child.stdout.strip()} {child.stderr.strip()[-200:]}, {after})")
# R5: the same folder spelled another way
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
route("capital", folder=FOLDER + os.sep)
hit = cr.check_tamper("capital")
check(hit == [] and not guard.halted() and target_in_file() == 1,
      f"Q5 the route's folder with a trailing separator is the same folder: nothing quarantined ({hit})")
real_nc = cr._normcase
cr._normcase = str.lower
route("capital", folder=FOLDER.upper() if os.path.exists(FOLDER.upper()) else FOLDER)
st = json.load(open(cr.STATE_PATH))
st["TMF"]["folder"] = st["TMF"]["folder"].upper()
json.dump(st, open(cr.STATE_PATH, "w"))
hit = cr.check_tamper("capital")
cr._normcase = real_nc
check(hit == [] and not guard.halted(), f"Q5b case does not make another folder where the file system ignores it ({hit})")
route("capital")
guard.clear_halt("test")
# R6: a pending that never landed is dropped once the round confirms the file
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
st = json.load(open(cr.STATE_PATH))
st["TMF"]["pending"] = "TMF1,Blave_TMF,0,0,6,0,0,6,0"
json.dump(st, open(cr.STATE_PATH, "w"))
cr.check_tamper("capital")
cleared = "pending" not in json.load(open(cr.STATE_PATH))["TMF"]
open(cr.signal_path("TMF", FOLDER), "w").write("TMF1,Blave_TMF,0,0,6,0,0,6,0")
hit = cr.check_tamper("capital")
check(cleared and hit == ["TMF"] and guard.halted(),
      f"Q6 a dead writer's pending 6 is dropped after the round sees the file at 1; 6 written later is a tamper ({hit})")
guard.clear_halt("test")

# ── Q7–Q9: fourth re-audit R8 — a signal file that cannot be read ─────────────
print("== Q re-audit 4")
import shutil  # noqa: E402
clear_sig()
cr.write_target("capital", "TMF", 2, base=0, source="reconciler")
os.remove(cr.signal_path("TMF", FOLDER))
os.makedirs(cr.signal_path("TMF", FOLDER))
hit = cr.check_tamper("capital")
q7r = (guard.halt_info() or {}).get("reason", "")
check(hit == ["TMF"] and guard.halted(), f"Q7 the signal file replaced by a folder of the same name: a tamper, HALT ({hit})")
check("資料夾" in q7r and "刪" in q7r and "關閉部位" in q7r,
      f"Q13 its reason says what to do first: delete the folder in its place, then 關閉部位 ({q7r})")
guard.clear_halt("test")
shutil.rmtree(cr.signal_path("TMF", FOLDER))
clear_sig()
os.makedirs(cr.signal_path("TXF", FOLDER))
hit = cr.check_tamper("capital")
check(hit == ["TXF"] and guard.halted(), f"Q7b a folder named Blave_TXF.txt Blave never wrote: a tamper, HALT ({hit})")
guard.clear_halt("test")
for n in os.listdir(FOLDER):
    p_ = os.path.join(FOLDER, n)
    shutil.rmtree(p_) if os.path.isdir(p_) else os.remove(p_)
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
real_rb = cr._read_bytes


def busy(path):
    if path.endswith("Blave_TMF.txt"):
        raise PermissionError(32, "being used by another process")
    return real_rb(path)


cr._read_bytes = busy
rounds = []
for _ in range(3):
    cr.check_tamper("capital")
    rounds.append(guard.halted())
cr._read_bytes = real_rb
check(rounds == [False, False, True], f"Q8 held open: skipped twice, the third round in a row HALTs ({rounds})")
guard.clear_halt("test")
cr.check_tamper("capital")
st = json.load(open(cr.STATE_PATH))["TMF"]
check(not guard.halted() and "unreadable_since" not in st and not os.path.exists(os.path.join(cr.LOCK_DIR, "ctpro_busy_TMF.json")),
      f"Q8b read again: the count starts over ({st})")
cr._read_bytes = busy
cr.check_tamper("capital")
bz = json.load(open(os.path.join(cr.LOCK_DIR, "ctpro_busy_TMF.json")))
bz["since"] = time.time() - 61
json.dump(bz, open(os.path.join(cr.LOCK_DIR, "ctpro_busy_TMF.json"), "w"))
cr.check_tamper("capital")
cr._read_bytes = real_rb
check(guard.halted(), "Q8c held open for over 60 s: HALT even before the third round")
guard.clear_halt("test")
# R10: a count that cannot be saved is a count past the limit
cr.check_tamper("capital")
cr._read_bytes = busy
real_sb = cr._save_busy
cr._save_busy = lambda root, doc: (_ for _ in ()).throw(OSError(13, "denied"))
cr.check_tamper("capital")
cr._save_busy = real_sb
cr._read_bytes = real_rb
check(guard.halted(), "Q11 the busy count cannot be saved: HALT at once, never an endless skip")
guard.clear_halt("test")
# P3: an old count expires
cr.check_tamper("capital")
json.dump({"since": time.time() - 86400, "last": time.time() - 86400, "rounds": 2}, open(os.path.join(cr.LOCK_DIR, "ctpro_busy_TMF.json"), "w"))
cr._read_bytes = busy
cr.check_tamper("capital")
cr._read_bytes = real_rb
check(not guard.halted() and json.load(open(os.path.join(cr.LOCK_DIR, "ctpro_busy_TMF.json")))["rounds"] == 1,
      "Q12 a count left from yesterday (last seen over 10 min ago) starts over: no HALT on the first busy round")
guard.clear_halt("test")
cr.check_tamper("capital")
# R9: another process holding the product's lock
check('LOCK_DIR = os.path.join(os.path.dirname(_WS), "credentials")' in open(os.path.join(ROOT, "lib", "ctpro_route.py"),
      encoding="utf-8").read(), "Q10a the locks live in <base>/credentials (the agent guard's ctpro_* rules)")
holder = subprocess.Popen([sys.executable, "-c", f"""
import os, sys, time
sys.path.insert(0, {ROOT!r})
from lib import ctpro_route
fd = os.open({os.path.join(cr.LOCK_DIR, "ctpro_TMF.lock")!r}, os.O_RDWR | os.O_CREAT, 0o600)
assert ctpro_route._try_lock(fd)
print("held", flush=True)
time.sleep(60)
"""], stdout=subprocess.PIPE, text=True)
holder.stdout.readline()
cr.LOCK_WAIT_S, real_wait = 0.1, cr.LOCK_WAIT_S
real_sleep, cr._sleep = cr._sleep, time.sleep
lockrounds = []
for _ in range(3):
    cr.check_tamper("capital")
    lockrounds.append(guard.halted())
holder.kill()
holder.wait()
cr._sleep, cr.LOCK_WAIT_S = real_sleep, real_wait
check(lockrounds == [False, False, True],
      f"Q10 another process keeps the product's lock: skipped twice, the third round in a row HALTs ({lockrounds})")
guard.clear_halt("test")
cr.check_tamper("capital")
cr.check_tamper("capital")
# 關閉部位 with a file it cannot read: the product is still tried, never skipped quietly
sys.path.insert(0, os.path.join(ROOT, "manager"))
here = os.getcwd()
import flatten as fl  # noqa: E402  (chdir's to the repo: back to the temp dir before anything writes)
os.chdir(here)
cr._read_bytes = busy
errs_q = []
closed, unclosed = set(), set()
fl_errs = fl._record_order_error
fl._record_order_error = lambda sym, ex, msg, extra=None, repeat=False: errs_q.append((sym, msg, extra or {}))
n = fl._ctpro_flatten("capital", {}, types.SimpleNamespace(get_positions=lambda env, book_months=None: []), {},
                      closed, unclosed)
fl._record_order_error = fl_errs
cr._read_bytes = real_rb
check(unclosed == {"TMF"} and not closed and errs_q and errs_q[-1][0] == "TMF",
      f"Q9 關閉部位, the file held open, the book empty: TMF is still tried (0), and left open with a row — "
      f"never skipped ({closed}, {unclosed}, {errs_q[-1:]})")

# ── Q14–Q17: sixth re-audit R11 — the check outside the reconcile round ─────────
print("== Q re-audit 6")
clear_sig()
route("capital")
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
mine_q = sig("TMF")[0]
os.makedirs(os.path.dirname(str(rc.UPDATE_HOLD_PATH)), exist_ok=True)
hold = str(rc.UPDATE_HOLD_PATH) + ".x"
open(hold, "w").write(str(os.getpid()))
held_round = rc._update_hold()
open(cr.signal_path("TMF", FOLDER), "w").write("TMF1,Blave_TMF,0,0,5,0,0,6,0")
real_hw = rc._hand_wired_routed
rc._hand_wired_routed = lambda: "capital"
try:
    rc._ctpro_tamper_poll()
    pe = None
except Exception as e:  # noqa: BLE001
    pe = e
rc._hand_wired_routed = real_hw
os.remove(hold)
q18r = (guard.halt_info() or {}).get("reason", "")
check(held_round and pe is None and guard.halted(),
      f"Q14 a hold file keeps every round from running: the poll still sees TMF at 5 and HALTs ({held_round}, {pe!r})")
check(target_in_file() == 1 and "已改回" in q18r,
      f"Q18 the poll puts 1 back (safe toward 0, not yet halted) and says so — CTPro does not keep the 5 ({q18r})")
guard.clear_halt("test")
# the restart stop: the poll writes nothing and moves nothing, and says the file is still there
os.makedirs(os.path.dirname(guard.RESTART_STOP_PATH), exist_ok=True)
open(guard.RESTART_STOP_PATH, "w").write("{}")
open(cr.signal_path("TMF", FOLDER), "w").write("TMF1,Blave_TMF,0,0,5,0,0,6,0")
hit = cr.check_tamper("capital", act=False)
check(hit == ["TMF"] and guard.halted() and target_in_file() == 5,
      f"Q14c machine restarted (stopped): the poll HALTs and writes nothing back ({hit})")
guard.clear_halt("test")
open(cr.signal_path("TMF", FOLDER), "w").write(mine_q)
with open(os.path.join(FOLDER, "Blave_FOO.txt"), "w") as f:
    f.write("x")
hit = cr.check_tamper("capital", act=False)
q14d = (guard.halt_info() or {}).get("reason", "")
os.remove(guard.RESTART_STOP_PATH)
check(hit == ["Blave_FOO.txt"] and guard.halted() and os.path.exists(os.path.join(FOLDER, "Blave_FOO.txt"))
      and "還在原處" in q14d,
      f"Q14d stopped: a file Blave never wrote stays where it is and the reason says so ({hit}, {q14d})")
os.remove(os.path.join(FOLDER, "Blave_FOO.txt"))
guard.clear_halt("test")
main = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read().split("if __name__ == '__main__':")[1]
loop = main[main.index("while True:"):]
check("_ctpro_tamper_poll()" in loop and loop.index("_ctpro_tamper_poll()") < loop.index("if _update_hold():")
      < loop.index("if RESTART_STOP_PATH.exists():"),
      "Q14b the main loop runs the CTPro check every poll, before the hold and restart-stop gates")
open(cr.signal_path("TMF", FOLDER), "w").write(mine_q)
with open(os.path.join(FOLDER, "Blave_FOO.txt"), "w") as f:
    f.write("x")
hit = cr.check_tamper("capital", act=False)
check(hit == ["Blave_FOO.txt"] and guard.halted() and not os.path.exists(os.path.join(FOLDER, "Blave_FOO.txt"))
      and any(n.startswith("Blave_FOO.txt.quarantine-") for n in os.listdir(FOLDER)),
      f"Q15 the poll (not stopped): a file Blave never wrote is set aside and HALTs ({hit})")
for n_ in os.listdir(FOLDER):
    if n_.startswith("Blave_FOO.txt"):
        os.remove(os.path.join(FOLDER, n_))
guard.clear_halt("test")
cr.check_tamper("capital")
cr._read_bytes = busy
polls = []
for _ in range(5):
    cr.check_tamper("capital", act=False)
    polls.append(guard.halted())
bz = json.load(open(os.path.join(cr.LOCK_DIR, "ctpro_busy_TMF.json")))
bz["since"] = time.time() - 61
json.dump(bz, open(os.path.join(cr.LOCK_DIR, "ctpro_busy_TMF.json"), "w"))
cr.check_tamper("capital", act=False)
late = guard.halted()
cr._read_bytes = real_rb
check(polls == [False] * 5 and late, f"Q16 5-second polls count time only: five quick busy polls do not HALT, "
                                     f"60 s does ({polls}, {late})")
guard.clear_halt("test")
cr.check_tamper("capital")
# P3: clearing the count when the file is held, a count that cannot be saved leaves no temp file
cr._read_bytes = busy
cr.check_tamper("capital")
cr._read_bytes = real_rb
real_rm = os.remove
os.remove = lambda p_, *a, **k: (_ for _ in ()).throw(PermissionError(32, "held")) if "ctpro_busy_" in str(p_) else real_rm(p_, *a, **k)
try:
    cr.check_tamper("capital")
finally:
    os.remove = real_rm
check(not guard.halted(), "Q17 the busy count cannot be removed (held for a moment): no HALT, it expires on its own")
guard.clear_halt("test")
real_rep = cr._replace
cr._replace = lambda tmp, dst: (_ for _ in ()).throw(PermissionError(5, "denied")) if "ctpro_busy_" in dst else real_rep(tmp, dst)
cr._read_bytes = busy
cr.check_tamper("capital")
cr._read_bytes, cr._replace = real_rb, real_rep
check(guard.halted() and not [n for n in os.listdir(cr.LOCK_DIR) if n.startswith("ctpro_busy_") and n.endswith(".tmp")],
      "Q17b a busy count that cannot be saved HALTs and leaves no temp file behind")
guard.clear_halt("test")
for n in os.listdir(cr.LOCK_DIR):
    if n.startswith("ctpro_busy_"):
        os.remove(os.path.join(cr.LOCK_DIR, n))

# ── Q18–Q21: eighth re-audit R14, P3-f, P3-h ─────────────────────────────────────
print("== Q re-audit 8")
clear_sig()
route("capital")
cr.write_target("capital", "MXF", 2, base=0, source="reconciler")
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
mine_m, mine_t = sig("MXF")[0], sig("TMF")[0]


def bumped(content, lots):
    f = content.split(",")
    f[4] = str(lots)
    return ",".join(f)


open(cr.signal_path("MXF", FOLDER), "w").write(bumped(mine_m, 4))
open(cr.signal_path("TMF", FOLDER), "w").write(bumped(mine_t, 5))
hit = cr.check_tamper("capital", act=False)
q19 = (guard.halt_info() or {}).get("reason", "")
check(hit == ["MXF", "TMF"] and target_in_file("MXF") == 2 and target_in_file("TMF") == 1 and guard.halted()
      and "已改回" in q19 and "Blave_MXF" in q19 and "Blave_TMF" in q19,
      f"Q19 MXF 2→4 and TMF 1→5 in one check: both put back, one HALT naming both ({hit}, {q19})")
q19i = guard.halt_info() or {}
check(q19i.get("ctpro_tamper_kind") == "restored" and q19i.get("ctpro_files") == ["Blave_MXF", "Blave_TMF"]
      and "ctpro_state" not in q19i and "交易開關" not in q19 and "「交易進行中」" in q19,
      f"Q19i the HALT carries kind and files for the desktop (review-e3 必改 1); the words say 交易進行中 ({q19i})")
guard.clear_halt("test")
open(cr.signal_path("MXF", FOLDER), "w").write(bumped(mine_m, 4))
open(cr.signal_path("TMF", FOLDER), "w").write(bumped(mine_t, -3))
hit = cr.check_tamper("capital", act=False)
q19b = (guard.halt_info() or {}).get("reason", "")
check(target_in_file("MXF") == 2 and target_in_file("TMF") == -3 and "已改回" not in q19b
      and "Blave_TMF" in q19b and "Blave_MXF" not in q19b and cr.STUCK_WORDS in q19b,
      f"Q19b one put back, one not (the other side): the reason is the not-put-back one, naming TMF ({q19b})")
q19bi = guard.halt_info() or {}
check(q19bi.get("ctpro_tamper_kind") == "stuck" and q19bi.get("ctpro_files") == ["Blave_TMF"],
      f"Q19bi the not-put-back kind and only its file in the HALT ({q19bi})")
guard.clear_halt("test")
open(cr.signal_path("TMF", FOLDER), "w").write(mine_t)
# P3-f: a stray file left during the restart stop, moved after 啟動下單 — the reason follows
os.makedirs(os.path.dirname(guard.RESTART_STOP_PATH), exist_ok=True)
open(guard.RESTART_STOP_PATH, "w").write("{}")
with open(os.path.join(FOLDER, "Blave_FOO.txt"), "w") as f:
    f.write("x")
cr.check_tamper("capital", act=False)
before_i = guard.halt_info() or {}
before = before_i.get("reason", "")
os.remove(guard.RESTART_STOP_PATH)
cr.check_tamper("capital", act=False)
after = guard.halt_info() or {}
check("還在原處" in before and guard.halted() and not os.path.exists(os.path.join(FOLDER, "Blave_FOO.txt"))
      and "已移到旁邊" in after.get("reason", "") and "還在原處" not in after.get("reason", "")
      and "ctpro_left" not in after and after.get("source") == "reconciler"
      and before_i.get("ctpro_tamper_kind") == "quarantine" and before_i.get("ctpro_state") == "left"
      and before_i.get("ctpro_files") == ["Blave_FOO.txt"]
      and after.get("ctpro_tamper_kind") == "quarantine" and after.get("ctpro_state") == "moved" and after.get("ctpro_files") == ["Blave_FOO.txt"],
      f"Q20 啟動下單 after the restart stop: the stray file is moved and the reason no longer says it is still there "
      f"({after.get('reason')})")
guard.clear_halt("test")
guard.trip_halt("user pause", "user")
with open(os.path.join(FOLDER, "Blave_FOO.txt"), "w") as f:
    f.write("x")
cr.check_tamper("capital", act=False)
check((guard.halt_info() or {}).get("reason") == "user pause",
      "Q20b a HALT someone else set keeps its reason when a stray file is moved")
guard.clear_halt("test")
guard.trip_halt("new halt", "user")
q20c = guard.reword_halt("reworded", only_if=lambda info: bool(info.get("ctpro_left")), ctpro_left=None)
check(q20c is False and (guard.halt_info() or {}).get("reason") == "new halt",
      "Q20c reword_halt checks its condition on the HALT it reads: one set in between is left as it is")
guard.clear_halt("test")
for n_ in os.listdir(FOLDER):
    if n_.startswith("Blave_FOO.txt"):
        os.remove(os.path.join(FOLDER, n_))
# P3-h / P3-d: the poll's venue is the route file's; no route file, portfolio_config is not read
real_hw = rc._hand_wired_routed
hw_calls = []
rc._hand_wired_routed = lambda: hw_calls.append(1) or "sinopac"
open(cr.signal_path("TMF", FOLDER), "w").write(bumped(mine_t, 5))
rc._ctpro_tamper_poll()
q21 = guard.halted() and target_in_file("TMF") == 1
guard.clear_halt("test")
unroute()
rc._ctpro_tamper_poll()
rc._hand_wired_routed = real_hw
route("capital")
check(q21 and not hw_calls and not guard.halted(),
      f"Q21 the poll checks the route file's venue (portfolio_config pointing elsewhere does not stop it) and "
      f"does not look the venue up at all without a route file ({q21}, {len(hw_calls)})")
guard.clear_halt("test")

# ── C: the user's closes (flatten, close_symbol, unbind) and 統一's test order ──
print("== C closes")
cr.GRACE_S = 0.3
pf.load_portfolio_config = lambda: {"amounts": {"s1": 2}, "exchanges": {"s1": "capital"}}
json.dump(pf.load_portfolio_config(), open("manager/portfolio_config.json", "w"))
sys.path.insert(0, os.path.join(ROOT, "manager"))
here = os.getcwd()
import flatten as fl  # noqa: E402  (chdir's to the repo: back to the temp dir before anything writes)
os.chdir(here)
import close_symbol as cs  # noqa: E402
os.chdir(here)
sends = []
for m in (oc, op, osj):
    m.close_position_partial = lambda *a, **k: sends.append(a) or {"status": "filled", "executed_qty": a[3]}
    m.place_futures_market_order = lambda *a, **k: sends.append(a) or {"status": "filled", "fill_qty": a[3]}
rows_seq = []


def later_read():
    """The worker's snapshot as a read that began well after any write here (check_ctpro_fresh has the ones that did not)."""
    return {"query_started_at": time.time() + 60}


class Acct:
    _read_snapshot = staticmethod(later_read)

    @staticmethod
    def get_positions(env, book_months=None, merge_months=False):
        return rows_seq.pop(0) if len(rows_seq) > 1 else rows_seq[0]


errs = []
fl._record_order_error = lambda sym, ex, msg, extra=None, repeat=False: errs.append((sym, ex, msg, extra or {}))
for venue, held_row in (("capital", [{"symbol": "TM2612", "side": "long", "size": 2},
                                     {"symbol": "TM2701", "side": "short", "size": 1}]),
                        ("president", {"TMF": {"side": "long", "size": 1.0}}),
                        ("sinopac", {"TMF": {"side": "long", "size": 1.0}})):
    route(venue)
    clear_sig()
    cr.write_target(venue, "TMF", 1, base=0, source="reconciler")
    del sends[:], errs[:]
    rows_seq[:] = [held_row, held_row, []]
    closed, unclosed = set(), set()
    led = {"TMF": {"side": "long", "size": 1.0, "qty": 1.0}}
    n = fl._ctpro_flatten(venue, {}, Acct, led, closed, unclosed)
    check(n == 0 and closed == {"TMF"} and not unclosed and target_in_file() == 0 and not sends,
          f"C1 {venue} 全部平倉: 0 written, closed once the account reads 0 (all months summed), no lib "
          f"send ({n}, {closed}, {unclosed}, {sends})")
    del errs[:]
    cr.write_target(venue, "TMF", 1, base=0, source="reconciler")
    rows_seq[:] = [held_row]
    closed, unclosed = set(), set()
    n = fl._ctpro_flatten(venue, {}, Acct, led, closed, unclosed)
    row = errs[-1] if errs else ("", "", "", {})
    check(n == 1 and unclosed == {"TMF"} and not closed and target_in_file() == 0 and not sends
          and row[3].get("reason") == "ctpro_lag" and row[3].get("exits") == ["recheck", "direct"]
          and "CTPro" in row[2],
          f"C2 {venue}: still held after the grace — left open (the book keeps it), one row with both ways out "
          f"({n}, {unclosed}, {row})")
# C2b the account cannot be read after the 0 is written: held_known false on the row and in last_flatten's unclosed entry
route("capital")
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
_gp = Acct.get_positions
Acct.get_positions = staticmethod(lambda env, book_months=None, merge_months=False: (_ for _ in ()).throw(ConnectionError("down")))
_g0, cr.GRACE_S = cr.GRACE_S, 0
del errs[:]
fl._RUN.pop("unread", None)
closed, unclosed = set(), set()
fl._ctpro_flatten("capital", {}, Acct, {"TMF": {"side": "long", "size": 1.0}}, closed, unclosed)
Acct.get_positions, cr.GRACE_S = _gp, _g0
check(unclosed == {"TMF"} and errs and errs[-1][3].get("held_known") is False and ("capital", "TMF") in fl._RUN.get("unread", set()),
      f"C2b the account unreadable after the 0: the row says held_known false, the run remembers it ({errs[-1:]})")
fl._RUN.pop("unread", None)
_m, _e = cr.close_row("TMF", 2, "x")
check("held_known" not in _e, "C2c a read that worked: no held_known on the row")
clear_sig()
route("capital")
rows_seq[:] = [[]]
closed, unclosed = set(), set()
cr.write_target("capital", "MXF", 2, base=0, source="reconciler")
fl._ctpro_flatten("capital", {}, Acct, {}, closed, unclosed)
check(closed == {"MXF"} and target_in_file("MXF") == 0,
      "C3 a product CTPro was told to hold but the book does not show yet is set to 0 too")
src = open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8").read()
body = src[src.index("def _flatten():"):]
check(body.index("if _ctpro_on(vid):") < body.index("order.close_position_partial(")
      and body.index("if _ctpro_on(vid):") < body.index("acct.get_positions(env, book_months=")
      and "errors += _ctpro_flatten(vid, env, acct, ledger, closed_symbols, unclosed)\n            continue" in body,
      "C4 flatten: a routed venue goes to the CTPro close before the month-filtered read, and skips every order-lib close")
route(raw="{not json")
del errs[:]
closed, unclosed = set(), set()
try:
    n = fl._ctpro_flatten("capital", {}, Acct, {"TMF": {"side": "long", "size": 1.0}}, closed, unclosed)
    crashed = None
except Exception as e:  # noqa: BLE001
    n, crashed = None, e
check(crashed is None and n == 1 and unclosed == {"TMF"} and errs and errs[-1][3].get("reason") == "ctpro_route_unreadable"
      and errs[-1][3].get("exits") == ["direct"],
      f"C4b a broken route file: close-all does not crash; the product stays open with one row and the way out ({crashed}, {errs[-1:]})")
# C4d write_target refuses this process as not the broker's owner (code-auditor int025 P2-2): one row says so, left open
route("capital")
_wt0 = cr.write_target
def _not_owner(venue, root, *a, **k):
    raise cr.RoutedToCTPro(venue, root)
cr.write_target = _not_owner
del errs[:]
closed, unclosed = set(), set()
n = fl._ctpro_flatten("capital", {}, Acct, {"TMF": {"side": "long", "size": 1.0}}, closed, unclosed)
cr.write_target = _wt0
check(n == 1 and unclosed == {"TMF"} and not closed and errs and "不是 CTPro 送單的帳戶" in errs[-1][2]
      and errs[-1][3].get("reason") == "ctpro_write",
      f"C4d close-all from an account that is not CTPro's: nothing written, one row saying so, the box reads it as not written ({errs[-1:]})")
route("capital")
clear_sig()
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
cr.market_shut = lambda: True
rows_seq[:] = [[{"symbol": "TM2612", "side": "long", "size": 1}]]
del errs[:]
closed, unclosed = set(), set()
t0 = time.monotonic()
fl._ctpro_flatten("capital", {}, Acct, {"TMF": {"side": "long", "size": 1.0}}, closed, unclosed)
cr.market_shut = lambda: False
check(unclosed == {"TMF"} and errs and errs[-1][3].get("reason") == "ctpro_queued" and "收盤" in errs[-1][2]
      and "沒跟上" not in errs[-1][2] and cr.CHECK_WORDS not in errs[-1][2] and time.monotonic() - t0 < 0.25,
      f"C4c after the close: no grace wait, no 'CTPro not following' — it waits for the open, both ways out ({errs[-1:]})")
# unbind (command_listener._launch_flatten → close_then_unbind): it unbinds only on a last_flatten with
# nothing left open, and a CTPro product not yet at 0 is left open (C2)
cl_src = open(os.path.join(ROOT, "runtime", "command_listener.py"), encoding="utf-8").read()
check('if last.get("unclosed"):' in cl_src and 'return _unbind_hold(marker, "unclosed")' in cl_src,
      "C5 解除連接 waits for flat: a product CTPro has not closed holds the unbind (unclosed)")

# close_symbol
route("capital")
clear_sig()
cr.write_target("capital", "TMF", 2, base=0, source="reconciler")
BOOK["capital"] = {"TMF": {"side": "long", "size": 2.0, "qty": 2.0}}
cs.ledger_positions = pf.ledger_positions
cs.find_conflicts = lambda *a, **k: ([], [])
cs.read_schedules = cs.read_processes = lambda: ""
cs.load_members = lambda: {}
zeroed = []
pf.zero_ledger_symbols = lambda syms, venue=None: zeroed.append((set(syms), venue))
pf._record_order_error = lambda sym, ex, msg, extra=None, repeat=False: errs.append((sym, ex, msg, extra or {}))
import lib.account_capital as ac  # noqa: E402
ac.get_positions, ac._read_snapshot = Acct.get_positions, later_read
rows_seq[:] = [[{"symbol": "TM2612", "side": "long", "size": 2}], [{"symbol": "TM2612", "side": "long", "size": 2}], []]
del sends[:]
code = cs.close_symbol("capital", "TMF", "long")
check(code == cs.OK and target_in_file() == 0 and zeroed == [({"TMF"}, "capital")] and not sends,
      f"C6 close_symbol on a routed 群益: TMF gets 0, the book is zeroed once the account reads 0, no lib send "
      f"({code}, {zeroed}, {sends})")
cr.write_target("capital", "TMF", 2, base=0, source="reconciler")
rows_seq[:] = [[{"symbol": "TM2612", "side": "long", "size": 2}]]
del zeroed[:], errs[:]
code = cs.close_symbol("capital", "TMF", "long")
check(code == cs.FAILED and target_in_file() == 0 and not zeroed and errs
      and errs[-1][3].get("exits") == ["recheck", "direct"],
      f"C7 still held after the grace: FAILED, the book kept, the row with both ways out ({code}, {errs[-1:]})")
BOOK["capital"] = {}
cr.write_target("capital", "TMF", 2, base=0, source="reconciler")
rows_seq[:] = [[], []]
del zeroed[:]
code = cs.close_symbol("capital", "TMF", "long")
check(code == cs.OK and target_in_file() == 0,
      f"C7b book 0, account 0, file 2 (CTPro not filled yet): not 'no position' — 0 is written ({code})")
BOOK["capital"] = {"TMF": {"side": "long", "size": 2.0, "qty": 2.0}}
cs.find_conflicts = lambda *a, **k: (["s1"], ["s1"])
cr.write_target("capital", "TMF", 2, base=0, source="reconciler")
try:
    cs.close_symbol("capital", "TMF", "long")
    refused = False
except cs.Refused:
    refused = True
check(refused and target_in_file() == 2, "C8 a live strategy on the product: refused, the file untouched")
# C8b–g the desktop's paused 〔關閉部位〕 (review-e3 必改 1): measured first — the plain close is refused under HALT
# by the portfolio's own member (find_conflicts treats a member routed here as live); the paused close skips only that
cs.find_conflicts = lambda sd, sch, ps, members, *a, **k: ((["member"] if members else []) + (["proc"] if ps else []), [])
cs.load_members = lambda: {"member": "capital"}
cs.read_schedules = cs.read_processes = lambda: ""
def _try(**kw):
    try:
        return cs.close_symbol("capital", "TMF", "long", **kw)
    except cs.Refused as e:
        return "REFUSED:" + str(e)[:60]
route("capital")
clear_sig()
cr.write_target("capital", "TMF", 2, base=0, source="reconciler")
guard.trip_halt("user pause", "user")
got = _try()
check(str(got).startswith("REFUSED:live strategies") and target_in_file() == 2,
      f"C8b measured: under HALT the plain close is refused by the portfolio member — 〔關閉部位〕 cannot use it as is ({got})")
guard.clear_halt("test")
got = _try(ctpro_paused=True)
check(str(got).startswith("REFUSED:the paused close") and target_in_file() == 2,
      f"C8c the paused close without HALT: refused, the file untouched ({got})")
guard.trip_halt("user pause", "user")
rows_seq[:] = [[{"symbol": "TM2612", "side": "long", "size": 2}], []]
got = _try(ctpro_paused=True)
check(got == cs.OK and target_in_file() == 0, f"C8d paused close under HALT: the member does not refuse it, 0 written, closed ({got})")
open(cr.signal_path("TMF", FOLDER), "w").write(cr.line("TMF", 5, 10))   # changed outside Blave (stuck: not put back)
rows_seq[:] = [[{"symbol": "TM2612", "side": "long", "size": 2}], []]
got = _try(ctpro_paused=True)
check(got == cs.OK and target_in_file() == 0 and guard.halted(),
      f"C8e a tampered file under HALT: the user's 0 passes (write_target lets a close's 0 through), still paused ({got})")
# C8h the HALT lifted while the paused close waits for CTPro (audit S23): the wait ends at once, RESUMED, not judged
open(cr.signal_path("TMF", FOLDER), "w").write(cr.line("TMF", 2, 10))
_g0, cr.GRACE_S = cr.GRACE_S, 600
_reads = []
_gp0 = ac.get_positions
def _lift_then_hold(env, book_months=None, merge_months=False):
    _reads.append(1)
    if len(_reads) == 2:
        guard.clear_halt("test")   # 啟動下單 from the tray, mid-wait
    return [{"symbol": "TM2612", "side": "long", "size": 2}]
ac.get_positions = _lift_then_hold
t0 = time.monotonic()
got = _try(ctpro_paused=True)
ac.get_positions, cr.GRACE_S = _gp0, _g0
check(got == cs.RESUMED and time.monotonic() - t0 < 20 and len(_reads) <= 3,
      f"C8h HALT lifted mid-wait: RESUMED at once (not after the grace), no 'not flat' verdict ({got}, {len(_reads)} reads)")
guard.trip_halt("user pause", "user")
_stops = iter([False, True])
left = cr.wait_flat(lambda: ([{"symbol": "TM2612", "side": "long", "size": 1}], time.time() + 60), ["TMF"], grace_s=600, poll_s=0, stop=lambda: next(_stops))
check(left == {"TMF": 1}, f"C8i wait_flat(stop=…): stop() true ends the wait at once with what it last read ({left})")
# C8j the paused close waits PAUSED_WAIT_S for CTPro (the user turns 交易進行中 back on after pressing; designer R12),
# the plain close keeps the 60 s grace; shut market + paused → QUEUED (the app says it waits for the open)
_wf0, _seen_wf = cr.wait_flat, []
cr.wait_flat = lambda read, roots, **kw: (_seen_wf.append(kw.get("grace_s")), {"TMF": 2})[1]
open(cr.signal_path("TMF", FOLDER), "w").write(cr.line("TMF", 2, 10))
got_p = _try(ctpro_paused=True)
cr.market_shut = lambda: True
open(cr.signal_path("TMF", FOLDER), "w").write(cr.line("TMF", 2, 10))
got_q = _try(ctpro_paused=True)
cr.market_shut = lambda: False
cs.find_conflicts = lambda *a, **k: ([], [])
open(cr.signal_path("TMF", FOLDER), "w").write(cr.line("TMF", 2, 10))
got_n = _try()
cr.wait_flat = _wf0
cs.find_conflicts = lambda sd, sch, ps, members, *a, **k: ((["member"] if members else []) + (["proc"] if ps else []), [])
check(_seen_wf == [cs.PAUSED_WAIT_S, cs.PAUSED_WAIT_S, None] and cs.PAUSED_WAIT_S < 300 and got_p == cs.FAILED and got_q == cs.QUEUED and got_n == cs.FAILED,
      f"C8j paused close waits {cs.PAUSED_WAIT_S}s (< the runtime's 300 s), the plain close the grace; shut market + paused → QUEUED "
      f"({_seen_wf}, {got_p}, {got_q}, {got_n})")
# C8k the paused close's 0 not written (file held): NOT_WRITTEN (7), not FAILED — the app keeps 〔關閉部位〕 (audit R17)
_wt0 = cr.write_target
def _held(*a, **k):
    raise cr.WriteFailed("held", time.time(), True)
cr.write_target = _held
open(cr.signal_path("TMF", FOLDER), "w").write(cr.line("TMF", 2, 10))
rows_seq[:] = [[{"symbol": "TM2612", "side": "long", "size": 2}]]
got_w = _try(ctpro_paused=True)
cs.find_conflicts = lambda *a, **k: ([], [])
got_w2 = _try()
cs.find_conflicts = lambda sd, sch, ps, members, *a, **k: ((["member"] if members else []) + (["proc"] if ps else []), [])
cr.write_target = _wt0
check(got_w == cs.NOT_WRITTEN and got_w2 == cs.FAILED, f"C8k 0 not written: paused close → NOT_WRITTEN, the plain close FAILED as before ({got_w}, {got_w2})")
# C8l–m two 群益 accounts, the owner capital__a3 (code-auditor int025 P2-1 / P2-2): the paused close run as the owner
# (runtime ctpro_local._run_close sets BLAVE_ACCOUNT) passes on the owner's own HALT and books on the owner's key; run
# from the other account it writes nothing and says why in one row
guard.clear_halt("test")
json.dump({"v": 1, "accounts": {"capital__a2": {"venue": "capital", "name": "b"}, "capital__a3": {"venue": "capital", "name": "a"}},
           "next_seq": 4}, open("manager/accounts.json", "w"))
os.environ["BLAVE_ACCOUNT"] = "capital__a3"
os.makedirs("state/accounts/capital__a3", exist_ok=True)
open("state/accounts/capital__a3/HALT", "w").write("{}")
open(cr.signal_path("TMF", FOLDER), "w").write(cr.line("TMF", 2, 10))
rows_seq[:] = [[{"symbol": "TM2612", "side": "long", "size": 2}], []]
got_o = _try(ctpro_paused=True)
check(got_o == cs.OK and target_in_file() == 0 and not os.path.exists(guard.HALT_PATH) and pf._resolve_venue("capital") == "capital__a3",
      f"C8l the owner's paused close with only its own HALT: not refused, 0 written, its own book key ({got_o})")
os.environ["BLAVE_ACCOUNT"] = "capital__a2"
os.makedirs("state/accounts/capital__a2", exist_ok=True)
open("state/accounts/capital__a2/HALT", "w").write("{}")
open(cr.signal_path("TMF", FOLDER), "w").write(cr.line("TMF", 2, 10))
before = open(cr.signal_path("TMF", FOLDER), "rb").read()
rows_seq[:] = [[{"symbol": "TM2612", "side": "long", "size": 2}], []]
del errs[:]
got_p = _try(ctpro_paused=True)
cs.find_conflicts = lambda *a, **k: ([], [])
got_n = _try()
cs.find_conflicts = lambda sd, sch, ps, members, *a, **k: ((["member"] if members else []) + (["proc"] if ps else []), [])
check(got_p == cs.NOT_WRITTEN and got_n == cs.FAILED and open(cr.signal_path("TMF", FOLDER), "rb").read() == before
      and errs and "不是 CTPro 送單的帳戶" in errs[-1][2],
      f"C8m another 群益 account's close: nothing written (not the owner's 0), one row saying it is not CTPro's account "
      f"({got_p}, {got_n}, {errs[-1:]})")
del os.environ["BLAVE_ACCOUNT"]
os.remove("manager/accounts.json")
shutil.rmtree("state/accounts", ignore_errors=True)
guard.trip_halt("user pause", "user")
cs.read_processes = lambda: "python strategies/x.py"
got = _try(ctpro_paused=True)
check(str(got).startswith("REFUSED:live strategies"), f"C8f a running strategy process still refuses the paused close ({got})")
cs.read_processes = lambda: ""
unroute()
got = _try(ctpro_paused=True)
check(str(got).startswith("REFUSED:capital does not send through CTPro"), f"C8g not routed: the paused flag is refused ({got})")
guard.clear_halt("test")
route("capital")
cs.find_conflicts = lambda *a, **k: (["s1"], ["s1"])
unroute()
try:
    cs.close_symbol("capital", "TMF", "long")
    refused = False
except cs.Refused:
    refused = True
check(refused, "C9 not routed: close_symbol still refuses a TW broker (perp only), as before")

# 統一's connection test order
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import president_test_order as pto  # noqa: E402
route("president")
pto._ctpro_routed = lambda ws, real=pto._ctpro_routed: real(ws)
check(pto._ctpro_routed(ROOT) is True, "C10 統一 routed: the test order refuses (ctpro_refused)")
route("capital")
check(pto._ctpro_routed(ROOT) is False, "C11 another venue routed: 統一's test order is not refused")
unroute()
pto_src = open(os.path.join(ROOT, "runtime", "president_test_order.py"), encoding="utf-8").read()
run_body = pto_src[pto_src.index("def run(workspace):"):]
check(run_body.index("_ctpro_routed(workspace)") < run_body.index("pv.login("),
      "C12 …before any login")

# unbinding the routed broker ends the route (runtime command_listener._cmd_credentials_remove)
ub = tempfile.mkdtemp(prefix="ctpro-unbind-", dir=TMP)
os.makedirs(os.path.join(ub, "workspace"))
os.makedirs(os.path.join(ub, "credentials"))
# a crontab on PATH ahead of the real one: any call from the child is recorded here and never reaches the user's crontab
fakebin = os.path.join(ub, "fakebin")
os.makedirs(fakebin)
cron_log = os.path.join(ub, "crontab_calls.log")
with open(os.path.join(fakebin, "crontab"), "w") as f:
    f.write(f"#!/bin/sh\necho \"$@\" >> {cron_log!r}\ncat > /dev/null\nexit 0\n")
os.chmod(os.path.join(fakebin, "crontab"), 0o755)
child = subprocess.run([sys.executable, "-c", f"""
import json, os, sys
sys.path.insert(0, {os.path.join(ROOT, "runtime")!r})
sys.path.insert(0, {ROOT!r})
from lib import guard as _cg
_cg.MONEY_PID_DIR = os.path.join({ub!r}, "state", "execution", "money_pids")   # not the checkout's state/ (R18)
_cg.TURN_MONEY_LOCK = os.path.join({ub!r}, "state", "execution", "turn_money.lock")
import command_listener as cl
# the unbind of the last venue drops Type B cron lines (_sync_strategy_crons → crontab -l / crontab -): on a Mac that is the
# user's real crontab and macOS asks to administer the computer — never from a test (docs desktop-dev: stub the schedule sync)
cl._sync_strategy_crons = lambda names: None
assert cl.CTPRO_ROUTE_PATH == {os.path.join(ub, "credentials", "ctpro_route.json")!r}, cl.CTPRO_ROUTE_PATH
out = []
for venue, dropped in (("capital", {{"capital"}}), ("president", {{"capital"}}), ("capital", {{"bingx"}})):
    json.dump({{"venue": venue, "on": True, "folder": "x"}}, open(cl.CTPRO_ROUTE_PATH, "w"))
    cl._drop_ctpro_route(dropped)
    out.append(os.path.exists(cl.CTPRO_ROUTE_PATH))
open(cl.CTPRO_SIGNAL_STATE_PATH, "w").write("{{}}")
json.dump({{"venue": "capital", "on": True, "folder": "x"}}, open(cl.CTPRO_ROUTE_PATH, "w"))
cl._drop_ctpro_route({{"capital"}})
out.append(os.path.exists(cl.CTPRO_SIGNAL_STATE_PATH))
for dropped in ({{"bingx"}}, {{"president"}}):
    open(cl.CTPRO_ROUTE_PATH, "w").write("{{broken")
    cl._drop_ctpro_route(dropped)
    out.append(os.path.exists(cl.CTPRO_ROUTE_PATH))
out.append(os.path.exists(cl.CTPRO_ROUTE_PATH + ".corrupt"))
import president_connect as pc
out.append(pc.test_order_state({{"result": "ctpro_refused", "read_at": 1}}, 2).get("state"))
# review-e3 複看:失敗框「送單設定讀不到」的出口是〔自己處理並解除〕(credentials_remove)——停在平倉失敗(held)、路徑檔壞掉時真的解除得掉
open(os.path.join(cl.WORKSPACE, ".env"), "w").write("CAPITAL_API_KEY=x\\nCAPITAL_PASSWORD=y\\n")
open(cl.CTPRO_ROUTE_PATH, "w").write("{{broken")
for p in (cl.CTPRO_ROUTE_PATH + ".corrupt",):
    if os.path.exists(p):
        os.remove(p)
cl._write_unbind_marker({{"env": ["capital_api_key", "capital_password"], "venues": ["capital"], "closing": ["capital"], "manual": [],
                          "at": 1.0, "request_id": "r1", "held": True}})
res = cl.dispatch({{"cmd": "credentials_remove", "args": {{"env": ["capital_api_key", "capital_password"]}}}})
env_left = open(os.path.join(cl.WORKSPACE, ".env")).read()
out.append([res, "CAPITAL" in env_left, os.path.exists(cl.CTPRO_ROUTE_PATH),
            os.path.exists(cl.CTPRO_ROUTE_PATH + ".corrupt")])
print(out)
"""], capture_output=True, text=True, cwd=ub,
                       env={**os.environ, "BLAVE_AGENT_WORKSPACE": os.path.join(ub, "workspace"),
                            "BLAVE_AGENT_BASE": ub, "BLAVE_AGENT_HOME": ub, "BLAVECLAW_HOME": ub,
                            "PATH": fakebin + os.pathsep + os.environ.get("PATH", "")})
check(not os.path.exists(cron_log), "C13a the unbind child never runs crontab (on a Mac the real one asks to administer the "
                                    "computer): the schedule sync is stubbed")
check("[False, True, True, False, True, False, True, 'ctpro_refused'," in child.stdout,
      f"C13 unbinding the routed broker drops the route and Blave's record of the folder; another venue's unbind leaves "
      f"it; a broken route is set "
      f"aside by a TW unbind (the way out), kept by a crypto one; 統一's test order reads ctpro_refused, not unknown "
      f"({child.stdout.strip()[-80:]} {child.stderr.strip()[-300:]})")
check(child.stdout.strip().endswith("'ctpro_refused', ['credentials_remove=2', False, False, True]]"),
      f"C14 〔自己處理並解除〕 from the held fail box with a broken route file: the unbind succeeds, the keys leave .env, "
      f"the route is set aside ({child.stdout.strip()[-80:]} {child.stderr.strip()[-300:]})")

print(f"\ncheck_ctpro_route: {red} FAILED" if red else "\ncheck_ctpro_route: all ok")
sys.exit(1 if red else 0)
