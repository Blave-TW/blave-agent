"""富邦期貨 (Fubon) connect: the machine side of the desktop app's connect steps (runtime/fubon_local.py dispatches
them). Every step has a fixed outcome in a status file the report carries as `fubon_connect`; nothing goes through the
agent. Every step refuses while the futures gate is shut.

  setup       fubon-neo and fugle-marketdata, both pinned, into this python.
  bind        the certificate the user chose is opened HERE before anything is stored or sent to 富邦: no certificate
              password given → the national id is tried; a certificate it does not open is refused PFX_PASSWORD with
              cert.ca_password_asked (the page then shows the field). Then fubon_service.store. No login.
  probe       `lib/fubon_worker.py --once`, the user's 「確認登入」: one login and read; a pass clears a login STOP and
              goes straight on to the last step (run_finish). Its class goes to probe.state.
  start       the last step alone, when it is what failed: the worker is wanted from here on; ok once its first
              confirmed read is in.
  clear_log   the SDK's own `log` folder in the workspace root (SDK_LOG: the worker does not log in beside it), deleted
              because the user pressed the button. Anything in it that is not one of the SDK's own files: refused,
              nothing deleted.

Never put a secret, a pfx byte, a certificate subject or a broker message into a return value, an exception, the status
or a log: login results leave as classes.
"""
import json
import os
import re
import stat
import subprocess
import sys
import threading
import time

import atomic_file
import capital_connect as cc
import fubon_service
import venue_traits

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
IS_WINDOWS = os.name == "nt"
# fubon-neo = lib/fubon_worker.SDK_VERSION, any other is refused before a login. fugle-marketdata is its own dependency
# (>=2.8.0rc1,<2.9): the one the worker was measured with, never a later one pip would pick
PINS = {"fubon-neo": "2.5.0", "fugle-marketdata": "2.8.0"}
SETUP_TIMEOUT_S = 900
PROBE_TIMEOUT_S = 180
FINISH_WAIT_S = 300  # a login, then two reads 30 s apart that agree (lib/fubon_worker.LOGIN_CONFIRM_S)
FINISH_POLL_S = 3
# = lib/fubon_worker's exit codes
UNVERIFIED_EXIT = 4
STATE_EXIT = 5
NOT_BOUND_EXIT = 6
_SECTIONS = ("setup", "cert", "probe", "worker")
# lib/fubon_worker._login_reason (and READ: logged in, the account did not read) → probe.state
LOGIN_STATES = {"NO_FUTURES": "no_futures", "MULTI_ACCOUNT": "multi_account", "NOT_SIGNED": "not_signed", "NO_KEY": "no_key",
                "TESTED": "tested", "SDK_LOG": "sdk_log", "VERSION": "version", "TIMEOUT": "timeout", "READ": "read", "UNKNOWN": "unknown"}
_SDK_LOG_FILE = re.compile(r"(?:client|notify|program)\.log(?:\.\d{8})?")
_busy = threading.Lock()
_status_lock = fubon_service.STATUS_LOCK


def _refuse(code, text=""):
    raise ValueError(f"{code}: {text}" if text else code)


def _paths():
    p = fubon_service.paths(WORKSPACE)
    st = p["state"]
    return dict(p, status=os.path.join(st, "fubon_connect.json"), probe=os.path.join(st, "fubon_probe.json"),
                snapshot=os.path.join(st, fubon_service.SNAPSHOT), wanted=os.path.join(WORKSPACE, fubon_service.WANTED),
                sdk_log=os.path.join(WORKSPACE, "log"))


# ── status (state/fubon_connect.json) ────────────────────────────────────────

def read_status():
    try:
        st = atomic_file.load_json(_paths()["status"], encoding="utf-8")
    except (OSError, ValueError):
        return None
    return st if isinstance(st, dict) else None


def _update(section=None, reset=False, create=True, **fields):
    """`create` False (what a login step writes once it is under way): no file, nothing written — an unbind removed it."""
    with _status_lock:
        if not create and not os.path.exists(_paths()["status"]):
            return None
        st = read_status() or {"v": 1, "busy": None, **{s: {"status": "idle", "at": None} for s in _SECTIONS}}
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


def _end_step():
    """A step's end: `busy` off, a section it left running failed INTERRUPTED. Caller holds _busy."""
    st = read_status()
    if not st:
        return
    for s in _SECTIONS:
        if isinstance(st.get(s), dict) and st[s].get("status") in ("running", "importing"):
            _update(s, create=False, status="failed", error="INTERRUPTED")
    if st.get("busy"):
        _update(create=False, busy=None)


def _release_step():
    try:
        _end_step()
    except (OSError, ValueError) as e:
        print(f"[fubon_connect] status not written at step end ({type(e).__name__})", file=sys.stderr)
    finally:
        _busy.release()


def start_step(name, job, deferred_cls):
    if not _busy.acquire(blocking=False):
        _refuse("BUSY", f"another 富邦 step is running ({(read_status() or {}).get('busy')})")
    try:
        _update(busy=name)
    except Exception:
        _busy.release()
        raise
    return deferred_cls(job, cleanup=_release_step)


# ── certificate ──────────────────────────────────────────────────────────────

def open_pfx(pfx, b):
    """(meta, the password that opened it)."""
    import president_connect as pc
    pw = b["ca_password"] or b["person_id"]
    try:
        return pc.inspect_pfx(pfx, pw), pw
    except ValueError as e:
        if cc._code(e, "") == "PFX_PASSWORD" and not b["ca_password"]:
            _update("cert", ca_password_asked=True)
        raise


def store_cert(pfx, b, account=None):
    """Checked certificate + bundle → the store. A rebind starts the flow over."""
    _update("cert", status="importing", error=None)
    try:
        meta, pw = open_pfx(pfx, b)
        bound = fubon_service.store(dict(b, ca_password=pw), pfx, workspace=WORKSPACE, account=account)
    except Exception as e:
        _update("cert", status="failed", error=cc._code(e, "IMPORT_FAILED"), not_after=getattr(e, "not_after", None))
        raise
    if ((read_status() or {}).get("worker") or {}).get("ok_at"):
        _update(finished=True)   # a key change, whatever its login does: no first connect any more (command_listener._half_connected)
    for sec in ("probe", "worker"):
        _update(sec, reset=True, status="idle")
    _update("cert", reset=True, status="ok", error=None, not_after=meta["not_after"],
            ca_password_asked=bool(b["ca_password"]))
    out = {"cert": {"not_after": meta["not_after"]}}
    if account is not None and isinstance(bound, dict) and bound.get("account"):
        out["account"] = bound["account"]
    return out


# ── the login ────────────────────────────────────────────────────────────────

def _run_worker(flag, timeout):
    """→ returncode; None = timed out or could not start. The credentials are the child's first stdin line, never argv
    or the environment. cwd = the workspace: the worker's hold on the SDK's `log` is that folder's."""
    import command_listener as cl
    import fubon_local
    line = fubon_local.secret_line()
    if not line:
        _refuse("NO_SECRETS", "the app has not handed over the 富邦 credentials")
    try:
        p = subprocess.Popen([sys.executable, _paths()["worker"], flag], cwd=WORKSPACE, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=not IS_WINDOWS,
                             env=cl._local_child_env(**fubon_local._CHILD_FLAGS), **cl._child_kw(stdin=subprocess.PIPE))
    except OSError:
        return None
    try:
        p.communicate((line + "\n").encode("utf-8"), timeout=timeout)
    except BaseException:
        fubon_local.kill_tree(p)  # it holds the credentials line: nothing leaves with it running
        try:
            p.communicate(timeout=5)
        except (subprocess.SubprocessError, OSError, ValueError):
            pass
        return None
    return p.returncode


def _read_since(path, started):
    try:
        obj = atomic_file.load_json(path, encoding="utf-8")
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) and (obj.get("read_at") or 0) >= started else None


def probe_state(obj, rc):
    """The worker's probe file + exit → probe.state. A class only, never the broker's text."""
    if rc == UNVERIFIED_EXIT:
        return "not_open"
    if rc == NOT_BOUND_EXIT:
        return "no_credentials"
    if rc == STATE_EXIT:
        return "disk"
    if not isinstance(obj, dict):
        return "timeout" if rc is None else "unknown"
    if obj.get("ok") and rc == 0:
        return "ok"
    return LOGIN_STATES.get(obj.get("reason"), "unknown")


def run_probe(push=None):
    _update("probe", create=False, status="running", reset=True)
    if push:
        push()
    started = time.time() - 1
    rc = _run_worker("--once", PROBE_TIMEOUT_S)
    state = probe_state(_read_since(_paths()["probe"], started), rc)
    fubon_service.sweep_unbound(WORKSPACE)
    _update("probe", create=False, status="ok" if state == "ok" else "failed", state=state)
    return state


def run_connect(push=None):
    """The user's 「確認登入」: the login, and once it passed the worker's start — one press."""
    state = run_probe(push)
    if state != "ok" or not fubon_service.bound(WORKSPACE):  # unbound while it logged in: no WANTED left behind
        return {"probe": state}
    return {"probe": state, **run_finish(push)}


def run_setup(push=None):
    _update("setup", status="running", error=None)
    if push:
        push()
    failed = []
    # versions only, the SDK is not imported here: loading it is the worker's alone (its output mask, its `log`)
    check = "import sys; from importlib.metadata import version as v; sys.exit(any(v(n) != p for n, p in %r))" % (
        sorted(PINS.items()),)
    try:
        r = cc._run_quiet([sys.executable, "-m", "pip", "install", "--quiet", *(f"{n}=={v}" for n, v in PINS.items())],
                          SETUP_TIMEOUT_S, "pip")
        if r.returncode != 0 or cc._run_quiet([sys.executable, "-c", check], 120, "version check").returncode != 0:
            failed.append("fubon-neo")  # no wheel for this computer lands here too (Windows on ARM)
    except RuntimeError:
        failed.append("fubon-neo")
    try:
        import cryptography  # noqa: F401
    except ImportError:
        try:
            if cc._run_quiet([sys.executable, "-m", "pip", "install", "--quiet", "cryptography"], 600, "pip").returncode != 0:
                failed.append("cryptography")
        except RuntimeError:
            failed.append("cryptography")
    if failed:
        _update("setup", status="failed", error="SETUP_FAILED:" + ",".join(failed))
        _refuse("SETUP_FAILED", ", ".join(failed))
    _update("setup", status="ok", error=None)
    return {"setup": "ok"}


# ── the worker's start ───────────────────────────────────────────────────────

def settle_failed_finish():
    """Supervisor, while the wanted worker runs: a last step that ended WORKER_FAILED becomes ok once a snapshot written
    after it reads the account. An unbind may have just removed the file: nothing is written then."""
    with _status_lock:
        st = read_status() or {}
        w, probe = st.get("worker") or {}, st.get("probe") or {}
        if w.get("status") != "failed" or w.get("error") != "WORKER_FAILED" or probe.get("state") != "ok":
            return False
        snap = _read_since(_paths()["snapshot"], w.get("at") or 0)
        if not (snap and snap.get("ok") is True) or not os.path.exists(_paths()["status"]):
            return False
        now = int(time.time())
        st["worker"] = dict(w, status="ok", error=None, at=now, ok_at=now)
        st["updated_at"] = now
        with atomic_file.replacing(_paths()["status"], encoding="utf-8") as f:
            json.dump(st, f)
        return True


def run_finish(push=None):
    """The worker is wanted from here on; ok once a snapshot reads the account. Only that or a login STOP ends the wait:
    「登入中」, a login retry and a failed read are the worker's own to try again. An unbind meanwhile (WANTED gone) ends it
    too, writing nothing: the unbind removed the status file, and the step's lock would refuse a reconnect."""
    _update("worker", create=False, status="running", error=None)
    if push:
        push()
    p = _paths()
    started = time.time() - 1
    unbound = False
    try:
        if os.path.exists(os.path.join(WORKSPACE, fubon_service.ADDED)):   # before anything here can order; a failure ends the step
            import command_listener
            command_listener.pause_added(fubon_service)
        if not os.path.exists(p["wanted"]):  # pressed again beside a live worker: never a moment without it
            with atomic_file.replacing(p["wanted"], encoding="utf-8") as f:
                json.dump({"at": int(time.time())}, f)
            if fubon_service.bound(WORKSPACE) is False:  # unbound just before that write: its own removal came first
                fubon_service._remove(p["wanted"])
            if os.path.exists(os.path.join(WORKSPACE, fubon_service.ADDED)):   # an account was added beside it just before that write
                import command_listener
                try:
                    command_listener.pause_added(fubon_service)
                except BaseException:
                    fubon_service._remove(p["wanted"])
                    raise
        deadline = time.time() + FINISH_WAIT_S
        snap = None
        while time.time() < deadline and snap is None:
            time.sleep(FINISH_POLL_S)
            snap = _read_since(p["snapshot"], started)
            unbound = not os.path.exists(p["wanted"])
            if unbound:
                _refuse("NOT_BOUND", "富邦 was unbound while the last step waited")
            if snap and not snap.get("ok") and not snap.get("login_stopped"):
                snap = None
        if not (snap and snap.get("ok")):
            _refuse("WORKER_FAILED", "the 富邦 worker did not read the account")
    except Exception as e:
        if not unbound:
            _update("worker", create=False, status="failed", error=cc._code(e, "WORKER_FAILED"))
        raise
    _update("worker", create=False, status="ok", error=None, ok_at=int(time.time()))
    return {"worker": "ok"}


# ── the SDK's log folder ─────────────────────────────────────────────────────

def clear_sdk_log():
    """Delete the `log` folder an SDK run outside this worker left in the workspace root. LOG_NOT_SDK: it is a link, or
    holds anything but the SDK's own log files — the user's, nothing deleted."""
    path = _paths()["sdk_log"]
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return {"log": "none"}
    if stat.S_ISREG(st.st_mode):  # the worker's own plain file, which keeps the SDK from writing there
        return {"log": "none"}

    def plain(s, kind):  # a junction reads as a folder on Windows: st_reparse_tag tells
        return kind(s.st_mode) and not getattr(s, "st_reparse_tag", 0)
    if not plain(st, stat.S_ISDIR):
        _refuse("LOG_NOT_SDK", "`log` in the workspace is not a plain folder")
    names = os.listdir(path)
    if not all(_SDK_LOG_FILE.fullmatch(n) and plain(os.lstat(os.path.join(path, n)), stat.S_ISREG) for n in names):
        _refuse("LOG_NOT_SDK", "the workspace's `log` folder holds files that are not the 富邦 SDK's")
    try:
        for n in names:
            os.remove(os.path.join(path, n))
        os.rmdir(path)
    except OSError as e:
        _refuse("LOG_NOT_REMOVED", type(e).__name__)
    return {"log": "removed"}


# ── gates ────────────────────────────────────────────────────────────────────

def workspace_open():
    """The workspace's own lib/venue_traits.py opens 富邦 for reading: its worker logs in only then. Read as text,
    never imported (workspace code stays out of this process)."""
    try:
        src = atomic_file.read_bytes(os.path.join(WORKSPACE, "lib", "venue_traits.py")).decode("utf-8")
        return re.search(r"^_FUBON_READ = True$", src, re.M) is not None
    except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
        return False


def gate():
    """Refusals every step shares: this runtime's gate, then the workspace's — a runtime newer than the
    workspace would take the certificate and then fail the login."""
    if not venue_traits.readable(fubon_service.VENUE):
        _refuse("NOT_OPEN", "富邦 futures is not open yet")
    if not workspace_open():
        _refuse("WORKSPACE_OLD", "this computer's workspace predates 富邦 futures — update it first")


def need_bound():
    if not fubon_service.bound(WORKSPACE) or not os.path.isfile(_paths()["pfx"]):
        _refuse("NOT_BOUND", "choose the certificate and enter the key first")
