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
- A close may take the bot's own stop off first, or make it smaller
  (lib/order_coinw): once it is known what was closed, that very stop goes on
  again for what is left (kept_stop).
- The file's EXISTENCE is authoritative. Its JSON content ({ts, reason,
  source}) is attribution only — a malformed or hand-touched HALT file still
  halts (fail-closed).

Who trips it: the user (e.g. "全部停止" → agent runs trip_halt), a safety
check that finds the book or the account in doubt (reconciler, execute,
portfolio, settings), or anyone creating state/HALT by hand. Every one of
those wants nothing to move: a close sized off a book in doubt is itself an
order in doubt. Only the user clears it, by pressing 啟動下單 — the agent never
clears a halt, not even when the user asks it to.
The one exception (Wei 2026-12-15): lib/halt_release.py, for the user's own
order program, which refuses whenever anything of Blave's could trade.

Audit log: state/audit.jsonl — one JSON line per order attempt, outcome,
halt denial, and halt change, fsynced per line so it survives a crash.
audit() never raises: a protective order must not fail because the audit
disk write did (errors are logged and swallowed — the one sanctioned
exception to the no-silent-failure rule, and only for the LOG write).
"""

import atexit
import glob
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
    pass when the order is exactly the restore it was opened for. True = it is, and
    the first one: a pass arms once."""
    p = getattr(_restore, "pass_", None)
    if not p or p["armed"] or p["spent"] or reduce_only:
        return
    if (_canon_symbol(symbol) == _canon_symbol(p["symbol"]) and direction == p["direction"]
            and 0 < float(qty) <= p["qty"] * (1 + 1e-9) + 1e-12):
        p["armed"] = True
        return True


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
# SL/TP. The other processes: lib/sinopac_worker.py and lib/fubon_worker.py send flatten's 永豐 / 富邦
# closes, and honour the pass for a reduce whose request says flatten held it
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
    refuse_in_preview("a close-all pass")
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
# claims the pass above, then hands each account's flatten its own one-time copy as it starts it — stamped then
# (accounts closed one after another start later than the TTL counts from the press), same TTL, claimed by
# that process the same way (claim_close_all_pass, its account's file). Only a process that has claimed the
# machine's pass can write one, and that run ends within manager/flatten.FLATTEN_ALL_MAX_S; nothing else
# reaches these files.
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


_relayed = {}   # {account: the ts of the pass this process wrote it}


def revoke_relayed_passes():
    """End of manager/flatten.py's machine-wide run: a pass it handed out and no flatten took (that account's lock was
    held throughout) goes, so nothing uses it later. One the user's own press wrote since is not ours: left."""
    for account, ts in list(_relayed.items()):
        path = f"state/accounts/{account}/close_all_pass.json"
        try:
            if load_json(path).get("ts") == ts:
                os.remove(path)
        except (OSError, ValueError, AttributeError):
            pass
        del _relayed[account]


def relay_close_all_pass(account_ids):
    """manager/flatten.py's machine-wide run, after its claim_close_all_pass(): one pass per account, right
    before that account's flatten starts. Returns the ids written; none without a claimed machine pass in this process."""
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
            ts = time.time()
            with open(tmp, "w") as f:
                json.dump({"ts": ts}, f)
            atomic_replace(tmp, path)
            _relayed[account] = ts
            done.append(account)
        except OSError as e:
            logging.error(f"guard: close-all pass for {account} not written: {e}")
    audit("close_all_pass_relayed", accounts=done)
    return done


def close_all_granted():
    """This process claimed the user's close-all pass (manager/flatten.py). lib/order_sinopac / order_fubon put it
    in the request, so the futures worker that sends the close honours it (close_all_relay)."""
    return _close_all_granted


class close_all_relay:
    """lib/sinopac_worker.py and lib/fubon_worker.py only (tests/check_halt_freeze.py pins the call): one reduce whose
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
# (Binance x-YyrV4Thn, Gate.io t-). A venue that adds no prefix matches it whole (fullmatch).
OWN_CID_RE = re.compile(r"rc\d{18}$")


def _order_label(fields):
    return (fields.get('symbol') or fields.get('instId') or fields.get('contract')
            or fields.get('currency_pair') or '?')


# = lib/runner.SIGNAL_PREVIEW_ENV: runtime/command_listener.signal_preview sets it on the one child that
# computes a strategy's signal before the user saved any amount. A strategy file that orders by itself after
# run() is still running then.
SIGNAL_PREVIEW_ENV = "BLAVE_SIGNAL_PREVIEW"


def previewing():
    return bool(os.environ.get(SIGNAL_PREVIEW_ENV))


def refuse_in_preview(intent, fields=None):
    """Nothing changes in a signal_preview run, at a venue (entries, closes, SL/TP, cancels, leverage, a paper
    reset) or on this machine (the book, parked orders, a pause: lib/portfolio, lib/unconfirmed and below).
    A log line, not an audit row: the order_denied_* rows are read as real refusals."""
    if not previewing():
        return
    what = f"{intent} for {_order_label(fields)}" if fields else intent
    logging.warning(f"signal preview: {what} refused")
    raise Halted(f"this run only computes the signal (signal_preview): {what} refused. "
                 f"It goes through once the strategy runs on its schedule.")


def check_restart_stop(intent, fields=None):
    """Every order-lib gate calls this before its own HALT check: raises Halted
    for any order intent while the restart record exists, and — the HALT
    freeze — while state/HALT exists. `fields` = the audit dict."""
    fields = fields or {}
    refuse_in_preview(intent, fields)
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
# thread-local in lib/sinopac_worker.py / lib/fubon_worker.py for one reduce whose requester
# held it (the request carries it, the order lib's _submit_futures). Same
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
    """lib/sinopac_worker.py and lib/fubon_worker.py only: one relayed reduce whose requester held the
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


# ── kept stop: the one protective order that passes HALT ───────────────────
# A stop of the bot's own that stood when a close began and that the close took off or made smaller; the close took none, or a part, for certain: what is
# left would have no stop, or one for less, and nothing places it later while trading is paused (Wei 2026-12-28). So does a stop that is brought down to what is left of Blave's part while trading is paused (Wei 2026-12-30). This thread only, and only the request it names:
# the same prices, for no more than the stop covered (or was to). The restart stop and an account hold still refuse it.
_kept = threading.local()


class kept_stop:
    def __init__(self, symbol, qty, was, request, source):
        # for more than it covered: refused like any other
        self.request = {**request, "symbol": symbol, "was": was, "source": source} if 0 < qty <= was else None

    def __enter__(self):
        _kept.request = self.request
        return self

    def __exit__(self, *exc):
        _kept.request = None
        return False


def _is_kept_stop(intent, fields):
    want = dict(getattr(_kept, "request", None) or {})
    if intent != "protective" or not want:
        return False
    why = {k: want.pop(k) for k in ("was", "source")}
    if {k: fields.get(k) for k in want} != want:
        return False
    audit("order_allowed_kept_stop", **{**fields, **why, "intent": intent})
    return True


def _check_halt_freeze(intent, fields):
    if intent not in _FREEZE_BLOCKS or not halted() or _is_kept_stop(intent, fields):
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
        f"(啟動下單 on the 自動下單 page); never clear the halt for them. "
        f"The one exception is the user's own program: python3 -m lib.halt_release (AGENTS.md › Kill Switch).")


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
    _order_owner.id = owner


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
        f"never clear the halt for them. "
        f"This is the account's own pause: lib.halt_release does not lift it — the user starts this account "
        f"again on the 自動下單 page.")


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
    else the bare id. None on a machine with one account (its gate is the one it always was). A list that is
    there and does not read: the bare id while no account of this broker was ever added here (an added one has a
    folder under state/accounts/ till it is removed), so its stops and closes go out on its own pause and hold;
    else whose it is cannot be told — RuntimeError (accounts.AccountsUnreadable)."""
    try:
        from lib import accounts
        check = getattr(accounts, "check_listed", None)
        if check is not None:
            try:
                check()
            except RuntimeError:
                if _added_accounts(venue):
                    raise
                return venue
        return accounts.owner_of(venue) if accounts.multi_account() else None
    except (ImportError, AttributeError):   # half-updated workspace: an accounts.py without owner_of
        return None


def _added_accounts(venue):
    return [os.path.basename(path) for path in glob.glob(f"state/accounts/{venue}__a*")]


def hand_wired_halted(venue):
    """Machine HALT, this process's own, or the broker account's (one that cannot be told: paused)."""
    try:
        return halted() or account_halted(hand_wired_owner(venue))
    except RuntimeError:
        return True


def check_hand_wired_account(venue, intent, fields=None):
    """A TW broker's order gate, next to check_restart_stop (in the worker inside the user's close
    passes): a process started for another account is refused, the broker account's HALT freezes the
    order as state/HALT does (the user's close passes), and its hold holds it. An account that cannot
    be told (hand_wired_owner raises) is taken as paused."""
    fields = fields or {}
    process, unread = _process_account(), None
    try:
        owner = hand_wired_owner(venue)
    except RuntimeError as e:
        # no account to name: this process's own when it is one of this broker's
        owner, unread = process if process and process.split("__")[0] == venue else venue, str(e)
    _order_owner.id = owner
    if owner is None:
        check_account_hold(venue, intent, fields)
        return
    if process is not None and process != owner:
        audit("order_denied_account_mismatch", **{**fields, "intent": intent, "venue": venue,
                                                  "account": process, "key_account": [owner]})
        raise Halted(f"{venue}: this process trades account {process}, and {venue} is account {owner}'s — "
                     f"the {intent} order is refused before reaching the broker")
    if unread:
        _check_unread_list(venue, intent, fields, unread)
    elif owner != process:
        _check_owner_halt(owner, venue, intent, fields)
    check_account_hold(venue, intent, fields, account=owner)


def _check_unread_list(venue, intent, fields, why):
    """As _check_owner_halt with the account paused: the user's close passes, nothing else is sent. A hold on any
    account of this broker holds the close too (a removed account's folder is gone with it)."""
    if intent not in _FREEZE_BLOCKS:
        return
    if intent == "reduce" and halt_closes_allowed():
        for account in _added_accounts(venue):
            check_account_hold(venue, intent, fields, account=account)
        audit("order_allowed_halt_close", **{**fields, "intent": intent, "venue": venue})
        return
    audit("order_denied_accounts_unreadable", **{**fields, "intent": intent, "venue": venue, "why": why})
    raise Halted(f"{venue}: {why} — no {intent} order is sent until the account list reads again. "
                 f"Nothing reached the broker.")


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


UNEXPLAINED_MAX = 5


def _still_to_check(path):
    """{"unexplained": [...]} of the HALT about to be rewritten, {} with none: the orders the user has yet to check
    outlive a new reason. Its own `park_mismatch` becomes one of them, under that pause's time and words (annotate_halt's
    shape): left as it is, the pages would read the new pause as the mismatch. Never raises: an old file that cannot be
    read must not keep the machine from halting."""
    try:
        old = load_json(path)
        rows = [r for r in old["unexplained"] if isinstance(r, dict)] if isinstance(old.get("unexplained"), list) else []
        was = old.get("park_mismatch")
        if isinstance(was, dict) and was.get("park_id") and was["park_id"] not in [r.get("park_id") for r in rows]:
            try:
                at = datetime.fromisoformat(old["ts"]).timestamp()
            except (KeyError, TypeError, ValueError):
                at = None
            rows.insert(0, {**was, "at": at, "reason": str(old.get("reason") or "")[:200]})
        return {"unexplained": rows[-UNEXPLAINED_MAX:]} if rows else {}
    except Exception:
        return {}


def trip_halt(reason, source, **extra):
    """Set the kill switch. source: who tripped it — 'user' / 'healthcheck' /
    a strategy name. `extra`: more fields for the pages (lib/account_bitget's
    `mismatch`), carried as is by runtime portfolio_reporter.halt_state. A HALT
    already on is always replaced (close-and-unbind lifts only the HALT it wrote
    itself: the user's 暫停 over it must be another one), but the orders it says
    are still to be checked stay (_still_to_check; `extra` wins). The
    in-memory flag is set FIRST so this process is
    halted even if the file write below fails (full disk); the write failure
    still propagates so callers know the halt did not persist machine-wide."""
    global _halt_flag
    refuse_in_preview("a pause")
    _halt_flag = True
    path = halt_file()
    extra = {**_still_to_check(path), **extra}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({**extra, "ts": _now(), "reason": reason, "source": source}, f)
    atomic_replace(tmp, path)
    audit("halt_tripped", reason=reason, source=source,
          **({"account": _process_account()} if path != HALT_PATH else {}),
          **({"fields": sorted(extra)} if extra else {}))   # what the HALT carried (lib/halt_release reads it)


def annotate_halt(item):
    """Add `item` ({park_id, venue, symbol, at, reason, account?}) to the HALT already on, under `unexplained` —
    ts, reason and source untouched: whoever set it (the user's stop) keeps it, and the platform raises a
    halt P1 per new park_id from this list (api agent_overview). One entry per park_id, the newest
    UNEXPLAINED_MAX kept. Never creates a HALT; False when there is none or it cannot be rewritten."""
    refuse_in_preview("a pause")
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


def clear_halt(source, account=None):
    """Remove the kill switch — `account`'s pause instead of state/HALT when given. Called by the
    user's own 啟動下單 (the runtime's resume command) — never by the agent, even when the user asks:
    it walks them to that button instead. The agent's one exception is lib/halt_release.py."""
    global _halt_flag
    refuse_in_preview("clearing a pause")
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
    refuse_in_preview("a pause")
    os.makedirs(os.path.dirname(HALT_PATH), exist_ok=True)
    tmp = halt_path_for(strategy) + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"ts": _now(), "reason": reason, "source": source}, f)
    atomic_replace(tmp, halt_path_for(strategy))
    audit("halt_tripped", reason=reason, source=source, scope=strategy)


def clear_halt_for(strategy, source):
    """Remove a strategy's scoped halt. Only on explicit user instruction."""
    refuse_in_preview("clearing a pause")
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
# from INSIDE an agent turn (it carries BLAVE_TURN_PID, the turn's agent_turn process, and that process is
# still running; the reconciler, the daemon, strategy processes and cron never do) holds one machine-wide lock
# from its first order to its exit, or to the end of its turn if that comes first (_turn_money_watch): a split
# order started in a turn goes on after it, and must not keep every later turn from closing. Same turn (a
# script and its children) shares it via the owner file.
#   - hold_turn_money(): the close / execution entry points (flatten, close_symbol, stop_strategy, run_twap)
#     call it BEFORE reading any position, and only there it waits (TURN_MONEY_WAIT_S) — what they read
#     after the wait is current.
#   - check_restart_stop() (the gate every lib/order_* passes before an order reaches the venue) takes it
#     without waiting: an ad-hoc script read its position before that point, so going on after a wait would
#     act on a stale read. Busy → TurnMoneyBusy at once, nothing sent.
#   Importing an order lib (research / price scripts) takes nothing. Resident processes never take it:
#   the reconciler and the strategy wrappers drop the turn variables at start, and any process a turn left
#   behind (BLAVE_TURN_PID — the agent_turn process — no longer exists) counts as outside the turn. No
#   BLAVE_TURN_PID (an older runtime's Telegram turn, a script run over SSH): outside one too, no lock.
#   The lock is tied to its holder's open file: no other process can take it over, so the holder lets go.
# TURN_MONEY_WAIT_S stays well under the agent's Bash default timeout (runtime/agent_turn.py
# BASH_DEFAULT_TIMEOUT_MS, 120 s): a wait that ran into it would be moved to the background and the agent
# would never see "Nothing was sent" (tests/check_turn_money_lock.py pins the gap).
TURN_MONEY_LOCK = os.path.join(os.path.dirname(MONEY_PID_DIR), "turn_money.lock")
TURN_MONEY_WAIT_S = 90
TURN_GONE_POLL_S = 3.0   # how soon a holder left behind by its turn lets go; a close waits TURN_MONEY_WAIT_S for it
TURN_STAMP_EVERY = 10    # macOS reads a start stamp with `ps`: there the watch compares it every this many looks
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
    """The turn of BLAVE_TURN_PID is over: this process is one a turn left behind (nohup / tmux started from
    inside it), not part of a live turn — it takes no turn lock."""
    global _turn_gone
    _turn_gone = _turn_gone or _process_gone(os.environ.get("BLAVE_TURN_PID") or "")
    return _turn_gone   # gone stays gone; alive is checked again next time


def in_turn():
    """This process runs inside an agent turn that is still going (what the turn lock goes by)."""
    return bool(os.environ.get("BLAVE_TURN_PID")) and not _turn_process_gone()


def _process_gone(raw, stamp_too=True):
    """True when `raw` ("<pid>:<start stamp>", an agent_turn process — runtime/agent_turn.main) no longer exists,
    or that pid now belongs to another process (its start stamp differs: pid reuse; not compared when
    `stamp_too` is False). Anything that cannot be read counts as still there (in the turn, as before): an
    unparsable value, a pid we may not query, a stamp we cannot read."""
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
    if not gone and stamp and stamp_too:
        now = _proc_started(pid)
        gone = now is not None and now != stamp   # unreadable stamp → still there
    return gone


def form_answer_refusal():
    """Why stop_strategy, close_symbol and halt_release change nothing in this turn, or None. The message is the
    answer to a form the agent wrote (runtime/agent_turn.form_answer_env sets BLAVE_FORM_ANSWER to the turn's
    process): the question and its options are the agent's words, so an answer is not the user asking to stop a
    strategy, close a position or lift a pause. A process left over from such a turn is outside it."""
    raw = os.environ.get("BLAVE_FORM_ANSWER") or ""
    if not raw or _process_gone(raw):
        return None
    return ("the user's message answers a form you wrote; that is not a request to stop a strategy, close a position "
            "or lift a pause. Nothing was changed. Ask the user to say it in their own words in the message box, "
            "and stop here")


def _turn_money_lock(wait_s):
    global _turn_money_fd, _turn_money_shared
    turn = os.environ.get("BLAVE_TURN_PID") or ""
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
            threading.Thread(target=_turn_money_watch, args=(owner, turn), daemon=True).start()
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


def _turn_money_watch(owner, turn):
    """The holder's own watch: once its turn is over it lets the lock go and counts as outside the turn from
    then on, as a process that first sends after its turn does. Its orders go on. It waits on an Event, never
    on the time module's sleep, which a check replaces with a clock of its own."""
    global _turn_money_fd, _turn_gone
    cheap = os.name == "nt" or sys.platform.startswith("linux")
    looks, wait = 0, threading.Event()
    while not wait.wait(TURN_GONE_POLL_S):
        looks += 1
        if not _process_gone(turn, stamp_too=cheap or looks % TURN_STAMP_EVERY == 0):
            continue
        _turn_gone = True
        _turn_money_release(owner, turn)
        fd, _turn_money_fd = _turn_money_fd, None
        try:   # taken off, not only closed: Windows frees a closed file's lock in its own time, and a child this process forked holds the same open file
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        except (OSError, TypeError):
            pass
        try:
            os.close(fd)
        except (OSError, TypeError):
            pass
        return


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


_on_order_attempt = None


def on_order_attempt(fn):
    """manager/flatten.py: `fn(fields)` runs at every "order_attempt" — the last thing each order lib does before
    the request leaves, its client order id in `fields` — and at "hl_resend": the same order again under a new id,
    the first proven not to have landed. A Halted it raises stops the order; anything else is only logged. None
    takes it off."""
    global _on_order_attempt
    _on_order_attempt = fn


# Symbols that had an entry no book counts: by a strategy that trades by itself (Type B), the AI or a script sending one
# through an order lib. One line each, in the account's own file: lib.portfolio.follow_account cannot tell whose lots of
# those went. The processes that book what they send say so (books_own_fills).
_books_fills = False
_order_owner = threading.local()   # the account the order about to go belongs to (check_account)


def books_own_fills():
    global _books_fills
    _books_fills = True


def _note_side_order(fields):
    symbol = next((fields[k] for k in ("symbol", "instId", "contract") if fields.get(k)), None)
    if not symbol or fields.get("intent") != "entry":
        return
    owner, day, last = getattr(_order_owner, "id", None), time.strftime("%Y-%m-%d", time.gmtime()), ""
    path = p("state/side_orders.jsonl", owner)
    line = json.dumps({"symbol": str(symbol), "day": day}) + "\n"   # one a day
    try:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for last in f:
                    if last == line:
                        return
        except FileNotFoundError:
            os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(line if last[-1:] in ("", "\n") else "\n" + line)   # after half a line it would be lost with it
    except OSError as e:
        # that file takes nothing (another user's, no room): the symbol is noted by the name of an empty one
        from urllib.parse import quote
        logging.warning(f"guard: {path} not written ({e}) — noted beside it")
        beside = p("state/side_orders.d", owner)
        os.makedirs(beside, exist_ok=True)
        open(os.path.join(beside, f"{day} {quote(str(symbol), safe='')}"), "w").close()


def audit(event, **fields):
    """Append one JSON line to state/audit.jsonl. NEVER raises (see module
    docstring), but for on_order_attempt's own stop; returns True if the line was written."""
    if event in ("order_attempt", "hl_resend") and _on_order_attempt is not None:
        try:
            _on_order_attempt(fields)
        except Halted:
            raise
        except Exception as e:
            logging.error(f"guard: the mark of an order being sent was not written: {e}")
    if event == "order_attempt" and not _books_fills:
        try:
            _note_side_order(fields)
        except Exception as e:
            logging.error(f"guard: an order beside the book was not noted: {e}")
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
