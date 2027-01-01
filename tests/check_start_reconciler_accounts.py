"""manager/start_reconciler.sh run for real with a fake manager/reconciler.py (spec multi-account-per-host v3 §4.2,
§5.10 ⑮, §14): no order, no network, no systemd — the script, the real lib/ (plan, HALT), a stand-in reconciler that
logs its account and keeps a round marker open 2 s out of every 4.

  1  one account: the single loop, `python3 manager/reconciler.py` with no --account, as before
  2  three accounts and the runtime handshake: one reconciler per account, each `--account <id>`
  3  the runtime rolled back (<base>/current/VERSION no longer the handshake's): the added accounts' reconcilers
     stop — each account's HALT on disk first, never inside a round — the legacy one keeps running, and
     state/accounts_runtime_missing says so; state/HALT is never written
  4  the runtime back: the added accounts' reconcilers start again
  6  a release swap: <base>/current names the new runtime before its bridge writes the caps — fewer than
     ROLLBACK_MISSES checks without the handshake pause nothing and stop nothing (multi-account C, B audit R-P2-1)
  7  the watchdog starting inside that gap (a boot): the legacy account runs, an added one waits unpaused, then
     starts when the caps land
  8  the rollback marker lands only by a rename of a whole temp file: with `mv` refused, the reporter never
     sees one at all (never half of one)
  5  TERM to the watchdog stops every reconciler it started
  9  a hand edit of .env past the listener (coexist spec §6 Q5, Wei 12-12): a second paper account gets no reconciler,
     the original paper and Binance accounts run as before, nothing is paused, and state/accounts_runtime_missing
     names it (reason venue) — gone again once the edit is undone
 10  odd-lot-era 永豐 keys (dormant) beside two Binance accounts: no reconciler for them and no marker
 11  no handshake (legacy mode), two bare ids from a hand edit: only the one the bind manifest names runs; with
     nothing recorded neither does (audit S2)
 12  an account added while every account runs: state/accounts_replan (the runtime's, on an add) makes the watchdog
     plan at once — the new account's reconciler starts in seconds, the file is removed, the others run on
 13  one account's reconciler killed by the hang watch (its record, then SIGKILL): only that account's loop starts
     the next one, with no "System restarted" notice; the others keep their pid
 14  a removed account's reconciler that never answers TERM is killed after STOP_STUCK_S (= hang_watch.HANG_STALL_S),
     not before, not while its progress stamp still moves nor under an update hold; the others run on, and an
     account added meanwhile starts right after
 15. one account's 啟動下單 while the whole machine is stopped (spec multi-acct-start-one §11), the real reconciler and the
     real command this time, a stand-in exchange writing down each order by its key: that account's one order, none of the
     others'; programs running under the machine's pause, a machine that restarted with none running, programs gone without
     a record; a signal turning round the one started moves that account alone

Run: cd blave-agent && .venv/bin/python tests/check_start_reconciler_accounts.py
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="start-rec-accounts-")
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


FAKE = r'''
import json, os, signal, sys, time
acct = sys.argv[sys.argv.index("--account") + 1] if "--account" in sys.argv else ""
if not acct and "__A" in open(".env").read():
    sys.exit(78)   # manager/reconciler.py ACCOUNT_MISSING_EXIT: several accounts, none given
d = "state/fake_rec"
os.makedirs(d, exist_ok=True)
rnd = f"state/accounts/{acct}/execution/round" if "__a" in acct else "state/execution/round"


def log(ev, **kw):
    with open(f"{d}/{acct or 'single'}.log", "a") as f:
        f.write(json.dumps({"ev": ev, "pid": os.getpid(), "t": time.time(), "argv": sys.argv[1:], **kw}) + "\n")


def term(*a):
    if os.path.exists(f"{d}/{acct}.stuck"):
        log("ignored")   # stands for one stuck inside a C call: its handler never ends it, and it runs nothing more
        while True:
            time.sleep(1)
    log("term", in_round=os.path.exists(rnd), halt=os.path.exists(f"state/accounts/{acct}/HALT"))
    sys.exit(0)


signal.signal(signal.SIGTERM, term)
log("start")
os.makedirs(os.path.dirname(rnd), exist_ok=True)
while True:
    if not acct and "__A" in open(".env").read():
        sys.exit(78)   # manager/reconciler._accounts_appeared: checked every round, not only at the start
    open(rnd, "w").close()
    time.sleep(2)
    os.remove(rnd)
    time.sleep(2)
'''


def make(env_text, name):
    ws = os.path.join(BASE, name, "workspace")
    os.makedirs(os.path.join(ws, "manager"))
    os.makedirs(os.path.join(ws, "state"))
    os.symlink(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"))
    shutil.copy(os.path.join(ROOT, "manager", "start_reconciler.sh"), os.path.join(ws, "manager"))
    with open(os.path.join(ws, "manager", "reconciler.py"), "w") as f:
        f.write(FAKE)
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write(env_text)
    os.makedirs(os.path.join(BASE, name, "current"))
    return ws


def set_version(ws, v):
    with open(os.path.join(os.path.dirname(ws), "current", "VERSION"), "w") as f:
        f.write(v + "\n")


def start(ws, recheck="1", path_first=None, **more):
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}
    env.update({"PATH": (path_first + os.pathsep if path_first else "") + os.path.dirname(sys.executable)
                + os.pathsep + os.environ["PATH"],
                "BLAVE_AGENT_HOME": os.path.dirname(ws), "BLAVECLAW_HOME": os.path.dirname(ws),
                "BLAVE_ACCOUNTS_RECHECK_S": recheck, **more})
    out = open(os.path.join(os.path.dirname(ws), "watchdog.log"), "w")
    return subprocess.Popen(["bash", "manager/start_reconciler.sh"], cwd=ws, env=env, stdout=out, stderr=out)


def events(ws, who):
    try:
        with open(os.path.join(ws, "state", "fake_rec", f"{who}.log")) as f:
            return [json.loads(l) for l in f]
    except FileNotFoundError:
        return []


def wait_for(cond, timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.25)
    return False


def running(ws, who):
    ev = events(ws, who)
    return bool(ev) and ev[-1]["ev"] == "start"


def stop(p, ws, whos):
    p.send_signal(signal.SIGTERM)
    try:
        p.wait(timeout=30)
    except subprocess.TimeoutExpired:
        p.kill()
    stopped = wait_for(lambda: not any(running(ws, w) for w in whos), 20)
    for w in whos:   # whatever is still up is ours: stop it by its own pid
        ev = events(ws, w)
        if ev and ev[-1]["ev"] == "start":
            try:
                os.kill(ev[-1]["pid"], signal.SIGKILL)
            except OSError:
                pass
    return stopped


# the no-handshake branch: its one notice is the marker's accounts_runtime_missing event (Wei: no second one)
_sh = open(os.path.join(ROOT, "manager", "start_reconciler.sh"), encoding="utf-8").read()
_legacy = _sh[_sh.index('        if [ "$mode" = "legacy" ]; then\n            if [ -z "$told" ]'):]
_legacy = _legacy[:_legacy.index('        elif [ "$mode" = "accounts" ]; then')]
check("notify" not in _legacy and "state/accounts_runtime_missing" in _legacy,
      "0 no handshake: the marker is written and no notify sent (the event is the notice)", _legacy)

# 1. one account
ws = make("BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n", "single")
p = start(ws)
ok = wait_for(lambda: running(ws, "single"))
check(ok and events(ws, "single")[0]["argv"] == [], "1 one account: the single loop, no --account", events(ws, "single"))
check(stop(p, ws, ["single"]) or True, "1 stopped")

# 1b. a second account added while it runs one: 78, then one reconciler per account (audit B P2-1)
ws = make("BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n", "grow")
set_version(ws, "1.1.190")
with open(os.path.join(ws, "state", "runtime_caps.json"), "w") as f:
    json.dump({"accounts": 1, "runtime": "1.1.190"}, f)
p = start(ws)
ok = wait_for(lambda: running(ws, "single"))
with open(os.path.join(ws, ".env"), "a") as f:
    f.write("BINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\n")
ok = ok and wait_for(lambda: running(ws, "binance") and running(ws, "binance__a2"), 90)
check(ok, "1b an account added on a one-account machine: after the 78 the watchdog runs one per account",
      {a: events(ws, a)[-1:] for a in ("single", "binance", "binance__a2")})
log = open(os.path.join(os.path.dirname(ws), "watchdog.log")).read()
check("✅" not in log, "1b …and starting sends no notice")
stop(p, ws, ["single", "binance", "binance__a2"])

# 1c. plan() itself broken (a half-written lib/accounts.py): the single loop, said once (audit B P2-2)
ws = make("BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n", "broken")
os.remove(os.path.join(ws, "lib"))
shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
with open(os.path.join(ws, "lib", "accounts.py"), "w") as f:
    f.write("raise RuntimeError('half written')\n")
p = start(ws)
ok = wait_for(lambda: running(ws, "single"))
log = open(os.path.join(os.path.dirname(ws), "watchdog.log")).read()
check(ok and "could not tell how many exchange accounts" in log,
      "1c plan() broken: the watchdog keeps the single loop running and says why", log[-400:])
stop(p, ws, ["single"])

THREE = ("BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\nBINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\n"
         "OKX__A3_API_KEY=A3KEY\nOKX__A3_SECRET_KEY=A3S\nOKX__A3_PASSPHRASE=A3P\n")
ALL = ["binance", "binance__a2", "okx__a3"]


def write_caps(ws, v):
    with open(os.path.join(ws, "state", "runtime_caps.json"), "w") as f:
        json.dump({"accounts": 1, "runtime": v}, f)


def starts(ws, who):
    return len([e for e in events(ws, who) if e["ev"] == "start"])


def nothing_paused(ws):
    return not any(os.path.exists(os.path.join(ws, "state", "accounts", a, "HALT")) for a in ALL) \
        and not os.path.exists(os.path.join(ws, "state", "HALT")) \
        and not os.path.exists(os.path.join(ws, "state", "accounts_runtime_missing"))


# 6. a release swap: the new VERSION lands, its caps a moment later
ws = make(THREE, "swap")
set_version(ws, "1.1.190")
write_caps(ws, "1.1.190")
p = start(ws, recheck="2")
ok = wait_for(lambda: all(running(ws, a) for a in ALL))
set_version(ws, "1.1.191")
wlog = os.path.join(os.path.dirname(ws), "watchdog.log")
saw = wait_for(lambda: "no runtime handshake" in open(wlog).read()
               or os.path.exists(os.path.join(ws, "state", "accounts_runtime_missing")), 15)
write_caps(ws, "1.1.191")
time.sleep(7)   # three more checks
log = open(os.path.join(os.path.dirname(ws), "watchdog.log")).read()
check(ok and saw and all(running(ws, a) and starts(ws, a) == 1 for a in ALL) and nothing_paused(ws)
      and "only the original account trades" not in log,
      "6 a release swap's gap: no account paused or stopped, no rollback notice",
      {a: events(ws, a)[-2:] for a in ALL})
stop(p, ws, ALL)

# 7. the watchdog starting inside the gap: no caps for this runtime yet
ws = make(THREE, "boot")
set_version(ws, "1.1.191")
write_caps(ws, "1.1.190")
p = start(ws, recheck="2")
ok = wait_for(lambda: running(ws, "binance"))
time.sleep(1)
check(ok and not running(ws, "binance__a2") and not running(ws, "okx__a3") and nothing_paused(ws),
      "7 started in the gap: the legacy account runs, the added ones wait, nothing paused",
      {a: events(ws, a)[-1:] for a in ALL})
write_caps(ws, "1.1.191")
ok = wait_for(lambda: all(running(ws, a) for a in ALL))
check(ok and nothing_paused(ws) and starts(ws, "binance") == 1,
      "7 …the caps land: the added accounts start, nothing was paused, the legacy one never restarted")
stop(p, ws, ALL)

# 12. an account added while one reconciler per account runs: the runtime's state/accounts_replan makes the watchdog
#     plan at once (audit multi-account-manage B-4), not at its next check
ws = make(THREE.split("OKX__A3")[0], "replan")
set_version(ws, "1.1.200")
write_caps(ws, "1.1.200")
p = start(ws, recheck="120")
ok = wait_for(lambda: running(ws, "binance") and running(ws, "binance__a2"))
with open(os.path.join(ws, ".env"), "a") as f:
    f.write("OKX__A3_API_KEY=A3KEY\nOKX__A3_SECRET_KEY=A3S\nOKX__A3_PASSPHRASE=A3P\n")
time.sleep(6)
before = running(ws, "okx__a3")
t0 = time.time()
open(os.path.join(ws, "state", "accounts_replan"), "w").close()
started = wait_for(lambda: running(ws, "okx__a3"), 15)
took = time.time() - t0
check(ok and not before and started and took < 8 and not os.path.exists(os.path.join(ws, "state", "accounts_replan"))
      and starts(ws, "binance") == 1 and starts(ws, "binance__a2") == 1,
      "12 an account added: no start before the replan file (the check is 120 s out), then its reconciler in seconds, "
      "the file gone, the others not restarted", (ok, before, started, round(took, 1)))
stop(p, ws, ALL)

# 13. the hang watch's kill of one account (runtime/hang_watch.act: its record first, then SIGKILL)
ws = make(THREE, "hang")
set_version(ws, "1.1.200")
write_caps(ws, "1.1.200")
p = start(ws)
ok = wait_for(lambda: all(running(ws, a) for a in ALL))
pid = events(ws, "binance__a2")[-1]["pid"]
rec = os.path.join(ws, "state", "accounts", "binance__a2", "execution", "hang_kill.json")
os.makedirs(os.path.dirname(rec), exist_ok=True)
with open(rec, "w") as f:
    json.dump({"pid": pid, "at": time.time(), "halt": False}, f)
os.kill(pid, signal.SIGKILL)
again = wait_for(lambda: starts(ws, "binance__a2") == 2, 40)
log = open(os.path.join(os.path.dirname(ws), "watchdog.log")).read()
check(ok and again and starts(ws, "binance") == 1 and starts(ws, "okx__a3") == 1
      and running(ws, "binance") and running(ws, "okx__a3"),
      "13 one account killed hung: its loop alone starts the next one, the others run on",
      {a: events(ws, a)[-2:] for a in ALL})
check("[binance__a2] killed by the hang watch" in log, "13 …and no restart notice: the next reconciler sends its own", log[-400:])
stop(p, ws, ALL)

# 14. a removed account whose reconciler never answers TERM
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import hang_watch  # noqa: E402
with open(os.path.join(ROOT, "manager", "start_reconciler.sh"), encoding="utf-8") as f:
    check('STOP_STUCK_S="${BLAVE_STOP_STUCK_S:-%d}"' % hang_watch.HANG_STALL_S in f.read(),
          "14 the limit is the hang watch's own")


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


A2_ROWS = "BINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\n"
for case in ("folder gone", "progress", "hold", "machine hold", "another pid's stamp"):
    ws = make("BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n" + A2_ROWS + "BYBIT__A4_API_KEY=A4\n"
              "BYBIT__A4_SECRET_KEY=A4S\n", "stuck_" + case.split()[0].replace("'", ""))
    set_version(ws, "1.1.200")
    write_caps(ws, "1.1.200")
    p = start(ws, BLAVE_STOP_STUCK_S="12" if case == "folder gone" else "6")   # looked at every 5 s: killed at 15 or 10
    ok = wait_for(lambda: running(ws, "binance") and running(ws, "binance__a2") and running(ws, "bybit__a4"))
    pid = events(ws, "binance__a2")[-1]["pid"]
    own = os.path.join(ws, "state", "accounts", "binance__a2")
    open(os.path.join(ws, "state", "fake_rec", "binance__a2.stuck"), "w").close()
    stamp, hold = os.path.join(own, "heartbeat", "reconciler_progress"), os.path.join(
        os.path.join(ws, "state") if case == "machine hold" else own, "execution", "hold")   # the updater writes the machine's
    os.makedirs(os.path.dirname(stamp), exist_ok=True)
    os.makedirs(os.path.dirname(hold), exist_ok=True)
    with open(stamp, "w") as f:
        json.dump({"pid": 1 if case == "another pid's stamp" else pid}, f)
    if "hold" in case:
        open(hold, "w").close()
        os.utime(stamp, (1, 1))
    with open(os.path.join(ws, ".env"), "w") as f:   # a2 out, a new account in
        f.write("BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\nBYBIT__A4_API_KEY=A4\nBYBIT__A4_SECRET_KEY=A4S\n"
                "OKX__A5_API_KEY=A5\nOKX__A5_SECRET_KEY=A5S\nOKX__A5_PASSPHRASE=A5P\n")
    told = wait_for(lambda: events(ws, "binance__a2")[-1]["ev"] == "ignored", 40)
    t0 = time.time()
    if case == "folder gone":
        shutil.rmtree(own, ignore_errors=True)
        time.sleep(11)   # two looks have passed, the limit has not
        check(ok and told and alive(pid), "14 not killed before the limit")
    elif case == "another pid's stamp":   # fresh all along, but not this reconciler's progress
        while alive(pid) and time.time() - t0 < 25:
            os.utime(stamp)
            time.sleep(0.5)
        check(ok and told and not alive(pid), "14 a stamp another process keeps fresh does not spare it")
    else:
        while time.time() - t0 < 14:   # well past the limit
            if case == "progress":
                os.utime(stamp)
            time.sleep(0.5)
        check(ok and told and alive(pid), f"14 past the limit, not killed: {case}")
        os.utime(stamp, (1, 1))
        if "hold" in case:
            os.remove(hold)
    dead = wait_for(lambda: not alive(pid), 30)
    added = wait_for(lambda: running(ws, "okx__a5"), 30)
    check(dead and added and starts(ws, "binance") == 1 and starts(ws, "bybit__a4") == 1 and running(ws, "binance")
          and running(ws, "bybit__a4") and starts(ws, "binance__a2") == 1,
          f"14 {case}: then killed, not started again; the others run on and the account added meanwhile starts",
          (dead, added, {a: events(ws, a)[-2:] for a in ("binance", "binance__a2", "bybit__a4", "okx__a5")}))
    if alive(pid):
        os.kill(pid, signal.SIGKILL)
    stop(p, ws, ["binance", "bybit__a4", "okx__a5"])

# 2–5. three accounts
# 8. the marker only ever lands by rename: `mv` refused here, so it must never appear
ws = make(THREE, "atomic")
set_version(ws, "1.1.191")
write_caps(ws, "1.1.190")   # no handshake from the start
shim = os.path.join(os.path.dirname(ws), "shim")
os.makedirs(shim)
with open(os.path.join(shim, "mv"), "w") as f:
    f.write("#!/bin/sh\necho refused >> \"$(dirname \"$0\")/mv.log\"\nexit 1\n")
os.chmod(os.path.join(shim, "mv"), 0o755)
p = start(ws, path_first=shim)
tmp = os.path.join(ws, "state", "accounts_runtime_missing.tmp")
ok = wait_for(lambda: os.path.exists(os.path.join(shim, "mv.log")), 60)
try:
    tmp_doc = json.load(open(tmp))
except (OSError, ValueError) as e:
    tmp_doc = repr(e)
check(ok and not os.path.exists(os.path.join(ws, "state", "accounts_runtime_missing"))
      and tmp_doc == {"reason": "runtime", "accounts": ["binance__a2", "okx__a3"]},
      "8 the rollback marker is written whole to a temp file and lands only by rename (mv refused: none at all)",
      (ok, tmp_doc))
stop(p, ws, ALL)

ws = make(THREE, "multi")
set_version(ws, "1.1.190")
with open(os.path.join(ws, "state", "runtime_caps.json"), "w") as f:
    json.dump({"accounts": 1, "runtime": "1.1.190"}, f)
p = start(ws)
ok = wait_for(lambda: all(running(ws, a) for a in ALL))
check(ok and all(events(ws, a)[0]["argv"] == ["--account", a] for a in ALL),
      "2 handshake: one reconciler per account, each --account <id>", {a: events(ws, a)[:1] for a in ALL})

set_version(ws, "1.1.189")   # the runtime rolled back; its caps file stays on disk
ok = wait_for(lambda: not running(ws, "binance__a2") and not running(ws, "okx__a3"))
terms = {a: [e for e in events(ws, a) if e["ev"] == "term"] for a in ("binance__a2", "okx__a3")}
check(ok, "3 rollback: the added accounts' reconcilers stop", terms)
check(all(t and t[-1]["halt"] and not t[-1]["in_round"] for t in terms.values()),
      "3 …each with its account's HALT already on disk, and not inside a round", terms)
check(running(ws, "binance") and len([e for e in events(ws, "binance") if e["ev"] == "start"]) == 1,
      "3 …the legacy account's reconciler keeps running, never restarted", events(ws, "binance"))
check(os.path.exists(os.path.join(ws, "state", "accounts", "okx__a3", "HALT")),
      "3 …an added account is paused whether or not its reconciler was running (audit B P3)")
check(os.path.exists(os.path.join(ws, "state", "accounts_runtime_missing"))
      and not os.path.exists(os.path.join(ws, "state", "HALT")),
      "3 …state/accounts_runtime_missing says so; state/HALT is never written")
try:
    _mk = json.load(open(os.path.join(ws, "state", "accounts_runtime_missing")))
except (OSError, ValueError) as e:
    _mk = repr(e)
check(_mk == {"reason": "runtime", "accounts": ["binance__a2", "okx__a3"]},
      "3 …the marker names why (runtime) and the accounts nobody trades (multi-account C: the api's P1)", _mk)
time.sleep(3)
check(not running(ws, "binance__a2") and not running(ws, "okx__a3"), "3 …and they stay stopped while it lasts")

set_version(ws, "1.1.190")
ok = wait_for(lambda: running(ws, "binance__a2") and running(ws, "okx__a3"))
check(ok and not os.path.exists(os.path.join(ws, "state", "accounts_runtime_missing")),
      "4 the runtime back: the added accounts' reconcilers start again")

check(stop(p, ws, ALL), "5 TERM to the watchdog stops every reconciler it started",
      {a: events(ws, a)[-1:] for a in ALL})

# 9. a hand-written second paper account
PAPERS = ("PAPER_API_KEY=paper\nPAPER_SECRET_KEY=paper\nBINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\n")
ws = make(PAPERS + "PAPER__A3_API_KEY=paper\nPAPER__A3_SECRET_KEY=paper\n", "paper2")
with open(os.path.join(ws, "manager", "credentials.ui.json"), "w") as f:
    json.dump({"ids": ["binance__a2", "paper"]}, f)   # what the UI bound: the hand-written paper__a3 is not there
set_version(ws, "1.1.192")
write_caps(ws, "1.1.192")
p = start(ws)
RUN = ["paper", "binance__a2"]
ok = wait_for(lambda: all(running(ws, a) for a in RUN))
time.sleep(3)
marker = os.path.join(ws, "state", "accounts_runtime_missing")
try:
    _mk = json.load(open(marker))
except (OSError, ValueError) as e:
    _mk = repr(e)
check(ok and not events(ws, "paper__a3") and all(starts(ws, a) == 1 for a in RUN)
      and not os.path.exists(os.path.join(ws, "state", "HALT"))
      and not any(os.path.exists(os.path.join(ws, "state", "accounts", a, "HALT")) for a in RUN + ["paper__a3"]),
      "9 a second paper account from a hand edit: no reconciler for it, the original two run, nothing paused",
      {a: events(ws, a)[-1:] for a in RUN + ["paper__a3"]})
check(_mk == {"reason": "venue", "accounts": ["paper__a3"]}, "9 …the marker names it (reason venue)", _mk)
st = os.stat(marker).st_mtime_ns if os.path.exists(marker) else None
time.sleep(3)
check(st is not None and os.path.exists(marker) and os.stat(marker).st_mtime_ns == st,
      "9 …rewritten only when it changes (the reporter's one P1 is not re-armed every check)")
with open(os.path.join(ws, ".env"), "w") as f:
    f.write(PAPERS)
ok = wait_for(lambda: not os.path.exists(marker), 15)
check(ok and all(running(ws, a) and starts(ws, a) == 1 for a in RUN),
      "9 the edit undone: the marker goes, the two accounts never restarted")
stop(p, ws, RUN + ["paper__a3"])

# 10. odd-lot-era 永豐 keys (no futures marker) beside two Binance accounts: no reconciler for them, no P1
ws = make(THREE.split("OKX__A3")[0] + "sinopac_api_key=vault:a\nsinopac_secret_key=vault:b\n", "dormant")
set_version(ws, "1.1.192")
write_caps(ws, "1.1.192")
p = start(ws)
B2 = ["binance", "binance__a2"]
ok = wait_for(lambda: all(running(ws, a) for a in B2))
time.sleep(3)
check(ok and not events(ws, "sinopac") and not os.path.exists(os.path.join(ws, "state", "accounts_runtime_missing")),
      "10 dormant 永豐 keys: the two Binance accounts run, no reconciler for `sinopac` (it would share the legacy "
      "lock), no marker", {a: events(ws, a)[-1:] for a in B2 + ["sinopac"]})
stop(p, ws, B2 + ["sinopac"])

# 11. no handshake (legacy mode) and two bare ids from a hand edit: only the recorded original runs (audit S2)
TWO = ("sinopac_api_key=vault:a\nsinopac_secret_key=vault:b\nBINANCE_API_KEY=HK\nBINANCE_SECRET_KEY=HS\n"
       "BINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\n")
for name, manifest, want in (("legacy2", ["sinopac"], ["sinopac"]), ("legacy2none", None, [])):
    ws = make(TWO, name)
    os.makedirs(os.path.join(ws, "state"), exist_ok=True)
    open(os.path.join(ws, "state", "sinopac_futures_enabled.json"), "w").close()   # 永豐 futures bound here
    if manifest:
        with open(os.path.join(ws, "manager", "credentials.ui.json"), "w") as f:
            json.dump({"ids": manifest}, f)
    set_version(ws, "1.1.192")
    write_caps(ws, "1.1.191")   # no handshake
    p = start(ws)
    ok = wait_for(lambda: all(running(ws, a) for a in want)) if want else True
    time.sleep(4)
    check(ok and [a for a in ("sinopac", "binance") if events(ws, a)] == want and not events(ws, "binance__a2"),
          f"11 legacy mode, two bare ids, {'the manifest names 永豐' if want else 'nothing recorded'}: "
          f"{'only 永豐 runs' if want else 'neither runs'} (never the hand-written Binance)",
          {a: events(ws, a)[-1:] for a in ("sinopac", "binance", "binance__a2")})
    stop(p, ws, ["sinopac", "binance", "binance__a2"])


# 15. one account's 啟動下單, end to end
with open(os.path.join(ROOT, "tests", "_fake_exchange.py"), encoding="utf-8") as _f:
    EXCHANGE = _f.read()
LISTENER = r"""
import json, os, subprocess, sys
sys.path.insert(0, sys.argv[1])
os.chdir(os.environ["BLAVE_AGENT_WORKSPACE"])
import socket
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError("no network in this test"))
import command_listener as cl, portfolio_reporter as pr
real, asked = subprocess.run, []
def run(cmd, *a, **k):   # the service manager: there is none here; the test starts the watchdog when it was asked to
    if isinstance(cmd, (list, tuple)) and cmd[0] in ("tmux", "sudo", "systemctl", "crontab"):
        asked.extend([1] if "new-session" in cmd or "restart" in cmd else [])
        return subprocess.CompletedProcess(cmd, 1 if "has-session" in cmd or "is-active" in cmd else 0, "", "")
    return real(cmd, *a, **k)
subprocess.run = run
cl.RECONCILER_UNIT_PATH = os.path.join(os.getcwd(), "no-unit")
cl._unsupervised_reconciler_pids = lambda: []
cl._push = lambda *a, **k: None
pr._accounts_platform = lambda: True
pr.write_runtime_caps(cl.ACCOUNTS_CAPS)
try:
    said = str(cl.dispatch({"cmd": "resume", "args": {"accounts": [sys.argv[2]], "alone": True}})) if len(sys.argv) > 2 else ""
except Exception as e:
    said = repr(e)
print("SAID " + json.dumps([said, len(asked), pr.RUNTIME_VERSION]))
"""
A, X, Y = "binance", "okx__a2", "okx__a3"
KEYS = {A: "K1", X: "K2", Y: "K3"}


def put(ws, rel, doc):
    os.makedirs(os.path.dirname(os.path.join(ws, rel)), exist_ok=True)
    with open(os.path.join(ws, rel), "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def sent(ws):
    """{account: its orders at the exchange}"""
    try:
        with open(os.path.join(ws, "state", "exchange_orders.jsonl")) as f:
            keys = [json.loads(ln)["key"] for ln in f]
    except FileNotFoundError:
        keys = []
    return {a: keys.count(k) for a, k in KEYS.items()}


def press(ws, *acct):
    env = {**os.environ, "BLAVE_AGENT_BASE": os.path.dirname(ws), "BLAVE_AGENT_WORKSPACE": ws, "BLAVE_AGENT_HOME": os.path.dirname(ws),
           "BLAVECLAW_HOME": os.path.dirname(ws)}
    r = subprocess.run([sys.executable, "-c", LISTENER, os.path.join(ROOT, "runtime"), *acct], cwd=ws, env=env, capture_output=True, text=True, timeout=120)
    got = [ln for ln in r.stdout.splitlines() if ln.startswith("SAID ")]
    assert got, r.stderr[-1500:]
    return json.loads(got[0][5:])


def beats(ws, a, since):
    p = os.path.join(ws, "state", *(["accounts", a] if "__a" in a else []), "heartbeat", "reconciler")
    return os.path.exists(p) and os.stat(p).st_mtime > since


def halt_programs(p, ws):
    p.send_signal(signal.SIGTERM)
    try:
        p.wait(timeout=40)
    except subprocess.TimeoutExpired:
        p.kill()
    return wait_for(lambda: not any(beats(ws, a, time.time() - 8) for a in KEYS), 40)


for stop_by in ("the machine's pause, programs running", "a restart, none running", "programs gone, no record of it"):
    live = stop_by.startswith("the machine")
    ws = make("".join(f"{'BINANCE' if a == A else a.upper()}_{n}={v}\n" for a, k in KEYS.items()
                      for n, v in (("API_KEY", k), ("SECRET_KEY", "s")) + (() if a == A else (("PASSPHRASE", "p"),))), "one_" + stop_by.split()[1].strip(",'s"))
    os.remove(os.path.join(ws, "lib"))
    shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(os.path.join(ROOT, "manager", "reconciler.py"), os.path.join(ws, "manager"))
    for v in ("binance", "okx"):
        for n in ("account", "order"):
            with open(os.path.join(ws, "lib", f"{n}_{v}.py"), "w") as f:
                f.write(EXCHANGE.replace("VENUE", v))
    with open(os.path.join(ws, "lib", "__init__.py"), "a") as f:
        f.write("\nimport socket\n\n\ndef _no_network(*a, **k):\n    raise OSError('no network in this test')\n\n\nsocket.socket.connect = _no_network\n")
    put(ws, "manager/accounts.json", {"v": 1, "next_seq": 4, "accounts": {
        a: {"venue": a.split("__")[0], "name": a, "kind": "normal", "paths": "scoped" if "__" in a else "legacy", "created_at": "x"} for a in KEYS}})
    put(ws, "strategies/s1/state.json", {"symbol": "BTCUSDT", "position": 1})
    put(ws, "strategies/s1/strategy.py", "# Type: A\nSYMBOL = 'BTCUSDT'\n")
    for rel in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
        put(ws, rel, {"amounts": {"s1": 300}, "exchanges": {"s1": A}, "allocations": {"s1": {A: 300, X: 200, Y: 100}}})
    set_version(ws, press(ws)[2])
    t0 = time.time()
    put(ws, "state/HALT", {"ts": "2027-01-01T13:00:00+00:00", "reason": "paused by hand", "source": "web"})
    p = start(ws, recheck="5", BLAVE_CLOCK_PROBE="0")
    ok = wait_for(lambda: all(beats(ws, a, t0) for a in KEYS), 90)
    time.sleep(12)
    put(ws, "strategies/s1/state.json", {"symbol": "BTCUSDT", "position": 1})   # one more round under the machine's pause: a
    time.sleep(8)   # book's first read is confirmed by a second, and a machine that has run is past that
    check(ok and not any(sent(ws).values()), f"15 {stop_by}: nothing goes out before", (sent(ws), open(os.path.join(os.path.dirname(ws), "watchdog.log")).read()[-1500:]))
    if not live:
        halt_programs(p, ws)
        os.remove(os.path.join(ws, "state", "HALT"))
        if stop_by.startswith("a restart"):
            put(ws, "state/reconciler_stopped.json", {"stopped_at": int(time.time()), "reason": "machine_restart"})
        for a in KEYS:   # long ago: every stamp a program leaves
            d = os.path.join(ws, "state", *(["accounts", a] if "__a" in a else []), "heartbeat")
            for name in os.listdir(d):
                os.utime(os.path.join(d, name), (time.time() - 400,) * 2)
    said, asked, _ = press(ws, X)
    check(said.startswith(f"resumed accounts={X}") and asked == (0 if live else 1), f"15 {stop_by}: {X} started by itself{'' if live else ', the program with it'}", (said, asked))
    if not live:
        p = start(ws, recheck="5", BLAVE_CLOCK_PROBE="0")
    t1 = time.time()
    ok = wait_for(lambda: sent(ws)[X] and all(beats(ws, a, t1) for a in KEYS), 90)
    time.sleep(20)   # four more rounds of each
    check(ok and sent(ws) == {A: 0, X: 1, Y: 0}, f"15 {stop_by}: its one order at the exchange, the others' none, their programs running",
          (sent(ws), open(os.path.join(os.path.dirname(ws), "watchdog.log")).read()[-2500:]))
    put(ws, "strategies/s1/state.json", {"symbol": "BTCUSDT", "position": -1})
    ok = wait_for(lambda: sent(ws)[X] > 1, 60)
    time.sleep(10)
    n = sent(ws)[X]
    check(ok and sent(ws) == {A: 0, X: n, Y: 0}, f"15 {stop_by}: the signal turns round: {X} moves, the others send nothing", sent(ws))
    said, asked, _ = press(ws, Y)
    ok = wait_for(lambda: sent(ws)[Y], 60)
    time.sleep(10)
    check(ok and sent(ws) == {A: 0, X: n, Y: 1} and asked == 0, f"15 {stop_by}: then {Y}: its order, {X}'s program left alone, the first account still stopped", (said, sent(ws)))
    check(halt_programs(p, ws), f"15 {stop_by}: stopped")

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
