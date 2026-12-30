"""The agent's one way to lift the machine's pause (Wei 2026-12-15): for the user's OWN order program.

The pages lost their 解除暫停 button; a user whose own script orders through lib/order_* asks the agent
instead. release_self_ordering_halt() lifts state/HALT and the machine-restart stop only when nothing of
Blave's can trade after it, and the pause does not stand over an order whose outcome is unknown, an account
waiting to be confirmed or an unfinished close-all (Wei 12-15, trade-header-simplify rulings 9, 12, 13 — the
user's own 暫停, an unbind, a rebind, a close-all, a hang, the agent's emergency trip and the other automatic
pauses all qualify). Every check fails closed and a refusal changes nothing. It never starts the reconciler
(the runtime's resume does; Blave has no money here).

Run from the workspace root:
    python3 -m lib.halt_release --dry-run   what would resume, changing nothing (always first)
    python3 -m lib.halt_release             the release itself
Exit 1 with one `REFUSED: …` line when it will not.
"""
import json
import math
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
_HALT_KEYS = frozenset(("ts", "reason", "source", "close_id", "already_halted", "closing", "told"))
# What a pause may NOT be lifted over (Wei 12-15 ruling 13: every other pause — the user's, an unbind, a rebind,
# a close-all, a hang, the agent's own emergency trip, any other automatic one — is liftable when the rest holds):
#   an order whose outcome is unknown, an account waiting to be confirmed, a close-all not finished. Those
#   states are read from their own files below too; these are the words the pause itself carries.
_HELD_FIELDS = {   # a field on the HALT (or named in its halt_tripped line)
    "unexplained": "an order's outcome is unknown (a parked order the account did not explain)",
    "park_mismatch": "an order's outcome is unknown (a parked order the account did not explain)",
    "unconfirmed": "an order's outcome is unknown",
    "mismatch": "positions differ after an exchange account switch — the account needs checking",
}
_HELD_SOURCES = {  # sources whose every trip means a fill or an order's outcome is unknown
    "execute": "an order or execution died mid-flight — fills may be missing",
    "portfolio": "a fill could not be written to Blave's book",
    "close_symbol": "a close's outcome is unknown",
}
# runtime/account_reader's Hyperliquid API-wallet pause is also source portfolio, but no fill is missing: refused
# (Wei 12-17: the user reconnects first), with its own words. Tags = lib/hl_sign *_TAG (pinned by the test; not
# imported, halt_release stays out of the signing code)
_HL_WALLET_WORDS = {
    "[hl_agent_gone]": "this Hyperliquid account's API wallet is no longer valid — the user presses Renew in Settings "
                       "and signs with their wallet first",
    "[hl_main_key]": "the key saved for this Hyperliquid account is a main wallet's private key, which can withdraw "
                     "all funds and which Blave does not use — suggest moving the funds to a new wallet, and the user "
                     "presses Change Wallet in Settings first",
    "[hl_agent_foreign]": "this Hyperliquid account did not authorize the API wallet saved here — the user presses "
                          "Reconnect in Settings first",
    "[hl_key_plain]": "this Hyperliquid account's API wallet key is stored in plain text, and nothing signs with it — "
                      "the user presses Reconnect in Settings first",
}
# source reconciler writes outcome-unknown and account trips with words of its own (lib/portfolio, lib/account_bitget,
# manager/reconciler, runtime): only the two it writes for a key / a read that failed lift —
# any other reconciler reason, today's or a future one, is refused
_RECONCILER_LIFTS = re.compile(r"^(?:the exchange rejected the API key\b|\d+ consecutive position-read errors\b)")
_ACCOUNT_DIR_RE = re.compile(r"^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$")
_AUDIT_BLOCK = 1 << 20
_HALT_EVENT = (b'"event": "halt_', b'"event":"halt_')
_DENIED_EVENT = (b'"event": "order_denied_', b'"event":"order_denied_')
# Blave's own order daemons in state/deployments.json (lib/sinopac_worker, lib/president_worker, lib/fubon_worker,
# runtime/capital_connect, runtime/command_listener) and the Type A/C schedule entries, which order only through
# the reconciler — every one trades by amount, and every amount is 0 here
BLAVE_DEPLOYMENTS = frozenset(("reconciler", "capital_worker", "sinopac_worker", "president_worker",
                               "fubon_worker"))
TYPE_AC_DEPLOY = "wait_for_bar"   # runtime command_listener._AC_DEPLOY_TYPE
HEARTBEAT_STALE_S = 300       # runtime portfolio_reporter / reconciler_presence: a beat older is no reconciler
UPDATE_HOLD_STALE_S = 900     # = runtime reconciler_presence.UPDATE_HOLD_STALE_S
UPDATE_JOB_MAX_S = 1800       # a workspace_update job file older than this is a dead run's
UNBIND_MARKER_PATH = "state/unbind_after_close.json"   # runtime command_listener.UNBIND_AFTER_CLOSE_PATH
UPDATE_LOCK_PATH = "state/workspace_update.lock"        # runtime ws_update.LOCK_REL
UPDATE_JOB_PATH = "state/workspace_update_job.json"     # runtime ws_update.JOB_REL
FLATTEN_ALL_LOCK_PATH = "state/flatten_all.lock"        # manager/flatten.ALL_LOCK_PATH


def _pause_refusal(info, fields=()):
    """Why this pause (the HALT's content, or a halt_tripped line: its source, reason and `fields`) may not
    be lifted, or None."""
    if not isinstance(info, dict):
        return "the pause file cannot be read, so what stopped trading cannot be told"
    extra = sorted(set(info) - _HALT_KEYS) + sorted(fields or ())
    held = [_HELD_FIELDS[k] for k in extra if k in _HELD_FIELDS]
    if held:
        return held[0]
    if extra:
        return f"the pause carries {', '.join(extra)}, which this tool does not know"
    source, reason = str(info.get("source") or ""), str(info.get("reason") or "")
    if source == "portfolio":
        tag = next((t for t in _HL_WALLET_WORDS if reason.rstrip().endswith(t)), None)
        if tag:
            return f"{_HL_WALLET_WORDS[tag]} (source {source})"
    if source in _HELD_SOURCES:
        return f"{_HELD_SOURCES[source]} (source {source}: {reason[:120]})"
    if source == "reconciler" and not _RECONCILER_LIFTS.match(reason):
        return f"an order's outcome or an account is still unconfirmed (source {source}: {reason[:120]})"
    return None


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
                fields = e.get("fields") if isinstance(e.get("fields"), list) else ()
                why = _pause_refusal({"source": e.get("source"), "reason": e.get("reason")}, fields)
                if why:
                    return f"under this pause there is an earlier one: {why}"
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


def _lock_held(path):
    """Is a process holding this lock file (runtime ws_update.lock_free, flatten's _singleflight), without
    creating it?"""
    if not os.path.exists(path):
        return False
    try:
        fh = open(path, "ab")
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


def _epoch(iso):
    try:
        return datetime.fromisoformat(str(iso)).timestamp()
    except (TypeError, ValueError):
        return None


def _last_clear():
    """Epoch of the newest machine-wide halt_cleared (a start, a release): what came before it is history."""
    try:
        for e in _events(_HALT_EVENT):
            if e.get("event") == "halt_cleared" and not e.get("account") and not e.get("scope"):
                return _epoch(e.get("ts"))
    except OSError:
        pass
    return None


def _close_all_refusals(info, refusals):
    """A close-all (暫停並關閉部位, flatten.py), read from its own locks and records whatever the HALT's reason
    says — the user may have paused first and pressed it after (the HALT keeps `user request` and gains only
    the press's close_id), or pressed it during a restart stop (no HALT at all). Refused while one runs (a
    flatten lock held), when the HALT's press has no record yet, or when one
    run since the last machine-wide start left closes of unknown outcome or stopped part-way (done_at null, no
    lock held: killed mid-run)."""
    locks = [FLATTEN_ALL_LOCK_PATH] + [p("state/flatten.lock", a or "") for a in [None] + _account_dirs()]
    running = any(_lock_held(path) for path in dict.fromkeys(locks))
    if running:
        refusals.append("a close-all is running — run it again once it finishes")
    since = _last_clear()
    paths = [p("state/last_flatten.json", "")] + \
        [os.path.join(os.path.dirname(guard.account_halt_path(a)), "last_flatten.json") for a in _account_dirs()]
    pressed = info.get("close_id") if isinstance(info, dict) else None
    seen_press = False
    for path in paths:
        last = _read_or_refuse(path, refusals)
        if not isinstance(last, dict):
            continue
        mine = pressed is not None and last.get("close_id") == pressed
        seen_press = seen_press or mine
        started = last.get("started_at")
        if "done_at" in last and last["done_at"] is None:   # a record from before done_at is a finished run
            # no lock held = no flatten running: this run died part-way (closed, killed, slept) — finally never
            # wrote done_at. One from before the user's last start is history; any other is an unknown outcome
            if not running and not mine and since is not None and isinstance(started, (int, float)) \
                    and started < since:
                continue
            if not running:
                refusals.append(f"the last close-all stopped part-way, so what it closed is unknown — the user "
                                f"checks the positions at the exchange ({path})")
            continue
        this_pause = (pressed is not None and last.get("close_id") == pressed) or since is None or \
            (isinstance(started, (int, float)) and started >= since)
        if this_pause and last.get("unconfirmed"):
            refusals.append(f"the close-all left closes whose outcome is unknown: "
                            f"{', '.join(map(str, last['unconfirmed'][:10]))} ({path})")
    if isinstance(info, dict) and info.get("closing") and pressed and not seen_press:
        refusals.append("the close-all has not reported its outcome yet")
    elif isinstance(info, dict) and info.get("closing") and not pressed and not any(os.path.exists(x) for x in paths):
        refusals.append("the close-all has not reported its outcome yet")


def _in_progress(info, refusals):
    """What the runtime's resume waits for: a workspace update, a close-then-unbind."""
    job = _read_or_refuse(UPDATE_JOB_PATH, refusals)
    started = job.get("started_at") if isinstance(job, dict) else None
    if _lock_held(UPDATE_LOCK_PATH) or (isinstance(started, (int, float)) and time.time() - started < UPDATE_JOB_MAX_S):
        refusals.append("the workspace is updating — run it again when the update finishes")
    marker = _read_or_refuse(UNBIND_MARKER_PATH, refusals)
    if isinstance(marker, dict) and not marker.get("held") and not marker.get("account"):
        refusals.append("a close-then-unbind is closing positions — run it again once it finishes or stops")


def _blave_can_trade(refusals):
    """Every reason Blave's reconciler could send an order once the pause is gone."""
    try:
        from lib import portfolio
        cfg = portfolio.load_portfolio_config()
        if not portfolio.own_positions_only(cfg):
            refusals.append("the reconciler reads the whole account (self_ledger false): "
                            "it would close positions it did not open")
        # every account's dollars summed, then each added account alone (a +100 / -100 pair sums to 0);
        # an amount that is not a number reads NaN (portfolio._amount_value)
        accounts = sorted({a for r in (cfg.get("allocations") or {}).values() if isinstance(r, dict) for a in r})
        amounts = dict(portfolio.strategy_amounts(cfg))
        for acct in accounts:
            amounts.update({f"{n}@{acct}": v for n, v in portfolio.strategy_amounts(
                portfolio.account_config(cfg, acct)).items()})
        unread = sorted(n for n, v in amounts.items() if not math.isfinite(v))
        if unread:
            refusals.append(f"Blave's amount of {', '.join(unread[:10])} could not be read")
        funded = {n for n, v in amounts.items() if v != 0 and n not in unread}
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
    answering = guard.form_answer_refusal()
    if answering:
        refusals.append(answering)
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
        why = _pause_refusal(info) or _history_refusal()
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
    _close_all_refusals(info, refusals)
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


def _self_ordering():
    """(names, unreadable) of the strategies that run on a schedule of their own: the runtime's reading, the one the
    first bind's pause goes by (command_listener._self_ordering_strategies). A runtime without it, or one that does
    not load: unreadable. The desktop app schedules none, and the user's own crontab is not read there."""
    if os.environ.get("BLAVE_AGENT_LOCAL") == "1":
        return set(), False
    try:
        from lib import venue
        names, unreadable = venue._runtime_listener()._self_ordering_strategies()
        return set(names), bool(unreadable)
    except Exception:
        return set(), True


def _programs():
    """→ (rows, unreadable). What orders again once the pause is gone, as far as the machine knows: every registered
    deployment that is not Blave's own (the reconciler, a broker worker, a portfolio member — those trade by amount,
    and every amount is 0 here), and the strategies on a schedule of their own (a portfolio member too: the amount
    does not hold those). unreadable = the schedule did not read: there may be more."""
    own, unreadable = _self_ordering()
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
        if name in own or name in BLAVE_DEPLOYMENTS or name in members or (isinstance(entry, dict) and entry.get("type") == TYPE_AC_DEPLOY):
            continue
        out.append({"name": name, "type": entry.get("type") if isinstance(entry, dict) else None})
    out += [{"name": name, "type": "schedule"} for name in own]
    return sorted(out, key=lambda r: r["name"]), unreadable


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
    programs, unreadable = _programs()
    return {"would_release": (["halt"] if info is not None else []) + (["restart_stop"] if record is not None else []),
            "pause": {"reason": info.get("reason"), "source": info.get("source"), "at": info.get("ts")}
            if isinstance(info, dict) else None,
            "restart_stop": {"down_from": record.get("down_from"), "down_to": record.get("down_to")}
            if isinstance(record, dict) else None,
            "programs": programs,
            **({"programs_unreadable": True} if unreadable else {}),
            "refused_orders_since_pause": _refused_since(info, record),
            "account_pauses_kept": kept,
            "also": "any other script that orders through lib/order_* sends again; an amount saved later "
                    "in 策略組合 trades without another 啟動下單"}


def release_self_ordering_halt():
    """Lift the machine's pause for the user's OWN order program — only after the user explicitly asked for
    exactly that and was told the consequence from preview() (AGENTS.md › Kill Switch). Lifts state/HALT and
    the machine-restart stop together, in the runtime resume's order, and starts nothing. Raises
    HaltReleaseRefused, changing nothing, while any Blave strategy has an amount, Blave's own book holds a
    position, the pause (or one under it) stands over an order whose outcome is unknown or an account waiting
    to be confirmed, a close-all has not finished, something the runtime's resume waits for is running, or
    the audit line cannot be written. Account pauses the user set stay on;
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
