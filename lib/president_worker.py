"""President Futures (統一期貨) account snapshot worker.

The machine's one long-lived Unitrade login: polls margin (權益數) and open
positions every 60 s and writes state/president_account.json, which
lib/account_president.py (the platform readers) only reads. Orders do not go
through here — lib/order_president.py opens its own short session per order
(two concurrent logins on one account measured fine on the test host).

lib/order_president.py touches state/president_refresh after every send; the
sleep loop early-ticks on it so a fill reaches the snapshot in seconds.

The same login also feeds the live tick: a daemon thread (lib/president_quote)
polls 1-minute bars every few seconds into state/president_bars_<ROOT>_1m.json.
It shares the Unitrade object — get_history_bardata is one requests.get per call
on its own HttpClient, nothing of the account client's — and never takes the
worker down: quote failures only land in that snapshot. Not started by --once.

Broker maintenance (Taipei): login 05:30–05:50, account queries 06:00–07:30
(domestic futures trading 07:00–07:27 sits inside it). Inside a window no
query is made and the last good snapshot is re-stamped with `maintenance`
set — the market is closed then, so the carried positions are still true,
and a planned outage never reads as a dead worker.

A session is held only inside a trading window (Mon–Fri, Taipei): 08:30–14:00 around the
day session (08:45–13:45) and 14:45–05:15 around the night session (15:00–05:00). Each
window opens with a fresh login at its start — a session is never carried across the
broker's maintenance or after hours (2026-11-05: one held across 06:00–07:30 went stale
and its 07:30 re-login was refused). Outside a window the worker is logged out and
re-stamps the last good snapshot with `maintenance` = 'closed' (or the broker window).
Inside one, a read that fails gets one fresh login, as before.

A failed login stops it for good (exit LOGIN_STOPPED_EXIT, which its supervisor —
NSSM's AppExit, the desktop daemon — does not restart) and every later login on
this machine refuses until the user confirms one (lib/president_vault STOP). So does an
order's own failed login, seen at the next tick: this session still reads, but no order
can go out and the page only offers the confirmation to a stopped worker. A login
that passes on an ID with no futures account backs off, and exits the same way on the
third within an hour (counted across restarts, reset by any login that finds the account;
no STOP file: the login itself was good). A failed read after a good login backs off, and
the backoff only resets once an account read succeeds. A TIMEOUT login that the vault lets
through once (LoginError.retry) is tried again LOGIN_RETRY_S later in the same process; a
second TIMEOUT in a row stops like any failed login.

Run: python lib/president_worker.py              (daemon)
     python lib/president_worker.py --once       (the user's 「確認登入」: one real login + read → state/president_probe.json)
     python lib/president_worker.py --install    (Windows: NSSM service blave-agent-president)
     python lib/president_worker.py --uninstall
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

import hashlib
import json
import threading
import time
from datetime import datetime, time as dtime, timedelta, timezone

if __package__ == "lib":  # never a same-named file elsewhere on sys.path
    from lib import president_vault, president_quote
else:  # run as a script: lib/ is sys.path[0]
    import president_vault
    import president_quote
try:
    if __package__ == "lib":  # never a same-named file elsewhere on sys.path
        from lib.winreplace import atomic_replace
    else:  # run as a script: lib/ is sys.path[0]
        from winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace
try:
    if __package__ == "lib":  # never a same-named file elsewhere on sys.path
        from lib.winreplace import load_json
    else:  # run as a script: lib/ is sys.path[0]
        from winreplace import load_json
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)

run_plain = getattr(president_vault, "run_plain", lambda fn: fn())   # not in an older vault (half-updated workspace)

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(WORKSPACE, "state")
OUT_PATH = os.path.join(STATE, "president_account.json")
PROBE_PATH = os.path.join(STATE, "president_probe.json")
REFRESH_FLAG = os.path.join(STATE, "president_refresh")
HEARTBEAT_PATH = os.path.join(STATE, "heartbeat", "president_worker")
BACKOFF_PATH = os.path.join(STATE, "president_worker_backoff.json")
SDK_LOG_DIR = president_vault.SDK_LOG_DIR

POLL_S = 60
REFRESH_CHECK_S = 2
MIN_TICK_SPACING_S = 10
BACKOFF_MAX_S = 300  # 30s, 60s, 120s, 240s, then 5 min: not a 30-min wait after the network is back
TAIPEI = timezone(timedelta(hours=8), "Asia/Taipei")  # no ZoneInfo: Windows has no tz database
ROOTS = ("TXF", "MXF", "TMF")
MAINTENANCE = (
    (dtime(5, 30), dtime(5, 50), "login"),
    (dtime(6, 0), dtime(7, 30), "account"),
)
CLOSES = ((dtime(13, 45), range(0, 5)), (dtime(5, 0), range(1, 6)))  # day Mon–Fri, night ends Tue–Sat
LOGIN_RETRY_S = 300
_RATE_LIMITED = "超過每分鐘限制"  # unitrade Error.MSG012
_NO_DATA = "查無資料"  # unitrade's empty answer, sent as 「查無資料!」


def _no_data(resp):
    """The call answered 查無資料 and nothing else (the trailing ! the SDK adds, whitespace) — not an
    error text that merely contains it."""
    return resp is not None and not resp.ok and str(getattr(resp, "error", "") or "").strip().rstrip("!！").strip() == _NO_DATA
MARGIN_CURRENCY = "NTT"


def _log(msg):
    print(f"[president_worker] {msg}", flush=True)  # never the account / login id


def maintenance(now=None):
    """The broker window `now` falls in ('login' / 'account'), or None."""
    t = (now or datetime.now(TAIPEI)).astimezone(TAIPEI).time()
    for start, end, label in MAINTENANCE:
        if start <= t < end:
            return label
    return None


if hasattr(president_vault, "session_window"):
    # the trading windows live in the vault: the order lib refuses a send outside them too
    DAY_WINDOW, NIGHT_WINDOW = president_vault.DAY_WINDOW, president_vault.NIGHT_WINDOW
    session_window = president_vault.session_window
else:  # half-updated workspace (an older lib/president_vault.py)
    DAY_WINDOW = (dtime(8, 30), dtime(14, 0))
    NIGHT_WINDOW = (dtime(14, 45), dtime(5, 15))

    def session_window(now=None):
        """Start of the trading window `now` falls in (its scheduled login), or None — after
        hours and weekends. Holidays are not known here: a holiday window logs in and reads."""
        now = (now or datetime.now(TAIPEI)).astimezone(TAIPEI)
        t, today = now.time(), now.date()
        at = lambda d, hm: datetime.combine(d, hm, tzinfo=TAIPEI)  # noqa: E731
        if now.weekday() < 5 and DAY_WINDOW[0] <= t < DAY_WINDOW[1]:
            return at(today, DAY_WINDOW[0])
        if now.weekday() < 5 and t >= NIGHT_WINDOW[0]:
            return at(today, NIGHT_WINDOW[0])
        yesterday = today - timedelta(days=1)
        if t < NIGHT_WINDOW[1] and yesterday.weekday() < 5:
            return at(yesterday, NIGHT_WINDOW[0])
        return None


def _planned_gap(label):
    """The snapshot of a planned gap with nothing to carry. `retry_at`: the epoch second of the next login
    (absent on a half-updated workspace: readers then wait as before)."""
    # `waiting`: a planned gap, not a failed read — the reconciler skips the round
    snap = {"ok": False, "error": f"統一期貨 {label} — no snapshot yet", "maintenance": label, "waiting": label}
    if hasattr(president_vault, "next_window"):
        snap["retry_at"] = president_vault.next_window().timestamp()
    return snap


def last_close(now=None):
    """The latest session close at or before `now`."""
    now = (now or datetime.now(TAIPEI)).astimezone(TAIPEI)
    return max(datetime.combine(now.date() - timedelta(days=back), hm, tzinfo=TAIPEI)
               for back in range(8) for hm, days in CLOSES
               if (now.date() - timedelta(days=back)).weekday() in days
               and datetime.combine(now.date() - timedelta(days=back), hm, tzinfo=TAIPEI) <= now)


def _production_probe(probe):
    """A 「確認登入」 reading (run_once) of the production host: `live` is the host this lib logged in to,
    `test_mode` what 統一's login answer says — the test host's reading is never the account's."""
    return probe.get("live") is True and probe.get("test_mode") is not True


def _carried_snapshot():
    """The last reading on disk when it was made after the last close (the market has not moved it
    since): a worker started after hours carries it instead of logging in. The worker's own snapshot, or
    the 「確認登入」 reading on a machine connected after hours, which has no snapshot yet; the newer one.
    Two accounts: only the 「確認登入」 one — a cloud service still running at a change of account re-reads
    the old one every minute, so its snapshot can be the newer."""
    found = []
    for path, usable in ((PROBE_PATH, _production_probe), (OUT_PATH, lambda snap: True)):
        try:
            snap = load_json(path, encoding="utf-8")
        except (OSError, ValueError):
            continue
        if isinstance(snap, dict) and snap.get("ok") and not snap.get("login_stopped") and usable(snap):
            found.append({k: v for k, v in snap.items() if k not in ("test_mode", "live")})
    if len(found) == 2 and all(s.get("account_fp") for s in found) and found[0]["account_fp"] != found[1]["account_fp"]:
        found.pop()
    found = [s for s in found if float(s.get("data_at") or 0) >= last_close().timestamp()]
    return max(found, key=lambda snap: float(snap["data_at"]), default=None)


class RateLimited(RuntimeError):
    """Unitrade's per-minute query cap — skip the tick, keep the last snapshot."""


class BrokerRefused(RuntimeError):
    """The broker answered a query with not-ok (_check). The SDK hands over its text only, no
    HTTP status: a gateway's 503 page arrives as that text (2026-12-11)."""


# the snapshot's error_class: lib.venue_errors.TRANSIENT / UNKNOWN, read by lib/account_president.classify
ERROR_TRANSIENT, ERROR_UNKNOWN = "transient", "unknown"


def error_class(exc):
    """Class of a read that failed again right after a fresh, good login. Decided by where it failed,
    never by the broker's text: a refused query or a failed link (OSError covers requests' and socket
    errors) is the broker's side — the login just passed, so the credentials are not it — and the
    reconciler skips the round; anything else (a row this lib cannot read) is unknown."""
    return ERROR_TRANSIENT if isinstance(exc, (BrokerRefused, RateLimited, OSError)) else ERROR_UNKNOWN


def _atomic_write(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    atomic_replace(path + ".tmp", path)


def _write_snapshot(payload):
    # float: the order lib compares it with its last send to the sub-second
    payload["read_at"] = time.time()
    _atomic_write(OUT_PATH, payload)


def _check(resp, call):
    if resp is None or not resp.ok:
        err = str(getattr(resp, "error", "") or "")
        if _RATE_LIMITED in err:
            raise RateLimited(f"{call}: {err}")
        raise BrokerRefused(f"{call} failed: {president_vault.sanitize(err) or 'no answer'}")
    return resp


def position_row(p):
    """One DPosition → a snapshot row, or None for a non-TXF/MXF/TMF product.
    Raises on a futures row whose contract code the lib can't read."""
    product = str(getattr(p, "product", "") or "").upper()
    if product not in ROOTS or str(getattr(p, "call_put", "") or "").strip():
        return None
    pid = str(getattr(p, "productid", "") or "").upper()
    if not (len(pid) == 5 and pid[:3] == product and pid[3] in "ABCDEFGHIJKL" and pid[4].isdigit()):
        raise RuntimeError(f"get_position: {product} row with unreadable contract code {pid!r}")
    # current_*_open_position is the open interest: on the live account (10-02) an
    # MXFJ6 row read ot_qty_b=3, current_buy_open_position=2 and the broker's app
    # showed 2. ot_qty is kept for debugging only — never reconciled on.
    return {
        "root": product,
        "productid": pid,
        "month": str(getattr(p, "month", "") or ""),
        "net": int(p.current_buy_open_position) - int(p.current_sell_open_position),
        "debug_ot_net": int(p.ot_qty_b) - int(p.ot_qty_s),
        "avg_cost_buy": float(p.open_buy_position_average_cost or 0),
        "avg_cost_sell": float(p.open_sell_position_average_cost or 0),
        "floating_pnl": float(p.floating_pnl or 0),
        "point_value": int(p.product_base_number or 0),
    }


def _num(obj, name):
    v = getattr(obj, name, None)
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


MARGIN_EPOCH_MAX_SKEW_S = 12 * 3600
_unparsed_logged = False


def margin_epoch(update_date, update_time, now=None):
    """DMargin's update_date 'YYYYMMDD' + update_time 'HHMMSS' (broker clock,
    Taipei) → epoch seconds for the assets page; None when unreadable — the
    page then falls back to the reader's read_at.

    Whether update_date is the calendar day or the trading day during the
    night session (00:00–05:00) is unverified (references/president-broker.md);
    a value more than 12 h from the machine clock is dropped rather than
    painted a day off."""
    global _unparsed_logged
    d, t = str(update_date or "").strip(), str(update_time or "").strip()
    if t.isdigit():
        # the SDK may hand the time over as a number (no leading zero): 93015 → 093015, 930 → 0930 → 093000
        t = t.zfill(4) + "00" if len(t) <= 4 else t.zfill(6)
    # strict digit counts: strptime accepts 1-digit %M / %S, so a bare HHMM would mis-parse as HHMSS
    if not (len(d) == 8 and d.isdigit() and len(t) == 6 and t.isdigit()):
        if (d or t) and not _unparsed_logged:
            _unparsed_logged = True
            _log(f"unparsed update_date/update_time (types {type(update_date).__name__}/"
                 f"{type(update_time).__name__}, lengths {len(d)}/{len(t)})")
        return None
    try:
        epoch = int(datetime.strptime(d + t, "%Y%m%d%H%M%S").replace(tzinfo=TAIPEI).timestamp())
    except ValueError:
        return None
    return epoch if abs(epoch - (time.time() if now is None else now)) <= MARGIN_EPOCH_MAX_SKEW_S else None


_LISTED = {"at": 0.0, "value": None}
LISTED_TTL_S = 300


def _listed_contracts(api):
    """{root: [contract codes]} the broker lists now (cached 5 min), or None —
    lib/president_contracts tells a settled expired month from a still-trading
    one with it."""
    if time.time() - _LISTED["at"] < LISTED_TTL_S and _LISTED["value"] is not None:
        return _LISTED["value"]
    out = {}
    try:
        for root in ROOTS:
            r = api.get_domestic_contracts(root, "F")
            if not r or not r.ok:
                return None  # unknown — never a partial list
            out[root] = [str(c.prod_id).upper() for c in r.data or []]
    except Exception:
        return None
    _LISTED.update(at=time.time(), value=out)
    return out


def read_account(api, actno):
    """One margin + position read. RateLimited on the SDK's per-minute cap."""
    snap = {"ok": True, "error": None, "equity": None, "available": None,
            "initial_margin": None, "maintenance_margin": None, "day_flow": None,
            "margin_updated": None, "margin_updated_at": None, "margin_error": None, "currency": "TWD",
            "positions": [], "positions_no_data": False, "maintenance": None,
            # what the order lib and the reconciler compare with their last send
            "query_started_at": time.time()}
    # currency "NTT": "" answers 查無資料 on the live account too (10-02); .data is
    # one DMargin there, not a list — both shapes are taken
    m = api.daccount.get_margin(actno, MARGIN_CURRENCY)
    d = (m.data[0] if isinstance(m.data, list) and m.data else m.data) if m is not None and m.ok else None
    if d is not None and getattr(d, "optequity", None) is not None:
        # only optequity is required; a missing side field is None, not a failed round
        snap["equity"] = float(d.optequity)                  # 權益數 (matched the app, 10-02)
        snap["available"] = _num(d, "ordcexcess")            # 可動用保證金
        snap["initial_margin"] = _num(d, "iamt")             # 原始保證金
        snap["maintenance_margin"] = _num(d, "mamt")         # 維持保證金
        snap["day_flow"] = _num(d, "dwamt")                  # 當日出入金 — unverified as a flow source
        snap["margin_updated"] = f"{getattr(d, 'update_date', '') or ''} {getattr(d, 'update_time', '') or ''}".strip() or None
        snap["margin_updated_at"] = margin_epoch(getattr(d, "update_date", None), getattr(d, "update_time", None))
    elif m is not None and _RATE_LIMITED in str(m.error or ""):
        raise RateLimited(f"get_margin: {m.error}")
    else:
        # 查無資料 on an unfunded account is an answer, not a dead link
        snap["margin_error"] = president_vault.sanitize(
            getattr(m, "error", "") or ("optequity missing" if d is not None else "no data"))
    snap["listed"] = _listed_contracts(api)
    p = api.daccount.get_position(actno, "", "")
    # An account with no positions answers get_position with 查無資料 (Wei 11-19: a real user could not
    # finish 「確認登入」 on it). It counts as an empty list ONLY when the same snapshot's margin says
    # nothing is open: margin answered 查無資料 too, or it answered with iamt and mamt both present and 0.
    # Margin in use (or a margin read that failed some other way) keeps it an error: a silent flat while
    # positions exist would have the reconciler open them again. positions_no_data marks where it came from.
    # A missing iamt / mamt is unknown, not 0: only two numbers that are both 0 say nothing is open.
    margin_no_data = _no_data(m)
    margin_flat = (d is not None and snap["equity"] is not None
                   and snap["initial_margin"] == 0 and snap["maintenance_margin"] == 0)
    if _no_data(p) and (margin_no_data or margin_flat):
        snap["positions_no_data"] = True
    else:
        p = _check(p, "get_position")
        for row in p.data or []:
            r = position_row(row)
            if r and r["net"]:
                snap["positions"].append(r)
    snap["data_at"] = int(time.time())
    # which account, without writing the account number down
    snap["account_fp"] = hashlib.sha256(f"president-account-v1\0{actno}".encode()).hexdigest()[:16]
    if _KEY_FP:
        snap["key_fp"] = _KEY_FP
    return snap


def _backoff_state():
    """(failures, no_account, first_at). A no-account run whose first strike is over
    NO_ACCOUNT_WINDOW_S old counts as none: strikes kept across days of network errors
    must not stop the worker on the next empty list."""
    try:
        with open(BACKOFF_PATH, encoding="utf-8") as f:
            d = json.load(f)
        failures, strikes = int(d.get("failures", 0)), int(d.get("no_account", 0))
        first_at = float(d["first_at"]) if strikes and d.get("first_at") is not None else None
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return 0, 0, None
    if strikes and (first_at is None or time.time() - first_at > NO_ACCOUNT_WINDOW_S):
        return failures, 0, None
    return failures, strikes, first_at


def _backoff_and_exit(error, no_account=None, first_at=None, error_class=None):
    """no_account / first_at: the run of logins that found no futures account (None = keep
    the stored run: a login that failed outright saw no account list either way).
    error_class: written into the snapshot when the caller knows it (see error_class())."""
    n, stored, stored_at = _backoff_state()
    if no_account is None:
        no_account, first_at = stored, stored_at
    try:
        _atomic_write(BACKOFF_PATH, {"failures": n + 1, "no_account": no_account,
                                     "first_at": first_at if no_account else None})
    except OSError:
        pass
    snap = {"ok": False, "error": president_vault.sanitize(error)}
    if error_class:
        snap["error_class"] = error_class
    _write_snapshot(snap)
    time.sleep(min(30 * 2 ** n, BACKOFF_MAX_S))
    sys.exit(1)


LOGIN_STOPPED_EXIT = 3
MARKET_CLOSED_EXIT = 4  # --install: the first snapshot is a planned gap (outside the trading windows)
NO_ACCOUNT_STOP_AFTER = 3  # one empty account list can be an SDK hiccup; three in a row is the setup
NO_ACCOUNT_WINDOW_S = 3600  # …within an hour of the first; an older run starts over at 1


def _login_stopped(err):
    """A login failed: write it, exit for good — no backoff, no retry (統一 locks after three)."""
    _write_snapshot({"ok": False, "error": err, "login_stopped": True})
    _log(f"login failed — stopped until the user confirms the login again: {err}")
    sys.exit(LOGIN_STOPPED_EXIT)


_QUOTE = {"api": None, "thread": None, "stop": False}


def _quote_api(api):
    """Hand the quote thread the current login (None while logged out); the
    thread starts on the first login and lives with the process."""
    _QUOTE["api"] = api
    if api is not None and _QUOTE["thread"] is None:
        t = threading.Thread(target=president_quote.loop, args=(_QUOTE,),
                             kwargs={"pause": maintenance, "stop": lambda: _QUOTE["stop"]},
                             daemon=True, name="president-quote")
        _QUOTE["thread"] = t
        t.start()


class NoFuturesAccount(RuntimeError):
    """The login passed but the ID has no futures account."""


def _no_account(err, before, first_at=None):
    """`before` logins in a row (the first at `first_at`) already found no futures account:
    back off, or stop for good on the NO_ACCOUNT_STOP_AFTER-th (a timer retry is a real
    login each time)."""
    if not before:
        first_at = time.time()
    if before + 1 >= NO_ACCOUNT_STOP_AFTER:
        try:
            os.remove(BACKOFF_PATH)
        except OSError:
            pass
        _login_stopped(err)
    _log(f"login ok but {err} ({before + 1}/{NO_ACCOUNT_STOP_AFTER})")
    _backoff_and_exit(err, no_account=before + 1, first_at=first_at)


_KEY_FP = None   # account_tag of the login this process holds


def account_tag(account):
    """Which login a snapshot is of (its `key_fp`): lib/account_president.account_tag, the same line (that one is not
    importable from this script). The password is left out: a changed one is the same account, and the cloud worker keeps
    its login across it."""
    account = str(account or "").strip().upper()
    return hashlib.sha256(f"president-login-v1\0{account}".encode()).hexdigest()[:4] if account else None


def _login(explicit=False):
    global _KEY_FP
    creds = president_vault.resolve()
    api = president_vault.login(creds, SDK_LOG_DIR, explicit=explicit)
    _KEY_FP = account_tag(creds["account"])
    accounts = api.get_accounts() or []
    if not accounts:
        api.logout()
        raise NoFuturesAccount("login returned no futures account")
    return api, accounts[0]


def _sleep_until_refresh():
    """Sleep up to POLL_S; tick early on the refresh flag, but not before
    ORDER_SETTLE_S after the flag was touched — a read that starts sooner does
    not count as showing the send (president_vault.ORDER_SETTLE_S)."""
    slept = 0
    while slept < POLL_S:
        time.sleep(REFRESH_CHECK_S)
        slept += REFRESH_CHECK_S
        try:
            touched = os.path.getmtime(REFRESH_FLAG)
        except OSError:
            continue
        if slept >= MIN_TICK_SPACING_S and time.time() >= touched + president_vault.ORDER_SETTLE_S:
            try:
                os.remove(REFRESH_FLAG)
            except OSError:
                pass
            return


def run_once():
    """Log in, read once, write state/president_probe.json, log out. Exit 0/2."""
    api = None
    try:
        if maintenance() == "account":
            # the login passes and the account cannot be read: the page would call that a wrong password
            raise president_vault.LoginError("MAINTENANCE")
        live = president_vault.live()  # = resolve()'s, the host _login picks
        api, actno = _login(explicit=True)
        snap = read_account(api, actno)
        _atomic_write(PROBE_PATH, dict(snap, read_at=time.time(), test_mode=api.test_mode, live=live))
        _log(f"probe ok equity={snap['equity']} margin_error={snap['margin_error']} "
             f"positions={[(r['productid'], r['net']) for r in snap['positions']]}")
        return 0
    except Exception as e:
        err = president_vault.sanitize(f"{type(e).__name__}: {e}")
        _atomic_write(PROBE_PATH, {"ok": False, "error": err, "read_at": time.time()})
        _log(f"probe failed: {err}")
        return 2
    finally:
        if api is not None:
            api.logout()


def main():
    last_good = _carried_snapshot()
    api = actno = held = None  # held: the window the session was logged in for
    retry_at = 0.0
    read_once = False

    def drop():
        nonlocal api, held
        _quote_api(None)
        if api is not None:
            api.logout()
        api = held = None

    def retry_snapshot():
        _write_snapshot({"ok": False, "waiting": "login_retry", "retry_at": retry_at,
                         "error": f"統一期貨 login timed out — one more try at "
                                  f"{datetime.fromtimestamp(retry_at, TAIPEI):%H:%M}"})

    def login_retry(e):
        nonlocal retry_at
        retry_at = time.time() + LOGIN_RETRY_S
        _log(f"{e} — one more try in {LOGIN_RETRY_S // 60} min")
        retry_snapshot()
        _sleep_until_refresh()

    try:
        while True:
            os.makedirs(os.path.dirname(HEARTBEAT_PATH), exist_ok=True)
            with open(HEARTBEAT_PATH, "w"):
                pass
            window = session_window()
            label = maintenance() or (None if window else "closed")
            if label:
                if api is not None:
                    _log("outside the trading window — logged out until the next one")
                    drop()
                if last_good:
                    _write_snapshot(dict(last_good, maintenance=label))
                else:
                    _write_snapshot(_planned_gap(label))
                _sleep_until_refresh()
                continue
            if api is not None and held != window:
                _log("new trading window — fresh login")
                drop()
            if api is None and time.time() < retry_at:
                retry_snapshot()
                _sleep_until_refresh()
                continue
            try:
                if api is not None and president_vault.stopped():
                    raise president_vault.LoginError("STOPPED")
                if api is None:
                    api, actno = _login()
                    held = window
                    _quote_api(api)
                snap = read_account(api, actno)
            except RateLimited as e:
                _log(f"tick skipped: {president_vault.sanitize(str(e))}")
                _sleep_until_refresh()
                continue
            except president_vault.LoginError as e:
                if e.kind in ("MAINTENANCE", "BUSY"):
                    _sleep_until_refresh()
                    continue
                if e.retry:
                    login_retry(e)
                    continue
                _login_stopped(president_vault.sanitize(str(e)))
            except NoFuturesAccount as e:
                _no_account(president_vault.sanitize(str(e)), *_backoff_state()[1:])
            except Exception as e:
                if api is None:
                    err = president_vault.sanitize(f"{type(e).__name__}: {e}")
                    _log(f"login failed: {err}")
                    _backoff_and_exit(err)
                # a session that dropped inside the window gets one fresh login
                drop()
                first = president_vault.sanitize(f"{type(e).__name__}: {e}")
                try:
                    api, actno = _login()
                    held = window
                    _quote_api(api)
                    snap = read_account(api, actno)
                except president_vault.LoginError as e2:
                    _log(f"read failed: {first} / re-login: {president_vault.sanitize(str(e2))}")
                    if e2.kind in ("MAINTENANCE", "BUSY"):
                        _sleep_until_refresh()
                        continue
                    if e2.retry:
                        login_retry(e2)
                        continue
                    _login_stopped(president_vault.sanitize(str(e2)))
                except NoFuturesAccount as e2:
                    _log(f"read failed: {first}")
                    _no_account(president_vault.sanitize(str(e2)), 0)  # this process's first login found one
                except Exception as e2:
                    err = president_vault.sanitize(f"{type(e2).__name__}: {e2}")
                    _log(f"tick failed: {first} / retry: {err}")
                    drop()
                    _backoff_and_exit(err, no_account=0, error_class=error_class(e2))
            if not read_once:
                read_once = True
                # only a read clears the backoff: a login that passes while the account query
                # keeps failing would otherwise reset the ladder to 30 s every restart
                try:
                    os.remove(BACKOFF_PATH)
                except OSError:
                    pass
            _write_snapshot(snap)
            last_good = snap
            _log(f"snapshot ok equity={snap['equity']} positions={len(snap['positions'])}")
            _sleep_until_refresh()
    finally:
        _QUOTE["stop"] = True
        _quote_api(None)
        if api is not None:
            api.logout()


# ── Windows service (NSSM), same recipe as runtime/capital_connect.run_finish ──
SERVICE = "blave-agent-president"
DEPLOYMENTS_PATH = os.path.join(STATE, "deployments.json")
INSTALL_WAIT_S = 120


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
        _log(f"deployments.json not updated: {type(e).__name__}: {e}")
        return
    if not isinstance(deps, dict):  # = runtime atomic_file.load_json_for_update: set aside, start over
        _log("deployments.json does not parse — set aside as .corrupt")
        atomic_replace(DEPLOYMENTS_PATH, DEPLOYMENTS_PATH + ".corrupt")
        deps = {}
    update(deps)
    _atomic_write(DEPLOYMENTS_PATH, deps)


def install():
    """Install (or re-point) and start the service; wait for its first snapshot.
    LocalSystem, unlike 群益: Unitrade has no Windows-identity constraint. The
    interpreter is this one — the one `pip install unitrade` went into. Exit 0
    with the snapshot's verdict printed, 2 on failure, MARKET_CLOSED_EXIT when the market is closed and
    there is no reading to carry (the service stays and logs in at the next window)."""
    import shutil
    if os.name != "nt":
        _log("install: Windows only (v1)")
        return 2
    if os.environ.get("BLAVE_AGENT_LOCAL") == "1":
        # on the user's own PC the agent runs as the user: a LocalSystem service
        # executing agent-writable files would hand it SYSTEM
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
    log = os.path.join(STATE, "president_worker.log")
    os.makedirs(STATE, exist_ok=True)
    for step in (("set", SERVICE, "Application", sys.executable),
                 ("set", SERVICE, "AppParameters", os.path.abspath(__file__)),
                 ("set", SERVICE, "AppDirectory", WORKSPACE),
                 ("set", SERVICE, "AppStdout", log),
                 ("set", SERVICE, "AppStderr", log),
                 ("set", SERVICE, "Start", "SERVICE_AUTO_START"),
                 # a failed login exits LOGIN_STOPPED_EXIT: NSSM must not restart it into another try
                 ("set", SERVICE, "AppExit", str(LOGIN_STOPPED_EXIT), "Exit"),
                 ("start", SERVICE)):
        if _nssm(*step, timeout=90) != 0:
            _log(f"install: nssm {step[0]} {step[2] if step[0] == 'set' else ''} failed")
            return 2
    _deployments(lambda d: d.setdefault("president_worker", {
        "type": "daemon", "expect_every_minutes": 5,
        "registered_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())}))
    deadline = time.time() + INSTALL_WAIT_S
    while time.time() < deadline:
        time.sleep(3)
        try:
            with open(OUT_PATH, encoding="utf-8") as f:
                snap = json.load(f)
        except (OSError, ValueError):
            continue
        if (snap.get("read_at") or 0) >= started:
            _log(f"install: service running, first snapshot ok={snap.get('ok')} "
                 f"error={snap.get('error')}")
            if snap.get("ok"):
                return 0
            return MARKET_CLOSED_EXIT if snap.get("waiting") in ("closed", "login", "account") else 2
    _log("install: service started but wrote no snapshot in time")
    return 2


def uninstall():
    if os.name != "nt":
        return 2
    _nssm("stop", SERVICE, timeout=90)
    rc = _nssm("remove", SERVICE, "confirm")
    _deployments(lambda d: d.pop("president_worker", None))
    _log(f"uninstall: nssm remove rc={rc}")
    return 0 if rc == 0 else 2


if __name__ == "__main__":
    if "--once" in sys.argv[1:]:
        sys.exit(run_plain(run_once))
    if "--install" in sys.argv[1:]:
        sys.exit(install())
    if "--uninstall" in sys.argv[1:]:
        sys.exit(uninstall())
    try:
        run_plain(main)
    except KeyboardInterrupt:  # `nssm stop` sends Ctrl-C; main's finally already logged out
        sys.exit(0)
