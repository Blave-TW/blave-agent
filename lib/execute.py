import importlib.util
import json
import logging
import math
import os
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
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
try:
    from lib.accounts import scoped_total as _scoped_total  # runtime/exec_style has its own copy
except ImportError:  # half-updated workspace (lib/accounts.py not landed): no account but the legacy one
    def _scoped_total(row):
        return 0.0
try:
    from lib.winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace
try:
    from lib import winreplace as _winreplace
except ImportError:  # half-updated workspace: no retry on a marker remove
    _winreplace = None
try:
    from lib.winreplace import load_json
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)


# ---------------------------------------------------------------------------
# State management
# ---------------------------------------------------------------------------

def load_state(strategy_name):
    """The strategy's state.json, or None when there is none — or it cannot be parsed, is not an
    object, or has a field of the wrong type (lib.portfolio._state_unreadable: `{"position": "long"}`):
    the tick then computes from this bar's signal and writes it back, so a broken file mends itself
    (spec reconciler-bad-files §1.3). A read error (a file held open past load_json's retry) still
    raises: it is gone by the next tick."""
    path = f'strategies/{strategy_name}/state.json'
    if not os.path.exists(path):
        return None
    try:
        state = load_json(path)
    except ValueError as e:
        logging.warning(f"{path} cannot be parsed ({e}) — computed from this bar and written again")
        return None
    if not isinstance(state, dict):
        logging.warning(f"{path} is not an object — computed from this bar and written again")
        return None
    try:
        from lib.portfolio import _state_unreadable
    except ImportError:  # half-updated workspace: the shape check alone
        return state
    why = _state_unreadable(state)
    if why:
        logging.warning(f"{path}: {why} — computed from this bar and written again")
        return None
    return state


def save_state(strategy_name, state):
    # tmp + replace: the reconciler reads this file every round, and a half-written
    # one is a strategy whose target silently drops out of that round
    path = f'strategies/{strategy_name}/state.json'
    with open(path + '.tmp', 'w') as f:
        json.dump(state, f, indent=2)
    atomic_replace(path + '.tmp', path)


def update_state(candle, signal, state, mode, symbol=None, send_telegram_fn=None):
    """Process one candle: update position state only. Orders are placed by the reconciler."""
    price    = candle['close']
    prev_pos = float(state.get('position', 0))
    new_pos  = float(signal)
    if symbol:
        state['symbol'] = symbol
    if math.isnan(new_pos):
        # nan = hold: keep current position unchanged. lib/runner.py (Type A) ffills
        # before calling, so it never passes nan; this branch serves direct callers —
        # references/lib.md exposes update_state to agent-written (Type B) code.
        return

    def _log(action):
        logging.info(f"{action} @ {price}")
        if mode == 'live' and send_telegram_fn:
            # the caller saves state after this returns — a raise here (Telegram
            # 429 / "chat not found") kept the new position out of state.json and
            # re-fired the same signal every tick
            try:
                send_telegram_fn(f"Signal: {action} @ {price}")
            except Exception as e:
                logging.warning(f"[update_state] notification dropped ({e}): {action} @ {price}")

    # Close or flip
    if prev_pos != 0 and (new_pos == 0 or new_pos * prev_pos < 0):
        action = 'SELL' if prev_pos > 0 else 'COVER'
        state['position'] = 0.0
        _log(action)

    # Open or scale
    if new_pos != 0:
        if state['position'] == 0:
            action = 'BUY' if new_pos > 0 else 'SHORT'
            state['position'] = new_pos
            _log(action)
        elif new_pos != prev_pos:
            state['position'] = new_pos
            logging.info(f"SCALE {prev_pos:+.2f}→{new_pos:+.2f} @ {price}")


# ---------------------------------------------------------------------------
# TWAP execution
# ---------------------------------------------------------------------------

def run_twap(
    symbol,
    side,
    total_qty,
    duration_min,
    n_slices,
    place_slice_fn,
    twap_key,
    signal_price=None,
    send_telegram_fn=None,
    stop_event=None,
    notify_slices=True,
):
    """
    Execute a TWAP order. Exchange-agnostic.

    Args:
        symbol         : trading symbol (e.g. 'BTCUSDT')
        side           : 'buy' | 'sell'
        total_qty      : total quantity to execute (same unit as place_slice_fn expects)
        duration_min   : total TWAP window in minutes
        n_slices       : number of equal-sized slices
        place_slice_fn : callable(symbol, side, qty) -> {'fill_price': float, 'fill_qty': float}
                         Must raise on failure — caller is responsible for exchange-specific
                         retry / order-type logic. Exceptions are caught, logged, and recorded;
                         execution continues on the next slice.
        twap_key       : execution key for the log path: manager/twap/{twap_key}.jsonl.
                         Orders are netted per symbol (no single strategy name exists at
                         execution time), so this is a symbol+direction key like
                         'btcusdt_long' / 'btcusdt_short', NOT a strategy name.
                         Logs live under manager/ (never strategies/, which is for strategy.py).
        stop_event     : optional threading.Event — checked before every slice and
                         during inter-slice waits; once set, remaining slices are
                         skipped and the summary carries aborted=True. The residual
                         is NOT re-ordered here — the caller's reconcile loop picks
                         up the remaining target/actual gap.
        notify_slices  : False silences per-slice success Telegrams (a 60-slice TWAP
                         must not send 60 messages) — start, errors and the summary
                         still notify.
        signal_price   : price at signal time (optional) — used to compute slippage vs signal.
                         For buy:  slippage = (vwap - signal_price) / signal_price * 10000 bps
                         For sell: slippage = (signal_price - vwap) / signal_price * 10000 bps
                         Positive = worse fill than signal price.
        send_telegram_fn: optional callable(str) for per-slice + summary Telegram updates.
                         Best-effort: a raising sender is logged and never stops or
                         fails a slice.

    Returns:
        summary dict (same record written to twap log with type='summary'):
        {
          'type': 'summary',
          'twap_key', 'symbol', 'side',
          'total_target', 'total_filled', 'n_filled',
          'vwap', 'signal_price', 'slippage_bps',
          'duration_min', 'n_slices', 'aborted',
          'start_ts', 'end_ts'
        }

    Log schema (manager/twap/{twap_key}.jsonl, one JSON per line):
        Slice record   — type='slice':   ts, twap_key, symbol, side,
                                         slice_n, of_n, target_qty,
                                         fill_qty, fill_price, elapsed_s,
                                         slippage_bps (null if no signal_price),
                                         error (only on failure)
        Summary record — type='summary': aggregated stats for the full TWAP run

    Impact analysis: use load_twap_log(twap_key) to read slices + summaries,
    then compare slippage_bps across runs with different duration_min / n_slices.
    """
    from lib import guard
    if hasattr(guard, "refuse_in_preview"):   # an older guard kept by an update has none
        guard.refuse_in_preview("TWAP", {"symbol": symbol})   # its slices may not go through lib/order_*
    guard.hold_turn_money()   # an agent turn's TWAP: wait for another turn's orders before the first slice (no-op elsewhere)
    log_path = os.path.join(_TWAP_DIR, f"{twap_key}.jsonl")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)

    def _notify(text):
        if not send_telegram_fn:
            return
        try:
            send_telegram_fn(text)
        except Exception as e:
            logging.warning(f"[twap] notification dropped ({e}): {text}")

    interval_s = (duration_min * 60) / n_slices
    slice_qty  = total_qty / n_slices
    start_ts   = datetime.now(timezone.utc).isoformat()
    start_time = time.time()
    fills      = []
    consec_err = 0
    aborted    = False

    msg = f"TWAP start: {side.upper()} {total_qty} {symbol} | {n_slices} slices over {duration_min}m"
    logging.info(msg)
    _notify(msg)

    for i in range(n_slices):
        if stop_event is not None and stop_event.is_set():
            aborted = True
            break
        slice_start = time.time()
        ts = datetime.now(timezone.utc).isoformat()
        record = {
            "ts": ts, "type": "slice", "twap_key": twap_key,
            "symbol": symbol, "side": side,
            "slice_n": i + 1, "of_n": n_slices,
            "target_qty": round(slice_qty, 8),
        }

        try:
            result      = place_slice_fn(symbol, side, slice_qty)
            fill_price  = float(result["fill_price"])
            fill_qty    = float(result["fill_qty"])
            elapsed_s   = round(time.time() - start_time, 1)

            if signal_price:
                raw = (fill_price - signal_price) / signal_price * 10000
                slippage_bps = round(raw if side == "buy" else -raw, 2)
            else:
                slippage_bps = None

            record.update({
                "fill_qty": fill_qty, "fill_price": fill_price,
                "elapsed_s": elapsed_s, "slippage_bps": slippage_bps,
            })
            fills.append({"fill_price": fill_price, "fill_qty": fill_qty})
            consec_err = 0

        except Exception as e:
            record["error"] = str(e)
            consec_err += 1
            refused = getattr(e, "no_backoff", None) is True   # the user puts it right at the venue: no slice will go
            logging.error(f"TWAP slice {i+1}/{n_slices} error: {e}")
            if not getattr(e, "none_there", False):
                _notify(f"TWAP {i+1}/{n_slices} ERROR: {e}")
        else:
            slip_str  = f" | slip={slippage_bps:+.1f}bps" if slippage_bps is not None else ""
            slice_msg = f"TWAP {i+1}/{n_slices}: {fill_qty} @ {fill_price}{slip_str}"
            logging.info(slice_msg)
            if notify_slices:
                _notify(slice_msg)

        with open(log_path, "a") as f:
            f.write(json.dumps(record) + "\n")

        # 3 consecutive failed slices = the venue is rejecting this order shape
        # (halt, minimum, dead key) — the remaining slices would fail the same
        # way and each one costs a Telegram; stop and let reconcile re-diff.
        if consec_err and refused:
            aborted = True   # told by the line above and the summary
            break
        if consec_err >= 3:
            aborted = True
            abort_msg = f"TWAP aborted: {consec_err} consecutive slice failures"
            logging.error(abort_msg)
            _notify(abort_msg)
            break

        if i < n_slices - 1:
            delay = max(0.0, interval_s - (time.time() - slice_start))
            if stop_event is not None:
                stop_event.wait(delay)
            else:
                time.sleep(delay)

    # Build summary
    total_filled = sum(r["fill_qty"] for r in fills)
    if total_filled > 0:
        vwap = round(sum(r["fill_price"] * r["fill_qty"] for r in fills) / total_filled, 8)
    else:
        vwap = None

    if signal_price and vwap:
        raw = (vwap - signal_price) / signal_price * 10000
        summary_slip = round(raw if side == "buy" else -raw, 2)
    else:
        summary_slip = None

    end_ts  = datetime.now(timezone.utc).isoformat()
    summary = {
        "ts": end_ts, "type": "summary", "twap_key": twap_key,
        "symbol": symbol, "side": side,
        "total_target": round(total_qty, 8),
        "total_filled": round(total_filled, 8),
        "n_filled": len(fills),
        "vwap": vwap, "signal_price": signal_price, "slippage_bps": summary_slip,
        "duration_min": duration_min, "n_slices": n_slices,
        "aborted": aborted,
        "start_ts": start_ts, "end_ts": end_ts,
    }

    with open(log_path, "a") as f:
        f.write(json.dumps(summary) + "\n")

    slip_str = f" | slip={summary_slip:+.1f}bps" if summary_slip is not None else ""
    done_word = "stopped" if aborted else "done"
    done_msg = f"TWAP {done_word}: {side.upper()} {total_filled}/{total_qty} {symbol} | VWAP={vwap}{slip_str}"
    logging.info(done_msg)
    _notify(done_msg)

    return summary


def load_twap_log(twap_key):
    """
    Read all TWAP records for an execution key (e.g. 'btcusdt_long'). Returns
    (slices, summaries).

    Use for impact analysis — compare vwap vs signal_price across runs,
    or plot slippage_bps vs duration_min to find optimal TWAP parameters.
    """
    log_path = os.path.join(_TWAP_DIR, f"{twap_key}.jsonl")
    if not os.path.exists(log_path):
        return [], []

    slices, summaries = [], []
    with open(log_path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception as e:
                logging.warning(f"twap_log parse error: {e}")
                continue
            (slices if rec.get("type") == "slice" else summaries).append(rec)

    return slices, summaries


# ---------------------------------------------------------------------------
# Execution dispatch (下單方式) — reconciler-facing
# ---------------------------------------------------------------------------
# One execution style for the whole portfolio, portfolio_config.json
# ["execution_default"]:
#     {"type": "market"}
#   | {"type": "twap",   "duration_min": 30}
#   | {"type": "chase"}
#   | {"type": "custom", "module": "<manager/executors/*.py>"}
# Orders are netted per symbol across strategies, so a per-strategy style never
# had a clean meaning (the largest contributor's won). The legacy per-strategy
# map portfolio_config.json["execution"] is still written by the runtime, fanned
# out to every member, for workspaces older than this file — see
# portfolio_execution() for how a config without the key is read.
# dispatch_order() is the single entry point the reconciler
# template routes place_order through (official auto-wired venues only — TW
# brokers keep their hand-wired signed-diff reconcilers and never come here).
#
# Market orders place synchronously, exactly the pre-execution behaviour.
# TWAP / custom run in a DAEMON THREAD so a 30-minute window never blocks the
# reconcile loop (other symbols keep trading, heartbeat stays fresh):
#   - while a symbol's execution is in flight, further legs for that symbol
#     return False (the reconcile "intentionally skipped" contract) — the
#     residual gap is simply re-observed next round;
#   - a target that FLIPS direction mid-flight sets the stop event; the thread
#     exits before its next slice and the completion kick re-reconciles;
#   - completion touches state/execution/kick (watched by the reconciler) so
#     convergence resumes within one poll instead of the 5-minute heartbeat;
#   - a reconciler restart drops the in-memory registry and any thread with it:
#     the residual gap re-dispatches fresh on the next round — self-healing.

_EXECUTORS_DIR = "manager/executors"
_KICK_PATH = p("state/execution/kick")
_TWAP_DIR = p("manager/twap/")
_MIN_SLICE_USD = 20.0        # floor only — the real per-venue minimum (min qty
                             # × mark can be $100+ on BTC perps) is looked up at
                             # dispatch via _venue_min_slice_usd
# The reconciler's flat order gate (manager/reconciler.THRESHOLD imports it). Lives here
# because lib/runner reads it too and manager/reconciler configures logging on import.
RECONCILE_THRESHOLD = 10
_RESIDUAL_USD = float(RECONCILE_THRESHOLD)  # a gap smaller than this is not worth an order
_OVERDUE_GRACE_S = 900
_REDUCE_ESCAPE_S = 600       # overdue + stopped this long, a REDUCE leg may
                             # abandon the wedged run — closes must never be
                             # trapped behind a stuck executor

_inflight = {}               # symbol key -> run dict (thread/stop/sign/...)
_inflight_lock = threading.Lock()
_ended = {}                  # symbol key -> (the how-manieth end in this process, whether an order of it was left unanswered)
_ends = 0                    # ends so far: a round notes it before it reads the account and the book (ends_so_far)
_settle_ended = {}           # symbol → when its chase ended for a funding settlement (ended_for_settlement)
_round = threading.local()   # what dispatch_order goes by of the round that is calling it (since_read)

# ── durable in-flight markers (audit P1 #1/#3/#4) ───────────────────────────
# The in-memory registry above dies with the process; these marker files are
# how OTHER processes (seed_ledger.py, manager/flatten.py) and the NEXT
# reconciler process know an async execution is / was running:
#   - written by _launch(), removed by _reap_own() — a marker with no living
#     process behind it means the execution DIED mid-flight (watchdog restart,
#     crash): fills that landed at the exchange after the last _finish() were
#     never logged to orders.jsonl, so a self_ledger book is now understated.
#   - reap_dead_inflight() (reconciler startup) turns that silent gap into a
#     HALT + loud message instead of a silent duplicate catch-up buy.
#   - list_inflight() lets seed_ledger refuse to seed over a running execution
#     and lets flatten wait for executions to drain after tripping HALT.
_INFLIGHT_DIR = p("state/execution/inflight")


def _marker_path(key):
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(key))
    return os.path.join(_INFLIGHT_DIR, safe + ".json")


# Markers THIS process wrote and still has on disk. A "<symbol>#market" one is a synchronous leg
# (lib/portfolio.reconcile marks it before the send and removes it after the orders.jsonl write):
# the desktop exit path waits for those to clear (sync_leg_active) before it leaves.
_own_markers = set()
_own_markers_lock = threading.RLock()  # the desktop SIGTERM handler reads it on the main thread
_stop_requested = threading.Event()


def request_stop():
    """The process is on its way out: no new synchronous leg starts (manager/reconciler.place_order)."""
    _stop_requested.set()


def stopping():
    return _stop_requested.is_set()


def sync_leg_active():
    with _own_markers_lock:
        return any(k.endswith("#market") for k in _own_markers)


def disown_inflight_marker(key):
    """A marker left on disk on purpose (an outcome that could not be parked, a remove that kept
    failing): the next start's reap owns it now, and the exit path must not wait for it."""
    with _own_markers_lock:
        _own_markers.discard(str(key))


def _write_inflight_marker(key, style, signed_diff):
    try:
        os.makedirs(_INFLIGHT_DIR, exist_ok=True)
        tmp = _marker_path(key) + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"key": str(key), "style": style,
                       "signed_diff": round(float(signed_diff), 2),
                       "started_ts": datetime.now(timezone.utc).isoformat()}, f)
        atomic_replace(tmp, _marker_path(key))
        with _own_markers_lock:
            _own_markers.add(str(key))
        return True
    except OSError as e:
        logging.warning(f"[execute] inflight marker write failed for {key}: {e}")
        return False


def _remove_inflight_marker(key):
    """Windows: a reader holding the marker open (Defender, list_inflight in another process)
    fails the remove for milliseconds — retried with lib/winreplace's delays. One that still
    cannot be removed stays: the next start's reap HALTs on it, the safe side."""
    delays = tuple(getattr(_winreplace, "REPLACE_RETRY_DELAYS", ()))
    for i in range(len(delays) + 1):
        try:
            os.remove(_marker_path(key))
        except FileNotFoundError:
            pass
        except PermissionError as e:
            if i < len(delays):
                time.sleep(delays[i])
                continue
            logging.warning(f"[execute] inflight marker remove failed for {key}: {e}")
            break
        except OSError as e:
            logging.warning(f"[execute] inflight marker remove failed for {key}: {e}")
            break
        break
    with _own_markers_lock:
        _own_markers.discard(str(key))


def list_inflight():
    """[{key, style, signed_diff, started_ts}] — every marker currently on
    disk. In the reconciler process these correspond to live threads; from any
    OTHER process they mean "an execution is (or was) running elsewhere"."""
    out = []
    try:
        names = os.listdir(_INFLIGHT_DIR)
    except OSError:
        return out
    for name in sorted(names):
        if not name.endswith(".json"):
            continue
        try:
            out.append(load_json(os.path.join(_INFLIGHT_DIR, name)))
        except (OSError, ValueError):
            continue
    return out



def _own_only():
    """lib.portfolio.own_positions_only, or the bare flag beside a lib.portfolio
    from before it (lib files can land on a machine one at a time)."""
    from lib import portfolio
    cfg = portfolio.load_portfolio_config()
    own = getattr(portfolio, "own_positions_only", None)
    return own(cfg) if own else bool(cfg.get("self_ledger"))


def _own_only_or_last():
    """_own_only; while the settings do not read, of the last ones read, else True (lib.portfolio.last_own_only). To size a close
    already running, or to book what filled: never the whole account's because a file broke."""
    try:
        return _own_only()
    except Exception as e:
        from lib import portfolio
        own = getattr(portfolio, "last_own_only", lambda: True)()
        logging.warning(f"[execute] whether the whole account is traded does not read ({type(e).__name__}) — "
                        f"{'by the book' if own else 'yes, by the last settings read'}")
        return own


def _account_interrupted_msg(acct, keys):
    """The Telegram of an account's own interrupted execution, for a machine whose event did not land (the
    platform's execution_interrupted otherwise says it): that account alone is paused. Same words as the api's
    notify._EXEC_INTERRUPTED_ACCOUNT."""
    syms = []
    for k in keys:
        s = str(k or "").split("(")[0].split("#")[0].removesuffix("@spot").strip()
        if s and s not in syms:
            syms.append(s)
    venue = own = name = acct
    try:
        from lib import accounts, venue_traits
        venue = venue_traits.get(accounts.venue_of(acct), "label") or accounts.venue_of(acct)
        own = venue_traits.get(accounts.venue_of(acct), "account_name") or venue
        name = (accounts.accounts().get(acct) or {}).get("name") or (venue if acct == accounts.venue_of(acct) else acct)
    except Exception:
        pass   # its id still says which one
    # the exchange's name, alone or numbered (lib/accounts.default_name), stands by itself; a space only where
    # a letter or digit meets the Chinese around it
    plain = re.fullmatch(f"({re.escape(venue)}|{re.escape(own)})" + r"( \d+)?", name, re.IGNORECASE)
    who = name + " " * bool(re.search(r"[A-Za-z0-9]$", name)) if plain else f"「{name}」（{venue}）"
    row = " " * bool(re.match(r"[A-Za-z0-9]", who)) + who
    return (f"🚨 {who}已自動暫停：上次下單中斷，{', '.join(syms) + ' ' if syms else '這筆單'}可能已成交。"
            f"這個帳戶不下任何單，平倉與停損不會執行，其他帳戶照常。先到交易所查委託，不要自己補單，有成交就告訴 agent 成交多少。"
            f"處理好後，到「自動下單」按{row}那一列的「啟動下單」。")


def reap_dead_inflight(cause=None):
    """Reconciler STARTUP ONLY (before any dispatch): every marker on disk at
    this point belongs to a previous process whose threads died with it — the
    execution is definitively dead, and any fills it made after its last log
    write never reached orders.jsonl.

    self_ledger ON: that gap understates the bot's book and the next reconcile
    would re-buy what already filled — trip HALT and tell the user to verify
    the ledger before resuming (audit P1 #1: fail loud, never silently trade
    on a book known to be missing fills).
    self_ledger OFF: the next account read self-corrects (old behaviour) —
    just log and clean up.

    cause="hang": the previous process was killed by the runtime's hang watch
    (manager/reconciler reads its record) — carried on the event so the copy says so.

    Returns the number of dead markers found."""
    dead = list_inflight()
    if not dead:
        return 0
    labels = ", ".join(f"{m.get('key')}({m.get('style')})" for m in dead)
    try:  # a 全部平倉 row waiting on one of these markers ends as interrupted (that P1 takes over)
        from lib.portfolio import mark_inflight_released
        mark_inflight_released({os.path.basename(_marker_path(m.get("key")))[:-5] for m in dead},
                               interrupted=True)
    except Exception:
        pass
    try:
        self_ledger = _own_only()
    except Exception:
        self_ledger = True  # can't read config — assume the risky mode
    if self_ledger:
        # ORDER MATTERS (audit #4): halt + notify FIRST, markers deleted LAST —
        # deleting first would destroy the evidence if trip_halt raises (full
        # disk), and the next restart could never retry. A failed halt write
        # exits the process instead of trading on a book known to be missing
        # fills (the in-memory flag halts this process either way; exiting
        # also keeps the markers for the next boot to retry).
        # 兩個分支(halt 寫成功/寫失敗)是同一件事,事件只發一則。事件落了檔就由平台送,
        # 落不了才直送 Telegram(同 manager/wait_for_bar 的幾型);halt 寫不進去那支照送
        landed = None
        try:
            from lib.events import emit
            landed = emit("execution_interrupted", keys=str(labels)[:200], cause=cause)
        except Exception:
            pass

        from lib import guard
        try:
            if not guard.halted():
                guard.trip_halt(
                    f"an order or async execution died mid-flight ({labels}) — ledger may be "
                    f"missing fills; verify positions before resuming", "execute")
        except Exception as e:
            msg = (f"🚨 前次執行中斷({labels})且 HALT 寫入失敗({e})——"
                   f"停止下單機,請人工處理(磁碟可能已滿)。")
            logging.error(f"[execute] {msg}")
            try:
                _get_notify()(msg)
            except Exception:
                pass
            raise SystemExit(1)
        msg = (f"🚨 前次執行中斷:{labels} 的成交可能沒有記進帳本。已自動暫停下單"
               f"——請先核對「交易所實際部位」與帳本一致後再啟動。")
        logging.error(f"[execute] {msg}")
        acct = os.environ.get("BLAVE_ACCOUNT")
        try:
            if not landed:
                _get_notify()(_account_interrupted_msg(acct, [m.get("key") for m in dead]) if acct else msg)
        except Exception:
            pass
    else:
        logging.warning(f"[execute] stale in-flight markers cleaned ({labels}) — "
                        f"account-read mode self-corrects")
    for m in dead:
        _remove_inflight_marker(m.get("key", ""))
    return len(dead)

_notify_fn = None


def _get_notify():
    """Same optional-Telegram contract as the reconciler: no pairing → log.
    The returned callable NEVER raises — a paired sender's send failure (429,
    network) must not abort an execution mid-flight or skip its accounting."""
    global _notify_fn
    if _notify_fn is None:
        try:
            from lib.notify import make_sender
            raw = make_sender()

            def _safe(msg):
                try:
                    raw(msg)
                except Exception as e:
                    logging.warning(f"[execute] notify failed ({e}): {msg}")
            _notify_fn = _safe
        except Exception as e:
            logging.warning(f"[execute] telegram unavailable ({e}) — log only")
            _notify_fn = lambda m: logging.warning(f"[notify-unavailable] {m}")
    return _notify_fn


def _row_tells(written):
    """lib.portfolio.platform_tells, asked from here: False = the row's notice is this machine's to send."""
    try:
        from lib.portfolio import platform_tells
    except ImportError:   # half-updated workspace (lib/portfolio.py not landed)
        return False
    return platform_tells(written)


def _tell_stuck(symbol, style, kind, msg):
    """The platform sends execution_stuck once the event is in the file; not in it, this machine does."""
    logging.error(f"[execute] {msg}")
    landed = None
    try:
        from lib.events import emit
        landed = emit("execution_stuck", symbol=symbol, style=str(style)[:32], kind=kind)
    except Exception:
        pass
    if not landed:
        _get_notify()(msg)


def _tell_parked(symbol, venue, error, contributors, got):
    """An async style's order of unknown outcome: the platform sends its row (parked) or the HALT; without either this
    machine does. True = one of them does. Never raises: the execution's own accounting is still to come."""
    try:
        from lib import portfolio
        names = portfolio._strategy_names(contributors)
        said = portfolio.unconfirmed_notice(symbol, portfolio.order_venue(venue, error), error, names, got)
        if said:
            _get_notify()(said[1].format(**said[2]))
        return True
    except Exception as e:
        logging.warning(f"[execute] {symbol}: the unknown outcome's notice was not sent ({type(e).__name__}: {e})")
        return False


def _tell_failed(symbol, venue, error, style, filled, signed_diff, reduce_only, contributors, msg, route=None, now=False):
    """An execution that did not finish, or filled nothing: its order_errors row says which style (`exec_style`: chase / twap /
    custom) and whether some of it filled (`exec_filled`; not there = not known), so it need not be read as an order the
    venue refused. A reader that knows neither shows the row as it always did. msg = what this machine sends when the
    platform cannot; None = already sent. route = what it is counted under when `venue` is where it went: _not_failed's.
    When it is told: lib.portfolio._told_at, as a refused order. now = not counted, told this time: a TWAP that crashed."""
    from lib import portfolio
    more = {"exec_style": style.split(":")[0], **({} if filled is None else {"exec_filled": bool(filled)}),
            **_about_close(symbol, reduce_only, error)}
    if not now:
        try:   # the next one is not held back for it
            return portfolio.queue_async_result(symbol, route or venue, error, signed_diff, reduce_only, contributors,
                                                hold=False, went=venue, **more)
        except (AttributeError, TypeError) as e:   # half-updated workspace (lib/portfolio.py not landed)
            logging.warning(f"[execute] {symbol}: not counted ({e}) — told at once")
    names = portfolio._strategy_names(contributors)
    if names:
        more["strategies"] = names
    if not _row_tells(portfolio._record_order_error(symbol, venue, error, extra=more)) and msg:
        _get_notify()(msg)


def _about_close(symbol, reduce_only, error):
    """What the row of a close that did not go out says of it: `closes` = 'all' of the position or 'part' (since_read's leaving,
    kept on the thread by _launch; not there = not known), `unseen` = the account shows none of it."""
    if not reduce_only:
        return {}
    from lib import venue_wiring
    whole = getattr(threading.current_thread(), "leaving", None)
    # a program that failed by itself may have sent no order: ZERO_READ is then an older close's
    unseen = getattr(venue_wiring, "_reads_zero", lambda s: False)(symbol) or (
        symbol in getattr(venue_wiring, "ZERO_READ", ()) and getattr(error, "wont_clear", None) != "custom")
    return {**({} if whole is None else {"closes": "all" if whole else "part"}), **({"unseen": True} if unseen else {})}


def _not_failed(symbol, venue, signed_diff, reduce_only):
    """A chase or an executor went to its end with a fill: the next one that fails counts from 1."""
    _queue_result(symbol, venue, None, signed_diff, reduce_only)


def _touch_kick():
    try:
        os.makedirs(os.path.dirname(_KICK_PATH), exist_ok=True)
        with open(_KICK_PATH, "w") as f:
            f.write(datetime.now(timezone.utc).isoformat())
    except OSError as e:
        logging.warning(f"[execute] kick touch failed: {e}")


def _venue_mark_price(symbol):
    """Best-effort arrival price from the bound venue lib (None if unavailable).
    Used as run_twap's signal_price so slippage-vs-arrival lands in the twap log,
    and exposed to custom executors as ctx.mark_price()."""
    try:
        import importlib as _il
        from lib import venue_wiring as vw
        from lib.portfolio import split_key
        env = vw.read_env()
        vid = vw.detect_venue(env)
        if not vid:
            return None
        order = _il.import_module(f"lib.order_{venue_of(vid)}")
        sym, market = split_key(symbol)
        if market == "spot":
            return float(order.get_spot_price(env, sym))
        return float(order.get_mark_price(env, sym))
    except Exception as e:
        logging.debug(f"[execute] mark price unavailable for {symbol}: {e}")
        return None


def _exec_spec_clean(spec):
    """Canonical form of one execution spec, None when it is not one. Same
    rules as the runtime's write gate (int duration clamped 1..1440, bool
    refused) so a derived default compares equal to what a save writes."""
    if not isinstance(spec, dict):
        return None
    typ = spec.get("type")
    if typ in ("market", "chase"):
        return {"type": typ}
    if typ == "twap":
        dur = spec.get("duration_min")
        if isinstance(dur, bool):
            return None
        try:
            dur = int(dur)
        except (TypeError, ValueError, OverflowError):
            return None
        return {"type": "twap", "duration_min": min(max(dur, 1), 1440)}
    if typ == "custom":
        module = spec.get("module")
        if isinstance(module, str) and re.fullmatch(r"[a-z0-9_]{1,64}", module):
            return {"type": "custom", "module": module}
    return None


def portfolio_execution(config):
    """The one execution spec every order of this portfolio uses.

    `execution_default` when present — returned as stored, so a malformed
    hand-written one still reaches dispatch_order's loud market fallback.
    Without it (config last saved by a runtime before the global setting),
    derived from the legacy per-strategy map: each member with an amount > 0
    (summed over every account's `allocations`) weighs in with it behind its
    own spec (no entry = market); the
    heaviest spec wins and a tie is market. Amount-weighted because the old
    rule let the largest contributor decide, so the big strategies' style is
    the one most of the volume already traded with."""
    cfg = config if isinstance(config, dict) else {}
    if isinstance(cfg.get("execution_default"), dict):
        return cfg["execution_default"]
    legacy = cfg.get("execution") if isinstance(cfg.get("execution"), dict) else {}
    amounts = cfg.get("amounts") if isinstance(cfg.get("amounts"), dict) else {}
    if not amounts and isinstance(cfg.get("weights"), dict):
        amounts = cfg["weights"]
    allocations = cfg.get("allocations") if isinstance(cfg.get("allocations"), dict) else {}
    weight = {}
    for name, amt in amounts.items():
        try:
            amt = float(amt) + _scoped_total(allocations.get(name))
        except (TypeError, ValueError):
            continue
        if not amt > 0 or amt == float("inf"):
            continue
        key = json.dumps(_exec_spec_clean(legacy.get(name)) or {"type": "market"},
                         sort_keys=True)
        weight[key] = weight.get(key, 0.0) + amt
    if not weight:
        return {"type": "market"}
    top = max(weight.values())
    winners = [k for k, w in weight.items() if w == top]
    return json.loads(winners[0]) if len(winners) == 1 else {"type": "market"}


def resolve_execution(contributors, config=None):
    """The execution spec for one netted order: the portfolio-wide setting
    (portfolio_execution), whoever contributed to it. `contributors` is kept
    for the reconciler template's call signature only."""
    try:
        from lib.portfolio import load_portfolio_config
        cfg = config if config is not None else load_portfolio_config()
    except Exception as e:
        # mid-write read (the web listener rewrites portfolio_config.json) —
        # defer the leg (None → skip) instead of trading a WRONG style once
        logging.warning(f"[execute] execution config unreadable ({e}) — leg deferred")
        return None
    return portfolio_execution(cfg)


def _venue_min_slice_usd(symbol, floor=_MIN_SLICE_USD):
    """Smallest USD a slice can be on the bound venue: our floor, the
    instrument's min qty valued at mark (BTC perps: $100+ — the floor alone
    caused an abort/re-dispatch loop), and its min notional. Best-effort: a
    failed lookup returns the floor — a too-small slice then just falls back
    to one market order at placement instead of blocking dispatch.

    `floor` is the caller's own idea of "too small to bother with": slicing
    uses _MIN_SLICE_USD, manager/reconciler passes its THRESHOLD so a failed
    lookup degrades to exactly the flat gate it had before (and so a spot
    symbol, which returns the floor unchanged below, keeps the gate
    lib.portfolio.spot_scope's own default is pinned to)."""
    return _venue_sizes_usd(symbol, floor)[0]


def _paper_tw_sizes(vid, order, env, sym, floor):
    """A TW stock on paper: its diffs are TWD, not USD, and it trades whole
    shares. (floor in TWD, one share), the entry gate at 1.05 shares like a
    lot — else a residual under one share is re-sent, floored to 0, every
    round. No rate: one share alone. None for anything else."""
    if vid != "paper":
        return None
    try:
        from lib.paper_data import is_tw_stock, usd_rate
    except ImportError:
        return None
    if not is_tw_stock(sym):
        return None
    share = float(order.get_spot_price(env, sym))
    try:
        floor_twd = floor * usd_rate("TWD", env)
    except Exception:
        floor_twd = 0.0
    return max(floor_twd, share * 1.05), share


def _paper_tw_reduce_gate(symbol, floor):
    """The partial-reduce gate for a paper TW stock: the entry gate (≈ 1.05
    shares). Shares are floored, so a shrink under one share is sent and
    floored to 0 every round — the half-lot gate other venues use would let
    those through. A whole-position close never asks this (it has its own
    gate). None for anything else, or when it can't be told."""
    try:
        from lib import venue_wiring as vw
        from lib.portfolio import split_key
        env = vw.read_env()
        vid = vw.detect_venue(env)
        if vid != "paper":
            return None
        import importlib as _il
        tw = _paper_tw_sizes(vid, _il.import_module("lib.order_paper"), env, split_key(symbol)[0], floor)
        return tw[0] if tw else None
    except Exception as e:
        logging.warning(f"[execute] TW reduce gate unavailable for {symbol} ({e})")
        return None


def _venue_sizes_usd(symbol, floor):
    """(min slice USD, one LOT USD) off one venue round trip — the reconciler
    gates its two sides off these and must not pay two mark lookups for them.
    The lot is venue_wiring._lot_base × mark: the step _reduce_qty ceils to,
    NOT min_qty (equal on most perps, not by contract). 0 when there is no
    lot to speak of (spot, unbound venue, failed lookup) so a caller falls
    back to its floor."""
    try:
        import importlib as _il
        from lib import venue_wiring as vw
        from lib.portfolio import split_key
        env = vw.read_env()
        vid = vw.detect_venue(env)
        if not vid:
            return floor, 0.0
        order = _il.import_module(f"lib.order_{venue_of(vid)}")
        sym, market = split_key(symbol)
        tw = _paper_tw_sizes(vid, order, env, sym, floor)
        if tw is not None:
            return tw
        if market == "spot":
            return floor, 0.0  # spot minimums are far below the floor everywhere we ship
        r = order.get_contract_rules(env, sym)
        mark = float(order.get_mark_price(env, sym))
        # min_qty is BASE units on every lib (OKX min_sz × ct_val, Gate min contracts ×
        # multiplier): × contract_value again priced OKX DOGE's minimum at $836, not $10
        min_qty_usd = float(r.get("min_qty") or 0) * mark
        # 1.05 is a STALE-MARK buffer, not a placement-slippage one: this
        # value is cached by the caller (manager/reconciler, up to
        # MIN_ORDER_TTL_S) while the gap compared against it is priced now, so
        # a 2% tick inside that window would let a 0.99-lot shortfall past a
        # 1.0x gate — which venue_wiring._entry_qty then rounds UP to a whole
        # lot, and the next reduce ceils it back off. 5% covers the drift a
        # 60s window sees.
        entry = max(floor, min_qty_usd * 1.05, float(r.get("min_notional") or 0))
    except Exception as e:
        logging.warning(f"[execute] venue min lookup failed for {symbol} ({e}) — "
                        f"using ${floor} floor")
        return floor, 0.0
    # The lot reads a SECOND rules dialect (step, else qty_precision) and gets
    # its own try on purpose: sharing one would let a lot-only failure drop the
    # entry gate — already computed and correct — back to the flat floor, which
    # is the churn 54120db shipped this function to close. A missing lot only
    # costs the reduce side its venue scale.
    try:
        lot_usd = vw._lot_base(order, env, sym, r) * mark
    except Exception as e:
        logging.warning(f"[execute] lot size unavailable for {symbol} ({e}) — "
                        f"reduce side stays on the ${floor} floor")
        lot_usd = 0.0
    return entry, lot_usd


def _fallback_market(symbol, reason, signed_diff, asset_spec, reduce_only, exchange, contributors=None):
    """The user picked a style we cannot run. Doing nothing strands the
    position; silently doing market instead is the worse silence — so market
    order + an event the platform tells the user about."""
    msg = f"⚠️ {symbol}: execution style unusable ({reason}) — placed a market order instead"
    logging.error(f"[execute] {msg}")
    try:
        from lib.events import emit
        emit("execution_fallback_market", symbol=symbol,
             exchange=exchange, reason=str(reason)[:200])
    except Exception:
        pass
    from lib.venue_wiring import auto_place_order
    return auto_place_order(symbol, signed_diff, asset_spec, reduce_only, exchange,
                            contributors=contributors)


def _check_entry():
    """Raises what the bound venue's order lib refuses every entry with now (check_entry; a lib without one = no such
    refusal). The market path does not need it: its one order is refused by itself."""
    from lib.venue_wiring import detect_venue, read_env
    env = read_env()
    vid = detect_venue(env)
    fn = getattr(importlib.import_module(f"lib.order_{venue_of(vid)}"), "check_entry", None) if vid else None
    if fn:
        fn(env)


def _stop_if_flipped(key, run, new_sign, now):
    """Signal flipped while an ENTRY execution runs: stop before the next slice; the
    completion kick re-diffs what actually filled. A reduce (close) leg in flight is
    left alone — an opposite-sign request there is just the flip's second leg queueing up."""
    if run["reduce_only"] or new_sign == run["sign"]:
        return
    if not run["stop"].is_set():
        logging.info(f"[execute] {key}: target flipped — stopping in-flight {run['style']}")
    run["stop"].set()
    run.setdefault("stop_at", now)


def stop_opposite_entry(symbol, signed_diff):
    """The reconciler, for an order it holds back (a settlement window): an in-flight entry the other way must
    not go on meanwhile."""
    with _inflight_lock:
        run = _inflight.get(str(symbol))
        if run and run["thread"].is_alive():
            _stop_if_flipped(str(symbol), run, 1 if signed_diff > 0 else -1, time.time())


def stop_entries(over):
    """The reconciler, every round: an in-flight entry nothing wants any more stops before its next order. The book has none of
    it until it ends, so there may be no order of the round to stop it with. over(symbol, sign, strategies, exchange) → True =
    stop; an error stops nothing. A close goes on."""
    with _inflight_lock:
        runs = [(k, r) for k, r in _inflight.items() if r["thread"].is_alive() and not r["reduce_only"]]
    for key, run in runs:
        try:
            if not over(key, run["sign"], run.get("strategies") or (), run.get("exchange")):
                continue
        except Exception as e:
            logging.error(f"[execute] {key}: whether the running entry is still wanted cannot be told ({type(e).__name__}: {e}) — it goes on")
            continue
        if not run["stop"].is_set():
            logging.info(f"[execute] {key}: no longer wanted — stopping in-flight {run['style']}")
        run["unwanted"] = True   # before the stop: read as the run ends (_unwanted)
        run.setdefault("stop_at", time.time())
        run["stop"].set()


def _unwanted(key):
    """On the execution's own thread: stop_entries ended it, so having filled nothing is no failed order."""
    run = _inflight.get(key)
    return _UNWANTED if run and run["thread"] is threading.current_thread() and run.get("unwanted") else False


def stop_overdue():
    """The reconciler, at the start of every round: a run past its deadline may have no order of the round to be seen with."""
    with _inflight_lock:
        for key, run in _inflight.items():
            if run["thread"].is_alive():
                _stop_if_overdue(key, run, time.time())


def _stop_if_overdue(key, run, now):
    """Under _inflight_lock. True = past its deadline and the grace: told to stop, and the user told once per run."""
    if now <= run["deadline"] + _OVERDUE_GRACE_S:
        return False
    run["stop"].set()
    run.setdefault("stop_at", now)
    if not run["overdue"]:
        run["overdue"] = True
        _tell_stuck(key, run["style"], "overdue",
                    f"⚠️ {key}: {run['style']} execution overdue — stop "
                    f"requested; orders for this symbol wait until it exits")
    return True


def _venue_trait(trait):
    """The auto-wired venue's id when lib/venue_traits gives it this trait, else None."""
    from lib.venue_wiring import detect_venue, read_env
    vid = detect_venue(read_env())
    return vid if vid and venue_traits.has(venue_of(vid), trait) else None


def settle_hold_until(symbol, reduce_only=False):
    """Epoch at which the venue takes orders on this symbol again after a funding settlement, None = it does now
    (every venue but one with the settle_window trait). Unreadable → None: the order lib waits too."""
    try:
        vid = _venue_trait("settle_window")
        if vid is None:
            return None
        return importlib.import_module(f"lib.order_{venue_of(vid)}").settle_hold_until(symbol, reduce_only=reduce_only)
    except Exception as e:
        logging.warning(f"[execute] {symbol}: settlement window not read ({e})")
        return None


def ended_for_settlement():
    """Symbols whose chase ended for a funding settlement in the last minutes: what is left of the entry, or its outcome, is for the round after it."""
    return {k for k, at in list(_settle_ended.items()) if 0 <= time.time() - at < 120}


def entry_hold_until(symbol):
    """Epoch at which to ask again whether an entry may go, None = it may. Only a venue whose stops follow the book holds one:
    what an earlier stop of the bot's did there is not known yet. Not waited for inside an execution: it ends without an
    order error, and the round that finds the way clear prices it afresh."""
    try:
        vid = _venue_trait("stops_follow_book")
        if vid is None:
            return None
        return importlib.import_module(f"lib.order_{venue_of(vid)}").entry_hold_until(symbol)
    except Exception as e:
        logging.warning(f"[execute] {symbol}: whether an entry may go is not read ({e})")
        return None


def dispatch_order(symbol, signed_diff, asset_spec=None, reduce_only=False,
                   exchange=None, contributors=None):
    """Reconciler place_order entry point for auto-wired venues.

    Same contract as place_order: False = intentionally skipped (below
    minimum, or the leg was handed to / deferred behind an async executor),
    dict = exchange-confirmed fills (synchronous market path only), raise =
    real failure. Async executions write their own fills to
    manager/twap/*.jsonl and manager/orders.jsonl on completion (no message for a fill).
    """
    from lib import guard
    from lib import venue_wiring
    from lib.venue_wiring import auto_place_order, instrument_gate, route_gate

    if hasattr(guard, "refuse_in_preview"):   # an older guard kept by an update has none
        guard.refuse_in_preview("order", {"symbol": symbol})   # before a thread, a marker or a park is made for it
    key = str(symbol)
    if leg_waits(symbol, signed_diff, reduce_only):
        return False

    # Native-unit rows (futures_contracts / shares — signed_diff is lots) are
    # always a single market leg: every slicing style below sizes in account
    # currency (_venue_min_slice_usd, chase re-posts at a USD unit), so TWAP /
    # chase / custom would slice a lot count as dollars.
    if (asset_spec or {}).get("type") in ("futures_contracts", "shares"):
        return auto_place_order(symbol, signed_diff, asset_spec, reduce_only, exchange,
                                contributors=contributors)
    # a close under HALT holds a thread-local close pass (lib/guard.halt_close_pass):
    # an executor thread would not carry it and would stop at its first slice
    if reduce_only and guard.halted() and guard.halt_closes_allowed():
        return auto_place_order(symbol, signed_diff, asset_spec, reduce_only, exchange,
                                contributors=contributors)

    # the account shows none of it, maybe by mistake: one order the exchange fills or refuses, and no thread —
    # what it was answered has to reach the round (lib.portfolio._exit_goes)
    if reduce_only and getattr(venue_wiring, "_reads_zero", lambda s: False)(symbol):
        return auto_place_order(symbol, signed_diff, asset_spec, reduce_only, exchange,
                                contributors=contributors)

    # before any style launches a thread: refused here, the failure reaches reconcile's
    # order-error notice (one per cooldown), not a per-round executor crash
    route_gate(symbol, exchange, reduce_only, contributors)   # here too: a chase never reaches auto_place_order
    instrument_gate(symbol, reduce_only, contributors)
    spec = resolve_execution(contributors)
    if spec is None:  # config mid-write — skip, the next round re-reads
        return False
    stype = str(spec.get("type", "market"))

    # a close this small is the whole of a position (lib.portfolio._own_whole): no style places a remainder under _RESIDUAL_USD
    if stype == "market" or reduce_only and abs(signed_diff) <= _RESIDUAL_USD:
        return auto_place_order(symbol, signed_diff, asset_spec, reduce_only, exchange,
                                contributors=contributors)

    # as above, for a refusal the account itself is the reason of: before a thread, or a notice of a style, per round
    if not reduce_only:
        _check_entry()

    if stype == "twap":
        try:
            duration_min = min(max(int(spec.get("duration_min")), 1), 1440)
        except (TypeError, ValueError):
            return _fallback_market(symbol, f"bad twap duration {spec.get('duration_min')!r}",
                                    signed_diff, asset_spec, reduce_only, exchange, contributors)
        n_slices = int(min(duration_min, abs(signed_diff) // _venue_min_slice_usd(symbol)))
        if n_slices <= 1:
            # too small to slice — a straight market order IS its TWAP
            return auto_place_order(symbol, signed_diff, asset_spec, reduce_only, exchange,
                                    contributors=contributors)
        return _launch(key, f"twap:{duration_min}m", _twap_thread,
                       (symbol, signed_diff, asset_spec, reduce_only, exchange,
                        contributors, duration_min, n_slices),
                       signed_diff, reduce_only, deadline_s=duration_min * 60)

    if stype == "chase":
        from lib.venue_wiring import auto_limit_toolkit
        if reduce_only and _venue_trait("close_market_only"):
            return auto_place_order(symbol, signed_diff, asset_spec, reduce_only, exchange,
                                    contributors=contributors)
        try:
            tools = auto_limit_toolkit(symbol, reduce_only=reduce_only)
        except Exception as e:
            return _fallback_market(symbol, f"limit toolkit failed: {e}",
                                    signed_diff, asset_spec, reduce_only, exchange, contributors)
        if tools is None:
            return _fallback_market(symbol, "venue has no limit layer yet",
                                    signed_diff, asset_spec, reduce_only, exchange, contributors)
        off = getattr(importlib.import_module(f"lib.order_{venue_of(tools['venue'])}"),
                      "CHASE_OFF", None)
        if off:
            return _fallback_market(symbol, off, signed_diff, asset_spec, reduce_only, exchange,
                                    contributors)
        return _launch(key, "chase", _chase_thread,
                       (symbol, signed_diff, asset_spec, reduce_only, exchange,
                        contributors, tools),
                       signed_diff, reduce_only,
                       deadline_s=_CHASE_TIMEOUT_S + 60)

    if stype == "custom":
        module = str(spec.get("module") or "")
        if not re.fullmatch(r"[a-z0-9_]{1,64}", module):
            return _fallback_market(symbol, f"bad custom module name {module!r}",
                                    signed_diff, asset_spec, reduce_only, exchange, contributors)
        path = os.path.join(_EXECUTORS_DIR, module + ".py")
        if not os.path.isfile(path):
            return _fallback_market(symbol, f"{path} not found",
                                    signed_diff, asset_spec, reduce_only, exchange, contributors)
        try:
            mspec = importlib.util.spec_from_file_location(f"executors.{module}", path)
            mod = importlib.util.module_from_spec(mspec)
            mspec.loader.exec_module(mod)
            fn = getattr(mod, "execute")
        except Exception as e:
            return _fallback_market(symbol, f"custom executor {module} failed to load: {e}",
                                    signed_diff, asset_spec, reduce_only, exchange, contributors)
        return _launch(key, f"custom:{module}", _custom_thread,
                       (symbol, signed_diff, asset_spec, reduce_only, exchange,
                        contributors, module, fn),
                       signed_diff, reduce_only, deadline_s=24 * 3600)

    return _fallback_market(symbol, f"unknown execution type {stype!r}",
                            signed_diff, asset_spec, reduce_only, exchange, contributors)


def leg_waits(symbol, signed_diff, reduce_only=False):
    """True = this leg is left to a later round: an execution of the symbol is running (told to stop where this leg is against
    it), or ended after the round read the book. A hand-wired venue's block asks it itself (manager/reconciler, 富邦)."""
    key = str(symbol)
    new_sign = 1 if signed_diff > 0 else -1
    abandoned = False
    with _inflight_lock:
        run = _inflight.get(key)
        if run and run["thread"].is_alive():
            now = time.time()
            if not _stop_if_overdue(key, run, now):
                _stop_if_flipped(key, run, new_sign, now)
            # Escape hatch, clocked from WHEN STOP WAS REQUESTED (not from the
            # deadline — a wedged 24h custom run must not trap a close for a
            # day): a run that ignored its stop for _REDUCE_ESCAPE_S is wedged;
            # abandon its registry entry and let the CLOSE through. At most one
            # already-in-flight slice can still land, which the next reconcile
            # nets back out.
            if (not abandoned and reduce_only and run["stop"].is_set()
                    and now - run.get("stop_at", now) > _REDUCE_ESCAPE_S):
                abandoned = True
                _inflight.pop(key, None)
                _tell_stuck(symbol, run["style"], "abandoned",
                            f"⚠️ {symbol}: abandoning wedged {run['style']} run to "
                            f"let a close order through")
            if not abandoned:
                if run["stop"].is_set():
                    logging.info(f"[execute] {key}: {run['style']} stopping — leg deferred")
                else:
                    logging.info(f"[execute] {key}: {run['style']} in flight — leg deferred")
                return True
        elif run:  # finished thread that has not been reaped
            _inflight.pop(key, None)
            _note_end(key)
        if _ended_since_read(key):
            logging.info(f"[execute] {key}: an execution ended after this round read the book — leg left to the next round")
            _touch_kick()
            return True
    return False


def ends_so_far():
    with _inflight_lock:
        return _ends


@contextmanager
def since_read(mark, leaving=False):
    """Around a round's place_order_fn: `mark` is ends_so_far() from before it read the account and the book. An execution of
    the symbol that ended after that (_note_end) may have filled what this leg asks for, and the round cannot know:
    dispatch_order leaves the symbol to the next one. `leaving`: the leg takes the whole position off, which is sized off the
    book as it is sent, so it goes — but for an order of that execution nobody has answered for yet, which only the next
    round's parks take off the size."""
    _round.mark, _round.leaving = mark, leaving
    try:
        yield
    finally:
        _round.mark = None


def _note_end(key, unknown=False):
    """Under _inflight_lock, after the execution's fills were booked."""
    global _ends
    _ends += 1
    _ended[key] = (_ends, unknown)


def _ended_since_read(key):
    """Under _inflight_lock."""
    mark, (end, unknown) = getattr(_round, "mark", None), _ended.get(key, (0, False))
    return mark is not None and end > mark and (unknown or not _round.leaving)


def _reap_own(key, unknown=False):
    """Registry cleanup that only removes the CALLING thread's own entry — an
    abandoned (wedged) thread waking up late must not pop the entry of the
    replacement run that took over its symbol. It ended all the same (_note_end).
    `unknown`: an order of this run has no known outcome."""
    with _inflight_lock:
        _note_end(key, unknown)
        run = _inflight.get(key)
        if run and run["thread"] is threading.current_thread():
            _inflight.pop(key, None)
            _remove_inflight_marker(key)


def _launch(key, style, target, args, signed_diff, reduce_only, deadline_s):
    exchange, contributors = args[4:6]   # as each of the three threads takes them
    stop = threading.Event()
    t = threading.Thread(target=target, args=args + (stop,),
                         daemon=True, name=f"exec-{key}")
    if getattr(_round, "mark", None) is not None:
        t.leaving = _round.leaving
    with _inflight_lock:
        _inflight[key] = {
            "thread": t, "stop": stop, "style": style,
            "sign": 1 if signed_diff > 0 else -1, "reduce_only": reduce_only,
            "deadline": time.time() + deadline_s, "overdue": False,
            "exchange": exchange,   # with the strategies that had a share in it: what stop_entries judges it by
            "strategies": tuple(c.get("strategy") for c in contributors or () if c.get("contribution", 1)),
        }
        # started inside the lock: registered-but-not-alive must never be
        # observable, or a concurrent dispatch would reap it as finished
        _write_inflight_marker(key, style, signed_diff)
        t.start()
    logging.info(f"[execute] {key}: {style} dispatched (${abs(signed_diff):,.2f})")
    return False


def chase_lots(symbol, lots, asset_spec, exchange, contributors, tools):
    """An entry of a hand-wired venue worked by the chase below, in lots (> 0 buy). `tools`: place / cancel / status / bbo as the
    auto-wired ones, and what that venue does its own way — market (the rest), park (an order of unknown outcome), leg (what the
    fill's record carries), end (before the symbol is let go), over (what ends the run without a word)."""
    return _launch(str(symbol), "chase", _chase_thread, (symbol, lots, asset_spec, False, exchange, contributors, tools),
                   lots, False, deadline_s=_CHASE_TIMEOUT_S + 60)


def _sold_kw(venue_seen):
    """`sold=` for the wiring, only once it has answered from the book
    (self_ledger reduce leg) — every other call keeps its old shape."""
    return {"sold": venue_seen.get("base", 0.0)} if venue_seen.get("book") else {}


_UNKNOWN_STOP = "order outcome unknown"
_OTHER_UNREAD = "the user's side of the account did not read"
# the reasons a chase stops on without an order error: 暫停, machine-restart stop, account hold,
# an order parked with an unknown outcome (its P1 is the park's own row), an entry the order lib holds (entry_hold_until)
_HELD_STOP = "no entry for now, the next round looks again"
_UNWANTED = "nothing wants it any more"   # _unwanted
_RUN_OVER = "the venue side ended this run"
_NO_FILL = "taken, nothing filled"
_CHASE_STOPS = (_RUN_OVER, _NO_FILL, "state/HALT set", "machine restarted", "exchange account unconfirmed",
                _UNKNOWN_STOP, "the account shows none of it", _HELD_STOP)


def _is_outcome_unknown(e):
    try:
        from lib.unconfirmed import OrderOutcomeUnknown
    except ImportError:
        return False
    return isinstance(e, OrderOutcomeUnknown)


def _account_held(exchange):
    """lib.guard.account_held for the venue this order goes to (the auto-wired
    one when the leg names none) — checked before each child order, closes
    included: an unconfirmed account gets no Blave order at all."""
    from lib import guard
    venue = exchange
    if not venue:
        try:
            from lib.venue_wiring import detect_venue, read_env
            venue = detect_venue(read_env())
        except Exception:
            venue = None
    return bool(venue) and guard.account_held(str(venue).lower())


_EMPTY_SEEN_MAX_S = 900   # manager/reconciler EMPTY_GAP_S: an older count is over, whether or not the file could drop it


def _entry_waits(exchange, reduce_only):
    """An entry while this account reads back empty and that is not trusted yet (manager/reconciler
    EMPTY_READS): no new order goes out. A close goes on."""
    from lib import guard
    try:
        seen = None if reduce_only else (guard.load_json(guard.ACCOUNT_GUARD_PATH) or {}).get("empty_seen")
        return bool(seen) and 0 <= time.time() - float(seen["last"]) <= _EMPTY_SEEN_MAX_S \
            and (not exchange or seen.get("venue") == str(exchange).lower())
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False   # no file; one that does not read: _account_held already stops both sides


def _with_price(symbol, placed):
    """A market order that came back filled without its price: asked again for a few seconds. Still
    none → OrderOutcomeUnknown under its order id — booked from the venue's answer once it has one,
    never read as not filled."""
    from lib import venue_wiring
    from lib.portfolio import split_key
    from lib.unconfirmed import OrderOutcomeUnknown
    sym, market = split_key(symbol)
    venue, oid = placed.get("exchange"), str(placed.get("order_id") or "") or None
    entry = {"key": symbol, "venue": venue, "venue_symbol": sym, "order_id": oid, "limit": True}
    give_up = time.monotonic() + _FILL_READ_MAX_S
    for gap in _FILL_READ_GAPS_S if oid else ():
        if time.monotonic() + gap > give_up:
            break
        time.sleep(gap)
        qty, price = venue_wiring.query_parked_order(entry) or (0, 0)
        if qty > 0 and price > 0:
            # a spot buy's answer is net of its fee: placed carries both quantities already
            return {**placed, "avg_price": price, **({} if market == "spot" else {"executed_qty": qty})}
    e = OrderOutcomeUnknown(
        f"{venue} {sym} order {oid or '(no id)'} filled {placed['executed_qty']}, its price could not be "
        f"read — check the position, do not resubmit", venue=venue, venue_symbol=sym, order_id=oid)
    e.netted_room = float(placed.get("netted_qty") or 0)
    e.netted_exit = bool(placed.get("netted_exit"))
    e.unpriced = True
    raise e


def _settings_gone(reduce_only):
    """An entry while portfolio_config.json has not been readable for so long that it would go out by the last good read
    (lib.portfolio.config_state). Read here: the reconciler does not look while an update or an amounts save holds its rounds."""
    from lib import portfolio
    state = getattr(portfolio, "config_state", None)
    if reduce_only or state is None:   # files reach a machine one at a time
        return False
    try:
        portfolio.load_portfolio_config()
    except Exception:   # said by config_state
        pass
    return state() in ("last", "none")


def _note_settling(symbol, error, reduce_only, venue):
    """lib.portfolio.note_settling; files reach a machine one at a time."""
    from lib import portfolio
    getattr(portfolio, "note_settling", lambda *a: None)(symbol, error, reduce_only, venue)


def _settings_unread(error):
    """It, or what it was raised from, is portfolio_config.json not reading; or it is the exchange taking no order until its settlement is
    over (`settling` on it, not on what it was raised from: an order of unknown outcome is that). Nothing was sent and nothing refused."""
    if getattr(error, "settling", None) is True:
        return True
    seen = []
    while error is not None and error not in seen:
        if getattr(error, "settings_unread", False):
            return True
        seen.append(error)
        error = error.__cause__ or error.__context__
    return False


_NONE_THERE = "the account shows none of it"


def _other_unread(symbol, reduce_only):
    """This entry was not sent because the user's side of the account did not read (venue_wiring._netted_room): the execution
    ends as it is, without a word and with no market order for the rest; a later round takes it up again."""
    from lib import venue_wiring
    return not reduce_only and symbol in getattr(venue_wiring, "OTHER_UNREAD", ())


def _none_there(symbol, reduce_only, error=None):
    """This close did not fill on an account that shows none of the symbol: the execution ends without a word, and the
    round settles whether it is gone (lib.portfolio.follow_account). A refusal known for something else is not that."""
    from lib import venue_wiring
    if not reduce_only or symbol not in getattr(venue_wiring, "ZERO_READ", ()):
        return False
    if error is None:
        return True
    from lib.portfolio import _reject_kind
    return (not isinstance(error, guard.Halted) and not _is_outcome_unknown(error)
            and _reject_kind(error) in (None, "reduce_only_rejected"))
class _Stopped(RuntimeError):
    """An execution told to stop before its next order: why["stop"] says by what, unset = a flip or an overdue run."""


def _check_go(symbol, stop, why, venue, reduce_only):
    """Raise _Stopped when this execution may not send its next order. A pause is a full freeze: exits stop too — the
    fills so far are booked (_finish) and the rest re-diffs after 啟動下單."""
    from lib import guard
    if (why or {}).get("stop") == "below_min":
        # the last shot after a slice below the minimum: `stop` is this run's own there, a flip since leaves stop_at
        if "stop_at" in (_inflight.get(str(symbol)) or {}):
            raise _Stopped("execution stopped")
    elif stop.is_set():
        raise _Stopped("execution stopped")
    for hit, reason, text in (
            (guard.restart_stopped, "restart", "machine restarted — stopping execution until 啟動下單"),
            (guard.halted, "halt", "state/HALT set — stopping execution"),
            (lambda: _account_held(venue) or _entry_waits(venue, reduce_only), "account_hold", "exchange account unconfirmed — stopping execution")):
        if hit():
            if why is not None:
                why["stop"] = reason
            stop.set()
            raise _Stopped(text)


def _wait_settled(symbol, reduce_only, exchange, stop, why):
    """Hold a slice or a market remainder through the venue's settlement window, asked every second whether it still may
    go — once more after the wait. Not slept in the order lib: it would wake after a pause was lifted and open on a
    signal that is gone."""
    waited = False
    while settle_hold_until(symbol, reduce_only) is not None:
        waited = True
        _check_go(symbol, stop, why, exchange, reduce_only)
        time.sleep(1.0)
    if waited:
        _check_go(symbol, stop, why, exchange, reduce_only)
    gone = _settings_gone(reduce_only)
    if gone or not reduce_only and entry_hold_until(symbol) is not None:
        if why is not None:
            why["stop"] = "held"
        stop.set()
        raise _Stopped("portfolio_config.json does not read — no entry" if gone else _HELD_STOP)


def _place_or_park(symbol, signed, asset_spec, reduce_only, exchange, contributors, stop,
                   why=None, **kw):
    """auto_place_order for the async styles. An order whose outcome is unknown
    (lib/unconfirmed.OrderOutcomeUnknown; filled, but its price not readable: _with_price) is
    parked — or HALTs when it cannot be — and the whole execution stops: treating it as a failed
    slice would book it as unfilled and the completion re-diff would send it again (audit v034 P1-2)."""
    from lib.venue_wiring import auto_place_order
    _wait_settled(symbol, reduce_only, exchange, stop, why)
    try:
        placed = auto_place_order(symbol, signed, asset_spec, reduce_only, exchange,
                                  contributors=contributors, **kw)
        bad = _not_numbers(placed, ("avg_price", "executed_qty", "book_qty", "netted_qty"))
        if bad:
            # what this slice filled, or at what price, is not a number: the slice's outcome is unknown
            from lib.unconfirmed import OrderOutcomeUnknown
            raise OrderOutcomeUnknown(f"the fill's {', '.join(bad)} is not a number")
        if (isinstance(placed, dict) and float(placed.get("executed_qty") or 0) > 0
                and not float(placed.get("avg_price") or 0)):
            placed = _with_price(symbol, placed)
        return placed
    except Exception as e:
        try:
            from lib.unconfirmed import OrderOutcomeUnknown
        except ImportError:
            raise e
        if not isinstance(e, OrderOutcomeUnknown):
            _note_settling(symbol, e, reduce_only, exchange)
            if why is not None and _called_small(e, reduce_only):
                why["small"] = e
            raise
        from lib.portfolio import park_or_halt
        # limit=True: looked up by its order id where it was sent (a spot order on the spot side)
        got = park_or_halt(symbol, exchange, e, signed, reduce_only, asset_spec, contributors,
                           **({"limit": True} if getattr(e, "unpriced", False) else {}))
        if why is not None:
            why["stop"] = "unknown"
        stop.set()
        _tell_parked(symbol, exchange, e, contributors, got)
        raise RuntimeError(f"order outcome unknown — {got}, stopping execution") from e


def _not_numbers(reply, fields):
    """The `fields` of an order reply that are there and not a finite number."""
    out = []
    for f in fields:
        v = reply.get(f) if isinstance(reply, dict) else None
        if v is None:
            continue
        try:
            ok = math.isfinite(float(v))
        except (TypeError, ValueError):
            ok = False
        if not ok:
            out.append(f)
    return out


def _add_leg_fields(venue_seen, placed):
    """Sum the venue's own leg fields (venue_traits leg_fields, as lib.portfolio._venue_leg_fields) over an execution's
    orders into venue_seen['leg_fields']; one order that does not say = the total is not known (None)."""
    got = venue_seen.setdefault("leg_fields", {})
    for k in venue_traits.get(venue_of(placed.get("exchange") or venue_seen["id"]), "leg_fields") or ():
        v, so_far = placed.get(k), got.get(k, 0.0)
        got[k] = None if v is None or so_far is None else round(so_far + float(v), 10)


def _region_blocked(error):
    try:
        from lib.portfolio import _reject_kind
        return _reject_kind(error) == "region_blocked"
    except Exception:
        return False


def _make_slice_fn(symbol, asset_spec, reduce_only, exchange, side, stop, venue_seen,
                   why=None, contributors=None):
    """USD-denominated market slice via the venue wiring. fill_qty is returned
    in USD (not base units) so run_twap's target/filled accounting stays in
    one currency. `why` (optional dict) records the stop reason so the caller
    can pick the right recovery (below_min → one market shot; halt → wait).

    self_ledger reduce legs: the order's USD is the book's COST, so a slice's
    progress is counted at the book's rate (the wiring reports it as
    'unit_cost'), not at the fill price — at the fill price a close 20% above
    entry would call itself done with a sixth of the position still open.
    venue_seen['base'] accumulates the real base filled (the book's other
    half, and the `sold` the next slice is capped against); venue_seen
    ['writeoff'] carries the wiring's verdict on a remainder, applied by _finish."""
    def _slice(_sym, _side, usd):
        if stop.is_set():
            raise RuntimeError("execution stopped")
        _check_go(symbol, stop, why, venue_seen.get("id") or exchange, reduce_only)
        signed = usd if side == "buy" else -usd
        try:
            placed = _place_or_park(symbol, signed, asset_spec, reduce_only, exchange, contributors,
                                    stop, why, **_sold_kw(venue_seen))
        except Exception as e:
            if not (why or {}).get("stop") and _none_there(symbol, reduce_only, e):
                if why is not None:
                    why["stop"] = "none_there"
                stop.set()
                e.none_there = True
            elif why is not None and _settings_unread(e):
                why["unread"] = True   # tried again with the next slice; the file is what the user is told of, if it stays
            elif why is not None and not why.get("stop") and not isinstance(e, _Stopped):
                why["error"] = e   # nothing fills at all: the row says this, the venue's own words (_finish)
            if reduce_only and _region_blocked(e):
                e.no_backoff = False   # a close goes on with the next slice; three in a row still end it (run_twap)
            raise
        if isinstance(placed, dict) and placed.get("writeoff"):
            venue_seen["writeoff"] = placed["writeoff"]
            if not float(placed.get("executed_qty") or 0):
                placed = False  # nothing was sent
        if placed is False:
            gone, unread = _none_there(symbol, reduce_only), _other_unread(symbol, reduce_only)
            if why is not None:
                why["stop"] = "none_there" if gone else "other_unread" if unread else "below_min"
            stop.set()
            e = RuntimeError(_NONE_THERE if gone else _OTHER_UNREAD if unread else "slice below exchange minimum — stopping execution")
            e.none_there = gone
            raise e
        price = float(placed.get("avg_price") or 0)
        if not price:   # _place_or_park: only an order that filled nothing comes back without one
            raise RuntimeError(f"venue filled nothing: {placed}")
        venue_seen["id"] = placed.get("exchange") or venue_seen["id"]
        base = float(placed.get("executed_qty") or 0)
        # the book gets the coins that moved (a spot buy's fee comes out of the coin)
        venue_seen["base"] = venue_seen.get("base", 0.0) + float(placed.get("book_qty", base))
        venue_seen["netted"] = venue_seen.get("netted", 0.0) + float(placed.get("netted_qty") or 0)
        venue_seen["netted_exit"] = venue_seen.get("netted_exit", False) or bool(placed.get("netted_exit"))
        _add_leg_fields(venue_seen, placed)
        if placed.get("unit_cost"):
            venue_seen["book"] = True
        return {"fill_price": price,
                "fill_qty": base * float(placed.get("unit_cost") or price)}

    return _slice


def _finish(symbol, signed_diff, asset_spec, reduce_only, exchange, contributors,
            style, filled_usd, vwap, aborted, below_min=False,
            already_reported=False, filled_base=None, writeoff=None, netted_qty=0.0,
            halted=False, leg_fields=None, netted_exit=False, error=None, route=None, least=None):
    """Async completion: one orders.jsonl entry (the web 交易歷史 source of
    truth) mirroring the synchronous reconcile entry shape.

    below_min=True means the venue would not accept ANY size for this leg. That
    is a no-op, not a failure — the market path has always answered it with a
    log line and `continue` (lib.portfolio.reconcile on place_order → False),
    and place_limit_order's own contract calls small residuals expected.
    Recording it as an order_error instead made it the loudest thing on the
    workspace: measured 2026-09-08, 76% of the whole fleet's 30-day
    order_error events were this one non-failure, one every reconcile round,
    forever.

    self_ledger: `filled_base` is the real base filled, recorded as the leg's
    signed_qty (the quantity half of the book — lib.portfolio UNIT OF THE
    BOOK); filled_usd may be the book's USD there (_make_slice_fn), so the
    leg's notional is rebuilt from base × vwap. `writeoff` is the wiring's
    verdict that what is left of a full close can never be sold: applied
    here, AFTER the fill is logged (the zero row is a cutoff). Off, neither
    argument is read.

    least = lots a gap has to reach to be one (chase_lots; None: account currency, below).

    error = what the venue last refused a slice with: the row's text when nothing filled. route = _tell_failed's.

    halted=True (or the stop's reason, _CHASE_STOPS): the user's 暫停, a machine-restart stop or
    an account hold stopped it; a zero fill then is that stop, not an order error."""
    from lib.portfolio import _append_reconciler_log
    bad = _not_numbers({"filled_usd": filled_usd, "vwap": vwap, "filled_base": filled_base,
                        "netted_qty": netted_qty}, ("filled_usd", "vwap", "filled_base", "netted_qty"))
    if bad:
        # what filled is not known: never booked as it reads (a NaN replayed reads the symbol as flat
        # and the next round buys it again) — parked as manual + HALT for the user to tell
        _park_unknown_fill(symbol, signed_diff, asset_spec, reduce_only, exchange, contributors,
                           f"{style}: the fill's {', '.join(bad)} is not a number")
        return
    # files reach a machine one at a time: beside a lib.portfolio from before
    # the quantity book this must still log the fill exactly as it used to
    try:
        from lib.portfolio import apply_ledger_writeoff
        book_on = _own_only_or_last()
    except Exception:
        book_on = False

    def _writeoff():
        try:
            apply_ledger_writeoff(symbol, writeoff, execution=style)
        except Exception as e:   # the seed locked or broken: the fill is logged, the next round closes what is left
            logging.error(f"[execute] {symbol} {style}: write-off not saved ({type(e).__name__}: {e})")
    if filled_usd <= 0:
        if book_on and writeoff and reduce_only:
            _writeoff()
            return
        if below_min:
            logging.info(f"[execute] {symbol} {style}: nothing the venue would "
                         f"accept at this size — skipped")
        elif halted:
            logging.info(f"[execute] {symbol} {style}: stopped "
                         f"({halted if isinstance(halted, str) else 'state/HALT set'}) before any fill")
        elif already_reported:
            # The caller's crash path already recorded the venue's OWN message,
            # which is the one worth reading. Adding "no slices filled" on top
            # doubles the workspace's error count and buries the real reason
            # (uid 3149: 7 rejections were reported as 14 events).
            logging.info(f"[execute] {symbol} {style}: zero fill after an error "
                         f"already recorded — not recording a second one")
        else:
            error = error or f"{style}: no slices filled"
            _tell_failed(symbol, exchange, error, style, False, signed_diff, reduce_only, contributors,
                         f"⚠️ Order failed {symbol}: {error}", route=route)
        return
    leg = {"signed_diff": round(filled_usd if signed_diff > 0 else -filled_usd, 2),
           "reduce_only": reduce_only, "exchange": exchange}
    if vwap:
        leg["fill_price"] = vwap
        leg["executed_qty"] = round(filled_usd / vwap, 8)
    if book_on and filled_base:
        leg["executed_qty"] = filled_base
        leg["signed_qty"] = filled_base if signed_diff > 0 else -filled_base
        if netted_qty and not reduce_only:
            # the slices' entries that netted into the user's opposite position
            leg["netted_qty"] = min(float(netted_qty), float(filled_base))
        if netted_exit and reduce_only:
            leg["netted_exit"] = True   # slices that gave the user's share back (venue_wiring._netted_exit)
        if vwap and reduce_only:
            leg["signed_diff"] = round((1 if signed_diff > 0 else -1) * filled_base * vwap, 2)
    leg.update({k: v for k, v in (leg_fields or {}).items() if v is not None})
    entry = {
        "action": "BUY" if signed_diff > 0 else "SELL",
        "symbol": symbol,
        "signed_diff": round(signed_diff, 2),
        "exchange": exchange,
        "asset_spec": asset_spec,
        "contributors": contributors or [],
        "legs": [leg],
        "execution": style,
    }
    # Residual vs the venue's own granularity, not a flat $10: entries round to
    # the nearest whole lot (venue_wiring._entry_qty), so a leg that filled
    # everything it possibly could still lands up to half a lot short — on BTC
    # perps that is ~$39, which used to mark a fully-executed chase as failed in
    # the web 交易歷史 (measured on uid 32321's 08:20 fill). `aborted`/`crashed`
    # still flags unconditionally: that path really does need the re-reconcile.
    if aborted or (abs(signed_diff) - filled_usd
                   > (least or max(_RESIDUAL_USD, _venue_min_slice_usd(symbol)))):
        entry["failed"] = True  # partial — the residual re-reconciles
    _append_reconciler_log(entry)
    if book_on and writeoff and reduce_only:
        _writeoff()


def _park_unknown_fill(symbol, signed_diff, asset_spec, reduce_only, exchange, contributors, msg):
    """An execution's fill that cannot be booked: parked as manual (no ids to look it up by) + HALT
    (lib.portfolio.park_or_halt); without lib/unconfirmed, the HALT alone."""
    logging.error(f"[execute] {symbol} {msg} — not booked; parked until the user says what filled")
    try:
        from lib.unconfirmed import OrderOutcomeUnknown
    except ImportError:
        guard.trip_halt(f"{symbol}: {msg} — check the position, tell the agent what filled"[:200], "execute")
        return
    from lib.portfolio import park_or_halt
    park_or_halt(symbol, exchange, OrderOutcomeUnknown(msg), signed_diff, reduce_only, asset_spec, contributors)


_TWAP_STOPS = {"halt": "state/HALT set", "restart": "machine restarted",
               "account_hold": "exchange account unconfirmed", "unknown": "order outcome unknown",
               "none_there": _NONE_THERE, "other_unread": _OTHER_UNREAD, "held": _HELD_STOP}


def _unread_only(why):
    return _HELD_STOP if why.get("unread") else False


def _queue_result(symbol, exchange, error, signed_diff, reduce_only, contributors=None):
    """How the execution ended, for the count of refused orders (lib.portfolio._told_at)."""
    try:
        from lib.portfolio import queue_async_result
    except ImportError:  # files reach a machine one at a time
        if error is not None:
            from lib.portfolio import _record_order_error
            _record_order_error(symbol, exchange, error)
        return
    about = {} if error is None else _about_close(symbol, reduce_only, error)
    try:
        queue_async_result(symbol, exchange, error, signed_diff, reduce_only, contributors, **about)
    except TypeError:   # an older lib/portfolio.py takes none of them
        if not about:
            raise
        queue_async_result(symbol, exchange, error, signed_diff, reduce_only, contributors)


def _called_small(error, reduce_only):
    """A close not taken as too small that is still on the book (lib.venue_wiring._too_small): each round sends it again,
    so an execution it left with nothing filled is counted (_queue_result), not told each time."""
    from lib import venue_wiring
    return reduce_only and (getattr(error, "still_booked", False)
                            or getattr(venue_wiring, "_refused_as_small", lambda e: False)(error))


def _count_small(symbol, venue, error, signed_diff, reduce_only, contributors):
    from lib import venue_wiring
    if hasattr(venue_wiring, "note_still_booked"):
        venue_wiring.note_still_booked(symbol, signed_diff, error)
    _queue_result(symbol, venue, error, signed_diff, reduce_only, contributors)


def _twap_thread(symbol, signed_diff, asset_spec, reduce_only, exchange,
                 contributors, duration_min, n_slices, stop):
    from lib.venue_wiring import auto_place_order
    key = str(symbol)
    style = f"twap:{duration_min}m"
    side = "buy" if signed_diff > 0 else "sell"
    total = abs(round(signed_diff, 2))
    twap_key = f"{symbol.replace('@', '_').lower()}_{'long' if signed_diff > 0 else 'short'}"
    venue_seen = {"id": exchange}
    why = {}
    called_off = False   # its last market order was not sent: told to stop meanwhile
    filled = 0.0
    notify = _get_notify()
    try:
        summary = run_twap(
            symbol, side, total, duration_min, n_slices,
            _make_slice_fn(symbol, asset_spec, reduce_only, exchange, side, stop,
                           venue_seen, why, contributors=contributors),
            twap_key, signal_price=_venue_mark_price(symbol), stop_event=stop)
        filled = float(summary.get("total_filled") or 0)
        vwap = summary.get("vwap")
        aborted = bool(summary.get("aborted"))
        # A slice under the venue minimum means NO slice of this order will
        # ever fit (sizing missed the real minimum) — one market shot for the
        # remainder instead of an abort/re-dispatch loop that never converges.
        remaining = total - filled
        if why.get("stop") == "below_min" and remaining > _RESIDUAL_USD:
            from lib import guard
            try:
                if not reduce_only:   # told to stop since: an entry nobody wants is not finished
                    _check_go(symbol, stop, why, venue_seen.get("id") or exchange, reduce_only)
                placed = _place_or_park(symbol, remaining if signed_diff > 0 else -remaining,
                                        asset_spec, reduce_only, exchange, contributors, stop, why,
                                        **_sold_kw(venue_seen))
            except guard.Halted as e:
                placed, why["stop"] = None, "halt"
                logging.info(f"[execute] {key} {style}: remainder not sent ({e})")
            except _Stopped as e:
                placed, called_off = None, why.get("stop") == "below_min"   # else its own reason: a pause, a hold
                logging.info(f"[execute] {key} {style}: remainder not sent ({e})")
            except Exception as e:
                # the slices' fills are still booked below; parked = its row is the notice
                placed = None
                if _settings_unread(e):
                    why["stop"] = "held"
                elif why.get("stop") != "unknown":
                    why["stop"] = "error"
                    logging.error(f"[execute] {key} {style}: remainder failed ({e})")
                    _queue_result(symbol, exchange, e, signed_diff, reduce_only, contributors)
            if isinstance(placed, dict):
                if placed.get("writeoff"):
                    venue_seen["writeoff"] = placed["writeoff"]
                price = float(placed.get("avg_price") or 0)
                base = float(placed.get("executed_qty") or 0)
                venue_seen["base"] = venue_seen.get("base", 0.0) + float(placed.get("book_qty", base))
                venue_seen["netted"] = venue_seen.get("netted", 0.0) + float(placed.get("netted_qty") or 0)
                venue_seen["netted_exit"] = venue_seen.get("netted_exit", False) or bool(placed.get("netted_exit"))
                _add_leg_fields(venue_seen, placed)
                usd = base * float(placed.get("unit_cost") or price)
                if usd > 0:
                    vwap = (round(((vwap or 0) * filled + price * usd) / (filled + usd), 8)
                            if filled + usd > 0 else price)
                    filled += usd
                    aborted = False
                logging.info(f"[execute] {key} {style}: slices under the venue minimum — "
                             f"remainder ${usd:,.2f} filled at market")
            # placed False = even one market order is under the minimum:
            # nothing to do, stay quiet (matches the market path's semantics)
        if filled > 0 and why.get("stop") not in ("error", "unknown"):
            _queue_result(symbol, exchange, None, signed_diff, reduce_only)
        elif why.get("small") and not why.get("stop"):
            why["stop"] = "error"
            _count_small(symbol, exchange, why["small"], signed_diff, reduce_only, contributors)
        _finish(symbol, signed_diff, asset_spec, reduce_only, venue_seen["id"],
                contributors, style, filled, vwap, aborted,
                below_min=why.get("stop") == "below_min",
                already_reported=why.get("stop") == "error",
                filled_base=venue_seen.get("base"), writeoff=venue_seen.get("writeoff"),
                netted_qty=venue_seen.get("netted", 0.0), netted_exit=venue_seen.get("netted_exit", False),
                leg_fields=venue_seen.get("leg_fields"),
                halted=_TWAP_STOPS.get(why.get("stop"), False) or not why.get("error") and (_unwanted(key) or _unread_only(why)),
                error=why.get("error"), route=exchange)
    except Exception as e:
        logging.error(f"[execute] {key} {style} crashed: {e}")
        landed = lost = said = False
        # A crash between run_twap's fills and _finish leaves those fills out
        # of orders.jsonl — unlike chase, the filled total lives inside
        # run_twap's frame and can't be recovered here, so under self_ledger
        # the only honest move is HALT + ask the user to verify (2026-08-20
        # audit #2). `filled` stays 0 so the finally below never kicks a
        # re-diff against the understated book. execution_interrupted says all
        # of it, so no order_errors row beside it — unless it did not land.
        try:
            from lib import guard
            if _own_only_or_last():
                lost, acct = True, os.environ.get("BLAVE_ACCOUNT")
                try:
                    from lib.events import emit
                    landed = emit("execution_interrupted", keys=f"{symbol}(twap)"[:200])
                except Exception:
                    pass
                if not guard.halted():
                    guard.trip_halt(
                        f"TWAP crashed mid-run for {symbol} — its fills may be missing "
                        f"from the ledger; verify positions before resuming", "execute")
                if not landed:   # landed: the platform sends it (reap_dead_inflight)
                    notify(_account_interrupted_msg(acct, [symbol]) if acct else
                           f"🚨 {symbol} TWAP 執行中斷,成交可能沒有記進帳本。已自動"
                           f"暫停下單——請先核對「交易所實際部位」再啟動。")
                    said = True
        except Exception as e2:
            logging.error(f"[execute] {key} crash-path halt failed: {e2}")
        if not landed:   # lost: how much of what filled is in the book is not known
            _tell_failed(symbol, venue_seen["id"], e, style, None if lost else venue_seen.get("base", 0.0), signed_diff,
                         reduce_only, contributors, None if said else f"⚠️ TWAP execution error {symbol}: {e}", now=True)
    finally:
        _reap_own(key, why.get("stop") == "unknown")
        # kick only when a re-reconcile can achieve something: fills moved the
        # position, or an EXTERNAL stop (flip) asked for a re-diff. Internal
        # stops (below_min/halt) with zero fill would re-dispatch into the same
        # failure every few seconds — let the 5-min heartbeat retry instead
        # (halt trips its own mtime wake-up anyway).
        if filled > 0 or called_off or (stop.is_set() and why.get("stop") in (None, "none_there")):
            _touch_kick()


_CHASE_POLL_S = 1.0        # status/BBO re-check cadence while a limit rests
# 暫停 / restart-stop re-check while a limit rests: a stat() per tick, so a paused
# order is pulled within this, not at the next status poll (OKX demo filled one
# inside that second, testnet 0.1.27 F6)
_HALT_POLL_S = 0.05
_CHASE_TIMEOUT_S = 45.0    # total chase window; the remainder then goes market
_CHASE_MAX_REPLACES = 20   # cancel-replace budget (thin books re-quote fast)
_CHASE_BLIND_MAX = 6       # this many looks in a row with no live quote: the rest goes market
# an ended order whose fill does not read yet: read again after each gap, within MAX_S, then
# parked. An order lib that needs longer says so (FILL_READ_S, read on every 2 s): it has to fit what a
# close waits for a running chase (manager/flatten 90 s, manager/close_symbol 30 s and what is over MAX_S)
_FILL_READ_GAPS_S = (0.5, 1.0, 2.0, 4.0)
_FILL_READ_MAX_S = 10.0
_ZERO_AGAIN_S = 1.0


def _rest_wait(stop, seconds):
    """stop.wait(seconds) that returns as soon as HALT or the restart stop lands."""
    from lib import guard
    end = time.monotonic() + seconds
    while not stop.is_set() and not guard.halted() and not guard.restart_stopped():
        left = end - time.monotonic()
        if left <= 0:
            return
        stop.wait(min(_HALT_POLL_S, left))


def _chase_thread(symbol, signed_diff, asset_spec, reduce_only, exchange,
                  contributors, tools, stop):
    """Chase-limit execution (下單方式「限價追價」): post-only at the top of our
    own side of the book, cancel-replace as the BBO moves, and after the chase
    window market the remainder — the style shapes the price, never whether the
    target is reached. Mirrors Hummingbot's MAKER resubmission loop and Ember's
    passive→active escalation, collapsed to zero user parameters.
    """
    from lib import guard
    from lib.venue_wiring import auto_place_order

    key = str(symbol)
    buy = signed_diff > 0
    is_entry = not reduce_only
    total = abs(round(signed_diff, 2))
    remaining = total
    fills = []          # {'fill_price', 'fill_qty'(USD), 'base'}
    # self_ledger reduce leg: `total` is the book's COST, so fills count at the
    # book's rate, not their own price (see _make_slice_fn). None otherwise.
    try:
        rate = tools["unit_cost"](buy) if reduce_only and "unit_cost" in tools else None
    except Exception as e:
        logging.warning(f"[execute] {key} chase: book rate unavailable ({e})")
        rate = None
    seen = {"book": bool(rate)}   # _sold_kw / writeoff carrier
    # lots (chase_lots): counted as they are, whatever their price. Neither hold below is such a venue's
    native = bool(tools.get("native_lots"))
    cash = "" if native else "$"
    least, over = (0.5 if native else _RESIDUAL_USD), tools.get("over") or ()
    if native:
        rate = 1.0
    settle_until = lambda *a: None if native else settle_hold_until(*a)  # noqa: E731
    entry_until = lambda *a: None if native else entry_hold_until(*a)  # noqa: E731
    # how much of this entry nets into the user's opposite position (one-way
    # account): read before the first fill, capped by what fills at the end.
    # Not known (None): nothing is sent, the next round tries again
    try:
        room = tools["netted_room"](buy) if is_entry and "netted_room" in tools else 0.0
    except Exception as e:
        logging.warning(f"[execute] {key} chase: netted room unreadable ({e})")
        room = None
    notify = _get_notify()
    aborted = False
    crashed = False
    below_min = unread = room is None   # venue refused every size, or nothing sent — a no-op, not a failure
    reason = _OTHER_UNREAD if unread else None
    room = float(room or 0.0)

    active_oid = None       # resting order, if the thread dies mid-flight
    cancel_uncertain = False
    unsure_told = False     # …and the user is told of that order
    waited = False          # a venue took long to say what a cancelled order filled
    settling = False        # ended for the venue's funding settlement
    not_taken = False       # ended as the venue takes no order while it settles: a round at once would meet the same

    def _known(st):
        """Both the order's end and its fill are certain. A fill with no price is not (nothing
        can be booked from it), nor is "filled" with no quantity, nor a number that is not one."""
        if st["status"] not in ("filled", "canceled"):
            return False
        if not all(math.isfinite(float(st[k] or 0)) for k in ("executed_qty", "avg_price", "book_qty") if k in st):
            return False
        if st["executed_qty"] > 0:
            return st["avg_price"] > 0 or native
        return st["status"] == "canceled"

    def _vwap(filled):
        if filled <= 0 or native and not all(f["fill_price"] for f in fills):
            return None
        return round(sum(f["fill_price"] * f["fill_qty"] for f in fills) / filled, 8)

    def _count(st):
        if st["executed_qty"] > 0:
            fills.append({"fill_price": st["avg_price"],
                          "fill_qty": st["executed_qty"] * (rate or st["avg_price"]),
                          "base": st["executed_qty"],
                          "book": st.get("book_qty", st["executed_qty"])})

    def _account(oid):
        """Count what an ended order filled. False = still not known after _FILL_READ_*: never
        read as nothing filled — under self_ledger no later round corrects the book, so the
        same amount would be bought again."""
        nonlocal waited
        began, own = time.monotonic(), tools.get("fill_read_s")
        give_up = began + (own or _FILL_READ_MAX_S)
        for gap in (0.0, *_FILL_READ_GAPS_S, *((2.0,) * int(own / 2) if own else ())):
            if time.monotonic() + gap > give_up:
                break
            time.sleep(gap)
            try:
                st = tools["status"](oid)
                if _known(st) and not st["executed_qty"] and tools.get("venue") != "paper" and not native:
                    # "canceled" may be read a moment before what filled ahead of it: only two zeros are none
                    # (paper: its own ledger, whole at the first read)
                    time.sleep(_ZERO_AGAIN_S)
                    st = tools["status"](oid)
                if _known(st):
                    _count(st)
                    waited = waited or bool(own) and time.monotonic() - began > _FILL_READ_MAX_S
                    return True
                got = f"{st['status']}, {st['executed_qty']:g} at {st['avg_price']:g}"
            except Exception as e:
                got = e
            logging.warning(f"[execute] {key} chase: order {oid} fill not known yet ({got})")
        return False

    def _park_order(oid, why):
        """An order of ours whose end or fill is not known: parked under its order id (the
        record its fill is booked from), and the chase ends — no re-post, no market remainder,
        no kick."""
        nonlocal reason, aborted, cancel_uncertain, unsure_told
        reason, aborted, cancel_uncertain = _UNKNOWN_STOP, True, True
        stop.set()
        if native:
            unsure_told = tools["park"](oid, why)
            return
        venue = tools.get("venue") or exchange
        try:
            from lib.portfolio import park_or_halt, split_key
            from lib.unconfirmed import OrderOutcomeUnknown
            sym = split_key(symbol)[0]
            e = OrderOutcomeUnknown(
                f"{venue} {sym} order {oid}: {why} — it may have filled; check the position, "
                f"do not resubmit", venue=venue, venue_symbol=sym, order_id=str(oid) if oid else None)
            if is_entry:
                e.netted_room = max(0.0, room - sum(f["base"] for f in fills))
            got = park_or_halt(symbol, venue, e, remaining if buy else -remaining, reduce_only,
                               asset_spec, contributors, limit=True)
            logging.warning(f"[execute] {key} chase: order {oid} {why} — {got}")
            unsure_told = _tell_parked(symbol, venue, e, contributors, got)
        except Exception as pe:
            logging.error(f"[execute] {key} chase: order {oid} {why}, not parked ({pe})")
            try:   # tagged and from the reconciler, as park_or_halt's: the platform tells that pause, in those words
                from lib.portfolio import UNPARKED_TAG
                guard.trip_halt(f"{UNPARKED_TAG} {symbol}: chase order {oid} outcome unknown and not parked — check the "
                                f"position, tell the agent what filled"[:200], "reconciler")
            except Exception as he:   # the in-memory flag is set first (lib/guard)
                logging.error(f"[execute] {key} chase: the pause for order {oid} did not persist ({he})")
            unsure_told = _tell_parked(symbol, venue, None, contributors, "halted")

    _CANCEL_GONE = ("already_gone", "gone", "canceled", "cancelled",
                    "order_not_found", "order_finished", "order_closed",
                    "order_cancelled", "finished")  # finished = Gate.io's
    # terminal on a successful cancel (may mean filled-first — _account
    # reads the fills either way)

    def _park_post(e, usd):
        """A limit post whose answer was lost may be resting on the book: parked first (the
        record a fill is booked from, and nothing re-posts over it), then cancelled by our
        client id. The cancel's answer proves nothing (an order not yet visible also reads
        as gone) — the park's query settles what filled."""
        if native:
            tools["park"](getattr(e, "rid", None), "no answer to it")
            return
        from lib.portfolio import park_or_halt
        if is_entry:
            e.netted_room = max(0.0, room - sum(f["base"] for f in fills))
        got = park_or_halt(symbol, tools.get("venue") or exchange, e, usd if buy else -usd,
                           reduce_only, asset_spec, contributors, limit=True)
        cid = getattr(e, "client_order_id", None)
        logging.warning(f"[execute] {key} chase: limit post outcome unknown ({cid}) — {got}")
        for _ in range(2) if cid and "cancel_cid" in tools else ():
            try:
                res = tools["cancel_cid"](cid)
                if got == "parked" and isinstance(res, dict) and res.get("found_order_id"):
                    # from here on it is read by the venue's id: ours may not find an ended order
                    from lib import unconfirmed
                    unconfirmed.update(unconfirmed.park_id(e), order_id=str(res["found_order_id"]))
                break
            except Exception as ce:
                logging.warning(f"[execute] {key} chase: cancel by client id {cid} failed ({ce})")
                time.sleep(1.0)
        _tell_parked(symbol, tools.get("venue") or exchange, e, contributors, got)   # after the cancel, never in its way

    def _retire(oid):
        """Cancel + CONFIRM terminal. True only when the venue says the order
        is dead/filled — re-posting while the old order may still rest is the
        double-fill path, so an unconfirmed cancel ends the whole chase.
        The cancel RESPONSE itself often already carries the terminal state —
        trust that first; the follow-up status read is for venues that don't.
        Inter-attempt wait is a real sleep: stop is usually already set here,
        and an eventually-consistent venue needs the second to catch up."""
        for _ in range(2):
            try:
                res = tools["cancel"](oid)
                if (isinstance(res, dict)
                        and str(res.get("status", "")).lower() in _CANCEL_GONE):
                    return True
            except Exception as e:
                logging.warning(f"[execute] {key} chase cancel failed ({e})")
            try:
                if tools["status"](oid)["status"] in ("filled", "canceled"):
                    return True
            except Exception as e:
                logging.warning(f"[execute] {key} chase status read failed ({e})")
            time.sleep(1.0)
        return False

    def _settle(oid):
        """End one resting order: cancelled, confirmed, its fill counted → True; else parked."""
        nonlocal active_oid
        if not _retire(oid):
            _park_order(oid, "its cancel is not confirmed")
        elif not _account(oid):
            _park_order(oid, "ended, but what it filled could not be read")
        else:
            active_oid = None
            return True
        active_oid = None
        return False

    try:
        deadline = time.time() + _CHASE_TIMEOUT_S
        replaces = blind = 0
        started = False
        while (remaining > least and not stop.is_set() and not unread
               and time.time() < deadline and replaces < _CHASE_MAX_REPLACES):
            if guard.restart_stopped():
                stop.set()
                reason = "machine restarted"
                break
            if guard.halted():
                stop.set()
                reason = "state/HALT set"
                break
            if _account_held(tools.get("venue") or exchange) or _entry_waits(tools.get("venue") or exchange, reduce_only):
                stop.set()
                reason = "exchange account unconfirmed"
                break
            if settle_until(symbol, reduce_only) is not None:
                break   # no post until the settlement is over
            if not reduce_only and entry_until(symbol) is not None or _settings_gone(reduce_only):
                stop.set()
                reason = _HELD_STOP
                break
            quote = tools["bbo"]()
            if quote is None:
                blind += 1
                if blind >= _CHASE_BLIND_MAX:
                    break
                _rest_wait(stop, _CHASE_POLL_S)
                continue
            blind, (bid, ask) = 0, quote
            px = bid if buy else ask
            seen["base"] = sum(f["base"] for f in fills)
            try:
                placed = tools["place"](remaining, px, None, buy, **_sold_kw(seen))
            except Exception as e:
                if _none_there(symbol, reduce_only, e):
                    reason, aborted = _NONE_THERE, True
                    stop.set()
                    break
                _note_settling(symbol, e, reduce_only, tools.get("venue") or exchange)
                if getattr(e, "settling", None) is True:   # a later round takes it up again
                    reason, aborted, not_taken = _HELD_STOP, True, True
                    stop.set()
                    logging.info(f"[execute] {key} chase: not posted ({e})")
                    break
                if not _is_outcome_unknown(e):
                    raise
                _park_post(e, remaining)
                # no re-post, no market remainder, no kick: the parked order may still rest
                reason, aborted, cancel_uncertain = _UNKNOWN_STOP, True, True
                stop.set()
                break
            if placed is False and _none_there(symbol, reduce_only):
                reason, aborted = _NONE_THERE, True
                stop.set()
                break
            if placed is False:
                reason = "below venue minimum"
                below_min = True
                break
            if not started:
                # only after the venue accepts working this size — a below-min
                # order must not log a chase every heartbeat retry
                started = True
                logging.info(f"Chase start: {'BUY' if buy else 'SELL'} {cash}{total:,.2f} "
                             f"{symbol} (post-only, {int(_CHASE_TIMEOUT_S)}s window)")
            if placed.get("status") == "post_only_rejected":
                replaces += 1
                stop.wait(0.2)  # book moved through us — re-read and re-post
                continue
            oid = placed.get("order_id")
            if not oid:
                raise RuntimeError(f"place_limit_order returned no order_id: {placed}")
            active_oid = oid

            while not stop.is_set() and time.time() < deadline:
                _rest_wait(stop, _CHASE_POLL_S)
                if guard.restart_stopped():
                    stop.set()  # the resting order is cancelled right below
                    reason = "machine restarted"
                    break
                if guard.halted():
                    stop.set()  # cancelled right below; a fill before the cancel lands is booked like any fill
                    reason = "state/HALT set"
                    break
                if _account_held(tools.get("venue") or exchange) or _entry_waits(tools.get("venue") or exchange, reduce_only):
                    stop.set()  # cancelled right below; a cancel is not an order
                    reason = "exchange account unconfirmed"
                    break
                if settle_until(symbol, reduce_only) is not None:
                    # cancelled right below, before the settlement: filled inside it, no stop could follow until it is over
                    settling = True
                    stop.set()
                    reason = _HELD_STOP
                    break
                if _settings_gone(reduce_only):
                    stop.set()   # cancelled right below
                    reason = _HELD_STOP
                    break
                try:
                    st = tools["status"](oid)
                    quote = tools["bbo"]()
                except over:
                    raise
                except Exception as e:
                    # one failed read ends nothing: asked again next poll, settled at the deadline
                    logging.warning(f"[execute] {key} chase: poll of order {oid} failed ({e})")
                    continue
                if _known(st) and st["executed_qty"] > 0:
                    # canceled = venue-side (expiry/ADL) — counted either way, from
                    # the row we already hold; with nothing filled _settle reads it again
                    _count(st)
                    active_oid = None
                    break
                if st["status"] in ("filled", "canceled"):
                    break  # ended, its fill not known yet — _settle reads it again
                if quote is not None and quote[0 if buy else 1] != px:
                    break  # price moved — cancel and re-post at the new top
            if active_oid is not None:
                if not _settle(oid):
                    break
                replaces += 1
                if waited:
                    break   # every re-post would cost that wait again: the remainder goes market now
            remaining = max(0.0, total - sum(f["fill_qty"] for f in fills))

        if remaining > least and not stop.is_set() and _entry_waits(tools.get("venue") or exchange, reduce_only):
            stop.set()   # the window ran out while the account's empty read waits: no market remainder
            reason = "exchange account unconfirmed"
        if remaining > least and not stop.is_set() and not unread and settle_until(symbol, reduce_only) is not None:
            # not waited for in here: what filled so far is booked now, and the round after the settlement sends the rest
            settling = True
            stop.set()
            reason = _HELD_STOP
        if stop.is_set() and reason is None:
            reason = "stopped"
            aborted = True

        # Escalation: whatever the chase window left unfilled goes market —
        # unless the platform asked us to stop (flip/HALT re-diffs instead),
        # or the old resting order's fate is unknown (double-fill risk).
        remaining = max(0.0, total - sum(f["fill_qty"] for f in fills))
        if native and remaining > least and not stop.is_set() and _settings_gone(reduce_only):
            stop.set()   # gone since the last look; every other venue's remainder asks this in _place_or_park
            reason = _HELD_STOP
        if native and remaining > least and not stop.is_set() and not cancel_uncertain:
            placed = tools["market"](remaining)
            if placed.get("unknown"):   # parked by it, and told
                reason, aborted, cancel_uncertain, unsure_told = _UNKNOWN_STOP, True, True, True
            qty = float(placed.get("executed_qty") or 0)
            if qty:
                fills.append({"fill_price": float(placed.get("avg_price") or 0), "base": qty, "book": qty, "fill_qty": qty})
            reason = reason or ("window expired — remainder filled at market" if qty else _NO_FILL)
        elif remaining > least and not stop.is_set() and not cancel_uncertain and not unread:
            seen["base"] = sum(f["base"] for f in fills)
            why = {}
            try:
                placed = _place_or_park(symbol, remaining if buy else -remaining,
                                        asset_spec, reduce_only, exchange, contributors, stop,
                                        why, **_sold_kw(seen))
            except _Stopped as e:
                placed, aborted = None, True
                reason = _TWAP_STOPS.get(why.get("stop"), "stopped")
                logging.info(f"[execute] {key} chase: remainder not sent ({e})")
            except Exception as e:
                placed = None
                if _none_there(symbol, reduce_only, e) and why.get("stop") != "unknown":
                    reason, aborted = _NONE_THERE, True
                    stop.set()
                elif isinstance(e, RuntimeError) and why.get("stop") == "unknown":
                    # parked by _place_or_park: its row is the P1, not a crash
                    reason, aborted, cancel_uncertain = _UNKNOWN_STOP, True, True
                elif _settings_unread(e):
                    reason, aborted, not_taken = _HELD_STOP, True, getattr(e, "settling", None) is True
                    stop.set()
                    logging.info(f"[execute] {key} chase: remainder not sent ({e})")
                else:
                    raise
            if placed is False and _none_there(symbol, reduce_only):
                reason, aborted = _NONE_THERE, True
                stop.set()
            if isinstance(placed, dict):
                if placed.get("writeoff"):
                    seen["writeoff"] = placed["writeoff"]
                seen["netted_exit"] = bool(placed.get("netted_exit"))
                price = float(placed.get("avg_price") or 0)
                qty = float(placed.get("executed_qty") or 0)
                if qty:
                    fills.append({"fill_price": price, "base": qty,
                                  "book": float(placed.get("book_qty", qty)),
                                  "fill_qty": qty * float(placed.get("unit_cost") or price)})
                if not room:
                    room = float(placed.get("netted_qty") or 0)
                reason = reason or "window expired — remainder filled at market"

        filled = sum(f["fill_qty"] for f in fills)
        vwap = _vwap(filled)
        if filled > 0 or stop.is_set() and reason not in (_NONE_THERE, _HELD_STOP):
            tail = f" ({reason})" if reason else ""
            logging.info(f"Chase done: {'BUY' if buy else 'SELL'} "
                         f"{cash}{filled:,.2f}/{cash}{total:,.2f} {symbol} | VWAP={vwap}{tail}")
        else:
            logging.info(f"[execute] {key} chase ended with no fills ({reason})")
    except guard.Halted as e:
        # 暫停 landed between the halted() check and a (re-)post or the market
        # remainder: the guard refused the order, which is the pause working —
        # stop like the halted() branches do, no error notice, no order error.
        stop.set()
        # which stop it was, read in the loop's own order (lib/guard raises Halted for all three)
        if guard.restart_stopped():
            reason = "machine restarted"
        elif not guard.halted() and _account_held(tools.get("venue") or exchange):
            reason = "exchange account unconfirmed"
        else:
            reason = "state/HALT set"
        logging.info(f"[execute] {key} chase stopped: {reason} ({e})")
        if active_oid is not None:
            _settle(active_oid)
        filled = sum(f["fill_qty"] for f in fills)
        if filled > 0:
            vwap = _vwap(filled)
            logging.info(f"Chase done: {'BUY' if buy else 'SELL'} "
                         f"{cash}{filled:,.2f}/{cash}{total:,.2f} {symbol} | VWAP={vwap} ({reason})")
    except over as e:
        # nothing more of this run may go out, the market remainder included: a later round takes up what is still wanted
        stop.set()
        reason, aborted = _RUN_OVER, True
        logging.info(f"[execute] {key} chase ended by the venue side ({e})")
        if active_oid is not None:
            _settle(active_oid)
    except Exception as e:
        crashed = True
        logging.error(f"[execute] {key} chase crashed: {e}")
        if active_oid is not None:
            # dying with a resting order: ended and counted like any other, or parked —
            # its fill must reach the book before the next round re-dispatches
            _settle(active_oid)
        if unsure_told:   # nothing more goes out until that order's outcome is known, and that is what it says
            pass
        elif not fills and _called_small(e, reduce_only):
            _count_small(symbol, tools.get("venue"), e, signed_diff, reduce_only, contributors)
        else:
            _tell_failed(symbol, tools.get("venue"), e, "chase", fills, signed_diff, reduce_only, contributors,
                         f"⚠️ Chase execution error {symbol}: {e}")
    finally:
        # Accounting record in the FINALLY, like _custom_thread (2026-08-20
        # audit #2): a crash after real fills used to skip _finish entirely —
        # under self_ledger those fills never reached the book, and the
        # completion kick then re-bought them immediately. The record comes
        # before _reap_own so the marker only disappears once the book has
        # the fills.
        try:
            filled = sum(f["fill_qty"] for f in fills)
            vwap = _vwap(filled)
            _finish(symbol, signed_diff, asset_spec, reduce_only, tools.get("venue"),
                    contributors, "chase", filled, vwap, aborted or crashed,
                    below_min=below_min, already_reported=crashed,
                    halted=reason if reason in _CHASE_STOPS else _unwanted(key),
                    filled_base=sum(f.get("book", f["base"]) for f in fills),
                    writeoff=seen.get("writeoff"),
                    netted_qty=min(room, sum(f["base"] for f in fills)),
                    netted_exit=seen.get("netted_exit", False),
                    **({"leg_fields": tools["leg"](), "least": least} if native else {}))
            if filled > 0 and not aborted and not crashed:
                _not_failed(symbol, tools.get("venue"), signed_diff, reduce_only)
        except Exception as e2:
            logging.error(f"[execute] {key} chase completion record failed: {e2}")
        if native:
            try:
                tools["end"]()
            except Exception as e3:
                logging.error(f"[execute] {key} chase: its end was not noted ({type(e3).__name__}: {e3})")
        _reap_own(key, cancel_uncertain)
        # cancel_uncertain: not kicked from here. When this ended inside a round
        # dispatch_order asks for the next one all the same: that round reads the
        # parked order before it sends anything, and cancels it if it still rests.
        # Except around a settlement: that round is the last that can take it off in time.
        settling = settling or cancel_uncertain and settle_until(symbol) is not None
        if settling:
            _settle_ended[key] = time.time()
        if settling or not cancel_uncertain and (sum(f["fill_qty"] for f in fills) > 0
                                                 or stop.is_set() and reason != _RUN_OVER and not not_taken):
            _touch_kick()


def _programs_own(error, fn, why):
    """Did the user's executor `fn` raise this itself: a fault in the program, there until it is changed? Not when an order of
    this run was refused, nor when it, or what it was raised from, came out of anything the program called (a request that
    timed out): nobody knows what that is. A size place_slice does not take is the program's."""
    if why.get("error") or why.get("small") or why.get("stop"):
        return False
    own = getattr(getattr(fn, "__code__", None), "co_filename", None)
    folder = os.path.abspath(_EXECUTORS_DIR) + os.sep
    seen = []
    while error is not None and error not in seen:
        seen.append(error)
        tb = error.__traceback__
        while tb is not None and tb.tb_next is not None:
            tb = tb.tb_next
        if tb is None:
            return False
        code = tb.tb_frame.f_code
        if not (code.co_filename == own or os.path.abspath(code.co_filename).startswith(folder)
                or code.co_filename == __file__ and code.co_name in ("place_slice", "_tracked")):
            return False
        error = error.__cause__ or error.__context__
    return True


class ExecutionContext:
    """What a custom executor gets to work with — see references/lib.md.

    All quantities are USD (account currency). place_slice() places one market
    order leg through the same venue wiring, HALT and audit included; there is
    no way around the platform guardrails from here.
    """

    def __init__(self, place_fn, stop_event, notify_fn, mark_price_fn):
        self._place, self._stop = place_fn, stop_event
        self._notify, self._mark = notify_fn, mark_price_fn

    def place_slice(self, usd):
        """Market-execute `usd` (positive USD) of the order's own direction.
        Returns {'fill_price': float, 'fill_qty': float}  (fill_qty in USD).
        Raises on failure — including once stop_requested() is set."""
        usd = float(usd)
        if usd <= 0:
            raise ValueError("place_slice needs a positive USD amount")
        return self._place("_", "_", usd)

    def stop_requested(self):
        """True once the platform wants this execution to end (the signal went
        flat or the other way, overdue, HALT). Check it in every loop and return promptly."""
        return self._stop.is_set()

    def sleep(self, seconds):
        """Interruptible wait. Returns False if stop was requested meanwhile —
        use `if not ctx.sleep(60): return` as the loop's pulse."""
        self._stop.wait(float(seconds))
        return not self._stop.is_set()

    def mark_price(self):
        """Live mark/spot price of the order's symbol, or None."""
        return self._mark()

    def notify(self, msg):
        """Telegram (or log, when unpaired) — use sparingly."""
        try:
            self._notify(str(msg))
        except Exception as e:
            logging.warning(f"[execute] ctx.notify failed: {e}")


def _custom_thread(symbol, signed_diff, asset_spec, reduce_only, exchange,
                   contributors, module, fn, stop):
    key = str(symbol)
    style = f"custom:{module}"
    side = "buy" if signed_diff > 0 else "sell"
    venue_seen = {"id": exchange}
    notify = _get_notify()
    fills = []
    why = {}
    total = abs(round(signed_diff, 2))
    raw_slice = _make_slice_fn(symbol, asset_spec, reduce_only, exchange, side, stop,
                               venue_seen, why, contributors=contributors)

    def _tracked(_s, _d, usd):
        # a buggy executor looping "to be safe" must not build N× the order —
        # 10% headroom covers price drift between sizing and fills
        if sum(f["fill_qty"] for f in fills) + float(usd) > total * 1.10:
            raise ValueError("executor exceeding the order's total — slice refused")
        fill = raw_slice(_s, _d, usd)
        fills.append(fill)
        return fill

    ctx = ExecutionContext(_tracked, stop, notify,
                           lambda: _venue_mark_price(symbol))
    aborted = told = False
    try:
        logging.info(f"Executor {module} start: {side.upper()} ${total:,.2f} {symbol}")
        fn(symbol, side, total, ctx)
    except Exception as e:
        aborted = True
        logging.error(f"[execute] {key} {style} raised: {e}")
        # stopped (a pause, a flip, an order parked): how it ends is that stop's to say; called too small: counted below
        if not stop.is_set() and (fills or not why.get("small")) and not _settings_unread(e):
            told = True
            if _programs_own(e, fn, why):
                e.wont_clear = "custom"
            _tell_failed(symbol, venue_seen["id"], e, style, fills, signed_diff, reduce_only, contributors,
                         f"⚠️ Executor {module} error {symbol}: {e}", route=exchange)
    finally:
        filled = 0.0
        try:
            filled = sum(f["fill_qty"] for f in fills)
            vwap = (round(sum(f["fill_price"] * f["fill_qty"] for f in fills) / filled, 8)
                    if filled > 0 else None)
            small = why.get("small") if not fills and not why.get("stop") else None
            if small:
                _count_small(symbol, exchange, small, signed_diff, reduce_only, contributors)
            # the accounting record comes FIRST — a notify hiccup must never
            # leave real fills out of orders.jsonl
            _finish(symbol, signed_diff, asset_spec, reduce_only, venue_seen["id"],
                    contributors, style, filled, vwap, aborted or stop.is_set(),
                    already_reported=told or bool(small), error=why.get("error"), route=exchange,
                    filled_base=venue_seen.get("base"),
                    netted_qty=venue_seen.get("netted", 0.0), netted_exit=venue_seen.get("netted_exit", False),
                    leg_fields=venue_seen.get("leg_fields"),
                    writeoff=venue_seen.get("writeoff"),
                    halted=_TWAP_STOPS[why["stop"]] if why.get("stop") in ("unknown", "none_there", "other_unread", "held")
                    else not why.get("error") and (_unwanted(key) or _unread_only(why)))
            if filled > 0 and not aborted and not stop.is_set():
                _not_failed(symbol, exchange, signed_diff, reduce_only)
            logging.info(f"Executor {module} done: {side.upper()} "
                         f"${filled:,.2f}/${total:,.2f} {symbol} | VWAP={vwap}")
        except Exception as e:
            logging.error(f"[execute] {key} {style} completion record failed: {e}")
        _reap_own(key, why.get("stop") == "unknown")
        # same internal-stop gating as TWAP: a below_min/halt self-stop with
        # zero fill must not re-dispatch itself every few seconds
        if filled > 0 or (stop.is_set() and why.get("stop") in (None, "none_there")):
            _touch_kick()
