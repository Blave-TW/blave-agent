"""CTPro T5 (12-11, CTPro v4.1.83): what lib/ctpro_route does about CTPro's anti-churn guard.

Measured: CTPro reads each signal file about once a second (values written in between are never seen);
once a strategy's position changed 3 times inside 30 s it logs 「連續下單啟動防呆機制 - 停用策略: <name>」,
sets UserStrategy 狀態Status=false / 狀態備註=連續下單 and follows that file no more, the close to 0
included. Its notice goes away on one click.

  H  the throttle: the measured sequence (2 / -1 every 0.3 s, last 0) lands at most CHURN_MAX changes
     per window; a CTPro that reads every second and disables on its 3rd change inside 30 s never
     trips on any sequence the writer is handed; the last target always lands (deferred, never
     dropped); a close is never the one stuck behind two entries; MIN_GAP_S over CTPro's read; a flip
     lands 0 first and the other side a full window later, never in one write (Wei 12-13)
  U  a user close (flatten / close_symbol) waits for its turn outside the product's lock and lands
  D  UserStrategy (the primary) / today's log say a Blave strategy is off: reported once per time off,
     audited, a ctpro_lag P1 row from the reconciler; on again in UserStrategy ends it; read only;
     nothing read while the route is off
  X  a close CTPro will not send because it switched the strategy off: close_row says so (not the five checks)
  K  GRACE_S still covers a missed read and the follow time T5 measured; the CTPro model below trips no
     later than the real one did on the reads in its log

Fixtures: tests/fixtures/ctpro_t5 holds CTPro's own UserStrategy and log of 12-11, copied from the test
box byte for byte (the log's account number and equity replaced by same-length fakes). Every other DB or
log shape below is made from those bytes; an attribute shape, UTF-16 and Big5 are tolerance, not measured.
No network, no broker, no Windows. Run: cd blave-agent && python3 tests/check_ctpro_t5.py
"""
import json
import os
import random
import re
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="ctpro-t5-", dir=os.environ.get("SCRATCHPAD") or None)
os.chdir(TMP)
os.makedirs("manager", exist_ok=True)
os.makedirs("state", exist_ok=True)
FOLDER = os.path.join(TMP, "Blave-CTPro")
os.makedirs(FOLDER)
HOME = os.path.join(TMP, "CTPro")
os.makedirs(os.path.join(HOME, "DB"))
os.makedirs(os.path.join(HOME, "Log"))
DB = os.path.join(HOME, "DB", "UserStrategy")
LOGS = os.path.join(HOME, "Log")
FIX = os.path.join(ROOT, "tests", "fixtures", "ctpro_t5")
REAL_DB = open(os.path.join(FIX, "UserStrategy"), "rb").read()
REAL_LOG = open(os.path.join(FIX, "20261211"), "rb").read()

from lib import ctpro_route as cr  # noqa: E402
from lib import guard  # noqa: E402

cr.ROUTE_PATH = os.path.join(TMP, "credentials", "ctpro_route.json")
cr.STATE_PATH = os.path.join(TMP, "state", "ctpro_signal.json")
cr.LOCK_DIR = os.path.join(TMP, "state")
cr.B_READY = True
cr.market_shut = lambda: False
# the recovery and lag checks below read wall-clock snapshots: no roll window may fall on them by the date the test
# runs (the window itself: tests/check_ctpro_book.py)
cr.rolling = lambda root, t: False
CLOCK = [4e9]
cr._now = lambda: CLOCK[0]
SLEPT = []


def fake_sleep(s):
    SLEPT.append(s)
    CLOCK[0] += s


cr._sleep = fake_sleep
red = 0


def check(ok, name):
    global red
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        red += 1


def route(venue="capital", on=True, **extra):
    os.makedirs(os.path.dirname(cr.ROUTE_PATH), exist_ok=True)
    with open(cr.ROUTE_PATH, "w") as f:
        json.dump({"venue": venue, "on": on, "folder": FOLDER, **extra}, f)


def unroute():
    if os.path.exists(cr.ROUTE_PATH):
        os.remove(cr.ROUTE_PATH)


def reset():
    for f in os.listdir(FOLDER):
        os.remove(os.path.join(FOLDER, f))
    if os.path.exists(cr.STATE_PATH):
        os.remove(cr.STATE_PATH)
    if os.path.exists(guard.AUDIT_PATH):
        os.remove(guard.AUDIT_PATH)
    if guard.halted():
        guard.clear_halt("test")
    CLOCK[0] += 1000


def audits(event):
    try:
        return [r for r in map(json.loads, open(guard.AUDIT_PATH)) if r.get("event") == event]
    except OSError:
        return []


def in_file(root="TMF"):
    p = cr.signal_path(root, FOLDER)
    return cr.file_target(open(p).read()) if os.path.exists(p) else None


def put(target, source="reconciler", root="TMF"):
    return cr.write_target("capital", root, target, base=0, source=source, lots_cap=4)


def row(root="TMF"):
    return cr._load_state().get(root) or {}


# ── K: the constants against what T5 measured ───────────────────────────────
print("== K constants")
T5_FOLLOW_S = 15   # 0 → 1 showed in CTPro's strategy pane within about 15 s
check(cr.CHURN_MAX < 3 and cr.CHURN_WINDOW_S > 30,
      f"K1 fewer than the 3 changes CTPro disabled on, over a window longer than its 30 s "
      f"({cr.CHURN_MAX}, {cr.CHURN_WINDOW_S})")
check(cr.MIN_GAP_S >= 2 * cr.CTPRO_READ_S, f"K2 MIN_GAP_S spans two of CTPro's reads ({cr.MIN_GAP_S})")
check(cr.GRACE_S >= T5_FOLLOW_S + 2 * cr.CTPRO_READ_S,
      f"K3 GRACE_S {cr.GRACE_S} s covers a missed read plus the {T5_FOLLOW_S} s T5 measured (real orders: T13)")

# ── H: the throttle ──────────────────────────────────────────────────────────
print("== H throttle")
route()
reset()


class CTPro:
    """CTPro as T5 measured it: reads the file every ~1 s, a strategy is disabled on its 3rd position
    change inside 30 s and follows nothing after."""

    def __init__(self):
        self.seen, self.changes, self.off, self.next_read = None, [], False, CLOCK[0] + random.random()

    def see(self, at, v):
        if self.off or v is None or v == self.seen:
            return
        if self.seen is not None:
            self.changes.append(at)
            if len([c for c in self.changes if at - c < 30]) >= 3:
                self.off = at
        self.seen = v

    def run_to(self, t):
        while self.next_read <= t:
            self.see(self.next_read, in_file())
            self.next_read += random.uniform(0.49, 1.03)


def real_reads():
    """[(seconds of the day, position)] of every 策略[讀檔] in the real log, and the time of 停用策略."""
    reads, off = [], None
    for rec in re.findall(r"<Log>(.*?)</Log>", REAL_LOG.decode("utf-8"), re.S):
        h, m, sec = re.search(r"<時間>(\d+):(\d+):([\d.]+)</時間>", rec).groups()
        t = int(h) * 3600 + int(m) * 60 + float(sec)
        hit = re.search(r"策略\[讀檔\]:Blave_TMF，價格:0 ，部位:(-?\d+)", rec)
        if hit:
            reads.append((t, int(hit.group(1))))
        if "停用策略: Blave_TMF" in rec and off is None:
            off = t
    return reads, off


reads, real_off = real_reads()
model = CTPro()
model.seen = 0
for t, v in reads:
    model.see(t, v)
tripping_read = max(t for t, _ in reads if t <= real_off) if real_off else None
check([v for _, v in reads] == [1, 2, -1, 2, -1] and real_off is not None
      and model.off is not False and model.off < tripping_read,
      f"K4 the real log's reads (0 → 1 → 2, then 2 ↔ -1 three times): CTPro switched it off on the read at "
      f"{tripping_read}; the model, counting the 1 → 2 too, a read earlier ({model.off}) — stricter, never looser")
warn = re.search(r"最近 (\d+) 秒內.*?共 (\d+) 次變化", REAL_LOG.decode("utf-8"))
check(warn and cr.CHURN_WINDOW_S > int(warn.group(1)) and cr.CHURN_MAX < int(warn.group(2)),
      f"K5 CTPro's own warning in the real log ({warn and warn.group(0)}): the window is longer and the "
      f"changes fewer ({cr.CHURN_WINDOW_S:g} s, {cr.CHURN_MAX})")


def drive(targets, step):
    """The reconciler: each target at `step` s apart, then a round whenever a deferral comes due
    (manager/reconciler's main loop), CTPro reading all along. Returns (CTPro, rounds)."""
    ctp = CTPro()
    ctp.seen = 0   # every run starts from put(0): the first change counts, as it does for CTPro
    want = None
    rounds = 0
    for t in targets:
        want = t
        put(t)
        CLOCK[0] += step
        ctp.run_to(CLOCK[0])
    while True:
        dues = cr.deferred_dues()
        if not dues:
            break
        due = dues[0]
        CLOCK[0] = max(CLOCK[0], due)
        ctp.run_to(CLOCK[0])
        put(want)
        rounds += 1
        if rounds > 50:
            break
    CLOCK[0] += 60
    ctp.run_to(CLOCK[0])
    return ctp, rounds


put(0)
CLOCK[0] += 100
ctp, rounds = drive([2, -1] * 10 + [0], 0.3)
landed = [t for t, _ in row().get("hist", [])]
check(not ctp.off and in_file() == 0,
      f"H1 T5's own sequence (2 / -1 every 0.3 s, last 0): CTPro never disables, the last 0 lands "
      f"(file {in_file()}, CTPro saw {len(ctp.changes)} changes, {rounds} due rounds)")
check(all(len([u for u in landed if 0 <= u - t < cr.CHURN_WINDOW_S]) <= cr.CHURN_MAX for t in landed),
      f"H2 at most {cr.CHURN_MAX} landed changes in any {cr.CHURN_WINDOW_S:g} s ({landed})")
check(audits("ctpro_deferred") and not row().get("deferred"),
      "H3 the held-back targets were audited as deferred; nothing left deferred once the last one landed")

random.seed(7)
trips = []
for trial in range(40):
    reset()
    put(0)
    CLOCK[0] += 100
    seq = [random.choice([-2, -1, 0, 1, 2, 3]) for _ in range(random.randint(3, 25))]
    ctp, _ = drive(seq, random.choice([0.2, 0.5, 1.0, 2.0, 4.0, 12.0]))
    if ctp.off or in_file() != seq[-1]:
        trips.append((seq, in_file(), ctp.off))
check(not trips, f"H4 40 random target runs: CTPro never disables and the file ends on the last target "
                 f"({trips[:1]})")

reset()
put(0)
CLOCK[0] += 100
put(1)
CLOCK[0] += 1
r = put(0)
check(r.get("deferred") and in_file() == 1 and abs(r["due"] - (CLOCK[0] - 1 + cr.MIN_GAP_S)) < 1e-6,
      f"H5 a second change 1 s after the first (one CTPro read) waits for MIN_GAP_S ({r})")
r2 = put(1)
due0 = r["due"]
check(r2.get("written") is False and not r2.get("deferred") and in_file() == 1
      and (row().get("deferred") or {}).get("target") == 0 and cr.deferred_dues() == [due0],
      f"H6 the target goes back to what the file says: nothing written; the deferral for another target "
      f"waits for its due (a flip's close leg must not drop the entry leg's) ({r2})")
CLOCK[0] = due0
r2 = put(1)
check(r2.get("written") is False and in_file() == 1 and not row().get("deferred") and cr.deferred_dues() == [],
      "H6b …its due round, still wanting what the file says: the deferral is dropped, nothing written")
r = put(2)
check(r.get("deferred") and row()["deferred"]["target"] == 2, "H7 deferred again (2)")
r = put(3)
check(r.get("deferred") and row()["deferred"]["target"] == 3 and len(audits("ctpro_deferred")) == 3,
      "H8 a newer target replaces the deferred one: only the latest waits")
CLOCK[0] = cr.deferred_dues()[0]
r = put(3)
check(r.get("written") and in_file() == 3 and not row().get("deferred") and len(row().get("hist", [])) >= 2,
      f"H9 at its due time it lands; the record keeps the change history and drops the deferral ({row()})")

reset()
put(0)
CLOCK[0] += 100
put(1)
CLOCK[0] += 5
r = put(2)
check(r.get("deferred") and in_file() == 1, "H10 a second entry inside the window waits (the last slot is a close's)")
r = put(0)
check(r.get("written") and in_file() == 0, f"H11 …a close 5 s after an entry goes at once ({r})")
CLOCK[0] += 5
r = put(1)
check(r.get("deferred") and in_file() == 0, "H12 two changes in the window: a third waits, whichever way")

reset()
put(0)
CLOCK[0] += 100
put(1)
st = cr._load_state()
st["TMF"]["hist"] = [[CLOCK[0] + 10 ** 6, 1]]
cr._save_state(st)
CLOCK[0] += 5
check(put(0).get("written"), "H13 a change recorded far ahead of the clock (the clock went back) holds nothing")

rc_src = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read()
loop = rc_src[rc_src.index("if __name__ == '__main__':"):]
wake_at = loop.find("ctpro_wake, _ctpro_fired = _ctpro_wake(time.time(), _ctpro_fired)")
check(0 <= wake_at < loop.index("if changed or force_next or heartbeat_due")
      and "wake_due = wake_due or ctpro_wake" in loop[wake_at:loop.index("if changed or force_next or heartbeat_due")],
      "H14 the reconciler's loop runs a round when a CTPro deferral is due")
from manager import reconciler as rc  # noqa: E402
reset()
put(0)
CLOCK[0] += 100
put(1)
CLOCK[0] += 1
due = put(0)["due"]
wake, fired = rc._ctpro_wake(due - 0.1, set())
check(not wake and not fired, "H15 not due yet: no round")
wake, fired = rc._ctpro_wake(due, set())
again, fired2 = rc._ctpro_wake(due + 5, fired)
check(wake and fired == {due} and not again and fired2 == {due},
      "H16 due: one round, read from the record (it survives a reconciler restart); not again for the same deferral")
put(1, root="MXF")
CLOCK[0] += 1
due_m = put(0, root="MXF")["due"]
wake, fired3 = rc._ctpro_wake(due_m, fired2)
check(wake and due_m in fired3, "H17 a deferral its round did not clear (TMF) does not stand in for another product's (MXF)")
unroute()
check(rc._ctpro_wake(due_m, set()) == (False, set()), "H18 no route file: no deferral read")
route()

# a flip goes through _ctpro_place as two legs: book → 0, then 0 → the other side
import lib.portfolio as pf  # noqa: E402
pf.own_positions_only = lambda cfg: True
BOOK = [2]   # the book: B's claim moves it once the account shows CTPro's fill (tests/check_ctpro_book.py)
pf.ledger_positions = lambda venue=None: ({"TMF": {"side": "long" if BOOK[0] > 0 else "short", "size": float(abs(BOOK[0])),
                                                  "qty": float(abs(BOOK[0]))}} if BOOK[0] else {})
pf.load_portfolio_config = lambda: {"amounts": {"s1": 2}, "exchanges": {"s1": "capital"}}
pf._strategy_key = lambda name: "TMF"
rc.load_portfolio_config = pf.load_portfolio_config
reset()
put(0)
CLOCK[0] += 100
put(2)
CLOCK[0] += 100
t0 = CLOCK[0]
if os.path.exists("manager/order_errors.json"):
    os.remove("manager/order_errors.json")
ctp = CTPro()
ctp.seen = 2
rc._ctpro_place("capital", "TMF", -2, True)
rc._ctpro_place("capital", "TMF", -1, False)
check(in_file() == 0 and not row().get("deferred"),
      "H19a a flip while CTPro has not filled the close (book still +2): the new side waits for the fill (spec §5.2)")
BOOK[0] = 0   # the account read the close and the claim booked it
rc._ctpro_place("capital", "TMF", -1, False)
d = row().get("deferred") or {}
check(in_file() == 0 and d.get("target") == -1 and abs(d.get("due", 0) - (t0 + cr.CHURN_WINDOW_S)) < 1e-6,
      f"H19 a flip: the close leg's 0 lands, the new side waits a full window ({d}) — flat that long (Wei 12-13)")
CLOCK[0] = d["due"] - 0.1
ctp.run_to(CLOCK[0])
wake, fired = rc._ctpro_wake(CLOCK[0], set())
held = in_file()
CLOCK[0] = d["due"]
ctp.run_to(CLOCK[0])
wake2, fired = rc._ctpro_wake(CLOCK[0], fired)
if wake2:
    rc._ctpro_place("capital", "TMF", -1, False)
CLOCK[0] += 60
ctp.run_to(CLOCK[0])
check(not wake and held == 0 and wake2 and in_file() == -1 and not row().get("deferred") and not ctp.off
      and not os.path.exists("manager/order_errors.json"),
      f"H20 …0 until the due round, -1 at it; CTPro never trips; the hold writes no ctpro_lag row (on this "
      f"branch only a failed write or CTPro's switch-off does; the grace lag is B's) "
      f"({held}, {in_file()}, {ctp.changes})")


def flip_direct(start, to, gap):
    """A flip handed to write_target in one call (base 0, as _ctpro_place sizes an entry) `gap` s after
    `start` landed: what the file shows right after, the deferral, and the file at its due round."""
    reset()
    put(0)
    CLOCK[0] += 100
    put(start)
    CLOCK[0] += gap
    ctp = CTPro()
    ctp.seen = start
    first = put(to)
    after = in_file()
    seen = [after]
    for _ in range(4):
        dues = cr.deferred_dues()
        if not dues:
            break
        CLOCK[0] = dues[0] - 0.1
        ctp.run_to(CLOCK[0])
        seen.append(in_file())
        CLOCK[0] = dues[0]
        ctp.run_to(CLOCK[0])
        put(to)
        seen.append(in_file())
    CLOCK[0] += 60
    ctp.run_to(CLOCK[0])
    return first, after, seen, ctp


for start, to in ((2, -1), (-2, 1)):
    first, after, seen, ctp = flip_direct(start, to, 100)
    check(first.get("deferred") and after == 0 and seen == [0, 0, to] and not ctp.off
          and [t for _, t in row()["hist"]][-2:] == [0, to]
          and abs(row()["hist"][-1][0] - row()["hist"][-2][0] - cr.CHURN_WINDOW_S) < 1e-6,
          f"H21 {start} → {to} in one write_target: 0 lands at once, {to} a full window later ({seen})")
first, after, seen, ctp = flip_direct(2, -1, 1)
h = row()["hist"][-3:]
check(first.get("deferred") and after == 2 and seen == [2, 2, 0, 0, -1] and not ctp.off
      and [t for _, t in h] == [2, 0, -1] and abs(h[1][0] - h[0][0] - cr.MIN_GAP_S) < 1e-6
      and abs(h[2][0] - h[1][0] - cr.CHURN_WINDOW_S) < 1e-6,
      f"H22 …with the 0 itself held by MIN_GAP_S: 0 once that gap is up, -1 a window after the 0 ({seen}, {h})")

# the flip's next round runs only its close leg (the entry leg held elsewhere): the 0 is already there
reset()
put(0)
CLOCK[0] += 100
put(2)
CLOCK[0] += 100
cr.write_target("capital", "TMF", 0, base=2, source="reconciler", lots_cap=4)    # round 1: close leg
cr.write_target("capital", "TMF", -1, base=0, source="reconciler", lots_cap=4)   # …entry leg, deferred
dues = cr.deferred_dues()
CLOCK[0] += 10
r = cr.write_target("capital", "TMF", 0, base=2, source="reconciler", lots_cap=4)
check(dues and r.get("written") is False and cr.deferred_dues() == dues
      and (row().get("deferred") or {}).get("target") == -1,
      f"H23 a flip's close leg alone in a later round finds the 0 there: the entry leg's -1 still waits ({dues})")

# a write that landed with its record unsaved still counts (auditor's probe_unsaved_osc2)
reset()
put(0)
CLOCK[0] += 100
put(2)
CLOCK[0] += 105
ctp = CTPro()
ctp.seen = 2
real_put = cr._put


def put_fails(root, row_):
    raise OSError("state file held")


cr._put = put_fails
try:
    put(1)
    raised = None
except cr.WriteFailed as e:
    raised = e
cr._put = real_put
seq = [in_file()]
for t in (2, 1):
    CLOCK[0] += 5
    ctp.run_to(CLOCK[0])
    put(t)
    seq.append(in_file())
landed_at = [at for at, _ in row().get("hist", [])]
check(raised is not None and seq[0] == 1 and seq[1:] == [1, 1]
      and len([a for a in landed_at if CLOCK[0] - a < cr.CHURN_WINDOW_S]) <= cr.CHURN_MAX,
      f"H24 2 → 1 lands but its record is not saved: the next 2 and 1 inside the window wait, never a third "
      f"change in 10 s ({seq}, {row().get('hist')})")
for _ in range(10):
    if not cr.deferred_dues():
        break
    CLOCK[0] = max(CLOCK[0], cr.deferred_dues()[0])
    ctp.run_to(CLOCK[0])
    put(1)
CLOCK[0] += 60
ctp.run_to(CLOCK[0])
check(in_file() == 1 and not ctp.off and not cr.deferred_dues(),
      f"H25 …and CTPro never trips on the way; nothing left waiting ({ctp.changes})")


def write_fails(path, content):
    raise OSError("held")


reset()
put(0)
CLOCK[0] += 100
real_write = cr._write
cr._write = write_fails
try:
    put(1)
except cr.WriteFailed:
    pass
cr._write = real_write
check(in_file() == 0 and [t for _, t in row().get("hist", [])] == [1],
      "H26 a write that fails still counts in hist (over, never under, what CTPro saw)")

# a line put back after a tamper counts as a change too
reset()
put(0)
CLOCK[0] += 100
put(1)
CLOCK[0] += 100
with open(cr.signal_path("TMF", FOLDER), "w") as f:
    f.write(cr.line("TMF", 2, 4))
hit = cr.check_tamper("capital")
back_at = CLOCK[0]
guard.clear_halt("test")
CLOCK[0] += 5
r = put(2)
check(hit == ["TMF"] and in_file() == 1 and row()["hist"][-1] == [back_at, 1] and r.get("deferred"),
      f"H27 a tamper put back (2 → 1) is in hist: an entry 5 s later waits ({row().get('hist')}, {r})")

# a change dates from when the file landed, not from before the write (a replace retried for seconds)
reset()
put(0)
CLOCK[0] += 100
real_write = cr._write


def slow_write(path, content):
    CLOCK[0] += 4
    return real_write(path, content)


cr._write = slow_write
t0 = CLOCK[0]
put(1)
cr._write = real_write
landed = row()["hist"][-1]
CLOCK[0] += 2
r = put(0)
check(landed == [t0 + 4, 1] and r.get("deferred") and in_file() == 1 and abs(r["due"] - (t0 + 4 + cr.MIN_GAP_S)) < 1e-6,
      f"H28 a write that took 4 s: hist has it when it landed; a close 2 s after that waits for MIN_GAP_S "
      f"({landed}, {r})")
CLOCK[0] += 100
before = row()["hist"]
cr._write = slow_write
r = cr.write_target("capital", "TMF", 1, base=0, source="reconciler", lots_cap=3)   # same target, new lots cap
cr._write = real_write
check(r.get("written") and in_file() == 1 and "0,3,0" in open(cr.signal_path("TMF", FOLDER)).read()
      and row()["hist"] == before,
      f"H29 the same target rewritten (lots cap changed): no change in hist, the last one's time kept ({row()['hist']})")

# ── U: a user's close ────────────────────────────────────────────────────────
print("== U user close")
reset()
put(0)
CLOCK[0] += 100
put(2)
CLOCK[0] += 1
free = []


def sleep_check_lock(s):
    fd = os.open(os.path.join(cr.LOCK_DIR, "ctpro_TMF.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        free.append(cr._try_lock(fd))
    finally:
        os.close(fd)   # closing the fd drops the flock taken on it
    fake_sleep(s)


cr._sleep = sleep_check_lock
del SLEPT[:]
put(1)   # a reconciler target waiting
r = cr.write_target("capital", "TMF", 0, base=2, source="flatten", lots_cap=4)
cr._sleep = fake_sleep
check(r.get("written") and in_file() == 0 and SLEPT and free and all(free),
      f"U1 flatten's 0 inside the gap waits ({SLEPT}) outside the product's lock ({free}) and lands")
check(not row().get("deferred"), "U2 …and the reconciler's deferred target is gone (the close is what lands)")

# ── D: CTPro switched a strategy off ─────────────────────────────────────────
print("== D CTPro strategy state")
# UserStrategy as CTPro wrote it (12-11: Blave_TMF off by 連續下單); the other states are made from it
DB_REC = REAL_DB[REAL_DB.index(b"  <ST_Strategy>"):REAL_DB.index(b"</DocumentElement>")]
DB_HEAD, DB_TAIL = REAL_DB[:REAL_DB.index(b"  <ST_Strategy>")], REAL_DB[REAL_DB.index(b"</DocumentElement>"):]
OFF_FIELDS = "<狀態Status>false</狀態Status>\r\n    <狀態備註>連續下單</狀態備註>".encode()
assert DB_REC.count(b"<\xe7\xad\x96\xe7\x95\xa5>Blave_TMF<") == 1 and DB_REC.count(OFF_FIELDS) == 1


def db_rec(name, on=False, note="連續下單"):
    fields = (f"<狀態Status>{'true' if on else 'false'}</狀態Status>\r\n    "
              + (f"<狀態備註>{note}</狀態備註>" if note else "<狀態備註 />")).encode()
    return (DB_REC.replace("<策略>Blave_TMF<".encode(), f"<策略>{name}<".encode())
            .replace(OFF_FIELDS, fields))


def db_bytes(tmf_on=False, note="連續下單"):
    """Blave_TMF as given, Blave_TXF on, someone's own MyOwn_TMF off: the real record three times."""
    return DB_HEAD + db_rec("Blave_TMF", tmf_on, note) + db_rec("Blave_TXF", True, "") \
        + db_rec("MyOwn_TMF", False) + DB_TAIL


# the log as CTPro wrote it; a new <Log> going in before </NewDataSet> on a whole rewrite is 推 from its shape
LOG_HEAD = REAL_LOG[:REAL_LOG.index(b"  <Log>")]
LOG_TAIL = b"</NewDataSet>"
assert REAL_LOG.endswith(LOG_TAIL) and REAL_LOG.count(b"\r\n") == REAL_LOG.count(b"\n")
LOG_RECS = re.findall(rb"  <Log>\r\n.*?  </Log>\r\n", REAL_LOG[len(LOG_HEAD):], re.S)
assert LOG_HEAD + b"".join(LOG_RECS) + LOG_TAIL == REAL_LOG


def rec_with(text):
    hits = [i for i, r in enumerate(LOG_RECS) if text.encode() in r]
    assert len(hits) == 1, text
    return hits[0]


OFF_AT = rec_with("連續下單啟動防呆機制 - 停用策略: Blave_TMF")
WARN = LOG_RECS[rec_with("出現規律部位震盪")]
OFF = LOG_RECS[OFF_AT]
READ = LOG_RECS[rec_with("部位:1<")]


def log_bytes(recs):
    return LOG_HEAD + b"".join(recs) + LOG_TAIL


def write_db(raw):
    with open(DB, "wb") as f:
        f.write(raw)


def log_path(day=None):
    return os.path.join(LOGS, time.strftime("%Y%m%d", time.localtime(day or CLOCK[0])))


def write_log(raw, path=None):
    """CTPro's rewrite of the whole file (推: the real log ends in </NewDataSet>, so it is not appended to)."""
    with open(path or log_path(), "wb") as f:
        f.write(raw)


def ctpro_reads_again():
    """CTPro logs reading Blave_TMF again (its 「策略[讀檔]」 line, the real one from 12-11) at the end of today's log."""
    p = log_path()
    cur = open(p, "rb").read() if os.path.exists(p) else log_bytes([])
    write_log(cur[:-len(LOG_TAIL)] + READ + LOG_TAIL)


def clear_ctpro():
    for d in (os.path.join(HOME, "DB"), LOGS):
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))


def watch_route(venue="capital"):
    route(venue, ctpro_user_strategy=DB, ctpro_log_dir=LOGS)


st = cr.strategy_status(REAL_DB)
check(st == {"Blave_TMF": (False, "連續下單")},
      f"D1 the real UserStrategy (12-11, after CTPro's guard): Blave_TMF off, note 連續下單 ({st})")
st = cr.strategy_status(db_bytes())
check(st == {"Blave_TMF": (False, "連續下單"), "Blave_TXF": (True, "")},
      f"D1b …three records made from it: Blave's names only, an empty note read as '' ({st})")
DB_ATTRS = """<?xml version="1.0" encoding="utf-8"?>
<DocumentElement><ST_Strategy 策略="Blave_MXF" 狀態Status="False" 狀態備註="連續下單" /></DocumentElement>
"""
st = cr.strategy_status(DB_ATTRS.encode("utf-8"))
check(st == {"Blave_MXF": (False, "連續下單")}, f"D2 tolerance: the fields as attributes, False in any case ({st})")
real_text = REAL_DB.decode("utf-8")
check(cr.strategy_status(b"\xff\xfe" + real_text.encode("utf-16-le")) == {"Blave_TMF": (False, "連續下單")}
      and cr.strategy_status(real_text.replace('standalone="yes"', 'encoding="big5" standalone="yes"')
                             .encode("cp950")) == {"Blave_TMF": (False, "連續下單")},
      "D3 tolerance: the real file as UTF-16 with a BOM, and as Big5 by its declaration")
check(cr.strategy_status(b'<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>') is None
      and cr.strategy_status(b"<not xml") is None
      and cr.strategy_status(REAL_DB[:len(REAL_DB) // 2]) is None,
      "D4 a DOCTYPE / entity, broken XML or the real file cut in half: no verdict")

reset()
clear_ctpro()
watch_route()
put(0)
CLOCK[0] += 100
put(-1)
write_db(REAL_DB)
new = cr.check_disabled("capital")
check([(n["root"], n["note"], n["by"], n["target"]) for n in new] == [("TMF", "連續下單", "db", -1)]
      and len(audits("ctpro_disabled")) == 1,
      f"D5 the real UserStrategy: Blave_TMF reported with its note and Blave's last target ({new})")
check(cr.check_disabled("capital") == [] and len(audits("ctpro_disabled")) == 1,
      "D6 …once per time off (the next poll reports nothing)")
write_db(db_bytes(tmf_on=True, note=""))
check(cr.check_disabled("capital") == [] and not audits("ctpro_enabled") and "Blave_TMF" in cr.off_names(),
      "D7a UserStrategy says on but CTPro has not read the file since: not ended (Status alone is no proof)")
ctpro_reads_again()
check(cr.check_disabled("capital") == [] and len(audits("ctpro_enabled")) == 1, "D7 on and read again: ended, audited")
write_db(REAL_DB)
check([n["root"] for n in cr.check_disabled("capital")] == ["TMF"], "D8 off a second time: reported again")
write_log(log_bytes([READ, OFF]))
d_, r_, _ = cr._scan_log(log_path(), 0)
write_log(log_bytes([OFF, READ]))
d2_, r2_, _ = cr._scan_log(log_path(), 0)
check(d_ == {"Blave_TMF"} and r_ == set() and d2_ == {"Blave_TMF"} and r2_ == {"Blave_TMF"},
      f"D7b a read logged before the 停用 line is not after it; one after it is ({r_}, {r2_})")
RESTORE = OFF.replace("連續下單啟動防呆機制 - 停用策略: Blave_TMF".encode("utf-8"), "手動恢復異常狀態，策略:Blave_TMF，備註:連續下單".encode("utf-8"))
write_log(log_bytes([OFF, RESTORE, READ]))
d3_, r3_, _ = cr._scan_log(log_path(), 0)
check(RESTORE != OFF and d3_ == {"Blave_TMF"} and r3_ == {"Blave_TMF"},
      f"D7c the vendor's way back (12-14 ctpro-test): its 「手動恢復異常狀態」 line is no switch-off, the read after it counts ({d3_}, {r3_})")
os.remove(log_path())

reset()
clear_ctpro()
watch_route()
write_log(log_bytes(LOG_RECS[:OFF_AT]))
check(cr.check_disabled("capital") == [],
      "D9 the real log up to the 停用 entry (its reads, orders and the oscillation warning): nothing")
write_log(REAL_LOG)
new = cr.check_disabled("capital")
check([(n["root"], n["by"]) for n in new] == [("TMF", "log")],
      f"D10 no UserStrategy: CTPro rewrites the log with 「停用策略: Blave_TMF」 in it — reported ({new})")
check(cr.check_disabled("capital") == [] and not audits("ctpro_enabled")
      and "Blave_TMF" in cr._load_state()["_watch"]["off"],
      "D11 …once (the log is read from where it stopped); with no UserStrategy it stays off, not ended")
write_db(db_bytes(tmf_on=True, note=""))
ctpro_reads_again()
check(cr.check_disabled("capital") == [] and len(audits("ctpro_enabled")) == 1,
      "D12 UserStrategy shows it on and CTPro reads it again: ended")
write_log(REAL_LOG[:-len(LOG_TAIL)] + OFF + LOG_TAIL)
check(cr.check_disabled("capital") == [], "D13 UserStrategy on, a new 停用 entry in the log: UserStrategy wins")

reset()
clear_ctpro()
watch_route()
write_db(REAL_DB)
write_log(REAL_LOG)
check([(n["root"], n["by"]) for n in cr.check_disabled("capital")] == [("TMF", "db")],
      "D13b both real files: one report, UserStrategy's")

reset()
clear_ctpro()
watch_route()
recs = [READ, OFF.replace(b"Blave_TMF<", b"Blave_TMFX<"), OFF.replace(b"Blave_TMF<", b"Other_TMF<")]
write_log(log_bytes(recs))
check(cr.check_disabled("capital") == [], "D14 another strategy's name (or a longer one): nothing")
mxf = OFF.replace(b"Blave_TMF<", b"Blave_MXF<")
cut = mxf.index("停用策略".encode()) + 10
write_log(log_bytes(recs)[:-len(LOG_TAIL)] + mxf[:cut])   # CTPro caught mid-rewrite
check(cr.check_disabled("capital") == [], "D15 an entry whose line has no end yet is left for the next read")
write_log(log_bytes(recs + [mxf]))
check([n["root"] for n in cr.check_disabled("capital")] == ["MXF"], "D16 …and read once it ends")

for codec in ("utf-16", "cp950"):
    reset()
    clear_ctpro()
    watch_route()
    text = log_bytes([READ] * 3 + [OFF.replace(b"Blave_TMF<", b"Blave_TXF<")]).decode("utf-8")
    if codec == "utf-16":
        raw = b"\xff\xfe" + text.encode("utf-16-le")
    else:
        raw = text.replace('standalone="yes"', 'encoding="big5" standalone="yes"').encode("cp950", "replace")
    write_log(raw)
    check([n["root"] for n in cr.check_disabled("capital")] == ["TXF"], f"D17 tolerance: a {codec} log reads the same")

reset()
clear_ctpro()
watch_route()
yesterday = log_path()
write_log(log_bytes(LOG_RECS[:OFF_AT]), path=yesterday)
cr.check_disabled("capital")
write_log(REAL_LOG, path=yesterday)
CLOCK[0] += 86400
write_log(log_bytes([READ]))
check([n["root"] for n in cr.check_disabled("capital")] == ["TMF"],
      "D18 past midnight: the rest of yesterday's log is read before today's")

reset()
clear_ctpro()
write_db(REAL_DB)
write_log(REAL_LOG)
before = os.stat(DB).st_mtime_ns, open(DB, "rb").read(), open(log_path(), "rb").read()
watch_route()
cr.check_disabled("capital")
check((os.stat(DB).st_mtime_ns, open(DB, "rb").read(), open(log_path(), "rb").read()) == before
      and sorted(os.listdir(os.path.join(HOME, "DB"))) == ["UserStrategy"]
      and sorted(os.listdir(LOGS)) == [os.path.basename(log_path())],
      "D19 CTPro's files are only read: same bytes, same mtime, nothing added beside them")

cr.LOG_MAX_READ = 500   # Blave started long after CTPro: more new log than one read takes
assert len(OFF) + len(LOG_TAIL) < cr.LOG_MAX_READ < len(WARN) + len(OFF)
for cut in range(len(WARN)):   # the skip lands at every byte of the warning entry, inside characters too
    reset()
    clear_ctpro()
    watch_route()
    write_log(log_bytes(LOG_RECS[:OFF_AT - 1] + [WARN] * 20)[:-len(LOG_TAIL)] + b" " * cut + OFF + LOG_TAIL)
    hit = [n["root"] for n in cr.check_disabled("capital")]
    if hit != ["TMF"]:
        break
cr.LOG_MAX_READ = 1 << 20
check(hit == ["TMF"], f"D27 a read that skips ahead starts at a whole line: the real 停用 entry after it is read "
                      f"({hit}, skip at byte {cut})")

reset()
clear_ctpro()
watch_route()
write_log(log_bytes(LOG_RECS[:OFF_AT]))
cr.check_disabled("capital")
write_log(log_bytes([READ, OFF]))   # a new file under the same name, shorter than where the read stopped
check([n["root"] for n in cr.check_disabled("capital")] == ["TMF"],
      "D28 the log replaced by a shorter one: read from its start, the 停用 entry in it found")

real_read_db = cr._read_db
touched = []
cr._read_db = lambda p: touched.append(p) or real_read_db(p)
reset()
unroute()
check(cr.check_disabled("capital") == [] and not touched and not os.path.exists(cr.STATE_PATH),
      "D20 the switch off (no route file): nothing read, nothing recorded")
route("president", ctpro_user_strategy=DB, ctpro_log_dir=LOGS)
check(cr.check_disabled("capital") == [] and not touched, "D21 another venue routed: nothing read for this one")
watch_route()
cr.B_READY = False
check(cr.check_disabled("capital") == [] and not touched, "D22 B_READY False: nothing read")
cr.B_READY = True
cr._read_db = real_read_db

reset()
clear_ctpro()
route()   # no paths in the route: CTPro's default install folder
check(cr.USER_STRATEGY_PATH == r"C:\Program Files\CTPro\DB\UserStrategy" and cr.LOG_DIR == r"C:\Program Files\CTPro\Log",
      "D23 the default paths are T5's")
seen = []
cr._read_db = lambda p: seen.append(p) or None
cr.check_disabled("capital")
watch_route()
cr.check_disabled("capital")
cr._read_db = real_read_db
check(seen == [cr.USER_STRATEGY_PATH, DB], f"D24 the route's ctpro_user_strategy replaces the default ({seen})")

# the reconciler's row
reset()
clear_ctpro()
watch_route()
put(0)
CLOCK[0] += 100
put(2)
write_db(REAL_DB)
if os.path.exists("manager/order_errors.json"):
    os.remove("manager/order_errors.json")
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json")) if os.path.exists("manager/order_errors.json") else []
check(len(rows) == 1 and rows[0].get("kind") == "ctpro_lag" and rows[0].get("p1") is True
      and rows[0].get("why") == "ctpro_disabled" and rows[0].get("symbol") == "TMF" and rows[0].get("target") == 2
      and "Blave_TMF" in rows[0].get("error", "") and "連續下單" in rows[0].get("error", "")
      and rows[0].get("note") == "連續下單",
      f"D25 the reconciler's poll writes one ctpro_lag row, p1 at once, CTPro's reason as note ({rows})")
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json"))
check(len(rows) == 1 and not rows[0].get("released"), "D26 …and not again on the next poll, still not released")
real_state = open(cr.STATE_PATH, encoding="utf-8").read()
open(cr.STATE_PATH, "w", encoding="utf-8").write("{not json")
real_check = cr.check_disabled
cr.check_disabled = lambda venue: []
rc._ctpro_tamper_poll()
cr.check_disabled = real_check
open(cr.STATE_PATH, "w", encoding="utf-8").write(real_state)
rows = json.load(open("manager/order_errors.json"))
check(len(rows) == 1 and not rows[0].get("released"),
      f"D33 Blave's record unreadable: the off row is not released (that would end a P1 that still holds) ({rows})")
write_db(db_bytes(tmf_on=True, note=""))
ctpro_reads_again()
import importlib as _il  # noqa: E402
acct_mod = _il.import_module("lib.account_capital")
real_snap, real_env = acct_mod._SNAPSHOT, rc._read_env
rc._read_env = lambda: {}
acct_mod._SNAPSHOT = os.path.join(TMP, "state", "capital_snapshot_test.json")


def snapshot(lots, began, with_start=True):
    """The 群益 worker's snapshot (lib/account_capital reads it): TMF lots, its read began at `began` (real clock)."""
    if lots is None:
        if os.path.exists(acct_mod._SNAPSHOT):
            os.remove(acct_mod._SNAPSHOT)
        return
    pos = [{"symbol": "TM2701", "side": "buy" if lots > 0 else "sell", "lots": abs(lots)}] if lots else []
    doc = {"ok": True, "read_at": time.time(), "positions": pos}
    if with_start:
        doc["query_started_at"] = began
    json.dump(doc, open(acct_mod._SNAPSHOT, "w"))


AFTER = cr.GRACE_S + 30   # a snapshot read this long after now: after the recovery, and the file's target older than the grace


def shorts():
    return [r for r in json.load(open("manager/order_errors.json")) if r.get("why") == "recovered_short"]


saved = open("manager/order_errors.json").read()
snapshot(1, time.time() + 600)   # even a snapshot that looks new: the recovery's own poll judges nothing
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json"))
check(len(rows) == 1 and rows[0].get("released") is True and not rows[0].get("short_checked") and not shorts(),
      f"D43 back on: the off row ends (released_at = the recovery); nothing judged in the same poll ({rows})")
snapshot(None, 0)
rc._ctpro_tamper_poll()
check(not shorts() and not json.load(open("manager/order_errors.json"))[0].get("short_checked"),
      "D44 the next poll cannot read the account (no snapshot): nothing decided, still pending")
snapshot(1, time.time() - 30)
rc._ctpro_tamper_poll()
check(not shorts() and not json.load(open("manager/order_errors.json"))[0].get("short_checked"),
      "D44b a snapshot whose read began before the recovery (the worker reads every 60 s): not judged, it may miss "
      "an order CTPro sent on the way back (code-auditor R7)")
snapshot(1, time.time() + AFTER, with_start=False)
rc._ctpro_tamper_poll()
check(not shorts(), "D44c a 群益 snapshot without its query start (worker older than this lib; read_at only): not judged (S14)")
st0 = json.load(open(cr.STATE_PATH))
fresh = dict(st0, TMF=dict(st0["TMF"], at=time.time() + AFTER - 5))
json.dump(fresh, open(cr.STATE_PATH, "w"))
snapshot(1, time.time() + AFTER)
rc._ctpro_tamper_poll()
check(not shorts(), "D44d the file's target written within the grace before the snapshot's read (a bar just closed): not judged (S12)")
json.dump(st0, open(cr.STATE_PATH, "w"))
snapshot(1, time.time() + AFTER)
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json"))
short = shorts()
check(len(short) == 1 and short[0].get("kind") == "ctpro_lag" and short[0].get("p1") is True and short[0].get("held") == 1
      and short[0].get("target") == 2 and not short[0].get("released") and not short[0].get("again") and rows[0].get("short_checked") is True,
      f"D45 the first snapshot read after the recovery: 1 lot short of the file → ctpro_lag P1, why recovered_short; the off row "
      f"marked short_checked on disk (code-auditor R8: a restarted reconciler would find it pending, not lose it) ({rows})")
check("按「補」，按確定前看「補單口數」對不對" in (short[0].get("error") or short[0].get("msg") or json.dumps(short[0], ensure_ascii=False)),
      f"D45b target not 0: the row tells to press 「補」 and check 「補單口數」 (補／清 12-14) ({short[0]})")
_rsrc = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read()
check(re.search(r'way = \("CTPro 帳戶區的「庫存」跟帳上一樣，才在那一列按「清」（清倉欄），不一樣就改回 Blave 直接送單。" if target == 0 else', _rsrc) is not None,
      "D45c target 0: the row tells to press the account area's 「清」 (清倉欄) instead of 「補」, only when CTPro's 庫存 matches the "
      "account, else switch back (ctpro-check6 12-20)")
rc._ctpro_tamper_poll()
check(len(shorts()) == 1, "D46 …once")
rows = json.load(open("manager/order_errors.json"))
rows[0]["short_checked"] = False
json.dump(rows, open("manager/order_errors.json", "w"))
rc._ctpro_tamper_poll()
check(len(shorts()) == 1, "D46b judged again while one is open: no second row for the same product")
snapshot(2, float(shorts()[0]["since"]) - 1)
rc._ctpro_tamper_poll()
check(not shorts()[0].get("released"), "D47a the file's lots on a snapshot read before the row was written: not ended yet")
snapshot(2, time.time() + AFTER + 2)
rc._ctpro_tamper_poll()
short = shorts()
check(len(short) == 1 and short[0].get("released") is True and not short[0].get("ended"),
      f"D47 a snapshot read after it shows the file's lots: the row ends (已跟上) ({short})")
snapshot(1, time.time() + AFTER + 3)
rc._ctpro_tamper_poll()
check(len(shorts()) == 1, "D47b a later difference is no recovery's: no new recovered_short row (this branch has no other lag writer yet)")
open("manager/order_errors.json", "w").write(saved)
snapshot(2, time.time() + AFTER + 4)
rc._ctpro_tamper_poll()
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json"))
check(len(rows) == 1 and rows[0].get("released") is True and rows[0].get("released_at") and rows[0].get("filled") is False
      and rows[0].get("short_checked") is True and not shorts(),
      f"D31 on again in CTPro, the account at the file's lots: the row is released, nothing filled, no lag row ({rows})")
before_d48 = json.dumps(rows)
rows.append({"ts": "2026-12-14T00:00:00", "symbol": "TMF", "exchange": "capital", "kind": "ctpro_lag", "p1": True,
             "why": "recovered_short", "held": 1, "target": 2, "since": 1, "error": "x"})
json.dump(rows, open("manager/order_errors.json", "w"))
route("capital", on=False, ctpro_user_strategy=DB, ctpro_log_dir=LOGS)
rc._ctpro_tamper_poll()
short = shorts()
check(short and short[0].get("released") is True and short[0].get("ended") == "route_off",
      f"D48 the route turned off: an open recovered_short row ends too (route_off) ({short})")
watch_route()
open("manager/order_errors.json", "w").write(before_d48)
# P6: 改回 then handed to CTPro again — the old switch-off row ended route_off is no recovery
rows = json.load(open("manager/order_errors.json"))
rows[0]["ended"] = "route_off"
rows[0].pop("short_checked", None)
json.dump(rows, open("manager/order_errors.json", "w"))
snapshot(1, time.time() + AFTER + 5)
rc._ctpro_tamper_poll()
rc._ctpro_tamper_poll()
check(not shorts() and not json.load(open("manager/order_errors.json"))[0].get("short_checked"),
      "D48b a switch-off row ended route_off (改回, then CTPro again): no recovery judged on it (P6)")
open("manager/order_errors.json", "w").write(before_d48)
acct_mod._SNAPSHOT, rc._read_env = real_snap, real_env
sweeps = []
real_end = rc._ctpro_end_off_rows
rc._ctpro_end_off_rows = lambda *a: sweeps.append(a[1])
unroute()
rc._ctpro_tamper_poll()
rc._ctpro_tamper_poll()
rc._ctpro_tamper_poll()
n1 = len(sweeps)
watch_route()
rc._ctpro_tamper_poll()
unroute()
rc._ctpro_tamper_poll()
rc._ctpro_tamper_poll()
rc._ctpro_end_off_rows = real_end
check(n1 == 1 and sweeps.count(None) == 2,
      f"D49 no route: the leftover sweep runs once, again only after a route disappears — not every 5 s (C8, S11) ({sweeps})")
watch_route()
write_db(REAL_DB)
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json"))
check(len(rows) == 2 and rows[0].get("released") is True and not rows[1].get("released"),
      f"D32 off again: a new row, the released one stays released ({rows})")
check(rows[1].get("by") in ("db", "log"), f"D34 the row says where Blave saw it (db / log) ({rows[1]})")
route("capital", on=False, ctpro_user_strategy=DB, ctpro_log_dir=LOGS)
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json"))
check(rows[1].get("released") is True and rows[1].get("filled") is False and rows[1].get("ended") == "route_off"
      and "ended" not in rows[0],
      f"D35 the route turned off (Blave no longer sends through CTPro): the off row is released ({rows})")
watch_route()
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json"))
live = [r for r in rows if r.get("why") == "ctpro_disabled" and not r.get("released")]
check(len(live) == 1 and live[0].get("again") is True and live[0].get("symbol") == "TMF" and live[0].get("note") == "連續下單",
      f"D36 the route on again, CTPro still has it off: the row is written again (again: the desktop does not notify twice) ({rows})")
rc._ctpro_tamper_poll()
check(len([r for r in json.load(open("manager/order_errors.json")) if r.get("why") == "ctpro_disabled" and not r.get("released")]) == 1,
      "D37 …once, not every poll")
from lib import portfolio as pf2  # noqa: E402
for i in range(6):
    pf2._record_order_error("MXF", "capital", f"close-all: MXF 沒平 {i}", extra={"kind": "manual_close_required", "symbols": "MXF"})
rows = json.load(open("manager/order_errors.json"))
check(len(rows) <= 5 and [r for r in rows if r.get("why") == "ctpro_disabled" and not r.get("released")],
      f"D38 six other rows after it: the off row that still holds is not pushed out of the 5 ({[r.get('kind') for r in rows]})")
rows = [r for r in rows if not (r.get("why") == "ctpro_disabled")]
json.dump(rows, open("manager/order_errors.json", "w"))
rc._ctpro_tamper_poll()
check([r for r in json.load(open("manager/order_errors.json")) if r.get("why") == "ctpro_disabled" and not r.get("released")],
      "D39 the off row gone anyway (an older lib pushed it out): the next poll writes it again")
rows = json.load(open("manager/order_errors.json"))
rows.append({"ts": "2026-12-14T00:00:00", "symbol": "MXF", "exchange": "capital", "kind": "ctpro_off", "error": "x"})
json.dump(rows, open("manager/order_errors.json", "w"))
route("president", ctpro_user_strategy=DB, ctpro_log_dir=LOGS)
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json"))
check(all(r.get("released") is True and r.get("ended") == "route_off" for r in rows if r.get("exchange") == "capital"
          and (r.get("why") == "ctpro_disabled" or r.get("kind") == "ctpro_off")),
      f"D40 the route moved to another broker: the old broker's off rows end (route_off), kind ctpro_off too ({rows})")
watch_route()
rc._ctpro_tamper_poll()
unroute()
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json"))
check(not [r for r in rows if r.get("why") == "ctpro_disabled" and not r.get("released")],
      f"D41 no route at all (unbound): no off row is left unreleased ({rows})")
watch_route()
real_state = open(cr.STATE_PATH, encoding="utf-8").read()
open(cr.STATE_PATH, "w", encoding="utf-8").write("[1, 2]")
try:
    cr.off_names()
    m1 = False
except ValueError:
    m1 = True
open(cr.STATE_PATH, "w", encoding="utf-8").write(real_state)
check(m1, "D42 the record is JSON but not an object: off_names raises (never 'all back on')")

# CTPro holding its log while it rewrites it: every read of it goes through read_retry
from lib import winreplace  # noqa: E402
real_bytes, real_delays, real_wsleep = cr._read_bytes, winreplace.REPLACE_RETRY_DELAYS, winreplace.time.sleep
winreplace.REPLACE_RETRY_DELAYS = (0.05, 0.1)   # Windows' retry (empty on this OS)
winreplace.time.sleep = lambda s: None
for label, held_part in (("D29 the codec read", (0, 200)), ("D30 the new lines' read", None)):
    reset()
    clear_ctpro()
    watch_route()
    write_log(REAL_LOG)
    held = []

    def held_once(path, start=0, end=None):
        part = (start, end)
        if path.startswith(LOGS) and not held and (part == held_part or (held_part is None and part != (0, 200))):
            held.append(part)
            raise PermissionError(13, "held by CTPro")
        return real_bytes(path, start, end)

    cr._read_bytes = held_once
    hit = [n["root"] for n in cr.check_disabled("capital")]
    cr._read_bytes = real_bytes
    check(held and hit == ["TMF"], f"{label} of the log held once (PermissionError): retried, the 停用 entry read ({held}, {hit})")
winreplace.REPLACE_RETRY_DELAYS, winreplace.time.sleep = real_delays, real_wsleep

# a close CTPro will not send: the strategy is switched off
reset()
clear_ctpro()
watch_route()
msg, extra = cr.close_row("TMF", 2, "close-all")
check(extra.get("reason") == "ctpro_lag" and cr.CHECK_WORDS in msg and "停用" in cr.CHECK_WORDS
      and extra.get("exits") == ["recheck", "direct"],
      f"X1 not known off: the lag row, its checks now include the strategy not switched off ({msg})")
check(cr.CHECK_WORDS.endswith("、帳戶區的「庫存」跟帳上一樣（對不上就別按「補」或「清」）") and "口數一樣" not in cr.CHECK_WORDS,
      "X1b the sixth check (Wei: A): CTPro's own 庫存 against the account — when CTPro misreads it the other five look "
      "fine — and not to press 補 or 清 on a wrong 庫存")
for src, lots in (("close_symbol", -100), ("close-all", None)):
    msg, _ = cr.close_row("TMF", lots, src)
    check(len(msg) <= 200 and cr.CHECK_WORDS in msg and msg.endswith("再按「改由 Blave 直接平」。"),
          f"X1c ({src}, {lots}) the close row with six checks still fits the 200-character cut, its way out kept ({len(msg)})")
write_db(REAL_DB)
cr.check_disabled("capital")
msg, extra = cr.close_row("TMF", 2, "close-all")
check(extra.get("reason") == "ctpro_disabled" and "Blave_TMF" in msg and "（連續下單）" in msg
      and "請聯繫我們" not in msg and "救不回" not in msg and "「改由 Blave 直接平」" in msg
      and cr.CHECK_WORDS not in msg and "〔" not in msg and extra.get("exits") == ["recheck", "direct"]
      and "先在 CTPro 關掉「交易進行中」，再按「改由 Blave 直接平」" in msg,
      f"X2 CTPro switched it off: the row says so (not the five checks), both ways out kept, the direct close "
      f"only after CTPro's trading switch is off (once the strategy is back, CTPro would trade its old -1) ({msg})")
check(cr.DISABLED_CLOSE_WORDS == ("CTPro 已停用 {name}{why}，不會照 Blave 寫的 0 送單。"
                                  "要現在平，先在 CTPro 關掉「交易進行中」，再按「改由 Blave 直接平」。")
      and "待補" not in cr.DISABLED_CLOSE_WORDS and "處理後按「重新檢查」" not in cr.DISABLED_CLOSE_WORDS,
      "X6 the close sentence (D2 e2 必改 2): the vendor's way back is on the desktop's box; here only the sure way out, "
      "with CTPro's own word 「交易進行中」")
cr.market_shut = lambda: True
msg2, extra2 = cr.close_row("TMF", 2, "close-all")
cr.market_shut = lambda: False
check(extra2.get("reason") == "ctpro_disabled", "X3 …after hours too: waiting for the open would not help")
msg3, extra3 = cr.close_row("MXF", 1, "close-all")
check(extra3.get("reason") == "ctpro_lag", "X4 another product, not off: the lag row")
write_db(db_bytes(tmf_on=True, note=""))
ctpro_reads_again()
cr.check_disabled("capital")
check(cr.close_row("TMF", 2, "close-all")[1].get("reason") == "ctpro_lag", "X5 on again in UserStrategy and read again: the lag row")

# ── L: CTPro 沒跟上 (spec §5.5; review-e3 R11 必改 3): past the grace P2, 10 open-market minutes P1, released when caught up
def lag_rows():
    try:
        return [r for r in json.load(open("manager/order_errors.json")) if r.get("why") == "lag"]
    except FileNotFoundError:
        return []


# the account snapshot and the env stay fakes in this section too (D-section restored the real ones above): the real
# path is relative — on a clean checkout it would write the repo's own state/ (code-auditor round 9 R18)
acct_mod._SNAPSHOT, rc._read_env = os.path.join(TMP, "state", "capital_snapshot_test.json"), (lambda: {})
_ls0, _ms0 = cr._load_state, cr.market_shut
T0 = time.time()
LST = {"TMF": {"target": 2, "at": T0 - 500}}
cr._load_state = lambda: LST
cr.market_shut = lambda: False
if os.path.exists("manager/order_errors.json"):
    os.remove("manager/order_errors.json")
rc._CTPRO_LAG.clear()
tick = [T0]


def lagpoll(lots, began, step=11.0, on=True):
    tick[0] += step
    snapshot(lots, began)
    rc._ctpro_lag_check(cr, "capital", on, now=tick[0])


lagpoll(1, T0 - 600)
check(not lag_rows(), "L1 a snapshot whose read began before the target was a grace old: nothing written")
lagpoll(1, T0)
lr = lag_rows()
check(len(lr) == 1 and lr[0].get("p1") is False and lr[0].get("target") == 2 and lr[0].get("held") == 1 and lr[0].get("kind") == "ctpro_lag"
      and "Blave_TMF" in lr[0].get("error", "") and cr.CHECK_WORDS in lr[0].get("error", ""),
      f"L2 the target in the file a grace before the read, the account still 1 of 2, market open: one P2 row ({lr})")
lagpoll(1, T0 + 5, step=4)
check(len(lag_rows()) == 1, "L3 polled again within 10 s: the account is not read again, no new row")
for i in range(1, 9):
    lagpoll(1, T0 + 60 * i)
check(len(lag_rows()) == 1 and not any(r.get("p1") for r in lag_rows()), "L4 eight minutes behind: still the one P2 row, no P1 yet")
cr.market_shut = lambda: True
for i in range(9, 20):
    lagpoll(1, T0 + 60 * i)
cr.market_shut = lambda: False
check(not any(r.get("p1") for r in lag_rows()), "L5 the market shut: the minutes after the close are not counted (no P1)")
lagpoll(1, T0 + 60 * 20)            # re-opened: the clock restarts its step here
lagpoll(1, T0 + 60 * 21)
check(not any(r.get("p1") for r in lag_rows()), "L5b back open: 9 counted minutes, still no P1")
lagpoll(1, T0 + 60 * 22 + 30)
lr = lag_rows()
check(sum(1 for r in lr if r.get("p1")) == 1 and sum(1 for r in lr if not r.get("p1")) == 1,
      f"L6 ten open-market minutes behind in the same segment: one P1 row, the P2 kept ({lr})")
p1e = next((r.get("error", "") for r in lr if r.get("p1")), "")
check(cr.CHECK_WORDS in p1e and p1e.endswith("，或改回 Blave 直接送單。"),
      f"L6b the P1 sentence keeps all six checks and its way out under the 200-character cut ({p1e})")
lagpoll(1, T0 + 60 * 24)
check(sum(1 for r in lag_rows() if r.get("p1")) == 1, "L7 …and no second P1")
rc._CTPRO_LAG.clear()               # a restarted reconciler: its rows found on disk, not written again
lagpoll(1, T0 + 60 * 25)
check(len(lag_rows()) == 2, "L8 a restarted reconciler finds the rows on disk: nothing written again")
lagpoll(2, T0 + 60 * 26)
lr = lag_rows()
check(len(lr) == 2 and all(r.get("released") is True and r.get("filled") is True for r in lr),
      f"L9 the account at the target on a later snapshot: both rows released (已跟上) ({lr})")
os.remove("manager/order_errors.json")
rc._CTPRO_LAG.clear()
LST["TMF"] = {"target": 3, "at": T0 + 60 * 26}
lagpoll(2, T0 + 60 * 26 + 30)
check(not lag_rows(), "L10 a new target written less than a grace before the read: not judged yet")
lagpoll(2, T0 + 60 * 28)
lr = lag_rows()
check(len(lr) == 1 and lr[0].get("target") == 3, f"L11 …a grace later: P2 for the new target ({lr})")
LST["TMF"] = {"target": 4, "at": T0 + 60 * 28 + 1}
lagpoll(2, T0 + 60 * 28 + 20)
lr = lag_rows()
check(lr and lr[0].get("released") is True and lr[0].get("ended") == "retarget",
      f"L12 Blave wrote another target: the old segment's row ends (retarget), not 已跟上 ({lr})")
os.remove("manager/order_errors.json")
rc._CTPRO_LAG.clear()
LST["TMF"] = {"target": 2, "at": T0}
from lib.portfolio import _record_order_error as _roe  # noqa: E402
_roe("TMF", "capital", "x", extra={"kind": "ctpro_lag", "why": "ctpro_disabled", "p1": True, "target": 2})
lagpoll(1, T0 + 60 * 30)
check(not lag_rows(), "L13 CTPro switched the product off (an open 停用 row): not judged as 沒跟上 (停用 > 沒跟上)")
os.remove("manager/order_errors.json")
_roe("TMF", "capital", "x", extra={"kind": "ctpro_lag", "why": "recovered_short", "p1": True, "target": 2})
lagpoll(1, T0 + 60 * 31)
check(not lag_rows(), "L14 an open recovered_short row: not judged as 沒跟上 either (恢復後對不上 > 沒跟上)")
os.remove("manager/order_errors.json")
lagpoll(1, T0 + 60 * 32)
check(len(lag_rows()) == 1, "L15 nothing else open: P2")
lagpoll(1, T0 + 60 * 33, on=False)
lr = lag_rows()
check(lr and lr[0].get("released") is True and lr[0].get("ended") == "route_off", f"L16 the route off: the row ends (route_off) ({lr})")
os.path.exists("manager/order_errors.json") and os.remove("manager/order_errors.json")
rc._CTPRO_LAG.clear()
lagpoll(1, T0 + 60 * 40)
lagpoll(1, T0 + 60 * 70)            # the machine slept 30 minutes between two snapshots
check(len(lag_rows()) == 1 and not any(r.get("p1") for r in lag_rows()),
      "L16b a 30-minute gap between two snapshots (asleep) counts one step at most: no P1")
snapshot(1, T0 + 60 * 34, with_start=False)
os.remove("manager/order_errors.json")
rc._CTPRO_LAG.clear()
tick[0] += 11
rc._ctpro_lag_check(cr, "capital", True, now=tick[0])
check(not lag_rows(), "L17 a snapshot without the worker's query start: nothing judged (S14)")
# U4 / S30: an open write_failed row → not judged, and a P2 written before it ends (superseded)
os.path.exists("manager/order_errors.json") and os.remove("manager/order_errors.json")
rc._CTPRO_LAG.clear()
LST["TMF"] = {"target": 2, "at": T0}
lagpoll(1, T0 + 60 * 79)
check(not lag_rows(), "L19a the first read off the file, the target old: no P2 until the account has read off for ODD_MIN_S "
                      "(a roll at a time no window knows reads off once — spec §5.4 (e))")
lagpoll(1, T0 + 60 * 80)
check(len(lag_rows()) == 1 and not lag_rows()[0].get("released"), "L19 P2 written")
_roe("TMF", "capital", "x", extra={"kind": "ctpro_lag", "why": "write_failed", "p1": False, "target": 2})
lagpoll(1, T0 + 60 * 81)
lr = lag_rows()
check(len(lr) == 1 and lr[0].get("released") is True and lr[0].get("ended") == "superseded",
      f"L20 a write_failed row now open: not judged as 沒跟上, the earlier P2 ends superseded (audit round 9 U4, S30) ({lr})")
for i in range(82, 100):
    lagpoll(1, T0 + 60 * i)
check(len(lag_rows()) == 1 and not any(r.get("p1") for r in lag_rows()), "L21 …and nothing more while it stays open (no P2, no P1)")
# S31: the 0 written by a close (〔關閉部位〕, 全部平倉, 解除連接) is not a strategy target
os.remove("manager/order_errors.json")
rc._CTPRO_LAG.clear()
C0 = T0 + 60 * 100
LST["TMF"] = {"target": 0, "at": C0, "source": "close_symbol"}
for k in range(2, 5):
    lagpoll(1, C0 + 60 * k)          # 2–4 minutes after the close wrote its 0
check(not lag_rows(), "L22 a close's 0 (source close_symbol), the account still 1 during the close's own 300 s: no 沒跟上 row (S31)")
LST["TMF"] = {"target": 0, "at": C0, "source": "flatten"}
lagpoll(1, C0 + 60 * 4 + 30)
check(not lag_rows(), "L22b …nor a 全部平倉's 0 (source flatten)")
lagpoll(1, C0 + 60 * 6)
lr = lag_rows()
check(len(lr) == 1 and lr[0].get("target") == 0 and lr[0].get("p1") is False,
      f"L22c the close's 0 still not reached past 300 s: judged as any target — P2 (audit S33) ({lr})")
# R19 (Wei 12-14): the strategy changes its target every 3 minutes, CTPro sends nothing — the open-market count carries on
os.path.exists("manager/order_errors.json") and os.remove("manager/order_errors.json")
rc._CTPRO_LAG.clear()
B = T0 + 60 * 200
for i in range(0, 16):
    if i % 3 == 0:
        LST["TMF"] = {"target": 2 + i // 3, "at": B + 60 * i - 1, "source": "reconciler"}
    lagpoll(1, B + 60 * i)
lr = lag_rows()
p1 = [r for r in lr if r.get("p1")]
check(len(p1) == 1, f"L23 targets every 3 minutes, CTPro never fills: open-market time behind carries across targets → one P1 (R19) ({[(r.get('target'), r.get('p1'), r.get('ended')) for r in lr]})")
check(all(r.get("ended") == "retarget" for r in lr) and len({r.get("target") for r in lr if not r.get("p1")}) >= 3,
      "L24 each new target: its own P2 after its own grace, the old one ended retarget (the last target is still inside its grace)")
LST["TMF"] = {"target": 7, "at": B + 60 * 16, "source": "reconciler"}
lagpoll(7, B + 60 * 18)
rc_seg = rc._CTPRO_LAG.get("TMF")
check(rc_seg is None, "L25 the account at the target once: the count starts over")
cr._load_state, cr.market_shut = _ls0, _ms0
acct_mod._SNAPSHOT, rc._read_env = real_snap, real_env
check("_ctpro_lag_check(ctpro_route, venue, on)" in open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read(),
      "L18 the poll runs the lag check after the recovery check")

print(f"\ncheck_ctpro_t5: {red} FAILED" if red else "\ncheck_ctpro_t5: all ok")
sys.exit(1 if red else 0)
