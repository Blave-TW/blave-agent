"""One account's 啟動下單 while the whole machine is stopped (spec multi-acct-start-one-2027-01-01): `resume` /
`resume_wait` {accounts: [id], alone: true}. No network, no order, no real reconciler: what would start the program
(tmux, sudo, systemctl) is recorded; the close-all in section 3 is a real process running a stand-in manager/flatten.py.

Accounts: `binance` (the original one), `okx__a2`, `okx__a3`. Cloud unless a section says desktop.
  1  three kinds of stop (paused, restarted, program not running) × start one: it trades, the others keep a pause
  2  cut after every step: no other account ever trades, and pressing again finishes
  3  a close-all running, or launched moments ago: CLOSING, nothing written
  4  then the next account: the first is neither paused nor its program started again
  5  a pause an account already has stays byte for byte; only its rows to check are added
  6  rows to check by account; the machine paused again, or changed, in between; a HALT that does not read
  7  what refuses a start, and what does not (another account's unrouted strategy)
  8  永豐 added and still connecting (its review order under its own pause: tests/check_sinopac_futures.py)
  9  the audit line names the account; 群益's restarted-book note; 富邦's mark; the whole start notes STARTED
  10 the desktop: only that account's program, and its answer when it is held

Run: cd blave-agent && .venv/bin/python tests/check_start_one.py
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="start-one-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "strategies/s1", "lib"):
    os.makedirs(os.path.join(WS, d))
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(WS, "lib", n))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

import command_listener as cl  # noqa: E402
import portfolio_reporter as pr  # noqa: E402

STARTS, SUPERVISED, real_run = [], {"up": True}, subprocess.run


def fake_run(cmd, *a, **k):
    if isinstance(cmd, (list, tuple)) and cmd[0] in ("tmux", "sudo", "systemctl", "crontab"):
        if "new-session" in cmd or "restart" in cmd:
            STARTS.append(list(cmd))
        asks = "has-session" in cmd or "is-active" in cmd
        return subprocess.CompletedProcess(cmd, 0 if SUPERVISED["up"] or not asks else 1,
                                           "active\n" if SUPERVISED["up"] else "inactive\n", "")
    return real_run(cmd, *a, **k)


subprocess.run = fake_run
cl.RECONCILER_UNIT_PATH = os.path.join(BASE, "no-unit")
cl._unsupervised_reconciler_pids = lambda: []
cl._workspace_python = lambda: sys.executable
cl._push = lambda *a, **k: None
pr._accounts_platform = lambda: True
pr.write_runtime_caps(cl.ACCOUNTS_CAPS)

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"), flush=True)
    fails += 0 if cond else 1


def P(*a):
    return os.path.join(WS, *a)


def raw(rel):
    try:
        with open(P(rel), "rb") as f:
            return f.read()
    except OSError:
        return None


def read(rel):
    try:
        return json.loads(raw(rel) or b"")
    except ValueError:
        return None


def write(rel, doc):
    os.makedirs(os.path.dirname(P(rel)), exist_ok=True)
    with open(P(rel), "w", encoding="utf-8") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


class Cut(BaseException):
    """The process dies here: no except / finally of the product's tidies up after it."""


def run(cmd, args):
    try:
        return cl.dispatch({"cmd": cmd, "args": args})
    except Exception as e:
        return e
    except Cut:
        return "cut"


def one(acct, cmd="resume"):
    return run(cmd, {"accounts": [acct], "alone": True})


A, X, Y = "binance", "okx__a2", "okx__a3"
ALL = (A, X, Y)
ENV = ("blave_api_key=d\nBINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\n"
       + "".join(f"OKX__A{n}_API_KEY=o{n}\nOKX__A{n}_SECRET_KEY=s\nOKX__A{n}_PASSPHRASE=p\n" for n in (2, 3)))
WEB = {"ts": "2027-01-01T13:00:00+00:00", "reason": "close all positions", "source": "web", "closing": True, "close_id": "ca1000000000000"}
AUTO = {"ts": "2027-01-01T13:00:00+00:00", "reason": "three rounds failed", "source": "reconciler"}
halt_of = lambda a: read(f"state/accounts/{a}/HALT")  # noqa: E731
mark_of = lambda a: read(f"state/accounts/{a}/USER_PAUSE")  # noqa: E731
RESTART, NO_PROGRAM = "state/reconciler_stopped.json", False


def reset(stop=None, doc=None):
    """A machine with three accounts, stopped this way: halt / restart / dead (no heartbeat) / None (running)."""
    global NO_PROGRAM
    NO_PROGRAM = stop == "dead"
    shutil.rmtree(P("state"), ignore_errors=True)
    os.makedirs(P("state"))
    pr.write_runtime_caps(cl.ACCOUNTS_CAPS)
    write(".env", ENV)
    cfg = {"amounts": {"s1": 100}, "exchanges": {"s1": A}, "allocations": {"s1": {A: 100, X: 50, Y: 50}}}
    write("manager/portfolio_config.json", cfg)
    write("manager/amounts.ui.json", cfg)
    write("manager/accounts.json", {"v": 1, "next_seq": 4, "accounts": {
        a: {"venue": a.split("__")[0], "name": a, "kind": "normal", "paths": "scoped" if "__" in a else "legacy", "created_at": "x"} for a in ALL}})
    write("strategies/s1/state.json", {"position": 1})
    SUPERVISED["up"] = True
    cl._close_launched = cl._resume_started_at = None
    STARTS.clear()
    if stop == "halt":
        write("state/HALT", doc or WEB)
    if stop == "restart":
        write(RESTART, {"stopped_at": int(time.time()) - 60, "reason": "machine_restart"})
    if stop in ("halt", None):
        beat()


def beat():
    for rel in ("state/heartbeat/reconciler", f"state/accounts/{X}/heartbeat/reconciler", f"state/accounts/{Y}/heartbeat/reconciler"):
        write(rel, "")


ASK = "import os,sys\nsys.path.insert(0,os.getcwd())\nfrom lib import guard\nprint(guard.halted())"


def trades(*ids):
    """Which accounts would send an order now, each asked in a process of its own as its reconciler is."""
    if os.path.exists(P(RESTART)) or NO_PROGRAM and not STARTS:
        return []
    ps = [(a, subprocess.Popen([sys.executable, "-c", ASK], cwd=WS, env={**os.environ, "BLAVE_ACCOUNT": a}, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)) for a in ids or ALL]
    got = {a: p.communicate(timeout=60) for a, p in ps}
    assert all(o.strip() in ("True", "False") for o, _ in got.values()), got
    return [a for a, (o, _) in got.items() if o.strip() == "False"]


def tree():
    return {os.path.relpath(os.path.join(d, f), WS): raw(os.path.relpath(os.path.join(d, f), WS))
            for d, _, fs in os.walk(P("state")) for f in fs if f != "workspace_update.lock"}   # asked about by every start


# ── 1. three stops ──
for stop in ("halt", "restart", "dead"):
    for acct, cmd in ((X, "resume"), (A, "resume_wait")):
        reset(stop)
        others = [a for a in ALL if a != acct]
        r = one(acct, cmd)
        check(isinstance(r, str) and r.startswith(f"{'resumed_wait' if cmd == 'resume_wait' else 'resumed'} accounts={acct}; reconciler")
              and trades() == [acct], f"1 {stop}: {cmd} {acct} alone → only it trades", (r, trades()))
        check(all((halt_of(a) or {}).get("source") == "web" and (mark_of(a) or {}).get("source") == "web" for a in others)
              and not any(k in halt_of(a) for a in others for k in ("closing", "close_id"))
              and not os.path.exists(P("state/HALT")) and not os.path.exists(P(RESTART)),
              f"1 {stop}: the others have a pause of their own, the user's; the machine's stop is gone", [halt_of(a) for a in others])
        gate = "state/signal_gate.json" if acct == A else f"state/accounts/{acct}/signal_gate.json"
        check((read(gate) == {"s1": 1.0}) is (cmd == "resume_wait") and not any(
            os.path.exists(P(f"state/accounts/{a}/signal_gate.json")) for a in (X, Y)), f"1 {stop}: waiting for a new signal is this account's only")
        check(len(STARTS) == (0 if stop == "halt" else 1), f"1 {stop}: the program {'runs: left alone' if stop == 'halt' else 'is started once'}", STARTS)
        r = run("resume", {})
        check(trades() == [acct], f"1 {stop}: a whole-machine start later leaves them paused (the user's own)", (r, trades()))
reset("halt", AUTO)
one(X)
check((halt_of(A) or {}).get("told") is True and halt_of(A).get("source") == "reconciler" and mark_of(A) is None
      and halt_of(A).get("reason") == AUTO["reason"] and halt_of(A).get("ts") == AUTO["ts"],
      "1 an automatic stop carries over as written, marked told: its notice went out", halt_of(A))
run("resume", {})
check(trades() == list(ALL), "1 …and a whole-machine start lifts it, as any automatic pause", trades())
reset("halt", dict(AUTO, reason=f"OKX ({X}): key refused"))
one(A)
check(X in (halt_of(X) or {}).get("reason", "") and halt_of(Y).get("reason") == "the machine was paused" and mark_of(Y),
      "1 a reason that names one account is carried to that one only", (halt_of(X), halt_of(Y)))
reset("restart")
at = read(RESTART)["stopped_at"]
one(X)
check(time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(at)) in (halt_of(A) or {}).get("ts", ""), "1 restarted: paused since the restart, not since now", halt_of(A))

# ── 2. cut after each step ──
STEPS = ("_keep_others_paused", "_mark_started", "_lift_machine_halt", "_clear_account_halt", "_start_program")
for stop in ("halt", "restart", "dead"):
    for name in STEPS:
        for after in (False, True):
            reset(stop)
            write(f"state/accounts/{X}/HALT", AUTO)   # X has one of its own as well
            real = getattr(cl, name)

            def cut(*a, **k):
                if after:
                    real(*a, **k)
                raise Cut()
            setattr(cl, name, cut)
            r = one(X)
            setattr(cl, name, real)
            check(r == "cut" and set(trades()) <= {X}, f"2 {stop}: cut {'after' if after else 'before'} {name}: no other account trades", (r, trades()))
            r, n = one(X), len(STARTS)
            # cut after the start itself: started again is fine, no first heartbeat means no round to cut
            check(isinstance(r, str) and trades() == [X] and (stop == "halt" or n == 1 + (after and name == "_start_program")),
                  f"2 {stop}: …pressed again, it finishes and its program is up", (r, trades(), STARTS))
reset("halt")
real, seen = cl._clear_account_halt, []
cl._clear_account_halt = lambda a, s: seen.append((a, os.path.exists(P("state/HALT")), os.path.exists(P(f"state/accounts/{X}/signal_gate.json")))) or real(a, s)
write(f"state/accounts/{X}/HALT", AUTO)
one(X, "resume_wait")
cl._clear_account_halt = real
check(seen == [(X, False, True)], "2 its gate is written and the machine's pause gone before its own pause goes", seen)
reset("halt")
real = cl._write_atomic


def fail_on(part):
    def w(path, text):
        if part in path:
            raise OSError("disk")
        return real(path, text)
    return w


cl._write_atomic = fail_on(os.path.join(Y, "HALT"))
before = raw("state/HALT")
r = one(X)
cl._write_atomic = real
check(str(r).startswith("PAUSE_NOT_WRITTEN") and raw("state/HALT") == before and not halt_of(A) and not mark_of(A) and not mark_of(Y) and trades() == [],
      "2 one pause that cannot be written: refused, the machine still stopped, the ones written taken back, its USER_PAUSE too", (r, halt_of(A), mark_of(Y)))
cl._write_atomic = lambda path, text: None if path.endswith(os.path.join(Y, "HALT")) else real(path, text)
r = one(X)
cl._write_atomic = real
check(str(r).startswith("PAUSE_NOT_WRITTEN") and raw("state/HALT") == before and trades() == [], "2 one that says it was written and is not there when read back: refused", (r, trades()))
reset("dead")
real = cl._restart_reconciler


def no_start(args, checked=False):
    raise RuntimeError("no service manager")


cl._restart_reconciler = no_start
r = one(X)
cl._restart_reconciler = real
check("the reconciler did not start" in str(r) and not raw(f"state/accounts/{X}/STARTED"), "2 its program does not start: it is not noted as started", r)
r = one(Y)
check(isinstance(r, str) and len(STARTS) == 1, "2 …so the next account's start starts the program", (r, STARTS))

# ── 3. a close still running (cloud: nothing but its record says so) ──
write("manager/flatten.py", """import json, os, sys, time
cid = sys.argv[sys.argv.index("--close-id") + 1]
own = sys.argv[sys.argv.index("--account") + 1] if "--account" in sys.argv else None   # lib/accounts.p
d = f"state/accounts/{own}" if own and "__a" in own else "state"
t0 = time.time()
def put(**k):
    with open(d + "/lf.tmp", "w") as f:
        json.dump({"close_id": cid, "started_at": t0, **k}, f)
    os.replace(d + "/lf.tmp", d + "/last_flatten.json")
def wait(name):
    while not os.path.exists("state/" + name) and time.time() - t0 < 60:
        time.sleep(0.02)
wait("go")
put(done_at=None)
wait("finish")
put(done_at=time.time(), ok=True)
# claim_close_all_pass
""")


def until(fn):
    t = time.time()
    while not fn() and time.time() - t < 30:
        time.sleep(0.02)
    return fn()


for stop, args, rel in ((None, {}, "state/last_flatten.json"), ("auto", {}, "state/last_flatten.json"), ("restart", {}, "state/last_flatten.json"),
                        (None, {"account": Y}, f"state/accounts/{Y}/last_flatten.json")):
    reset("halt" if stop == "auto" else stop, AUTO if stop == "auto" else None)
    label = f"{'one account' if args else 'everything'}, {stop or 'running'}"
    gated, cl._reconciler_gated = cl._reconciler_gated, lambda *a, **k: True   # restarted: the close writes no HALT
    r = run("close_all", args)
    cl._reconciler_gated = gated
    if args:
        write("state/HALT", WEB)
    was = tree()
    got = one(X)
    check(str(r).endswith("started") and not os.path.exists(P(rel)) and str(got).startswith("CLOSING") and tree() == was,
          f"3 close ({label}) launched, no record yet: CLOSING, nothing written", (r, got, sorted(set(tree()) ^ set(was))))
    write("state/go", "")
    up = until(lambda: read(rel))
    cl._close_launched = None   # the runtime restarted meanwhile: the record alone says so
    was = tree()
    got = one(X)
    check(up and str(got).startswith("CLOSING") and tree() == was and not cl.flatten_running(),
          f"3 close ({label}) running, seen by its record alone: CLOSING, nothing written", (got, up))
    write("state/finish", "")
    until(lambda: (read(rel) or {}).get("done_at"))
    got = one(X)
    check(isinstance(got, str) and trades() == [X], f"3 close ({label}) finished: it starts", (got, trades()))
reset("halt")
write("state/last_flatten.json", {"close_id": "ca1", "started_at": time.time() - 541, "done_at": None})
check(isinstance(one(X), str), "3 a close that died without its last line holds the start for its time limit, not for good")

# the record the real manager/flatten.py writes while it runs is where, and what, the start looks for
shutil.copy(os.path.join(ROOT, "manager", "flatten.py"), P("manager", "real_flatten.py"))
RUNNING = ("import os,sys,time\nsys.path[:0]=['manager', os.getcwd()]\nimport real_flatten as f\n"
           "f._write_last(f._outcome(False, time.time(), None))\nprint(f.LAST_PATH)")
for acct in (None, A, Y):
    reset("halt", AUTO)
    env = {k: v for k, v in os.environ.items() if k != "BLAVE_ACCOUNT"}
    p = subprocess.run([sys.executable, "-c", RUNNING], cwd=WS, env={**env, **({"BLAVE_ACCOUNT": acct} if acct else {})}, capture_output=True, text=True)
    got = one(X)
    check(p.returncode == 0 and str(got).startswith("CLOSING"), f"3 the real flatten.py's own running record ({acct or 'the whole machine'}): CLOSING", (got, p.stdout, p.stderr[-300:]))

# ── 4. the next account ──
for stop in ("halt", "restart", "dead"):
    reset(stop)
    one(X)
    n = len(STARTS)
    r = run("resume", {"accounts": [Y]})
    check(isinstance(r, str) and set(trades()) == {X, Y} and len(STARTS) == n, f"4 {stop}: then {Y}: {X} trades on, no program started again", (r, STARTS))
    reset(stop)
    if stop == "halt":
        shutil.rmtree(P("state/heartbeat")), shutil.rmtree(P("state/accounts"))
    one(X)
    n, x = len(STARTS), tree()
    r = one(Y)   # the page it was pressed on still said the machine is stopped; X's program has no heartbeat yet
    check(isinstance(r, str) and set(trades()) == {X, Y} and len(STARTS) == n and not halt_of(X),
          f"4 {stop}: then {Y} alone, before the first heartbeat: {X} never paused, the program not started twice", (r, STARTS, halt_of(X)))
reset(None)
r = run("resume", {})
check(all(raw(f"state/accounts/{a}/STARTED") for a in ALL), "4 a whole-machine start notes every account it set trading", r)

reset("dead")   # the clock was ahead when Y was started, and has been put right since
write(f"state/accounts/{Y}/STARTED", "1")
os.utime(P(f"state/accounts/{Y}/STARTED"), (time.time() + 7200,) * 2)
r = one(X)
check(trades() == [X] and halt_of(Y), "4 a start noted in the future is not one of just now: that account is paused", (r, trades()))

# ── 5. a pause an account already has ──
KINDS = {"web": dict(WEB, closing=None), "account_added": {"ts": "t", "reason": "added — not started yet", "source": "account_added"}, "portfolio": dict(AUTO, source="portfolio"),
         "reconciler": AUTO, "broken": "not json", "empty": ""}
for kind, doc in KINDS.items():
    reset("halt")
    write(f"state/accounts/{Y}/HALT", doc)
    write(f"state/accounts/{Y}/USER_PAUSE", {"source": kind, "at": 1})
    was = raw(f"state/accounts/{Y}/HALT"), raw(f"state/accounts/{Y}/USER_PAUSE")
    one(X)
    check((raw(f"state/accounts/{Y}/HALT"), raw(f"state/accounts/{Y}/USER_PAUSE")) == was and trades() == [X], f"5 its own pause ({kind}): both files byte for byte", halt_of(Y))
    run("resume", {"accounts": [Y]})
    check(set(trades()) == {X, Y}, f"5 …and its own start lifts it ({kind})", trades())
row = lambda pid, acct=None, **k: {"park_id": pid, "venue": "okx", "symbol": "BTCUSDT", "at": 1, "reason": f"check {pid}", **({"account": acct} if acct else {}), **k}  # noqa: E731
reset("halt", dict(WEB, unexplained=[row("p1", Y)]))
write(f"state/accounts/{Y}/HALT", dict(AUTO, unexplained=[row("p0", Y)]))
real = cl._lift_machine_halt
cl._lift_machine_halt = lambda raw: (_ for _ in ()).throw(Cut())
one(X)
cl._lift_machine_halt = real
write("state/HALT", dict(WEB, unexplained=[row("p1", Y), row("p2", Y)]))
one(X)
h = halt_of(Y)
check([r["park_id"] for r in h.pop("unexplained")] == ["p0", "p1", "p2"] and h == AUTO and not mark_of(Y),
      "5 rows to check in the machine's pause are added to its own, every press; the rest as it was", halt_of(Y))

for kind in ("broken", "empty"):
    reset("halt", dict(WEB, unexplained=[row("p1", Y)]))
    write(f"state/accounts/{Y}/HALT", KINDS[kind])
    write(f"state/accounts/{Y}/USER_PAUSE", {"source": "web", "at": 1})
    one(X)
    check([r["park_id"] for r in (halt_of(Y) or {}).get("unexplained", [])] == ["p1"] and mark_of(Y) == {"source": "web", "at": 1} and trades() == [X],
          f"5 a pause of its own that is {kind}: the row to check is kept, still paused, still the user's", halt_of(Y))

# ── 6. rows by account, and the machine's pause changing under it ──
rows = [row("a", A), row("x", X), row("y", Y), row("none")]
reset("halt", dict(WEB, unexplained=rows, mismatch={"venue": "binance"}, park_mismatch={"park_id": "m", "venue": "binance", "symbol": "B"}))
one(X)
ids = lambda a: [r["park_id"] for r in (halt_of(a) or {}).get("unexplained", [])]  # noqa: E731
check(ids(A) == ["a", "none"] and ids(Y) == ["y"] and halt_of(A).get("mismatch") and halt_of(A).get("park_mismatch")
      and not {"mismatch", "park_mismatch"} & set(halt_of(Y)), "6 rows to check go to the account they name, unnamed ones to the original account", (halt_of(A), halt_of(Y)))
for label, change in (("one more row to check", dict(WEB, unexplained=[row("new", Y)])), ("paused again", dict(WEB, ts="2027-01-01T14:00:00+00:00")), ("unreadable now", "")):
    reset("halt")
    write(f"state/accounts/{X}/HALT", AUTO)
    write(f"state/accounts/{X}/signal_gate.json", {"old": 1.0})
    real = cl._lift_machine_halt
    cl._lift_machine_halt = lambda was: write("state/HALT", change) or real(was)
    r = one(X)
    cl._lift_machine_halt = real
    check(str(r).startswith("MACHINE_HALTED") and raw("state/HALT") == (change if isinstance(change, str) else json.dumps(change)).encode()
          and halt_of(X) == AUTO and read(f"state/accounts/{X}/signal_gate.json") == {"old": 1.0} and not halt_of(A) and not halt_of(Y)
          and not raw(f"state/accounts/{X}/STARTED") and trades() == [] and not [f for f in os.listdir(P("state")) if ".lift." in f],
          f"6 {label} in between: put back, refused, everything as it was", (r, halt_of(X), halt_of(A)))
reset("dead")
real = cl._lift_machine_halt
cl._lift_machine_halt = lambda was: write("state/HALT", WEB) or real(was)
r = one(X)
cl._lift_machine_halt = real
check(str(r).startswith("MACHINE_HALTED") and read("state/HALT") == WEB and not halt_of(A), "6 paused in between on a machine that was not: refused, the pause stays", r)
reset("halt")
real, real_restore = cl._lift_machine_halt, cl._restore_halt
cl._lift_machine_halt, cl._restore_halt = lambda was: write("state/HALT", AUTO) or real(was), lambda *a: None   # the disk refuses
r = one(X)
cl._lift_machine_halt, cl._restore_halt = real, real_restore
check(str(r).startswith("MACHINE_HALTED") and not os.path.exists(P("state/HALT")) and not {A, Y} & set(trades()),
      "6 a changed pause that cannot be put back: the others keep theirs", (r, trades()))
for label, doc in (("empty", ""), ("broken", '{"reason": '), ("not an object", "[1]")):
    reset("halt")
    write("state/HALT", doc)
    r = one(X)
    check(isinstance(r, str) and trades() == [X] and (halt_of(A) or {}).get("source") == "web", f"6 a pause file that is {label}: it comes off, the others stay paused", (r, halt_of(A)))

# ── 7. refusals: nothing written ──
def refused(label, code, acct=X, args=None, cmd="resume"):
    was = tree()
    r = run(cmd, args if args is not None else {"accounts": [acct], "alone": True})
    check(isinstance(r, Exception) and str(r).startswith(code) and tree() == was, f"7 {label}: {code or 'refused'}, nothing written", r)


reset("halt")
for bad in ({"alone": True}, {"accounts": [X], "alone": False}, {"accounts": [X], "alone": 1}, {"accounts": [X, Y], "alone": True},
            {"accounts": [X], "alone": True, "strategies": ["s1"]}, {"strategies": ["s1"], "alone": True}, {"accounts": [], "alone": True}):
    for cmd in ("resume", "resume_wait"):
        refused(f"{cmd} {bad}", "bad", args=bad, cmd=cmd)
refused("without `alone`, a machine that is paused", "MACHINE_HALTED", args={"accounts": [X]})
refused("no such account", "NO_ACCOUNT", "okx__a9")
pr.write_runtime_caps(0)
os.remove(pr.RUNTIME_CAPS_PATH)
refused("no program per account here", "ACCOUNTS_NOT_RUN")
reset("halt")
real, cl._hl_wallet_dead = cl._hl_wallet_dead, lambda a: "gone" if a == X else None
refused("its API wallet cannot sign", "WALLET_DEAD")
cl._hl_wallet_dead = real
real, cl._unrunnable = cl._unrunnable, lambda ids: {X}
refused("no program runs for it", "NO_RECONCILER")
cl._unrunnable = real
real, cl._account_book_hold = cl._account_book_hold, lambda a: {"ask": True} if a == X else None
was = tree()
check(one(X) == f"held: {X} await book_account_confirm" and tree() == was, "7 its account question is open: held, nothing written")
cl._account_book_hold = real
real, cl._contracts_start_block = cl._contracts_start_block, lambda account=None, paused=None: "CONTRACT_X: no" if account == X and paused is False else None
refused("its 台指期 contract", "CONTRACT_X")
cl._contracts_start_block = real
for stop in ("halt", "restart"):
    reset(stop)
    for rel in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
        write(rel, {"amounts": {"s1": 100, "s2": 5}, "exchanges": {"s1": A}, "allocations": {"s1": {A: 100, X: 50, Y: 50}}})
    assert cl._in_workspace(cl._routing_block), "the fixture's s2 has no route"
    refused(f"{stop}: the original account with a strategy no account runs", "NEEDS_ROUTING", A)
    r = one(X)
    check(isinstance(r, str) and trades() == [X], f"7 {stop}: …does not keep an added account from starting", (r, trades()))
    for cmd in ("resume", "resume_wait"):
        refused(f"{stop}: …then the original account, the machine's pause gone by now", "NEEDS_ROUTING", args={"accounts": [A]}, cmd=cmd)
        refused(f"{stop}: …both in one start", "NEEDS_ROUTING", args={"accounts": [A, Y]}, cmd=cmd)
    r = run("resume", {"accounts": [Y]})
    check(set(trades()) == {X, Y}, f"7 {stop}: …another added one starts", (r, trades()))
    for rel in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
        write(rel, {"amounts": {"s1": 100, "s2": 5}, "exchanges": {"s1": A, "s2": A}, "allocations": {"s1": {A: 100, X: 50, Y: 50}}})
    r = run("resume", {"accounts": [A]})
    check(set(trades()) == set(ALL), f"7 {stop}: …routed: the original account starts", (r, trades()))

# ── 8. 永豐 added, still connecting ──
S = "sinopac__a4"
svc = cl.sinopac_service


def sinopac(stop="halt", keys=True):
    reset(stop)
    doc = read("manager/accounts.json")
    doc["accounts"][S] = {"venue": "sinopac", "name": S, "kind": "normal", "paths": "scoped", "created_at": "x"}
    write("manager/accounts.json", doc)
    svc.mark_added(WS, S)
    if keys:
        write(".env", ENV + "sinopac_api_key=k\nsinopac_secret_key=s\n")


sinopac()
assert cl._account_rows()[S].get("bound"), "the fixture's 永豐 is bound"
refused("永豐 still connecting", "ACCOUNT_SETUP", S)
one(X)
check((halt_of(S) or {}).get("source") == "account_added" and trades(*ALL, S) == [X] and os.path.exists(P(svc.ADDED)),
      "8 another account starts: 永豐 takes the pause its last step would have written, and keeps its mark", halt_of(S))
cl.pause_added(svc)
check((halt_of(S) or {}).get("source") == "account_added" and not os.path.exists(P(svc.ADDED)) and trades(S) == [], "8 …its last step: still paused, the mark gone")
# its last step runs while the start is refused: the pause must outlive the refusal, or it would trade with neither
sinopac()
real = cl._lift_machine_halt
cl._lift_machine_halt = lambda was: cl.pause_added(svc) or write("state/HALT", AUTO) or real(was)
r = one(X)
cl._lift_machine_halt = real
check(str(r).startswith("MACHINE_HALTED") and not os.path.exists(P(svc.ADDED)) and halt_of(S) and not halt_of(A),
      "8 its last step in between, then the start refused: its pause is never taken back (the other accounts' are)", (r, halt_of(S)))
os.remove(P("state/HALT"))
check(S not in trades(S), "8 …so it does not trade once the machine's pause goes", trades(S))
# the last step right before, or right after, its pause is looked up: the mark was read first, so it still counts as added
for when in ("before", "after"):
    sinopac()
    real, n = cl._account_halt_info, []

    def last_step(a):
        got = real(a)
        if a == S and not n:
            n.append(1)
            cl.pause_added(svc)
            return real(a) if when == "before" else got
        return got

    cl._account_halt_info = last_step
    one(X)
    cl._account_halt_info = real
    check(n and trades(S) == [] and (halt_of(S) or {}).get("source") == "account_added", f"8 its last step right {when} its pause is looked up: paused as added", halt_of(S))
sinopac(keys=False)
one(X)
check(not halt_of(S), "8 listed, its keys not written yet: nothing to pause")
write(".env", ENV + "sinopac_api_key=k\nsinopac_secret_key=s\n")
cl.pause_added(svc)
check(trades(S) == [], "8 …its last step pauses it")
# the two files the accounts are counted from
for rel, code in (("manager/accounts.json", "ACCOUNTS_UNREADABLE"), (".env", "ENV_UNREADABLE")):
    sinopac()
    svc.mark_added(WS, None)   # connected: nothing but the list says which account 永豐 is
    keep = raw(rel)
    if rel == ".env":
        os.remove(P(rel))
        os.mkdir(P(rel))   # there, and does not read
    else:
        write(rel, '{"accounts": ')
    refused(f"{rel} does not read", code)
    if rel == ".env":
        os.rmdir(P(rel))
    write(rel, keep.decode())
    real, n = cl._refuse_one, []
    cl._refuse_one = lambda a: real(a) or write(rel, '{"accounts": ' if rel != ".env" else "blave_api_key=d\n")   # asked, then it goes
    was = raw("state/HALT")
    r = one(X)
    cl._refuse_one = real
    write(rel, keep.decode())
    check(isinstance(r, Exception) and raw("state/HALT") == was and trades(*ALL, S) == [] and not halt_of(A),
          f"8 {rel} stops reading after the checks: refused, the machine still stopped", r)
    r = one(X)
    check(trades(*ALL, S) == [X] and halt_of(S), f"8 …and once {rel} reads, only {X} trades", (r, trades(*ALL, S)))
sinopac()
write(svc.ADDED, "not json")
check(cl._pending_add() == {S}, "8 a mark that does not read: every 永豐 account counts as still connecting", cl._pending_add())

flat = open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8").read()
guard_src = open(os.path.join(ROOT, "lib", "guard.py"), encoding="utf-8").read()
check(f"\nFLATTEN_ALL_MAX_S = {cl.CLOSE_MAX_S}\n" in re.sub(r"[ ]*#.*", "", flat) and f"\nUNEXPLAINED_MAX = {cl.CHECKS_MAX}\n" in guard_src,
      "8 the two limits kept here are flatten.py's and lib/guard's")

# ── 9. who reads what it leaves behind ──
reset("halt")
one(X)
lines = [json.loads(l) for l in (raw("state/audit.jsonl") or b"").decode().splitlines()]
check([(l["event"], l.get("account")) for l in lines] == [("halt_tripped", A), ("halt_tripped", Y), ("halt_cleared", X)]
      and all(l.get("carried") for l in lines if l["event"] == "halt_tripped"), "9 every audit line names its account", lines)
run("halt", {})
one(X)
probe = cl._in_workspace(lambda: __import__("lib.guard", fromlist=["x"]).halted())
check(probe is False, "9 paused from this very process: its memory of that pause goes too")
real, BOOK = cl.capital_connect.book_restarted, []
cl.capital_connect.book_restarted = lambda started=False: BOOK.append(started)
reset("halt")
one(X)
write("state/accounts/capital__a5/HALT", AUTO)
pr.halt_state()
check(BOOK == [], "9 群益 stays paused: its restarted-book note is kept", BOOK)
os.remove(P("state/accounts/capital__a5/HALT"))
pr.halt_state()
check(BOOK == [True], "9 …and goes once 群益 trades", BOOK)
cl.capital_connect.book_restarted = real
check((pr.runtime_caps() or {}).get("start_one") == 1, "9 the report says the machine takes it", pr.runtime_caps())

# ── 10. the desktop ──
class Host:
    def __init__(self, up=()):
        self.up, self.asked, self.held = set(up), [], []

    def multi(self):
        return True

    def takes_accounts(self):
        return True

    def trading(self, a):
        return a in self.up

    def restart_reconciler(self, why=None, account=None):
        self.asked.append(account)
        self.up.add(account)
        return self.held


os.environ["BLAVE_AGENT_LOCAL"] = "1"
for stop, up in (("halt", ALL), ("dead", ()), ("dead", (Y,))):
    reset(stop)
    NO_PROGRAM = False   # what runs here is the host's
    cl._LOCAL_HOST = h = Host(up)
    r = one(X)
    want = [X] + ([Y] if stop == "dead" and up else [])
    check(r == f"resumed accounts={X}; reconciler restarted" and h.asked == [X] and trades() == want and not STARTS,
          f"10 desktop, {'paused' if stop == 'halt' else 'Blave reopened'}, running {list(up)}: only {X}'s program is started; one already trading is left alone", (r, h.asked, trades()))
for rel in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
    write(rel, {"amounts": {"s1": 100, "s2": 5}, "exchanges": {"s1": A}, "allocations": {"s1": {A: 100, X: 50, Y: 50}}})
run("resume", {"accounts": [Y]})
r = run("restart_reconciler", {"account": Y})
check(r == "reconciler restarted", "10 …the second one, with a strategy of the original account unrouted: its program starts", r)
r = run("restart_reconciler", {"account": A})
check(str(r).startswith("NEEDS_ROUTING"), "10 …the original account's own start still asks for the route", r)
reset("halt")
cl._LOCAL_HOST = h = Host()
h.held = [(X, "CONTRACT_OLD_LIB")]
r = one(X)
check(r == f"reconciler restarted; held: {X} CONTRACT_OLD_LIB", "10 its program held: accepted, and says why", r)

shutil.rmtree(BASE, ignore_errors=True)
print("FAILED" if fails else "all ok", fails)
sys.exit(1 if fails else 0)
