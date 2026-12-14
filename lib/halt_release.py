"""The agent's one way to lift the machine's pause (Wei 2026-12-15): for the user's OWN order program.

The pages lost their 解除暫停 button; a user whose own script orders through lib/order_* asks the agent
instead. release_self_ordering_halt() lifts state/HALT and the machine-restart stop only when nothing of
Blave's can trade after it and the pause is one the user set. Every check fails closed and a refusal
changes nothing. It never starts the reconciler (the runtime's resume does; Blave has no money here).

Run from the workspace root: python3 -m lib.halt_release (exit 1 and the reasons when refused).
"""
import json
import os
import re
import time

from lib import guard
from lib.guard import load_json, p


class HaltReleaseRefused(Exception):
    """release_self_ordering_halt changed nothing; str() lists every reason."""


RELEASE_SOURCE = "agent_self_ordering"
_HALT_KEYS = frozenset(("ts", "reason", "source", "close_id", "already_halted"))
# source "web" is also what the machine writes on an unbind, a rebind and a close press
_MACHINE_WEB_REASON = re.compile(r"^(?:exchange unbound|venue rebind|close all positions)|\.env unreadable")
_ACCOUNT_DIR_RE = re.compile(r"^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$")
AUDIT_SCAN_BYTES = 32 << 20   # how much of state/audit.jsonl is read back to find when the pause began
HEARTBEAT_STALE_S = 300       # runtime portfolio_reporter / reconciler_presence: a beat older is no reconciler


def _manual_refusal(info):
    if not isinstance(info, dict):
        return "the pause file cannot be read, so whose pause it is cannot be told"
    extra = sorted(set(info) - _HALT_KEYS)
    if extra:
        return f"the pause carries {', '.join(extra)} (an order outcome or an account check is open)"
    source, reason = info.get("source"), str(info.get("reason") or "")
    if source == "user" or (source == "web" and not _MACHINE_WEB_REASON.search(reason)):
        return None
    return f"automatic pause (source {source!r}: {reason[:120]})"


def _history_refusal():
    """The HALT file keeps only the newest trip: the user's 停 on top of an automatic pause rewrites it.
    Every machine-wide trip since the last machine-wide clear must be the user's as well."""
    try:
        with open(guard.AUDIT_PATH, "rb") as f:
            f.seek(0, 2)
            start = max(0, f.tell() - AUDIT_SCAN_BYTES)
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
        if not isinstance(e, dict) or e.get("scope"):
            continue
        event = e.get("event")
        if event == "halt_cleared" and e.get("source") == "account_promoted":
            # runtime _promote_account_halt copied an account's pause onto state/HALT without a trip line
            return f"an account's pause was carried onto the machine's ({e.get('account')})"
        if e.get("account"):
            continue
        if event == "halt_cleared":
            break
        if event in ("halt_annotated", "halt_reworded"):
            return f"the machine changed this pause since it was set ({event})"
        if event == "halt_tripped":
            trips += 1
            why = _manual_refusal({"source": e.get("source"), "reason": e.get("reason")})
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
        # every account's dollars summed, then each added account alone (a +100 / -100 pair sums to 0);
        # an amount that is not a number raises
        accounts = sorted({a for r in (cfg.get("allocations") or {}).values() if isinstance(r, dict) for a in r})
        funded = {n for n, v in portfolio.strategy_amounts(cfg).items() if v != 0}
        for acct in accounts:
            funded |= {f"{n}@{acct}" for n, v in portfolio.strategy_amounts(
                portfolio.account_config(cfg, acct)).items() if v != 0}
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


def _refusals():
    """(refusals, the HALT as read, the restart record as read, account pauses kept)."""
    refusals = []
    if os.environ.get("BLAVE_ACCOUNT"):
        refusals.append("run it from the workspace, not from an account's process (BLAVE_ACCOUNT is set)")
    halt_on, restart_on = os.path.exists(guard.HALT_PATH), guard.restart_stopped()
    if not (halt_on or restart_on):
        refusals.append("the machine is not paused")
    info = None
    if halt_on:
        try:
            info = load_json(guard.HALT_PATH)
        except Exception:
            info = None
        why = _manual_refusal(info) or _history_refusal()
        if why:
            refusals.append(why)
    record = None
    if restart_on:
        record = _read_or_refuse(guard.RESTART_STOP_PATH, refusals)
        if not (isinstance(record, dict) and record.get("reason") == "machine_restart"):
            refusals.append("the restart stop record is not a plain machine restart")
        elif not isinstance(record.get("stopped_at", record.get("down_to")), (int, float)):
            refusals.append("the restart stop record has no stop time")
    since = record.get("stopped_at", record.get("down_to")) if isinstance(record, dict) else None
    kept = []
    for acct in [None] + _account_dirs():
        if acct and guard.account_halted(acct):
            if os.path.exists(os.path.join(os.path.dirname(guard.account_halt_path(acct)), "USER_PAUSE")):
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
        if isinstance(since, (int, float)):
            path = p("state/heartbeat/reconciler", acct or "")
            try:   # as portfolio_reporter.restart_stop: beating since the stop, and still fresh = running now
                hb = os.path.getmtime(path)
                if int(hb) > since and time.time() - hb < HEARTBEAT_STALE_S:
                    refusals.append(f"a reconciler is running since the restart stop ({path})")
            except FileNotFoundError:
                pass
            except OSError as e:
                refusals.append(f"{path} unreadable ({type(e).__name__})")
    _blave_can_trade(refusals)
    return refusals, info, record, kept


def release_self_ordering_halt():
    """Lift the machine's pause for the user's OWN order program — only after the user explicitly asked for
    exactly that and was told the consequence (AGENTS.md › Kill Switch). Lifts state/HALT and the
    machine-restart stop together, in the runtime resume's order, and starts nothing. Raises
    HaltReleaseRefused, changing nothing, while any Blave strategy has an amount, Blave's own book holds a
    position, the pause is an automatic one or sits on one (account check, rejected key, order outcome
    unknown, a pause whose source cannot be told), or the audit line cannot be written. Account pauses the
    user set stay on; they are returned under `account_pauses_kept`."""
    refusals, info, record, kept = _refusals()
    if not refusals and not guard.audit("halt_release_requested", source=RELEASE_SOURCE, halt=info,
                                        restart=record):
        refusals.append("state/audit.jsonl could not be written")
    if not refusals:
        try:
            now = load_json(guard.HALT_PATH) if os.path.exists(guard.HALT_PATH) else None
        except Exception:
            now = "unreadable"
        if now != info or (record is not None) != guard.restart_stopped():
            refusals.append("the pause changed while it was being checked — run it again")
    if refusals:
        guard.audit("halt_release_refused", source=RELEASE_SOURCE, reasons=refusals)
        raise HaltReleaseRefused("; ".join(refusals))
    released = []
    try:
        # gate first, then the pause, then the record (runtime _cmd_resume, then _start_after_restart_stop):
        # a stale 等新訊號 gate must not outlive this start; a failure leaves the page's restart stop
        for acct in [None] + [a for a in _account_dirs() if not guard.account_halted(a)]:
            try:
                os.remove(p("state/signal_gate.json", acct or ""))
            except FileNotFoundError:
                pass
        if info is not None:
            guard.clear_halt(RELEASE_SOURCE)
            released.append("halt")
        if record is not None:
            os.remove(guard.RESTART_STOP_PATH)
            released.append("restart_stop")
    except OSError as e:
        guard.audit("halt_release_failed", source=RELEASE_SOURCE, released=released, error=f"{type(e).__name__}: {e}")
        raise
    guard.audit("halt_released", source=RELEASE_SOURCE, released=released, account_pauses_kept=kept)
    return {"released": released, "account_pauses_kept": kept}


if __name__ == "__main__":
    try:
        print(json.dumps(release_self_ordering_halt()))
    except HaltReleaseRefused as e:
        print(f"REFUSED: {e}")
        raise SystemExit(1)
