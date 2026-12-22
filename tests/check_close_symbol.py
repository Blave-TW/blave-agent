"""manager/close_symbol.py on a TW broker, through its command line (exit codes are what the desktop's runtime reads:
ctpro_local.CLOSE_CODES): the close CTPro makes, the app's paused close, and the direct close after a switch back.

  A  the CTPro route: one file to 0, closed only when the account reads 0, every other end its own exit code
  B  the paused close: under HALT only, the members do not refuse it, trading resumed ends the wait
  C  the direct close: right after a switch back from CTPro it waits for a read made after the switch, before it reads what
     it closes; never on CTPro, or a crypto venue: no wait

The clock, the account and the order lib are fakes. No network, no login.
Run: cd blave-agent && .venv/bin/python tests/check_close_symbol.py
"""
import json
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = os.path.realpath(tempfile.mkdtemp(prefix="close-symbol-", dir=os.environ.get("SCRATCHPAD") or None))
os.chdir(TMP)
for d in ("manager", "state", "credentials", "strategies", "Blave-CTPro"):
    os.makedirs(d)
FOLDER = os.path.join(TMP, "Blave-CTPro")
json.dump({"amounts": {"s1": 1}, "exchanges": {"s1": "capital"}, "self_ledger": True},
          open("manager/portfolio_config.json", "w"))

from lib import ctpro_route as cr, guard, portfolio as pf  # noqa: E402
from manager import close_symbol as cs  # noqa: E402

os.chdir(TMP)
red = 0


def check(ok, name, got=None):
    global red
    print(("ok   " if ok else "FAIL ") + name + ("" if ok or got is None else f"  got: {got!r}"))
    red += 0 if ok else 1


class Clock:
    t = 1_797_900_000.0
    at = {}   # virtual time → what happens then

    def time(self):
        return self.t

    monotonic = time

    def sleep(self, s):
        self.t += s
        for when in sorted(k for k in self.at if k <= self.t):
            self.at.pop(when)()

    def __getattr__(self, name):
        return getattr(__import__("time"), name)


clock = Clock()
cr.time, cr._now, cr._sleep = clock, clock.time, clock.sleep
cr.ROUTE_PATH = os.path.join(TMP, "credentials", "ctpro_route.json")
cr.STATE_PATH = os.path.join(TMP, "credentials", "ctpro_signal.json")
cr.LOCK_DIR = os.path.join(TMP, "credentials")
cr._WS = TMP
cr.B_READY = True
cr.market_shut = lambda: SHUT[0]
cr.max_lots = lambda venue, root: 10

SHUT, HELD, ROWS, ZEROED, BOOK = [False], {}, [], [], {}
READ = {"at": None}   # None: every read is made now


def positions(env=None, **kw):
    if HELD.get("boom"):
        raise ConnectionError("snapshot stale")
    return [{"symbol": "TM2701", "side": "long" if n > 0 else "short", "size": abs(n), "mark_price": 1} for k, n in HELD.items() if n]


from lib import account_capital as acct  # noqa: E402
acct.get_positions = positions
acct._read_snapshot = lambda: {"query_started_at": clock.t if READ["at"] is None else READ["at"]}
acct.get_equity = lambda env: {"equity": 1}
order = types.ModuleType("lib.order_capital")
order._request_snapshot_refresh = lambda: None
sys.modules["lib.order_capital"] = order
pf.ledger_positions = lambda venue=None: {k: {"side": "long" if n > 0 else "short", "size": float(abs(n)), "qty": abs(n)}
                                          for k, n in BOOK.items() if n}
pf.zero_ledger_symbols = lambda roots, venue=None: ZEROED.append(set(roots))
pf._record_order_error = lambda sym, ex, msg, extra=None, repeat=False: ROWS.append((sym, msg, extra or {}))
CONFLICT = {"procs": [], "members": {}}
SEEN = []


def conflicts(strategies, schedules, processes, members, *a):
    SEEN.append(members)
    return CONFLICT["procs"] + list(members), []


cs.find_conflicts = conflicts
cs.read_schedules = cs.read_processes = lambda: ""
cs.load_members = lambda: CONFLICT["members"]
cs.read_env = lambda p: {}


def setup(book, held, file=None, halt=False, on=True, off_ago=None):
    """The book, the account and the file at what each says; the route on (or switched back `off_ago` s ago)."""
    if guard.halted():
        guard.clear_halt("test")
    guard._halt_closes_granted = False
    for p in (cr.STATE_PATH, cr.signal_path("TMF", FOLDER)):
        if os.path.exists(p):
            os.remove(p)
    HELD.clear(), BOOK.clear(), clock.at.clear()
    del ROWS[:], ZEROED[:], SEEN[:]
    CONFLICT.update(procs=[], members={})
    SHUT[0], READ["at"] = False, None
    BOOK["TMF"], HELD["TMF"] = book, held
    route = {"venue": "capital", "on": True, "folder": FOLDER}
    json.dump(route, open(cr.ROUTE_PATH, "w"))
    if file is not None:
        cr.write_target("capital", "TMF", file, base=book, source="reconciler", lots_cap=10)
    clock.t += 600
    if not on:
        json.dump({**route, "on": False, "off_at": {"capital": clock.t - off_ago}}, open(cr.ROUTE_PATH, "w"))
    if halt:
        guard.trip_halt("test", "user")


def run(*more):
    return cs.main(["--venue", "capital", "--symbol", "TMF", "--side", "long", *more])


def file_now():
    return cr.file_target(cr.read_signal("TMF", FOLDER))


print("== A the CTPro route")
setup(1, 1, 1)
clock.at[clock.t + 25] = lambda: HELD.update(TMF=0)
got = run()
check(got == cs.OK and file_now() == 0 and ZEROED == [{"TMF"}] and not ROWS, "A1 the file to 0, the account reads 0: closed, the book zeroed",
      (got, file_now(), ZEROED, ROWS))
setup(1, 1, 1)
t0, got = clock.t, run()
check(got == cs.FAILED and file_now() == 0 and not ZEROED and ROWS[-1][2]["reason"] == "ctpro_lag" and clock.t - t0 <= 65,
      "A2 CTPro does not close it: FAILED inside the grace, the 0 stays, the book kept, one row", (got, ZEROED, ROWS, clock.t - t0))
setup(0, 0, 0)
got = run()
check(got == cs.NO_POSITION and not ROWS, "A3 nothing held, nothing asked for: NO_POSITION", got)
setup(0, 0, 1)
got = run()
check(got == cs.OK and file_now() == 0, "A4 an entry CTPro has not made is a position about to open: the file comes down", (got, file_now()))
setup(1, 1, 1)
got = run("--dry-run")
check(got == cs.OK and file_now() == 1, "A5 dry run: nothing written", (got, file_now()))
setup(1, 1, 1)
CONFLICT["members"] = {"s1": {}}
got = run()
check(got == cs.REFUSED and file_now() == 1, "A6 a live member trades it: refused, nothing written", (got, file_now()))
setup(1, 1, 1)
HELD["boom"] = True
got = run()
check(got == cs.REFUSED and file_now() == 1, "A7 the account cannot be read: refused, nothing written", (got, file_now()))
setup(1, 1, 1)
real, cr._write = cr._write, lambda *a: (_ for _ in ()).throw(PermissionError("held"))
got = run()
cr._write = real
check(got == cs.FAILED and file_now() == 1 and ROWS and not ZEROED, "A8 the file cannot be written: FAILED, a row, the book kept", (got, ROWS))
setup(1, 1, 1)
got = cs.main(["--venue", "capital", "--symbol", "ETH", "--side", "long"])
check(got == cs.REFUSED, "A9 a product CTPro does not send: refused", got)

print("== B the paused close")
setup(1, 1, 1)
got = run("--ctpro-paused-close")
check(got == cs.REFUSED and file_now() == 1, "B1 trading not paused: refused", got)
setup(1, 1, 1, halt=True)
CONFLICT["members"] = {"s1": {}}
clock.at[clock.t + 100] = lambda: HELD.update(TMF=0)
got = run("--ctpro-paused-close")
check(got == cs.OK and SEEN == [{}] and ZEROED == [{"TMF"}], "B2 paused: the members do not refuse it, and it waits past the plain "
      "close's 60 s", (got, SEEN, ZEROED))
setup(1, 1, 1, halt=True)
CONFLICT["procs"] = ["cron: strategies/s2"]
got = run("--ctpro-paused-close")
check(got == cs.REFUSED and file_now() == 1, "B3 …a running process naming it still does", got)
setup(1, 1, 1, halt=True)
clock.at[clock.t + 10] = lambda: guard.clear_halt("test")
got = run("--ctpro-paused-close")
check(got == cs.RESUMED and not ZEROED and not ROWS, "B4 trading resumed while it waits: RESUMED, nothing judged", (got, ZEROED, ROWS))
setup(1, 1, 1, halt=True)
SHUT[0] = True
got = run("--ctpro-paused-close")
check(got == cs.QUEUED and file_now() == 0 and not ZEROED, "B5 the market shut: QUEUED, the 0 on file", (got, file_now()))
setup(1, 1, 1, halt=True)
real, cr._write = cr._write, lambda *a: (_ for _ in ()).throw(PermissionError("held"))
got = run("--ctpro-paused-close")
cr._write = real
check(got == cs.NOT_WRITTEN and file_now() == 1, "B6 the file held: NOT_WRITTEN (the app offers it again)", got)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import ctpro_local  # noqa: E402
check(ctpro_local.CLOSE_CODES == {cs.OK: "OK", cs.FAILED: "FAILED", cs.REFUSED: "REFUSED", cs.NO_POSITION: "NO_POSITION",
                                  cs.RESUMED: "RESUMED", cs.QUEUED: "QUEUED", cs.NOT_WRITTEN: "NOT_WRITTEN"},
      "B7 the runtime reads the same exit codes")

print("== C the direct close after the switch back")
CLOSED = []
cs.prepare = lambda venue, symbol, side, *a: cs.Ctx(venue=venue, sym=symbol, side=side, env={}, acct=acct, order=order)
cs.run_close = lambda ctx, dry: CLOSED.append((clock.t, [p["size"] for p in ctx.acct.get_positions({})])) or cs.OK
setup(1, 1, 1, on=False, off_ago=5)
READ["at"], off = clock.t - 10, clock.t - 5
clock.at[clock.t + 30] = lambda: (HELD.update(TMF=0), READ.update(at=clock.t))
got = run()
check(got == cs.OK and CLOSED[-1][0] >= off + 20 and CLOSED[-1][1] == [], "C1 CTPro closed it right at the switch: the close is sized "
      "from a read after it (0 here), not from the lot the old one shows", (got, CLOSED[-1:], off))
setup(1, 1, 1, on=False, off_ago=5)
READ["at"], n = clock.t - 10, len(CLOSED)
t0, got = clock.t, run()
check(got == cs.REFUSED and len(CLOSED) == n and clock.t - t0 <= 80, "C2 …no such read: refused, nothing sent", (got, clock.t - t0))
for name, venue, route in (("never on CTPro", "capital", False), ("a crypto venue", "okx", True)):
    setup(1, 1, 1, on=False, off_ago=5)
    READ["at"], n = clock.t - 10, len(CLOSED)
    if not route:
        os.remove(cr.ROUTE_PATH)
    t0, got = clock.t, cs.main(["--venue", venue, "--symbol", "TMF", "--side", "long"])
    check(got == cs.OK and len(CLOSED) == n + 1 and clock.t == t0, f"C3 {name}: no wait", (got, clock.t - t0))

print(f"\ncheck_close_symbol: {red} FAILED" if red else "\ncheck_close_symbol: all ok")
sys.exit(1 if red else 0)
