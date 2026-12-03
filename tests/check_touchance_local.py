"""達錢 TOUCHANCE on the desktop app, the daemon side (runtime/touchance_local.py + local_daemon / command_listener /
portfolio_reporter wiring; spec touchance-live-tail-2026-12-03 §12 A6). No network, no TOUCHANCE: the worker is a
stand-in script with the real file name.

  1. dispatch: refused off the desktop, off Windows, on any other shape; a local-only daemon command the app's main
     process alone sends (local_daemon.LOCAL_ONLY, shell/daemon.js MAIN_ONLY_COMMANDS), never in the api's list
  2. check: a Deferred (the queue behind it is not held — a stop goes through while it runs; a second check is BUSY);
     the status keeps codes and numbers only; with the worker running it reads the snapshot (--snapshot: no second
     LOGIN); busy cleared after
  3. start: `wanted` on disk, the worker a child; a restarted daemon (resume) starts it again
  4. stop: the worker's stdin closed first (it logs out), `wanted` off, the snapshot removed
  5. supervise: exit NO_LIB_EXIT → not restarted, worker failed TC_NO_LIB; any other exit → restarted; a worker left by
     a dead daemon is reaped; the daemon's shutdown stops it; worker.status follows the snapshot (ok + ok_at / code)
  6. the tick's flag (command_listener._tw_quote_flag) and the report's touchance_connect; this module imports no lib/

Run: cd blave-agent && .venv/bin/python tests/check_touchance_local.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="tclocal-")
WS = os.path.join(BASE, "workspace")
for d in ("lib", "state", "manager"):
    os.makedirs(os.path.join(WS, d))
with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
    f.write("{}")
FAKE = """import os, sys, time
ws = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
st = os.path.join(ws, "state")
mode = open(os.path.join(st, "fake_mode")).read().strip()
if mode.startswith("exit"):
    sys.exit(int(mode[4:]))
with open(os.path.join(st, "fake_started"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
sys.stdin.buffer.read()   # the daemon closes our stdin to ask us to stop
open(os.path.join(st, "fake_logout"), "w").write("1")
"""
with open(os.path.join(WS, "lib", "touchance_quote.py"), "w") as f:
    f.write(FAKE)
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["BLAVE_AGENT_LOCAL"] = "1"
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)
import command_listener as cl  # noqa: E402
import local_daemon as ld  # noqa: E402
import portfolio_reporter as pr  # noqa: E402
import touchance_local as tl  # noqa: E402

cl._sync_strategy_crons = lambda names: None
ST = os.path.join(WS, "state")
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


def mode(m):
    with open(os.path.join(ST, "fake_mode"), "w") as f:
        f.write(m)


def status():
    return tl.read_status() or {}


def wait_for(pred, s=5.0):
    end = time.time() + s
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return pred()


def dispatch(op, **extra):
    return cl.HANDLERS["touchance_local"](dict(op=op, **extra))


mode("run")
# ── 1. dispatch shape ──
check("1 touchance_local is local-only, never in the api's list", "touchance_local" in ld.LOCAL_ONLY and "touchance_local" not in ld.ALLOWED)
check("1 the listener routes it", "touchance_local" in cl.HANDLERS)
with open(os.path.join(ROOT, "shell", "daemon.js"), encoding="utf-8") as f:
    djs = f.read()
check("1 shell/daemon.js: main process only", re.search(r'MAIN_ONLY_COMMANDS = new Set\(\[[^\]]*"touchance_local"', djs) is not None)
check("1 off Windows: NOT_WINDOWS, nothing started", tl.IS_WINDOWS is False and code_of(lambda: dispatch("start")) == "NOT_WINDOWS"
      and not os.path.exists(os.path.join(ST, "fake_started")))
tl.IS_WINDOWS = True
os.environ["BLAVE_AGENT_LOCAL"] = "0"
check("1 off the desktop: NOT_LOCAL", code_of(lambda: dispatch("check")) == "NOT_LOCAL")
os.environ["BLAVE_AGENT_LOCAL"] = "1"
check("1 unknown op / extra key: BAD_ARGS", code_of(lambda: dispatch("order")) == "BAD_ARGS"
      and code_of(lambda: dispatch("check", symbol="x")) == "BAD_ARGS"
      and code_of(lambda: tl.local_dispatch("check", cl.Deferred)) == "BAD_ARGS")

# ── 2. check ──
gate, ran = threading.Event(), []


class R:
    def __init__(self, out):
        self.stdout, self.returncode = out.encode(), 0


def fake_run(argv, **kw):
    ran.append(argv)
    gate.wait(10)
    return R('noise\n{"alive": "ok", "quote": "ok", "match": "bad", "price": 22845.0, "price_at": 1795499100, '
             '"match_n": 300, "match_rate": 0.41, "SessionKey": "LEAK", "why": null, "raw": "x"}\n')


real_run = tl.subprocess.run
tl.subprocess.run = fake_run
t0 = time.time()
dfd = dispatch("check")
check("2 check answers a Deferred at once (the job has not run)", isinstance(dfd, cl.Deferred) and ran == [] and time.time() - t0 < 1
      and status().get("busy") == "check")
th = threading.Thread(target=cl._run_deferred, args=("c1", "touchance_local", dfd), daemon=True)
acks = []
real_ack = cl._send_ack
cl._send_ack = lambda *a, **k: acks.append(a)
th.start()
wait_for(lambda: ran)
t0 = time.time()
check("2 …while it runs, the same queue's next command goes through at once", dispatch("stop") == {"worker": "stopped"} and time.time() - t0 < 2)
check("2 …and a second check is BUSY", code_of(lambda: dispatch("check")) == "BUSY")
gate.set()
th.join(5)
c = status().get("check") or {}
check("2 the check section: codes and numbers only (no SessionKey, no raw text)",
      c.get("alive") == "ok" and c.get("quote") == "ok" and c.get("match") == "bad" and c.get("match_rate") == 0.41
      and c.get("match_n") == 300 and c.get("price") == 22845.0 and "SessionKey" not in c and "raw" not in c and "LEAK" not in json.dumps(status()), c)
check("2 no worker running → its own session (no --snapshot)", ran[0][-1] == "--check")
check("2 busy cleared, the ack sent", status().get("busy") is None and acks and acks[-1][2] is True, (status().get("busy"), acks))
cl._send_ack = real_ack

# ── 3. start / resume ──
tl.LOCAL_RESPAWN_S = 0
r = dispatch("start")
check("3 start: wanted on disk, the worker a child (--stdin-stop)", r == {"worker": "started"} and status().get("wanted") is True
      and wait_for(lambda: os.path.exists(os.path.join(ST, "fake_started"))) and tl.local_info() == {"wanted": True, "worker_running": True})
check("3 the worker has a pid file", os.path.exists(os.path.join(ST, "touchance_worker.pid")))
ran.clear()
gate.set()
tl.run_check()
check("2 with the worker running the check reads its snapshot (--snapshot): no second LOGIN", ran and ran[0][-2:] == ["--check", "--snapshot"], ran)
tl.subprocess.run = real_run
# a restarted daemon: a new supervisor, resume() starts the worker again from `wanted`
old = tl._LOCAL["worker"]
old.stop("test")
os.remove(os.path.join(ST, "fake_started"))
tl._LOCAL["worker"] = tl._LocalWorker()
tl._update(busy="check")
tl.resume()
check("3 resume (daemon restart): wanted → the worker starts again, a stale busy is cleared",
      wait_for(lambda: os.path.exists(os.path.join(ST, "fake_started"))) and tl._LOCAL["worker"].running() and status().get("busy") is None)

# ── 5. supervise ──
snap_path = os.path.join(ST, "touchance_bars_TXF_1m.json")
with open(snap_path, "w") as f:
    json.dump({"ok": True, "error": None, "written_at": int(time.time()), "rows": []}, f)
tl._LOCAL["watched"] = 0
tl.local_tick()
w = status().get("worker") or {}
check("5 worker.status ok once the worker wrote an ok snapshot (ok_at: the app's tc_connected)", w.get("status") == "ok" and isinstance(w.get("ok_at"), int), w)
with open(snap_path, "w") as f:
    json.dump({"ok": False, "error": "TC_NOT_RUNNING", "written_at": int(time.time()), "rows": []}, f)
tl._LOCAL["watched"] = 0
tl.local_tick()
w = status().get("worker") or {}
check("5 …and the code when it writes a failure", w.get("status") == "error" and w.get("error") == "TC_NOT_RUNNING", w)
with open(snap_path, "w") as f:
    json.dump({"ok": False, "error": "some raw text from TOUCHANCE", "written_at": int(time.time()), "rows": []}, f)
tl._LOCAL["watched"] = 0
tl.local_tick()
check("5 …an unknown error is only ever a code (TC_DOWN)", (status().get("worker") or {}).get("error") == "TC_DOWN")
for conn, want in (("subscribed", "ok"), ("in", "ok"), ("out", "closed")):
    with open(snap_path, "w") as f:
        json.dump({"ok": False, "error": "TC_NOT_RUNNING", "paused": "closed", "conn": conn, "written_at": int(time.time()),
                   "rows": [[1795499100, 1.0, 2.0, 0.5, 1.5, 3]]}, f)
    tl._LOCAL["watched"] = 0
    tl.local_tick()
    w = status().get("worker") or {}
    check(f"5 outside the session with the link {conn}: worker {want} (market closed is normal), the last bar kept for the page",
          w.get("status") == want and w.get("error") is None and w.get("last_at") == 1795499100 and w.get("last_close") == 1.5, w)

# ── 4. stop ──
r = dispatch("stop")
check("4 stop: the worker's stdin closed first (it logged out on its own), wanted off, snapshot removed",
      r == {"worker": "stopped"} and wait_for(lambda: os.path.exists(os.path.join(ST, "fake_logout")))
      and status().get("wanted") is False and not os.path.exists(snap_path) and not tl._LOCAL["worker"].running()
      and (status().get("worker") or {}).get("status") == "idle")

mode("exit4")
tl._update(wanted=True)
tl._LOCAL["worker"].start()
wait_for(lambda: tl._LOCAL["worker"].proc.poll() is not None)
for _ in range(3):
    tl.local_tick()
check("5 exit NO_LIB_EXIT (pyzmq missing): not restarted, worker failed TC_NO_LIB, wanted kept on disk",
      not tl._LOCAL["worker"].running() and tl._LOCAL["worker"].wanted is False
      and (status().get("worker") or {}).get("error") == "TC_NO_LIB" and status().get("wanted") is True, status())
mode("exit1")
tl._LOCAL["worker"].start()
first = tl._LOCAL["worker"].proc
wait_for(lambda: first.poll() is not None)
tl.local_tick()
tl.local_tick()
check("5 any other exit: restarted after LOCAL_RESPAWN_S", tl._LOCAL["worker"].proc is not first)
tl._LOCAL["worker"].stop("t")
mode("run")
# reap: a worker whose daemon died
p = subprocess.Popen([sys.executable, os.path.join(WS, "lib", "touchance_quote.py")], stdin=subprocess.PIPE, cwd=WS)
with open(os.path.join(ST, "touchance_worker.pid"), "w") as f:
    f.write(str(p.pid))
tl.reap_orphan(lambda pid: f"{sys.executable} {os.path.join(WS, 'lib', 'touchance_quote.py')}" if pid == p.pid else "")
check("5 a worker left by a dead daemon is reaped", wait_for(lambda: p.poll() is not None) and not os.path.exists(os.path.join(ST, "touchance_worker.pid")))
q = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
with open(os.path.join(ST, "touchance_worker.pid"), "w") as f:
    f.write(str(q.pid))
tl.reap_orphan(lambda pid: "python -c something else")
check("5 …another program on a reused pid is left alone", q.poll() is None)
q.kill()
tl._LOCAL["worker"].start()
tl.local_shutdown()
check("5 the daemon's shutdown stops the worker", not tl._LOCAL["worker"].running())

# ── 6. the flag, the report, the imports ──
tl._update(wanted=True)
check("6 Windows desktop, wanted → BLAVE_TW_QUOTE=touchance on the live tick", cl._tw_quote_flag() == {"BLAVE_TW_QUOTE": "touchance"})
env = cl._strategy_subprocess_env("live")
check("6 …in the live tick's environment", env.get("BLAVE_TW_QUOTE") == "touchance")
check("6 …never on a backtest's", "BLAVE_TW_QUOTE" not in cl._strategy_subprocess_env("backtest"))
tl._update(wanted=False)
check("6 not wanted → no flag", cl._tw_quote_flag() == {})
tl._update(wanted=True)
tl.IS_WINDOWS = False
check("6 not Windows → no flag", cl._tw_quote_flag() == {})
os.environ["BLAVE_AGENT_LOCAL"] = "0"
tl.IS_WINDOWS = True
check("6 a cloud machine → no flag", cl._tw_quote_flag() == {})
os.environ["BLAVE_AGENT_LOCAL"] = "1"
pr.WORKSPACE_STATE = ST
rep = pr._read_json(os.path.join(ST, "touchance_connect.json"))
src = open(os.path.join(ROOT, "runtime", "portfolio_reporter.py"), encoding="utf-8").read()
check("6 the report carries touchance_connect as written", isinstance(rep, dict) and 'report["touchance_connect"] = tcc' in src)
tsrc = open(os.path.join(ROOT, "runtime", "touchance_local.py"), encoding="utf-8").read()
check("6 runtime/touchance_local.py imports nothing from lib/ (the daemon's process is in the secret-code closure)",
      not re.search(r"^\s*(from lib|import lib)\b", tsrc, re.M) and "importlib" not in tsrc)
check("6 = lib/touchance_quote.NO_LIB_EXIT", tl.NO_LIB_EXIT == int(re.search(r"^NO_LIB_EXIT = (\d+)", open(
    os.path.join(ROOT, "lib", "touchance_quote.py"), encoding="utf-8").read(), re.M).group(1)))

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{'FAIL' if fails else 'OK'}: {len(fails)} failing")
sys.exit(1 if fails else 0)
