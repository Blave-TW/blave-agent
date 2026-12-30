"""群益 / 統一 on the desktop app: a connect step the last daemon was closed in the middle of
(capital_local / president_connect sweep_at_start) — no network, no broker, no Windows.

  1. every step left at running comes back ended: `busy` off, the section failed with a press the user can make;
     opening the box, handing the credentials over and ticking never log in by themselves
  2. a login that was cut off reads `interrupted`: not the reason left from the login before it, and the next real
     answer replaces it; a worker section that was not running keeps its time
  3. a key change left half way waits for the hand-over; one that does not fit, or none in 5 minutes, ends it
  4. a certificate change cut off keeps the certificate file
  5. the login process outlives the daemon: the broker's answer it writes — before the clean-up, after it, or after
     the user's press — is what the user sees, without another login
  6. no status file, a broken one, one that cannot be written: the daemon starts all the same
  7. the cloud's 統一 sections read as before

永豐: check_sinopac_local 8c. The box: check_shell_{capital_local,president,sinopac}_view.js.

Run: cd blave-agent && .venv/bin/python tests/check_connect_after_restart.py
"""
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="connect-restart-")
WS = os.path.join(BASE, "workspace")
for d in ("lib", "state", "manager"):
    os.makedirs(os.path.join(WS, d))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["BLAVE_AGENT_LOCAL"] = "1"
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(1, ROOT)
os.chdir(WS)
import capital_connect as cc  # noqa: E402
import capital_local as capl  # noqa: E402
import command_listener as cl  # noqa: E402
import president_connect as pc  # noqa: E402
from lib import president_vault as pv  # noqa: E402

cl._sync_strategy_crons = lambda names: None
fails = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {detail}"))
    if not cond:
        fails.append(name)


def code_of(fn):
    try:
        fn()
    except Exception as e:
        return str(e).split(":", 1)[0]
    return None


class D:
    def __init__(self, fn, cleanup=None):
        self.fn, self._c = fn, cleanup

    def run(self):
        try:
            return self.fn()
        finally:
            if self._c:
                self._c()


CAP = {"id": "A123456789", "pw": "trade-pw"}
PRE = {"account": "70000011234", "password": "trade-pw", "ca_password": "ca-pw", "live": True}
LOGINS, STARTS = [], []
PFX, STOP = pc._paths()["pfx"], pc._paths()["login_stop"]
os.makedirs(os.path.dirname(PFX), exist_ok=True)
for mod in (capl, pc):
    mod.IS_WINDOWS = True
    mod.open_sealed = lambda d: dict(d)   # the seal has its own tests
    mod._LOCAL["worker"].start = lambda m=mod: STARTS.append(m.__name__)
capl._skcom_gate = lambda: None   # the component is not here; its check has its own test
capl._env_bound_to = lambda b: b["pw"] == CAP["pw"]
pc._env_bound_to = lambda b: b["password"] == PRE["password"]
pc._pfx_opens_with = lambda password: None
cc._cred_fp = lambda: "fp-now"
ANSWER = {"cap": {"ok": False, "stage": "login", "code": 300}, "pre": "PASSWORD"}


def cap_login(argv, timeout, what):
    LOGINS.append("capital")
    with open(capl._paths()["probe"], "w") as f:
        json.dump(ANSWER["cap"], f)
    return type("R", (), {"returncode": 2, "stdout": b"", "stderr": b""})()


def pre_login(flag, timeout, what, argv=None):
    LOGINS.append("president")
    with open(pc._paths()["probe"], "w") as f:
        json.dump({"ok": False, "error": f"LoginError: {pv.LoginError(ANSWER['pre'])}", "read_at": time.time() + 1}, f)
    return 2


capl._local_run, pc._worker_run = cap_login, pre_login
OK = {"status": "ok", "at": 1000}


def died(mod, busy, **sections):
    """The last daemon was closed with this in its status file; a new one starts."""
    LOGINS.clear()
    STARTS.clear()
    for path in (STOP, cc._paths()["block"]):
        if os.path.exists(path):
            os.remove(path)
    with open(PFX, "wb") as f:
        f.write(b"pfx")
    mod._LOCAL["secrets"], mod._RESUME["by"] = None, None
    st = dict(mod._blank(), busy=busy, setup=dict(OK), **{"env": "live"} if mod is pc else {})
    if mod is pc:
        st["cert"] = dict(OK)
    st.update(sections)
    with open(mod._paths()["status"], "w") as f:
        json.dump(st, f)


def hand_over(mod, **other):
    return mod.local_dispatch({"op": "secrets", "sealed": dict(CAP if mod is capl else PRE, **other)}, D)


def press(mod, op="probe", **more):
    more = dict({"expect": PRE}, **more) if mod is pc else more
    r = mod.local_dispatch(dict({"op": op}, **more), D)
    return r.run() if isinstance(r, D) else r


def sec(mod, name):
    return (mod.read_status() or {}).get(name) or {}


NOW = int(time.time())
RUN = {"status": "running", "at": NOW - 40}

# ── 1. every step ──
for mod, name, step, sections, env in (
        (capl, "setup", "setup", {"setup": dict(RUN)}, None), (capl, "probe", "probe", {"probe": dict(RUN)}, None),
        (capl, "worker", "start", {"probe": dict(OK, state="ok"), "worker": dict(RUN, wanted=True)}, None),
        (pc, "setup", "setup", {"setup": dict(RUN)}, "test"), (pc, "cert", "cert", {"cert": {"status": "importing", "at": NOW - 40}}, "test"),
        (pc, "probe", "host", {"probe": dict(RUN, env="test")}, "test"),
        (pc, "test_order", "test_order", {"probe": dict(OK, state="ok", env="test"), "test_order": dict(RUN)}, "test"),
        (pc, "probe", "probe", {"probe": dict(RUN, env="live")}, "live"),
        (pc, "worker", "start", {"probe": dict(OK, state="ok", env="live"), "worker": dict(RUN, wanted=True)}, "live")):
    label = f"{mod.__name__} {step} ({env or 'one environment'})"
    died(mod, f"{'capital' if mod is capl else 'president'}_local:{step}", **sections, **({"env": env} if env else {}))
    mod.sweep_at_start()
    s = sec(mod, name)
    cut = name in ("probe", "test_order")
    check(f"1 {label}: ended at the start — no busy, failed, nothing held", mod.read_status()["busy"] is None and s["status"] == "failed"
          and s["error"] == "INTERRUPTED" and not mod._busy.locked(), mod.read_status())
    check(f"1 {label}: `state` is interrupted only where a login was cut", (s.get("state") == "interrupted") == cut
          and (not cut or s["cut_at"] == NOW - 40), s)
    for _ in range(5):
        hand_over(mod)
        mod.local_tick()
    check(f"1 {label}: five times opening the box, no login, no worker", LOGINS == [] and STARTS == [], (LOGINS, STARTS))

# ── 2. what it reads as ──
died(capl, "capital_local:probe", probe=dict(RUN, state="pw_wrong", code=300))
capl.sweep_at_start()
check("2 群益: a wrong-password reason left from before is not shown for a login that was cut off",
      sec(capl, "probe")["state"] == "interrupted" and sec(capl, "probe")["code"] is None, sec(capl, "probe"))
hand_over(capl)
press(capl)
check("2 群益: the user's press logs in once and its answer replaces it", LOGINS == ["capital"] and sec(capl, "probe")["state"] == "pw_wrong", (LOGINS, sec(capl, "probe")))
died(pc, "president_local:probe", probe=dict(RUN, env="live"))
pc.sweep_at_start()
hand_over(pc)
press(pc)
check("2 統一: the same", LOGINS == ["president"] and sec(pc, "probe")["state"] == "password", (LOGINS, sec(pc, "probe")))
stopped = {"status": "failed", "error": "LOGIN_FAILED:unknown", "at": 2000, "ok_at": 1500, "wanted": False}
died(capl, "capital_local:probe", probe=dict(RUN), worker=dict(stopped))
capl.sweep_at_start()
check("2 群益 connected before, stopped for an unknown reason: the worker section keeps its time (the box confirms once by it)",
      sec(capl, "worker") == stopped, sec(capl, "worker"))

# ── 3. a key change left half way ──
for mod, unknown, wrong in ((capl, "LOGIN_FAILED:unknown", {"pw": "x"}), (pc, "LOGIN_FAILED:UNKNOWN", {"password": "x"})):
    n, busy = mod.__name__, mod.RESUME_STEP
    half = {"probe": dict(RUN), "worker": {"status": "running", "at": NOW - 50, "resume": "asked", "ok_at": 1500, "wanted": True}}
    died(mod, busy, **half)
    was = mod.read_status()
    mod.sweep_at_start()
    mod.local_tick()
    check(f"3 {n}: the start leaves it", mod.read_status() == was, mod.read_status())
    mod._drop_late_resume(time.time() + 290)
    check(f"3 {n}: still there before 5 minutes", mod.read_status() == was)
    mod._drop_late_resume(time.time() + 301)
    st = mod.read_status()
    check(f"3 {n}: nobody handed over in 5 minutes → ended, the reason unknown, the login cut off", st["busy"] is None and not st["worker"].get("resume")
          and st["worker"]["status"] == "failed" and st["worker"]["error"] == unknown and st["probe"]["state"] == "interrupted" and LOGINS == [], st)
    died(mod, busy, **half)
    mod.sweep_at_start()
    check(f"3 {n}: credentials that do not fit → REBOUND, and it ends within the short wait",
          code_of(lambda: hand_over(mod, **wrong)) == "REBOUND" and mod._RESUME["by"] <= time.time() + mod.RESUME_REBOUND_S)
    mod._drop_late_resume(time.time() + mod.RESUME_REBOUND_S + 1)
    check(f"3 {n}: …ended", mod.read_status()["busy"] is None and not sec(mod, "worker").get("resume"), mod.read_status())
    died(mod, busy, **half)
    mod.sweep_at_start()
    hand_over(mod)
    check(f"3 {n}: handed over in time → taken up as before, no deadline left, no login of its own",
          mod._RESUME["by"] is None and sec(mod, "worker")["error"] == unknown and LOGINS == [], mod.read_status())
died(pc, pc.RESUME_STEP, probe=dict(OK, state="ok", env="live"), worker={"status": "running", "at": NOW - 50, "resume": "login", "wanted": True})
with open(STOP, "w") as f:
    json.dump({"kind": "PASSWORD", "at": NOW - 500}, f)
pc.sweep_at_start()
pc._drop_late_resume(time.time() + 301)
check("3 統一: a stop from before the key change is not the answer to the new password", sec(pc, "probe")["state"] == "interrupted", sec(pc, "probe"))

# ── 4. the certificate ──
died(pc, "president_local:cert", cert={"status": "importing", "at": NOW - 5, "not_after": "2027-01-01T00:00:00Z"}, worker=dict(OK, ok_at=1500))
pc.sweep_at_start()
check("4 統一, connected, a certificate change cut off: the file in use stays", os.path.exists(PFX) and sec(pc, "cert")["error"] == "INTERRUPTED")

# ── 5. the answer of the login that outlived the daemon ──


def broker_says(mod, at=None):
    if mod is capl:
        cc.block_login(300)
    else:
        with open(STOP, "w") as f:
            json.dump({"kind": "PASSWORD", "at": int(at or time.time())}, f)


for mod, busy, wrong in ((capl, "capital_local:probe", "pw_wrong"), (pc, "president_local:probe", "password")):
    n = mod.__name__
    died(mod, busy, probe=dict(RUN, env="live"))
    broker_says(mod)
    mod.sweep_at_start()
    check(f"5 {n}: answered before the clean-up → the clean-up says wrong password", sec(mod, "probe")["state"] == wrong
          and sec(mod, "probe")["error"] is None and LOGINS == [], sec(mod, "probe"))
    died(mod, busy, probe=dict(RUN, env="live"))
    mod.sweep_at_start()
    hand_over(mod)
    broker_says(mod)
    code_of(lambda: press(mod))
    check(f"5 {n}: answered after it → the press shows it and does not log in", sec(mod, "probe")["state"] == wrong and LOGINS == [], (sec(mod, "probe"), LOGINS))
press(pc)
check("5 統一: seen, the next press logs in as usual", LOGINS == ["president"], LOGINS)
died(pc, "president_local:probe", probe=dict(RUN, env="live"))
broker_says(pc, NOW - 41)
pc.sweep_at_start()
check("5 統一: a stop older than the step is not its answer", sec(pc, "probe")["state"] == "interrupted", sec(pc, "probe"))
hand_over(pc)
press(pc)
check("5 統一: …and the press logs in", LOGINS == ["president"], LOGINS)
died(pc, "president_local:test_order", env="test", probe=dict(OK, state="ok", env="test"), test_order=dict(RUN))
pc.sweep_at_start()
hand_over(pc, live=False)
broker_says(pc)
press(pc, "test_order")
check("5 統一 test order: the same", LOGINS == [] and sec(pc, "test_order")["state"] == "password", (LOGINS, sec(pc, "test_order")))

# after the press: the new login waited for the old one's lock (lib/president_vault)
real_popen, seen = pc.subprocess.Popen, {}


def popen(argv, **kw):
    seen.update(kw["env"])
    raise OSError("not started here")


pc.subprocess.Popen = popen
try:
    code_of(lambda: pc._local_run("--once", 5, "probe"))
finally:
    pc.subprocess.Popen = real_popen
check("5 the login process is told when it was pressed", abs(int(seen.get(pv.PRESSED_ENV) or 0) - time.time()) < 5, seen.get(pv.PRESSED_ENV))
check("5 both sides name it the same", pc.PRESSED_ENV == pv.PRESSED_ENV)
pv.STOP = os.path.join(BASE, "stop.json")
pv._pfx_readable = lambda path: (_ for _ in ()).throw(RuntimeError("went on to log in"))


def turn(pressed, stop_at, explicit=True):
    """What a login does once it holds the lock."""
    os.environ.pop(pv.PRESSED_ENV, None)
    if pressed is not None:
        os.environ[pv.PRESSED_ENV] = str(pressed)
    with open(pv.STOP, "w") as f:
        json.dump({"kind": "PASSWORD", "at": stop_at}, f)
    try:
        pv._login_locked({"ca_path": "x"}, BASE, explicit)
    except (pv.LoginError, RuntimeError) as e:
        return str(e)
    finally:
        os.environ.pop(pv.PRESSED_ENV, None)


t = int(time.time())
check("5 wrong password written after the press (the same second counts) → that answer, no login",
      all("PASSWORD" in (turn(p, t) or "") for p in (t - 9, t)), [turn(p, t) for p in (t - 9, t)])
check("5 written before the press → the user's 「確認登入」 logs in", turn(t, t - 1) == "went on to log in", turn(t, t - 1))
check("5 not told when (the cloud, the worker) → as before", turn(None, t) == "went on to log in", turn(None, t))
check("5 the worker's own login stays stopped", "STOPPED" in (turn(t - 9, t, explicit=False) or ""), turn(t - 9, t, explicit=False))

# ── 6. a status file that is not usable ──
for mod in (capl, pc):
    n, path = mod.__name__, mod._paths()["status"]
    os.path.exists(path) and os.remove(path)
    check(f"6 {n}: no status file → nothing written", code_of(mod.sweep_at_start) is None and not os.path.exists(path))
    for text in ("{", "[]", '{"busy": 1, "probe": null}'):
        with open(path, "w") as f:
            f.write(text)
        check(f"6 {n}: {text} → no exception, nothing held", code_of(mod.sweep_at_start) is None and not mod._busy.locked())
        code_of(mod.local_tick)
died(pc, "president_local:probe", probe=dict(RUN, env="live"))
real_rep, real_poll = pc.atomic_file.replacing, pc._sweep_until_written
swept = []
pc.atomic_file.replacing = lambda *a, **k: (_ for _ in ()).throw(PermissionError("locked"))
pc._sweep_until_written = lambda: swept.append(1)
try:
    said = code_of(pc.sweep_at_start)
    pc._SWEEPER["thread"].join(5)
finally:
    pc.atomic_file.replacing, pc._sweep_until_written = real_rep, real_poll
check("6 統一: cannot be written → no exception, tried again in the background", said is None and swept == [1] and not pc._busy.locked(), (said, swept))
died(capl, "capital_local:probe", probe=dict(RUN))
real_rep, real_wait, tries = capl.atomic_file.replacing, capl.SWEEP_RETRY_S, []


def busy_disk(*a, **k):
    tries.append(1)
    if len(tries) < 4:
        raise PermissionError("locked")
    return real_rep(*a, **k)


capl.atomic_file.replacing, capl.SWEEP_RETRY_S = busy_disk, 0.05
try:
    said = code_of(capl.sweep_at_start)
    for _ in range(100):
        if not (capl.read_status() or {}).get("busy"):
            break
        time.sleep(0.05)
finally:
    capl.atomic_file.replacing, capl.SWEEP_RETRY_S = real_rep, real_wait
check("6 群益: cannot be written → no exception, tried again in the background until it is",
      said is None and len(tries) >= 4 and not capl.read_status()["busy"] and sec(capl, "probe")["state"] == "interrupted" and not LOGINS,
      (said, len(tries), capl.read_status()))
with open(os.path.join(ROOT, "runtime", "local_daemon.py"), encoding="utf-8") as f:
    run = f.read().split("    def run(self", 1)[1]
i = run.index("mod.sweep_at_start()")
check("6 local_daemon: after the workers are reaped, before the first tick and command, a failure is one log line",
      run.rindex("reap_orphan", 0, i) < i < run.index("cl._send_ack = ") and run[:i].rstrip().endswith("try:") and "_log(" in run[i:i + 160])

# ── 7. the cloud ──
os.environ.pop("BLAVE_AGENT_LOCAL")
died(pc, "president_probe", probe=dict(RUN, env="live"))
pc._sweep_interrupted()
check("7 雲端: failed INTERRUPTED without a state, as before", sec(pc, "probe")["error"] == "INTERRUPTED" and "state" not in sec(pc, "probe")
      and "cut_at" not in sec(pc, "probe"), sec(pc, "probe"))

shutil.rmtree(BASE, ignore_errors=True)
print(f"\nFAILED: {len(fails)}" if fails else "\nall ok")
sys.exit(1 if fails else 0)
