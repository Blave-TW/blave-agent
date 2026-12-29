"""tests/_own_tmp.py and _own_tmp.js: what a test and its children make under TMPDIR is gone when it ends — passed, red, crashed,
stopped by a signal — with the same exit as without it; what a killed one left goes with the next; nobody else's folder does.
Run: .venv/bin/python tests/check_own_tmp.py"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
fails = 0


def check(name, ok, got=""):
    global fails
    fails += not ok
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {got}"))


# each makes a folder itself and one through a child, says "ready", then ends as told
PY = """
import subprocess, sys, tempfile, time
sys.path.insert(0, %r)
import _own_tmp
_own_tmp.use(); _own_tmp.use()
open(tempfile.mkdtemp(prefix='a-') + '/f', 'w').write('x')
subprocess.run([sys.executable, '-c', "import tempfile; tempfile.mkdtemp(prefix='child-')"])
print('ready', flush=True)
{'pass': lambda: None, 'red': lambda: sys.exit(3), 'crash': lambda: 1 / 0, 'wait': lambda: time.sleep(60)}[sys.argv[1]]()
""" % HERE
JS = """
const fs = require('fs'), os = require('os'), path = require('path'), use = require(%r);
use(); use();
fs.writeFileSync(path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'a-')), 'f'), 'x');
require('child_process').spawnSync(process.execPath, ['-e', "require('fs').mkdtempSync(require('path').join(require('os').tmpdir(), 'child-'))"]);
console.log('ready');
({ pass: () => {}, red: () => process.exit(3), crash: () => { throw new Error('x'); }, wait: () => setTimeout(() => {}, 60000) })[process.argv[1]]();
""" % os.path.join(HERE, "_own_tmp.js")

for name in ("SIGTERM", "SIGHUP", "SIGALRM", "SIGINT"):   # started under nohup or in the background, some are ignored here and in every child
    if hasattr(signal, name) and signal.getsignal(getattr(signal, name)) == signal.SIG_IGN:
        signal.signal(getattr(signal, name), signal.SIG_DFL)

root = tempfile.mkdtemp(prefix="own-tmp-")
try:
    for lang, cmd in (("py", [sys.executable, "-c", PY]), ("js", ["node", "-e", JS])):
        if not shutil.which(cmd[0]):
            print(f"SKIP {lang}: no {cmd[0]}")
            continue

        def run(how, sig=None, **env):
            tmp = tempfile.mkdtemp(dir=root)
            p = subprocess.Popen([*cmd, how], env={**os.environ, "BLAVE_KEEP_TMP": "", "TMPDIR": tmp, "TEMP": tmp, "TMP": tmp, **env},
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            p.stdout.readline()
            while_on = [sorted(x.split("-")[0] for x in os.listdir(os.path.join(tmp, d))) for d in os.listdir(tmp)] if sig else None
            if sig:
                p.send_signal(sig)
            p.communicate(timeout=60)
            return p.returncode, os.listdir(tmp), while_on, tmp

        for how, rc in (("pass", 0), ("red", 3), ("crash", 1)):
            got = run(how)
            check(f"{lang} {how}: nothing left, exit {rc}", got[:2] == (rc, []), got)
        if os.name != "posix":
            continue
        for name in ("SIGTERM", "SIGHUP", "SIGALRM"):
            sig = getattr(signal, name)
            got = run("wait", sig)
            check(f"{lang} stopped by {name}: nothing left, ended by that signal", got[:3] == (-sig, [], [["a", "child"]]), got)
        rc, left, _, _ = run("wait", signal.SIGINT)
        check(f"{lang} Ctrl-C: nothing left", rc != 0 and left == [], (rc, left))
        rc, left, _, tmp = run("pass", BLAVE_KEEP_TMP="1")
        check(f"{lang} BLAVE_KEEP_TMP=1: kept", rc == 0 and len(left) == 1 and left[0].startswith("bt-keep-"), left)

        # a killed run's: an hour later, by the next run in the same place; not a fresh one, a live process's, or anyone else's
        rc, left, _, tmp = run("wait", signal.SIGKILL)
        dead, old = left[0], time.time() - 4000
        for keep in (f"bt-{os.getpid()}-x", "coinw-live-abc", "bt-keep-abc", "bt-notes", dead + "f"):   # the last: as new as it gets
            os.makedirs(os.path.join(tmp, keep), exist_ok=True)
            if keep != dead + "f":
                os.utime(os.path.join(tmp, keep), (old, old))
        before = subprocess.run([*cmd, "pass"], env={**os.environ, "BLAVE_KEEP_TMP": "", "TMPDIR": tmp}, capture_output=True).returncode, dead in os.listdir(tmp)
        os.utime(os.path.join(tmp, dead), (old, old))
        subprocess.run([*cmd, "pass"], env={**os.environ, "BLAVE_KEEP_TMP": "", "TMPDIR": tmp}, capture_output=True)
        got = sorted(os.listdir(tmp))
        # one that cannot be deleted, and a number too long for a pid: passed over, and the run goes on
        ro, long = os.path.join(tmp, dead.rsplit("-", 1)[0] + "-ro"), os.path.join(tmp, "bt-" + "9" * 30 + "-x")
        os.makedirs(os.path.join(ro, "sub"))
        os.makedirs(long)
        open(os.path.join(ro, "sub", "f"), "w").close()
        os.chmod(os.path.join(ro, "sub"), 0o500)
        for p in (ro, long):
            os.utime(p, (old, old))
        r = subprocess.run([*cmd, "pass"], env={**os.environ, "BLAVE_KEEP_TMP": "", "TMPDIR": tmp}, capture_output=True, text=True)
        os.chmod(os.path.join(ro, "sub"), 0o700)
        check(f"{lang} one that cannot be deleted, one with a number too long for a pid: passed over, exit 0",
              r.returncode == 0 and os.path.exists(os.path.join(ro, "sub", "f")) and os.path.isdir(long), (r.returncode, r.stderr[-300:]))
        check(f"{lang} killed: left for an hour, then gone with the next run; the others stay",
              rc == -signal.SIGKILL and before == (0, True) and got == sorted([f"bt-{os.getpid()}-x", "coinw-live-abc", "bt-keep-abc", "bt-notes", dead + "f"]), (rc, before, got))
finally:
    shutil.rmtree(root, True)

live = [f for f in sorted(os.listdir(HERE)) if f.startswith("live_") and f.endswith(".py")]
check("the scripts for real accounts leave what they made", live and not any(
    m in open(os.path.join(HERE, f), encoding="utf-8").read() for f in live for m in ("_own_tmp", "coinw_chain", "_flatten_world", "_ledger_world")), live)
print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
