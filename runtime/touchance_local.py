"""達錢 TOUCHANCE on the Windows desktop app: the machine side of `touchance_local`.

One command only the app's main process sends (local_daemon.LOCAL_ONLY, shell/daemon.js
MAIN_ONLY_COMMANDS); the outcome lands in state/touchance_connect.json — the report's
`touchance_connect`, the one status the data page reads. Quotes only: lib/touchance_quote.py
never sends an order or reads an account (its Request allow-list), and no credential is
involved (the AppID / ServiceKey pair is TOUCHANCE's public sample's).

  check   the three checks (spec touchance-live-tail §5.2), Deferred (≤ CHECK_TIMEOUT_S): with no
          worker running `lib/touchance_quote.py --check` opens its own session and closes it; with the
          worker running `--check --snapshot` reads the worker's snapshot instead — never a second
          session on the same TOUCHANCE.
  start   `wanted` on (kept across daemon restarts) and the worker as this daemon's child.
  stop    `wanted` off, the worker stopped (its stdin closed first so it logs out), the snapshot removed.

The worker is restarted LOCAL_RESPAWN_S after it exits, except after NO_LIB_EXIT (pyzmq missing: the next app
start, whose engine setup retries the optional group, or the user's re-check tries again). Not Windows →
NOT_WINDOWS, nothing started. This module imports nothing from the workspace's lib/ (the daemon process is in
tests/check_secret_code_graph.py's closure).
"""
import json
import os
import signal
import subprocess
import sys
import threading
import time

import atomic_file

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
IS_WINDOWS = os.name == "nt"

LOCAL_OPS = ("check", "start", "stop")
NO_LIB_EXIT = 4               # = lib/touchance_quote.NO_LIB_EXIT
LOCAL_RESPAWN_S = 10
CHECK_TIMEOUT_S = 60
STOP_GRACE_S = 3              # the worker's own LOGOUT before the kill
WATCH_EVERY_S = 5             # worker.status from the snapshot this often
FRESH_S = 90                  # = lib/data._PRESIDENT_BARS_MAX_AGE_S
_CODES = ("TC_NOT_RUNNING", "TC_LOGIN_REFUSED", "TC_NO_QUOTE", "TC_DOWN", "TC_NO_LIB")

_busy = threading.Lock()
_status_lock = threading.Lock()
_LOCAL = {"worker": None, "watched": 0.0}


def _paths():
    return {
        "status": os.path.join(WORKSPACE, "state", "touchance_connect.json"),
        "worker": os.path.join(WORKSPACE, "lib", "touchance_quote.py"),
        "pid": os.path.join(WORKSPACE, "state", "touchance_worker.pid"),
        "log": os.path.join(WORKSPACE, "state", "touchance_worker.log"),
        "bars": os.path.join(WORKSPACE, "state", "touchance_bars_TXF_1m.json"),  # = lib/touchance_quote.snapshot_path
    }


def _refuse(code, text=""):
    raise ValueError(f"{code}: {text}" if text else code)


def _cl():
    import command_listener
    return command_listener


# ── status (state/touchance_connect.json) ────────────────────────────────────

def read_status():
    """The report's `touchance_connect`; None = never connected on this computer."""
    try:
        st = atomic_file.load_json(_paths()["status"], encoding="utf-8")
    except (OSError, ValueError):
        return None
    return st if isinstance(st, dict) else None


def _update(section=None, replace=False, **fields):
    with _status_lock:
        st = read_status() or {"wanted": False, "at": None, "busy": None, "check": None, "worker": {"status": "idle"}}
        if section:
            cur = {} if replace or not isinstance(st.get(section), dict) else dict(st[section])
            cur.update(fields)
            st[section] = cur
        else:
            st.update(fields)
        st["at"] = int(time.time())
        path = _paths()["status"]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with atomic_file.replacing(path, encoding="utf-8") as f:
            json.dump(st, f)
        return st


def wanted():
    return bool((read_status() or {}).get("wanted"))


def _code(v):
    v = str(v or "")
    return v if v in _CODES else ("TC_DOWN" if v else None)


# ── the worker ───────────────────────────────────────────────────────────────

def _kill_tree(pid):
    try:
        if os.name == "nt":
            root = os.environ.get("SystemRoot") or "C:\\Windows"
            subprocess.run([os.path.join(root, "System32", "taskkill.exe"), "/T", "/F", "/PID", str(pid)],
                           capture_output=True, timeout=30, **_cl()._child_kw())
            return
        os.kill(pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass


class _LocalWorker:
    """lib/touchance_quote.py as this daemon's child (the shape of capital_local._LocalWorker, without the
    credentials line): restarted LOCAL_RESPAWN_S after it exits, except after NO_LIB_EXIT; stopped with the
    daemon."""

    def __init__(self):
        self.proc = None
        self.wanted = False
        self.respawn_at = None
        self.lock = threading.Lock()

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        with self.lock:
            self.wanted, self.respawn_at = True, None
            if not self.running():
                self._spawn()

    def _spawn(self):
        cl, p = _cl(), _paths()
        os.makedirs(os.path.dirname(p["log"]), exist_ok=True)
        try:
            if os.path.getsize(p["log"]) > 5 * 1024 * 1024:
                os.replace(p["log"], p["log"] + ".1")
        except OSError:
            pass
        with atomic_file.open_append(p["log"]) as logf:
            self.proc = subprocess.Popen([sys.executable, p["worker"], "--stdin-stop"], cwd=WORKSPACE,
                                         env=cl._local_child_env(), stdout=logf, stderr=logf,
                                         **cl._child_kw(stdin=subprocess.PIPE))
        try:
            with atomic_file.replacing(p["pid"]) as f:
                f.write(str(self.proc.pid))
        except OSError:
            pass
        _update("worker", replace=True, status="running", error=None, ok_at=None)

    def stop(self, why=""):
        with self.lock:
            self.wanted, self.respawn_at = False, None
            p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            try:   # the worker's ask to stop: it sends LOGOUT and exits on its own
                p.stdin.close()
            except (OSError, AttributeError):
                pass
            try:
                p.wait(STOP_GRACE_S)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    _kill_tree(p.pid)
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
            if not self.wanted or self.proc is None or self.proc.poll() is None:
                return
            if self.proc.poll() == NO_LIB_EXIT:
                self.wanted = False   # until the next app start or re-check; `wanted` on disk stays
                _update("worker", replace=True, status="failed", error="TC_NO_LIB", ok_at=None)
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
                print(f"[touchance_local] worker restart failed ({type(e).__name__})", file=sys.stderr)
                self.respawn_at = time.time() + LOCAL_RESPAWN_S

    def reap_orphan(self, pid_cmdline):
        """A worker left by a daemon that died still holds a TOUCHANCE session nobody manages."""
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
        if "touchance_quote.py" in cmd and os.path.abspath(p["worker"]) in cmd:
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


def _watch(now):
    """worker.status from what the worker last wrote — ok (ok_at: the app's tc_connected), closed (outside the
    session with TOUCHANCE not logged in; the page counts it as normal) or error + the TC_* code — and the last bar
    (last_at, last_close) the data page shows."""
    w = _LOCAL["worker"]
    if not w.running() or now - _LOCAL["watched"] < WATCH_EVERY_S:
        return
    _LOCAL["watched"] = now
    try:
        snap = atomic_file.load_json(_paths()["bars"], encoding="utf-8")
    except (OSError, ValueError):
        return
    if not isinstance(snap, dict) or now - float(snap.get("written_at") or 0) > FRESH_S:
        return
    cur = (read_status() or {}).get("worker") or {}
    if snap.get("paused"):
        status, err = ("ok", None) if snap.get("conn") in ("in", "subscribed") else ("closed", None)
    elif snap.get("ok"):
        status, err = "ok", None
    else:
        status, err = "error", _code(snap.get("error"))
    rows = [r for r in (snap.get("rows") or []) if isinstance(r, list) and len(r) == 6]
    last_at = int(rows[-1][0]) if rows else None
    last_close = float(rows[-1][4]) if rows else None
    if (cur.get("status"), cur.get("error"), cur.get("last_at")) == (status, err, last_at):
        return
    ok_at = cur.get("ok_at") if cur.get("status") == "ok" or status != "ok" else int(now)
    _update("worker", replace=True, status=status, error=err, ok_at=ok_at, last_at=last_at, last_close=last_close)


def local_tick():
    """local_daemon's supervise loop, once a second."""
    _LOCAL["worker"].tick()
    _watch(time.time())


def local_info():
    """The status doc's `touchance_local`."""
    return {"wanted": wanted(), "worker_running": _LOCAL["worker"].running()}


def local_shutdown():
    _LOCAL["worker"].stop("daemon stopping")


def reap_orphan(pid_cmdline):
    _LOCAL["worker"].reap_orphan(pid_cmdline)


def resume():
    """Daemon start: a computer the user connected keeps its worker across app restarts."""
    if (read_status() or {}).get("busy"):
        _update(busy=None)   # a check the last daemon died in never finished
    if IS_WINDOWS and os.environ.get("BLAVE_AGENT_LOCAL") == "1" and wanted():
        try:
            _LOCAL["worker"].start()
        except Exception as e:
            print(f"[touchance_local] worker not started ({type(e).__name__})", file=sys.stderr)
            _update("worker", replace=True, status="failed", error="TC_DOWN", ok_at=None)


# ── the checks ───────────────────────────────────────────────────────────────

def _check_result(raw):
    """The check's one JSON line → the fields the status keeps: codes and numbers only."""
    try:
        d = json.loads(raw)
    except ValueError:
        d = None
    if not isinstance(d, dict):
        return {"alive": "fail", "quote": None, "match": "skip", "why": "TC_DOWN"}
    out = {"alive": "ok" if d.get("alive") == "ok" else "fail",
           "quote": d.get("quote") if d.get("quote") in ("ok", "fail") else None,
           "match": d.get("match") if d.get("match") in ("ok", "bad", "skip") else "skip"}
    for k in ("price", "match_rate"):
        if isinstance(d.get(k), (int, float)) and not isinstance(d.get(k), bool):
            out[k] = d[k]
    for k in ("price_at", "match_n"):
        if isinstance(d.get(k), int) and not isinstance(d.get(k), bool):
            out[k] = d[k]
    if d.get("why") is not None:
        out["why"] = _code(d.get("why"))
    return out


def run_check(push=None):
    snapshot = _LOCAL["worker"].running()
    argv = [sys.executable, _paths()["worker"], "--check"] + (["--snapshot"] if snapshot else [])
    cl = _cl()
    try:
        r = subprocess.run(argv, cwd=WORKSPACE, env=cl._local_child_env(), capture_output=True,
                           timeout=CHECK_TIMEOUT_S, **cl._child_kw())
        lines = [x for x in r.stdout.decode("utf-8", "replace").splitlines() if x.strip()]
        res = _check_result(lines[-1] if lines else "")
    except subprocess.TimeoutExpired:
        res = {"alive": "fail", "quote": None, "match": "skip", "why": "TC_NOT_RUNNING"}
    except OSError:
        res = {"alive": "fail", "quote": None, "match": "skip", "why": "TC_DOWN"}
    res["at"] = int(time.time())
    _update("check", replace=True, **res)
    _update(busy=None)
    w = _LOCAL["worker"]
    if res["alive"] == "ok" and wanted() and not w.running():
        try:   # a worker held back by NO_LIB_EXIT (or never started) comes back on the user's re-check
            w.start()
        except Exception as e:
            print(f"[touchance_local] worker not started ({type(e).__name__})", file=sys.stderr)
    if push:
        try:
            push()
        except Exception:  # noqa: BLE001
            pass
    return {"check": res.get("alive") == "ok" and res.get("quote") == "ok"}


def local_dispatch(args, deferred_cls, push=None):
    """command_listener's handler for `touchance_local` (Windows desktop only)."""
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        _refuse("NOT_LOCAL", "touchance_local runs on the desktop app only")
    op = args.get("op") if isinstance(args, dict) else None
    if op not in LOCAL_OPS or set(args) != {"op"}:
        _refuse("BAD_ARGS", "unknown touchance_local shape")
    if not IS_WINDOWS:
        _refuse("NOT_WINDOWS", "TOUCHANCE runs on Windows only")
    if op == "stop":
        _LOCAL["worker"].stop("asked")
        try:
            os.remove(_paths()["bars"])
        except OSError:
            pass
        _update(wanted=False)
        _update("worker", replace=True, status="idle", error=None, ok_at=None)
        return {"worker": "stopped"}
    if op == "start":
        _update(wanted=True)
        _LOCAL["worker"].start()
        return {"worker": "started"}
    if not _busy.acquire(blocking=False):
        _refuse("BUSY", "a TOUCHANCE check is running")
    try:
        _update(busy="check")
    except Exception:
        _busy.release()
        raise
    return deferred_cls(lambda: run_check(push), cleanup=_release)


def _release():
    try:
        _update(busy=None)
    finally:
        _busy.release()
