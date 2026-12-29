"""Where 群益's 身分證字號 + trading password actually live on a cloud box.

The runtime's `credentials` command (runtime/capital_connect.divert_credentials)
writes them to <base>/credentials/capital_vault.json — owned by and readable
only by Administrator, the identity the worker and the capital reconciler run
as — and leaves sentinels in .env (`capital_api_key=` empty,
`capital_password=vault:<fingerprint>`) so venue discovery keeps working. It is
a separate file for the 群益 order code only — out of .env, so strategies and
the agent do not pick it up in passing (SYSTEM could still take it on purpose).

Imported two ways: capital_worker.py runs as a bare script with lib/ on
sys.path (`import capital_vault`), order_capital.py as `lib.capital_vault`.
Keep it free of other lib imports (winreplace aside: stdlib only, same two ways).
"""
import contextlib
import hashlib
import hmac
import json
import logging
import os
import threading
import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt
try:
    if __package__ == "lib":  # never a same-named file elsewhere on sys.path
        from lib.winreplace import atomic_replace
    else:  # run as a script: lib/ is sys.path[0]
        from winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace
try:
    if __package__ == "lib":  # never a same-named file elsewhere on sys.path
        from lib.winreplace import load_json, read_retry
    else:  # run as a script: lib/ is sys.path[0]
        from winreplace import load_json, read_retry
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def read_retry(read, *args, **kwargs):
        return read(*args, **kwargs)

    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)


def _read_text(path):
    with open(path) as f:
        return f.read()

VAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "credentials", "capital_vault.json")
PW_PREFIX = "vault:"
# = runtime/capital_connect's "block" path: a login that answered 300/307,
# keyed on the credential fingerprint. Every login path here refuses to try
# again with the same credentials — three wrong passwords lock the account.
BLOCK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "state", "capital_login_block.json")
BLOCK_CODES = (300, 307)
# How long after an order the worker's next read must START before the
# reconciler trusts it to show that order (manager/reconciler.py's
# Read-Your-Writes guard), and how long the worker holds its early tick after
# the refresh flag. A read that began before the order, or too soon after the
# fill, still shows the old open interest — on 群益 sNewClose=2 a second close
# on that read opens the reverse. 20 s is 統一期貨's measured figure (its
# position query showed a live fill 12.0 s / 10.9 s after the send, 10-02);
# 群益's GetOpenInterest lag has not been timed — measure it on the next live
# round trip before trusting the margin.
ORDER_SETTLE_S = 20
# When this machine last sent a 群益 futures order — written by lib/order_capital
# for EVERY caller (reconciler, flatten, scripts), read by the reconciler on
# every round. Per process the last value is also kept in memory, so a failed
# disk write still covers the process that sent.
LAST_ORDER_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "state", "capital_last_order_at")
_last_order_mem = 0.0
# A marker still unreadable this long after the first failed read is not a replace in flight:
# 15 settle windows (5 min) is past any Defender hold and one reconciler heartbeat, so from
# then on the read raises — the reconciler counts it as a failed account read (notified,
# auto-halt) instead of skipping 群益 silently every round.
MARKER_UNREADABLE_MAX_S = ORDER_SETTLE_S * 15
_marker_unreadable_since = None


class MarkerUnreadable(RuntimeError):
    pass


def mark_order_sent():
    global _last_order_mem
    _last_order_mem = time.time()
    try:
        os.makedirs(os.path.dirname(LAST_ORDER_PATH), exist_ok=True)
        with open(LAST_ORDER_PATH + ".tmp", "w") as f:
            f.write(repr(_last_order_mem))
        atomic_replace(LAST_ORDER_PATH + ".tmp", LAST_ORDER_PATH)
    except OSError as e:
        logging.warning(f"capital: last-order marker not written ({type(e).__name__}) — "
                        f"other processes will not see this order")


def last_order_at():
    """Unix time of the last 群益 futures order sent on this machine, 0.0 if none. A marker that
    is there but unreadable counts as an order sent just now: the caller waits a round instead
    of trusting a position read that may predate another process's fill."""
    global _marker_unreadable_since
    try:
        disk = float(read_retry(_read_text, LAST_ORDER_PATH).strip() or 0)
    except FileNotFoundError:
        disk = 0.0
    except ValueError:  # not a number: when it was written still bounds the order, and expires
        try:
            disk = os.path.getmtime(LAST_ORDER_PATH)
        except OSError:
            disk = time.time()
    except OSError as e:
        now = time.time()
        if _marker_unreadable_since is None:
            _marker_unreadable_since = now
        if now - _marker_unreadable_since > MARKER_UNREADABLE_MAX_S:
            raise MarkerUnreadable(
                f"群益下單紀錄 {LAST_ORDER_PATH} 已 {int(now - _marker_unreadable_since)} 秒讀不到"
                f"({type(e).__name__}),群益部位無法確認是否已更新,本輪不下群益單 / the 群益 "
                f"last-order marker has been unreadable for {int(now - _marker_unreadable_since)} s; "
                f"群益 is not traded until it can be read") from e
        return max(now, _last_order_mem)
    _marker_unreadable_since = None
    return max(disk, _last_order_mem)


def fingerprint(login_id, password):
    """= runtime/capital_connect.vault_fingerprint (tests pin the two equal)."""
    return hashlib.sha256(f"capital-vault-v1\0{login_id}\0{password}".encode()).hexdigest()[:16]


BLOCK_UNREADABLE = 300  # = runtime/capital_connect: 群益 did not answer it (login_block says which it is)


def _read_block(login_id, password):
    """The block on these credentials, None when there is none. A block file that is there but
    unreadable is a block (code BLOCK_UNREADABLE): another wrong-password login can lock the
    account."""
    try:
        block = load_json(BLOCK, encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError:
        return {"code": BLOCK_UNREADABLE, "unreadable": "read"}
    except ValueError:
        block = None
    if not isinstance(block, dict):
        return {"code": BLOCK_UNREADABLE, "unreadable": "broken"}
    return block if block.get("fp") == fingerprint(login_id, password) else None


# ── one login at a time ──────────────────────────────────────────────────────
# A login that has had no answer for LOGIN_HOLD_S lets the next one go: SKCenterLib_Login cannot be
# given a limit, and a program hanging in it must not keep every close from logging in. The wait is
# longer than that, and well under runtime/hang_watch.HANG_STALL_S (an order leg waits inside it).
LOGIN_HOLD_S = 45
LOGIN_WAIT_S = 50


class LoginBusy(RuntimeError):
    """No login was made: another one on this machine is still waiting for 群益's answer."""
    login_busy = True


def _os_lock(fd, take):
    if fcntl:
        fcntl.flock(fd, (fcntl.LOCK_EX | fcntl.LOCK_NB) if take else fcntl.LOCK_UN)
    else:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK if take else msvcrt.LK_UNLCK, 1)


@contextlib.contextmanager
def login_turn():
    """One 群益 login at a time on this machine (worker, --once, orders), from reading the credentials
    and their block to the answer being recorded: two logins in flight would each send a password
    群益 is about to refuse. Yields the function that ends the turn early. An OS lock (flock /
    msvcrt), dropped by the OS when its holder dies. LoginBusy when it is not free in time. A lock
    file that cannot be opened does not stop a login: the block is still read before each."""
    path = _beside("capital_login.lock")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = read_retry(os.open, path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as e:
        logging.warning(f"capital: login lock not opened ({type(e).__name__}) — logging in without it")
        yield lambda: None
        return
    deadline = time.monotonic() + LOGIN_WAIT_S
    while True:
        try:
            _os_lock(fd, True)
            break
        except OSError:
            if time.monotonic() > deadline:
                os.close(fd)
                raise LoginBusy("群益 login not attempted: another login on this machine is still waiting "
                                "for its answer") from None
            time.sleep(0.1)
    ended, once = threading.Event(), threading.Lock()

    def end():
        with once:
            if ended.is_set():
                return
            ended.set()
            try:
                _os_lock(fd, False)
            except OSError:
                pass
            os.close(fd)

    threading.Thread(target=lambda: ended.wait(LOGIN_HOLD_S) or end(), daemon=True, name="capital-login-turn").start()
    try:
        yield end
    finally:
        end()


# Which password a login was made with, for the process that made it: a hash under a key drawn anew in
# each process, so it says nothing outside it. Kept in memory only.
_MARK_KEY = os.urandom(32)


def _mark(fp):
    return hmac.new(_MARK_KEY, fp.encode(), "sha256").digest()


def login_mark(login_id, password):
    return _mark(fingerprint(login_id, password))


def stored_mark(env):
    """login_mark of the credentials `env` points at now, without opening the vault (its sentinel
    carries their fingerprint). None when there are none."""
    env = {k.casefold(): v for k, v in env.items()}
    login_id, password = env.get("capital_api_key") or env.get("capital_id"), env.get("capital_password") or ""
    if password.startswith(PW_PREFIX):
        return _mark(password[len(PW_PREFIX):]) if password != PW_PREFIX else None
    return login_mark(login_id, password) if login_id and password else None


def _write_block(block):
    try:
        os.makedirs(os.path.dirname(BLOCK), exist_ok=True)
        with open(BLOCK + ".tmp", "w", encoding="utf-8") as f:
            json.dump(block, f)
        atomic_replace(BLOCK + ".tmp", BLOCK)
        return True
    except OSError:
        return False


def login_blocked(login_id, password, consume_retry=False):
    """The code that blocks a login with exactly these credentials, or None.
    consume_retry=True only from the onboarding probe (`--once`): a post-unlock
    retry the runtime granted (`allow_once` + `grant`) is taken by CREATING its
    claim file exclusively — of two probes racing for it, one wins — then the
    block is written back as spent, and only then is this one call let through."""
    return login_block(login_id, password, consume_retry)[0]


def login_block(login_id, password, consume_retry=False):
    """(login_blocked's code, None), or (BLOCK_UNREADABLE, why) when it is not 群益's answer: the
    block file is "broken", or could not be "read" this time."""
    block = _read_block(login_id, password)
    if not block:
        return None, None
    if block.get("unreadable"):
        return BLOCK_UNREADABLE, block["unreadable"]
    grant = block.get("grant")
    if consume_retry and block.get("allow_once") and isinstance(grant, str) and grant.isalnum():
        try:
            fd = os.open(f"{BLOCK}.claim-{grant}", os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
        except OSError:
            return block.get("code"), None  # another probe took it (or it cannot be claimed): no login
        if _write_block(dict(block, allow_once=False, unlock_used=True)):
            return None, None
    return block.get("code"), None


def block_login(login_id, password, code, auto=False):
    """`auto`: written by a login nobody is watching (the worker's loop, the order lib) — the
    block is then the user's P1 (venue_login_blocked), sent once. A probe's block is not: the
    user is looking at the answer. The runtime's own writer keeps only fp/code/at/unlock_used,
    so a block it rewrites is never sent (again)."""
    if code not in BLOCK_CODES:
        return
    prev = _read_block(login_id, password) or {}
    if prev.get("unreadable"):
        prev = {"unlock_used": True}  # unknown whether the one post-unlock retry was spent: assume it was
    block = {"fp": fingerprint(login_id, password), "code": code, "at": int(time.time()),
             "unlock_used": bool(prev.get("unlock_used"))}
    if auto:
        block["auto"] = True
    if _write_block(block) and auto:
        notify_stopped()


# 群益's two blocking answers → the class venue_login_blocked carries (api notify._LOGIN_BLOCK_REASON)
STOP_REASONS = {300: "PASSWORD", 307: "LOCKED"}


def _held_rows():
    """The last snapshot's rows as 'TXFK6 +2', or None. Read before the worker replaces the
    snapshot with ok=false; a notice retried later has none to give."""
    try:
        rows = load_json(os.path.join(os.path.dirname(BLOCK), "capital_account.json"),
                         encoding="utf-8").get("positions")
        out = [f"{str(r['symbol'])[:12]} {float(r['lots']) * (1 if r['side'] == 'buy' else -1):+g}"
               for r in rows if float(r.get("lots") or 0)][:10] if rows else None
        return out or None
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None


def notify_stopped(min_age=0):
    """The standing automatic block's P1, once. `min_age`: the reconciler's retry leaves the
    writer of a block this long to send it itself. Never raises: a notice must not cost a login."""
    try:
        block = load_json(BLOCK, encoding="utf-8")
        if not isinstance(block, dict) or not block.get("auto") \
                or time.time() - float(block.get("at") or 0) < min_age:
            return
        if block.get("notified"):   # sent, but the record of it did not land, or is from before it existed
            if not os.path.exists(_beside(TOLD)):
                _write_beside(TOLD, {"at": block.get("at")})
            return
        if __package__ == "lib":
            from lib.events import emit
        else:  # run as a script: lib/ is sys.path[0]
            from events import emit
        if emit("venue_login_blocked", venue="capital", reason=STOP_REASONS.get(block.get("code"), "UNKNOWN"),
                positions=_held_rows()) is not None:
            _write_beside(TOLD, {"at": block.get("at")})
            _write_block(dict(block, notified=True))
    except (OSError, ValueError, TypeError, ImportError):
        pass


# Two files beside BLOCK, both dropped with the binding (runtime/capital_connect.drop_vault):
# TOLD  the user was told of a stop. Kept apart from the block, which another answer rewrites and an
#       answer past the password check clears although that login did not get through.
# HOLD  a stop whose block is gone (new password saved, or the confirming login passed) while the
#       order program is not back yet: the report's `login_stop` goes on with it. Written by the runtime.
TOLD = "capital_login_told.json"  # = runtime/capital_connect's "told" path
HOLD = "capital_login_hold.json"  # = runtime/capital_connect's "hold" path
_READS_MAX_AGE_S = 300  # = lib/account_capital._STALE_S


def _beside(name):
    return os.path.join(os.path.dirname(BLOCK), name)


def _write_beside(name, doc):
    path = _beside(name)
    tmp = f"{path}.{os.getpid()}.tmp"  # the worker, the order program and a probe may all write
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        atomic_replace(tmp, path)
        return True
    except OSError:
        return False


def _worker_reads(since):
    """The account worker reads, and has since the stop was held; not while capital_finish restarts it
    (runtime/capital_connect's `worker` step), nor once that restart failed: it is its own login then."""
    try:
        snap = load_json(_beside("capital_account.json"), encoding="utf-8")
        read_at = float(snap.get("read_at") or 0)
        if snap.get("ok") is not True or read_at <= since or time.time() - read_at > _READS_MAX_AGE_S:
            return False
        try:
            step = load_json(_beside("capital_connect.json"), encoding="utf-8").get("worker") or {}
        except FileNotFoundError:
            return True
        return step.get("status") != "running" and not (step.get("status") == "failed" and (step.get("at") or 0) >= since)
    except (OSError, ValueError, AttributeError, TypeError):
        return False


def login_up(began, by):
    """After a login that got all the way through (certificate and accounts too). `began`: when it
    started; `by`: "probe" (--once), "worker" (its loop) or "orders" (lib/order_capital). "sent" is an
    order 群益 took on a login made before (`began` = now): that login never ended either, so nobody would
    log in again; it says nothing to the user, a login that got through does.
    A stop the user was told of: one venue_login_recovered, whoever logs in first. The held stop ends
    when the worker is back, or when the order program logged in while the worker reads (a worker
    that never stopped does not log in again): orders go then, closes too. False: something is left
    to do, call again. Never raises."""
    try:
        done = by == "sent" or _tell_recovered()
        if by == "probe":
            return done
        try:
            hold = load_json(_beside(HOLD), encoding="utf-8")
        except FileNotFoundError:
            return done
        except ValueError:
            hold = {}
        hold = hold if isinstance(hold, dict) else {}
        since = float(hold.get("since") or 0)
        if began < since or (by != "worker" and not _worker_reads(since)):
            return done
        read_retry(os.remove, _beside(HOLD))
        return done
    except (OSError, ValueError, TypeError):
        return False


def _tell_recovered():
    try:
        told = load_json(_beside(TOLD), encoding="utf-8")
    except FileNotFoundError:
        return True
    except ValueError:
        told = {}
    try:
        read_retry(os.remove, _beside(TOLD))  # of several programs logging in at once, the one that takes it tells
    except FileNotFoundError:
        return True
    try:
        if __package__ == "lib":
            from lib.events import emit
        else:  # run as a script: lib/ is sys.path[0]
            from events import emit
        if emit("venue_login_recovered", venue="capital") is not None:
            return True
    except (OSError, ValueError, TypeError, ImportError):
        pass
    _write_beside(TOLD, told)
    return False


def stopped(env):
    """The 300/307 that stops every login with this machine's 群益 credentials, or None — also
    None when the credentials cannot be resolved (the desktop's not handed over yet)."""
    try:
        login_id, password = resolve(env)
    except RuntimeError:
        return None
    if not login_id or not password:
        return None
    return login_blocked(login_id, password)


# Answers that come only after 群益 has checked the password: the password is
# fine, so a block on these credentials goes. Anything unknown (connection or
# server errors, 9996 old component, …) proves nothing and leaves it in place.
PASSWORD_OK_CODES = (0, 2003, 321, 507, 600, 602, 604)


def record_login(login_id, password, code, auto=False):
    """Right after SKCenterLib_Login, in every login path: 300/307 blocks these
    credentials; a PASSWORD_OK_CODES answer clears their block (a post-unlock
    retry that got past the password but failed later must not leave the user
    stuck behind a spent 307); any other code leaves the block as it is.
    `auto`: see block_login."""
    if code in BLOCK_CODES:
        block_login(login_id, password, code, auto=auto)
    elif code in PASSWORD_OK_CODES:
        clear_block(login_id, password)


def clear_block(login_id, password):
    """After a successful login: drop the block for exactly these credentials
    (and its claim files) — a probe the runtime gave up on (timeout) must not
    leave a stale block behind a working login."""
    import glob
    if _read_block(login_id, password) is None:
        return
    for path in [BLOCK] + glob.glob(BLOCK + ".claim-*"):
        try:
            os.remove(path)
        except OSError:
            pass


# Where SKCOM lives and logs. Cloud boxes: C:\skcom\x64 (capital_setup.ps1, unchanged), SKCOM's own
# default log location. Desktop (BLAVE_AGENT_LOCAL=1): under the signed-in user's %LOCALAPPDATA% —
# C:\ root is writable by every local account (a planted or swapped DLL would run inside the
# processes holding the credentials), and SKCOM's own log carries the national ID in plain text.
# = runtime/capital_local.local_dir (tests/check_capital_local.py pins the two equal).
CLOUD_SKCOM_DIR = r"C:\skcom\x64"


def local_dir():
    """<%LOCALAPPDATA%>\Blave\capital on the desktop, None on a cloud box."""
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1" or not os.environ.get("LOCALAPPDATA"):
        return None
    return os.path.join(os.environ["LOCALAPPDATA"], "Blave", "capital")


def skcom_dll():
    d = local_dir()
    return os.path.join(d, "skcom", "x64", "SKCOM.dll") if d else CLOUD_SKCOM_DIR + "\\SKCOM.dll"


def set_log_path(center):
    """Before the login: SKCOM's log (it has the national ID) goes to the user's own folder on the
    desktop — deleted with the binding (runtime/capital_local.drop_local). Cloud: left as it was."""
    d = local_dir()
    if not d:
        return
    log = os.path.join(d, "log")
    os.makedirs(log, exist_ok=True)
    center.SKCenterLib_SetLogPath(log)


# Desktop app (runtime/capital_local.py): no vault file — the daemon holds the
# real values and hands each child ONE stdin line ({capital_api_key,
# capital_password}); the reconciler gets the same keys inside its combined line
# (runtime/local_daemon.run_reconciler → use_local_secrets).
STDIN_FLAG = "BLAVE_CAPITAL_STDIN"
_LOCAL = None


def use_local_secrets(d):
    global _LOCAL
    _LOCAL = {k: d[k] for k in ("capital_api_key", "capital_password") if isinstance(d, dict) and isinstance(d.get(k), str)}


def _read_stdin_line(fd=0, limit=8192):
    """One line off the raw fd, byte by byte: nothing may stay buffered for a later reader."""
    out = bytearray()
    while len(out) < limit:
        b = os.read(fd, 1)
        if not b or b == b"\n":
            break
        out += b
    return out.decode("utf-8", "replace").strip()


def _local_secrets():
    if _LOCAL is None and os.environ.get(STDIN_FLAG) == "1":
        os.environ.pop(STDIN_FLAG, None)  # read once; a child of ours must not wait on it
        try:
            d = json.loads(_read_stdin_line() or "{}")
        except (OSError, ValueError):
            d = {}
        use_local_secrets(d)
    return _LOCAL


def resolve(env):
    """_resolve(env), its id remembered so that no text of this process shows it (president_vault.mask_id)."""
    login_id, password = _resolve(env)
    try:
        if __package__ == "lib":
            from lib import president_vault
        else:   # run as a script: the copy the worker masks with, not a second one
            import president_vault
        president_vault.remember_id(login_id)
    except (ImportError, AttributeError):   # half-updated workspace: the shapes alone
        pass
    return login_id, password


def _resolve(env):
    """(login_id, password) for SKCOM login from a parsed .env mapping; the
    vault when .env holds the sentinel. (None, None) when nothing is bound."""
    env = {k.casefold(): v for k, v in env.items()}  # the desktop may send CAPITAL_API_KEY
    login_id = env.get("capital_api_key") or env.get("capital_id")
    password = env.get("capital_password")
    if not (password or "").startswith(PW_PREFIX):
        return login_id, password
    local = _local_secrets()
    if local is not None or os.environ.get("BLAVE_AGENT_LOCAL") == "1":
        local = local or {}
        lid, lpw = local.get("capital_api_key"), local.get("capital_password")
        if not lid or not lpw:
            raise RuntimeError("群益 credentials were not handed over by the Blave app — open the app (自動下單) and try again")
        # a line from an older bind must never log in: three wrong passwords lock the account
        if PW_PREFIX + fingerprint(lid, lpw) != password:
            raise RuntimeError("群益 credentials handed over do not match this computer's binding — reconnect 群益 in the app")
        return lid, lpw
    try:
        with open(VAULT, encoding="utf-8") as f:
            v = json.load(f)
    except PermissionError:
        raise RuntimeError("capital credentials vault not readable by this identity — "
                           "群益 code must run as Administrator (NSSM worker / schtasks vehicle)")
    except (OSError, ValueError) as e:
        raise RuntimeError(f"capital credentials vault unreadable ({type(e).__name__}) — rebind 群益")
    return v.get("capital_api_key"), v.get("capital_password")
