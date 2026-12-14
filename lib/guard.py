"""
Trading guard: filesystem kill switch + append-only order audit log.

Why this exists: most safety rules in AGENTS.md (verify-then-report) run
through the model following instructions; the iteration brakes are counted in
lib/iterate.py, which prevents misuse but is not a sandbox. This is the one
money brake that does NOT depend on the model: if the file state/HALT exists, no order leaves this
machine, regardless of what the agent believes it is doing.
lib/order_*.py enforces it inside the transport layer, so every path that
uses the lib — strategies, reconciler, TWAP slices, ad-hoc scripts — is
covered without any caller opting in.

HALT semantics — a full freeze (Wei 2026-10-17, 0.1.27):
- Blocked while halted: every order — entries, reduces and closes, a flip's
  close leg, protective SL/TP. The reconciler sends nothing; a strategy's
  exit waits for 啟動下單 like its entry does. Orders already resting on the
  exchange are the exchange's and are left alone.
- Still allowed: cancels and leverage changes (they open and close nothing;
  an execution being stopped must still pull its own resting order).
- The one way to close under HALT is an explicit user close: manager/flatten.py
  (the 暫停並關閉部位 button) and manager/close_symbol.py hold the close pass
  (grant_halt_closes), and a close-all leg the reconciler finishes for flatten
  (paper TW stocks after hours) runs inside halt_close_pass. Reduces only — plus
  the one armed netted restore, which gives the user back what the bot netted.
- The file's EXISTENCE is authoritative. Its JSON content ({ts, reason,
  source}) is attribution only — a malformed or hand-touched HALT file still
  halts (fail-closed).

Who trips it: the user (e.g. "全部停止" → agent runs trip_halt), a safety
check that finds the book or the account in doubt (reconciler, execute,
portfolio, settings), or anyone creating state/HALT by hand. Every one of
those wants nothing to move: a close sized off a book in doubt is itself an
order in doubt. Only the user clears it, by pressing 啟動下單 — the agent never
clears a halt, not even when the user asks it to.
The one exception (Wei 2026-12-15): release_self_ordering_halt, for the user's
own order program, which refuses whenever anything of Blave's could trade.

Audit log: state/audit.jsonl — one JSON line per order attempt, outcome,
halt denial, and halt change, fsynced per line so it survives a crash.
audit() never raises: a protective order must not fail because the audit
disk write did (errors are logged and swallowed — the one sanctioned
exception to the no-silent-failure rule, and only for the LOG write).
"""

import atexit
import json
import logging
import os
import re
import sys
import threading
import time
try:
    from lib.winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace
try:
    from lib.winreplace import load_json
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)
from datetime import datetime, timezone

try:
    from lib.accounts import p
except ImportError:  # half-updated workspace (lib/accounts.py not landed): the same path rule
    def p(path, account=None):
        account = account if account is not None else os.environ.get("BLAVE_ACCOUNT")
        if not account or not re.match(r"^[a-z0-9]{2,20}__a[0-9]{1,3}$", str(account)):
            return path
        head, _, rest = str(path).partition("/")
        return f"{head}/accounts/{account}/{rest}"

HALT_PATH = "state/HALT"
AUDIT_PATH = "state/audit.jsonl"
ACCOUNTS_LIST_PATH = "manager/accounts.json"

# In-memory halt flag (2026-08-20 audit): trip_halt's own file write can fail
# under exactly the condition that most needs a halt — a full disk (measured
# on the fleet) fails the orders.jsonl append AND the HALT write in the same
# breath, and without this flag the reconcile loop keeps re-buying the fill
# its ledger never recorded, every round, unbounded. The flag halts THIS
# process even when the file can't land; the file remains authoritative for
# every other process and across restarts. Never cleared except by
# clear_halt — same one-way semantics as the file.
_halt_flag = False


class Halted(Exception):
    """Raised instead of sending an order while state/HALT exists (or the
    restart stop / an account hold refuses it)."""


def _now():
    return datetime.now(timezone.utc).isoformat()


# Two layers on a machine with several exchange accounts (spec multi-account-per-host v3 §5.4):
# state/HALT stops every account; state/accounts/<id>/HALT (the legacy account's too) stops one. A
# process started for one account (BLAVE_ACCOUNT) is halted by either, and its own automatic pauses
# trip its account's file. A machine with one account trips and reads state/HALT only, as before.
def account_halt_path(account):
    return f"state/accounts/{account}/HALT"


def _process_account():
    return os.environ.get("BLAVE_ACCOUNT") or None


def account_halted(account):
    return bool(account) and os.path.exists(account_halt_path(account))


def halted():
    return _halt_flag or os.path.exists(HALT_PATH) or account_halted(_process_account())


def halt_file():
    """The HALT this process trips: its account's on a machine with several accounts, else state/HALT.
    Without lib/accounts.py (half-updated workspace) an account process still trips its own."""
    account = _process_account()
    if not account:
        return HALT_PATH
    try:
        from lib import accounts
    except ImportError:
        return account_halt_path(account)
    return account_halt_path(account) if accounts.multi_account() else HALT_PATH


# ── netted restore: the one non-reduce order a close pass lets through ─────
# On a one-way account the bot's entry may have been netted into the user's
# opposite position (lib.venue_wiring._netted_exit). Undoing it is a plain,
# non-reduce order of at most the recorded netted quantity — the only way to
# give the user their position back. A flatten under HALT must not leave the
# user's position at the bot's size, so the caller opens this pass for THAT order: this thread
# only, one order only, and only the symbol, direction and at most the quantity
# it names. Each order lib's place_market_order offers its own order
# (arm_restore) before sending; entry_blocked() lets through only an armed
# pass, and spends it. Audited. The machine-restart stop still blocks it:
# after a reboot nothing trades.
_restore = threading.local()


def _canon_symbol(symbol):
    return str(symbol or "").upper().replace("-", "").replace("_", "").replace("/", "")


class netted_restore:
    def __init__(self, symbol, direction, qty, source):
        self.fields = {"symbol": symbol, "direction": direction, "qty": float(qty),
                       "source": source}

    def __enter__(self):
        _restore.pass_ = {**self.fields, "armed": False, "spent": False}
        audit("netted_restore", **self.fields)
        return self

    def __exit__(self, *exc):
        _restore.pass_ = None
        return False


def arm_restore(symbol, direction, qty, reduce_only=False):
    """An order lib's place_market_order, about to send (symbol, direction =
    the position it builds, qty in the caller's units): arms this thread's open
    pass when the order is exactly the restore it was opened for."""
    p = getattr(_restore, "pass_", None)
    if not p or p["spent"] or reduce_only:
        return
    if (_canon_symbol(symbol) == _canon_symbol(p["symbol"]) and direction == p["direction"]
            and 0 < float(qty) <= p["qty"] * (1 + 1e-9) + 1e-12):
        p["armed"] = True


def entry_blocked():
    """HALT blocks an entry order — except the one armed netted restore (which
    check_restart_stop lets this far only inside a close pass)."""
    if not halted():
        return False
    p = getattr(_restore, "pass_", None)
    if p and p["armed"] and not p["spent"]:
        p["armed"], p["spent"] = False, True
        return False
    return True


# ── machine-restart stop (Wei 2026-09-22) ────────────────────────────────────
# Written by the runtime when the machine rebooted while trading
# (runtime/command_listener.RESTART_STOP_PATH — same file; the runtime ships on
# its own channel, so the string is repeated there and a check pins them equal),
# removed only by the user's 啟動下單. Unlike HALT it blocks EVERY order —
# entries, closes, reduces, SL/TP — from every caller that uses lib/order_*
# (reconciler, TWAP/chase slices, Type B strategies, ad-hoc scripts): after a
# reboot nothing trades until the user says so. Cancels and leverage changes
# still pass: neither opens nor closes anything, and a cancel only lowers risk.
RESTART_STOP_PATH = "state/reconciler_stopped.json"
# cancel/leverage change nothing held; "reset" = order_paper.reset_account, the
# user wiping their simulated book — not an order.
_RESTART_PASS = frozenset({"cancel", "cancel_all", "leverage", "reset"})

# The one exception (Wei 2026-09-22): the user's own close_all (the web's 暫停並關閉部位) still closes while
# the machine stays stopped. command_listener._cmd_close_all writes this pass
# right before launching manager/flatten.py; flatten claims it (claim_close_all_pass),
# which lets THAT process's reduce orders through — nothing else, no entry, no
# SL/TP. The one other process: lib/sinopac_worker.py sends flatten's 永豐 futures
# closes, and honours the pass for a reduce whose request says flatten held it
# (close_all_relay). Strategies and the reconciler never hold it.
CLOSE_ALL_PASS_PATH = "state/close_all_pass.json"
CLOSE_ALL_PASS_TTL_S = 120
_close_all_granted = False
_close_all_pass_ts = None   # the claimed pass's own stamp: the one flatten hands each account (relay)
_close_all_relay_local = threading.local()


def restart_stopped():
    return os.path.exists(RESTART_STOP_PATH)


def claim_close_all_pass():
    """manager/flatten.py only (tests/check_restart_stop_order_gate.py enumerates
    every caller). True = this process may close positions during a restart stop.
    The rename is atomic, so exactly one process consumes a pass; a pass older
    than CLOSE_ALL_PASS_TTL_S is void. Code running as this user could forge the
    file — but it could equally delete RESTART_STOP_PATH, so the pass adds no
    power it did not already have, and it is reachable through no argument,
    environment variable or public lib path (the 永豐 worker's request field is
    a file the same user writes: the same argument)."""
    global _close_all_granted, _close_all_pass_ts
    path = _close_all_pass_path()
    claimed = f"{path}.{os.getpid()}"
    try:
        os.rename(path, claimed)
    except OSError:
        return False
    try:
        with open(claimed) as f:
            ts = json.load(f).get("ts")
        ok = isinstance(ts, (int, float)) and 0 <= time.time() - ts <= CLOSE_ALL_PASS_TTL_S
    except (OSError, ValueError, AttributeError):
        ok = False
    finally:
        try:
            os.remove(claimed)
        except OSError:
            pass
    if ok:
        _close_all_granted, _close_all_pass_ts = True, ts
    audit("close_all_pass_claimed" if ok else "close_all_pass_void",
          **({"account": _process_account()} if path != CLOSE_ALL_PASS_PATH else {}))
    return ok


# Several exchange accounts (spec multi-account-per-host v3 §5.6): one flatten for the whole machine
# claims the pass above, then hands each account's flatten its own one-time copy — same stamp, same
# TTL, claimed by that process the same way (claim_close_all_pass, its account's file). Only a process
# that has just claimed the machine's pass can write one; nothing else reaches these files.
def _close_all_pass_path():
    account = _process_account()
    if not account:
        return CLOSE_ALL_PASS_PATH
    try:
        from lib import accounts
        several = accounts.multi_account()
    except ImportError:
        several = True
    return f"state/accounts/{account}/close_all_pass.json" if several else CLOSE_ALL_PASS_PATH


def relay_close_all_pass(account_ids):
    """manager/flatten.py's machine-wide run, right after its claim_close_all_pass(): one pass per
    account. Returns the ids written; none without a claimed machine pass in this process."""
    if not _close_all_granted or _close_all_pass_ts is None or _process_account():
        return []
    done = []
    for account in account_ids:
        if not re.match(r"^[a-z0-9]{2,20}(__a[0-9]{1,3})?$", str(account)):
            continue
        path = f"state/accounts/{account}/close_all_pass.json"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = f"{path}.{os.getpid()}.tmp"
            with open(tmp, "w") as f:
                json.dump({"ts": _close_all_pass_ts}, f)
            atomic_replace(tmp, path)
            done.append(account)
        except OSError as e:
            logging.error(f"guard: close-all pass for {account} not written: {e}")
    audit("close_all_pass_relayed", accounts=done)
    return done


def close_all_granted():
    """This process claimed the user's close-all pass (manager/flatten.py). lib/order_sinopac puts it
    in the request, so the futures worker that sends the close honours it (close_all_relay)."""
    return _close_all_granted


class close_all_relay:
    """lib/sinopac_worker.py only (tests/check_halt_freeze.py pins the call): one reduce whose
    requester held the close-all pass passes the restart stop on this thread inside the block.
    Same trust argument as claim_close_all_pass; nothing but a reduce, and only inside the block."""

    def __init__(self, symbol, source):
        self.symbol, self.source = symbol, source

    def __enter__(self):
        _close_all_relay_local.on = True
        return self

    def __exit__(self, *exc):
        _close_all_relay_local.on = False
        return False


# The id Blave's own orders carry: "rc" + a UTC timestamp to the microsecond (lib.venue_wiring._cid,
# the order libs' _cid), at the end of the venue's client id — a broker prefix may come before it
# (Binance x-52DDFAFN, Gate.io t-). A venue that adds no prefix matches it whole (fullmatch).
OWN_CID_RE = re.compile(r"rc\d{18}$")


def _order_label(fields):
    return (fields.get('symbol') or fields.get('instId') or fields.get('contract')
            or fields.get('currency_pair') or '?')


def check_restart_stop(intent, fields=None):
    """Every order-lib gate calls this before its own HALT check: raises Halted
    for any order intent while the restart record exists, and — the HALT
    freeze — while state/HALT exists. `fields` = the audit dict."""
    fields = fields or {}
    # every mutating request in an agent turn, cancels / leverage included: a busy answer to a script's first
    # step (cancel the old stop, then place the new one) must leave nothing changed, so "Nothing was sent" holds
    _turn_money_lock(0)   # no waiting here (see TURN_MONEY_LOCK)
    if intent in _RESTART_PASS:
        return
    if restart_stopped():
        granted = _close_all_granted or getattr(_close_all_relay_local, "on", False)
        if not (granted and intent == "reduce"):
            audit("order_denied_restart", **{**fields, "intent": intent})
            raise Halted(
                f"the machine restarted and trading is stopped until the user presses "
                f"啟動下單 — {intent} order for {_order_label(fields)} "
                f"refused before reaching the venue (closes included). Never remove "
                f"{RESTART_STOP_PATH} yourself.")
        audit("order_allowed_close_all", **{**fields, "intent": intent})
    _check_halt_freeze(intent, fields)


# ── HALT close pass: the user's explicit close while trading is paused ───────
# Process-wide for a process that exists only to close (manager/flatten.py,
# manager/close_symbol.py — tests/check_halt_freeze.py enumerates the callers);
# thread-local in lib/sinopac_worker.py for one reduce whose requester held it
# (the request carries it, lib/order_sinopac._submit_futures). Same
# trust argument as claim_close_all_pass: code running as this user could just
# as well delete state/HALT, so the pass adds no power — it keeps the freeze
# from being bypassed by accident, not by intent.
_halt_closes_granted = False
_halt_close_local = threading.local()


def grant_halt_closes(source):
    """manager/flatten.py and manager/close_symbol.py only: this process may
    send reduce orders (and flatten's armed netted restore) under HALT."""
    global _halt_closes_granted
    _halt_closes_granted = True
    audit("halt_close_pass_granted", source=source)


class halt_close_pass:
    """lib/sinopac_worker.py only: one relayed reduce whose requester held the
    pass — reduces pass HALT on this thread inside the block."""

    def __init__(self, symbol, source):
        self.symbol, self.source = symbol, source

    def __enter__(self):
        _halt_close_local.on = True
        return self

    def __exit__(self, *exc):
        _halt_close_local.on = False
        return False


def halt_closes_allowed():
    return _halt_closes_granted or getattr(_halt_close_local, "on", False)


_FREEZE_BLOCKS = frozenset(("entry", "reduce", "protective"))


def _check_halt_freeze(intent, fields):
    if intent not in _FREEZE_BLOCKS or not halted():
        return
    if halt_closes_allowed() and intent in ("reduce", "entry"):
        # entry goes on to the lib's entry_blocked(): only an armed netted restore passes
        if intent == "reduce":
            audit("order_allowed_halt_close", **{**fields, "intent": intent})
        return
    audit("order_denied_halt", **{**fields, "intent": intent})
    raise Halted(
        f"{halt_on_file()} is set ({halt_info()}) — trading is paused: no order of any kind "
        f"(entries, closes, SL/TP) is sent until the user presses 啟動下單. "
        f"{intent} order for {_order_label(fields)} refused before reaching the venue. "
        f"Closing while paused is the user's explicit close (暫停並關閉部位, or "
        f"closing that one symbol). Only the user resumes trading "
        f"(啟動下單 on the 自動下單 page); never clear the halt for them.")


def protection_halted_text(symbol, direction, wanted, placed, after_entry):
    """ProtectionFailed text when HALT refused SL/TP (order libs' place_protective_orders):
    names only what is actually missing, and the entry only when there was one."""
    names = {"sl": "stop-loss", "tp": "take-profit"}
    missing = [names[k] for k in wanted if k not in placed]
    done = [names[k] for k in wanted if k in placed]
    what = " and ".join(missing) + (" were" if len(missing) > 1 else " was")
    if after_entry:
        head = (f"{symbol} {direction} position is OPEN WITH NO STOP-LOSS"
                if "sl" in wanted and "sl" not in placed else f"{symbol} {direction} position is open")
        head += f": the entry filled, then trading was paused (state/HALT) and its {what} not placed"
    else:
        head = f"{symbol} {direction}: the {what} not placed — trading is paused (state/HALT)"
    if done:
        head += f"; the {' and '.join(done)} went out before the pause"
    return (f"{head}. A paused machine sends no order and nothing places it later on its own — "
            f"tell the user now; after they press 啟動下單, place it with place_protective_orders.")


# ── account hold: an unconfirmed exchange account gets no order at all ───────
# manager/reconciler writes it (state/venue_account.json): a `book_hold` for a
# venue — the bound key's account could not be matched to the one the bot's
# positions are on — or a `pending` account-changed trip while HALT stands.
# Until the user answers / presses 啟動下單, NO Blave order reaches that venue:
# not an entry, not a close, not a protective order — a close there could sell
# the user's own position on another account. This is what the report's
# `halt.holds_all` promises, so it is enforced where every order passes: each
# order lib's gate (check_account_hold), and lib.execute before each child
# order of a running TWAP / chase. Cancels are not orders and still pass.
ACCOUNT_GUARD_PATH = p("state/venue_account.json")  # this process's account's
_HOLD_BLOCKS = frozenset(("entry", "reduce", "protective"))


def account_held(venue, account=None):
    """`account` = the account whose hold counts (the key's owner); None = this process's."""
    if venue == "paper":
        return False  # the simulated account is never someone else's
    path = ACCOUNT_GUARD_PATH if account in (None, _process_account()) else p("state/venue_account.json", account)
    try:
        state = load_json(path)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True  # unreadable guard state: fail closed, like HALT
    if not isinstance(state, dict) or not venue:
        return False
    mine = (venue,) if account is None else (venue, account)
    hold = state.get("book_hold")
    if isinstance(hold, dict) and hold.get("venue") in mine:
        return True
    # an account-changed trip (or a bind that found one, before the reconciler
    # took it over) holds while its HALT stands
    pending, mark = state.get("pending"), state.get("bind_reset")
    return ((isinstance(pending, dict) and pending.get("venue") in mine)
            or (isinstance(mark, dict) and mark.get("venue") in mine
                and not mark.get("acked"))) and (halted() or account_halted(account))


def check_account_hold(venue, intent, fields=None, account=None):
    """Every order-lib gate calls this next to check_restart_stop (through check_account, which
    names the key's account)."""
    if intent not in _HOLD_BLOCKS or not account_held(venue, account):
        return
    fields = fields or {}
    audit("order_denied_account_hold", **{**fields, "intent": intent, "venue": venue})
    raise Halted(
        f"{venue}: the bound key's exchange account is not confirmed as the one "
        f"Blave's positions are on — no order is sent there until the user answers "
        f"the account question and presses 啟動下單 ({intent} refused before "
        f"reaching the venue)")


# ── which account a key belongs to (spec multi-account-per-host v3 §4.4) ────
# A machine can hold several accounts of one venue. The account an order goes to is found from the
# key it is signed with — its value against every account's key in .env — never from a name or a
# marker the caller could set. A process started for one account (BLAVE_ACCOUNT) sends only with
# that account's key, cancels included. On a machine with more than one account, a key that is no
# account's may still close and cancel (a position it opened must stay closable) but never open,
# protect or change leverage. A machine with one account is not refused here.
_UNKNOWN_KEY_BLOCKS = frozenset(("entry", "protective", "leverage"))


def check_account(venue, env, intent, fields=None):
    """Every crypto order-lib gate calls this right after check_restart_stop: the key's account,
    then that account's HALT and hold."""
    fields = fields or {}
    owner = _check_key_account(venue, env, intent, fields) if venue != "paper" else None
    if owner and owner != _process_account():
        _check_owner_halt(owner, venue, intent, fields)
    check_account_hold(venue, intent, fields, account=owner)


def _check_owner_halt(owner, venue, intent, fields):
    """A key of an account this process was not started for (an agent script on a machine with several
    accounts): that account's own HALT freezes it as state/HALT does — the user's close passes."""
    if intent not in _FREEZE_BLOCKS or not account_halted(owner):
        return
    if intent == "reduce" and halt_closes_allowed():
        audit("order_allowed_halt_close", **{**fields, "intent": intent, "account": owner})
        return
    audit("order_denied_halt", **{**fields, "intent": intent, "account": owner})
    raise Halted(
        f"account {owner} is paused ({account_halt_path(owner)}) — no order of any kind is sent with its "
        f"key until the user starts it again. {intent} order for {_order_label(fields)} refused before "
        f"reaching the venue. Only the user resumes trading (啟動下單 on the 自動下單 page); "
        f"never clear the halt for them.")


def _check_key_account(venue, env, intent, fields):
    """The account the order's key belongs to (None on a machine with one account, or for a key
    that is no account's); raises Halted when this process may not send with it."""
    try:
        from lib import accounts
    except ImportError:
        # half-updated workspace: lib/accounts.py not landed yet. An account process, or a machine that
        # has listed accounts, cannot tell whose key this is: refuse rather than guess
        if _process_account() or os.path.exists(ACCOUNTS_LIST_PATH):
            audit("order_denied_accounts_lib_missing", **{**fields, "intent": intent, "venue": venue})
            raise Halted(f"{venue}: lib/accounts.py is missing on a machine with several exchange accounts "
                         f"— the {intent} order is refused until the workspace update finishes")
        return None
    process = accounts.current()
    multi = accounts.multi_account()
    if process is None and not multi:
        return None
    owners = accounts.key_owners(venue, env or {})
    if process is not None:
        if process in owners:
            return process
        audit("order_denied_account_mismatch", **{**fields, "intent": intent, "venue": venue,
                                                  "account": process, "key_account": sorted(owners)})
        raise Halted(
            f"{venue}: this process trades account {process}, and the key for this {intent} order "
            f"is {'account ' + ', '.join(sorted(owners)) if owners else 'no account of this machine'}"
            f"'s — refused before reaching the venue")
    if not owners and intent in _UNKNOWN_KEY_BLOCKS:
        audit("order_denied_unknown_key", **{**fields, "intent": intent, "venue": venue})
        raise Halted(
            "這把金鑰不是這台登記的任何帳戶，多帳戶主機上不能用它開倉；請到自動下單頁把它加成帳戶。"
            f"({venue} {intent} refused before reaching the venue; closes and cancels with it still go)")
    if len(owners) > 1:
        # one key under two accounts' names: whose HALT counts cannot be told — the strictest one does
        halted_owner = next((a for a in sorted(owners) if account_halted(a)), None)
        return halted_owner or sorted(owners)[0]
    return next(iter(owners), None)


# ── a TW broker's account (coexist spec §2.2, §4.4) ─────────────────────────
# Its secret is in the vault, not .env, so no key value tells whose an order is: the owner is the one
# account of that broker on this machine (lib.accounts.owner_of; one per machine). Its order lib checks
# it in the caller's process, its worker again before the send (the worker runs for no account).

def hand_wired_owner(venue):
    """The account `venue`'s orders are on a machine with several accounts: the one accounts.json lists,
    else the bare id. None on a machine with one account (its gate is the one it always was)."""
    try:
        from lib import accounts
        return accounts.owner_of(venue) if accounts.multi_account() else None
    except (ImportError, AttributeError):   # half-updated workspace: an accounts.py without owner_of
        return None


def hand_wired_halted(venue):
    """Machine HALT, this process's own, or the broker account's."""
    return halted() or account_halted(hand_wired_owner(venue))


def check_hand_wired_account(venue, intent, fields=None):
    """A TW broker's order gate, next to check_restart_stop (in the worker inside the user's close
    passes): a process started for another account is refused, the broker account's HALT freezes the
    order as state/HALT does (the user's close passes), and its hold holds it."""
    fields = fields or {}
    owner = hand_wired_owner(venue)
    if owner is None:
        check_account_hold(venue, intent, fields)
        return
    process = _process_account()
    if process is not None and process != owner:
        audit("order_denied_account_mismatch", **{**fields, "intent": intent, "venue": venue,
                                                  "account": process, "key_account": [owner]})
        raise Halted(f"{venue}: this process trades account {process}, and {venue} is account {owner}'s — "
                     f"the {intent} order is refused before reaching the broker")
    if owner != process:
        _check_owner_halt(owner, venue, intent, fields)
    check_account_hold(venue, intent, fields, account=owner)


def halt_on_file():
    """The HALT file that halts this process: state/HALT first, then its account's."""
    if os.path.exists(HALT_PATH):
        return HALT_PATH
    account = _process_account()
    return account_halt_path(account) if account_halted(account) else HALT_PATH


def halt_info():
    """Attribution dict from the HALT file, or None if not halted.
    Unreadable content still counts as halted — existence is what matters."""
    if not halted():
        return None
    try:
        return load_json(halt_on_file())
    except Exception:
        return {"reason": "HALT file present but unreadable"}


def trip_halt(reason, source, **extra):
    """Set the kill switch. source: who tripped it — 'user' / 'healthcheck' /
    a strategy name. `extra`: more fields for the pages (lib/account_bitget's
    `mismatch`), carried as is by runtime portfolio_reporter.halt_state. The
    in-memory flag is set FIRST so this process is
    halted even if the file write below fails (full disk); the write failure
    still propagates so callers know the halt did not persist machine-wide."""
    global _halt_flag
    _halt_flag = True
    path = halt_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({**extra, "ts": _now(), "reason": reason, "source": source}, f)
    atomic_replace(tmp, path)
    audit("halt_tripped", reason=reason, source=source,
          **({"account": _process_account()} if path != HALT_PATH else {}))


UNEXPLAINED_MAX = 5


def annotate_halt(item):
    """Add `item` ({park_id, venue, symbol, at, reason}) to the HALT already on, under `unexplained` —
    ts, reason and source untouched: whoever set it (the user's stop) keeps it, and the platform raises a
    halt P1 per new park_id from this list (api agent_overview). One entry per park_id, the newest
    UNEXPLAINED_MAX kept. Never creates a HALT; False when there is none or it cannot be rewritten."""
    path = halt_on_file()
    try:
        info = load_json(path)
    except (OSError, ValueError):
        return False
    if not isinstance(info, dict):
        return False
    rows = [r for r in info.get("unexplained") or [] if isinstance(r, dict)
            and r.get("park_id") != item.get("park_id")] if isinstance(info.get("unexplained"), list) else []
    info["unexplained"] = (rows + [item])[-UNEXPLAINED_MAX:]
    tmp = path + ".tmp"
    try:
        if not os.path.exists(path):  # released in between: never re-create the HALT
            return False
        with open(tmp, "w") as f:
            json.dump(info, f)
        atomic_replace(tmp, path)
    except OSError:
        return False
    audit("halt_annotated", park_id=item.get("park_id"), source=info.get("source"))
    return True


def reword_halt(reason, only_if=None, **extra):
    """Replace the reason (and `extra` fields; None drops one) of the HALT already on — ts and source
    untouched. `only_if(info)`: checked on the HALT as read here, so a HALT set in between is never
    reworded. Never creates a HALT; False when there is none, only_if says no, or it cannot be rewritten."""
    path = halt_on_file()   # an account process's own HALT when that is the one on (coexist spec §4)
    try:
        info = load_json(path)
    except (OSError, ValueError):
        return False
    if not isinstance(info, dict) or (only_if is not None and not only_if(info)):
        return False
    info["reason"] = reason
    for k, v in extra.items():
        if v is None:
            info.pop(k, None)
        else:
            info[k] = v
    tmp = path + ".tmp"
    try:
        if not os.path.exists(path):  # released in between: never re-create the HALT
            return False
        with open(tmp, "w") as f:
            json.dump(info, f)
        atomic_replace(tmp, path)
    except OSError:
        return False
    audit("halt_reworded", reason=reason, source=info.get("source"))
    return True


def clear_halt(source, account=None):
    """Remove the kill switch — `account`'s pause instead of state/HALT when given. Called by the
    user's own 啟動下單 (the runtime's resume command) — never by the agent, even when the user asks:
    it walks them to that button instead. The agent's one exception is release_self_ordering_halt."""
    global _halt_flag
    path = account_halt_path(account) if account else HALT_PATH
    # this process's in-memory flag is the pause it trips (halt_file): only clearing that one drops it
    if (account == _process_account()) if account else halt_file() == HALT_PATH:
        _halt_flag = False
    if os.path.exists(path):
        os.remove(path)
    audit("halt_cleared", source=source, **({"account": account} if account else {}))


def release_memory_halt():
    """Drop THIS process's in-memory halt flag; file and audit log untouched.
    Only for a long-running process that saw state/HALT land on disk and then
    saw another process remove it — the web resume runs clear_halt in the
    command listener, which cannot reach this flag, so without this a daemon
    that tripped its own HALT refuses entries until it is restarted. A HALT
    whose file write failed (full disk) was never seen on disk and must never
    be released this way."""
    global _halt_flag
    _halt_flag = False


# ── the user's own order program, released by the agent (Wei 2026-12-15) ─────
# The pages lost their 解除暫停 button: a user whose own script orders through lib/order_* asks the agent
# instead. release_self_ordering_halt lifts the machine's pause only when nothing of Blave's can trade
# after it — every check fails closed, and a refusal changes nothing. It never starts the reconciler.
class HaltReleaseRefused(Exception):
    """release_self_ordering_halt changed nothing; str() lists every reason."""


RELEASE_SOURCE = "agent_self_ordering"
_RELEASE_HALT_KEYS = frozenset(("ts", "reason", "source", "close_id", "already_halted"))
# source "web" is also what the machine writes on an unbind, a rebind and a close press
_MACHINE_WEB_REASON = re.compile(r"^(?:exchange unbound|venue rebind|close all positions)|\.env unreadable")
_ACCOUNT_DIR_RE = re.compile(r"^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$")
_RELEASE_AUDIT_SCAN = 32 << 20   # bytes of state/audit.jsonl read back to find when the pause began


def _manual_halt_refusal(info):
    if not isinstance(info, dict):
        return "the pause file cannot be read, so whose pause it is cannot be told"
    extra = sorted(set(info) - _RELEASE_HALT_KEYS)
    if extra:
        return f"the pause carries {', '.join(extra)} (an order outcome or an account check is open)"
    source, reason = info.get("source"), str(info.get("reason") or "")
    if source == "user" or (source == "web" and not _MACHINE_WEB_REASON.search(reason)):
        return None
    return f"automatic pause (source {source!r}: {reason[:120]})"


def _halt_history_refusal():
    """The HALT file keeps only the newest trip: the user's 停 on top of an automatic pause rewrites it.
    Every machine-wide trip since the last machine-wide clear must be the user's as well."""
    try:
        with open(AUDIT_PATH, "rb") as f:
            f.seek(0, 2)
            start = max(0, f.tell() - _RELEASE_AUDIT_SCAN)
            f.seek(start)
            lines = f.read().split(b"\n")[1 if start else 0:]
    except FileNotFoundError:
        lines, start = [], 0
    except OSError as e:
        return f"state/audit.jsonl unreadable ({type(e).__name__})"
    trips = 0
    for raw in reversed(lines):
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("account") or e.get("scope"):
            continue
        event = e.get("event")
        if event == "halt_cleared":
            break
        if event in ("halt_annotated", "halt_reworded"):
            return f"the machine changed this pause since it was set ({event})"
        if event == "halt_tripped":
            trips += 1
            why = _manual_halt_refusal({"source": e.get("source"), "reason": e.get("reason")})
            if why:
                return f"under the user's pause there is an earlier {why}"
    else:
        if start:
            return "state/audit.jsonl is too long to find when this pause began"
    if not trips:
        return "this pause is not in state/audit.jsonl, so whose it is cannot be told"
    return None


def _account_dirs():
    try:
        return sorted(a for a in os.listdir("state/accounts") if _ACCOUNT_DIR_RE.match(a))
    except FileNotFoundError:
        return []


def _read_or_refuse(path, refusals):
    """The JSON at `path`; None when it does not exist; an unreadable one is a refusal."""
    try:
        return load_json(path)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        refusals.append(f"{path} unreadable ({type(e).__name__})")
        return None


def _blave_can_trade(refusals):
    """Every reason Blave's reconciler could send an order once the pause is gone."""
    try:
        from lib import portfolio
        cfg = portfolio.load_portfolio_config()
        if not portfolio.own_positions_only(cfg):
            refusals.append("the reconciler reads the whole account (self_ledger false): "
                            "it would close positions it did not open")
        # every account's dollars summed (no BLAVE_ACCOUNT here); an amount that is not a number raises
        funded = [n for n, v in portfolio.strategy_amounts(cfg).items() if v != 0]
        if funded:
            refusals.append(f"Blave strategies have an amount: {', '.join(sorted(funded)[:10])}")
        seed = portfolio._load_ledger_seed()
        if seed.get("pending"):
            refusals.append("Blave has orders sent and not yet booked (ledger_seed pending)")
        venues = {r.get("venue") for r in seed["symbols"].values()} | set().union(*portfolio._fill_venues().values())
        venues.discard(None)
        held = sorted({s for v in (venues or [None]) for s in portfolio.ledger_book(v)})
        if held:
            refusals.append(f"Blave's own book still holds {', '.join(held[:10])}: the reconciler would close it")
    except Exception as e:
        refusals.append(f"Blave's amounts or book could not be read ({type(e).__name__}: {str(e)[:120]})")


def _release_refusals():
    """(refusals, the HALT as read, the restart record as read, account pauses kept)."""
    refusals = []
    if os.environ.get("BLAVE_ACCOUNT"):
        refusals.append("run it from the workspace, not from an account's process (BLAVE_ACCOUNT is set)")
    halt_on, restart_on = os.path.exists(HALT_PATH), restart_stopped()
    if not (halt_on or restart_on):
        refusals.append("the machine is not paused")
    info = None
    if halt_on:
        try:
            info = load_json(HALT_PATH)
        except Exception:
            info = None
        why = _manual_halt_refusal(info) or _halt_history_refusal()
        if why:
            refusals.append(why)
    record = None
    if restart_on:
        record = _read_or_refuse(RESTART_STOP_PATH, refusals)
        if not (isinstance(record, dict) and record.get("reason") == "machine_restart"):
            refusals.append("the restart stop record is not a plain machine restart")
        elif not isinstance(record.get("stopped_at"), (int, float)):
            refusals.append("after the restart the reconciler was never confirmed stopped")
    kept = []
    for acct in [None] + _account_dirs():
        if acct and account_halted(acct):
            if os.path.exists(os.path.join(os.path.dirname(account_halt_path(acct)), "USER_PAUSE")):
                kept.append(acct)
            else:
                refusals.append(f"account {acct} has an automatic pause")
        path = p("state/venue_account.json", acct or "")
        state = _read_or_refuse(path, refusals)
        if isinstance(state, dict):
            mark = state.get("bind_reset")
            if (isinstance(state.get("book_hold"), dict) or isinstance(state.get("pending"), dict)
                    or (isinstance(mark, dict) and not mark.get("acked"))):
                refusals.append(f"{path}: an exchange account is waiting to be confirmed")
        path = p("state/order_unconfirmed.json", acct or "")
        if _read_or_refuse(path, refusals):
            refusals.append(f"{path}: an order's outcome is unknown")
        path = p("state/execution/inflight", acct or "")
        try:
            if any(n.endswith(".json") for n in os.listdir(path)):
                refusals.append(f"{path}: an execution did not finish")
        except FileNotFoundError:
            pass
        except OSError as e:
            refusals.append(f"{path} unreadable ({type(e).__name__})")
        if isinstance(record, dict) and isinstance(record.get("stopped_at"), (int, float)):
            path = p("state/heartbeat/reconciler", acct or "")
            try:   # as runtime's _reconciler_gated: a beat after the stop is a reconciler started since
                if int(os.path.getmtime(path)) > record["stopped_at"]:
                    refusals.append(f"a reconciler has run since the restart stop ({path})")
            except FileNotFoundError:
                pass
            except OSError as e:
                refusals.append(f"{path} unreadable ({type(e).__name__})")
    _blave_can_trade(refusals)
    return refusals, info, record, kept


def release_self_ordering_halt():
    """The agent's one way to lift the machine's pause — for the user's OWN order program, after the user
    asked for exactly that and was told the consequence (AGENTS.md › Kill Switch). Lifts state/HALT and the
    machine-restart stop together, as the runtime's resume lifts them, and starts nothing. Raises
    HaltReleaseRefused, changing nothing, while any Blave strategy has an amount, Blave's own book holds a
    position, the pause is an automatic one (account check, rejected key, order outcome unknown, a pause
    whose source cannot be told), or the audit line cannot be written. Account pauses the user set stay
    on; they are returned under `account_pauses_kept`."""
    refusals, info, record, kept = _release_refusals()
    if not refusals and not audit("halt_release_requested", source=RELEASE_SOURCE, halt=info, restart=record):
        refusals.append("state/audit.jsonl could not be written")
    if not refusals:
        try:
            now = load_json(HALT_PATH) if os.path.exists(HALT_PATH) else None
        except Exception:
            now = "unreadable"
        if now != info or (record is not None) != restart_stopped():
            refusals.append("the pause changed while it was being checked — run it again")
    if refusals:
        audit("halt_release_refused", source=RELEASE_SOURCE, reasons=refusals)
        raise HaltReleaseRefused("; ".join(refusals))
    # gate first, then the pause (runtime _cmd_resume): a stale 等新訊號 gate must not outlive this start
    for acct in [None] + [a for a in _account_dirs() if not account_halted(a)]:
        try:
            os.remove(p("state/signal_gate.json", acct or ""))
        except FileNotFoundError:
            pass
    released = []
    if record is not None:
        os.remove(RESTART_STOP_PATH)  # a failure raises: the machine stays stopped, nothing reported done
        released.append("restart_stop")
    if info is not None:
        clear_halt(RELEASE_SOURCE)
        released.append("halt")
    audit("halt_released", source=RELEASE_SOURCE, released=released, account_pauses_kept=kept)
    return {"released": released, "account_pauses_kept": kept}


# ── Per-strategy halt (scoped kill switch) ───────────────────────────────────
# A strategy's own circuit breaker must NOT trip the machine-wide HALT above —
# that single file freezes EVERY strategy sharing the order lib. Instead a
# strategy trips its own scoped halt (state/HALT_<strategy>), which only that
# strategy's own code/monitor checks before opening new exposure. The global
# HALT stays reserved for the user's explicit "全部停止" / kill-switch instruction.
#
# MONITOR-ONLY: lib/order_* and the reconciler never read the scoped file — an
# order sent by code that doesn't call halted_for() goes through. It is a flag
# the strategy honours, not a transport-level brake like state/HALT.
# (Shape and names match the version agents already wrote on the fleet, so
# strategies importing trip_halt_for / halted_for keep working after an update.)

def halt_path_for(strategy):
    """Filesystem path of one strategy's scoped halt file."""
    return f"{HALT_PATH}_{strategy}"


def halted_for(strategy):
    """True if the GLOBAL kill switch is set, OR this strategy's own halt.
    Existence of the scoped file is authoritative (fail-closed), same as the
    global file. Deliberately never False under the global HALT."""
    return halted() or os.path.exists(halt_path_for(strategy))


def halt_info_for(strategy):
    """Attribution dict for a scoped halt, or None. Global halt takes
    precedence; an unreadable scoped file still counts as halted."""
    if halted():
        return halt_info()
    if not os.path.exists(halt_path_for(strategy)):
        return None
    try:
        return load_json(halt_path_for(strategy))
    except Exception:
        return {"reason": "scoped HALT present but unreadable"}


def trip_halt_for(strategy, reason, source):
    """Set a strategy's OWN halt. Never touches the global HALT, so other
    strategies (and the user's kill switch) are unaffected."""
    os.makedirs(os.path.dirname(HALT_PATH), exist_ok=True)
    tmp = halt_path_for(strategy) + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"ts": _now(), "reason": reason, "source": source}, f)
    atomic_replace(tmp, halt_path_for(strategy))
    audit("halt_tripped", reason=reason, source=source, scope=strategy)


def clear_halt_for(strategy, source):
    """Remove a strategy's scoped halt. Only on explicit user instruction."""
    if os.path.exists(halt_path_for(strategy)):
        os.remove(halt_path_for(strategy))
    audit("halt_cleared", source=source, scope=strategy)


# The chat's Stop (runtime/turn_stop.py) kills the agent's tools but spares any process
# marked here. Every lib/order_* marks its process at import, for the process's whole
# life — not per request: the dangerous moment is BETWEEN requests (stop-loss cancelled,
# position not yet closed; filled, ledger not yet written). Anchored to this file, not
# the cwd: an agent script can run from anywhere, turn_stop reads <workspace>/state.
MONEY_PID_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "state", "execution", "money_pids")
_money_marked = False

# Two agent turns running at once (desktop chat tabs; also the cloud's web turns and scheduled-report turns,
# which set the same variable — runtime/web_bridge.py, runtime/report_runner.py): two turns' manual orders /
# closes on the same position would race (both read "1 lot open", both close it). A process that moves money
# from INSIDE an agent turn (it carries BLAVE_TURN_INTERRUPT_FILE; the reconciler, the daemon, strategy
# processes and cron never do) holds one machine-wide lock from its first order to its exit. Same turn (a
# script and its children) shares it via the owner file.
#   - hold_turn_money(): the close / execution entry points (flatten, close_symbol, stop_strategy, run_twap)
#     call it BEFORE reading any position, and only there it waits (TURN_MONEY_WAIT_S) — what they read
#     after the wait is current.
#   - check_restart_stop() (the gate every lib/order_* passes before an order reaches the venue) takes it
#     without waiting: an ad-hoc script read its position before that point, so going on after a wait would
#     act on a stale read. Busy → TurnMoneyBusy at once, nothing sent.
#   Importing an order lib (research / price scripts) takes nothing. Resident processes never take it:
#   the reconciler and the strategy wrappers drop the turn variables at start, and any process a turn left
#   behind (BLAVE_TURN_PID — the agent_turn process — no longer exists) counts as outside the turn.
# TURN_MONEY_WAIT_S stays well under the agent's Bash default timeout (runtime/agent_turn.py
# BASH_DEFAULT_TIMEOUT_MS, 120 s): a wait that ran into it would be moved to the background and the agent
# would never see "Nothing was sent" (tests/check_turn_money_lock.py pins the gap).
TURN_MONEY_LOCK = os.path.join(os.path.dirname(MONEY_PID_DIR), "turn_money.lock")
TURN_MONEY_WAIT_S = 90
_turn_money_fd = None


class TurnMoneyBusy(RuntimeError):
    pass


def _try_lock(fd):
    if os.name == "nt":
        import msvcrt
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


_turn_money_shared = False


def _proc_started(pid):
    """An opaque start stamp of process `pid` (the same string runtime/agent_turn._proc_started writes next to its
    pid in BLAVE_TURN_PID — tests/check_turn_money_lock.py pins the two), or None when it cannot be read.
    Linux: /proc/<pid>/stat starttime; macOS: `ps -o lstart=`; Windows: GetProcessTimes creation time."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.restype = ctypes.c_void_p
            h = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return None
            try:
                k32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(wintypes.FILETIME)] * 4
                c, e, k, u = (wintypes.FILETIME() for _ in range(4))
                if not k32.GetProcessTimes(ctypes.c_void_p(h), ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
                    return None
                return str((c.dwHighDateTime << 32) | c.dwLowDateTime)
            finally:
                k32.CloseHandle(ctypes.c_void_p(h))
        if sys.platform.startswith("linux"):
            with open(f"/proc/{pid}/stat") as f:
                return f.read().rsplit(")", 1)[1].split()[19]
        import subprocess
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5,
                             env={**os.environ, "LC_ALL": "C", "TZ": "UTC0"}).stdout   # lstart prints LOCAL time: pin locale and zone, or a turn script with another TZ reads a different stamp
        return " ".join(out.split()) or None
    except Exception:
        return None


_turn_gone = False


def _turn_process_gone():
    """True when BLAVE_TURN_PID ("<pid>:<start stamp>", the agent_turn process — runtime/agent_turn.main) no
    longer exists, or that pid now belongs to another process (its start stamp differs: pid reuse). Such a
    process is one a turn left behind (nohup / tmux started from inside it), not part of a live turn — it takes
    no turn lock. Anything that cannot be read counts as still there (in the turn, as before): no / unparsable
    BLAVE_TURN_PID (an older runtime), a pid we may not query, a stamp we cannot read."""
    global _turn_gone
    if _turn_gone:
        return True
    raw = os.environ.get("BLAVE_TURN_PID") or ""
    pid_s, _, stamp = raw.partition(":")
    if not pid_s.isdigit() or int(pid_s) <= 0:
        return False
    pid = int(pid_s)
    gone = False
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.restype = ctypes.c_void_p
            h = k32.OpenProcess(0x00100000 | 0x1000, False, pid)   # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                gone = ctypes.get_last_error() == 87   # ERROR_INVALID_PARAMETER: no such process
            else:
                try:
                    gone = k32.WaitForSingleObject(ctypes.c_void_p(h), 0) == 0   # signaled = exited
                finally:
                    k32.CloseHandle(ctypes.c_void_p(h))
        except Exception:
            gone = False
    else:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            gone = True
        except OSError:
            gone = False
    if not gone and stamp:
        now = _proc_started(pid)
        gone = now is not None and now != stamp   # unreadable stamp → still there
    _turn_gone = gone   # gone stays gone; alive is checked again next time
    return gone


def _turn_money_lock(wait_s):
    global _turn_money_fd, _turn_money_shared
    turn = os.environ.get("BLAVE_TURN_INTERRUPT_FILE") or ""
    if not turn or _turn_money_fd is not None or _turn_money_shared or _turn_process_gone():
        return
    owner = TURN_MONEY_LOCK + ".owner"
    try:
        os.makedirs(os.path.dirname(TURN_MONEY_LOCK), exist_ok=True)
        fd = os.open(TURN_MONEY_LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as e:
        logging.warning(f"guard: turn money lock unavailable: {e}")
        return
    deadline = time.monotonic() + wait_s
    while True:
        if _try_lock(fd):
            try:
                with open(owner, "w") as f:
                    f.write(turn)
            except OSError as e:
                # an owner file still naming the previous holder would let that turn's scripts "share" a lock
                # they do not hold: no owner, no lock
                os.close(fd)
                raise TurnMoneyBusy(
                    f"Could not record this conversation as the order-lock holder ({e}). Nothing was sent. "
                    "Tell the user; this usually means the disk is full.") from None
            _turn_money_fd = fd
            atexit.register(_turn_money_release, owner, turn)
            return
        try:
            with open(owner) as f:
                if f.read() == turn:   # this turn already holds it (a parent script): share, never self-deadlock
                    os.close(fd)
                    _turn_money_shared = True
                    return
        except OSError:
            pass
        if time.monotonic() >= deadline:
            os.close(fd)
            waited = f", and this one waited {wait_s} s for it" if wait_s else ""
            raise TurnMoneyBusy(
                "Another conversation on this computer is placing or closing an order right now"
                f"{waited}. Nothing was sent. Tell the user, and run this again once that conversation has "
                "finished — re-read the position first, it may already have changed.")
        time.sleep(0.25)


def _turn_money_release(owner, turn):
    """atexit: clear the owner file if it still names this turn, so no later script of this turn reads it
    as "my turn holds the lock" after this process (the holder) is gone. The flock itself goes with the fd."""
    try:
        with open(owner) as f:
            if f.read() != turn:
                return
        os.remove(owner)
    except OSError:
        pass


def hold_turn_money():
    """Close / execution entry points: take the turn money lock BEFORE reading any position (waits up to
    TURN_MONEY_WAIT_S, then TurnMoneyBusy). No-op outside an agent turn. Marks the process as a money
    process too (the chat's Stop spares it)."""
    _turn_money_lock(TURN_MONEY_WAIT_S)
    mark_money_process()


def mark_money_process():
    global _money_marked
    if _money_marked:
        return
    _money_marked = True
    path = os.path.join(MONEY_PID_DIR, str(os.getpid()))
    try:
        os.makedirs(MONEY_PID_DIR, exist_ok=True)
        with open(path, "w") as f:
            f.write(_own_created())
        atexit.register(_unmark_money_process, path)
    except OSError as e:
        logging.warning(f"guard: money-process marker write failed: {e}")


def _own_created():
    """Windows: this process's creation time (FILETIME ticks), so turn_stop can tell this marker
    from one left by a hard-killed process whose pid was reused. "" elsewhere or on failure
    (turn_stop then counts the marker as it always did)."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        k32.GetProcessTimes.restype = wintypes.BOOL
        t = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(k32.GetCurrentProcess(), *(ctypes.byref(x) for x in t)):
            return ""
        return str((t[0].dwHighDateTime << 32) | t[0].dwLowDateTime)
    except Exception:
        return ""


def _unmark_money_process(path):
    try:
        os.remove(path)
    except OSError:
        pass


def audit(event, **fields):
    """Append one JSON line to state/audit.jsonl. NEVER raises (see module
    docstring); returns True if the line was written."""
    try:
        os.makedirs(os.path.dirname(AUDIT_PATH), exist_ok=True)
        record = {"ts": _now(), "event": event, **fields}
        with open(AUDIT_PATH, "a") as f:
            f.write(json.dumps(record, default=str) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return True
    except Exception as e:
        logging.error(f"guard.audit failed for event '{event}': {e}")
        return False
