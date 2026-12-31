"""Update a cloud workspace from a verified official clone, in one run.

    python3 /tmp/oc-config/manager/update_workspace.py plan  --clone /tmp/oc-config \
        --workspace /opt/blave-agent/workspace --expect-head <sha>
    python3 /tmp/oc-config/manager/update_workspace.py apply --clone /tmp/oc-config \
        --workspace /opt/blave-agent/workspace --expect-head <sha> \
        [--allow lib/data.py,manager/x.py] [--restart-ok] [--wait-busy 600]

references/updating.md §2 and references/cloud-handoff.md (Updating the cloud
machine) as code, so an update is two commands instead of dozens. It is run
FROM the clone (it refuses to run from anywhere else): the clone is the verified
official content, the workspace is not. It prints one JSON object and never
asks anything.

Rules (the same as the references):
- Official file = a path in the clone under lib/ manager/ references/ examples/
  allocators/, plus AGENTS.md, CLAUDE.md, strategies/TEMPLATE_A.py and
  strategies/TEMPLATE_C.py. Anything else is never touched.
- A differing workspace copy whose git blob appears in the clone's history of
  that path is an older official version: replaced. Otherwise it was changed
  on this machine: replaced only when listed in --allow, else kept (and then
  VERSION is not written).
- Backup first into .official-backup/<old VERSION>-<UTC time>/, verified; a file
  whose backup fails is not replaced. Every write is tmp + os.replace.
- Reconciler: running + lib/ or manager/ among the files this run actually
  writes (or the previous update never finished) → one restart; needs
  --restart-ok. plan does not know --allow yet and answers for the worst case;
  a file the user keeps is never written and never restarts for. Never started
  when it was not running, and a state that cannot be read counts as a failed
  restart, never as "it was stopped". With state/reconciler_stopped.json
  present it is restarted only if the new manager/reconciler.py carries the
  gate (it then sends nothing).
- state/update_restart_pending.json: a restart that came back "failed" leaves
  the new lib/ on disk while the daemon keeps executing the old one, and no
  later file list can show that (they compare disk against the clone, and disk
  is already right). So that run records it, and the next run owes the restart
  whatever the lists say. It holds the clone VERSION and the time for whoever
  reads state/ by hand; the run itself only needs to know it is there. Removed
  by a restart that came back running, and by any run that finds the reconciler
  not running — nothing then holds the old code and the next start reads the
  disk. Not written for "not_running_anymore" (same reason) nor for
  "skipped_not_gated": there the restart is forbidden, not owed, so the record
  could only ask for a consent this script would refuse again every time.
- Safe moment: the restart is refused while trading_busy() — an execution
  in flight (state/execution/inflight/*.json, lib/execute.py) or the reconciler
  inside a round (state/execution/round, manager/reconciler.py). --wait-busy N
  polls up to N seconds for it to clear; still busy → "restart": "busy",
  outcome "restart_deferred", the restart owed like a failed one (the pending
  record), VERSION not written. Nothing is ever asked: the next run restarts.
  The gap between that check and the restart is closed by state/execution/hold:
  written before the copy, removed however the run ends; the reconciler starts
  no round while it exists (and drops one older than 15 min as a dead script).
- 永豐 worker (restart_sinopac): restarted when a file it imports was written or the running one
  started before its files last changed (Linux /proc, Windows the NSSM child's creation time); an
  earlier run's debt (state/sinopac_restart_pending.json) counts only when that start is unknown.
  Only one that is running, and only the same process (pid + start) read again right before the
  signal. Its safe moment is sinopac_busy (trading_busy, or
  a request in state/sinopac_orders/ not answered yet) inside the same --wait-busy; busy / failed
  → "sinopac_worker" says so, outcome restart_deferred / restart_failed, owed, VERSION not written.
- Under HALT with a restart due, state/paper_tw_close.json (a 0.1.53 close-all deferred
  to the TW open) is dropped before the copy and again after it, with the clone's
  lib/portfolio rows: a restart that does not happen leaves the old lib running, and it
  would send those closes at the open ("tw_deferred" in the result).
- A refused lib/ or manager/ file → no restart ("restart": "refused", outcome
  restart_deferred, owed like busy): the tree is part new, part old and a
  process started on it may not come up; the running one still has the old
  set whole.
- state/workspace_update.json (apply only): "applying" before the first check,
  then the final "done" / "failed" with what happened — the runtime forwards it
  in the report for the desktop's 更新中… and the one line after.
- state/workspace_update.lock (apply only): taken BEFORE any status write and held
  to the end. Two updates at once — the desktop's button (runtime/ws_update.py) and
  a chat update — are the lock's whole reason: the one that does not get it prints
  {"outcome": "stopped", "locked": true} and writes nothing at all (no status, no
  hold), so the running one's status is never overwritten.
- A KuCoin integration written on this machine (lib/order_kucoin.py or lib/account_kucoin.py that is no
  official version) with a KuCoin key in .env → "stopped", reason "kucoin_self_wired", for plan and apply,
  --allow or not (kucoin_self_wired).
- VERSION last, only if everything succeeded.
- Tamper checks: the clone must be at --expect-head with the official origin,
  and every official file (VERSION included) must match that commit's own blob
  — the file list comes from the commit, so a file planted in the working tree
  is not official and is never copied. No symlink among them; every path
  matches the path rule; no destination resolves outside the workspace.
- One JSON object, always: an unexpected failure is "outcome": "error" with
  whatever the run had already done, never a traceback.
"""
import argparse
import hashlib
import json
import math
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time

# Several exchange accounts on one machine (spec multi-account-per-host v3 §4.3, §13): an account other
# than the legacy one keeps its own state under state/accounts/<id>/ and manager/accounts/<id>/. p() is
# lib/accounts.p's rule (this script imports nothing from the workspace); account_dirs() lists them.
_SCOPED_ID_RE = re.compile(r"^[a-z0-9]{2,20}__a[0-9]{1,3}$")


def p(path, account=None):
    if not account:
        return path
    head, _, rest = path.partition("/")
    return f"{head}/accounts/{account}/{rest}"


def account_dirs(workspace):
    """[None (the legacy account, today's paths), each other account with a state folder]."""
    try:
        names = sorted(os.listdir(os.path.join(workspace, "state", "accounts")))
    except OSError:
        names = []
    return [None] + [n for n in names if _SCOPED_ID_RE.match(n)]


OFFICIAL_DIRS = ("lib", "manager", "references", "examples", "allocators")
OFFICIAL_FILES = ("AGENTS.md", "CLAUDE.md", "strategies/TEMPLATE_A.py", "strategies/TEMPLATE_C.py")
CODE_DIRS = ("lib", "manager")  # a change here needs the reconciler restarted
# Machine state the runtime and lib write under manager/: never official, even if
# one gets committed by mistake — copying it would hand one machine's config, book
# or errors to every other, and "changed here" on the rest would block VERSION.
NEVER = ("manager/portfolio_config.json", "manager/amounts.ui.json",
         "manager/credentials.ui.json", "manager/account.json", "manager/order_errors.json",
         "manager/orders.jsonl", p("manager/last_reconcile.json"), "manager/ledger_seed.json",
         "manager/ledger_migration.json", p("manager/spot_scope.json"), "manager/flow_state.json",
         "manager/venue_ever_ok.json", "manager/proposal.json", "manager/mgmt_progress.json")
# user modules, and data files with no official counterpart (manager/ ships code only)
# manager/accounts/<id>/: another exchange account's copies of the machine state above
NEVER_PREFIXES = ("manager/executors/", "manager/accounts/")
MANAGER_STATE_RE = re.compile(r"^manager/[^/]+\.(json|jsonl|tmp)$")
ORIGIN = "https://github.com/Blave-TW/blave-agent"
PATH_RE = re.compile(r"^[A-Za-z0-9_./-]{1,160}$")
VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
RECONCILER_UNIT = "blave-agent-reconciler.service"
NSSM_SERVICE = "blaveclaw-reconciler"
# The cloud 群益 worker is its own NSSM service and nothing else restarts it: new code in
# what it imports (it runs lib/capital_worker.py as a bare script) waits for the next
# reboot otherwise. Read-only worker, so no busy gate; a restart is one 群益 login.
CAPITAL_SERVICE = "blave-agent-capital"
CAPITAL_WORKER_FILES = ("lib/capital_worker.py", "lib/capital_vault.py", "lib/capital_quote.py",
                        "lib/twf_feed.py", "lib/president_contracts.py", "lib/president_vault.py", "lib/tw_clock.py", "lib/winreplace.py", "lib/events.py",
                        "lib/secret_imports.py")
# The cloud 統一 worker, the same: read-only, orders open a login of their own. Started in 統一's maintenance or after
# hours it keeps the last snapshot and logs in only at the next window (lib/president_worker.main).
PRESIDENT_SERVICE = "blave-agent-president"  # = lib/president_worker.SERVICE
PRESIDENT_WORKER_FILES = ("lib/president_worker.py", "lib/president_vault.py", "lib/president_quote.py", "lib/president_contracts.py",
                          "lib/tw_clock.py", "lib/twf_feed.py", "lib/winreplace.py", "lib/events.py", "lib/secret_imports.py")
# The 永豐 futures worker is its own service too (Linux blave-agent-sinopac.service, started only by
# its timer; Windows NSSM blave-agent-sinopac) and runs the code it started with until a reboot
# (29026 11-26: the update landed, the worker stayed on the old one). It places orders, so its
# restart waits for sinopac_busy like the reconciler's. Linux: the agent user has no sudo for this
# unit but owns the process — SIGTERM (the worker logs out, exits 0) and the timer starts the new
# one within two minutes; its login ladder spaces that login.
SINOPAC_UNIT = "blave-agent-sinopac.service"
SINOPAC_SERVICE = "blave-agent-sinopac"  # = lib/sinopac_worker.SERVICE
SINOPAC_WORKER_FILES = ("lib/__init__.py", "lib/accounts.py", "lib/sinopac_worker.py", "lib/sinopac_vault.py", "lib/guard.py", "lib/events.py",
                        "lib/president_contracts.py", "lib/president_vault.py", "lib/sinopac_quote.py", "lib/tw_clock.py", "lib/twf_feed.py",
                        "lib/venue_traits.py", "lib/winreplace.py", "lib/secret_imports.py")
SINOPAC_ORDERS = "state/sinopac_orders"  # = lib/order_sinopac.ORDERS_DIR
SINOPAC_PENDING = "state/sinopac_restart_pending.json"
SINOPAC_REQUEST_GRACE_S = 60  # past expires_at the worker's confirm is over and the requester gave up
SINOPAC_STOP_WAIT_S = 45      # its logout waits at most 15 s (lib/sinopac_worker.LOGOUT_WAIT_S)
STALE_MARGIN_S = 2            # /proc start times are whole seconds off the boot time
IS_WINDOWS = platform.system() == "Windows"
# String twins of lib/execute._INFLIGHT_DIR and manager/reconciler.ROUND_MARKER_PATH:
# this script runs from the clone and never imports the workspace's own code.
INFLIGHT_DIR = p("state/execution/inflight")
ROUND_MARKER = p("state/execution/round")
ROUND_STALE_S = 900  # a marker older than this is a crashed round, not a live one.
                     # Assumes a round ends inside 15 min: one that runs longer (many
                     # legs on a slow broker API) is taken for crashed and the restart
                     # goes ahead in the middle of it.
UPDATE_HOLD = p("state/execution/hold")
# String twins of lib/portfolio._PAPER_TW_CLOSE_PATH and lib/guard.HALT_PATH.
TW_DEFERRED = "state/paper_tw_close.json"
HALT = "state/HALT"
# The clone's own lib, never the workspace's: -I keeps the workspace cwd off sys.path.
DROP_TW_DEFERRED = ("import sys; sys.path.insert(0, sys.argv[1]); from lib import portfolio; "
                    "portfolio._drop_tw_deferred({}, True, book_known=False)")
BUSY_POLL_S = 5
TW_DROP_RETRY_DELAYS = (0, 0.5, 2)
STATUS_FILE = "state/workspace_update.json"
LOCK_FILE = "state/workspace_update.lock"  # = runtime/ws_update.LOCK_REL
LOCKED = object()
LOCK_TRIES = 10       # × LOCK_RETRY_S: a lock held for an instant (the runtime's probe) is waited out
LOCK_RETRY_S = 0.2


class Stop(Exception):
    """Nothing was written: the reason goes out as outcome "stopped"."""


def git(clone, *args):
    env = {"PATH": os.environ.get("PATH", "") if IS_WINDOWS else "/usr/bin:/bin",
           "HOME": "/nonexistent", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    if IS_WINDOWS:
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
    r = subprocess.run(["git", "-C", clone, *args], env=env, capture_output=True, text=True,
                       timeout=300)
    if r.returncode != 0:
        raise Stop(f"git {args[0]} failed: {(r.stderr or '').strip()[:200]}")
    return r.stdout


def blob_sha(path):
    with open(path, "rb") as f:
        data = f.read()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def same(a, b):
    try:
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def read_version(path):
    try:
        with open(path) as f:
            v = f.read().strip()
    except OSError:
        return None
    return v if VERSION_RE.match(v) else None


def tree_blobs(clone, head):
    """{path: (mode, blob sha)} of the verified commit itself. -z keeps paths
    raw — core.quotePath could otherwise re-spell a path past PATH_RE."""
    blobs = {}
    for rec in git(clone, "ls-tree", "-r", "-z", "--full-tree", head).split("\0"):
        if not rec:
            continue
        meta, tab, path = rec.partition("\t")
        parts = meta.split()
        if not tab or len(parts) < 3:
            raise Stop("unreadable git ls-tree output")
        if parts[1] == "blob":
            blobs[path] = (parts[0], parts[2])
    return blobs


def is_official(rel):
    if (rel in NEVER or rel.startswith(NEVER_PREFIXES) or MANAGER_STATE_RE.match(rel)
            or rel.endswith(".pyc") or "__pycache__" in rel.split("/")):
        return False
    return rel in OFFICIAL_FILES or rel.split("/")[0] in OFFICIAL_DIRS


def official_paths(clone, blobs):
    """Every official path OF THE VERIFIED COMMIT, each verified byte for byte
    against the commit's own blob — and VERSION with them, since it is copied
    too. The list comes from the commit, not from a directory walk: a file
    planted in the working tree (which .gitignore can hide from `git status`)
    is then not official and is never copied. Any mismatch, symlink or
    rule-breaking path is a tampered clone: Stop, nothing written."""
    out = []
    for rel in sorted(blobs):
        if not (is_official(rel) or rel == "VERSION"):
            continue
        mode, sha = blobs[rel]
        if not PATH_RE.match(rel) or ".." in rel.split("/"):
            raise Stop(f"path outside the rule in the clone: {rel!r}")
        if mode == "120000":
            raise Stop(f"symlink in the clone: {rel}")
        p = os.path.join(clone, rel)
        if os.path.islink(p) or not os.path.isfile(p):
            raise Stop(f"the clone does not hold its own {rel}")
        try:
            if blob_sha(p) != sha:
                raise Stop(f"the clone has been modified: {rel}")
        except OSError:
            raise Stop(f"the clone's {rel} is unreadable") from None
        if rel != "VERSION":  # written last, on its own
            out.append(rel)
    return out


def inside(workspace_real, path):
    real = os.path.realpath(path)
    return real == workspace_real or real.startswith(workspace_real + os.sep)


def history(clone, paths):
    """{path: every blob hash that path ever had} — one git call for all."""
    hashes = {p: set() for p in paths}
    if not paths:
        return hashes
    out = git(clone, "log", "--format=", "--raw", "--no-abbrev", "--no-renames", "--", *paths)
    for line in out.splitlines():
        if not line.startswith(":") or "\t" not in line:
            continue
        meta, path = line.split("\t", 1)
        parts = meta.split()
        if path in hashes and len(parts) >= 4:
            hashes[path].update(parts[2:4])
    return hashes


def nssm_text(out):
    """nssm writes to a _O_U16TEXT stdout, i.e. UTF-16 — decoded with the
    locale codec (text=True) SERVICE_RUNNING comes back as "S\\x00E\\x00R…",
    which .strip() does not clean and no comparison ever matches, so every
    Windows machine that HAS the reconciler service read as "stop"."""
    b = out or b""
    if b"\x00" in b:
        return b.decode("utf-16-le", "replace").strip().lstrip("\ufeff").strip()
    return b.decode("utf-8", "replace").strip()


def reconciler_state():
    """'running' | 'stopped' | ('stop', why)."""
    try:
        if IS_WINDOWS:
            r = subprocess.run(["nssm", "status", NSSM_SERVICE], capture_output=True, timeout=30)
            s = nssm_text(r.stdout)
            if r.returncode != 0:
                return "stopped"  # not installed
            return "running" if s == "SERVICE_RUNNING" else (
                "stopped" if s == "SERVICE_STOPPED" else ("stop", f"nssm status {s!r}"))
        r = subprocess.run(["systemctl", "is-active", RECONCILER_UNIT], capture_output=True,
                           text=True, timeout=30)
        s = (r.stdout or "").strip()
    except (OSError, subprocess.SubprocessError) as e:
        return ("stop", f"reconciler state unreadable: {type(e).__name__}")
    if s == "active":
        return "running"
    if s in ("inactive", "failed", "unknown"):
        try:
            t = subprocess.run(["tmux", "has-session", "-t", "reconciler"], capture_output=True,
                               timeout=20)
            if t.returncode == 0:
                return ("stop", "the reconciler runs in a tmux session, outside its service")
        except (OSError, subprocess.SubprocessError):
            pass
        return "stopped"
    return ("stop", f"systemctl is-active {s!r}")


def restart_reconciler():
    """True once the reconciler reads as running again."""
    try:
        if IS_WINDOWS:
            subprocess.run(["nssm", "restart", NSSM_SERVICE], capture_output=True, timeout=120)
        else:
            r = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "restart", RECONCILER_UNIT],
                               capture_output=True, timeout=60)
            if r.returncode != 0:
                return False
    except (OSError, subprocess.SubprocessError):
        return False
    for _ in range(10):
        if reconciler_state() == "running":
            return True
        time.sleep(1)
    return False


def restart_read_worker(service):
    """None when no running `service` (群益's or 統一's worker) is here, else whether it is running again."""
    if not IS_WINDOWS:
        return None
    try:
        r = subprocess.run(["nssm", "status", service], capture_output=True, timeout=30)
        if r.returncode != 0 or nssm_text(r.stdout) != "SERVICE_RUNNING":
            return None
        subprocess.run(["nssm", "restart", service], capture_output=True, timeout=120)
        for _ in range(10):
            r = subprocess.run(["nssm", "status", service], capture_output=True, timeout=30)
            if nssm_text(r.stdout) == "SERVICE_RUNNING":
                return True
            time.sleep(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def restart_sinopac(workspace, written, refused_paths, pending, wait_s, result, version):
    """The 永豐 worker's restart, when one is due: a file it imports written by this run, or a
    worker older than its files on disk; an earlier run's debt (SINOPAC_PENDING) only when its start
    time cannot be read — a known start newer than the files is already the new code. Never starts
    one that is not running. Busy / failed / refused (part of its files new, part old) owe it to the
    next run, like the reconciler's; VERSION stays old meanwhile."""
    try:
        worker = sinopac_worker(workspace)
    except Unreadable as e:
        worker = e
    known = isinstance(worker, dict) and worker.get("started") is not None
    due = bool(written & set(SINOPAC_WORKER_FILES)) or (known and sinopac_stale(workspace, worker)) or (
        pending and not known)
    if not due:
        if known:
            drop_sinopac_pending(workspace)
        return None
    if isinstance(worker, Unreadable):
        out = "failed"
        result["sinopac_error"] = str(worker)[:120]
    elif worker is None:
        out = None  # nothing runs the old code: the next start reads the disk
    elif refused_paths & set(SINOPAC_WORKER_FILES):
        out = "refused"
    else:
        set_hold(workspace)  # main() drops it
        busy = wait_not_busy(workspace, wait_s, sinopac_busy)
        if busy:
            result["sinopac_busy"] = busy
            out = "busy"
        else:
            out = restart_checked(workspace, worker, result)
    result["sinopac_worker"] = out
    if out in ("busy", "failed", "refused"):
        path = os.path.join(workspace, SINOPAC_PENDING)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".update-tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": version, "at": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())}, f)
        os.replace(tmp, path)
    else:
        drop_sinopac_pending(workspace)
    return out


def restart_checked(workspace, worker, result):
    """The wait can take --wait-busy: the worker is read again right before the signal, and only
    the same process (pid and start) is restarted. Another one that is not older than its files is
    already the new code (None); none any more, None too."""
    try:
        now = sinopac_worker(workspace)
    except Unreadable as e:
        result["sinopac_error"] = str(e)[:120]
        return "failed"
    if now is None:
        return None
    if (now.get("pid"), now.get("started")) != (worker.get("pid"), worker.get("started")):
        if not sinopac_stale(workspace, now):
            return None
        worker = now
    return restart_sinopac_worker(worker)


def sinopac_pending_version(workspace):
    """The clone VERSION the owed 永豐 restart was recorded for, or None."""
    try:
        with open(os.path.join(workspace, SINOPAC_PENDING), encoding="utf-8") as f:
            v = json.load(f).get("version")
    except (OSError, ValueError, AttributeError):
        return None
    return v if isinstance(v, str) else None


def drop_sinopac_pending(workspace):
    try:
        os.remove(os.path.join(workspace, SINOPAC_PENDING))
    except OSError:
        pass


def trading_busy(workspace):
    """Why a restart would cut an order right now, or None: an async execution
    in flight, or a reconciler inside reconcile() (its synchronous legs) — on
    any exchange account of the machine."""
    keys = []
    for account in account_dirs(workspace):
        try:
            names = os.listdir(os.path.join(workspace, p(INFLIGHT_DIR, account)))
        except OSError:
            names = []
        for name in sorted(names):
            if name.endswith(".json"):
                keys.append(name[:-5] if account is None else f"{account}:{name[:-5]}")
    if keys:
        return "execution in flight: " + ", ".join(keys[:8])
    for account in account_dirs(workspace):
        try:
            age = time.time() - os.path.getmtime(os.path.join(workspace, p(ROUND_MARKER, account)))
        except OSError:
            continue
        if age < ROUND_STALE_S:
            return "reconciler mid-round" + ("" if account is None else f" ({account})")
    return None


def wait_not_busy(workspace, seconds, busy=trading_busy):
    """The reason it is still busy after `seconds`, or None once clear."""
    deadline = time.time() + max(0, seconds)
    while True:
        why = busy(workspace)
        if why is None or time.time() >= deadline:
            return why
        time.sleep(min(BUSY_POLL_S, max(0.1, deadline - time.time())))


def sinopac_busy(workspace):
    """trading_busy, or a 永豐 request the worker has not answered: one waiting to be taken
    (.req.json) or one it is sending (.taken with no .resp.json). A restart then would cut the
    send between the order and its answer — never a second send (.taken is never taken again),
    but an order the requester can only read as unconfirmed. A request counts until expires_at +
    SINOPAC_REQUEST_GRACE_S, never past ROUND_STALE_S from its file time (a bad expires_at cannot
    hold the restart off for good); unreadable, by its file time alone."""
    why = trading_busy(workspace)
    if why:
        return why
    d = os.path.join(workspace, SINOPAC_ORDERS)
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return None
    now, open_ids = time.time(), []
    for n in names:
        if n.endswith(".req.json"):
            rid = n[:-len(".req.json")]
        elif n.endswith(".taken") and not os.path.exists(os.path.join(d, n[:-len(".taken")] + ".resp.json")):
            rid = n[:-len(".taken")]
        else:
            continue
        path = os.path.join(d, n)
        try:
            until = os.path.getmtime(path) + ROUND_STALE_S
        except OSError:
            continue  # gone meanwhile: answered or cancelled
        try:
            with open(path, encoding="utf-8") as f:
                expires = float(json.load(f)["expires_at"])
            if math.isfinite(expires):
                until = min(until, expires + SINOPAC_REQUEST_GRACE_S)
        except (OSError, ValueError, TypeError, KeyError):
            pass
        if now < until:
            open_ids.append(rid)
    return "永豐 order in flight: " + ", ".join(open_ids[:8]) if open_ids else None


class Unreadable(Exception):
    pass


# Every process NSSM runs for the service (nssm.exe is the service's own PID; the worker is its
# child, and a venv python.exe launcher may put one more python under it) with its creation time. No double
# quote in it: plain -Command, as runtime/sdk_sync and reconciler_presence run theirs.
SINOPAC_WIN_PROCS = (
    "$ErrorActionPreference='Stop';"
    "$s=Get-CimInstance Win32_Service|Where-Object{$_.Name -eq '" + SINOPAC_SERVICE + "'};"
    "if(-not $s -or $s.State -ne 'Running' -or -not $s.ProcessId){@{service=0}|ConvertTo-Json -Compress;exit 0};"
    "$all=@(Get-CimInstance Win32_Process);$ids=@([int]$s.ProcessId);$out=@();"
    "for($i=0;$i -lt $ids.Count -and $i -lt 64;$i++){foreach($p in $all){"
    "if($p.ParentProcessId -eq $ids[$i] -and $ids -notcontains [int]$p.ProcessId){"
    "$ids+=[int]$p.ProcessId;$out+=@{pid=[int]$p.ProcessId;cmd=[string]$p.CommandLine;"
    "started=[DateTimeOffset]::new($p.CreationDate).ToUnixTimeMilliseconds()/1000}}}};"
    "@{service=[int]$s.ProcessId;procs=$out}|ConvertTo-Json -Compress -Depth 3")


def sinopac_worker(workspace):
    """The running 永豐 worker here: None when there is none (not bound, not running, no such
    service, no service manager, the Linux shim before its exec — it runs the disk's code), else
    {"pid", "started"} (epoch seconds; Windows: the worker process under NSSM, the earliest when a
    venv launcher adds one). Unreadable when its state cannot be read, never None for that."""
    worker = os.path.realpath(os.path.join(workspace, "lib", "sinopac_worker.py"))
    try:
        if IS_WINDOWS:
            r = subprocess.run(["nssm", "status", SINOPAC_SERVICE], capture_output=True, timeout=30)
            if r.returncode != 0 or nssm_text(r.stdout) != "SERVICE_RUNNING":
                return None
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", SINOPAC_WIN_PROCS],
                               capture_output=True, text=True, timeout=60)
        else:
            r = subprocess.run(["systemctl", "show", "-p", "MainPID", "--value", SINOPAC_UNIT],
                               capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        if IS_WINDOWS:
            raise Unreadable("powershell not found") from None
        return None
    except (OSError, subprocess.SubprocessError) as e:
        raise Unreadable(type(e).__name__) from None
    s = (r.stdout or "").strip()
    if IS_WINDOWS:
        return _win_worker(r.returncode, s, worker)
    if r.returncode != 0 or not s.isdigit():
        raise Unreadable(f"systemctl show MainPID {s[:40]!r}")
    pid = int(s)
    if not pid:
        return None
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            argv = [os.fsdecode(x) for x in f.read().split(b"\0") if x]
        if any(os.path.realpath(x) == worker for x in argv):
            return {"pid": pid, "started": proc_started(pid)}
    except (OSError, ValueError, IndexError, StopIteration):
        if not os.path.exists(f"/proc/{pid}"):
            return None  # gone meanwhile
        raise Unreadable(f"/proc/{pid} unreadable") from None
    if any(os.path.basename(x) == "sinopac_service.py" for x in argv):
        return None
    raise Unreadable(f"MainPID {pid} runs neither the worker nor its shim")


def _win_worker(rc, out, worker):
    try:
        doc = json.loads(out) if rc == 0 else None
        procs = doc.get("procs") or []
        procs = [procs] if isinstance(procs, dict) else procs  # ConvertTo-Json unwraps a one-item list
        if not doc.get("service"):
            return None  # stopped between nssm status and here
        mine = [(float(p["started"]), int(p["pid"])) for p in procs
                if os.path.normcase(worker) in os.path.normcase(str(p.get("cmd") or ""))]
    except (ValueError, TypeError, KeyError, AttributeError):
        raise Unreadable(f"service processes unreadable (rc {rc}): {out[:80]!r}") from None
    if not mine:
        if procs:
            raise Unreadable("the service runs no lib/sinopac_worker.py process")
        return None  # NSSM between two runs of it (its restart delay): nothing runs old code
    started, pid = min(mine)
    if not math.isfinite(started):
        raise Unreadable("worker start time unreadable")
    return {"pid": pid, "started": started}


def proc_started(pid):
    """Linux: when `pid` started (epoch seconds), from /proc."""
    with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as f:
        ticks = int(f.read().rsplit(")", 1)[1].split()[19])
    with open("/proc/stat", encoding="ascii", errors="replace") as f:
        btime = next(int(line.split()[1]) for line in f if line.startswith("btime "))
    return btime + ticks / os.sysconf("SC_CLK_TCK")


def sinopac_stale(workspace, worker):
    """A worker started before one of its files last changed runs older code than the disk: an
    update whose restart never happened (29026 11-26) is caught by the next run, whatever it writes."""
    started = worker.get("started")
    if started is None:
        return False
    newest = None
    for rel in SINOPAC_WORKER_FILES:
        try:
            m = os.path.getmtime(os.path.join(workspace, rel))
        except OSError:
            continue
        newest = m if newest is None else max(newest, m)
    return newest is not None and started + STALE_MARGIN_S < newest


def restart_sinopac_worker(worker):
    """"ok" (Windows: running again) | "stopped" (Linux: the old one ended or was already gone; its
    timer starts the new one within two minutes) | "failed"."""
    try:
        if IS_WINDOWS:
            subprocess.run(["nssm", "restart", SINOPAC_SERVICE], capture_output=True, timeout=120)
            for _ in range(10):
                r = subprocess.run(["nssm", "status", SINOPAC_SERVICE], capture_output=True, timeout=30)
                if nssm_text(r.stdout) == "SERVICE_RUNNING":
                    return "ok"
                time.sleep(1)
            return "failed"
        os.kill(worker["pid"], signal.SIGTERM)
    except ProcessLookupError:
        return "stopped"
    except (OSError, subprocess.SubprocessError):
        return "failed"
    deadline = time.time() + SINOPAC_STOP_WAIT_S
    while True:
        try:
            os.kill(worker["pid"], 0)
        except ProcessLookupError:
            return "stopped"
        except OSError:
            return "stopped"  # the pid is someone else's now: ours is gone
        if time.time() >= deadline:
            return "failed"  # never SIGKILL: that skips the logout
        time.sleep(0.5)


def set_hold(workspace):
    """state/execution/hold: while it exists manager/reconciler.py starts no
    round, so no round can begin between trading_busy() clearing and the
    restart. Written before the copy, removed by main() however the run ends;
    the reconciler ignores and removes one older than its own limit (15 min),
    so a killed script cannot stop trading for good. Best effort, like the
    status file: without it the restart still happens, with the old window."""
    for account in account_dirs(workspace):
        try:
            path = os.path.join(workspace, p(UPDATE_HOLD, account))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write("%d %d" % (os.getpid(), int(time.time())))
        except OSError:
            pass


def drop_tw_deferred(clone, workspace):
    """A 0.1.53 lib re-reads state/paper_tw_close.json every round and, under HALT, sends those
    closes after the TW open. A restart that does not happen (busy / refused / failed) leaves that
    process running past this update, so the file goes before the copy, whatever the restart does
    (Wei 11-16). The clone's lib/portfolio._drop_tw_deferred removes it and writes its rows; no book
    is read here, so they say unread. Without HALT the old lib drops it itself and sends nothing.
    Never stops the update: a file that cannot be removed stays, and the reason is returned."""
    path = os.path.join(workspace, TW_DEFERRED)
    if not (os.path.exists(path) and os.path.exists(os.path.join(workspace, HALT))):
        return None
    out = {"dropped": False}
    for pause in TW_DROP_RETRY_DELAYS:
        time.sleep(pause)
        try:
            r = subprocess.run([sys.executable, "-I", "-c", DROP_TW_DEFERRED, clone], cwd=workspace,
                               capture_output=True, encoding="utf-8", errors="replace", timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            out["error"] = f"{type(e).__name__}: {str(e)[:120]}"
            break
        if r.returncode != 0:
            out["error"] = (r.stderr or "").strip()[-200:]
            break
        if not os.path.exists(path):
            out.pop("error", None)
            out["dropped"] = True
            return out
        # exit 0 with the file still there: the lib skipped the round (Windows sharing
        # violation while the reporter reads it), so ask it again rather than lose the row
        out["error"] = "not removed: the lib ran, the file is still there"
    else:
        return out
    if os.path.exists(path):
        # never-send outranks the row: the helper could not run, so the file goes without one
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as e:
            out["error"] = f"not removed: {type(e).__name__}: {str(e)[:120]}"
            return out
        out["rowless"] = True
    out["dropped"] = True
    return out


def drop_hold(workspace):
    for account in account_dirs(workspace):
        try:
            os.remove(os.path.join(workspace, p(UPDATE_HOLD, account)))
        except OSError:
            pass


def write_status(workspace, doc):
    """state/workspace_update.json, best effort — the status must never change
    what the run does or reports."""
    try:
        p = os.path.join(workspace, STATUS_FILE)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".update-tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(doc, ts=int(time.time())), f, ensure_ascii=False)
        os.replace(tmp, p)
    except (OSError, TypeError, ValueError):
        pass


def status_doc(result, v_from=None, v_to=None):
    """What the desktop renders. `done` = the run finished and the files it
    could write are on disk (a deferred or failed restart is `restarted: false`
    with its `reason`, and `version_written` says whether the machine moved);
    `failed` = stopped / error / partial: nothing, or not everything, written."""
    outcome = result.get("outcome")
    restart = result.get("restart")
    reason = None
    if restart == "busy":
        reason = result.get("busy")
    elif restart == "refused":
        reason = "not restarted: %s not written, so lib/ or manager/ is part new, part old" % ", ".join(
            x["path"] for x in result.get("refused") or [] if x["path"].split("/")[0] in CODE_DIRS)
    elif restart in ("failed", "not_running_anymore", "skipped_not_gated"):
        reason = restart
    elif result.get("sinopac_worker") == "busy":
        reason = result.get("sinopac_busy")
    elif result.get("sinopac_worker") == "failed":
        reason = "sinopac_worker_failed"
    elif outcome in ("stopped", "error"):
        reason = result.get("reason") or result.get("error")
    elif outcome == "partial":
        reason = "kept: %s; refused: %s" % (result.get("kept") or [],
                                            [x["path"] for x in result.get("refused") or []])
    changed = set(result.get("changed_here") or [])
    return {
        "state": "done" if outcome in ("updated", "up_to_date", "restart_failed", "restart_deferred")
        else "failed",
        "outcome": outcome,
        "from": result.get("version_before", v_from),
        "to": result.get("version_clone", v_to),
        "restarted": restart == "ok",
        "reason": reason,
        "replaced_changed": [r for r in result.get("replaced") or [] if r in changed],
        "backup_dir": result.get("backup"),
        "restart_stopped": bool(result.get("restart_stopped")),
        "version_written": bool(result.get("version_written")),
        "sinopac_worker": result.get("sinopac_worker"),
    }


def take_lock(workspace):
    """The open lock file (held until closed), LOCKED when another update holds it, None
    when the file cannot even be opened — then the run goes on unlocked, as before."""
    path = os.path.join(workspace, LOCK_FILE)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fh = open(path, "a+b")
    except OSError:
        return None
    for attempt in range(LOCK_TRIES):
        try:
            if IS_WINDOWS:
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except OSError:
            if attempt + 1 < LOCK_TRIES:
                time.sleep(LOCK_RETRY_S)
    fh.close()
    return LOCKED


def release_lock(fh):
    """Windows wants the byte unlocked before the handle goes (closing alone frees it at
    an unspecified later moment); flock goes with the close."""
    try:
        if IS_WINDOWS:
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    finally:
        fh.close()


def pending_path(workspace):
    return os.path.join(workspace, "state", "update_restart_pending.json")


def set_pending(workspace, version):
    p = pending_path(workspace)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".update-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": version, "at": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())}, f)
    os.replace(tmp, p)


def drop_pending(workspace):
    """Best effort: a record that cannot be removed keeps asking for the
    restart, which is the safe way to be wrong."""
    try:
        os.remove(pending_path(workspace))
    except OSError:
        pass


def write_atomic(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".update-tmp"
    shutil.copyfile(src, tmp)
    shutil.copymode(src, tmp)
    os.replace(tmp, dst)
    if not same(src, dst):
        raise OSError("written file does not match the clone")


def plan(clone, workspace, paths):
    ws_real = os.path.realpath(workspace)
    differ, missing = [], []
    for rel in paths:
        dst = os.path.join(workspace, rel)
        if not inside(ws_real, os.path.dirname(dst)) or (os.path.lexists(dst) and not inside(ws_real, dst)):
            raise Stop(f"destination resolves outside the workspace: {rel}")
        if not os.path.lexists(dst):
            missing.append(rel)
        elif not same(os.path.join(clone, rel), dst):
            differ.append(rel)
    hist = history(clone, differ)
    old_official, changed_here = [], []
    for rel in differ:
        dst = os.path.join(workspace, rel)
        try:
            known = os.path.isfile(dst) and blob_sha(dst) in hist[rel]
        except OSError:
            known = False
        (old_official if known else changed_here).append(rel)
    return {"old_official": old_official, "changed_here": changed_here, "missing": missing}


KUCOIN_LIBS = ("lib/order_kucoin.py", "lib/account_kucoin.py")
KUCOIN_KEY_RE = re.compile(r"""^[ \t]*(?:export[ \t]+)?KUCOIN(?:__A\d+)?_API_KEY[ \t]*=[ \t]*["']?[^\s"'#]""", re.M)


def kucoin_self_wired(workspace, changed_here):
    """A KuCoin integration written on this machine, with a key: replaced, its positions could not be closed from here any
    more. A .env that is there and cannot be read counts as one with a key."""
    if not set(KUCOIN_LIBS) & set(changed_here):
        return False
    try:
        with open(os.path.join(workspace, ".env"), encoding="utf-8-sig", errors="replace") as f:
            return bool(KUCOIN_KEY_RE.search(f.read()))
    except FileNotFoundError:
        return False
    except OSError:
        return True


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("plan", "apply"))
    ap.add_argument("--clone", required=True)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--expect-head", required=True)
    ap.add_argument("--allow", default="")
    ap.add_argument("--restart-ok", action="store_true")
    ap.add_argument("--wait-busy", type=int, default=0, metavar="SECONDS")
    a = ap.parse_args(argv)
    clone, workspace = os.path.realpath(a.clone), os.path.realpath(a.workspace)
    result = {"mode": a.mode, "outcome": None}
    v_from, v_to = (read_version(os.path.join(workspace, "VERSION")),
                    read_version(os.path.join(clone, "VERSION")))
    lock = None
    if a.mode == "apply":
        lock = take_lock(workspace)
        if lock is LOCKED:
            return {"mode": "apply", "outcome": "stopped",
                    "reason": "another update is running on this machine", "locked": True}
        write_status(workspace, {"state": "applying", "outcome": None, "from": v_from, "to": v_to})
    try:
        _run(a, clone, workspace, result)
    except Stop as e:
        result.update(outcome="stopped", reason=str(e))
    except Exception as e:  # a traceback is not an answer: the caller is an agent
        # Everything reached so far is already in `result` (replaced / added /
        # kept / refused / restart), so the reply can say how far it got.
        result.update(outcome="error", error=f"{type(e).__name__}: {str(e)[:200]}")
        try:
            result["version_after"] = read_version(os.path.join(workspace, "VERSION"))
        except OSError:
            pass
    finally:
        if a.mode == "apply":
            drop_hold(workspace)
    if a.mode == "apply":
        write_status(workspace, status_doc(result, v_from, v_to))
    if lock is not None:
        release_lock(lock)
    return result


def _run(a, clone, workspace, result):
    if not os.path.realpath(__file__).startswith(clone + os.sep):
        raise Stop("run this script from the official clone, not from the workspace")
    if not re.fullmatch(r"[0-9a-f]{40}", a.expect_head):
        raise Stop("--expect-head must be the 40-hex commit the anchor verified")
    origin = git(clone, "remote", "get-url", "origin").strip().rstrip("/")
    if (origin[:-4] if origin.endswith(".git") else origin) != ORIGIN:
        raise Stop("the clone's origin is not the official repository")
    head = git(clone, "rev-parse", "HEAD").strip()
    if head != a.expect_head:
        raise Stop(f"clone HEAD {head} is not the verified {a.expect_head}")
    paths = official_paths(clone, tree_blobs(clone, head))  # the tamper check
    result["head"] = head
    v_old = read_version(os.path.join(workspace, "VERSION"))
    v_new = read_version(os.path.join(clone, "VERSION"))
    if v_new is None:
        raise Stop("the clone has no valid VERSION")
    result.update(version_before=v_old, version_clone=v_new)
    state = reconciler_state()
    if isinstance(state, tuple):
        raise Stop(state[1])
    result["reconciler"] = state
    restart_record = os.path.exists(os.path.join(workspace, "state", "reconciler_stopped.json"))
    result["restart_stopped"] = restart_record
    pending = os.path.exists(pending_path(workspace))
    result["restart_pending"] = pending
    p = plan(clone, workspace, paths)
    result.update(p)
    if kucoin_self_wired(workspace, p["changed_here"]):   # --allow does not change it
        raise Stop("kucoin_self_wired")
    # What will actually be written. plan cannot know --allow yet, so it
    # answers for the case the agent normally runs — every changed-here file
    # replaced. apply knows, and a file the user asked to keep is never
    # written: restarting for it would cut a live order for nothing, on every
    # update, for as long as they keep it (and the outcome stays "partial").
    todo = p["old_official"] + p["changed_here"] + p["missing"]
    allow = set()
    if a.mode == "apply":
        allow = {x for x in a.allow.split(",") if x}
        unknown = allow - set(p["changed_here"])
        if unknown:
            raise Stop(f"--allow names files that are not changed here: {sorted(unknown)}")
        todo = p["old_official"] + [r for r in p["changed_here"] if r in allow] + p["missing"]
    touches_code = any(r.split("/")[0] in CODE_DIRS for r in todo)
    # A VERSION gap on its own is not a reason — a references-only update
    # bumps it too, and a restart cuts whatever the reconciler is placing.
    # It means "the previous update never finished" (U8) only when every
    # official file already equals the clone: someone copied them and never
    # got the restart or the VERSION write done. A restart that failed says
    # so itself, whatever is left to replace alongside it.
    # an owed 永豐 restart alone keeps VERSION behind too: that gap is not the reconciler's
    sinopac_pending = os.path.exists(os.path.join(workspace, SINOPAC_PENDING))
    unfinished = pending or (not (p["old_official"] or p["changed_here"] or p["missing"])
                             and v_old != v_new and sinopac_pending_version(workspace) != v_new)
    needs_restart = state == "running" and (touches_code or unfinished)
    result["needs_restart"] = needs_restart
    result["busy"] = trading_busy(workspace)
    if a.mode == "plan":
        result["outcome"] = "plan"
        return
    if needs_restart and not a.restart_ok:
        raise Stop("the reconciler is running and the restart was not agreed (--restart-ok)")
    kept = [r for r in p["changed_here"] if r not in allow]
    to_backup = [r for r in todo if os.path.lexists(os.path.join(workspace, r))]
    replaced, added, refused, backup_dir = [], [], [], None
    if to_backup:
        tag = f"{v_old or 'unknown'}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
        root = os.path.join(workspace, ".official-backup")
        os.makedirs(root, exist_ok=True)
        backup_dir = os.path.join(root, tag)
        try:
            os.mkdir(backup_dir)
        except FileExistsError:
            raise Stop(f"backup folder {tag} already exists") from None
        result["backup"] = os.path.relpath(backup_dir, workspace)
    if needs_restart:
        set_hold(workspace)  # main() drops it, whatever the copy or the restart does
        tw = drop_tw_deferred(clone, workspace)
        if tw:
            result["tw_deferred"] = tw
    for rel in todo:
        src, dst = os.path.join(clone, rel), os.path.join(workspace, rel)
        existed = os.path.lexists(dst)
        if existed and backup_dir is None:  # appeared between the plan and now
            refused.append({"path": rel, "error": "appeared after the plan: no backup folder"})
            continue
        try:
            if existed:
                bak = os.path.join(backup_dir, rel)
                os.makedirs(os.path.dirname(bak), exist_ok=True)
                shutil.copy2(dst, bak)
                if not same(dst, bak):
                    raise OSError("backup does not match the original")
            write_atomic(src, dst)
            (replaced if existed else added).append(rel)
        except OSError as e:
            refused.append({"path": rel, "error": f"{type(e).__name__}: {str(e)[:120]}"})
    result.update(replaced=replaced, added=added, kept=kept, refused=refused)
    if needs_restart:
        # a round already running when the hold went up may have written the file back
        tw = drop_tw_deferred(clone, workspace)
        if tw:
            result["tw_deferred_again"] = tw
    restarted = wait_until = None
    if needs_restart and any(x["path"].split("/")[0] in CODE_DIRS for x in refused):
        # lib/ or manager/ is now part new, part old: the new files may import
        # what the old ones lack, and a process started on that tree would not
        # come up. The running one still holds the old set whole and keeps
        # trading; the restart is owed like busy, to the run that writes the rest.
        restarted = "refused"
    elif needs_restart:
        gated = os.path.isfile(os.path.join(workspace, "manager", "reconciler.py")) and \
            "RESTART_STOP_PATH" in open(os.path.join(workspace, "manager", "reconciler.py"),
                                        encoding="utf-8", errors="replace").read()
        wait_until = time.time() + max(0, a.wait_busy)
        busy = wait_not_busy(workspace, a.wait_busy)
        result["busy"] = busy
        now = reconciler_state()
        if isinstance(now, tuple):
            # The same value is a Stop at the top of the run. "Unreadable"
            # (activating, a dbus hiccup, a timeout) is not "the user
            # stopped it": the daemon may well still be running the old
            # lib/, so it goes where a failed restart goes — VERSION stays
            # old and the record keeps the restart owed.
            restarted = "failed"
        elif now != "running":
            restarted = "not_running_anymore"  # stopped while files were copied: stays stopped
        elif restart_record and not gated:
            restarted = "skipped_not_gated"
        elif busy:
            # Not a safe moment: a leg is between order and fill. The files
            # are on disk; the record makes the next run restart, nobody asks.
            restarted = "busy"
        else:
            restarted = "ok" if restart_reconciler() else "failed"
    result["restart"] = restarted
    written = set(replaced) | set(added)
    refused_paths = {x["path"] for x in refused}
    for key, service, files in (("capital_worker", CAPITAL_SERVICE, set(CAPITAL_WORKER_FILES)), ("president_worker", PRESIDENT_SERVICE, set(PRESIDENT_WORKER_FILES))):
        if written & files and not refused_paths & files:
            result[key] = restart_read_worker(service)
    sinopac = restart_sinopac(workspace, written, refused_paths, sinopac_pending,
                              a.wait_busy if wait_until is None else max(0, wait_until - time.time()), result, v_new)
    if restarted in ("failed", "busy", "refused"):
        set_pending(workspace, v_new)
    elif restarted in ("ok", "not_running_anymore") or state != "running":
        drop_pending(workspace)
    complete = (not kept and not refused and restarted not in ("failed", "busy")
                and sinopac not in ("failed", "busy", "refused"))
    if complete and v_old != v_new:
        write_atomic(os.path.join(clone, "VERSION"), os.path.join(workspace, "VERSION"))
    result["version_written"] = complete and v_old != v_new
    result["version_after"] = read_version(os.path.join(workspace, "VERSION"))
    result["outcome"] = ("restart_failed" if restarted == "failed" else
                         "restart_deferred" if restarted in ("busy", "refused") else
                         "restart_failed" if sinopac == "failed" else
                         "restart_deferred" if sinopac == "busy" else
                         "partial" if not complete else
                         "updated" if (replaced or added or v_old != v_new) else "up_to_date")


if __name__ == "__main__":
    res = main()
    print(json.dumps(res, ensure_ascii=False))
    sys.exit(0 if res.get("outcome") in ("plan", "updated", "up_to_date") else 1)
