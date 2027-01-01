"""Flatten: market-close the BOT's positions on every connected venue.

The web 暫停並全部平倉 runs this (the command listener trips state/HALT first,
then launches this detached); it is also runnable by hand:

    cd workspace && python3 manager/flatten.py

Several exchange accounts on the machine (spec multi-account-per-host v3 §5.6): without `--account`
this run pauses the whole machine (state/HALT) and closes every account, one `flatten.py --account <id>`
each, all at once, after printing which (flatten_accounts); `--account <id>` closes that account only
and pauses just it. A machine with one account runs as below, unchanged.

Scope — what "the bot's positions" means (lib.portfolio.own_positions_only;
every machine since 2026-09-23 unless its config says "self_ledger": false):
  - own positions only: ONLY the bot's own ledger positions
    (lib.portfolio.ledger_positions) are closed — the user's manual positions
    on the same account are never touched, not even by this button. Matches
    the 3Commas/Cryptohopper panic semantics the 暫停下單 dialog was modeled
    on. Each close is the QUANTITY the book says the bot bought, capped at
    what the account actually holds on that side (a manually-shrunk position
    closes what exists). Only a legacy row — a book with no quantity, see
    lib.portfolio.ledger_book — still converts its USD at the mark. No
    baseline yet → no swap close at all (said loudly), never the whole account.
  - "self_ledger": false (explicit opt-out): EVERY open position on the
    account — the whole account is the bot's world, no ledger to scope by.

Semantics — panic button, not portfolio management:
  - HALT is (re)tripped here too, so a manual run gets the same guarantee:
    nothing re-opens after the flatten (only the user pressing 啟動下單 clears
    the halt). HALT freezes every order, so this process takes the close pass
    (guard.grant_halt_closes): its reduces — and the netted restore — go out,
    nothing else does. Exception: after a machine restart
    (lib/guard.RESTART_STOP_PATH) no HALT is added and the closes pass only on
    the one-time pass the platform's close_all hands us (guard.claim_close_all_pass);
    the machine stays stopped afterwards.
  - Venues are discovered like the account reader: {PREFIX}_API_KEY in .env,
    flattenable iff BOTH lib/account_{id}.py and lib/order_{id}.py exist.
    A venue with positions but no order lib is reported loudly and skipped.
  - Dust below the exchange minimum can't be closed (format_qty gate) — it is
    logged and left; the exchange rejects sub-minimum orders anyway.
  - SPOT: own positions only → each spot book row (ledger key "SYM@spot")
    sells min(book quantity, wallet); the wallet is one pool of the bot's and
    the user's coins, so the user's same-coin coins are never sold. A book row
    with no quantity (legacy) is not sold at all and says why. Opt-out → the
    managed inventory (lib/portfolio.spot_scope — strategy symbols +
    previously-managed) is sold to zero; personal coins in untargeted symbols
    are never touched. Spot dust below the venue's sell minimum is logged and
    left, same rule as swap.
  - SINGLE-FLIGHT. 暫停 and 全部平倉 are always pressable (a kill switch that
    greys out because the last press is still in flight is not a kill switch),
    so close_all IS re-sent — and a second flatten is not a harmless repeat.
    It re-reads positions, and every venue whose close cannot be expressed as
    reduce-only re-sends a plain market order into a book the first flatten is
    already emptying: on 群益 (lib/order_capital) the close is sNewClose=2
    「auto 新倉/平倉」, which on an already-closed position opens a NEW position
    the other way — and its positions come from lib/capital_worker's snapshot,
    which still shows a position closed a moment ago. (One that starts after the
    first is done is safe: it waits for a snapshot read begun after this
    machine's last send, _wait_snapshot_settled, or does not close that venue.
    The lock is for two at once: neither has seen the other's send yet. Crypto
    is narrower: the venue itself refuses the duplicate — reduceOnly on
    one-way/net, and in hedge mode positionSide/posSide pins the slot so an
    oversized close is rejected, never flipped — but it still doubles the orders.jsonl close legs the user reads
    as 交易歷史, and races zero_ledger_symbols.) So: one flatten per account,
    enforced by state/flatten.lock (an added account's: state/accounts/<id>/;
    the machine-wide run on several accounts: ALL_LOCK_PATH); a second one
    exits immediately rather than queueing — the user pressing again means "stop faster", not "stop twice".
  - Every close is appended to manager/orders.jsonl with its confirmed fill,
    so the web 交易歷史 and the order toast show exactly what happened; the
    closed symbols' ledger baselines are zeroed afterwards
    (zero_ledger_symbols) so the closes are never re-summed as bot trades.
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

# `--account <id>`: close one exchange account only (spec multi-account-per-host v3 §5.6) — set before
# any lib module computes its per-account paths. Without it, a machine with several accounts closes
# every one of them, one flatten per account (flatten_accounts).
_acct_args = ([i for i, a in enumerate(sys.argv) if i and (a == "--account" or a.startswith("--account="))]
              if __name__ == "__main__" else [])
if _acct_args:
    import re as _re
    _i = _acct_args[0]
    _acct = (sys.argv[_i].split("=", 1)[1] if "=" in sys.argv[_i]
             else sys.argv[_i + 1] if _i + 1 < len(sys.argv) else "")
    if len(_acct_args) > 1 or not _re.match(r"^[a-z0-9]{2,20}(__a[0-9]{1,3})?$", _acct):
        sys.stderr.write(f"flatten: --account needs one account id, got {_acct!r}\n")
        sys.exit(2)
    os.environ["BLAVE_ACCOUNT"] = _acct

import contextlib
import importlib
import inspect
import json
import logging
import math
import re
import time
from datetime import datetime, timedelta, timezone

if not any(type(f).__name__ == "WorkspaceLibFinder" for f in sys.meta_path) and os.path.dirname(os.path.dirname(os.path.abspath(__file__))) not in sys.path:  # imported by a test
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib import guard, venue_traits

# half-updated workspace: an older lib/guard.py or lib/venue_traits.py (the update keeps one the user
# edited) has neither name — one exchange account per machine then; an account's process does not run
def _one_account_path(path, account=None):
    if account or os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/guard.py predates exchange accounts: this account's process cannot run on it")
    return path


p = getattr(guard, "p", None) or _one_account_path
def _one_account_venue_of():
    if os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/venue_traits.py predates exchange accounts: this account's process cannot run on it")
    return lambda v: v


venue_of = getattr(venue_traits, "venue_of", None) or _one_account_venue_of()
from lib.portfolio import _record_order_error as _pf_record_order_error
from lib.portfolio import (_append_reconciler_log, _load_ledger_seed,
                           ledger_positions, load_portfolio_config,
                           zero_ledger_symbols)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

_ENV_KEY_RE = re.compile(r"^\s*([A-Za-z0-9_]+)_API_KEY\s*=", re.IGNORECASE)
_RESERVED = {"BLAVE"}

LOCK_PATH = p("state/flatten.lock")  # relative — this module chdir'd to the workspace above
ALL_LOCK_PATH = "state/flatten_all.lock"  # the machine-wide run on a machine with several accounts (flatten_accounts)
ALREADY_RUNNING = "already_running"  # flatten()'s return when another one holds the lock
EXIT_ALREADY_RUNNING = 3  # ...and the exit code for it, distinct from 1 = ran with errors
_LOCK = None  # the open lock file, pinned for the life of the process (see _singleflight)

# The outcome of this run, for the unbind that waits on it (runtime close_then_unbind):
# rewritten with done_at null when the lock is taken, and again on every exit while it is
# still held — a loser of the lock never writes, it would erase the holder's result.
LAST_PATH = p("state/last_flatten.json")


def _account_last_path(account):
    """One account's result on a machine with several: its own file, the legacy account's too —
    state/last_flatten.json is then the machine-wide run's, merged (flatten_accounts)."""
    return f"state/accounts/{account}/last_flatten.json"


def _several_here():
    try:
        from lib import accounts
        return accounts.multi_account()
    except ImportError:
        return False


if os.environ.get("BLAVE_ACCOUNT") and _several_here():
    LAST_PATH = _account_last_path(os.environ["BLAVE_ACCOUNT"])
# = manager/reconciler.CAPITAL_PENDING_PATH / QUEUED_HOLD_S (the reconciler is loaded only to park a close: _reconciler)
CAPITAL_PENDING_PATH = "state/capital_pending_sent.json"
CAPITAL_QUEUED_HOLD_S = 16 * 60
CAPITAL_SETTLE_S = 20   # = lib/capital_vault.ORDER_SETTLE_S
SINOPAC_PENDING_PATH = "state/sinopac_pending_sent.json"   # = manager/reconciler.SINOPAC_PENDING_PATH
SINOPAC_SETTLE_S = 20   # = lib/sinopac_vault.ORDER_SETTLE_S
# the reconciler is kicked when a flatten ends and reads the account ORDER_SETTLE_S after the send: this ends the wait without
# one
SINOPAC_READ_WAIT_S = 60
PRESIDENT_PENDING_PATH = "state/president_pending_sent.json"   # = manager/reconciler.PENDING_SENT_PATH
PRESIDENT_SETTLE_S = 20   # = lib/president_vault.ORDER_SETTLE_S
FUBON_PENDING_PATH = "state/fubon_pending_sent.json"   # = manager/reconciler.FUBON_PENDING_PATH
# 群益 closes 群益 took without a fill report: key -> until when another close must not go out —
# CAPITAL_QUEUED_HOLD_S after the send, or past the next open plus settle when it went out of
# session (queued to the open, as the reconciler's queued_until). Carried in LAST_PATH
# (`capital_hold_until`) and copied forward unchanged by a run that only held them back, so
# pressing again never renews the hold.
_CAP_QUEUED = {}
_TAIPEI = timezone(timedelta(hours=8))
MSG_MAX = 300
# --venues: only these venues are closed (the unbind of one venue must not sell another's);
# --request-id: echoed into LAST_PATH and turns on the after-close re-read (_verify_flat)
SCOPE = None
REQUEST_ID = None
CLOSE_ID = None   # --close-id: echoed into LAST_PATH only (_parse_argv)
_CLOSED_SINCE = {}   # {account: when the last close of it began}, of the runs before this one (_carry_prior)
_PRIOR = None     # the finished --request-id result this run's record takes the place of (_carry_prior)
_RUN = {"unconfirmed": set(), "why": {}, "err": {}, "reply": {}, "first_err": None, "venues": []}
# the TW brokers' refusal: "…statuscode=9902 尚未開始接收委託" (lib/order_president _await) — the text after the code is theirs
_TW_REPLY_RE = re.compile(r"statuscode=\S*\s+(.+)$")
_REJECT_TOKEN_RE = re.compile(r"\[order_reject:[a-z_]+\] ?")
_SESSION_NOT_OPEN_RE = re.compile(r"statuscode=9902\b")   # 統一: 尚未開始接收委託 (lib/order_president)
_BELOW_MIN_RE = re.compile(r"\[order_reject:below_min_size\]")   # lib/reject_token.BELOW_MIN_SIZE


def _record_order_error(symbol, exchange, error, extra=None, repeat=False):
    """lib.portfolio's, plus the text kept per (venue, key) for LAST_PATH's reasons."""
    msg = str(error)
    if msg.startswith("close-all: "):
        msg = msg[len("close-all: "):]
    msg = msg[:MSG_MAX]
    for k in str(symbol or "*").split(","):
        _RUN["err"].setdefault((exchange, k), msg)
    if _RUN["first_err"] is None:
        _RUN["first_err"] = msg
    if repeat:
        return _pf_record_order_error(symbol, exchange, error, extra, repeat=True)
    return _pf_record_order_error(symbol, exchange, error, extra)


def _never_ordered():
    try:
        from lib.close_state import never_ordered
    except ImportError:   # an older lib kept by an update
        return False
    return never_ordered()


def _broker_reply(exc):
    """What the venue itself answered, or None. Only a TW broker's status text or an exception a
    venue lib tagged with the venue's own code (lib/venue_errors.tag) counts — a timeout, a
    network error or our own wording is not a reply, and the page must not say it was."""
    msg = str(exc)
    m = _TW_REPLY_RE.search(msg)
    if m:
        return m.group(1).strip()[:MSG_MAX] or None
    if getattr(exc, "code", None) is not None:
        return _REJECT_TOKEN_RE.sub("", msg, count=1).strip()[:MSG_MAX] or None
    return None


def _note_reply(vid, key, exc):
    r = _broker_reply(exc)
    if r:
        _RUN["reply"].setdefault((vid, key), r)


def _empty_read_untrusted(acct, positions, ledger):
    """統一 answered 查無資料 for the positions (the worker takes that as flat only with no margin in use)
    while the bot's book still holds rows for this venue: the two disagree, so the empty read is not a flat
    to book. The caller raises into its get_positions-failed path: nothing closed, an error row, book kept."""
    no_data = getattr(acct, "positions_from_no_data", None)
    return not positions and bool(ledger) and callable(no_data) and bool(no_data())


def _note(vid, key, why):
    """Why a key stayed open; 'unconfirmed' = may have filled, nobody knows yet."""
    if why == "unconfirmed":
        _RUN["unconfirmed"].add((vid, key))
    else:
        _RUN["why"].setdefault((vid, key), why)


def _asleep():
    """Venues nothing here reads or trades: libs shipped but no account type verified, or keys older than the venue's
    own bind (永豐's odd-lot era). The cwd is the workspace (set at import)."""
    # getattr: a half-updated workspace's venue_traits has no dormant()
    dormant = getattr(venue_traits, "dormant", None)
    return dormant(os.getcwd()) if dormant else venue_traits.unverified()


def _venue_expected(env):
    """Not one exchange was read; is there one that should have been? One whose key pair is in `env` (the runtime's rule
    of a bind: OPENAI_API_KEY alone is a service's), or one bound before whose keys are gone: the UI's bind manifest (an
    unbind takes its row out); with no manifest, a ledger seed or the account list. A venue asleep here is none of them."""
    names = {k.upper() for k in env}
    seen = {v for v in _bound(env) if names & {f"{v.upper()}_{s}" for s in ("SECRET_KEY", "PASSWORD", "PASSPHRASE")}}
    from lib.venue_wiring import _ui_bound_ids
    before = _ui_bound_ids()
    if before is None:
        if os.path.exists("manager/ledger_seed.json"):
            return True
        try:
            from lib import accounts
            before = set(accounts.accounts())
        except ImportError:  # an older lib: one account per machine
            before = set()
    return bool((seen | before) - _asleep())


def _record_none_read():
    """Not one exchange was read: the run is not ok. An order error (a P1 to the user) only when there may be positions:
    an account was named, .env is there but does not read, or an exchange should have been read (_venue_expected).
    None bound — the desktop then has no .env at all — = none to speak of."""
    try:
        from lib.accounts import env_unreadable as unreadable
    except ImportError:
        unreadable = None
    env = _read_env()
    # an older lib cannot tell an unreadable .env from none: written, as before
    if os.environ.get("BLAVE_ACCOUNT") or (unreadable() if unreadable else not env) or _venue_expected(env):
        _record_order_error("*", "*", "close-all: no exchange account could be read — nothing was closed; "
                                      "check the positions at the exchanges")
    elif _RUN["first_err"] is None:
        _RUN["first_err"] = "no exchange is bound — nothing to close"


def _record_stopped(e):
    """The run ended in an exception: what it left open is unknown, and nothing else says so (audit ma-ui-026 十五-2)."""
    logging.error(f"close-all: stopped part-way ({type(e).__name__}: {e})")
    _record_order_error("*", venue_of(os.environ.get("BLAVE_ACCOUNT") or "*"),
                        f"close-all: stopped part-way ({type(e).__name__}) — check the positions at the exchange")


def _last_record():
    try:
        from lib.winreplace import load_json
        rec = load_json(LAST_PATH, encoding="utf-8")
    except (OSError, ValueError, ImportError):
        return {}
    return rec if isinstance(rec, dict) else {}


def _carry_prior(prev):
    """A close-and-unbind waits for the result of its own --request-id; a plain close-all right after it writes
    LAST_PATH before the runtime read that one. Its verdict goes along as `prior`, through every plain run after it
    (command_listener._unbind_result judges by both). When each account was last closed goes along too, through every
    run: a close of other accounts takes this record's place (lib.portfolio._closed_all_since)."""
    global _PRIOR
    _PRIOR = None
    _CLOSED_SINCE.clear()
    since = prev.get("closed_since")
    _CLOSED_SINCE.update(since if isinstance(since, dict) else {})
    if _stamp(prev, "started_at") and isinstance(prev.get("venues"), list):
        _CLOSED_SINCE.update({v: prev["started_at"] for v in prev["venues"] if isinstance(v, str)})
    if REQUEST_ID is not None:
        return
    if prev.get("request_id") is not None:
        _PRIOR = {k: prev.get(k) for k in ("request_id", "done_at", "ok", "unconfirmed")}
    elif isinstance(prev.get("prior"), dict):
        _PRIOR = prev["prior"]


def _load_cap_queued(prev, now):
    """This run's _CAP_QUEUED: the previous record's holds not yet over."""
    _CAP_QUEUED.clear()
    got = prev.get("capital_hold_until") if isinstance(prev, dict) else None
    for k, t in (got.items() if isinstance(got, dict) else ()):
        try:
            if float(t) > now:
                _CAP_QUEUED[str(k)] = float(t)
        except (TypeError, ValueError):
            continue


def _capital_hold_until(sent_at):
    """When a 群益 close sent at `sent_at` with no report stops holding the next one."""
    until = sent_at + CAPITAL_QUEUED_HOLD_S
    try:
        from lib import tw_clock
        queued = tw_clock.queued_until(sent_at)
    except Exception:
        queued = None
    return max(until, float(queued) + CAPITAL_SETTLE_S) if queued else until


def _park_rows(path):
    """A TW broker's parked rows, the side file a refused save leaves laid over the park file
    (lib/president_vault.park_rows); a half-updated workspace's lib reads the park file alone."""
    from lib import president_vault
    rows = getattr(president_vault, "park_rows", None)
    if rows is not None:
        return rows(path)
    from lib.winreplace import load_json
    try:
        return load_json(path, encoding="utf-8") or {}
    except FileNotFoundError:
        return {}


def _capital_parked():
    return _park_rows(CAPITAL_PENDING_PATH)


def _close_unclaimed(vid, keys):
    """The `keys` of a TW broker whose book row a parked close is still to come off: the
    reconciler's claim books it once the account shows it (book_late_fill), so a row zeroed before
    that turns into the reverse position. Only a parked order that would leave its contract month
    flat, all of the row or its last one alone (reconciler._claimed_part; 富邦: any one, _fubon_part) — which is how this run
    found or left the account; any other row cannot be claimed against it. An unreadable park
    file: all of them (what it holds is unknown)."""
    import lib.portfolio as _pf
    path = getattr(_pf, "_PENDING_SENT_PATHS", {}).get(venue_of(vid))
    if not path or not keys:
        return set()
    waiting = set()
    try:
        for k, row in _park_rows(path).items():
            expected = row.get("months_expected") or {}   # 統一's row is one contract, the others' one root
            nets = [row["net_expected"]] if "net_expected" in row else expected.values()
            legs = row.get("legs") or []
            parts = [row["lots"], *(l["lots"] for l in (legs if _FUBON and venue_of(vid) == _FUBON else legs[-1:]))]
            if any(n and abs(float(n) + float(lots)) < 1e-9 for n in nets for lots in parts):
                waiting.add(row.get("root") or k)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        logging.error(f"[{vid}] parked orders unreadable ({type(e).__name__}) — the book is not zeroed")
        return set(keys)
    return waiting & set(keys)


def _capital_close_queued(key, now=None):
    """(held, until): a 群益 close of `key` that 群益 took and has not reported may still sit
    queued to the open — under sNewClose=2 a second close fills beside it as the reverse position.
    Sent by the reconciler (its park file, bounded like its own _row_queued: a pre-open leg to the
    open plus settle, a broker_ack close to its send plus CAPITAL_QUEUED_HOLD_S) or by an earlier
    flatten (_CAP_QUEUED). until = when it may be sent again; None = not known (park file
    unreadable: held, the user is told to close it at 群益)."""
    now = time.time() if now is None else now
    try:
        row = _capital_parked().get(key) or {}
    except (OSError, ValueError, AttributeError):
        return True, None
    until = 0.0
    for l in row.get("legs") or [] if isinstance(row, dict) else []:
        try:
            if l.get("queued_until"):
                until = max(until, float(l["queued_until"]) + CAPITAL_SETTLE_S)
            elif l.get("broker_ack") and l.get("intent") == "reduce":
                until = max(until, float(l.get("at") or 0) + CAPITAL_QUEUED_HOLD_S)
        except (TypeError, ValueError, AttributeError):
            continue
    if key in _CAP_QUEUED:
        until = max(until, _CAP_QUEUED[key])
    return (True, until) if until > now else (False, None)


def _next_open(now):
    """The open an order sent `now` may be queued to; None in session or with no clock to ask."""
    try:
        from lib import tw_clock
        return tw_clock.queued_until(now)
    except Exception:
        return None


def _unreadable_hold(venue, path, key, side, now):
    """The park file does not tell what is parked: (held, until, why, as _close_held) by the reconciler's own rule for that
    (reconciler._unread_known: what does read, and the sends beside it) — a close not reported holds this one CAPITAL_QUEUED_HOLD_S
    from its send, or to the open it was sent before. In a shut market held to the open whatever is known."""
    at = _next_open(now)
    until, why, sign = float(at) + SINOPAC_SETTLE_S if at else 0.0, "unreadable", -1.0 if side == "long" else 1.0
    try:
        rec = _reconciler()
        try:
            rec._pending_sent(path)   # it reads, and only a send waits beside it
        except rec.PendingUnreadable:
            pass
        rows = rec._unread_known(path, venue, key, sign)
        beyond = venue != venue_traits.PRESIDENT or rec._president_close_waits(key, sign, rows.items(), rec._president_nets())
        for k, row in rows.items():
            for l in row.get("legs") or []:
                if float(l.get("lots") or 0) * sign <= 0:
                    continue
                if l.get("queued_until"):
                    t = float(l["queued_until"]) + SINOPAC_SETTLE_S
                elif beyond and (_outcome_open(l) if venue == venue_traits.PRESIDENT else l.get("broker_ack")):
                    t = float(l["at"]) + (rec.CLOSE_HOLD_S + SINOPAC_SETTLE_S if rec._close_short(l) else CAPITAL_QUEUED_HOLD_S)
                else:
                    continue
                if t > now:
                    until, why = max(until, t), "unreadable" if k == "?" and why == "unreadable" else None
    except Exception as e:   # half-updated workspace, a read that failed: 群益 has no other guard against a second close
        logging.error(f"[{venue}] {key}: what is parked is not known ({type(e).__name__}: {e})")
        if venue == venue_traits.CAPITAL and not at:
            return True, None, None
    return (True, until, why if at else "out") if until > now else (False, None, None)


def _unread_gone(vid, key, side):
    """(the bot's lots a close sent before took off the account with no report, for its row: (the park id of that close, said
    before, what to call once the row is written)): they count as filled (reconciler._unread_filled) — closing them again takes
    the user's. No row (None) when the park file reads: the claim books them, nothing is wrong. (0.0, None) when not known."""
    venue = venue_of(vid)
    path = {venue_traits.CAPITAL: CAPITAL_PENDING_PATH, _SINOPAC: SINOPAC_PENDING_PATH, venue_traits.PRESIDENT: PRESIDENT_PENDING_PATH,
            _FUBON: FUBON_PENDING_PATH}.get(venue)
    if not path:
        return 0.0, None
    try:
        rows = _park_rows(path)
        if not rows:
            return 0.0, None
    except (OSError, ValueError):
        rows = None
    try:   # None: not read — what was counted before still holds
        nets = _president_base() if venue == venue_traits.PRESIDENT else {venue_traits.CAPITAL: _capital_base, _SINOPAC: _sinopac_base, _FUBON: _fubon_base}[venue](key)
        rec, sign = _reconciler(), -1.0 if side == "long" else 1.0
        gone = rec._unread_filled(path, venue, key, sign, nets, rows)
        return gone, (*rec._filled_to_tell(path, key, sign), lambda: rec._filled_told(path, key, sign)) if gone and rows is None else None
    except Exception as e:
        logging.error(f"[{vid}] {key}: whether the close before filled is not known ({type(e).__name__}: {e})")
        return 0.0, None


def _sinopac_close_queued(key, side, now=None):
    """(held, until, why, as _close_held): a 永豐 close of `key` that did not fill. Sent before the open it may
    sit queued: whether 永豐 refuses a second one beside it is not known, so held to that open plus settle, as the
    reconciler's own gate and _row_queued — a canceled one too: its row stays parked till then, and a second
    one's fill could not be told from it. Sent in session, outcome not known: held until the reconciler has read the account after it
    and seen it unmoved (the row's `unmoved_at`), SINOPAC_READ_WAIT_S at most (no reconciler running)."""
    now = time.time() if now is None else now
    until, out = 0.0, False
    try:
        row = _park_rows(SINOPAC_PENDING_PATH).get(key) or {}
        for l in row.get("legs") or []:
            if l.get("intent") != "reduce":
                continue
            if l.get("queued_until"):
                until = max(until, float(l["queued_until"]) + SINOPAC_SETTLE_S)
                out = out or l.get("status") == "unknown" or bool(l.get("broker_ack"))
            elif l.get("broker_ack") and float(row.get("unmoved_at") or 0) <= float(l["at"]):
                until, out = max(until, float(l["at"]) + SINOPAC_READ_WAIT_S), True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return _unreadable_hold(_SINOPAC, SINOPAC_PENDING_PATH, key, side, now)
    return (True, until, None if out else "ended") if until > now else (False, None, None)


def _fubon_close_queued(key, side, now=None):
    """(held, until, why, as _close_held): a 富邦 close of `key` whose end is not known, by the reconciler's own rule
    (reconciler._fubon_close_until). "beside": the user holds lots in that month too — held CAPITAL_QUEUED_HOLD_S.
    Else until the reconciler has read the account unmoved since, SINOPAC_READ_WAIT_S at most (no reconciler running)."""
    now = time.time() if now is None else now
    try:
        row = _park_rows(FUBON_PENDING_PATH).get(key)
        if not row:
            return False, None, None
        until, why = _reconciler()._fubon_close_until(key, -1.0 if side == "long" else 1.0, row, _fubon_base(key),
                                                      SINOPAC_READ_WAIT_S, now)
    except Exception:   # the park file, or the book
        return _unreadable_hold(_FUBON, FUBON_PENDING_PATH, key, side, now)
    return (True, until, "beside" if why == "beside" else None) if until else (False, None, None)


def _president_over(code):
    """lib/president_vault.order_over: the order ended, the lots are still open."""
    from lib import president_vault
    over = getattr(president_vault, "order_over", None)   # a half-updated lib: as not known
    return bool(over and over(code))


def _outcome_open(result):
    """The broker took this close and has not said how it ended."""
    if not isinstance(result, dict) or float(result.get("executed_qty") or 0):
        return False
    return result.get("status") == "unknown" or (
        result.get("status") == "sent" and result.get("broker_status") not in _SJ_FINAL
        and not _president_over(result.get("statuscode")))


def _rest_open(result):
    """Some lots of this close filled, and the broker has not said the rest is over."""
    return isinstance(result, dict) and float(result.get("executed_qty") or 0) > 0 and result.get("broker_status") not in _SJ_FINAL \
        and not _president_over(result.get("statuscode"))


def _part_filled(vid, key, side):
    """A close of `key` that filled in part is still parked: the strategy's, or this one."""
    path = {venue_traits.CAPITAL: CAPITAL_PENDING_PATH, _SINOPAC: SINOPAC_PENDING_PATH, venue_traits.PRESIDENT: PRESIDENT_PENDING_PATH,
            _FUBON: FUBON_PENDING_PATH}.get(venue_of(vid))
    try:
        return any(l.get("part_filled") and l.get("intent") == "reduce" and float(l.get("lots") or 0) * (-1 if side == "long" else 1) > 0
                   for r in _park_rows(path).values() if r.get("root") == key for l in r.get("legs") or [])
    except Exception as e:   # not known: the row goes without it
        logging.warning(f"[{vid}] {key}: whether a parked close filled in part is not known ({type(e).__name__})")
        return False


def _president_close_queued(key, side, now=None, book=None):
    """(held, until, why, as _close_held): a 統一 order that closes `key`'s `side`, sent before the open and not
    filled: held to that open plus settle, a canceled one too (_sinopac_close_queued). 統一 refuses a close beyond the lots held
    (9868) but not one that takes the user's own lots of the month. In session only that is held back: the account
    held more than the bot's `book` lots before a close whose outcome is not known, until the claim settles it,
    CAPITAL_QUEUED_HOLD_S at most, about 2 minutes for one never answered (the claim's own bounds; no reconciler running)."""
    now = time.time() if now is None else now
    until, out = 0.0, False
    try:
        for row in _park_rows(PRESIDENT_PENDING_PATH).values():
            for l in (row.get("legs") or []) if row.get("root") == key else []:
                if (float(l["lots"]) < 0) != (side == "long"):
                    continue
                if l.get("queued_until"):
                    until, out = max(until, float(l["queued_until"]) + PRESIDENT_SETTLE_S), out or _outcome_open(l)
                elif book and _outcome_open(l) and abs(float(row["net_expected"])) > float(book) + 1e-9:
                    rec = _reconciler()   # one never answered: the claim settles it that soon
                    until, out = max(until, float(l["at"]) + (rec.CLOSE_HOLD_S + PRESIDENT_SETTLE_S if rec._close_short(l) else CAPITAL_QUEUED_HOLD_S)), True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return _unreadable_hold(venue_traits.PRESIDENT, PRESIDENT_PENDING_PATH, key, side, now)
    return (True, until, None if out else "ended") if until > now else (False, None, None)


def _marker_closes(key, signed_diff, books, own):
    """{"reduce_only": …} of an order in flight, by the book it trades on (its marker names only the side); {} = not known."""
    import lib.portfolio as _pf
    if not own or not books or not signed_diff:
        return {}
    try:
        sides = {r["side"] for vid in books for k, r in _pf.ledger_positions(vid).items() if k == key and r.get("size")}
    except Exception:
        return {}
    return {"reduce_only": (float(signed_diff) < 0) == ("long" in sides)} if len(sides) == 1 else {} if sides else {"reduce_only": False}


# what a close-all left open for a record of Blave's own, not for the exchange: the pages print the sentence as it is (designer,
# 028-money-strings-2026-12-23 §5.2, §5.3; the file keeps 200 characters, the prefix among them)
KIND_CLOSE_UNCLEAR = "close_book_unclear"
_CLOSE_SAY = {
    "account": {"zh": "這個標的沒有平倉：舊紀錄分不出是哪個帳戶的。到交易所或券商 app，平掉不是你開的部位。",
                "cn": "这个标的没有平仓：旧记录分不出是哪个账户的。到交易所或券商 app，平掉不是你开的仓位。",
                "en": "This symbol wasn't closed: an old record doesn't name the account. "
                      "In your exchange or broker app, close anything you didn't open."},
    "none": {"zh": "這個標的沒有平倉：帳本可能少記一筆，分不出哪些是 Blave 開的。到交易所或券商 app，平掉不是你開的部位。",
             "cn": "这个标的没有平仓：账本可能少记一笔，分不出哪些是 Blave 开的。到交易所或券商 app，平掉不是你开的部位。",
             "en": "This symbol wasn't closed: the book may be missing a fill, so Blave can't tell which part is its own. "
                   "In your exchange or broker app, close anything you didn't open."},
    "more": {"zh": "帳本可能少記一筆，這個標的可能沒平完。到交易所或券商 app 核對，剩下不是你開的就平掉。",
             "cn": "账本可能少记一笔，这个标的可能没平完。到交易所或券商 app 核对，剩下不是你开的就平掉。",
             "en": "The book may be missing a fill, so this symbol may not be fully closed. "
                   "Check your exchange or broker app and close anything left that you didn't open."},
    "unread": {"zh": "這個標的沒有平倉：讀不到先前的平倉紀錄。到交易所或券商 app，平掉不是你開的部位。",
               "cn": "这个标的没有平仓：读不到先前的平仓记录。到交易所或券商 app，平掉不是你开的部位。",
               "en": "This symbol wasn't closed: Blave can't read the record of earlier closes. "
                     "In your exchange or broker app, close anything you didn't open."},
    # spot, {coin}: an old record (designer exec-failed-and-app-stop-copy §6)
    "no_quantity": {"zh": "{coin} 沒有賣：紀錄裡沒有數量，分不出哪些是 Blave 的。要賣就自己到交易所賣。",
                    "cn": "{coin} 没有卖：记录里没有数量，分不出哪些是 Blave 的。要卖就自己到交易所卖。",
                    "en": "{coin} wasn’t sold. The record has no amount, so Blave can’t tell which part is its own. To sell it, use the exchange."}}


# portfolio_config.json did not read: which rule the account trades by is told by something else, or not at all
_CONFIG_SAY = {
    "none": {"zh": "沒有平倉：讀不到下單設定，分不出哪些部位是 Blave 開的。到交易所或券商 app，平掉不是你開的部位。",
             "cn": "没有平仓：读不到下单设置，分不出哪些仓位是 Blave 开的。到交易所或券商 app，平掉不是你开的仓位。",
             "en": "Nothing was closed: Blave can't read the order settings to tell which positions are its own. "
                   "In your exchange or broker app, close anything you didn't open."},
    "more": {"zh": "可能沒平完：讀不到下單設定，只平 Blave 紀錄裡的部位。到交易所或券商 app 核對，剩下不是你開的就平掉。",
             "cn": "可能没平完：读不到下单设置，只平 Blave 记录里的仓位。到交易所或券商 app 核对，剩下不是你开的就平掉。",
             "en": "May not be fully closed: order settings are unreadable, so Blave only closes what it recorded. "
                   "Check your exchange or broker app and close anything left that you didn't open."}}


CLAIM_WAIT_S = 10   # one claim: an account read already taken, the park file and a line of the log
_HELD = contextlib.ExitStack()   # the locks of this run the reconciler looks at, until its result is written


def _hold(which, path):
    """Not had: the run goes on, as before there was such a lock."""
    try:
        import lib.portfolio as _pf
        if path and hasattr(_pf, which):   # not in an older lib
            _HELD.enter_context(_pf._file_lock(getattr(_pf, which)(path), CLAIM_WAIT_S))
    except Exception as e:
        logging.warning(f"close-all: {which}({path}) not had ({type(e).__name__}: {e})")


def _hold_claims(vid):
    """No parked order of this TW broker is claimed from here to the end of the run (lib/portfolio.close_all_lock_path). One being claimed
    right now is waited for: it is in the book read next."""
    import lib.portfolio as _pf
    _hold("close_all_lock_path", getattr(_pf, "_PENDING_SENT_PATHS", {}).get(venue_of(vid)))


def _claim_rows(pf):
    if not hasattr(pf, "claim_unvenued_rows"):
        return
    try:
        # rows from before books were per venue belong to the venue the machine
        # trades on — never to every bound venue (a second venue's same symbol
        # is the user's)
        pf.claim_unvenued_rows()
    except Exception as e:
        logging.error(f"close-all: could not claim rows without a venue ({e})")


def _rows_unplaced(pf, env):
    """Is a book row still nobody's (no venue), with several venues or accounts bound? Each of their books counts it."""
    if len(_venues(env)) < 2 and not _several_here():
        return False
    seed = _load_ledger_seed()
    since = (seed.get("account_seeded_at") or {}).get(pf.book_venue()) or ""   # this account's own baseline came later: not counted
    return any(r.get("venue") is None and str(r.get("ts") or "") >= since for r in seed["symbols"].values())


def _config_unread(pf, e, env):
    """portfolio_config.json is there and does not read (`e`): (is the book to be closed by, errors said). Only the
    bot's own book is ever closed then, never the account. The last round vouches for both — the machine is on its own
    book, and the book has its baseline: closed as with a good file. The baseline's own mark vouches for the book
    alone: closed, and what the account may hold besides is said. Neither, or a row of the book that could be any
    venue's (its venue is told by the routes in that file): nothing is closed, and that is said."""
    if hasattr(pf, "close_all_vouched"):   # what the notice of an unreadable file sends the user here by
        sure, ready = pf.close_all_vouched(len(_venues(env)) > 1 or _several_here(), lambda: _claim_rows(pf))
    else:   # an older lib
        sure = hasattr(pf, "last_round_on_book") and pf.last_round_on_book()
        ready = sure or hasattr(pf, "book_ready") and pf.book_ready({})
        if ready:
            _claim_rows(pf)
            if _rows_unplaced(pf, env):
                sure = ready = False
    logging.error(f"close-all: portfolio_config.json does not read ({type(e).__name__}: {e}) — "
                  + ("only the bot's own book is closed" if ready else "nothing vouches for the book, nothing closed"))
    if not sure:
        lang = getattr(pf, "_machine_lang", lambda: "zh")()
        bound = _venues(env)   # one account bound: the row is its own (a paper account's is not a real-money notice)
        whose = os.environ.get("BLAVE_ACCOUNT") or (bound[0] if len(bound) == 1 and not _several_here() else "*")
        _record_order_error("*", venue_of(whose), "close-all: " + _CONFIG_SAY["more" if ready else "none"][lang],
                            extra={"kind": KIND_CLOSE_UNCLEAR})
    return bool(ready), 0 if sure else 1


def _say_unclear(key, vid, what, coin=None):
    """`coin`: on the row with `reason`, for the pages' own words."""
    import lib.portfolio as _pf
    _record_order_error(key, vid, "close-all: " + _CLOSE_SAY[what][_pf._machine_lang()].replace("{coin}", coin or ""),
                        extra={"kind": KIND_CLOSE_UNCLEAR, **({"reason": what, "coin": coin} if coin else {})})


def _by_the_account(pf, vid, env, parked, ledger, spot_book, unclosed):
    """A fill the book may miss (lib.portfolio.book_check_for_close): `ledger` and `spot_book` take what the account says
    the bot has; a symbol that cannot be told from the user's own is left out of them and stays open. Returns the errors said."""
    rows, none, more = _past_rate_limit(vid, lambda: pf.book_check_for_close(vid, env, set(parked or ())))
    for k in set(rows) | none:
        book, sym = (spot_book, k[:-5]) if k.endswith("@spot") else (ledger, k)
        book.pop(sym, None)
        if rows.get(k):
            book[sym] = rows[k]
    unclosed |= none
    for k in sorted(none | more):
        logging.error(f"[{vid}] {k}: the book may miss a fill and the account does not tell which part is the bot's — "
                      + ("not closed" if k in none else "the bot may hold more than is closed"))
        _say_unclear(k, vid, "none" if k in none else "more")
    return len(none | more)


def _check_by_hand(pf, vid, key, row):
    """The row for a book line of such a venue that is not closed, as it cannot be read: their words for it (lib/portfolio._CHECK_IT). Whose the rest is does not matter to them here;
    Blave's own stop, where one may still stand, is to go too, or it closes theirs."""
    base = key[:-4] if key.endswith(("USDT", "USDC")) else key
    say = pf._CHECK_IT[pf._machine_lang()]["stops" if pf._own_stops_standing(key, row["side"], vid, unread=True) else None]["yes"]
    return "close-all: " + say.replace("{qty}", f"{pf._plain(row['qty'])} {base}").strip()


def _what_stops_closed(pf, vid, env, ledger, unclosed, asked):
    """A venue whose stops close Blave's share only (lib.venue_wiring.close_all_share): what they closed comes off
    `ledger`, or the close would take the user's own. One nobody knows of is parked, its symbol stays open and goes into
    `asked` ({key: its row's `asked`, and the side}). Returns the errors said."""
    try:
        from lib.venue_wiring import close_all_share
    except ImportError:   # an older lib has no such venue
        return 0
    if not venue_traits.has(venue_of(vid), "stops_follow_book"):
        return 0
    errors = 0
    for key, row, e in close_all_share(vid, env, importlib.import_module(f"lib.order_{venue_of(vid)}"), ledger):
        unclosed.add(key)
        if row.get("asked"):
            asked[key] = {**row["asked"], "side": row["side"]}
        if e is None:
            continue
        errors += 1
        sign = -1 if row["side"] == "long" else 1
        u = _unknown_outcome(e, vid, key, getattr(e, "client_order_id", None))
        if u is None:
            logging.error(f"[{vid}] {key}: what its stops closed is not known ({e}) — not closed")
            _record_not_closed(key, vid, e, _check_by_hand(pf, vid, key, row))
            continue
        pf.park_or_halt(key, vid, u, sign * _book_cost(row, u.sent_qty, 0), True, sign=sign)
        _note(vid, key, "unconfirmed")
    return errors


def _held_by_side(vid, positions, months=None, month_of=None):
    """{(key, side): lots on the account}. `months` ({key: the book's contract months}, 群益: its read brings every month):
    another month is no part of it, as in the reconciler's read — counted here, the bot's own lots would look closed there."""
    held = {}
    for p in positions or []:
        try:
            sym = str(p.get("symbol") or "").replace("-", "").upper()
            k = (_book_key(vid, sym), p.get("side"))
            if month_of and (months or {}).get(k[0]) is not None and month_of(sym) not in months[k[0]]:
                continue
            held[k] = held.get(k, 0.0) + float(p.get("size") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
    return held


def _own_beside(vid, ledger, positions, out, months=None, month_of=None):
    """{key: lots the account holds beside the bot's on that side} into `out`, for the rows the book has a quantity of.
    A book whose month is a guess is left out: the reconciler nets every month of it, longs against shorts, and notes its
    own first read instead."""
    held = _held_by_side(vid, positions, months, month_of)
    for k, led in ledger.items():
        if month_of and months is not None and months.get(k) is None:
            continue
        if led.get("qty") and not led.get("legacy"):
            out[k] = held.get((k, led.get("side")), 0.0) - float(led["qty"])


def _own_asked(vid, asked, positions, unsettled):
    """For what the user has not answered for yet, {key: the record lib.portfolio works out their own from once it is known
    what the stops closed}. unsettled = keys with an order of unknown outcome besides."""
    held = _held_by_side(vid, positions)
    return {k: {**{f: a[f] for f in ("since", "at", "ids", "fired", "qty")}, "own": round(held.get((k, a["side"]), 0.0) - a["left"], 12),
                **({"lost": True} if k in unsettled else {})} for k, a in asked.items()}


def _left_by_hand(vid, key, led, held, sure=False):
    """What is left of the bot's book row `led` once what the user closed by hand since the last close-all is off it; its
    whole quantity when nothing says so. `sure`: lib.portfolio.lost_at_close said so, by two reads."""
    import lib.portfolio as _pf
    left = _pf.left_by_hand(vid, key, led, held, **({"sure": True} if sure else {})) if hasattr(_pf, "left_by_hand") else None   # an older lib: no such record
    if left == 0:
        _pf.note_book_change(vid, key, led["side"], float(led["qty"]), 0.0, "closed_by_hand")
    return float(led["qty"]) if left is None else left


LOOK_AGAIN_S = (5.0, 11.0, 19.0)   # when each more read is, counted from the first: for every symbol and exchange together
LOOK_AGAIN_TW_S = 30   # a TW broker's worker reads no sooner than 20 s after it is asked: looked for every 2 s, up to this
STILL_GAPS_S = (0.0, 2.0, 3.0, 5.0)   # before each read after a close of less than the book; an exchange may show the old size for 10 s (lib.portfolio._LEFT_READ_S)
_NOT_READ_YET = {
    "zh": "{symbols} 還沒讀到最新的部位，這次沒有平倉。先到 {venue} app 核對部位。Blave 的還在，就過 1 分鐘再跟 AI 說「全部平倉」。",
    "cn": "{symbols} 还没读到最新的仓位，这次没有平仓。先到 {venue} app 核对仓位。Blave 的还在，就过 1 分钟再跟 AI 说「全部平仓」。",
    "en": "Not closed: {symbols}. Blave hasn’t read the latest positions yet. Check {venue}’s app first. "
          "If Blave’s part is still open, tell the AI “close all positions” again after 1 minute."}
_NOT_READ_YET_TW = ("還沒讀到最新的部位，這次沒有平倉。到{broker} app 看過委託再平。 / "
                    "not closed: the latest positions have not been read yet. Check orders in the broker app before closing there.")


def _lag_text(vid):
    broker = _broker(vid) if venue_traits.has(venue_of(vid), "hand_wired") else "券商"
    return "close-all: " + _NOT_READ_YET_TW.replace("{broker}", broker)


def _read_at(acct):
    """When the snapshot behind this read began; None = every call reads the account."""
    return acct.get_query_started_at() if hasattr(acct, "get_query_started_at") else None


def _rows_of(vid, acct, env, months=None, sends=True):
    rows = _past_rate_limit(vid, lambda: acct.get_positions(env) if months is None else acct.get_positions(env, book_months=months), sends)
    return [{"symbol": s, **(v if isinstance(v, dict) else {})} for s, v in rows.items()] if isinstance(rows, dict) else rows


def _look_again(pf, env, later, settle_end):
    """Yields (its key, its row of `later`, how, held, its position rows) as another read settles one: 'lost' = two in a row
    show the same missing, 'as_is' = nothing is, or it closes as ever. The rest stays in `later`; one the caller puts back is
    read again. An agent turn's settle_end ends it too: that wait is part of its one budget. Raises _Resumed."""
    began = time.time()
    due = {v: tuple(range(2, LOOK_AGAIN_TW_S + 1, 2)) if venue_traits.has(venue_of(v), "hand_wired") else LOOK_AGAIN_S for v, _ in later}
    end = began + max([d[-1] for d in due.values()], default=0) + 1
    end = end if settle_end is None else min(end, settle_end)
    for vid in sorted(due):
        if venue_traits.has(venue_of(vid), "hand_wired"):
            _refresh_snapshot(vid, close=True)
    for at_s in sorted({s for d in due.values() for s in d}):
        vids = [v for v in sorted(due) if at_s in due[v] and any(k[0] == v for k in later)]
        if not vids:
            continue
        if max(time.time(), began + at_s) > end:
            return
        time.sleep(max(0.0, began + at_s - time.time()))
        _RATE_LIMIT["waited"] = True
        _still_paused()
        for vid in vids:
            mine = {k: r for k, r in later.items() if k[0] == vid}
            one = next(iter(mine.values()))
            acct, at = one["acct"], None
            try:
                at = _read_at(acct)
                if at is not None and at <= (one["at"] or 0):
                    continue   # the same snapshot
                rows = _rows_of(vid, acct, env, one["months"])
                held = _held_by_side(vid, rows, *one["of"])
            except _Resumed:
                raise
            except Exception as e:
                logging.warning(f"[{vid}] close-all: the positions were not read again ({type(e).__name__}: {e})")
                for r in mine.values():
                    r["held"] = None   # two in a row
                continue
            for k, r in mine.items():
                now, was = held.get((k[1], r["side"]), 0.0), r["held"]
                r.update(held=now, at=at, why=pf.lost_at_close(vid, k[1], r["row"], now) if now > 0 else "unread")
                how = "as_is" if r["why"] is None else "lost" if r["why"] == "lost" and was is not None and abs(now - was) <= max(1e-9, 1e-6 * now) else None
                found = _rows_for(vid, rows, k[1], r["side"])
                if how and found:
                    del later[k]
                    yield k, r, how, now, found


def _rows_for(vid, rows, key, side):
    return [p for p in rows if p.get("side") == side and _book_key(vid, str(p.get("symbol") or "").replace("-", "").upper()) == key]


def _stops_back(vid, order, env, key, side):
    """Read again before it closes: its stops, taken off for that close (_what_stops_closed), stand again meanwhile."""
    if venue_traits.has(venue_of(vid), "stops_follow_book") and hasattr(order, "put_back_unclosed"):
        from lib.venue_wiring import split_key
        order.put_back_unclosed(env, split_key(key)[0], side)   # never raises; what cannot be put back is told


def _stops_off_again(pf, vid, key, at, env, held, unclosed, asked_by):
    """Right before the close _look_again settled: its stops off once more, and what one closed meanwhile comes off its row in
    at["ledger"]. Returns (errors, what the account holds now, its position rows, None); or, not closed now, (errors, None, None,
    why): 'again' = to be read again, 'gone' = a stop closed all of it, 'asked' = the user is asked what one closed."""
    if not venue_traits.has(venue_of(vid), "stops_follow_book"):
        return 0, held, None, None
    # all that its stops closed since the book began comes off each time: from the whole row, not from what the first time left
    ledger, asked, was = {key: dict(at["whole"])}, {}, float(at["row"]["qty"])
    errors = _what_stops_closed(pf, vid, env, ledger, unclosed, asked)
    if asked or key not in ledger:
        if asked:
            row = _own_asked(vid, asked, [], ())[key]
            own = pf.agreed_own(vid, key, at["row"])
            if own is not None and own is not False:   # 0.0 in (None, False) is True
                row.update(own=own, known=True)   # what the user holds, not what was read beside the book
            else:
                row["own"] = round(held - asked[key]["left"], 12)
            asked_by.setdefault(vid, {})[key] = row
        return errors, None, None, "asked" if errors or asked else "gone"
    try:
        rows = _rows_of(vid, at["acct"], env, at["months"])
        now = _held_by_side(vid, rows, *at["of"]).get((key, at["side"]), 0.0)
    except Exception as e:   # _Resumed too: _look_again ends on it
        logging.warning(f"[{vid}] {key}: the position was not read again ({type(e).__name__}: {e})")
        rows, now = [], None
    qty = float(ledger[key]["qty"])
    if now is None or abs(now + was - qty - held) > max(1e-9, 1e-6 * held) or not _rows_for(vid, rows, key, at["side"]):
        at["held"] = now
        _stops_back(vid, at["order"], env, key, at["side"])
        return errors, None, None, "again"
    at["row"] = at["ledger"][key] = ledger[key]
    return errors, now, _rows_for(vid, rows, key, at["side"]), None


def _not_read_yet(pf, later, unclosed_by, own_by, resumed=False):
    """What _look_again did not settle is not closed: its book and stops stay, and the user is told. Returns the rows written."""
    bad = 0
    for vid in sorted({v for v, _ in later}):
        keys = sorted(k for v, k in later if v == vid)
        for k in keys:
            unclosed_by[vid].add(k)
            own_by[vid][k] = pf.agreed_own(vid, k, later[(vid, k)]["row"])   # not by this read: it may show less already
            if resumed:
                _record_not_closed(k, vid, _Resumed(RESUMED), "")
                bad += 1
            else:
                _note(vid, k, "snapshot_lag")
        if resumed:
            continue
        logging.error(f"[{vid}] {','.join(keys)}: the account shows less than the bot and the user are known to hold — not closed")
        label = venue_traits.get(venue_of(vid), "label") or vid
        text = _NOT_READ_YET[pf._machine_lang()]
        _record_order_error(",".join(keys), vid, _lag_text(vid) if venue_traits.has(venue_of(vid), "hand_wired") else
                            "close-all: " + text.replace("{symbols}", (", " if text is _NOT_READ_YET["en"] else "、").join(keys)).replace("{venue}", label),
                            {"kind": "manual_close_required", "symbols": ",".join(keys), "reason": "snapshot_lag"})
        bad += 1
    return bad


def _still_there(env, part_closed, closed_by, unclosed_by, own_by):
    """Closed by less than the book, as the account showed no more: read once more, for each exchange together. What shows more
    than was to be left there keeps its book, so its stops stay; so does what cannot be read. Nothing is sent, so 啟動下單
    pressed meanwhile changes nothing here. In an agent turn too it waits the whole STILL_GAPS_S: a read cut short tells the
    user that a closed position is open. Returns the rows written."""
    bad = 0
    for vid in sorted({v for v, _ in part_closed}):
        mine = {k: r for (v, k), r in part_closed.items() if v == vid and k not in unclosed_by[vid]}
        for gap in STILL_GAPS_S if mine else ():
            if gap:
                time.sleep(gap)
                _RATE_LIMIT["waited"] = True
            try:
                held = _held_by_side(vid, _rows_of(vid, next(iter(mine.values()))[4], env, sends=False))
            except Exception as e:
                logging.warning(f"[{vid}] close-all: the positions were not read after the closes ({type(e).__name__}: {e})")
                continue
            mine = {k: r for k, r in mine.items() if held.get((k, r[0]), 0.0) > r[3] + max(1e-9, 1e-6 * r[2])}
            if not mine:
                break
        for k, (side, got, book, _, _, own) in sorted(mine.items()):
            logging.error(f"[{vid}] {k}: closed {got:g} of {book:g}, and the account is not seen to hold none of the rest — its book stays")
            closed_by[vid].discard(k)
            unclosed_by[vid].add(k)
            own_by[vid][k] = own
            _note(vid, k, "partial")
            _record_order_error(k, vid, f"close-all: {k} 未平完(成交 {got:g} / {book:g}),剩下的仍是 Blave 的部位")
            bad += 1
    return bad


def _unread_arg(pf, unread):
    """For spot_less_words and tell_close_left. An older lib has no words for it and does not take it: said as before."""
    return {"unread": True} if unread and hasattr(pf, "_SPOT_UNREAD") else {}


def _say_left(pf, vid, kept):
    """Closed by less than the book, the account having got smaller by the rest, and it still holds some: the user is told
    (lib.portfolio.tell_close_left) and the result says how much (`left`: `qty` the account keeps, `less` than the book was
    closed; spot: `unread` = sold_less_unread). Never fails the run."""
    for k, (side, lost, rest, worth, *unread) in sorted(kept.items()):
        try:
            said = pf.tell_close_left(vid, k, side, lost, worth, **_unread_arg(pf, any(unread)))
        except Exception as e:
            logging.error(f"[{vid}] {k}: that {rest:g} is left on the account was not told ({type(e).__name__}: {e})")
            said = bool(unread)   # spot: `only_sold_less` goes by these rows
        if said:
            _RUN.setdefault("left", []).append({"key": k, "venue": vid, "side": side, "qty": round(rest, 9), "less": round(lost, 9),
                                                     **({"unread": unread[0]} if unread else {})})
            logging.warning(f"[{vid}] {k}: closed {lost:g} less than the book; the account still holds {rest:g} — left to the user")


def _watch_hand_closes(vid, book, closed, unclosed, own, untold=()):
    """What this run left open goes on portfolio's watch (settle_hand_closes): the user is told to close it at the
    broker. `own` None = the positions were not read, so every row of the book is still open. `untold`: the keys where the
    account may show less already and nobody said so."""
    import lib.portfolio as _pf
    if not hasattr(_pf, "watch_hand_closes"):
        return
    try:
        rows = _pf.ledger_positions(vid) if book else {}
        still = set(book) if own is None else set(unclosed) & set(book)
        _pf.watch_hand_closes(vid, {k: (rows[k]["side"], (own or {}).get(k)) for k in still
                                    if (rows.get(k) or {}).get("qty") and not rows[k].get("legacy")}, set(closed) - still,
                              **({"untold": untold} if untold and _takes(_pf.watch_hand_closes, "untold") else {}))   # not in an older lib
    except Exception as e:
        logging.warning(f"[{vid}] what is left open was not noted ({type(e).__name__}: {e})")


def _rest_hold(venue, key):
    """Until when what is left of a close booked in part (reconciler._unexplained_park) may still fill, or None."""
    import lib.portfolio as _pf
    path = getattr(_pf, "_PENDING_SENT_PATHS", {}).get(venue)
    try:
        until = [float(r["hold_until"]) for k, r in (_park_rows(path).items() if path else ())
                 if r.get("rest") and r.get("hold_until") and (r.get("root") or k) == key]
    except (OSError, ValueError, TypeError, AttributeError):
        return None   # unreadable: each broker's own rule says so
    return max(until) if until and max(until) > time.time() else None


def _close_held(vid, key, side, book=None):
    """(held, until, why): is an earlier close of `key` still out, so that a second one must not go beside it (`book`: the
    lots the bot's book holds of it, None = no book). why, for a
    hold with none out: "ended" (the broker said the parked one is over, its row stays till the open) or "unreadable";
    "rest": the parked one was booked in part (_rest_hold); "out": in session, the park file does not tell (_unreadable_hold);
    "beside": 富邦's _fubon_close_queued."""
    venue = venue_of(vid)
    rest = _rest_hold(venue, key)
    if rest:
        return True, rest, "rest"
    if venue == venue_traits.CAPITAL:
        held, until = _capital_close_queued(key)
        if held and until is None:
            now, own = time.time(), _CAP_QUEUED.get(key, 0)
            held, until, why = _unreadable_hold(venue, CAPITAL_PENDING_PATH, key, side, now)
            if own > now and (until or not held):   # an earlier run's own hold can end after it: the later one is told
                return True, max(until or 0, own), why
            return held, until, why
        return held, until, None
    if venue == _SINOPAC:
        return _sinopac_close_queued(key, side)
    if venue == venue_traits.PRESIDENT:
        return _president_close_queued(key, side, book=book)
    if _FUBON and venue == _FUBON:
        return _fubon_close_queued(key, side)
    return False, None, None


def _waits_open(until, now):
    """The open a hold to `until` waits for, or None: in session, or a hold that ends before it."""
    at = _next_open(now)
    return at if at and until and until > at else None


def _shown(at, now, up=False):
    """Machine epoch -> the epoch of the minute the user is told, on the real clock; `up` for a time to press
    again (08:45:20 reads 08:46, or pressing on time would still be held)."""
    try:
        from lib import tw_clock
        at -= tw_clock.skew(now) or 0
    except Exception:
        pass
    return int(-(-at // 60) if up else at // 60) * 60


def _hm(at):
    return datetime.fromtimestamp(at, _TAIPEI).strftime("%H:%M")


def _broker(vid):
    """群益 / 統一 / 永豐, the name the pages use inside a sentence."""
    return (venue_traits.get(venue_of(vid), "label") or vid).replace("期貨", "")


# The rows of a TW close that is out or held back, for the pages and the platform to word by (kind, reason): the sentences are
# the designer's (close-rows-review-2026-12-23 §7.5), the level of each is decided there, never here.
#   close_unconfirmed / wait_open       sent before the open: open, until, accepted (False: the broker never answered)
#   close_unconfirmed / no_report       sent in session: until when it is known; close_waits_short: any of the four never
#                                       answered, or said a part filled and nothing of the rest, and the park record has it, about
#                                       2 minutes (reconciler.CLOSE_HOLD_S); part_filled: some lots of it, or of the close before
#                                       it still parked, did fill. The broker said it is over with only some filled: part_filled,
#                                       still_open and still_open_at from the start (_still_open_row), as the claim writes them later
#                                       (lib.portfolio.mark_park_released): told as "part of it is still open", never "not reported"
#   manual_close_required / queued      not sent, one is out: until; with `open` it is waiting for that open
#   manual_close_required / snapshot_lag  not sent, no read of the account since the one that is out (永豐, 富邦 in session)
#   manual_close_required / ended       not sent before the open, the last one is over with no fill: open, until
#   manual_close_required / no_record   not sent before the open, the park file cannot be read: open, until
#   manual_close_required / no_fill     sent, and the broker said at once it is over with no fill: open, until before the open
KIND_UNCONFIRMED = "close_unconfirmed"


def _held_row(vid, key, until, why=None):
    now, broker = time.time(), _broker(vid)
    extra = {"kind": "manual_close_required", "symbols": key, "reason": "queued"}
    at = _shown(until, now, up=True) if until else None
    opening = _waits_open(until, now)
    if opening and why == "unreadable":
        return (f"close-all: 沒替{broker}平倉：讀不到先前的下單紀錄。{_hm(at)} 前不要自己平倉，之後部位還在，再到{broker} app 平掉。",
                {**extra, "reason": "no_record", "open": _shown(opening, now), "until": at})
    if opening and why == "ended":
        return (f"close-all: 這次沒有再送：{broker}上一筆平倉沒有成交，部位還在。{_hm(_shown(opening, now))} 開盤後到{broker} app 平掉。",
                {**extra, "reason": "ended", "open": _shown(opening, now), "until": at})
    if opening:
        return (f"close-all: 這次沒有再送：{broker}上一筆平倉還在等開盤。{_hm(at)} 前不要自己平倉，之後部位還在，再到{broker} app 平掉。",
                {**extra, "open": _shown(opening, now), "until": at})
    if venue_of(vid) in (_SINOPAC, _FUBON) and why not in ("rest", "out", "beside"):
        return (f"close-all: 沒替{broker}平倉：還沒讀到最新的部位。到{broker} app 看過委託再平。",
                {**extra, "reason": "snapshot_lag"})
    return (f"close-all: 沒替{broker}平倉：上一筆單的結果還沒確定。到{broker} app 看過委託再平。",
            {**extra, **({"until": at} if at else {})})


def _no_report_row(vid, key, side, result, book=None):
    """The row of a close the broker has not reported, asked after it was parked: its times
    are the ones _close_held holds a second close by. None: before the open with nothing holding a second one back."""
    now, broker = time.time(), _broker(vid)
    held, until, _why = _close_held(vid, key, side, book)
    at = _shown(until, now, up=True) if held and until else None
    opening = _waits_open(until, now) if held else None
    extra = {"kind": KIND_UNCONFIRMED, "symbols": key}
    if opening:
        accepted, open_at = result.get("status") == "sent", _shown(opening, now)
        head = (f"{broker}已收到平倉單，{_hm(open_at)} 開盤後才知道有沒有成交。" if accepted
                else f"平倉單已送出，{_hm(open_at)} 開盤後才知道{broker}有沒有成交。")
        return (f"close-all: {head}{_hm(at)} 前不要再按，也不要自己平倉。",
                {**extra, "reason": "wait_open", "open": open_at, "until": at, "accepted": accepted})
    if _next_open(now):
        return None
    timed = at if venue_of(vid) in (venue_traits.CAPITAL, venue_traits.PRESIDENT) or _why == "beside" else None
    return (f"close-all: {broker}還沒回報平倉有沒有成交。到{broker} app 看過委託再平。",
            {**extra, "reason": "no_report", **({"until": timed} if timed else {})})


def _no_report_words(vid, part=False, soon=False):
    """The words of a `no_report` row (designer sinopac-entry-wait-copy §13.1, §15). part: some lots did fill. soon (`close_waits_short`):
    its result is in after about 2 minutes, and a trade of the user's own meanwhile would be read as it."""
    broker = _broker(vid)
    head = f"{broker}平倉已成交一部分，其餘還沒回報。" if part else f"{broker}還沒回報平倉有沒有成交。"
    return f"close-all: {head}" + (f"查到結果前（盤中約 2 分鐘）不要自己買賣這個標的，之後部位還在，再到{broker} app 平掉。" if soon
                                   else f"到{broker} app 看過委託再平。")


def _still_open_row(key, part=False):
    """The fields of a TW close that is over and left lots open (`part`: some did fill): nothing is waited for, the user closes the rest.
    The four brokers alike; `manual_close_required` / no_fill is not read for 群益. Half a second on: the platform rounds the pause's
    time to a whole second, and a pause after still_open_at is read as closed again since, which takes the line away."""
    return {"kind": KIND_UNCONFIRMED, "symbols": key, "reason": "no_report", "still_open": True,
            "still_open_at": int(time.time() * 1000) + 500, **({"part_filled": True} if part else {})}


def _no_fill_row(vid, key, side):
    """The row of a close the broker said is over with nothing filled: before the open, when a second one will be sent."""
    now, broker = time.time(), _broker(vid)
    held, until, _why = _close_held(vid, key, side)
    opening = _waits_open(until, now) if held else None
    extra = {"kind": "manual_close_required", "symbols": key, "reason": "no_fill"}
    head = f"close-all: {broker}這筆平倉沒有成交，部位還在。"
    if not opening:
        return f"{head}到{broker} app 平掉。", extra
    at, open_at = _shown(until, now, up=True), _shown(opening, now)
    return f"{head}{_hm(open_at)} 開盤後到{broker} app 平掉。", {**extra, "open": open_at, "until": at}


def _row_lots(led, month, size, months):
    """How much of a 群益 row of `month` (`size` lots on the book's side) is the bot's: what its book holds of that month, as the
    reconciler reads it. months: _book_months for the key, None = the book does not know them (every month counts)."""
    if months is None or not month:
        return size
    return min(size, abs(float((led.get("months") or {}).get(month) or 0))) if month in months else 0.0


class SessionClosed(Exception):
    """A close not sent because the market is shut today: said as the broker's own refusal is (_refuse_tw_futures, by this name)."""


def _settled_row(pf, acct, vid, positions, key, sym, side, size, led):
    """(lots of this 群益 row to send, does the bot's part of it stay): lib.portfolio.closable_lots, the reconciler's rule too."""
    month_of = getattr(acct, "contract_month", None)
    if month_of is None or not hasattr(pf, "closable_lots"):   # not in an older lib
        return size, False
    held, sign = {}, 1 if side == "long" else -1
    for p in positions or []:
        code = str(p.get("symbol") or "").replace("-", "").upper()
        if _book_key(vid, code) == key and p.get("side") in ("long", "short"):
            held[month_of(code)] = held.get(month_of(code), 0.0) + float(p.get("size") or 0) * (1 if p["side"] == "long" else -1)
    if any(m and q and pf.settlement_put_off(m) for m, q in held.items()):   # not settled, and no order is taken today
        raise SessionClosed(f"{sym}: the market is shut on the settlement day, the settlement is put off")
    book = None if led is None or led.get("months_guess") else led.get("months")
    if pf.closable_lots({month_of(sym): sign * size}, sign, size) < size:   # this row's own month
        return 0.0, book is None or month_of(sym) in book
    return pf.closable_lots(held, sign, size, book), False


def _note_settled(vid, key, code, month):
    """Not a failure: there is nothing to close there. It goes on the result (`settled`) and, once a run, on the event list. Its
    book is left to the settlement rule (lib.portfolio.settle_expired_months), which clears it once the account drops the row."""
    row = {"key": key, "venue": vid, "code": code, "month": month}
    if row in _RUN.setdefault("settled", []):
        return
    _RUN["settled"].append(row)
    logging.warning(f"[{vid}] {key}: {code} has settled — nothing to close, the account drops it by itself")
    try:
        from lib.events import emit
        emit("close_settled", venue=vid, symbol=key, month=month)
    except Exception as e:
        logging.warning(f"[{vid}] {key}: the event was not written ({type(e).__name__})")


def _but_settled(vid, left, rows, book):
    """`left` (book keys still open) without those where all that is left has settled (_note_settled). `book`: the bot's own
    ({key: row}), None = the whole account is closed. A book that does not know its months goes by the account's rows."""
    gone = {}
    for r in _RUN.get("settled") or ():
        if r["venue"] == vid:
            gone.setdefault(r["key"], []).append(r)
    if isinstance(rows, dict):
        rows = [{"symbol": k, **(v if isinstance(v, dict) else {})} for k, v in rows.items()]
    out = set(left)
    for key in out & set(gone):
        row = (book or {}).get(key) or {}
        months = None if row.get("months_guess") else row.get("months")
        if months:
            rest = {m for m, q in months.items() if q} - {r["month"] for r in gone[key]}
        else:
            rest = _open_keys(vid, [p for p in rows or [] if str(p.get("symbol") or "").replace("-", "").upper()
                                    not in {r["code"] for r in gone[key]}]) & {key}
        if not rest:
            out.discard(key)
    return out


_RECONCILER = None
# root -> {contract: signed lots} the account holds as far as this run knows: the worker read
# taken before this run's first 群益 close on the root, moved by this run's fills since (the
# read does not move between closes). None = the read failed. A park's baseline, as the
# reconciler reads one before each of its own sends.
_CAP_BASE = {}


def _reconciler():
    """manager/reconciler, loaded by file path as manager/seed_ledger does — only for a 群益,
    永豐, 富邦 or 統一 close (its park and baseline), so no other flatten pays for its import."""
    global _RECONCILER
    if _RECONCILER is None:
        from lib import secret_imports  # from source: a planted __pycache__/reconciler.*.pyc never runs here
        _RECONCILER = secret_imports.load_source("reconciler", os.path.join(os.path.dirname(
            os.path.abspath(__file__)), "reconciler.py"))
    _RECONCILER.CAPITAL_PENDING_PATH = CAPITAL_PENDING_PATH
    return _RECONCILER


def _capital_base(root):
    if root not in _CAP_BASE:
        try:
            _CAP_BASE[root] = _reconciler()._capital_nets(root)
        except Exception as e:  # the close still goes; a park then has no baseline (reconciler: the same)
            logging.warning(f"[capital] {root}: account read for the park baseline failed ({e})")
            _CAP_BASE[root] = None
    return None if _CAP_BASE[root] is None else dict(_CAP_BASE[root])


def _capital_park_close(key, side, lots, result, base):
    """A 群益 close that did not report its whole fill goes into the reconciler's park file under
    its own rule (reconciler._capital_park): its claim books a fill the account shows, clears one
    the account never moved for, and its close gate holds the next close meanwhile (sNewClose=2:
    a second close beside a queued one opens the reverse). A fill on a root already parked moves
    the row's expectation, as the reconciler's own sends do. Never raises: the close is out."""
    got = float(result.get("executed_qty") or 0)
    filled = -got if side == "long" else got
    code = str(result.get("resolved_symbol") or "").strip().upper()
    if got and _CAP_BASE.get(key) is not None and _CAPITAL_FUT_RE.match(code):
        _CAP_BASE[key][code] = _CAP_BASE[key].get(code, 0.0) + filled
    try:
        if got + 1e-9 >= lots:
            try:
                if key not in _capital_parked():
                    return None
            except (OSError, ValueError, AttributeError):
                pass  # unreadable: _capital_park reports it
        return _reconciler()._capital_park(
            key, {"fill_qty": got, "status": result.get("status"), "symbol": result.get("resolved_symbol"),
                  "seq_no": result.get("seq_no")},
            -lots if side == "long" else lots, base, intent="reduce")
    except Exception as e:
        logging.error(f"[capital] {key}: the close was not parked ({type(e).__name__}: {e}) — "
                      f"only this run's hold covers it")
        return False


_SINOPAC = getattr(venue_traits, "SINOPAC", None)   # a half-updated workspace's table lacks it
# {month code: signed lots} from the settled read before this run's first 永豐 close, moved by
# this run's fills (later reads lag them); False = that read failed
_SJ_BASE = None
_SJ_FINAL = ("Cancelled", "Failed", "Inactive")


def _sinopac_base(root):
    global _SJ_BASE
    if _SJ_BASE is None:
        try:
            _SJ_BASE = _reconciler()._sinopac_nets()
        except Exception as e:  # the close still goes; a park then has no baseline
            logging.warning(f"[sinopac] account read for the park baseline failed ({e})")
            _SJ_BASE = False
    if _SJ_BASE is False:
        return None
    return {c: n for c, n in _SJ_BASE.items() if c[:3] == root}


def _sinopac_park_close(key, side, lots, result, base):
    """A 永豐 close that did not report its whole fill goes into the reconciler's park file
    (reconciler._sinopac_park): its claim books a fill the account shows and clears one it never
    moved for, so the book is not left holding lots a late fill closed. Never raises."""
    got = float(result.get("executed_qty") or 0)
    code = str(result.get("resolved_symbol") or "").strip().upper()
    if got and isinstance(_SJ_BASE, dict) and code[:3] == key:
        _SJ_BASE[code] = _SJ_BASE.get(code, 0.0) + (-got if side == "long" else got)
    status = result.get("status")
    # as reconciler._sinopac_place_order: a part known filled leaves the rest as open as none known
    ack = status == "unknown" or (got + 1e-9 < lots and status in ("sent", "filled")
                                  and result.get("broker_status") not in _SJ_FINAL)
    try:
        rec = _reconciler()
        if got + 1e-9 >= lots:
            try:
                if key not in rec._parked(rec.SINOPAC_PENDING_PATH):
                    return None   # filled, and no parked row whose expectation it moves
            except rec.PendingUnreadable:
                pass  # _sinopac_park reports it
        return rec._sinopac_park(
            key, {"fill_qty": got, "status": status, "symbol": code or None, "ordno": result.get("ordno"),
                  "broker_ack": ack, "by_hand": True},
            -lots if side == "long" else lots, base, intent="reduce")
    except Exception as e:
        logging.error(f"[sinopac] {key}: the close was not parked ({type(e).__name__}: {e})")
        return False


_FUBON = getattr(venue_traits, "FUBON", None)
_FUBON_BASE = None   # as _SJ_BASE
_FUBON_READ = 0.0    # when the read of _FUBON_BASE began: which limit fills it has


def _fubon_base(root):
    global _FUBON_BASE, _FUBON_READ
    if _FUBON_BASE is None:
        try:
            _FUBON_READ = float(_reconciler()._fubon_acct().snapshot_caught_up()[1] or 0)
        except Exception as e:
            logging.warning(f"[fubon] when the account was read is not known ({type(e).__name__})")
        try:
            _FUBON_BASE = _reconciler()._fubon_nets()
        except Exception as e:  # the close still goes; a park then has no baseline
            logging.warning(f"[fubon] account read for the park baseline failed ({e})")
            _FUBON_BASE = False
    if _FUBON_BASE is False:
        return None
    return {c: n for c, n in _FUBON_BASE.items() if c[:3] == root}


def _fubon_park_close(key, side, lots, result, base):
    """_sinopac_park_close for 富邦. Never raises."""
    got = float(result.get("executed_qty") or 0)
    code = str(result.get("resolved_symbol") or "").strip().upper()
    if got and isinstance(_FUBON_BASE, dict) and code[:3] == key:
        _FUBON_BASE[code] = _FUBON_BASE.get(code, 0.0) + (-got if side == "long" else got)
    try:
        rec = _reconciler()
        if got + 1e-9 >= lots:
            try:
                if key not in rec._parked(rec.FUBON_PENDING_PATH):
                    return None   # filled, and no parked row whose expectation it moves
            except rec.PendingUnreadable:
                pass  # _fubon_park reports it
        return rec._fubon_park(key, rec._fubon_parked({**result, "fill_qty": got, "symbol": code or None,
                                                         "limit_counted": rec._limits_in(key, _FUBON_READ)}),
                               -lots if side == "long" else lots, base, intent="reduce")
    except Exception as e:
        logging.error(f"[fubon] {key}: the close was not parked ({type(e).__name__}: {e})")
        return False


class _PartFailed(RuntimeError):
    """A later order of a close sent in several was not taken: `done` lots of it closed before, booked already."""

    def __init__(self, cause, done, left):
        super().__init__(str(cause))
        self.cause, self.done, self.left = cause, done, left


def _close_in_parts(size, cap, send, book):
    """富邦 takes `cap` lots in one order: `send(lots, n)` one after another, each filled whole before the next goes, and
    booked with `book(lots, result)`. Returns (closed before, the last order's lots, its result): the caller books that one.
    Stops at the first that did not fill whole; the rest is never sent, so never parked. An order's lots are those that went out
    (`sent_qty`): fewer than asked when no more could be closed."""
    done, n = 0.0, 0
    while True:
        lots = min(size - done, cap())
        try:
            result = send(lots, n)
        except Exception as e:
            if not done:
                raise
            raise _PartFailed(e, done, size - done) from e
        lots = min(lots, float((result.get("sent_qty") if isinstance(result, dict) else None) or lots))
        filled = isinstance(result, dict) and result.get("status") == "filled" \
            and float(result.get("executed_qty") or 0) + 1e-9 >= lots
        if not filled or done + lots + 1e-9 >= size:
            return done, lots, result
        book(lots, result)
        done, n = done + lots, n + 1


def close_in_parts(size, send, left):
    """A close the user asked for on a venue whose one market order may fill less than was asked (venue_traits:
    close_in_parts): order after order until `size` is gone, each one in the book before the next leaves. manager/close_symbol too.
    send(qty, n): one order, booked → what it filled; None = the lib sent nothing. left(done): what is still to go now, 0 =
    nothing is left of it. What either raises ends it, with what had filled before on it as `closed`.
    → (what filled, is nothing left to go)."""
    done, n, qty = 0.0, 0, size
    try:
        while True:
            got = send(qty, n)
            if not got:
                return done, False
            done = float(f"{done + got:.12g}")
            if got + max(1e-12, qty * 1e-9) >= qty:
                return done, True
            qty, n = left(done), n + 1
            if qty <= 0:
                return done, True
    except Exception as e:
        e.closed = done
        raise


class _NotBooked(RuntimeError):
    """An order filled and the book could not be written: its mark stays on file, the next round books it by that."""


class _NoMore(RuntimeError):
    """No further order of this close leaves; `said`: its row is written."""

    def __init__(self, why, said=False):
        super().__init__(why)
        self.said = said


def _leave_mark():
    """The order's mark stays on file: the next close must not take it for one of its own that never left."""
    global _MARK
    guard.on_order_attempt(None)
    _MARK = None


def _share_left(ledger, asked, key):
    """The bot's part of `key` that its stops did not close, nor may have (_what_stops_closed)."""
    a = asked.get(key)
    return max(0.0, a["left"] - a["qty"]) if a else float((ledger.get(key) or {}).get("qty") or 0)


def _part_words(key, closed, left, out, soon=False):
    """The words of a 富邦 close that went in part: how many are still open; `out`: some of them may have filled
    (designer fubon-connect-spec-2026-12-24 §6.1), `soon`: known in about 2 minutes (sinopac-entry-wait-copy §15)."""
    import lib.portfolio as _pf
    if out and soon:
        say = {"zh": f"富邦 {key} 平掉 {closed:g} 口，另外 {left:g} 口可能還在。查到結果前（盤中約 2 分鐘）不要自己買賣這個標的，"
                     f"之後部位還在，再到富邦 app 平掉。",
               "cn": f"富邦 {key} 平掉 {closed:g} 口，另外 {left:g} 口可能还在。查到结果前（盘中约 2 分钟）不要自己买卖这个标的，"
                     f"之后仓位还在，再到富邦 app 平掉。",
               "en": f"Fubon {key}: {closed:g} closed, the other {left:g} may still be open. Don’t trade this symbol yourself until "
                     f"the result is in (about 2 minutes, or after the open). If the position is still open after that, close it in "
                     f"Fubon’s app."}
    elif out:
        say = {"zh": f"富邦 {key} 平掉 {closed:g} 口，另外 {left:g} 口可能還在。到富邦 app 看過委託再平。",
               "cn": f"富邦 {key} 平掉 {closed:g} 口，另外 {left:g} 口可能还在。到富邦 app 看过委托再平。",
               "en": f"Fubon {key}: {closed:g} closed, the other {left:g} may still be open. Check your orders in Fubon’s app "
                     f"before closing there."}
    else:
        say = {"zh": f"富邦 {key} 平掉 {closed:g} 口，還剩 {left:g} 口。到富邦 app 平掉。",
               "cn": f"富邦 {key} 平掉 {closed:g} 口，还剩 {left:g} 口。到富邦 app 平掉。",
               "en": f"Fubon {key}: {closed:g} closed, {left:g} still open. Close the rest in Fubon’s app."}
    return "close-all: " + say[_pf._machine_lang()]


# {month contract: signed lots} from the read before this run's first 統一 close, moved by this
# run's fills (later reads lag them); False = that read failed
_PRES_BASE = None


def _president_base():
    global _PRES_BASE
    if _PRES_BASE is None:
        try:
            _PRES_BASE = _reconciler()._president_nets()
        except Exception as e:  # the close still goes
            logging.warning(f"[president] account read for the park baseline failed ({e})")
            _PRES_BASE = False
    return None if _PRES_BASE is False else dict(_PRES_BASE)


def _president_park_close(key, side, lots, result, base):
    """What this close did goes into 統一's park file (reconciler._president_park_unfilled), as the
    reconciler's own sends do: lots with no fill reported wait there for the claim, and a fill
    beside a parked order moves what the account should show — else the claim reads this fill as
    the parked order's and takes its lots off the book a second time. Returns the row's park id. Never raises."""
    got = float(result.get("executed_qty") or 0)
    pid = str(result.get("resolved_symbol") or "").strip().upper()
    if got and isinstance(_PRES_BASE, dict):
        _PRES_BASE[pid] = _PRES_BASE.get(pid, 0.0) + (-got if side == "long" else got)
    try:
        rec = _reconciler()
        try:
            parked = pid in rec._parked(rec.PENDING_SENT_PATH)
        except rec.PendingUnreadable:
            parked = True   # _president_park_unfilled reports it
        if not parked and got + 1e-9 >= lots:
            return
        if not pid or (base is None and not parked):
            raise ValueError("no contract" if not pid else "no baseline")
        own = rec._president_park_unfilled(
            key, {"symbol": pid, "fill_qty": got, "intent": "reduce", **{k: result.get(k) for k in ("status", "ack", "statuscode", "seq", "orderno")}},
            -lots if side == "long" else lots, (base or {}).get(pid, 0.0))
        try:
            row = rec._pending_sent(rec.PENDING_SENT_PATH).get(pid)
        except rec.PendingUnreadable:
            return False
        return row and (own or rec._park_id(pid, row))
    except Exception as e:
        logging.error(f"[president] {key}: the close was not parked ({type(e).__name__}: {e})")


def _takes(fn, name):
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())


# Hyperliquid's request limit is per minute and per IP, everything on the machine together: a close that met it (HTTP 429
# before anything was sent) goes out once the minute has moved on. The waits of one run add up to this at most, the tries
# that ran into the limit included; the venues and accounts after it wait that much longer (FLATTEN_ALL_MAX_S is 540).
RATE_LIMIT_MAX_S = 60.0
RATE_LIMIT_GAP_S = 10.0
# _flatten sets it per run. end (time.monotonic): an agent turn's settle_end, until the closes are done
_RATE_LIMIT = {"left": RATE_LIMIT_MAX_S, "end": None, "waited": False, "resumed": False, "pauses": (set(), 0)}
# the row says it in its field too, {"reason": "resumed"}: the user's own doing, not a close that failed
RESUMED = "沒有平倉：中途按了「啟動下單」。 / Not closed: trading was started midway."


class _Resumed(RuntimeError):
    pass


class _NotReRead(RuntimeError):
    """The positions could not be read again after a wait."""


def _pauses():
    """(whose pauses this process is under: None = the machine's, else its account; the size of the audit log now)."""
    acct = os.environ.get("BLAVE_ACCOUNT") or None
    held = ({None} if os.path.exists(guard.HALT_PATH) else set()) | ({acct} if acct and guard.account_halted(acct) else set())
    try:
        return held, os.path.getsize(guard.AUDIT_PATH)
    except OSError:
        return held, 0


def _started_since(held, size):
    """Did 啟動下單 lift every pause in `held` after the audit log was `size` long? By its halt_cleared lines, not by the
    pause file: an automatic pause, or a second press of the close, writes a pause that stayed on all along anew."""
    mine, gone = {None, os.environ.get("BLAVE_ACCOUNT") or None}, set()
    try:
        with open(guard.AUDIT_PATH, "rb") as f:
            f.seek(size)
            for line in f:
                try:
                    e = json.loads(line) if b"halt_cleared" in line else {}
                except ValueError:
                    continue
                # account_promoted: an account's pause carried over to the machine's, nothing started
                if e.get("event") == "halt_cleared" and not e.get("scope") and e.get("source") != "account_promoted":
                    gone.add(e.get("account"))
    except OSError:
        return False
    return bool(gone & mine) and held <= gone


def _resumed():
    """After a wait: has the user pressed 啟動下單 meanwhile? From then on this run sends nothing more, at any venue. Paused
    again since counts too: the strategies ran in between, so what this run read before the wait may be gone. The files,
    not guard.halted(): a pause this process put on itself stays on in its own memory."""
    if _RATE_LIMIT["waited"] and not _RATE_LIMIT["resumed"] and not guard.restart_stopped():
        _RATE_LIMIT["resumed"] = not os.path.exists(guard.halt_on_file()) or _started_since(*_RATE_LIMIT["pauses"])
    return _RATE_LIMIT["resumed"]


def _still_paused():
    """Right before the sends _past_rate_limit does not wrap: lots, spot."""
    if _resumed():
        raise _Resumed(RESUMED)


# = _no_fill_row's sentence: the position is there, and it is for the user to close
_BUSY_SAY = {"zh": "群益這筆平倉沒有成交，部位還在。到群益 app 平掉。",
             "cn": "群益这笔平仓没有成交，仓位还在。到群益 app 平掉。",
             "en": "The close on Capital didn’t fill, so the position is still open. Close it in Capital’s app."}


# designer kucoin-copy-2026-12-29 3.2, sentence 6
_SETTLING_SAY = {"zh": "{venue} 正在結算，暫時不收單。過幾分鐘再平一次。",
                 "cn": "{venue} 正在结算，暂时不收单。过几分钟再平一次。",
                 "en": "{venue} is settling and isn’t taking orders. Close it again in a few minutes."}

# designer kucoin-region-copy-2026-12-30, sentence 6
_REGION_SAY = {"zh": "{venue} 因地區限制不收單，部位還在。請自己到 {venue} app 平倉{part}。",
               "cn": "{venue} 因地区限制不收单，仓位还在。请自己到 {venue} app 平仓{part}。",
               "en": "{venue} isn’t taking orders because of a region restriction, so the position is still open. Close it yourself in the {venue} app{part}."}
_REGION_PART = {"zh": "，只平掉 Blave 那一份", "cn": "，只平掉 Blave 那一份", "en": ", Blave’s part only"}


def settling_row(vid, e, whole=False):
    """(the words, the row's fields) of a close the exchange took no order of: until the wait for its settlement was up, or for the
    region it was sent from. None = `e` is not that. whole: the user said to close all of it, not Blave's part alone
    (manager/close_symbol)."""
    import lib.portfolio as _pf
    how = "settling" if getattr(e, "settling", None) is True else "region" if _pf._reject_kind(e) == "region_blocked" else None
    if how is None:
        return None
    lang, whole = _pf._machine_lang(), whole and how == "region"
    say = {"settling": _SETTLING_SAY, "region": _REGION_SAY}[how][lang].format(
        venue=venue_traits.get(venue_of(vid), "label") or vid, part="" if whole else _REGION_PART[lang])
    return say, {"still_booked": how, **({"whole": True} if whole else {})}


def _record_not_closed(key, vid, e, text):
    """The row of a close, or a venue, given up on `e`."""
    if isinstance(e, _Resumed):
        _note(vid, key, "resumed")
        return _record_order_error(key, vid, f"close-all: {RESUMED}", {"reason": "resumed"})
    if getattr(e, "login_busy", False):   # another 群益 login on this machine had no answer in time: nothing was sent
        import lib.portfolio as _pf
        text = "close-all: " + _BUSY_SAY[_pf._machine_lang()]
        # which position is not known for the whole broker ("*") or a row with no symbol ("?"): the plain row
        return _record_order_error(key, vid, text, None if key in ("*", "?") else _still_open_row(key))
    if settling_row(vid, e) and key not in ("*", "?"):
        say, extra = settling_row(vid, e)
        return _record_order_error(key, vid, "close-all: " + say, extra)
    return _record_order_error(key, vid, text, {"still_booked": "occupied"} if getattr(e, "occupied", None) is True else None)


def _past_rate_limit(vid, call, sends=True):
    """call(); again after a wait while it raises an error with rate_limited True, which only the Hyperliquid libs set,
    for lookups before a send. Every other error, and every other venue's 429, goes straight through. sends False = a read
    once the closes are done: 啟動下單 pressed since does not stop it."""
    while True:
        if sends:
            _still_paused()
        at = time.monotonic()
        try:
            return call()
        except Exception as e:
            if getattr(e, "rate_limited", False) is not True:
                raise
            _RATE_LIMIT["left"] -= time.monotonic() - at + RATE_LIMIT_GAP_S
            if _RATE_LIMIT["left"] < 0 or (_RATE_LIMIT["end"] is not None
                                           and time.monotonic() + RATE_LIMIT_GAP_S > _RATE_LIMIT["end"]):
                raise
            logging.warning(f"[{vid}] over the request limit ({e}) — trying again in {RATE_LIMIT_GAP_S:.0f}s")
        _release_mark()   # rate_limited = nothing of it is out: a stop during the wait must not leave the symbol held
        time.sleep(RATE_LIMIT_GAP_S)
        _RATE_LIMIT["waited"] = True


def _still_held(acct, env, vid, key, side):
    """Does the account still hold `key` on `side`? A read that fails says yes: never told closed on a guess."""
    try:
        return any(_book_key(vid, p.get("symbol")) == key and p.get("side") == side and float(p.get("size") or 0) > 0
                   for p in acct.get_positions(env))
    except Exception as e:
        logging.warning(f"[{vid}] {key}: positions not re-read after a close that was not taken: {e}")
        return True


def _user_close(fn):
    """{"user_close": True} for an order call that names it (lib/order_paper: a TW stock closes now
    at the last price, session or not — Wei 11-15), else {}. Named only: a **kwargs lib could
    forward it to a venue."""
    try:
        return {"user_close": True} if "user_close" in inspect.signature(fn).parameters else {}
    except (TypeError, ValueError):
        return {}


def _book_months(vid, ledger):
    """{key: contract months | None} the bot's book holds on a TW futures venue,
    or None (no book, not such a venue, a lib.portfolio without months)."""
    if ledger is None or not venue_traits.has(venue_of(vid), "hand_wired"):
        return None
    try:
        from lib.portfolio import book_months_of
    except ImportError:
        return None
    return book_months_of(ledger)


def _singleflight(path=None):
    """Take the close-all lock (see the docstring's SINGLE-FLIGHT rule), or
    return None when another flatten already holds it — the caller must then
    exit, not wait.

    Never released by hand: the OS drops it on ANY exit, SIGKILL and reboot
    included, so there is no stale-lock case to reason about and nothing to
    clean up. The pid written inside is for humans reading state/, never for
    liveness. Same shape as runtime/local_daemon.SingleInstance.

    Fails OPEN: a platform with neither fcntl nor msvcrt runs the flatten
    unlocked. A panic button that refuses to close real positions because it
    could not take a lock is worse than the double-close the lock prevents.
    """
    path = path or LOCK_PATH
    if os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    fh = open(path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return fh  # locking() holds a byte range — leave the file untouched
        import fcntl
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:
        return fh
    except OSError:
        fh.close()
        return None
    try:
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
    except OSError:
        pass  # the lock is the contract; the pid is a comment
    return fh


def _capital_order_identity_ok():
    """Can THIS process log in to 群益 SKCOM? On a cloud box only the built-in
    Administrator under a password-derived logon can (lib/order_capital.py › error 602):
    RDP/console (INTERACTIVE), schtasks /rp (BATCH), NSSM ObjectName (SERVICE).
    The web 全部平倉 runs us under the bridge's LocalSystem, a key-auth SSH
    session is a NETWORK/S4U logon — both 602. The identity is read from the
    process token, not env vars (the listener hands us a copied env); only
    which rule applies comes from BLAVE_AGENT_LOCAL, which the desktop daemon
    sets and the cloud listener strips (every BLAVE_*). Can't tell → False:
    a skipped 群益 close is recorded; a 602 attempt is not an honest answer.
    Known false positive: schtasks /ru Administrator WITHOUT /rp (/np, S4U)
    also carries BATCH but cannot unlock the cert — that case falls back to
    the pre-check behaviour (order attempted, 602, recorded as an error).
    Desktop app (BLAVE_AGENT_LOCAL=1, the daemon's flatten child): the
    signed-in user's INTERACTIVE logon, whatever the account is called.
    Mirrored in runtime/portfolio_reporter.py (can_flatten) — keep in step;
    tests/check_capital_flatten_identity.py fails if the two bodies differ."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        adv = ctypes.windll.advapi32
        # desktop app: SKCOM logs in as the signed-in user (the certificate is in their store) — any
        # account name, but only an INTERACTIVE logon; never the cloud's Administrator-only rule
        local = os.environ.get("BLAVE_AGENT_LOCAL") == "1"
        buf = ctypes.create_unicode_buffer(257)
        n = wintypes.DWORD(257)
        if not adv.GetUserNameW(buf, ctypes.byref(n)) or (not local and buf.value.lower() != "administrator"):
            return False
        # INTERACTIVE, BATCH, SERVICE
        for sddl in ("S-1-5-4",) if local else ("S-1-5-4", "S-1-5-3", "S-1-5-6"):
            sid = ctypes.c_void_p()
            if not adv.ConvertStringSidToSidW(sddl, ctypes.byref(sid)):
                return False
            member = wintypes.BOOL()
            try:
                ok = adv.CheckTokenMembership(None, sid, ctypes.byref(member))
            finally:
                ctypes.windll.kernel32.LocalFree(sid)
            if ok and member.value:
                return True
        return False
    except Exception:
        return False


# 群益 reports the RESOLVED contract (TM2610 = TM + YYMM); the reconciler books
# and logs the strategy symbol (manager/reconciler.py _CAPITAL_FUTURES_SPEC).
# Anchored on the full YYMM shape, not a prefix: TAIFEX option codes also start
# with TX (TXO/TX1..TX5 + strike + month letter) and must never become TXF.
_CAPITAL_BOOK_KEY = {"TX": "TXF", "MTX": "MXF", "TM": "TMF"}
_CAPITAL_FUT_RE = re.compile(r"^(MTX|TX|TM)(\d{2})(0[1-9]|1[0-2])$")


def _book_key(vid, sym):
    """The self-ledger / orders.jsonl key for a venue position row."""
    if venue_traits.has(venue_of(vid), "resolved_contracts"):
        m = _CAPITAL_FUT_RE.match(sym)
        if m:
            return _CAPITAL_BOOK_KEY[m.group(1)]
    return sym


def _unknown_outcome(e, vid, sym, cid):
    """The close's lib/unconfirmed.OrderOutcomeUnknown — an older lib's plain OrderNotConfirmed
    rebuilt as one with this close's ids — or None."""
    import lib.portfolio as _pf
    u = getattr(_pf, "_unconfirmed", None)
    if u is None:
        return None
    if isinstance(e, u.OrderOutcomeUnknown):
        return e
    if not venue_traits.has(venue_of(vid), "perp"):
        return None  # the TW brokers' unconfirmed fills are their own system (spec 4.7)
    wrap = getattr(u, "as_outcome_unknown", None)
    return wrap(e, vid, sym, cid) if wrap else None


# every order lib's name for our own order id, as its "order_attempt" audit carries it
_CID_KEYS = ("client_order_id", "newClientOrderId", "clientOrderId", "clientOid", "clientId", "orderLinkId", "clOrdId", "text")
_MARK = None   # the parked-order id of the order being sent now
_ANSWERED = set()   # marks of answered orders that could not be taken off: tried again at the end
# An account another one waits behind: the machine-wide run stops this process soon after, so no order leaves past it.
UNTIL_ENV = "BLAVE_FLATTEN_UNTIL"
_TURN_ENDS = float(os.environ.get(UNTIL_ENV) or 0)


class NotSent(guard.Halted):
    """An order stopped as it was leaving (_arm_mark's `look`); `why`: what stopped it, "record" = its mark was not written."""

    def __init__(self, why):
        super().__init__(f"not sent: {why}")
        self.why = why


def _arm_mark(vid, order, key, sym, sign, cost, spot=False, netted_exit=False, look=None, **cap):
    """Until _drop_mark(): the order this process sends goes into the parked-order file right before it leaves. Killed
    before its fill is booked (the machine-wide run's time limit, a power cut), the next run and the reconciler ask the
    exchange for it first; without it the book still holds what was sold, and the next close sells the user's own.
    An order the exchange cannot be asked about (spot, the TW brokers) is parked as manual: its symbol is left alone
    until the user has read the position.
    manager/close_symbol: `cap` = the most of its fill the book may take (lib/unconfirmed.park's book_cap / book_cap_cost);
    `look()` runs once the mark is on file, and what it raises, like a mark that cannot be written, stops the order (NotSent)."""
    import lib.portfolio as _pf
    u, arm = getattr(_pf, "_unconfirmed", None), getattr(guard, "on_order_attempt", None)
    if arm is None or not hasattr(u, "release_sending") or venue_of(vid) == "paper":
        return   # half-updated workspace; a paper fill is this machine's own file

    def write(fields):
        global _MARK
        if _TURN_ENDS and time.time() >= _TURN_ENDS:
            raise guard.Halted("this account's time in the machine-wide close is over — not sent")
        ours = next((str(fields[k]) for k in _CID_KEYS if fields.get(k)), None)
        manual = spot or not ours or not hasattr(order, "resolve_unknown_order")
        before = _MARK
        _MARK = u.park(key, u.OrderOutcomeUnknown("the process sending this close stopped before its answer was booked",
                                                  venue=venue_of(vid), venue_symbol=sym, client_order_id=ours),
                       sign * abs(cost), True, sign=sign, manual=manual, venue=venue_of(vid), netted_exit=netted_exit,
                       sending=True, **cap)
        if before and before != _MARK:
            u.release_sending(before)   # the same close going out again: the first try was refused, or never landed

    def mark(fields):
        if fields.get("intent") not in ("reduce", "entry"):
            return   # a cancel or a leverage change on the way
        if look is None:
            return write(fields)
        try:
            write(fields)
            look()
        except Exception as e:
            _release_mark()
            if isinstance(e, guard.Halted):
                raise
            raise NotSent("record") from e
    arm(mark)


def _drop_mark():
    """The order's answer is booked, or it was refused, or parked as an unknown outcome of its own."""
    if hasattr(guard, "on_order_attempt"):
        guard.on_order_attempt(None)
    _release_mark()


def _release_mark():
    """The mark alone: the next send of the same close writes one again."""
    global _MARK
    pid, _MARK = _MARK, None
    if pid is None:
        return
    try:
        import lib.portfolio as _pf
        _pf._unconfirmed.release_sending(pid)
    except Exception as e:   # tried again at the end (_drop_answered); still there next time, the book has its id
        _ANSWERED.add(pid)
        logging.error(f"close-all: the mark {pid} of an answered order was not taken off ({type(e).__name__}: {e})")


def _drop_answered():
    """The marks _drop_mark could not take off, once more → the ones still there whose fill is in the book: no order of
    unknown outcome, the next round takes them off. One not booked (refused) holds its symbol: it is said."""
    import lib.portfolio as _pf
    if not _ANSWERED:
        return set()
    for pid in sorted(_ANSWERED):
        try:
            _pf._unconfirmed.release_sending(pid)
        except Exception as e:
            logging.error(f"close-all: the mark {pid} stays on file ({type(e).__name__}: {e})")
    try:
        return _ANSWERED & _pf._booked_park_ids()
    except OSError:
        return set()


def _marked(leg):
    """The mark's id on the order's row in the book: an order both booked and still marked is never booked twice. Not
    on a row that booked no fill (sent, not reported yet): what the mark stands for is still to be booked."""
    return {"unconfirmed_park_id": _MARK} if _MARK and leg.get("signed_qty", leg.get("signed_diff")) else {}


def _number(v):
    """float(v) when it is a finite number, else None."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _raise_if_fill_unknown(result):
    """A close whose filled quantity is not a number is an order outcome unknown with no ids:
    raised for the caller's unknown-outcome branch, which parks it as manual + HALT and leaves the
    key unclosed (spec reconciler-bad-files §2.2). Without lib/unconfirmed, nothing raised."""
    bad = [f for f in ("executed_qty", "book_qty", "netted_qty")
           if isinstance(result, dict) and result.get(f) is not None and _number(result[f]) is None]
    if not bad:
        return
    import lib.portfolio as _pf
    u = getattr(_pf, "_unconfirmed", None)
    if u is not None:
        raise u.OrderOutcomeUnknown(f"the close's {', '.join(bad)} is not a number")


def _book_cost(row, qty, fallback):
    """The book's cost of `qty` base of a ledger row — what a parked close takes off the book
    (lib/portfolio._settle_parked holds it back from the next reduce). Not the mark notional:
    below the entry price it would hold back too little and let the close go out again."""
    if row and not row.get("legacy") and float(row.get("qty") or 0) > 0:
        return abs(float(row.get("size") or 0)) * min(1.0, float(qty) / float(row["qty"]))
    if row and row.get("size") is not None:
        return abs(float(row["size"]))
    return abs(float(fallback or 0))


def _unparked_share(cost, held):
    """The part of a book row a close-all may still send, as a fraction: what a parked close
    holds back (`held`, its book cost) is left alone — reconcile's |book| − held. 1.0 = none
    held; 0 = all of it held."""
    if not held:
        return 1.0
    cost = abs(float(cost or 0))
    return max(0.0, cost - float(held)) / cost if cost > 0 else 0.0


def _read_env(path=".env"):
    from lib.venue_wiring import read_env
    return read_env(path)


def _bound(env):
    """Every venue a key in `env` names, tradable here or not."""
    out = []
    for k in env:
        own = venue_traits.cred_env(k)  # 統一 is bound by president_account, not *_API_KEY
        if own:
            if own[1] == "API_KEY":
                out.append(own[0].lower())
            continue
        m = _ENV_KEY_RE.match(k + "=")
        # DATA_<SOURCE>_* = data-source keys, never a venue — same rule as
        # runtime/account_reader._venues (a venue literally named DATA stays)
        if not m or m.group(1).upper() in _RESERVED or m.group(1).upper().startswith("DATA_"):
            continue
        out.append(m.group(1).lower())
    return out


def _venues(env):
    # an asleep venue has nothing to flatten, and its refusal must not fail the sweep of the venue that is
    # the TW brokers last: their SDK logins and fill reports are the slow ones, and in one process nothing cuts them short
    vids = sorted(set(_bound(env)) - _asleep(), key=lambda v: (bool(venue_traits.has(venue_of(v), "hand_wired")), v))
    # a flatten for one exchange account: its venue is named by the account id, the key its book has
    # (lib.portfolio.book_venue) — every venue lib / trait lookup here takes venue_traits.venue_of
    account = os.environ.get("BLAVE_ACCOUNT")
    return [account if account and venue_of(account) == v else v for v in vids]


def _spot_dust(order, env, sym, amt):
    """What a spot sale left, or one the order lib did not send: is it too small to sell, as reconcile judges it (lib.venue_wiring._too_small)?
    The rule or the price not read: no. A lib without that check: no."""
    from lib import venue_wiring
    small = getattr(venue_wiring, "_too_small", None)
    return small is not None and small(order, env, sym, amt, spot=True)


def _bots_coins(vid, order, env, sym, held, qty, settled):
    """lib.portfolio.bots_coins, none when too little to sell; the whole wallet beside a lib without it, as before."""
    import lib.portfolio as _pf
    part = _pf.bots_coins(vid, f"{sym}@spot", held, qty, settled) if hasattr(_pf, "bots_coins") else held
    return 0.0 if part < min(held, qty) and _spot_dust(order, env, sym, part) else part


def _note_spot(vid, keys, *read):
    """lib.portfolio.note_spot_open, before anything tells the user to sell: this process may end before its last note."""
    import lib.portfolio as _pf
    for k in sorted(keys) if hasattr(_pf, "note_spot_open") else ():   # not in an older lib
        _pf.note_spot_open(vid, k, *read)


def _sold_less(vid, order, env, sym, less, left, kept):
    """The close is done by `less` than the book (lib.portfolio.bots_coins) and the wallet keeps `left`: for _say_left. Returns 1
    when the bot's may still be there: that is no success."""
    import lib.portfolio as _pf
    key = f"{sym}@spot"
    if left <= 0 or less <= 0 or not hasattr(_pf, "sold_less_doubt") or _spot_dust(order, env, sym, less):
        return 0
    try:
        worth = left * order.get_spot_price(env, sym)
    except Exception:
        worth = None
    if worth is not None and worth < _pf.RECONCILE_THRESHOLD:
        return 0
    unread = hasattr(_pf, "sold_less_unread") and _pf.sold_less_unread(vid, key)
    kept[(vid, key)] = ("long", less, left, worth, unread)
    if not _pf.sold_less_doubt(vid, key, less):
        return 0
    # not in first_err: whether it is all that went wrong is told (_outcome's `only_sold_less`)
    _RUN["less_n"] = _RUN.get("less_n", 0) + 1
    _RUN["less_err"] = _RUN.get("less_err") or _pf.spot_less_words(key, less, **_unread_arg(_pf, unread))[0][:MSG_MAX]
    return 1


def _flatten_spot(vid, order, env, book=None, parked_held=None, kept=None):
    """Sell the bot's spot coins. `book` = the bot's spot book rows
    ({"SYM": ledger_positions() row}, own_positions_only): each sells
    min(book quantity, wallet) — the wallet is one pool of the bot's and the
    user's coins, so it is never sold down whole; a row with no quantity (a
    legacy row) is not sold and says why. `book` None = the explicit
    `"self_ledger": false` opt-out: the MANAGED inventory (spot_scope symbols)
    is sold to zero; personal coins in symbols no strategy ever targeted are
    never sold. Returns (closed, errors, closed_symbols, unclosed) — closed_symbols
    (market-suffixed "SYM@spot" keys) is every symbol actually sold OR left as
    dust (_spot_dust), i.e. every symbol whose self-ledger baseline (if self_ledger is on)
    must be zeroed by the caller (see flatten()'s zero_ledger_symbols call —
    a real position closed here must never be summed into ledger_positions()
    as if it were an ordinary bot trade); unclosed = book keys still holding
    the bot's coins after this run (their book must keep describing them). `kept` takes what _say_left tells, for a key closed
    by less than its book as the user had sold some since a close-all left it open (_sold_less)."""
    from lib.portfolio import spot_scope
    from lib.venue_wiring import _spot_base
    closed = errors = 0
    closed_symbols, unclosed = set(), set()
    try:
        balances = order.get_spot_balances(env)

        def _inv(sym):
            amt = balances.get(_spot_base(sym), 0.0)
            return amt * order.get_spot_price(env, sym) if amt else 0.0

        scope = spot_scope(_inv) if book is None else {s: None for s in book}
    except Exception as e:
        logging.error(f"[{vid}] close-all spot: scope read failed: {e}")
        _note_spot(vid, {f"{s}@spot" for s in book or ()})
        _record_order_error("*", vid, f"close-all spot: scope read failed: {e}")
        return closed, errors + 1, closed_symbols, set(f"{s}@spot" for s in (book or {}))
    for sym, usd in scope.items():
        amt = balances.get(_spot_base(sym), 0.0)
        held_back = parked_held(f"{sym}@spot") if parked_held else 0.0
        if book is not None:
            row = book[sym] or {}
            if row.get("side") != "long":
                continue  # a spot book cannot be short: nothing of the bot's to sell
            qty = None if row.get("legacy") else row.get("qty")
            if qty is None:
                logging.error(f"[{vid}] {sym}: the bot's spot share has no quantity — not sold")
                _say_unclear(f"{sym}@spot", vid, "no_quantity", coin=sym[:-4] if sym.endswith(("USDT", "USDC")) else sym)
                errors += 1
                unclosed.add(f"{sym}@spot")
                continue
            wallet, qty, key = amt, float(qty), f"{sym}@spot"
            try:
                part = _bots_coins(vid, order, env, sym, wallet, qty, not held_back)
                if part <= 0:   # the user sold all of the bot's: a second read says so too
                    time.sleep(VERIFY_GAP_S)
                    wallet = order.get_spot_balances(env).get(_spot_base(sym), 0.0)
                    part = _bots_coins(vid, order, env, sym, wallet, qty, not held_back)
            except Exception as e:
                logging.error(f"[{vid}] {key}: what of the wallet is the bot's cannot be read ({type(e).__name__}: {e}) — not sold")
                _say_unclear(key, vid, "unread")
                errors += 1
                unclosed.add(key)
                continue
            amt = min(part, qty)
        if held_back:
            # a sale of unknown outcome is parked: only the rest of the bot's share is sold
            if book is not None:
                share = _unparked_share(book[sym].get("size"), held_back)
                amt = min(part, qty * share)
                out = qty * (1 - share)   # may be sold already
                _note_spot(vid, [key], wallet - qty, qty, out)
            else:
                share = _unparked_share(usd, held_back)
                amt *= share
            amt = float(f"{amt:.12g}")
            unclosed.add(f"{sym}@spot")  # its book keeps describing the parked part
            _note(vid, f"{sym}@spot", "unconfirmed")
            logging.warning(f"[{vid}] {sym} spot: a sale of unknown outcome is parked — selling "
                            f"{share:.0%} of the bot's share, the parked part is left")
        elif book is not None:
            if amt > 0:
                _note_spot(vid, [key], round(wallet - qty, 12), qty)
            else:
                import lib.portfolio as _pf
                logging.warning(f"[{vid}] {key}: none of the bot's {qty:g} is in the wallet — nothing to sell")
                if hasattr(_pf, "note_book_change"):
                    _pf.note_book_change(vid, key, "long", qty, 0.0, "closed_by_hand")
                if kept is not None:
                    errors += _sold_less(vid, order, env, sym, qty, wallet, kept)
                closed_symbols.add(key)
        if amt <= 0:
            continue
        try:
            cid = f"flat{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
            _still_paused()
            _arm_mark(vid, order, f"{sym}@spot", sym, -1,
                      _book_cost(book.get(sym) if book is not None else None, amt, usd), spot=True)
            result = order.place_spot_market_order(env, sym, "sell", base_qty=amt,
                                                   client_order_id=cid, **_user_close(order.place_spot_market_order))
            _raise_if_fill_unknown(result)
        except Exception as e:
            u = _unknown_outcome(e, vid, sym, cid)
            if u is not None:
                # the sale may have filled: parked, its key keeps its book until it is known
                import lib.portfolio as _pf
                from lib import venue_wiring
                if hasattr(venue_wiring, "_spot_unknown"):
                    venue_wiring._spot_unknown(u, vid, sym, order)
                else:
                    u.venue = None  # half-updated workspace: HALT, never looked up on the perp side
                cost = _book_cost(book.get(sym) if book is not None else None, amt, usd)
                _pf.park_or_halt(f"{sym}@spot", vid, u, -cost, True, sign=-1)
                _drop_mark()
                unclosed.add(f"{sym}@spot")
                _note(vid, f"{sym}@spot", "unconfirmed")
                errors += 1
                continue
            _drop_mark()
            if _refuse_tw_futures(vid, f"{sym}@spot", e):
                unclosed.add(f"{sym}@spot")
                errors += 1
                continue
            logging.error(f"[{vid}] close-all spot {sym} failed: {e}")
            _note_reply(vid, f"{sym}@spot", e)
            _record_not_closed(f"{sym}@spot", vid, e, f"close-all: {e}")
            errors += 1
            unclosed.add(f"{sym}@spot")
            continue
        if result is False:
            _drop_mark()
            if _spot_dust(order, env, sym, amt):
                logging.info(f"[{vid}] {sym} spot {amt} below sell minimum — dust left")
                closed_symbols.add(f"{sym}@spot")  # dust is still "as flat as it gets"
                continue
            logging.error(f"[{vid}] {sym} spot: sale of {amt} not taken — still held")
            label = venue_traits.get(venue_of(vid), "label") or vid
            # "close-all: ", not "close-all spot: ": only that one is a close not done to the pages, for a row with a symbol
            _record_not_closed(f"{sym}@spot", vid, None, "close-all: " + (
                "這筆平倉沒有成交，部位還在。跟 agent 說要平倉。" if venue_of(vid) == "paper"
                else f"{label} 這筆平倉沒有成交，部位還在。到 {label} app 平掉。"))
            errors += 1
            unclosed.add(f"{sym}@spot")
            _note(vid, f"{sym}@spot", "no_fill")
            continue
        if usd is None:
            usd = amt * (_number(result.get("avg_price")) or 0)
        leg = {"signed_diff": -round(_number(result.get("quote_qty")) or usd, 2),
               "reduce_only": True, "exchange": venue_of(vid)}
        if _number(result.get("avg_price")) is not None:
            leg["fill_price"] = result["avg_price"]
        if result.get("executed_qty") is not None:
            leg["executed_qty"] = result["executed_qty"]
            leg["signed_qty"] = -float(result["executed_qty"])
        _append_reconciler_log({
            "action": "SELL",
            "symbol": f"{sym}@spot",
            "signed_diff": leg["signed_diff"],
            "exchange": venue_of(vid),
            "asset_spec": None,
            "contributors": [],
            "legs": [leg],
            **_marked(leg),
        })
        _drop_mark()
        got = result.get("executed_qty")
        if held_back and book is not None:   # off the book too: it is no fill of the parked one
            _note_spot(vid, [key], None, qty - (amt if got is None else float(got)), out)
        # what an order lib rounds off is dust too: only a rest that could be sold is a close not done
        rest = 0.0 if got is None else amt - float(got)
        if rest > max(1e-12, amt * 1e-9) and not _spot_dust(order, env, sym, rest):
            logging.error(f"[{vid}] {sym} spot: sold {got}/{amt} — the rest stays the bot's")
            _record_order_error(f"{sym}@spot", vid, f"close-all: {sym} 未平完(成交 {float(got):g} / "
                                                   f"{amt:g}),剩下的仍是 Blave 的")
            errors += 1
            unclosed.add(f"{sym}@spot")
            _note(vid, f"{sym}@spot", "partial")
            continue
        closed += 1
        closed_symbols.add(f"{sym}@spot")
        if book is not None and kept is not None and not held_back and qty - amt > 1e-9 * qty and amt < wallet:
            errors += _sold_less(vid, order, env, sym, round(qty - amt, 12), wallet - amt, kept)
        logging.info(f"[{vid}] sold spot {sym} ({amt})")
    return closed, errors, closed_symbols, unclosed


def _tw_clock_probe(vid):
    """No clock sample at all: ask the api once (tw_clock.probe) before a 群益 / 統一 close, so 統一's
    lib tells in-window from off-hours on the corrected clock (off hours its login refusal is a
    shut market, not a login stop). Not a gate: the user's close is sent either way."""
    if not venue_traits.has(venue_of(vid), "native_units"):
        return
    try:
        from lib import tw_clock
        if tw_clock.skew() is None and getattr(tw_clock, "gross_skew", tw_clock.skew)() is None:
            getattr(tw_clock, "probe", lambda: False)()
    except (ImportError, AttributeError):  # half-updated workspace
        pass


def _refuse_tw_futures(vid, key, exc):
    """A close the lib or the broker refused because the market is shut (Wei 11-15: the user's
    close is always sent, a refusal is a failure — nothing deferred, nothing resent at the open).
    order_president.SessionClosed: 統一 refused the order (9876 / 9901, `from_broker`) or, off
    hours, the login (order_president._off_hours_session); 9902 (尚未開始接收委託) is the same
    shut market. 群益 (CapitalError: raised only before the order has a sequence number) answers
    no session code: its refusal while the weekly session table says shut is that shut market
    (Wei 11-16; holidays not known, an unreadable clock = open). 永豐 the same, decided in
    lib/order_sinopac (SessionClosed, from_broker): only its own refusal after the send counts, never
    the worker's pre-send checks. order_paper.PaperMarketClosed:
    only an older paper lib — the current one fills a user's close at the last price. One refusal
    row with no kind (order_error: P1 real, P2 paper) carrying [order_reject:market_closed], so the
    pages word it in their language. Returns True when handled, None for any other error."""
    name = type(exc).__name__
    shut = ((name == "SessionClosed" or _SESSION_NOT_OPEN_RE.search(str(exc)))
            and venue_traits.has(venue_of(vid), "native_units")) or name == "PaperMarketClosed"
    if not shut and name == "CapitalError" and venue_of(vid) == venue_traits.CAPITAL:
        try:
            from lib import tw_clock
            shut = tw_clock.queued_until() is not None   # outside the regular session, corrected clock
        except Exception:
            shut = False
    if not shut:
        return None
    _note(vid, key, "market_closed")
    _note_reply(vid, key, exc)   # the broker's own words, when it answered (our window's refusal has none)
    logging.error(f"[{vid}] {key}: market closed — the close was refused, the position stays ({exc})")
    # The text is the P1's body (api notify). Self-contained: tests run this function on its own.
    text = "close-all: [order_reject:market_closed] 休市中沒有平倉，部位還在、沒有停損，開盤後要自己平"
    g = globals()
    if g.get("REQUEST_ID") is not None and g.get("CLOSE_ID"):
        # Always the paused row: only command_listener._lift_own_halt knows whether the HALT really
        # goes, and it rewords this row (found by close_id) after it has. Held to the end of the run
        # so the platform rarely sees the P1 before that rewording.
        g["_RUN"].setdefault("refused", []).append((key, vid, text))
        return True
    _record_order_error(key, vid, text)
    return True


def _record_refusals():
    held = _RUN.pop("refused", None) or []
    for key, vid, paused in held:
        _record_order_error(key, vid, paused, {"close_id": CLOSE_ID})


def _netted_off_book(vid, order, env, sym, key, side, qty, row):
    """True once the bot's row `row`, all of it this netted share of `qty`, is off the book because the venue takes no order
    under its minimum value (lib.portfolio.write_off_netted, which tells the user). Anything not known, or an older lib: False."""
    try:
        import lib.portfolio as _pf
        from lib.venue_wiring import _held_base, _lot_base, under_minimum
        rest = float(row.get("qty") or 0) - qty
        if rest > 1e-9 and rest >= _lot_base(order, env, sym) * (1 - 1e-9):
            return False
        # a second read of the account says the same, as in venue_wiring._netted_exit; None = it did not read
        if _held_base(env, vid, sym, side) != 0 or (_held_base(env, vid, sym, "short" if side == "long" else "long") or 0.0) < qty:
            return False
        least = under_minimum(order, env, sym, qty)
        return bool(least and _pf.write_off_netted(key, side, least, venue=vid))
    except Exception as e:
        logging.warning(f"[{vid}] {sym}: the netted share stays on the book ({type(e).__name__}: {e})")
        return False


def _restore_netted(vid, order, env, positions, ledger, closed_symbols, unclosed,
                    parked_held=None, reread=None, waits_left=None):
    """Close-all's twin of lib.venue_wiring._netted_exit: a book row whose side
    the account does not show, while the account holds the other side on a
    one-way venue, is the bot's entry netted into the user's position. The
    only close that exists is a PLAIN order of the book's recorded netted
    quantity (never more), which restores the user's position — HALT lets
    exactly that order through (lib.guard.netted_restore). Without a recorded
    netted amount nothing is sent here: the row is left to the normal pass,
    which leaves an account row that isn't the bot's alone. A plain order opens whatever is not there to
    close: once a wait for the request limit has passed since `positions` were read (`waits_left`: what was left of
    it then), they are read again (`reread`) and the share taken anew. Returns (closed, errors)."""
    try:
        from lib.venue_wiring import _net_position_mode
    except ImportError:
        return 0, 0
    closed = errors = 0

    def by_side(rows):
        out = {}
        for p in rows:
            sym = (p.get("symbol") or "").replace("-", "").upper()
            if p.get("side") in ("long", "short"):
                out.setdefault(sym, {}).setdefault(p["side"], 0.0)
                out[sym][p["side"]] += float(p.get("size") or 0)
        return out

    held = by_side(positions)

    def now_held():
        nonlocal held, waits_left
        if reread is not None and _RATE_LIMIT["left"] != waits_left:
            try:
                held = by_side(reread())
            except Exception as e:
                if getattr(e, "rate_limited", False) is True:
                    raise
                raise _NotReRead(f"positions not read again after a wait: {type(e).__name__}: {e}") from e
            waits_left = _RATE_LIMIT["left"]
        return held

    for key, row in ledger.items():
        netted = float(row.get("owed", row.get("netted")) or 0)   # `owed`: not in an older lib's row
        if netted <= 0 or row.get("legacy"):
            continue
        sym, side = key, row.get("side")
        other = "short" if side == "long" else "long"
        h = held.get(sym, {})
        if h.get(side) or not h.get(other):
            continue
        if _net_position_mode(order, vid, env, sym) is not True:
            continue
        qty, part = 0.0, 1.0
        held_back = parked_held(key) if parked_held else 0.0
        if held_back:
            # a close of unknown outcome is parked on this row: only what it leaves is restored
            part = _unparked_share(row.get('size'), held_back)
            unclosed.add(key)
            _note(vid, key, "unconfirmed")

        def share():
            h = now_held().get(sym, {})
            return 0.0 if h.get(side) else float(f"{min(netted, float(row.get('qty') or 0), h.get(other) or 0.0) * part:.12g}")

        def sized():
            nonlocal qty
            qty = share()
            if qty > 0:
                order.format_qty(env, sym, qty)

        try:
            _past_rate_limit(vid, sized)
        except ValueError as e:
            if _BELOW_MIN_RE.search(str(e)):
                logging.info(f"[{vid}] {sym}: netted share {qty} below minimum — left")
            else:
                logging.error(f"[{vid}] {sym}: netted share {qty} not restored — {e}")
            continue
        except Exception as e:   # this row only: the account's other positions are still closed
            logging.error(f"[{vid}] restoring the netted {sym} failed: {e}")
            _note_reply(vid, key, e)
            _record_not_closed(key, vid, e, f"close-all: 還原被淨額的部位失敗: {e}")
            unclosed.add(key)
            errors += 1
            continue
        if qty <= 0:
            continue
        cid = f"flat{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"

        def give_back():   # a pass of its own each try: one lets a single order through
            nonlocal qty
            qty = share()
            if qty <= 0:
                return None
            _arm_mark(vid, order, key, sym, -1 if side == "long" else 1, _book_cost(row, qty, 0), netted_exit=True)
            with guard.netted_restore(sym, other, qty, "flatten"):
                return order.place_market_order(env, sym, other, qty, client_order_id=cid, reduce_only=False)

        try:
            result = _past_rate_limit(vid, give_back)
            if qty > 0:
                _raise_if_fill_unknown(result)
        except Exception as e:
            u = None if isinstance(e, _NotReRead) else _unknown_outcome(e, vid, sym, cid)
            if u is not None:
                import lib.portfolio as _pf
                u.netted_exit = True  # booked as the netted exit it is (venue_wiring._netted_exit)
                sign = -1 if side == "long" else 1
                _pf.park_or_halt(key, vid, u, sign * _book_cost(row, qty, 0), True, sign=sign)
                _drop_mark()
                unclosed.add(key)
                _note(vid, key, "unconfirmed")
                errors += 1
                continue
            _drop_mark()
            logging.error(f"[{vid}] restoring the netted {sym} failed: {e}")
            _note_reply(vid, key, e)
            _record_not_closed(key, vid, e, f"close-all: 還原被淨額的部位失敗: {e}")
            unclosed.add(key)
            errors += 1
            continue
        if qty <= 0:
            _drop_mark()
            logging.info(f"[{vid}] {sym}: nothing left of the {other} position to give back after the wait — not sent")
            continue
        if result is False and not held_back and _netted_off_book(vid, order, env, sym, key, side, qty, row):
            _drop_mark()
            closed_symbols.add(key)
            closed += 1
            continue
        got = float((result or {}).get("executed_qty") or 0) if isinstance(result, dict) else 0.0
        price = (_number(result.get("avg_price")) or 0.0) if isinstance(result, dict) else 0.0
        sign = -1.0 if side == "long" else 1.0
        if got > 0:
            _append_reconciler_log({
                "action": "SELL" if side == "long" else "BUY", "symbol": key,
                "signed_diff": round(sign * got * price, 2), "exchange": venue_of(vid), "asset_spec": None,
                "contributors": [],
                "legs": [{"signed_diff": round(sign * got * price, 2), "reduce_only": False,
                          "exchange": venue_of(vid), "fill_price": price, "executed_qty": got,
                          "signed_qty": sign * got, "netted_exit": True, **_leg_fields(vid, result)}], **_marked({"signed_qty": got})})
        _drop_mark()
        # the rest of the book row (not netted) is closed by the normal pass; only a
        # row that was wholly netted is done here
        if got + 1e-12 < qty:
            logging.error(f"[{vid}] {sym}: netted restore filled {got}/{qty}")
            _record_order_error(key, vid, f"close-all: 還原被淨額的部位未平完({got:g}/{qty:g})")
            unclosed.add(key)
            _note(vid, key, "partial")
            errors += 1
        elif abs(float(row.get("qty") or 0) - qty) <= 1e-12:
            closed_symbols.add(key)
            closed += 1
        logging.info(f"[{vid}] restored the user's {other} {sym}: sent {other} {got}")
    return closed, errors


def _leg_fields(vid, result):
    """The venue's own leg fields of a fill (lib.portfolio._venue_leg_fields); {} beside a lib.portfolio without them."""
    import lib.portfolio as _pf
    fields = getattr(_pf, "_venue_leg_fields", None)
    return fields({**result, "exchange": vid}) if fields and isinstance(result, dict) else {}


def _log_close(vid, key, side, size, result, price, lots_row, strict=False):
    """The reconciler-log row (the book) of a close of `size` that was sent. Returns (what filled, None = the venue did not
    say; is the book in lots). strict: raises when it cannot be written."""
    # what the venue actually filled: a canceled-with-fill close (OKX
    # _confirm returns those) is a partial close, and its remainder is
    # still the bot's
    got = (float(result["executed_qty"]) if isinstance(result, dict)
           and result.get("executed_qty") is not None else None)
    done_qty = size if got is None else got
    # a price that is not a number is no price: the mark stands in
    fill_px = (_number(result.get("avg_price")) or 0.0) if isinstance(result, dict) else 0.0
    # a lots book counts lots (qty == cost); 群益／統一 close through close_position_partial
    # (not lots_row) but their book is lots too — a notional here read as 41,906 口 in 交易歷史
    tw_lots = venue_traits.has(venue_of(vid), "native_units")
    notional = done_qty if lots_row or tw_lots else (round(done_qty * (fill_px or price), 2)
                                                     if (fill_px or price) else None)
    leg = {"signed_diff": (-notional if side == "long" else notional) if notional else None,
           "reduce_only": True, "exchange": venue_of(vid)}
    if tw_lots:
        leg["sent_qty"] = int(round(size))  # whole lots sent, as the reconciler's TW legs: 交易歷史 counts lots from it
    if isinstance(result, dict):
        if _number(result.get("avg_price")) is not None:
            leg["fill_price"] = result["avg_price"]
        if result.get("executed_qty") is not None:
            leg["executed_qty"] = result["executed_qty"]
            # the quantity half of the book: a partial close reduces it by
            # exactly what filled (the zeroing below then skips this key)
            leg["signed_qty"] = -got if side == "long" else got
        if result.get("resolved_symbol") and result.get("executed_qty"):
            leg["resolved_symbol"] = result["resolved_symbol"]  # the month that closed
        leg.update(_leg_fields(vid, result))
    _append_reconciler_log({
        "action": "SELL" if side == "long" else "BUY",
        "symbol": key,
        "signed_diff": leg["signed_diff"],
        "exchange": venue_of(vid),
        "asset_spec": None,
        "contributors": [],
        "legs": [leg],
        **_marked(leg),
    }, **({"strict": True} if strict else {}))
    return got, tw_lots


def _inflight_wait_s():
    """How long close-all waits for in-flight executions. One 群益 futures order can take
    confirm_timeout (15 s) + lib.order_capital.LATE_REPORT_S (30 s) = 45 s before its fill
    is booked, and a reversal sends two such orders (close, then open) under one in-flight
    marker: 2 × 45 = 90 s. Waiting less closes over a book that hasn't heard of them yet.
    Not covered: a first SKCOM login inside the marker (~12 s) can push it past 90 s."""
    try:
        from lib.order_capital import LATE_REPORT_S
    except Exception:  # Windows-only deps / half-updated lib: assume the shipped 30 s
        LATE_REPORT_S = 30.0
    return 2 * (15.0 + float(LATE_REPORT_S))


def _wait_for_inflight(timeout_s=30.0, poll_s=1.0, symbol=None):
    """After HALT is tripped, give in-flight TWAP/chase/custom executions a
    moment to drain before closing over them (audit P1 #4): flatten and a
    still-running execution firing orders on the same symbol can over-close.
    HALT stops executions of either direction at their next slice; one stuck
    in a venue call may outlive the wait — after the timeout we proceed anyway
    (a panic close must not block forever) but say so loudly, per symbol.
    symbol: only that swap symbol's executions, the reconciler's own order (`<symbol>#market`) too (manager/close_symbol.py)."""
    from lib.execute import list_inflight

    def _pending():
        rows = list_inflight()
        if symbol is None:
            return rows
        return [m for m in rows if str(m.get("key") or "").split("#")[0] == symbol]

    label = "close-all" if symbol is None else "close_symbol"
    deadline = time.time() + timeout_s
    remaining = _pending()
    while remaining and time.time() < deadline:
        time.sleep(poll_s)
        remaining = _pending()
    for m in remaining:
        logging.error(f"{label}: execution still in flight for "
                      f"{m.get('key')} ({m.get('style')}) — closing over it; "
                      f"its later slices may re-move this symbol")
        _record_order_error(str(m.get('key') or '?'), '*',
                            f"{label} overlapped in-flight {m.get('style')}")
    return remaining


# 群益 / 統一: the worker's position snapshot lags an order sent on this machine. A read that STARTED less than
# ORDER_SETTLE_S after the last send still shows the old open interest — on 群益's auto open/close (sNewClose=2)
# a second close on it opens the reverse. That is exactly what a second flatten right after another one would
# do (a turn's flatten that waited for the turn lock while the 全部平倉 button's flatten closed everything), so
# a venue with a last-order marker is read only once its snapshot has caught up; past the wait it is not closed.
SETTLE_WAIT_S = 90.0
# From an agent turn the wait shares one budget across venues: hold_turn_money (guard.TURN_MONEY_WAIT_S) +
# in-flight drain (_inflight_wait_s) + this must stay under the timeout parallel_rule asks for manager/flatten.py
# (tests/check_turn_money_lock.py pins the sum). The 全部平倉 button's flatten (no turn) waits the full 90 s per venue.
# Waiting only: what the closes of one venue take is not taken off it for the next (_given_back). The last read
# (_still_there) comes on top: STILL_GAPS_S a venue, and what is left of RATE_LIMIT_MAX_S.
TURN_SETTLE_BUDGET_S = 25.0


def _given_back(settle_end, since):
    """An agent turn's settle_end, later by what the closes took since `since`: (then, what a 429 could still wait then); the
    waits for a 429 stay counted. Its own end (_RATE_LIMIT) moves along."""
    if settle_end is None or since is None:
        return settle_end
    took = max(0.0, time.time() - since[0] - max(0.0, since[1] - _RATE_LIMIT["left"]))
    _RATE_LIMIT["end"] += took
    return settle_end + took


class _SnapshotLag(RuntimeError):
    pass


def _in_turn():
    """Run by an agent turn that is still going (lib/guard.in_turn; an older lib/guard has none: not in one, as it
    took no lock either)."""
    return hasattr(guard, "in_turn") and guard.in_turn()


def _refresh_snapshot(vid, close=False):
    """Ask the venue's worker for an early re-read (best effort: the worker's own poll still covers it). close: 永豐 reads it
    past the day's soft limit too."""
    try:
        ask = getattr(importlib.import_module(f"lib.order_{venue_of(vid)}"), "_request_snapshot_refresh")
        ask(**({"close": True} if close and _takes(ask, "close") else {}))
    except Exception:
        pass


def _settle_marker(vid):
    """(ORDER_SETTLE_S, last_order_at) for a venue whose snapshot lags its sends, else None."""
    if not venue_traits.has(venue_of(vid), "snapshot_settle_wait"):
        return None
    vault = importlib.import_module(f"lib.{venue_of(vid)}_vault")
    if hasattr(vault, "last_order_at"):
        return vault.ORDER_SETTLE_S, vault.last_order_at

    # 統一 keeps the marker in its order lib; imported per call so a reload is seen
    def last():
        return importlib.import_module(f"lib.order_{venue_of(vid)}").last_order_at()
    return vault.ORDER_SETTLE_S, last


def _wait_snapshot_settled(vid, acct, wait_s=None, poll_s=2.0):
    """Wait (up to SETTLE_WAIT_S) until `vid`'s snapshot read started ≥ ORDER_SETTLE_S after the last send on this
    machine. Raises _SnapshotLag past the wait, or when the marker / snapshot cannot be read (fail closed: an
    unknown position is not closed)."""
    if not hasattr(acct, "get_query_started_at"):
        return
    try:
        m = _settle_marker(vid)
    except Exception as e:
        raise _SnapshotLag(f"last-order marker unavailable ({type(e).__name__}: {str(e)[:120]})")
    if m is None:
        return
    settle_s, last_order_at = m
    deadline = time.time() + (SETTLE_WAIT_S if wait_s is None else wait_s)
    asked = False
    while True:
        try:
            last, q = last_order_at(), acct.get_query_started_at()
        except Exception as e:
            raise _SnapshotLag(f"position snapshot / last-order marker unreadable ({type(e).__name__}: {str(e)[:120]})")
        if not last or q >= last + settle_s:
            return
        if not asked:
            _refresh_snapshot(vid)   # the worker re-reads early once the send has settled
            asked = True
        if time.time() >= deadline:
            raise _SnapshotLag(f"snapshot read started at {q:.0f}, last order at {last:.0f} — needs a read "
                               f"{settle_s} s after it")
        time.sleep(poll_s)
        _RATE_LIMIT["waited"] = True   # 啟動下單 pressed meanwhile: nothing more is sent (_resumed)


def _kick_reconciler():
    """state/execution/kick is a watched mtime: the reconciler re-reads actuals
    within one poll and rewrites manager/last_reconcile.json — the positions
    column the page shows. Without it the closes sit unseen until the 5-minute
    heartbeat (29026, 2026-09-24: sold at 03:51:41, shown as held until
    03:56:42). Under the HALT that round places nothing; it only re-reads."""
    try:
        from lib.execute import _touch_kick
        _touch_kick()
    except Exception as e:
        logging.warning(f"close-all: reconciler kick failed ({e})")



def flatten():
    """Returns True (flat, no errors), False (ran, hit errors) or
    ALREADY_RUNNING (did nothing — another flatten holds the lock).

    Runs holding the park lock (lib/unconfirmed.hold): no other process may settle a parked
    order meanwhile. A fill found by the reconciler between this run's ledger zeroing and its
    end would otherwise be booked after the zeroing — open, not closed, and not reported
    (re-audit v034 R-P2-3). The opening settle books what can be found before anything is
    closed; whatever is still parked at the end gets its row. The reconciler gives up on the
    lock after a few seconds and skips that round (lib/unconfirmed.LOCK_TIMEOUT_S); it is
    halted anyway. The TW brokers' parks are not under that lock: _hold_claims, a broker at a time.

    The single-flight lock comes FIRST and the park lock only after it: a second press must
    exit at once, not queue behind the first and close everything again (third audit T-P1 —
    群益's auto open/close would open the reverse of a close not yet confirmed)."""
    global _LOCK
    if hasattr(guard, "books_own_fills"):   # an older lib/guard has no such record
        guard.books_own_fills()
    # From an agent turn: another turn's order / close on this machine finishes first, and only then are the
    # positions read (lib/guard). BEFORE the single-flight lock: a turn's flatten waiting here must not hold
    # flatten.lock, or the user's 全部平倉 button (the daemon's flatten, no turn lock) would see it taken,
    # exit as ALREADY_RUNNING and close nothing while this one waits and then gives up. Busy past the wait →
    # nothing closed by this run, one error row saying why.
    _carry_prior(_last_record())   # for the record of one that gives up here
    try:
        guard.hold_turn_money()
    except guard.TurnMoneyBusy as e:
        logging.error(f"close-all: {e}")
        _record_order_error("*", "*", f"close-all: {e}")
        if REQUEST_ID is not None:
            # no lock held: written only for a request of its own, never over another run's result
            now = time.time()
            _write_last(_outcome(False, now, now))
        return False
    _LOCK = _singleflight()
    if _LOCK is None:
        # Deliberately before the HALT trip: whoever holds the lock tripped it
        # already, and command_listener._cmd_close_all trips it synchronously
        # before launching us — the stop half of the button is never skipped.
        logging.info(f"close-all: another flatten holds {LOCK_PATH} — this one exits")
        return ALREADY_RUNNING
    started = time.time()
    prev = _last_record()
    _carry_prior(prev)
    _load_cap_queued(prev, started)
    _CAP_BASE.clear()
    _hold("close_all_run_path", LAST_PATH)
    _write_last(_outcome(None, started, None))
    result = False
    try:
        try:
            import lib.portfolio as _pf
            hold = _pf._unconfirmed.hold if getattr(_pf, "_unconfirmed", None) is not None else None
        except Exception:
            hold = None
        if hold is None or not callable(hold):
            result = _flatten()
        else:
            with hold():
                result = _flatten()
        return result
    except BaseException as e:
        if _RUN["first_err"] is None:
            _RUN["first_err"] = f"{type(e).__name__}: {e}"[:MSG_MAX]
        _record_stopped(e)
        raise
    finally:
        try:
            _record_refusals()
        except Exception as e:   # LAST_PATH still goes out: the unbind waits on it
            logging.error(f"close-all: refusal rows not written ({type(e).__name__}: {e})")
        _write_last(_outcome(result is True, started, time.time()))
        _HELD.close()
        try:   # what this close took off a position still open is told now: no round follows under HALT
            from lib import venue_wiring
            getattr(venue_wiring, "tell_missing_stops", lambda **_: None)(close_done=True)
        except Exception as e:
            logging.warning(f"close-all: gone stops not checked ({type(e).__name__}: {e})")


def _outcome(ok, started_at, done_at):
    """LAST_PATH's record. done_at None = still running. unclosed = keys left open for a
    known reason; unconfirmed = keys whose close may or may not have filled — kept apart
    because closing those again can open the reverse (群益 sNewClose=2). ok = the run recorded
    no error and left nothing in either list."""
    unconf_pairs = _RUN["unconfirmed"]
    unconf = sorted({k for _, k in unconf_pairs})
    closed, unclosed = [], []
    left_by = _RUN.get("unclosed_by") or {}
    for vid, keys in sorted((_RUN.get("closed_by") or {}).items()):
        closed += sorted(set(keys) - set(left_by.get(vid, ())))
    for vid, keys in sorted(left_by.items()):
        for k in sorted(keys):
            if (vid, k) in unconf_pairs or ("*", k) in unconf_pairs:
                continue
            unclosed.append({"key": k, "venue": vid, "why": _RUN["why"].get((vid, k), "error"),
                             "msg": _RUN["err"].get((vid, k)) or "",
                             "reply": _RUN["reply"].get((vid, k))})
    msg = next((u["msg"] for u in unclosed if u["msg"]), None)
    if msg is None:
        msg = next((m for (v, k), m in _RUN["err"].items() if k in unconf), None)
    if msg is None:
        msg = _RUN["first_err"] or _RUN.get("less_err") or ""
    other = bool(unclosed or unconf or _RUN["first_err"] is not None)
    only_less = not ok and not other and done_at is not None and 0 < _RUN.get("less_n", 0) == _RUN.get("errors")
    return {"request_id": REQUEST_ID, "close_id": CLOSE_ID,
            "venues": sorted(SCOPE) if SCOPE is not None else sorted(_RUN["venues"]),
            "started_at": round(started_at, 3),
            "done_at": None if done_at is None else round(done_at, 3),
            # any error row of this run counts, keyed or not: "no baseline yet" / "book account
            # unreadable" skip a venue's closes without naming a key, and the book then reads empty
            "ok": None if done_at is None else bool(ok and not other),
            # not ok, and only as less was sold than the book (`left`, on `@spot`): the coins may still be there, but a retry sells none
            **({"only_sold_less": True} if only_less else {}),
            "closed": closed, "unclosed": unclosed, "unconfirmed": unconf,
            # closed as far as the book goes, and the account still holds `qty` on that side (_say_left)
            **({"left": _RUN["left"]} if _RUN.get("left") else {}),
            # the contract month has settled and the account still lists it: nothing to close, not a failure (_note_settled)
            **({"settled": _RUN["settled"]} if _RUN.get("settled") else {}),
            "capital_hold_until": {k: round(t, 3) for k, t in sorted(_CAP_QUEUED.items())},
            # msg = our own reason (log-grade); reply = the venue's own words, the only text a page
            # may put after "<venue> replied:" — None when no venue answered (unconfirmed, timeouts)
            "msg": msg[:MSG_MAX], "reply": next((u["reply"] for u in unclosed if u["reply"]), None)}


def _write_last(rec):
    """Best effort: a result that can't be written leaves the unbind waiting on it held,
    never unbound."""
    if _PRIOR:
        rec = {**rec, "prior": _PRIOR}
    if _CLOSED_SINCE:
        rec = {**rec, "closed_since": dict(_CLOSED_SINCE)}
    tmp = f"{LAST_PATH}.{os.getpid()}.tmp"
    try:
        os.makedirs(os.path.dirname(LAST_PATH), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        try:
            from lib.winreplace import atomic_replace
        except ImportError:
            atomic_replace = os.replace
        atomic_replace(tmp, LAST_PATH)
    except Exception as e:
        logging.error(f"close-all: {LAST_PATH} not written ({type(e).__name__}: {e})")
        try:
            os.remove(tmp)
        except OSError:
            pass


VERIFY_TRIES = 3
VERIFY_GAP_S = 2.0


def _open_keys(vid, rows):
    """Book keys of the position rows (list or {symbol: row}) that still hold something."""
    if isinstance(rows, dict):
        rows = [{"symbol": k, **(v if isinstance(v, dict) else {})} for k, v in rows.items()]
    out = set()
    for p in rows or []:
        sym = str(p.get("symbol") or "*").replace("-", "").upper()
        try:
            if float(p.get("size") or 0) > 0:
                out.add(_book_key(vid, sym))
        except (TypeError, ValueError):
            out.add(_book_key(vid, sym))
    return out


def _verify_flat(env, settle_end):
    """The re-read an unbind waits on: after this run, is what it was to empty empty? Own
    positions only → the bot's book on each venue (the account may still hold the user's own);
    opt-out → the account. Either way the account must read, after the snapshot has caught up
    with this run's closes (a read begun before them still shows them). A key still open joins
    unclosed as still_open (dust included: it stays on the account). Returns the venues not
    shown flat."""
    import lib.portfolio as _pf
    per_venue = hasattr(_pf, "book_ready")
    unclosed_by = _RUN.get("unclosed_by") or {}
    bad = 0
    for vid in _RUN["venues"]:
        if vid not in (_RUN.get("read") or {}):
            continue  # its positions never read: already an error of this run
        acct, months, own = _RUN["read"][vid]
        left, why = None, None
        for i in range(VERIFY_TRIES):
            try:
                _wait_snapshot_settled(vid, acct, wait_s=None if settle_end is None
                                       else max(0.0, settle_end - time.time()))
                rows = (acct.get_positions(env, book_months=months) if months is not None
                        else _past_rate_limit(vid, lambda: acct.get_positions(env), sends=False))
                book = None
                if own:
                    book = ledger_positions(vid) if per_venue else ledger_positions()
                    left = {k for k, r in book.items()
                            if float(r.get("size") or 0) > 0 or float(r.get("qty") or 0) > 0}
                else:
                    left = _open_keys(vid, rows)
                left = _but_settled(vid, left, rows, book)
            except Exception as e:
                left, why = None, f"{type(e).__name__}: {str(e)[:200]}"
            if left == set():
                break
            if i + 1 < VERIFY_TRIES:
                time.sleep(VERIFY_GAP_S)
        if left == set():
            continue
        bad += 1
        if left is None:
            logging.error(f"[{vid}] close-all: re-read after the closes failed ({why})")
            _RUN["err"].setdefault((vid, "*"), f"re-read failed: {why}"[:MSG_MAX])
            if _RUN["first_err"] is None:
                _RUN["first_err"] = f"re-read failed: {why}"[:MSG_MAX]
            unclosed_by.setdefault(vid, set()).add("*")
            _note(vid, "*", "unread")
            continue
        for k in sorted(left):
            if k not in unclosed_by.setdefault(vid, set()):
                logging.error(f"[{vid}] {k}: still open after the close-all")
                unclosed_by[vid].add(k)
                _note(vid, k, "still_open")
    return bad


def _flatten():
    env = _read_env()
    if guard.restart_stopped():
        # Machine restarted, trading stays stopped: only the user's close_all may
        # close, through the pass command_listener._cmd_close_all wrote just
        # before launching us. No pass (a hand/agent run) → nothing can close;
        # say so instead of sending orders that will all be refused. No HALT:
        # the restart record already keeps everything else from re-opening.
        if not guard.claim_close_all_pass():
            _record_order_error("*", "*", "close-all: machine restarted — trading is stopped; "
                                "close positions at the exchange yourself (啟動下單 resumes "
                                "trading, it does not close)")
            logging.info("close-all: restart stop without a close-all pass — nothing closed")
            return False
    elif not guard.halted():
        if os.environ.get(PART_FLAG) == "1":
            # the machine-wide run stopped the machine before it started this one: the user pressed 啟動下單 since
            _RUN["first_err"] = "trading was started again before its turn"
            logging.error("close-all: trading was started again before this account's turn — not closed")
            return False
        guard.trip_halt("close all positions", "flatten")
    guard.grant_halt_closes("flatten")
    if _markers_here():
        _wait_for_inflight(timeout_s=_inflight_wait_s())
    closed = errors = 0
    # self_ledger scope (see module docstring): ON → close only the bot's own
    # SWAP book; the user's manual positions are untouched even here. Spot
    # stays on the inventory scope either way — spot_scope already limits it
    # to strategy-targeted symbols, and spot+self_ledger has not been
    # integrated/live-tested yet (swap-only feature as shipped 2026-08-20).
    import lib.portfolio as _pf
    # an order parked with an unknown outcome (lib/unconfirmed): ask the venue first, so a
    # fill that can be found now is in the book this close reads, and closed with it
    parked_before = _pf._settle_parked() if hasattr(_pf, "_settle_parked") else {}
    # (venue, key) → the book cost a parked CLOSE holds back (entries hold none): the part a
    # close-all leaves alone until its outcome is known. venue None = every venue.
    parked_held = {}
    try:
        if parked_before is None:
            raise RuntimeError("park file unreadable")
        rows = (_pf._unconfirmed.read_held().values()
                if getattr(_pf, "_unconfirmed", None) is not None else [])
    except Exception as e:
        # which closes may already be out is unknown: none is sent (reconcile skips its round)
        logging.error(f"close-all: parked orders unreadable ({e}) — nothing closed")
        _record_order_error("*", "*", "close-all: 結果不明的單的紀錄讀不到，這次沒有平倉。"
                                      "到交易所或券商 app 看過委託再平。")
        return False
    for e in rows:
        if isinstance(e, dict) and e.get("key") and e.get("reduce_only"):
            k = (e.get("venue"), e["key"])
            parked_held[k] = parked_held.get(k, 0.0) + abs(float(e.get("signed_diff") or 0))
    is_stop = getattr(getattr(_pf, "_unconfirmed", None), "stop_lib", None) or (lambda cid: str(cid or "").startswith("cwstop."))
    unsettled = {e["key"] for e in rows if isinstance(e, dict) and e.get("key") and not is_stop(e.get("client_order_id"))}
    for k, v in parked_before.items():
        if v == float("inf"):  # a park a full disk refused: all of it held
            parked_held[(None, k)] = v

    def _held(vid, key):
        # an order lib names its venue, not the account: in an added account's own file both are this account
        return sum(parked_held.get((v, key), 0.0) for v in {vid, venue_of(vid), None})
    per_venue = hasattr(_pf, "book_ready")  # a lib whose book is kept per venue
    try:
        cfg, unread = load_portfolio_config(), None
        if not isinstance(cfg, dict):
            raise ValueError(f"a JSON {type(cfg).__name__}")
    except Exception as e:
        cfg, unread = {}, e
    if unread is not None:
        own = True
        ready, said = _config_unread(_pf, unread, env)
        errors += said
    else:
        own = _pf.own_positions_only(cfg) if hasattr(_pf, "own_positions_only") else cfg.get("self_ledger")
        ready = _pf.book_ready(cfg) if per_venue else bool(_load_ledger_seed()["seeded_at"])
    if own and not ready and unread is None:
        # No baseline yet (the reconciler writes it on its first round under
        # this rule): an unseeded book replays the whole order history, and the
        # account read is bot and user mixed — neither may pick what to close.
        logging.error("close-all: no ledger baseline yet — the bot's positions can't be told "
                      "from the user's; swap and spot closes skipped")
        if not _never_ordered():   # Blave never traded here: none of its positions to tell apart
            _record_order_error("*", "*", "close-all: no ledger baseline yet — Blave can't tell its "
                                          "positions from yours; close them at the exchange")
    if own and ready and unread is None:
        _claim_rows(_pf)
    book_failed, unread_book = [], set()

    def _venue_book(vid):
        """(swap book, spot book) of this venue — the bot's share ON THIS VENUE
        only (another venue's book is not a position here: on a second bound
        venue the same symbol is the user's). None = the account-read opt-out."""
        if not own:
            return None, None
        if not ready:
            return {}, {}
        if hasattr(_pf, "book_account_check"):
            # the book is this venue's only if the key still opens the account it
            # was built on — else it would sell another account's positions
            try:
                verdict, detail = _pf.book_account_check(env, vid)
            except Exception as e:
                verdict, detail = "unreadable", f"{vid} book account check failed ({type(e).__name__})"
            if verdict in ("unreadable", "transient"):
                logging.error(f"close-all: {detail} — {vid} closes skipped")
                _record_order_error("*", vid, f"close-all: {detail}")
                unread_book.add(vid)
                return {}, {}
            if verdict == "reset":
                logging.warning(f"close-all: {detail} — nothing of the bot's to close on {vid}")
        try:
            book = ledger_positions(vid) if per_venue else ledger_positions()
        except Exception as e:
            # Panic path: an unreadable ledger must not turn the button into a
            # no-op, but silently widening scope to the WHOLE account would
            # close the manual positions the rule exists to protect — so close
            # nothing, loudly.
            if not book_failed:
                logging.error(f"close-all: ledger unreadable ({e}) — swap and spot closes skipped")
                _record_order_error("*", "*", f"close-all: ledger unreadable: {e}")
            book_failed.append(vid)
            unread_book.add(vid)
            return {}, {}
        return ({s: r for s, r in book.items() if not s.endswith("@spot")},
                {s[:-5]: r for s, r in book.items() if s.endswith("@spot")})
    # Every symbol actually closed (or left as sub-minimum dust) here, across
    # every venue — zeroed in the self-ledger at the end regardless of whether
    # self_ledger is currently on (see zero_ledger_symbols docstring). Without
    # this, a self_ledger account would sum flatten's own closing orders into
    # ledger_positions() as if they were ordinary bot trades, driving the
    # ledger to a phantom position it never held and the NEXT reconcile would
    # then try to "correct" — right after the user asked to close everything.
    # per venue (the book is): {vid: keys}
    closed_by, unclosed_by, swept_by, spot_by = {}, {}, {}, {}   # spot_by: the book's spot keys, for the watch; never swept
    own_by = {}   # {vid: {key: what the account holds beside the book}}, as read before anything was sent
    unseen = {}   # {vid: {key: its book row}} the read showed none of, or a later one: lib.portfolio.note_zeroed_unseen
    asked_by = {}   # … of the ones the user is asked about: {vid: _own_asked}
    to_claim = set()   # (vid, key) part of whose book an earlier close took off the account: the claim books it
    later = {}   # {(vid, key): …}: some of it is missing from the account: read again once the others are closed (_look_again)
    part_closed = {}   # {(vid, key): (side, closed, its book, what the account is to keep, acct, the user's own)}: closed by less than the book
    kept = {}   # {(vid, key): (side, how much less than the book is closed, what the account keeps, its worth)}: _say_left
    # bot book keys whose position is still open after this run (skipped or
    # failed) — the end-of-run ledger sweep must not zero them, or 啟動下單
    # re-buys the whole target on top of the position that is still there
    # False once any venue's positions went unread or unclosable: ledger keys
    # carry no venue, so the stale-entry sweep can't tell that venue's book apart
    sweep_ok = True
    # one settle-wait budget for the whole run when this is an agent turn (TURN_SETTLE_BUDGET_S); None = per venue
    settle_end = time.time() + TURN_SETTLE_BUDGET_S if _in_turn() else None
    _RATE_LIMIT.update(left=RATE_LIMIT_MAX_S, end=time.monotonic() + settle_end - time.time() if settle_end else None,
                       waited=False, resumed=False, pauses=_pauses())
    closing = None   # since when the venue before was read and closed (_given_back)
    for vid in _venues(env):
        if SCOPE is not None and vid not in SCOPE and venue_of(vid) not in SCOPE:
            continue
        _RUN["venues"].append(vid)
        closed_symbols = closed_by.setdefault(vid, set())
        unclosed = unclosed_by.setdefault(vid, set())
        _hold_claims(vid)
        ledger, spot_book = _venue_book(vid)
        if ledger:
            swept_by[vid] = set(ledger)
        spot_by[vid] = {f"{s}@spot" for s in spot_book or ()}
        has_account = os.path.isfile(f"lib/account_{venue_of(vid)}.py")
        has_order = os.path.isfile(f"lib/order_{venue_of(vid)}.py")
        if not has_account:
            if has_order:
                # can trade but can't be read: its positions (and so which book
                # keys are still open) are unknown
                logging.error(f"[{vid}] has lib/order_{vid}.py but no account lib — positions unread")
                _record_order_error("*", vid, f"close-all: no account_{vid} lib — positions not read, "
                                              "not closed")
                errors += 1
                sweep_ok = False
            continue
        unplaced = set()   # may be another account's (lib.portfolio.unplaced_symbols): not closed, in either of them
        try:
            acct = importlib.import_module(f"lib.account_{venue_of(vid)}")
            settle_end = _given_back(settle_end, closing)
            try:
                _wait_snapshot_settled(vid, acct, wait_s=None if settle_end is None else max(0.0, settle_end - time.time()))
            finally:
                closing = (time.time(), _RATE_LIMIT["left"])
            if ledger is not None and ready and vid not in unread_book and hasattr(_pf, "unplaced_symbols"):   # not in an older lib
                unplaced = _pf.unplaced_symbols(vid)
            if ledger is not None and ready and vid not in unread_book and hasattr(_pf, "book_check_for_close"):
                errors += _by_the_account(_pf, vid, env, parked_before, ledger, spot_book, unclosed)
                swept_by[vid] = set(ledger)
            months_by_key = _book_months(vid, ledger)
            if months_by_key is not None:   # a root the book does not name reads as the user's own and is left out: the calendar tells
                months_by_key.update({k: None for k in unplaced})
            if months_by_key is not None and _takes(acct.get_positions, "book_months"):
                # TW futures: only the contract months the book holds are the bot's
                positions = acct.get_positions(env, book_months=months_by_key)
            else:
                months_by_key = None
                positions = _past_rate_limit(vid, lambda: acct.get_positions(env))
            if _empty_read_untrusted(acct, positions, ledger or unplaced):
                raise RuntimeError("the broker answered 查無資料 for positions while the bot's book holds "
                                   f"{','.join(sorted(ledger or unplaced))} — not treated as closed")
            _RUN.setdefault("read", {})[vid] = (acct, months_by_key, ledger is not None)
            waits_left = _RATE_LIMIT["left"]
        except _SnapshotLag as e:
            logging.error(f"[{vid}] position snapshot has not caught up with the last order: {e} — not closed")
            # a deliberate skip with positions possibly still open = P1 (.claude/docs/notifications.md,
            # manual_close_required): the user must hear it; the raw times stay in the log, not in the row
            keys = ",".join(sorted(ledger)) if ledger else ""
            if ledger:
                unclosed |= set(ledger)
                for k in ledger:
                    _note(vid, k, "snapshot_lag")
            _record_order_error(keys or "*", vid, _lag_text(vid),
                                {"kind": "manual_close_required", "symbols": keys, "reason": "snapshot_lag"})
            errors += 1
            sweep_ok = False
            continue
        except Exception as e:
            logging.error(f"[{vid}] get_positions failed: {e}")
            _note_spot(vid, spot_by[vid])
            _record_not_closed("*", vid, e, f"close-all: get_positions failed: {e}")
            errors += 1
            sweep_ok = False
            continue
        # Agent-written account libs sometimes return the reconciler dict shape
        # ({symbol: {side, size}}) instead of the contract list — iterating a
        # dict yields key strings and would crash the whole flatten. Adapt.
        if isinstance(positions, dict):
            positions = [{"symbol": k, **(v if isinstance(v, dict) else {})}
                         for k, v in positions.items()]
        for k in sorted(unplaced):
            ledger.pop(k, None)   # _by_the_account may have put it back
            spot_book.pop(k[:-5] if k.endswith("@spot") else None, None)
            if k.endswith("@spot") or any(_book_key(vid, str(p.get("symbol") or "").replace("-", "").upper()) == k
                                          and p.get("size") != 0 for p in positions or []):
                unclosed.add(k)
                errors += 1
                logging.error(f"[{vid}] {k}: an old record of it names no exchange, and more than one account here may own it — not closed")
                _say_unclear(k, vid, "account")
            else:
                closed_symbols.add(k)   # this account holds none: its book of it starts again at nothing
        asked, hidden, whole_rows = {}, set(), {k: dict(r) for k, r in (ledger or {}).items()}   # before what stops closed comes off (_stops_off_again)
        if ledger and has_order:
            errors += _what_stops_closed(_pf, vid, env, ledger, unclosed, asked)
        if ledger and hasattr(acct, "positions_for_close"):   # its list may be behind: what it does not show would stay open, off the book
            try:
                positions = acct.positions_for_close(env, positions, {
                    (k, r["side"]): float(r["qty"]) for k, r in ledger.items() if r.get("qty") and not r.get("legacy") and not k.endswith("@spot")})
            except Exception as e:
                logging.error(f"[{vid}] get_positions failed: {e}")
                _record_not_closed("*", vid, e, f"close-all: get_positions failed: {e}")
                errors += 1
                sweep_ok = False
                unclosed |= set(ledger)
                continue
            shown = {(str(p.get("symbol")), p.get("side")) for p in positions or []}
            for k, r in ledger.items():   # not on the list, and not known to be over: not closed, and it stays in the book
                if r.get("qty") and not r.get("legacy") and not k.endswith("@spot") and (k, r["side"]) not in shown and _pf.side_still_open(k, r["side"], vid) is not False:
                    hidden.add(k)
                    unclosed.add(k)
                    errors += 1
                    logging.error(f"[{vid}] {k}: no {r['side']} position is listed, and the exchange's history does not say that it is over — not closed")
                    _record_order_error(k, vid, _check_by_hand(_pf, vid, k, r))
        month_of = (_book_months(vid, ledger) if months_by_key is None else None, getattr(acct, "contract_month", None))
        if ledger:
            _own_beside(vid, ledger, positions, own_by.setdefault(vid, {}), *month_of)
            for k in {*asked, *hidden}:   # counted here, what they have not answered for would read as theirs
                own_by[vid].pop(k, None)
            if not venue_traits.has(venue_of(vid), "hand_wired"):
                unseen[vid] = {k: dict(ledger[k]) for k, own in own_by[vid].items() if own + float(ledger[k]["qty"]) <= 1e-9}
        if asked:
            asked_by[vid] = _own_asked(vid, asked, positions, unsettled)
        if positions and not has_order:
            logging.error(f"[{vid}] HAS POSITIONS but no lib/order_{vid}.py — cannot flatten")
            _record_order_error("*", vid, f"close-all: positions exist but no order_{vid} lib")
            errors += 1
            sweep_ok = False
            continue
        if venue_traits.has(venue_of(vid), "windows_identity") and positions and not _capital_order_identity_ok():
            # never "try and see" under the wrong identity (HALT above still holds).
            # ONE merged row naming every skipped key: order_errors keeps only 5, so
            # a row per position would push real crypto failures out
            skipped = set()
            for p in positions:
                key = _book_key(vid, str(p.get("symbol") or "*").upper())
                if ledger is not None:
                    led = ledger.get(key)
                    if not led or led.get("side") != p.get("side"):
                        continue  # not the bot's — flatten would leave it anyway
                unclosed.add(key)
                skipped.add(key)
                _note(vid, key, "identity")
                logging.error(f"[{vid}] {key} NOT closed — this process cannot log in to SKCOM")
                errors += 1
            if skipped:
                keys = ",".join(sorted(skipped))
                _record_order_error(keys, vid, "close-all: 群益部位未平倉(此身分無法登入群益 API),"
                                               "請在群益下單軟體手動平倉",
                                    {"kind": "manual_close_required", "symbols": keys,
                                     "reason": "identity"})
            continue
        try:
            order = importlib.import_module(f"lib.order_{venue_of(vid)}") if has_order else None
        except Exception as e:   # one venue's lib failing to load stops only that venue's close
            logging.error(f"[{vid}] lib.order_{vid} failed to load: {e}")
            _note_spot(vid, spot_by[vid])
            _record_order_error("*", vid, f"close-all: lib.order_{venue_of(vid)} failed to load ({type(e).__name__}: "
                                          f"{str(e)[:200]}) — this venue not closed")
            unclosed |= {_book_key(vid, str(p.get("symbol") or "*").upper()) for p in (positions or [])}
            errors += 1
            sweep_ok = False
            continue
        # managed SPOT inventory sells down too(2026-08-05「現貨也賣掉」)—
        # must run even when swap is flat, so no early-continue before it
        own_by.setdefault(vid, {})   # read, with nothing of the book's there: not None, which is not read
        if order is not None and hasattr(order, "place_spot_market_order"):
            c2, e2, s2, u2 = _flatten_spot(vid, order, env, spot_book,
                                           lambda k, vid=vid: _held(vid, k), kept)
            closed += c2
            errors += e2
            closed_symbols |= s2
            unclosed |= u2
        if not positions:
            continue
        if ledger:
            # the bot's netted share (a one-way account merged its entry into the
            # user's opposite position): give the user their position back first
            c3, e3 = _restore_netted(vid, order, env, positions, ledger, closed_symbols, unclosed,
                                     lambda k, vid=vid: _held(vid, k), lambda: acct.get_positions(env), waits_left)
            closed += c3
            errors += e3

        def close_row(p, how=None, vid=vid, acct=acct, order=order, ledger=ledger, asked=asked, months_by_key=months_by_key, positions=positions,
                      closed_symbols=closed_symbols, unclosed=unclosed, whole_rows=whole_rows, month_of=month_of, sent_of={}):
            # `how`: None = the first look at it; else the second (_look_again): 'lost' = what is missing was the bot's, 'as_is' = it closes as ever
            nonlocal closed, errors, sweep_ok
            # One bad row must not abort the rest of the flatten — every branch
            # below either closes, records dust, or records a visible error.
            sym = ""
            cid = None
            lots_row = False
            before = 0.0   # 富邦: lots of this close that filled in earlier orders of it (_close_in_parts)
            in_parts, parted = venue_traits.has(venue_of(vid), "close_in_parts"), None   # parted: what filled over all its orders (close_in_parts)
            try:
                sym = (p.get("symbol") or "").replace("-", "").upper()
                key = _book_key(vid, sym)
                side, size = p.get("side"), float(p.get("size", 0))
                if not sym or side not in ("long", "short") or size <= 0:
                    logging.error(f"[{vid}] unflattenable row skipped: {p!r:.120}")
                    if sym:
                        _record_order_error(key, vid, f"close-all: bad position row (side={side})")
                        errors += 1
                        unclosed.add(key)
                    else:
                        sweep_ok = False  # a row we can't even name may be any book key
                    return
                price = float(p.get("mark_price", 0) or 0)
                if ledger is not None:
                    # ledger scope: close min(bot's book, what's actually held
                    # on that side) — never the account row itself. A row the
                    # ledger doesn't claim (manual position, or the bot's book
                    # is on the other side) is left completely alone.
                    led = ledger.get(key)
                    if not led or led.get("side") != side:
                        logging.info(f"[{vid}] {sym} {side} {size} not the bot's — untouched")
                        return
                    if venue_traits.has(venue_of(vid), "resolved_contracts") and month_of[1]:   # a row per contract month
                        size = _row_lots(led, month_of[1](sym), size, (month_of[0] or {}).get(key))
                        if size <= 0:
                            logging.info(f"[{vid}] {sym} {side}: a month the bot's book does not hold — the user's, untouched")
                            return
                    # no 'qty' at all = a lib.portfolio from before the
                    # quantity book (files reach a machine one at a time)
                    qty = None if led.get("legacy") else led.get("qty")
                    if qty is not None:
                        # the bot's own quantity — no price in between, so the
                        # close is what was bought whatever the mark did since
                        size = min(size, float(qty))
                    elif not price:
                        # can't convert the ledger's USD book to base units —
                        # skipping is the safe direction (never widen to the
                        # account row, that's the manual-position bite)
                        logging.error(f"[{vid}] {sym}: no mark price — bot close skipped")
                        _record_order_error(key, vid, "close-all: no mark price for ledger scope")
                        errors += 1
                        unclosed.add(key)
                        return
                    else:
                        size = min(size, float(led["size"]) / price)
                book_lots = (ledger.get(key) or {}).get("qty") if ledger is not None else None
                most = float(book_lots or 0)   # of the key, over all its rows
                held, until, hold_why = _close_held(vid, key, side, book_lots)
                if held:
                    # not 'unconfirmed': nothing was sent this run, and the hold must not restart here
                    unclosed.add(key)
                    own_by.get(vid, {}).pop(key, None)   # as below: the reconciler reads it once that one is settled
                    _note(vid, key, "queued")
                    logging.warning(f"[{vid}] {key}: an earlier close is not reported yet — not sent again")
                    _record_order_error(key, vid, *_held_row(vid, key, until, hold_why))
                    errors += 1
                    return
                gone, which = _unread_gone(vid, key, side) if book_lots else (0.0, None)
                if gone:
                    most = float(book_lots) - gone
                    size = min(size, most)
                    logging.warning(f"[{vid}] {key}: the account is {gone:g} short by the close sent before — counted as filled")
                    own_by.get(vid, {}).pop(key, None)
                    to_claim.add((vid, key))   # its book row stays: the claim takes them off it
                    if which:
                        unclosed.add(key)
                        _note(vid, key, "unconfirmed")
                        say, extra = _pf.close_seen_filled_row(key, which[0])
                        if _record_order_error(key, vid, "close-all: " + say, extra=extra, repeat=which[1]):   # said before: a silent row, for this press's page
                            which[2]()
                        errors += 1
                    if size <= 0:
                        return
                held_back = _held(vid, key)
                beside = own_by.get(vid, {}).get(key)
                if not held_back and book_lots and beside is not None:
                    try:
                        left = _left_by_hand(vid, key, ledger[key], beside + float(book_lots), how == "lost")
                        if how is None and left >= float(book_lots) and hasattr(_pf, "lost_at_close"):   # not in an older lib
                            why = _pf.lost_at_close(vid, key, ledger[key], beside + float(book_lots))
                            if why:
                                later.setdefault((vid, key), {"side": side, "why": why, "held": beside + float(book_lots), "row": ledger[key], "acct": acct,
                                                              "months": months_by_key, "of": month_of, "at": _read_at(acct), "close": close_row,
                                                              "ledger": ledger, "order": order, "whole": whole_rows.get(key)})
                                _stops_back(vid, order, env, key, side)
                                return
                        unsaid = left < float(book_lots) and hasattr(_pf, "tell_close_left") and _pf.loss_not_said(vid, key)   # not in an older lib
                    except OSError as e:   # what the user closed since the last one is not known: not sent
                        logging.error(f"[{vid}] {key}: what was closed by hand cannot be read ({type(e).__name__}: {e}) — not closed")
                        _say_unclear(key, vid, "unread")
                        unclosed.add(key)
                        errors += 1
                        return
                    if unsaid:
                        rest = beside + float(book_lots) - left
                        if rest > 1e-9:
                            kept[(vid, key)] = (side, float(book_lots) - left, rest, rest * price if price else None)
                    if not left:
                        logging.warning(f"[{vid}] {key}: closed by hand since the last close-all — nothing of the bot's left to close")
                        closed_symbols.add(key)
                        return
                    if left < float(book_lots):   # the rest of the book is gone from the account: more would close the user's own
                        logging.warning(f"[{vid}] {key}: {left:g} of {float(book_lots):g} left since the last close-all, the rest closed by hand")
                        most = min(most, left)
                        size = min(size, left)
                if held_back:
                    # a close of unknown outcome is parked on it: only the rest is closed —
                    # resending the parked part could take the user's own position too
                    if ledger is None:
                        share = _unparked_share(size * price, held_back)
                        size *= share
                    else:
                        share = _unparked_share(led.get("size"), held_back)
                        bot_qty = (float(led["qty"]) if led.get("qty") is not None and not led.get("legacy")
                                   else float(led["size"]) / price)
                        most = min(most, bot_qty * share)
                        size = min(size if venue_traits.has(venue_of(vid), "resolved_contracts") else float(p.get("size", 0)), bot_qty * share)
                    size = float(f"{size:.12g}")
                    own_by.get(vid, {}).pop(key, None)   # that close may have filled: not known what is the user's
                    unclosed.add(key)  # its book keeps describing the parked part
                    _note(vid, key, "unconfirmed")
                    logging.warning(f"[{vid}] {key}: a close of unknown outcome is parked — "
                                    f"closing {share:.0%} of it, the parked part is left")
                    if size <= 0:
                        return
                wait = asked.get(key)
                if wait and wait["side"] == side:   # what they closed by hand since the last one may be what is still to go
                    try:
                        left = _pf.left_by_hand(vid, key, {**led, "qty": wait["left"]}, _held_by_side(vid, positions).get((key, side), 0.0))
                    except OSError as e:
                        logging.error(f"[{vid}] {key}: what was closed by hand cannot be read ({type(e).__name__}: {e}) — not closed")
                        _say_unclear(key, vid, "unread")
                        errors += 1
                        return
                    # all that is in question stays, however little of it the exit that asked was to close
                    size = min(size, float(f"{max(0.0, (wait['left'] if left is None else left) - wait['qty']):.12g}"))
                    if size <= 0:
                        logging.warning(f"[{vid}] {key}: nothing left to close but what the user is asked about")
                        return
                # 群益's close names the near month, not the row's. A row of a month that has settled is not sent
                # (_settled_row); any other month's still is, so between the entry roll and the settlement it
                # can open the near month instead of closing the one held (known, accepted: Wei).
                if venue_traits.has(venue_of(vid), "resolved_contracts") and not _CAPITAL_FUT_RE.match(sym):
                    logging.error(f"[{vid}] {sym}: not a TX/MTX/TM futures contract — not sent")
                    _record_order_error(key, vid, f"close-all: 群益非期貨部位({sym}),"
                                                  "請在群益下單軟體手動平倉")
                    errors += 1
                    unclosed.add(key)
                    return
                if venue_traits.has(venue_of(vid), "resolved_contracts"):
                    size, stays = _settled_row(_pf, acct, vid, positions, key, sym, side, size, led if ledger is not None else None)
                    if stays:
                        _note_settled(vid, key, sym, acct.contract_month(sym))
                    if book_lots:   # every order names the near month: over all its rows, no more goes than the book holds
                        size = min(size, most - sent_of.get(key, 0.0))
                    if size <= 0:
                        return
                    sent_of[key] = sent_of.get(key, 0.0) + size
                _tw_clock_probe(vid)
                # a lots position (futures_contracts / shares — paper reports it
                # with unit "contracts") is closed by its lot count: a notional
                # close would be refused, or sized wrong
                lots_row = p.get("unit") == "contracts" and not venue_traits.has(venue_of(vid), "lots_close_partial")
                cid = f"flat{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
                cost = _book_cost(ledger.get(key) if ledger is not None else None, size, size * price)
                if lots_row:
                    if not hasattr(order, "place_contract_market_order"):
                        raise RuntimeError(f"{sym}: a lots position, and lib.order_{vid} has no "
                                           f"lots close")
                    size = float(int(round(size)))
                    if size <= 0:
                        logging.info(f"[{vid}] {sym} {side}: under one lot — nothing to close")
                        closed_symbols.add(key)
                        return
                    _still_paused()
                    _arm_mark(vid, order, key, sym, -1 if side == "long" else 1, cost)
                    result = order.place_contract_market_order(
                        env, sym, side, int(size), p.get("contract_value") or 1.0,
                        client_order_id=cid, reduce_only=True, **_user_close(order.place_contract_market_order))
                else:
                    try:
                        # step/min_qty gate ONLY — deliberately no price arg: with
                        # it format_qty also enforces MIN_NOTIONAL, which Binance
                        # EXEMPTS for reduce-only orders, so a perfectly closable
                        # position would be left behind as "dust" (audit S2). A
                        # venue that does reject the close reports it as a visible
                        # error below, not a silent leave.
                        _past_rate_limit(vid, lambda: order.format_qty(env, sym, size))
                    except ValueError as e:
                        # only a confirmed below-minimum is dust: a suspended / delisting contract raises
                        # ValueError too, and booking it flat would let close_then_unbind drop its keys
                        if not _BELOW_MIN_RE.search(str(e)):
                            raise
                        logging.info(f"[{vid}] {sym} {side} {size} below minimum — dust left")
                        closed_symbols.add(key)  # dust is still "as flat as it gets"
                        return
                    kw = _user_close(order.close_position_partial)
                    if months_by_key is not None and _takes(order.close_position_partial, "book_months"):
                        kw["book_months"] = months_by_key.get(key, set())
                    cap_base = _capital_base(key) if venue_of(vid) == venue_traits.CAPITAL else None
                    sj_base = _sinopac_base(key) if venue_of(vid) == _SINOPAC else None
                    pres_base = _president_base() if venue_of(vid) == venue_traits.PRESIDENT else None
                    if _FUBON and venue_of(vid) == _FUBON:
                        whole = float(int(size + 0.5))   # the lots the lib would send
                        _fubon_base(key)   # read before the first send

                        def send_part(lots, n):
                            _arm_mark(vid, order, key, sym, -1 if side == "long" else 1, cost * lots / whole)
                            return _past_rate_limit(vid, lambda: order.close_position_partial(
                                env, sym, side, lots, client_order_id=f"{cid}-{n}", **kw))

                        def book_part(lots, res):
                            _log_close(vid, key, side, lots, res, price, False)
                            _fubon_park_close(key, side, int(lots), res, _fubon_base(key))
                            _drop_mark()
                        before, size, result = _close_in_parts(whole, order.max_lots, send_part, book_part)
                        fub_base = _fubon_base(key)
                    elif in_parts:
                        total, unit, name, tries = size, cost / size, cid, []
                        share = _share_left(ledger, asked, key) if book_lots else None
                        shows = [float(p.get("size") or 0)]   # what is to be on that side once the orders so far show

                        def look():   # also before one the lib sends again: not once trading was started since the first
                            _RATE_LIMIT["waited"] = _RATE_LIMIT["waited"] or bool(tries)
                            tries.append(1)
                            if _resumed():
                                raise NotSent("started")

                        def send_part(qty, n):
                            nonlocal size, cid
                            size, cid = qty, f"{name}-{n}"   # what the branches below take for the order that is out
                            _arm_mark(vid, order, key, sym, -1 if side == "long" else 1, unit * qty, look=look)
                            try:
                                res = _past_rate_limit(vid, lambda: order.close_position_partial(env, sym, side, qty, client_order_id=cid, **kw))
                            except NotSent as e:
                                raise _Resumed(RESUMED) if e.why == "started" else e
                            if res is False:
                                _drop_mark()
                                return None
                            _raise_if_fill_unknown(res)
                            try:
                                got = _log_close(vid, key, side, qty, res, price, False, strict=_MARK is not None)[0]
                            except Exception as e:
                                _leave_mark()
                                raise _NotBooked(f"{type(e).__name__}: {e}") from e
                            _drop_mark()
                            got = qty if got is None else got
                            shows[0] = max(0.0, shows[0] - got)
                            return got

                        def left(done):
                            nonlocal errors
                            _RATE_LIMIT["waited"] = True
                            _still_paused()
                            if not order.may_close_more():
                                raise _NoMore("the time for it is up")
                            rest = total - done
                            if share is not None:   # what its stops closed since comes off once: from the row less what is booked of it
                                whole, asks = whole_rows[key], {}
                                had = float(whole["qty"])
                                row = {key: {**whole, "qty": had - done, "size": float(whole["size"]) * (had - done) / had}}
                                bad = _what_stops_closed(_pf, vid, env, row, unclosed, asks)
                                errors += bad
                                if bad and not asks:
                                    raise _NoMore("what its stops closed is not known", said=True)
                                if asks:
                                    asked.update(asks)
                                    own_by.get(vid, {}).pop(key, None)
                                rest -= max(0.0, share - done - _share_left(row, asks, key))
                            rest = float(f"{max(0.0, rest):.12g}")
                            rows = acct.positions_for_close(env, _rows_of(vid, acct, env, months_by_key), {(key, side): rest}) if rest else []
                            shows[0] = min(shows[0], _held_by_side(vid, rows).get((key, side), 0.0))
                            return min(rest, shows[0])
                        over = False
                        try:
                            parted, over = close_in_parts(size, send_part, left)
                        finally:
                            if not over:   # what is left has its stop again now, not a round later
                                _stops_back(vid, order, env, key, side)
                        size, result = parted if over else total, False if not parted else {"executed_qty": parted}
                    else:
                        _arm_mark(vid, order, key, sym, -1 if side == "long" else 1, cost)
                        result = _past_rate_limit(
                            vid, lambda: order.close_position_partial(env, sym, side, size, client_order_id=cid, **kw))
                _raise_if_fill_unknown(result)
            except Exception as e:
                if isinstance(e, _NotBooked):   # its mark is said with the other orders left out, once this run is over
                    logging.error(f"[{vid}] {key}: closed, and the book could not be written ({e}) — no more of it is sent")
                    own_by.get(vid, {}).pop(key, None)
                    _note(vid, key, "unconfirmed")
                    unclosed.add(key)
                    errors += 1
                    return
                part, e = (e, e.cause) if isinstance(e, _PartFailed) else (None, e)
                if part and not isinstance(e, _Resumed):
                    _drop_mark()
                    logging.error(f"[{vid}] {key}: closed {part.done:g}, the next order was not taken: {e}")
                    _note_reply(vid, key, e)
                    _note(vid, key, "partial")
                    _record_order_error(key, vid, _part_words(key, part.done, part.left, False), _still_open_row(key, part=True))
                    errors += 1
                    unclosed.add(key)
                    return
                u = _unknown_outcome(e, vid, sym, cid) if sym else None
                if u is not None:
                    # the close may have filled: parked, its key keeps its book until it is known
                    led = ledger.get(_book_key(vid, sym)) if ledger is not None else None
                    if in_parts and getattr(e, "sent_qty", None):
                        size = min(size, float(e.sent_qty))   # the one order: what went before it is booked, what was to follow never left
                    cost = _book_cost(led, size, float(size) * float(p.get("mark_price", 0) or 0))
                    _pf.park_or_halt(_book_key(vid, sym), vid, u,
                                     (-1.0 if side == "long" else 1.0) * cost,
                                     True, sign=-1 if side == "long" else 1)
                    _drop_mark()
                    unclosed.add(_book_key(vid, sym))
                    _note(vid, _book_key(vid, sym), "unconfirmed")
                    errors += 1
                    return
                _drop_mark()
                if sym and _refuse_tw_futures(vid, _book_key(vid, sym), e):
                    unclosed.add(_book_key(vid, sym))
                    errors += 1
                    return
                done = getattr(e, "closed", 0.0) if in_parts else 0.0
                logging.error(f"[{vid}] close {p.get('symbol')} failed" + (f", {done:g} of {total:g} closed before it" if done else "") + f": {e}")
                if done and not isinstance(e, _Resumed) and not settling_row(vid, e):
                    if not isinstance(e, _NoMore):
                        _note_reply(vid, key, e)
                    _note(vid, key, "partial")
                    if not getattr(e, "said", False):
                        _record_order_error(key, vid, f"close-all: {sym} 未平完(成交 {done:g} / {total:g}),剩下的仍是 Blave 的部位")
                        errors += 1
                    unclosed.add(key)
                    return
                if sym:
                    _note_reply(vid, _book_key(vid, sym), e)
                _record_not_closed(_book_key(vid, sym) if sym else "?", vid, e, f"close-all: {e}")
                errors += 1
                if sym:
                    unclosed.add(_book_key(vid, sym))
                return
            if result is False:
                _drop_mark()
                # nothing filled: a close this small is not taken (Bybit under $5, Hyperliquid a part under $10), or the
                # leg went between the read and the send. A size under the venue's step never gets here (format_qty above)
                if not _still_held(acct, env, vid, key, side):
                    logging.info(f"[{vid}] {sym} {side}: gone before the close — nothing sent")
                    closed_symbols.add(key)
                    if ledger and key in ledger and not venue_traits.has(venue_of(vid), "hand_wired"):
                        unseen.setdefault(vid, {})[key] = dict(ledger[key])   # the read before showed it: may still be there
                    return
                label = venue_traits.get(venue_of(vid), "label") or vid
                part_min = venue_traits.get(venue_of(vid), "part_close_min")
                logging.error(f"[{vid}] {sym}: close of {size} not taken — still open")
                _record_order_error(key, vid, "close-all: " + (
                    "這筆平倉沒有成交，部位還在。跟 agent 說要平倉。" if venue_of(vid) == "paper"
                    else f"部位還在，{label} 不收低於 {part_min} 美元的部分平倉。到官網至少平 {part_min} 美元，會動到你自己的部位。"
                    if part_min
                    else f"{label} 這筆平倉沒有成交，部位還在。到 {label} app 平掉。"))
                errors += 1
                unclosed.add(key)
                _note(vid, key, "no_fill")
                return
            got, tw_lots = _log_close(vid, key, side, size, result, price, lots_row) if parted is None else (parted, False)
            park = None
            if venue_of(vid) == venue_traits.CAPITAL and isinstance(result, dict) and not lots_row:
                park = _capital_park_close(key, side, int(round(float(size))), result, cap_base)
            if venue_of(vid) == _SINOPAC and isinstance(result, dict) and not lots_row:
                park = _sinopac_park_close(key, side, int(round(float(size))), result, sj_base)
            if _FUBON and venue_of(vid) == _FUBON and isinstance(result, dict):
                park = _fubon_park_close(key, side, int(round(float(size))), result, fub_base)
            if venue_of(vid) == venue_traits.PRESIDENT and isinstance(result, dict) and not lots_row:
                park = _president_park_close(key, side, int(round(float(size))), result, pres_base)
            _drop_mark()
            if venue_traits.has(venue_of(vid), "close_needs_fill") and (
                    not isinstance(result, dict) or result.get("status") != "filled"
                    or float(result.get("executed_qty") or 0) + 1e-9 < size):
                # 'sent' = accepted, no fill seen within the timeout — may or
                # may not have filled; never book an unconfirmed close as flat
                got = result.get("executed_qty") if isinstance(result, dict) else None
                status = result.get("status") if isinstance(result, dict) else None
                # 統一 0000 with no match row is 'sent': an IOC the market didn't take, or a fill
                # not reported yet — not known either way, unlike a fill short of the size
                _note(vid, key, "unconfirmed" if status in ("sent", "unknown") and not float(got or 0)
                      else "partial" if float(got or 0) else "no_fill")
                if venue_of(vid) == venue_traits.CAPITAL and status == "sent" and not float(got or 0):
                    _CAP_QUEUED[key] = _capital_hold_until(time.time())
                logging.error(f"[{vid}] {sym}: close not confirmed filled ({got}/{size})")
                label = venue_traits.get(venue_of(vid), "label") or vid
                said = None
                done = before + float(got or 0)
                fubon = _FUBON and venue_of(vid) == _FUBON and done
                if fubon:
                    _note(vid, key, "partial")
                if tw_lots and (not isinstance(result, dict) or _outcome_open(result) or _rest_open(result)):
                    timed = _no_report_row(vid, key, side, result if isinstance(result, dict) else {}, book_lots)
                    # None: before the open with nothing holding a second one back. Not known all the same
                    text, extra = timed or (None, {"kind": KIND_UNCONFIRMED, "symbols": key, "reason": "no_report"})
                    if isinstance(park, str):
                        extra["park_id"] = park   # its claim writes still_open (lib.portfolio.mark_park_released)
                        if timed and extra["reason"] == "no_report" and (float(got or 0) or _reconciler()._unanswered(venue_of(vid), result)):
                            extra["close_waits_short"] = True
                    elif park is False:
                        extra["unparked"] = True   # its park id comes with the park file (reconciler._put_back)
                    if done or _part_filled(vid, key, side):
                        extra["part_filled"] = True   # what does not fill is the rest only
                    if fubon:
                        text = _part_words(key, done, whole - done, True, "close_waits_short" in extra)
                    elif extra["reason"] == "no_report":
                        text = _no_report_words(vid, "part_filled" in extra, "close_waits_short" in extra)
                    said = (text, extra)
                elif tw_lots and done:
                    said = (_part_words(key, done, whole - done, False) if fubon else
                            f"close-all: 平倉單只成交一部分，其餘部位還在。到{_broker(vid)} app 平掉。",
                            {**_still_open_row(key, part=True), **({"park_id": park} if isinstance(park, str) else {"unparked": True} if park is False else {})})
                elif tw_lots and status == "sent":
                    said = _no_fill_row(vid, key, side)
                _record_order_error(key, vid, *(said or (
                    f"close-all: {label}平倉未確認成交({got or 0}/{size:g} 口),請到{label}下單軟體確認部位",)))
                errors += 1
                unclosed.add(key)
                return
            if got is not None and got + max(1e-12, size * 1e-9) < size:
                logging.error(f"[{vid}] {sym}: close filled {got}/{size} — the rest stays the bot's")
                _record_order_error(key, vid, f"close-all: {sym} 未平完(成交 {got:g} / {size:g}),"
                                              "剩下的仍是 Blave 的部位")
                errors += 1
                unclosed.add(key)
                _note(vid, key, "partial")
                return
            closed += 1
            closed_symbols.add(key)
            logging.info(f"[{vid}] closed {side} {sym} ({size})")
            if book_lots and not venue_traits.has(venue_of(vid), "hand_wired") and size < float(book_lots) - max(1e-9, 1e-6 * float(book_lots)):
                stays = max(0.0, float(p.get("size") or 0) - size) if parted is None else shows[0]   # on that side, once this close shows
                part_closed[(vid, key)] = (side, size, float(book_lots), stays, acct,
                                           _pf.agreed_own(vid, key, ledger[key]) if hasattr(_pf, "agreed_own") else None)   # not in an older lib
        for p in positions:
            close_row(p)
    settle_end = _given_back(settle_end, closing)
    untold = set()   # (vid, key) with less there than there was, by two reads or not known yet: said once its book is right
    try:
        for (vid, key), at, how, held, found in _look_again(_pf, env, later, settle_end):
            n, held, rows, why = _stops_off_again(_pf, vid, key, at, env, held, unclosed_by[vid], asked_by)
            errors += n
            if why:
                if why == "again":
                    later[(vid, key)] = at
                elif why == "asked":   # said there; the book keeps it
                    own_by[vid][key] = _pf.agreed_own(vid, key, at["row"])
                    if how == "lost":
                        untold.add((vid, key))
                continue
            own_by[vid][key] = held - float(at["row"]["qty"])
            for p in rows or found:
                at["close"](p, how, positions=rows or found)
    except _Resumed:
        pass
    untold |= {*later, *kept}
    for (vid, key), (_, _, rest, *_) in kept.items():   # should its close not go through: what it was to leave there is the user's,
        if key in own_by.get(vid, {}):   # not just what is there beside the whole book
            own_by[vid][key] = round(rest, 12)
    errors += _not_read_yet(_pf, later, unclosed_by, own_by, _resumed())
    _RATE_LIMIT["end"] = None   # nothing more is sent: that last read may wait for a 429 in an agent turn too, for what is left of RATE_LIMIT_MAX_S
    errors += _still_there(env, part_closed, closed_by, unclosed_by, own_by)
    for vid in closed_by:
        _watch_hand_closes(vid, swept_by.get(vid, set()) | spot_by.get(vid, set()), closed_by[vid], unclosed_by[vid],
                           {**own_by.get(vid, {}), **asked_by[vid]} if vid in asked_by else own_by.get(vid), {k for v, k in untold if v == vid})
        done = set(closed_by[vid])
        if sweep_ok:
            # flatten's contract is "the bot's book is empty afterwards" — zero
            # every ledger symbol, including one whose account row was already
            # gone (user closed it by hand earlier; the stale book entry must not
            # survive the button that promises a clean slate) — except a position
            # this run left open, whose book must keep describing it, and one with a close
            # of unknown outcome: its fill is still to be booked, off this row
            # (an order lib parks under its venue's name, an added account's too)
            done |= {k for k in swept_by.get(vid, set())
                     if not any((v, k) in parked_held for v in (vid, venue_of(vid), None))}
        # a key with one row closed and another left open is still open
        done -= unclosed_by[vid]
        done -= {r["key"] for r in _RUN.get("settled") or () if r["venue"] == vid}
        done -= _close_unclaimed(vid, done) | {k for v, k in to_claim if v == vid}
        try:
            tells = getattr(_pf, "tells_netted_left", None)   # not in an older lib
            with tells(done, venue=vid) if tells else contextlib.nullcontext():
                if per_venue:
                    zero_ledger_symbols(done, venue=vid)
                else:
                    zero_ledger_symbols(done)
        except Exception as e:   # the seed locked or broken: the closes are in the log; the other venues go on
            errors += 1
            logging.error(f"close-all: {vid} book of {sorted(done)} not zeroed ({type(e).__name__}: {e})")
            _record_order_error("*", vid, f"close-all: the book was not zeroed: {e}")
        else:
            _say_left(_pf, vid, {k: v for (at, k), v in kept.items() if at == vid and k in done})
            blank = {k: row for k, row in unseen.get(vid, {}).items() if k in done}
            if blank and hasattr(_pf, "note_zeroed_unseen"):   # not in an older lib
                _pf.note_zeroed_unseen(vid, blank)
        if hasattr(_pf, "tell_hand_close_broken"):   # not in an older lib; once the closed ones are off the book
            _pf.tell_hand_close_broken(vid, last=False)
    # no settle here: flatten() holds the park lock (see there), so what was parked after the
    # opening settle is still parked now — its fill, if any, is booked only after this run.
    # One row per order left out (designer v034 UX P1-2): close_all marks the 「沒有一起平倉」
    # kind; park_id / inflight_id let it end in place once the order is known.
    left = []   # (key, venue, {"park_id": …} or {"inflight_id": …})
    booked = _drop_answered()
    try:
        others = _accounts_beside()
        for pid, e in _pf._unconfirmed.read_held().items():
            if e.get("key") and e.get("venue") not in others and not (pid in booked and e.get("sending")):
                left.append((e["key"], e.get("venue"), {"park_id": pid, "reduce_only": bool(e.get("reduce_only")), **(e.get("ask") or {})}))
    except Exception:
        left = [(k, None, {}) for k in sorted(parked_before or {}) if k]
    # an order still in flight (its marker survived _wait_for_inflight) may have an outcome
    # nobody knows yet either — the same row, so 全部平倉 never reads as flat over it
    try:
        from lib.execute import _INFLIGHT_DIR
        for f in sorted(os.listdir(_INFLIGHT_DIR)) if _markers_here() else ():
            if f.endswith(".json"):
                try:
                    with open(os.path.join(_INFLIGHT_DIR, f)) as fh:
                        doc = json.load(fh)
                    mk = str(doc.get("key") or "").split("#")[0]
                except (OSError, ValueError):
                    continue
                if mk:
                    left.append((mk, None, {"inflight_id": f[:-5], **_marker_closes(mk, doc.get("signed_diff"), swept_by, own)}))
    except (ImportError, OSError):
        pass
    for key, venue, ident in left:
        _note(venue or "*", key, "unconfirmed")
        _record_order_error(key, venue or "*",
                            "close-all: 這個標的有一筆結果不明的單，那部分沒平。"
                            "請到交易所核對部位。",
                            extra={"kind": "order_unconfirmed", "stuck": True, "close_all": True, **ident})
        errors += 1
    if SCOPE is not None:
        # every venue this run was asked to close must have been read here: one this flatten does
        # not know (no keys / unverified / no libs) closed nothing, and an unbind on it would drop
        # the keys over open positions
        read = set(_RUN.get("read") or {})
        for vid in sorted(SCOPE - read - {venue_of(r) for r in read}):
            logging.error(f"[{vid}] close-all: in --venues but its positions were never read — not flat")
            if (vid, "*") not in _RUN["err"]:   # the read that failed is on record with its own reason: one row, not two
                _record_order_error("*", vid, f"close-all: {vid} positions not read here (not bound, unverified "
                                              "or no account/order lib) — not closed")
            unclosed_by.setdefault(vid, set()).add("*")
            _note(vid, "*", "unread")
            errors += 1
    elif not errors and not _RUN.get("read"):   # not one venue read: "no error" is not flat (audit ma-ui-026 九-3)
        logging.error("close-all: no exchange was read — nothing closed")
        _record_none_read()
        errors += 1
    _RUN["closed_by"], _RUN["unclosed_by"] = closed_by, unclosed_by
    if REQUEST_ID is not None:
        errors += _verify_flat(env, settle_end)
    if any(unclosed_by.values()):
        # a close accepted but not confirmed filled (群益) is still in the book;
        # the reconciler's capital positions snapshot is up to 300 s old, so a
        # round kicked now sees it as held and sends a second reduce leg — on
        # capital sNewClose=2 opens the reverse. The heartbeat is late enough
        # for the snapshot to refresh first.
        logging.warning("close-all: positions left open — the heartbeat re-reads, no kick")
    else:
        _kick_reconciler()
    logging.info(f"flatten done: {closed} closed, {errors} errors")
    _RUN["errors"] = errors
    return errors == 0


_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_VENUE_ID_RE = re.compile(r"^[a-z0-9_]{1,32}$")


def _parse_argv(argv):
    """--venues a,b and --request-id X (runtime close_then_unbind). Returns what it does not know
    (the caller exits 2: an unknown flag never turns into closing everything). A malformed value
    closes nothing rather than everything: an unbind of one venue must never sell another's.
    --close-id X (runtime _close_all, every press): only echoed into LAST_PATH, where a page
    pairs it with the HALT the same press wrote."""
    global SCOPE, REQUEST_ID, CLOSE_ID
    unknown = []
    it = iter(argv)
    for a in it:
        if a == "--account":
            next(it, None)   # read before the imports (BLAVE_ACCOUNT)
        elif a.startswith("--account="):
            pass
        elif a == "--venues":
            vs = [v for v in str(next(it, "")).lower().split(",") if v]
            SCOPE = {v for v in vs if _VENUE_ID_RE.match(v)} if all(_VENUE_ID_RE.match(v) for v in vs) else set()
        elif a == "--request-id":
            rid = str(next(it, ""))
            REQUEST_ID = rid if _REQUEST_ID_RE.match(rid) else "invalid"
        elif a == "--close-id":
            cid = str(next(it, ""))
            CLOSE_ID = cid if _REQUEST_ID_RE.match(cid) else None
        else:
            unknown.append(a)
    return unknown


def _several_accounts():
    """[account id, …] to close one by one when this run was started for none on a machine with
    several exchange accounts; None otherwise (this process closes what its .env view holds)."""
    if os.environ.get("BLAVE_ACCOUNT"):
        return None
    try:
        from lib import accounts
    except ImportError:  # an older lib: one account per machine
        return None
    if not accounts.multi_account():
        return None
    return _bound_accounts()


def _bound_accounts():
    from lib import accounts
    # 永豐's odd-lot-era keys (asleep) are nobody's account: a flatten for that bare id takes the original account's
    # state/flatten.lock and may leave it unclosed (audit ma-ui-026 十三-1)
    asleep = getattr(accounts, "asleep", lambda a: False)
    return sorted(a for a, row in accounts.accounts().items() if row.get("bound") and not asleep(a))


def _accounts_beside():
    """The accounts sharing this process's legacy files (state/order_unconfirmed.json): the other ids without a
    number. Their orders are their own flatten's to report. Empty for an added account, and with one account."""
    account = os.environ.get("BLAVE_ACCOUNT")
    if not account or venue_of(account) != account:
        return frozenset()
    try:
        return frozenset(a for a in _bound_accounts() if venue_of(a) == a) - {account}
    except Exception as e:   # not known: every row counts as this account's, never fewer
        logging.error(f"close-all: other accounts not read ({type(e).__name__}) — all parked orders count here")
        return frozenset()


def _markers_here():
    """Are the in-flight markers in this process's folder this account's? They name no account, and the accounts
    without a number share the folder: they are the one's that trades here (its reconciler is the only one started,
    lib/accounts.unrunnable), which is closed first. Not known which one: everyone's."""
    others = _accounts_beside()
    if not others:
        return True
    try:
        from lib import accounts
        account = os.environ.get("BLAVE_ACCOUNT")
        unrun = set(accounts.unrunnable(sorted(others | {account})))
    except Exception as e:
        logging.error(f"close-all: the account trading here not read ({type(e).__name__}) — in-flight orders count here")
        return True
    return account not in unrun or not (others - unrun)


# A machine-wide run ends within this. The pages give a close that wrote no result ten minutes before they say it
# did not finish (web PF_CLOSE_DEAD_MS, desktop TR_STALE_MS): it has to be under that.
FLATTEN_ALL_MAX_S = 540
# Between two looks at an account whose lock another flatten holds.
FLATTEN_RETRY_S = 5
# An account whose time is over with an order out: this long, at most, for its answer to be booked.
FLATTEN_GRACE_S = 60
# A stopped flatten is gone well within this; one that could not be stopped is not waited for any longer. While it
# lives it keeps the lock the accounts without a number share: the next of them is not closed, and gets its row.
FLATTEN_STOP_S = 10
PART_FLAG = "BLAVE_FLATTEN_PART"   # "1" on a flatten the machine-wide run started, after it stopped the machine
_STDIN_FLAG_RE = re.compile(r"^BLAVE_[A-Z]+_STDIN$")
_SECRETS = None   # (the daemon's line, how many vaults of a child read one) — this process's memory only


def _take_secrets():
    """Desktop: the daemon hands the credentials over on stdin, one line per flagged vault, the same line each time.
    The accounts' flattens would share that pipe and take each other's: this run reads it, and each gets its own."""
    global _SECRETS
    flags = [k for k, v in os.environ.items() if v == "1" and _STDIN_FLAG_RE.match(k)]
    if not flags:
        return
    from lib.president_vault import read_stdin_line
    try:
        d = json.loads(read_stdin_line() or "{}")
    except (OSError, ValueError):
        d = {}
    _SECRETS = (d if isinstance(d, dict) else {}, len(flags))


def _start_flatten(argv, account, env):
    import subprocess
    cmd = [sys.executable, os.path.abspath(__file__), *argv, "--account", account]
    if _SECRETS is None:
        return subprocess.Popen(cmd, env=env)
    lines, held, venue = _SECRETS[1], {}, venue_of(account)
    for slot, v in _SECRETS[0].items():   # each account only its own, as runtime/local_daemon.owner_secret_line
        if isinstance(v, dict):   # {API wallet address: its key} of every account: those this one's .env rows name
            from lib import accounts
            own = " ".join(map(str, accounts.account_env(accounts.parse_env(), account).values())).lower()
            held[slot] = {a: k for a, k in v.items() if str(a).lower() in own}
        elif slot.startswith(f"{venue}_") or (slot == "live" and venue == venue_traits.PRESIDENT):
            held[slot] = v
    proc = subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE)
    try:
        proc.stdin.write((json.dumps(held) + "\n").encode("utf-8") * lines)
        proc.stdin.close()
    except OSError:   # it ended already: its exit says so
        pass
    return proc


def _stop_orders():
    """The whole machine stops before anything is closed; a restart stop keeps everything from opening already."""
    if not guard.restart_stopped() and not guard.halted():
        guard.trip_halt("close all positions", "flatten")


def _whole_failed(e, started):
    """The machine-wide run could not even start its flattens, or fell over: a result and a row all the same."""
    _stop_orders()
    _record_stopped(e)
    _write_last(_outcome(False, started, time.time()))


def _close_in_turn(group, argv, started, deadline, passes, stop, out):
    """Close the accounts of `group` one after another → out[account] = (exit code or None, why). Accounts without a
    number share every legacy path, state/flatten.lock included, so only one of their flattens runs at a time; the time
    left is split evenly over those still to go. Whatever happened to one, the next gets its turn — which closes nothing
    while one that could not be stopped (_end_turn) still holds the lock."""
    for i, account in enumerate(group):
        waiting = len(group) - i - 1
        limit = time.time() + (deadline - time.time()) / (waiting + 1)
        try:
            out[account] = _close_account(account, argv, started, limit, waiting, passes, stop, deadline)
        except Exception as e:
            logging.error(f"close-all: {account}: {type(e).__name__}: {e}")
            out[account] = (None, f"not started: {type(e).__name__}")


def _order_out(account, since):
    """Is an order out, its answer not booked yet (_arm_mark), of `account`, whose turn began at `since`? Accounts
    without a number share the file and take turns, so one written since then is its own."""
    from lib.winreplace import load_json
    try:
        rows = load_json(p("state/order_unconfirmed.json", account), encoding="utf-8")
        return any(r.get("sending") and float(r.get("parked_at") or 0) >= since for r in rows.values())
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def _end_turn(proc, account, grace, since):
    """The account's time is over: from now on it sends nothing (UNTIL_ENV). An order already out gets `grace` to be
    booked, then the process is stopped → (its exit code when it ended by itself, else None, why)."""
    import subprocess
    try:
        first = min(1.0, grace)   # one sent in the last instant has its mark on file by then
        try:
            code = proc.wait(timeout=first)
        except subprocess.TimeoutExpired:
            if not _order_out(account, since):
                raise
            code = proc.wait(timeout=grace - first)
        return code, f"exit {code}"
    except subprocess.TimeoutExpired:
        pass
    try:
        # Windows: a venv's python.exe is a launcher; the flatten it runs goes with it, and that one starts nothing of its own
        proc.kill()
    except OSError as e:
        logging.error(f"close-all: {account}: stop refused ({type(e).__name__})")
    try:
        proc.wait(timeout=FLATTEN_STOP_S)
    except subprocess.TimeoutExpired:   # judged by the process, not by what kill() said
        logging.error(f"close-all: {account}: no result in time, and it is still running — an account sharing its lock is not closed until it ends")
        return None, "no result in time, and it could not be stopped"
    logging.error(f"close-all: {account}: no result in time — stopped, the next account goes on")
    return None, "no result in time"


def _close_account(account, argv, started, limit, waiting, passes, stop, deadline):
    """Run this account's own flatten until `limit` → (exit code or None, why). Still running then: ended (_end_turn)
    when other accounts wait behind it (its lock goes with it), else left to finish. ALREADY_RUNNING: another flatten holds the lock
    — this account's own, whose result then counts, or that of an account sharing the lock, then this one tries again.
    passes: after a machine restart, each flatten gets its own one-time pass as it starts. stop: the file that stops the
    machine during this run (None: it could not be written)."""
    import subprocess
    while True:
        if time.time() >= limit:   # the computer slept through the run: nothing new starts after its time
            return None, "no time left"
        if stop and not any(os.path.exists(x) for x in (stop, guard.HALT_PATH)) and not guard.account_halted(account):
            # the user pressed 啟動下單 while this one waited its turn: closing now would undo that and pause it again
            logging.error(f"close-all: {account}: trading was started again before its turn — not closed")
            return None, RESUMED
        if passes and not guard.relay_close_all_pass([account]):
            logging.error(f"close-all: no pass written for {account} — it is not closed")
        since = time.time()
        proc = _start_flatten(argv, account, {**os.environ, "BLAVE_ACCOUNT": account, **({PART_FLAG: "1"} if stop else {}),
                                              **({UNTIL_ENV: repr(limit)} if waiting else {})})
        try:
            code = proc.wait(timeout=max(1.0, limit - time.time()))
        except subprocess.TimeoutExpired:
            # the grace is at most one share of the time left: the others still get theirs
            code, why = _end_turn(proc, account, min(FLATTEN_GRACE_S, max(0.0, deadline - time.time()) / (waiting + 1)),
                                  since) if waiting else (None, "no result in time")
            if code is None:
                return None, why
        if code != EXIT_ALREADY_RUNNING:
            return code, f"exit {code}"
        rec = _fresh_record(account, started)
        # its own flatten running: its result is waited for, not raced (one that died mid-run still says it runs, so
        # the lock is tried again now and then); an account sharing the lock: tried at every look
        for _ in range(6 if _own_running(account) else 1):
            if rec is not None or time.time() + FLATTEN_RETRY_S >= limit:
                break
            time.sleep(FLATTEN_RETRY_S)
            rec = _fresh_record(account, started)
        if rec is not None:
            return (0 if rec.get("ok") else 1), "its own close"
        if time.time() + FLATTEN_RETRY_S >= limit:
            return code, "another close was still running"


def _account_record(account):
    from lib.winreplace import load_json
    try:
        rec = load_json(_account_last_path(account), encoding="utf-8")
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def _stamp(rec, key):
    v = (rec or {}).get(key)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def _fresh_record(account, started):
    """The account's own result when its flatten ended during this run, else None."""
    rec = _account_record(account)
    return rec if _stamp(rec, "done_at") >= started - 1 else None


def _own_running(account):
    """The account's own flatten says it is running. One that died says so for good: past this run's longest it is not."""
    rec = _account_record(account)
    return rec is not None and rec.get("done_at") is None and time.time() - _stamp(rec, "started_at") < FLATTEN_ALL_MAX_S


def _record_unclosed(account_ids, results, merged, started):
    """An order error for every account not closed whose own flatten left none in this run: it died, hung or never ran,
    or its row went down in two flattens writing order_errors.json at once (audit ma-ui-026 十五-2). One that ran out of
    time gets one either way: its own rows do not say it."""
    from lib.winreplace import load_json
    open_, told = {}, set()
    for a in account_ids:
        code, why = results.get(a) or (None, "not started")
        rec, own = merged["accounts"].get(a), _account_record(a) or {}
        if code == 0 and rec and rec.get("ok"):
            continue
        since = min(started, _stamp(own, "started_at") or started) if rec else started
        open_[a] = (code is None, (own.get("msg") if rec else None) or why,
                    datetime.fromtimestamp(since, timezone.utc).replace(tzinfo=None).isoformat())
    for _ in open_:   # the file keeps its newest few rows: one written here may push out another account's only one
        try:
            rows = [r for r in load_json("manager/order_errors.json") if isinstance(r, dict)]
        except (OSError, ValueError, TypeError):
            rows = []
        todo = [a for a, (always, _why, since) in open_.items() if (always and a not in told) or not any(
            r.get("account") == a and str(r.get("last_at") or r.get("ts") or "") >= since for r in rows)]
        if not todo:
            break
        for a in todo:
            told.add(a)
            # the row its own flatten writes: the venue, and the account beside it. symbol "*" and the close-all: prefix
            # are what the pages and the notification word it from (「平倉沒有完成，部位可能還在。」); this text is their tooltip
            why = open_[a][1]
            _record_order_error("*", venue_of(a), *(
                (f"close-all: {RESUMED}", {"account": a, "reason": "resumed"}) if why == RESUMED else
                (f"close-all: this account was not closed by this run ({why}) — check its positions at the exchange",
                 {"account": a})))


def flatten_accounts(account_ids, argv):
    """全部平倉 on a machine with several exchange accounts (spec multi-account-per-host v3 §5.6): the
    whole machine stops (state/HALT; from an agent turn only once the turn order lock is had), then one
    `flatten.py --account <id>` per account closes that account's book: the added accounts at once, those without a number one after another (_close_in_turn). After a
    machine restart this run claims the user's one-time pass and hands each account its own copy
    (guard.relay_close_all_pass): no argument or variable carries it. Ends within FLATTEN_ALL_MAX_S. Returns
    True (every account flat), False, or ALREADY_RUNNING (every one already running)."""
    global _LOCK
    if _in_turn():
        # an agent turn: the wait for another turn's order is taken once, here — the accounts' flattens share the lock —
        # and, as in flatten(), before any flatten lock and before the machine is stopped: refused, this run has changed
        # nothing (no pause, no lock, no record but the one error row).
        _carry_prior(_last_record())   # for the record of one that gives up here
        try:
            guard.hold_turn_money()
        except guard.TurnMoneyBusy as e:
            logging.error(f"close-all: {e}")
            _record_order_error("*", "*", f"close-all: {e}")
            if REQUEST_ID is not None:
                now = time.time()
                _write_last(_outcome(False, now, now))
            return False
    # one machine-wide run at a time, before anything is claimed or written: a second press finds it
    # taken and exits writing nothing (the one-account rule). Not state/flatten.lock: the legacy
    # account's own flatten holds that one.
    _LOCK = _singleflight(ALL_LOCK_PATH)
    if _LOCK is None:
        logging.info(f"close-all: another machine-wide flatten holds {ALL_LOCK_PATH} — this one exits")
        return ALREADY_RUNNING
    started = time.time()
    _carry_prior(_last_record())
    print("close-all: this machine has several exchange accounts — closing each: " + ", ".join(account_ids))
    logging.info(f"close-all: one flatten per account: {account_ids}")
    restarted = guard.restart_stopped()
    if restarted:
        if not guard.claim_close_all_pass():
            _record_order_error("*", "*", "close-all: machine restarted — trading is stopped; "
                                "close positions at the exchange yourself (啟動下單 resumes "
                                "trading, it does not close)")
            logging.info("close-all: restart stop without a close-all pass — nothing closed")
            if REQUEST_ID is not None:   # as the one-account run: a request of its own gets its result
                _write_last(_outcome(False, started, time.time()))
            return False
    _stop_orders()
    if not account_ids:
        _record_none_read()
        _write_last(_outcome(False, started, time.time()))
        return False
    import threading
    _hold("close_all_run_path", LAST_PATH)
    _write_last(_outcome(False, started, None))   # running: what the page and the unbind wait on
    try:
        from lib import accounts
        unrun = accounts.unrunnable(account_ids)
    except Exception:   # the order only
        unrun = []
    bare = sorted((a for a in account_ids if venue_of(a) == a), key=lambda a: (a in unrun, a))   # the one trading here first
    groups = ([bare] if bare else []) + [[a] for a in account_ids if venue_of(a) != a]
    stop = guard.RESTART_STOP_PATH if restarted else guard.HALT_PATH
    stop = stop if os.path.exists(stop) else None
    _take_secrets()
    results = {}
    turns = [threading.Thread(target=_close_in_turn, args=(g, argv, started, started + FLATTEN_ALL_MAX_S, restarted, stop, results),
                              daemon=True) for g in groups]
    for t in turns:
        t.start()
    for t in turns:
        t.join()
    getattr(guard, "revoke_relayed_passes", lambda: None)()
    logging.info(f"close-all: per-account results {results}")
    ok = all((results.get(a) or (None,))[0] == 0 for a in account_ids)
    # always a finished record: an account with no result of its own from this run is `not_run` in it
    merged = _merged_outcome(account_ids, results, started, ok)
    _record_unclosed(account_ids, results, merged, started)
    _write_last(merged)
    _HELD.close()
    if all((results.get(a) or (None,))[0] == EXIT_ALREADY_RUNNING for a in account_ids):
        return ALREADY_RUNNING
    return ok


def _merged_outcome(account_ids, results, started, ok):
    """The machine-wide record (LAST_PATH) from each account's own: ok only when every account ran
    this time (its done_at after `started`) and came back flat."""
    recs = {a: _fresh_record(a, started) for a in account_ids}
    done = [r for r in recs.values() if r]
    unclosed = [u for r in done for u in (r.get("unclosed") or [])]
    kept = [u for r in done for u in (r.get("left") or [])]
    missing = sorted(a for a, r in recs.items() if r is None)
    bad = [a for a in recs if not ((recs[a] or {}).get("ok") and (results.get(a) or (None,))[0] == 0)]
    only_less = bool(bad) and all((recs[a] or {}).get("only_sold_less") and (results.get(a) or (None,))[0] is not None for a in bad)
    # an account that did not finish goes first: the cap below never drops it
    unclosed = [{"key": "*", "venue": a, "why": "not_run", "msg": f"close-all: {a} did not finish "
                 f"({(results.get(a) or (None, 'not started'))[1]})", "reply": None} for a in missing] + unclosed
    more = max(0, len(unclosed) - MERGED_UNCLOSED_MAX)
    unclosed = [dict(u, msg=_cut(u.get("msg")), reply=_cut(u.get("reply")))
                for u in unclosed[:MERGED_UNCLOSED_MAX]]
    return {"request_id": REQUEST_ID, "close_id": CLOSE_ID,
            "venues": sorted({v for r in done for v in (r.get("venues") or [])} | set(missing)),
            "started_at": round(started, 3), "done_at": round(time.time(), 3),
            "ok": bool(ok and not missing and all(r.get("ok") for r in done)),
            **({"only_sold_less": True} if only_less else {}),
            "closed": sorted({k for r in done for k in (r.get("closed") or [])}),
            "unclosed": unclosed,
            "unconfirmed": sorted({k for r in done for k in (r.get("unconfirmed") or [])}),
            "capital_hold_until": {k: t for r in done for k, t in (r.get("capital_hold_until") or {}).items()},
            "msg": next((r.get("msg") for r in done if r.get("msg")), None) or (unclosed[0]["msg"] if unclosed else ""),
            "reply": next((r.get("reply") for r in done if r.get("reply")), None),
            "accounts": {a: _account_summary(r) for a, r in recs.items()},
            **({"left": kept[:MERGED_UNCLOSED_MAX]} if kept else {}),
            # rows past MERGED_UNCLOSED_MAX: each account's own record and summary still has every key
            **({"unclosed_more": more} if more else {})}


# The reporter ships the merged record only under 64 KB on disk (portfolio_reporter._small_json; written
# utf-8, not escaped): the rows and their texts' bytes are capped here; each account's own record keeps
# them whole.
MERGED_UNCLOSED_MAX = 150
MERGED_TEXT_BYTES = 100


def _cut(text):
    return text.encode("utf-8")[:MERGED_TEXT_BYTES].decode("utf-8", "ignore") if isinstance(text, str) else text


def _account_summary(rec):
    """One account's part of the machine-wide record: what it closed and left, by key — its own record
    stays in its folder. The whole records nested here outgrew what the reporter ships (64 KB)."""
    if rec is None:
        return None
    return {"ok": rec.get("ok"), **({"only_sold_less": True} if rec.get("only_sold_less") else {}),
            "done_at": rec.get("done_at"), "closed": rec.get("closed") or [],
            "unclosed": [u.get("key") for u in rec.get("unclosed") or [] if isinstance(u, dict)],
            "unconfirmed": rec.get("unconfirmed") or [], **({"left": rec["left"]} if rec.get("left") else {})}


if __name__ == "__main__":
    # the user's close: 群益 logs in now, not after the reconciler's re-login backoff (lib/order_capital)
    os.environ["BLAVE_CAPITAL_OWN_BACKOFF"] = "1"
    try:  # an unmeasured clock may ask the api once before a TW futures close (_tw_clock_probe)
        from lib import tw_clock as _twc
        _twc.probe_enabled = os.environ.get("BLAVE_CLOCK_PROBE") != "0"   # tests/_run_all.py: 0
    except ImportError:
        pass
    _unknown = _parse_argv(sys.argv[1:])
    if _unknown:
        # a flag this script does not know may have meant "one account only": never close everything on a guess
        sys.stderr.write(f"flatten: unknown argument(s) {_unknown} — nothing closed\n")
        sys.exit(2)
    _at = time.time()
    try:
        _several = _several_accounts()
        _result = None if _several is None else flatten_accounts(_several, sys.argv[1:])
    except Exception as e:   # e.g. a .env that is not UTF-8
        _whole_failed(e, _at)
        raise
    if _several is None:
        _result = flatten()
    sys.exit(EXIT_ALREADY_RUNNING if _result == ALREADY_RUNNING else (0 if _result else 1))
