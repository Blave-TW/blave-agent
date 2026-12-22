"""CTPro send path on the Windows desktop app: the machine side of `ctpro_local` (spec ctpro-desktop
§4 steps 2–7 and 10, §5.7 ①; design D1 v2 §2.1).

One command only the app's main process sends (local_daemon.LOCAL_ONLY, shell/daemon.js
MAIN_ONLY_COMMANDS). This module owns <base>/credentials/ctpro_route.json — the agent cannot read or
write it (runtime/agent_turn) and the order libs fail closed on it (lib/ctpro_route.routed). Every op
runs only while trading is paused (state/HALT) or no reconciler runs at all: the route never changes under a
running reconciler.

  folder  {venue, folder}: the signal folder, refused when the agent, a sync client or the network can
          reach it (spec §5.7). Writes the route with `on: false`; another folder or broker drops Blave's
          record of what it wrote (the tamper check compares one folder only).
  check   Deferred: `python -m lib.ctpro_route check <venue>` — the book against the account per product,
          and on a match each product's file written at the book (not an order: nothing moves).
  start   Deferred: `… verify` (still matched, files still at the book), then the route `on: true`.
  back    Deferred: `… back` (book = account), then the route `on: false` — Blave sends again. `ctpro_off: true`: the
          user ticked that CTPro is off; without it any lot held comes back CONFIRM_OFF and the route stays.
          `off_at` in the route file is when it was switched: direct closes wait for a read after it (lib settled_since_back).

The last result of each op is kept in memory and shown as the status doc's `ctpro_local` (rows and codes,
never the folder of another op). Not Windows → NOT_WINDOWS. This module imports nothing from the
workspace's lib/ (the daemon process is in tests/check_secret_code_graph.py's closure).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata

import atomic_file
import venue_traits  # same runtime dir

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
IS_WINDOWS = os.name == "nt"
LOCAL_OPS = ("folder", "check", "start", "back", "close")
VENUES = (venue_traits.CAPITAL, venue_traits.PRESIDENT, venue_traits.SINOPAC)   # = lib/ctpro_route.VENUES
OPEN = (venue_traits.CAPITAL, venue_traits.PRESIDENT)   # = lib/ctpro_route.OPEN: a new route only for these (永豐 later, Wei 12-21)
ROOTS = ("TXF", "MXF", "TMF")                   # = lib/ctpro_route.ROOTS
DEFAULT_FOLDER = r"C:\Blave-CTPro"
LIB_TIMEOUT_S = 120
# close_symbol's paused close: the account read, the 0, its own wait for CTPro (close_symbol.PAUSED_WAIT_S = 240 s) and the
# last poll — about a minute of room for a slow cold Python start on Windows (a kill between "account reads 0" and the book's
# zeroing would leave the book holding lots the account no longer has; audit S28)
CLOSE_TIMEOUT_S = 300
# manager/close_symbol exit codes. 6 = written 0, the market is shut: its own code (not FAILED), so a close that came back
# within the app's ask timeout is still told apart from "not flat" (audit R14)
# 7 = the 0 never reached the file (held): the app keeps 〔關閉部位〕 to write it again (audit R17); FAILED = waited it out, not flat
CLOSE_CODES = {0: "OK", 1: "FAILED", 2: "REFUSED", 4: "NO_POSITION", 5: "RESUMED", 6: "QUEUED", 7: "NOT_WRITTEN"}
# Google Drive for desktop mounts G:\My Drive (or mirrors to <home>\My Drive): no folder there says "Google Drive"
SYNC_NAMES = ("OneDrive", "Dropbox", "Google Drive", "iCloudDrive", "My Drive", "我的雲端硬碟", "Shared drives", "共用雲端硬碟",
              ".shortcut-targets-by-id")
SYNC_APP = {"My Drive": "Google Drive", "我的雲端硬碟": "Google Drive", "Shared drives": "Google Drive", "共用雲端硬碟": "Google Drive",
            ".shortcut-targets-by-id": "Google Drive"}
# + LIB_OUTDATED; = renderer TR_CTP_LIB_CODES, except NOT_HALTED (the app shows it at once: the runtime's own refusal of
# that name is never in the status, so the app must not wait for one)
LIB_CODES = ("OK", "MISMATCH", "NOT_WRITTEN", "READ_FAILED", "NO_BOOK", "FAILED", "NOT_HALTED", "FILE_STUCK", "NOT_OPEN",
             "MULTI_ACCOUNT", "CONFIRM_OFF", "PRODUCT")

_busy = threading.Lock()
_LAST = {}   # op → {code, rows, files, at}


def _route_path():
    return os.path.join(os.path.dirname(os.path.abspath(WORKSPACE)), "credentials", "ctpro_route.json")


def _signal_state_path():
    return os.path.join(os.path.dirname(_route_path()), "ctpro_signal.json")


def _refuse(code, text=""):
    raise ValueError(f"{code}: {text}" if text else code)


def _flattening():
    """A close-all is running (command_listener's flatten lock probe, or a flatten this daemon launched): switching
    the route either way mid-close splits that close between Blave and CTPro — back hands the rest to Blave while the
    files still say 0 to CTPro, start hands it to files the close never wrote; both can close, the second reopening
    the other way (audit ctpro-e-full round 4 R10). Cannot tell → busy. The lock probe takes flatten.lock for an
    instant (trade-off in command_listener._flatten_already_running's docstring, S20)."""
    cl = _cl()
    try:
        return bool(cl._flatten_already_running() or cl.flatten_running())
    except Exception:
        return True


def _cl():
    import command_listener
    return command_listener


def _halted():
    """Paused, or no reconciler at all: a workspace never started has no state/HALT (nothing trips it on bind), and
    nothing sends orders there either — the first-time CTPro setup must not wait for a pause button it cannot see
    (D2 review e2 必改 5). A running reconciler without HALT is trading: refused.
    Desktop with several exchange accounts (spec desktop-multi-account §4.2): the account that owns the routed broker
    — its own pause, or no reconciler of its own; no route yet (or unreadable): every 台指期 account, the same way."""
    if os.path.exists(os.path.join(WORKSPACE, "state", "HALT")):
        return True
    import reconciler_presence
    host = reconciler_presence.local_accounts_host()
    if host is not None:
        try:
            venue = (read_route() or {}).get("venue")
        except (OSError, ValueError):
            venue = None
        try:
            accts = [host.owner_key(venue)] if venue in VENUES else (host.tw_accounts() or [])
            return all(os.path.exists(os.path.join(WORKSPACE, "state", "accounts", a, "HALT"))
                       or reconciler_presence.account_absent(host, a) for a in accts)
        except Exception:
            return False
    try:
        return _cl().reconciler_absent() is True
    except Exception:
        return False


def _can_route():
    """The status doc's can_route: _halted() on Windows (the only place a route can exist); elsewhere false without asking
    the supervisor — its probe can wait on the reconciler lock and delay every status write (S15)."""
    return _halted() if IS_WINDOWS else False


def read_route():
    """The route dict, None when absent. Raises on a file that is there but unreadable."""
    try:
        route = atomic_file.load_json(_route_path(), encoding="utf-8")
    except FileNotFoundError:
        return None
    if not isinstance(route, dict):
        raise ValueError("ctpro route is not an object")
    return route


def _write_route(route):
    path = _route_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with atomic_file.replacing(path, encoding="utf-8") as f:
        json.dump(route, f)


# ── the folder (spec §5.7 選資料夾時拒絕) ─────────────────────────────────────

def _norm(p):
    return os.path.normcase(os.path.normpath(os.path.realpath(p)))


def _inside(path, top):
    top = _norm(top)
    return path == top or path.startswith(top.rstrip(os.sep) + os.sep)


def _remote_drive(path):
    """A drive letter mapped to a network share (GetDriveTypeW DRIVE_REMOTE). False off Windows."""
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        drive = os.path.splitdrive(path)[0]
        return bool(drive) and ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 4
    except Exception:
        return False


def _temp_dirs():
    """TEMP / TMP: Codex's Windows sandbox lets the agent write there (spec §5.7, A＋C audit P2-6)."""
    return [d for d in (os.environ.get("TEMP"), os.environ.get("TMP"), tempfile.gettempdir()) if d]


def folder_refusal(folder):
    """None when `folder` can be the signal folder, else (code, sync app name or None):
    WS — the agent can write there (the workspace, any folder above it, the home folder itself, TEMP);
    NET — a network share; SYNC — a sync client's folder; BAD — not an absolute folder path."""
    if not isinstance(folder, str) or not folder.strip() or len(folder) > 260:
        return ("BAD", None)
    if folder.startswith(("\\\\", "//")) or _remote_drive(folder):
        return ("NET", None)
    if not os.path.isabs(folder):
        return ("BAD", None)
    p = _norm(folder)
    # a junction / symlink to a share resolves to one: checked again on the resolved path
    if p.startswith(("\\\\", "//")) or _remote_drive(p):
        return ("NET", None)
    if _inside(p, WORKSPACE) or _inside(_norm(WORKSPACE), p) or p == _norm(os.path.expanduser("~")):
        return ("WS", None)
    if any(_inside(p, t) for t in _temp_dirs()):
        return ("WS", None)
    for var in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        if os.environ.get(var) and _inside(p, os.environ[var]):
            return ("SYNC", "OneDrive")
    parts = [x.lower() for x in p.replace("\\", "/").split("/")]
    for app in SYNC_NAMES:
        if any(app.lower() in x for x in parts):
            return ("SYNC", SYNC_APP.get(app, app))
    return None


def _writable(folder):
    try:
        fd, tmp = tempfile.mkstemp(prefix=".blave-ctpro-", dir=folder)
        os.close(fd)
        os.remove(tmp)
        return True
    except OSError:
        return False


def _set_folder(venue, folder):
    if venue not in VENUES:
        _refuse("BAD_ARGS", "not a TW broker CTPro sends for")
    if venue not in OPEN:
        _refuse("NOT_OPEN", "CTPro is not open for this broker yet")   # before the route file is written
    bad = folder_refusal(folder)
    if bad:
        _refuse(f"FOLDER_{bad[0]}", bad[1] or "")
    if not os.path.isdir(folder):
        if _norm(folder) != _norm(DEFAULT_FOLDER):
            _refuse("FOLDER_WRITE", "the folder is not there")
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            _refuse("FOLDER_WRITE", "the folder could not be made")
    if not _writable(folder):
        _refuse("FOLDER_WRITE", "nothing can be written there")
    try:
        old = read_route()
    except (OSError, ValueError):
        old = None   # a broken route file: this write replaces it (it already refuses every TW order)
    if old and old.get("on") is True:
        _refuse("ROUTE_ON", "switch back to Blave Direct first")
    route = dict(old or {})
    route.update(venue=venue, on=False, folder=os.path.normpath(folder))
    # another folder or broker: Blave's record of the old one means nothing here (the tamper check compares one folder)
    if old and (_norm(str(old.get("folder") or "")) != _norm(folder) or old.get("venue") != venue):
        try:
            os.remove(_signal_state_path())
        except FileNotFoundError:
            pass
    _write_route(route)
    _LAST.clear()
    return {"folder": route["folder"]}


# ── the lib steps ────────────────────────────────────────────────────────────

def _run_lib(op, venue, *said):
    """`python -m lib.ctpro_route <op> <venue>` → its JSON line (codes and numbers only). Desktop with several
    exchange accounts: run as the account that owns `venue` (BLAVE_ACCOUNT, as its reconciler runs), so the lots
    check reads that account's book, not the original account's; owner unreadable → READ_FAILED, never the wrong
    book. One account: no BLAVE_ACCOUNT, as before."""
    cl = _cl()
    env = cl._local_child_env()
    import reconciler_presence
    host = reconciler_presence.local_accounts_host()
    if host is not None:
        try:
            owner = host.owner_key(venue)
        except Exception:
            owner = None
        if not isinstance(owner, str) or not cl._ACCOUNT_ARG_RE.fullmatch(owner):
            return {"code": "READ_FAILED"}   # none, empty or not an account id: never another account's book
        env["BLAVE_ACCOUNT"] = owner
    try:
        # the same clean env every workspace child of the desktop daemon gets (command_listener._local_child_env)
        r = subprocess.run([cl._workspace_python(), "-m", "lib.ctpro_route", op, venue, *said], cwd=WORKSPACE,
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=LIB_TIMEOUT_S, env=env, **cl._child_kw())
    except subprocess.TimeoutExpired:
        return {"code": "READ_FAILED"}
    except OSError:
        return {"code": "FAILED"}
    line = (r.stdout or "").strip().splitlines()[-1:] or [""]
    try:
        d = json.loads(line[0])
    except ValueError:
        d = None
    if not isinstance(d, dict):
        return {"code": "LIB_OUTDATED" if "No module named" in (r.stderr or "") or r.returncode else "FAILED"}
    code = d.get("code") if d.get("code") in LIB_CODES else "FAILED"
    rows = [{"root": x["root"], "book": int(x["book"]), "held": int(x["held"])}
            for x in d.get("rows") or [] if isinstance(x, dict) and x.get("root") in ROOTS
            and isinstance(x.get("book"), int) and isinstance(x.get("held"), int)]
    files = [f for f in d.get("files") or [] if f in tuple(f"Blave_{r}" for r in ROOTS)]
    # the Blave_*.txt the setup set aside (someone else wrote them): names only, the shape lib's quarantine matches
    exits = d.get("exits") if isinstance(d.get("exits"), list) else []   # CONFIRM_OFF: the products CTPro has not closed, [] when only holding
    prods = d.get("prods") if isinstance(d.get("prods"), list) else []
    return {"code": code, "rows": rows, "files": files, "moved": _names(d.get("moved")), "stuck": _names(d.get("stuck")),
            "exits": [r for r in ROOTS if r in exits],
            "prods": [r for r in ROOTS if r in prods]}   # start: those no group in CTPro is set to (PRODUCT, or OK when the lib only reminds)


def _names(v):
    """Blave_*.txt names for the app (shown as text): a copy's name too (`Blave_TXF - 複製.txt`, `Blave_TXF (1).txt`),
    without path separators or control characters, at most 5 of 80 characters."""
    out = []
    for f in v if isinstance(v, list) else []:
        if not isinstance(f, str) or len(f) > 80 or re.search(r"[\\/\x00-\x1f\x7f]", f):
            continue
        if any(unicodedata.category(ch) == "Cf" for ch in f):
            continue   # format characters (U+202A–202E, U+2066–2069 …) would flip how the name reads on screen (S17)
        if f.lower().startswith("blave_") and f.lower().endswith(".txt"):
            out.append(f)
    return out[:5]


def _step(op, venue, folder, ctpro_off=False):
    _LAST[op] = {"code": "RUNNING", "at": int(time.time())}
    res = _run_lib({"start": "verify"}.get(op, op), venue, *(["ctpro-off"] if ctpro_off else []))
    if res["code"] == "OK" and op in ("start", "back"):
        if not _halted():
            res = {"code": "NOT_HALTED"}
        elif _flattening():
            res = {"code": "FLATTEN_BUSY"}   # a close started while the lib checked: again right before the write
        else:
            route = read_route() or {}
            if route.get("venue") != venue or route.get("folder") != folder:
                res = {"code": "NO_ROUTE"}   # the route moved while the lib checked the old one
            else:
                route["on"] = op == "start"
                if op == "back":
                    was = route.get("off_at")
                    route["off_at"] = {**(was if isinstance(was, dict) else {}), venue: time.time()}
                _write_route(route)
    _LAST[op] = {**res, "at": int(time.time())}
    return res


def local_dispatch(args, deferred_cls, push=None):
    """command_listener's handler for `ctpro_local` (Windows desktop only)."""
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        _refuse("NOT_LOCAL", "ctpro_local runs on the desktop app only")
    op = args.get("op") if isinstance(args, dict) else None
    allowed = {"op", "venue", "folder"} if op == "folder" else {"op", "root"} if op == "close" else {"op"}
    if op == "back" and args.get("ctpro_off") is True:
        allowed = {"op", "ctpro_off"}
    if op not in LOCAL_OPS or set(args) != allowed:
        _refuse("BAD_ARGS", "unknown ctpro_local shape")
    if not IS_WINDOWS:
        _refuse("NOT_WINDOWS", "CTPro runs on Windows only")
    if not _halted():
        _refuse("NOT_HALTED", "pause trading first")
    if op == "folder":
        # one step at a time: a folder change while a start still verifies the old one would open the route on the new
        if not _busy.acquire(blocking=False):
            _refuse("BUSY", "a CTPro step is running")
        try:
            return _set_folder(args.get("venue"), args.get("folder"))
        finally:
            _busy.release()
    try:
        route = read_route()
    except (OSError, ValueError):
        _refuse("ROUTE_UNREADABLE", "the route file cannot be read")
    if not route or route.get("venue") not in VENUES or not route.get("folder"):
        _refuse("NO_ROUTE", "pick the signal folder first")
    if op == "start" and route.get("on") is True or op == "back" and route.get("on") is not True:
        _LAST[op] = {"code": "OK", "at": int(time.time())}   # already there: the app reads its result from the status
        return {"code": "OK", "on": route.get("on") is True}
    if op == "close":
        return _close_dispatch(args.get("root"), route, deferred_cls, push)
    if op in ("start", "back") and _flattening():
        # the status gets it too: a probe slower than the app's ask timeout leaves the app polling the status (S22)
        _LAST[op] = {"code": "FLATTEN_BUSY", "at": int(time.time())}
        _refuse("FLATTEN_BUSY", "a close-all is running")
    if not _busy.acquire(blocking=False):
        _refuse("BUSY", "a CTPro step is running")
    venue, folder = route["venue"], route["folder"]

    def job():
        res = _step(op, venue, folder, args.get("ctpro_off") is True)
        if push:
            push()
        if res["code"] != "OK":
            _refuse(res["code"])
        return res

    return deferred_cls(job, cleanup=_busy.release)


def _close_dispatch(root, route, deferred_cls, push):
    """〔關閉部位〕 on the paused page (review-e3 必改 1, Wei 12-14): one product's signal file to 0 through
    manager/close_symbol's paused CTPro close — never close_all: one changed file must not close the products
    that are fine. Only while the route is on, under a real HALT (not merely no reconciler: close_symbol refuses
    without one), with no close-all running and no other CTPro step."""
    if root not in ROOTS:
        _refuse("BAD_ARGS", "root must be TXF, MXF or TMF")
    if route.get("on") is not True:
        _refuse("NO_ROUTE", "this product does not go through CTPro")
    if not os.path.exists(os.path.join(WORKSPACE, "state", "HALT")):
        _refuse("NOT_HALTED", "pause trading first")
    if _flattening():
        _LAST["close"] = {"code": "FLATTEN_BUSY", "at": int(time.time())}
        _refuse("FLATTEN_BUSY", "a close-all is running")
    if not _busy.acquire(blocking=False):
        _LAST["close"] = {"code": "BUSY", "root": root, "at": int(time.time())}   # in the status too, as S22 (audit S27)
        _refuse("BUSY", "a CTPro step is running")
    venue = route["venue"]

    def job():
        _LAST["close"] = {"code": "RUNNING", "root": root, "at": int(time.time())}
        res = {**_run_close(venue, root), "root": root}
        _LAST["close"] = {**res, "at": int(time.time())}
        if push:
            push()
        if res["code"] not in ("OK", "NO_POSITION"):
            _refuse(res["code"])
        return res

    return deferred_cls(job, cleanup=_busy.release)


def _run_close(venue, root):
    """`python manager/close_symbol.py … --ctpro-paused-close` → its exit code as a word (nothing else is passed on).
    Desktop with several exchange accounts: run as the account that owns `venue`, as _run_lib does — its own HALT is the
    pause the close checks, its book is the one zeroed (code-auditor int025 P2-1); owner unreadable → REFUSED, nothing run
    (a close code the app's close box already words: trade.js TR_CTP_CLOSE_ERR)."""
    cl = _cl()
    env = cl._local_child_env()
    import reconciler_presence
    host = reconciler_presence.local_accounts_host()
    if host is not None:
        try:
            owner = host.owner_key(venue)
        except Exception:
            owner = None
        if not isinstance(owner, str) or not cl._ACCOUNT_ARG_RE.fullmatch(owner):
            return {"code": "REFUSED"}   # none, empty or not an account id: never another account's book
        env["BLAVE_ACCOUNT"] = owner
    try:
        r = subprocess.run([cl._workspace_python(), os.path.join("manager", "close_symbol.py"), "--venue", venue,
                            "--symbol", root, "--side", "long", "--ctpro-paused-close"], cwd=WORKSPACE,
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=CLOSE_TIMEOUT_S, env=env, **cl._child_kw())
    except subprocess.TimeoutExpired:
        return {"code": "UNCONFIRMED"}   # it may have written the 0: the app says not known, never "not closed"
    except OSError:
        return {"code": "FAILED"}
    return {"code": CLOSE_CODES.get(r.returncode, "FAILED")}


# exactly `B_READY = True` / `B_READY = False` at the start of a line, and that line once in the file (a docstring line, a
# second assignment, any other spelling: not ready). shell/main.js ctproLibReady reads it the same way (翻開關檢查清單)
_B_READY_RE = re.compile(r"^B_READY = (True|False)$", re.M)


def lib_ready():
    """The workspace lib's lib/ctpro_route.B_READY, read off the file (no import: the daemon never loads money code). The
    app shows the CTPro entry only when it is True — a route set up while the lib refuses every target would hand
    nothing to CTPro (Wei 12-18: 0.2.4 ships the switch, the lib turns it on later). Missing / unreadable: False."""
    try:
        # through the retry helper: a workspace update replaces lib files whole (Windows: a reader may meet the swap)
        found = _B_READY_RE.findall(atomic_file.read_retry(_read_head, os.path.join(WORKSPACE, "lib", "ctpro_route.py")))
    except OSError:
        return False
    return found == ["True"]


def _read_head(path):
    """The first 200 000 characters of a text file — the open lib_ready's read_retry wraps."""
    with open(path, encoding="utf-8") as f:
        return f.read(200000)


def local_info():
    """The status doc's `ctpro_local`: the route as the app shows it, the last op results, and lib_ready (lib_ready())."""
    try:
        route = read_route()
    except (OSError, ValueError):
        return {"route": "unreadable"}
    if not route:
        # can_route: this daemon's own gate (_halted) — the app shows the same answer instead of guessing from its state
        return {"route": None, "last": dict(_LAST), "can_route": _can_route(), "lib_ready": lib_ready()}
    return {"route": {"venue": route.get("venue"), "on": route.get("on") is True, "folder": route.get("folder")},
            "written": _written(), "last": dict(_LAST), "can_route": _can_route(), "lib_ready": lib_ready()}


def _written():
    """{root: {target, at}} of Blave's record — the 部位 tab's 目標 cell shows when it was written."""
    try:
        st = atomic_file.load_json(_signal_state_path(), encoding="utf-8")
    except (OSError, ValueError):
        return {}
    out = {}
    for root in ROOTS:
        row = st.get(root) if isinstance(st, dict) else None
        if isinstance(row, dict) and isinstance(row.get("target"), int) and isinstance(row.get("at"), (int, float)):
            out[root] = {"target": row["target"], "at": int(row["at"])}
    return out


if __name__ == "__main__":
    print(json.dumps(local_info()), file=sys.stdout)
