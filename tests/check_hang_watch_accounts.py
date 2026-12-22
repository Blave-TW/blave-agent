"""The cloud's hang watch on a machine with several exchange accounts (command_listener._hang_watch_round): one watch
per bound account, each with its own stamp, lock file, kill count and pause. No network, no real kill.

  1  one added account hangs: only its reconciler is killed, with its own record; the others are neither killed,
     recorded nor paused
  2  the original account hangs beside added ones: only it, its record where it always was
  3  the limit: the 3rd kill of one account within the hour pauses that account (source hang_watch) and never
     state/HALT, the 4th hang is left alone; another account's count is its own
  4  the user's own pause of that account, or of the machine, is kept as written on a 3rd kill
  5  not killed: its lock file names another pid; the process is not the unit's `--account <id>`; its own or the
     machine's update hold; the machine restart record; the service not active
  6  .env unreadable: the same accounts are still watched; an account unbound is not watched any more
  7  one account's check raising does not stop the others'
  8  a one-account machine: watched as before, a 3rd kill trips state/HALT
  9  unit_runs_account: the unit's cgroup and the command line's --account, both; the original account also by a
     command line with no --account at all (the one-account loop's), never an added account
 10  a one-account machine's reconciler (no --account) hung when a second account is added: still killed, once

Run: cd blave-agent && .venv/bin/python tests/check_hang_watch_accounts.py
"""
import json
import os
import shutil
import socket
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="hang-accounts-")
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "manager"))
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError("no network"))

import command_listener as cl  # noqa: E402
import hang_watch as hw  # noqa: E402
import reconciler_presence as rp  # noqa: E402

ONE = "BINANCE_API_KEY=k\nBINANCE_SECRET_KEY=s\n"
THREE = ONE + ("BINANCE__A2_API_KEY=k2\nBINANCE__A2_SECRET_KEY=s2\n"
               "OKX__A3_API_KEY=k3\nOKX__A3_SECRET_KEY=s3\nOKX__A3_PASSPHRASE=p3\n")
PIDS = {"binance": 8001, "binance__a2": 8002, "okx__a3": 8003}
fails, now, kills, state = 0, [2_000_000_000.0], [], {}
RealWatch, real_target, real_tick = hw.Watch, rp.unit_runs_account, cl._hang_watch_tick
hw.Watch = lambda ws, account=None: RealWatch(ws, clock=lambda: now[0], account=account)
cl._reconciler_service_active = lambda: state["active"]
cl._unsupervised_reconciler_pids = lambda proc="/proc", all_=False: list(PIDS.values())
PROC = os.path.join(BASE, "fakeproc")


def fake_proc():
    """state["argv"] {pid: its --account, None = a command line without one} as /proc, for the real check."""
    shutil.rmtree(PROC, ignore_errors=True)
    for pid, acct in state["argv"].items():
        put(os.path.join(PROC, str(pid), "cgroup"), f"0::/system.slice/{rp.RECONCILER_UNIT}\n")
        put(os.path.join(PROC, str(pid), "cmdline"),
            "\0".join(("python3", "manager/reconciler.py") + (("--account", acct) if acct else ())) + "\0")


rp.unit_runs_account = lambda pid, account, proc="/proc": (fake_proc(), real_target(pid, account, PROC))[1]
cl._kill_hung = kills.append


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def at(rel, acct=None):
    return os.path.join(WS, hw.p(rel, acct))


def put(path, doc, mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def halt(acct):
    return os.path.join(WS, "state", "accounts", acct, "HALT")


def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def machine(env=THREE):
    shutil.rmtree(os.path.join(WS, "state"), ignore_errors=True)
    os.makedirs(os.path.join(WS, "state"))
    put(os.path.join(WS, ".env"), env)
    del kills[:]
    state.update(active=True, argv={p: a for a, p in PIDS.items()})
    for a, pid in PIDS.items():
        put(at(cl.RECONCILER_SINGLETON, a), str(pid))
        put(at(hw.PROGRESS, a), {"pid": pid, "ppid": 1}, now[0])
    return {}


def let(seconds, watches, hung=()):
    """`seconds` go by, a check every 5 s; every reconciler but `hung` makes progress."""
    for _ in range(seconds // 5):
        now[0] += 5
        for a in PIDS:
            if a not in hung:
                os.utime(at(hw.PROGRESS, a), (now[0], now[0]))
        cl._hang_watch_round(watches)
    return list(kills)


def respawned(acct, pid):
    """Its own loop started the next one."""
    state["argv"].pop(PIDS[acct], None)
    PIDS[acct] = pid
    state["argv"][pid] = acct
    put(at(cl.RECONCILER_SINGLETON, acct), str(pid))
    put(at(hw.PROGRESS, acct), {"pid": pid, "ppid": 1}, now[0])


# 1, 2
for hung, others in (("binance__a2", ("binance", "okx__a3")), ("binance", ("binance__a2", "okx__a3"))):
    w = machine()
    check(let(235, w, (hung,)) == [] and set(w) == set(PIDS), f"1 {hung} silent under the threshold: nothing", kills)
    let(60, w, (hung,))
    check(kills == [PIDS[hung]], f"1 {hung} hangs: its reconciler alone is killed, once", kills)
    check((load(at(hw.RECORD, hung)) or {}).get("pid") == PIDS[hung]
          and not any(os.path.exists(at(hw.RECORD, a)) or os.path.exists(at(hw.KILLS, a)) for a in others),
          f"1 {hung}: the record is its own, none for the others")
    check(not any(os.path.exists(halt(a)) for a in PIDS) and not os.path.exists(at("state/HALT")),
          f"1 {hung}: nobody is paused")

# 3
w = machine()
for n in range(3):
    let(260, w, ("binance__a2",))
    if n < 2:
        check(not os.path.exists(halt("binance__a2")), f"3 kill {n + 1}: not paused")
    respawned("binance__a2", 8100 + n)
check(len(kills) == 3 and (load(halt("binance__a2")) or {}).get("source") == "hang_watch"
      and (load(at(hw.RECORD, "binance__a2")) or {}).get("halt") is True,
      "3 the 3rd kill within the hour pauses that account", (kills, load(halt("binance__a2"))))
check(not os.path.exists(at("state/HALT")) and not os.path.exists(halt("binance")) and not os.path.exists(halt("okx__a3")),
      "3 …neither the machine nor another account")
let(260, w, ("binance__a2",))
check(len(kills) == 3, "3 the 4th hang within the hour is left alone", kills)
let(260, w, ("okx__a3",))
check(kills[3:] == [8003] and not os.path.exists(halt("okx__a3")), "3 another account's first hang counts from one", kills)

# 4
for label, path in (("its own pause", halt("binance__a2")), ("the machine's pause", at("state/HALT"))):
    w = machine()
    put(at(hw.KILLS, "binance__a2"), {"at": [now[0] - 5, now[0] - 4]})
    put(path, {"ts": "x", "reason": "user request", "source": "web"})
    let(260, w, ("binance__a2",))
    others = [p for p in (halt("binance__a2"), at("state/HALT")) if p != path]
    check(kills == [PIDS["binance__a2"]] and (load(path) or {}).get("source") == "web" and not os.path.exists(others[0])
          and (load(at(hw.RECORD, "binance__a2")) or {}).get("halt") is False,
          f"4 a 3rd kill with {label} on: kept as the user's, no second one", (kills, load(path)))

# 5
A2 = "binance__a2"
CASES = (("its lock file names another pid", lambda: put(at(cl.RECONCILER_SINGLETON, A2), "9999")),
         ("the process is not the unit's --account binance__a2", lambda: state["argv"].update({PIDS[A2]: "binance"})),
         ("its own update hold", lambda: put(at("state/execution/hold", A2), "1")),
         ("the machine's update hold", lambda: put(at("state/execution/hold"), "1")),
         ("the machine restart record", lambda: put(cl.RESTART_STOP_PATH, {})),
         ("the service not active", lambda: state.update(active=False)))
for label, arrange in CASES:
    w = machine()
    arrange()
    check(let(300, w, (A2,)) == [], f"5 not killed: {label}", kills)

# 6
w = machine()
let(10, w)
os.rename(os.path.join(WS, ".env"), os.path.join(WS, ".env.away"))
os.mkdir(os.path.join(WS, ".env"))   # there, unreadable
let(260, w, (A2,))
check(set(w) == set(PIDS) and kills == [PIDS[A2]], "6 .env unreadable: the same accounts are still watched", (set(w), kills))
os.rmdir(os.path.join(WS, ".env"))
w = machine()
let(10, w)
put(os.path.join(WS, ".env"), THREE.split("OKX__A3")[0])
let(300, w, ("okx__a3",))
check(set(w) == {"binance", A2} and kills == [], "6 an account unbound since is not watched any more", (set(w), kills))

# 7
w = machine()


def broken(watch):
    if watch.account == "binance":
        raise OSError("boom")
    real_tick(watch)


cl._hang_watch_tick = broken
check(let(260, w, (A2,)) == [PIDS[A2]], "7 one account's check raising does not stop the others'", kills)
cl._hang_watch_tick = real_tick

# 8
w = machine(ONE)
put(at(hw.KILLS), {"at": [now[0] - 5, now[0] - 4]})
state["argv"].clear()   # its command line has no --account
let(260, w, ("binance",))
check(set(w) == {None} and kills == [PIDS["binance"]] and (load(at("state/HALT")) or {}).get("source") == "hang_watch"
      and not os.path.exists(halt("binance")), "8 one account: watched as before, the 3rd kill trips state/HALT", (w, kills))

# 9
proc = os.path.join(BASE, "proc")
for pid, cgroup, argv, want in (
        (1, rp.RECONCILER_UNIT, ("python3", "manager/reconciler.py", "--account", A2), True),
        (2, rp.RECONCILER_UNIT, ("python3", "manager/reconciler.py", f"--account={A2}"), True),
        (3, rp.RECONCILER_UNIT, ("python3", "manager/reconciler.py", "--account", "binance"), False),
        (4, rp.RECONCILER_UNIT, ("python3", "manager/reconciler.py"), False),
        (5, "user.slice", ("python3", "manager/reconciler.py", "--account", A2), False)):
    put(os.path.join(proc, str(pid), "cgroup"), f"0::/system.slice/{cgroup}\n")
    put(os.path.join(proc, str(pid), "cmdline"), "\0".join(argv) + "\0")
    check(real_target(pid, A2, proc) is want, f"9 {cgroup} {' '.join(argv[2:])}: {want}")
check(real_target(6, A2, proc) is False, "9 no such process: False")
check(real_target(4, "binance", proc) and real_target(3, "binance", proc), "9 the original account: with its --account, or with none")
check(not real_target(1, "binance", proc) and not real_target(2, "binance", proc), "9 …never another account's process")

# 10
w = machine(ONE)
state["argv"] = {PIDS["binance"]: None}
for a in (A2, "okx__a3"):
    shutil.rmtree(os.path.join(WS, "state", "accounts", a))
PIDS_ALL, PIDS = PIDS, {"binance": PIDS["binance"]}
let(20, w, ("binance",))
put(os.path.join(WS, ".env"), ONE + "BINANCE__A2_API_KEY=k2\nBINANCE__A2_SECRET_KEY=s2\n")
let(200, w, ("binance",))
check(kills == [], "10 not before the threshold", kills)
let(300, w, ("binance",))
check(kills == [PIDS["binance"]] and len((load(at(hw.KILLS)) or {}).get("at") or []) == 1,
      "10 hung before a second account was added: killed once, so the account's own loops can start", (kills, load(at(hw.KILLS))))
# 永豐's odd-lot-era keys beside it are no account: one watch on those paths, one kill counted
w = machine(ONE + "SINOPAC_API_KEY=k\nSINOPAC_SECRET_KEY=s\nBINANCE__A2_API_KEY=k2\nBINANCE__A2_SECRET_KEY=s2\n")
state["argv"] = {PIDS["binance"]: None}
let(300, w, ("binance",))
check(kills == [PIDS["binance"]] and len((load(at(hw.KILLS)) or {}).get("at") or []) == 1,
      "10 …counted once with 永豐's old keys in .env", (set(w), kills, load(at(hw.KILLS))))

shutil.rmtree(BASE, ignore_errors=True)
print("FAILED" if fails else "all ok", fails or "")
sys.exit(1 if fails else 0)
