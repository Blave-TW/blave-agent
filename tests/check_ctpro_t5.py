"""CTPro T5 (12-11, CTPro v4.1.83): what lib/ctpro_route does about CTPro's anti-churn guard.

Measured: CTPro reads each signal file about once a second (values written in between are never seen);
once a strategy's position changed 3 times inside 30 s it logs 「連續下單啟動防呆機制 - 停用策略: <name>」,
sets UserStrategy 狀態Status=false / 狀態備註=連續下單 and follows that file no more, the close to 0
included. Its notice goes away on one click.

  H  the throttle: the measured sequence (2 / -1 every 0.3 s, last 0) lands at most CHURN_MAX changes
     per window; a CTPro that reads every second and disables on its 3rd change inside 30 s never
     trips on any sequence the writer is handed; the last target always lands (deferred, never
     dropped); a close is never the one stuck behind two entries; MIN_GAP_S over CTPro's read
  U  a user close (flatten / close_symbol) waits for its turn outside the product's lock and lands
  D  UserStrategy (the primary) / today's log say a Blave strategy is off: reported once per time off,
     audited, a ctpro_lag P1 row from the reconciler; on again in UserStrategy ends it; read only;
     nothing read while the route is off
  K  GRACE_S still covers a missed read and the follow time T5 measured

The XML around the measured field names and message is not measured (待確認 against a copy of the real
files): the fixtures carry the measured text verbatim inside two plausible shapes.
No network, no broker, no Windows. Run: cd blave-agent && python3 tests/check_ctpro_t5.py
"""
import json
import os
import random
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

from lib import ctpro_route as cr  # noqa: E402
from lib import guard  # noqa: E402

cr.ROUTE_PATH = os.path.join(TMP, "credentials", "ctpro_route.json")
cr.STATE_PATH = os.path.join(TMP, "state", "ctpro_signal.json")
cr.LOCK_DIR = os.path.join(TMP, "state")
cr.B_READY = True
cr.market_shut = lambda: False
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

    def run_to(self, t):
        while self.next_read <= t:
            if not self.off:
                v = in_file()
                if v is not None and v != self.seen:
                    if self.seen is not None:
                        self.changes.append(self.next_read)
                        recent = [c for c in self.changes if self.next_read - c < 30]
                        if len(recent) >= 3:
                            self.off = True
                    self.seen = v
            self.next_read += random.uniform(0.49, 1.03)


def drive(targets, step):
    """The reconciler: each target at `step` s apart, then a round whenever a deferral comes due
    (manager/reconciler's main loop), CTPro reading all along. Returns (CTPro, rounds)."""
    ctp = CTPro()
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
check(r2.get("written") is False and not r2.get("deferred") and not row().get("deferred")
      and cr.deferred_dues() == [],
      f"H6 the target goes back to what the file says: the deferral is dropped, nothing written ({r2})")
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
pf.ledger_positions = lambda venue=None: {"TMF": {"side": "long", "size": 2.0, "qty": 2.0}}
pf.load_portfolio_config = lambda: {"amounts": {"s1": 2}, "exchanges": {"s1": "capital"}}
pf._strategy_key = lambda name: "TMF"
rc.load_portfolio_config = pf.load_portfolio_config
reset()
put(0)
CLOCK[0] += 100
put(2)
CLOCK[0] += 100
t0 = CLOCK[0]
rc._ctpro_place("capital", "TMF", -2, True)
rc._ctpro_place("capital", "TMF", -1, False)
d = row().get("deferred") or {}
check(in_file() == 0 and d.get("target") == -1 and abs(d.get("due", 0) - (t0 + cr.CHURN_WINDOW_S)) < 1e-6,
      f"H19 a flip: the close leg's 0 lands, the new side waits a full window ({d}) — flat that long (Wei to rule)")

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
# measured: the field names and values; the wrapper elements are a guess (待確認)
DB_ELEMENTS = """<?xml version="1.0" standalone="yes"?>
<NewDataSet>
  <UserStrategy>
    <Name>Blave_TMF</Name>
    <狀態Status>{tmf}</狀態Status>
    <狀態備註>{note}</狀態備註>
  </UserStrategy>
  <UserStrategy>
    <Name>Blave_TXF</Name>
    <狀態Status>true</狀態Status>
    <狀態備註 />
  </UserStrategy>
  <UserStrategy>
    <Name>MyOwn_TMF</Name>
    <狀態Status>false</狀態Status>
    <狀態備註>連續下單</狀態備註>
  </UserStrategy>
</NewDataSet>
"""
DB_ATTRS = """<?xml version="1.0" encoding="utf-8"?>
<Strategies><Item 策略="Blave_MXF" 狀態Status="False" 狀態備註="連續下單" /></Strategies>
"""
# measured message text (T5 log 20261211); the element around it is a guess (待確認)
LOG_READ = "<Log Time=\"08:40:53.450\" Type=\"策略\">策略[讀檔]:Blave_TMF，價格:0 ，部位:2</Log>\n"
LOG_WARN = ("<Log Time=\"08:40:55.492\" Type=\"異常\">偵測到策略【Blave_TMF】出現規律部位震盪。最近 30 秒內，"
            "部位在【2 ↔ -1】之間反覆切換，共 3 次變化，平均間隔約 0.8 秒</Log>\n")
LOG_OFF = "<Log Time=\"08:40:55.493\" Type=\"異常\">連續下單啟動防呆機制 - 停用策略: Blave_TMF</Log>\n"


def write_db(text, codec="utf-8"):
    with open(DB, "wb") as f:
        f.write(text.encode(codec))


def log_path(day=None):
    return os.path.join(LOGS, time.strftime("%Y%m%d", time.localtime(day or CLOCK[0])))


def append_log(text, codec="utf-8", path=None):
    p = path or log_path()
    new = not os.path.exists(p)
    with open(p, "ab") as f:
        if new and codec == "utf-16":
            f.write(b"\xff\xfe")
        f.write(text.encode("utf-16-le" if codec == "utf-16" else codec))


def clear_ctpro():
    for d in (os.path.join(HOME, "DB"), LOGS):
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))


def watch_route(venue="capital"):
    route(venue, ctpro_user_strategy=DB, ctpro_log_dir=LOGS)


st = cr.strategy_status(DB_ELEMENTS.format(tmf="false", note="連續下單").encode())
check(st == {"Blave_TMF": (False, "連續下單"), "Blave_TXF": (True, "")},
      f"D1 UserStrategy as child elements: Blave's names only, 狀態Status / 狀態備註 read ({st})")
st = cr.strategy_status(DB_ATTRS.encode("utf-8"))
check(st == {"Blave_MXF": (False, "連續下單")}, f"D2 …as attributes, False in any case ({st})")
check(cr.strategy_status(DB_ELEMENTS.format(tmf="false", note="連續下單").encode("utf-16")) is not None
      and cr.strategy_status(DB_ATTRS.replace("utf-8", "big5").encode("cp950")) == {"Blave_MXF": (False, "連續下單")},
      "D3 …UTF-16 with a BOM, Big5 by its declaration")
check(cr.strategy_status(b'<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>') is None
      and cr.strategy_status(b"<not xml") is None, "D4 a DOCTYPE / entity or broken XML: no verdict")

reset()
clear_ctpro()
watch_route()
put(0)
CLOCK[0] += 100
put(-1)
write_db(DB_ELEMENTS.format(tmf="false", note="連續下單"))
new = cr.check_disabled("capital")
check([(n["root"], n["note"], n["by"], n["target"]) for n in new] == [("TMF", "連續下單", "db", -1)]
      and len(audits("ctpro_disabled")) == 1,
      f"D5 UserStrategy 狀態Status=false for Blave_TMF: reported with its note and Blave's last target ({new})")
check(cr.check_disabled("capital") == [] and len(audits("ctpro_disabled")) == 1,
      "D6 …once per time off (the next poll reports nothing)")
write_db(DB_ELEMENTS.format(tmf="true", note=""))
check(cr.check_disabled("capital") == [] and len(audits("ctpro_enabled")) == 1, "D7 on again: ended, audited")
write_db(DB_ELEMENTS.format(tmf="false", note="連續下單"))
check([n["root"] for n in cr.check_disabled("capital")] == ["TMF"], "D8 off a second time: reported again")

reset()
clear_ctpro()
watch_route()
append_log(LOG_READ + LOG_WARN)
check(cr.check_disabled("capital") == [], "D9 the log's read lines and the oscillation warning alone: nothing")
append_log(LOG_OFF)
new = cr.check_disabled("capital")
check([(n["root"], n["by"]) for n in new] == [("TMF", "log")],
      f"D10 no UserStrategy: today's log 「連續下單啟動防呆機制 - 停用策略: Blave_TMF」 reports it ({new})")
check(cr.check_disabled("capital") == [], "D11 …once (the log is read from where it stopped)")
write_db(DB_ELEMENTS.format(tmf="true", note=""))
check(cr.check_disabled("capital") == [] and len(audits("ctpro_enabled")) == 1,
      "D12 UserStrategy shows it on: ended (UserStrategy decides)")
append_log(LOG_OFF.replace("55.493", "59.000"))
check(cr.check_disabled("capital") == [], "D13 UserStrategy on, a new log line says off: UserStrategy wins")

reset()
clear_ctpro()
watch_route()
append_log(LOG_READ + "<Log Type=\"異常\">連續下單啟動防呆機制 - 停用策略: Blave_TMFX</Log>\n"
           + "<Log Type=\"異常\">連續下單啟動防呆機制 - 停用策略: Other_TMF</Log>\n")
check(cr.check_disabled("capital") == [], "D14 another strategy's name (or a longer one): nothing")
append_log("<Log Type=\"異常\">連續下單啟動防呆機制 - 停用策略: Blave_MXF")   # the line is still being written
check(cr.check_disabled("capital") == [], "D15 a line without its end yet is left for the next read")
append_log("</Log>\n")
check([n["root"] for n in cr.check_disabled("capital")] == ["MXF"], "D16 …and read once it ends")

for codec in ("utf-16", "cp950"):
    reset()
    clear_ctpro()
    watch_route()
    append_log(LOG_READ * 3 + LOG_OFF.replace("TMF", "TXF"), codec=codec)
    check([n["root"] for n in cr.check_disabled("capital")] == ["TXF"], f"D17 a {codec} log reads the same")

reset()
clear_ctpro()
watch_route()
yesterday = log_path()
append_log(LOG_READ, path=yesterday)
cr.check_disabled("capital")
append_log(LOG_OFF, path=yesterday)
CLOCK[0] += 86400
append_log(LOG_READ)
check([n["root"] for n in cr.check_disabled("capital")] == ["TMF"],
      "D18 past midnight: the rest of yesterday's log is read before today's")

reset()
clear_ctpro()
write_db(DB_ELEMENTS.format(tmf="false", note="連續下單"))
append_log(LOG_OFF)
before = os.stat(DB).st_mtime_ns, open(DB, "rb").read(), open(log_path(), "rb").read()
watch_route()
cr.check_disabled("capital")
check((os.stat(DB).st_mtime_ns, open(DB, "rb").read(), open(log_path(), "rb").read()) == before
      and sorted(os.listdir(os.path.join(HOME, "DB"))) == ["UserStrategy"]
      and sorted(os.listdir(LOGS)) == [os.path.basename(log_path())],
      "D19 CTPro's files are only read: same bytes, same mtime, nothing added beside them")

reset()
clear_ctpro()
watch_route()
cr.LOG_MAX_READ = 500   # Blave started long after CTPro: more new log than one read takes
for cut in range(len(LOG_WARN.encode())):   # the skip lands at every byte of a line, inside characters too
    reset()
    clear_ctpro()
    watch_route()
    append_log(LOG_WARN * 20 + "x" * cut + LOG_OFF)
    hit = [n["root"] for n in cr.check_disabled("capital")]
    if hit != ["TMF"]:
        break
cr.LOG_MAX_READ = 1 << 20
check(hit == ["TMF"], f"D27 a read that skips ahead starts at a whole line: the line after it is read ({hit})")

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
write_db(DB_ELEMENTS.format(tmf="false", note="連續下單"))
if os.path.exists("manager/order_errors.json"):
    os.remove("manager/order_errors.json")
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json")) if os.path.exists("manager/order_errors.json") else []
check(len(rows) == 1 and rows[0].get("kind") == "ctpro_lag" and rows[0].get("p1") is True
      and rows[0].get("why") == "ctpro_disabled" and rows[0].get("symbol") == "TMF" and rows[0].get("target") == 2
      and "Blave_TMF" in rows[0].get("error", "") and "連續下單" in rows[0].get("error", ""),
      f"D25 the reconciler's poll writes one ctpro_lag row, p1 at once ({rows})")
rc._ctpro_tamper_poll()
rows = json.load(open("manager/order_errors.json"))
check(len(rows) == 1, "D26 …and not again on the next poll")

print(f"\ncheck_ctpro_t5: {red} FAILED" if red else "\ncheck_ctpro_t5: all ok")
sys.exit(1 if red else 0)
