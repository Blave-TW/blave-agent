"""富邦期貨 (Fubon) futures worker — the machine's one fubon_neo login. Desktop only.

Measured on 富邦's public test environment (SDK 2.5.0, 2026-12-23); a real account has not been run. While
lib/venue_traits' _FUBON_READ is off this worker does not log in at all; with it on and _FUBON_MODES empty it logs in and
reads, and takes no order.

One process holds the login (the desktop daemon's child): it reads margin + positions into
state/fubon_account.json (lib/account_fubon only reads that file) and sends the orders lib/order_fubon hands it as
request files in state/fubon_orders/. No other file imports fubon_neo (tests/check_fubon_futures.py scans).

What the SDK does, and what that costs here:
- it keeps a log of its own in the cwd. A plain FILE named `log` at the workspace root holds that place and keeps it
  from writing one (measured, macOS; Windows not yet): never remove it. The cwd stays the workspace: lib/guard's HALT,
  restart stop and audit are relative paths. A folder there already: no login (SDK_LOG), never deleted here.
- it prints too: fds 1 and 2 go through quiet_sdk before fubon_neo is imported.
- no call takes a timeout: every one runs on the caller thread and is given up after CALL_TIMEOUT_S; the process then
  answers the request it holds and ends (SESSION_LOST_EXIT), the supervisor starts the next. A native call that keeps
  the interpreter lock stops the main thread too: the heartbeat goes stale and the daemon ends the process.
- a logged-out session does not raise: is_success False, 「帳號類別錯誤」. Never read as "no positions".
- order and fill reports are the whole account's, on every login: only the order's own are counted, matched by its
  seq_no / order_no, by the user_def of this one send until those are known (a report can come before place_order
  returns).
- is_success True and status 10 are not fills; status 10 can also be the last word on a partly filled market IOC.

Reads: in session, positions every POS_S and margin every MARGIN_S; one positions read just before each session and
one after it. A fill on the account brings the next one forward, at least EARLY_GAP_S after the last and never inside
a send's settle window. No daily budget (富邦 publishes none); the calls are counted into the snapshot. The contract
list is read with every positions read: one from the morning would send a settlement evening's entry to the settled
month. After a login the snapshot stays `waiting: login` until two reads LOGIN_CONFIRM_S apart agree.

A failed login is retried only when it is known to pass by itself (TRANSIENT_RE, a dropped connection); anything else
stops the worker until the user confirms a login (--once): how many wrong tries lock an account is not published.
One exception: credentials that have logged in before get UNKNOWN_TRIES more goes at a message nobody has seen, and
one met while the market is shut is not counted, only tried again before the next session (the early-morning
maintenance has not been seen yet).

Credentials: lib/fubon_vault.resolve, the first line on stdin. STOP_ON_EOF=1 makes the closing of stdin the stop
request, taken between requests, never mid-order.

Run: python lib/fubon_worker.py          (daemon)
     python lib/fubon_worker.py --once   (one login + read → state/fubon_probe.json)
"""
import os
import sys

# Before any other import, in the process itself (not when a test imports this file): the workspace folders come
# off sys.path and only lib/ is reachable from the workspace, through lib/secret_imports.py. Same block in the
# other broker workers, manager/reconciler.py and manager/flatten.py.
if __name__ == "__main__" and not __package__:
    _WS = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    _OWN = {os.path.normcase(os.path.realpath(d)) for d in (_WS, os.path.join(_WS, "lib"), os.path.join(_WS, "manager"))}
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.realpath(p or os.curdir)) not in _OWN]
    import runpy
    _imports = runpy.run_path(os.path.join(_WS, "lib", "secret_imports.py"))
    _imports["install"](_WS, _imports["SCRIPT_SIBLINGS"])

import collections
import contextlib
import hashlib
import json
import math
import queue
import re
import secrets
import signal
import stat
import string
import threading
import time

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if not any(type(f).__name__ == "WorkspaceLibFinder" for f in sys.meta_path) and WORKSPACE not in sys.path:  # imported by a test; a run has the finder
    sys.path.append(WORKSPACE)

from lib import events, fubon_vault, guard, president_contracts as contracts, president_vault, tw_clock, venue_traits  # noqa: E402
from lib.winreplace import atomic_replace, load_json, read_retry  # noqa: E402

STATE = os.path.join(WORKSPACE, "state")
OUT_PATH = os.path.join(STATE, "fubon_account.json")
PROBE_PATH = os.path.join(STATE, "fubon_probe.json")
STOP_PATH = fubon_vault.LOGIN_STOPPED_PATH  # the reconciler skips 富邦 while it exists
TAGS_PATH = os.path.join(STATE, "fubon_order_tags.json")
# the same derivations as lib/order_fubon.py (producer side)
ORDERS_DIR = os.path.join(STATE, "fubon_orders")
REFRESH_FLAG = os.path.join(STATE, "fubon_refresh")
HEARTBEAT_PATH = os.path.join(STATE, "heartbeat", "fubon_worker")
RETRY_PATH = os.path.join(STATE, "fubon_login_retry.json")
# {key_fp}: these credentials have logged in once (UNKNOWN_TRIES)
LOGIN_OK_PATH = os.path.join(STATE, "fubon_login_ok.json")
# {salt}: this machine's own random half of account_fp, kept across an unbind so the same account reads the same again
SALT_PATH = os.path.join(STATE, "fubon_account_salt.json")
# an announced outage that ended in a good read: the reconciler sends its exchange_recovered
RECOVERED_PATH = os.path.join(STATE, "fubon_recovered.json")
# this worker's own limit orders (lib/execute's chase), written before each goes out; no other process writes it
RESTING_PATH = os.path.join(STATE, "fubon_resting.json")
# …and its market orders that ended with no answer (Told), the same way
SENT_PATH = os.path.join(STATE, "fubon_sent.json")
# = lib/venue_traits fubon bound_marker: written by every start past the gate, never removed
ENABLED_PATH = os.path.join(STATE, "fubon_futures_enabled.json")
# = runtime/fubon_service.WANTED: written by the connect flow's last step, removed on rebind / unbind
WANTED_PATH = os.path.join(STATE, "fubon_worker_wanted.json")
SDK_LOG_PATH = os.path.join(WORKSPACE, "log")

SDK_VERSION = "2.5.0"  # any other is refused before a login: the `log` file is measured on this one alone
CALL_TIMEOUT_S = 20.0  # < lib/order_fubon.WORKER_STALE_S: a call this long never reads as a dead worker
POLL_S = 60          # the snapshot's restamp, and the `log` file's re-check
POS_S = 60
MARGIN_S = 300
EARLY_GAP_S = 15     # a fill's early read this long after the last one started: a burst of fills in 富邦's app is one read
FAIL_RETRY_S = 15
PRE_LOGIN_LEAD_S = 300
LOGIN_CONFIRM_S = 30
# waits after the 1st..5th unanswered login in a row, then LOGIN_RETRY_LONG_S for good (= 永豐's)
LOGIN_RETRY_S = (60, 120, 240, 480, 600)
LOGIN_RETRY_LONG_S = 1800
UNKNOWN_TRIES = 2
UNREACHABLE_AFTER_S = 1500
UNREACHABLE_P1_AT_S = 30 * 60   # = api agent_events.UNREACHABLE_P1_MIN
UNREACHABLE_REPEAT_S = 7200
LOGIN_STABLE_S = 1800
READ_RELOGIN_S = 1800   # reads failing this long after a good login: the session counts as gone
EMPTY_HOLD_S = UNREACHABLE_AFTER_S + 100   # < READ_RELOGIN_S, and the user was told by then that the account does not read
REQUEST_CHECK_S = 0.5
QUERY_EVERY_S = 1.0     # the order query while a send is settled (富邦's limit: 5 account queries a second)
PARTIAL_QUIET_S = 3.0   # an in-session market IOC partly filled and unchanged this long is over
SEND_MARGIN_S = 5.0
LOGOUT_WAIT_S = 15.0
ORDER_FILES_MAX_AGE_S = 86400
CARRY_MAX_S = 4 * 86400
LOGIN_STOPPED_EXIT = 3
UNVERIFIED_EXIT = 4
STATE_EXIT = 5
NOT_BOUND_EXIT = 6
SESSION_LOST_EXIT = 7
CLOSE_LEAD_S = 60       # no limit order rests this long before the session closes
RUN_SILENT_S = 90       # a run nobody asked about this long is over: its process is gone
LIST_EVERY_S = 10.0     # the order list while a limit order rests: a report can be missed
ABSENT_AFTER_S = 150.0  # an order may take over a minute to be listed
PULL_WAIT_S = 4.0       # a cancel's end is looked for this long
PULL_AGAIN_S = 20.0
RESTING_KEEP_S = 4 * 86400
RESTING_OPEN_KEEP_S = 30 * 86400   # a record with lots still to be told or booked; manager/reconciler FUBON_SETTLED_KEEP_S outlasts it
BOOK_LIVE_S = 45.0      # 富邦 sends a heartbeat every 30 s: a stream silent longer is not live
BOOK_SNAPSHOT_MAX_S = 600.0
STOP_ON_EOF = "BLAVE_FUBON_STOP_ON_EOF"
SESSION_LOST_ERR = "富邦連線中斷"
_STOP = threading.Event()  # set by _watch_stdin; read only between requests
VERIFIED = venue_traits.readable(venue_traits.FUBON)                        # it logs in and reads
TRADES = "futures" in venue_traits.verified_modes(venue_traits.FUBON)       # it takes order requests
CHASES = TRADES and bool(venue_traits.has("fubon", "limit_chase"))   # …and limit orders that rest, for an entry
ROOTS = contracts.ROOTS
# 富邦's account symbol → the TAIFEX root. Whole symbols only: a weekly mini is FIMTX4 with the same expiry month.
# FITM is from one public account's print-out (2024); the test environment lists no TMF (real-account run R3)
SYMBOLS = {"FITX": "TXF", "FIMTX": "MXF", "FITM": "TMF"}

# ── nothing personal leaves this process ─────────────────────────────────────
# The national id's shapes: president_vault.ID_PATTERN (a half-updated workspace's older one has only sanitize)
_mask_id = getattr(president_vault, "mask_id", lambda text: president_vault.sanitize(text, None))
_URL_RE = re.compile(r"\b(?:https?|wss?)://[^\s'\"<>]+", re.IGNORECASE)
_FIELD_RE = re.compile(
    r"""((?:\\?['"])?\b(?:idno|personal_id|person_id|account|account_id|branch_no|name|brdt|token?|value|api_key|"""
    r"""ca_password|ca_path|cert_path|cert_pass|password)\b(?:\\?['"])?\s*[:=]\s*)"""
    r"""(?:\\?(['"]).*?\\?\2|[^'",\s)}\]]+)""", re.IGNORECASE)
_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9+=_.-])(?=[A-Za-z0-9+_.-]*\d)(?=[A-Za-z0-9+_.-]*[A-Za-z])"
                       r"[A-Za-z0-9+_.-]{24,}={0,2}(?![A-Za-z0-9+=_-])")
_SECRETS = set()   # this login's own values: the futures account is 7 digits, which no shape above catches


# from a login's start until it names its accounts, any 7 digits may be one that is not remembered yet
_ACCOUNT_RE = re.compile(r"(?<!\d)\d{7}(?!\d)")
_LOGIN_OPEN = threading.Event()


def remember_secrets(*values, any_length=()):
    """`any_length`: what the user chose (the certificate password, its path), masked however short it is."""
    _SECRETS.update(str(v) for v in any_length if str(v or "").strip())
    for v in values:
        v = str(v or "").strip()
        if len(v) >= 6 or (len(v) >= 2 and not v.isascii()):   # a Chinese name is 2-4 characters
            _SECRETS.add(v)


def redact(text):
    """The national id, the futures account, the name and the credentials out of anything the worker writes."""
    # the remembered values first: a path with the national id in it is no longer that path once the id is masked.
    # One pass, longest first. A short one only as a word of its own: "1" must not eat the digits of an error code
    known = [re.escape(v) if len(v) >= 6 or not v.isascii() else rf"(?<![A-Za-z0-9]){re.escape(v)}(?![A-Za-z0-9])"
             for v in sorted(tuple(_SECRETS), key=len, reverse=True)]
    text = re.sub("|".join(known), "<redacted>", str(text)) if known else str(text)
    if _LOGIN_OPEN.is_set():
        text = _ACCOUNT_RE.sub("<redacted>", text)
    text = _URL_RE.sub("<url>", _mask_id(text))
    return _TOKEN_RE.sub("<redacted>", _FIELD_RE.sub(lambda m: f"{m.group(1)}<redacted>", text))


class quiet_sdk:
    """fds 1 and 2 through a pipe each, every line masked by redact() before it reaches the original fd (what
    native code writes included). A process without usable fds 1/2 is left as is: nothing can print there."""
    on = False   # _sdk() refuses to import the SDK while it is not

    def __enter__(self):
        self._saved, self._threads = [], []
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except (OSError, ValueError, AttributeError):
            pass
        try:
            for fd in (1, 2):
                saved = os.dup(fd)
                r, wfd = os.pipe()
                os.dup2(wfd, fd)
                os.close(wfd)
                self._saved.append((fd, saved))
                t = threading.Thread(target=self._pump, args=(r, saved), daemon=True)
                t.start()
                self._threads.append(t)
        except OSError:
            self._restore()
        quiet_sdk.on = True
        return self

    @staticmethod
    def _pump(r, out):
        # never stops reading before EOF: a pump that quits would block every later write once the pipe fills
        buf = b""
        while True:
            try:
                chunk = os.read(r, 65536)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            lines = buf.split(b"\n")
            buf = lines.pop()
            if len(buf) > 65536:
                lines.append(buf)
                buf = b""
            for ln in lines:
                try:
                    os.write(out, redact(ln.decode("utf-8", "replace")).encode("utf-8") + b"\n")
                except OSError:
                    pass
        if buf:
            try:
                os.write(out, redact(buf.decode("utf-8", "replace")).encode("utf-8"))
            except OSError:
                pass
        try:
            os.close(r)
        except OSError:
            pass

    def _restore(self):
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except (OSError, ValueError, AttributeError):
            pass
        for fd, saved in self._saved:
            os.dup2(saved, fd)  # the pipe's last write end closes: its pump reads EOF
        for t in self._threads:
            t.join(2)
        for (_, saved), t in zip(self._saved, self._threads):
            if not t.is_alive():  # a live pump keeps writing to it; a reused fd number would get that
                os.close(saved)
        self._saved, self._threads = [], []

    def __exit__(self, *exc):
        quiet_sdk.on = False
        self._restore()
        return False


def _utf8_console():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def _exit_on_signals():
    """SIGTERM and SIGBREAK unwind like Ctrl-C, so the finally blocks log out."""
    def stop(signum, _frame):
        raise SystemExit(0)
    for name in ("SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, stop)
            except (ValueError, OSError):
                pass


def _log(msg):
    """Never raises: a line that cannot be written (a full disk) changes nothing — what is said of an order already
    sent, the worker serving on, the code it exits with."""
    try:
        print(f"[fubon_worker] {redact(msg)}", flush=True)
    except Exception:  # noqa: BLE001
        pass


def _sanitize(e):
    return redact(f"{type(e).__name__}: {e}")[:200]


def _atomic_write(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    atomic_replace(tmp, path)


def _read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _read_env(path):
    env = {}
    try:
        text = read_retry(_read_text, path)
    except FileNotFoundError:
        return env
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("'\"")
    return env


def creds():
    return fubon_vault.resolve(_read_env(os.path.join(WORKSPACE, ".env")))


def _bound_key():
    """.env's fubon_api_key stand-in now: changes on an unbind (gone) or a rebind (another key)."""
    try:
        return _read_env(os.path.join(WORKSPACE, ".env")).get("fubon_api_key", "")
    except OSError:
        return None  # unreadable this time (Windows mid-replace): not taken as an unbind


def _name(v):
    """'Buy' from BSAction.Buy or a plain string."""
    return str(v if v is not None else "").rsplit(".", 1)[-1]


# ── the SDK's own log ────────────────────────────────────────────────────────

class LoginError(RuntimeError):
    """`reason`: the venue_login_blocked class."""

    def __init__(self, msg, reason="UNKNOWN"):
        super().__init__(msg)
        self.reason = reason


def hold_sdk_log():
    """True while the workspace root's `log` is a plain file, made here when there is none. False: something else is
    there (a folder of the SDK's own logs, a link), left as it is — or it could not be made."""
    try:
        return stat.S_ISREG(os.lstat(SDK_LOG_PATH).st_mode)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    try:
        os.close(os.open(SDK_LOG_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600))
        return True
    except OSError:
        return False


# ── one session ──────────────────────────────────────────────────────────────

class SdkStuck(RuntimeError):
    """An SDK call did not come back within CALL_TIMEOUT_S: the process ends once its request is answered."""


class SessionGone(RuntimeError):
    """The login is no longer there (an event, or 「帳號類別錯誤」 from a query)."""


class ReadFailed(RuntimeError):
    """富邦 answered a query with is_success False."""


GONE_TEXT = "帳號類別錯誤"
NOT_SIGNED_TEXT = "無簽署"   # 富邦's signing guide for the securities side; the futures wording is not measured
NO_KEY_TEXT = "APIKEY尚未申請"
TESTED_TEXT = "權限將於隔日自動開通"   # measured with a password login; a key login has not been seen to say it
# known to pass by themselves (富邦's docs); nothing else is retried
TRANSIENT_RE = re.compile(r"連線限制|流量控管")
KEY_REVOKED_EVENT, DROPPED_EVENTS = "304", ("300", "301")

_FIELDS = ("seq_no", "order_no", "symbol", "expiry_date", "buy_sell", "lot", "after_lot", "filled_lot", "filled_money",
           "status", "user_def", "error_message", "filled_no", "filled_price", "is_pre_order", "last_time")


def _number(v):
    """A lot or money column, or None when 富邦 left it blank: not known, never 0."""
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _row(o):
    return {k: getattr(o, k, None) for k in _FIELDS}


class Session:
    """One login: the SDK object, its futures account, and what the callbacks brought. The callbacks run on the SDK's
    own thread and only note; everything is acted on by the main loop."""

    def __init__(self):
        self.sdk = self.acct = self.quotes = None
        self.gone = None            # why this session is over: 'KEY_REVOKED' / 'dropped' / 'stuck'
        self.opened_at = time.time()
        self.fill_at = 0.0          # the last fill on the account, anyone's
        self._followed = ()         # the orders whose reports are kept (follow); replaced whole, never changed in place
        self.wake = threading.Event()
        self.book = None            # Book, from the first limit run on
        self._jobs = queue.SimpleQueue()
        self._stuck = False
        threading.Thread(target=self._run, daemon=True, name="fubon-sdk").start()

    def _run(self):
        while True:
            fn, args, kw, box, done = self._jobs.get()
            try:
                box["ok"] = fn(*args, **kw)
            except BaseException as e:  # noqa: BLE001 — handed to the caller
                box["err"] = e
            done.set()

    def call(self, what, fn, *args, **kw):
        if self._stuck:
            raise SdkStuck(f"{what}: the SDK is not answering")
        _beat()
        box, done = {}, threading.Event()
        self._jobs.put((fn, args, kw, box, done))
        if not done.wait(CALL_TIMEOUT_S):
            self._stuck, self.gone = True, self.gone or "stuck"
            raise SdkStuck(f"{what}: no answer in {CALL_TIMEOUT_S:.0f} s")
        if "err" in box:
            raise box["err"]
        return box["ok"]

    def ask(self, what, fn, *args):
        """A query's data; SessionGone / ReadFailed when 富邦 says it did not work."""
        r = self.call(what, fn, *args)
        if getattr(r, "is_success", False) is not True:
            msg = str(getattr(r, "message", "") or "")
            if GONE_TEXT in msg:
                self.gone = self.gone or "dropped"
                raise SessionGone(f"{what}: {msg}")
            raise ReadFailed(f"{what}: {msg or 'refused with no message'}")
        return r.data

    def on_event(self, code, _msg=None):
        code = str(code)
        if code == KEY_REVOKED_EVENT:
            self.gone = "KEY_REVOKED"
        elif code in DROPPED_EVENTS:
            self.gone = self.gone or "dropped"
        self.wake.set()

    def on_report(self, kind):
        def note(_code, content=None):
            if content is None:
                return
            if kind == "fill":
                self.fill_at = time.time()
            for sent in self._followed:
                sent.reports.append((kind, _row(content)))
            self.wake.set()
        return note

    @contextlib.contextmanager
    def follow(self, sent):
        """Inside it `sent` gets every report that comes in, another order's send or end notwithstanding; an earlier one
        never: 富邦 may use an order number again on another day."""
        self.track(sent)
        try:
            yield
        finally:
            self.untrack(sent)

    def track(self, sent):
        self._followed += (sent,)

    def untrack(self, sent):
        self._followed = tuple(x for x in self._followed if x is not sent)


_MODULES = None


def _sdk():
    """(fubon_neo.sdk, fubon_neo.constant), imported nowhere else in the repo — and only behind quiet_sdk and the
    `log` file."""
    global _MODULES
    if _MODULES is not None:
        return _MODULES
    if not quiet_sdk.on:
        raise RuntimeError("fubon_neo is imported only once its output is masked")
    if not hold_sdk_log():
        raise LoginError("a folder named `log` in the workspace holds the SDK's own logs — nothing logged in", "SDK_LOG")
    version = _sdk_version()
    if version != SDK_VERSION:
        raise LoginError(f"fubon-neo {version or '(not installed)'} installed — the 富邦 worker runs on "
                         f"{SDK_VERSION} only; nothing logged in", "VERSION")
    try:
        import fubon_neo.constant as constant
        import fubon_neo.sdk as sdk
    except ImportError as e:
        raise LoginError(f"fubon-neo does not load: {_sanitize(e)}", "VERSION") from None
    _MODULES = (sdk, constant)
    return _MODULES


def _sdk_version():
    from importlib import metadata
    try:
        return metadata.version("fubon-neo")
    except metadata.PackageNotFoundError:
        return None


def futures_account(accounts):
    """The login's one futures account; none or several are the user's to sort out, never guessed."""
    fut = [a for a in accounts or [] if str(getattr(a, "account_type", "")) == "futopt"]
    if not fut:
        raise LoginError("login returned no futures account", "NO_FUTURES")
    if len(fut) > 1:
        raise LoginError(f"login returned {len(fut)} futures accounts — which one is not guessed", "MULTI_ACCOUNT")
    return fut[0]


def open_session(make_sdk, do_login):
    """Session with `make_sdk()` logged in by `do_login(sdk)`; logged out again on every failure path."""
    s = Session()
    try:
        s.sdk = s.call("connect", make_sdk)
        s.sdk.set_on_event(s.on_event)
        s.sdk.set_on_futopt_order(s.on_report("order"))
        s.sdk.set_on_order_futopt_changed(s.on_report("order"))
        s.sdk.set_on_futopt_filled(s.on_report("fill"))
        _LOGIN_OPEN.set()
        r = s.call("login", do_login, s.sdk)
        if getattr(r, "is_success", False) is not True:
            msg = str(getattr(r, "message", "") or "")
            if NOT_SIGNED_TEXT in msg:   # also while 富邦 still reviews the signature
                raise LoginError("the API agreement is not signed, or not active yet", "NOT_SIGNED")
            if NO_KEY_TEXT in msg:
                raise LoginError("富邦 finds no such API key", "NO_KEY")
            if TESTED_TEXT in msg:
                raise LoginError("the connection test passed, access opens the next day", "TESTED")
            raise LoginError(msg or "login refused with no message")
        for a in r.data or []:
            remember_secrets(getattr(a, "account", None), getattr(a, "name", None))
        _LOGIN_OPEN.clear()
        s.acct = futures_account(r.data)
        try:   # the contract list and the bars: without them no entry, the closes and the account go on
            s.call("quote login", s.sdk.init_realtime)
            s.quotes = s.sdk.marketdata.rest_client.futopt
        except SdkStuck:
            raise
        except Exception as e:  # noqa: BLE001
            _log(f"quote login failed: {_sanitize(e)} — no contract list, so no entries")
        return s
    except BaseException:
        close_session(s, 5.0)
        raise


def close_session(s, wait_s=LOGOUT_WAIT_S):
    """Logged out within wait_s; a session already gone must not hold the exit (the process ends with os._exit)."""
    if s is None or s.sdk is None or s._stuck:
        return

    def out():
        try:
            s.sdk.logout()
        except Exception:  # noqa: BLE001
            pass
    t = threading.Thread(target=out, daemon=True, name="fubon-logout")
    t.start()
    t.join(wait_s)


def login(c):
    path = c["fubon_ca_path"]
    names = {path, os.path.basename(path)}
    remember_secrets(c["fubon_api_key"], c["fubon_person_id"],   # a Windows path also as JSON and repr() write it
                     any_length=(c["fubon_ca_password"], *names, *(n.replace("\\", "\\\\") for n in names)))
    sdk, _constant = _sdk()
    return open_session(
        lambda: sdk.FubonSDK(30, 2),
        lambda api: api.apikey_login(c["fubon_person_id"], c["fubon_api_key"], c["fubon_ca_path"], c["fubon_ca_password"]))


def retryable(e):
    """This failed login is known to pass by itself: no answer (a timeout, the network), or 富邦's own words for it."""
    if isinstance(e, SdkStuck) or isinstance(e, (TimeoutError, ConnectionError)):
        return True
    if isinstance(e, LoginError):
        return e.reason == "UNKNOWN" and bool(TRANSIENT_RE.search(str(e)))
    # a file the login could not read is not the connection
    return isinstance(e, OSError) and not isinstance(e, (FileNotFoundError, PermissionError, IsADirectoryError,
                                                         NotADirectoryError))


def _login_reason(e):
    if isinstance(e, LoginError):
        return e.reason
    return "TIMEOUT" if retryable(e) else "UNKNOWN"


# ── reads ────────────────────────────────────────────────────────────────────

class LotsDiffer(ReadFailed):
    """More lots of a month can be closed than it holds: neither column is believed, the round is skipped."""
    code = "lots_differ"   # = lib/order_fubon.LOTS_DIFFER

    def __init__(self, text, root):
        super().__init__(text)
        self.told = (f"富邦的{fubon_vault.product(root, 'zh')}口數對不上，先不送，對上再照訊號送。 / "
                     f"Fubon’s {fubon_vault.product(root, 'en')} lot counts don’t match. Orders wait until they do.")


class NoneListed(ReadFailed):
    """No position and no margin where there were lots, and nothing says they were closed: the round is skipped."""


class BothSides(RuntimeError):
    """The account is long and short in one contract month."""


_COUNT = {"date": None}  # {date, positions, margin, orders}: today's (Taipei) query calls, carried over by the snapshot


def _taipei_day(now=None):
    return time.strftime("%Y-%m-%d", time.gmtime((time.time() if now is None else now) + 8 * 3600))


def _count(kind):
    day = _taipei_day()
    if _COUNT.get("date") != day:
        _COUNT.clear()
        _COUNT["date"] = day
    _COUNT[kind] = _COUNT.get(kind, 0) + 1


def read_margin(s):
    _count("margin")
    rows = s.ask("margin", s.sdk.futopt_accounting.query_margin_equity, s.acct) or []
    row = next((r for r in rows if _name(getattr(r, "currency", None)) == "TWD"), None)
    if row is None:   # NTD is 富邦's total in Taiwan-dollar terms, foreign cash included: not a stand-in
        raise ReadFailed("margin: no TWD row")
    return {"equity": float(row.today_equity),
            "available": _number(getattr(row, "available_margin", None)),
            "initial_margin": _number(getattr(row, "initial_margin", None)),
            "maintenance_margin": _number(getattr(row, "maintenance_margin", None)),
            "margin_read_at": time.time()}


def listed_contracts(s):
    """{root: [month codes]} from 富邦's own list, None when it cannot be read (no entries then). A code whose
    settlement month is not president_contracts' reading of it: the calendar is wrong somewhere — unreadable."""
    if s.quotes is None:
        return None
    try:
        r = s.call("contract list", lambda: s.quotes.intraday.tickers(type="FUTURE", exchange="TAIFEX", session="REGULAR",
                                                                      contractType="I"))
        out = {root: [] for root in ROOTS}
        for x in r["data"]:
            code = str(x.get("symbol") or "").upper()
            if not contracts.PROD_RE.match(code):
                continue
            y, m = (int(v) for v in str(x["settlementDate"])[:7].split("-"))
            if contracts.prod_id(code[:3], y, m) != code:
                raise RuntimeError(f"{code} settles {y}-{m:02d}")
            out[code[:3]].append(code)
        return {root: sorted(codes) for root, codes in out.items()}
    except SdkStuck:
        raise
    except Exception as e:  # noqa: BLE001
        _log(f"contract list not read: {_sanitize(e)} — no entries until it is")
        return None


_lots_logged = [None]


def lots_read(raw):
    """富邦's two lot counts as it lists them, a row each, for checking against its app. In the audit file when they change, so
    that a read that makes no count (LotsDiffer) leaves them too."""
    rows = [{"symbol": str(getattr(p, "symbol", "") or ""), "month": str(getattr(p, "expiry_date", "") or ""), "side": _name(getattr(p, "buy_sell", None)),
             "orig_lots": _number(getattr(p, "orig_lots", None)), "tradable_lot": _number(getattr(p, "tradable_lot", None))} for p in raw]
    if rows != _lots_logged[0]:
        _lots_logged[0] = rows
        guard.audit("positions_listed", venue="fubon", rows=rows)
    return rows


def position_rows(raw):
    """One row per contract month out of 富邦's one per fill. `net`: orig_lots. `closable`: tradable_lot, where it is not the
    same: what was closed since, or rests in a close, is in the one and not in the other (which is not measured: R4), so the lots
    really held are between the two. Raises BothSides, LotsDiffer, and ReadFailed for a row that cannot be read."""
    sides, can, cost = {}, {}, {}
    for p in raw:
        root = SYMBOLS.get(str(getattr(p, "symbol", "") or "").strip().upper())
        if root is None or getattr(p, "call_put", None) is not None:
            continue
        ym = str(getattr(p, "expiry_date", "") or "")
        if not re.fullmatch(r"\d{6}", ym):
            raise ReadFailed(f"positions: a {root} row has no contract month")
        y, m = int(ym[:4]), int(ym[4:])
        pid = contracts.prod_id(root, y, m)
        side = {"Buy": 1, "Sell": -1}.get(_name(p.buy_sell))
        if side is None:
            raise ReadFailed(f"positions: a {pid} row has no side")
        lots, orig = _number(p.tradable_lot), _number(p.orig_lots)
        if lots is None or orig is None:
            raise ReadFailed(f"positions: a {pid} row has no lot count")
        lots, orig = int(lots), int(orig)
        if contracts.settled_by_time(contracts.ym(y, m)):
            orig = lots
        elif lots > orig:
            raise LotsDiffer(f"positions: {pid} reads {orig} lots held and {lots} tradable", pid[:3])
        by, free = sides.setdefault(pid, {1: 0, -1: 0}), can.setdefault(pid, {1: 0, -1: 0})
        by[side] += orig
        free[side] += lots
        price, so_far = _number(getattr(p, "price", None)), cost.get(pid, 0.0)
        cost[pid] = None if price is None or so_far is None else so_far + price * orig   # one unknown price: no average
    out = []
    for pid, by in sorted(sides.items()):
        if by[1] and by[-1]:
            if contracts.settled_by_time(contracts.ym(*contracts.month_of(pid))):
                continue
            raise BothSides(f"富邦帳戶在 {pid} 同時有多單 {by[1]} 口和空單 {by[-1]} 口，Blave 分不出哪邊是自己的，先不下單。"
                            f"到富邦 app 平掉其中一邊。")
        net = by[1] - by[-1]
        if net:
            free = can[pid][1 if net > 0 else -1]
            out.append({"root": pid[:3], "productid": pid, "net": net,
                        "avg_cost": None if cost[pid] is None else cost[pid] / abs(net),
                        **({"closable": free} if free != abs(net) else {})})
    return out


def closable(row):
    """The lots a close of this month may name now."""
    return abs(int(row["net"])) if row.get("closable") is None else int(row["closable"])


def _closed_since(s, rows, at, own=False):
    """Did orders that filled after `at` close what `rows` held? By a report, where this session read them, else 富邦's order list.
    `own`: `rows` is what an entry of Blave's own sent at `at` filled (_BOUGHT): only the list, and only the other side's fills in it."""
    if at <= 0:
        return False
    if s.fill_at >= at >= s.opened_at and not own:
        return True
    closed, now, real = {}, time.time(), tw_clock.corrected()
    tod = lambda t: (t + 8 * 3600) % 86400  # noqa: E731
    _count("orders")
    for o in s.ask("orders", s.sdk.futopt.get_order_results, s.acct) or []:
        row = _row(o)
        m = re.match(r"(\d{2}):(\d{2}):(\d{2})", str(row["last_time"] or ""))
        root, ym, lots = SYMBOLS.get(str(row["symbol"] or "").strip().upper()), str(row["expiry_date"] or ""), _number(row["filled_lot"])
        if not m or root is None or not re.fullmatch(r"\d{6}", ym) or not lots:
            continue
        ago = (tod(real) - (int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])) + 60) % 86400 - 60   # a time of day is all it gives
        if own and (_name(row["buy_sell"]) == "Buy") == (rows[0]["net"] > 0):
            continue
        if ago <= now - at + 2:   # given to the second, cut off
            code = contracts.prod_id(root, int(ym[:4]), int(ym[4:]))
            closed[code] = closed.get(code, 0) + int(lots) * (1 if _name(row["buy_sell"]) == "Buy" else -1)
    return all(-closed.get(r["productid"], 0) * (1 if r["net"] > 0 else -1) >= max(1, closable(r)) for r in rows)


_SALT_RE = re.compile(r"[0-9a-f]{32}")
_SALT = {}   # read once per process: the read before a close never waits on this file


def _account_salt():
    """Made once per machine. A file that is there but cannot be opened raises (the read is tried again): a new one
    would make the same account look like another."""
    if _SALT:
        return _SALT["salt"]
    try:
        salt = load_json(SALT_PATH, encoding="utf-8")["salt"]
        if not _SALT_RE.fullmatch(salt):
            raise ValueError
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        salt = secrets.token_hex(16)
        _atomic_write(SALT_PATH, {"salt": salt})
    _SALT["salt"] = salt
    return salt


_LAST = {}  # the newest positions read that went through, any path (the pre-send read included)
_BOUGHT = {}   # {request id: {"productid", "net", "at", "noted"}}: what Blave's own entries filled and no positions read has shown. In SENT_PATH too


def _bought_open():
    """[{"productid", "net", "at": when the first of them went}], one per month."""
    by = {}
    for b in _BOUGHT.values():
        have = by.setdefault(b["productid"], dict(b, net=0))
        have.update(net=have["net"] + b["net"], at=min(have["at"], b["at"]))
    return [b for b in by.values() if b["net"] and not _settled_only([b])]


def _seen_bought(started):
    """A read that began after them went through: it is _LAST that says what is held from here."""
    old = [k for k, b in _BOUGHT.items() if b["noted"] <= started]
    for k in old:
        del _BOUGHT[k]
    if old:
        _save_told_or_log()


def _settled_only(rows):
    return bool(rows) and all(contracts.settled_by_time(contracts.ym(*contracts.month_of(r["productid"]))) for r in rows)


def read_positions(s, started=None):
    """The positions part of a snapshot. query_started_at: when the read began (`started`, else now)."""
    out = {"query_started_at": time.time() if started is None else started}
    _count("positions")
    raw = [p for p in s.ask("positions", s.sdk.futopt_accounting.query_single_position, s.acct) or []
           if any(_number(getattr(p, k, None)) != 0 for k in ("orig_lots", "tradable_lot"))]   # a blank is no 0
    out["lots_read"] = lots_read(raw)
    held, bought = _LAST.get("held") and not _settled_only(_LAST.get("positions")), _bought_open()
    if not raw and (held or bought):
        # success with an empty list is also what 富邦 answers when it has nothing to say: the margin read now, not the
        # one of up to MARGIN_S ago, tells a flat account from that
        margin = read_margin(s)
        if margin["initial_margin"] is None:
            raise ReadFailed("positions: none listed, and the margin in use is not given")
        if margin["initial_margin"]:
            raise ReadFailed(f"positions: none listed, yet {margin['initial_margin']:.0f} of margin is in use")
        # both may read empty for a while after a login, the lots still there. For good, it is believed: they may have been closed
        # where the order list does not show it
        since = _LAST.setdefault("empty_since", out["query_started_at"])
        if out["query_started_at"] - since < EMPTY_HOLD_S and (
                held and not _closed_since(s, _LAST.get("positions") or [], _LAST.get("query_started_at") or 0.0)
                or bought and not all(_closed_since(s, [b], b["at"], own=True) for b in bought)):
            raise NoneListed("positions: none listed and no margin in use, and no order that closed them")
        out.update(margin)
    out["positions"] = position_rows(raw)
    out["held"] = bool(raw)
    out["listed"] = listed_contracts(s)
    account = str(getattr(s.acct, "account", "") or "")
    # salted: the last four digits are shown beside it, and the rest is few enough to try
    out["account_fp"] = hashlib.sha256(f"fubon-account-v1\0{_account_salt()}\0{account}".encode()).hexdigest()[:16]
    out["account_masked"] = "****" + account[-4:] if len(account) > 4 else ("****" if account else "")
    _LAST.clear()
    _LAST.update(out)
    _seen_bought(out["query_started_at"])
    return out


def read_account(s):
    started = time.time()
    return {**read_margin(s), **read_positions(s, started)}


# .env's fubon_api_key stand-in this process logged in with: lib/account_fubon refuses a snapshot of another key
_KEY_FP = None


def _write_snapshot(snap):
    snap["read_at"] = time.time()
    if _LAST.get("held") and not snap.get("query_started_at"):
        snap["held_at"] = _LAST.get("query_started_at")   # of the positions it carries (_carried)
    if _KEY_FP:
        snap["key_fp"] = _KEY_FP
    _atomic_write(OUT_PATH, snap)


def _drop_snapshot():
    try:
        os.remove(OUT_PATH)
    except FileNotFoundError:
        pass
    except OSError as e:
        _log(f"old snapshot not removed ({type(e).__name__})")


# ── orders ───────────────────────────────────────────────────────────────────

class UserRefusal(ValueError):
    """A refusal worded for the user's order-failure card: answered without the exception name."""


class CloseRefused(ValueError):
    """A close there is nothing to send for; `code`: lib/order_fubon has the words."""

    def __init__(self, code, contract, text):
        super().__init__(text)
        self.code, self.contract = code, contract


class _NotSettled(Exception):
    pass


_CODE_RE = re.compile(r"\[(\d{7})\]")
SYMBOL_ERR = "Symbol Name error"   # the SDK's own check, before anything is sent
# 富邦 said no, nothing is in the market (the words of each: references/fubon-broker.md › Error codes)
REJECTED = frozenset(("8481301", "8481308", "8481001", "8481771", "8481772", "8481324", "8481402", "8481715"))
NOT_TRADABLE = frozenset(("8481402", SYMBOL_ERR))
NO_FILL_TEXT = "穩定價格機制"   # the exchange's price-stabilising rule took the order off: an ordinary no-fill
MAX_LOTS = 10   # 富邦's cap on one market order, day session; lib/order_fubon.max_lots holds the night's lower one
NOT_HELD, TURNED, NOT_CLOSABLE = "not_held", "turned", "not_closable"   # CloseRefused; = lib/order_fubon's
_UNTRADABLE = set()   # month codes 富邦 refused to know in this session: no entry into them until the next login
# this process's last send, before its marker was written: its settle read is owed whatever the marker file says
_SENT = {"at": 0.0}


def reject_code(msg):
    msg = str(msg or "")
    if SYMBOL_ERR in msg:
        return SYMBOL_ERR
    m = _CODE_RE.search(msg)
    return m.group(1) if m else None


class Sent:
    """One order: how its own reports are told from everyone else's on the account, and what they add up to."""

    def __init__(self, user_def, lots):
        self.uncounted = False   # one of its fills came without a lot count: what the reports add up to is a floor
        self.user_def, self.lots, self.seq_no, self.order_no, self.raw = user_def, lots, None, None, None
        self.reports = collections.deque(maxlen=4000)   # (kind, row), the whole account's, since Session.follow
        self.tag_seen = False   # _note_tag

    def know(self, row):
        self.seq_no = self.seq_no or str(row.get("seq_no") or "") or None
        self.order_no = self.order_no or str(row.get("order_no") or "") or None

    def mine(self, row):
        for own, theirs in ((self.seq_no, row.get("seq_no")), (self.order_no, row.get("order_no"))):
            if own and theirs:
                return own == str(theirs)
        return str(row.get("user_def") or "") == self.user_def

    def reported(self):
        """(lots filled, their average, the last status) by this order's own reports. Average 0.0 = not known."""
        fills, status = {}, None
        for kind, row in list(self.reports):
            if not self.mine(row):
                continue
            self.know(row)
            if kind == "fill":
                lots = _number(row.get("filled_lot"))
                if lots is None:
                    self.uncounted = True
                    continue
                fills[str(row.get("filled_no") or len(fills))] = (int(lots), _number(row.get("filled_price")))
            elif row.get("status") is not None:
                status = int(row["status"])
        lots = sum(n for n, _ in fills.values())
        priced = lots and all(p for n, p in fills.values() if n)
        return lots, (sum(n * p for n, p in fills.values() if n) / lots if priced else 0.0), status

    def filled(self, row):
        """(lots filled, their average, the last status reported, whether the lots are known) by its reports and
        `row`, its line in the order list. The reports are a floor, one may be missing: known = the list gives a count
        that is not behind them."""
        qty, avg, told = self.reported()
        listed, money = (_number(row["filled_lot"]), _number(row["filled_money"])) if row is not None else (None, None)
        counted = listed is not None and (listed > qty if self.uncounted else listed >= qty)
        if listed and (listed > qty or listed == qty and not avg):
            qty, avg = int(listed), (money or 0.0) / listed
        return qty, avg, told, counted


def _tags_today():
    today = _taipei_day()
    try:
        book = load_json(TAGS_PATH, encoding="utf-8")
    except (OSError, ValueError):
        book = {}
    return today, (book.get("tags", []) if book.get("date") == today else [])


def pick_contract(rows, root, intent, action, lots, listed, now=None, book_months=None):
    """The month code to send, or ValueError — checked on a position read taken right before the send. A close is cut to what can
    be closed by the caller (closable): 富邦 refuses one of more whole.

    book_months: the 'YYYY-MM' months the caller's book holds for `root` (empty = none), or None (no book: the
    calendar decides, president_contracts.bot_rows). A month outside them is the user's own: never closed, never
    added to, never opened into. An entry is also held against the month's net on the whole account: 富邦 takes a
    New against a smaller opposite position and closes that first."""
    book = None if book_months is None else {root: set(book_months)}
    keep, _residue, manual = contracts.bot_rows([r for r in rows if r["root"] == root], listed, now, book, broker="富邦")
    held = [r for r in keep if r["net"]]
    if len(held) > 1:
        raise ValueError(f"{root} is held in several months {sorted(r['productid'] for r in held)} — no order until "
                         f"one settles")
    if intent == "reduce":
        if not held:
            raise CloseRefused(NOT_HELD, root, f"no open {root} position of the bot's — nothing to close")
        net = held[0]["net"]
        if action != ("sell" if net > 0 else "buy"):
            raise CloseRefused(TURNED, held[0]["productid"], f"{held[0]['productid']} is {net:+d} — a {action} would add to it")
        if not closable(held[0]):
            raise CloseRefused(NOT_CLOSABLE, held[0]["productid"], f"{held[0]['productid']} {net:+d}: none of it can be closed now")
        return held[0]["productid"]
    code = held[0]["productid"] if held else contracts.computed_near(root, now)
    if code not in (listed or {}).get(root, []):
        raise ValueError(f"contract {code} is not in 富邦's list (or the list was not read) — not trading on a guess")
    if code in _UNTRADABLE:
        raise UserRefusal(f"富邦說 {code} 現在不能交易，這筆新倉沒有送出。")
    net = sum(r["net"] for r in rows if r["productid"] == code)
    if net * (1 if action == "buy" else -1) < 0:
        raise UserRefusal(f"富邦帳戶在 {code} 有反向的{'多' if net > 0 else '空'}單 {abs(net)} 口，新倉會先平掉它，所以沒有送出。"
                          f"到富邦 app 平掉那筆，下一輪會照訊號開倉。")
    if code in {r["productid"] for r in manual}:
        raise UserRefusal(f"你在富邦 app 自己持有 {code}，Blave 不會開進同一個月份。平掉那筆後，下一輪會照訊號開倉。")
    return code


def _wait_settled(req):
    """Hold the pre-send position read until it starts ORDER_SETTLE_S after this machine's last send. Waits when
    that leaves SEND_MARGIN_S before the request expires, else _NotSettled: nothing sent."""
    try:
        ready = fubon_vault.settled_at()
    except fubon_vault.MarkerUnreadable as e:
        raise _NotSettled(str(e)) from None
    if ready <= time.time():
        return
    if ready > float(req["expires_at"]) - SEND_MARGIN_S:
        raise _NotSettled(f"the last 富邦 send was under {fubon_vault.ORDER_SETTLE_S}s ago — its position read is not "
                          f"settled yet; nothing sent")
    while True:
        left = ready - time.time()
        if left <= 0:
            return
        _beat()
        time.sleep(min(REQUEST_CHECK_S, left))


def _check_request(fields):
    """Before any gate reads the request: the gates let a 'cancel' or a missing intent through, and pick_contract
    reads anything but 'reduce' as an entry — only the exact values lib/order_fubon writes pass."""
    if fields["intent"] not in ("entry", "reduce"):
        raise ValueError(f"intent {fields['intent']!r} is not entry or reduce — not sent")
    if fields["action"] not in ("buy", "sell"):
        raise ValueError(f"action {fields['action']!r} is not buy or sell — not sent")
    if fields["symbol"] not in ROOTS:
        raise ValueError(f"symbol {fields['symbol']!r} is not one of {'/'.join(ROOTS)} — not sent")
    qty = fields["qty"]
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
        raise ValueError(f"qty {qty!r} is not a whole number of lots >= 1 — not sent")
    if qty > MAX_LOTS:
        raise ValueError(f"qty {qty} is over the {MAX_LOTS} lots one market order may hold — not sent")


def _check_entry_hold(fields):
    """lib/tw_clock's entry gate, at send time (the reconciler holds these first and tells the user)."""
    hold = tw_clock.entry_hold()
    if hold is None:
        return
    guard.audit("order_denied_session", why=hold["why"], **fields)
    if hold["why"] == "clock":
        raise ValueError(f"entry held: this machine's clock is {hold['skew']:+.0f} s off the api's")
    raise ValueError("entry held: outside the TAIFEX regular session")


def _check_gates(req, fields):
    """HALT, the restart stop, the account's own hold and the session, as they stand now."""
    # the requester (flatten / close_symbol) holds the user's pass in its own process; the request carries it
    # for this one reduce, and only around the gate check
    with contextlib.ExitStack() as passes:
        if fields["intent"] == "reduce" and req.get("halt_close_pass") is True:
            passes.enter_context(guard.halt_close_pass(fields["symbol"], "fubon_worker"))
        if fields["intent"] == "reduce" and req.get("close_all_pass") is True:
            passes.enter_context(guard.close_all_relay(fields["symbol"], "fubon_worker"))
        guard.check_restart_stop(fields["intent"], fields)
        guard.check_hand_wired_account(venue_traits.FUBON, fields["intent"], fields)
    if fields["intent"] == "entry":
        _check_entry_hold(fields)


def _order(code, fields, user_def, price=None):
    """`price`: a limit order that rests till its session closes; None: a market IOC."""
    sdk, k = _sdk()
    kind = k.FutOptMarketType.Future if tw_clock.session_kind() == "day" else k.FutOptMarketType.FutureNight
    return sdk.FutOptOrder(
        buy_sell=k.BSAction.Buy if fields["action"] == "buy" else k.BSAction.Sell, symbol=code,
        price=None if price is None else str(price), lot=int(fields["qty"]), market_type=kind,
        price_type=k.FutOptPriceType.Market if price is None else k.FutOptPriceType.Limit,
        time_in_force=k.TimeInForce.IOC if price is None else k.TimeInForce.ROD,
        # never Auto: 富邦 would decide open or close by itself
        order_type=k.FutOptOrderType.New if fields["intent"] == "entry" else k.FutOptOrderType.Close, user_def=user_def)


def execute(s, req, timeout=None):
    """One request → response dict. A refusal is 'rejected'; a request that came inside the settle window of the
    previous send is 'deferred' (nothing sent either way). A close ends every limit run of its symbol first; an entry waits
    for a limit order an earlier process left there."""
    root, intent, run, before, filled = req.get("symbol"), req.get("intent"), None, _SENT["at"], False
    if TRADES and root in ROOTS and intent == "reduce":
        filled = _close_comes(s, root)
    elif TRADES and intent == "entry":
        if req.get("run_id") is not None:
            run = RUNS.get(req["run_id"])
            if run is None or run["root"] != root or _run_over(run):
                return {"status": "rejected", "code": RUN_OVER, "error": "this run is over — not sent", "symbol": root}
        if _entry_waits(root):
            return {"status": "deferred", "error": "an earlier limit order is still being settled", "symbol": root}
    out = _execute(s, req, timeout, run)
    if filled and _SENT["at"] == before:   # the close did not go out: its own marker does not cover that fill
        _mark_sent()
    return out


def _execute(s, req, timeout, run):
    fields = {k: req.get(k) for k in ("venue", "market", "symbol", "action", "qty", "unit", "intent")}
    try:
        if not TRADES:
            raise UserRefusal("富邦期貨現在只能看帳戶，這筆單沒有送出")
        _check_request(fields)
        if time.time() > float(req.get("expires_at") or 0):
            raise ValueError("request expired before the worker took it")
        _wait_settled(req)
        _check_gates(req, fields)
        tag = req.get("client_tag")
        today, tags = _tags_today()
        if tag and tag in tags:
            raise ValueError(f"client_tag {tag!r} was already sent today")
        months = req.get("book_months")
        if months is not None and not (isinstance(months, list) and all(isinstance(m, str) for m in months)):
            raise ValueError("the request's book_months is not a list of months")
        months = _with_own(months, run)
        read_at = time.time()
        snap = read_positions(s)
        read_s = round(time.time() - read_at, 2)
        code = pick_contract(snap["positions"], fields["symbol"], fields["intent"], fields["action"],
                             int(fields["qty"]), snap["listed"], book_months=months)
        if run and code != run["contract"]:   # what the run filled is booked in one month
            run["over"] = "month"
            return {"status": "rejected", "code": RUN_OVER, "error": "the month rolled during this run — not sent", "symbol": code}
        row = next((r for r in snap["positions"] if r["productid"] == code), {"net": 0})
        if fields["intent"] == "reduce" and closable(row) < fields["qty"]:
            guard.audit("close_cut", contract=code, lots=closable(row), net=row["net"], **fields)
            fields["qty"] = closable(row)
        user_def = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(6))
        order = _order(code, fields, user_def)
        if s.gone:
            raise SessionGone("the 富邦 session ended before the send")
        if time.time() > float(req["expires_at"]):   # the requester stops waiting soon after: never a send it has given up on
            raise ValueError("request expired while the account was being read")
        _check_gates(req, fields)   # again: the user may have stopped trading while the account was being read
    except _NotSettled as e:
        err = _sanitize(e)
        guard.audit("order_deferred", error=err, **fields)
        return {"status": "deferred", "error": err, "symbol": fields["symbol"]}
    except Exception as e:  # noqa: BLE001 — before the marker: nothing was sent
        err = redact(e)[:200] if isinstance(e, (UserRefusal, BothSides)) else _sanitize(e)
        guard.audit("order_error", error=err, **fields)
        return {"status": "rejected", "error": err, "symbol": getattr(e, "contract", None) or fields["symbol"],
                **({"code": e.code} if isinstance(e, (CloseRefused, LotsDiffer)) else {})}

    try:
        fubon_vault.mark_order_sent()
    except OSError as e:
        err = f"last-order marker not written ({type(e).__name__}) — not sent"
        guard.audit("order_error", error=err, contract=code, **fields)
        return {"status": "rejected", "error": err, "symbol": code}
    _SENT["at"] = fubon_vault._last_order_mem or time.time()
    guard.audit("order_sent", contract=code, **fields)
    if tag:
        try:
            _atomic_write(TAGS_PATH, {"date": today, "tags": tags + [tag]})
        except OSError as e:
            _log(f"client_tag book not written: {type(e).__name__}")
    sent = Sent(user_def, int(fields["qty"]))
    told = Told(req=req.get("id"), root=fields["symbol"], contract=code, action=fields["action"], intent=fields["intent"],
                lots=sent.lots, user_def=user_def, at=_SENT["at"], ends=contracts.closes_at(code) or _SENT["at"] + 15 * 3600,
                before=[abs(row["net"]), closable(row)], sent=sent)
    try:   # before it goes: the process may end with the line, and the next one looks for it by these
        _keep_told(told)
    except OSError as e:
        err = f"the order's record was not written ({type(e).__name__}) — not sent"
        guard.audit("order_error", error=err, contract=code, **fields)
        return {"status": "rejected", "error": err, "symbol": code}
    deadline = time.time() + (timeout or max(5.0, float(req["expires_at"]) - time.time()))
    sent_at = time.time()
    try:
        with s.follow(sent):   # before the send: a report can come before place_order returns
            end, qty, avg, err = _send(s, sent, order, deadline)
    except Exception as e:  # noqa: BLE001 — past the send: whatever could not be read, it is not a refusal
        end, qty, avg, err = "unknown", 0, 0.0, _sanitize(e)
    took = {"read_s": read_s, "report_s": round(time.time() - sent_at, 2)}   # what a request's time limit has to hold
    guard.audit("order_timing", contract=code, broker_status=end, **took, **fields)
    base = {"symbol": code, "seqno": sent.seq_no or "", "ordno": sent.order_no or "", "broker_status": end, "req": told.req,
            "lots": sent.lots, **took}
    _note_bought(told, qty)
    if end in ("Filled", "Cancelled", "Failed", "Reserved"):
        _note_tag(sent, [r for _kind, r in list(sent.reports)], "report")   # the list did not have it yet
        _drop_told(told)
    else:
        s.track(sent)
    if end == "Reserved":
        guard.audit("order_error", error="taken as a pre-order for the next session, canceled", contract=code, **fields)
        return dict(base, status="rejected", from_broker=True, code="8481001", error="富邦把這筆單收成預約單，已撤掉")
    if end == "Failed" and not qty:
        code_ = reject_code(err)
        if code_ in NOT_TRADABLE:
            _UNTRADABLE.add(code)
        err = redact(err or "refused with no message")[:200]
        guard.audit("order_error", error=err, contract=code, code=code_, **fields)
        return dict(base, status="rejected", error=err, code=code_, from_broker=True)
    if end == "unknown" and not qty:
        err = redact(err or "no final answer")[:200]
        guard.audit("order_unknown_status", error=err, contract=code, **fields)
        return dict(base, status="unknown", error=err)
    if qty:
        guard.audit("order_filled", contract=code, fill_qty=qty, avg_fill_price=avg, **fields)
    return dict(base, status="filled" if qty else "sent", fill_qty=float(qty), avg_fill_price=avg if avg or not qty else None)


def _send(s, sent, order, deadline):
    """The one place an order goes out: (how it ended, lots filled, average, 富邦's words). How: 'Filled' /
    'Cancelled' / 'Failed' (the three final words the reconciler and flatten know), 'Reserved' (a pre-order, taken
    back), 'unknown', or 富邦's own status number while the order may still be out."""
    try:
        r = s.call("place_order", s.sdk.futopt.place_order, s.acct, order)
    except Exception as e:  # noqa: BLE001 — a timeout or a dropped line here may have reached the exchange
        if SYMBOL_ERR in str(e):
            return "Failed", 0, 0.0, SYMBOL_ERR
        return _look(s, sent, _sanitize(e), None, deadline)
    msg = str(getattr(r, "message", "") or "")
    data = getattr(r, "data", None)
    if getattr(r, "is_success", False) is not True:
        return _look(s, sent, msg, reject_code(msg), deadline)
    if data is not None:
        sent.raw = data
        sent.know(_row(data))
    return _follow(s, sent, deadline)


def _look(s, sent, msg, code, deadline):
    """富邦 did not say yes: whatever the words, the order list decides. The order there → followed like any other;
    not there → refused only on a code that is known to mean it, else unknown."""
    for _ in range(3):
        try:
            row = _own_row(s, sent)
            break
        except (SdkStuck, SessionGone):
            row = None
            code = None
            break
        except Exception as e:  # noqa: BLE001 — a query that failed is not an order that is not there
            _log(f"order list not read: {_sanitize(e)}")
            row = None
            time.sleep(REQUEST_CHECK_S)
    else:
        code = code if code == SYMBOL_ERR else None
    qty, avg, _status = sent.reported()
    if row is not None or qty or sent.uncounted:
        end = _follow(s, sent, deadline, refused=code == SYMBOL_ERR or code in REJECTED)
        return end if reject_code(end[3]) or not msg else (*end[:3], msg)
    if code == SYMBOL_ERR or code in REJECTED:
        return "Failed", 0, 0.0, msg
    return "unknown", 0, 0.0, msg


def _note_tag(sent, rows, source):
    """Writes down, once an order, whether 富邦 gives its user_def back as it was sent, the row told by its number alone. The word
    only, no value and no number, and nothing is decided by it. Never raises."""
    try:
        for r in rows if not sent.tag_seen else ():
            nos = [(own, str(r[k])) for own, k in ((sent.seq_no, "seq_no"), (sent.order_no, "order_no")) if own and r.get(k)]
            if nos and nos[0][0] == nos[0][1]:
                got = str(r.get("user_def") or "")
                sent.tag_seen = True
                guard.audit("fubon_tag_seen", tag="blank" if not got.strip() else "same" if got == sent.user_def else "different", source=source)
                return
    except Exception:  # noqa: BLE001 — a note, never worth an order
        pass


def _own_row(s, sent):
    """This order in 富邦's order list, or None. A row of status 4 with no order number is what a non-blocking send
    leaves behind all day; a refusal (90) has no number either and is read. One order may be listed in several rows, each a part
    of its lots with a serial number of its own: they are read as one."""
    _count("orders")
    rows = [(_row(o), o) for o in s.ask("orders", s.sdk.futopt.get_order_results, s.acct) or []]
    rows = [(r, o) for r, o in rows if r["status"] is None or int(r["status"]) != 4 or r["order_no"]]
    _note_tag(sent, [r for r, _o in rows], "list")
    mark = lambda r: str(r["user_def"] or "").strip().lower()  # noqa: E731
    # by number only where the row has no mark: 富邦 may use a number again on another day
    # Its own mark in capitals or cut short is still its own (sent: 6 small letters and digits)
    hits = [x for x in rows if (len(mark(x[0])) >= 4 and sent.user_def.startswith(mark(x[0])) if mark(x[0]) else sent.mine(x[0]))]
    if not hits:
        return None
    sent.know(hits[0][0])
    have = {id(o) for _r, o in hits}
    hits += [(r, o) for r, o in rows if id(o) not in have and sent.order_no and str(r["order_no"] or "") == sent.order_no and not r["user_def"]]
    by_no = {}
    for r, o in hits:   # the same serial number twice is the same part twice
        no = str(r["seq_no"] or id(o))
        if no not in by_no or (_number(r["filled_lot"]) or 0) > (_number(by_no[no][0]["filled_lot"]) or 0):
            by_no[no] = (r, o)
    parts = list(by_no.values())
    live = next((x for x in parts if x[0]["status"] is None or int(x[0]["status"]) not in (30, 40, 50, 90)), None)
    sent.raw = (live or parts[0])[1]
    if len(parts) == 1:
        return parts[0][0]
    row = dict((live or parts[0])[0])
    for k in ("lot", "after_lot", "filled_lot", "filled_money"):
        each = [_number(r[k]) for r, _o in parts]
        row[k] = None if None in each else sum(each)
    if not live:
        ends = {int(r["status"]) for r, _o in parts}
        row["status"] = ends.pop() if len(ends) == 1 else 30
    return row


def _in_session():
    return tw_clock.in_session(tw_clock.corrected())


def _follow(s, sent, deadline, refused=False):
    """Reports and the order list together until the order has ended or the deadline: _send's answer. A status not
    named here (19 / 29 / 39, a change or cancel that failed: Blave sends neither) is waited on, and unknown at the end;
    so is an ended order not filled in full whose lot count the list has not given since. `refused`: place_order answered with a code that means nothing is
    in the market, which needs no count."""
    asked, row, still, err = 0.0, None, (0, time.time()), ""
    status = None if sent.raw is None else getattr(sent.raw, "status", None)
    while True:
        _beat()
        fresh = False
        if time.time() - asked >= QUERY_EVERY_S and not s.gone:
            asked = time.time()
            try:
                now = _own_row(s, sent)
                row, fresh = now or row, now is not None and now["status"] is not None
            except Exception as e:  # noqa: BLE001
                _log(f"order list not read: {_sanitize(e)}")
        qty, avg, told, counted = sent.filled(row)
        if s.gone and not fresh:   # the list as it was before the line dropped: not the final count
            counted = False
        if row is not None:
            err = str(row["error_message"] or "") or err
        status = int(row["status"]) if fresh and row["status"] is not None else told if told is not None else status
        status = None if status is None else int(status)
        if qty >= sent.lots:
            return "Filled", qty, avg, err
        if status in (30, 40) and counted and fresh:   # the list's lot count is in, not a report's alone
            return "Cancelled", qty, avg, err
        if status == 90 and (counted and fresh or refused and not qty and not sent.uncounted and (fresh or s.gone)):
            return ("Cancelled" if qty or NO_FILL_TEXT in err else "Failed"), qty, avg, err
        if status == 0 or getattr(sent.raw, "is_pre_order", False) is True:
            return _take_back(s, sent)
        if status == 9 and fresh:
            return "unknown", qty, avg, err
        if status == 10 and qty and counted and _in_session():
            if qty != still[0]:
                still = (qty, time.time())
            elif time.time() - still[1] >= PARTIAL_QUIET_S:
                return "Cancelled", qty, avg, err
        if s.gone or time.time() >= deadline:
            return (str(status) if status in (4, 8, 10) and not s.gone else "unknown"), qty, avg, err
        s.wake.clear()
        s.wake.wait(max(0.05, min(QUERY_EVERY_S, deadline - time.time())))


def _take_back(s, sent):
    """A pre-order is canceled at once: Blave leaves nothing queued to an open."""
    done = False
    try:
        if sent.raw is None:
            _own_row(s, sent)
        r = s.call("cancel", s.sdk.futopt.cancel_order, s.acct, sent.raw)
        done = getattr(r, "is_success", False) is True
        row = _own_row(s, sent)
    except Exception as e:  # noqa: BLE001
        _log(f"pre-order not canceled: {_sanitize(e)}")
        row = None
        done = False
    qty, avg, _told, counted = sent.filled(row)
    if qty:
        return ("Filled" if qty >= sent.lots else "Cancelled" if done and counted else "unknown"), qty, avg, ""
    if not counted and (row is not None or sent.uncounted):
        return "unknown", 0, 0.0, "a pre-order whose lot count is blank"
    if done or (row is not None and int(row["status"] or 0) in (30, 90)):
        return "Reserved", 0, 0.0, ""
    return "unknown", 0, 0.0, "a pre-order that could not be canceled"


# ── market orders whose end was not known when they were answered ─────────────
class Told:
    """One of them, in SENT_PATH from before it went out until 富邦's order list has told: `filled` lots once `state` is "done".
    "absent": a list read ABSENT_AFTER_S after the send does not have it. "lost": its session is over, and no list from it had it.
    A list that does not read says nothing. `before`: the month's lots and closable lots, read right before the send. `req`: the
    request's id, by which manager/reconciler finds it."""
    KEPT = ("req", "root", "contract", "action", "intent", "lots", "user_def", "at", "ends", "before", "state", "filled", "listed_at")

    def __init__(self, sent=None, **kw):
        self.state, self.filled, self.listed_at = "out", 0, 0.0
        self.__dict__.update(kw)
        self.sent = sent or Sent(self.user_def, self.lots)
        self.asked, self.still = 0.0, None

    def row(self):
        return {**{k: getattr(self, k) for k in self.KEPT}, "order_no": self.sent.order_no, "seq_no": self.sent.seq_no}


_TOLD = {}   # {req: Told}


def _note_bought(o, qty):
    """`qty` lots of the entry `o` are filled: held, until a positions read says otherwise."""
    if o.intent == "entry" and qty:
        _BOUGHT[o.req] = {"productid": o.contract, "net": qty if o.action == "buy" else -qty, "at": o.at, "noted": time.time()}


def _save_told_or_log():
    try:
        _save_told()
    except OSError as e:   # it stays on file as it was: read again by the next process, and nobody waits for it
        _log(f"order record not written ({type(e).__name__})")


def _save_told():
    now = time.time()
    for k in [k for k, o in _TOLD.items() if now - o.at > RESTING_KEEP_S]:
        del _TOLD[k]
    _atomic_write(SENT_PATH, {"at": now, "key_fp": _KEY_FP, "orders": [o.row() for o in _TOLD.values()], "bought": _BOUGHT})


def _keep_told(o):
    _TOLD[o.req] = o
    try:
        _save_told()
    except OSError:
        del _TOLD[o.req]
        raise


def _drop_told(o):
    _TOLD.pop(o.req, None)
    _save_told_or_log()


def _load_told(s, bound_key):
    _TOLD.clear()
    _BOUGHT.clear()
    try:
        doc = load_json(SENT_PATH, encoding="utf-8")
        if doc.get("key_fp") == bound_key:
            _BOUGHT.update({k: {"productid": str(b["productid"]), "net": int(b["net"]), "at": float(b["at"]), "noted": float(b["noted"])}
                            for k, b in (doc.get("bought") or {}).items() if time.time() - float(b["at"]) <= CARRY_MAX_S})
        for r in doc["orders"] if doc.get("key_fp") == bound_key else []:
            nos = {k: r.pop(k) for k in ("order_no", "seq_no")}
            o = Told(**r)
            o.sent.order_no, o.sent.seq_no = nos["order_no"], nos["seq_no"]
            _TOLD[o.req] = o
            if o.state != "done":
                s.track(o.sent)
    except FileNotFoundError:
        return
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        _log(f"the record of market orders does not read ({type(e).__name__}) — the account tells what became of them")


def _look_told(s):
    """One look at 富邦's list for each order not told of yet. → an entry filled that no positions read has shown: read them now."""
    found = False
    for o in list(_TOLD.values()):
        now = time.time()
        over = now >= o.ends + fubon_vault.ORDER_SETTLE_S
        if o.state in ("done", "lost") or o.state == "absent" and over or s.gone or now - o.asked < (LIST_EVERY_S if now - o.at < 900 else POLL_S):
            continue
        o.asked, was = now, (o.state, o.filled)
        try:
            row = _own_row(s, o.sent)
        except Exception as e:  # noqa: BLE001
            _log(f"order list not read: {_sanitize(e)}")
            continue
        qty, _avg, _status, counted = o.sent.filled(row)
        status = None if row is None or row["status"] is None else int(row["status"])
        if qty > o.lots:
            guard.audit("order_overfill_listed", contract=o.contract, lots=o.lots, fill_qty=qty)
            o.state = "lost"   # not a count to book by
        elif row is None and not qty:
            if over:
                o.state = "lost"
            elif now - o.at >= ABSENT_AFTER_S:
                o.state = "absent"
        elif qty >= o.lots or counted and (over or status in (30, 40, 90)):
            o.state = "done"
        elif counted and status == 10 and qty and _in_session():   # a market IOC with a part filled: over once it stays so
            if o.still == qty:
                o.state = "done"
            o.still = qty
        o.filled, o.listed_at = qty, now
        if (o.state, o.filled) != was:
            if o.state in ("done", "lost"):
                s.untrack(o.sent)
            guard.audit("order_looked_up", contract=o.contract, lots=o.lots, fill_qty=qty, action=o.action, state=o.state)
            if o.state != "lost":
                _note_bought(o, qty)
            snap = _PUB["snap"] or {}
            if o.req in _BOUGHT and snap.get("ok") and not snap.get("held"):
                # before it is told below: the flat account published until now is not one to book the fill against
                found = True
                _publish({"ok": False, "waiting": "session", "positions": [], "error": "讀不到富邦帳戶，重試中 / Can’t read the Fubon account, retrying"})
            try:
                _save_told()
            except OSError as e:
                o.state = was[0]
                _log(f"order record not written ({type(e).__name__})")
    return found


# ── limit orders that rest: the entry side of lib/execute's chase ────────────
# One run = one entry worked by lib/execute's thread (lib/order_fubon.LimitRun): it posts, asks, cancels, posts again, and its
# remainder goes as an ordinary market request that names the run. Each request is answered at once; what rests is kept in
# RESTING_PATH. A lot count is final only from an order list read after the cancel. 富邦 has no post-only order.
RUN_OVER = "run_over"
RUNS = {}      # {run_id: {root, action, contract, months, began, asked, over}}, this process's
_CLOSED = {}   # {root: when this process last took a close of it}
_UP = {"at": time.time()}   # a run that began before this process did is not this process's to go on with
_LIMITS = {}   # {rid: Resting}, the settled ones of the last days included
_HOLD = {"until": 0.0}      # RESTING_PATH did not read: what may rest is not known until that session closes


class Resting:
    """One limit order of a run. `done`: 富邦's list has said how it ended, `filled` lots. `ends`: the close of its session.
    phase "lost": a list read after that close does not have it, and the account has to tell (manager/reconciler, from `held`: what
    the account held without it, by month, read at `held_at`). `steps`: [when seen, lots by then]."""
    KEPT = ("rid", "run", "root", "contract", "action", "lots", "price", "user_def", "at", "ends", "done", "filled", "avg", "phase",
            "held", "held_at", "steps")

    def __init__(self, sent=None, **kw):
        self.done, self.filled, self.avg, self.phase = False, 0, 0.0, "sending"
        self.held, self.held_at, self.steps = None, None, []
        self.__dict__.update(kw)
        self.sent = sent or Sent(self.user_def, self.lots)
        self.listed, self.pull_at, self.fill_at = 0.0, 0.0, 0.0

    def row(self):
        return {**{k: getattr(self, k) for k in self.KEPT}, "order_no": self.sent.order_no, "seq_no": self.sent.seq_no}

    def out(self):
        """Is 富邦 still to say how it ended? Past its session too: it may have filled with nobody looking."""
        return not self.done and self.phase != "lost"

    def over(self):
        """Its session is over, and what filled in it is in a list read from here on."""
        return time.time() >= self.ends + fubon_vault.ORDER_SETTLE_S


def _save_resting():
    now = time.time()
    for rid in [r for r, o in _LIMITS.items() if now - o.at > (RESTING_KEEP_S if o.done and not o.filled else RESTING_OPEN_KEEP_S)]:
        del _LIMITS[rid]
    _atomic_write(RESTING_PATH, {"at": now, "key_fp": _KEY_FP, "orders": [o.row() for o in _LIMITS.values()]})


def _keep_resting():
    try:
        _save_resting()
    except OSError as e:   # the orders themselves are known here; the next change writes them all again
        _log(f"limit orders not written ({type(e).__name__})")


def _load_resting(s, bound_key):
    """What the process before this one left, of a session that is over too: settled by _tend before a new entry goes out.
    No file: nothing, and none is made."""
    RUNS.clear()
    _LIMITS.clear()
    _HOLD["until"] = 0.0
    _UP["at"] = time.time()
    try:
        doc = load_json(RESTING_PATH, encoding="utf-8")
        rows = doc["orders"] if doc.get("key_fp") == bound_key else []
        for r in rows:
            nos = {k: r.pop(k) for k in ("order_no", "seq_no")}
            o = Resting(**r)
            o.sent.order_no, o.sent.seq_no = nos["order_no"], nos["seq_no"]
            _LIMITS[o.rid] = o
            if o.out():
                s.track(o.sent)
    except FileNotFoundError:
        return
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        _HOLD["until"] = tw_clock.session_end() or 0.0
        guard.audit("limit_record_unreadable", venue=venue_traits.FUBON, error=type(e).__name__)
        _log(f"the record of limit orders does not read ({type(e).__name__}) — no entry until this session closes")


def _run_over(run):
    return run["over"] or run["began"] <= _CLOSED.get(run["root"], 0.0)


def _left_out():
    """The orders not settled that belong to no run that goes on."""
    return [o for o in list(_LIMITS.values()) if o.out() and (o.run not in RUNS or _run_over(RUNS[o.run]))]


def _entry_waits(root):
    return time.time() < _HOLD["until"] or any(o.root == root for o in _left_out())


def _with_own(months, run):
    """`months` (the book's) and the one this run has filled lots in: the book has none of them until the run ends."""
    if months is None or not run or not any(o.filled or o.sent.reported()[0] for o in _LIMITS.values() if o.run == run["id"]):
        return months
    return sorted({*months, contracts.ym(*contracts.month_of(run["contract"]))})


def _mark_sent():
    """A limit fill counts as a send from here: no read before the settle window is over is acted on."""
    try:
        fubon_vault.mark_order_sent()
    except OSError as e:
        _log(f"last-order marker not written ({type(e).__name__})")
    _SENT["at"] = fubon_vault._last_order_mem or time.time()


def _its(o, row):
    """`row`, or None when it is another order's: an order number is used again on another day."""
    if row is not None and (_name(row["buy_sell"]) != ("Buy" if o.action == "buy" else "Sell") or _number(row["lot"]) not in (None, o.lots)
                            or str(row["user_def"] or o.user_def) != o.user_def):
        return None
    return row


def _seen(s, o, row, over=False):
    """What the reports and `row` (its line in a list read just now, or None) say of `o`. True: it has ended and its lots are
    known. A row of status 10 is not an end, whatever it lists: a limit order stays out with part of it filled — until its
    session is `over`."""
    row = _its(o, row)
    qty, avg, _told, counted = o.sent.filled(row)
    if qty > o.filled:
        o.fill_at = time.time()
        o.filled, o.avg = min(qty, o.lots), avg
        o.steps.append([o.fill_at, o.filled])
        _keep_resting()
    status = None if row is None or row["status"] is None else int(row["status"])
    if qty >= o.lots or counted and (over or status in (30, 40, 90)):
        if qty > o.lots:
            guard.audit("limit_overfill", contract=o.contract, lots=o.lots, fill_qty=qty)
        o.done, o.phase = True, "done"
        s.untrack(o.sent)
        _keep_resting()
        guard.audit("limit_ended", contract=o.contract, lots=o.lots, fill_qty=o.filled, action=o.action)
    return o.done


def _pull(s, o, wait=PULL_WAIT_S):
    """Cancel `o` and read the list after it; past its session, only read. True: it has ended and its lots are known; False: not
    known — "lost" when that list does not have it."""
    until, canceled, gone = time.time() + wait, False, False
    while not o.done:
        row, over = None, o.over()
        try:
            if o.sent.raw is None and not over:
                _seen(s, o, _own_row(s, o.sent))
            if o.done:
                break
            if o.sent.raw is not None and not canceled and not over:
                r = s.call("cancel", s.sdk.futopt.cancel_order, s.acct, o.sent.raw)
                canceled = getattr(r, "is_success", False) is True   # a refused one: what filled is in the list just the same
            row = _own_row(s, o.sent)
            o.listed = time.time()
            gone = over and _its(o, row) is None
        except Exception as e:  # noqa: BLE001
            _log(f"limit order not settled: {_sanitize(e)}")
        if _seen(s, o, row, over) or gone or s.gone or time.time() >= until:
            break
        _beat()
        time.sleep(min(QUERY_EVERY_S, max(0.0, until - time.time())))
    if not o.done:
        was, o.phase = o.phase, "lost" if gone else "unknown"
        o.pull_at = time.time() + PULL_AGAIN_S
        if o.phase != was:
            _keep_resting()
        if gone:
            s.untrack(o.sent)
            guard.audit("limit_not_listed", contract=o.contract, lots=o.lots, fill_qty=o.filled, action=o.action)
    return o.done


def _close_comes(s, root):
    """A close of `root` was taken: no run of it goes on, whether or not it has an order out now, and what is out is pulled
    first. True when any of it filled."""
    _CLOSED[root] = time.time()
    filled = False
    for run in RUNS.values():
        if run["root"] == root:
            run["over"] = run["over"] or "close"
            filled = filled or bool(_with_own([], run))
    for o in [o for o in _LIMITS.values() if o.root == root and o.out()]:
        _pull(s, o)
        filled = filled or bool(o.filled)
    return filled


def _pull_all(s, wait=5.0):
    """Before the logout: nothing of a run stays out."""
    until = time.time() + wait
    for o in [o for o in _LIMITS.values() if o.out()]:
        if s is None or s.gone or s._stuck or time.time() >= until:
            return
        _pull(s, o, min(1.0, max(0.0, until - time.time())))


def _tend(s):
    """One look at what is not settled: 富邦's list every LIST_EVERY_S; pulled when its run is over, its process silent or the
    session about to close."""
    if not any(o.out() for o in _LIMITS.values()):
        return
    now = time.time()
    for run in RUNS.values():
        if now - run["asked"] > RUN_SILENT_S:
            run["over"] = run["over"] or "silent"
    left = {o.rid for o in _left_out()}
    for o in [o for o in _LIMITS.values() if o.out()]:
        if s.gone:
            return
        end, was = contracts.closes_at(o.contract), o.filled
        if o.rid in left or end is None or min(end, o.ends) - now <= CLOSE_LEAD_S:
            if now >= o.pull_at and (_pull(s, o, 0.0) and o.filled or o.filled > was) \
                    and (o.run not in RUNS or RUNS[o.run]["over"] == "silent"):
                _mark_sent()   # nobody else will: its run's process is gone
        elif now - o.listed >= LIST_EVERY_S:
            o.listed = now
            try:
                _seen(s, o, _own_row(s, o.sent))
            except Exception as e:  # noqa: BLE001
                _log(f"order list not read: {_sanitize(e)}")


class Book:
    """The best bid and ask of the month a run works, from 富邦's stream (`books`): its REST quote has only those at the last
    trade. Written from 富邦's documentation, not run yet: anything not understood reads as no quote."""

    def __init__(self, client):
        self.client, self.at, self.dead, self.up, self.key, self.best = client, 0.0, False, False, None, None
        for name, fn in (("message", self._message), ("disconnect", self._down), ("error", self._down)):
            client.on(name, fn)
        self._start()

    def _start(self):
        self.started, self.dead, self.up = time.time(), False, False
        # a thread of its own: connect() waits in a loop with no end, and s.call's would count as a stuck session
        threading.Thread(target=self._connect, daemon=True, name="fubon-book").start()

    def _connect(self):
        try:
            self.client.connect()
            self.up, self.at = True, time.time()
            self._subscribe()
        except Exception as e:  # noqa: BLE001
            self.dead = True
            _log(f"quote stream not up: {_sanitize(e)}")

    def _down(self, *_a):
        self.dead, self.best = True, None
        if not self.up:   # ends connect()'s loop: it looks at nothing else
            self.client.error, self.client.auth_status = ConnectionError("quote stream closed"), 3

    def _subscribe(self):
        if self.key and self.up:
            self.client.subscribe({"channel": "books", "symbol": self.key[0], "afterHours": self.key[1]})

    def watch(self, code):
        key = (code, tw_clock.session_kind() == "night")
        if self.dead and time.time() - self.started >= 30:
            self.key, self.best = key, None
            try:
                self.client.disconnect()
            except Exception:  # noqa: BLE001
                pass
            self._start()
        elif key != self.key:
            try:
                self.key, self.best = key, None
                self._subscribe()
            except Exception as e:  # noqa: BLE001
                self.dead = True
                _log(f"quote stream not asked: {_sanitize(e)}")

    def _message(self, raw):
        try:
            self.at = time.time()
            m = json.loads(raw)
            d = m.get("data")
            if m.get("event") not in ("data", "snapshot") or m.get("channel", "books") != "books" or not self.key \
                    or d.get("symbol") != self.key[0]:
                return
            # subscribed while its session is shut: the snapshot is of the one before
            if m["event"] == "snapshot" and time.time() - float(d.get("time") or 0) / 1e6 > BOOK_SNAPSHOT_MAX_S:
                return
            bid, ask = ((_number((d.get(k) or [{}])[0].get("price")) or 0.0) for k in ("bids", "asks"))
            self.best = None if d.get("isTrial") or not 0 < bid < ask else (bid, ask)
        except Exception:  # noqa: BLE001
            self.best = None

    def now(self):
        return self.best if self.up and not self.dead and time.time() - self.at <= BOOK_LIVE_S else None


def _watch(s, code):
    if s.book is None:
        s.book = Book(s.sdk.marketdata.websocket_client.futopt)
    s.book.watch(code)


def _limit_request(req):
    """The fields of a request that may lead to a send, checked as a market order's are."""
    if not CHASES:
        raise UserRefusal("富邦限價追價還沒開放，這筆單沒有送出")
    fields = {k: req.get(k) for k in ("venue", "market", "symbol", "action", "qty", "unit", "intent")}
    _check_request(fields)
    if fields["intent"] != "entry":
        raise ValueError("a limit order is for an entry only — not sent")
    if time.time() > float(req.get("expires_at") or 0):
        raise ValueError("request expired before the worker took it")
    months = req.get("book_months")
    if months is not None and not (isinstance(months, list) and all(isinstance(m, str) for m in months)):
        raise ValueError("the request's book_months is not a list of months")
    _check_gates(req, fields)
    return fields, months


def _limit_open(s, req):
    """A run may start: the month it works, checked as for a market entry."""
    fields, months = _limit_request(req)
    root, now = fields["symbol"], time.time()
    if float(req["began"]) <= max(_CLOSED.get(root, 0.0), _UP["at"]):
        return {"status": RUN_OVER}
    if _entry_waits(root):
        return {"status": "deferred", "error": "an earlier limit order is still being settled"}
    snap = read_positions(s)
    code = pick_contract(snap["positions"], root, "entry", fields["action"], int(fields["qty"]), snap["listed"], book_months=months)
    for old in [k for k, r in RUNS.items() if now - r["asked"] > 3600]:
        del RUNS[old]
    RUNS[req["run_id"]] = {"id": req["run_id"], "root": root, "action": fields["action"], "contract": code,
                           "began": float(req["began"]), "asked": now, "over": None}
    try:
        _watch(s, code)
    except Exception as e:  # noqa: BLE001 — no quote: the run posts nothing and its lots go market
        _log(f"quote stream not asked for: {_sanitize(e)}")
    return {"status": "open", "symbol": code}


def _limit_place(s, req):
    """One limit order out. `rid` names it from before the send: 'resting', or 'unknown' (it may be out), a refusal, RUN_OVER."""
    fields, months = _limit_request(req)
    run, rid, now = RUNS.get(req["run_id"]), str(req["rid"]), time.time()
    if run is None or _run_over(run) or (run["root"], run["action"]) != (fields["symbol"], fields["action"]):
        return {"status": RUN_OVER}
    run["asked"] = now
    price = _number(req.get("price"))
    if price is None or price <= 0 or price != int(price):   # these three trade in whole points
        raise ValueError(f"price {req.get('price')!r} is not a whole number of points — not sent")
    if rid in _LIMITS or any(o.out() for o in _LIMITS.values() if o.run == run["id"]):
        raise ValueError("this run already has an order out — not sent")
    end = contracts.closes_at(run["contract"])
    if end is None or end - now <= CLOSE_LEAD_S:
        return {"status": "closing"}
    snap = read_positions(s)
    code = pick_contract(snap["positions"], fields["symbol"], "entry", fields["action"], int(fields["qty"]), snap["listed"],
                         book_months=_with_own(months, run))
    if code != run["contract"]:
        run["over"] = "month"
        return {"status": RUN_OVER}
    user_def = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(6))
    order = _order(code, fields, user_def, int(price))
    if s.gone:
        raise SessionGone("the 富邦 session ended before the send")
    if time.time() > float(req["expires_at"]):
        raise ValueError("request expired while the account was being read")
    _check_gates(req, fields)
    held = req.get("held") if isinstance(req.get("held"), dict) else None
    o = Resting(rid=rid, run=run["id"], root=run["root"], contract=code, action=run["action"], lots=int(fields["qty"]),
                price=int(price), user_def=user_def, at=time.time(), ends=end, held=held, held_at=_number(req.get("held_at")))
    _LIMITS[rid] = o
    try:
        _save_resting()
    except OSError as e:
        del _LIMITS[rid]
        raise ValueError(f"the limit order's record was not written ({type(e).__name__}) — not sent") from None
    guard.audit("limit_sent", contract=code, price=int(price), **fields)
    s.track(o.sent)
    return _posted(s, o, order)


def _posted(s, o, order):
    """The send, and what 富邦 said to it. No yes: the order list decides, as in _look."""
    msg, answered = "", False
    try:
        r = s.call("place_order", s.sdk.futopt.place_order, s.acct, order)
        answered, msg = True, str(getattr(r, "message", "") or "")
        if getattr(r, "is_success", False) is True:
            if getattr(r, "data", None) is not None:
                o.sent.raw = r.data
                o.sent.know(_row(r.data))
            if getattr(o.sent.raw, "is_pre_order", False) is True or getattr(o.sent.raw, "status", None) == 0:
                done = _pull(s, o)
                return {"status": "closing"} if done and not o.filled else _limit_answer(o)
            return _resting(o)
    except Exception as e:  # noqa: BLE001 — may have reached the exchange
        msg = _sanitize(e)
        answered = SYMBOL_ERR in str(e)
    code, row, read = reject_code(msg) if answered else None, None, False
    for _ in range(3):
        try:
            row, read = _own_row(s, o.sent), True
            break
        except (SdkStuck, SessionGone):
            break
        except Exception as e:  # noqa: BLE001
            _log(f"order list not read: {_sanitize(e)}")
            time.sleep(REQUEST_CHECK_S)
    if row is not None and not _seen(s, o, row):
        return _resting(o)
    if o.filled:
        return _resting(o)
    if o.done or row is None and (code == SYMBOL_ERR or read and code in REJECTED):
        o.done, o.phase = True, "done"
        s.untrack(o.sent)
        _keep_resting()
        if code in NOT_TRADABLE:
            _UNTRADABLE.add(o.contract)
        err = redact(str((row or {}).get("error_message") or "") or msg or "refused with no message")[:200]
        guard.audit("order_error", error=err, contract=o.contract, code=code)
        return {"status": "rejected", "from_broker": True, "error": err, "code": code or reject_code(err), "symbol": o.contract}
    o.phase = "unknown"
    _keep_resting()
    guard.audit("order_unknown_status", error=redact(msg)[:200], contract=o.contract)
    return _limit_answer(o)


def _resting(o):
    o.phase = "resting"
    _keep_resting()
    return _limit_answer(o)


def _limit_answer(o):
    return {"status": "resting" if o.phase == "resting" else "done" if o.done else "unknown", "rid": o.rid, "symbol": o.contract,
            "filled": o.filled, "avg": o.avg or None, "ordno": o.sent.order_no or "", "seqno": o.sent.seq_no or "", "ends": o.ends}


def _limit_status(s, req):
    """What this process knows now, and the best bid and ask: 富邦 is not asked. Never what an order is settled by."""
    run, o = RUNS.get(req.get("run_id")), _LIMITS.get(req.get("rid"))
    if run:
        run["asked"] = time.time()
    best = s.book.now() if s.book is not None else None
    told = None
    if o is not None and not o.done:
        _seen(s, o, None)
        told = o.sent.reported()[2]
    out = _limit_answer(o) if o is not None else {"status": "none"}
    return dict(out, ended=bool(o is not None and (o.done or told in (30, 40, 90))), over=run is None or bool(_run_over(run)),
                bid=best and best[0], ask=best and best[1])


def _limit_cancel(s, req):
    """'done' with the lots of a list read after the cancel, or 'unknown'."""
    o = _LIMITS.get(req.get("rid"))
    if o is None:
        return {"status": "unknown", "error": "no such limit order here"}
    if o.run in RUNS:
        RUNS[o.run]["asked"] = time.time()
    if not o.done:
        o.phase = "resting"
        _pull(s, o)
    return _limit_answer(o)


def _limit_end(s, req):
    """The run is over. What it filled counts as a send from here, before its thread lets the symbol go."""
    run = RUNS.pop(req.get("run_id"), None)
    mine = [o for o in _LIMITS.values() if o.run == req.get("run_id")]
    if run is not None:
        for o in [o for o in mine if o.out()]:
            _pull(s, o)
    if any(o.out() or o.fill_at > _SENT["at"] for o in mine):
        _mark_sent()
    return {"status": "ended"}


# {kind: fn(s, req) → the answer}: the requests that are answered at once. One sends no market order, waits for no fill
# and no settle window; of them only the end of a run writes the last-order marker.
ASKS = {"limit_open": _limit_open, "limit_place": _limit_place, "limit_status": _limit_status, "limit_cancel": _limit_cancel,
        "limit_end": _limit_end}


def _waiting(skip):
    """The names of the requests nobody has taken, in the order to serve them: by the digit lib/order_fubon puts first
    (a close, then a cancel, then the rest), the oldest first within one. No digit: with the rest."""
    try:
        names = [n for n in os.listdir(ORDERS_DIR) if n.endswith((".req.json", ".ask.json")) and n not in skip]
    except OSError:
        return []
    return sorted(names, key=lambda n: (n[:2] if n[:2] in ("0-", "1-") else "2-", _mtime(os.path.join(ORDERS_DIR, n))))


def _answer(s, req, ask):
    if s.gone:
        raise UserRefusal("富邦連線中斷，這筆單沒有送出")
    if not ask:
        return execute(s, req)
    fn = ASKS.get(req.get("kind"))
    if fn is None:   # never read as an order
        raise ValueError(f"request kind {req.get('kind')!r} is not one this worker knows — nothing sent")
    return fn(s, req)


def serve_requests(s):
    """Serve as many requests as are waiting now, looking again before each: a close that came in meanwhile goes next.
    Returns how many were served. Open for reading alone: none."""
    if not TRADES:
        return 0
    served, skip = 0, set()
    for _ in range(len(_waiting(skip))):
        n = next(iter(_waiting(skip)), None)
        if n is None:
            break
        skip.add(n)
        base, ask = os.path.join(ORDERS_DIR, n[:-len(".req.json")]), n.endswith(".ask.json")
        try:
            os.rename(os.path.join(ORDERS_DIR, n), base + ".taken")  # the requester can no longer cancel it
        except OSError:
            continue
        try:
            resp = _answer(s, load_json(base + ".taken", encoding="utf-8"), ask)
        except Exception as e:  # noqa: BLE001
            resp = {"status": "rejected", "error": redact(e)[:200] if isinstance(e, UserRefusal) else _sanitize(e)}
        try:
            _atomic_write(base + ".resp.json", resp)
        except OSError as e:
            # the order may be out: the requester's OrderNotConfirmed parks it, the worker stays up
            _log(f"answer not written ({type(e).__name__}) — the requester reads it as unconfirmed")
        served += 1
    return served


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _sweep_orders():
    """What a requester that died before reading its answer left in ORDERS_DIR: gone after a day."""
    try:
        names = os.listdir(ORDERS_DIR)
    except OSError:
        return
    cutoff = time.time() - ORDER_FILES_MAX_AGE_S
    for n in names:
        path = os.path.join(ORDERS_DIR, n)
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            pass


def _beat():
    """The file's time is the beat; its text says whether this worker takes limit requests (lib/order_fubon._takes_limits: one
    from before an update says nothing). Never emptied to be written: read in between, it would say the worker is an old one."""
    word = "limits" if CHASES else ""
    try:
        try:
            with read_retry(open, HEARTBEAT_PATH, encoding="utf-8") as f:
                if f.read() == word:
                    os.utime(HEARTBEAT_PATH)
                    return
        except (OSError, ValueError):
            pass
        os.makedirs(os.path.dirname(HEARTBEAT_PATH), exist_ok=True)
        tmp = f"{HEARTBEAT_PATH}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(word)
        atomic_replace(tmp, HEARTBEAT_PATH)
    except OSError:
        pass


# ── login: the ladder and the stop ───────────────────────────────────────────

def _last_positions():
    try:
        rows = load_json(OUT_PATH, encoding="utf-8").get("positions")
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError, AttributeError):
        return []


def _login_stopped(err, reason="UNKNOWN"):
    """A login that ends here: STOP record, then the user's P1 — once, since a daemon start with the record present
    exits before this. Only 富邦 stops: no HALT is tripped."""
    held = [f"{str(r.get('productid'))[:12]} {int(r.get('net') or 0):+d}" for r in _last_positions()][:10] or None
    _atomic_write(STOP_PATH, {"at": time.time(), "error": err, "reason": reason})
    _clear_retry()
    events.emit("venue_login_blocked", venue="fubon", reason=reason, positions=held)
    try:
        _write_snapshot({"ok": False, "error": err, "login_stopped": True, "reason": reason})
    except OSError as e:
        _log(f"stopped snapshot not written ({type(e).__name__})")
    _log(f"login stopped until the user confirms one (--once): {reason} {err}")
    sys.exit(LOGIN_STOPPED_EXIT)


_NO_STREAK = {"failures": 0, "retry_at": 0.0, "error": None, "since": None, "announced_at": None, "unknown": 0}


def _retry_state():
    """The running streak of logins that got no session (since: its first; announced_at: its last
    exchange_unreachable; unknown: the UNKNOWN_TRIES used)."""
    try:
        s = load_json(RETRY_PATH, encoding="utf-8")
        st = {"failures": int(s.get("failures") or 0), "retry_at": float(s.get("retry_at") or 0), "error": s.get("error"),
              "since": float(s["since"]) if s.get("since") else None,
              "announced_at": float(s["announced_at"]) if s.get("announced_at") else None,
              "unknown": int(s.get("unknown") or 0)}
    except FileNotFoundError:
        return dict(_NO_STREAK)
    except (OSError, ValueError, AttributeError, TypeError):
        # unreadable: spaced as the longest wait, never an immediate login; the tries at an unknown message are used
        now = time.time()
        return dict(_NO_STREAK, failures=1, retry_at=now + LOGIN_RETRY_LONG_S, since=now, unknown=UNKNOWN_TRIES)
    if st["retry_at"] < time.time() - 2 * LOGIN_RETRY_LONG_S:
        return dict(_NO_STREAK, unknown=st["unknown"])  # left by a worker stopped mid-wait long ago: a new streak
    return st


def _save_retry(st):
    try:
        _atomic_write(RETRY_PATH, st)
    except OSError as e:
        _log(f"login retry state not written ({type(e).__name__})")


def _clear_retry():
    try:
        os.remove(RETRY_PATH)
    except OSError:
        pass


def _halted():
    return guard.hand_wired_halted(venue_traits.FUBON)


def _book_open():
    """Blave holds lots here by the last round's record; without one, any the last account read showed."""
    try:
        doc = load_json(os.path.join(WORKSPACE, guard.p("manager/last_reconcile.json", guard.hand_wired_owner(venue_traits.FUBON))),
                        encoding="utf-8")
        book = doc["ledger"]
        return any((book.get(root) or {}).get("qty") or (book.get(root) or {}).get("size") for root in contracts.ROOTS)
    except (OSError, ValueError, KeyError, AttributeError, TypeError, RuntimeError):   # RuntimeError: the account list does not read
        return any(r.get("net") for r in _last_positions() if isinstance(r, dict))


def retry_wait_s(failures):
    return LOGIN_RETRY_S[failures - 1] if failures <= len(LOGIN_RETRY_S) else LOGIN_RETRY_LONG_S


def next_announce_at(since, announced_at):
    """When exchange_unreachable is next due for a streak: 25 minutes in, at its 30-minute P1 mark, then every
    UNREACHABLE_REPEAT_S (= lib/sinopac_worker). None: no streak."""
    if since is None:
        return None
    if announced_at is None:
        return since + UNREACHABLE_AFTER_S
    if announced_at - since < UNREACHABLE_P1_AT_S:
        return since + UNREACHABLE_P1_AT_S
    return announced_at + UNREACHABLE_REPEAT_S


def _announce_if_due(st, now, code):
    """exchange_unreachable for this streak when due; paused, only while Blave still holds lots. True when it went out."""
    at = next_announce_at(st["since"], st["announced_at"])
    if at is None or now < at or (_halted() and not _book_open()):
        return False
    events.emit("exchange_unreachable", venue="fubon", minutes=int((now - st["since"]) // 60), code=code, kind="transient")
    st["announced_at"] = now
    return True


def _wait_retry(st, positions):
    """Logged out until st['retry_at'], the snapshot restamped every POLL_S as `waiting`: the reconciler skips the
    round instead of counting a failed read. No heartbeat meanwhile: lib/order_fubon refuses an order before
    writing its request."""
    while time.time() < st["retry_at"] and not _STOP.is_set():
        if _announce_if_due(st, time.time(), "login"):
            _save_retry(st)
        at = time.strftime("%H:%M", time.gmtime(st["retry_at"] + 8 * 3600))
        text = (f"富邦連線中斷，{at} 重新登入" if st["error"] == SESSION_LOST_ERR
                else f"富邦登入失敗 {st['failures']} 次（{st['error']}），{at} 再試" if st["error"]
                else f"富邦上一次登入沒有結果（程序中斷），{at} 再試")
        try:
            _write_snapshot({"ok": False, "waiting": "login_retry", "retry_at": st["retry_at"], "positions": positions,
                             "error": text})
        except OSError as e:
            _log(f"waiting snapshot not written ({type(e).__name__})")
        due = next_announce_at(st["since"], st["announced_at"])
        wake = min(st["retry_at"], due) if due is not None and due > time.time() else st["retry_at"]
        _STOP.wait(max(0.0, min(POLL_S, wake - time.time())))


def _logged_in_before(bound_key):
    try:
        return bool(bound_key) and load_json(LOGIN_OK_PATH, encoding="utf-8").get("key_fp") == bound_key
    except (OSError, ValueError, AttributeError):
        return False


def _note_login_ok(bound_key):
    try:
        _atomic_write(LOGIN_OK_PATH, {"key_fp": bound_key, "at": time.time()})
    except OSError as e:
        _log(f"login record not written ({type(e).__name__})")


def next_try(st, e, before, now):
    """After a login that failed with `e`: when to try again and the streak then, or None = stop and tell the user."""
    if retryable(e):
        return dict(st, retry_at=now + retry_wait_s(st["failures"]))
    if _login_reason(e) not in ("UNKNOWN", "NO_KEY", "TESTED") or not before:   # these two: an account that worked gets the same tries as before
        return None
    if tw_clock.close_hold(now) is not None:   # shut: may be 富邦's own maintenance. Not counted, nobody told
        real = tw_clock.corrected(now)
        at = tw_clock.next_pre_open(real) - PRE_LOGIN_LEAD_S + (now - real)
        return dict(st, retry_at=max(at, now + retry_wait_s(st["failures"])), since=None, announced_at=None)
    if st["unknown"] >= UNKNOWN_TRIES:
        return None
    return dict(st, unknown=st["unknown"] + 1, retry_at=now + retry_wait_s(st["failures"]))


def _login_with_retry(c, bound_key, outage):
    """login(c), tried again on the ladder as long as next_try says so; any other failure stops (_login_stopped).
    The attempt is written down as already failed before it is made: a process that dies inside it, or crashes soon
    after, restarts on the ladder. `outage` takes the ended streak's clock: a session whose reads still fail goes
    on counting from it."""
    st = _retry_state()
    positions = _last_positions()
    try:
        _write_snapshot({"ok": False, "waiting": "login", "positions": positions, "error": "富邦登入中"})
    except OSError as e:
        _log(f"logging-in snapshot not written ({type(e).__name__})")
    while True:
        _wait_retry(st, positions)
        if _STOP.is_set():
            sys.exit(0)
        if _bound_key() not in (None, bound_key):
            _log("富邦 unbound or rebound while waiting to log in — not logging in")
            _drop_snapshot()
            sys.exit(NOT_BOUND_EXIT)
        now = time.time()
        st = dict(st, failures=st["failures"] + 1, since=st["since"] or now)
        st["retry_at"] = now + retry_wait_s(st["failures"])
        try:
            _atomic_write(RETRY_PATH, st)
        except OSError as e:
            _log(f"login record not written ({type(e).__name__}) — not logging in")
            sys.exit(STATE_EXIT)
        try:
            s = login(c)
        except Exception as e:  # noqa: BLE001
            err = _sanitize(e)
            again = next_try(st, e, _logged_in_before(bound_key), time.time())
            if again is None:
                _login_stopped(err, _login_reason(e))
            st = dict(again, error=err)
            _save_retry(st)
            _log(f"login failed ({err}) — again in {st['retry_at'] - time.time():.0f}s")
            if isinstance(e, SdkStuck):   # its thread is still inside the SDK: the next try is a new process's
                sys.exit(SESSION_LOST_EXIT)
            continue
        _note_login_ok(bound_key)
        # failures and retry_at stay: a crash soon after this login restarts on the ladder (_serve clears them)
        _save_retry(dict(st, error=None, since=None, announced_at=None, unknown=0))
        if st["error"]:
            outage.update(since=st["since"], announced_at=st["announced_at"])
        return s


def _mark_enabled():
    """True once the marker is on disk. False = it could not be written: no login."""
    if os.path.exists(ENABLED_PATH):
        return True
    try:
        _atomic_write(ENABLED_PATH, {"at": time.time()})
        return True
    except OSError as e:
        _log(f"futures-enabled marker not written ({type(e).__name__}) — not logging in")
        return False


def _probe(**fields):
    _atomic_write(PROBE_PATH, dict(fields, read_at=time.time()))


def run_once():
    """The user's confirmed login: one login + read → probe file; clears STOP on success."""
    if not VERIFIED:
        _probe(ok=False, error="unverified")
        _log("富邦 futures is not live-verified yet — no login")
        return UNVERIFIED_EXIT
    try:
        c = creds()
    except fubon_vault.NotBound as e:  # nothing was logged in with: no marker, no STOP touched
        _probe(ok=False, error="not bound")
        _log(f"probe not run: {e}")
        return NOT_BOUND_EXIT
    except Exception as e:  # noqa: BLE001
        c = e
    if not _mark_enabled():
        return STATE_EXIT
    with quiet_sdk():
        return _run_once(c)


def _run_once(c):
    s = None
    try:
        if isinstance(c, Exception):
            raise c
        s = login(c)
        _note_login_ok(_fp(c))
        snap = read_account(s)
        _probe(**snap, ok=True, error=None)
        was_stopped = os.path.exists(STOP_PATH)
        try:
            os.remove(STOP_PATH)
        except OSError:
            pass
        if was_stopped:
            events.emit("venue_login_recovered", venue="fubon")
        _clear_retry()
        _log(f"probe ok, {len(snap['positions'])} contract months held")
        return 0
    except Exception as e:  # noqa: BLE001
        _probe(ok=False, error=_sanitize(e), reason=_login_reason(e) if s is None else "READ")
        _log(f"probe failed: {_sanitize(e)}")
        return 2
    finally:
        close_session(s)


def _fp(c):
    return fubon_vault.bound_env(c["fubon_api_key"], c["fubon_person_id"])["fubon_api_key"]


def main():
    os.chdir(WORKSPACE)  # lib/guard's HALT / audit paths are workspace-relative, and the `log` file is held here
    # started from inside an agent turn, its first order would take that turn's order lock and hold it for the
    # worker's life (lib/guard._turn_money_lock)
    os.environ.pop("BLAVE_TURN_INTERRUPT_FILE", None)
    os.environ.pop("BLAVE_TURN_PID", None)
    guard.mark_money_process()
    if not VERIFIED:
        _log("富邦 futures is not live-verified yet — no login")
        return UNVERIFIED_EXIT
    try:
        c = creds()   # first: the credentials line comes off stdin before the stop-on-EOF watch drains the pipe
    except fubon_vault.NotBound as e:
        _log(f"not started: {e}")
        return NOT_BOUND_EXIT
    except Exception as e:  # noqa: BLE001
        c = e
    if not os.path.exists(WANTED_PATH):
        _log("not started: the 富邦 connect flow has not finished on this machine")
        return NOT_BOUND_EXIT
    if not _mark_enabled():
        return STATE_EXIT
    if os.path.exists(STOP_PATH):
        _log("a previous login failed — not logging in until the user confirms one (--once)")
        return LOGIN_STOPPED_EXIT
    _watch_stdin()
    with quiet_sdk():
        if isinstance(c, Exception):
            _login_stopped(_sanitize(c), _login_reason(c))
        return _serve(c)


def _watch_stdin():
    """STOP_ON_EOF: the parent closing our stdin (or dying) asks for a stop."""
    if os.environ.get(STOP_ON_EOF) != "1":
        return

    def watch():
        try:
            while os.read(0, 4096):
                pass
        except OSError:
            pass
        _STOP.set()
    threading.Thread(target=watch, daemon=True, name="stdin-eof").start()


# ── loop ─────────────────────────────────────────────────────────────────────

def due(now, pos_q, margin_q):
    """{'positions', 'margin'}: the scheduled reads due now. Shut: one just before each session (a dead login is found
    before the open) and one after it."""
    real = tw_clock.corrected(now)
    if tw_clock.in_session(real):
        return {k for k, at, every in (("positions", pos_q, POS_S), ("margin", margin_q, MARGIN_S)) if now - at >= every}
    if now - pos_q < POS_S:
        return set()
    opening = tw_clock.close_hold(now) is None and tw_clock.close_hold(pos_q) is not None
    return {"positions", "margin"} if opening or tw_clock.in_session(tw_clock.corrected(pos_q)) else set()


def _settle_at():
    return max(time.time(), _SENT["at"] + fubon_vault.ORDER_SETTLE_S)


_PUB = {"snap": None, "at": 0.0}


def _publish(snap):
    """Write `snap` with how fresh it is: `maintenance` 'closed' outside the session, `poll_s` inside it
    (lib/account_fubon's stuck-worker check), and today's query count."""
    now = time.time()
    shut = not _in_session()
    out = dict(snap, queries=dict(_COUNT), maintenance="closed" if shut else None, poll_s=None if shut else POS_S,
               sdk_log=hold_sdk_log())
    _PUB.update(snap=dict(snap), at=now)
    try:
        _write_snapshot(out)
    except OSError as e:
        _log(f"snapshot not written ({type(e).__name__})")


def _carried(bound_key, now):
    """The last good snapshot, this key's: what a first empty read after a restart is checked against."""
    try:
        snap = load_json(OUT_PATH, encoding="utf-8")
    except (OSError, ValueError):
        return
    if not isinstance(snap, dict) or snap.get("key_fp") != bound_key:
        return
    if isinstance(snap.get("queries"), dict) and snap["queries"].get("date") == _taipei_day(now):
        _COUNT.update(snap["queries"])
    if snap.get("positions") and now - float(snap.get("read_at") or 0) <= CARRY_MAX_S:
        _LAST.update(positions=snap["positions"], held=True, query_started_at=snap.get("held_at") or snap.get("query_started_at") or 0.0)


def _serve(c):
    global _KEY_FP
    _sweep_orders()
    _KEY_FP = bound_key = _fp(c)
    _carried(bound_key, time.time())
    outage = {"since": None, "announced_at": None}
    s, on_request = None, False
    try:
        s = _login_with_retry(c, bound_key, outage)
        _load_resting(s, bound_key)
        _load_told(s, bound_key)
        return _run(s, bound_key, outage)
    except (SystemExit, KeyboardInterrupt) as e:
        on_request = isinstance(e, KeyboardInterrupt) or not e.code
        raise
    finally:
        _pull_all(s)
        close_session(s)
        if on_request or _STOP.is_set():
            # a session that ended on request: the next start is no crash, and still waits the first spacing. No login
            # got in: the streak stays as it was, its count and the later of the two times
            st = _NO_STREAK if s is not None else _retry_state()
            _save_retry(dict(st, retry_at=max(st["retry_at"], time.time() + LOGIN_RETRY_S[0])))


def _session_over(s, outage):
    """The session ended by itself: the user's part (the key was revoked) stops, anything else is a new login on the
    ladder, by the process the supervisor starts next. The outage clock goes with it."""
    if s.gone != "stuck":
        time.sleep(REQUEST_CHECK_S)   # 304 comes with a disconnect: its report may be a moment behind
    if s.gone == "KEY_REVOKED":
        _login_stopped("富邦通知這把 API Key 已經失效", "KEY_REVOKED")
    now = time.time()
    st = _retry_state()
    st.update(error=SESSION_LOST_ERR, since=min(outage["since"] or now, st["since"] or now),
              announced_at=max(outage["announced_at"] or 0, st["announced_at"] or 0) or None,
              retry_at=max(st["retry_at"], now))
    _save_retry(st)
    try:
        _write_snapshot({"ok": False, "waiting": "login", "positions": _last_positions(), "error": "富邦連線中斷，重新登入中"})
    except OSError as e:
        _log(f"waiting snapshot not written ({type(e).__name__})")
    _log(f"the session is gone ({s.gone}) — the restart logs in again")
    return SESSION_LOST_EXIT


def _run(s, bound_key, outage):
    """Logged in: scheduled reads, the requests, until the session or the process is asked to end."""
    login_at, cur = time.time(), None   # cur: the last published read
    confirm = None    # (positions, read time) the next read must match; "done" once published
    next_read_at, fail_since, log_at, seen_fill = 0.0, None, 0.0, 0.0
    early_at, moved = None, False   # moved: the lots changed since the margin was read
    while True:
        if _STOP.is_set():
            return 0
        if s.gone:
            return _session_over(s, outage)
        if _bound_key() not in (None, bound_key):
            _log("富邦 unbound or rebound — logging out")
            _drop_snapshot()
            return NOT_BOUND_EXIT
        now = time.time()
        if login_at is not None and now - login_at >= LOGIN_STABLE_S:
            _clear_retry()
            login_at = None
        _beat()
        if now - log_at >= POLL_S:
            log_at = now
            if not hold_sdk_log():   # not a reason to leave a position unwatched: the next login refuses (SDK_LOG)
                _log("the workspace's `log` is not a plain file any more — the SDK may be writing there")
        pos_q = float((cur or {}).get("query_started_at") or 0)
        if s.fill_at > seen_fill:
            seen_fill = s.fill_at
            early_at = min(early_at or float("inf"), max(_settle_at(), pos_q + EARLY_GAP_S))
        if confirm != "done" or fail_since is not None:
            want = {"positions", "margin"} if now >= next_read_at else set()
        else:
            want = due(now, pos_q, float(cur.get("margin_read_at") or 0))
            if early_at is not None:
                want.discard("positions")   # none before it: it would start inside a send's settle window
                if now >= early_at:
                    want.add("positions")
            if moved and not want:
                want.add("margin")
        if want:
            try:
                part = (read_account(s) if len(want) == 2 else read_positions(s) if "positions" in want
                        else read_margin(s))
            except (SdkStuck, SessionGone) as e:
                outage["since"] = outage["since"] or now
                _log(_sanitize(e))
                continue
            except Exception as e:  # noqa: BLE001
                now = time.time()
                fail_since = fail_since or now
                outage["since"] = outage["since"] or now
                next_read_at = now + FAIL_RETRY_S
                _log(f"read failed: {_sanitize(e)}")
                if now - fail_since >= READ_RELOGIN_S and not isinstance(e, BothSides):
                    s.gone = "dropped"
                    continue
                if isinstance(e, (LotsDiffer, NoneListed)) or TRANSIENT_RE.search(str(e)) or retryable(e):   # clears by itself: the reconciler skips the round
                    _announce_if_due(outage, now, "session")
                    _publish({"ok": False, "waiting": "session", "positions": (cur or {}).get("positions") or _last_positions(),
                              "error": e.told if isinstance(e, LotsDiffer) else f"讀不到富邦帳戶，重試中（{_sanitize(e)}） / Can’t read the Fubon account, retrying"})
                else:
                    _publish({"ok": False, "positions": (cur or {}).get("positions") or _last_positions(),
                              "error": redact(e)[:200] if isinstance(e, BothSides) else _sanitize(e),
                              **({"reason": "BOTH_SIDES"} if isinstance(e, BothSides) else {})})
            else:
                fail_since = None
                _note_recovered(outage, time.time())
                fresh = dict(cur or {}, **part, ok=True, error=None, currency="TWD")
                rows_of = lambda x: [(r["productid"], r["net"]) for r in (x or {}).get("positions") or []]  # noqa: E731
                moved = "margin_read_at" not in part and (moved or rows_of(fresh) != rows_of(cur))
                if "positions" in part:
                    early_at = _settle_at() if fresh["query_started_at"] < _SENT["at"] + fubon_vault.ORDER_SETTLE_S else None
                if confirm != "done":
                    rows = sorted((r["productid"], r["net"]) for r in fresh["positions"])
                    if confirm is not None and confirm[0] == rows and time.time() - confirm[1] >= LOGIN_CONFIRM_S:
                        confirm = "done"
                    else:
                        if confirm is None or confirm[0] != rows:
                            confirm = (rows, fresh["query_started_at"])
                        next_read_at = time.time() + LOGIN_CONFIRM_S
                        _publish({"ok": False, "waiting": "login", "positions": fresh["positions"], "error": "富邦登入後確認部位中"})
                if confirm == "done":
                    cur = fresh
                    _publish(cur)
        before = _SENT["at"]
        served = serve_requests(s)
        _tend(s)
        found = _look_told(s)
        if served and confirm == "done" and cur and _LAST.get("query_started_at", 0) > float(cur.get("query_started_at") or 0):
            moved = moved or _LAST.get("positions") != cur.get("positions")
            cur = dict(cur, **_LAST)   # a pre-send read is a positions read like any other
            _publish(cur)
        if _SENT["at"] > before:
            early_at = _settle_at()   # one read once it has settled, in place of an earlier send's or a fill's
            seen_fill = s.fill_at
        if found:
            early_at = min(early_at or float("inf"), _settle_at())
        if os.path.exists(REFRESH_FLAG):
            try:
                os.remove(REFRESH_FLAG)
            except OSError:
                pass
            pos_q = float((cur or {}).get("query_started_at") or 0)
            early_at = min(early_at or float("inf"), max(_settle_at(), pos_q + EARLY_GAP_S))
        if time.time() - _PUB["at"] >= POLL_S and _PUB["snap"] is not None:
            _publish(_PUB["snap"])   # read_at only: lib/account_fubon's liveness check
        if not want and not s.gone:
            time.sleep(REQUEST_CHECK_S)


def _note_recovered(outage, now):
    """The first good read after an outage this worker announced: the reconciler sends its 'trading resumed' once its
    account guard passes. Nothing announced, nothing written."""
    since, announced = outage["since"], outage["announced_at"]
    outage.update(since=None, announced_at=None)
    if since is None or announced is None:
        return
    try:
        _atomic_write(RECOVERED_PATH, {"venue": "fubon", "minutes": int((now - since) // 60), "at": now})
    except OSError as e:
        _log(f"recovered note not written ({type(e).__name__}) — no 'trading resumed' for this outage")


def _hard_exit(code):
    """Past every finally (logged out): a lingering native thread must not keep the process alive."""
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except (OSError, ValueError):
        pass
    os._exit(code if isinstance(code, int) else 1)


if __name__ == "__main__":
    _utf8_console()
    _exit_on_signals()
    rc = 1
    try:
        rc = run_once() if "--once" in sys.argv[1:] else main()
    except KeyboardInterrupt:
        rc = 0
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except Exception as e:  # noqa: BLE001 — no traceback: its text would pass no mask any more
        _log(f"worker crashed: {_sanitize(e)}")
    _hard_exit(rc)
