"""The agent's one way to lift the machine's pause (Wei 2026-12-15): for the user's OWN order program.

The pages lost their 解除暫停 button; a user whose own script orders through lib/order_* asks the agent
instead. release_self_ordering_halt() lifts state/HALT and the machine-restart stop only when nothing of
Blave's can trade after it and the pause is one the user caused (their 暫停, an unbind, a rebind, their
暫停並關閉部位 — Wei 12-15). Every check fails closed and a refusal changes nothing. It never starts the
reconciler (the runtime's resume does; Blave has no money here).

Run from the workspace root:
    python3 -m lib.halt_release --dry-run   what would resume, changing nothing (always first)
    python3 -m lib.halt_release             the release itself
Exit 1 with one `REFUSED: …` line when it will not.
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

from lib import guard
from lib.guard import load_json, p

try:
    import fcntl
except ImportError:   # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None


class HaltReleaseRefused(Exception):
    """release_self_ordering_halt changed nothing (or, on a failed file write, says what it did); str()
    lists every reason."""


RELEASE_SOURCE = "agent_self_ordering"
REFUSED_TAIL = "Tell the user this reason and stop; never edit anything under state/ to get past it."
_HALT_KEYS = frozenset(("ts", "reason", "source", "close_id", "already_halted", "closing"))
# the pauses the user caused (Wei 12-15): source web = their own 暫停 (web / desktop / phone / menu bar), an
# unbind, a rebind and their 暫停並關閉部位 — all but a close press that fell back to the whole machine
# because .env was unreadable; source flatten = 暫停並關閉部位 run by flatten itself
_CLOSE_ALL = "close all positions"
_ACCOUNT_DIR_RE = re.compile(r"^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$")
_AUDIT_BLOCK = 1 << 20
_HALT_EVENT = (b'"event": "halt_', b'"event":"halt_')
_DENIED_EVENT = (b'"event": "order_denied_', b'"event":"order_denied_')
HEARTBEAT_STALE_S = 300       # runtime portfolio_reporter / reconciler_presence: a beat older is no reconciler
UPDATE_HOLD_STALE_S = 900     # = runtime reconciler_presence.UPDATE_HOLD_STALE_S
UPDATE_JOB_MAX_S = 1800       # a workspace_update job file older than this is a dead run's
UNBIND_MARKER_PATH = "state/unbind_after_close.json"   # runtime command_listener.UNBIND_AFTER_CLOSE_PATH
UPDATE_LOCK_PATH = "state/workspace_update.lock"        # runtime ws_update.LOCK_REL
UPDATE_JOB_PATH = "state/workspace_update_job.json"     # runtime ws_update.JOB_REL


def _manual_refusal(info):
    if not isinstance(info, dict):
        return "the pause file cannot be read, so whose pause it is cannot be told"
    extra = sorted(set(info) - _HALT_KEYS)
    if extra:
        return f"the pause carries {', '.join(extra)} (an order outcome or an account check is open)"
    source, reason = info.get("source"), str(info.get("reason") or "")
    if source == "agent":
        return "the agent's own emergency stop — only the user resumes from it"
    if source == "user" or (source == "web" and ".env unreadable" not in reason) \
            or (source == "flatten" and reason == _CLOSE_ALL):
        return None
    return f"automatic pause (source {source!r}: {reason[:120]})"


def _audit_lines(needles):
    """Lines of state/audit.jsonl holding any of `needles`, newest first: the whole file, read backwards
    in blocks (no size cap — a long run of refused orders must not hide when the pause began)."""
    with open(guard.AUDIT_PATH, "rb") as f:
        pos = f.seek(0, 2)
        tail = b""
        while pos > 0:
            step = min(_AUDIT_BLOCK, pos)
            pos -= step
            f.seek(pos)
            lines = (f.read(step) + tail).split(b"\n")
            tail = lines.pop(0)   # maybe cut: joined to the block before it
            for raw in reversed(lines):
                if any(n in raw for n in needles):
                    yield raw
        if any(n in tail for n in needles):
            yield tail


def _events(needles):
    for raw in _audit_lines(needles):
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if isinstance(e, dict):
            yield e


def _history_refusal():
    """The HALT file keeps only the newest trip: the user's 停 on top of an automatic pause rewrites it.
    Every machine-wide trip since the last machine-wide clear must be one the user caused as well."""
    trips = 0
    try:
        for e in _events(_HALT_EVENT):
            if e.get("scope"):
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
                    return f"under this pause there is an earlier {why}"
    except FileNotFoundError:
        pass
    except OSError as e:
        return f"state/audit.jsonl unreadable ({type(e).__name__})"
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


def _update_lock_held():
    """Is manager/update_workspace.py holding its lock (runtime ws_update.lock_free, without creating it)?"""
    if not os.path.exists(UPDATE_LOCK_PATH):
        return False
    try:
        fh = open(UPDATE_LOCK_PATH, "ab")
    except OSError:
        return False   # as ws_update: a lock that cannot be opened is one update_workspace runs without
    try:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        elif msvcrt is not None:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    except OSError:
        return True
    finally:
        fh.close()


def _in_progress(info, refusals):
    """What the runtime's resume waits for: a workspace update, a close-then-unbind, a close-all still
    closing (its outcome not in yet)."""
    job = _read_or_refuse(UPDATE_JOB_PATH, refusals)
    started = job.get("started_at") if isinstance(job, dict) else None
    if _update_lock_held() or (isinstance(started, (int, float)) and time.time() - started < UPDATE_JOB_MAX_S):
        refusals.append("the workspace is updating — run it again when the update finishes")
    marker = _read_or_refuse(UNBIND_MARKER_PATH, refusals)
    if isinstance(marker, dict) and not marker.get("held") and not marker.get("account"):
        refusals.append("a close-then-unbind is closing positions — run it again once it finishes or stops")
    if isinstance(info, dict) and info.get("reason") == _CLOSE_ALL:
        last = _read_or_refuse(p("state/last_flatten.json", ""), refusals)
        mine = isinstance(last, dict) and (not info.get("close_id") or last.get("close_id") == info.get("close_id"))
        if info.get("closing") and not mine:
            refusals.append("the close-all has not reported its outcome yet")
        elif mine and last.get("done_at") is None:
            refusals.append("the close-all is still closing positions")
        elif mine and last.get("unconfirmed"):
            refusals.append(f"the close-all left closes whose outcome is unknown: {', '.join(map(str, last['unconfirmed'][:10]))}")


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
    _in_progress(info, refusals)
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
        path = p("state/execution/hold", acct or "")
        try:
            if time.time() - os.path.getmtime(path) <= UPDATE_HOLD_STALE_S:
                refusals.append(f"the workspace is updating ({path}) — run it again when the update finishes")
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


def _programs():
    """What orders again once the pause is gone, as far as the machine knows: every registered deployment
    that is not Blave's own (the reconciler, a broker worker, a portfolio member — those trade by amount,
    and every amount is 0 here)."""
    try:
        reg = load_json("state/deployments.json")
    except (OSError, ValueError):
        reg = {}
    try:
        from lib import portfolio
        members = set(portfolio.strategy_amounts(portfolio.load_portfolio_config()))
    except Exception:
        members = set()
    out = []
    for name, entry in sorted((reg if isinstance(reg, dict) else {}).items()):
        if name == "reconciler" or name in members or name.endswith("_worker") or name.startswith("blave-agent-"):
            continue
        out.append({"name": name, "type": entry.get("type") if isinstance(entry, dict) else None})
    return out


def _refused_since(info, record):
    """{symbol: orders refused since the pause began} from state/audit.jsonl — what was trying to trade."""
    starts = []
    if isinstance(info, dict) and info.get("ts"):
        starts.append(str(info["ts"]))
    if isinstance(record, dict) and isinstance(record.get("down_to"), (int, float)):
        starts.append(datetime.fromtimestamp(record["down_to"], timezone.utc).isoformat())
    since = min(starts) if starts else ""
    out = {}
    try:
        for e in _events(_DENIED_EVENT):
            if str(e.get("ts") or "") < since:
                break
            if e.get("event") in ("order_denied_halt", "order_denied_restart"):
                sym = str(e.get("symbol") or "?")
                out[sym] = out.get(sym, 0) + 1
    except OSError:
        pass
    return out


def preview():
    """What release_self_ordering_halt would do, changing nothing: {'refused': [reasons]} or the pauses it
    would lift, the programs that would order again, the orders refused since the pause, and what stays."""
    refusals, info, record, kept = _refusals()
    if refusals:
        return {"refused": refusals}
    return {"would_release": (["halt"] if info is not None else []) + (["restart_stop"] if record is not None else []),
            "programs": _programs(),
            "refused_orders_since_pause": _refused_since(info, record),
            "account_pauses_kept": kept,
            "also": "any other script that orders through lib/order_* sends again; an amount saved later "
                    "in 策略組合 trades without another 啟動下單"}


def release_self_ordering_halt():
    """Lift the machine's pause for the user's OWN order program — only after the user explicitly asked for
    exactly that and was told the consequence from preview() (AGENTS.md › Kill Switch). Lifts state/HALT and
    the machine-restart stop together, in the runtime resume's order, and starts nothing. Raises
    HaltReleaseRefused, changing nothing, while any Blave strategy has an amount, Blave's own book holds a
    position, the pause is an automatic one or sits on one (account check, rejected key, order outcome
    unknown, the agent's own emergency stop, a pause whose source cannot be told), something the runtime's
    resume waits for is running, or the audit line cannot be written. Account pauses the user set stay on;
    they are returned under `account_pauses_kept`."""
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
        raise HaltReleaseRefused(f"a file could not be changed ({type(e).__name__}); already lifted: "
                                 f"{released or 'nothing'}") from e
    guard.audit("halt_released", source=RELEASE_SOURCE, released=released, account_pauses_kept=kept)
    return {"released": released, "account_pauses_kept": kept}


def main(argv):
    try:
        if argv == ["--dry-run"]:
            out = preview()
            if "refused" in out:
                raise HaltReleaseRefused("; ".join(out["refused"]))
            print("WOULD RELEASE (nothing changed): " + json.dumps(out, ensure_ascii=False))
        elif argv:
            print("usage: python3 -m lib.halt_release [--dry-run]")
            return 2
        else:
            print("RELEASED: " + json.dumps(release_self_ordering_halt(), ensure_ascii=False))
    except (HaltReleaseRefused, OSError) as e:
        print(f"REFUSED: {e}. {REFUSED_TAIL}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
