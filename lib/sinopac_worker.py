"""SinoPac (永豐期貨) futures worker — the machine's one Shioaji login.

Tested with a faked SDK (tests/check_sinopac_futures.py). M0-b (2026-11-16, real account,
1.7.11) ran the raw calls once; the desktop runs of 2026-11-23 placed and closed a TMF lot twice
through this worker. While lib/venue_traits' sinopac row lacks "futures" in verified_modes this
worker does not log in at all.

M0-b, 1.7.11:
- contracts load in the background after login. fetch_contracts() then raises
  ShioajiTimeoutError "exclusive access lost", so it is never called; api.Contracts is deprecated
  and Contracts.status does not exist at runtime. Contracts come from contracts v2
  (api.contracts.futures(root) → bases with code + delivery_date), which raises until the load
  is done: login waits for it up to CONTRACTS_WAIT_S, a read before then fails and is retried.
  Month codes are root + month letter + last year digit (TMFK6 … TMFI7) = president_contracts.
- list_positions read right after a Filled order still returned []. Every send writes the
  lib/sinopac_vault marker first; this worker's own pre-send read and its snapshot re-read wait
  until ORDER_SETTLE_S after it, so an empty read inside that window is never taken as flat.
- login(subscribe_trade=True), passed explicitly at the SDK default (the exclusive-access error
  above is not caused by it). Orders are confirmed by update_status polling only (no order
  callback is registered), so the subscription is not needed for that; False is unmeasured.

Why one process holds the login: every Shioaji client of one national id
counts against the same 5-connection cap, and a 451 Too Many Connections can
lock out the person's other sessions. So this worker is the only login on the
machine — it reads margin + positions into state/sinopac_account.json
(lib/account_sinopac.py only reads that file) and places the futures orders
lib/order_sinopac.py hands it as request files in state/sinopac_orders/.

Account-query budget (永豐's 營業員, 12-19: more than 1,000 帳務 calls — margin, list_positions — in a
day closes the API; not in Shioaji's published limits). Every margin / list_positions call is counted
before it is made, per Taipei calendar day, in state/sinopac_query_count.json and on every snapshot
(`queries`). Reads are scheduled, not polled:
- logged in only inside a trading window (window()): PRE_LOGIN_LEAD_S before each pre-open to 13:50
  for the day session, to 05:00 for the night one, and a post-night read window 06:30–06:45 (past
  永豐's 05:00–06:00 maintenance). Outside them the worker is logged out, still beats, answers every
  request as refused (nothing read, nothing sent) and restamps the last good snapshot with
  `maintenance` = 'closed' (lib/president_worker's rule); none yet (a fresh bind): one login and read.
- in session (lib/tw_clock.in_session): positions every POS_HOLD_S while anything is held, parked or
  sent in the last RECENT_SEND_S, else POS_FLAT_S; margin MARGIN_HOLD_S / MARGIN_FLAT_S. The login's
  two confirm reads are the pre-open read; the day window's closing read runs past 13:45.
- a send is followed by one positions read ORDER_SETTLE_S after it (the reconciler waits for it); a
  refresh request (flatten, CTPro's wait) at most every REFRESH_MIN_GAP_S. A refused request reads
  nothing more, and the same refusal again is answered from the last snapshot (no pre-send read).
- the pre-send read is positions only. At QUERY_SOFT the cadence drops to POS_SOFT_S; at QUERY_HARD
  scheduled reads stop and entries are refused before any call (closes, their settle read and the
  login confirm still go); from QUERY_CEIL only a close's own reads (its pre-send read, the settle read
  after a send) are made, up to QUERY_STOP; from QUERY_STOP nothing is called at all (Wei 12-21). A failed read is
  tried again after POLL_S; past QUERY_SOFT only FAIL_SOON_READS times in a row, then every POS_SOFT_S.
- while CTPro sends for 永豐 (its own sign-in on the same account, its queries in the same 1,000): the first
  three lines come down by what CTPro is assumed to ask that day (limits), QUERY_STOP by what it has asked by now,
  and positions are read — held or flat, a lot closed or added by hand is not seen otherwise — every
  <session time left today> / <reads left under the first line>, POS_CTPRO_MIN_S to POS_SOFT_S. A login's confirm
  reads go on to QUERY_STOP then: no exit is written and no close confirmed before them. That last line is 1,000 less
  what CTPro is assumed to have asked so far (Tuesday to Friday 835 at noon, 620 at midnight): queries made while it
  was higher are not taken back, so a user closing again and again all day can take the two together past 1,000.
`read_at` is restamped every POLL_S whatever the cadence (lib/account_sinopac's liveness check);
`query_started_at` moves only with a positions read, and `poll_s` lets the account lib catch a
worker that stamps without reading.

The same login feeds the live tick on a live account (lib/sinopac_quote): a new QuoteFeed on every day /
night window login (none for the post-close read), one Tick subscription to the TXF series month and one
kbars call each, capped per day on disk; the loop steps it on every pass after the requests (_quote_call),
holds a window's logout until the session's closing bar is out (_quote_closing) and closes it first;
nothing it raises reaches the account reads or the orders.

A login that never reached an answer (timeout, connection, network down, 503 maintenance, 451 too
many connections) is tried again for good — spaced (LOGIN_RETRY_S, then LOGIN_RETRY_LONG_S),
persisted across restarts, 451 waits LOGIN_451_WAIT_S — with a `waiting` snapshot the reconciler
skips the round on, and exchange_unreachable as the streak's notice (Wei 11-17, as 群益). Every
login is recorded as failed BEFORE it is tried and the record stays until the session has held
LOGIN_STABLE_S: a process killed mid-login, or crashing soon after one, restarts on the same ladder
— never an immediate login (the national id's 1000 logins a day and its 451 lock are shared). Any
other failed login —
credentials, certificate, not signed, no futures account, the SDK version, anything unidentified —
stops the worker (exit LOGIN_STOPPED_EXIT, written to state/sinopac_login_stopped.json). Only `--once` (the user
confirming a login) clears it. The stop is the user's P1 venue_login_blocked, sent once; it stops
永豐 only — no HALT. A read that fails after a good login keeps the session and is retried on the
next tick, until the session reads as gone (session_lost / relogin_due): a 401 or AuthError at once
(29026 11-25: "TokenError: StatusCode: 401, Detail: Token is expired" 24 h after the login, after
永豐's nightly maintenance), the Solace session not established for READ_RELOGIN_NOT_READY_S, any other
failed read for READ_RELOGIN_S. Then the worker writes a `waiting` snapshot, logs out and exits
SESSION_LOST_EXIT; systemd, NSSM and the desktop supervisor all restart that code, and the new
process logs in on the ladder above — a session that died inside LOGIN_STABLE_S climbs it. Until
then a read that clears by itself (503 maintenance, the Solace session not established, a 500 inside
MAINTENANCE_TW) writes a
`waiting: session` snapshot — the reconciler skips the round, never halts on it — and this worker
sends that outage's exchange_unreachable (25, 30, then every 120 minutes), its clock carried over
re-logins until a read answers; any other failed read is a failed snapshot the reconciler counts.
After every login the snapshot stays `waiting: login` until two reads LOGIN_CONFIRM_S apart show the
same positions: one empty read right after a re-login never reaches the reconciler as a manual close.

Shioaji's native core prints the national id to fds 1/2 ("Session Property
modification ok … /PYAPI/<id>/", M0-a 2026-11-15): both fds go through
quiet_sdk for the worker's whole life. Importing shioaji opens shioaji.log in the
cwd (M0-b; reproduced on macOS: the import alone creates it), which is the
workspace, and may carry the same session line (unread). SJ_LOG_PATH is a file
path the core opens instead (macOS import: the null device leaves no file; an
unopenable path falls back to stdout, i.e. through quiet_sdk), so null_sdk_log()
forces it to the null device before every shioaji import.

M0-a on Windows (2026-11-15): the console is not UTF-8 (printing Chinese raised
UnicodeEncodeError), and a process that exits without api.logout() never exits
— Shioaji's session threads keep it alive. So stdout/stderr are UTF-8 with
errors replaced, SIGTERM / SIGBREAK become a normal exit through the finally
that logs out, and the entry point ends with os._exit.

The futures-enabled marker (ENABLED_PATH) is what makes flatten and the account reader treat 永豐
as bound: a worker that cannot write it does not log in (exit STATE_EXIT), or the reconciler would
trade a venue a close-all skips. The login record above fails the same way.

Credentials come from lib/sinopac_vault.resolve, never from .env values (it holds sentinels): a
machine not bound through the connect flow, or a desktop whose app has not handed them over, exits
NOT_BOUND_EXIT with no STOP and no notice. An unbind or rebind seen in .env logs out and exits the
same way — the cloud's unbind has no right to stop this service.

Desktop (runtime/sinopac_local.py): the credentials are the first line on stdin, then STOP_ON_EOF=1 in the environment makes the closing of stdin the
stop request — Windows has no signal that reaches the finally — taken between requests, never
mid-order.

Run: python lib/sinopac_worker.py          (daemon)
     python lib/sinopac_worker.py --once   (one login + read → state/sinopac_probe.json)
     python lib/sinopac_worker.py --sim-test   (the signing review's simulation order → state/sinopac_sim_test.json)
     python lib/sinopac_worker.py --install / --uninstall   (Windows cloud: NSSM blave-agent-sinopac)
"""
import os
import sys

# Before any other import, in the process itself (not when a test imports this file): the workspace folders come
# off sys.path and only lib/ is reachable from the workspace, through lib/secret_imports.py (audit 2026-11-19 M1).
# os is loaded at interpreter startup and runpy is imported only once the workspace is off sys.path.
# Same block in lib/president_worker.py, lib/capital_worker.py, lib/sinopac_worker.py, lib/touchance_quote.py,
# manager/reconciler.py, manager/flatten.py.
if __name__ == "__main__" and not __package__:
    _WS = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    _OWN = {os.path.normcase(os.path.realpath(d)) for d in (_WS, os.path.join(_WS, "lib"), os.path.join(_WS, "manager"))}
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.realpath(p or os.curdir)) not in _OWN]
    import runpy
    _imports = runpy.run_path(os.path.join(_WS, "lib", "secret_imports.py"))
    _imports["install"](_WS, _imports["SCRIPT_SIBLINGS"])

import contextlib
import errno
import hashlib
import json
import re
import signal
import socket
import ssl
import threading
import time
from datetime import datetime, timedelta

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if not any(type(f).__name__ == "WorkspaceLibFinder" for f in sys.meta_path) and WORKSPACE not in sys.path:  # imported by a test; a run has the finder
    sys.path.append(WORKSPACE)

from lib import events, guard, president_contracts as contracts, sinopac_vault, tw_clock, venue_traits  # noqa: E402
from lib.winreplace import atomic_replace, load_json, read_retry  # noqa: E402

STATE = os.path.join(WORKSPACE, "state")
OUT_PATH = os.path.join(STATE, "sinopac_account.json")
PROBE_PATH = os.path.join(STATE, "sinopac_probe.json")
STOP_PATH = sinopac_vault.LOGIN_STOPPED_PATH  # the reconciler skips 永豐 while it exists
TAGS_PATH = os.path.join(STATE, "sinopac_order_tags.json")
# the same derivations as lib/order_sinopac.py (producer side)
ORDERS_DIR = os.path.join(STATE, "sinopac_orders")
REFRESH_FLAG = os.path.join(STATE, "sinopac_refresh")
REFRESH_CLOSE = "close"  # = lib/ctpro_route.REFRESH_CLOSE, the flag's content: a close waits for this read
HEARTBEAT_PATH = os.path.join(STATE, "heartbeat", "sinopac_worker")
RETRY_PATH = os.path.join(STATE, "sinopac_login_retry.json")
# an announced outage that ended in a good read: the reconciler sends its exchange_recovered once its account
# guard passes (manager/reconciler._sinopac_recovered_adopt) — the worker cannot run that guard itself
RECOVERED_PATH = os.path.join(STATE, "sinopac_recovered.json")
# = lib/venue_traits sinopac bound_marker: this machine has had 永豐 futures. Written by every start
# past the gate, never removed (an unbind keeps it), so a lost snapshot reads as an error, not as
# a machine that never had futures (Wei 11-17)
ENABLED_PATH = os.path.join(STATE, "sinopac_futures_enabled.json")
# = runtime/sinopac_service.WANTED: written by the connect flow's last step, removed on rebind / unbind
WANTED_PATH = os.path.join(STATE, "sinopac_worker_wanted.json")

POLL_S = 60  # the snapshot's restamp, and the retry after a failed read
# the read schedule (module docstring › Account-query budget)
POS_HOLD_S = 300
POS_FLAT_S = 900
MARGIN_HOLD_S = 900
MARGIN_FLAT_S = 1800
RECENT_SEND_S = 600  # a send this recent counts as held: its fill or park is still being settled
REFRESH_MIN_GAP_S = 15
QUERY_SOFT = 700
QUERY_HARD = 900
QUERY_CEIL = 990  # from here only a close's reads
QUERY_STOP = 1000  # 永豐's daily limit: nothing at all
POS_SOFT_S = 900
MARGIN_SOFT_S = 1800
# what CTPro itself asks 永豐 per hour of an open market — an assumption until measured (limits)
CTPRO_QUERIES_PER_H = 20
CTPRO_SHARE_MAX = 600  # of the 1,000: whatever the rate, Blave keeps enough to trade
POS_CTPRO_MIN_S = 120
COUNT_PATH = os.path.join(STATE, "sinopac_query_count.json")
COUNT_KEEP_DAYS = 14
PENDING_PATH = os.path.join(STATE, "sinopac_pending_sent.json")  # = manager/reconciler.SINOPAC_PENDING_PATH
# trading windows, Taipei, on lib/tw_clock's corrected clock: logged in from PRE_LOGIN_LEAD_S before each
# pre-open (login + confirm done before tw_clock lets a pre-open close go), to DAY_LOGOUT / the night close
PRE_LOGIN_LEAD_S = 300
DAY_LOGOUT = (13, 50)
CLOSE_READ_AFTER_S = 60  # the day window's closing read: this long past 13:45
POST_READ = ((6, 30), (6, 45))  # after the night close, half an hour past MAINTENANCE_TW (measured, unpublished)
BOOTSTRAP_S = 900  # no snapshot to carry outside a window: one login + read, given up after this
CARRY_MAX_S = 4 * 86400  # a last good read older than this is not carried as the account
# waits after the 1st..5th unanswered login in a row, then LOGIN_RETRY_LONG_S for good (Wei 11-17:
# retry like 群益, never a STOP). Each failed login logs out, so no connection is held meanwhile.
# The streak's notice is exchange_unreachable UNREACHABLE_AFTER_S in (the 6th failure, 25 min, P2), again at
# UNREACHABLE_P1_AT_S (30 min, P1), then every UNREACHABLE_REPEAT_S; the reconciler skips those rounds (`waiting`
# snapshot), so it sends none.
LOGIN_RETRY_S = (60, 120, 240, 480, 600)
LOGIN_RETRY_LONG_S = 1800
UNREACHABLE_AFTER_S = 1500
UNREACHABLE_REPEAT_S = 7200
# = api agent_events.UNREACHABLE_P1_MIN: the platform raises the notice to P1 from here on, as for every venue
# (Wei 12-16; it was 150 minutes, Wei 11-17). The 25-minute one stays P2; the retry after it is moved onto
# the 30-minute mark, and the 2-hour repeats count from there (150, 270 …)
UNREACHABLE_P1_AT_S = 30 * 60
LOGIN_451_WAIT_S = 600  # resume plan §4: after a 451, wait 10 minutes
# a session that held this long was not a crash loop: its login record is dropped. A crash before
# it climbs the ladder — at most ~48 logins a day, under the national id's 1000
LOGIN_STABLE_S = 1800
REQUEST_CHECK_S = 0.5
CONFIRM_POLL_S = 1.0
CONTRACTS_WAIT_S = 60.0
CONTRACTS_POLL_S = 1.0
SEND_MARGIN_S = 5.0  # a request waits out the settle window only when this much is left to confirm
# One update_status call's cap. The SDK default is 30 s = lib/order_sinopac.WORKER_STALE_S, and _confirm
# beats only between calls: one call hanging that long reads as a dead worker to the next requester.
# 5 s keeps the heartbeat under ~6 s old and lets the confirm loop see its own deadline.
UPDATE_STATUS_TIMEOUT_S = 5.0
# after a good login, how long reads may fail in a row before the session counts as gone: the
# Solace session not established READ_RELOGIN_NOT_READY_S — room for the SDK's own reconnect (its
# docs: 50 automatic tries; how long they take is unmeasured), about three reads — anything else
# (永豐's 500s and 503s around its daily maintenance) READ_RELOGIN_S, so a persistent failure costs
# at most one login per half hour (= LOGIN_RETRY_LONG_S)
READ_RELOGIN_NOT_READY_S = 120
# after every login the account is published only once two reads this far apart show the
# same positions: a read the reconciler sees twice (5 s apart, lib.portfolio.note_account_short) as
# "the user closed it" must have been seen twice by the broker, not once right after a re-login
# 30 s: past M0-b's ~21 s fill lag, and a start's login + contract wait + this stays inside the
# desktop's 120 s 「連接中」 grace (shell trade.js TR_SP_BOOT_MS)
LOGIN_CONFIRM_S = 30
SESSION_LOST_ERR = "永豐連線中斷"  # the login record's error after a session-lost exit (_wait_retry's wording)
READ_RELOGIN_S = 1800
FAIL_SOON_READS = 3   # past QUERY_SOFT: failed reads in a row retried after POLL_S, the later ones after POS_SOFT_S
# 永豐's daily maintenance, Taipei time: a 500 from a read inside it is waited out like its 503s.
# MEASURED, not published (no daily window found in SinoPac's or Shioaji's docs, 11-26): 29026's
# 500s began 05:10 and the 503s ran from 05:35 (11-25). To be confirmed with SinoPac.
MAINTENANCE_TW = ((5, 0), (6, 0))  # [start, end) as (hour, minute)
LOGOUT_WAIT_S = 15.0  # the logout of a session already gone: the process ends past it anyway (os._exit)
LOGIN_STOPPED_EXIT = 3
UNVERIFIED_EXIT = 4
STATE_EXIT = 5  # the futures-enabled marker or the login record not written: no login, try again later
NOT_BOUND_EXIT = 6  # not bound through the connect flow, credentials not handed over, or unbound: no STOP
SESSION_LOST_EXIT = 7  # the session went after a good login: restarted by every supervisor, no STOP
STOP_ON_EOF = "BLAVE_SINOPAC_STOP_ON_EOF"
_STOP = threading.Event()  # set by _watch_stdin; read only between requests
VERIFIED = "futures" in venue_traits.verified_modes("sinopac")
SDK_VERSION = "1.7.11"  # the version M0 ran; any other is refused before a login
ROOTS = contracts.ROOTS
TERMINAL = {"Filled", "Cancelled", "Failed", "Inactive"}
FAILED = {"Failed", "Inactive"}

# 身分證 (A123456789), 居留證 old (AB12345678) and new (A812345678); any case — a hand-typed
# .env value can be lowercase and the SDK echoes it as given
_ID_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z][A-D1289]\d{8}(?![0-9])", re.IGNORECASE)
# A value printed under its field name: the SDK's account repr and order events carry the futures
# account (broker_id / account_id — the 11-23 live run's worker log had both in full), the owner's
# name, and the credentials by name. Python repr, dict and `name: value` forms alike.
_FIELD_RE = re.compile(
    r"""(['"]?\b(?:account_id|broker_id|person_id|username|api_key|secret_key|ca_passwd|ca_path)\b['"]?\s*[:=]\s*)"""
    r"""(['"]?)[^'",\s)}\]]+""", re.IGNORECASE)
# 1.7.11 echoes the API key on a bad signature: "Detail: key: <API Key> not match signature."
_KEY_RE = re.compile(r"(\bkey\s*:\s*)[^\s'\",]+", re.IGNORECASE)
# Anything shaped like a key or secret: 24+ characters of a token alphabet with a letter and a digit
_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9+=_-])(?=[A-Za-z0-9+_-]*\d)(?=[A-Za-z0-9+_-]*[A-Za-z])"
                       r"[A-Za-z0-9+_-]{24,}={0,2}(?![A-Za-z0-9+=_-])")
# This login's own values (remember_secrets), masked wherever they turn up whatever their shape
_SECRETS = set()
SECRET_MIN_LEN = 6


def remember_secrets(*values):
    for v in values:
        v = str(v or "").strip()
        if len(v) >= SECRET_MIN_LEN:
            _SECRETS.add(v)


def redact(text):
    """The national ID, the futures account and the credentials out of anything the worker writes."""
    text = _ID_RE.sub("<id>", str(text))
    for v in sorted(tuple(_SECRETS), key=len, reverse=True):
        text = text.replace(v, "<redacted>")
    text = _FIELD_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}<redacted>", text)
    text = _KEY_RE.sub(lambda m: f"{m.group(1)}<redacted>", text)
    return _TOKEN_RE.sub("<redacted>", text)


class quiet_sdk:
    """fds 1 and 2 through a pipe each, every line masked by redact() before it reaches the
    original fd. Catches what native code writes (Python-level redirection does not). A
    process without usable fds 1/2 (no console) is left as is: nothing can print there."""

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
        return self

    @staticmethod
    def _pump(r, out):
        # never stops reading before EOF: a pump that quits would block every later write once
        # the pipe fills, the order path included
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
        self._restore()
        return False


def _utf8_console():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def _exit_on_signals():
    """SIGTERM (systemd, kill) and SIGBREAK (Windows service stop) unwind like Ctrl-C, so the
    finally blocks log out instead of the process dying mid-session or hanging on its threads."""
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
    print(f"[sinopac_worker] {redact(msg)}", flush=True)  # never a key, id or account number


def _enum(v):
    """'Filled' from an SDK enum (1.7.x EnumMixin.value) or a plain string (1.5.x)."""
    return str(getattr(v, "value", v) or "")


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
    # a swallowed Windows replace-window PermissionError would read as "keys missing" and
    # write the STOP record, which only the user's confirmed login clears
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
    """This machine's 永豐 login, from the credential store (lib/sinopac_vault.resolve): .env holds
    sentinels under the locked lowercase names, never the values."""
    return sinopac_vault.resolve(_read_env(os.path.join(WORKSPACE, ".env")))


def _bound_key():
    """.env's sinopac_api_key sentinel now: changes on an unbind (gone) or a rebind (another key)."""
    try:
        return _read_env(os.path.join(WORKSPACE, ".env")).get("sinopac_api_key", "")
    except OSError:
        return None  # unreadable this time (Windows mid-replace): not taken as an unbind


class LoginError(RuntimeError):
    """`reason`: the venue_login_blocked class (api notify._LOGIN_BLOCK_REASON)."""

    def __init__(self, msg, reason="UNKNOWN"):
        super().__init__(msg)
        self.reason = reason


def _futures_account(sj, api, accounts):
    """The login's futures account, picked by its AccountType (1.7: Stock / Future / Intl)."""
    future = getattr(getattr(sj, "AccountType", None), "Future", None)
    for a in accounts or []:
        if future is not None and getattr(a, "account_type", None) == future:
            return a
    return api.futopt_account


def null_sdk_log():
    """Before any `import shioaji`: forced, so an SJ_LOG_PATH from the shell cannot point it back
    at the workspace. Has no effect once shioaji is imported in this process."""
    os.environ["SJ_LOG_PATH"] = os.devnull


def login(c, require_signed=True):
    """(api, futures account). Logs out on every failure path. require_signed=False: the signing
    review's simulation test only (run_sim_test), on an account that is not signed yet."""
    null_sdk_log()
    import shioaji as sj

    version = str(getattr(sj, "__version__", "") or "")
    if version != SDK_VERSION:
        raise LoginError(f"shioaji {version or '(unknown version)'} installed — the 永豐 futures "
                         f"worker runs on {SDK_VERSION} only; nothing logged in", "VERSION")
    remember_secrets(c["sinopac_api_key"], c["sinopac_secret_key"], c.get("sinopac_ca_passwd"),
                     c.get("sinopac_person_id"))
    api = sj.Shioaji(simulation=not c["live"])
    try:
        accounts = api.login(api_key=c["sinopac_api_key"], secret_key=c["sinopac_secret_key"],
                             subscribe_trade=True)
        for a in list(accounts or []) + [getattr(api, "futopt_account", None)]:
            remember_secrets(getattr(a, "account_id", None), getattr(a, "broker_id", None),
                             getattr(a, "username", None))
        if c["live"]:
            try:
                ok = api.activate_ca(ca_path=c["sinopac_ca_path"], ca_passwd=c["sinopac_ca_passwd"],
                                     person_id=c["sinopac_person_id"] or c["sinopac_ca_passwd"])
            except Exception as e:
                if retryable(e):
                    raise
                raise LoginError(f"activate_ca failed: {_sanitize(e)}", "CERT") from None
            if not ok:
                raise LoginError("activate_ca returned falsy — certificate not usable", "CERT")
        acct = _futures_account(sj, api, accounts)
        if acct is None:
            raise LoginError("login returned no futures account (期貨戶未開或 API 未勾期貨)", "NO_FUTURES")
        if require_signed and getattr(acct, "signed", True) is False:
            raise LoginError("futures account not signed (期貨 API 聲明書未簽或審核中)", "NOT_SIGNED")
        if not wait_contracts(api):
            # not a failed login (no STOP, no P1): every read fails until the list is there
            _log(f"contract list not loaded {CONTRACTS_WAIT_S:.0f}s after login — reads retry")
        return api, acct
    except Exception:
        try:
            api.logout()
        except Exception:
            pass
        raise


def _sanitize(e):
    # Shioaji error texts can carry the person id ("CA not activated for: A123456789")
    return redact(f"{type(e).__name__}: {e}")[:200]


def _sdk_classes(e):
    # shioaji is imported only inside login(): its classes are matched by name. The hierarchy is
    # 1.7.11's type stubs (_core.pyi, read 11-17); measured so far: a wrong secret (BadRequestError)
    return {k.__name__ for k in type(e).__mro__}


def too_many_connections(e):
    return bool(re.search(r"\b451\b", str(e))) or "too many connection" in str(e).lower()


# A machine whose network is not up yet (boot) or just dropped: these stay plain OSError — unlike
# ETIMEDOUT / ECONNREFUSED / ECONNRESET, Python maps them to no TimeoutError / ConnectionError
# subclass. By number only: FileNotFoundError / PermissionError on the certificate are OSErrors too
# and must stay a CERT stop. Windows sockets report the WSA numbers.
_NETWORK_ERRNOS = frozenset(v for v in (getattr(errno, n, None) for n in (
    "ENETUNREACH", "EHOSTUNREACH", "ENETDOWN", "EHOSTDOWN", "ENETRESET",
    "WSAENETUNREACH", "WSAEHOSTUNREACH", "WSAENETDOWN", "WSAEHOSTDOWN", "WSAENETRESET")) if v is not None)


_OS_STOPS = (FileNotFoundError, PermissionError, IsADirectoryError, NotADirectoryError,
             ssl.SSLCertVerificationError)


def retryable(e):
    """The login never got an answer: a timeout, a connection error (ShioajiTimeoutError /
    ShioajiConnectionError subclass the builtins), the network down or unreachable, DNS while the
    network comes up, 503 maintenance, 451 too many connections. Never one of this module's own
    LoginErrors."""
    if isinstance(e, LoginError):
        return False
    if isinstance(e, (TimeoutError, ConnectionError, socket.gaierror)):
        return True
    if isinstance(e, OSError) and (e.errno in _NETWORK_ERRNOS
                                   or getattr(e, "winerror", None) in _NETWORK_ERRNOS):
        return True
    # any other OSError is the connection too (EADDRNOTAVAIL at boot, a TLS handshake cut short) —
    # except a file the login could not read and a server certificate that did not verify
    if isinstance(e, OSError) and not isinstance(e, _OS_STOPS):
        return True
    return ("SystemMaintenance" in _sdk_classes(e) or too_many_connections(e)
            or maintenance_500(e, time.time()))


# login(receive_window=) at the SDK default, 30000 ms: a request stamped further off is refused
RECEIVE_WINDOW_S = 30


def _clock_off():
    """lib/tw_clock's measured skew past the receive window; False when not measured."""
    try:
        s = tw_clock.gross_skew()
    except Exception:
        return False
    return s is not None and abs(s) > RECEIVE_WINDOW_S


def _login_reason(e):
    """The venue_login_blocked class (api notify._LOGIN_BLOCK_REASON; the connect screen reads it
    from the probe and STOP files). TOO_MANY and TIMEOUT are retried, never a stop. KEY: a mistyped
    secret raised BadRequestError "StatusCode: 400, Detail: key: <API Key> not match signature."
    (11-23 live run, 1.7.11); the stubs' AuthError family (HTTP 401) is read as KEY too. CLOCK is
    unmeasured: a refusal while this machine's clock is measured off past RECEIVE_WINDOW_S (checked
    first: a skewed request may come back as the same bad signature)."""
    if isinstance(e, LoginError):
        return e.reason
    names = _sdk_classes(e)
    if "AccountNotSignError" in names:
        return "NOT_SIGNED"
    if "CaError" in names:
        return "CERT"
    if too_many_connections(e):
        return "TOO_MANY"
    if retryable(e):
        return "TIMEOUT"
    if isinstance(e, ImportError):
        return "VERSION"  # shioaji missing or broken: the connect step reinstalls it
    if "ShioajiError" in names and _clock_off():  # the broker refused, not one of our own checks
        return "CLOCK"
    if "AuthError" in names or ("BadRequestError" in names and "not match signature" in str(e).lower()):
        return "KEY"
    return "UNKNOWN"


# 29026 11-25: "ShioajiConnectionError: margin: Shioaji error Session error SolClient send request
# api/v1/portfolio/margin, code: NotReady … SubCode(SessionNotEstablished)", every minute for a day
_NOT_READY_RE = re.compile(r"SessionNotEstablished|\bNotReady\b")


def session_lost(e):
    """How a read after a good login says the session is gone: 'token' (the AuthError family —
    TokenError is HTTP 401 — or a 401 naming the token), 'not_ready' (the Solace session down), else
    None. 1.7.11 does not renew an expired token by itself (measured on 29026 11-25)."""
    text = str(e)
    if "AuthError" in _sdk_classes(e) or (re.search(r"\b401\b", text) and "token" in text.lower()):
        return "token"
    if _NOT_READY_RE.search(text):
        return "not_ready"
    return None


def in_maintenance(now):
    """`now` (epoch s) falls inside MAINTENANCE_TW in Taipei time, whatever this machine's zone."""
    t = time.gmtime(now + 8 * 3600)
    (h0, m0), (h1, m1) = MAINTENANCE_TW
    return h0 * 60 + m0 <= t.tm_hour * 60 + t.tm_min < h1 * 60 + m1


def maintenance_500(e, now):
    """A ServerError that is an HTTP 500 (its status_code, or 500 in its text), inside MAINTENANCE_TW:
    the login (retryable) and the reads (read_waits) wait it out. Any other ServerError is not."""
    if "ServerError" not in _sdk_classes(e) or not in_maintenance(now):
        return False
    return getattr(e, "status_code", None) == 500 or bool(re.search(r"\b500\b", str(e)))


def read_waits(e, kind, now):
    """A failed read that clears by itself: 503 maintenance, the Solace session not established, or a
    500 inside 永豐's maintenance window. Any other is a failed read the reconciler counts."""
    return kind == "not_ready" or "SystemMaintenance" in _sdk_classes(e) or maintenance_500(e, now)


def relogin_due(kind, fail_since, now):
    """The read failing since fail_since (this one of `kind`, session_lost's) ends the session now."""
    if kind == "token":
        return True
    wait = READ_RELOGIN_NOT_READY_S if kind == "not_ready" else READ_RELOGIN_S
    return now - fail_since >= wait


# ── reads ────────────────────────────────────────────────────────────────────

def futures_bases(api, root):
    """Contracts v2 bases of `root` (R1/R2 continuous aliases included — never ordered).
    Raises until the SDK's background contract load is done."""
    return list(api.contracts.futures(root))


def wait_contracts(api, wait_s=None):
    """True once every root's list answers; False past the wait (the exception type before the
    load is not recorded, so any exception counts as not loaded yet)."""
    deadline = time.time() + (CONTRACTS_WAIT_S if wait_s is None else wait_s)
    while True:
        try:
            for root in ROOTS:
                futures_bases(api, root)
            return True
        except Exception:
            if time.time() >= deadline or _STOP.is_set():
                return False
        _beat()
        time.sleep(CONTRACTS_POLL_S)


def _year_month(d):
    """(year, month) of a delivery date — a date, or text like 2026/11/18, 2026-11-18,
    20261118, 202611 (the base's type is not recorded) — else None."""
    if hasattr(d, "year") and hasattr(d, "month"):
        return int(d.year), int(d.month)
    parts = re.findall(r"\d+", str(d or ""))
    if len(parts) >= 2 and len(parts[0]) == 4:  # 2026/1/20, 2026-01-20: split on the separators
        y, m = int(parts[0]), int(parts[1])
    elif len(parts) == 1 and len(parts[0]) in (6, 8):  # 20260120, 202601: one unbroken run
        y, m = int(parts[0][:4]), int(parts[0][4:6])
    else:
        return None
    return (y, m) if 1 <= m <= 12 else None


def _delivery(api, base):
    """(year, month) the base delivers in: its delivery_date, else api.contracts.info(base)'s
    delivery_date / delivery_month. None when neither says."""
    ym = _year_month(getattr(base, "delivery_date", None))
    if ym:
        return ym
    info = api.contracts.info(base)
    return _year_month(getattr(info, "delivery_date", None)) or \
        _year_month(getattr(info, "delivery_month", None))


def listed_contracts(api):
    """{root: [month codes]} from the broker's contract list (R1/R2 aliases dropped). A month code
    whose delivery month disagrees with president_contracts' reading of it fails the read: the
    contract pick would be trading on a wrong calendar."""
    out = {}
    for root in ROOTS:
        codes = []
        for b in futures_bases(api, root):
            code = str(getattr(b, "code", "") or "").upper()
            if not contracts.PROD_RE.match(code):
                continue
            ym = _delivery(api, b)
            if ym and contracts.prod_id(root, *ym) != code:
                raise RuntimeError(f"contract list: {code} delivers {ym[0]}-{ym[1]:02d}, which is "
                                   f"{contracts.prod_id(root, *ym)} — month code reading is wrong")
            codes.append(code)
        out[root] = sorted(codes)
    return out


def contract_for(api, code):
    """The base to order `code` (a month code) on, from the broker's list."""
    if not contracts.PROD_RE.match(code):
        raise ValueError(f"{code!r} is not a month contract (R1/R2 cannot be ordered)")
    for b in futures_bases(api, code[:3]):
        if str(getattr(b, "code", "") or "").upper() == code:
            return b
    raise ValueError(f"contract {code} is not in the broker's list — not trading on a guess")


def position_row(api, p):
    """One FuturePosition → {'root','productid','net',...}, None for other products.
    Unverified: whether `code` is the month code (TXFK6; M0-b's reads after the fills were
    still empty) — falls back to the contract list's base for that code when it is not."""
    code = str(getattr(p, "code", "") or "").upper()
    if contracts.PROD_RE.match(code):
        pid = code
    else:
        b = api.contracts.get(code) if code else None
        info = api.contracts.info(b) if b is not None else None
        root = str(getattr(info, "root", "") or "").upper()
        if root not in ROOTS:
            if code[:3] in ROOTS:
                raise RuntimeError(f"list_positions: {code!r} looks like {code[:3]} but cannot be read")
            return None
        ym = _delivery(api, b)
        if not ym:
            raise RuntimeError(f"list_positions: {code!r} has no delivery month")
        pid = contracts.prod_id(root, *ym)
    qty = int(p.quantity)
    net = qty if _enum(p.direction) == "Buy" else -qty
    return {"root": pid[:3], "productid": pid, "net": net,
            "avg_cost": float(getattr(p, "price", 0) or 0),
            "floating_pnl": float(getattr(p, "pnl", 0) or 0)}


def _taipei_day(now):
    return time.strftime("%Y-%m-%d", time.gmtime(now + 8 * 3600))


_COUNT = {}  # {date: {kind: n}}: what this process counted, kept when the file cannot be read


_BOOK = {"mtime": None, "days": {}}  # the count file as last read, re-read only when its mtime moves


def _count_book():
    """{day: {kind: n}} from the count file; {} when there is none; None when it is there but unreadable
    (corrupt, locked) — today then counts as QUERY_HARD at least (_day_counts), never as 0."""
    try:
        mtime = os.stat(COUNT_PATH).st_mtime_ns
    except FileNotFoundError:
        return {}
    except OSError:
        return None
    if mtime == _BOOK["mtime"]:
        return dict(_BOOK["days"])
    try:
        book = load_json(COUNT_PATH, encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    days = book.get("days") if isinstance(book, dict) else None
    if not isinstance(days, dict):
        return None
    _BOOK.update(mtime=mtime, days=dict(days))
    return dict(days)


def _day_counts(days, day, hard):
    """{kind: n} for `day`: the file's and this process's, the larger of each (never undercounted). An
    unreadable file (days None) counts as `hard` (limits): no entry, no scheduled read — closes still go."""
    if days is None:
        mem = _COUNT.get(day, {})
        out = {k: int(mem.get(k) or 0) for k in ("margin", "positions")}
        out["positions"] = max(out["positions"], hard - out["margin"])
        return out
    got = days.get(day) if isinstance(days.get(day), dict) else {}
    mem = _COUNT.get(day, {})
    out = {}
    for k in ("margin", "positions"):
        try:
            out[k] = max(int(got.get(k) or 0), int(mem.get(k) or 0))
        except (TypeError, ValueError):
            out[k] = max(int(mem.get(k) or 0), hard if k == "positions" else 0)
    return out


def queries_today(now=None):
    """{date, margin, positions, total} — today's (Taipei) count of margin and list_positions calls."""
    now = time.time() if now is None else now
    day = _taipei_day(now)
    c = _day_counts(_count_book(), day, limits(now)[1])
    return dict(c, date=day, total=c["margin"] + c["positions"])


def _note_query(kind, now=None, close=False):
    """Count one call of `kind` before it is made. Raises QueryBudget (not counted) from QUERY_CEIL unless
    `close` (a close's pre-send or settle read), and from QUERY_STOP whatever it is for."""
    now = time.time() if now is None else now
    day = _taipei_day(now)
    days = _count_book()
    soft, hard, ceil, stop = limits(now)
    c = _day_counts(days, day, hard)
    total = c["margin"] + c["positions"]
    if total >= stop:
        raise QueryBudget("今天查永豐帳戶的次數已到永豐一天 1,000 次的上限，平倉也送不出去，明天才再查")
    if total >= ceil and not close:
        raise QueryBudget("今天查永豐帳戶的次數快到永豐一天 1,000 次的上限，新倉和一般讀帳先停到明天，平倉照常")
    c[kind] += 1
    _COUNT.clear()
    _COUNT[day] = dict(c)
    if days is None:
        # never overwritten with a guess: the file may hold a higher count; this process counts from `hard` on
        _log(f"query count file unreadable — counted in memory from {hard} (no entries, no scheduled reads)")
    else:
        days[day] = dict(c)
        for old in sorted(days)[:-COUNT_KEEP_DAYS]:
            days.pop(old, None)
        try:
            _atomic_write(COUNT_PATH, {"days": days})
        except OSError as e:
            _log(f"query count not written ({type(e).__name__}) — counted in memory")
    if total + 1 in (soft, hard):
        _log(f"永豐 account queries today: {total + 1} — "
             + ("reads slowed to every 15 minutes" if total + 1 == soft
                else "scheduled reads stopped, new entries refused until tomorrow"))


def _margin(api, acct, close=False):
    _note_query("margin", close=close)
    return api.margin(acct)


def _list_positions(api, acct, close=False):
    _note_query("positions", close=close)
    return api.list_positions(acct)


# the newest positions read (any path, the pre-send read included): the repeated-refusal check reads it, and the
# loop folds a pre-send read newer than the snapshot into it
_LAST_ROWS = {}


def read_margin(api, acct, close=False):
    m = _margin(api, acct, close)
    return {"equity": float(m.equity),                                    # 權益數 (unverified vs app)
            "available": float(getattr(m, "available_margin", 0) or 0),  # 可用保證金
            "initial_margin": float(getattr(m, "initial_margin", 0) or 0),
            "maintenance_margin": float(getattr(m, "maintenance_margin", 0) or 0),
            "day_flow": float(getattr(m, "deposit_withdrawal", 0) or 0),  # not a flow source
            "margin_read_at": time.time()}


def read_positions(api, acct, started=None, close=False):
    """The positions part of a snapshot. query_started_at: when the read began (`started`, else now) —
    a send is compared with it, so only a positions read ever sets it."""
    out = {"positions": [], "query_started_at": time.time() if started is None else started}
    for p in _list_positions(api, acct, close) or []:
        r = position_row(api, p)
        if r and r["net"]:
            out["positions"].append(r)
    out["listed"] = listed_contracts(api)
    out["account_fp"] = hashlib.sha256(
        f"sinopac-account-v1\0{getattr(acct, 'account_id', '')}".encode()).hexdigest()[:16]
    out["account_masked"] = mask_account(getattr(acct, "account_id", ""))
    _LAST_ROWS.clear()
    _LAST_ROWS.update(out)
    return out


def read_account(api, acct, close=False):
    """Margin + positions: the login's confirm reads, --once and a read due for both."""
    snap = {"ok": True, "error": None, "currency": "TWD"}
    started = time.time()
    snap.update(read_margin(api, acct, close))
    snap.update(read_positions(api, acct, started, close))
    return snap


def mask_account(account_id):
    """The done page's account line: the last 4 characters only (`****1234`); "" when none."""
    a = str(account_id or "").strip()
    return "****" + a[-4:] if len(a) > 4 else ("****" if a else "")


# .env's sinopac_api_key sentinel this process logged in with: every snapshot carries it, and
# lib/account_sinopac refuses one whose key is not the bound one (a rekey's old account)
_KEY_FP = None


def _write_snapshot(snap):
    snap["read_at"] = time.time()
    if _KEY_FP:
        snap["key_fp"] = _KEY_FP
    _atomic_write(OUT_PATH, snap)


def _drop_snapshot():
    """A rebind seen: the old account's snapshot goes with this login."""
    try:
        os.remove(OUT_PATH)
    except FileNotFoundError:
        pass
    except OSError as e:
        _log(f"old snapshot not removed ({type(e).__name__})")
    try:  # imported here: a half-updated workspace without lib/sinopac_quote.py still logs in and trades
        from lib import sinopac_quote
        sinopac_quote.drop()
    except Exception:  # noqa: BLE001
        pass


def _requests_pending():
    try:
        return any(n.endswith(".req.json") for n in os.listdir(ORDERS_DIR))
    except OSError:
        return False


def _quote_start(api, c):
    """lib/sinopac_quote on this login, live accounts only (a simulation login reads Blave as before). None
    when it cannot start: the account reads and orders go on, the tick reads Blave."""
    if not c.get("live"):
        return None
    try:
        from lib import sinopac_quote
    except Exception as e:  # noqa: BLE001 — a half-updated workspace: no feed, the worker as before
        _log(f"quote feed not started: {type(e).__name__}")
        return None
    try:
        import shioaji as sj
        return sinopac_quote.QuoteFeed(api, lambda code: contract_for(api, code), sj, log=_log,
                                       sanitize=_sanitize, beat=_beat, busy=_requests_pending)
    except Exception as e:  # noqa: BLE001
        _log(f"quote feed not started: {_sanitize(e)}")
        sinopac_quote.failed(f"QUOTE_START:{_sanitize(e)}")
        return None


def _quote_closing(feed):
    try:
        return bool(feed.closing())
    except Exception:  # noqa: BLE001 — a quote failure never holds the logout
        return False


def _quote_call(feed, name):
    """feed.step / session_down / session_up: a quote failure is the feed's snapshot, never the session's end."""
    if feed is None:
        return
    try:
        getattr(feed, name)()
    except Exception as e:  # noqa: BLE001
        _log(f"quote {name} failed: {_sanitize(e)}")


# ── orders ───────────────────────────────────────────────────────────────────

def _tags_today():
    today = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 8 * 3600))
    try:
        book = load_json(TAGS_PATH, encoding="utf-8")
    except (OSError, ValueError):
        book = {}
    return today, (book.get("tags", []) if book.get("date") == today else [])


class UserRefusal(ValueError):
    """A refusal worded for the user's order-failure card: answered without the exception name."""


class QueryBudget(UserRefusal):
    """Today's count reached QUERY_CEIL (QUERY_STOP for a close's reads): the call is not made (nothing failed)."""


def pick_contract(rows, root, intent, action, lots, listed, now=None, book_months=None):
    """(contract code, octype name) or raises ValueError — the check is on a
    position read taken right before the send, inside the one session.

    book_months: the 'YYYY-MM' months the caller's book holds for `root` (empty = none), or None
    (no book: the calendar decides, president_contracts.bot_rows). A month outside them is the
    user's own: never closed, never added to, never opened into, and it does not block the bot's."""
    book = None if book_months is None else {root: set(book_months)}
    keep, _residue, manual = contracts.bot_rows([r for r in rows if r["root"] == root],
                                                listed, now, book, broker="永豐")
    held = [r for r in keep if r["net"]]
    if len(held) > 1:
        raise ValueError(f"{root} is held in several months "
                         f"{sorted(r['productid'] for r in held)} — no order until one settles")
    if intent == "reduce":
        if not held:
            raise ValueError(f"no open {root} position of the bot's — nothing to close")
        net = held[0]["net"]
        if action != ("sell" if net > 0 else "buy"):
            raise ValueError(f"{held[0]['productid']} is {net:+d} — a {action} would add to it")
        if lots > abs(net):
            raise ValueError(f"closing {lots} of {held[0]['productid']} but only {abs(net)} held")
        return held[0]["productid"], "Cover"
    code = held[0]["productid"] if held else contracts.computed_near(root, now)
    if code in {r["productid"] for r in manual}:
        raise UserRefusal(f"你在永豐 app 自己持有 {code}，Blave 不會開進同一個月份。平掉那筆後，"
                          f"下一輪會照訊號開倉。")
    if code not in (listed or {}).get(root, []):
        raise ValueError(f"contract {code} is not in the broker's list — not trading on a guess")
    return code, "Auto"


def _fills(trade):
    deals = list(getattr(trade.status, "deals", None) or [])
    qty = sum(int(d.quantity) for d in deals)
    avg = sum(float(d.price) * int(d.quantity) for d in deals) / qty if qty else 0.0
    reported = int(getattr(trade.status, "deal_quantity", 0) or 0)
    return max(qty, reported), avg


def _refresh(api, trade, deadline=None):
    # 1.7.11 takes the account or one trade, never both ("Cannot specify both account and trade",
    # every fill of the 11-23 live run)
    left = UPDATE_STATUS_TIMEOUT_S if deadline is None else deadline - time.time()
    api.update_status(trade=trade, timeout=int(max(1.0, min(UPDATE_STATUS_TIMEOUT_S, left)) * 1000))
    oid = str(getattr(trade.order, "id", "") or "")
    for t in api.list_trades() or []:
        if oid and str(getattr(t.order, "id", "")) == oid:
            return t
    return trade


class _NotSettled(Exception):
    pass


def _wait_settled(req):
    """Hold the pre-send position read until it starts ORDER_SETTLE_S after this machine's last
    send (M0-b: a read right after a fill still showed none — a close would read "nothing held",
    a second close the old position). Waits when that leaves SEND_MARGIN_S before the request
    expires, else _NotSettled: nothing sent, the caller's next round asks again."""
    try:
        ready = sinopac_vault.settled_at()
    except sinopac_vault.MarkerUnreadable as e:
        raise _NotSettled(str(e)) from None
    if ready <= time.time():
        return
    if ready > float(req["expires_at"]) - SEND_MARGIN_S:
        raise _NotSettled(f"the last 永豐 send was under {sinopac_vault.ORDER_SETTLE_S}s ago — its "
                          f"position read is not settled yet; nothing sent")
    while True:
        left = ready - time.time()
        if left <= 0:
            return
        _beat()
        time.sleep(min(REQUEST_CHECK_S, left))


def _check_request(fields):
    """Before any gate reads the request (audit M5): guard.check_restart_stop and the HALT freeze
    let a 'cancel' or a missing intent through, and pick_contract reads anything but 'reduce' as
    an entry — so only the exact values lib/order_sinopac writes pass."""
    if fields["intent"] not in ("entry", "reduce"):
        raise ValueError(f"intent {fields['intent']!r} is not entry or reduce — not sent")
    if fields["action"] not in ("buy", "sell"):
        raise ValueError(f"action {fields['action']!r} is not buy or sell — not sent")
    if fields["symbol"] not in ROOTS:
        raise ValueError(f"symbol {fields['symbol']!r} is not one of {'/'.join(ROOTS)} — not sent")
    qty = fields["qty"]
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
        raise ValueError(f"qty {qty!r} is not a whole number of lots >= 1 — not sent")


# = lib/ctpro_route.ROUTE_PATH. Read here instead of importing lib/ctpro_route: its lazy imports reach most of
# lib/, and every one of them would have to restart this worker on update (manager/update_workspace
# SINOPAC_WORKER_FILES). tests/check_ctpro_route.py pins this twin to ctpro_route.routed.
CTPRO_ROUTE_PATH = os.path.join(os.path.dirname(WORKSPACE), "credentials", "ctpro_route.json")


def _ctpro_routed():
    """ctpro_route.routed(SINOPAC): a route file that cannot be read counts as routed (fail closed)."""
    try:
        route = load_json(CTPRO_ROUTE_PATH, encoding="utf-8")
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    if not isinstance(route, dict):
        return True
    return route.get("on") is True and route.get("venue") == venue_traits.SINOPAC


_CTPRO = {"mtime": None, "on": False, "off_at": None}


def _ctpro_route():
    """(CTPro sends for 永豐 now, when the user last switched it back or None), re-read only when the file moves. For
    the query budget, not a gate (_ctpro_routed): no file is off, one that cannot be read keeps the last answer — a
    machine that never used CTPro is never read faster on a guess."""
    try:
        mtime = os.stat(CTPRO_ROUTE_PATH).st_mtime_ns
    except FileNotFoundError:
        _CTPRO.update(mtime=None, on=False, off_at=None)
        return False, None
    except OSError:
        return _CTPRO["on"], _CTPRO["off_at"]
    if mtime != _CTPRO["mtime"]:
        try:
            route = load_json(CTPRO_ROUTE_PATH, encoding="utf-8")
            off = route.get("off_at") if isinstance(route.get("off_at"), dict) else {}
            at = off.get(venue_traits.SINOPAC)
            _CTPRO.update(mtime=mtime, on=route.get("on") is True and route.get("venue") == venue_traits.SINOPAC,
                          off_at=float(at) if isinstance(at, (int, float)) else None)
        except (OSError, ValueError, AttributeError):
            pass
    return _CTPRO["on"], _CTPRO["off_at"]


def _session_left(now):
    """Seconds of TAIFEX session (from `now` to the end of its Taipei day, in the whole day); holidays not known."""
    real = _corrected(now)
    d = datetime.fromtimestamp(real, contracts.TAIPEI).date()
    wd, spans = d.weekday(), []
    if 1 <= wd <= 5:
        spans.append((_at(d, (0, 0)), _at(d, tw_clock.NIGHT[1])))
    if wd <= 4:
        spans += [(_at(d, tw_clock.DAY[0]), _at(d, tw_clock.DAY[1])),
                  (_at(d, tw_clock.NIGHT[0]), _at(d + timedelta(days=1), (0, 0)))]
    return sum(max(0.0, b - max(a, real)) for a, b in spans), sum(b - a for a, b in spans)


def _ctpro_today(now):
    """CTPro sends for 永豐, or did until the user switched it back today: its queries are in today's 1,000."""
    on, off_at = _ctpro_route()
    return on or bool(off_at and _taipei_day(off_at) == _taipei_day(now))


def limits(now=None):
    """(soft, hard, ceil, stop) of today's count: QUERY_SOFT / HARD / CEIL / STOP on a machine CTPro does not send for.
    On one it does — or did until today — the first three less CTPro's queries of the whole Taipei day, `stop` (a close's
    last read) less only what CTPro has asked by now. Its queries are CTPRO_QUERIES_PER_H per session hour, from
    midnight whenever the route went on (CTPro was open before it)."""
    now = time.time() if now is None else now
    if not _ctpro_today(now):
        return QUERY_SOFT, QUERY_HARD, QUERY_CEIL, QUERY_STOP
    left, whole = _session_left(now)
    share = min(CTPRO_SHARE_MAX, round(CTPRO_QUERIES_PER_H * whole / 3600))
    used = round(share * (whole - left) / whole) if whole else 0
    return QUERY_SOFT - share, QUERY_HARD - share, QUERY_CEIL - share, QUERY_STOP - used


def _back_owed(pos_q, now):
    """The user switched back from CTPro and no positions read began ORDER_SETTLE_S after it: no direct close goes on an
    older one (lib/ctpro_route.settled_since_back), so it is read now and counts as a close's."""
    off_at = _ctpro_route()[1]
    return off_at is not None and pos_q < off_at + sinopac_vault.ORDER_SETTLE_S <= now


def execute(api, acct, req, simulation, timeout=None):
    """One request → response dict. A refusal is 'rejected'; a request that came inside the
    settle window of the previous send is 'deferred' (nothing sent either way)."""
    import shioaji as sj

    fields = {k: req.get(k) for k in ("venue", "market", "symbol", "action", "qty", "unit", "intent")}
    try:
        _check_request(fields)
        if _ctpro_routed():
            raise UserRefusal("永豐期貨在這台電腦交給 CTPro 送單，這筆沒有從 Blave 送出")
        if time.time() > float(req.get("expires_at") or 0):
            raise ValueError("request expired before the worker took it")
        _wait_settled(req)
        # the requester (flatten / close_symbol) holds the user's pass in its own process; the
        # request carries it for this one reduce, and only around the gate check
        with contextlib.ExitStack() as passes:
            if fields["intent"] == "reduce" and req.get("halt_close_pass") is True:
                passes.enter_context(guard.halt_close_pass(fields["symbol"], "sinopac_worker"))
            if fields["intent"] == "reduce" and req.get("close_all_pass") is True:
                passes.enter_context(guard.close_all_relay(fields["symbol"], "sinopac_worker"))
            guard.check_restart_stop(fields["intent"], fields)
            # this worker runs for no account: the 永豐 account's own HALT and hold (⑱), inside the user's passes
            guard.check_hand_wired_account(venue_traits.SINOPAC, fields["intent"], fields)
        if fields["intent"] == "entry":
            _check_entry_hold(fields)
        tag = req.get("client_tag")
        today, tags = _tags_today()
        if tag and tag in tags:
            raise ValueError(f"client_tag {tag!r} was already sent today")
        months = req.get("book_months")
        if months is not None and not (isinstance(months, list) and all(isinstance(m, str) for m in months)):
            raise ValueError("the request's book_months is not a list of months")
        leg = (fields["symbol"], fields["intent"], fields["action"], fields["qty"],
               None if months is None else tuple(months))
        if fields["intent"] == "entry":
            _refused_again(leg, months)  # a close is always read live
        if fields["intent"] == "entry" and queries_today()["total"] >= limits()[1]:
            raise UserRefusal("今天查永豐帳戶的次數快到永豐一天 1,000 次的上限，新倉先暫停到明天，平倉照常")
        snap = read_positions(api, acct, close=fields["intent"] == "reduce")
        try:
            code, octype = pick_contract(snap["positions"], fields["symbol"], fields["intent"],
                                         fields["action"], int(fields["qty"]), snap["listed"],
                                         book_months=months)
        except ValueError as e:
            if fields["intent"] == "entry":
                _REFUSED[leg] = str(e)
            raise
        _REFUSED.pop(leg, None)
        contract = contract_for(api, code)

        def order_of(price_type):
            # sj.FuturesOrder, not the deprecated sj.Order (1.7.11)
            return sj.FuturesOrder(
                action=sj.Action.Buy if fields["action"] == "buy" else sj.Action.Sell,
                price=0, quantity=int(fields["qty"]),
                price_type=getattr(sj.FuturesPriceType, price_type), time_in_force=sj.TimeInForce.IOC,
                octype=getattr(sj.FuturesOCType, octype), custom_field=tag, account=acct)
    except _NotSettled as e:
        err = _sanitize(e)
        guard.audit("order_deferred", error=err, **fields)
        return {"status": "deferred", "error": err, "symbol": fields["symbol"]}
    except Exception as e:
        err = redact(e)[:200] if isinstance(e, UserRefusal) else _sanitize(e)
        guard.audit("order_error", error=err, **fields)
        return {"status": "rejected", "error": err, "symbol": fields["symbol"]}

    deadline = time.time() + (timeout or max(5.0, float(req["expires_at"]) - time.time()))
    # M0-b: TMF MKT + IOC filled, buy and close. A Failed MKT with no fill sent nothing, so it is
    # sent once more as MKP (range market) + IOC (that path is unmeasured). Never after Cancelled
    # (an IOC the market did not take) or an unknown outcome — either may already be a position.
    for price_type in ("MKT", "MKP"):
        try:
            sinopac_vault.mark_order_sent()
        except OSError as e:
            err = f"last-order marker not written ({type(e).__name__}) — not sent"
            guard.audit("order_error", error=err, contract=code, price_type=price_type, **fields)
            return {"status": "rejected", "error": err, "symbol": code, "price_type": price_type}
        # the marker's own value, so the settle read never starts before the reconciler's "marker + settle"
        _SENT.update(at=sinopac_vault._last_order_mem or time.time(), reduce=fields["intent"] == "reduce")
        guard.audit("order_sent", contract=code, price_type=price_type, **fields)
        try:
            trade = api.place_order(contract, order_of(price_type))
        except Exception as e:
            # a timeout here may still have reached the exchange: never report it as refused
            err = _sanitize(e)
            guard.audit("order_unknown_status", error=err, contract=code, price_type=price_type, **fields)
            return {"status": "unknown", "error": err, "symbol": code, "price_type": price_type}
        if tag and price_type == "MKT":
            try:
                _atomic_write(TAGS_PATH, {"date": today, "tags": tags + [tag]})
            except OSError as e:
                _log(f"client_tag book not written: {type(e).__name__}")
        status, trade = _confirm(api, acct, trade, deadline)
        qty, avg = _fills(trade)
        if not (status == "Failed" and not qty and price_type == "MKT"):
            break
        guard.audit("order_error", error=_sanitize(getattr(trade.status, "msg", "") or status),
                    contract=code, price_type=price_type, retry="MKP", **fields)
    base = {"symbol": code, "seqno": str(getattr(trade.order, "seqno", "") or ""),
            "ordno": str(getattr(trade.order, "ordno", "") or ""), "broker_status": status,
            "price_type": price_type, "simulation": simulation}
    if status in FAILED and not qty:
        err = _sanitize(getattr(trade.status, "msg", "") or status)
        guard.audit("order_error", error=err, contract=code, price_type=price_type, **fields)
        # from_broker: 永豐 itself refused it (every earlier 'rejected' is this worker's own check);
        # only this one can be the market being shut (lib/order_sinopac._submit_futures)
        return dict(base, status="rejected", error=err, from_broker=True)
    if qty:
        guard.audit("order_filled", contract=code, fill_qty=qty, avg_fill_price=avg,
                    price_type=price_type, **fields)
    return dict(base, status="filled" if qty else "sent", fill_qty=float(qty), avg_fill_price=avg)


# this process's last send (before its marker was written): its settle read and whether it was a close — kept
# here, not re-read from the marker file, so a marker that cannot be read never turns into a read every 20 s
_SENT = {"at": 0.0, "reduce": False}
_REFUSED = {}  # {entry leg: pick_contract's refusal on a live read}: cleared at every login


def _refused_again(leg, months):
    """The same entry refused before on a live read, and the newest positions read still refuses it the
    same way: the refusal again, with no pre-send read (the reconciler resends a refused leg every
    heartbeat). Anything that might now pass is read live; a close is never answered from here."""
    was = _REFUSED.get(leg)
    if was is None or not _LAST_ROWS:
        return
    try:
        pick_contract(_LAST_ROWS["positions"], leg[0], leg[1], leg[2], int(leg[3]), _LAST_ROWS["listed"],
                      book_months=months)
    except ValueError as e:
        if str(e) == was:
            raise type(e)(was) from None
    _REFUSED.pop(leg, None)


def _confirm(api, acct, trade, deadline):
    """Poll to a terminal status or the deadline: (status text, latest trade)."""
    while True:
        _beat()  # a confirm can outlast WORKER_STALE_S: the next caller must not read the worker as down
        try:
            trade = _refresh(api, trade, deadline)
        except Exception as e:
            _log(f"update_status failed: {_sanitize(e)}")
        status = _enum(trade.status.status)
        if status in TERMINAL or time.time() >= deadline:
            return status, trade
        time.sleep(CONFIRM_POLL_S)


def _check_entry_hold(fields):
    """lib/tw_clock's entry gate, at send time: an entry outside the regular session is queued to
    the open and read as unfilled, and a clock past SKEW_BLOCK_S off sends on a wrong session.
    The reconciler holds these first and tells the user; this is the order path's own backstop."""
    hold = tw_clock.entry_hold()
    if hold is None:
        return
    guard.audit("order_denied_session", why=hold["why"], **fields)
    if hold["why"] == "clock":
        raise ValueError(f"entry held: this machine's clock is {hold['skew']:+.0f} s off the api's")
    raise ValueError("entry held: outside the TAIFEX regular session (it would queue to the open)")


def serve_requests(api, acct, simulation):
    """Take every pending request (oldest first). Returns how many were served."""
    try:
        names = sorted(n for n in os.listdir(ORDERS_DIR) if n.endswith(".req.json"))
    except OSError:
        return 0
    served = 0
    for n in names:
        rid = n[:-len(".req.json")]
        base = os.path.join(ORDERS_DIR, rid)
        try:
            os.rename(base + ".req.json", base + ".taken")  # the requester can no longer cancel it
        except OSError:
            continue
        try:
            req = load_json(base + ".taken", encoding="utf-8")
            resp = execute(api, acct, req, simulation)
        except Exception as e:
            resp = {"status": "rejected", "error": _sanitize(e)}
        try:
            _atomic_write(base + ".resp.json", resp)
        except OSError as e:
            # the order may be out: the requester's OrderNotConfirmed parks it, the worker stays up
            _log(f"answer to {rid} not written ({type(e).__name__}) — the requester reads it as unconfirmed")
        served += 1
    return served


# ── loop ─────────────────────────────────────────────────────────────────────

ORDER_FILES_MAX_AGE_S = 86400


def _sweep_orders():
    """What a requester that died before reading its answer left in ORDERS_DIR (answers, taken and
    cancelled requests, temp files): gone after a day. A live requester removes its own."""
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
    # a full disk must not take the worker (and its session) down: a missed beat only reads as stale
    try:
        os.makedirs(os.path.dirname(HEARTBEAT_PATH), exist_ok=True)
        with open(HEARTBEAT_PATH, "w"):
            pass
    except OSError:
        pass


def _held_rows():
    """The last snapshot's rows as 'TXFK6 +2', or None — read before the stop replaces it."""
    try:
        rows = load_json(OUT_PATH, encoding="utf-8").get("positions")
        out = [f"{str(r['productid'])[:12]} {int(r['net']):+d}" for r in rows if int(r.get("net") or 0)]
        return out[:10] or None
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None


def _login_stopped(err, reason="UNKNOWN"):
    """The daemon's failed login: STOP record, then the user's P1 — once, since a daemon start with
    the record present exits before this. Only 永豐 stops: no HALT is tripped."""
    held = _held_rows()
    _atomic_write(STOP_PATH, {"at": time.time(), "error": err, "reason": reason})
    _clear_retry()
    # the P1 before the snapshot: with STOP written, a later start exits before this — a failed
    # snapshot write must not cost the user's only notice (audit N-C)
    events.emit("venue_login_blocked", venue="sinopac", reason=reason, positions=held)
    try:
        _write_snapshot({"ok": False, "error": err, "login_stopped": True})
    except OSError as e:
        _log(f"stopped snapshot not written ({type(e).__name__})")
    _log(f"login failed — stopped until the user confirms a login (--once): {err}")
    sys.exit(LOGIN_STOPPED_EXIT)


def _retry_state():
    """{failures, retry_at, error, since, announced_at, reads} of the running streak of unanswered logins
    (since: its first failure; announced_at: its last exchange_unreachable; reads: the failed reads before it)."""
    none = {"failures": 0, "retry_at": 0.0, "error": None, "since": None, "announced_at": None, "reads": 0}
    try:
        s = load_json(RETRY_PATH, encoding="utf-8")
        st = {"failures": int(s.get("failures") or 0), "retry_at": float(s.get("retry_at") or 0),
              "error": s.get("error"), "since": float(s["since"]) if s.get("since") else None,
              "announced_at": float(s["announced_at"]) if s.get("announced_at") else None,
              "reads": int(s.get("reads") or 0)}
    except FileNotFoundError:
        return none
    except (OSError, ValueError, AttributeError, TypeError):
        # unreadable: spaced as the longest wait, never an immediate login (451)
        return dict(none, failures=1, retry_at=time.time() + LOGIN_RETRY_LONG_S, since=time.time())
    if st["retry_at"] < time.time() - 2 * LOGIN_RETRY_LONG_S:
        return none  # left by a worker stopped mid-wait long ago: a new streak
    return st


def _clear_retry():
    try:
        os.remove(RETRY_PATH)
    except OSError:
        pass


def _last_positions():
    try:
        rows = load_json(OUT_PATH, encoding="utf-8").get("positions")
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError, AttributeError):
        return []


def _wait_retry(retry_at, failures, err, positions, st=None, until=None):
    """Logged out until retry_at, the snapshot restamped every POLL_S (lib/account_sinopac
    reads it as `waiting`: the reconciler skips the round instead of counting a failed read). It
    carries the last read's rows, never read as positions (ok false), for a later stop's P1. No
    heartbeat meanwhile: lib/order_sinopac refuses an order before writing its request.
    `st` = the streak: a notice that falls due inside the wait goes out then, not at the next
    login — a 451's 10-minute spacing would otherwise push the 25-minute one to 30."""
    end = retry_at if until is None else min(retry_at, until)
    while time.time() < end and not _STOP.is_set():
        if st is not None:
            _announce_if_due(st, time.time())
        at = time.strftime("%H:%M", time.gmtime(retry_at + 8 * 3600))
        text = (f"永豐連線中斷，{at} 重新登入" if err == SESSION_LOST_ERR
                else f"永豐登入失敗 {failures} 次（{err}），{at} 再試" if err
                else f"永豐上一次登入沒有結果（程序中斷），{at} 再試")
        try:
            _write_snapshot({"ok": False, "waiting": "login_retry", "retry_at": retry_at,
                             "positions": positions, "error": text})
        except OSError as e:
            _log(f"waiting snapshot not written ({type(e).__name__})")
        wake = end
        if st is not None:
            due = next_announce_at(st["since"], st["announced_at"])
            if due is not None and due > time.time():
                wake = min(wake, due)
        _STOP.wait(max(0.0, min(POLL_S, wake - time.time())))


def next_announce_at(since, announced_at):
    """When announce_due next turns true for this streak (None: no streak)."""
    if since is None:
        return None
    if announced_at is None:
        return since + UNREACHABLE_AFTER_S
    if _p1_pending(since, announced_at):
        return since + UNREACHABLE_P1_AT_S
    return announced_at + UNREACHABLE_REPEAT_S


def _halted():
    """HALT for this machine's 永豐 account: state/HALT, or its own (the worker runs for no account)."""
    return guard.hand_wired_halted(venue_traits.SINOPAC)


def _announce_if_due(st, now):
    """exchange_unreachable for this streak when due (never while HALT is set); the time it went
    out is kept in st and on disk, so a restart does not send it twice."""
    if not announce_due(st["since"], st["announced_at"], now) or _halted():
        return
    # kind: the worker retries only what it can wait out (timeouts, 451, a dropped link): transient, as the reconciler's
    events.emit("exchange_unreachable", venue="sinopac", minutes=int((now - st["since"]) // 60), code="login",
                kind="transient")
    st["announced_at"] = now
    try:
        _atomic_write(RETRY_PATH, st)
    except OSError as e:
        _log(f"login retry state not written ({type(e).__name__})")


def retry_wait_s(failures, e=None):
    """The wait after the `failures`-th unanswered login in a row: LOGIN_RETRY_S, then
    LOGIN_RETRY_LONG_S for good; at least LOGIN_451_WAIT_S after a 451."""
    wait = LOGIN_RETRY_S[failures - 1] if failures <= len(LOGIN_RETRY_S) else LOGIN_RETRY_LONG_S
    return max(wait, LOGIN_451_WAIT_S) if e is not None and too_many_connections(e) else wait


def _p1_pending(since, announced_at):
    """No notice sent yet at or past the P1 mark of this streak."""
    return announced_at is None or announced_at - since < UNREACHABLE_P1_AT_S


def announce_due(since, announced_at, now):
    """exchange_unreachable is due: the streak is UNREACHABLE_AFTER_S old and none was sent, it
    reached UNREACHABLE_P1_AT_S with none sent there yet, or the last one is UNREACHABLE_REPEAT_S
    old — 25, 30, 150, 270 … minutes (群益: 30, 150, 270)."""
    if since is None or now - since < UNREACHABLE_AFTER_S:
        return False
    if announced_at is None:
        return True
    if now - since < UNREACHABLE_P1_AT_S:
        return False  # the second one waits for the 30-minute P1 mark: not a second one between 25 and 30 min
    if _p1_pending(since, announced_at):
        return True
    return now - announced_at >= UNREACHABLE_REPEAT_S


def p1_aligned_wait(wait, since, announced_at, now, floor=0.0):
    """`wait`, cut so the next login lands on the streak's P1 mark when it would otherwise step
    over it with no notice there yet (never below `floor`: a 451's wait stays)."""
    mark = since + UNREACHABLE_P1_AT_S
    if since is not None and now < mark < now + wait and _p1_pending(since, announced_at):
        return max(mark - now, floor)
    return wait


def _note_attempt(st):
    """The login about to run, written down as already failed (failures + 1, the wait that follows
    it, a 451 wait kept): a process that dies inside it — killed mid-login, the native layer
    hanging — or crashes soon after it restarts on the ladder. Raises OSError when it cannot be
    written: the caller does not log in."""
    now = time.time()
    failures = st["failures"] + 1
    wait = retry_wait_s(failures)
    if st["error"] and too_many_connections(st["error"]):
        wait = max(wait, LOGIN_451_WAIT_S)
    st = dict(st, failures=failures, since=st["since"] or now, retry_at=now + wait)
    _atomic_write(RETRY_PATH, st)
    return st


def _note_logout():
    """A session that ended on request (signal, the desktop's stop): the next start is not a crash
    — no climb — but still waits the first spacing."""
    try:
        _atomic_write(RETRY_PATH, {"failures": 0, "retry_at": time.time() + LOGIN_RETRY_S[0],
                                   "error": None, "since": None, "announced_at": None})
    except OSError as e:
        _log(f"logout record not written ({type(e).__name__})")


def _login_with_retry(c, bound_key=None, streak=None, until=None):
    """login(c). An unanswered login (retryable) is tried again for good, spaced by retry_wait_s;
    the streak survives a restart (RETRY_PATH). Its notice is exchange_unreachable (announce_due:
    25, 30, then every 2 h; one retry is moved onto the 30-min P1 mark), never while HALT is set (as the
    reconciler's: that event says trading resumes by itself). Any other failure stops
    (_login_stopped). The record of the good login stays: _serve drops it after LOGIN_STABLE_S.
    `streak` (a dict) gets the ended streak's since / announced_at / reads: _serve runs that outage on
    while its reads stay unanswered. `until`: the trading window's end — None once it passes with no
    login (the window is given up, never retried all weekend)."""
    st = _retry_state()
    positions = _last_positions()
    # the reconciler reads a missing or stale snapshot as a failed read (no HALT, the outage clock runs): a
    # start — a reboot, the network not up yet — says it is logging in before the first try
    try:
        _write_snapshot({"ok": False, "waiting": "login", "positions": positions, "error": "永豐登入中"})
    except OSError as e:
        _log(f"logging-in snapshot not written ({type(e).__name__})")
    while True:
        _wait_retry(st["retry_at"], st["failures"], st["error"], positions, st, until)
        if _STOP.is_set():
            sys.exit(0)  # nothing held: no session yet
        if until is not None and time.time() >= until:
            _log("trading window over before a login got in — logged out until the next one")
            # the next window's streak starts afresh: its notice never counts the hours logged out (the ladder stays)
            try:
                _atomic_write(RETRY_PATH, dict(st, since=None, announced_at=None))
            except OSError as e:
                _log(f"login retry state not reset ({type(e).__name__})")
            return None
        if bound_key is not None and _bound_key() not in (None, bound_key):
            _log("永豐 unbound or rebound while waiting to log in — not logging in")
            _drop_snapshot()
            sys.exit(NOT_BOUND_EXIT)
        try:
            st = _note_attempt(st)
        except OSError as e:
            _log(f"login record not written ({type(e).__name__}) — not logging in")
            sys.exit(STATE_EXIT)
        try:
            out = login(c)
        except Exception as e:
            err = _sanitize(e)
            if not retryable(e):
                _login_stopped(err, _login_reason(e))
            now = time.time()
            if announce_due(st["since"], st["announced_at"], now) and not _halted():
                events.emit("exchange_unreachable", venue="sinopac", minutes=int((now - st["since"]) // 60),
                            code="login", kind="transient")
                st["announced_at"] = now
            wait = p1_aligned_wait(retry_wait_s(st["failures"], e), st["since"], st["announced_at"], now,
                                   LOGIN_451_WAIT_S if too_many_connections(e) else 0.0)
            st.update(retry_at=now + wait, error=err)
            try:
                _atomic_write(RETRY_PATH, st)
            except OSError as e2:
                _log(f"login retry state not written ({type(e2).__name__}) — the attempt's own record stands")
            _log(f"login failed ({err}) — try {st['failures'] + 1} in {wait:.0f}s")
            continue
        # the streak is over: a crash later in this session restarts on the ladder (failures,
        # retry_at kept) but must not date an unreachable notice from this streak's start
        try:
            _atomic_write(RETRY_PATH, dict(st, error=None, since=None, announced_at=None, reads=0))
        except OSError as e:
            _log(f"login retry state not reset ({type(e).__name__})")
        if streak is not None:
            streak.update(since=st["since"], announced_at=st["announced_at"], reads=st["reads"])
        return out


def _mark_enabled():
    """True once the marker is on disk. False = it could not be written: no login (audit F4)."""
    if os.path.exists(ENABLED_PATH):
        return True
    try:
        _atomic_write(ENABLED_PATH, {"at": time.time()})
        return True
    except OSError as e:
        _log(f"futures-enabled marker not written ({type(e).__name__}) — not logging in")
        return False


def run_once():
    """The user's confirmed login: one login + read → probe file; clears STOP on success."""
    if not VERIFIED:
        _atomic_write(PROBE_PATH, {"ok": False, "error": "unverified", "read_at": time.time()})
        _log("永豐 futures is not live-verified yet — no login")
        return UNVERIFIED_EXIT
    try:
        c = creds()
    except sinopac_vault.NotBound as e:  # nothing was logged in with: no marker, no STOP touched
        _atomic_write(PROBE_PATH, {"ok": False, "error": "not bound", "read_at": time.time()})
        _log(f"probe not run: {e}")
        return NOT_BOUND_EXIT
    except Exception as e:
        c = e  # bound, but the store fails: the probe file says so below
    if not _mark_enabled():
        try:
            _atomic_write(PROBE_PATH, {"ok": False, "error": "state not writable", "read_at": time.time()})
        except OSError:
            pass
        return STATE_EXIT
    with quiet_sdk():
        return _run_once(c)


def _run_once(c):
    api = None
    try:
        if isinstance(c, Exception):
            raise c
        api, acct = login(c)
        snap = read_account(api, acct)
        _atomic_write(PROBE_PATH, dict(snap, read_at=time.time(), simulation=not c["live"]))
        was_stopped = os.path.exists(STOP_PATH)
        try:
            os.remove(STOP_PATH)
        except OSError:
            pass
        if was_stopped:
            # canon notifications.md venue_login_recovered: the user's confirmed login lifted the stop
            events.emit("venue_login_recovered", venue="sinopac")
        _clear_retry()
        _log(f"probe ok equity={snap['equity']} positions="
             f"{[(r['productid'], r['net']) for r in snap['positions']]}")
        return 0
    except Exception as e:
        err = _sanitize(e)
        # reason: the venue_login_blocked class (NOT_SIGNED tells the connect page to wait for review)
        _atomic_write(PROBE_PATH, {"ok": False, "error": err, "reason": _login_reason(e),
                                   "read_at": time.time()})
        _log(f"probe failed: {err}")
        return 2
    finally:
        if api is not None:
            api.logout()


SIM_PATH = os.path.join(STATE, "sinopac_sim_test.json")
SIM_CONFIRM_S = 15.0


def run_sim_test():
    """`--sim-test` (runtime/sinopac_connect sinopac_sim_test): the test 永豐's signing review wants
    — one simulation-mode login and one futures order (TMF near month, 1 lot, market IOC: the
    shape the live path sends; UNMEASURED in simulation). Never production, never the bot's book,
    no last-order marker. → SIM_PATH {ok, broker_status | reason, read_at}; exit 0 when 永豐 took it."""
    if not VERIFIED:
        _atomic_write(SIM_PATH, {"ok": False, "error": "unverified", "read_at": time.time()})
        return UNVERIFIED_EXIT
    try:
        c = dict(creds(), live=False)
    except sinopac_vault.NotBound as e:
        _atomic_write(SIM_PATH, {"ok": False, "error": "not bound", "read_at": time.time()})
        _log(f"simulation test not run: {e}")
        return NOT_BOUND_EXIT
    # a simulation order still goes through the restart stop and the HALT freeze: while trading is
    # stopped on this machine nothing is sent, test orders included
    try:
        guard.check_restart_stop("entry", {"venue": "sinopac", "market": "futures", "symbol": "TMF",
                                           "action": "buy", "qty": 1, "unit": "lots", "simulation": True})
    except guard.Halted as e:
        _atomic_write(SIM_PATH, {"ok": False, "error": "trading stopped on this machine", "read_at": time.time()})
        _log(f"simulation test not run: {e}")
        return 2
    with quiet_sdk():
        api = None
        try:
            api, acct = login(c, require_signed=False)
            import shioaji as sj
            code, octype = pick_contract([], "TMF", "entry", "buy", 1, listed_contracts(api))
            trade = api.place_order(contract_for(api, code), sj.FuturesOrder(
                action=sj.Action.Buy, price=0, quantity=1, price_type=sj.FuturesPriceType.MKT,
                time_in_force=sj.TimeInForce.IOC, octype=getattr(sj.FuturesOCType, octype), account=acct))
            status, trade = _confirm(api, acct, trade, time.time() + SIM_CONFIRM_S)
            ok = status not in FAILED
            _atomic_write(SIM_PATH, {"ok": ok, "broker_status": status, "read_at": time.time()})
            _log(f"simulation test order {status}")
            return 0 if ok else 2
        except Exception as e:
            _atomic_write(SIM_PATH, {"ok": False, "error": _sanitize(e), "reason": _login_reason(e),
                                     "read_at": time.time()})
            _log(f"simulation test failed: {_sanitize(e)}")
            return 2
        finally:
            if api is not None:
                api.logout()


def main():
    os.chdir(WORKSPACE)  # lib/guard's HALT / audit paths are workspace-relative
    # started from inside an agent turn, its first order would take that turn's order lock and hold
    # it for the worker's life (lib/guard._turn_money_lock); the reconciler drops them the same way
    os.environ.pop("BLAVE_TURN_INTERRUPT_FILE", None)
    os.environ.pop("BLAVE_TURN_PID", None)
    guard.mark_money_process()
    if not VERIFIED:
        _log("永豐 futures is not live-verified yet — no login")
        return UNVERIFIED_EXIT
    try:
        # first: on the desktop this takes the daemon's credentials line off stdin, before the
        # stop-on-EOF watch drains the pipe
        c = creds()
    except sinopac_vault.NotBound as e:
        _log(f"not started: {e}")
        return NOT_BOUND_EXIT
    except Exception as e:
        c = e  # bound, but the store fails: _serve stops on it, past the marker
    if not os.path.exists(WANTED_PATH):
        # the connect flow has not finished (a rebind deletes it): whoever started this daemon — the
        # Linux shim, the desktop supervisor, or NSSM at a Windows boot — no login before the flow's own
        _log("not started: the 永豐 connect flow has not finished on this machine")
        return NOT_BOUND_EXIT
    if not _mark_enabled():
        return STATE_EXIT
    if os.path.exists(STOP_PATH):
        _log("a previous login failed — not logging in until the user confirms one (--once)")
        return LOGIN_STOPPED_EXIT
    _watch_stdin()
    with quiet_sdk():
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


# ── schedule ─────────────────────────────────────────────────────────────────

def _at(day, hm):
    return datetime(day.year, day.month, day.day, hm[0], hm[1], tzinfo=contracts.TAIPEI).timestamp()


_SKEW = {"at": None, "off": 0.0}
SKEW_MEMO_S = 5.0


def _corrected(now):
    """lib/tw_clock.corrected, its skew file read at most every SKEW_MEMO_S (the loop asks every tick)."""
    if _SKEW["at"] is None or abs(now - _SKEW["at"]) > SKEW_MEMO_S:
        _SKEW.update(at=now, off=now - tw_clock.corrected(now))
    return now - _SKEW["off"]


def window(now=None):
    """(kind, key, end) of the trading window `now` falls in — kind 'day' / 'night' / 'post', key one
    per window (a fresh login each), end its machine epoch — or (None, None, None). On lib/tw_clock's
    corrected clock; holidays are not known (a holiday window logs in and reads)."""
    now = time.time() if now is None else now
    real = _corrected(now)
    off = now - real
    t = datetime.fromtimestamp(real, contracts.TAIPEI)
    d, wd = t.date(), t.weekday()
    day_pre, night_pre = tw_clock.PRE_OPEN
    if wd <= 4 and _at(d, day_pre) - PRE_LOGIN_LEAD_S <= real < _at(d, DAY_LOGOUT):
        return "day", f"day:{d}", _at(d, DAY_LOGOUT) + off
    if wd <= 4 and real >= _at(d, night_pre) - PRE_LOGIN_LEAD_S:
        return "night", f"night:{d}", _at(d + timedelta(days=1), tw_clock.NIGHT[1]) + off
    if 1 <= wd <= 5 and real < _at(d, tw_clock.NIGHT[1]):
        return "night", f"night:{d - timedelta(days=1)}", _at(d, tw_clock.NIGHT[1]) + off
    if 1 <= wd <= 5 and _at(d, POST_READ[0]) <= real < _at(d, POST_READ[1]):
        return "post", f"post:{d}", _at(d, POST_READ[1]) + off
    return None, None, None


def in_session(now=None):
    return tw_clock.in_session(_corrected(time.time() if now is None else now))


def cadence(holding, used, now=None):
    """(positions, margin) seconds between scheduled reads; (None, None) at the second line (limits)."""
    now = time.time() if now is None else now
    soft, hard, _, _ = limits(now)
    if used >= hard:
        return None, None
    if used >= soft:
        return POS_SOFT_S, MARGIN_SOFT_S
    if _ctpro_route()[0]:
        left, margin_s = _session_left(now)[0], MARGIN_HOLD_S if holding else MARGIN_FLAT_S
        reads = max(soft - used - left / margin_s, 1.0)
        return min(max(left / reads, POS_CTPRO_MIN_S), POS_SOFT_S), margin_s
    return (POS_HOLD_S, MARGIN_HOLD_S) if holding else (POS_FLAT_S, MARGIN_FLAT_S)


def _closing_read_due(kind, now, pos_q):
    """The day window past 13:45 with no positions read since: its one closing read."""
    if kind != "day" or in_session(now):
        return False
    real = _corrected(now)
    after = _at(datetime.fromtimestamp(real, contracts.TAIPEI).date(), tw_clock.DAY[1]) + CLOSE_READ_AFTER_S
    return real >= after and pos_q - (now - real) < after


def due(kind, now, pos_q, margin_q, holding, used):
    """{'positions', 'margin'}: the scheduled reads due now inside a logged-in window."""
    if _closing_read_due(kind, now, pos_q):
        return {"positions", "margin"} if used < limits(now)[2] else set()
    if not in_session(now):
        return set()
    pos_s, margin_s = cadence(holding, used)
    if pos_s is None:
        return set()
    out = set()
    if now - pos_q >= pos_s:
        out.add("positions")
    if now - margin_q >= margin_s:
        out.add("margin")
    return out


def _holding(cur, now):
    """Anything held (the bot's or the user's), a parked send, or a send in the last RECENT_SEND_S."""
    if cur and cur.get("positions"):
        return True
    try:
        last = sinopac_vault.last_order_at()
    except Exception:
        return True
    if last and now - last < RECENT_SEND_S:
        return True
    try:
        pend = load_json(PENDING_PATH, encoding="utf-8")
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    if not isinstance(pend, dict):
        return True
    return any(isinstance(r, dict) and float(r.get("lots") or 0) for r in pend.values())


def _settle_owed(pos_q):
    """This process's last send is not in the newest positions read yet (the reconciler's snapshot_caught_up)."""
    return bool(_SENT["at"]) and pos_q < _SENT["at"] + sinopac_vault.ORDER_SETTLE_S


def _settle_at():
    return max(time.time(), _SENT["at"] + sinopac_vault.ORDER_SETTLE_S)


def refuse_requests(why):
    """Logged out (outside a window): every pending request answered refused — nothing read or sent."""
    try:
        names = sorted(n for n in os.listdir(ORDERS_DIR) if n.endswith(".req.json"))
    except OSError:
        return 0
    for n in names:
        base = os.path.join(ORDERS_DIR, n[:-len(".req.json")])
        try:
            os.rename(base + ".req.json", base + ".taken")
        except OSError:
            continue
        try:
            req = load_json(base + ".taken", encoding="utf-8")
            fields = {k: req.get(k) for k in ("venue", "market", "symbol", "action", "qty", "unit", "intent")}
        except (OSError, ValueError, AttributeError):
            fields = {}
        guard.audit("order_error", error=why, **fields)
        try:
            _atomic_write(base + ".resp.json", {"status": "rejected", "error": why, "symbol": fields.get("symbol")})
        except OSError as e:
            _log(f"answer not written ({type(e).__name__})")
    return len(names)


def _carried(bound_key, now):
    """The last good snapshot to restamp while logged out: this key's, read within CARRY_MAX_S."""
    try:
        snap = load_json(OUT_PATH, encoding="utf-8")
    except (OSError, ValueError):
        return None
    if not (isinstance(snap, dict) and snap.get("ok") and snap.get("key_fp") == bound_key):
        return None
    if now - float(snap.get("query_started_at") or 0) > CARRY_MAX_S:
        return None
    return {k: v for k, v in snap.items() if k not in ("read_at", "key_fp", "maintenance", "poll_s", "queries", "restamped")}


_PUB = {"snap": None, "at": 0.0}  # the last snapshot written (before its volatile fields), for restamps


def _publish(snap, kind=None, cur=None, now=None, restamp=False):
    """Write `snap` with the fields that say how fresh it is: `maintenance` ('closed' outside the session,
    'budget' past QUERY_HARD) or `poll_s` (the positions cadence now: lib/account_sinopac's stuck-worker
    check), and today's `queries`."""
    now = time.time() if now is None else now
    q = queries_today(now)
    lines = limits(now)
    if lines[0] != QUERY_SOFT:
        q.update(soft=lines[0], hard=lines[1])   # lib/ctpro_route reads the lines off the snapshot
    out = dict(snap, queries=q, maintenance=None, poll_s=None, restamped=restamp or None)
    if kind is None or not in_session(now):
        out["maintenance"] = "closed"
    else:
        pos_s, _ = cadence(_holding(cur, now), q["total"])
        if pos_s is None:
            out["maintenance"] = "budget"
        else:
            out["poll_s"] = max(pos_s, float((cur or {}).get("pos_every") or 0))
    _PUB.update(snap=dict(snap), at=now)
    _write_snapshot(out)


def _closed_snapshot(cur):
    if cur:
        return dict(cur, ok=True, error=None)
    return {"ok": False, "waiting": "closed", "positions": [],
            "error": "永豐盤外不連線，下一個交易時段開始前會登入"}


def _settle_before_logout(api, acct, cur):
    """A send not in the newest positions read yet: wait it out and read once before logging out — or the
    reconciler skips every round until the next window (snapshot_caught_up). Returns the updated cur."""
    if not cur or not _settle_owed(float(cur.get("query_started_at") or 0)):
        return cur
    ready = _settle_at()
    while time.time() < ready and not _STOP.is_set():
        _beat()
        time.sleep(min(REQUEST_CHECK_S, max(0.0, ready - time.time())))
    try:
        cur = dict(cur, **read_positions(api, acct, close=_SENT["reduce"]))
    except Exception as e:
        _log(f"settle read before the logout failed: {_sanitize(e)}")
    return cur


def _serve(c=None):
    _sweep_orders()
    try:
        if c is None:
            c = creds()
        if isinstance(c, Exception):
            raise c
    except sinopac_vault.NotBound as e:
        _log(f"not started: {e}")
        sys.exit(NOT_BOUND_EXIT)
    except Exception as e:
        _login_stopped(_sanitize(e), _login_reason(e))
    global _KEY_FP
    bound_key = sinopac_vault.bound_env(c["sinopac_api_key"], c["sinopac_secret_key"])["sinopac_api_key"]
    _KEY_FP = bound_key
    # the account unreadable since (its last exchange_unreachable, its failed reads): carried over a
    # re-login, cleared by a good read
    outage = {"since": None, "announced_at": None, "reads": 0}
    cur = _carried(bound_key, time.time())  # the last good read: what a waiting or closed snapshot carries
    _PUB.update(snap=None, at=0.0)
    api = acct = held = feed = None
    done = set()  # window keys over: the post read taken, a login given up, the bootstrap tried
    on_request = lost = False
    login_at = fail_since = early_at = boot_until = None
    early_close = False   # the early read is asked for a close (REFRESH_CLOSE): made past the lines that stop the others
    fail_retry_at = confirm_at = 0.0
    confirm = None  # (positions, read time) of the read the next one must match; "done" once published
    simulation = not c["live"]
    try:
        while True:
            if _STOP.is_set():
                on_request = True
                return 0
            now_key = _bound_key()
            if now_key is not None and now_key != bound_key:
                # unbound or bound to another key: the cloud's unbind cannot stop this service, so
                # it leaves by itself (its shim / NSSM start the next one only if still wanted)
                _log("永豐 unbound or rebound — logging out")
                _drop_snapshot()
                return NOT_BOUND_EXIT  # no logout record: drop() just removed the retry file
            now = time.time()
            kind, key, until = window(now)
            if kind is None and (cur is None or held == "bootstrap") and "bootstrap" not in done:
                # nothing to carry (a fresh bind — the connect flow waits for an ok snapshot): one read now
                boot_until = boot_until or now + BOOTSTRAP_S
                kind, key, until = "post", "bootstrap", boot_until
                if now >= boot_until:
                    done.add(key)
            if api is not None and (key != held or key in done):
                if feed is not None and _quote_closing(feed):
                    # the session's closing bar (its closing match prints at the bell) is handed out
                    # CLOSE_GRACE_S after it: logged in until then, nothing else done
                    _quote_call(feed, "step")
                    _beat()
                    _STOP.wait(REQUEST_CHECK_S)
                    continue
                _quote_call(feed, "close")
                feed = None
                cur = _settle_before_logout(api, acct, cur)
                if cur and confirm == "done":
                    _publish(cur, None, cur)
                _log("trading window over — logged out until the next one")
                try:
                    api.logout()
                except Exception:
                    pass
                api = held = None
                _note_logout()
            if key is None or key in done:
                _beat()  # the order lib's liveness check and the healthcheck: up, only logged out
                refuse_requests("永豐在交易時段外不連線，這筆單沒有送出")
                try:
                    os.remove(REFRESH_FLAG)
                except OSError:
                    pass
                if now - _PUB["at"] >= POLL_S:
                    try:
                        _publish(_closed_snapshot(cur), None, cur, now)
                    except OSError as e:
                        _log(f"closed snapshot not written ({type(e).__name__})")
                _STOP.wait(REQUEST_CHECK_S)
                continue
            if api is None:
                out = _login_with_retry(c, bound_key, outage, until)
                if out is None:
                    done.add(key)
                    continue
                api, acct = out
                held, login_at = key, time.time()
                # a feed per login (the old one's api is logged out); the post-close read window has none
                feed = _quote_start(api, c) if kind in ("day", "night") else None
                confirm, confirm_at, fail_since, fail_retry_at, early_at = None, 0.0, None, 0.0, None
                _REFUSED.clear()
                _beat()
            if login_at is not None and time.time() - login_at >= LOGIN_STABLE_S:
                _clear_retry()
                login_at = None
            _beat()
            now = time.time()
            used = queries_today(now)["total"]
            pos_q = float((cur or {}).get("query_started_at") or 0)
            margin_q = float((cur or {}).get("margin_read_at") or pos_q)
            want = set()
            if confirm != "done":
                if now >= confirm_at:
                    want = {"positions", "margin"}
            elif fail_since is not None:
                if now >= fail_retry_at:
                    want = {"positions", "margin"}
            else:
                want = due(kind, now, pos_q, margin_q, _holding(cur, now), used)
                if early_at is not None:
                    # the settle (or refresh) read is due at early_at: no positions read before it, which
                    # would start inside the settle window and still lag the send
                    want.discard("positions")
                    if now >= early_at:
                        want.add("positions")
                if _back_owed(pos_q, now) and used < limits(now)[3]:
                    want.add("positions")
            if want:
                try:
                    if want == {"positions", "margin"}:
                        # a login's reads (and a failed read's retry) with CTPro in the day's count: no exit is written and
                        # no close confirmed until they are done, so they count as a close's
                        part = read_account(api, acct, close=(confirm != "done" or fail_since is not None)
                                            and _ctpro_today(now))
                    elif "positions" in want:
                        # a close's settle read keeps the close's allowance past QUERY_CEIL
                        part = read_positions(api, acct, close=(_SENT["reduce"] and _settle_owed(pos_q)) or early_close
                                              or _back_owed(pos_q, now))
                    else:
                        part = read_margin(api, acct)
                except QueryBudget as e:
                    _log(f"read skipped: {e}")
                    confirm_at = fail_retry_at = time.time() + POS_SOFT_S
                    early_at, early_close = None, False
                    budget = (dict(cur, ok=True, error=None) if cur else
                              {"ok": False, "waiting": "budget", "positions": [], "error": str(e)})
                    try:
                        _publish(budget, kind, cur)  # `budget`: kept fresh, never read as a worker down
                    except OSError as e2:
                        _log(f"budget snapshot not written ({type(e2).__name__})")
                except Exception as e:
                    now = time.time()
                    fail_since = fail_since or now
                    outage["reads"] += 1
                    # no exit goes on a failed read: past the first line too, the next few come as soon
                    soon = used < limits(now)[0] or outage["reads"] <= FAIL_SOON_READS
                    fail_retry_at = now + (POLL_S if soon else POS_SOFT_S)
                    confirm_at = fail_retry_at
                    err_kind = session_lost(e)
                    outage["since"] = outage["since"] or now
                    rows = (cur or {}).get("positions") or _last_positions()
                    if relogin_due(err_kind, fail_since, now):
                        _log(f"read failed {now - fail_since:.0f}s in a row ({_sanitize(e)}) — the session is "
                             f"gone: logging out, the restart logs in again")
                        lost = True
                        try:
                            # not a failed read: the reconciler skips the round, as while the login is retried
                            _write_snapshot({"ok": False, "waiting": "login", "positions": rows,
                                             "error": "永豐連線中斷，重新登入中"})
                        except OSError as e2:
                            _log(f"waiting snapshot not written ({type(e2).__name__})")
                        _carry_outage(outage, now)
                        return SESSION_LOST_EXIT
                    # keep the session meanwhile: a re-login per failed read is how a machine walks into 451
                    _log(f"read failed: {_sanitize(e)}")
                    if err_kind:  # the session itself (token, Solace down): ticks meanwhile may be lost too
                        _quote_call(feed, "session_down")
                    if read_waits(e, err_kind, now):
                        # one that clears by itself (maintenance, Solace reconnecting): a `waiting` snapshot,
                        # the reconciler skips the round and never halts on it; this worker tells the user
                        # (exchange_unreachable 25, 30, then every 120 min of the outage, as for a login)
                        _announce_outage(outage, now)
                        failed = {"ok": False, "waiting": "session", "positions": rows,
                                  "error": f"永豐暫時讀不到帳戶，自動重試中（{_sanitize(e)}）"}
                    else:
                        failed = {"ok": False, "error": _sanitize(e)}  # counted by the reconciler
                    try:
                        _publish(failed, kind, cur)
                    except OSError as e2:
                        _log(f"failed-read snapshot not written ({type(e2).__name__})")
                else:
                    fail_since = None
                    _quote_call(feed, "session_up")
                    _note_recovered(outage, time.time())
                    outage.update(since=None, announced_at=None)
                    outage["reads"] = 0
                    fresh = dict(cur or {}, **part)
                    fresh.update(ok=True, error=None, currency="TWD")
                    if "positions" in part:
                        # the cadence this read was taken on: the account lib's stuck check never judges it on a
                        # tighter one it was not due under (a send turning flat into held)
                        fresh["pos_every"] = cadence(_holding(fresh, time.time()), used)[0]
                        early_at = _settle_at() if _settle_owed(fresh["query_started_at"]) else None
                        early_close = False
                    snap = fresh
                    if confirm != "done":
                        rows = sorted((r["productid"], r["net"]) for r in fresh["positions"])
                        if confirm is not None and confirm[0] == rows and time.time() - confirm[1] >= LOGIN_CONFIRM_S:
                            confirm = "done"
                        else:
                            if confirm is None or confirm[0] != rows:
                                confirm = (rows, fresh["query_started_at"])
                            snap = {"ok": False, "waiting": "login", "positions": fresh["positions"],
                                    "error": "永豐登入後確認部位中"}
                            confirm_at = time.time() + LOGIN_CONFIRM_S
                    if snap is fresh:
                        cur = fresh  # only a published read is carried (never an unconfirmed one)
                    try:
                        _publish(snap, kind, cur)
                    except OSError as e:
                        _log(f"snapshot not written ({type(e).__name__})")
            before = _SENT["at"]
            served = serve_requests(api, acct, simulation)
            newer = float(_LAST_ROWS.get("query_started_at") or 0)
            if served and confirm == "done" and cur and newer > float(cur.get("query_started_at") or 0):
                # a pre-send read is a real positions read: it goes into the snapshot. Past QUERY_HARD it is the only
                # one, so a position the user closed in the app stops showing and the reconciler stops resending its
                # close (each resend would cost a query, up to 1,000)
                cur = dict(cur, **{k: _LAST_ROWS[k] for k in ("positions", "listed", "query_started_at",
                                                              "account_fp", "account_masked")})
                # pos_every kept: the settle read that may follow comes later than the held cadence would say
                try:
                    _publish(cur, kind, cur)
                except OSError as e:
                    _log(f"snapshot not written ({type(e).__name__})")
            if served and _SENT["at"] > before:
                # a send: one positions read once it has settled (the reconciler waits for it) — it replaces an
                # earlier send's, which it covers; a refused request reads nothing more
                early_at = _settle_at()
            if os.path.exists(REFRESH_FLAG):
                for_close = False
                try:
                    for_close = read_retry(_read_text, REFRESH_FLAG) == REFRESH_CLOSE
                except (OSError, ValueError):
                    pass
                try:
                    os.remove(REFRESH_FLAG)
                except OSError:
                    pass
                pos_q = float((cur or {}).get("query_started_at") or 0)
                if _settle_owed(pos_q):
                    early_at = min(early_at or float("inf"), _settle_at())
                elif queries_today()["total"] < limits()[3 if for_close else 1]:
                    early_close = early_close or for_close
                    early_at = min(early_at or float("inf"), max(time.time(), pos_q + REFRESH_MIN_GAP_S))
            _quote_call(feed, "step")  # every pass, after the requests
            if kind == "post" and confirm == "done":
                done.add(key)  # its read is the snapshot: logged out at the next pass
            if time.time() - _PUB["at"] >= POLL_S and _PUB["snap"] is not None:
                try:
                    _publish(_PUB["snap"], kind, cur, restamp=True)  # read_at only: lib/account_sinopac's liveness
                except OSError as e:
                    _log(f"snapshot not restamped ({type(e).__name__})")
            if not want:
                time.sleep(REQUEST_CHECK_S)
    except (SystemExit, KeyboardInterrupt):
        on_request = True
        raise
    finally:
        if api is not None:
            if lost:
                _logout_within(api, LOGOUT_WAIT_S)
            else:
                try:
                    api.logout()
                except Exception:
                    pass
        if on_request:
            _note_logout()


def _announce_outage(outage, now):
    """exchange_unreachable for an account unreadable since outage['since'] (never under HALT)."""
    if not announce_due(outage["since"], outage["announced_at"], now) or _halted():
        return
    events.emit("exchange_unreachable", venue="sinopac", minutes=int((now - outage["since"]) // 60),
                code="session", kind="transient")
    outage["announced_at"] = now


def _note_recovered(outage, now):
    """The first good read after an outage this worker announced (exchange_unreachable went out): hand
    the reconciler its 'trading resumed' — it sends it once its account guard passes, never under HALT
    (Wei 12-16, the same rule as its own outages). Nothing announced, nothing written."""
    if outage["since"] is None or outage["announced_at"] is None:
        return
    try:
        _atomic_write(RECOVERED_PATH, {"venue": "sinopac", "minutes": int((now - outage["since"]) // 60),
                                       "at": now})
    except OSError as e:
        _log(f"recovered note not written ({type(e).__name__}) — no 'trading resumed' for this outage")


def _carry_outage(outage, now):
    """The outage clock into the login record before a session-lost exit: the next process's login
    streak — and, past a good login, its reads — go on from it, so a maintenance that outlasts
    re-logins still reaches the 25 / 30-minute notices. The record's ladder (failures) is kept."""
    if outage["since"] is None:
        return
    st = _retry_state()
    st.update(error=SESSION_LOST_ERR, since=min(outage["since"], st["since"] or outage["since"]),
              announced_at=max(outage["announced_at"] or 0, st["announced_at"] or 0) or None, reads=outage["reads"],
              retry_at=max(st["retry_at"], now))
    try:
        _atomic_write(RETRY_PATH, st)
    except OSError as e:
        _log(f"outage not carried into the login record ({type(e).__name__})")


def _logout_within(api, wait_s):
    """api.logout() on a thread, waited for up to wait_s: the logout of a session already gone
    must not hold the exit (the process ends with os._exit, past any thread)."""
    def out():
        try:
            api.logout()
        except Exception:
            pass
    t = threading.Thread(target=out, daemon=True, name="sinopac-logout")
    t.start()
    t.join(wait_s)


# ── Windows cloud service (NSSM): lib/president_worker's recipe ─────────────────────────────────
# Linux runs it from blave-agent-sinopac.service; a Windows cloud box (opened for 群益 / 統一) from
# this NSSM service, installed by the connect flow's finish step and removed on unbind.
SERVICE = "blave-agent-sinopac"
DEPLOYMENTS_PATH = os.path.join(STATE, "deployments.json")
INSTALL_WAIT_S = 120
NSSM_RESTART_DELAY_MS = 60000  # = blave-agent-sinopac.service RestartSec; the login record spaces logins


def _nssm(*args, timeout=60):
    import subprocess
    r = subprocess.run(["nssm", *args], capture_output=True, timeout=timeout)
    return r.returncode


def _deployments(update):
    try:
        deps = load_json(DEPLOYMENTS_PATH, encoding="utf-8")
    except FileNotFoundError:
        deps = {}
    except ValueError:
        deps = None
    except OSError as e:  # still locked: skip rather than write the others away
        _log(f"deployments.json not updated ({type(e).__name__})")
        return
    if not isinstance(deps, dict):
        _log("deployments.json does not parse — set aside as .corrupt")
        atomic_replace(DEPLOYMENTS_PATH, DEPLOYMENTS_PATH + ".corrupt")
        deps = {}
    update(deps)
    _atomic_write(DEPLOYMENTS_PATH, deps)


def install():
    """Install (or re-point) and start the service, LocalSystem (the vault is SYSTEM +
    Administrators); wait for its first snapshot. Exit 0 when it reads ok, 2 otherwise."""
    import shutil
    if os.name != "nt":
        _log("install: Windows only (Linux runs blave-agent-sinopac.service)")
        return 2
    if os.environ.get("BLAVE_AGENT_LOCAL") == "1":
        # on the user's own PC a LocalSystem service running agent-writable files would hand it SYSTEM
        _log("install: not on the desktop app — cloud machines only")
        return 2
    if not shutil.which("nssm"):
        _log("install: nssm not found on PATH")
        return 2
    started = time.time() - 2
    if _nssm("status", SERVICE) == 0:
        _nssm("stop", SERVICE, timeout=90)
    elif _nssm("install", SERVICE, sys.executable, os.path.abspath(__file__)) != 0:
        _log("install: nssm install failed")
        return 2
    log = os.path.join(STATE, "sinopac_worker.log")
    os.makedirs(STATE, exist_ok=True)
    steps = [("set", SERVICE, "Application", sys.executable),
             ("set", SERVICE, "AppParameters", os.path.abspath(__file__)),
             ("set", SERVICE, "AppDirectory", WORKSPACE),
             ("set", SERVICE, "AppStdout", log),
             ("set", SERVICE, "AppStderr", log),
             ("set", SERVICE, "AppEnvironmentExtra", "SJ_LOG_PATH=" + os.devnull),
             ("set", SERVICE, "Start", "SERVICE_AUTO_START"),
             ("set", SERVICE, "AppRestartDelay", str(NSSM_RESTART_DELAY_MS))]
    # stopped on purpose: a failed login (STOP), the gate shut, not bound — never restarted into a login
    steps += [("set", SERVICE, "AppExit", str(code), "Exit")
              for code in (LOGIN_STOPPED_EXIT, UNVERIFIED_EXIT, NOT_BOUND_EXIT)]
    steps.append(("start", SERVICE))
    for step in steps:
        if _nssm(*step, timeout=90) != 0:
            _log(f"install: nssm {step[0]} {step[2] if step[0] == 'set' else ''} failed")
            return 2
    _deployments(lambda d: d.setdefault("sinopac_worker", {
        "type": "daemon", "expect_every_minutes": 5,
        "registered_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())}))
    deadline = time.time() + INSTALL_WAIT_S
    while time.time() < deadline:
        time.sleep(3)
        try:
            snap = load_json(OUT_PATH, encoding="utf-8")
        except (OSError, ValueError):
            continue
        if (snap.get("read_at") or 0) >= started:
            _log(f"install: service running, first snapshot ok={snap.get('ok')}")
            return 0 if snap.get("ok") else 2
    _log("install: service started but wrote no snapshot in time")
    return 2


def uninstall():
    if os.name != "nt":
        return 2
    _nssm("stop", SERVICE, timeout=90)
    rc = _nssm("remove", SERVICE, "confirm")
    _deployments(lambda d: d.pop("sinopac_worker", None))
    _log(f"uninstall: nssm remove rc={rc}")
    return 0 if rc == 0 else 2


def _hard_exit(code):
    """Past every finally (logged out): a lingering native session thread must not keep the
    process alive (Windows M0-a), so flush and leave without waiting for threads."""
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except (OSError, ValueError):
        pass
    os._exit(code if isinstance(code, int) else 1)


if __name__ == "__main__":
    if "--install" in sys.argv[1:]:
        sys.exit(install())
    if "--uninstall" in sys.argv[1:]:
        sys.exit(uninstall())
    _utf8_console()
    _exit_on_signals()
    rc = 1
    try:
        rc = (run_once() if "--once" in sys.argv[1:] else run_sim_test() if "--sim-test" in sys.argv[1:]
              else main())
    except KeyboardInterrupt:
        rc = 0
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except Exception as e:
        _log(f"worker crashed: {_sanitize(e)}")
    _hard_exit(rc)
