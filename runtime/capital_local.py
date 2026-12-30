"""群益 (Capital) on the desktop app: the machine side of `capital_local`.

The desktop counterpart of runtime/capital_connect.py's cloud steps, in the
shape of president_connect's desktop segment: one command only the app's main
process sends (local_daemon.LOCAL_ONLY, shell/daemon.js MAIN_ONLY_COMMANDS),
every long step a Deferred whose outcome lands in
state/capital_local_connect.json — the report's `capital_local_connect`, the
one status the app's connect modal reads.

Everything runs as the signed-in Windows user. That is the point: SKCOM reads
the certificate from the CALLER's CurrentUser\\My (602 otherwise), and the
certificate step (shell/capital_local.js) put it there as this same user. So
no schtasks vehicle, no Administrator password, no NSSM service — the worker is
this daemon's child (an NSSM service would run with a store that has no
certificate in it).

  setup    the 群益 component, per-user: VC++ 2010 (Microsoft's redist, one UAC
           prompt, only when mfc100/msvcr100 are missing), comtypes into this
           venv (pinned), SKCOM's 11 pinned files (CAP_X64_SHA256) from 群益's zip under %LOCALAPPDATA%\\Blave\\capital (ACL:
           this user only; every file compared with its pin each setup) — the path lib/capital_vault
           .skcom_dll hands the worker and the order lib on the desktop — registered with
           `regsvr32 /s /n /i:user` (HKCU, no UAC), then CreateObject checked.
           Same steps the M0 kit ran on desktop-win-test-4 (2026-10-19).
  bind     {sealed: {id, pw}}: .env gets the sentinels (capital_api_key empty,
           capital_password vault:<fingerprint>) through the ordinary credentials
           write, gated (local_bind_gate) to exactly what this step checked; the
           real values stay in this process's memory and reach a child only as
           one stdin line (lib/capital_vault STDIN_FLAG). {resume: true} inside the
           seal: on a machine that had finished connecting, the same id's login and
           the worker's start follow here by themselves (_resume_job); the result
           says `resume: true`.
  secrets  {sealed}: a restarted daemon is empty-handed — the app hands the same
           bundle back; refused unless .env is bound to exactly it.
  probe    `lib/capital_worker.py --once` as this user; {after_unlock: true} = the
           one retry after a 307 (capital_connect.grant_unlock_retry). The
           wrong-password guard is capital_connect's, unchanged: it keys on the
           .env sentinel's fingerprint, which holds here too.
  start    `lib/capital_worker.py` as a supervised child; ok once it wrote a good
           snapshot. Never restarted after a 300/307 (it exits LOGIN_STOPPED_EXIT).
  stop     the worker, now.

Never put a secret, the national ID, a certificate subject or a broker message
into a return value, an exception, the status or a log.
"""
import base64
import ntpath
import hashlib
import hmac
import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

import atomic_file
import capital_connect as cc

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
IS_WINDOWS = os.name == "nt"

LOCAL_OPS = ("setup", "bind", "secrets", "probe", "start", "stop")
_SEAL_INFO = b"capital-local-seal-v1"
_SEAL_AAD = b"capital-local-v1"
SEALED_MAX_CHARS = 8192
# = shell/cloud_capital.js ID_RE / PW_RE (the web's too): 身分證, 新式 / 舊式居留證號; the password is not trimmed
_ID_RE = re.compile(r"^[A-Z][1289A-D]\d{8}$")
_PW_RE = re.compile(r"^[^\r\n]{1,64}$")
_ID_KEY, _PW_KEY = "capital_api_key", "capital_password"
_CHILD_FLAGS = {"BLAVE_CAPITAL_STDIN": "1"}   # = lib/capital_vault.STDIN_FLAG
LOGIN_STOPPED_EXIT = 3                         # = lib/capital_worker.LOGIN_STOPPED_EXIT
LOCAL_RESPAWN_S = 10
LOCAL_DRAIN_S = 5
PROBE_TIMEOUT_S = 120
SETUP_TIMEOUT_S = 1200
START_TIMEOUT_S = 150

# M0 kit m0_setup.ps1 (2026-10-19, run on desktop-win-test-4): the component and Microsoft's runtime
# per-user (%LOCALAPPDATA%\Blave\capital, ACL narrowed to this user + SYSTEM + Administrators): C:\ root
# is writable by every local account, and SKCOM runs inside the processes that hold the credentials.
# = lib/capital_vault.local_dir (the worker, the probe and the order lib load from there)
def local_dir():
    if not os.environ.get("LOCALAPPDATA"):
        return None
    return os.path.join(os.environ["LOCALAPPDATA"], "Blave", "capital")


COMTYPES_PIN = "comtypes==1.4.17"
# PyPI 的 comtypes-1.4.17-py3-none-any.whl(10-20 下載核過);pip 只裝得到這一份,索引被換掉就裝不起來
COMTYPES_SHA256 = "4e0a221dde2c589b82977bed802efd71cd5eb67a380347b732e02735e597f586"


# 系統程式一律走 System32 絕對路徑:CreateProcess 沒給路徑時會先找直譯器目錄與目前目錄(daemon 的 cwd 是
# agent 寫得到的 workspace),同名 exe 會以用戶本人身分被執行(含 UAC 那一步)。= shell/winsandbox.js 的做法;
# SystemRoot 不像 `X:\<一層>` 就用 C:\Windows
_ROOT_RE = re.compile(r"[A-Za-z]:\\[^\\/:*?\"<>|\r\n]+")


def _sys32(*parts):
    root = os.environ.get("SystemRoot") or ""
    if not _ROOT_RE.fullmatch(root) or (IS_WINDOWS and not os.path.isdir(ntpath.join(root, "System32"))):
        root = "C:\\Windows"
    return ntpath.join(root, "System32", *parts)


def _powershell():
    return _sys32("WindowsPowerShell", "v1.0", "powershell.exe")   # the M0 kit's, run against this SKCOM on desktop-win-test-4 (2026-10-19)
CAP_ZIP_URL = "https://www.capital.com.tw/Service2/download/api_zip/CapitalAPI_2.13.59.zip"
# Pinned per installed file, not per zip: 群益 re-packs the same-named zip (2026-10-27: new docx, SKCOM_x64.exe and
# vcredist_x64.exe added under x64/) with these 11 byte-identical. Only these are installed; any other x64 file is ignored.
CAP_X64_SHA256 = {
    "CTSecuritiesATL.dll": "ecf1732cfc983e2925fc5ea64bebbf26b95cd5f47071b2f31741080676831822",
    "install.bat": "fa02b0814a73d2322db779201c8e2182911b4ea755d8b1e6406a554400162d76",
    "Interop.SKCOMLib.dll": "0c8be73a79ef1ca800909d6d99ef15a3bd9df12263214f7589658dc2129cc12a",
    "libsolclient_64.dll": "0ec6989d67f007acff9ae57cf427797a6ed1ee70f0fb4414a4bbb404403c59e0",
    "SecuCompx64.dll": "69805169bf247fbebfc7e4cbdc581e29f967cc1ca61cbd6b995a4c614e8e96b1",
    "SKCOM.dll": "4a4a244e2cbe831bbea7bd83db40180544eebb9f6080ecfc43e3a3043f814818",
    "SKCOMTester.exe": "d97d4fdaf228c298ae708d575529e0b8ae49e039a6f253d95ffafdbafaae5dd6",
    "SKProxyLIB.dll": "18f80890a64baa46dcaa655b06d25ce34de8b7a80033367708fcae0d48bdf9eb",
    "SKTradeLib.dll": "b62e3018edc0b170b4ce7ca32c28a7abeeaadb767abd47d177cd787848136c09",
    "SKWebCALib.dll": "8f28e9bcd633fe9d52e0c5006f8a9d8d73f66653c7994bd9d8ba97b81eab2d28",
    "Uninstall.bat": "b008c832af5792f48c819b9b5b8f396060f95ca97c54447fa43568b15cb4e6d6",
}
CAP_ZIP_MAX = 200 * 1024 * 1024
CAP_FILE_MAX = 32 * 1024 * 1024   # per pinned file; the largest (SKCOM.dll) is ~10 MB
VC_URL = "https://download.microsoft.com/download/1/6/5/165255E7-1014-4D0A-B094-B6A430A6BFFC/vcredist_x64.exe"
VC_MAX = 64 * 1024 * 1024

_SECTIONS = ("setup", "probe", "worker")
_busy = threading.Lock()
_status_lock = threading.Lock()
_LOCAL = {"key": None, "secrets": None, "pending": None, "worker": None, "on_secrets": None,
          "on_ready": None, "resume": False}   # resume: the step that just ran hands its lock to _resume_job
RESUME_STEP = "capital_local:resume"  # = shell/renderer/capital_local.js CAPL_BUSY_STEP
CUT = "interrupted"         # probe.state of a login cut off by a restart: no answer, the user's press goes on (= shell CAPL_PROBE_VIEW)
SWEEP_RETRY_S, SWEEP_FOR_S = 2, 300   # = president_connect: a clean-up at start that could not be written is tried again
RESUME_WAIT_S = 300         # after a daemon start, a key change left half way waits this long for the hand-over
RESUME_REBOUND_S = 30       # … and this long after one that did not fit: the app tries the pair before it next
_RESUME = {"by": None}      # epoch s: past it, that key change is ended (sweep_at_start, local_tick)


def _paths():
    return {
        "status": os.path.join(WORKSPACE, "state", "capital_local_connect.json"),
        "probe": os.path.join(WORKSPACE, "state", "capital_probe.json"),
        "snapshot": os.path.join(WORKSPACE, "state", "capital_account.json"),
        "worker": os.path.join(WORKSPACE, "lib", "capital_worker.py"),
        "pid": os.path.join(WORKSPACE, "state", "capital_worker.pid"),
        "log": os.path.join(WORKSPACE, "state", "capital_worker.log"),
        "relogin": os.path.join(WORKSPACE, "state", "capital_relogin.json"),   # = lib/order_capital._RELOGIN_PATH
        "bars": os.path.join(WORKSPACE, "state", "capital_bars_TXF_1m.json"),  # = lib/capital_quote.snapshot_path
        "env": os.path.join(WORKSPACE, ".env"),
    }


def _refuse(code, text=""):
    raise ValueError(f"{code}: {text}" if text else code)


def _cl():
    import command_listener
    return command_listener


# ── status (state/capital_local_connect.json) ───────────────────────────────

def _blank():
    return {"v": 1, "updated_at": None, "busy": None, **{s: {"status": "idle", "at": None} for s in _SECTIONS}}


def read_status():
    """The report's `capital_local_connect`; None = never started on this computer."""
    try:
        st = atomic_file.load_json(_paths()["status"], encoding="utf-8")
    except (OSError, ValueError):
        return None
    return st if isinstance(st, dict) else None


def _update(section=None, create=True, reset=False, when=None, **fields):
    """`when`: asked with the section as it is now, under the same lock; False = nothing is written."""
    with _status_lock:
        st = read_status()
        if st is None:
            if not create:
                return None
            st = _blank()
        if when is not None and not when(st[section] if isinstance(st.get(section), dict) else {}):
            return None
        now = int(time.time())
        if section:
            cur = {} if reset or not isinstance(st.get(section), dict) else st[section]
            cur.update(fields, at=now)
            st[section] = cur
        else:
            st.update(fields)
        st["updated_at"] = now
        path = _paths()["status"]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with atomic_file.replacing(path, encoding="utf-8") as f:
            json.dump(st, f)
        return st


# ── sealed bundle ────────────────────────────────────────────────────────────

def set_seal_key(daemon_secret):
    """local_daemon at start: the key the app seals capital_local payloads with
    (its own info string: a 統一 payload never opens here, nor the reverse)."""
    _LOCAL["key"] = (hmac.new(daemon_secret.encode(), _SEAL_INFO, hashlib.sha256).digest()
                     if daemon_secret else None)


def open_sealed(blob):
    if not _LOCAL["key"]:
        _refuse("NO_SEAL", "this daemon was started without a secret")
    if not isinstance(blob, str) or not 0 < len(blob) <= SEALED_MAX_CHARS:
        _refuse("SEAL_INVALID")
    try:
        raw = base64.b64decode(blob, validate=True)
        d = json.loads(cc._crypto()["AESGCM"](_LOCAL["key"]).decrypt(raw[:12], raw[12:], _SEAL_AAD))
    except ValueError as e:
        if str(e).startswith("CRYPTO_MISSING"):
            raise
        _refuse("SEAL_INVALID")
    except Exception:
        _refuse("SEAL_INVALID")
    if not isinstance(d, dict):
        _refuse("SEAL_INVALID")
    return d


def _bundle(d):
    login_id, pw = d.get("id"), d.get("pw")
    if not (isinstance(login_id, str) and _ID_RE.fullmatch(login_id)):
        _refuse("BAD_ID", "national ID format")
    if not (isinstance(pw, str) and _PW_RE.fullmatch(pw)):
        _refuse("BAD_PW", "trading password")
    return {"id": login_id, "pw": pw}


def _bound_env(b):
    return {_ID_KEY: "", _PW_KEY: "vault:" + cc.vault_fingerprint(b["id"], b["pw"])}


def local_bind_gate(env):
    """command_listener._cmd_credentials, desktop, venue CAPITAL: written only by
    the bind step, for exactly the bundle it holds. A chat bind never gets here
    with a pending bundle, so it is refused."""
    b = _LOCAL["pending"]
    want = _bound_env(b) if b else None
    got = {k.casefold(): v for k, v in env.items()}
    if not want or set(got) != set(want) or any(got.get(k) != v for k, v in want.items()):
        _refuse("NOT_CHECKED", "群益 is bound from the app's connect flow on this computer")


def _env_values():
    out = {}
    try:
        with open(_paths()["env"], encoding="utf-8") as f:
            for line in f.read().splitlines():
                k, _, v = line.partition("=")
                out[k.strip().casefold()] = v.strip().strip("'\"")
    except OSError:
        pass
    return out


def _same_login(b):
    """While 群益 is connected here only its own ID number is taken (= capital_connect.refuse_other_login on a
    cloud machine). ID_UNREADABLE = nothing here tells whose login it is — the app hands over the one it keeps
    and asks again, and what it cannot read starts with an unbind. .env unreadable raises: not "not connected"."""
    vals = cc._env_vals()
    if not cc.login_in(vals) or vals.get(_PW_KEY) == _bound_env(b)[_PW_KEY]:
        return
    held = _LOCAL["secrets"]
    known = vals.get(_ID_KEY) or vals.get("capital_id") or (held["id"] if held and _env_bound_to(held) else "")
    if not known:
        _refuse("ID_UNREADABLE", "the stored 群益 login cannot be read — unbind it before connecting again")
    if known.upper() != b["id"]:
        _refuse("ID_CHANGED", "unbind 群益 before connecting another login")


def _env_bound_to(b):
    env = _env_values()
    return env.get(_PW_KEY) == _bound_env(b)[_PW_KEY]


def secrets():
    """The bundle handed to children, as the keys lib/capital_vault reads; {} = none."""
    s = _LOCAL["secrets"]
    return {_ID_KEY: s["id"], _PW_KEY: s["pw"]} if s else {}


def secret_line():
    s = secrets()
    return json.dumps(s) if s else ""


def child_flags():
    return dict(_CHILD_FLAGS) if _LOCAL["secrets"] else {}


def login_pending():
    """The credentials handed over are not confirmed yet: a step is running, or a key change's login is still to
    come. local_daemon holds the reconciler's rounds and its respawn meanwhile: one wrong password, one login."""
    if _LOCAL["secrets"] is None:
        return False
    step = ((read_status() or {}).get("worker") or {}).get("resume")
    return step != "start" if step else _busy.locked()   # start: the login passed, only the worker is still coming up


def _set_secrets(b):
    _LOCAL["secrets"] = {"id": b["id"], "pw": b["pw"]}
    cb = _LOCAL["on_secrets"]
    if cb:
        try:  # the reconciler got its line at spawn: a new bundle needs a new reconciler
            cb()
        except Exception as e:
            print(f"[capital_local] reconciler respawn failed ({type(e).__name__})", file=sys.stderr)


# ── children ─────────────────────────────────────────────────────────────────

def _kill_tree(pid):
    """sys.executable in a venv is the launcher; the interpreter holding the
    credentials line is its child — kill the tree (president_connect learned this)."""
    try:
        if os.name == "nt":
            rc = subprocess.run([_sys32("taskkill.exe"), "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=30,
                                **_cl()._child_kw()).returncode
            return rc == 0
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            os.kill(pid, signal.SIGKILL)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _child_env():
    return _cl()._local_child_env(**_CHILD_FLAGS)


def _local_run(argv, timeout, what):
    """One worker run that reads the credentials line off stdin (same shape as
    president_connect._local_run: Popen + communicate, kill the tree on any exit)."""
    cl = _cl()
    try:
        p = subprocess.Popen([sys.executable] + argv, cwd=WORKSPACE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             start_new_session=os.name != "nt", env=_child_env(),
                             **cl._child_kw(stdin=subprocess.PIPE))
    except OSError as e:
        raise RuntimeError(f"{what} could not start ({type(e).__name__})")
    try:
        out, err = p.communicate((secret_line() + "\n").encode("utf-8"), timeout=timeout)
    except BaseException as e:
        _kill_tree(p.pid)
        try:
            p.kill()
        except OSError:
            pass
        try:
            p.communicate(timeout=LOCAL_DRAIN_S)
        except (subprocess.SubprocessError, OSError, ValueError):
            pass
        if isinstance(e, subprocess.TimeoutExpired):
            raise RuntimeError(f"{what} timed out")
        raise
    return subprocess.CompletedProcess(p.args, p.returncode, out, err)


class _LocalWorker:
    """lib/capital_worker.py as this daemon's child. Restarted LOCAL_RESPAWN_S after
    it exits, except after a login 群益 refused (exit LOGIN_STOPPED_EXIT); stopped
    with the daemon. Read-only: it never sends an order."""

    def __init__(self):
        self.proc = None
        self.wanted = False
        self.respawn_at = None
        self.started_at = None  # where the app's 「連接中…」 grace starts (epoch s): the spawn; kept across a run of silent crashes
        self.kick_from = None   # this spawn, until its first good snapshot kicked the account read
        self.lock = threading.Lock()

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        with self.lock:
            self.wanted, self.respawn_at = True, None
            if not self.running():
                self.kick_from = None  # asked for (not tick's respawn): a fresh grace
                self._spawn()

    def _spawn(self):
        _skcom_gate()
        line = secret_line()
        if not line:
            _refuse("NO_SECRETS", "the app has not handed over the 群益 credentials")
        cl, p = _cl(), _paths()
        os.makedirs(os.path.dirname(p["log"]), exist_ok=True)
        try:
            if os.path.getsize(p["log"]) > 5 * 1024 * 1024:
                os.replace(p["log"], p["log"] + ".1")
        except OSError:
            pass
        with atomic_file.open_append(p["log"]) as logf:
            self.proc = subprocess.Popen([sys.executable, p["worker"]], cwd=WORKSPACE, env=_child_env(),
                                         stdout=logf, stderr=logf, **cl._child_kw(stdin=subprocess.PIPE))
        now = time.time()
        if self.kick_from is None:  # a respawn with no good snapshot since keeps the grace's start
            self.started_at = now
        self.kick_from = now
        try:  # the pipe stays open: closing it is how stop() asks first
            self.proc.stdin.write((line + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except OSError:
            pass
        try:
            with atomic_file.replacing(p["pid"]) as f:
                f.write(str(self.proc.pid))
        except OSError:
            pass

    def stop(self, why=""):
        with self.lock:
            self.wanted, self.respawn_at, self.kick_from = False, None, None
            p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            try:
                p.stdin.close()
            except (OSError, AttributeError):
                pass
            if os.name == "nt":
                _kill_tree(p.pid)  # terminate() reaches the venv launcher only; the worker stays logged in
            else:
                p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
        try:
            os.remove(_paths()["pid"])
        except OSError:
            pass

    def tick(self):
        with self.lock:
            if not self.wanted or self.proc is None or self.proc.poll() is None \
                    or self.proc.poll() == LOGIN_STOPPED_EXIT:
                return
            if self.respawn_at is None:
                self.respawn_at = time.time() + LOCAL_RESPAWN_S
                return
            if time.time() < self.respawn_at:
                return
            self.respawn_at = None
            try:
                self._spawn()
            except Exception as e:
                print(f"[capital_local] worker restart failed ({type(e).__name__})", file=sys.stderr)
                if cc._code(e, "") == "SETUP_NEEDED":   # retrying cannot load SKCOM: stop and show it, like _start
                    self.wanted = False
                    _update("worker", status="failed", error="SETUP_NEEDED", wanted=False)
                else:
                    self.respawn_at = time.time() + LOCAL_RESPAWN_S

    def reap_orphan(self, pid_cmdline):
        """A worker left by a daemon that died holds credentials nobody manages any more."""
        p = _paths()
        try:
            with open(p["pid"]) as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            return
        try:
            cmd = pid_cmdline(pid) if pid > 0 else ""
        except Exception:
            cmd = ""
        if "capital_worker.py" in cmd and os.path.abspath(p["worker"]) in cmd:
            if os.name == "nt":
                _kill_tree(pid)
            else:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
        try:
            os.remove(p["pid"])
        except OSError:
            pass


_LOCAL["worker"] = _LocalWorker()


def local_tick():
    """local_daemon's supervise loop, once a second: a worker stopped by a refused
    login is not restarted; the modal shows why and the user's press re-probes."""
    w = _LOCAL["worker"]
    p = w.proc
    if p is not None and p.poll() == LOGIN_STOPPED_EXIT and w.wanted:
        w.wanted = False
        _update("worker", status="failed", error=f"LOGIN_FAILED:{cc.block_state() or 'unknown'}", wanted=False)
    w.tick()
    _kick_on_first_snapshot(w)
    _retry_purge(time.time())
    _drop_late_resume(time.time())


def _kick_on_first_snapshot(w):
    """A worker started outside _start (the app re-sending the credentials after a restart, a
    respawn): its first good snapshot kicks the account read once, like _start does, instead of
    waiting up to local_daemon.ACCOUNT_EVERY_S. read_at is whole seconds: compared with the spawn's."""
    since = getattr(w, "kick_from", None)
    if not isinstance(since, (int, float)):
        return
    try:
        s = atomic_file.load_json(_paths()["snapshot"], encoding="utf-8")
    except (OSError, ValueError):
        return
    if not isinstance(s, dict) or s.get("ok") is not True:
        return
    read_at = s.get("read_at")
    if isinstance(read_at, (int, float)) and read_at >= int(since):
        w.kick_from = None
        _ready()


def local_info():
    """The status doc's `capital_local` (the app reads whether it must re-send).
    `worker_started_at`: the running worker's start (epoch s; a respawn after a silent crash keeps the
    first one's), None when none runs."""
    w = _LOCAL["worker"]
    running = w.running()
    return {"secrets": _LOCAL["secrets"] is not None, "worker_running": running,
            "worker_started_at": getattr(w, "started_at", None) if running else None}


def local_shutdown():
    _LOCAL["worker"].stop("daemon stopping")
    _LOCAL["secrets"] = None


def drop_local(names):
    """credentials_remove hook: unbinding 群益 stops the worker and forgets the bundle."""
    if not any(str(n).casefold() in (_ID_KEY, "capital_id", _PW_KEY) for n in names):
        return
    _LOCAL["worker"].stop("unbound")
    _LOCAL["secrets"] = None
    cb = _LOCAL["on_secrets"]
    if cb:
        try:  # the reconciler still holds the old line in memory: a new one gets none
            cb()
        except Exception as e:
            print(f"[capital_local] reconciler respawn failed ({type(e).__name__})", file=sys.stderr)
    # what this binding left on disk: SKCOM's own log (it carries the national ID), the probe / account
    # snapshots and the worker log (account numbers). The wrong-password block stays: it is keyed on the
    # credentials, and re-binding the same wrong password must not buy another try toward 307
    p = _paths()
    for f in (p["probe"], p["snapshot"], p["log"], p["log"] + ".1", p["relogin"], p["bars"]):
        try:
            os.remove(f)
        except OSError:
            pass
    if not purge_logs():
        _mark_purge()
    _update("worker", create=False, reset=True, status="idle")
    _update("probe", create=False, reset=True, status="idle")


# SKCOM's own log carries the national ID. A reconciler that still has a session open (it is respawned on
# its own thread, after its round) can hold those files locked on Windows, so a purge that leaves anything
# behind is marked and retried from local_tick until it goes — and once at every daemon start while
# 群益 is not bound. Only our own per-user folder: <base>\log and CapitalLog* next to the DLL (SKCOM's
# default before SetLogPath). Never C:\skcom.
PURGE_RETRY_S = 30
_PURGE = {"next": 0.0}


def _purge_flag():
    return os.path.join(WORKSPACE, "state", "capital_log_purge")


def _mark_purge():
    try:
        with atomic_file.replacing(_purge_flag()) as f:
            f.write(str(int(time.time())))
    except OSError:
        pass


def _log_targets():
    base = local_dir()
    if not base:
        return []
    out = [os.path.join(base, "log")]
    sk = os.path.join(base, "skcom", "x64")
    try:
        out += [os.path.join(sk, n) for n in os.listdir(sk) if n.lower().startswith("capitallog")]
    except OSError:
        pass
    return out


def purge_logs():
    """→ True when nothing of SKCOM's log is left in our folder."""
    left = False
    for t in _log_targets():
        if os.path.isdir(t) and not os.path.islink(t):
            shutil.rmtree(t, ignore_errors=True)
        else:
            try:
                os.remove(t)
            except FileNotFoundError:
                pass
            except OSError:
                pass
        left = left or os.path.lexists(t)
    return not left


def _bound():
    return _LOCAL["secrets"] is not None or (_env_values().get(_PW_KEY) or "").startswith("vault:")


def startup_sweep():
    """local_daemon at start: 群益 not bound here → SKCOM's log must not be on disk (an unbind whose purge was
    blocked, an app that quit mid-retry)."""
    if not _bound() and not purge_logs():
        _mark_purge()


def _retry_purge(now):
    if now < _PURGE["next"] or not os.path.exists(_purge_flag()):
        return
    _PURGE["next"] = now + PURGE_RETRY_S
    if _bound():   # bound again since: its log is in use, not leftover
        try:
            os.remove(_purge_flag())
        except OSError:
            pass
        return
    if purge_logs():
        try:
            os.remove(_purge_flag())
        except OSError:
            pass


# ── setup ────────────────────────────────────────────────────────────────────

def _download(url, dest, max_bytes):
    req = urllib.request.Request(url, headers={"User-Agent": "Blave"})
    n = 0
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        if not r.geturl().startswith("https://"):
            raise RuntimeError("redirected off https")
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            n += len(chunk)
            if n > max_bytes:
                raise RuntimeError("too large")
            f.write(chunk)


def _vc_present():
    sys32 = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32")
    return all(os.path.isfile(os.path.join(sys32, n)) for n in ("mfc100.dll", "msvcr100.dll"))


VC_MSI_WAIT_S = 90    # wait this long for Windows Installer to go idle before the first run …
VC_MSI_POLL_S = 5
VC_BUSY_RETRIES = 3   # … then 1618 (another install running, e.g. Windows Update right after boot) retries
VC_BUSY_WAIT_S = 30

def _ps_sig_ok(var, bad):
    return (f"$s = Get-AuthenticodeSignature -LiteralPath {var}; "
            f"if ($s.Status -ne 'Valid' -or $s.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Microsoft Corporation') {{ {bad} }}; ")


# Runs elevated. The wait and the retries live here so the user sees one UAC prompt, not one per try.
# _MSIExecute is held while any install runs: getting it (and letting go at once) = Installer is idle.
# $f sits in the user's %TEMP%, which any process of theirs can rewrite between the signature check and the run.
# So the file is first copied into a fresh ProgramData folder that only SYSTEM/Administrators can write (the ACL is
# set by CreateDirectory itself, so there is no moment with the inherited one; the name is random so nobody can
# pre-create it), and the check, the run and every retry use that copy. The folder goes in `finally`, which is
# why a bad signature sets $r instead of exiting.
_PS_VC_ELEVATED = (
    "function Test-MsiIdle { try { $m = New-Object System.Threading.Mutex($false, 'Global\\_MSIExecute') } catch { return $false }; "
    "try { if ($m.WaitOne(0)) { $m.ReleaseMutex(); return $true }; return $false } "
    "catch [System.Threading.AbandonedMutexException] { $m.ReleaseMutex(); return $true } catch { return $false } finally { $m.Dispose() } }; "
    "$r = 1; $d = Join-Path $env:ProgramData ('blave-vc-' + [guid]::NewGuid().ToString('N')); try { "
    "$a = New-Object Security.AccessControl.DirectorySecurity; $a.SetAccessRuleProtection($true, $false); "
    "foreach ($n in 'S-1-5-18', 'S-1-5-32-544') { $a.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule("
    "(New-Object Security.Principal.SecurityIdentifier($n)), 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow'))) }; "
    "$a.SetOwner((New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544'))); "
    "[void][IO.Directory]::CreateDirectory($d, $a); "
    "$c = Join-Path $d 'vcredist_x64_2010.exe'; Copy-Item -LiteralPath $f -Destination $c -ErrorAction Stop; "
    f"$w = 0; while (-not (Test-MsiIdle) -and $w -lt {VC_MSI_WAIT_S}) {{ Start-Sleep -Seconds {VC_MSI_POLL_S}; $w += {VC_MSI_POLL_S} }}; "
    f"for ($i = 0; $i -le {VC_BUSY_RETRIES}; $i++) {{ "
    f"if ($i) {{ Start-Sleep -Seconds {VC_BUSY_WAIT_S} }}; " + _ps_sig_ok("$c", "$r = 4; break") +
    "$r = (Start-Process -FilePath $c -ArgumentList '/q', '/norestart' -Wait -PassThru -ErrorAction Stop).ExitCode; "
    "if ($r -ne 1618) { break } } "
    "} catch { $r = 1 } finally { Remove-Item -LiteralPath $d -Recurse -Force -ErrorAction SilentlyContinue }; exit $r")
# Not elevated: refuse a bad file before any prompt, then start the elevated script above once and hand back its
# exit code. The path reaches it as a quoted literal: an elevated process does not get our env. PowerShell also
# ends a single-quoted string on U+2018–U+201B, so those are doubled too (as EscapeSingleQuotedStringContent does)
# — a user name like O’Brien sits in %TEMP%. \u escapes keep this command ASCII.
# Plain -Command, not -EncodedCommand: base64 of UTF-16 nearly triples the length, and the RunAs (ShellExecute)
# path is reported to cut command lines near 2048 chars. Nothing in it has a double quote, so it passes as is.
# 4 = not Microsoft's signature. 1223 (ERROR_CANCELLED) = Start-Process threw a Win32 1223, i.e. UAC said no; since
# there is only one prompt, that can only be that first one. Anything else it throws (powershell.exe missing,
# AppLocker/WDAC, another ShellExecute error) never showed a prompt, so it exits 1224 and the row shows the code
# instead of asking the user to click Yes. Without the catch, a non-terminating Start-Process error would leave
# $p null and exit 0 (not seen on a box yet).
_PS_VC = ("$f = $env:CAPL_VC; " + _ps_sig_ok("$f", "exit 4") +
          "$i = \"`$f = '\" + ($f -replace '[''\\u2018-\\u201B]', '$0$0') + \"'; \" + $env:CAPL_VC_ELEVATED; "
          "try { $p = Start-Process -FilePath ($PSHOME + '\\powershell.exe') -ArgumentList '-NoProfile', '-NonInteractive', "
          "'-WindowStyle', 'Hidden', '-Command', $i -Verb RunAs -Wait -PassThru -ErrorAction Stop } catch { "
          "if (($_.Exception -is [ComponentModel.Win32Exception] -and $_.Exception.NativeErrorCode -eq 1223) -or "
          "($_.Exception.InnerException -is [ComponentModel.Win32Exception] -and $_.Exception.InnerException.NativeErrorCode -eq 1223)) "
          "{ exit 1223 }; exit 1224 }; "
          "exit $p.ExitCode")


class _StepFailed(RuntimeError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _ensure_vc(tmp):
    if _vc_present():
        return
    exe = os.path.join(tmp, "vcredist_x64_2010.exe")
    _download(VC_URL, exe, VC_MAX)
    # one UAC prompt (Microsoft's installer, signature checked first); the only system-wide thing here
    rc = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-Command", _PS_VC], capture_output=True, timeout=900,
                        env=dict(os.environ, CAPL_VC=exe, CAPL_VC_ELEVATED=_PS_VC_ELEVATED), **_cl()._child_kw()).returncode
    if rc == 4:
        raise _StepFailed("sig")
    if rc == 1223:
        raise _StepFailed("denied")
    if rc in (3010, 1641):
        if _vc_present():
            return
        raise _StepFailed("reboot")
    if rc != 0:
        raise _StepFailed(str(rc))
    if not _vc_present():
        raise RuntimeError("vc++ 2010 runtime missing after install")


def _x64_members(zf):
    """The component's own files: everything directly under a …/x64/ folder that holds SKCOM.dll."""
    files = [i for i in zf.infolist() if not i.is_dir()]
    dirs = {i.filename.rsplit("/", 1)[0] for i in files if i.filename.endswith("/SKCOM.dll")
            and i.filename.rsplit("/", 1)[0].rsplit("/", 1)[-1] == "x64"}
    if len(dirs) != 1:
        raise _StepFailed("changed")   # SKCOM.dll not under exactly one x64 folder
    d = dirs.pop()
    out = [i for i in files if i.filename.rsplit("/", 1)[0] == d]
    for i in out:
        name = i.filename.rsplit("/", 1)[1]
        if not name or name in (".", "..") or "\\" in name or ":" in name:
            raise RuntimeError("unsafe zip member")
    return out


def _restrict_dir(path):
    """This user + SYSTEM + Administrators, no inheritance (a shared PC's other accounts cannot plant
    or swap the DLL, nor read SKCOM's log)."""
    os.makedirs(path, exist_ok=True)
    if not IS_WINDOWS:
        return
    r = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-Command",
                        "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value"],
                       capture_output=True, timeout=60, **_cl()._child_kw())
    sid = r.stdout.decode("ascii", "replace").strip()
    if r.returncode != 0 or not re.fullmatch(r"S-1-[0-9-]+", sid):
        raise RuntimeError("current user SID unreadable")
    r = subprocess.run([_sys32("icacls.exe"), path, "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F",
                        "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"], capture_output=True, timeout=60,
                       **_cl()._child_kw())
    if r.returncode != 0:
        raise RuntimeError(f"icacls exit {r.returncode}")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _pinned_members(path):
    """{name: bytes} for every CAP_X64_SHA256 file in the zip at `path`, each hash checked. A missing, doubled
    or different file is _StepFailed("changed"): 群益 shipped a component Blave has not pinned yet."""
    out = {}
    with zipfile.ZipFile(path) as zf:
        for m in _x64_members(zf):
            name = m.filename.rsplit("/", 1)[1]
            if name not in CAP_X64_SHA256:
                continue
            if name in out or m.file_size > CAP_FILE_MAX:
                raise _StepFailed("changed")
            data = zf.read(m)
            if _sha(data) != CAP_X64_SHA256[name]:
                raise _StepFailed("changed")
            out[name] = data
    if set(out) != set(CAP_X64_SHA256):
        raise _StepFailed("changed")
    return out


def _ensure_skcom(tmp):
    """Every setup: the pinned files (CAP_X64_SHA256) are the source of truth — each installed file is compared
    with its pinned copy from the zip and rewritten when it differs or is missing (a swapped DLL is replaced,
    never reused), then the per-user COM registration is pointed at it again. The installed bytes are the ones
    hashed, never re-read from disk."""
    base = local_dir()
    if not base:
        raise RuntimeError("LOCALAPPDATA missing")
    _restrict_dir(base)
    cache, skdir = os.path.join(base, "dl"), os.path.join(base, "skcom", "x64")
    os.makedirs(cache, exist_ok=True)
    z = os.path.join(cache, "CapitalAPI_2.13.59.zip")
    try:
        files = _pinned_members(z)
    except Exception:   # any broken cache (zlib.error, NotImplementedError, …) → fetch again; that copy is fully checked
        files = None
    if files is None:
        part = os.path.join(tmp, "capitalapi.zip")
        try:
            _download(CAP_ZIP_URL, part, CAP_ZIP_MAX)
        except urllib.error.HTTPError as e:
            # the pinned version's zip is gone from the official URL: 群益 moved to a new version
            raise _StepFailed("changed" if e.code in (404, 410) else "net") from None
        except (OSError, http.client.HTTPException):
            raise _StepFailed("net") from None
        try:
            files = _pinned_members(part)
        except zipfile.BadZipFile:   # an HTML page or a cut-off body, not a zip
            raise _StepFailed("net") from None
        with atomic_file.replacing(z, "wb") as f:
            f.write(atomic_file.read_bytes(part))
    os.makedirs(skdir, exist_ok=True)
    for name, data in files.items():
        dst = os.path.join(skdir, name)
        try:
            with open(dst, "rb") as f:
                same = _sha(f.read()) == _sha(data)
        except OSError:
            same = False
        if not same:
            with atomic_file.replacing(dst, "wb") as f:   # a loaded DLL cannot be replaced: setup fails, Blave restarts
                f.write(data)
    r = subprocess.run([_sys32("regsvr32.exe"), "/s", "/n", "/i:user", os.path.join(skdir, "SKCOM.dll")],
                       capture_output=True, timeout=120, **_cl()._child_kw())
    if r.returncode != 0:
        raise RuntimeError(f"regsvr32 exit {r.returncode}")


def _skcom_intact():
    skdir = os.path.join(local_dir() or "", "skcom", "x64")
    for name, want in CAP_X64_SHA256.items():
        try:
            if _sha(atomic_file.read_bytes(os.path.join(skdir, name))) != want:
                return False
        except OSError:
            return False
    return True


def _skcom_gate():
    """setup ok is only true while the installed files still match their pins: a component deleted or swapped
    after setup (win-test-6, 11-25: renamed folder, status still ok) sends setup back to idle, so the app runs it
    again instead of retrying a worker that cannot load SKCOM."""
    if ((read_status() or {}).get("setup") or {}).get("status") == "ok" and not _skcom_intact():
        _update("setup", reset=True, status="idle")
        _refuse("SETUP_NEEDED", "the 群益 component is missing or changed")


# the DLL path comes in through the environment (no user text in the script)
_CHECK_COM = ("import os, comtypes.client as c\n"
              "c.GetModule(os.environ['CAPL_SKCOM'])\n"
              "import comtypes.gen.SKCOMLib as sk\n"
              "c.CreateObject(sk.SKCenterLib, interface=sk.ISKCenterLib)\n")


def run_setup(push=None):
    _update("setup", status="running", error=None)
    if push:
        push()
    failed = []
    tmp = tempfile.mkdtemp(prefix="blave-capital-")
    try:
        if sys.maxsize <= 2 ** 32:
            failed.append("python64")
        steps = (("vcredist", lambda: _ensure_vc(tmp)), ("comtypes", _ensure_comtypes),
                 ("skcom", lambda: _ensure_skcom(tmp)), ("createobject", _check_com))
        for name, fn in steps if not failed else ():
            try:
                fn()
            except Exception as e:
                why = e.reason if isinstance(e, _StepFailed) else None
                print(f"[capital_local] setup {name} failed ({type(e).__name__}{': ' + why if why else ''})", file=sys.stderr)
                failed.append(f"{name}:{why}" if why else name)
                break
        try:
            import cryptography  # noqa: F401  (the sealed bundle opens in this interpreter)
        except ImportError:
            failed.append("cryptography")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if failed:
        _update("setup", status="failed", error="SETUP_FAILED:" + ",".join(failed))
        _refuse("SETUP_FAILED", ", ".join(failed))
    _update("setup", status="ok", error=None)
    return {"setup": "ok"}


_COMTYPES_OK = ("import comtypes, comtypes.client, pythoncom, sys; "
                f"sys.exit(0 if comtypes.__version__ == '{COMTYPES_PIN.split('==')[1]}' else 3)")


def _ensure_comtypes():
    if cc._run_quiet([sys.executable, "-c", _COMTYPES_OK], 120, "import").returncode == 0:
        return
    # 只裝釘死 hash 的那一份,不讀用戶／環境的 pip 設定(%APPDATA%\\pip\\pip.ini、PIP_*:換索引就是換程式碼)
    req = os.path.join(tempfile.mkdtemp(prefix="blave-comtypes-"), "req.txt")
    try:
        with open(req, "w", encoding="ascii") as f:
            f.write(f"{COMTYPES_PIN} --hash=sha256:{COMTYPES_SHA256}\n")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PIP_")}
        env["PIP_CONFIG_FILE"] = os.devnull
        subprocess.run([sys.executable, "-m", "pip", "install", "--isolated", "--quiet", "--disable-pip-version-check",
                        "--no-deps", "--only-binary", ":all:", "--require-hashes", "-r", req],
                       capture_output=True, timeout=SETUP_TIMEOUT_S, env=env, **_cl()._child_kw())
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        shutil.rmtree(os.path.dirname(req), ignore_errors=True)
    if cc._run_quiet([sys.executable, "-c", _COMTYPES_OK], 120, "import").returncode != 0:
        raise RuntimeError("comtypes (pinned) / pythoncom not importable")


def _check_com():
    dll = os.path.join(local_dir() or "", "skcom", "x64", "SKCOM.dll")
    r = subprocess.run([sys.executable, "-c", _CHECK_COM], capture_output=True, timeout=120,
                       env=dict(os.environ, CAPL_SKCOM=dll), **_cl()._child_kw())
    if r.returncode != 0:
        raise RuntimeError("CreateObject(SKCenterLib) failed")


# ── bind / probe / start ─────────────────────────────────────────────────────

def _bind(b, push, account=None, resume=False):
    """`account`: "new" from 〔新增帳戶〕 (群益 added beside the accounts here: nothing evicted, no machine HALT),
    or 群益's own id; None = the bind as before (spec desktop-multi-account §4.3)."""
    _LOCAL["pending"] = b
    try:
        out = _cl().broker_bind(_cl().venue_traits.CAPITAL, _bound_env(b), account)
    finally:
        _LOCAL["pending"] = None
    ok_at = _finished_at(b) if resume else None
    # new credentials: the old login result and worker are someone else's answer
    _LOCAL["worker"].stop("credentials replaced")
    _set_secrets(b)
    _update("probe", reset=True, status="idle")
    _update("worker", reset=True, status="idle", **({"ok_at": ok_at, "resume": "login"} if ok_at else {}))
    res = {"bind": "ok"}
    if account is not None and isinstance(out, dict) and out.get("account"):
        res["account"] = out["account"]   # the id the bind gave it ("new": the added 群益's)
    if ok_at:
        res["resume"] = _LOCAL["resume"] = True   # the app sends no login of its own; _release_step starts it
    return res


# ── a key change on a machine that had finished connecting ───────────────────
# = runtime/president_connect.py, the same section: the login and the worker's start run here, worker.ok_at is
# kept (a login that fails is 「下單程式已停止」 with its way back, never 「開通中」), worker.resume says how far
# it got for the next hand-over, no HALT is touched and no reconciler started.

def _finished_at(b):
    """worker.ok_at when this change goes on by itself: the same national id as the one held, connected
    before and not switched off since. None = the app's box walks the steps."""
    w, held = (read_status() or {}).get("worker") or {}, _LOCAL["secrets"]
    off = w.get("status") == "ok" and not w.get("wanted")
    return w.get("ok_at") if held and held["id"] == b["id"] and not off else None


def _start_resume():
    """_busy is held and goes to the thread as it is (no moment for another step's login). False = not started."""
    try:
        _update(busy=RESUME_STEP)
    except (OSError, ValueError) as e:
        print(f"[capital_local] resume step not named ({type(e).__name__})", file=sys.stderr)
    try:
        threading.Thread(target=_resume_job, daemon=True, name="capital-resume").start()
        return True
    except RuntimeError:
        _resume_failed("LOGIN_FAILED:unknown")
        return False


def _resume_job():
    try:
        _resume()
    except Exception as e:
        print(f"[capital_local] resume after the key change stopped ({type(e).__name__})", file=sys.stderr)
        _resume_failed(cc._code(e, "WORKER_FAILED"))
    finally:
        _end_and_release()


def _resume():
    """One login (three wrong passwords lock the account): any failure waits for the user's press."""
    w = (read_status() or {}).get("worker") or {}
    if w.get("resume") == "login":
        blocked = cc.block_state()
        if blocked:   # the pair 群益 already refused, entered again: not sent a second time
            return _resume_failed("LOGIN_FAILED:" + blocked)
        _update("worker", resume="asked")
        try:
            state = probe_once().get("state")
        except Exception as e:   # the component is missing or changed: its own step says so
            print(f"[capital_local] login not tried ({type(e).__name__})", file=sys.stderr)
            state = "vehicle_failed"
        if _LOCAL["secrets"] is None:   # unbound meanwhile
            return
        if state != "ok":
            return _resume_failed("LOGIN_FAILED:" + str(state or "unknown"))
        _update("worker", resume="start")
    _start(None)
    _update("worker", resume=None)


def _resume_failed(code):
    if _LOCAL["secrets"] is None:
        return
    try:
        _update("worker", status="failed", error=code, wanted=False, resume=None)
    except (OSError, ValueError) as e:
        print(f"[capital_local] resume failure not written ({type(e).__name__})", file=sys.stderr)
    _ready()


def _name_stop():
    """A stop written as `unknown` (the answer to that login was lost) gets the reason 群益's block
    holds: the app's page waits for it here, and no login is coming that would write it. A record
    that is broken, unreadable or gone meanwhile gives no reason: it stays `unknown`."""
    state = cc.block_state()
    if state not in cc.PW_BLOCK_STATES:
        return
    try:
        _update("worker", create=False, error="LOGIN_FAILED:" + state,
                when=lambda w: w.get("status") == "failed" and w.get("error") == "LOGIN_FAILED:unknown")
        # the login a restart cut off was answered after the sweep looked
        _update("probe", create=False, error=None, state=state, code=cc.pw_blocked(), when=lambda p: p.get("state") == CUT)
    except (OSError, ValueError) as e:
        print(f"[capital_local] login stop not named ({type(e).__name__})", file=sys.stderr)


def _take_up_resume():
    """The hand-over after a restart: a key change the last daemon left half way. True = taken care of here."""
    step = ((read_status() or {}).get("worker") or {}).get("resume")
    if not step:
        return False
    _RESUME["by"] = None
    _sweep_interrupted()
    if step == "asked":   # its answer is lost and the next one might be the third: the user's press
        _resume_failed("LOGIN_FAILED:unknown")
    elif _busy.acquire(blocking=False) and not _start_resume():
        _end_and_release()
    return True


def probe_once(push=None):
    _skcom_gate()
    _update("probe", status="running")
    if push:
        push()
    st = cc.unread_block_probe() or _probe_login()
    if st["state"] in cc.PW_BLOCK_STATES:
        cc.block_login(st["code"])
    elif st["state"] == "ok":
        cc.clear_block()
    else:
        cc._close_unlock_window()
    _update("probe", status="ok" if st["state"] == "ok" else "failed", **st)
    return st


def _probe_login():
    try:
        os.remove(_paths()["probe"])
    except OSError:
        pass
    try:
        r = _local_run([_paths()["worker"], "--once"], PROBE_TIMEOUT_S, "probe")
        rc = r.returncode
        try:
            obj = atomic_file.load_json(_paths()["probe"], encoding="utf-8")
        except (OSError, ValueError):
            obj = None
    except RuntimeError as e:
        rc, obj = (3, None) if "timed out" in str(e) else (1, {"ok": False, "stage": "setup"})
    return cc.probe_state(obj, rc)


def _ready():
    """The modal reads this status file, the main screen reads account.json: the
    daemon's account read last ran when `start` was dispatched (no snapshot yet,
    so ok:false) and would not run again for up to ACCOUNT_EVERY_S. Reading the
    snapshot file is all account_capital does — no 群益 login."""
    cb = _LOCAL["on_ready"]
    if cb:
        try:
            cb()
        except Exception as e:
            print(f"[capital_local] account read kick failed ({type(e).__name__})", file=sys.stderr)


def _start(push):
    probe = (read_status() or {}).get("probe") or {}
    if probe.get("state") != "ok":
        _refuse("PROBE_NOT_OK", "login has not passed yet")
    _update("worker", status="running", error=None, wanted=True)
    if push:
        push()
    out, t0 = _paths()["snapshot"], time.time() - 2
    try:
        _LOCAL["worker"].start()
        _LOCAL["worker"].kick_from = None  # the loop below kicks on the first good snapshot itself
        deadline = t0 + START_TIMEOUT_S
        while time.time() < deadline:
            # only the read is retried (missing, mid-replace, half-written): a fresh ok:false is the worker's answer
            try:
                s = atomic_file.load_json(out, encoding="utf-8")
            except (OSError, ValueError):
                s = None
            read_at = s.get("read_at") if isinstance(s, dict) else None
            if isinstance(read_at, (int, float)) and read_at >= t0:
                if s.get("ok") is True:
                    # ok_at outlives later failures: "never finished" vs "finished, then failed"
                    _update("worker", status="ok", error=None, wanted=True, ok_at=int(time.time()))
                    _ready()
                    return {"worker": "ok"}
                # a refused login writes ok:false, then exits LOGIN_STOPPED_EXIT
                p = _LOCAL["worker"].proc
                try:
                    rc = p.wait(5) if p is not None else None
                except subprocess.TimeoutExpired:
                    rc = None
                if rc == LOGIN_STOPPED_EXIT:
                    _refuse("LOGIN_FAILED", "the 群益 worker's login was refused")
                _refuse("SNAPSHOT_ERROR", "the worker's first read failed")
            p = _LOCAL["worker"].proc
            if p is not None and p.poll() == LOGIN_STOPPED_EXIT:
                _refuse("LOGIN_FAILED", "the 群益 worker's login was refused")
            time.sleep(2)
        _refuse("SNAPSHOT_TIMEOUT", "the worker wrote no snapshot in time")
    except Exception as e:
        _LOCAL["worker"].stop("start failed")
        _update("worker", status="failed", error=cc._code(e, "WORKER_FAILED"), wanted=False)
        raise


def _release_step():
    """Deferred cleanup (after the ack). A key change's bind hands the lock on instead."""
    hand_on, _LOCAL["resume"] = _LOCAL["resume"], False
    if not (hand_on and _start_resume()):
        _end_and_release()


def _end_and_release():
    try:
        _update(busy=None)
    finally:
        _busy.release()


def _sweep_interrupted():
    """A daemon that died mid-step leaves `busy` and a section at running. A section that was not
    running keeps its `at`: a worker's moved forward would have the app's box log in again."""
    if not _busy.acquire(blocking=False):
        return
    try:
        st = read_status()
        if not st or not st.get("busy"):
            return
        cc._close_unlock_window()
        for sec in _SECTIONS:
            s = st.get(sec) if isinstance(st.get(sec), dict) else {}
            if sec == "probe" and (s.get("status") == "running"
                                   or st["busy"] == "capital_local:bind" and s.get("status") == "idle"):
                _update(sec, **_cut_login(s))   # idle: the bind's end was cut, its first login is the user's press too
            elif s.get("status") == "running":
                _update(sec, status="failed", error="INTERRUPTED")
        _update(busy=None)
    finally:
        _busy.release()


def _cut_login(probe):
    """The probe section of a login nobody waited for. That login may have had 群益's answer all the
    same (its process outlives this one and writes the block itself): then that, else no answer."""
    state = cc.block_state()
    if state in cc.PW_BLOCK_STATES:
        return {"status": "failed", "error": None, "state": state, "code": cc.pw_blocked()}
    return {"status": "failed", "error": "INTERRUPTED", "state": CUT, "code": None, "cut_at": probe.get("at")}


def sweep_at_start():
    """local_daemon, before its first report and command. A key change left half way is not ended yet:
    the hand-over goes on with it (_take_up_resume)."""
    if ((read_status() or {}).get("worker") or {}).get("resume"):
        _RESUME["by"] = time.time() + RESUME_WAIT_S
        return
    try:
        _sweep_interrupted()
    except OSError as e:
        print(f"[capital_local] interrupted step not swept ({type(e).__name__}); retrying", file=sys.stderr)
        threading.Thread(target=_sweep_until_written, daemon=True, name="capital-sweep").start()


def _sweep_until_written():
    """= president_connect._sweep_until_written: until it lands or a newer step owns the lock."""
    deadline = time.monotonic() + SWEEP_FOR_S
    while time.monotonic() < deadline:
        time.sleep(SWEEP_RETRY_S)
        try:
            _sweep_interrupted()
        except OSError:
            continue
        st = read_status()   # None = unreadable right now, not "cleared"
        if _busy.locked() or (isinstance(st, dict) and not st.get("busy")):
            return
    print("[capital_local] gave up clearing busy in the status file", file=sys.stderr)


def _drop_late_resume(now):
    """local_tick: a key change left half way whose credentials never came back ends like any other cut
    step. The worker section is amended without moving its `at` (see _sweep_interrupted)."""
    if _RESUME["by"] is None or now < _RESUME["by"]:
        return
    if not _busy.acquire(blocking=False):
        return
    try:
        _RESUME["by"] = None
        cc._close_unlock_window()
        with _status_lock:
            st = read_status()
            w = (st or {}).get("worker")
            if not isinstance(w, dict) or not w.get("resume"):
                return
            step, probe, t = w.pop("resume"), st.get("probe") if isinstance(st.get("probe"), dict) else {}, int(now)
            if step != "start":
                probe.update(_cut_login(probe), at=t)
            st["probe"] = probe
            w.update(status="failed", error="INTERRUPTED" if step == "start" else "LOGIN_FAILED:unknown", wanted=False)
            st.update(busy=None, updated_at=t)
            with atomic_file.replacing(_paths()["status"], encoding="utf-8") as f:
                json.dump(st, f)
    except (OSError, ValueError) as e:
        _RESUME["by"] = now + RESUME_REBOUND_S
        print(f"[capital_local] key change left half way not ended ({type(e).__name__})", file=sys.stderr)
        return
    finally:
        _busy.release()
    _ready()


def _need_secrets():
    if _LOCAL["secrets"] is None:
        _refuse("NO_SECRETS", "the app has not handed over the 群益 credentials")


def local_dispatch(args, deferred_cls, push=None):
    """command_listener's handler for `capital_local` (desktop only)."""
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        _refuse("NOT_LOCAL", "capital_local runs on the desktop app only")
    op = args.get("op") if isinstance(args, dict) else None
    allowed = {"op", "sealed", "account"} if op == "bind" else {"op", "sealed"} if op == "secrets" \
        else {"op", "after_unlock"} if op == "probe" else {"op"}
    if op not in LOCAL_OPS or set(args) - allowed:
        _refuse("BAD_ARGS", "unknown capital_local shape")
    if "account" in args and not _cl().broker_account_ok(args["account"]):
        _refuse("BAD_ARGS", "account is \"new\" or 群益's account id")
    if "account" in args and op == "bind" and IS_WINDOWS:   # before the step touches the one here
        if args["account"] == "new":
            _cl().broker_add_precheck(_cl().venue_traits.CAPITAL)
        else:
            _cl().broker_account_check(_cl().venue_traits.CAPITAL, args["account"])
    if op == "probe" and "after_unlock" in args and args["after_unlock"] is not True:
        _refuse("BAD_ARGS", "after_unlock is true or absent")
    if not IS_WINDOWS:
        _refuse("NOT_WINDOWS", "群益 needs Windows")
    if op == "stop":
        _LOCAL["worker"].stop("asked")
        _update("worker", create=False, wanted=False)
        return {"worker": "stopped"}
    if op == "secrets":
        b = _bundle(open_sealed(args.get("sealed")))
        if _busy.locked() and (read_status() or {}).get("busy") in ("capital_local:bind", RESUME_STEP):
            _refuse("BUSY", "a key change is running")   # which pair .env ends up with is not settled yet
        if not _env_bound_to(b):
            if _RESUME["by"] is not None:
                _RESUME["by"] = min(_RESUME["by"], time.time() + RESUME_REBOUND_S)
            _refuse("REBOUND", "this computer's .env is bound to other 群益 credentials")
        if _LOCAL["secrets"] != b:   # the app also asks which pair is bound: the same one respawns nothing
            _set_secrets(b)
        if _take_up_resume():
            return {"secrets": "ok"}
        w = (read_status() or {}).get("worker") or {}
        if w.get("wanted") and w.get("status") == "ok":
            try:
                _LOCAL["worker"].start()
            except Exception as e:
                _update("worker", status="failed", error=cc._code(e, "WORKER_FAILED"))
        return {"secrets": "ok"}
    _sweep_interrupted()
    if op != "bind" and ((read_status() or {}).get("worker") or {}).get("resume") and not _busy.locked():
        _resume_failed("LOGIN_FAILED:unknown")   # left half way and not taken up: the user is driving now
    if op == "bind":
        d = open_sealed(args.get("sealed"))
        b = _bundle(d)
        _same_login(b)
        if not cc.lib_supports_vault():
            _refuse("LIB_OUTDATED", "update the workspace before binding 群益")
        job = lambda push: _bind(b, push, args.get("account"), d.get("resume") is True)  # noqa: E731
    elif op == "setup":
        job = lambda push: run_setup(push)  # noqa: E731
    elif op == "probe":
        _need_secrets()
        if not args.get("after_unlock") and cc.block_state() in cc.PW_BLOCK_STATES:
            _name_stop()
            _refuse("PW_RECHECK_NEEDED", "群益 refused this trading password — re-enter it before trying again")
        job = lambda push: probe_once(push)  # noqa: E731
    else:  # start
        _need_secrets()
        if cc.pw_blocked():
            _refuse("PW_RECHECK_NEEDED", "群益 refused this trading password — re-enter it before trying again")
        job = lambda push: _start(push)  # noqa: E731
    if not _busy.acquire(blocking=False):
        _refuse("BUSY", f"another 群益 step is running ({(read_status() or {}).get('busy')})")
    try:
        _update(busy="capital_local:" + op)
        if op == "probe" and args.get("after_unlock"):
            cc.grant_unlock_retry()
    except Exception:
        _release_step()
        raise
    return deferred_cls(lambda: job(push), cleanup=_release_step)
