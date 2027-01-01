"""runtime/local_daemon.py — one reconciler per exchange account on the desktop (spec
desktop-multi-account-2026-12-17 §4.2, batch R1). No real reconciler: subprocess.Popen is a fake
child for the supervisor parts, a real interpreter only for the --run-reconciler wrapper.

  1. paths: the legacy account (with or without --account) and a one-account machine keep
     state/local_reconciler.lock / .pid; only an added account (`<venue>__aN`) gets
     state/local_reconcilers/<id>.lock / .pid. --account on a command line is read by whole token.
  2. wrapper: `--run-reconciler <script> [--president-stdin] [--account <id>]` and nothing else
     (anything else exits 2, never on to the daemon's start); BLAVE_ACCOUNT is in the environment
     before the first lib import; an agent turn's environment never carries it.
  3. one account: the supervisor's argv, env, stdin line, lock and pid file are today's.
  4. several: one per account, each with --account, its own lock and pid file; a crash restarts
     that one only; secrets only to the broker's owner; idle = all idle; info = the legacy one.
  5. 78: an account added under a one-account reconciler → planned again at once, the legacy
     account restarted with --account beside the new one, not counted as a crash; 78 again under
     an unchanged plan → the legacy account alone, the others paused, marker `runtime`.
  6. local_plan: the handshake is ACCOUNTS_CAPS and a workspace lib of LOCAL_ACCOUNTS_LIB (2) —
     lib 1 (the cloud's bar) is not enough here; unrunnable skipped (`venue`).
  7. stop: the machine's stop reaches every account at the same time (5 accounts well inside the
     app's 9 s); an account stopped by name stays stopped through later plans.
  8. command_listener: an account's delete stops its reconciler first (refused when it will not
     stop) and the cloud never asks the local host; _local_key_gates is the desktop's one gate set
     (Hyperliquid refused), the cloud bind never reaches it.
Run: cd blave-agent && .venv/bin/python tests/check_local_daemon_accounts.py
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.environ.get("CHECK_RUNTIME_DIR") or os.path.join(ROOT, "runtime")
BASE = tempfile.mkdtemp(prefix="local-daemon-accounts-")
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = BASE
WS = os.path.realpath(os.path.join(BASE, "workspace"))
os.makedirs(os.path.join(WS, "state"))
os.makedirs(os.path.join(WS, "manager"))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, RUNTIME)
import local_daemon as ld  # noqa: E402
import command_listener as cl  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg, flush=True)
    fails += 0 if cond else 1


J = os.path.join

# ── 1. paths ─────────────────────────────────────────────────────────────────
check(ld.reconciler_lock_rel(None) == ld.RECONCILER_LOCK == J("state", "local_reconciler.lock")
      and ld.reconciler_lock_rel("binance") == ld.RECONCILER_LOCK
      and ld.reconciler_pid_rel(None) == ld.reconciler_pid_rel("binance") == J("state", "local_reconciler.pid"),
      "[paths] no account and the legacy id: today's lock and pid file")
check(ld.reconciler_lock_rel("binance__a2") == J("state", "local_reconcilers", "binance__a2.lock")
      and ld.reconciler_pid_rel("binance__a2") == J("state", "local_reconcilers", "binance__a2.pid"),
      "[paths] an added account: state/local_reconcilers/<id>.lock|pid")
check(ld.account_rel(J("manager", "last_reconcile.json"), "okx__a3") == J("manager", "accounts", "okx__a3", "last_reconcile.json")
      and ld.account_rel(J("state", "execution", "round"), "okx") == J("state", "execution", "round")
      and ld.account_rel(J("state", "reconciler.pid"), "okx__a3") == J("state", "accounts", "okx__a3", "reconciler.pid"),
      "[paths] account_rel = lib/accounts.p")
check(ld.cmdline_accounts('"C:\\py.exe" "C:\\x\\local_daemon.py" --run-reconciler manager\\reconciler.py --account binance__a21')
      == ["binance__a21"] and "binance__a2" not in ld.cmdline_accounts("x --account binance__a21")
      and ld.cmdline_accounts("x --account=okx y") == ["okx"] and ld.cmdline_accounts("x reconciler.py") == [],
      "[paths] --account read by whole token (binance__a2 is not binance__a21)")

sys.path.insert(1, ROOT)
from lib import accounts as lib_accounts  # noqa: E402
import hang_watch  # noqa: E402
sys.path.remove(ROOT)
same = all(ld.account_rel(J(*rel.split("/")), a) == J(*lib_accounts.p(rel, a).split("/"))
           for a in (None, "binance", "binance__a2", "okx__a123")
           for rel in ("state/execution/round", "state/execution/hold", "state/reconciler.pid", "manager/last_reconcile.json"))
check(same and all(ld.account_rel(J("state", "execution", "hold"), a) == hang_watch.p(J("state", "execution", "hold"), a)
                   for a in (None, "binance", "binance__a2")),
      "[paths] account_rel = lib/accounts.p = hang_watch.p for every account kind")
check(ld.ACCOUNT_RE.pattern == lib_accounts.ACCOUNT_RE.pattern and ld._SCOPED_RE.pattern == lib_accounts._SCOPED_RE.pattern,
      "[paths] the id patterns are lib/accounts' own, character for character")

# ── 2. the wrapper ───────────────────────────────────────────────────────────
A = ld._reconciler_argv
check(A(["r.py"]) == ("r.py", False, None) and A(["r.py", "--president-stdin"]) == ("r.py", True, None)
      and A(["r.py", "--account", "binance__a2"]) == ("r.py", False, "binance__a2")
      and A(["r.py", "--president-stdin", "--account", "okx"]) == ("r.py", True, "okx"),
      "[wrapper] the shapes the daemon writes")
check(all(A(x) is None for x in (
    [], ["--account", "okx"], ["r.py", "junk"], ["r.py", "--account"], ["r.py", "--account", "Binance"],
    ["r.py", "--account", "okx\n"], ["r.py", "--account", "a"], ["r.py", "--account", "okx", "--president-stdin"],
    ["r.py", "--account", "okx", "x"], ["r.py", "--account", "../x"])),
      "[wrapper] anything else (bad id, wrong order, extras) refused")
try:
    rc = subprocess.run([sys.executable, J(RUNTIME, "local_daemon.py"), "--run-reconciler", "r.py", "junk"],
                        env=dict(os.environ, BLAVE_AGENT_LOCAL="1"), cwd=WS, stdin=subprocess.DEVNULL,
                        capture_output=True, text=True, timeout=30)
except subprocess.TimeoutExpired:   # it went on to run a daemon
    rc = types.SimpleNamespace(returncode="timeout", stderr="")
check(rc.returncode == 2 and "usage: --run-reconciler" in rc.stderr and not os.path.exists(J(WS, "state", "local_daemon.lock")),
      f"[wrapper] a malformed --run-reconciler exits 2, never starts a daemon (rc={rc.returncode})")

WW = os.path.realpath(os.path.join(BASE, "wrapper"))
os.makedirs(J(WW, "lib"))
os.makedirs(J(WW, "state"))
open(J(WW, "lib", "__init__.py"), "w").write(
    "import os\nopen(os.path.join('state', 'lib_saw'), 'w').write(os.environ.get('BLAVE_ACCOUNT', '-'))\n")
open(J(WW, "fake_reconciler.py"), "w").write(
    "import os, sys, lib\n"
    "open('state/script_saw', 'w').write(os.environ.get('BLAVE_ACCOUNT', '-') + '|' + ' '.join(sys.argv[1:]))\n"
    "os._exit(0)\n")


def wrapper(args, line=None):
    for f in ("lib_saw", "script_saw"):
        try:
            os.remove(J(WW, "state", f))
        except FileNotFoundError:
            pass
    env = {k: v for k, v in os.environ.items() if k != "BLAVE_ACCOUNT"}
    # stdin stays open (the daemon's pipe): its EOF would send the wrapper away before the script runs
    p = subprocess.Popen([sys.executable, J(RUNTIME, "local_daemon.py"), "--run-reconciler", "fake_reconciler.py"] + args,
                         cwd=WW, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if line is not None:
        p.stdin.write((line + "\n").encode())
        p.stdin.flush()
    try:
        rc = p.wait(60)
    finally:
        p.stdin.close()
    read = lambda f: open(J(WW, "state", f)).read() if os.path.exists(J(WW, "state", f)) else None  # noqa: E731
    return rc, read("lib_saw"), read("script_saw")


rc, lib_saw, script_saw = wrapper(["--president-stdin", "--account", "binance__a2"], line="{}")
check(rc == 0 and lib_saw == "binance__a2" and script_saw.startswith("binance__a2|")
      and script_saw.endswith("--account binance__a2"),
      f"[wrapper] --account: BLAVE_ACCOUNT set before the first lib import (the president line's), and the "
      f"script sees the same argv ({lib_saw!r}, {script_saw!r})")
rc, lib_saw, script_saw = wrapper([])
check(rc == 0 and lib_saw == "-" and script_saw == "-|--run-reconciler fake_reconciler.py",
      f"[wrapper] no --account: no BLAVE_ACCOUNT, today's argv ({lib_saw!r}, {script_saw!r})")

os.environ["BLAVE_ACCOUNT"] = "binance__a2"   # as if a reconciler's: none of its children keeps it
check("BLAVE_ACCOUNT" not in cl._local_child_env(), "[env] an agent turn's env (Mac allowlist) has no BLAVE_ACCOUNT")
real_name = cl.os.name
try:
    cl.os.name = "nt"
    win_env = cl._local_child_env()
finally:
    cl.os.name = real_name
check("BLAVE_ACCOUNT" not in win_env and win_env.get("BLAVE_AGENT_LOCAL") == "1",
      "[env] Windows denylist drops BLAVE_ACCOUNT too")
del os.environ["BLAVE_ACCOUNT"]

# ── fakes for the supervisor ─────────────────────────────────────────────────
spawned = []


class Child:
    """A reconciler as the POSIX supervisor sees it; terminate() → exits after `exit_after` s."""
    _next = 5000

    def __init__(self, argv, kw):
        Child._next += 1
        self.pid, self.returncode, self.argv, self.kw = Child._next, None, argv, kw
        self.account = ld.cmdline_accounts(" ".join(argv))[0] if "--account" in argv else None
        self.exit_after, self.written, self.log = EXIT_AFTER.get(self.account, 0.05), [], []
        me = self

        class In:
            closed = False

            def write(self, b):
                me.written.append(b)

            def flush(self):
                pass

            def close(self):
                self.closed = True
        self.stdin = In()

    def poll(self):
        return self.returncode

    def die(self, code):
        self.returncode = code

    def terminate(self):
        self.log.append("terminate")
        threading.Timer(self.exit_after, self.die, args=(-15,)).start()

    def wait(self, timeout=None):
        end = time.time() + (timeout or 0)
        while self.returncode is None and time.time() < end:
            time.sleep(0.02)
        if self.returncode is None:
            raise subprocess.TimeoutExpired("x", timeout)
        return self.returncode

    def kill(self):
        self.die(-9)


EXIT_AFTER = {}


def fake_popen(argv, **kw):
    c = Child(argv, kw)
    spawned.append(c)
    return c


ld.subprocess.Popen = fake_popen
ld.RESTART_DELAY_S = 0
SECRETS = {"president": "", "capital": ""}
import president_connect  # noqa: E402
import capital_local  # noqa: E402
president_connect.secret_line = lambda: SECRETS["president"]
capital_local.secret_line = lambda: SECRETS["capital"]
PLAN = {"v": ("single", [None], [])}
OWNERS = {}
TRIPPED = []


def plan_fn():
    v = PLAN["v"]
    if isinstance(v, Exception):
        raise v
    return v


def make_host(ws):
    return ld.AccountSupervisors(ws, lambda **kw: dict(kw), lambda pid: "", lambda **kw: kw,
                                 secret_line=ld.secret_line_all, plan=plan_fn,
                                 owner_of=lambda v: OWNERS.get(v, v), trip_account_halt=TRIPPED.append)


def running(host):
    return {k: s._proc for k, s in host._sups.items() if s._proc is not None and s._proc.poll() is None}


def ticks(host, n=3):
    for _ in range(n):
        host.tick()


# ── 3. one account: today's spawn ────────────────────────────────────────────
host = make_host(WS)
host.restart_reconciler()
c = spawned[-1]
check(list(host._sups) == [None] and c.argv == [sys.executable, os.path.abspath(ld.__file__), "--run-reconciler",
                                                   J("manager", "reconciler.py"), "--president-stdin"]
      and c.kw["env"] == {"BLAVE_PRESIDENT_LOCAL": "1"} and c.written == [b"{}\n"],
      f"[single] argv, env and stdin line are today's: {c.argv[2:]}")
check(open(J(WS, "state", "local_reconciler.pid")).read() == str(c.pid) and not os.path.exists(J(WS, "state", "local_reconcilers"))
      and host.info()["pid"] == c.pid and not host.multi() and host.infos() == {},
      "[single] pid file, status block (no `reconcilers`) as today")
ticks(host)
check(len(spawned) == 1, "[single] the plan every tick starts nothing more")
check(host.stop_reconciler(account="binance") is True and c.log == ["terminate"] and list(host._sups) == [None]
      and host._sups[None]._proc is None,
      "[single] stop by its legacy id = the one supervisor (no second one taking it for an orphan)")
host.restart_reconciler(account="binance")
c = spawned[-1]
check(len(spawned) == 2 and "--account" not in c.argv, "[single] restart by its legacy id: the same one, no --account")
check(host.stop_reconciler() is True and c.log == ["terminate"], "[single] stop: terminate first, as today")

# an added account's idle and its between-rounds respawn read its own files
import fcntl  # noqa: E402
sa = ld.ReconcilerSupervisor(WS, lambda **kw: dict(kw), lambda pid: "", lambda **kw: kw, account="binance__a2")
single_path = J(WS, "state", "accounts", "binance__a2", "reconciler.pid")
os.makedirs(os.path.dirname(single_path), exist_ok=True)
legacy_fd = os.open(J(WS, "state", "reconciler.pid"), os.O_CREAT | os.O_RDWR, 0o600)
fcntl.flock(legacy_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
idle_legacy_held = sa.idle_for_sure()
fd = os.open(single_path, os.O_CREAT | os.O_RDWR, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
idle_own_held = sa.idle_for_sure()
os.close(fd)
os.close(legacy_fd)
check(idle_legacy_held is True and idle_own_held is False,
      "[idle] an added account's idle looks at its own singleton, not the legacy one")
marker = J(WS, "state", "accounts", "binance__a2", "execution", "round")
os.makedirs(os.path.dirname(marker), exist_ok=True)
open(marker, "w").write("1")
resp = []
sa.respawn_if_running = lambda why: resp.append(why)
th = sa.respawn_when_idle("keys", wait_s=10, poll_s=0.05)
time.sleep(0.3)
held_hold = os.path.exists(J(WS, "state", "accounts", "binance__a2", "execution", "hold"))
legacy_hold = os.path.exists(J(WS, "state", "execution", "hold"))
os.remove(marker)
th.join(5)
check(held_hold and not legacy_hold and resp == ["keys"],
      "[idle] its respawn waits on its own round marker and holds its own rounds (state/accounts/<id>/execution/)")

# ── 4. several accounts ──────────────────────────────────────────────────────
WS2 = os.path.realpath(os.path.join(BASE, "ws2"))
os.makedirs(J(WS2, "state"))
spawned.clear()
PLAN["v"] = ("accounts", ["binance", "binance__a2", "okx__a3"], [])
OWNERS.update(president="okx__a3")
SECRETS["president"] = json.dumps({"president_pw": "x"})
host = make_host(WS2)
host.restart_reconciler()
by = {c.account: c for c in spawned}
check(sorted(by) == ["binance", "binance__a2", "okx__a3"] and all(c.argv[-2:] == ["--account", a] for a, c in by.items()),
      "[accounts] one reconciler per account, each with --account <id>")
check(open(J(WS2, "state", "local_reconciler.pid")).read() == str(by["binance"].pid)
      and open(J(WS2, "state", "local_reconcilers", "binance__a2.pid")).read() == str(by["binance__a2"].pid)
      and open(J(WS2, "state", "local_reconcilers", "okx__a3.pid")).read() == str(by["okx__a3"].pid)
      and os.path.exists(J(WS2, "state", "local_reconcilers", "okx__a3.lock")),
      "[accounts] legacy keeps state/local_reconciler.pid; the added ones under local_reconcilers/")
check("--president-stdin" in by["okx__a3"].argv and json.loads(by["okx__a3"].written[0]) == {"president_pw": "x"}
      and by["okx__a3"].kw["env"] == {"BLAVE_PRESIDENT_LOCAL": "1"}
      and all("--president-stdin" not in by[a].argv and not by[a].written and by[a].kw["env"] == {}
              for a in ("binance", "binance__a2")),
      "[accounts] 統一 / 群益 keys go only to the owner's reconciler; the others get no line at all")
check(host.multi() and host.info()["pid"] == by["binance"].pid and sorted(host.infos()) == ["binance", "binance__a2", "okx__a3"],
      "[accounts] info() is the legacy account's; infos() has every one")
check(host.idle_for_sure() is False, "[accounts] idle only when every one is")
a2 = by["binance__a2"]
a2.die(1)
before = dict(running(host))
ticks(host)
now = running(host)
check(now["binance"] is before["binance"] and now["okx__a3"] is before["okx__a3"] and now["binance__a2"] is not a2
      and host._sups["binance__a2"].restarts == 1 and host._sups["binance"].restarts == 0,
      "[accounts] a crash restarts that account's reconciler only")
resp = []
for k, s in host._sups.items():
    s.respawn_when_idle = (lambda key: (lambda why: resp.append(key)))(k)
host.respawn_when_idle("統一期貨 credentials handed over", venue="president")
check(resp == ["okx__a3"], f"[accounts] new 統一 keys respawn the owner only: {resp}")

# a2 stopped by name (its delete): stays stopped through later plans until it leaves the plan
check(host.stop_reconciler(account="binance__a2") is True and "binance__a2" not in running(host), "[accounts] stop one by name")
host.kick_plan()
ticks(host)
check("binance__a2" not in running(host) and {"binance", "okx__a3"} <= set(running(host)),
      "[accounts] an account stopped by name is not brought back by the next plan")
PLAN["v"] = ("accounts", ["binance", "okx__a3"], [])
host.kick_plan()
ticks(host)
check("binance__a2" not in host._sups and "binance__a2" not in host._held, "[accounts] gone from the plan → forgotten")
check(host.stop_reconciler(account="bybit__a9") is True, "[accounts] stop by name for an account not planned yet")
PLAN["v"] = ("accounts", ["binance", "okx__a3", "bybit__a9"], [])
host.kick_plan()
ticks(host)
check("bybit__a9" in host._sups and "bybit__a9" not in running(host),
      "[accounts] …it is not started when it enters the plan")
host.restart_reconciler(account="bybit__a9")
check("bybit__a9" in running(host) and "bybit__a9" not in host._held, "[accounts] restarted by name: runs again")

# the machine's stop: every one, at the same time (5 accounts, 2 s each to leave)
WS3 = os.path.realpath(os.path.join(BASE, "ws3"))
os.makedirs(J(WS3, "state"))
ids5 = ["binance", "binance__a2", "okx__a3", "bybit__a4", "gateio__a5"]
PLAN["v"] = ("accounts", ids5, [])
for a in ids5:
    EXIT_AFTER[a] = 2.0
host5 = make_host(WS3)
host5.restart_reconciler()
t0 = time.time()
ok = host5.stop_reconciler("the daemon is shutting down")
took = time.time() - t0
check(ok is True and not running(host5) and took < 9 - 1,
      f"[stop] 5 accounts stopped together in {took:.1f}s (the app's budget is 9 s; one after another would be 10 s)")
PLAN["v"] = ("accounts", ids5 + ["okx__a6"], [])   # an account added while stopped
host5.kick_plan()
ticks(host5)
check(not running(host5), "[stop] the machine's stop holds through later plans, an account added meanwhile included")
EXIT_AFTER.clear()

# ── 4c. one account ↔ several: the original account's reconciler runs on as it was ──────────
BOTH, ONE, N = ("accounts", ["binance", "okx__a2"], []), ("single", [None], []), 0


def carried(first, start, then):
    """Which reconcilers run after the plan goes first → then, started by `start` on the first."""
    global N
    N += 1
    ws = os.path.realpath(os.path.join(BASE, f"carry{N}"))
    os.makedirs(J(ws, "state"))
    PLAN["v"] = first
    h = make_host(ws)
    h.replan()
    start(h)
    PLAN["v"] = then
    h.replan()
    ticks(h, 4)
    got = sorted(str(k) for k in running(h))
    h.stop_reconciler()
    return got


def only_a2_stopped(h):   # started as a whole, the original account then stopped by name
    h.restart_reconciler()
    h.stop_reconciler(account="binance")


def unbinds_a2(h):   # only the original account was started, then the other one is removed
    h.restart_reconciler(account="binance")
    h.stop_reconciler(account="okx__a2")


for label, first, start, then, want in (
        ("only the original account started, the other removed: it runs on", BOTH, unbinds_a2, ONE, ["None"]),
        ("only the other one started, then removed: the original account stays stopped", BOTH,
         lambda h: h.restart_reconciler(account="okx__a2"), ONE, []),
        ("nothing started, one removed: nothing runs", BOTH, lambda h: None, ONE, []),
        ("one account running, a second added: the first runs on, the new one is not started", ONE,
         lambda h: h.restart_reconciler(account="binance"), BOTH, ["binance"]),
        ("one account stopped, a second added: nothing runs", ONE, lambda h: None, BOTH, []),
        ("one account started by the whole machine's button, a second added: both run, as before", ONE,
         lambda h: h.restart_reconciler(), BOTH, ["binance", "okx__a2"]),
        ("started on its own among several, a third added: that one is not started", BOTH,
         lambda h: h.restart_reconciler(account="binance"), ("accounts", ["binance", "okx__a2", "bybit__a3"], []), ["binance"])):
    got = carried(first, start, then)
    check(got == want, f"[carry] {label}: {got}")
PLAN["v"] = BOTH
WS_T = os.path.realpath(os.path.join(BASE, "trading"))
os.makedirs(J(WS_T, "state"))
host = make_host(WS_T)
host.replan()
host.restart_reconciler(account="okx__a2")
before = [host.trading(a) for a in ("binance", "okx__a2", "bybit__a9")]
running(host)["okx__a2"].die(1)
check(before == [False, True, False] and host.trading("okx__a2") is True,
      "[carry] trading(): the account's own program, one about to be brought back after a crash included")
a2 = running(host).get("okx__a2")
ticks(host, 4)
a2 = running(host)["okx__a2"]
host.restart_reconciler(account="binance")
check(running(host)["okx__a2"] is a2 and "binance" in running(host), "[carry] starting one account leaves the other's process as it is")
host.stop_reconciler()

# ── 5. 78: an account appears under a one-account reconciler ─────────────────
WS4 = os.path.realpath(os.path.join(BASE, "ws4"))
os.makedirs(J(WS4, "state"))
spawned.clear()
SECRETS["president"] = ""
PLAN["v"] = ("single", [None], [])
host = make_host(WS4)
host.restart_reconciler()
first = spawned[-1]
PLAN["v"] = ("accounts", ["binance", "binance__a2"], [])
first.die(78)
ticks(host, 4)
now = running(host)
check(sorted(now) == ["binance", "binance__a2"] and now["binance"].argv[-2:] == ["--account", "binance"]
      and host._sups["binance"].restarts == 0 and host._sups["binance__a2"].restarts == 0
      and not os.path.exists(J(WS4, ld.ACCOUNTS_MISSING)),
      "[78] planned again at once: legacy restarted with --account beside the new one, not a crash, no notice")
TRIPPED.clear()
host._sups["binance__a2"]._proc.die(78)
ticks(host, 2)
host._sups["binance__a2"]._respawn_at = 0   # its own 60 s wait, skipped here
ticks(host, 2)
check("binance__a2" in running(host) and host.plan[0] == "accounts", "[78] once under a plan: planned again, same plan")
host._sups["binance__a2"]._proc.die(78)
ticks(host, 3)
check(host.plan == ("legacy", ["binance"], ["binance__a2"]),
      f"[78] a second 78 under the same plan turns the plan legacy ({host.plan})")
mark = json.load(open(J(WS4, ld.ACCOUNTS_MISSING))) if os.path.exists(J(WS4, ld.ACCOUNTS_MISSING)) else None
check(host.plan == ("legacy", ["binance"], ["binance__a2"]) and sorted(running(host)) == ["binance"]
      and mark == {"reason": "runtime", "accounts": ["binance__a2"]} and TRIPPED == ["binance__a2"],
      f"[78] again under the same plan → legacy alone, the added one paused, marker runtime ({host.plan})")
m1 = os.stat(J(WS4, ld.ACCOUNTS_MISSING)).st_mtime_ns
time.sleep(0.02)
host.replan()
check(os.stat(J(WS4, ld.ACCOUNTS_MISSING)).st_mtime_ns == m1, "[78] the marker is rewritten only when it changes")
PLAN["v"] = ("accounts", ["binance", "binance__a2", "okx__a3"], [])
host.replan()
check(host.plan[0] == "accounts" and not os.path.exists(J(WS4, ld.ACCOUNTS_MISSING)),
      "[78] the accounts changed → the plan gets its own chance again, marker gone")
host._account_exit(None)
host._refused_at -= ld.REFUSED_WINDOW_S + 1   # the first 78 was long ago
host._account_exit(None)
host.replan()
check(host.plan[0] == "accounts", "[78] two 78s far apart under one plan are not \"no handshake\"")
PLAN["v"] = ("accounts", ["binance"], ["paper__a2"])
host.replan()
check(json.load(open(J(WS4, ld.ACCOUNTS_MISSING))) == {"reason": "venue", "accounts": ["paper__a2"]},
      "[plan] an unrunnable account: marker `venue`")
PLAN["v"] = ("legacy", ["binance"], [])
TRIPPED.clear()
for _ in range(6):   # command acks and 78s ask for plans too: none of them counts
    host.replan()
burst = host.plan
host.replan(timed=True)
host.replan(timed=True)
kept = host.plan
host.replan(timed=True)
check(burst == ("accounts", ["binance"], ["paper__a2"]), "[plan] a burst of asked-for plans is never a rollback")
check(kept == ("accounts", ["binance"], ["paper__a2"]) and host.plan == ("legacy", ["binance"], []),
      f"[plan] no handshake where it held: {ld.ROLLBACK_MISSES} timed plans ({ld.ACCOUNT_REPLAN_S}s apart) in a row, then legacy")
PLAN["v"] = ("accounts", ["binance"], ["paper__a2"])
host.replan()
PLAN["v"] = RuntimeError("broken lib")
host.replan()
check(host.plan == ("accounts", ["binance"], ["paper__a2"]), "[plan] a plan that cannot be read keeps the last one")
host.stop_reconciler()
# code-auditor int025 P3-A: the first plan since the daemon started cannot be read — no default one-reconciler plan
fresh = make_host(WS4)
n_spawn = len(spawned)
try:
    fresh.restart_reconciler()
    got = "started"
except RuntimeError as e:
    got = str(e)
check(got.startswith("no exchange account here can be started") and fresh.plan == ("single", [], []) and not fresh._sups
      and len(spawned) == n_spawn,
      f"[plan] the first plan unreadable (a start on a broken accounts.json): no reconciler, the start says why ({got})")
PLAN["v"] = ("single", [None], [])
fresh.restart_reconciler()
check(list(fresh._sups) == [None] and len(spawned) == n_spawn + 1, "[plan] …the plan read later: today's one reconciler")
PLAN["v"] = RuntimeError("broken lib")
fresh.replan()
check(fresh.plan == ("single", [None], []), "[plan] …after that a plan that cannot be read keeps the last one again")
fresh.stop_reconciler()

# orphans: the legacy pid file and every pid file under local_reconcilers/, nothing else
os.makedirs(J(WS4, "state", "local_reconcilers"), exist_ok=True)
for n in ("binance__a7.pid", "Bad__a1.pid", "x.lock", "okx.pid"):
    open(J(WS4, "state", "local_reconcilers", n), "w").write("1")
reaped = []
real_reap = ld.ReconcilerSupervisor.reap_orphan
ld.ReconcilerSupervisor.reap_orphan = lambda self: reaped.append(self.account) or True
make_host(WS4).reap_orphan()
ld.ReconcilerSupervisor.reap_orphan = real_reap
check(len(reaped) == 3 and set(reaped) == {None, "binance__a2", "binance__a7"},
      f"[orphan] reaped: the legacy file and every added account's pid file, bound or not; no junk names ({reaped})")

# the round watch looks at every account's own snapshot
d = types.SimpleNamespace(sup=types.SimpleNamespace(round_paths=lambda: {
    "binance": (J(WS4, "manager", "last_reconcile.json"), J(WS4, "state", "execution", "round")),
    "binance__a2": (J(WS4, "manager", "accounts", "binance__a2", "last_reconcile.json"),
                    J(WS4, "state", "accounts", "binance__a2", "execution", "round"))}),
    _reconcile_seen=None, dirty=threading.Event())
os.makedirs(J(WS4, "manager", "accounts", "binance__a2"))
ld.Daemon._reconcile_watch(d)
open(J(WS4, "manager", "accounts", "binance__a2", "last_reconcile.json"), "w").write("{}")
ld.Daemon._reconcile_watch(d)
check(d.dirty.is_set(), "[round watch] an added account's round end rebuilds the status file")

# nothing can be planned (two legacy ids, neither known as the original): a start is refused, not a silent success
PLAN["v"] = ("legacy", [], ["binance__a2"])
WS6 = os.path.realpath(os.path.join(BASE, "ws6"))
os.makedirs(J(WS6, "state"))
h6 = make_host(WS6)
try:
    h6.restart_reconciler()
    got = "started"
except RuntimeError as e:
    got = str(e)
check("could not be told" in got, f"[restart] nothing planned → refused ({got})")
PLAN["v"] = ("accounts", ["binance__a2", "okx__a3"], [])
h6.replan()
inf = h6.info()
check(inf["running"] is False and inf["wanted"] is False and inf["pid"] is None and set(inf) == set(
      ld.ReconcilerSupervisor(WS6, lambda **kw: {}, lambda pid: "", lambda **kw: kw).info()),
      "[info] no legacy account planned: every account's summed, the same keys (not one added account's)")
h6._sups["okx__a3"]._wanted = True
check(h6.info()["wanted"] is True, "[info] …any account wanted = wanted")

# P2-A: deleting one legacy id while another legacy id's reconciler holds the shared legacy lock
WS7 = os.path.realpath(os.path.join(BASE, "ws7"))
os.makedirs(J(WS7, "state"))
open(J(WS7, "state", "local_reconciler.pid"), "w").write("4242")
CMD = {"v": ""}
h7 = ld.AccountSupervisors(WS7, lambda **kw: dict(kw), lambda pid: CMD["v"], lambda **kw: kw, plan=plan_fn,
                           owner_of=lambda v: v)
PLAN["v"] = ("legacy", ["binance"], [])
h7.replan()
holder = os.open(J(WS7, ld.RECONCILER_LOCK), os.O_CREAT | os.O_RDWR, 0o600)
fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
killed = []
real_kill, real_cwd = ld.os.kill, ld._pid_cwd
ld._pid_cwd = lambda pid: WS7


def fake_kill(pid, sig):
    killed.append(pid)
    try:
        os.close(holder)
    except OSError:
        pass


ld.os.kill = fake_kill
CMD["v"] = "python local_daemon.py --run-reconciler manager/reconciler.py --account binance"
ok = h7.stop_reconciler(account="president")
check(ok is True and killed == [], "[P2-A] stopping an unplanned legacy id leaves another legacy id's reconciler alone")
sb = ld.ReconcilerSupervisor(WS7, lambda **kw: {}, lambda pid: "", lambda **kw: kw, account="binance")
s0 = ld.ReconcilerSupervisor(WS7, lambda **kw: {}, lambda pid: "", lambda **kw: kw)
on = lambda sup, tail: sup._account_on("x reconciler.py" + tail)  # noqa: E731
check(on(sb, "") and on(sb, " --account binance") and not on(sb, " --account president")
      and not on(sb, " --account binance__a2") and on(s0, " --account president") and on(s0, ""),
      "[P2-A] a named legacy supervisor knows only itself (or none); the unnamed one any legacy id")
CMD["v"] = "python local_daemon.py --run-reconciler manager/reconciler.py --account president"
ok = h7.stop_reconciler(account="president")
check(ok is True and killed == [4242], f"[P2-A] …its own orphan is still stopped ({killed})")
ld.os.kill, ld._pid_cwd = real_kill, real_cwd

# S4: the daemon declares it runs one supervisor per account
src_ld = open(J(RUNTIME, "local_daemon.py"), encoding="utf-8").read()
run_src = src_ld[src_ld.index("    def run(self, watch_parent):"):]
check(cl.LOCAL_ACCOUNTS_READY is False and "cl.LOCAL_ACCOUNTS_READY = True" in run_src
      and run_src.index("cl._LOCAL_HOST = self.sup") < run_src.index("cl.LOCAL_ACCOUNTS_READY = True")
      and "self.sup = AccountSupervisors(" in src_ld,
      "[S4] off until the daemon registers its per-account supervisor, then on")

# ── 4b. the eight call sites (spec §4.2 table), one assertion each ──────────────
import reconciler_presence as rp  # noqa: E402
import portfolio_reporter as pr  # noqa: E402
asked = []


class RecHost:
    def stop_reconciler(self, why=None, account=None):
        asked.append(("stop", account))
        return True

    def restart_reconciler(self, why=None, account=None):
        asked.append(("restart", account))


saved = {k: getattr(cl, k) for k in ("_local_mode", "_LOCAL_HOST", "_bound_venue", "_contracts_start_block",
                                     "_routing_block", "_register_reconciler_deployment")}
cl._local_mode = lambda: True
cl._LOCAL_HOST = RecHost()
cl._bound_venue = lambda: True
cl._contracts_start_block = cl._routing_block = lambda: None
cl._register_reconciler_deployment = lambda: None
cl._stop_reconciler()
cl._restart_reconciler({})
check(asked[:1] == [("stop", None)], f"[sites 1] the machine's unbind stops every account ({asked})")
check(asked[-1:] == [("restart", None)], f"[sites 2] the machine's restart restarts every account ({asked})")
for k, v in saved.items():
    setattr(cl, k, v)

WS8 = os.path.realpath(os.path.join(BASE, "ws8"))
os.makedirs(J(WS8, "state"))
PLAN["v"] = ("accounts", ["binance", "capital__a2"], [])
h8 = make_host(WS8)
h8.replan()
h8._sups["capital__a2"].idle_for_sure = lambda: False   # its reconciler is up
saved = (cl._local_mode, cl._LOCAL_HOST)
cl._local_mode, cl._LOCAL_HOST = (lambda: True), h8
absent_busy = cl.reconciler_absent()
h8._sups["capital__a2"].idle_for_sure = lambda: True
h8._sups["binance"].idle_for_sure = lambda: True
absent_idle = cl.reconciler_absent()
cl._local_mode, cl._LOCAL_HOST = saved
src_cl = open(J(RUNTIME, "command_listener.py"), encoding="utf-8").read()
fb = src_cl[src_cl.index("def _route_first_bind("):]
check(absent_busy is False and absent_idle is True and "reconciler_absent()" in fb[:fb.index("\ndef ")],
      "[sites 3] first-bind routing: no reconciler of any account may be up")
am = src_cl[src_cl.index("    if if_idle and not reconciler_absent():"):][:80]
check(absent_busy is False and "reconciler_absent()" in am,
      "[sites 4] amounts if_idle: any account's reconciler up = not idle (multi-account turns it off anyway)")


class TwHost:
    ws = WS

    def __init__(self, busy=()):
        self.busy = set(busy)

    def multi(self):
        return True

    def tw_accounts(self):
        return ["capital__a2"]

    def account_files(self, account):
        return ld.AccountSupervisors.account_files(self, account)

    def idle_for_sure(self, account=None):
        return account not in self.busy


def caps_for(account, caps, hb=True):
    hbp, lastp, _ = TwHost().account_files(account)
    os.makedirs(os.path.dirname(hbp), exist_ok=True)
    os.makedirs(os.path.dirname(lastp), exist_ok=True)
    json.dump({"caps": caps}, open(lastp, "w"))
    if hb:
        open(hbp, "w").write("")
    elif os.path.exists(hbp):
        os.remove(hbp)


real_host = rp.LOCAL_HOST
os.environ["BLAVE_AGENT_LOCAL"] = "1"
caps_for("binance", ["contract_override", "rollover_halt_freeze", "halt_freeze"])   # the legacy one says yes
caps_for("capital__a2", [])                                                          # the 台指期 account says no
rp.LOCAL_HOST = TwHost()
sw_no, ro_no = pr.can_switch_contract(), pr.can_hold_rollover_in_halt()
fr_no = pr._account_halt("capital__a2", True)["freeze"]
caps_for("capital__a2", ["contract_override", "rollover_halt_freeze", "halt_freeze"])
sw_yes, ro_yes = pr.can_switch_contract(), pr.can_hold_rollover_in_halt()
fr_yes = pr._account_halt("capital__a2", False)["freeze"]
caps_for("capital__a2", [], hb=False)                                                # stopped: its own presence
rp.LOCAL_HOST = TwHost(busy={"capital__a2"})
sw_busy = pr.can_switch_contract()
rp.LOCAL_HOST = TwHost()
sw_absent = pr.can_switch_contract() == pr._ws_lib_contract_override()
check(sw_no is False and sw_yes is True and sw_busy is False and sw_absent,
      "[sites 6] contract switch: the 台指期 account's own reconciler answers, not the legacy one's")
check(ro_no is False and ro_yes is True, "[sites 8] rollover under HALT: the 台指期 account's own reconciler")
check(fr_no is False and fr_yes is True, "[sites 7] halt_freezes per account: that account's own reconciler")
rp.LOCAL_HOST = None
check(pr.can_switch_contract() is True, "[sites 6] one-account view (no multi host): the legacy reconciler, as before")
rp.LOCAL_HOST = TwHost(busy={"capital__a2"})
hold = J(WS, "state", "accounts", "capital__a2", "execution", "hold")
os.makedirs(os.path.dirname(hold), exist_ok=True)
free = rp.account_absent(TwHost(), "capital__a2")
open(hold, "w").write("1")
held = rp.account_absent(TwHost(), "capital__a2")
os.remove(hold)
hbp = TwHost().account_files("capital__a2")[0]
open(hbp, "w").write("")
beating = rp.account_absent(TwHost(), "capital__a2")
os.remove(hbp)
check(free is True and held is False and beating is False,
      "[sites] one account's absence: its own update hold and its own fresh heartbeat both say \"maybe running\"")
rp.LOCAL_HOST = real_host
del os.environ["BLAVE_AGENT_LOCAL"]

# ── 6. local_plan ────────────────────────────────────────────────────────────
WS5 = os.path.realpath(os.path.join(BASE, "ws5"))
os.makedirs(J(WS5, "lib"))
ROWS = {"binance": {"bound": True}, "binance__a2": {"bound": True}, "paper__a3": {"bound": True},
        "okx__a4": {"bound": False}}
acc = types.SimpleNamespace(multi_account=lambda: True, accounts=lambda: ROWS, asleep=lambda a: False,
                            unrunnable=lambda ids: [a for a in ids if a.startswith("paper")])
fcl = types.SimpleNamespace(_accounts_lib=lambda: acc, _in_workspace=lambda fn, *a: fn(*a), ACCOUNTS_CAPS=1)


def lib_version(n):
    open(J(WS5, "lib", "accounts.py"), "w").write(f"import os\nACCOUNTS_VERSION = {n}\n")


lib_version(2)
acc.ACCOUNTS_VERSION = 2
check(ld.local_plan(fcl, WS5) == ("accounts", ["binance", "binance__a2"], ["paper__a3"]),
      "[local_plan] lib 2 + ACCOUNTS_CAPS: one per bound account, unrunnable skipped")
lib_version(1)
check(ld.local_plan(fcl, WS5) == ("legacy", ["binance"], ["binance__a2", "paper__a3"]),
      "[local_plan] lib 1 (the cloud's bar) is no handshake here: the legacy account only")
lib_version(2)
acc.ACCOUNTS_VERSION = 1
check(ld.local_plan(fcl, WS5)[0] == "legacy", "[local_plan] file 2 but the loaded module 1 (a hand edit): the older decides")
acc.ACCOUNTS_VERSION = 2
fcl.ACCOUNTS_CAPS = 0
check(ld.local_plan(fcl, WS5)[0] == "legacy", "[local_plan] no ACCOUNTS_CAPS: no handshake")
fcl.ACCOUNTS_CAPS = 1
acc.multi_account = lambda: False
check(ld.local_plan(fcl, WS5) == ("single", [None], []), "[local_plan] one account: single")
class _Unreadable(RuntimeError):
    pass


def _bad_listed():
    raise _Unreadable("manager/accounts.json unreadable")


acc.check_listed = _bad_listed
try:
    ld.local_plan(fcl, WS5)
    got = "answered"
except _Unreadable:
    got = "raised"
del acc.check_listed
check(got == "raised" and ld.local_plan(fcl, WS5) == ("single", [None], []),
      "[local_plan] accounts.json there but unreadable (lib check_listed raises): raises, the caller keeps its last plan "
      "(code-auditor int025 P3-2); a lib without check_listed plans as before")
fcl._accounts_lib = lambda: None
check(ld.local_plan(fcl, WS5) == ("single", [None], []), "[local_plan] a lib before accounts: single")
os.mkdir(J(WS5, ".env"))   # unreadable as a file
try:
    ld.local_plan(fcl, WS5)
    got = "answered"
except RuntimeError as e:
    got = str(e)
check(".env unreadable" in got, f"[local_plan] .env unreadable: no plan (the last one stands), never \"no accounts\" ({got})")

# ── 8. command_listener ──────────────────────────────────────────────────────
calls = []


class Host:
    def __init__(self, ok):
        self.ok = ok

    def stop_reconciler(self, why=None, account=None):
        calls.append(account)
        return self.ok


class Reached(Exception):
    pass


def rows():
    raise Reached()


saved = {k: getattr(cl, k) for k in ("_known_account", "_accounts_lib", "_trip_account_halt", "_account_rows",
                                     "_local_mode", "_LOCAL_HOST")}
cl._known_account = lambda *a, **k: None
cl._accounts_lib = lambda: types.SimpleNamespace(remove_account=lambda a: None)
cl._trip_account_halt = lambda *a, **k: True
cl._account_rows = rows
cl._local_mode = lambda: True
cl._LOCAL_HOST = Host(False)
try:
    cl._remove_account("binance__a2", False)
    got = "no error"
except RuntimeError as e:
    got = str(e)
except Reached:
    got = "went on"
check(calls == ["binance__a2"] and "could not be stopped" in got,
      f"[delete] desktop: that account's reconciler stopped first; would not stop → nothing deleted ({got})")
cl._LOCAL_HOST = Host(True)
try:
    cl._remove_account("binance__a2", False)
    got = None
except Reached:
    got = "went on"
check(calls[-1] == "binance__a2" and got == "went on", "[delete] desktop: stopped → the delete goes on")
cl._LOCAL_HOST = None
tripped = []
cl._trip_account_halt = lambda *a, **k: tripped.append(a)
try:
    cl._remove_account("binance__a2", False)
    got = "no error"
except RuntimeError as e:
    got = str(e)
except Reached:
    got = "went on"
except Exception as e:   # anything else is not the refusal
    got = f"{type(e).__name__}: {e}"
check("could not be stopped" in got and tripped == [],
      f"[delete] desktop, not the daemon's process (no host): refused before even the pause is written ({got})")


class NoHost:
    def __getattr__(self, name):
        raise AssertionError("the cloud asked the local host")


cl._local_mode = lambda: False
cl._LOCAL_HOST = NoHost()
try:
    cl._remove_account("binance__a2", False)
    got = None
except Reached:
    got = "went on"
except AssertionError as e:
    got = str(e)
check(got == "went on", f"[delete] cloud: the local host is never asked ({got})")
for k, v in saved.items():
    setattr(cl, k, v)


def refused(fn, *a):
    try:
        fn(*a)
    except Exception as e:
        return str(e)
    return None


saved = {k: getattr(cl, k) for k in ("LOCAL_OPEN_VENUES", "_local_real_key_gate", "_local_mode", "_binance_bind_check",
                                     "_local_key_gates")}
seen = []
cl._local_real_key_gate = lambda vid, env, account=None: seen.append(("read", vid))
real_capital_gate = cl.capital_local.local_bind_gate
cl.capital_local.local_bind_gate = lambda env: seen.append(("capital",))
cl.LOCAL_OPEN_VENUES = frozenset({"PAPER", "BINANCE", "OKX", "CAPITAL"})
check("只開放模擬交易" in (refused(cl._local_key_gates, {"HYPERLIQUID"}, {}) or "")
      and "只開放模擬交易" in (refused(cl._local_key_gates, {"BITGET"}, {}) or "") and seen == [],
      "[gates] Hyperliquid and an unverified venue refused before any read")
check(refused(cl._local_key_gates, {"OKX"}, {}) is None and seen == [("read", "OKX")]
      and refused(cl._local_key_gates, {"PAPER"}, {}) is None and refused(cl._local_key_gates, {"BINANCE"}, {}) is None
      and seen == [("read", "OKX")], "[gates] OKX reads its account; paper and Binance (its own check) do not here")
refused(cl._local_key_gates, {"CAPITAL"}, {})
check(seen[-1] == ("capital",), "[gates] 群益 goes through its bind gate")
gated = []
cl._local_key_gates = lambda w, e, account=None: gated.append(w)


def stop_binance(env):
    raise Reached()


cl._binance_bind_check = stop_binance
env = {"BINANCE_API_KEY": "k", "BINANCE_SECRET_KEY": "s"}
cl._local_mode = lambda: False
try:
    cl._cmd_credentials({"env": dict(env)})
except Reached:
    pass
check(gated == [], "[gates] the cloud's bind never reaches the desktop gates")
cl._local_mode = lambda: True
try:
    cl._cmd_credentials({"env": dict(env)})
except Reached:
    pass
check(gated == [{"BINANCE"}], "[gates] the desktop's bind runs them, before Binance's own check")
for k, v in saved.items():
    setattr(cl, k, v)
cl.capital_local.local_bind_gate = real_capital_gate

print("\nall ok" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
