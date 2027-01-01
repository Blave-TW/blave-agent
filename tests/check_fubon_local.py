"""富邦 on the desktop app: what binds it (runtime/fubon_service.py), its connect steps (runtime/fubon_connect.py), the
worker's supervisor and the app's commands (runtime/fubon_local.py). Real child processes running a stand-in worker; no
fubon_neo, no login, no network. The shipped files are locked: everything past §1 runs with the gate patched open.

  1. shipped shut: both venue_traits copies, every fubon_local op NOT_OPEN with nothing written, never wanted.
  2. the constants this side repeats are lib/fubon_worker's and lib/fubon_vault's; every reason the worker can give has
     a probe.state of its own.
  3. wanted(), and the supervisor: credentials on the first stdin line only, cwd = the workspace, unbind → leaves by
     itself, one that ignores the close is killed only past the grace, respawn spacing, STOP, shutdown, reap.
  4. frozen: a worker whose heartbeat and snapshot both stand still is stopped, then killed; one waiting to log in again
     (snapshot alone moves) and one after a laptop's sleep are left alone.
  5. credentials: stand-ins only in .env, the worker's own resolve() reads the line back, any other fubon_* write
     refused, unbind forgets everything but the futures-enabled marker.
  6. steps: one-field certificate password, 確認登入 goes on to the start in one press, classes only (no broker text in the
     status or the report), a failed start pressed again beside the worker, an unbind meanwhile, a key change with the
     app's box closed, an interrupted step swept.
  7. clear_log: the SDK's own files go, anything else stays and is refused, never beside a running login.
  8. setup: both packages at their pins, checked without importing the SDK.

Run: cd blave-agent && .venv/bin/python tests/check_fubon_local.py
"""
import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="fubon-local-")
WS = os.path.join(BASE, "workspace")   # the credentials folder sits beside it, inside this temp dir
STATE = os.path.join(WS, "state")
os.makedirs(os.path.join(WS, "lib"))
os.makedirs(os.path.join(STATE, "heartbeat"))
os.environ.update(BLAVE_AGENT_WORKSPACE=WS, BLAVE_AGENT_LOCAL="1")
sys.path.insert(0, os.path.join(ROOT, "runtime"))

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


def src(*rel):
    with open(os.path.join(ROOT, *rel), encoding="utf-8") as f:
        return f.read()


cl = types.ModuleType("command_listener")   # stand-in: the helpers these modules take from it
cl._local_child_env = lambda **extra: dict(os.environ, **extra)
cl._child_kw = lambda **kw: dict({"stdin": subprocess.DEVNULL}, **kw)
cl.broker_store_args = lambda venue, env, account=None: {"env": env}
cl.broker_account_ok = lambda a: a == "new"
cl.broker_add_precheck = lambda venue: None
sys.modules["command_listener"] = cl

# whichever way the switches ship, this file starts from them shut
SWITCHES = re.compile(r"\n_FUBON_READ = (True|False)\n_FUBON_MODES = (\((?:\"futures\",)?\))\n")
SHUT = "\n_FUBON_READ = False\n_FUBON_MODES = ()\n"
_vt = sys.modules["venue_traits"] = types.ModuleType("venue_traits")
_vt.__file__ = os.path.join(ROOT, "runtime", "venue_traits.py")
with open(_vt.__file__, encoding="utf-8") as f:
    exec(compile(SWITCHES.sub(SHUT, f.read()), _vt.__file__, "exec"), _vt.__dict__)  # noqa: S102

import fubon_connect as fc  # noqa: E402
import fubon_local as fl  # noqa: E402
import fubon_service as svc  # noqa: E402
import portfolio_reporter as pr  # noqa: E402

ENV, STOP, WANTED = os.path.join(WS, ".env"), os.path.join(WS, svc.LOGIN_STOPPED), os.path.join(WS, svc.WANTED)
SNAP, BEAT = os.path.join(STATE, "fubon_account.json"), os.path.join(STATE, "heartbeat", "fubon_worker")
LOG = os.path.join(WS, "log")
OUT, MODE = os.path.join(STATE, "standin.txt"), os.path.join(WS, "lib", "mode")
SECRET = "d" * 40
fl.set_seal_key(SECRET)
B = {"api_key": "key-1", "person_id": "A123456789", "ca_password": ""}


def seal(d):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key = hmac.new(SECRET.encode(), fl._SEAL_INFO, hashlib.sha256).digest()
    nonce = os.urandom(12)
    return base64.b64encode(nonce + AESGCM(key).encrypt(nonce, json.dumps(d).encode(), fl._SEAL_AAD)).decode()


def code_of(fn, *args):
    try:
        fn(*args)
    except ValueError as e:
        return fc.cc._code(e, "?")
    return None


class Deferred:
    def __init__(self, fn, cleanup=None):
        self.fn, self.cleanup = fn, cleanup

    def run(self):
        try:
            return self.fn()
        except ValueError as e:
            return fc.cc._code(e, "?")
        finally:
            self.cleanup()


def op(name, **kw):
    return fl.local_dispatch(dict(kw, op=name), Deferred)


def tree():
    return sorted(os.path.relpath(os.path.join(d, n), BASE) for d, _s, ns in os.walk(BASE) for n in ns)


# ── 1. shipped shut ──
real_modes = svc.venue_traits.verified_modes
shipped = [SWITCHES.findall(src(d, "venue_traits.py")) for d in ("lib", "runtime")]
check(shipped[0] == shipped[1] and shipped[0] in ([("False", "()")], [("True", "()")], [("True", '("futures",)')]) and real_modes("fubon") == (),
      "1 both venue_traits copies ship 富邦 the same way: shut, orders alone shut, or open", shipped)
before = tree()
got = {o: code_of(lambda o=o: op(o, **({"expect": "x"} if o in fl._LOGIN_OPS else {"sealed": "x"} if o in ("bind", "secrets") else {})))
       for o in fl.LOCAL_OPS}
check(set(got.values()) == {"NOT_OPEN"} and tree() == before, "1 …every fubon_local op refuses NOT_OPEN, nothing written", got)

theirs = [os.path.join(STATE, n) for n in ("fubon_account.json", "fubon_login_stopped.json", "fubon_login_retry.json", "fubon_login_ok.json",
                                           "fubon_probe.json", "fubon_recovered.json")]
for f_ in theirs:
    open(f_, "w").close()
svc.sweep_unbound(WS), fl.reap_orphan(lambda pid: "")
check(all(os.path.exists(f_) for f_ in theirs), "1 …files of the same names stay: a daemon start sweeps nothing", [f_ for f_ in theirs if not os.path.exists(f_)])

gate = {"open": True}
svc.venue_traits.verified_modes = lambda v: (("futures",) if gate["open"] else ()) if v == "fubon" else real_modes(v)
svc.sweep_unbound(WS)
check(not any(os.path.exists(f_) for f_ in theirs), "1 open, 富邦 not bound: the sweep takes them")
check(code_of(op, "setup") == "WORKSPACE_OLD", "1 this runtime open, the workspace's lib without 富邦: WORKSPACE_OLD")
with open(os.path.join(WS, "lib", "venue_traits.py"), "w", encoding="utf-8") as f:
    f.write(SWITCHES.sub('\n_FUBON_READ = False\n_FUBON_MODES = ("futures",)\n', src("lib", "venue_traits.py")))
check(code_of(op, "setup") == "WORKSPACE_OLD", "1 …the workspace's opened for orders and not for reading: still WORKSPACE_OLD")
with open(os.path.join(WS, "lib", "venue_traits.py"), "w", encoding="utf-8") as f:   # for reading alone: enough to connect
    f.write(SWITCHES.sub('\n_FUBON_READ = True\n_FUBON_MODES = ()\n', src("lib", "venue_traits.py")))
os.environ.pop("BLAVE_AGENT_LOCAL")
check(code_of(op, "setup") == "NOT_LOCAL", "1 never on a cloud host")
os.environ["BLAVE_AGENT_LOCAL"] = "1"

# ── 2. both sides say the same ──
sys.path.insert(0, ROOT)
from lib import fubon_vault as fv, fubon_worker as fw  # noqa: E402

rel = lambda p: os.path.relpath(p, os.path.dirname(os.path.dirname(os.path.abspath(fw.__file__))))  # noqa: E731
check(svc.fingerprint("k", "p") == fv.fingerprint("k", "p") and svc.SECRETS == fv.SECRETS and svc.PW_PREFIX == fv.PW_PREFIX
      and {k: v for k, v in svc.bound_env("k", "p").items() if k != "fubon_ca_path"} == {k: v for k, v in fv.bound_env("k", "p").items() if k != "fubon_ca_path"}
      and set(svc.bound_env("k", "p")) == set(fv.bound_env("k", "p")) and os.path.basename(fv.PFX) == "fubon.pfx",
      "2 the stand-ins: runtime/fubon_service = lib/fubon_vault")
check((svc.WANTED, svc.LOGIN_STOPPED, os.path.join("state", svc.SNAPSHOT), os.path.join("state", "fubon_probe.json"))
      == tuple(rel(p) for p in (fw.WANTED_PATH, fw.STOP_PATH, fw.OUT_PATH, fw.PROBE_PATH))
      and [os.path.relpath(p, WS) for p in fl._paths()["alive"]] == [rel(fw.HEARTBEAT_PATH), rel(fw.OUT_PATH)]
      and os.path.basename(fc._paths()["sdk_log"]) == os.path.basename(fw.SDK_LOG_PATH),
      "2 the files: = lib/fubon_worker's")
check((fc.UNVERIFIED_EXIT, fc.STATE_EXIT, fc.NOT_BOUND_EXIT, fl.UNVERIFIED_EXIT) == (fw.UNVERIFIED_EXIT, fw.STATE_EXIT, fw.NOT_BOUND_EXIT, fw.UNVERIFIED_EXIT)
      and fl.STOP_ON_EOF == fw.STOP_ON_EOF and list(fl._CHILD_FLAGS) == [fv.STDIN_FLAG] and fc.PINS["fubon-neo"] == fw.SDK_VERSION,
      "2 exit codes, flags and the SDK pin: = lib/fubon_worker's")
check(fl.STOP_GRACE_S > fw.CALL_TIMEOUT_S and fl.FROZEN_S > fw.POLL_S + 2 * fw.CALL_TIMEOUT_S,
      "2 the grace outlasts one stuck SDK call; frozen is well past the slowest thing a live worker does")
W_SRC = src("lib", "fubon_worker.py")
# a worker-side STOP alone; the probe never meets it (its session is seconds old)
WORKER_ONLY = {"KEY_REVOKED"}
said = set(re.findall(r'LoginError\([^\n]*(?:\n[^\n]*)?"([A-Z_]{4,})"\)', W_SRC)) | set(re.findall(r'_login_stopped\([^\n]*"([A-Z_]{4,})"\)', W_SRC)) | {"TIMEOUT", "READ", "UNKNOWN"}
check({"SDK_LOG", "VERSION", "NO_FUTURES", "MULTI_ACCOUNT", "NOT_SIGNED", "NO_KEY", "TESTED", "KEY_REVOKED"} <= said and said - WORKER_ONLY == set(fc.LOGIN_STATES)
      and len(set(fc.LOGIN_STATES.values())) == len(fc.LOGIN_STATES), "2 every reason the worker gives has its own probe.state", said ^ set(fc.LOGIN_STATES))

# ── 3. wanted() and the supervisor ──
with open(os.path.join(WS, "lib", "fubon_worker.py"), "w") as f:
    f.write(r'''
import json, os, sys, time
ws = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
mode = open(os.path.join(ws, "lib", "mode")).read().strip()
first = b""
while not first.endswith(b"\n"):
    b = os.read(0, 1)
    if not b:
        break
    first += b
with open(os.path.join(ws, "state", "standin.txt"), "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "line": json.loads(first or b"null"),
                        "stdin": os.environ.get("BLAVE_FUBON_STDIN"), "eof": os.environ.get("BLAVE_FUBON_STOP_ON_EOF"),
                        "leak": [k for k, v in os.environ.items() if v in ("key-1", "A123456789")]}) + "\n")
if mode.startswith("exit:"):
    sys.exit(int(mode[5:]))
if mode == "eof":
    while os.read(0, 4096):
        pass
    for n in ("fubon_account.json", "fubon_login_retry.json"):   # the worker's own last writes, logging out
        open(os.path.join(ws, "state", n), "w").close()
    with open(os.path.join(ws, "state", "standin.txt"), "a") as f:
        f.write('"left"\n')
    sys.exit(0)
while True:
    time.sleep(0.1)
''')


def mode(m):
    with open(MODE, "w") as f:
        f.write(m)


def lines():
    try:
        with open(OUT) as f:
            return [json.loads(x) for x in f]
    except FileNotFoundError:
        return []


def starts():
    return [x for x in lines() if isinstance(x, dict)]


def bind(b=B, wanted=True, text=None):
    """.env as the connect flow leaves it, and its finish marker."""
    with open(ENV, "w") as f:
        f.write("".join(f"{k}={v}\n" for k, v in svc.bound_env(b["api_key"], b["person_id"], WS).items()) if text is None else text)
    if wanted:
        open(WANTED, "w").close()
    elif os.path.exists(WANTED):
        os.remove(WANTED)


def until(cond, s=8.0):
    t = time.time() + s
    while not cond() and time.time() < t:
        time.sleep(0.03)
    return cond()


def exited(p):
    return until(lambda: p.poll() is not None)


bind()
check(svc.wanted(WS) == (True, None), "3 gate open, bound, finished, no STOP: wanted")
gate["open"] = False
check(svc.wanted(WS)[0] is False, "3 …gate shut: never")
gate["open"] = True
bind(wanted=False)
check(svc.wanted(WS)[0] is False, "3 …the connect flow not finished: no (a login never passed here)")
for text in ("fubon_api_key=plain\nfubon_ca_password=vault:ca\nfubon_person_id=vault:id\n", "fubon_api_key=vault:x\n", ""):
    bind(text=text)
    check(svc.wanted(WS)[0] is False, "3 …without all three stand-ins: no", text)
with open(ENV, "wb") as f:
    f.write(b"\xff\xfe")
check(svc.wanted(WS)[0] is None, "3 …an unreadable .env is unknown: neither start nor stop")
bind()
open(STOP, "w").close()
check(svc.wanted(WS)[0] is False, "3 …a STOP record: no, until the user confirms a login")
os.remove(STOP)

now = time.time()
mode("eof")
w = fl._Worker()
w.tick(now)
check(w.proc is None, "3 the app handed nothing over: not started")
fl._set_secrets(dict(B, api_key="other"))
w.check_at = 0
w.tick(now)
check(w.proc is None, "3 …another binding's credentials: not started")
fl._set_secrets(B)
w.check_at = 0
w.tick(now)
p = w.proc
until(lambda: len(starts()) == 1)
s = (starts() or [{}])[0]
check(s.get("line") == {"fubon_api_key": "key-1", "fubon_ca_password": "A123456789", "fubon_person_id": "A123456789"}
      and s["stdin"] == "1" and s["eof"] == "1" and s["argv"] == [] and s["leak"] == [] and os.path.realpath(s["cwd"]) == os.path.realpath(WS),
      "3 started: the credentials are its first stdin line, not argv or the environment; cwd = the workspace (the worker holds "
      "the SDK's `log` there)", s)
with open(ENV, "wb") as f:
    f.write(b"\xff\xfe")
w.check_at = 0
w.tick(now + 5)
check(w.stop_by is None and w.proc is p and p.poll() is None, "3 an .env unreadable for a moment does not stop it")
bind(text="other_key=x\n")
w.check_at = 0
w.tick(now + 10)
check(exited(p) and p.returncode == 0 and lines()[-1] == "left", "3 unbound: its stdin closes and it leaves by itself")
LAST = [SNAP, os.path.join(STATE, "fubon_login_retry.json")]
wrote = all(os.path.exists(f) for f in LAST)
w.tick(now + 11)
check(w.proc is None and not os.path.exists(fl._paths()["pid"]), "3 …reaped, pid file gone")
check(wrote and not any(os.path.exists(f) for f in LAST), "3 …and what it wrote on its way out goes with it", wrote)
bind()
w = fl._Worker()
w.tick(now)
p = w.proc
until(lambda: len(starts()) == 2)
w.stop_now()
exited(p)
w.tick(now + 1)
check(w.proc is None and all(os.path.exists(f) for f in LAST), "3 one stopped while still bound keeps them (the next login's spacing)")
os.remove(OUT)
bind(text="other_key=x\n")
os.makedirs(os.path.dirname(svc.paths(WS)["pfx"]), mode=0o700, exist_ok=True)
open(svc.paths(WS)["pfx"], "w").close()
fl.reap_orphan(lambda pid: "")
check(not any(os.path.exists(f) for f in LAST) and os.path.exists(svc.paths(WS)["pfx"]),
      "3 the next start on a machine unbound meanwhile clears them; a certificate a bind is storing is left alone")
os.remove(svc.paths(WS)["pfx"])
bind()
mode("deaf")
w = fl._Worker()
w.tick(now)
p = w.proc
until(lambda: len(starts()) == 1)
w.stop_now()
w.tick(w.stop_by - 1)
time.sleep(0.3)
alive = p.poll() is None
w.tick(w.stop_by)
check(alive and exited(p), "3 one that ignores the close: left alone inside STOP_GRACE_S, killed past it")
for rc, gap in ((1, fl.RESPAWN_S), (7, fl.RESPAWN_S), (4, fl.UNVERIFIED_RESPAWN_S)):
    mode(f"exit:{rc}")
    w = fl._Worker()
    w.tick(now)
    exited(w.proc)
    w.tick(now + 1)
    w.tick(now + gap)
    early = w.proc is None
    w.tick(now + gap + fl.WANTED_EVERY_S)
    check(early and w.proc is not None, f"3 exit {rc}: started again after {gap} s, not before")
    exited(w.proc)
mode("deaf")
w = fl._Worker()
w.tick(now)
p = w.proc
t0 = time.time()
w.shutdown(wait=0.3)
time.sleep(0.3)
check(p.poll() is None and time.time() - t0 < 2 and os.path.exists(fl._paths()["pid"]),
      "3 the daemon leaving asks and does not kill; the pid file stays")
cmdline = lambda pid: f"python {os.path.join(WS, 'lib', 'fubon_worker.py')}" if pid == p.pid and p.poll() is None else ""  # noqa: E731
fl._Worker().reap_orphan(lambda pid: "python something_else.py", grace=0.2)
check(p.poll() is None, "3 the next start: a reused pid that is not this worker is not touched")
with open(fl._paths()["pid"], "w") as f:
    f.write(str(p.pid))
fl._Worker().reap_orphan(cmdline, grace=0.6)
check(exited(p), "3 …the worker itself, still there past the grace, is ended before a second one starts")

# ── 4. frozen ──
STEP = fl.WANTED_EVERY_S


def touch(path, i):
    with open(path, "a"):
        os.utime(path, (1_700_000_000 + i, 1_700_000_000 + i))


def supervised(ticks, moves, step=STEP):
    """A running (deaf) worker watched for `ticks` checks; moves(i) is what it does before check i."""
    w = fl._Worker()
    w.tick(now)
    for i in range(1, ticks + 1):
        moves(i)
        w.tick(now + i * step)
        if w.stop_by is not None:
            return w, i
    return w, None


def end(w):
    if w.proc:
        w.proc.kill()
        w.proc.wait(5)


N = fl.FROZEN_S // STEP
touch(BEAT, 0), touch(SNAP, 0)
w, at = supervised(3 * N, lambda i: touch(BEAT, i))
check(at is None, "4 the heartbeat moves: left alone", at)
end(w)
w, at = supervised(3 * N, lambda i: touch(SNAP, i) if i % (60 // STEP) == 0 else None)
check(at is None, "4 waiting to log in again (no heartbeat, the snapshot restamped every 60 s): left alone", at)
end(w)
w, at = supervised(3 * N, lambda i: None)
p = w.proc
check(at is not None and N <= at <= N + 2, "4 neither moves for FROZEN_S: told to leave", at)
w.tick(w.stop_by)
check(exited(p), "4 …and killed past the grace")
w.tick(now + 10_000)
check(w.proc is None and w.respawn_at == now + 10_000 + fl.RESPAWN_S, "4 …the next one after the usual spacing")
w = fl._Worker()
w.tick(now)
w.tick(now + STEP)
w.tick(now + STEP + 8 * 3600)      # the laptop slept
w.tick(now + 2 * STEP + 8 * 3600)
check(w.stop_by is None, "4 eight hours asleep: not counted against it")
end(w)

# ── 5. credentials ──
def _credentials(args):
    svc.bind_gate(args["env"])
    bind(text="".join(f"{k}={v}\n" for k, v in args["env"].items()), wanted=os.path.exists(WANTED))


cl._cmd_credentials = _credentials
bind()
svc.store(dict(B, ca_password="pw"), b"PFX", workspace=WS)
PFX = svc.paths(WS)["pfx"]
with open(ENV) as f:
    env_text = f.read()
check(all(f"{k}=vault:" in env_text for k in svc.SECRETS) and f"fubon_ca_path={PFX}" in env_text and "key-1" not in env_text
      and "A123456789" not in env_text and not os.path.exists(WANTED) and not os.path.exists(SNAP),
      "5 bound: .env holds stand-ins and the certificate's path; the old finish marker and snapshot go", env_text)
check(os.stat(PFX).st_mode & 0o077 == 0 and os.stat(os.path.dirname(PFX)).st_mode & 0o077 == 0
      and not any(b"key-1" in open(os.path.join(BASE, n), "rb").read() for n in tree() if not n.endswith(("standin.txt", "fubon_worker.py"))),
      "5 the certificate 0600 beside the workspace; the key itself in no file")
fl._set_secrets(dict(B, ca_password="pw"))
r = subprocess.run([sys.executable, "-c", "import json,os,sys; sys.path.insert(0, sys.argv[1]); from lib import fubon_vault as v; "
                    "print(json.dumps([v.resolve(json.loads(sys.argv[2])), os.read(0, 99).decode()]))", ROOT, json.dumps(svc.env_values(WS))],
                   input=(fl.secret_line() + "\nREST").encode(), capture_output=True, timeout=30, env=dict(os.environ, **fl._CHILD_FLAGS))
back = json.loads(r.stdout or "null") or [{}, ""]
check({k: back[0].get(k) for k in svc.SECRETS} == {"fubon_api_key": "key-1", "fubon_ca_password": "pw", "fubon_person_id": "A123456789"}
      and back[1] == "REST", "5 the worker's own lib/fubon_vault.resolve reads that line back, the rest of stdin untouched", r.stderr.decode()[-300:])
for env in ({"fubon_api_key": "k"}, svc.bound_env("key-1", "A123456789", WS), {"FUBON_PERSON_ID": "x"}):
    check(code_of(svc.bind_gate, env) is not None, "5 a credentials write outside store() is refused", sorted(env))
cl._cmd_credentials = lambda args: (_ for _ in ()).throw(ValueError("refused"))
code_of(lambda: svc.store(B, b"PFX", workspace=WS))
check(not os.path.exists(PFX) and svc._PENDING["env"] is None, "5 the bind refused: the certificate is not left behind")
cl._cmd_credentials = _credentials
svc.store(B, b"PFX", workspace=WS)
KEEP = ["fubon_account_salt.json", "fubon_futures_enabled.json"]
for n in ("fubon_account.json", "fubon_login_stopped.json", "fubon_login_retry.json", "fubon_login_ok.json", "fubon_probe.json", "fubon_recovered.json",
          "fubon_connect.json", *KEEP):
    open(os.path.join(STATE, n), "w").close()
open(WANTED, "w").close()
fl.drop_local(["binance_api_key"]), svc.drop(["binance_api_key"], workspace=WS)
check(os.path.exists(PFX) and fl.secret_line(), "5 another exchange's unbind touches nothing of 富邦's")
fl.drop_local(["fubon_api_key"]), svc.drop(["fubon_api_key"], workspace=WS)
left = sorted(n for n in os.listdir(STATE) if n.startswith("fubon_") and not n.startswith("fubon_worker."))
check(left == KEEP and not os.path.exists(PFX) and fl.secret_line() == "",
      "5 unbind: certificate, credentials, the account snapshot, STOP / retry / login records and the status go; the futures-enabled marker and the account's salt stay", left)

# ── 6. steps ──
from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.hazmat.primitives.serialization import pkcs12  # noqa: E402
import datetime  # noqa: E402

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def pfx(password, days=30):
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test")])
    t = datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(KEY.public_key()).serial_number(1)
         .not_valid_before(t - datetime.timedelta(days=60)).not_valid_after(t + datetime.timedelta(days=days)).sign(KEY, hashes.SHA256()))
    path = os.path.join(BASE, f"{password}{days}.pfx")
    with open(path, "wb") as f:
        f.write(pkcs12.serialize_key_and_certificates(b"t", KEY, c, None, serialization.BestAvailableEncryption(password.encode())))
    return path


def status(sec=None):
    st = fc.read_status() or {}
    return st if sec is None else st.get(sec) or {}


OWN, OTHER, OLD = pfx("A123456789"), pfx("cert-pw"), pfx("A123456789", -1)
bad = {"no src": code_of(lambda: op("bind", sealed=seal(B))), "relative": code_of(lambda: op("bind", sealed=seal(dict(B, src="a.pfx")))),
       "id": code_of(lambda: op("bind", sealed=seal(dict(B, person_id="123", src=OWN)))), "garbage": code_of(lambda: op("bind", sealed="AAAA")),
       "field": code_of(lambda: op("probe", expect="x", sealed="x")), "no expect": code_of(lambda: op("probe")), "op": code_of(lambda: op("host"))}
check(bad == {"no src": "NO_CERT", "relative": "BAD_ARGS", "id": "BAD_ARGS", "garbage": "SEAL_INVALID", "field": "BAD_ARGS", "no expect": "BAD_ARGS",
              "op": "BAD_ARGS"}, "6 shapes refused by name", bad)
check(code_of(lambda: op("bind", sealed=seal(dict(B, src=OTHER)))) == "PFX_PASSWORD" and status("cert").get("ca_password_asked") is True
      and not os.path.exists(PFX), "6 the national id does not open the certificate: PFX_PASSWORD, the page asks for its password", status())
check(code_of(lambda: op("bind", sealed=seal(dict(B, src=OLD)))) == "PFX_EXPIRED" and status("cert").get("not_after"),
      "6 an expired certificate: PFX_EXPIRED with its date")
for ext in (".p12", ".P12", ".PFX"):
    named = os.path.join(BASE, "mac" + ext)
    shutil.copy(OTHER, named)
    got = code_of(lambda: op("bind", sealed=seal(dict(B, src=named, ca_password="cert-pw"))))
    with open(OTHER, "rb") as want:
        check(got is None and status("cert").get("status") == "ok" and open(PFX, "rb").read() == want.read(),
              f"6 a certificate saved as {ext}: bound like any other", (got, status()))
check(code_of(lambda: op("bind", sealed=seal(dict(B, src=OTHER + ".txt", ca_password="cert-pw")))) == "BAD_ARGS",
      "6 another kind of file: refused by its name")
out = op("bind", sealed=seal(dict(B, src=OTHER, ca_password="cert-pw")))
check(status("cert").get("status") == "ok" and out["cert"]["not_after"] == status("cert").get("not_after") and not fc._busy.locked()
      and status("probe").get("status") == "idle", "6 bound: the certificate's end date in the status; no login yet", status())
B1 = dict(B, ca_password="cert-pw")
check([code_of(lambda e=e: op("probe", expect=seal(e))) for e in (dict(B1, api_key="old"), dict(B1, ca_password="old"), B)] == ["SECRETS_STALE"] * 3,
      "6 確認登入 with a set other than the one held here: refused, never a login with the wrong one")

BROKER_TEXT = "錯誤 A123456789 原文"
answers, probes = [], []


def answer(flag, timeout):
    """lib/fubon_worker.py --once, answering what the test says."""
    probes.append((flag, fl._W.running()))
    a = answers.pop(0)
    if callable(a):
        a = a()
    if isinstance(a, int):
        return a
    with open(fc._paths()["probe"], "w") as f:
        json.dump({"ok": a is None, "reason": a, "error": BROKER_TEXT if a else None, "read_at": time.time()}, f)
    return 0 if a is None else 2


real_run, fc._run_worker = fc._run_worker, answer
fc.FINISH_POLL_S, fc.FINISH_WAIT_S = 0.03, 0.4
seen = {}
for a in [r for r in fc.LOGIN_STATES] + [fc.UNVERIFIED_EXIT, fc.NOT_BOUND_EXIT, fc.STATE_EXIT]:
    answers.append(a)
    op("probe", expect=seal(B1)).run()
    seen[a] = status("probe").get("state")
check(seen == {**fc.LOGIN_STATES, fc.UNVERIFIED_EXIT: "not_open", fc.NOT_BOUND_EXIT: "no_credentials", fc.STATE_EXIT: "disk"}
      and not os.path.exists(WANTED) and status("worker").get("status") == "idle",
      "6 a login that does not pass: its class on that row, the worker not wanted", seen)
with open(STOP, "w") as f:
    json.dump({"at": 5, "error": BROKER_TEXT, "reason": "MULTI_ACCOUNT"}, f)


def reported():
    """portfolio_reporter's own lines for `fubon_connect`, run on this workspace."""
    m = re.search(r'    fbc = _read_json\(.*?report\["fubon_connect"\] = fbc\n', src("runtime", "portfolio_reporter.py"), re.S)
    ns = {"_read_json": pr._read_json, "os": os, "WORKSPACE_STATE": STATE, "report": {}}
    exec("if True:\n" + m.group(0), ns)
    return ns["report"].get("fubon_connect")


rep = reported()
check(rep and rep.get("login_stop") == {"reason": "MULTI_ACCOUNT", "at": 5} and BROKER_TEXT not in json.dumps(rep, ensure_ascii=False)
      and BROKER_TEXT not in json.dumps(status(), ensure_ascii=False), "6 the status and the report carry classes, never 富邦's own text", rep)
os.remove(STOP)
with open(os.path.join(STATE, "fubon_login_retry.json"), "w") as f:
    json.dump({"failures": 2, "retry_at": 9, "since": None, "error": BROKER_TEXT}, f)
check((reported() or {}).get("login_retry") == {"retry_at": 9, "since": None, "failures": 2},
      "6 …a login to be tried again: its time, without the text")
os.remove(os.path.join(STATE, "fubon_login_retry.json"))


def snap(ok=True, **kw):
    with open(SNAP, "w") as f:
        json.dump(dict(kw, ok=ok, read_at=time.time() + kw.pop("ahead", 0)), f)


def later(*writes):
    def go():
        for delay, kw in writes:
            time.sleep(delay)
            snap(**kw)
    threading.Thread(target=go, daemon=True).start()


fc.FINISH_WAIT_S = 3
answers.append(None)
later((0.1, dict(ok=False, waiting="login")), (0.15, dict(ok=False, error="read")), (0.15, dict(ok=True)))
r = op("probe", expect=seal(B1)).run()
check(r == {"probe": "ok", "worker": "ok"} and status("worker").get("status") == "ok" and os.path.exists(WANTED) and svc.wanted(WS)[0] is True
      and status().get("busy") is None and not fc._busy.locked(),
      "6 確認登入 passed: the worker is wanted and the step waits through 「登入中」 and a failed read, one press in all", (r, status()))
fl._set_secrets(B1)
mode("deaf")
w = fl._W
w.respawn_at = w.check_at = 0
w.tick(time.time())
check(w.running() and code_of(lambda: op("probe", expect=seal(B1))) == "WORKER_RUNNING" and code_of(lambda: op("start", expect=seal(B1))) == "WORKER_RUNNING",
      "6 the worker runs: no second login beside it")
fc.FINISH_WAIT_S = 0.2
fc._update("worker", status="failed", error="WORKER_FAILED")
snap(ok=False, error="read")
held, n = w.proc, len(probes)
r = op("start", expect=seal(B1)).run()
check(r == "WORKER_FAILED" and w.proc is held and len(probes) == n, "6 the start alone failed: pressed again it waits for a read, no login of its own", r)
snap(ok=True, ahead=1)
w.check_at = 0
w.tick(time.time())
check(status("worker").get("status") == "ok" and w.proc is held, "6 …and the worker reading the account later turns it ok by itself", status("worker"))
os.remove(SNAP)
later((0.05, dict(ok=False, login_stopped=True)))
fc.FINISH_WAIT_S = 5
fc._update("worker", status="failed", error="WORKER_FAILED")
t0 = time.time()
check(op("start", expect=seal(B1)).run() == "WORKER_FAILED" and time.time() - t0 < 2, "6 a login STOP ends the wait at once")

# a key change with the app's box closed
end(w)
w.tick(time.time())
real_grace, fl.STOP_GRACE_S, fl.RESUME_RETRY_S = fl.STOP_GRACE_S, 1, 0.2


def rekey(n):
    probes.clear()
    open(WANTED, "w").close()
    b = dict(B1, api_key=f"key-{n}")
    op("bind", sealed=seal(b))
    return b


def settled():
    def tick():
        w.tick(time.time())
        return not fc._busy.locked()
    return until(tick, 12)


w.respawn_at = w.check_at = 0
w.tick(time.time())
old = w.proc
answers[:] = ["TIMEOUT", lambda: snap(ok=True, ahead=60)]
b2 = rekey(2)
busy = {o: code_of(lambda o=o: op(o, **({"sealed": seal(b2)} if o == "bind" else {"expect": seal(b2)}))) for o in ("bind", "probe", "start")}
check(status().get("busy") == fl.RESUME_STEP and set(busy.values()) == {"BUSY"} and code_of(lambda: op("clear_log")) in ("BUSY", "WORKER_RUNNING"),
      "6 a key change: the new login runs by itself, the app's own steps wait", busy)
check(settled() and old.poll() is not None and [r for _f, r in probes] == [False, False] and status("worker").get("status") == "ok" and svc.wanted(WS)[0] is True,
      "6 …only after the old worker left; no answer is tried once more; passed → the worker is wanted again", (probes, status()))
answers[:] = ["MULTI_ACCOUNT"]
rekey(3)
check(settled() and len(probes) == 1 and status("probe").get("state") == "multi_account" and not os.path.exists(WANTED),
      "6 …refused: stays on that row, one login, no worker")


def unbound():
    fl.drop_local(None), svc.drop(workspace=WS)
    os.remove(ENV)


answers[:] = [unbound]
rekey(4)
check(settled() and not os.path.exists(WANTED), "6 …unbound while it logs in: no worker wanted afterwards")


def ours():
    return sorted(n for n in os.listdir(STATE) if n.startswith("fubon_") and not n.startswith("fubon_worker.") and n not in KEEP)


def unbound_mid_login():
    """The child finishes its login after the unbind and writes what a passed one writes."""
    unbound()
    for name in ("fubon_probe.json", "fubon_login_ok.json", "fubon_login_retry.json"):
        with open(os.path.join(STATE, name), "w") as f:
            json.dump({"ok": True, "error": None, "read_at": time.time()}, f)
    return 0


check(fc.read_status() is None, "6 …and its status is not written back", fc.read_status())
bind(B1, wanted=False)
shutil.copy(OTHER, PFX)
fl._set_secrets(B1)
answers[:] = [unbound_mid_login]
r = op("probe", expect=seal(B1)).run()
check(r == {"probe": "ok"} and ours() == [] and not os.path.exists(WANTED) and not fc._busy.locked(),
      "6 unbound during 確認登入: the login that passes afterwards leaves no file and no worker", (r, ours()))
r = code_of(fc.run_finish)
check(r == "NOT_BOUND" and ours() == [], "6 …unbound just before the worker is wanted: it is not, and nothing is written", (r, ours()))
fl.STOP_GRACE_S = real_grace
bind(B1, wanted=False)
shutil.copy(OTHER, PFX)
fl._set_secrets(B1)
answers[:] = [None]
fc.FINISH_WAIT_S = 5
unbinding = threading.Timer(0.3, unbound)
unbinding.start()
t0 = time.time()
r = op("probe", expect=seal(B1)).run()
took = time.time() - t0
unbinding.join()   # the step ends as soon as WANTED is gone; the unbind has more files to remove
check(r == "NOT_BOUND" and took < 3 and fc.read_status() is None and not os.path.exists(WANTED),
      "6 unbound while the last step waits: it ends there and writes nothing back", (r, status()))

# a daemon that died mid-step
fc._update("probe", status="running")
fc._update(busy="fubon_local:probe")
fl.reap_orphan(lambda pid: "")
check(status("probe").get("error") == "INTERRUPTED" and not status().get("busy") and not fc._busy.locked(), "6 a step cut off by a restart: INTERRUPTED, not running for ever")
bind(B1)
fc._update("worker", status="running")
fc._update(busy="fubon_local:probe")
snap(ok=True, ahead=60)
fl.reap_orphan(lambda pid: "")
check(until(lambda: status("worker").get("status") == "ok" and not fc._busy.locked()), "6 …cut off while waiting for the worker: the wait is taken up again", status())
os.remove(WANTED)
fc._run_worker = real_run

# the real child for 確認登入
bind(B1, wanted=False)
fl._set_secrets(B1)
mode("exit:0")
n = len(starts())
rc = fc._run_worker("--once", 20)
s = starts()[n:] and starts()[n]
check(rc == 0 and s and s["argv"] == ["--once"] and s["line"]["fubon_api_key"] == "key-1" and s["eof"] is None and s["leak"] == []
      and os.path.realpath(s["cwd"]) == os.path.realpath(WS), "6 確認登入's child: --once, the line on stdin, cwd = the workspace", s)
mode("deaf")
t0 = time.time()
check(fc._run_worker("--once", 0.5) is None and time.time() - t0 < 6, "6 …one that never answers is ended")
fl._SEAL["secrets"] = None
check(code_of(fc._run_worker, "--once", 1) == "NO_SECRETS" and fl.local_info()["needs_secrets"] is True,
      "6 …nothing handed over: no child; the app is asked for the credentials")
check(code_of(lambda: op("secrets", sealed=seal(dict(B1, api_key="other")))) == "REBOUND" and op("secrets", sealed=seal(B1)) == {"secrets": "ok"}
      and fl.local_info()["needs_secrets"] is False, "6 the app's hand-over after a restart: only the set .env is bound to")

# ── 7. the SDK's log folder ──
SDK = ("client.log.20261223", "notify.log.20261223", "program.log.20261223")


def folder(*names):
    shutil.rmtree(LOG, ignore_errors=True)
    os.makedirs(LOG)
    for n in names:
        open(os.path.join(LOG, n), "w").close()


folder(*SDK)
fc._busy.acquire()
check(code_of(op, "clear_log") == "BUSY" and len(os.listdir(LOG)) == 3, "7 never while a login step runs")
fc._busy.release()
fl._W.proc = types.SimpleNamespace(poll=lambda: None)
check(code_of(op, "clear_log") == "WORKER_RUNNING" and len(os.listdir(LOG)) == 3, "7 …nor beside the worker")
fl._W.proc = None
check(op("clear_log") == {"log": "removed"} and not os.path.lexists(LOG), "7 the SDK's own files: deleted, and the folder")
check(op("clear_log") == {"log": "none"}, "7 nothing there: nothing done")
with open(LOG, "w") as f:
    f.write("x")
check(op("clear_log") == {"log": "none"} and os.path.isfile(LOG), "7 the plain file the worker keeps there stays")
os.remove(LOG)
folder(*SDK, "strategy.log")
kept = [code_of(op, "clear_log") == "LOG_NOT_SDK" and len(os.listdir(LOG)) == 4]
folder(*SDK)
os.makedirs(os.path.join(LOG, "client.log"))
kept.append(code_of(op, "clear_log") == "LOG_NOT_SDK" and len(os.listdir(LOG)) == 4)
folder(*SDK)
os.symlink(OWN, os.path.join(LOG, "client.log"))
kept.append(code_of(op, "clear_log") == "LOG_NOT_SDK" and os.path.exists(OWN) and len(os.listdir(LOG)) == 4)
os.rename(LOG, os.path.join(BASE, "elsewhere"))
os.symlink(os.path.join(BASE, "elsewhere"), LOG)
kept.append(code_of(op, "clear_log") == "LOG_NOT_SDK" and len(os.listdir(os.path.join(BASE, "elsewhere"))) == 4)
check(kept == [True] * 4, "7 a file of the user's, a folder, a link inside, the folder itself a link: refused, nothing deleted", kept)

# ── 8. setup ──
ran = []
real_quiet = fc.cc._run_quiet
rcs = {"pip": 0, "check": 0}
fc.cc._run_quiet = lambda argv, t, what, env=None: ran.append(argv) or types.SimpleNamespace(returncode=rcs["pip" if "pip" in argv else "check"])
check(op("setup").run() == {"setup": "ok"} and ran[0][-2:] == ["fubon-neo==2.5.0", "fugle-marketdata==2.8.0"] and "import fubon" not in ran[1][-1]
      and status("setup").get("status") == "ok", "8 both packages at their pins; the check does not import the SDK", ran)
for k in rcs:
    rcs.update(pip=0, check=0)
    rcs[k] = 1
    check(op("setup").run() == "SETUP_FAILED" and status("setup").get("status") == "failed", f"8 {k} fails: SETUP_FAILED")
r = subprocess.run([sys.executable, "-c", ran[1][-1].replace("'2.5.0'", "'0.0.0'")], capture_output=True)
check(r.returncode != 0, "8 …and that check does fail for a version that is not the pinned one")
fc.cc._run_quiet = real_quiet

svc.venue_traits.verified_modes = real_modes
shutil.rmtree(BASE, ignore_errors=True)
print(f"\nFAILED: {fails}" if fails else "\ncheck_fubon_local: all passed")
sys.exit(1 if fails else 0)
