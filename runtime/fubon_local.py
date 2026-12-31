"""富邦 (Fubon) futures on the desktop app: lib/fubon_worker.py as local_daemon's child, the credentials it logs in
with, and the app's commands (`fubon_local`).

The worker holds this computer's one 富邦 login and sends the orders:

  wanted    fubon_service.wanted, plus the app having handed over the credentials for exactly this binding; checked
            every WANTED_EVERY_S: an unbind stops it, a confirmed login (which clears STOP) starts it.
  respawn   RESPAWN_S after any exit — the worker also spaces its own logins across restarts — and only every
            UNVERIFIED_RESPAWN_S after UNVERIFIED_EXIT.
  stop      by closing its stdin (lib/fubon_worker STOP_ON_EOF): it logs out between requests and exits. On Windows
            nothing else reaches its finally, so the tree is killed only once STOP_GRACE_S has passed. A daemon that
            dies closes the pipe as well.
  frozen    a native SDK call that keeps the interpreter lock stops the whole worker, its own 20 s limit included.
            Neither its heartbeat nor its snapshot moving for FROZEN_S of this supervisor's own waking time: the same
            stop, and the kill past the grace. The snapshot counts because a worker waiting to log in again (up to the
            next session) writes no heartbeat but restamps that every minute; waking time, not the files' age, because
            after a laptop's sleep every file looks old for a moment.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time

import atomic_file
import fubon_service
import venue_traits

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
UNVERIFIED_EXIT = 4                        # = lib/fubon_worker.UNVERIFIED_EXIT
STOP_ON_EOF = "BLAVE_FUBON_STOP_ON_EOF"    # = lib/fubon_worker.STOP_ON_EOF
RESPAWN_S = 60
UNVERIFIED_RESPAWN_S = 1800
STOP_GRACE_S = 25     # an SDK call is given up after 20 s, the logout waits 15 at most and usually takes one
FROZEN_S = 180        # three of the worker's restamps (lib/fubon_worker.POLL_S, 60)
SHUTDOWN_WAIT_S = 2
WANTED_EVERY_S = 5
LOG_MAX = 5 * 1024 * 1024
RESUME_STEP = "fubon_local:resume"
RESUME_WAIT_S = STOP_GRACE_S + 15     # the old worker leaves; the tick kills it past STOP_GRACE_S
RESUME_RETRY_S = 60
_TRANSIENT = ("timeout", "read")      # probe.state of a login with no answer / a read that failed after it: once more


def _paths():
    st = os.path.join(WORKSPACE, "state")
    return {"worker": os.path.join(WORKSPACE, fubon_service.WORKER), "pid": os.path.join(st, "fubon_worker.pid"),
            "log": os.path.join(st, "fubon_worker.log"),
            # = lib/fubon_worker.HEARTBEAT_PATH / OUT_PATH
            "alive": (os.path.join(st, "heartbeat", "fubon_worker"), os.path.join(st, fubon_service.SNAPSHOT))}


def _cl():
    import command_listener
    return command_listener


def _kill(p):
    """Past the grace: the tree on Windows (the venv launcher's child holds the session)."""
    if os.name == "nt":
        import capital_local
        capital_local._kill_tree(p.pid)
    try:
        p.kill()
    except OSError:
        pass


def _drop_pid():
    try:
        os.remove(_paths()["pid"])
    except OSError:
        pass


def _alive_stamp():
    out = []
    for path in _paths()["alive"]:
        try:
            out.append(os.stat(path).st_mtime_ns)
        except OSError:
            out.append(None)
    return tuple(out)


class _Worker:
    def __init__(self):
        self.proc = None
        self.respawn_at = 0.0
        self.stop_by = None   # kill deadline of a stop asked for
        self.check_at = 0.0
        self.started_at = None  # when the running worker was spawned (the app's 「連接中…」 grace)
        self.lock = threading.Lock()
        self._still = {"stamp": None, "for": 0.0, "at": None}

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def tick(self, now=None):
        now = time.time() if now is None else now
        with self.lock:
            p = self.proc
            if p is not None and p.poll() is not None:
                self.respawn_at = now + (UNVERIFIED_RESPAWN_S if p.returncode == UNVERIFIED_EXIT else RESPAWN_S)
                self.proc, self.stop_by = None, None
                _drop_pid()
                fubon_service.sweep_unbound(WORKSPACE)
            if self.stop_by is not None:
                if now >= self.stop_by and self.running():
                    _kill(self.proc)
                return
            if now < self.check_at:
                return
            self.check_at = now + WANTED_EVERY_S
            if self.running() and self._frozen(now):
                print(f"[fubon_local] the worker has shown no sign of life for {FROZEN_S} s — stopping it", file=sys.stderr)
                self._ask_stop(now)
                return
            ok, _why = fubon_service.wanted(WORKSPACE)
            if ok is None:
                return
            # and handed over by the app for exactly this binding (a rebind elsewhere, or none yet)
            ok = ok and _SEAL["secrets"] is not None and _env_bound_to(_SEAL["secrets"])
            if not ok:
                if self.running():
                    self._ask_stop(now)
                return
            if self.running():
                _settle_failed_finish()
            if self.proc is None and now >= self.respawn_at:
                try:
                    self._spawn()
                except OSError as e:
                    print(f"[fubon_local] worker not started ({type(e).__name__})", file=sys.stderr)
                    self.respawn_at = now + RESPAWN_S

    def _frozen(self, now):
        s, stamp = self._still, _alive_stamp()
        gap = min(max(0.0, now - s["at"]), 2 * WANTED_EVERY_S) if s["at"] is not None else 0.0
        s.update({"at": now, "stamp": stamp, "for": s["for"] + gap if stamp == s["stamp"] else 0.0})
        return s["for"] >= FROZEN_S

    def _spawn(self):
        cl, p = _cl(), _paths()
        os.makedirs(os.path.dirname(p["log"]), exist_ok=True)
        try:
            if os.path.getsize(p["log"]) > LOG_MAX:
                os.replace(p["log"], p["log"] + ".1")
        except OSError:
            pass
        line = secret_line()
        if not line:
            raise OSError("no credentials handed over")
        env = cl._local_child_env(**{STOP_ON_EOF: "1", **_CHILD_FLAGS})
        with atomic_file.open_append(p["log"]) as logf:
            # the credentials are the first line; then the pipe stays open: closing it is the stop request
            self.proc = subprocess.Popen([sys.executable, p["worker"]], cwd=WORKSPACE, env=env,
                                         stdout=logf, stderr=logf, **cl._child_kw(stdin=subprocess.PIPE))
        self.started_at = time.time()
        self._still = {"stamp": None, "for": 0.0, "at": None}
        try:
            self.proc.stdin.write((line + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except OSError:
            pass  # it died at once: reaped by the next tick
        try:
            with atomic_file.replacing(p["pid"]) as f:
                f.write(str(self.proc.pid))
        except OSError:
            pass

    def _ask_stop(self, now):
        try:
            self.proc.stdin.close()
        except (OSError, AttributeError):
            pass
        self.stop_by = now + STOP_GRACE_S

    def stop_now(self):
        """An unbind or rebind: ask it to leave now (the next tick kills it past STOP_GRACE_S)."""
        with self.lock:
            if self.running() and self.stop_by is None:
                self._ask_stop(time.time())

    def shutdown(self, wait=None):
        """The daemon is leaving: ask and wait briefly, never kill. The app kills the daemon 9 s after asking and the
        reconciler's stop comes after this; a worker still logging out finishes on its own, and one that hung is reaped
        at the next start. The pid file stays for that."""
        wait = SHUTDOWN_WAIT_S if wait is None else wait
        with self.lock:
            p, self.proc, self.stop_by = self.proc, None, None
        if p is None or p.poll() is not None:
            _drop_pid()
            return
        try:
            p.stdin.close()
        except (OSError, AttributeError):
            pass
        try:
            p.wait(wait)
            _drop_pid()
        except subprocess.TimeoutExpired:
            pass

    def reap_orphan(self, pid_cmdline, grace=None):
        """A worker left by a daemon that died: its stdin pipe closed with that daemon, so it is logging out on its own —
        waited for (two workers would take the same request files), killed past the grace. Before this daemon's first
        tick."""
        grace = STOP_GRACE_S if grace is None else grace
        p = _paths()
        try:
            with open(p["pid"]) as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            return
        target = os.path.abspath(p["worker"])

        def ours():
            try:
                cmd = pid_cmdline(pid) if pid > 0 else ""
            except Exception:
                cmd = ""
            return "fubon_worker.py" in cmd and target in cmd

        deadline = time.time() + grace
        while ours() and time.time() < deadline:
            time.sleep(0.5)
        if ours():
            if os.name == "nt":
                import capital_local
                capital_local._kill_tree(pid)
            else:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        _drop_pid()


def _settle_failed_finish():
    """The connect flow's last step gave up and this worker read the account since: the status follows. Nothing here may
    cost the tick its stop / kill / respawn."""
    try:
        import fubon_connect
        fubon_connect.settle_failed_finish()
    except Exception as e:
        print(f"[fubon_local] finish not settled ({type(e).__name__})", file=sys.stderr)


_W = _Worker()


def local_tick():
    _W.tick()


def local_shutdown():
    _W.shutdown()


def reap_orphan(pid_cmdline):
    _W.reap_orphan(pid_cmdline)
    fubon_service.sweep_unbound(WORKSPACE)
    try:
        _sweep_interrupted()
    except Exception as e:
        print(f"[fubon_local] interrupted step not swept ({type(e).__name__})", file=sys.stderr)


def _sweep_interrupted():
    """A daemon that died mid-step leaves `busy` and a section at running in the status file: the app would wait on it for
    good. Running sections → failed INTERRUPTED, busy off; a last step left running with WANTED there has its wait taken
    up again — the supervisor starts that worker once the app re-sends the credentials."""
    import fubon_connect as fc
    if not fc._busy.acquire(blocking=False):
        return
    handed = False
    try:
        st = fc.read_status()
        if not st or not st.get("busy"):
            return
        refinish = ((st.get("worker") or {}).get("status") == "running"
                    and os.path.exists(os.path.join(WORKSPACE, fubon_service.WANTED)))
        fc._end_step()
        if refinish:
            fc._update(busy=RESUME_STEP)
            threading.Thread(target=_refinish_job, name="fubon-refinish", daemon=True).start()
            handed = True
    finally:
        if not handed:
            fc._busy.release()


def _refinish_job():
    import fubon_connect as fc
    try:
        fc.run_finish()
    except Exception as e:
        print(f"[fubon_local] finish after the restart stopped ({type(e).__name__})", file=sys.stderr)
    finally:
        fc._release_step()


# ── credentials: the app's encrypted store → this process's memory → the worker's stdin ──
# The app seals {api_key, person_id, ca_password[, src]} with a key derived from the daemon's HMAC secret (its own info
# string, so another broker's payload never opens here) and sends it in `fubon_local`:
#   bind        {sealed + src}: the .pfx / .p12 the user chose, opened here, copied to credentials/fubon.pfx, .env gets the
#               stand-ins — no login. A key change on a computer whose connect flow had finished then logs in and restarts
#               the worker itself (_resume_after_rebind)
#   secrets     {sealed}: re-sent after every daemon start; refused unless .env was bound with it
#   setup / probe / start / clear_log   runtime/fubon_connect's steps; stop: the worker is no longer wanted
# setup / probe / start answer later (Deferred); progress is state/fubon_connect.json (the report's `fubon_connect`).
# The agent runs as the same user and gets nothing it could log in with: .env holds stand-ins.
LOCAL_OPS = ("bind", "secrets", "setup", "probe", "start", "clear_log", "stop")
_SEAL_INFO = b"fubon-local-seal-v1"
_SEAL_AAD = b"fubon-local-v1"
SEALED_MAX_CHARS = 8192
_ID_RE = re.compile(r"^[A-Z][0-9A-D][0-9]{8}$")
_KEY_RE = re.compile(r"^[^\s\0]{1,512}$")
_CHILD_FLAGS = {"BLAVE_FUBON_STDIN": "1"}  # = lib/fubon_vault.STDIN_FLAG
_FIELDS = ("api_key", "person_id", "ca_password")
_SEAL = {"key": None, "secrets": None}


class Refused(ValueError):
    def __init__(self, code, text=""):
        super().__init__(f"{code}: {text}" if text else code)
        self.code = code


def set_seal_key(daemon_secret):
    _SEAL["key"] = (hmac.new(daemon_secret.encode(), _SEAL_INFO, hashlib.sha256).digest()
                    if daemon_secret else None)


def open_sealed(blob):
    """base64(nonce 12 ‖ ciphertext ‖ tag 16) → dict; any failure is one code."""
    if not _SEAL["key"]:
        raise Refused("NO_SEAL", "this daemon was started without a secret")
    if not isinstance(blob, str) or not 0 < len(blob) <= SEALED_MAX_CHARS:
        raise Refused("SEAL_INVALID")
    import capital_connect as cc
    try:
        raw = base64.b64decode(blob, validate=True)
        d = json.loads(cc._crypto()["AESGCM"](_SEAL["key"]).decrypt(raw[:12], raw[12:], _SEAL_AAD))
    except ValueError as e:
        if str(e).startswith("CRYPTO_MISSING"):
            raise
        raise Refused("SEAL_INVALID")
    except Exception:
        raise Refused("SEAL_INVALID")
    if not isinstance(d, dict):
        raise Refused("SEAL_INVALID")
    return d


def _bundle(d, need_src=False):
    key, pid, ca = (d.get(k) for k in _FIELDS)
    if not (isinstance(key, str) and _KEY_RE.fullmatch(key)):
        raise Refused("BAD_ARGS", "API key")
    if not (isinstance(pid, str) and _ID_RE.fullmatch(pid)):
        raise Refused("BAD_ARGS", "national id format")
    if not (isinstance(ca, str) and len(ca) <= 128 and not re.search(r"[\r\n\0]", ca)):
        raise Refused("BAD_ARGS", "certificate password")
    out = {"api_key": key, "person_id": pid, "ca_password": ca}
    if need_src and "src" in d:  # absent: a key change keeps the certificate already stored (_bind)
        src = d.get("src")
        if not (isinstance(src, str) and os.path.isabs(src) and src.lower().endswith((".pfx", ".p12"))
                and "\0" not in src and len(src) <= 1024):
            raise Refused("BAD_ARGS", "certificate file")
        out["src"] = src
    return out


# The steps that log in, or start a worker that does, with what this daemon holds (= shell/fubon_local.js LOGIN_OPS):
# each carries `expect`, the set the app last saved, sealed the same way.
_LOGIN_OPS = ("probe", "start")


def _filled(b):
    """An empty certificate password means the national id (_bind stores it filled in)."""
    return dict(b, ca_password=b["ca_password"] or b["person_id"])


def _held_matches(blob):
    """A login runs only when this daemon holds the set the app saved last: a bind the app saw as SENT may still have
    failed here, leaving the old key or certificate password, and how many wrong logins lock an account is not known."""
    s = _SEAL["secrets"]
    if s is None:
        raise Refused("NO_SECRETS", "the app has not handed over the 富邦 credentials")
    want = _filled(_bundle(open_sealed(blob)))
    s = _filled(s)
    if not all(hmac.compare_digest(want[k].encode(), s[k].encode()) for k in _FIELDS) or not _env_bound_to(s):
        raise Refused("SECRETS_STALE", "this computer still holds other 富邦 credentials — connect again")


def _env_bound_to(b):
    try:
        env = fubon_service.env_values(WORKSPACE)
    except (OSError, ValueError):
        return False
    return env.get("fubon_api_key") == fubon_service.bound_env(b["api_key"], b["person_id"], WORKSPACE)["fubon_api_key"]


def secret_line():
    """The worker's stdin line (lib/fubon_vault.take_local_line); "" = nothing handed over."""
    s = _SEAL["secrets"]
    if not s:
        return ""
    s = _filled(s)
    return json.dumps({"fubon_api_key": s["api_key"], "fubon_ca_password": s["ca_password"], "fubon_person_id": s["person_id"]})


def _set_secrets(b):
    _SEAL["secrets"] = {k: b[k] for k in _FIELDS}


def _bind(b, push=None, account=None):
    """The file the user chose, opened here (fubon_connect.open_pfx), then stored; no login here. A refusal leaves
    whatever was bound before untouched. `account`: "new" from 〔新增帳戶〕, or 富邦's own id; None = the one bind."""
    import fubon_connect
    _step(_cl().broker_store_args, fubon_service.VENUE, {}, account)   # its refusals, before the worker is stopped
    path = b.get("src") or fubon_service.paths(WORKSPACE)["pfx"]
    try:
        with open(path, "rb") as f:
            data = f.read(fubon_connect.cc.PFX_MAX_BYTES + 1)
    except OSError:
        if "src" not in b:
            raise Refused("NO_CERT", "no certificate stored on this computer — choose the certificate file")
        raise Refused("READ_FAILED", "the certificate file could not be read")
    try:
        fubon_connect.open_pfx(data, b)  # before the worker is stopped: a wrong password changes nothing
    except ValueError as e:
        code = fubon_connect.cc._code(e, "PFX_INVALID")
        na = getattr(e, "not_after", None)
        fubon_connect._update("cert", error=code, not_after=na)
        raise Refused(code, f"not_after {na}" if na else "")
    # WANTED = the connect flow had finished, read before store() drops it: a key change, not a first connect
    rekey = os.path.exists(os.path.join(WORKSPACE, fubon_service.WANTED))
    _W.stop_now()
    out = fubon_connect.store_cert(data, b, account=account)
    _set_secrets(_filled(b))
    if rekey:
        _resume_after_rebind(push)
    return out


def _resume_after_rebind(push=None):
    """A key change: the new set's 確認登入 and the worker's start run here, so orders come back with the app's box
    closed. Held as the one 富邦 step (fubon_connect._busy, `busy` = RESUME_STEP): the app's own probe / start meanwhile
    are refused BUSY. One that does not pass stays on that row with the worker not wanted, as a box-driven one would."""
    import fubon_connect as fc
    if not fc._busy.acquire(blocking=False):
        return False
    try:
        fc._update(busy=RESUME_STEP)
        if push:
            push()
        threading.Thread(target=_resume_job, args=(push,), name="fubon-resume", daemon=True).start()
    except BaseException:
        fc._release_step()
        raise
    return True


def _resume_job(push=None):
    import fubon_connect as fc
    try:
        deadline = time.time() + RESUME_WAIT_S
        while _W.running() and time.time() < deadline:
            time.sleep(0.5)
        if _W.running():
            print("[fubon_local] the old worker is still running — the new key waits for 確認登入", file=sys.stderr)
            return
        state = fc.run_probe(push)
        if state in _TRANSIENT and _wait_bound(time.time() + RESUME_RETRY_S):
            state = fc.run_probe(push)
        if state == "ok" and _still_bound():  # an unbind meanwhile: no WANTED left behind
            fc.run_finish(push)
    except Exception as e:
        print(f"[fubon_local] resume after the key change stopped ({type(e).__name__})", file=sys.stderr)
    finally:
        fc._release_step()


def _still_bound():
    return _SEAL["secrets"] is not None and fubon_service.bound(WORKSPACE) is True


def _wait_bound(until):
    """Sleep to `until`; False at once on an unbind (the step's lock must not outlive the binding)."""
    while time.time() < until:
        if not _still_bound():
            return False
        time.sleep(min(1.0, max(0.0, until - time.time())))
    return _still_bound()


def kill_tree(p):
    """A child holding the credentials line: its whole tree (the venv launcher's interpreter on Windows, its own session
    on POSIX)."""
    if os.name == "nt":
        import capital_local
        capital_local._kill_tree(p.pid)
    else:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        p.kill()
    except OSError:
        pass


def _step(fn, *args):
    """A fubon_connect refusal, with its code where the app reads it."""
    import fubon_connect as fc
    try:
        return fn(*args)
    except ValueError as e:
        raise Refused(fc.cc._code(e, "FAILED"), str(e).partition(": ")[2]) from None


def local_dispatch(args, deferred_cls=None, push=None):
    """command_listener's handler for `fubon_local` (desktop only; local_daemon.LOCAL_ONLY)."""
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        raise Refused("NOT_LOCAL", "fubon_local runs on the desktop app only")
    op = args.get("op") if isinstance(args, dict) else None
    allowed = {"op", "sealed", "account"} if op == "bind" else {"op", "sealed"} if op == "secrets" \
        else {"op", "expect"} if op in _LOGIN_OPS else {"op"}
    if op not in LOCAL_OPS or set(args) - allowed or (op in _LOGIN_OPS and "expect" not in args):
        raise Refused("BAD_ARGS", "unknown fubon_local shape")
    import fubon_connect as fc
    _step(fc.gate)
    if "account" in args:
        cl = _cl()
        if not cl.broker_account_ok(args["account"]):
            raise Refused("BAD_ARGS", "account is \"new\" or 富邦's account id")
        # before the worker stops and the files are replaced
        if args["account"] == "new":
            _step(cl.broker_add_precheck, fubon_service.VENUE)
        else:
            _step(cl.broker_account_check, fubon_service.VENUE, args["account"])
    if op == "secrets":
        b = _bundle(open_sealed(args.get("sealed")))
        if not _env_bound_to(b):
            raise Refused("REBOUND", "this computer's .env is bound to other 富邦 credentials")
        _set_secrets(b)
        return {"secrets": "ok"}
    if op == "bind":
        if fc._busy.locked():  # a step (or the key change's own resume) is logging in
            raise Refused("BUSY", "another 富邦 step is running")
        return _bind(_bundle(open_sealed(args.get("sealed")), need_src=True), push, args.get("account"))
    if op == "stop":
        fubon_service._remove(os.path.join(WORKSPACE, fubon_service.WANTED))
        _W.stop_now()
        return {"worker": "stopped"}
    if op == "clear_log":
        with _W.lock:  # no worker starts meanwhile; one running (or a login step) may be writing there right now
            if _W.running() or fc._busy.locked():
                raise Refused("WORKER_RUNNING" if _W.running() else "BUSY", "a 富邦 login is running")
            return _step(fc.clear_sdk_log)
    if op == "setup":
        return _step(fc.start_step, "fubon_local:setup", lambda: fc.run_setup(push), deferred_cls)
    _step(fc.need_bound)
    _held_matches(args["expect"])
    if fc._busy.locked():
        raise Refused("BUSY", "another 富邦 step is running")
    # one worker at a time. A `start` whose last one failed goes on: it logs in nowhere, it waits for the next snapshot
    st = fc.read_status() or {}
    if _W.running() and not (op == "start" and (st.get("worker") or {}).get("status") == "failed"):
        raise Refused("WORKER_RUNNING", "the 富邦 worker is logged in")
    if op == "probe":
        return _step(fc.start_step, "fubon_local:probe", lambda: fc.run_connect(push), deferred_cls)
    if (st.get("probe") or {}).get("state") != "ok":
        raise Refused("PROBE_NOT_OK", "the login has not passed yet")
    return _step(fc.start_step, "fubon_local:start", lambda: fc.run_finish(push), deferred_cls)


def local_info():
    """The daemon status doc's `fubon_local`: `needs_secrets` true = .env is bound through the connect flow but this
    daemon holds no bundle for it (a restart) — the app re-sends `secrets`. `worker_started_at`: the running worker's
    spawn (epoch s), None when none runs."""
    bound = fubon_service.bound(WORKSPACE) is True
    have = _SEAL["secrets"] is not None and _env_bound_to(_SEAL["secrets"])
    running = _W.running()
    return {"secrets": have, "needs_secrets": bound and not have, "worker_running": running,
            "worker_started_at": _W.started_at if running else None}


def drop_local(names):
    """credentials_remove / eviction hook: unbinding 富邦 forgets the bundle and stops the worker."""
    if names is not None and not fubon_service.names_ours(names):
        return
    _SEAL["secrets"] = None
    _W.stop_now()
