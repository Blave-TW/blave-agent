"""The desktop daemon's collection-script scheduling (command_listener._fire_due_collects, spec
data-sources-scripts-2026-12-03 §8, acceptance B8, B9, B19 on the runtime side, audit M6).

  B19  the user-data switch off (no BLAVE_USER_DATA=1 from the desktop app) → nothing is started
  B8   first sight arms without firing; a due slot fires once; a late tick fires once; paused → not fired and
       forgotten; first sight after the app was closed through due slots → one catch-up (five missed slots too);
       none missed → none; three due in one tick run one after another; a broken job.json (cron a number, tz a
       list, not JSON) does not stop the others; cloud mode starts nothing; no crontab / schtasks call
  M6   the scheduler thread: each trigger call in its own try; the daemon's supervisor restarts a loop that
       raised and counts it in the status file
  §8.2 a run past 180 s is killed with its whole process tree; the spawn line (-I, BLAVE_COLLECT_JOB, own
       session, no BLAVE_SCHEDULED_RUN)
  B9   report_activity: running while a collection run is alive; collection slots never move next_due_at

Run: cd blave-agent && .venv/bin/python tests/check_collect_schedule.py
"""
import inspect
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "runtime")
BASE = tempfile.mkdtemp(prefix="collect-sched-", dir=os.environ.get("SCRATCHPAD") or None)
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "state"))
os.makedirs(os.path.join(WS, "lib"))
os.environ.update({"BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE, "BLAVE_AGENT_BASE": BASE,
                   "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_STATE": os.path.join(BASE, "state"),
                   "BLAVE_AGENT_DB": os.path.join(BASE, "session.db"), "BLAVE_AGENT_LOCAL": "1"})
os.environ.pop("BLAVE_PROXY_TOKEN", None)
sys.path.insert(0, RUNTIME)
sdk = types.ModuleType("claude_agent_sdk")
for _n in ("ClaudeAgentOptions", "AssistantMessage", "TextBlock", "ToolUseBlock", "ThinkingBlock", "ResultMessage"):
    setattr(sdk, _n, type(_n, (), {}))
sdk.query = lambda **kw: None
sys.modules["claude_agent_sdk"] = sdk
import command_listener as cl  # noqa: E402
import local_daemon as ld  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


TPE = timezone(timedelta(hours=8))
CLOCK = [datetime(2026, 12, 3, 14, 0, tzinfo=TPE).timestamp()]   # Thursday
cl.time = types.SimpleNamespace(time=lambda: CLOCK[0], sleep=time.sleep, monotonic=time.monotonic,
                                strftime=time.strftime, gmtime=time.gmtime)


def at(y, m, d, hh, mm=0):
    CLOCK[0] = datetime(y, m, d, hh, mm, tzinfo=TPE).timestamp()


def switch(on):
    if on:
        os.environ["BLAVE_USER_DATA"] = "1"
    else:
        os.environ.pop("BLAVE_USER_DATA", None)


def job(data_id, cron="0 15 * * 1-5", enabled=True, confirmed="2026-12-03T10:00:00+08:00", runs=None, raw=None):
    d = os.path.join(WS, "userdata", data_id)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "job.json"), "w", encoding="utf-8") as f:
        f.write(raw if raw is not None else json.dumps({"v": 1, "schedule": {"cron": cron, "human": "x", "tz": "Asia/Taipei"},
                                                        "enabled": enabled, "confirmed_at": confirmed}))
    if runs is not None:
        with open(os.path.join(d, "runs.jsonl"), "w", encoding="utf-8") as f:
            f.write("".join(json.dumps({"started_at": t}) + "\n" for t in runs))


STARTED, LIVE, MAXLIVE = [], [0], [0]


class FakeProc:
    def __init__(self, data_id, trigger, hold=0.0):
        self.data_id, self.trigger, self.hold, self.rc = data_id, trigger, hold, None
        LIVE[0] += 1
        MAXLIVE[0] = max(MAXLIVE[0], LIVE[0])
        self.pid = 0

    def wait(self, timeout=None):
        time.sleep(self.hold)
        if self.rc is None:
            LIVE[0] -= 1
            self.rc = 0
        return 0

    def poll(self):
        return self.rc


HOLD = [0.0]
REAL_SPAWN = cl._collect_spawn
cl._collect_spawn = lambda data_id, trigger: (STARTED.append((data_id, trigger)), FakeProc(data_id, trigger, HOLD[0]))[1]
RUNS = []
_real_run = subprocess.run
cl.subprocess.run = lambda *a, **k: (RUNS.append(a[0] if a else k.get("args")), _real_run(*a, **k))[1]


def tick():
    cl._fire_due_collects()
    for _ in range(200):
        if not cl._collect_worker_on:
            break
        time.sleep(0.01)


def fresh():
    cl._collect_next.clear()
    cl._collect_seen.clear()
    del STARTED[:]


# ── B19 ──
switch(False)
job("ud_aaaaaaaa", cron="0 * * * *", runs=[int(CLOCK[0]) - 10 * 3600])
tick()
check(not STARTED and not cl._collect_next, "B19: switch off → nothing started, nothing armed (even a job that is overdue)")
switch(True)
os.environ.pop("BLAVE_AGENT_LOCAL")
tick()
check(not STARTED, "cloud mode: _fire_due_collects starts nothing")
os.environ["BLAVE_AGENT_LOCAL"] = "1"
import shutil  # noqa: E402
shutil.rmtree(os.path.join(WS, "userdata"))

# ── B8 ──
at(2026, 12, 3, 14, 0)
job("ud_job00001")
tick()
check(not STARTED and "ud_job00001" in cl._collect_next, "B8: first sight (confirmed today 10:00, nothing missed) arms, does not fire")
at(2026, 12, 3, 14, 30)
tick()
check(not STARTED, "B8: before the slot → nothing")
at(2026, 12, 3, 15, 0, )
CLOCK[0] += 5
tick()
check(STARTED == [("ud_job00001", "sched")], f"B8: the 15:00 slot fires once ({STARTED})")
CLOCK[0] += 60
tick()
check(len(STARTED) == 1, "B8: the same slot never fires twice")
at(2026, 12, 7, 15, 30)   # the next Monday — Fri 15:00 and Mon 15:00 both passed while the tick was late
tick()
check(len(STARTED) == 2 and STARTED[-1][1] == "sched", "B8: a tick that comes late fires the due slot once, no replay")
tick()
check(len(STARTED) == 2, "…and not again")
job("ud_job00001", enabled=False)
at(2026, 12, 8, 15, 1)
tick()
check(len(STARTED) == 2 and "ud_job00001" not in cl._collect_next, "B8: paused → not fired, forgotten")

# catch-up on first sight
fresh()
at(2026, 12, 10, 9, 0)   # Thursday morning; the app was closed since Fri 12-04 16:00 → Mon–Wed slots missed
job("ud_job00002", runs=[int(datetime(2026, 12, 4, 15, 0, tzinfo=TPE).timestamp())])
tick()
check(STARTED == [("ud_job00002", "catchup")], f"B8: first sight with missed slots → one catch-up ({STARTED})")
tick()
check(len(STARTED) == 1, "B8: catch-up only once, then armed")
fresh()
job("ud_job00003", cron="0 * * * *", runs=[int(CLOCK[0]) - 5 * 3600 - 60])
cl._collect_seen.add("ud_job00002")
tick()
check(STARTED == [("ud_job00003", "catchup")], "B8: five missed hourly slots → still one catch-up")
fresh()
job("ud_job00004", cron="0 15 * * 1-5", runs=[int(CLOCK[0]) - 60])
cl._collect_seen.update({"ud_job00002", "ud_job00003"})
tick()
check(not STARTED, "B8: nothing missed since the last run → no catch-up")
shutil.rmtree(os.path.join(WS, "userdata"))

# report jobs keep their no-catch-up rule
src = inspect.getsource(cl._fire_due_reports)
check("record_missed" in src and "catchup" not in src, "B8: report jobs still only record skipped / app_closed (no catch-up path)")

# three due in one tick run one after another
fresh()
at(2026, 12, 3, 14, 59)
for n in ("ud_seq00001", "ud_seq00002", "ud_seq00003"):
    job(n)
tick()
at(2026, 12, 3, 15, 0)
HOLD[0] = 0.3
MAXLIVE[0] = 0
cl._fire_due_collects()
time.sleep(0.05)
CLOCK[0] += 30
cl._fire_due_collects()   # another tick while the first run is still going: no second runner
tick()
for _ in range(200):
    if len(STARTED) == 3 and not cl._collect_worker_on:
        break
    time.sleep(0.02)
HOLD[0] = 0.0
check(len(STARTED) == 3 and MAXLIVE[0] == 1, f"B8: three due in one tick run one at a time ({len(STARTED)} started, max {MAXLIVE[0]} alive)")
shutil.rmtree(os.path.join(WS, "userdata"))

# one job whose slot computation raises (inside the loop) costs only itself
fresh()
at(2026, 12, 3, 14, 59)
job("ud_raise001", cron="7 15 * * *")
job("ud_fine0001", cron="0 15 * * *")
rr = cl._report_runner_mod()
real_cn = rr.cron_next
rr.cron_next = lambda cron, now=None, tz=None: (_ for _ in ()).throw(RuntimeError("boom")) if cron == "7 15 * * *" else real_cn(cron, now, tz)
err = None
try:
    tick()
    at(2026, 12, 3, 15, 0)
    tick()
except Exception as e:
    err = e
rr.cron_next = real_cn
check(err is None and STARTED == [("ud_fine0001", "sched")], f"M6: a job that raises inside the loop is skipped, the next one still fires ({STARTED}, {err})")
shutil.rmtree(os.path.join(WS, "userdata"))

# broken job files
fresh()
at(2026, 12, 3, 14, 59)
job("ud_bad00001", raw=json.dumps({"v": 1, "schedule": {"cron": 15, "tz": ["x"]}, "enabled": True}))
job("ud_bad00002", raw="{not json")
job("ud_bad00003", raw=json.dumps({"v": 1, "schedule": {"cron": "*/5 * * * *"}, "enabled": True}))
job("ud_bad00004", raw=json.dumps({"v": 1, "schedule": {"cron": "0 15 * * 1-5"}, "enabled": "yes"}))
job("ud_bad00005", raw=json.dumps({"v": 1, "schedule": {"cron": "0 15 * * 1-5; rm"}, "enabled": True}))
job("ud_bad00006", raw=json.dumps([1, 2]))
job("ud_good0001")
err = None
try:
    tick()
    at(2026, 12, 3, 15, 0)
    tick()
except Exception as e:
    err = e
check(err is None and STARTED == [("ud_good0001", "sched")],
      f"B8/M6: broken job.json files (cron a number, tz a list, not JSON, */5, enabled 'yes', junk) cost only themselves ({STARTED}, {err})")
check(not [r for r in RUNS if r and ("crontab" in str(r) or "schtasks" in str(r))], "B8: no crontab / schtasks call")
shutil.rmtree(os.path.join(WS, "userdata"))

# M6: each trigger call in its own try inside _scheduler_loop
loop = inspect.getsource(cl._scheduler_loop)
seg = loop[loop.index("if full:"):]
check(seg.count("try:") >= 3 and "_fire_due_collects()" in seg and seg.index("try:\n                _fire_due_reports()") > 0,
      "M6: the full cycle calls _fire_due_reports and _fire_due_collects each inside its own try")


def drive_loop(boom):
    saved = {k: getattr(cl, k) for k in ("_sweep_legacy_report_schedules", "_downtime_check", "_downtime_watch_loop",
                                        "_downtime_pending", "_run_scheduler_cycle", "_fire_due_reports",
                                        "_fire_due_collects", "_scheduler_wake", "_scheduler_phase")}
    seen = []

    class Stop(Exception):
        pass

    class Wake:
        def wait(self, timeout=None):
            if len(seen) >= 3:
                raise Stop()
            return False

        def clear(self):
            pass

    cl._sweep_legacy_report_schedules = cl._downtime_watch_loop = lambda: None
    cl._downtime_check = lambda now=None: None
    cl._downtime_pending = lambda: False
    cl._run_scheduler_cycle = lambda: seen.append("tick")
    cl._fire_due_reports = lambda: (_ for _ in ()).throw(RuntimeError("report boom")) if boom else None
    cl._fire_due_collects = lambda: (_ for _ in ()).throw(ValueError("collect boom")) if boom else None
    cl._scheduler_wake = Wake()
    cl._scheduler_phase = lambda: None
    try:
        cl._scheduler_loop()
    except Stop:
        pass
    finally:
        for k, v in saved.items():
            setattr(cl, k, v)
    return seen


check(drive_loop(True) == ["tick", "tick", "tick"], "M6: report and collect triggers raising every cycle — strategy ticks go on")


# supervisor
class D:
    SCHED_RESTART_S = 0.01
    SCHED_RESTART_MAX_S = 0.04

    def __init__(self):
        self.stop, self.dirty, self.sched_restarts = threading.Event(), threading.Event(), 0


calls = []


def dying(restart=False):
    calls.append(restart)
    if len(calls) >= 4:
        dd.stop.set()
    raise RuntimeError("scheduler died")


dd = D()
th = threading.Thread(target=ld.Daemon._keep_alive, args=(dd, dying), daemon=True)
th.start()
th.join(5)
check(calls[:1] == [False] and all(calls[1:]) and len(calls) >= 4 and dd.sched_restarts >= 3,
      f"M6: the supervisor restarts a dead scheduler loop (restart=True after the first) and counts it ({calls}, {dd.sched_restarts})")
lsrc = inspect.getsource(ld.Daemon)
check("target=self._keep_alive, args=(cl._scheduler_loop,)" in lsrc and '"scheduler_restarts": self.sched_restarts' in lsrc,
      "M6: the daemon starts the scheduler loop under the supervisor and writes the restart count to daemon")

# §8.2 spawn line
CAP = {}
real_popen = cl.subprocess.Popen


class CapPopen:
    def __init__(self, args, **kw):
        CAP["args"], CAP["kw"] = args, kw
        self.pid = 1


cl.subprocess.Popen = CapPopen
os.environ["BLAVE_SCHEDULED_RUN"] = "1"
os.environ["DATA_FOO_KEY"] = "secret"
REAL_SPAWN("ud_spawn001", "now")
cl.subprocess.Popen = real_popen
os.environ.pop("BLAVE_SCHEDULED_RUN")
os.environ.pop("DATA_FOO_KEY")
a, kw = CAP.get("args", []), CAP.get("kw", {})
env = kw.get("env", {})
check(a[1:3] == ["-I", "-c"] and a[-3:] == [WS, "ud_spawn001", "now"] and "from lib.collect import main" in a[3],
      "§8.1: spawned as python -I -c '…lib.collect main run…' <workspace> <id> <trigger>")
check(env.get("BLAVE_COLLECT_JOB") == "ud_spawn001" and "BLAVE_SCHEDULED_RUN" not in env and "DATA_FOO_KEY" not in env
      and env.get("BLAVE_AGENT_LOCAL") == "1", "§8.1: env carries BLAVE_COLLECT_JOB, not BLAVE_SCHEDULED_RUN, no DATA_ keys")
check(env.get("BLAVE_USER_DATA") == "1" and "BLAVE_USER_DATA" not in cl._LOCAL_ENV_PASS
      and "BLAVE_USER_DATA" not in cl._local_child_env(), "§8.1: the switch reaches the collection run only, never a strategy or report child")
check((kw.get("start_new_session") is True) if os.name != "nt" else bool(kw.get("creationflags", 0) & subprocess.CREATE_NEW_PROCESS_GROUP),
      "§8.1: own session / process group (so the kill reaches the whole tree)")

# §8.2: 180 s → kill the tree (shortened to 1 s here)
PIDF = os.path.join(BASE, "grandchild.pid")
code = ("import subprocess, sys, time\n"
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({PIDF!r}, 'w').write(str(p.pid))\n"
        "time.sleep(60)\n")
cl._collect_spawn = lambda data_id, trigger: real_popen([sys.executable, "-c", code], start_new_session=True)
cl.COLLECT_RUN_MAX_S = 1
cl._collect_queue.append(("ud_slow0001", "now"))
cl._collect_worker_on = True
t0 = time.monotonic()
w = threading.Thread(target=cl._collect_worker)
w.start()
running_mid = None
for _ in range(50):
    time.sleep(0.05)
    if os.path.exists(PIDF):
        running_mid = cl.report_activity()["running"]
        break
w.join(40)
gpid = int(open(PIDF).read()) if os.path.exists(PIDF) else None
time.sleep(0.3)
alive = True
try:
    os.kill(gpid, 0)
except (OSError, TypeError):
    alive = False
check(gpid and not alive and time.monotonic() - t0 < 30, "§8.2: a run over the limit is killed with its whole tree (grandchild gone)")
check(running_mid is True and cl.report_activity()["running"] is False, "B9: report_activity running while a collection run is alive, false after")
cl.COLLECT_RUN_MAX_S = 180

# B9: collection slots never move next_due_at
cl._report_jobs_wanted = lambda: {}
fresh()
at(2026, 12, 3, 14, 0)
job("ud_hour0001", cron="5 * * * *")
cl._collect_spawn = lambda data_id, trigger: (STARTED.append((data_id, trigger)), FakeProc(data_id, trigger))[1]
tick()
check(cl.report_activity()["next_due_at"] is None, "B9: an armed hourly collection script does not count toward next_due_at")

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{'all ok' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
