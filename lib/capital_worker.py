"""Capital (群益) account snapshot worker.

Runs as a persistent NSSM service under the Administrator account (password
logon) — the ONLY context where SKCOM's certificate check passes (see
references/capital-broker.md, error 602). Polls futures equity / open interest
/ securities inventory over COM and writes state/capital_account.json;
lib/account_capital.py (executed by the platform account_reader, which runs as
LocalSystem and therefore cannot touch COM itself) only reads that file.

Cadence: 60s. GetFutureRights is rate-limited (error 1019 when called too
often); 60s measured safe 2026-08-13.

The same login also feeds the live tick: a second thread owns SKQuoteLib
(lib/capital_quote) and writes state/capital_bars_TXF_1m.json. It has its own
COM apartment and message pump (measured 2026-11-06 on win-test-6: quote events
arrive there while this thread's account reads go on unchanged), never logs in
and never takes this worker down. Not started by --once.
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

import json
import re
import threading
import time
from pathlib import Path

if __package__ == "lib":  # never a same-named file elsewhere on sys.path
    from lib import capital_quote, capital_vault, president_vault
else:  # run as a script (NSSM / --once): lib/ is sys.path[0]
    import capital_quote
    import capital_vault
    import president_vault
try:
    if __package__ == "lib":  # never a same-named file elsewhere on sys.path
        from lib.winreplace import atomic_replace
    else:  # run as a script: lib/ is sys.path[0]
        from winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace

# half-updated workspace (an older president_vault.py): the component's text as it comes
_mask_id = getattr(president_vault, "mask_id", str)
run_plain = getattr(president_vault, "run_plain", lambda fn: fn())

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", r"C:\blave-agent\workspace")
OUT_PATH = os.path.join(WORKSPACE, "state", "capital_account.json")
HEARTBEAT_PATH = Path(WORKSPACE) / "state" / "heartbeat" / "capital_worker"
# lib/order_capital.py touches this after every accepted order; the sleep loop
# below early-ticks on it so a fill reaches the snapshot in seconds, not at the
# next 60s poll (fill→dashboard was ~3.5min without it, measured 2026-08-17).
# Derived from __file__ like account_capital.py's _SNAPSHOT (NOT the
# BLAVE_AGENT_WORKSPACE env var above) — producer (order_capital.py) and
# consumer (this file) are both lib/<name>.py in the same workspace, so this
# guarantees they agree on the path even if the two NSSM services
# (blaveclaw-reconciler / blave-agent-capital) ever end up with different
# environments (audit P2-2: env-or-default would silently write/read
# different files instead of erroring).
REFRESH_FLAG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "state", "capital_refresh")
POLL_S = 60
REFRESH_CHECK_S = 2
# GetFutureRights/GetOpenInterest/GetRealBalanceReport are rate-limited (1019
# SK_ERROR_QUERY_IN_PROCESSING); manual/broker measured 60s safe, not this
# floor (audit P1 — no burst test at 10s). A hit is handled by
# QueryInProgress below (skip the tick, keep the last good snapshot) rather
# than assumed impossible, so the floor being untested is no longer a
# correctness risk — only extra broker-side query traffic.
MIN_TICK_SPACING_S = 10
EVENT_TIMEOUT_S = 15
# Copy of lib/order_capital.CAPITAL_FUT_RE: this file runs as a bare script
# (lib/ is sys.path[0], and order_capital does `from lib import guard`), so it
# can't import it. tests/check_capital_option_rows.py asserts the two match.
_CAPITAL_FUT_RE = re.compile(r"^(MTX|TX|TM)(\d{2})(0[1-9]|1[0-2])$")
# GetOpenInterest 買賣別: B/S live-observed; "0" was already accepted as buy, so
# its order-struct pair "1" (which the old fallthrough read as sell) is kept.
_OI_SIDES = {"B": "buy", "S": "sell", "0": "buy", "1": "sell"}

# COM is Windows-only; deferred to main() so the module still imports for
# structure checks on non-Windows machines (comtypes fails to import there).
comtypes = None
pythoncom = None
sk = None


def _init_com():
    global comtypes, pythoncom, sk
    import comtypes as _comtypes
    import comtypes.client
    import pythoncom as _pythoncom

    _comtypes.client.GetModule(capital_vault.skcom_dll())
    import comtypes.gen.SKCOMLib as _sk

    comtypes, pythoncom, sk = _comtypes, _pythoncom, _sk


def _log(msg):
    print(f"[capital_worker] {_mask_id(msg)}", flush=True)


def _parse_env():
    env = {}
    with open(os.path.join(WORKSPACE, ".env")) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip("'\"")
    return env


def _read_env():
    try:
        return _parse_env()
    except OSError as e:
        _write_snapshot({"ok": False, "error": f".env unreadable: {e}"})
        time.sleep(30)  # don't hot-loop through NSSM restarts
        sys.exit(1)


def _write_snapshot(payload):
    payload["read_at"] = int(time.time())
    if payload.get("error"):
        payload["error"] = _mask_id(payload["error"])
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(payload, f)
    atomic_replace(tmp, OUT_PATH)


class QueryInProgress(RuntimeError):
    """SKCOM 1019 SK_ERROR_QUERY_IN_PROCESSING — transient rate-limit, not a
    real failure. Raised instead of a plain RuntimeError so the main loop can
    skip this tick (keep the last good snapshot on disk) instead of writing
    an error snapshot over it and tearing down the COM session."""


class Events:
    """Shared event buffers; cleared before each query."""

    futures_accounts = []
    stock_accounts = []
    rights_rows = []
    rights_done = False
    balance_rows = []
    balance_done = False
    oi_rows = []
    oi_done = False

    def OnReplyMessage(self, bstrUserID, bstrMessages):
        return -1

    def OnAccount(self, bstrLogInID, bstrAccountData):
        f = bstrAccountData.split(",")
        acct = f[1] + f[3]
        if f[0] == "TF":
            Events.futures_accounts.append(acct)
        elif f[0] == "TS":
            Events.stock_accounts.append(acct)

    def OnFutureRights(self, bstrData):
        if bstrData.startswith("##"):
            Events.rights_done = True
        else:
            Events.rights_rows.append(bstrData)

    def OnRealBalanceReport(self, bstrData):
        if bstrData.startswith("##"):
            Events.balance_done = True
        else:
            Events.balance_rows.append(bstrData)

    def OnOpenInterest(self, bstrData):
        if bstrData.startswith("##"):
            Events.oi_done = True
        else:
            Events.oi_rows.append(bstrData)


def _pump_until(cond, timeout=EVENT_TIMEOUT_S):
    deadline = time.time() + timeout
    while not cond() and time.time() < deadline:
        pythoncom.PumpWaitingMessages()
        time.sleep(0.05)
    return cond()


QUERY_TIMEOUT = "timeout"  # the error snapshot's `code` for a reply that never came (lib/account_capital.classify)


class QueryFailed(RuntimeError):
    """A query refused with an SKCOM return code, or its reply never arrived (code QUERY_TIMEOUT).
    The code goes into the error snapshot so lib/account_capital.classify can tell a lost link
    from a real fault."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def _check_query_code(code, call_name):
    if code == 1019:
        raise QueryInProgress(f"{call_name} code=1019 (rate-limited, transient)")
    if code != 0:
        raise QueryFailed(f"{call_name} code={code}", code)


def query_rights(order, login_id, tf_acct):
    """First OnFutureRights row = base currency. Field table: capital-broker.md
    Step 6c (manual V2.13.59 §4-2-i). 權益數 = idx 6, 幣別 = idx 25."""
    Events.rights_rows, Events.rights_done = [], False
    code = order.GetFutureRights(login_id, tf_acct, 1)
    _check_query_code(code, "GetFutureRights")
    if not _pump_until(lambda: Events.rights_done):
        raise QueryFailed("GetFutureRights: no ## terminator within timeout", QUERY_TIMEOUT)
    if not Events.rights_rows:
        raise RuntimeError("GetFutureRights: terminator without data rows")
    f = Events.rights_rows[0].split(",")
    currency = f[25].strip()
    return {
        "equity": float(f[6]),
        "available": float(f[31]) if f[31] else None,
        "currency": "TWD" if currency == "NTD" else currency,
    }


def query_open_interest(order, login_id, tf_acct):
    """Rows: 市場別,帳號,商品,買賣別,未平倉部位,當沖未平倉,平均成本,一點價值,
    單口手續費,交易稅,LOGIN_ID. Empty account → single '001,查無資料,帳號' row.
    Ends with a '##' terminator row like the other reports (observed live
    2026-08-13 — comma-padded)."""
    Events.oi_rows, Events.oi_done = [], False
    code = order.GetOpenInterest(login_id, tf_acct)
    _check_query_code(code, "GetOpenInterest")
    if not _pump_until(lambda: Events.oi_done):
        raise QueryFailed("GetOpenInterest: no ## terminator within timeout", QUERY_TIMEOUT)
    positions = []
    for row in Events.oi_rows:
        f = [x.strip() for x in row.split(",")]
        if f[0] == "001":  # 查無資料
            continue
        if f[0] != "TF":
            # Only TF is documented/seen live. Options likely also carry TF —
            # consumers filter those by contract format, not here, so the
            # dashboard still shows them. A futures code under another market
            # code must not be dropped: an empty book re-enters a full position
            # on top of the real one, so fail the whole query (ok:false →
            # reconciler raises → autohalt). Market + symbol only: the row has PII.
            sym = f[2] if len(f) > 2 else ""
            if _CAPITAL_FUT_RE.match(sym.upper()):
                raise RuntimeError(f"GetOpenInterest: futures code {sym!r} under "
                                   f"market {f[0]!r}, expected TF")
            _log(f"GetOpenInterest: skipped non-TF row market={f[0]!r} symbol={sym!r}")
            continue
        # Parsed fields only — the trailing LOGIN_ID is the user's national ID;
        # never persist the raw row (PII in a file that may be shipped later).
        # Lots not notional: conversion needs a mark price; the reconciler for
        # TW futures is hand-wired, so display keeps lots. Field meanings
        # unverified against live data until the first real fill.
        # 買賣別 is a LETTER — live row 2026-08-14: "TF,acct,TM2608,B,1,0,46138.0000,..."
        # ("B"/"S", not the 0/1 the order structs use). Anything else fails the
        # query: defaulting to sell would read an unknown long as short.
        raw_side = f[3] if len(f) > 3 else ""
        side = _OI_SIDES.get(raw_side)
        if side is None:
            raise RuntimeError(f"GetOpenInterest: unknown 買賣別 {raw_side!r} for "
                               f"{f[2] if len(f) > 2 else ''!r}, expected B/S")
        positions.append({
            "symbol": f[2],
            "side": side,
            "lots": float(f[4]) if f[4] else 0.0,
            "avg_cost": float(f[6]) if len(f) > 6 and f[6] else None,
        })
    return positions


def query_balance(order, login_id, ts_acct):
    """Securities inventory rows (capital-broker.md Step 6b): 股票代號 idx 0,
    即時庫存 idx 14."""
    Events.balance_rows, Events.balance_done = [], False
    code = order.GetRealBalanceReport(login_id, ts_acct)
    _check_query_code(code, "GetRealBalanceReport")
    if not _pump_until(lambda: Events.balance_done):
        raise QueryFailed("GetRealBalanceReport: no ## terminator within timeout", QUERY_TIMEOUT)
    # Aggregate per ticker — one row per 庫存種類 (集保/融資/融券) otherwise
    # shows the same stock as duplicate lines.
    shares_by_asset = {}
    for row in Events.balance_rows:
        f = row.split(",")
        shares = float(f[14]) if len(f) > 14 and f[14] else 0.0
        if shares:
            shares_by_asset[f[0]] = shares_by_asset.get(f[0], 0.0) + shares
    return [
        {"asset": a, "amount": s, "usdt_value": None, "wallet": "securities"}
        for a, s in sorted(shares_by_asset.items())
    ]


class ProbeError(RuntimeError):
    """A connect step failed with a Capital return code — carries the stage
    name so --once can report WHERE it broke (login/cert/accounts) without the
    daemon's _write_snapshot + sys.exit side effects, and the code itself so
    the connect flow maps it to a state without parsing the message.
    `answer`: the code as 群益's own answer, None when a block nobody could read stands in for one."""

    def __init__(self, stage, message, code=None, unread=False):
        super().__init__(message)
        self.stage = stage
        self.code = code
        self.answer = None if unread else code


def _refuse_if_blocked(login_id, password, consume_retry=False):
    """Before any COM object exists: no login with credentials 群益 already
    answered 300/307 to (NSSM restarts this worker forever). Only the probe
    (--once) may take the single post-unlock retry the runtime grants.
    A block file that is broken is stage "env" (the credentials are to be entered again), one that
    could not be read this time stage "read"."""
    blocked, unread = capital_vault.login_block(login_id, password, consume_retry)
    if unread:
        raise ProbeError("env" if unread == "broken" else "read",
                         f"login not attempted: the login-stop record is there, not usable ({unread})", blocked, unread=True)
    if blocked:
        raise ProbeError("login", f"login not attempted: code={blocked} for these credentials — "
                                  "re-enter the trading password", blocked)


LOGIN_STOPPED_EXIT = 3  # = runtime/capital_local.LOGIN_STOPPED_EXIT (desktop only)
BACKOFF_PATH = os.path.join(WORKSPACE, "state", "capital_worker_backoff.json")
BACKOFF_MAX_S = 300


def _backoff_s(failed_before):
    """30s, 60s, 120s, 240s, then 300s: a broker outage must not become a
    re-login every 30s for hours, nor a 30-min wait after the network is back
    (no snapshot → the reconciler sends no 群益 order)."""
    return min(30 * 2 ** max(failed_before, 0), BACKOFF_MAX_S)


def _fail_and_exit(payload):
    try:
        with open(BACKOFF_PATH, encoding="utf-8") as f:
            n = int(json.load(f).get("failures", 0))
    except (OSError, ValueError, AttributeError, TypeError):
        n = 0
    try:
        os.makedirs(os.path.dirname(BACKOFF_PATH), exist_ok=True)
        with open(BACKOFF_PATH, "w", encoding="utf-8") as f:
            json.dump({"failures": n + 1}, f)
    except OSError:
        pass
    _write_snapshot(payload)
    time.sleep(_backoff_s(n))
    # the backoff reaches 300 s = account_capital's stale limit: without a fresh stamp the
    # restart's login lands on a "stale" read, which the reconciler counts toward HALT
    _write_snapshot(payload)
    sys.exit(1)  # NSSM restarts us with a fresh COM session


def _login(env, auto=False, consume_retry=False):
    """_connect in this machine's one login turn → (login_id, when it began, _connect's answer). The
    credentials and their block are read inside the turn: after a wait both may have changed."""
    try:
        with capital_vault.login_turn() as answered:
            began = time.time()
            try:
                login_id, password = capital_vault.resolve(env)
            except RuntimeError as e:
                raise ProbeError("env", str(e)) from None
            if not login_id or not password:
                raise ProbeError("env", "the 群益 credentials were removed while this login waited")
            _refuse_if_blocked(login_id, password, consume_retry)
            return login_id, began, _connect(login_id, password, auto=auto, answered=answered)
    except capital_vault.LoginBusy as e:
        raise ProbeError("login", str(e)) from None


def _connect(login_id, password, auto=False, answered=lambda: None):
    """Login -> SKOrderLib init -> ReadCertByID -> GetUserAccount, the exact
    order that works (see 602/2017 notes). Returns (center, order, tf, ts,
    handles) on success; raises ProbeError(stage, msg) on any Capital return
    code. Handles are returned so the caller keeps the event sinks alive —
    dropping them GCs the connection point and breaks the session.
    `answered` is called once 群益's answer to the password is recorded."""
    center = comtypes.client.CreateObject(sk.SKCenterLib, interface=sk.ISKCenterLib)
    reply = comtypes.client.CreateObject(sk.SKReplyLib, interface=sk.ISKReplyLib)
    order = comtypes.client.CreateObject(sk.SKOrderLib, interface=sk.ISKOrderLib)
    handler = Events()
    reply_h = comtypes.client.GetEvents(reply, handler)
    order_h = comtypes.client.GetEvents(order, handler)

    capital_vault.set_log_path(center)
    code = center.SKCenterLib_Login(login_id, password)
    capital_vault.record_login(login_id, password, code, auto=auto)
    answered()
    if code not in (0, 2003):
        raise ProbeError("login", f"login failed code={code} {center.SKCenterLib_GetReturnCodeMessage(code)}",
                         code)
    _log(f"login ok ({code})")

    if (rc := order.SKOrderLib_Initialize()) != 0:
        raise ProbeError("init", f"SKOrderLib_Initialize code={rc}", rc)
    if (rc := order.ReadCertByID(login_id)) != 0:
        raise ProbeError("cert", f"ReadCertByID code={rc} (cert/identity issue — see 602 notes)", rc)

    Events.futures_accounts, Events.stock_accounts = [], []
    if (rc := order.GetUserAccount()) != 0:
        raise ProbeError("accounts", f"GetUserAccount code={rc}", rc)
    # One OnAccount event fires per account — the first arrival proves nothing
    # about the OTHER market's account. Keep pumping a grace window after the
    # first event or a late TS/TF row is silently dropped for the whole
    # process lifetime (audit P1-2).
    _pump_until(lambda: bool(Events.futures_accounts or Events.stock_accounts))
    grace = time.time() + 2
    while time.time() < grace:
        pythoncom.PumpWaitingMessages()
        time.sleep(0.05)
    tf = Events.futures_accounts[0] if Events.futures_accounts else None
    ts = Events.stock_accounts[0] if Events.stock_accounts else None
    _log(f"accounts TF={tf} TS={ts}")
    if not tf and not ts:
        raise ProbeError("accounts", "GetUserAccount returned no TF/TS accounts")
    return center, order, tf, ts, (reply_h, order_h)


def _tick_snapshot(order, login_id, tf, ts):
    """One equity/position/holding read. May raise QueryInProgress (rate-limit)."""
    # equity None = securities-only account (no TF) — written explicitly
    # so lib/account_capital.py can raise a READABLE error instead of
    # KeyError (audit P1-1). Securities valuation is a known gap.
    # query_started_at, not read_at, is what the reconciler compares with its
    # last order: a read begun before the order and written after it still
    # shows the old open interest
    snap = {"ok": True, "error": None, "positions": [], "holdings": [],
            "equity": None, "currency": "TWD", "accounts": None,
            "available": None, "query_started_at": time.time()}
    if tf:
        rights = query_rights(order, login_id, tf)
        snap["equity"] = rights["equity"]
        snap["currency"] = rights["currency"]
        snap["accounts"] = {"futures": rights["equity"]}
        snap["available"] = rights["available"]
        snap["positions"] = query_open_interest(order, login_id, tf)
    if ts:
        snap["holdings"] = query_balance(order, login_id, ts)
    return snap


def run_once():
    """One-shot read-only probe for onboarding (lib/capital_probe.ps1 wraps this
    in the schtasks Administrator vehicle). Logs in, reads accounts + one tick,
    writes state/capital_probe.json, exits 0/2. Does NOT touch the daemon's
    capital_account.json or heartbeat — safe to run alongside the live worker."""
    _init_com()
    # Parse .env directly (NOT _read_env): _read_env's failure path writes the
    # DAEMON snapshot capital_account.json and exit(1), which would break the
    # probe contract (must only touch capital_probe.json, only exit 0/2).
    try:
        env = _parse_env()
    except OSError as e:
        _write_probe({"ok": False, "stage": "env" if isinstance(e, FileNotFoundError) else "read",
                      "error": f".env unreadable: {e}"})
        sys.exit(2)
    try:
        login_id, password = capital_vault.resolve(env)
    except RuntimeError as e:
        _write_probe({"ok": False, "stage": "env", "error": str(e)})
        sys.exit(2)
    if not login_id or not password:
        _write_probe({"ok": False, "stage": "env", "error": "capital_api_key/capital_password missing in .env"})
        sys.exit(2)
    try:
        login_id, began, (_center, order, tf, ts, _handles) = _login(env, consume_retry=True)
        snap = _tick_snapshot(order, login_id, tf, ts)
        capital_vault.login_up(began, "probe")
        _write_probe({"ok": True, "stage": "done", "error": None,
                      "login_code": 0, "accounts": {"futures": tf, "securities": ts},
                      "equity": snap["equity"], "available": snap["available"],
                      "currency": snap["currency"],
                      "positions": snap["positions"], "holdings": snap["holdings"]})
        _log("probe ok")
        sys.exit(0)
    except ProbeError as e:
        _write_probe({"ok": False, "stage": e.stage, "code": e.answer, "error": str(e)})
        _log(f"probe failed at {e.stage}: {e}")
        sys.exit(2)
    except Exception as e:
        _write_probe({"ok": False, "stage": "tick", "error": f"{type(e).__name__}: {e}"})
        _log(f"probe failed: {e}")
        sys.exit(2)


def main():
    _init_com()
    env = _read_env()
    try:
        login_id, password = capital_vault.resolve(env)
    except RuntimeError as e:
        _write_snapshot({"ok": False, "error": str(e)})
        time.sleep(30)  # don't hot-loop through NSSM restarts
        sys.exit(1)
    if not login_id or not password:
        _write_snapshot({"ok": False, "error": "capital_api_key/capital_password missing in .env"})
        sys.exit(1)

    try:
        login_id, began, (_center, order, tf, ts, _handles) = _login(env, auto=True)
    except ProbeError as e:
        if os.environ.get("BLAVE_AGENT_LOCAL") == "1" and e.code in capital_vault.BLOCK_CODES:
            # desktop (runtime/capital_local._LocalWorker): stay stopped instead of a backoff
            # restart; the app shows why and only the user's press logs in again
            _write_snapshot({"ok": False, "error": str(e)})
            sys.exit(LOGIN_STOPPED_EXIT)
        _fail_and_exit({"ok": False, "error": str(e), "code": e.answer})
    try:
        os.remove(BACKOFF_PATH)
    except OSError:
        pass
    threading.Thread(target=_quote_thread, daemon=True, name="capital-quote").start()

    up = False
    while True:
        # heartbeat for manager/healthcheck.py — a stale file means this daemon died
        HEARTBEAT_PATH.parent.mkdir(parents=True, exist_ok=True)
        HEARTBEAT_PATH.touch()

        try:
            snap = _tick_snapshot(order, login_id, tf, ts)
            _write_snapshot(snap)
            up = up or capital_vault.login_up(began, "worker")
            _log(f"snapshot ok equity={snap.get('equity')} {snap.get('currency')} "
                 f"pos={len(snap['positions'])} hold={len(snap['holdings'])}")
        except QueryInProgress as e:
            # Transient rate-limit — the early-tick path (audit P1) can bunch
            # queries closer than the 60s cadence the manual measured safe.
            # Skip this tick WITHOUT touching the snapshot: the last good one
            # (written by a prior tick) stays on disk and stays correct, and
            # we don't tear down the COM session over a retry-worthy blip.
            _log(f"tick skipped (rate-limited): {e}")
        except Exception as e:
            _log(f"tick failed: {e}")
            _fail_and_exit({"ok": False, "error": f"{type(e).__name__}: {e}", "code": getattr(e, "code", None)})

        _sleep_until_refresh()


def _quote_thread():
    """lib/capital_quote on its own STA; anything it raises stays here."""
    try:
        pythoncom.CoInitialize()
        capital_quote.run(lambda: comtypes.client.CreateObject(sk.SKQuoteLib, interface=sk.ISKQuoteLib),
                          comtypes.client.GetEvents, pythoncom.PumpWaitingMessages, log=_log)
    except Exception as e:  # noqa: BLE001 — the live tick falls back to Blave; the account reads go on
        _log(f"quote thread stopped: {type(e).__name__}: {str(e)[:160]}")


def _sleep_until_refresh():
    """Sleep up to POLL_S in small slices, early-ticking when an order just
    went out (REFRESH_FLAG touched by lib/order_capital) so fills hit the
    snapshot fast. MIN_TICK_SPACING_S keeps a floor under back-to-back orders,
    and the tick waits until ORDER_SETTLE_S after the flag's last touch: the
    reconciler does not trust a read that started sooner, so an earlier tick
    would only push the next usable read to the 60 s poll. The flag stays put
    until consumed."""
    slept = 0
    while slept < POLL_S:
        time.sleep(REFRESH_CHECK_S)
        slept += REFRESH_CHECK_S
        try:
            touched = os.path.getmtime(REFRESH_FLAG)
        except OSError:
            continue
        if slept >= MIN_TICK_SPACING_S and time.time() >= touched + capital_vault.ORDER_SETTLE_S:
            try:
                os.remove(REFRESH_FLAG)
            except OSError:
                pass
            _log("refresh flag -> early tick")  # ASCII only: log rides cp950 console redirects
            return


PROBE_PATH = os.path.join(WORKSPACE, "state", "capital_probe.json")


def _write_probe(payload):
    payload["read_at"] = int(time.time())
    if payload.get("error"):
        payload["error"] = _mask_id(payload["error"])
    os.makedirs(os.path.dirname(PROBE_PATH), exist_ok=True)
    tmp = PROBE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(payload, f)
    atomic_replace(tmp, PROBE_PATH)


if __name__ == "__main__":
    if "--once" in sys.argv[1:]:
        run_plain(run_once)
    else:
        run_plain(main)
