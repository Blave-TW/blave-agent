"""A stopped 群益 login (300/307) until the order program is back: what the report says, who tells the user.

Real runtime/capital_connect, lib/capital_vault, lib/capital_worker (loop and --once) and
lib/order_capital login paths and the real report; only SKCOM, NSSM and the event file are faked.

  S  capital_connect.login_stop: {reason, at} from the block; goes on over a new password not confirmed
     yet, over the probe, over a confirmation that passed, until the worker is back (capital_finish, or
     its own login) or the order program logged in while the worker reads; UNKNOWN once something else than
     the password keeps it; a read that fails goes by the last value; no status file is created for it
  E  venue_login_recovered (venue capital): one per stop the user was told of, from whichever login gets
     through first; none for a stop only the connect screen saw, none for a login that did not get through
  R  after 307 one more login with the same password, never a second one; given back only when no login was
     made and none can come late; 300 none; a new password is an ordinary probe
  U  confirming while the login-stop record is broken, or does not read: no login, nothing written, no event;
     `no_credentials` for the first (entered again, it goes on), `unknown` for the second (tried again)
     Nobody logging in again (both on logins from before the stop): the next order 群益 takes ends it, once the
     worker has read since; never while capital_finish restarts the worker, nor after that restart failed
  H  a pause (state/HALT) is the same bytes before and after all of it; probe.at moves with every probe
  M  a machine connected before the status file existed: setup and cert are ok when the file is created

Run: cd blave-agent && .venv/bin/python tests/check_capital_stop_lift.py
"""
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="capital-lift-")
WS = os.path.join(TMP, "workspace")
STATE = os.path.join(WS, "state")
os.makedirs(STATE)
os.makedirs(os.path.join(WS, "manager"))
os.makedirs(os.path.join(WS, "lib"))
LIB = os.path.join(WS, "lib", "capital_vault.py")
shutil.copy(os.path.join(ROOT, "lib", "capital_vault.py"), LIB)
os.environ.update(BLAVE_AGENT_WORKSPACE=WS, BLAVE_AGENT_HOME=TMP, BLAVECLAW_HOME=TMP, BLAVE_AGENT_BASE=TMP)
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path[:0] = [os.path.join(ROOT, "runtime"), ROOT]
os.chdir(WS)

import capital_connect as cc  # noqa: E402
import portfolio_reporter as pr  # noqa: E402
from lib import capital_vault as cv, events  # noqa: E402

fails = 0


def check(name, cond, detail=""):
    global fails
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


# ── the machine ──────────────────────────────────────────────────────────────

ID, clock = "Z123456789", [time.time()]
time.time = lambda: clock[0]
time.sleep = lambda s: clock.__setitem__(0, clock[0] + s)
EMITS, EMIT_OK = [], [True]
events.emit = lambda t, **p: EMITS.append((t, p.get("venue"), p.get("reason"))) or 1 if EMIT_OK[0] else None
cv.BLOCK = os.path.join(STATE, "capital_login_block.json")
CODE, CERT = [0], [0]   # what 群益 answers to a login, and to the certificate
LOGINS = []


class Lib:
    def SKCenterLib_Login(self, i, p):
        LOGINS.append(p)
        return CODE[0]

    def SKCenterLib_GetReturnCodeMessage(self, c):
        return "msg"

    def ReadCertByID(self, i):
        return CERT[0]

    def __getattr__(self, n):
        return lambda *a, **k: 0


def load(name):
    m = importlib.import_module(name)
    m.comtypes = types.SimpleNamespace(client=types.SimpleNamespace(
        CreateObject=lambda *a, **k: Lib(), GetEvents=lambda *a, **k: object()))
    m.sk = type("sk", (), {"__getattr__": lambda s, n: n})()
    m.pythoncom = types.SimpleNamespace(PumpWaitingMessages=lambda: clock.__setitem__(0, clock[0] + 0.5))
    m._init_com = lambda: None
    return m


wk = load("lib.capital_worker")
oc = load("lib.order_capital")
SNAP = {"ok": True, "error": None, "equity": 1, "available": 1, "currency": "TWD", "positions": [], "holdings": []}
wk._tick_snapshot = lambda *a: dict(SNAP)
wk._quote_thread = lambda: None
oc._request_snapshot_refresh = lambda: None


class Out(Exception):
    pass


TICKS = []   # what happens between one tick of the worker's loop and the next; then it ends


def _one_tick():
    if not TICKS:
        raise Out
    TICKS.pop(0)()


wk._sleep_until_refresh = _one_tick


Lib.GetUserAccount = lambda s: (setattr(wk.Events, "futures_accounts", ["F1"]), 0)[1]


class _Ev(oc._Events):
    def __init__(self):
        super().__init__()
        self.futures_accounts, self.reply_complete = ["F1"], True


oc._Events = _Ev


def env(pw):
    with open(os.path.join(WS, ".env"), "w") as f:
        f.write(f"capital_api_key={ID}\ncapital_password={pw}\n")


def creds():
    return dict(l.strip().split("=", 1) for l in open(os.path.join(WS, ".env")) if "=" in l)


def worker():
    """One start of the NSSM service, up to its first tick."""
    clock[0] += 5
    try:
        wk.main()
    except (Out, SystemExit):
        pass


def orders():
    """The reconciler's order program logging in."""
    clock[0] += 5
    oc._session = None
    oc._relogin.update(n=0, until=0.0)
    try:
        oc._get_session(creds())
        return True
    except Exception:
        return False


class R:
    def __init__(self, rc, out=b""):
        self.returncode, self.stdout = rc, out


def ps_probe(*a, **k):
    """capital_probe.ps1: runs `capital_worker.py --once` and prints what it wrote."""
    clock[0] += 3
    path = os.path.join(STATE, "capital_probe.json")
    if os.path.exists(path):
        os.remove(path)
    try:
        wk.run_once()
    except SystemExit as e:
        return R(e.code, open(path, "rb").read())


class D:
    def __init__(self, fn, cleanup=None):
        self.fn, self.cleanup = fn, cleanup


def command(name, args=None, push=None):
    clock[0] += 5
    try:
        d = cc.dispatch(name, args or {}, D, push)
    except ValueError as e:
        return str(e)
    try:
        return d.fn()
    except ValueError as e:
        return str(e)
    finally:
        d.cleanup()


def save(pw):
    """The user saves a password (command_listener._cmd_credentials)."""
    clock[0] += 5
    got = cc.divert_credentials({"capital_api_key": ID, "capital_password": pw})
    env(got["capital_password"])


def nssm(argv, timeout, what, env=None):
    if argv[:2] == ["nssm", "start"]:
        worker()
    return R(0)


cc.IS_WINDOWS = True
cc._icacls = lambda *a: None
cc.lib_supports_vault = lambda workspace=None: False   # plain .env: the vault itself is check_capital_connect's
cc.subprocess = types.SimpleNamespace(run=ps_probe, DEVNULL=-3, CREATE_NO_WINDOW=0,
                                      TimeoutExpired=cc.subprocess.TimeoutExpired)
cc._run_quiet, cc.admin_password, cc._python_for_worker = nssm, (lambda: "x"), (lambda: "py")


def fresh(connected=True):
    """A machine trading on password `one`, connected on the page (or not)."""
    shutil.rmtree(STATE)
    os.makedirs(STATE)
    EMITS.clear()
    LOGINS.clear()
    CODE[0] = CERT[0] = 0
    env("one")
    worker()
    if connected:
        cc._update("setup", status="ok")
        cc._update("cert", status="ok")
        command("capital_probe")
        command("capital_finish")
        assert cc.read_status()["worker"]["status"] == "ok", cc.read_status()
    EMITS.clear()
    LOGINS.clear()


def stop(code, by=worker):
    CODE[0] = code
    by()
    CODE[0] = 0


def said():
    return pr.build_report()["capital_connect"]["login_stop"]


def read():
    """The next tick of a worker whose login never ended."""
    clock[0] += 60
    wk._write_snapshot(dict(SNAP))


def sent(code=0):
    """One order of the order program, on the login it has."""
    real, oc.guard = oc.guard, types.SimpleNamespace(**{n: lambda *a, **k: None for n in (
        "check_restart_stop", "check_hand_wired_account", "audit")})
    try:
        return oc._send(oc._session, lambda: ("1234567890123", code), {"intent": "reduce"})
    except oc.CapitalError:
        return None
    finally:
        oc.guard = real


def recovered():
    return [e for e in EMITS if e[0] == "venue_login_recovered"]


P0 = cc._paths()
UNLOCK = {"after_unlock": True}
BACK = [("venue_login_recovered", "capital", None)]

# ── S/E 1: 307, unlocked at 群益, the same password ──────────────────────────
fresh()
check("S1 not stopped: the key is there and null", said() is None)
halt = os.path.join(STATE, "HALT")
open(halt, "w").write('{"reason": "user", "source": "web"}')
paused = open(halt, "rb").read()
stop(307)
at = json.load(open(cv.BLOCK))["at"]
check("S1 307 → LOCKED, `at` = when it was refused", said() == {"reason": "LOCKED", "at": at}, said())
check("E1 the stop was sent once", EMITS == [("venue_login_blocked", "capital", "LOCKED")], EMITS)
seen = []
n, p0 = len(LOGINS), cc.read_status()["probe"]["at"]
st = command("capital_probe", UNLOCK, lambda: seen.append((cc.read_status()["probe"]["status"], said())))
check("R1 〔我已解鎖〕, the same password: one login, passed", st["state"] == "ok" and len(LOGINS) == n + 1, st)
check("S1 the row stays stopped while the probe runs", seen == [("running", {"reason": "LOCKED", "at": at})], seen)
check("S1 …and after it passed, until the worker is back", said() == {"reason": "LOCKED", "at": at}, said())
check("H1 the block is gone the moment the probe passed: the next round sends", cc.pw_blocked() is None
      and cv.stopped(creds()) is None and not os.path.exists(cv.BLOCK))
check("E1 one recovered event, at the confirmation", recovered() == BACK, EMITS)
p1 = cc.read_status()["probe"]["at"]
check("H1 probe.at is this probe's", p1 > p0, (p0, p1))
orders()
check("S1 the window closed there, the worker not reading: the order program's own login does not end it", said() is not None)
r = command("capital_finish")
check("S1 capital_finish passed → null", r == {"worker": "ok"} and said() is None, (r, said()))
check("E1 …and still one event", recovered() == BACK, EMITS)
check("H1 the pause is untouched, byte for byte", open(halt, "rb").read() == paused)

fresh()
stop(307)
command("capital_probe", UNLOCK)
worker()
check("S1b confirmed, window closed, the worker logs in by itself → null", said() is None, said())
check("S1b …and stays null when it fails later for another reason",
      wk._write_snapshot({"ok": False, "error": "x"}) is None and said() is None)

# ── S/E 2: a new password ────────────────────────────────────────────────────
fresh()
stop(300)
at = json.load(open(cv.BLOCK))["at"]
check("S2 300 → PASSWORD", said() == {"reason": "PASSWORD", "at": at}, said())
n = len(LOGINS)
for a in ({}, UNLOCK):
    r = command("capital_probe", a)
    check(f"R2 300, the same password {a}: refused, no login", str(r).startswith("PW_RECHECK_NEEDED") and len(LOGINS) == n, r)
save("two")
check("S2 new password saved, not confirmed yet: goes on as before",
      cc.pw_blocked() is None and said() == {"reason": "PASSWORD", "at": at}, said())
st = command("capital_probe", UNLOCK)   # what the page sends after 〔改交易密碼〕 on a locked login
check("R2 a new password: an ordinary probe", st["state"] == "ok" and LOGINS[-1] == "two", st)
check("S2 …passed: still there until capital_finish", said() == {"reason": "PASSWORD", "at": at}, said())
command("capital_finish")
check("S2 …null after it, one event", said() is None and recovered() == BACK, (said(), EMITS))

fresh()
stop(300)
save("two")
CODE[0] = 300
command("capital_probe")
b = json.load(open(cv.BLOCK))
check("S2b the new one is refused too: the new stop's own `at`", said() == {"reason": "PASSWORD", "at": b["at"]}
      and b["at"] > at and not recovered(), (said(), EMITS))
CODE[0] = 0

fresh()
stop(300)
save("two")
worker()
check("S3 new password, nothing pressed, the worker logs in by itself → null, one event",
      said() is None and recovered() == BACK, (said(), EMITS))
orders()
check("E3 the order program after it: no second event", recovered() == BACK, EMITS)

# the order program was refused while the worker's session lived on
fresh()
stop(300, orders)
check("S4 a stop from the order program", said()["reason"] == "PASSWORD" and len(EMITS) == 1, (said(), EMITS))
save("two")
read()
check("S4 …its next login gets through, the worker never stopped reading → null, one event",
      orders() and said() is None and recovered() == BACK, (said(), EMITS))
# the worker's login never ended, so it does not log in again: waiting for it left the stop up for good while
# orders and closes went (capital_finish is only sent while the page is open)
for how, code, pw, args in (("unlocked, the same password", 307, None, UNLOCK), ("a new password", 300, "two", {})):
    fresh()
    stop(code, orders)
    if pw:
        save(pw)
    command("capital_probe", args)
    read()
    check(f"S4a {how}, confirmed on the page and the window closed: still there until the order program logged in",
          said() is not None)
    check("S4a …the worker reading all along: its login ends it, one event", orders() and said() is None and recovered() == BACK,
          (said(), EMITS))
    clock[0] += 3 * 86400
    check("S4a …and it stays ended", said() is None)
fresh()
stop(300)
save("two")
check("S4b the worker is down: the order program's login tells, the row waits for the worker",
      orders() and said() is not None and recovered() == BACK, (said(), EMITS))
worker()
check("S4b …null once it is back", said() is None and recovered() == BACK)

fresh()
stop(300)
save("two")
cv.login_up(clock[0] - 60, "worker")
check("S4c a worker login that began before the password was saved does not end it", said() is not None)
real, cv.login_up = cv.login_up, lambda *a: True
command("capital_probe")
command("capital_finish")
cv.login_up = real
check("S4d the worker could not take it away: capital_finish ends it", said() is None, said())

# S5: both programs trade on, on logins made before the stop; another one (a close) was refused. Nobody logs in again
fresh()
orders()
mine = oc._session
stop(307, worker)
wk._write_snapshot(dict(SNAP))   # that one was a close's: the worker's own login goes on
at = said()["at"]
command("capital_probe", UNLOCK)
sent()
check("S5 confirmed, window closed: an order in the same minute, the worker has not read since: still there",
      said() == {"reason": "LOCKED", "at": at}, said())
read()
check("S5 …it reads: still there, nothing has gone out", said() is not None)
n = len(LOGINS)
check("S5 …an order 群益 refuses does not end it", sent(1) is None and said() is not None)
check("S5 …one it takes does, with no login", sent() and said() is None and oc._get_session(creds()) is mine and len(LOGINS) == n, said())
check("S5 …and one recovered event in all", recovered() == BACK, EMITS)
stop(307, worker)
wk._write_snapshot(dict(SNAP))
EMITS.clear()
sent()
check("S5 an order out while the login is refused: no word that it is back", said()["reason"] == "LOCKED" and not recovered()
      and os.path.exists(P0["told"]), EMITS)

for how in ("a restart that failed before the stop", "no status file, connected before there was one"):
    fresh()
    orders()
    if how[0] == "a":
        cc._update("worker", status="failed", error="NSSM_FAILED")
    else:
        os.remove(P0["status"])
    clock[0] += 5
    stop(300, worker)
    save("two")
    clock[0] += 60
    wk._write_snapshot(dict(SNAP))
    was = cc.login_stop()
    sent()
    check(f"S5 {how}: an order ends it all the same", was is not None and cc.login_stop() is None, (was, cc.login_stop()))

# S6: capital_finish restarts the worker: until that one reads, the order program does not end it
for how in ("orders", "sent"):
    fresh()
    orders()
    stop(307, orders if how == "orders" else worker)
    wk._write_snapshot(dict(SNAP))
    if how == "orders":
        oc._session = None
    at = said()["at"]
    command("capital_probe", UNLOCK)
    act = orders if how == "orders" else sent
    if how == "orders":
        act()
        check(f"S6 {how}: before the worker has read again: still there", said() is not None)
    read()
    inside = []

    def quiet(argv, timeout, what, env=None):
        if argv[:2] == ["nssm", "stop"]:
            CERT[0] = 0
            inside.append((act(), said()))
            CERT[0] = 602
        return nssm(argv, timeout, what, env)
    cc._run_quiet, CERT[0] = quiet, 602
    r = command("capital_finish")
    cc._run_quiet = nssm
    check(f"S6 {how}: while capital_finish restarts the worker: still there", len(inside) == 1 and inside[0][0]
          and inside[0][1] == {"reason": "LOCKED", "at": at}, inside)
    check(f"S6 {how}: …the certificate stops it: UNKNOWN, not null", str(r).startswith("SNAPSHOT_ERROR")
          and said() == {"reason": "UNKNOWN", "at": at}, (r, said()))
    CERT[0] = 0
    wk._write_snapshot(dict(SNAP))   # one from before the restart, still young enough
    act()
    check(f"S6 {how}: …an order after that does not end it", said() == {"reason": "UNKNOWN", "at": at}, said())
    worker()
    check(f"S6 {how}: …the worker back does", said() is None, said())

# a runtime newer than the workspace: its worker does not know the hold
fresh()
stop(300)
src = open(LIB).read()
open(LIB, "w").write(src.replace("def login_up(", "def was_not_here("))
save("two")
real, cv.login_up = cv.login_up, lambda *a: True
worker()
cv.login_up = real
check("S4e an older workspace: the report goes by the block alone, nothing stays behind a working login", said() is None, said())
stop(307)
check("S4e …and a block is still said", said()["reason"] == "LOCKED", said())
open(LIB, "w").write(src)

# ── E: past the password, not through ────────────────────────────────────────
for what, code, cert in (("602 at the login", 602, 0), ("the certificate", 0, 602)):
    fresh()
    stop(307)
    at = json.load(open(cv.BLOCK))["at"]
    CODE[0], CERT[0] = code, cert
    st = command("capital_probe", UNLOCK)
    check(f"E5 {what} refused: no event, still stopped", st["state"] == "cert_unusable" and cc.pw_blocked() is None
          and not recovered() and said() is not None, (st, said(), EMITS))
    check("P1 …not said as locked any more: the password is past", said() == {"reason": "UNKNOWN", "at": at}, said())
    CODE[0] = CERT[0] = 0
    command("capital_probe")
    command("capital_finish")
    check("E5 …the login that gets through tells, once", recovered() == BACK and said() is None, (EMITS, said()))

# ── E/R 6: the one retry fails ───────────────────────────────────────────────
fresh()
stop(307)
CODE[0], n, p0 = 307, len(LOGINS), cc.read_status()["probe"]["at"]
command("capital_probe", UNLOCK)
check("H6 a probe that failed moves probe.at too", cc.read_status()["probe"]["at"] > p0)
for a in (UNLOCK, {}):
    r = command("capital_probe", a)
    check(f"R6 the retry was refused; the same password again {a}: PW_RECHECK_NEEDED, no login",
          str(r).startswith("PW_RECHECK_NEEDED") and len(LOGINS) == n + 1, (r, LOGINS))
worker()
orders()
check("R6 …nor from the worker or the order program", len(LOGINS) == n + 1, LOGINS)
check("E6 still the one notice", EMITS == [("venue_login_blocked", "capital", "LOCKED")], EMITS)
CODE[0] = 0
save("two")
command("capital_probe")
command("capital_finish")
check("E6 a new password later: the event still comes, once", recovered() == BACK and said() is None, EMITS)

# ── E 7: only the connect screen saw it ──────────────────────────────────────
fresh()
shutil.rmtree(STATE)
os.makedirs(STATE)
CODE[0] = 300
cc._update("setup", status="ok")
cc._update("cert", status="ok")
command("capital_probe")
CODE[0] = 0
save("two")
command("capital_probe")
command("capital_finish")
check("E7 a first connection with a wrong password on the way: no event at all", EMITS == [] and said() is None, EMITS)

# ── E 8: the event could not be written; an older block without the record ───
fresh()
stop(307)
EMIT_OK[0] = False
command("capital_probe", UNLOCK)
EMIT_OK[0] = True
check("E8 the event did not land", not recovered())
command("capital_finish")
check("E8 …the next login that gets through sends it, once", recovered() == BACK, EMITS)
fresh()
stop(300)
save("two")
EMIT_OK[0] = False
TICKS.append(lambda: EMIT_OK.__setitem__(0, True))
worker()
check("E8 …the worker tries again at its next tick", recovered() == BACK and said() is None, EMITS)
fresh()
stop(307)
os.remove(os.path.join(STATE, cv.TOLD))   # a block sent by the version before
clock[0] += 61
cv.notify_stopped(min_age=60)
check("E9 a standing block sent before the update: nothing is sent again", len(EMITS) == 1, EMITS)
command("capital_probe", UNLOCK)
check("E9 …and its end is told", recovered() == BACK, EMITS)

# ── S 10: leftovers and broken files ─────────────────────────────────────────
fresh()
json.dump({"fp": cv.fingerprint(ID, "older"), "code": 300, "at": 1, "auto": True, "notified": True}, open(cv.BLOCK, "w"))
check("S10 a block on a password no longer in use: null", said() is None, said())
open(cv.BLOCK, "w").write("{")
check("S11 the block file is broken: UNKNOWN, `at` null", said() == {"reason": "UNKNOWN", "at": None}, said())
save("two")
check("S11 …held over the new password", said() == {"reason": "UNKNOWN", "at": None}, said())
command("capital_probe")
command("capital_finish")
check("S11 …until it is back", said() is None)
fresh()
open(cv.BLOCK, "w").write("{")
save("one")
check("S11 the same password entered again is enough: nothing was wrong with it",
      command("capital_probe")["state"] == "ok" and command("capital_finish") and said() is None and LOGINS[0] == "one", said())
fresh()
open(cc._paths()["hold"], "w").write('{"since": "x", "reason": "LOCKED", "at": 5}')
cc._update("probe", status="failed", state="timeout")
save("two")
check("S11 a held stop that makes no sense does not keep a password from being saved", creds()["capital_password"] == "two"
      and said() is not None)
fresh()
stop(300)
save("two")
cc.drop_vault(["capital_api_key", "capital_password"])
check("S12 unbound: nothing left of the stop", said() is None and not os.path.exists(os.path.join(STATE, cv.TOLD)))
worker()
check("E12 …and no event for the next account", not recovered(), EMITS)

# ── S13: a file that does not read ───────────────────────────────────────────
DOWN = {}      # path → what reading it raises
real_read = cc.atomic_file.load_json, cc.atomic_file.read_bytes


def guarded(fn):
    def run(path, *a, **k):
        if path in DOWN:
            raise DOWN[path]
        return fn(path, *a, **k)
    return run


cc.atomic_file.load_json, cc.atomic_file.read_bytes = map(guarded, real_read)
P = cc._paths()


def down(*names):
    DOWN.clear()
    DOWN.update({P[n]: PermissionError("locked") for n in names})


def report():
    got = pr.build_report()["capital_connect"]
    assert got["worker"]["status"] == "ok", got
    return got["login_stop"]


for name in ("block", "env"):
    fresh()
    stop(307)
    at = json.load(open(cv.BLOCK))["at"]
    was = report()
    down(name)
    check(f"S13 stopped, {name} does not read once: still said, the same", report() == was == {"reason": "LOCKED", "at": at}, was)
    code = ("import sys, json\nsys.path.insert(0, 'RT')\nimport atomic_file as a, capital_connect as c\n"
            "def no(p, *x, **k):\n    if p == c._paths()['NAME']: raise PermissionError('locked')\n    return real(p, *x, **k)\n"
            "real, a.FN = a.FN, no\nprint(json.dumps(c.login_stop()))").replace("RT", os.path.join(ROOT, "runtime")).replace(
                "NAME", name).replace("FN", "load_json" if name == "block" else "read_bytes")
    got = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(os.environ))
    check(f"S13 …and by a report from another process", json.loads(got.stdout or "0") == was, (got.stdout, got.stderr[-300:]))
    down()
fresh()
stop(300)
save("two")
was = report()
down("hold")
check("S13 the held stop does not read: still said", report() == was and was["reason"] == "PASSWORD", was)
down()
fresh()
stop(300)
save("two")
command("capital_probe")
command("capital_finish")
json.dump({"fp": cv.fingerprint(ID, "one"), "code": 300, "at": 1}, open(cv.BLOCK, "w"))   # an old password's, left behind
check("S13 not stopped", report() is None)
down("block")
check("S13 …one read that fails does not make it stopped", report() is None)
clock[0] += cc.UNREAD_MAX_S
check("S13 …nor do more of them, for ten minutes", cc.UNREAD_MAX_S == 600 and report() is None)
clock[0] += 1
check("S13 …after that it is a stop: nothing logs in past a block that does not read", report() == {"reason": "UNKNOWN", "at": None})
down()
check("S13 it reads again: what it says, at once", report() is None)
down("block")
clock[0] += 5
check("S13 …and the ten minutes start over", report() is None)
down()
report()
fresh()
stop(307)
was = report()
down("block")
report()
clock[0] += 86400
check("S13 stopped, and it does not read for a day: that stop goes on, with its reason", report() == was and was["reason"] == "LOCKED", was)
down()
fresh()
json.dump({"fp": cv.fingerprint(ID, "older"), "code": 300, "at": 1}, open(cv.BLOCK, "w"))
report()
down("block", "seen")
check("S13 never read before, and it does not now: stopped", report() == {"reason": "UNKNOWN", "at": None})
down("env")
os.remove(P["seen"]) if os.path.exists(P["seen"]) else None
check("S13 …the same for .env", report() == {"reason": "UNKNOWN", "at": None})
down("hold")
os.rename(cv.BLOCK, cv.BLOCK + ".away")
open(P["hold"], "w").write("{}")
check("S13 …and for the held stop", report() == {"reason": "UNKNOWN", "at": None})
os.remove(P["hold"])
os.rename(cv.BLOCK + ".away", cv.BLOCK)
down()
check("S13 …a value that was not read is not kept as one", not os.path.exists(P["seen"]) and report() is None)
open(cv.BLOCK, "w").write("{")
check("S13 broken, not just locked: stopped, though it was not before", report() == {"reason": "UNKNOWN", "at": None})
os.remove(P["seen"])
check("S13 …or was never read", report() == {"reason": "UNKNOWN", "at": None})
os.remove(cv.BLOCK)
open(P["hold"], "w").write("{")
check("S13 a held stop that is broken is still one", report() == {"reason": "UNKNOWN", "at": None})
worker()
check("S13 …until the worker is back", report() is None)
fresh()
json.dump({"fp": cv.fingerprint(ID, "older"), "code": 300, "at": 1}, open(cv.BLOCK, "w"))
down("block", "seen")
save("two")
down()
check("S13 not stopped, and nothing read while a new password is saved: no stop is held for it",
      not os.path.exists(P["hold"]) and report() is None)
fresh()
stop(307)
was = report()
down("block")
save("two")
down()
check("S13 stopped, the block not read while a new password is saved: the last value is held", report() == was and was, was)
for name in ("block", "hold"):
    fresh()
    stop(307)
    if name == "hold":
        save("two")
    was = report()
    open(P[name], "w").write("{")
    check(f"S13 stopped, then {name} breaks: its reason and time go on", report() == was and was["reason"] == "LOCKED" and was["at"], was)
fresh()
stop(307)
env_file = os.path.join(WS, ".env")
open(env_file, "ab").write(b"# \xa4\xa4\xa4\xe5\n")
check("S13 a comment in another encoding: said as it is", cc.login_stop()["reason"] == "LOCKED")
env("one")
real, cc._login_stop_now = cc._login_stop_now, lambda: 1 / 0
check("S13 whatever goes wrong: the report is made, and the key is there", report() == {"reason": "UNKNOWN", "at": None})
cc._login_stop_now = real
report()
stamp = os.stat(P["seen"]).st_mtime_ns
report()
check("S13 the same value is not written again", os.stat(P["seen"]).st_mtime_ns == stamp)
cc.drop_vault(["capital_password"])
check("S13 unbound: the last value goes too", not os.path.exists(P["seen"]))

# ── U: a confirmation that has no usable record of the stop ──────────────────
real_cv, real_pre, real_open = cv.load_json, cc.unread_block_probe, open
cv.load_json = guarded(real_cv)
OLDER = json.dumps({"fp": cv.fingerprint(ID, "older"), "code": 300, "at": 1})
BLANK = {"reason": "UNKNOWN", "at": None}
PS = []   # the login program started


def confirm(name, args=None):
    """→ (what it answered, the block file untouched, no login, no event)."""
    before = real_open(cv.BLOCK, "rb").read()
    LOGINS.clear()
    EMITS.clear()
    cc.subprocess.run = lambda *a, **k: PS.append(1) or ps_probe()
    got = command(name, args)
    cc.subprocess.run = ps_probe
    return got, real_open(cv.BLOCK, "rb").read() == before, LOGINS == [], EMITS == []


cc.open_envelope, cc.inspect_pfx = lambda *a: (b"", ""), lambda *a: {"not_after": 1}
cc.import_via_vehicle, cc.check_pfx_args = lambda *a: {"removed": 0}, lambda a: None
PFX = {"key_id": "k", "envelope": {}}
for text, locked, state in (("{", False, "no_credentials"), ("[]", False, "no_credentials"), (OLDER, True, "unknown")):
    for who in ("runtime", "login program"):   # which of the two meets it: the second one when it comes between
        for name, args in (("capital_probe", None), ("capital_probe", UNLOCK), ("capital_pfx", PFX)):
            label = f"U {text[:2]} {'does not read' if locked else 'broken'}, {who}, {name}{' after_unlock' if args is UNLOCK else ''}"
            fresh()
            real_open(cv.BLOCK, "w").write(text)
            if locked:
                down("block")
                if who == "login program":
                    DOWN.clear()
                    DOWN[cv.BLOCK] = PermissionError("locked")
            cc.unread_block_probe = real_pre if who == "runtime" else lambda: None
            PS.clear()
            got, *rest = confirm(name, args)
            check(f"{label}: the login program is started only when the runtime saw nothing", len(PS) == (who != "runtime"), PS)
            st = got.get("probe", got) if isinstance(got, dict) else {}
            check(f"{label}: {state}", st.get("state") == state and st.get("code") is None and not st.get("skipped")
                  and cc.read_status()["probe"]["state"] == state and cc.read_status()["probe"]["code"] is None, got)
            check(f"{label}: no login, the record as it was, no event", all(rest), rest)
            cc.unread_block_probe = real_pre
            if not locked:
                check(f"{label}: the report still UNKNOWN", said() == BLANK, said())
                save("one")
            down()
            got = command("capital_probe")
            check(f"{label}: {'read again' if locked else 'the same password entered again'}: it gets through",
                  got["state"] == "ok" and LOGINS[:1] == ["one"], got)
            command("capital_finish")
            check(f"{label}: …and it is over", said() is None, said())

fresh()
stop(307)
block = json.load(open(cv.BLOCK))
cc.unread_block_probe = lambda: None
real_grant, cc.grant_unlock_retry = cc.grant_unlock_retry, lambda: (down("block"), real_grant(), down())
check("U the lock does not read just as 〔我已解鎖〕 is pressed: no login, LOCKED again",
      confirm("capital_probe", UNLOCK)[2] and cc.read_status()["probe"]["state"] == "pw_locked")
cc.grant_unlock_retry, cc.unread_block_probe = real_grant, real_pre
check("U …and the one retry is still there", command("capital_probe", UNLOCK)["state"] == "ok" and LOGINS == ["one"], LOGINS)

fresh()
real_open(cv.BLOCK, "w").write("{")
EMITS.clear()
worker()
snap = json.load(open(wk.OUT_PATH))
check("U the account worker past a broken record: no login, no event, and no code as if 群益 had answered",
      LOGINS == [] and EMITS == [] and snap["ok"] is False and snap["code"] is None, snap)
cv.notify_stopped()
check("U …nor a notice from the reconciler", EMITS == [] and cv.stopped(creds()) == 300)
fresh()
wk.open = lambda p, *a, **k: (_ for _ in ()).throw(PermissionError("locked")) if str(p).endswith(".env") else real_open(p, *a, **k)
check("U .env does not read: unknown, not the credentials to enter again", command("capital_probe")["state"] == "unknown" and LOGINS == [])
wk.open = lambda p, *a, **k: (_ for _ in ()).throw(FileNotFoundError(p)) if str(p).endswith(".env") else real_open(p, *a, **k)
check("U …there is none: no_credentials", command("capital_probe")["state"] == "no_credentials")
del wk.open
cv.load_json = real_cv
cc.atomic_file.load_json, cc.atomic_file.read_bytes = real_read

# ── P: what keeps it stopped is not the password any more ────────────────────
fresh()
stop(300)
at = json.load(open(cv.BLOCK))["at"]
save("two")
check("P2 a new password, not tried yet: as before", said() == {"reason": "PASSWORD", "at": at}, said())
CODE[0] = 1041
command("capital_probe")
CODE[0] = 0
check("P2 …群益 could not be reached: not said as a wrong password", said() == {"reason": "UNKNOWN", "at": at}, said())
save("three")
CODE[0] = 307
command("capital_probe")
CODE[0] = 0
check("P2 …a password answer again: its own reason", said()["reason"] == "LOCKED", said())
fresh()
cc._update("worker", status="failed", error="SNAPSHOT_TIMEOUT")
stop(300)
save("two")
check("P2 …a step that failed before the stop says nothing about it", said()["reason"] == "PASSWORD", said())
fresh()
stop(307)
at = json.load(open(cv.BLOCK))["at"]
CODE[0] = 1041
command("capital_probe", UNLOCK)
CODE[0] = 0
check("P3 the retry got no answer on the password: the block stands, still LOCKED", said() == {"reason": "LOCKED", "at": at}, said())
fresh()
stop(307)
at = json.load(open(cv.BLOCK))["at"]
command("capital_probe", UNLOCK)
check("P4 confirmed: as before while capital_finish is still to come", said() == {"reason": "LOCKED", "at": at}, said())
CODE[0] = 1041
command("capital_finish")
CODE[0] = 0
check("P4 …and it did not get the worker up: UNKNOWN", said() == {"reason": "UNKNOWN", "at": at}, said())

# ── R 7: the retry that was never used ───────────────────────────────────────


def no_login(*a, **k):
    clock[0] += 3
    return R(1, b'{"ok": false, "stage": "setup"}')


def refused(r):
    return str(r).startswith("PW_RECHECK_NEEDED")


real_ps = cc.subprocess.run
fresh()
stop(307)
n = len(LOGINS)
cc.subprocess.run = no_login
r = [command("capital_probe", UNLOCK) for _ in range(3)]
cc.subprocess.run = real_ps
check("R7 the probe could not start, three times: no login, and the retry is still there each time",
      len(LOGINS) == n and not any(map(refused, r)), r)
worker()
orders()
check("R7 …only for the probe: the worker and the order program log in no more than before", len(LOGINS) == n, LOGINS)
st = command("capital_probe", UNLOCK)
check("R7 …then it runs: one login, passed", st["state"] == "ok" and len(LOGINS) == n + 1, (st, LOGINS))
fresh()
stop(307)
n = len(LOGINS)
real_wait, cv.LOGIN_WAIT_S = cv.LOGIN_WAIT_S, -1
with cv.login_turn():
    st = command("capital_probe", UNLOCK)
cv.LOGIN_WAIT_S = real_wait
check("R7 another login was still waiting for its answer: none was made, the retry is still there",
      len(LOGINS) == n and st["state"] not in ("ok", "pw_wrong", "pw_locked") and command("capital_probe", UNLOCK)["state"] == "ok", (st, LOGINS))
fresh()
stop(307)
n, CODE[0] = len(LOGINS), 1041
r = [command("capital_probe", UNLOCK) for _ in range(2)]
check("R7 the login went out and got no answer on the password: the retry is used", len(LOGINS) == n + 1 and refused(r[1]), (r, LOGINS))
CODE[0] = 0
# the runtime restarts between the grant and the probe
fresh()
stop(307)
n = len(LOGINS)
cc.dispatch("capital_probe", UNLOCK, D)
cc._busy.release()
check("R7 interrupted before the probe ran: still there", command("capital_probe", UNLOCK)["state"] == "ok" and len(LOGINS) == n + 1, LOGINS)
# the probe the runtime gave up on (no result in time) gets to its login after that
for again in (False, True):
    fresh()
    stop(307)
    n = len(LOGINS)
    cc.subprocess.run = lambda *a, **k: R(3)
    command("capital_probe", UNLOCK)
    late = json.load(open(cv.BLOCK))
    cc.subprocess.run = lambda *a, **k: ps_probe() if again else R(3)
    if again:       # …while the user's second press runs: whichever is first, one login
        cc.subprocess.run = lambda *a, **k: (ps_probe(), ps_probe())[0]
        CODE[0] = 307
        command("capital_probe", UNLOCK)
        CODE[0] = 0
        check("R7 a late probe beside the second press: one login between them", len(LOGINS) == n + 1, LOGINS)
    else:
        ps_probe()
        check("R7 a probe that is late finds the retry taken back: it does not log in", len(LOGINS) == n, LOGINS)
        real_block, cv._read_block = cv._read_block, lambda i, p: dict(late, allow_once=True, unlock_used=True)
        ps_probe()
        cv._read_block = real_block
        check("R7 …nor when it had read the grant before that", len(LOGINS) == n, LOGINS)
    cc.subprocess.run = real_ps
fresh()
stop(307)
real_open, CODE[0] = os.open, 0
cc.subprocess.run = no_login


def no_claim(path, *a, **k):
    if ".claim-" in str(path):
        raise PermissionError("denied")
    return real_open(path, *a, **k)


os.open = no_claim
command("capital_probe", UNLOCK)
os.open = real_open
cc.subprocess.run = real_ps
check("R7 whether a login was made cannot be told: the retry is used", refused(command("capital_probe", UNLOCK)))
code = "import portfolio_reporter as p, capital_connect as c, os; print(p.WORKSPACE_STATE == os.path.dirname(c._paths()['block']))"
for ws in (None, WS):
    e = {k: v for k, v in os.environ.items() if k != "BLAVE_AGENT_WORKSPACE"}
    got = subprocess.run([sys.executable, "-c", code], cwd=os.path.join(ROOT, "runtime"), capture_output=True, text=True,
                         env={**e, **({"BLAVE_AGENT_WORKSPACE": ws} if ws else {})})
    check(f"S14 the report and the connect flow look in the same state folder (workspace given: {bool(ws)})",
          got.stdout.strip() == "True", got.stdout + got.stderr[-200:])
check("the two sides name the same files", cc._paths()["hold"] == cv._beside(cv.HOLD) and cc._paths()["told"] == cv._beside(cv.TOLD)
      and os.path.normpath(cc._paths()["heartbeat"]) == os.path.normpath(str(wk.HEARTBEAT_PATH)))

# ── M: connected before the status file existed ──────────────────────────────
fresh(connected=False)
stop(300)
save("two")
check("M no status file: no section, and none was created for the stop",
      "capital_connect" not in pr.build_report() and cc.read_status() is None)
seen = []
command("capital_probe", push=lambda: seen.append((cc.read_status(), said())))
first, during = seen[0]
check("M the probe creates it with setup and cert ok, the stop still said",
      first["setup"]["status"] == first["cert"]["status"] == "ok" and "not_after" not in first["cert"]
      and first["worker"]["status"] == "idle" and during["reason"] == "PASSWORD", (first, during))
check("M …and until capital_finish", said()["reason"] == "PASSWORD" and command("capital_finish") == {"worker": "ok"}
      and said() is None and recovered() == BACK, (said(), EMITS))
fresh(connected=False)
os.remove(cc._paths()["heartbeat"])
CODE[0] = 321
command("capital_probe")
st = cc.read_status()
check("M nothing shows a login ever got through: setup and cert stay idle", st["setup"]["status"] == st["cert"]["status"] == "idle", st)
CODE[0] = 0
command("capital_probe")
st = cc.read_status()
check("M …until a probe passes with them", st["setup"]["status"] == st["cert"]["status"] == "ok", st)
fresh(connected=False)
cc.dispatch("capital_setup", {}, D).cleanup()
st = cc.read_status()
check("M a connection that starts from the first step starts there", st["setup"]["status"] == st["cert"]["status"] == "idle", st)
for s in ("failed", "importing"):
    cc._update("cert", status=s)
    cc._mark_in_use()
    check(f"M a certificate step that is {s} is not written over", cc.read_status()["cert"]["status"] == s)

os.chdir(ROOT)
shutil.rmtree(TMP, ignore_errors=True)
print("\ncheck_capital_stop_lift: " + ("all ok" if not fails else f"FAILED ({fails})"))
sys.exit(1 if fails else 0)
