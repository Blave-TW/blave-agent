"""Local daemon: the desktop build's host for the live-trading chain.

One framework, two places to run it. This process runs the SAME scheduler
thread and the SAME command handlers as the cloud box (command_listener), the
same reconciler (manager/reconciler.py) and the same report builder
(portfolio_reporter.build_report). Only two things differ from the cloud:

  where commands come from   a file queue under <workspace>/state/local_cmd/
                             instead of the api's Redis queue
  who supervises the daemons this process, instead of systemd / NSSM

Design + the reasons behind each choice: blave-canon
output/specs/desktop-local-daemon-design-2026-09.md.

Command file (written by the app as <id>.json.tmp, then renamed):
    {"body": "<JSON string of {id, cmd, args, ts}>", "mac": "<hex>"}
    mac = HMAC-SHA256(secret, body as UTF-8 bytes)
The MAC is over the exact string, so the two ends never have to agree on a
canonical JSON. The secret arrives on stdin at startup — not in the environment
(`ps -E` shows that to the same user) and never on disk. `halt` alone is
accepted unsigned: it is the safe direction, the agent is allowed to pull it,
and it is the stop button that works while the app is shut.

What the MAC is NOT: isolation from the agent. The agent runs as the same OS
user, so it can still delete state/HALT, edit portfolio_config.json or .env,
import command_listener and call _cmd_resume, start its own reconciler, import
lib/order_*, or kill this daemon and start one with a secret of its own. The
cloud box has none of that isolation either — there, as here, those are
AGENTS.md behaviour rules. The MAC stops exactly two things: a command file the
agent drops into in/ (resume / amounts / credentials), and a replay of a real
one (ts window + the in-memory seen-id set; acks on disk are not trusted for it).

Ack: state/local_cmd/ack/<id>.json = {id, cmd, ok, result | error, ts} — the
same shape the api's /ack stores.
Status: state/local_status.json = build_report() + a "daemon" block.

"App gone = trading stops" rests on three guarantees, and Windows has none of
the primitives macOS uses for them — each has an equivalent here, chosen by
_nt(), the POSIX path untouched:
  1. parent watch   POSIX: select() on stdin + getppid() polling. Windows:
                    select() takes sockets only and a dead parent is never
                    re-parented, so _wait_parent_gone_nt runs two threads —
                    one peeking stdin with PeekNamedPipe (broken pipe = "parent
                    closed stdin"; never a blocking read, see there), one
                    parked in WaitForSingleObject on the parent's
                    process handle (Task Manager kill, crash: the pipe is not
                    guaranteed to break first). First to return wins.
  2. lock           POSIX: flock, and the reconciler inherits the daemon's
                    locked fd (pass_fds) so the lock lives exactly as long as
                    that process. Windows: msvcrt.locking (byte 0, per handle,
                    released by the OS when the process ends) and no fd
                    inheritance — the reconciler takes the lock ITSELF at start
                    (retrying while the daemon lets go of its check-lock) and
                    the daemon only confirms it is held after spawning; a
                    reconciler that exits drops it and tick() restarts one.
  3. signal         POSIX: SIGTERM runs the exit sweep on the main thread.
                    Windows: os.kill / terminate() are TerminateProcess, no
                    handler ever runs, SIGKILL does not exist — so the sweep is
                    reached only through guarantee 1 (EOF or parent gone), off
                    the watch thread; the daemon stops its reconciler by closing
                    the child's stdin first and terminates only on timeout, and
                    shell/daemon.js does the same to the daemon (stdin.end(),
                    wait, kill). A new reconcile round can start during that
                    off-main-thread sweep; what it leaves behind is what the
                    next start's startup sweep + reap_dead_inflight exist for.
  Also: <base>/current is a junction (no symlink privilege needed);
  Win32_Process carries no cwd, so an orphan reconciler is recognised by this
  install's own script on its command line (one install, one workspace).

Import-safe (the cloud updater imports every runtime module as a health
check): nothing runs until main().
"""
import hashlib
import hmac
import json
import math
import os
import re
import select
import signal
import stat
import subprocess
import sys
import threading
import time

import atomic_file
import hang_watch

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None

# api/openclaw/agent_command.py ALLOWED, minus CLOUD_ONLY below
# (tests/check_local_daemon.py fails when ALLOWED + CLOUD_ONLY drifts from the
# api's list). `telegram_reset` stays out here for the same reason it stays out
# there.
ALLOWED = frozenset({
    "halt", "resume", "resume_wait", "downtime_hold", "amounts", "execution", "credentials",
    "credentials_remove", "close_then_unbind", "restart_reconciler", "retest_accounts", "close_all",
    "delete_strategy", "manage_optimize", "manage_backtest", "manage_cancel",
    "report_pause", "report_resume", "report_run_now", "report_delete",
    "report_edit_pending", "preferences_set", "tz_set", "reply_lang_set",
    "book_account_confirm", "version_restore", "stats_refresh", "signal_preview", "rename_strategy",
    # 多帳戶改帳戶名:電腦版一個帳戶一支對帳器(spec desktop-multi-account-2026-12-17 §4.3)
    "account_rename",
    # 拉回:only the app's main process sends it (shell/daemon.js MAIN_ONLY_COMMANDS), with the files
    # staged under state/transfer_in/ — a 16 KB command file cannot carry them
    "strategy_import",
})
# In the api's list, refused here: the Capital (群益), 統一期貨 and 永豐期貨 connect steps
# install broker components and a worker on a cloud host —
# nothing of that on a user's own computer.
CLOUD_ONLY = frozenset({
    "capital_setup", "capital_pfx_key", "capital_pfx", "capital_probe", "capital_finish",
    "president_setup", "president_pfx_key", "president_pfx", "president_pfx_local", "president_probe",
    "president_host", "president_test_order", "president_finish",
    # 永豐期貨雲端開通(Linux 與 Windows 主機,runtime/sinopac_connect.py 隨 1.1.167 出、閘門關著每一步回 NOT_OPEN):本機沒有
    "sinopac_setup", "sinopac_pfx_key", "sinopac_pfx", "sinopac_probe", "sinopac_sim_test", "sinopac_finish",
    # 策略搬家:export 只有雲端有(本機的檔外殼自己讀)
    "strategy_export",
    # 更新雲端主機(runtime/ws_update.py):本機的 workspace 跟著 app 更新
    "workspace_update",
})
# Not in the api's list at all: the desktop's own 統一期貨 connect flow
# (runtime/president_connect.local_dispatch). Only the app's main process sends
# it (shell/daemon.js MAIN_ONLY_COMMANDS); its secrets arrive sealed.
LOCAL_ONLY = frozenset({"president_local", "capital_local",   # 群益: runtime/capital_local.py, same shape
                        "sinopac_local",                      # 永豐: runtime/sinopac_local.py (credentials)
                        "fubon_local",                        # 富邦: runtime/fubon_local.py, same shape
                        "touchance_local",                    # 達錢: runtime/touchance_local.py (quotes only)
                        "hyperliquid_local"})                 # Hyperliquid: runtime/hyperliquid_connect.py (keygen, handover)
UNSIGNED_OK = frozenset({"halt"})

MAX_BYTES = 16 * 1024      # = the api's MAX_BYTES on the way in
TS_WINDOW_S = 120          # a signed command older/newer than this is a replay
ACK_KEEP_S = 24 * 3600     # also the replay memory: an acked id never runs twice
SEALED_ACK_KEEP_S = 60     # an ack carrying a sealed key (hyperliquid_local store): the app reads it within seconds
SECRET_MIN_CHARS = 32
POLL_S = 0.5
STATUS_EVERY_S = 15
ACCOUNT_EVERY_S = 60       # the cloud's account timer cadence
# lib/tw_clock's TAIFEX entry gate checks this machine's clock against the api's Date header,
# sampled off Blave data calls — a desktop without data access makes none, and its gate then
# trusts a clock that may be minutes fast (a pre-open market IOC is queued to the open and sent
# again every round). A sample every 10 min keeps the median of 3 inside SAMPLE_MAX_AGE_S.
CLOCK_EVERY_S = 600
CLOCK_PATH = "/fx_rates"   # public, Redis only, already called by lib/paper_data
CLOCK_VENUES = {"CAPITAL", "PRESIDENT", "FUBON"}
ACCOUNT_TIMEOUT_S = 180
RESTART_DELAY_S = 10       # = manager/start_reconciler.sh's `sleep 10`
CAPITAL_RESTART_EXIT = 76  # = manager/reconciler.py: 群益 9997, a fresh process logs in again
TEST_HANG_ENV = "BLAVE_TEST_HANG_BEFORE_SEND"   # = manager/reconciler.py TEST_HANG_ENV
# Shutdown has to fit between an app's SIGTERM and the SIGKILL that follows it:
# the runner gets SWEEP_BUDGET_S to cancel its own resting orders, the daemon
# waits STOP_GRACE_S for it, then kills.
SWEEP_BUDGET_S = 3
TG_EXIT_S = 1.5  # queued Telegram on the way out; SWEEP_BUDGET_S + this stays under the daemon's STOP_GRACE_S
STOP_GRACE_S = 5
SEEN_KEEP_S = 3600         # replay memory, well past TS_WINDOW_S
LOCK_TAKE_S = 10           # Windows: how long a starting reconciler may wait for its lock
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
RECONCILER_LOCK = os.path.join("state", "local_reconciler.lock")
RECONCILER_PID = os.path.join("state", "local_reconciler.pid")
# One reconciler per exchange account (spec desktop-multi-account-2026-12-17 §4.2): an added account's
# daemon lock and pid file live here, outside its account folder — the lock has to outlive that folder's
# removal for the orphan sweep to find it. The legacy account (and a machine with one) keeps the two above.
RECONCILERS_DIR = os.path.join("state", "local_reconcilers")
ACCOUNT_RE = re.compile(r"^[a-z0-9]{2,20}(__a[0-9]{1,3})?$")   # = manager/reconciler.py's --account check
_SCOPED_RE = re.compile(r"^([a-z0-9]{2,20})__a([0-9]{1,3})$")   # = lib/accounts._SCOPED_RE
ACCOUNT_MISSING_EXIT = 78   # = manager/reconciler.py: several accounts here, none (or a stale plan) for this one
ACCOUNT_REPLAN_S = 60       # = manager/start_reconciler.sh: the plan is re-read this often, and 78 waits this long
ROLLBACK_MISSES = 3         # = start_reconciler.sh: timed plans in a row without the handshake before the accounts stop
REFUSED_WINDOW_S = 600      # a second 78 under the same plan counts as "no handshake" only this soon after the first
# the workspace lib whose reconcilers the desktop runs one per account (lib/accounts.ACCOUNTS_VERSION);
# the Linux cloud's watchdog takes 1 (manager/start_reconciler.sh) — 2 adds what the desktop needs
LOCAL_ACCOUNTS_LIB = 2
ACCOUNTS_MISSING = os.path.join("state", "accounts_runtime_missing")   # = manager/reconciler.ACCOUNT_MISSING_PATH

# Win32 constants for the parent watch (kernel32)
_SYNCHRONIZE = 0x00100000
_INFINITE = 0xFFFFFFFF
_WAIT_OBJECT_0 = 0
_ERROR_INVALID_PARAMETER = 87  # OpenProcess: no such pid
_ERROR_BROKEN_PIPE = 109       # PeekNamedPipe: the write end is closed
PEEK_S = 0.2                   # Windows stdin watch: how often the pipe is peeked


def _nt():
    return os.name == "nt"


def _scoped(account):
    """An added account's id (`binance__a2`); a legacy id is its venue's (`binance`)."""
    return bool(account) and bool(_SCOPED_RE.fullmatch(account))


def reconciler_lock_rel(account=None):
    """The daemon's lock for `account`'s reconciler (workspace-relative): an added account's under
    RECONCILERS_DIR; the legacy account's — with or without --account — and a one-account machine's
    are the one RECONCILER_LOCK, so the two can never run beside each other."""
    return os.path.join(RECONCILERS_DIR, account + ".lock") if _scoped(account) else RECONCILER_LOCK


def reconciler_pid_rel(account=None):
    return os.path.join(RECONCILERS_DIR, account + ".pid") if _scoped(account) else RECONCILER_PID


def account_rel(path, account=None):
    """= lib/accounts.p (the runtime imports no workspace code here): an added account's copy of a
    state/ or manager/ path; the legacy account's and no account's is the path itself."""
    if not _scoped(account):
        return path
    head, rest = path.split(os.sep, 1)
    return os.path.join(head, "accounts", account, rest)


p = account_rel   # the name tests/check_account_paths.py reads as "this account's own copy" (= lib/accounts.p)


def cmdline_accounts(cmdline):
    """The `--account` values on a command line, whole tokens only (`binance__a2` never matches a
    `binance__a21`): Windows hands back one quoted string, POSIX a space-joined one."""
    toks = (cmdline or "").replace('"', " ").split()
    out = []
    for i, t in enumerate(toks):
        if t == "--account":
            out.append(toks[i + 1] if i + 1 < len(toks) else "")
        elif t.startswith("--account="):
            out.append(t.split("=", 1)[1])
    return out


def _lock_fd(fd):
    """Exclusive, non-blocking; OSError when another process holds it. Either
    way the OS releases it when the process ends — no stale-pid case."""
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)


def _release_fd(fd):
    """close(); on Windows unlock byte 0 first (the CRT lock sits at the position
    the fd had when it was taken, and pid writes have moved it since)."""
    if fcntl is None and msvcrt is not None:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    os.close(fd)


def _kernel32():
    import ctypes
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p  # a HANDLE is pointer-sized; the int default truncates it
    k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    return k


def _wait_pid_nt(pid):
    """Blocks until `pid` exits. True = it is gone (or never was there); False =
    it cannot be watched, and only the stdin watch stands. The handle is opened
    while the parent is alive, so the pid cannot be recycled under us."""
    k = _kernel32()
    h = k.OpenProcess(_SYNCHRONIZE, False, pid)
    if not h:
        return k.GetLastError() == _ERROR_INVALID_PARAMETER
    try:
        return k.WaitForSingleObject(h, _INFINITE) == _WAIT_OBJECT_0
    finally:
        k.CloseHandle(h)


def _peek_pipe_nt(fd):
    """Bytes waiting in the pipe behind `fd`, without reading: None = the write
    end is closed, False = it cannot be peeked (not a pipe, or not Windows)."""
    try:
        import _winapi
        avail, _left = _winapi.PeekNamedPipe(msvcrt.get_osfhandle(fd), 0)
    except OSError as e:
        return None if getattr(e, "winerror", None) == _ERROR_BROKEN_PIPE else False
    except (ImportError, AttributeError):
        return False
    return avail


def _wait_parent_gone_nt(ppid, fd=0, wait_pid=None, peek=None):
    """See the module docstring, guarantee 1. Both threads are daemon threads:
    the one still blocked when the other returns is abandoned with the process.

    The stdin side never parks a read on the pipe: the CRT's read() holds that
    fd's lock (and, on a synchronous handle, the file object) for as long as it
    waits, and a native DLL whose init touches stdin then hangs under the loader
    lock — numpy's OpenBLAS did, freezing the reconciler mid-round on its first
    price lookup (0.1.12 Windows e2e). So it peeks, and reads only what is there."""
    why = []
    got = threading.Event()
    peek = peek or _peek_pipe_nt

    def _eof():
        try:
            while True:
                n = peek(fd)
                if n is False:  # not a pipe: a blocking read is the only EOF signal there is
                    while os.read(fd, 4096):
                        pass
                    break
                if n is None:
                    break
                if n:  # the app writes the secret line only; anything else is drained
                    if not os.read(fd, min(n, 4096)):
                        break
                else:
                    time.sleep(PEEK_S)
        except (OSError, ValueError):
            pass
        why.append("parent closed stdin")
        got.set()

    def _proc():
        if (wait_pid or _wait_pid_nt)(ppid):
            why.append("parent process is gone")
            got.set()

    for fn in (_eof, _proc):
        threading.Thread(target=fn, daemon=True, name=f"parent-watch-{fn.__name__}").start()
    got.wait()
    return why[0]


HELD_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]+$")


def _held_code(account, e):
    """The CODE of a `held: <id> <CODE>` the app reads: the error's leading code, or START_FAILED when it has
    none (a spawn or stop failure is an English sentence) — that sentence goes to the log (audit desktop-ma-r2 R-P3-a)."""
    code = str(e).split(":", 1)[0].strip()
    if HELD_CODE_RE.match(code):
        return code
    _log(f"{account}: not started — {type(e).__name__}: {str(e)[:300]}")
    return "START_FAILED"


def _log(msg):
    """Never takes a payload — a command body may hold an exchange key."""
    try:
        print(f"[local_daemon] {msg}", file=sys.stderr, flush=True)
    except (OSError, ValueError):
        # stderr is a pipe to the app: a SIGKILLed app leaves it broken, and a
        # log line that raises would abort the very shutdown it announces
        pass


def _stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _workspace_lib(ws):
    """`python local_daemon.py` puts runtime/ at sys.path[0] and nothing puts the
    workspace there — so a `from lib import …` made outside
    command_listener._in_workspace takes whatever `lib` sys.path finds first.
    On Windows that is pywin32's site-packages/win32/lib (pywin32.pth adds it;
    no __init__.py, so a namespace package), and the binding sticks: a namespace
    package never re-points to a regular package found later, so after that
    `lib.guard` is ModuleNotFoundError for the rest of the process — halt /
    resume / close_all dead (0.1.18, the first such import being
    president_connect's vault read). Done before any sibling module is
    imported; a `lib` already bound somewhere else is dropped so the next import
    resolves here. Returns where `lib` resolves.

    No workspace folder goes on sys.path at all (audit 2026-11-19 M1): this
    process holds the broker passwords, and a name the stdlib and site-packages
    lack (an optional requests dependency, a Windows-only module) would still be
    found there. secret_imports puts a finder first that answers only `lib` and
    `lib.<name>` from <ws>/lib, from source."""
    import importlib.util
    import secret_imports

    want = os.path.join(os.path.abspath(ws), "lib") + os.sep
    bound = sys.modules.get("lib")
    if bound is not None and not os.path.abspath(getattr(bound, "__file__", None) or "").startswith(want):
        _log(f"lib resolved outside the workspace ({getattr(bound, '__file__', None) or 'namespace package'})"
             " — re-resolving")
    secret_imports.install(ws)
    try:
        spec = importlib.util.find_spec("lib")
        origin = os.path.abspath(spec.origin) if spec and spec.origin else ""
    except (ImportError, ValueError):
        origin = ""
    if not origin.startswith(want):
        _log(f"lib still does not resolve to the workspace ({origin or 'nothing'})")
    return origin


def _wait_parent_gone(ppid):
    """Blocks until whoever started us is gone; returns why. stdin EOF alone is
    not enough — any other process holding the pipe's write end keeps it open
    after the parent dies — so the parent pid is polled alongside it."""
    if _nt():
        return _wait_parent_gone_nt(ppid)
    while True:
        if ppid == 1 or os.getppid() != ppid:
            return "parent process is gone"
        try:
            # raw fd, not sys.stdin: a thread parked inside the buffered reader
            # holds its lock and aborts the interpreter at shutdown
            if select.select([0], [], [], 1)[0] and not os.read(0, 4096):
                return "parent closed stdin"
        except (OSError, ValueError):
            return "parent closed stdin"


def sign(secret, body):
    return hmac.new(secret.encode(), body.encode("utf-8"), hashlib.sha256).hexdigest()


def _slide_events(events_mod, evs):
    """No platform acks events here, so events.unsent() would return the OLDEST
    MAX_SEND lines forever and everything newer would never reach the status file
    (the app's timeline and its P1 notifications both read from there). When the
    window is full, ack its older half ourselves: the next build starts from the
    middle, and the hourly rotate() can finally drop what is below the mark.

    Full = truncated, by either cap: the count (MAX_SEND) or the byte cap
    (MAX_SEND_BYTES can cut the window short of MAX_SEND lines) — so ask whether
    the file has anything newer than the window's last line, not how long it is.
    Call this only AFTER the status file was written: acking first would hide the
    older half of a window nobody ever got to read."""
    # < 20 lines cannot be a truncated window (256KB / 8KB per line ≥ 32); it is an
    # event appended between the build and this check — leave it for the next round
    if not isinstance(evs, list) or len(evs) < 20:
        return
    try:
        if evs[-1]["id"] < events_mod._last_id():
            events_mod.save_acked(evs[len(evs) // 2 - 1]["id"])
    except (KeyError, TypeError, IndexError):
        pass


def _write_json_atomic(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with atomic_file.replacing(path, encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)


# This computer's Hyperliquid API wallets about to expire, or expired. The api tells it for a cloud machine from the
# report (openclaw/agent_overview.check_wallet_expiry); this computer's report reaches no such check, so the daemon
# writes the same two events off the same fields, by the same rule. Written once per wallet and stage: a renewal has
# another expiry and starts over.
HL_EXPIRY_TOLD = os.path.join("state", "hl_expiry_told.json")
_DAY_MS = 86_400_000


def _expiry_stage(left_ms):
    if left_ms <= 0:   # an hour's grace: the reader's own look (every 30 minutes) pauses the account first
        return "expired" if left_ms <= -3_600_000 else None
    return "7d" if left_ms <= 7 * _DAY_MS else "31d" if left_ms <= 31 * _DAY_MS else None


def _account_funded(cfg, acct):
    """Any strategy has money on this account; a config that cannot be read counts as yes (= the api's rule)."""
    if not isinstance(cfg, dict):
        return True
    if "__a" in acct:
        rows = cfg.get("allocations")
        cells = [r.get(acct) for r in rows.values() if isinstance(r, dict)] if isinstance(rows, dict) else []
    else:
        rows = cfg.get("amounts") if isinstance(cfg.get("amounts"), dict) else cfg.get("weights")
        routes = cfg.get("exchanges") if isinstance(cfg.get("exchanges"), dict) else {}
        cells = [v for n, v in rows.items() if (routes.get(n) or acct) == acct] if isinstance(rows, dict) else []
    return any(not isinstance(v, bool) and _lib_float(v) > 0 for v in cells)


def _pause_settled(doc, acct, halts, until):
    """Whether "expired" is worth telling: not when the pause for that wallet is on, nor while it may still come — a
    computer opened days later writes a status before the reader has asked Hyperliquid."""
    on = [str(h.get("reason")) for h in halts if isinstance(h, dict) and h.get("halted")]
    if any("[hl_agent_gone]" in r for r in on):
        return False
    venues = (doc.get("account") or {}).get("venues") or {}
    w = (venues.get(acct) or {}).get("api_wallet") or {}
    if w.get("agent_check") in (None, "unknown") or not w.get("checked_at", 0) * 1000 > until:
        return False
    return bool(on) or w["agent_check"] != "gone"


def hl_expiry_events(ws, doc, events_mod, now=None):
    """broker_cert_expiring / broker_cert_expiring_live off one status document. Never raises."""
    try:
        now_ms = (time.time() if now is None else now) * 1000
        hla = doc.get("hl_addresses")
        rows = hla.get("accounts") if isinstance(hla, dict) else None
        trade = [r for r in doc.get("trade_accounts") or [] if isinstance(r, dict)]
        for acct, row in sorted((rows or {}).items()):
            until = row.get("valid_until")
            stage = _expiry_stage(until - now_ms) if type(until) is int and until > 0 else None
            halts = [doc.get("halt")] + [r.get("halt") for r in trade if r.get("id") == acct]
            if not stage or stage == "expired" and not _pause_settled(doc, acct, halts, until):
                continue
            path = os.path.join(ws, HL_EXPIRY_TOLD)
            try:
                told = atomic_file.load_json(path)
                told = told if isinstance(told, dict) else {}
            except (FileNotFoundError, ValueError):
                told = {}
            mine = told.get(acct) if isinstance(told.get(acct), dict) and told[acct].get("until") == until else {}
            stages = [s for s in mine.get("stages") or [] if isinstance(s, str)]
            if stage in stages:
                continue
            # the mark goes down first: with a file that cannot be written it would be told at every status
            _write_json_atomic(path, {**told, acct: {"until": until, "stages": stages + [stage]}})
            live = stage != "31d" and _account_funded(doc.get("config"), acct)
            payload = {"venue": "hyperliquid", "not_after": until, "stage": stage}
            if len(trade) > 1 or "__a" in acct:
                payload["account"] = acct
            if events_mod.append("broker_cert_expiring_live" if live else "broker_cert_expiring", payload) is None:
                _write_json_atomic(path, told)
    except Exception as e:
        _log(f"Hyperliquid wallet expiry not looked at: {type(e).__name__}")


def _lib_float(v):
    """= lib/accounts._float: a bad or non-finite cell (inf, -inf, nan) is 0."""
    try:
        f = float(v or 0)
    except (TypeError, ValueError):
        return 0.0
    return f if math.isfinite(f) else 0.0


def _funded_names(cfg):
    """Strategy names the portfolio config actually puts money on — the cloud's `deployed`
    signal. With `amounts`: lib/accounts.funded's rule, cell for cell (its `_float`, its scoped
    pattern), so a member funded only on an added account counts — copied, not imported: this
    runs every status round and runs no workspace code (tests/check_local_accounts_add pins the
    two equal). A config from before `amounts`: `weights` finite and > 0, as before; 0 is
    "paused, converge to flat", not deployed."""
    if not isinstance(cfg, dict):
        return set()
    alloc = cfg.get("amounts")
    if isinstance(alloc, dict):
        rows = cfg.get("allocations") if isinstance(cfg.get("allocations"), dict) else {}
        out = set()
        for name, v in alloc.items():
            row = rows.get(name)
            cells = [c for a, c in row.items() if _SCOPED_RE.match(str(a))] if isinstance(row, dict) else []
            if _lib_float(v) + sum(_lib_float(c) for c in cells) > 0:
                out.add(name)
        return out
    alloc = cfg.get("weights")
    if not isinstance(alloc, dict):
        return set()
    out = set()
    for name, v in alloc.items():
        if not isinstance(name, str) or not name or isinstance(v, bool):
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(f) and f > 0:
            out.add(name)
    return out


def strategy_kinds(strat_dir, cfg, cache):
    """{folder: {type, market, market_hint, bt, funded}} for the app's strategy telemetry
    (shell/telemetry.js strat_*). type / market / market_hint come from strategy_reporter — the
    rule the cloud report uses — and are None when undecidable (market_hint only when market is); bt = stats.json exists (same test as shell anyBacktest);
    funded = the folder or its STRATEGY_NAME is in _funded_names.

    None (not {}) whenever the answer is not known — strategies dir unreadable, config
    unreadable (`cfg` None, portfolio_reporter's "file there but unreadable"): the app seeds
    its "already seen" set from the first answer it gets, and a wrong {} would make every
    existing strategy look new on the next one. `cache` (folder → entry) keeps this to a stat
    per file per round; stats.json (up to ~1.7MB) is only parsed for a strategy with no
    `# Type:` header, where a Type C backtest is what decides, and only until one written after
    the current strategy.py has been read. A strategy that fails to classify is listed with
    type / market None instead of failing the round."""
    if cfg is None:
        return None
    import strategy_reporter as sr
    try:
        names = sorted(os.listdir(strat_dir))
    except FileNotFoundError:
        cache.clear()
        return {}
    except OSError:
        return None
    funded = _funded_names(cfg)
    out = {}
    for name in names:
        if name.startswith((".", "_")):   # shell main.js stratNames skips the same
            continue
        src_path = os.path.join(strat_dir, name, "strategy.py")
        try:
            st = os.stat(src_path)
        except (OSError, ValueError):
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        try:
            bst = os.stat(os.path.join(strat_dir, name, "stats.json"))
            bsig = (bst.st_mtime_ns, bst.st_size)
        except (OSError, ValueError):
            bsig = None
        sig = (st.st_mtime_ns, st.st_size)
        hit = cache.get(name)
        if hit is None or hit["sig"] != sig or (not hit["settled"] and hit["bsig"] != bsig):
            try:
                with open(src_path, encoding="utf-8", errors="replace") as f:
                    src = f.read()
            except OSError:
                continue
            try:
                needs_stats = sr.strategy_type(src) is None
                portfolio = False
                if needs_stats and bsig is not None:
                    try:
                        stats = atomic_file.load_json(os.path.join(strat_dir, name, "stats.json"),
                                                      encoding="utf-8")
                        portfolio = sr.is_portfolio_stats(stats)
                    except (OSError, ValueError):
                        portfolio = False
                attrs = sr._type_market({"name": name, "code": src, "is_portfolio": portfolio})
                sname = sr.strategy_consts(src).get("STRATEGY_NAME") or name
                txf_daily = sr.txf_daily(src)
            except Exception:   # one pathological file (RecursionError in ast…) must not blank every strategy
                needs_stats, attrs, sname, txf_daily = False, {}, name, None
            # A performance refresh (or an old lib's live tick) rewrites stats.json, but the Type C verdict
            # only follows the code: once a stats.json written after this strategy.py has been read,
            # later rewrites change nothing.
            settled = not needs_stats or (bsig is not None and bsig[0] >= sig[0])
            hit = {"sig": sig, "bsig": bsig, "settled": settled, "sname": sname,
                   "type": attrs.get("type"), "market": attrs.get("market"),
                   "market_hint": attrs.get("market_hint"), "txf_daily": txf_daily}
            cache[name] = hit
        out[name] = {"type": hit["type"], "market": hit["market"], "market_hint": hit.get("market_hint"),
                     "bt": bsig is not None,
                     "funded": name in funded or hit["sname"] in funded}
    for gone in set(cache) - set(out):
        del cache[gone]
    return out


def txf_daily_late(cache, access):
    """The strategies (folder and STRATEGY_NAME) whose TXF daily bars reach this computer the next morning
    now: there is no Blave data, or the strategy asks for the key-free bars itself. For the app's start box.
    `cache`: strategy_kinds'; `access`: command_listener._data_access_flags(), what a live tick reads."""
    late = ("free", "any") if access.get("BLAVE_DATA_ACCESS") == "0" else ("free",)
    return sorted({n for folder, hit in cache.items() if hit.get("txf_daily") in late for n in (folder, hit["sname"])})


class Rejected(Exception):
    """A command file that never reaches dispatch(). The message is a shape,
    never a value from the file."""


def parse_command(raw, stem, secret, now, seen, not_before=0):
    """bytes of one queue file → {id, cmd, args}, or raise Rejected.
    `seen(id)` answers "did this daemon already take this id" — memory, not the
    ack files: those sit where the agent can delete them. `not_before` (daemon
    start) covers the one gap memory has, a replay right after a restart."""
    if len(raw) > MAX_BYTES:
        raise Rejected("payload too large")
    try:
        doc = json.loads(raw.decode("utf-8"))
        body = doc["body"]
        entry = json.loads(body)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Rejected("bad command file")
    if not isinstance(body, str) or not isinstance(entry, dict):
        raise Rejected("bad command file")
    cid, cmd = entry.get("id"), entry.get("cmd")
    if not isinstance(cid, str) or not _ID_RE.fullmatch(cid) or cid != stem:
        raise Rejected("bad id")
    if cmd not in ALLOWED and cmd not in LOCAL_ONLY:
        raise Rejected("unknown command")  # never echoes the value, like the api
    if cmd not in UNSIGNED_OK:
        mac = doc.get("mac")
        if not secret or not isinstance(mac, str) or \
                not hmac.compare_digest(mac, sign(secret, body)):
            raise Rejected("bad signature")
        ts = entry.get("ts")
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) \
                or abs(now - ts) > TS_WINDOW_S or ts < not_before:
            raise Rejected("stale command")
    if seen(cid):
        raise Rejected("duplicate id")
    args = entry.get("args") if isinstance(entry.get("args"), dict) else {}
    return {"id": cid, "cmd": cmd, "args": args}


def _pid_cwd(pid):
    """realpath of a process's cwd, "" when it cannot be read — always on
    Windows (Win32_Process has no cwd; _orphan_pid uses another mark there)."""
    if _nt():
        return ""
    try:
        return os.path.realpath(os.readlink(f"/proc/{int(pid)}/cwd"))
    except (OSError, ValueError):
        pass
    try:  # macOS: no /proc
        out = subprocess.run(["lsof", "-a", "-p", str(int(pid)), "-d", "cwd", "-Fn"],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    for line in out.splitlines():
        if line.startswith("n"):
            return os.path.realpath(line[1:])
    return ""


def _loggable(result):
    """A result as the log may show it: a sealed Hyperliquid key (hyperliquid_local status → store) is never logged
    (audit VK-3); the ack still carries it — it is the app's only way to get it, sealed with this daemon's in-memory
    secret — and that ack is removed after SEALED_ACK_KEEP_S (_prune_sealed_acks), not kept ACK_KEEP_S."""
    if isinstance(result, dict) and "sealed" in result:
        return {**result, "sealed": "<sealed>"}
    return result


def secret_line_all():
    """The reconciler's one stdin line: 統一's keys, 群益's and Hyperliquid's ("hyperliquid" slot) in one JSON
    object (each lib vault picks only its own); "" when none has been handed over."""
    import capital_local
    import hyperliquid_connect
    import president_connect
    d = {}
    for line in (president_connect.secret_line(), capital_local.secret_line(), hyperliquid_connect.secret_line()):
        if line:
            d.update(json.loads(line))
    return json.dumps(d) if d else ""


def _take_president_line():
    """`--president-stdin`: the daemon's first line on our stdin → lib.president_vault,
    before the parent watch starts draining that pipe."""
    line = _read_line_fd0()
    try:
        d = json.loads(line) if line else {}
        from lib import president_vault
        president_vault.use_local_secrets(d if isinstance(d, dict) else {})
    except Exception as e:  # an older lib, a garbled line: 統一 orders fail closed, others go on
        _log(f"president credentials not taken ({type(e).__name__})")
    try:  # the same line carries 群益's two keys (secret_line_all); each vault picks its own
        from lib import capital_vault
        capital_vault.use_local_secrets(d if isinstance(d, dict) else {})
    except Exception as e:
        _log(f"capital credentials not taken ({type(e).__name__})")
    try:  # and Hyperliquid's API wallet keys under "hyperliquid" (spec hyperliquid-trading v12 §3.7)
        from lib import hl_sign
        hl_sign.use_local_secrets(d if isinstance(d, dict) else {})
    except Exception as e:
        _log(f"hyperliquid credentials not taken ({type(e).__name__})")


def _reconciler_env(child_env, environ=os.environ):
    """The reconciler's env builder. The test hang switch (TEST_HANG_ENV) comes only from this
    daemon's own start (the shell's dev launch) and is taken out of it here, so no other child —
    an agent turn included — can carry it; child_env's allowlist drops it for everyone else."""
    test_hang = environ.pop(TEST_HANG_ENV, None)
    if test_hang is None:
        return child_env
    return lambda **kw: child_env(**{TEST_HANG_ENV: test_hang, **kw})


def run_reconciler(script, president_stdin=False, account=None):
    """`--run-reconciler`: manager/reconciler.py, unmodified, in this process —
    plus the two things it lacks for a machine whose supervisor can vanish.

    Parent gone (stdin EOF — the daemon was SIGKILLed, or the app took it down)
    → leave, the same way as on SIGTERM. "App gone = trading stops" has to hold
    for the one process that actually sends orders, not just for the daemon.

    Leaving = cancel our own resting limit orders (chase posts them) within
    SWEEP_BUDGET_S, then exit: an order left on the book would fill while
    nobody is there to see it. Runs on the main thread (signal handler), so no
    new reconcile round starts meanwhile. What the budget does not cover, the
    reconciler's own startup sweep + reap_dead_inflight pick up next start.

    `account` (`--account <id>`): this process's exchange account, in BLAVE_ACCOUNT before the first
    lib import — lib computes some per-account paths at import time (manager/reconciler.py `p`).
    reconciler.py reads the same `--account` off sys.argv itself (runpy leaves it as it is)."""
    import runpy

    if account is not None:
        os.environ["BLAVE_ACCOUNT"] = account
    ws = os.getcwd()
    _workspace_lib(ws)
    if president_stdin:
        _take_president_line()

    def _sweep():
        try:
            from lib.venue_wiring import sweep_orphan_orders
            n = sweep_orphan_orders()
            if n:
                _log(f"cancelled {n} resting order(s) on the way out")
        except Exception as e:
            _log(f"exit sweep skipped: {type(e).__name__}: {e}")

    gone = []  # the parent watch's reason; empty = a SIGTERM somebody sent us

    def _finish(deadline):
        # An order leg in flight finishes first (its lib/portfolio marker clears after the
        # orders.jsonl write); the sweep gets what is left of the one budget. Past it the marker
        # stays, and the next start's reap pauses trading on it.
        ex = sys.modules.get("lib.execute")
        active = getattr(ex, "sync_leg_active", None)
        if callable(active) and callable(getattr(ex, "request_stop", None)):
            ex.request_stop()  # no new leg (already set by _leave on the POSIX path)
            while active() and time.monotonic() < deadline:
                time.sleep(0.05)
        t = threading.Thread(target=_sweep, daemon=True)
        t.start()
        t.join(max(0.0, deadline - time.monotonic()))
        # the reconciler sends Telegram from a thread (manager/reconciler._tg_flush): what is queued gets
        # the little left before the daemon's STOP_GRACE_S kill, then is logged as dropped — os._exit skips atexit
        flush = getattr(sys.modules.get("__main__"), "_tg_flush", None)
        if callable(flush):
            try:
                flush(time.monotonic() + TG_EXIT_S)
            except Exception as e:
                _log(f"notification flush skipped: {type(e).__name__}: {e}")
        os._exit(0)

    def _leave(*_):
        deadline = time.monotonic() + SWEEP_BUDGET_S
        on_main = threading.current_thread() is threading.main_thread()
        if on_main:
            # a second SIGTERM must not re-enter; off the main thread (the
            # Windows watch) signal.signal() raises and nothing can re-enter anyway
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        # The daemon writes its own line before it stops us (ReconcilerSupervisor._note);
        # a SIGTERM with no such line above it came from another process.
        _log(f"{_stamp()} reconciler leaving (pid {os.getpid()}): "
             f"{gone[0] if gone else 'SIGTERM'}")
        ex = sys.modules.get("lib.execute")
        active = getattr(ex, "sync_leg_active", None)
        if callable(active) and callable(getattr(ex, "request_stop", None)):
            ex.request_stop()  # before the handler returns to the leg: no next leg after it
        if on_main and callable(active) and active():
            # the leg runs on this (main) thread: return from the handler so it can finish
            threading.Thread(target=_finish, args=(deadline,), daemon=True, name="leave").start()
            return
        _finish(deadline)

    ppid = os.getppid()

    def _watch_parent():
        gone.append(_wait_parent_gone(ppid))
        if _nt():
            _leave()  # no signal delivery on Windows: the sweep runs right here
        else:
            os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(SWEEP_BUDGET_S + 2)  # main thread wedged in C: leave anyway
        os._exit(0)

    if _nt() and _take_reconciler_lock(ws, account) is None:
        _log("another reconciler holds the lock — not starting a second one")
        os._exit(3)
    signal.signal(signal.SIGTERM, _leave)
    threading.Thread(target=_watch_parent, daemon=True, name="parent-watch").start()
    runpy.run_path(script, run_name="__main__")


_RECONCILER_LOCK_FD = None  # Windows: the reconciler's own hold, kept for the life of the process


def _take_reconciler_lock(ws, account=None):
    """Windows only: no fd inheritance, so the reconciler locks the file itself —
    the one reconciler_lock_rel(account) names, the daemon's for this account.
    The daemon still holds its check-lock for a moment after spawning us, hence
    the retry. The fd on success (also parked in a global), None when someone
    else keeps it past LOCK_TAKE_S."""
    global _RECONCILER_LOCK_FD
    path = os.path.join(ws, reconciler_lock_rel(account))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.time() + LOCK_TAKE_S
    while True:
        try:
            _lock_fd(fd)
            break
        except OSError:
            if time.time() >= deadline:
                os.close(fd)
                return None
            time.sleep(0.1)
    try:
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode())
    except OSError:
        pass  # the pid is for humans; the lock is what counts
    _RECONCILER_LOCK_FD = fd
    return fd


class SingleInstance:
    """flock held for the life of the process — released by the OS on any exit,
    so there is no stale-pid case to reason about. The pid inside is for humans."""

    def __init__(self, path):
        self.path, self.fd = path, None

    def acquire(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            _lock_fd(fd)
        except OSError:
            os.close(fd)
            return False
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode())
        self.fd = fd
        return True


# Windows: what a pid is right now, from the kernel (no PowerShell: tick holds its lock)
_TH32CS_SNAPPROCESS = 0x2
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WIN_STAMP_SLACK_S = 120  # a reconciler writes its stamp within this of starting (imports, lock take)


def _win_proc_info(pid):
    """(parent pid, creation time epoch, image file name lowercased) of a live pid, None when
    any of it cannot be read."""
    import ctypes
    from ctypes import wintypes

    class PE(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.OpenProcess.restype = wintypes.HANDLE
    snap = k.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return None
    ppid = image = None
    try:
        e = PE()
        e.dwSize = ctypes.sizeof(PE)
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.th32ProcessID == pid:
                ppid, image = int(e.th32ParentProcessID), e.szExeFile.lower()
                break
            ok = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    if ppid is None:
        return None
    h = k.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        t = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
            return None
        created = ((t[0].dwHighDateTime << 32) | t[0].dwLowDateTime) / 1e7 - 11644473600
    finally:
        k.CloseHandle(h)
    return ppid, created, image


def _win_is_our_reconciler(pid, launcher_pid, doc, info=None):
    """The stamp's pid is, right now, our launcher's python child that wrote this stamp: its parent
    is the launcher, it was created after the launcher, it is a python image, and the stamp's own
    start time (`at`, written once at its startup) falls just after its creation — a pid the OS
    handed to something else fails at least one. Anything unreadable is False: no kill."""
    try:
        info = info or _win_proc_info
        me, parent = info(pid), info(launcher_pid)
        at = (doc or {}).get("at")
        if not me or not parent or not isinstance(at, (int, float)) or (doc or {}).get("pid") != pid:
            return False
        ppid, created, image = me
        return (ppid == launcher_pid and created >= parent[1] - 1 and image.startswith("python")
                and created - 1 <= at <= created + WIN_STAMP_SLACK_S)
    except Exception:
        return False


class ReconcilerSupervisor:
    """What systemd's Restart=always / start_reconciler.sh are on the cloud box.

    Double-order guard: the reconciler inherits the flock on
    state/local_reconciler.lock (Windows: takes it itself, see the module
    docstring), so the lock lives exactly as long as that process — including
    an orphan left by a SIGKILLed daemon. A new reconciler is never started
    while the lock is held.

    `account`: the exchange account this one runs (`--account <id>` on the
    reconciler's command line; AccountSupervisors keeps one per account). None =
    a machine with one account: no --account, today's argv, lock and pid file."""

    def __init__(self, workspace, child_env, pid_cmdline, child_kw, secret_line=None, account=None):
        self.ws = os.path.realpath(workspace)
        self.account = account
        self._child_env, self._pid_cmdline, self._child_kw = child_env, pid_cmdline, child_kw
        # 統一期貨: the order lib logs in from the reconciler, and its passwords
        # exist only in this process — they go down the stdin pipe as the first line
        self._secret_line = secret_line
        self._idle_lock = threading.Lock()
        self._lock = threading.RLock()
        self._proc = None
        self._wanted = False
        self._respawn_at = None
        self._spawn_fail_noted = None
        self._start_block_noted = None
        self.restarts = 0
        self.last_exit_code = None
        self.last_exit_at = None
        self._lock_path = os.path.join(workspace, reconciler_lock_rel(account))
        self._pid_path = os.path.join(workspace, reconciler_pid_rel(account))
        self.asked_by = None  # the last command dispatched, for the stop reason
        self._hang = hang_watch.Watch(self.ws, account=account)
        self._quiet_start = False   # AccountSupervisors' planned start: not a crash restart
        self.on_account_exit = None  # AccountSupervisors: a 78 exit means "plan the accounts again"

    def _note(self, msg):
        """Into state/reconciler.log, next to the reconciler's own lines: our
        stderr is a pipe the app keeps 2000 characters of, so a reason logged
        only there is gone by the time anyone asks why trading paused."""
        if self.account:
            msg = f"[{self.account}] {msg}"
        _log(msg)
        try:
            atomic_file.append_line(os.path.join(self.ws, "state", "reconciler.log"),
                                    f"[local_daemon] {_stamp()} {msg}\n")
        except OSError:
            pass

    # — the two hooks command_listener calls —
    def restart_reconciler(self, why=None):
        with self._lock:
            self._wanted = False
            self._respawn_at = None
            self._quiet_start = False
            if not self._stop_locked(why or f"restart (last command: {self.asked_by})"):
                raise RuntimeError("a reconciler is still running and could not be stopped")
            self._spawn_locked()
            self._wanted = True
            self._spawn_fail_noted = None

    def stop_reconciler(self, why=None):
        with self._lock:
            self._wanted = False
            self._respawn_at = None
            return self._stop_locked(why or f"stop (last command: {self.asked_by})")

    def child_alive(self):
        """Our own reconciler child is running (an orphan holding the lock is not ours: a start replaces it)."""
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    # manager/reconciler.py ROUND_MARKER_PATH / UPDATE_HOLD_PATH: the round marker is up
    # while a round's synchronous order legs (and their reply wait) run; the hold keeps a
    # new round from starting meanwhile — the same pair manager/update_workspace.py uses
    ROUND_MARKER = os.path.join("state", "execution", "round")
    UPDATE_HOLD = os.path.join("state", "execution", "hold")
    IDLE_WAIT_S = 600

    def respawn_when_idle(self, why, wait_s=None, poll_s=0.5, after=None):
        """respawn_if_running, but never between an order leg and its reply (a 統一
        market order waits up to 15 s for it, and the fill would go unrecorded):
        hold new rounds, wait for the round marker to clear, then respawn. Runs on
        its own thread — the caller (a command handler) must not block the queue.
        `after` (統一 / 群益 login_pending): waits while it is true as well — the new
        password is confirmed by one login first, never by the reconciler's beside it."""
        def _run():
            with self._idle_lock:
                hold = os.path.join(self.ws, account_rel(self.UPDATE_HOLD, self.account))
                marker = os.path.join(self.ws, account_rel(self.ROUND_MARKER, self.account))
                try:
                    os.makedirs(os.path.dirname(hold), exist_ok=True)
                    with open(hold, "w") as f:
                        f.write(str(os.getpid()))
                except OSError:
                    hold = None
                try:
                    deadline = time.time() + (self.IDLE_WAIT_S if wait_s is None else wait_s)
                    while (os.path.exists(marker) or (after is not None and after())) and time.time() < deadline:
                        time.sleep(poll_s)
                    self.respawn_if_running(why)
                finally:
                    if hold:
                        try:
                            os.remove(hold)
                        except OSError:
                            pass
        t = threading.Thread(target=_run, daemon=True, name="reconciler-respawn")
        t.start()
        return t

    def respawn_if_running(self, why):
        """A running reconciler got its stdin line at spawn: new credentials need a new one."""
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                return
            if self._stop_locked(why):
                self._spawn_locked()

    def reap_orphan(self):
        """Daemon start: a reconciler nobody supervises must not keep trading.
        True when nothing holds the lock afterwards."""
        with self._lock:
            fd = self._free_lock()
            if fd is None:
                _log("a reconciler from a previous daemon is still running and could not be stopped")
                return False
            _release_fd(fd)
            return True

    def info(self):
        """`running` is about the workspace, not about our own child: a
        reconciler we do not own still trades."""
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            pid, orphan = (self._proc.pid if running else None), False
            if not running:
                fd = self._try_lock()
                if fd is None:
                    running = orphan = True
                    pid = self._orphan_pid()
                else:
                    _release_fd(fd)
            return {"wanted": self._wanted, "running": running, "orphan": orphan,
                    "pid": pid,
                    "restarts": self.restarts, "last_exit_code": self.last_exit_code,
                    "last_exit_at": self.last_exit_at}

    def idle_for_sure(self):
        """No reconciler process for this workspace, and none about to be
        spawned by us: not wanted (no crash respawn pending), no live child, our
        lock and reconciler.py's singleton both free (an orphan or a hand-run
        one holds one of them). Under our lock, so no spawn races it — the
        reconciler.pid probe never meets a child of ours mid-start (which would
        exit 75 and count as a restart here)."""
        import command_listener as cl
        with self._lock:
            if self._wanted or (self._proc is not None and self._proc.poll() is None):
                return False
            fd = self._try_lock()
            if fd is None:
                return False
            _release_fd(fd)
            return cl.lock_file_free(os.path.join(self.ws, account_rel(cl.RECONCILER_SINGLETON, self.account)))

    def tick(self):
        """Crash recovery; called about once a second. A failed spawn can leave
        _proc None while still wanted, so None means "retry", never "nothing to
        do" — or the reconciler stays down for good with nobody told."""
        with self._lock:
            if not self._wanted:
                return
            if self._proc is not None and self._proc.poll() is None:
                self._hang_check_locked(self._proc)
                return  # running — or a child we gave up on, not dead yet: never start beside it
            if self._respawn_at is None:
                self._respawn_at = time.time() + RESTART_DELAY_S
                if self._proc is None:
                    self._note(f"reconciler wanted but not running — starting in {RESTART_DELAY_S}s")
                    return
                self.last_exit_code = self._proc.returncode
                self.last_exit_at = int(time.time())
                if self.last_exit_code == ACCOUNT_MISSING_EXIT and self.on_account_exit is not None:
                    # the machine's accounts changed under it (an account added to a one-account
                    # machine): AccountSupervisors plans again at once; this one waits like the cloud's
                    self._respawn_at = time.time() + ACCOUNT_REPLAN_S
                    self._note(f"reconciler (pid {self._proc.pid}) exited (code {ACCOUNT_MISSING_EXIT}: "
                               f"the exchange accounts changed) — planning the accounts again")
                    self.on_account_exit(self)
                    return
                self._note(f"reconciler (pid {self._proc.pid}) exited (code "
                           f"{self.last_exit_code}) without this daemon stopping it — "
                           f"restarting in {RESTART_DELAY_S}s"
                           + (" (76 = 群益 asked for an API restart after five failed logins, 9997)"
                              if self.last_exit_code == CAPITAL_RESTART_EXIT else ""))
                return
            if time.time() < self._respawn_at:
                return
            self._respawn_at = None
            try:
                p = self._spawn_locked(confirm=False)
            except Exception as e:
                self._respawn_failed(e)
                return
            if p is None:
                self._respawned()
                return
        # Windows: the child takes the lock itself, which a CPU-starved box can stretch
        # to LOCK_TAKE_S and past. Probe under the lock, wait outside it, so a stop
        # (or the status loop) is never stuck behind a slow child.
        deadline = time.time() + LOCK_TAKE_S + 2
        while True:
            with self._lock:
                if self._proc is not p:
                    return  # stopped or replaced meanwhile — whoever did that owns the state now
                held = self._child_lock_state(p)
                if held is True:
                    self._started_locked()
                    self._respawned()
                    return
                if held is None:
                    self._respawn_failed(RuntimeError("reconciler exited before taking its lock"))
                    return
                if time.time() >= deadline:
                    self._give_up_child(p)
                    # stays _proc: tick waits for it to be dead before the next try
                    self._respawn_failed(RuntimeError("reconciler did not take its lock — stopped"))
                    return
            time.sleep(0.2)

    def _hang_check_locked(self, p):
        """Under self._lock with _wanted and p alive: a child whose progress stamp has not moved
        for hang_watch.HANG_STALL_S is killed; the exit branch of tick respawns it. Never while
        respawn_when_idle holds its lock (it is stopping the child itself) or a hold is fresh."""
        if self._idle_lock.locked() or self._hang.left_alone(p):
            return
        # Windows: p is the venv launcher, the reconciler its child (stamp ppid == p.pid)
        stall = self._hang.stall(p.pid, via_parent=_nt(), key=p)
        real = self._hang.target
        if stall is None or stall < hang_watch.HANG_STALL_S:
            return
        import command_listener as cl
        state = os.path.join(self.ws, "state", *(("accounts", self.account) if _scoped(self.account) else ()))
        if cl.update_hold_fresh(state):
            return
        if real != p.pid and not _win_is_our_reconciler(real, p.pid, hang_watch.stamp_doc(self.ws, self.account)):
            # the stamp names a process we cannot prove is our launcher's child: never kill it
            self._note(f"reconciler pid {real} from the progress stamp could not be confirmed as this "
                       f"daemon's reconciler — not killed")
            self._hang.handled(p, "skip")
            return

        def _trip():
            if self.account:   # that account's own pause (one already on keeps its source and reason)
                return cl._trip_account_halt(self.account, hang_watch.HALT_REASON, hang_watch.HALT_SOURCE, keep=True)
            from lib import guard
            if os.path.exists(guard.HALT_PATH):  # a pause already on (the user's) keeps its source and reason
                return False
            guard.trip_halt(hang_watch.HALT_REASON, hang_watch.HALT_SOURCE)
            return True

        def _audit(event, **kw):
            from lib import guard
            guard.audit(event, **kw)

        def _kill(_pid):
            if real != p.pid:
                os.kill(real, signal.SIGTERM)  # Windows: TerminateProcess on the confirmed reconciler
            self._give_up_child(p)  # then the launcher, so tick sees the exit and respawns
        done = hang_watch.act(self.ws, real, _kill, lambda: cl._in_workspace(_trip), self._note,
                              now=self._hang.clock(), audit=lambda e, **kw: cl._in_workspace(_audit, e, **kw),
                              account=self.account)
        self._hang.handled(p, done)

    def start_soon(self):
        """A planned start (AccountSupervisors): on the next tick, not counted as a crash restart."""
        with self._lock:
            self._wanted, self._respawn_at, self._quiet_start = True, time.time(), True

    def _respawned(self):
        if self._quiet_start:
            self._quiet_start = False
        else:
            self.restarts += 1
        if self._spawn_fail_noted:
            self._note(f"reconciler started (pid {self._proc.pid}) after failed tries")
        self._spawn_fail_noted = None

    def _respawn_failed(self, e):
        msg = f"{type(e).__name__}: {e}"
        _log(f"reconciler restart failed: {msg}")
        # once per reason: a CPU-starved machine can fail this every 10 s for minutes
        if msg != self._spawn_fail_noted and str(e) != self._start_block_noted:
            self._note(f"reconciler restart failed: {msg} — retrying every {RESTART_DELAY_S}s")
        self._spawn_fail_noted = msg
        self._respawn_at = time.time() + RESTART_DELAY_S

    def _try_lock(self):
        os.makedirs(os.path.dirname(self._lock_path), exist_ok=True)
        fd = os.open(self._lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            _lock_fd(fd)
            return fd
        except OSError:
            os.close(fd)
            return None

    def _wait_lock(self, seconds):
        deadline = time.time() + seconds
        while True:
            fd = self._try_lock()
            if fd is not None or time.time() >= deadline:
                return fd
            time.sleep(0.2)

    def _orphan_pid(self):
        """The pid on file, only if that process really is a reconciler — after
        a reboot the number belongs to whatever got it next."""
        try:
            with open(self._pid_path) as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            return None
        cmdline = self._pid_cmdline(pid)
        if pid <= 0 or "reconciler.py" not in cmdline or not self._account_on(cmdline):
            return None
        if _nt():
            # no cwd to read: "started by this install's daemon" stands in for
            # "this workspace" — a desktop install has exactly one of each
            return pid if os.path.abspath(__file__) in cmdline else None
        return pid if _pid_cwd(pid) == self.ws else None  # someone else's workspace

    def _account_on(self, cmdline):
        """The 4th mark (spec §4.2): the account on the command line is the one this pid file is
        for. An added account's: exactly its id. The legacy one's: no --account (a one-account
        machine's) or a legacy id (a machine with several starts the legacy account with its own) —
        never an added account's. A pid the OS handed to another account's reconciler fails here."""
        found = cmdline_accounts(cmdline)
        if self.account:   # an added account's, or a named legacy one's (the one plan names it): itself, or none
            return found == [self.account] or (not found and not _scoped(self.account))
        # no account (a one-account machine, the startup sweep): any legacy id — the legacy lock is shared by them
        return not found or (len(found) == 1 and bool(ACCOUNT_RE.fullmatch(found[0])) and not _scoped(found[0]))

    def _free_lock(self):
        """fd holding the lock once nothing else does, else None."""
        fd = self._try_lock()
        if fd is not None:
            return fd
        pid = self._orphan_pid()
        if pid is None:
            return None
        self._note(f"stopping a reconciler left by a previous daemon (pid {pid})")
        # Windows: SIGTERM here is TerminateProcess already and SIGKILL does not exist
        steps = [(signal.SIGTERM, STOP_GRACE_S)]
        if hasattr(signal, "SIGKILL"):
            steps.append((signal.SIGKILL, 3))
        for sig, wait in steps:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
            fd = self._wait_lock(wait)
            if fd is not None:
                return fd
        return None

    def _stop_locked(self, why):
        p = self._proc
        if p is not None and p.poll() is None:
            self._note(f"stopping the reconciler (pid {p.pid}): {why}")
            if _nt():
                # terminate() would be TerminateProcess, skipping the exit
                # sweep: EOF on its stdin is the only graceful way in
                if p.stdin:
                    p.stdin.close()
            else:
                p.terminate()
            try:
                p.wait(STOP_GRACE_S)
            except subprocess.TimeoutExpired:
                p.kill()
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    return False
        if p is not None and p.stdin:
            p.stdin.close()
        self._proc = None
        fd = self._free_lock()  # ours is gone; this is about anyone else's
        if fd is None:
            return False
        _release_fd(fd)
        return True

    def _spawn_locked(self, confirm=True):
        """Starts one. confirm=False on Windows hands back the child before it
        holds its lock — the caller confirms it (tick); None = started."""
        import command_listener as cl
        # a rolled-back lib/ must not trade a switch it ignores — this account's own (a crypto one never holds)
        block = cl._contracts_start_block(self.account) if self.account else cl._contracts_start_block()
        if block:
            if self._start_block_noted != block:  # once per reason, not every respawn try
                self._start_block_noted = block
                self._note(f"reconciler not started: {block}")
            raise RuntimeError(block)
        self._start_block_noted = None
        fd = self._free_lock()
        if fd is None:
            raise RuntimeError("another reconciler holds the lock — not starting a second one")
        try:
            log_path = os.path.join(self.ws, "state", "reconciler.log")
            try:
                if os.path.getsize(log_path) > 5 * 1024 * 1024:
                    os.replace(log_path, log_path + ".1")
            except OSError:
                pass
            with atomic_file.open_append(log_path) as logf:
                # Through run_reconciler below, holding a pipe we never write
                # to: its EOF is how the reconciler learns this daemon is gone,
                # SIGKILL included.
                line = self._secret_line() if self._secret_line else None
                self._proc = subprocess.Popen(
                    [sys.executable, os.path.abspath(__file__), "--run-reconciler",
                     os.path.join("manager", "reconciler.py")]
                    + (["--president-stdin"] if line is not None else [])
                    + (["--account", self.account] if self.account else []),
                    cwd=self.ws, env=self._child_env(**({"BLAVE_PRESIDENT_LOCAL": "1"} if line is not None else {})),
                    stdout=logf, stderr=logf,
                    **self._child_kw(stdin=subprocess.PIPE,
                                     **({} if _nt() else {"pass_fds": (fd,)})))
            if line is not None:
                try:  # one line, then the pipe stays open — its EOF still means "daemon gone"
                    self._proc.stdin.write(((line or "{}") + "\n").encode("utf-8"))
                    self._proc.stdin.flush()
                except OSError:
                    pass
        finally:
            _release_fd(fd)  # POSIX: the child's copy keeps the lock; Windows: the child takes it now
        if _nt():
            if not confirm:
                return self._proc
            self._confirm_child_lock()
        self._started_locked()
        return None

    def _started_locked(self):
        os.makedirs(os.path.dirname(self._pid_path), exist_ok=True)
        with atomic_file.replacing(self._pid_path) as f:
            f.write(str(self._proc.pid))
        _log(f"{f'[{self.account}] ' if self.account else ''}reconciler started (pid {self._proc.pid})")

    def _child_lock_state(self, p):
        """Windows: True once the lock is held (by anyone: orphans were reaped
        just before, so that is the child), None when the child is gone, False
        while neither."""
        if p.poll() is not None:
            return None
        fd = self._try_lock()
        if fd is None:
            return True
        _release_fd(fd)
        return False

    def _give_up_child(self, p):
        # EOF first: should the interpreter under the venv launcher ever outlive
        # TerminateProcess (its job object failing), EOF is what makes it leave
        if p.stdin:
            try:
                p.stdin.close()
            except OSError:
                pass
        p.kill()

    def _confirm_child_lock(self):
        """restart_reconciler's start (the user waits on that ack anyway): wait
        for _child_lock_state under the lock. A child that never takes it is
        stopped and reported; _proc is cleared only once it is dead."""
        deadline = time.time() + LOCK_TAKE_S + 2
        p = self._proc
        while time.time() < deadline:
            held = self._child_lock_state(p)
            if held is None:
                self._proc = None
                raise RuntimeError("reconciler exited before taking its lock")
            if held:
                return
            time.sleep(0.2)
        self._give_up_child(p)
        try:
            p.wait(3)
            self._proc = None
        except subprocess.TimeoutExpired:
            pass
        raise RuntimeError("reconciler did not take its lock — stopped")


def _lib_accounts_version(ws):
    """lib/accounts.ACCOUNTS_VERSION as the file on disk says — what a reconciler started now loads
    (= portfolio_reporter._ws_lib_accounts_version); 0 when unreadable or absent."""
    try:
        m = re.search(rb"^ACCOUNTS_VERSION = ([0-9]+)", atomic_file.read_bytes(os.path.join(ws, "lib", "accounts.py")), re.M)
    except OSError:
        return 0
    return int(m.group(1)) if m else 0


def handshake(cl, ws, acc):
    """The desktop's accounts handshake (spec desktop-multi-account §4.2): this runtime takes accounts
    (ACCOUNTS_CAPS) and the workspace lib is LOCAL_ACCOUNTS_LIB or newer — the lower of the file (what a
    reconciler started now loads) and the module this daemon loaded (what multi_account / unrunnable /
    owner_of answer with): the app copies lib/ in only before the daemon starts (shell syncOfficialOnUpdate),
    so the two differ only after a hand edit — then the older one decides. One answer for the plan, the
    report's caps and the add-account gate."""
    if acc is None:
        return False
    lib_version = min(_lib_accounts_version(ws), getattr(acc, "ACCOUNTS_VERSION", 0) or 0)
    return getattr(cl, "ACCOUNTS_CAPS", 0) >= 1 and lib_version >= LOCAL_ACCOUNTS_LIB


def local_plan(cl, ws):
    """manager/start_reconciler.sh's plan() for the desktop: (mode, run, off).
      ("single", [None], [])        one account (or a lib from before accounts): today's one reconciler
      ("accounts", [ids], [skipped]) the handshake holds — this runtime takes accounts (ACCOUNTS_CAPS)
                                    and the workspace lib is LOCAL_ACCOUNTS_LIB or newer — one per account,
                                    minus lib's unrunnable (a hand edit of .env past the listener)
      ("legacy", [bare], [added])   no handshake: the original account only, with its own --account
    Raises when lib/accounts cannot answer (the caller keeps its last plan) — .env unreadable included:
    lib reads that as "no keys", which would stop every account's reconciler — and manager/accounts.json there but
    unreadable (lib/accounts.check_listed; a lib without it reads that file as "no accounts listed", as before)."""
    try:
        atomic_file.read_bytes(os.path.join(ws, ".env"))
    except FileNotFoundError:
        pass
    except OSError as e:
        raise RuntimeError(f".env unreadable ({type(e).__name__})") from None
    acc = cl._accounts_lib()
    check = getattr(acc, "check_listed", None)
    if check is not None:
        cl._in_workspace(check)   # raises on an unreadable accounts.json: the caller keeps its last plan
    if acc is None or not cl._in_workspace(acc.multi_account):
        return ("single", [None], [])

    def bound():
        rows = acc.accounts()
        return sorted(a for a, r in rows.items()
                      if r.get("bound") and not (hasattr(acc, "asleep") and acc.asleep(a)))
    ids = cl._in_workspace(bound)
    unrunnable = getattr(acc, "unrunnable", None)
    if handshake(cl, ws, acc):
        skip = list(cl._in_workspace(unrunnable, ids)) if unrunnable else []
        return ("accounts", [a for a in ids if a not in skip], skip)
    bare = [a for a in ids if not _scoped(a)]
    # two bare ids share every legacy path: only the one accounts.json or the manifest names runs (= the cloud's)
    drop = list(cl._in_workspace(unrunnable, bare)) if unrunnable else []
    return ("legacy", [a for a in bare if a not in drop], [a for a in ids if _scoped(a)])


def owner_secret_line(account, owner_of):
    """The stdin line for `account`'s reconciler on a machine with several: 統一's and 群益's keys only
    to the account that owns that broker (lib/accounts.owner_of), "" when it owns one whose keys were
    not handed over; None when it owns neither — then no line and no --president-stdin at all, its
    stdin is only the daemon-alive pipe. A one-account machine keeps secret_line_all."""
    import capital_local
    import hyperliquid_connect
    import president_connect
    d, owner = {}, False
    import venue_traits
    for venue, mod in ((venue_traits.PRESIDENT, president_connect), (venue_traits.CAPITAL, capital_local)):
        if owner_of(venue) != account:
            continue
        owner = True
        line = mod.secret_line()
        if line:
            d.update(json.loads(line))
    if _venue_of(account) == "hyperliquid":   # each Hyperliquid account gets its own API wallet key only
        owner = True
        line = hyperliquid_connect.secret_line(account)
        if line:
            d.update(json.loads(line))
    if not owner:
        return None
    return json.dumps(d) if d else ""


def _venue_of(account):
    m = _SCOPED_RE.fullmatch(account or "")
    return m.group(1) if m else account


def _tw_futures_venues():
    """The venues whose reconcilers trade 台指期 (the contract switch and its rollover): the TW brokers and paper."""
    import venue_traits
    return {venue_traits.CAPITAL, venue_traits.PRESIDENT, venue_traits.SINOPAC, venue_traits.FUBON, "paper"}


class AccountSupervisors:
    """One ReconcilerSupervisor per exchange account (spec desktop-multi-account-2026-12-17 §4.2) —
    what manager/start_reconciler.sh's run_accounts is on the Linux cloud, planned by local_plan every
    ACCOUNT_REPLAN_S, after every command and at once when a reconciler exits 78.

    A machine with one account has exactly one supervisor, for no account: today's argv, env, lock,
    pid file and stdin line. command_listener._LOCAL_HOST and reconciler_presence.LOCAL_HOST point
    here: stop_reconciler / restart_reconciler with no account act on every one (the machine's stop
    and start), with an account on that one only; info() is the legacy account's.

    Starting is the machine's: nothing is started until restart_reconciler(), and stop_reconciler()
    with no account keeps every account stopped through later plans. An account stopped on its own
    (its unbind) stays stopped until it leaves the plan or is restarted by name."""

    ROUND_MARKER = ReconcilerSupervisor.ROUND_MARKER

    def __init__(self, workspace, child_env, pid_cmdline, child_kw, secret_line=None, plan=None,
                 owner_of=None, trip_account_halt=None, takes=None):
        self.ws = os.path.realpath(workspace)
        self._takes_fn = takes
        self._args = (workspace, child_env, pid_cmdline, child_kw)
        self._secret_line = secret_line
        self._plan_fn = plan
        self._owner_of = owner_of
        self._trip_account_halt = trip_account_halt
        self._lock = threading.RLock()
        self._wanted = False
        self._held = set()
        self._asked_by = None
        self.plan = ("single", [None], [])
        self._sups = {None: self._make(None)}
        self._next_plan_at = 0.0
        self._replan = threading.Event()
        self._raw_plan = self.plan    # local_plan's last answer, before _forced_legacy
        self._refused_plan = None   # the raw plan a 78 came under; a second 78 under the same one = no handshake
        self._refused_at = 0.0
        self._forced_legacy = False
        self._legacy_misses = 0
        self._plan_fail_noted = None
        self._planned = False   # local_plan has answered once since the daemon started

    def _make(self, account):
        if account is None:
            line = self._secret_line
        else:
            owner = self._owner_of

            def line():
                return owner_secret_line(account, owner) if owner else None
        sup = ReconcilerSupervisor(*self._args, secret_line=line, account=account)
        sup.on_account_exit = self._account_exit
        sup.asked_by = self._asked_by
        return sup

    @property
    def asked_by(self):
        return self._asked_by

    @asked_by.setter
    def asked_by(self, value):
        self._asked_by = value
        for sup in list(self._sups.values()):
            sup.asked_by = value

    def _key(self, account):
        """The supervisor key for `account`: on a one-account machine its legacy id is the one
        supervisor for no account (same lock and pid file — a second one would take it for an orphan)."""
        return None if (account not in self._sups and not _scoped(account) and None in self._sups) else account

    def multi(self):
        return self.plan[0] != "single"

    def takes_accounts(self):
        """The handshake holds now (handshake()): an account may be added here, and the report says so (caps)."""
        try:
            return bool(self._takes_fn and self._takes_fn())
        except Exception as e:
            _log(f"accounts handshake not read ({type(e).__name__})")
            return False

    def _legacy_key(self):
        keys = list(self._sups)
        if None in keys:
            return None
        bare = sorted(k for k in keys if not _scoped(k))
        return bare[0] if bare else (sorted(keys)[0] if keys else None)

    # — planning —
    def _account_exit(self, sup):
        """A reconciler exited 78 (tick, under that supervisor's lock): plan again now. Under the
        plan the last 78 came under, the plan is not what the reconciler sees: the legacy account
        alone, as without the handshake (spec §4.2)."""
        now = time.time()
        if self._refused_plan == self._raw_plan and now - self._refused_at <= REFUSED_WINDOW_S:
            self._forced_legacy = True
        self._refused_plan, self._refused_at = self._raw_plan, now
        self._replan.set()

    def _compute(self, timed=False):
        try:
            got = self._plan_fn()
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            if msg != self._plan_fail_noted:
                self._plan_fail_noted = msg
                _log(f"could not tell this machine's exchange accounts ({msg}) — keeping the last plan")
            if not self._planned:
                # no last plan yet (the daemon just started): the default one-reconciler plan would be a guess — a
                # reconciler for no account on a machine whose accounts.json is broken (code-auditor int025 P3-A).
                # Nothing runs until a plan is read (restart_reconciler says why)
                return ("single", [], [])
            return self.plan
        self._planned = True
        self._plan_fail_noted = None
        if got[0] == "legacy" and self.plan[0] == "accounts":
            # no handshake where it held: counted on ROLLBACK_MISSES timed plans in a row (ACCOUNT_REPLAN_S
            # apart, = the cloud's) — a plan a command ack or a 78 asked for never counts, so a burst of
            # commands is not a rollback; the legacy plan pauses every added account
            if timed:
                self._legacy_misses += 1
            if self._legacy_misses < ROLLBACK_MISSES:
                return self.plan
        else:
            self._legacy_misses = 0
        if got != self._raw_plan:
            self._forced_legacy = False   # the accounts changed: a new plan gets its own chance
        self._raw_plan = got
        if self._forced_legacy and got[0] == "accounts":
            got = ("legacy", [a for a in got[1] if not _scoped(a)], [a for a in got[1] + got[2] if _scoped(a)])
        return got

    def kick_plan(self):
        self._replan.set()

    def replan(self, timed=False):
        """Plan now. Only the timed one moves the next timed one (ACCOUNT_REPLAN_S on): commands coming
        faster than that must not keep the rollback count from ever being taken (audit N1)."""
        with self._lock:
            self._replan.clear()
            if timed:
                self._next_plan_at = time.time() + ACCOUNT_REPLAN_S
            self._apply(self._compute(timed))

    def _apply(self, plan):
        mode, run, off = plan
        self.plan = plan
        self._mark(mode, off)
        if mode == "legacy" and self._trip_account_halt is not None:
            for acct in off:   # not running here, and an agent script is held as well (= the cloud's)
                try:
                    self._trip_account_halt(acct)
                except Exception as e:
                    _log(f"{acct}: its pause not written ({type(e).__name__})")
        want = list(run)
        # one account ↔ several: the original account's reconciler changes its key (None = the one for no account). It
        # runs on when it ran and stays stopped when it did not — `_wanted` is only the whole machine's start
        bare = [k for k in want if k is None or not _scoped(k)]
        runs_on = len(bare) == 1 and bare[0] not in self._sups and any(
            s._wanted for k, s in self._sups.items() if (k is None) != (bare[0] is None) and (k is None or not _scoped(k)))
        self._held &= set(want)
        for key in [k for k in self._sups if k not in want]:
            sup = self._sups[key]
            if sup.stop_reconciler(f"no longer planned ({mode})"):
                del self._sups[key]
            else:
                _log(f"[{key}] reconciler not confirmed stopped — kept under watch")
        for key in want:
            if key in self._sups:
                continue
            sup = self._sups[key] = self._make(key)
            if key not in self._held and (self._wanted or runs_on and key == bare[0]):
                sup.start_soon()

    def _mark(self, mode, off):
        """state/accounts_runtime_missing, the planner's reasons (= the cloud watchdog's): `runtime`
        without the handshake, `venue` for an account lib's unrunnable skips; gone when every account
        runs. Written only when it changes — the reporter sends one P1 per content. A one-account
        machine leaves it to its reconciler (`unset`)."""
        path = os.path.join(self.ws, ACCOUNTS_MISSING)
        if mode == "single":
            return
        if mode == "accounts" and not off:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError as e:
                _log(f"accounts_runtime_missing not cleared ({type(e).__name__})")
            return
        body = json.dumps({"reason": "runtime" if mode == "legacy" else "venue", "accounts": list(off)})
        try:
            if atomic_file.read_bytes(path) == body.encode("utf-8"):
                return
        except OSError:
            pass
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with atomic_file.replacing(path, encoding="utf-8") as f:
                f.write(body)
        except OSError as e:
            _log(f"accounts_runtime_missing not written ({type(e).__name__})")

    # — the hooks command_listener calls —
    def trading(self, account):
        """This account's reconciler runs, or is wanted and about to (a crash respawn)."""
        with self._lock:
            sup = self._sups.get(self._key(account))
            return sup is not None and (sup._wanted or sup.child_alive())

    def restart_reconciler(self, why=None, account=None):
        with self._lock:
            if account is not None:
                sup = self._sups.get(self._key(account))
                if sup is None:
                    raise RuntimeError(f"{account}: no reconciler is planned for this account")
                self._held.discard(account)
                if self.multi() and sup.child_alive():   # already trading: not cut mid-round
                    sup._wanted = True
                    return []
                try:
                    sup.restart_reconciler(why)
                except Exception as e:   # the app's 「啟動下單」 on one account reads `held: <id> <CODE>` (command_listener)
                    if not self.multi():
                        raise
                    return [(account, _held_code(account, e))]
                return []
            self._wanted = True
            self._held.clear()
            self._replan.clear()
            self._apply(self._compute())
            if not self._sups:
                self._wanted = False   # a refused start leaves the machine stopped, as before it
                raise RuntimeError("no exchange account here can be started — which one is the original account "
                                   "could not be told (manager/accounts.json)")
            several = len(self._sups) > 1
            errors, alive = [], False
            for key, sup in list(self._sups.items()):
                if several and sup.child_alive():
                    # several accounts: one already trading is left as it is (a restart mid-round cuts an order in
                    # flight) — only the ones not running are started (audit desktop-ma-r2 P2-1)
                    sup._wanted = True
                    alive = True
                    continue
                try:
                    sup.restart_reconciler(why)
                    alive = True
                except Exception as e:   # the others still start
                    errors.append((key, e))
            if errors and not (several and alive):
                raise errors[0][1]
            # some started, some held: the start is accepted and says which account did not start and why
            return [(key, _held_code(key, e)) for key, e in errors]

    def stop_reconciler(self, why=None, account=None):
        """True once every reconciler asked for is confirmed stopped. Several stop at the same time:
        the app gives the daemon 9 s in all (shell/daemon.js), one STOP_GRACE_S each would not fit."""
        with self._lock:
            if account is not None:
                self._held.add(account)
                sup = self._sups.get(self._key(account))
                if sup is not None:
                    return sup.stop_reconciler(why)
                sup = self._make(account)   # unplanned: its lock is still checked
                if not _scoped(account):
                    # the legacy lock is every legacy id's: held by another one's reconciler is not this one
                    # running — only a holder whose command line names this account is stopped
                    fd = sup._try_lock()
                    if fd is not None:
                        _release_fd(fd)
                        return True
                    if sup._orphan_pid() is None:
                        return True
                return sup.stop_reconciler(why)
            self._wanted = False
            sups = list(self._sups.values())
        if len(sups) == 1:
            return sups[0].stop_reconciler(why)
        done = [False] * len(sups)

        def _stop(i, sup):
            try:
                done[i] = sup.stop_reconciler(why)
            except Exception as e:
                _log(f"reconciler stop failed: {type(e).__name__}: {e}")
        threads = [threading.Thread(target=_stop, args=(i, s), daemon=True, name="reconciler-stop")
                   for i, s in enumerate(sups)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return all(done)

    def respawn_when_idle(self, why, venue=None, account=None, after=None):
        """New 統一 / 群益 credentials: only the reconciler of the account that owns `venue` takes them, once `after`
        (their login_pending) is false. A Hyperliquid key: `account`'s own reconciler; account None with no venue =
        every one (a restart's handover)."""
        kw = {"after": after} if after is not None else {}
        with self._lock:
            if not self.multi():
                return self._sups[None].respawn_when_idle(why, **kw) if None in self._sups else None
            if venue is None and account is None:
                sups = list(self._sups.values())
            else:
                owner = account or (self._owner_of(venue) if (venue and self._owner_of) else None)
                sups = [self._sups[owner]] if owner in self._sups else []
        for sup in sups:
            sup.respawn_when_idle(why, **kw)
        return None

    def reap_orphan(self):
        """Daemon start: the legacy pid file and every one under RECONCILERS_DIR — not only accounts still
        bound: an unbound account's reconciler must not keep trading either."""
        ok = self._make(None).reap_orphan()
        try:
            names = sorted(os.listdir(os.path.join(self.ws, RECONCILERS_DIR)))
        except OSError:
            names = []
        for n in names:
            acct = n[:-len(".pid")] if n.endswith(".pid") else None
            if acct and _scoped(acct):
                ok = self._make(acct).reap_orphan() and ok
        return ok

    def info(self):
        """The legacy account's — what an app before multi-account reads as the machine's. No legacy
        account planned (only added ones): every one's summed, so `running` / `wanted` still mean "any"."""
        with self._lock:
            key = self._legacy_key()
            sups = dict(self._sups)
        if key is None or not _scoped(key):
            sup = sups.get(key)
            return sup.info() if sup is not None else ReconcilerSupervisor(*self._args).info()
        infos = [s.info() for s in sups.values()]
        return {"wanted": any(i["wanted"] for i in infos), "running": any(i["running"] for i in infos),
                "orphan": any(i["orphan"] for i in infos), "pid": None,
                "restarts": max(i["restarts"] for i in infos), "last_exit_code": None, "last_exit_at": None}

    def tw_accounts(self):
        """The planned accounts that trade 台指期 (their reconcilers answer the contract-switch and rollover
        questions); None on a one-account machine (the legacy view, as before)."""
        with self._lock:
            if not self.multi():
                return None
            return sorted(k for k in self._sups if k and _venue_of(k) in _tw_futures_venues())

    def account_files(self, account):
        """(heartbeat, last_reconcile.json, state dir) of `account`'s reconciler, absolute."""
        return (os.path.join(self.ws, p(os.path.join("state", "heartbeat", "reconciler"), account)),
                os.path.join(self.ws, p(os.path.join("manager", "last_reconcile.json"), account)),
                os.path.join(self.ws, "state", *(("accounts", account) if _scoped(account) else ())))

    def infos(self):
        with self._lock:
            sups = dict(self._sups)
        return {k: s.info() for k, s in sups.items() if k is not None}

    def idle_for_sure(self, account=None):
        """No account given: every one idle (the machine's question). An account: only its reconciler."""
        with self._lock:
            if account is not None:
                sups = [self._sups.get(self._key(account)) or self._make(account)]
            else:
                sups = list(self._sups.values()) or [self._make(None)]   # none planned: the legacy lock still counts
        return all(s.idle_for_sure() for s in sups)

    def tick(self):
        timed = time.time() >= self._next_plan_at
        if timed or self._replan.is_set():
            self.replan(timed=timed)
        with self._lock:
            sups = list(self._sups.values())
        for sup in sups:
            sup.tick()

    def round_paths(self):
        """(last_reconcile.json, round marker) of every planned account, for the daemon's round watch."""
        with self._lock:
            keys = list(self._sups)
        return {k: (os.path.join(self.ws, p(os.path.join("manager", "last_reconcile.json"), k)),
                    os.path.join(self.ws, account_rel(self.ROUND_MARKER, k))) for k in keys}


class Daemon:
    def __init__(self, workspace, secret):
        self.ws = workspace
        self.secret = secret
        self.state = os.path.join(workspace, "state")
        self.in_dir = os.path.join(self.state, "local_cmd", "in")
        self.ack_dir = os.path.join(self.state, "local_cmd", "ack")
        self.status_path = os.path.join(self.state, "local_status.json")
        self.started_at = int(time.time())
        self.sched_restarts = 0
        self.stop = threading.Event()
        self.stop_why = None
        self.dirty = threading.Event()
        self.account_kick = threading.Event()
        self._status_lock = threading.Lock()
        self._kinds_cache = {}   # strategy_kinds(): folder -> classified entry
        self._seen = {}     # id -> taken at; the replay memory (see parse_command)
        self._ignored = set()  # non-regular entries in in/ we could not remove
        self._reconcile_seen = None  # {account: (snapshot mtime, round marker up)} at the last _reconcile_watch

        import command_listener as cl
        import events
        import portfolio_reporter
        self.cl, self.events, self.reporter = cl, events, portfolio_reporter
        import president_connect
        import capital_local
        import sinopac_local
        import fubon_local
        import touchance_local
        self.pc, self.capl, self.spl, self.tcl = president_connect, capital_local, sinopac_local, touchance_local
        self.fbl = fubon_local
        self.sup = AccountSupervisors(
            workspace, _reconciler_env(cl._local_child_env), cl._pid_cmdline, cl._child_kw,
            secret_line=secret_line_all, plan=lambda: local_plan(cl, self.ws), owner_of=self._owner_of,
            takes=lambda: handshake(cl, self.ws, cl._accounts_lib()),
            trip_account_halt=lambda acct: cl._trip_account_halt(
                acct, "this computer's app does not run several exchange accounts yet; this account is "
                      "stopped until the app and the workspace are updated", "reconciler", keep=True))
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "VERSION")) as f:
                self.version = f.read().strip()
        except OSError:
            self.version = None

    def _owner_of(self, venue):
        """lib/accounts.owner_of (a TW broker's account); its bare id with a lib that predates it."""
        acc = self.cl._accounts_lib()
        fn = getattr(acc, "owner_of", None)
        return self.cl._in_workspace(fn, venue) if fn else venue

    # — acks —
    def _ack_path(self, cid):
        return os.path.join(self.ack_dir, f"{cid}.json")

    def write_ack(self, cmd_id, cmd, ok, result=None, error=None):
        """Drop-in for command_listener._send_ack (same signature, same shape)."""
        doc = {"id": cmd_id, "cmd": cmd, "ok": bool(ok), "ts": int(time.time())}
        doc["result" if ok else "error"] = result if ok else error
        if ok and isinstance(result, dict) and "sealed" in result:
            if not hasattr(self, "_sealed_acks"):
                self._sealed_acks = {}
            self._sealed_acks[cmd_id] = time.time()
        try:
            _write_json_atomic(self._ack_path(cmd_id), doc)
        except (OSError, TypeError, ValueError) as e:
            _log(f"ack write failed: {type(e).__name__}")

    def _prune_acks(self):
        cutoff = time.time() - ACK_KEEP_S
        try:
            for name in os.listdir(self.ack_dir):
                p = os.path.join(self.ack_dir, name)
                if os.path.getmtime(p) < cutoff:
                    os.remove(p)
        except OSError:
            pass

    def _drop_stale_sealed_acks(self):
        """Daemon start: an ack left by the last run that still carries a sealed key goes (its app read it, or it
        never will — the key it seals opens only with the last run's secret)."""
        try:
            names = [n for n in os.listdir(self.ack_dir) if n.endswith(".json")]
        except OSError:
            return
        for n in names:
            p = os.path.join(self.ack_dir, n)
            try:
                doc = atomic_file.load_json(p, encoding="utf-8")
            except (OSError, ValueError):
                continue
            if isinstance(doc, dict) and isinstance(doc.get("result"), dict) and "sealed" in doc["result"]:
                try:
                    os.remove(p)
                except OSError:
                    pass

    def _prune_sealed_acks(self, now=None):
        """Acks that carry a sealed key go after SEALED_ACK_KEEP_S (the replay memory is _seen, not the file)."""
        now = time.time() if now is None else now
        for cid, at in list(getattr(self, "_sealed_acks", {}).items()):
            if now - at >= SEALED_ACK_KEEP_S:
                try:
                    os.remove(self._ack_path(cid))
                except FileNotFoundError:
                    pass
                except OSError:
                    continue
                self._sealed_acks.pop(cid, None)

    # — command loop —
    def _pending(self):
        try:
            names = [n for n in os.listdir(self.in_dir) if n.endswith(".json")]
        except OSError:
            return []
        paths = [os.path.join(self.in_dir, n) for n in names]

        def _mt(p):
            try:
                return os.path.getmtime(p)
            except OSError:
                return 0
        return sorted(paths, key=lambda p: (_mt(p), p))

    def _read_command_file(self, path):
        """bytes of a REGULAR file, else None. in/ is writable by anything the
        user runs: a FIFO there would park a plain open() forever (and with it
        `halt`), a directory named x.json would be retried twice a second."""
        try:
            # both flags are POSIX-only; Windows has no FIFOs to park on
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
        except OSError:
            fd = None
        try:
            if fd is not None and stat.S_ISREG(os.fstat(fd).st_mode):
                return os.read(fd, MAX_BYTES + 1)
        except OSError:
            return None
        finally:
            if fd is not None:
                os.close(fd)
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                os.rmdir(path)
            else:
                os.remove(path)
        except OSError:
            if path not in self._ignored:
                self._ignored.add(path)
                _log("ignoring a non-file entry in the command queue")
        return None

    def _reject(self, stem, why):
        """Failure ack for a file that never reached dispatch — never over an
        ack that is already there (O_EXCL): a junk file named after a finished
        command must not turn its success into a failure."""
        _log(f"rejected a command file: {why}")
        if not _ID_RE.fullmatch(stem):
            return
        doc = {"id": stem, "cmd": None, "ok": False, "ts": int(time.time()),
               "error": f"Rejected: {why}"}
        try:
            fd = os.open(self._ack_path(stem), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError:
            return
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)

    def handle_file(self, path):
        if path in self._ignored:
            return
        stem = os.path.basename(path)[:-len(".json")]
        raw = self._read_command_file(path)
        if raw is None:
            return
        # Removed BEFORE dispatch, like the cloud's BLPOP: a crash mid-command
        # must not replay it on the next start — the user presses again.
        try:
            os.remove(path)
        except OSError as e:
            _log(f"could not remove a command file ({type(e).__name__}) — not running it")
            return
        now = time.time()
        for k in [k for k, t in self._seen.items() if now - t > SEEN_KEEP_S]:
            del self._seen[k]
        try:
            command = parse_command(raw, stem, self.secret, now, self._seen.__contains__,
                                    not_before=self.started_at - 1)
        except Rejected as e:
            self._reject(stem, str(e))
            return
        self._seen[command["id"]] = now  # before dispatch: covers deferred commands too
        cid, cmd = command["id"], command["cmd"]
        cl = self.cl
        self.sup.asked_by = f"{cmd} {cid}"
        try:
            result = cl.dispatch(command)
            if isinstance(result, cl.Deferred):
                _log(f"{cmd} {cid} deferred")
                threading.Thread(target=cl._run_deferred, args=(cid, cmd, result),
                                 daemon=True, name="command-deferred").start()
                return
            _log(f"{cmd} {cid} ok: {_loggable(result)}")
            self.write_ack(cid, cmd, True, result, None)
        except Exception as e:
            err = f"{type(e).__name__}: {e}"  # handlers raise shapes, not contents
            _log(f"{cmd} {cid} FAILED: {err}")
            self.write_ack(cid, cmd, False, None, err)
        finally:
            self.dirty.set()
            self.account_kick.set()
            self.sup.kick_plan()   # an account added or removed starts or stops its reconciler at once

    # — the scheduler thread's supervisor (spec data-sources-scripts §8.1, audit M6) —
    SCHED_RESTART_S = 60
    SCHED_RESTART_MAX_S = 600

    def _keep_alive(self, fn):
        """Runs fn (the scheduler loop) and brings it back when it ends or raises: a job file the agent
        can write must not stop every strategy tick until the app restarts. 60 s between restarts,
        doubling to 10 minutes while it keeps dying (a run of at least 10 minutes resets it). The count
        goes into the status file's daemon block for the app's error report."""
        delay, first = self.SCHED_RESTART_S, True
        while not self.stop.is_set():
            began = time.time()
            try:
                fn() if first else fn(restart=True)
                _log(f"{fn.__name__} returned — restarting in {delay}s")
            except Exception as e:
                _log(f"{fn.__name__} died: {type(e).__name__}: {e} — restarting in {delay}s")
            first = False
            self.sched_restarts += 1
            self.dirty.set()
            if time.time() - began >= self.SCHED_RESTART_MAX_S:
                delay = self.SCHED_RESTART_S
            if self.stop.wait(delay):
                return
            delay = min(delay * 2, self.SCHED_RESTART_MAX_S)

    # — status —
    def write_status(self):
        with self._status_lock:
            began = time.time()
            try:
                doc = self.reporter.build_report()
            except Exception as e:
                _log(f"status build failed: {type(e).__name__}: {e}")
                doc = {"error": f"{type(e).__name__}"}
            try:
                doc["strategy_kinds"] = strategy_kinds(
                    os.path.join(self.ws, "strategies"), doc.get("config"), self._kinds_cache)
            except Exception as e:   # telemetry input only: never costs the status file
                _log(f"strategy kinds failed: {type(e).__name__}: {e}")
                doc["strategy_kinds"] = None
            doc["strategy_kinds_at"] = int(began)   # not older than this: the config and the folders were read after it
            try:
                doc["txf_daily_late"] = txf_daily_late(self._kinds_cache, self.cl._data_access_flags())
            except Exception as e:
                _log(f"late TXF daily strategies not listed: {type(e).__name__}: {e}")
            doc["daemon"] = {
                "pid": os.getpid(), "started_at": self.started_at,
                "heartbeat_at": int(time.time()), "version": self.version,
                "signed": bool(self.secret), "reconciler": self.sup.info(),
                "scheduler_restarts": self.sched_restarts,
            }
            if self.sup.multi():   # one per account; "reconciler" above stays the legacy account's
                doc["daemon"]["reconcilers"] = self.sup.infos()
                doc["daemon"]["restart_account"] = True   # restart_reconciler {account} starts that one only (the app sends it then)
            doc["daemon"]["add_brokers"] = sorted(self.cl._ADD_PAUSED)   # a TW broker added beside others waits for its own start: the app lists these alone
            try:
                doc["daemon"]["reports"] = self.cl.report_activity()
            except Exception as e:   # absent = the app's scheduled update treats it as a report due
                _log(f"report activity failed: {type(e).__name__}: {e}")
            try:   # the 06:00 scheduled update waits out a close-all and an optimise; absent = none
                doc["daemon"]["flattening"] = self.cl.flatten_running()
                doc["daemon"]["optimizing"] = self.cl.optimize_running()
            except Exception as e:
                _log(f"long job state failed: {type(e).__name__}: {e}")
            doc["president_local"] = self.pc.local_info()
            doc["capital_local"] = self.capl.local_info()
            doc["sinopac_local"] = self.spl.local_info()
            doc["fubon_local"] = self.fbl.local_info()
            doc["touchance_local"] = self.tcl.local_info()
            try:
                _write_json_atomic(self.status_path, doc)
            except (OSError, TypeError, ValueError) as e:
                _log(f"status write failed: {type(e).__name__}")
            else:
                _slide_events(self.events, doc.get("events"))
                hl_expiry_events(self.ws, doc, self.events)   # in the next status, STATUS_EVERY_S from now

    def _status_loop(self):
        """Rebuild every STATUS_EVERY_S and at once on `dirty` — a command's ack
        (handle_file), the account read, a reconcile round's end
        (_reconcile_watch), a listener push. `dirty` is cleared BEFORE the
        build: triggers landing mid-build coalesce into one more rebuild right
        after it — never a queue, never a cooldown the page has to sit out."""
        last_rotate = time.time()
        while not self.stop.is_set():
            self.dirty.clear()
            self.write_status()
            self.dirty.wait(timeout=STATUS_EVERY_S)
            if time.time() - last_rotate > 3600:
                last_rotate = time.time()
                self.events.rotate()  # nothing acks locally; this is the 2MB cap only

    def _account_loop(self):
        """The cloud's once-a-minute account timer, plus an early read whenever
        a command ran or an order was logged — so the page shows a fill within
        seconds instead of at the next minute."""
        reader = os.path.join(os.path.dirname(os.path.abspath(__file__)), "account_reader.py")
        orders = os.path.join(self.ws, "manager", "orders.jsonl")
        last_run, seen = 0.0, None
        while not self.stop.is_set():
            try:
                mtime = os.path.getmtime(orders)
            except OSError:
                mtime = None
            due = time.time() - last_run >= ACCOUNT_EVERY_S or mtime != seen \
                or self.account_kick.is_set()
            if due and self.cl._bound_venue():
                seen, last_run = mtime, time.time()
                self.account_kick.clear()
                try:
                    subprocess.run([sys.executable, reader], cwd=self.ws,
                                   env=self.cl._local_child_env(),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=ACCOUNT_TIMEOUT_S, **self.cl._child_kw())
                except (OSError, subprocess.SubprocessError) as e:
                    _log(f"account read failed: {type(e).__name__}")
                self.dirty.set()
            self.stop.wait(2)

    def _clock_loop(self):
        """clock_sample every CLOCK_EVERY_S while a TW futures broker is bound."""
        while not self.stop.is_set():
            try:
                with open(os.path.join(self.ws, ".env"), encoding="utf-8") as f:
                    bound = CLOCK_VENUES & set(self.cl._venue_cred_ids(f.read().splitlines()))
            except (OSError, AttributeError):
                bound = set()
            if bound:
                clock_sample(self.ws)
            self.stop.wait(CLOCK_EVERY_S)

    def _reconcile_watch(self):
        """A reconcile round ended — read off disk, the reconciler being its own
        process: the snapshot it writes (lib/portfolio) has a new mtime, or the
        round marker went away (a round that raised writes no snapshot but may
        have tripped HALT, which the page must show as soon). The first look
        only records; a round shorter than one poll still shows in the snapshot."""
        now = {}
        for key, (snap_path, marker_path) in self.sup.round_paths().items():   # every account's own
            try:
                snap = os.path.getmtime(snap_path)
            except OSError:
                snap = None
            now[key] = (snap, os.path.exists(marker_path))
        seen, self._reconcile_seen = self._reconcile_seen, now
        if seen is not None and any(k in seen and (v[0] != seen[k][0] or (seen[k][1] and not v[1]))
                                    for k, v in now.items()):
            self.dirty.set()

    def _supervise_loop(self):
        while not self.stop.is_set():
            self.sup.tick()
            try:
                self.pc.local_tick()
            except Exception as e:
                _log(f"president tick failed: {type(e).__name__}")
            try:
                self.capl.local_tick()
            except Exception as e:
                _log(f"capital tick failed: {type(e).__name__}")
            try:
                self.spl.local_tick()
            except Exception as e:
                _log(f"sinopac tick failed: {type(e).__name__}")
            try:
                self.fbl.local_tick()
            except Exception as e:
                _log(f"fubon tick failed: {type(e).__name__}")
            try:
                self.tcl.local_tick()
            except Exception as e:
                _log(f"touchance tick failed: {type(e).__name__}")
            self._reconcile_watch()
            self.stop.wait(1)

    def _watch_parent(self):
        """The app that started us is gone. With no app there is no stop button
        and nobody to confirm anything, so trading stops with it — through the
        same stop event SIGTERM sets, so the reconciler is stopped and the last
        status written either way."""
        why = _wait_parent_gone(self._ppid)
        time.sleep(0.2)  # a dying parent's pipes close a moment before we are re-parented
        if why == "parent process is gone" or os.getppid() != self._ppid:  # Windows never re-parents
            # nobody reads our stderr any more; anything still printing to it
            # (command_listener does) must not raise mid-shutdown
            try:
                fd = os.open(os.devnull, os.O_WRONLY)
                os.dup2(fd, 2)
                os.close(fd)
            except OSError:
                pass
        _log(f"{why} — shutting down")
        self.stop_why = why
        self.stop.set()

    def run(self, watch_parent):
        cl = self.cl
        for d in (self.in_dir, self.ack_dir):
            os.makedirs(d, exist_ok=True)
        self.sup.reap_orphan()
        cl._LOCAL_HOST = self.sup
        cl.LOCAL_ACCOUNTS_READY = True   # one supervisor per account is here (spec §4.3: the add-account gate reads it)
        import reconciler_presence  # the reporter's presence check reads the host from here
        reconciler_presence.LOCAL_HOST = self.sup
        try:   # = web_bridge on the Linux cloud: the report's caps.accounts names this runtime (spec §4.3)
            self.reporter.write_runtime_caps(getattr(cl, "ACCOUNTS_CAPS", 0))
        except Exception as e:
            _log(f"runtime_caps.json not written ({type(e).__name__})")
        # Real-money Binance opens for THIS process only. Every `credentials`
        # command that reaches it is HMAC-signed by the app, and the app's main
        # process runs its own permission check first for the UX
        # (shell/binance_link.js) — the one that decides is the writer's,
        # command_listener._binance_bind_check, which runs in every mode.
        # command_listener.LOCAL_OPEN_VENUES itself stays paper-only, so the
        # chat bind (lib/venue.bind, running in the agent's process) still
        # cannot bind a real exchange on the desktop — that is a product rule
        # (a key pasted in chat stays in the chat history), not a gap in the
        # permission check. That writer's rate-limit cooldown is module state
        # and this daemon imports it, so a desktop user pressing 連接 again is
        # held off the wire by the same window the cloud path uses — on top of
        # binance_link.js's own lock in the app process.
        # OKX / BingX / Gate.io / Bybit / StockCoin: command_listener._local_real_key_gate
        # (the venue's own signed account read, plus the key's withdrawal
        # permission where the venue exposes it) decides, before any write.
        # 統一期貨: only through president_local's cert step
        # (president_connect.local_bind_gate) — the chat bind still cannot.
        # Bitget: only once its real-account run passed (venue_traits verified_modes) — the
        # shell's connect screen and trusted set follow the same cell. Bitunix: the same gate
        # (venue_traits bitunix verified_modes; the shell lists it once its connect screen opens). CoinW, KuCoin: the same.
        # 永豐: only through sinopac_local's bind (sinopac_service.bind_gate); 富邦 through fubon_local's
        cl.LOCAL_OPEN_VENUES = frozenset(cl.LOCAL_OPEN_VENUES
                                         | {"BINANCE", "OKX", "BINGX", "GATEIO", "BYBIT", "STOCKCOIN", "PRESIDENT", "CAPITAL"}
                                         | ({"BITGET"} if cl.venue_traits.verified_modes("bitget") else set())
                                         | ({"BITUNIX"} if cl.venue_traits.verified_modes("bitunix") else set())
                                         | ({"COINW"} if cl.venue_traits.verified_modes("coinw") else set())
                                         | ({"KUCOIN"} if cl.venue_traits.verified_modes("kucoin") else set())
                                         | ({"HYPERLIQUID"} if cl.venue_traits.verified_modes("hyperliquid") else set())
                                         | ({"SINOPAC"} if "futures" in cl.venue_traits.verified_modes(cl.venue_traits.SINOPAC)
                                            else set())
                                         | ({"FUBON"} if cl.venue_traits.readable(cl.venue_traits.FUBON) else set()))
        self.pc.set_seal_key(self.secret)
        self.pc._LOCAL["on_secrets"] = lambda: self.sup.respawn_when_idle(
            "統一期貨 credentials handed over", venue=cl.venue_traits.PRESIDENT, after=self.pc.login_pending)
        self.pc._LOCAL["on_ready"] = self.account_kick.set
        self.pc._LOCAL["worker"].reap_orphan(cl._pid_cmdline)
        # 群益: only through capital_local's bind step (capital_local.local_bind_gate)
        self.capl.set_seal_key(self.secret)
        self.capl._LOCAL["on_secrets"] = lambda: self.sup.respawn_when_idle(
            "群益 credentials handed over", venue=cl.venue_traits.CAPITAL, after=self.capl.login_pending)
        self.capl._LOCAL["on_ready"] = self.account_kick.set
        self.capl._LOCAL["worker"].reap_orphan(cl._pid_cmdline)
        # 永豐: wanted by its own rule (sinopac_service.wanted + the app's handover), started from the
        # supervise loop; its credentials reach only the worker (sinopac_local)
        self.spl.set_seal_key(self.secret)
        self.spl.reap_orphan(cl._pid_cmdline)
        # 富邦: the same (fubon_service.wanted, fubon_local)
        self.fbl.set_seal_key(self.secret)
        self.fbl.reap_orphan(cl._pid_cmdline)
        # Hyperliquid: keys made here and handed to the app sealed (hyperliquid_local); a new key respawns the
        # reconciler of the account it belongs to (all of them after a restart's handover)
        import hyperliquid_connect
        hyperliquid_connect.set_seal_key(self.secret)
        hyperliquid_connect._LOCAL["on_secrets"] = lambda account: self.sup.respawn_when_idle(
            "Hyperliquid key handed over", account=account)
        hyperliquid_connect.start()
        # 達錢: quotes only, no credentials; a connected computer gets its worker back at every start
        self.tcl.reap_orphan(cl._pid_cmdline)
        try:
            self.tcl.resume()
        except Exception as e:
            _log(f"touchance resume failed: {type(e).__name__}")
        try:
            self.capl.startup_sweep()
        except Exception as e:
            _log(f"capital log sweep failed: {type(e).__name__}")
        # a connect step the last daemon died in: ended now, before the first report the app reads (永豐's in its reap_orphan)
        for mod in (self.pc, self.capl):
            try:
                mod.sweep_at_start()
            except Exception as e:
                _log(f"{mod.__name__} interrupted step not swept: {type(e).__name__}")
        cl._send_ack = self.write_ack  # the transport swap, ack side
        cl._ON_APPLIED = cl._ON_PROGRESS = self.dirty.set
        cl._resume_mgmt_watch()
        cl._resume_restore_watch()
        cl._resume_perf_refresh()
        cl._resume_auto_backtest()
        loops = [self._status_loop, self._account_loop, self._supervise_loop, self._clock_loop]
        if watch_parent:
            self._ppid = os.getppid()
            loops.append(self._watch_parent)
        for fn in loops:
            threading.Thread(target=fn, daemon=True, name=fn.__name__).start()
        # the strategy ticks, the reports and the collection scripts all live on this one thread: watched
        threading.Thread(target=self._keep_alive, args=(cl._scheduler_loop,), daemon=True,
                         name="_scheduler_loop").start()
        _log(f"started (pid {os.getpid()}, signed={bool(self.secret)})")
        self._drop_stale_sealed_acks()
        last_beat = last_prune = 0.0
        while not self.stop.is_set():
            now = time.time()
            if now - last_beat >= 5:
                last_beat = now
                cl._beat()
            if now - last_prune >= 600:
                last_prune = now
                self._prune_acks()
            self._prune_sealed_acks(now)
            for path in self._pending():
                self.handle_file(path)
            try:
                # on this thread, like the commands: its unbind swaps the cwd as dispatch does
                cl.unbind_after_close_tick()
            except Exception as e:
                _log(f"close_then_unbind tick failed: {type(e).__name__}: {e}")
            self.stop.wait(POLL_S)
        _log("stopping")
        try:
            self.pc.local_shutdown()
        except Exception as e:
            _log(f"president worker not stopped ({type(e).__name__})")
        try:
            self.capl.local_shutdown()
        except Exception as e:
            _log(f"capital worker not stopped ({type(e).__name__})")
        try:
            self.spl.local_shutdown()
        except Exception as e:
            _log(f"sinopac worker not stopped ({type(e).__name__})")
        try:
            self.fbl.local_shutdown()
        except Exception as e:
            _log(f"fubon worker not stopped ({type(e).__name__})")
        try:
            self.tcl.local_shutdown()
        except Exception as e:
            _log(f"touchance worker not stopped ({type(e).__name__})")
        if not self.sup.stop_reconciler(
                f"the daemon is shutting down ({self.stop_why or 'SIGTERM / SIGINT'})"):
            _log("reconciler not confirmed stopped")
        self.write_status()


def _link_current(base):
    """<base>/current = this runtime dir — the cloud layout lib/events,
    lib/venue and two handlers resolve the runtime through. A real directory
    there is someone else's and is left alone; a link is re-pointed every start
    (a moved .app leaves it dangling)."""
    here = os.path.dirname(os.path.abspath(__file__))
    link = os.path.join(base, "current")
    # On a cloud box `current` IS a symlink (the updater swaps releases through
    # it) — main() refuses to run there at all, so by here a link is ours.
    if os.path.lexists(link) and not _is_link(link):
        return
    try:
        if _is_link(link) and os.path.realpath(link) == os.path.realpath(here):
            return
        if _nt():
            # a junction is a directory entry: rename cannot replace one, so the
            # old one is dropped (rmdir removes the point, never its target)
            if _is_link(link):
                os.rmdir(link)
            _make_junction(here, link)
            return
        tmp = f"{link}.{os.getpid()}.tmp"
        os.symlink(here, tmp)
        os.replace(tmp, link)
    except OSError as e:
        _log(f"could not link {link}: {type(e).__name__}")


def _is_link(path):
    """Symlink, or on Windows a junction — the link type that needs no
    privilege there (os.path.islink is False for junctions since 3.8)."""
    if os.path.islink(path):
        return True
    return _nt() and os.path.isjunction(path)


def _make_junction(target, path):
    import _winapi
    _winapi.CreateJunction(target, path)


def clock_sample(ws):
    """One lib/tw_clock skew sample off the api's Date header, into this workspace's
    state/clock_skew.json. tw_clock is loaded by path into a private module with its skew file
    made absolute (this thread must not depend on the cwd). False when nothing was sampled."""
    path = os.path.join(ws, "lib", "tw_clock.py")
    if not os.path.isfile(path):
        return False
    try:
        import requests
        import secret_imports
        tc = secret_imports.load_source("_daemon_tw_clock", path)  # from source, never a planted __pycache__ entry
        tc.SKEW_PATH = os.path.join(ws, "state", "clock_skew.json")
        base = os.environ.get("BLAVE_API_BASE", "https://api.blave.org")
        t0 = time.time()
        r = requests.get(base + CLOCK_PATH, timeout=tc.SAMPLE_MAX_RTT_S)
        tc.note_reply(r, t0, time.time())
        return True
    except Exception as e:
        _log(f"clock sample failed: {type(e).__name__}")
        return False


def _read_line_fd0():
    """First line of stdin, byte by byte off the raw fd — nothing may be left in
    a Python-side buffer, or _watch_parent's EOF read would race it."""
    out = bytearray()
    while len(out) < 4096:
        b = os.read(0, 1)
        if not b or b == b"\n":
            break
        out += b
    return out.decode("utf-8", "replace").strip()


def _reconciler_argv(rest):
    """`<script> [--president-stdin] [--account <id>]` — the one shape _spawn_locked writes — as
    (script, president_stdin, account); None for anything else, an id ACCOUNT_RE refuses included."""
    if not rest or not rest[0] or rest[0].startswith("--"):
        return None
    script, rest = rest[0], rest[1:]
    president = rest[:1] == ["--president-stdin"]
    rest = rest[1:] if president else rest
    account = None
    if rest[:1] == ["--account"] and len(rest) == 2 and ACCOUNT_RE.fullmatch(rest[1]):
        account, rest = rest[1], []
    return None if rest else (script, president, account)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if fcntl is None and msvcrt is None:
        _log("needs fcntl (POSIX) or msvcrt (Windows) for the workspace lock")
        return 2
    if argv[:1] == ["--run-reconciler"]:
        parsed = _reconciler_argv(argv[1:])
        if parsed is None:   # never on to the daemon's own start below
            _log("usage: --run-reconciler <script> [--president-stdin] [--account <id>]")
            return 2
        run_reconciler(*parsed)
        return 0
    # The app sets the switch; this file never does. Started by hand or by a
    # cloud unit without it, the daemon must not re-point <base>/current or
    # take over a machine that systemd already runs.
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        _log("BLAVE_AGENT_LOCAL=1 is not set — this is not a desktop install, not starting")
        return 2
    base = os.environ.get("BLAVE_AGENT_BASE") or ""
    ws = os.environ.get("BLAVE_AGENT_WORKSPACE") or ""
    # no /opt/blave-agent fallback here: a desktop daemon pointed at nothing
    # must not go looking for a workspace on its own
    if not (os.path.isabs(base) and os.path.isabs(ws) and os.path.isdir(ws)):
        _log("BLAVE_AGENT_BASE / BLAVE_AGENT_WORKSPACE must be absolute, existing paths")
        return 2
    if os.path.exists(os.path.join(base, "control")):
        _log("<base>/control exists — this is a cloud machine, not starting")
        return 2
    secret = ""
    if "--secret-stdin" in argv:
        secret = _read_line_fd0()
        if len(secret) < SECRET_MIN_CHARS:
            _log(f"secret on stdin must be at least {SECRET_MIN_CHARS} characters")
            return 2
    single = SingleInstance(os.path.join(ws, "state", "local_daemon.lock"))
    if not single.acquire():
        _log("another local daemon already owns this workspace — exiting")
        return 3
    os.chdir(ws)
    _workspace_lib(ws)  # before Daemon() imports command_listener / president_connect
    atomic_file.sweep_runtime_temps(ws, os.environ.get("BLAVE_AGENT_STATE") or os.path.join(base, "state"))
    _link_current(base)
    daemon = Daemon(ws, secret)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: daemon.stop.set())
    daemon.run(watch_parent="--secret-stdin" in argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
