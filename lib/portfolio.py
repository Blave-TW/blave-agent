import functools, glob, hashlib, inspect, json, logging, math, os, re, threading, time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from lib import guard, venue_traits

# half-updated workspace: an older lib/guard.py or lib/venue_traits.py (the update keeps one the user
# edited) has neither name — one exchange account per machine then; an account's process does not run
def _one_account_path(path, account=None):
    if account or os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/guard.py predates exchange accounts: this account's process cannot run on it")
    return path


p = getattr(guard, "p", None) or _one_account_path


def _keep_in_preview(what):
    """Every write of the bot's own records starts here: a signal_preview run (lib/guard.refuse_in_preview)
    changes none of them, whoever calls."""
    if hasattr(guard, "refuse_in_preview"):   # an older guard kept by an update has none
        guard.refuse_in_preview(what)


def _one_account_venue_of():
    if os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/venue_traits.py predates exchange accounts: this account's process cannot run on it")
    return lambda v: v


venue_of = getattr(venue_traits, "venue_of", None) or _one_account_venue_of()


def _venue_leg_fields(placed):
    """Fill fields a venue's orders.jsonl leg carries beyond the common ones: its venue_traits leg_fields
    (Hyperliquid: builder_fee, USDC, spec hyperliquid §5.1 M8; a row without it reads as 0). None elsewhere."""
    names = venue_traits.get(venue_of(placed.get('exchange')), "leg_fields") or ()
    return {k: placed[k] for k in names if placed.get(k) is not None}
try:
    from lib.execute import RECONCILE_THRESHOLD
except ImportError:  # half-updated workspace (lib/execute.py not landed yet): the value it carries
    RECONCILE_THRESHOLD = 10
try:
    from lib.winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace
try:
    from lib import unconfirmed as _unconfirmed
except ImportError:  # half-updated workspace: nothing is parked, failures report as before
    _unconfirmed = None
try:
    from lib.winreplace import read_retry as _read_retry
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): no retry
    def _read_retry(fn, *args, **kwargs):
        return fn(*args, **kwargs)
try:
    import fcntl as _fcntl
except ImportError:  # Windows
    _fcntl = None
try:
    import msvcrt as _msvcrt
except ImportError:  # POSIX
    _msvcrt = None
_LAST_RECONCILE_PATH = p('manager/last_reconcile.json')
_WAIT_HOLD_LEFTOVER = p('state/signal_wait_hold.json')
try:
    from lib.winreplace import load_json
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)


def _append_reconciler_log(order, strict=False):
    _keep_in_preview('a fill record')
    guard.mark_money_process()  # writes the ledger: Stop in the chat never kills this process (lib/guard)
    # Best-effort in account-read mode: a full disk (measured on the fleet)
    # must not abort the reconcile loop mid-round — the order already
    # happened, and there losing the log line is the lesser failure (the next
    # account read self-corrects the position).
    #
    # self_ledger mode is different (audit P1 #2): this file IS the position
    # book — a dropped line means a real fill the bot will never know about,
    # and the next reconcile re-buys it. Trip HALT so nothing compounds the
    # gap (nothing is sent while halted; only the user resumes) — same fail-loud posture
    # as every other ledger-integrity failure.
    try:
        bad = _non_finite_leg_fields(order)
        if bad:
            # the last guard: each writer parks a fill whose numbers are not numbers before here
            raise _NonFiniteLeg(f"a leg's {', '.join(bad)} is not a number")
        os.makedirs('manager', exist_ok=True)
        entry = {'ts': datetime.utcnow().isoformat(), **order}
        account = os.environ.get('BLAVE_ACCOUNT')
        if account and 'account' not in entry:
            entry['account'] = account  # one book per exchange account (_ledger_walk); none = the legacy one
        with _orders_log_lock():
            _append_line(_ORDERS_LOG_PATH, json.dumps(entry))
    except (OSError, TimeoutError, _NonFiniteLeg) as e:
        logging.error(f"orders.jsonl append failed: {e}")
        try:
            if own_positions_only(load_portfolio_config()) and not guard.halted():
                # trip_halt sets its in-memory flag FIRST (lib/guard) — even
                # when its own file write also fails (same full disk), this
                # process stops opening exposure on a book missing a fill
                try:
                    guard.trip_halt(
                        f"orders.jsonl write failed ({e}) — the ledger just missed "
                        f"a real fill; verify positions before resuming", "portfolio")
                finally:
                    _notify_best_effort(
                        "🚨 成交紀錄寫入失敗,帳本可能漏了一筆成交——已自動暫停"
                        "下單,請先核對「交易所實際部位」再啟動。")
        except Exception as e2:
            logging.error(f"orders.jsonl fail-loud halt itself failed: {e2}")
        if strict:
            # a parked order's fill (book_unconfirmed): the park row is its only other record —
            # the caller keeps it parked instead of releasing it into a book that never got it
            raise
        _note_unwritten_fill(order)


def _append_line(path, line):
    """`line` in whole, on a line of its own, or not at all. A tail without its newline (a process killed or the power
    cut in the middle of a write) is ended first: the next fill glued to it reads as neither. A write that fails halfway
    (disk full) is taken back; raises."""
    with open(path, 'a+b', buffering=0) as f:
        size = f.seek(0, os.SEEK_END)
        data = (line + '\n').encode('utf-8')
        if size:
            f.seek(size - 1)
            if f.read(1) != b'\n':
                data = b'\n' + data
        try:
            while data:
                data = data[f.write(data):]
        except OSError:
            try:
                f.truncate(size)
            except OSError:
                pass  # the half line stays: _check_order_log
            raise


class _NonFiniteLeg(ValueError):
    pass


_LEG_NUMBERS = ('signed_diff', 'signed_qty', 'fill_price', 'executed_qty', 'netted_qty')


def _non_finite_leg_fields(order):
    """The leg fields of `order` that are there and not a finite number: replayed, a NaN reads the
    whole symbol as flat (spec reconciler-bad-files §2.2)."""
    return sorted({f for leg in (order or {}).get('legs') or [] if isinstance(leg, dict)
                   for f in _LEG_NUMBERS if leg.get(f) is not None and _num(leg[f]) is None})


_ORDERS_LOG_LOCK_PATH = 'state/orders_log.lock'
_ORDERS_LOG_LOCK_WAIT_S = 30


@contextmanager
def _file_lock(path, wait_s):
    """A lock across processes (flock / msvcrt). Not re-entrant. Raises TimeoutError past `wait_s`."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fh = open(path, 'a+')
    try:
        deadline = time.monotonic() + wait_s
        while True:
            try:
                if _fcntl is not None:
                    _fcntl.flock(fh, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                elif _msvcrt is not None:
                    fh.seek(0)
                    _msvcrt.locking(fh.fileno(), _msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"{path} held by another process past {wait_s}s")
                time.sleep(0.01)
        yield
    finally:
        fh.close()  # closing drops the lock


def _orders_log_lock():
    """One reconciler per exchange account appends to the one orders.jsonl: each line goes in whole,
    under this lock across processes (a long row is more than one write)."""
    return _file_lock(_ORDERS_LOG_LOCK_PATH, _ORDERS_LOG_LOCK_WAIT_S)


def _notify_best_effort(msg):
    """Telegram if paired, else log — never raises (network needs no disk,
    so this can still reach the user when every file write is failing)."""
    try:
        from lib.notify import make_sender
        make_sender()(msg)
    except Exception as e:
        logging.error(f"[notify-unavailable] ({e}) {msg}")


RECONCILE_CAPS = ('contract_override', 'rollover_halt_freeze', 'halt_freeze', 'first_signal_wait')


def _write_reconcile_snapshot(target, actual, orders, ledger=None, gates=None, read_only=False,
                              own_only=False, needs_baseline=None, baseline_pending=None,
                              rollovers=None, market_closed=None, unreadable_unplaced=None):
    """Record what this reconcile actually saw, for anything that needs to show
    live positions without querying the exchange itself.

    Targets are cheap to recompute anywhere (aggregate_portfolio is pure local
    arithmetic); exchange positions are not — they need the user's keys and a
    round-trip. So this is the only place `actual` is ever observed, and without
    persisting it the workspace could only ever show half the picture.

    `ledger` (self_ledger.ledger_positions() output, or None when the feature is
    off) is recorded alongside `actual` so a future workspace view can show
    "bot's own book" vs "exchange's real position" side by side instead of only
    ever seeing whichever one reconcile() happened to diff against.

    `gates` (compute_diff's out-param, {symbol: {usd, diff, entry_usd,
    reduce_usd, close_usd[, side]}}) is the only way the workspace can explain the silent
    case: target 100 / actual 78 / diff 22 with no order and no error, because
    22 is under that instrument's ENTRY gate (or, with side "reduce", an
    over-target under half a lot). `usd` is the side this round actually used;
    the two per-side values are for a reader whose live diff has since crossed
    zero. The numbers are not recomputable off-machine — they are the venue's
    own minimum / lot valued at mark, read with the user's keys.

    Best-effort: a failure here must never stop a reconcile that already placed
    orders.
    """
    try:
        os.makedirs(os.path.dirname(_LAST_RECONCILE_PATH), exist_ok=True)
        doc = {
            'ts':     datetime.utcnow().isoformat(),
            'target': target,
            'actual': actual,
            'orders': orders,
            # what the RUNNING code honours (runtime portfolio_reporter.can_switch_contract):
            # the lib on disk says nothing about a reconciler that has not restarted yet
            'caps':   list(RECONCILE_CAPS),
        }
        if ledger is not None:
            doc['ledger'] = ledger
        if gates is not None:
            doc['gates'] = gates
        if read_only:
            # The RUNNING reconciler's own word that it is the never-configured
            # read-only version (the flag alone lives in the workspace lib, the
            # report in the runtime — two update channels: a file on disk says
            # nothing about the code the live process loaded).
            doc['read_only'] = True
        if own_only:
            # same reason as read_only: the running code's own word that it
            # never touches a position outside its book (the runtime reports it)
            doc['own_only'] = True
        if needs_baseline is not None:
            doc['needs_baseline'] = needs_baseline
        if baseline_pending:
            doc['baseline_pending'] = baseline_pending
        if rollovers:
            doc['rollovers'] = rollovers
        if market_closed:
            doc['market_closed'] = market_closed
        if unreadable_unplaced:
            # members whose keys could not be told (no snapshot to tell them): this snapshot is no
            # source for them either (_unreadable_members)
            doc['unreadable_unplaced'] = unreadable_unplaced
        with open(_LAST_RECONCILE_PATH, 'w') as f:
            json.dump(doc, f, indent=2)
    except Exception as e:
        logging.warning(f'failed to write manager/last_reconcile.json: {e}')


def _reject_front(error):
    """An order lib's [order_reject:<kind>] token goes first, even when a caller wrapped the
    message ("close_symbol: {e}") — the 200-char cut must not take it (lib/reject_token)."""
    try:
        from lib import reject_token
    except ImportError:  # half-updated workspace: record as before
        return str(error)
    return reject_token.to_front(error)


# A rejection that will not clear by itself (paper cash short, margin, min size) comes back
# every round: one notice per symbol, leg (entry / reduce) and reason per cooldown (paper e2e
# 10-18: five "Order failed" in 2m16s). The numbers in the text move with the mark, so they
# are not the reason. A repeat inside the cooldown does not add an order_errors.json row: it
# bumps the row it repeats (last_at, count), leaving ts and the text alone — the platform turns
# every new row into a P1 (api openclaw/agent_overview._error_events keys on ts + text), and
# the pages read the newest row per symbol as "failing now".
ORDER_ERROR_NOTIFY_COOLDOWN_S = 3600
_order_error_notified = {}  # (symbol, leg) -> (reason, notified_at); process-level, like the reconciler's own


def _order_error_reason(error):
    return re.sub(r'\d[\d.,]*', '#', _reject_plain(error))


def _order_error_fresh(symbol, error, leg='entry', now=None):
    """True = notify this failure; a repeat of the same symbol + leg + reason inside the cooldown
    is False. An exit failing for the text an entry already failed with is still news."""
    now = time.time() if now is None else now
    reason = _order_error_reason(error)
    hit = _order_error_notified.get((symbol, leg))
    if hit and hit[0] == reason and now - hit[1] < ORDER_ERROR_NOTIFY_COOLDOWN_S:
        return False
    _order_error_notified[(symbol, leg)] = (reason, now)
    return True


# A venue rejection in reconcile()'s send (Wei 11-20, batch 2: 335 rows and 21 mails from one
# OKX user in 11 hours), per exchange + symbol + leg + reason — the cooldown above stays for the
# other callers (protective orders, 統一's shut market):
# - an entry leg is not sent again before 5 min, 15 min, 1 h, then every 6 h; a reduce / close
#   leg is sent every round (an exit that cannot get out is worse than the noise);
# - a reason without an [order_reject:<kind>] token gets 3 sends a round apart before that;
# - an exception with a true `no_backoff` (something the user puts right at the venue) waits
#   REJECT_STEADY_WAIT_S from its first time on and never longer: under the 5-min heartbeat, so the
#   leg goes out within a heartbeat of the user's change, and rounds in between ask the venue nothing;
# - the user is told once a key has failed 3 times in a row (not the first time: a one-off refusal
#   is noise), once more 24 h after that (how long, how many times), then not until the reason
#   changes or the leg goes through; a key quiet for 24 h is forgotten and counts from zero again.
#   An entry leg counts per reason. A reduce / close leg counts every failure whatever the reason
#   (two reasons taking turns must not keep an exit that cannot get out under 3) and is told once
#   per reason it has not been told yet. Rows written before the notice carry `silent`.
# - order_errors.json keeps 5 rows: at most 5 notices per 5 minutes, the rest wait for their next
#   failure, so a told row is never pushed out before the reporter has read it.
# Saving the order settings, 啟動下單 (a round under HALT), a new key or exchange, a turned or
# unneeded leg, a new reason and a fill end the wait. Kept in a file so a restarted reconciler
# goes on where it was; a broken or unreadable file, or an entry with a value that cannot be,
# holds nothing back — and nothing here may stop the round.
REJECT_BACKOFF_PATH = p('state/execution/reject_backoff.json')
REJECT_BACKOFF_STEPS_S = (300, 900, 3600, 21600)
REJECT_STEADY_WAIT_S = 240
REJECT_UNTAGGED_FREE = 3
REJECT_REMIND_AFTER_S = 86400
REJECT_NOTIFY_AFTER = 3
REJECT_NOTIFY_ROWS = 5           # the rows order_errors.json keeps
REJECT_NOTIFY_WINDOW_S = 300
_REJECT_NO_BACKOFF = ('key_permission', 'market_closed')  # a rejected key HALTs; market_closed is a close-all's
_reject_mem = {}  # this process's last state: notices keep to it while the file cannot be read


def _backoff_clock():
    return time.time()


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return f if math.isfinite(f) else None


def _reject_backoff_fingerprint():
    """Saving the order settings rewrites the config and its UI mirror; a bind rewrites .env."""
    out = []
    for p in ('manager/portfolio_config.json', _UI_MIRROR_PATH, '.env'):
        try:
            out.append(os.stat(p).st_mtime_ns)
        except OSError:
            out.append(None)
    return out


def _load_reject_backoff():
    """(readable, doc). Missing → empty; broken → set aside as .corrupt, empty; unreadable →
    this process's last copy, with nothing held back and nothing written over."""
    try:
        doc = load_json(REJECT_BACKOFF_PATH)
    except FileNotFoundError:
        return True, {}
    except ValueError:
        doc = None
    except OSError as e:
        logging.warning(f'{REJECT_BACKOFF_PATH} unreadable ({type(e).__name__}): no leg held back')
        return False, json.loads(json.dumps(_reject_mem))
    if isinstance(doc, dict) and isinstance(doc.get('legs'), dict):
        return True, doc
    try:
        atomic_replace(REJECT_BACKOFF_PATH, REJECT_BACKOFF_PATH + '.corrupt')
    except OSError:
        pass
    return True, {}


def _reject_entry_sane(e, now):
    """A hand-edited file, an old backup or a clock that jumped can hold anything."""
    if not isinstance(e, dict) or not isinstance(e.get('reason'), str):
        return False
    first, last, count = _num(e.get('first_at')), _num(e.get('last_at')), _num(e.get('count'))
    if first is None or last is None or count is None or not 0 <= first <= last <= now + 60 \
            or not 0 <= count < 1e9:
        return False
    for f, top in (('next_retry_at', now + REJECT_BACKOFF_STEPS_S[-1] + 60), ('notified_at', now + 60),
                   ('streak', 1e9)):
        if f in e and not (_num(e[f]) is not None and 0 <= _num(e[f]) <= top):
            return False
    if 'sign' in e and e['sign'] not in (1, -1):
        return False
    told = e.get('told', [])
    return isinstance(told, list) and all(isinstance(t, str) for t in told)


def _book_rejection(backoff, symbol, exchange, e, signed_diff, reduce_only, names, went=None):
    """Count one rejection, write its row; the notice to send ((key, default, kwargs)), or None. exchange = the route it
    is counted under; went = the venue it was really sent to (order_venue), for the row."""
    leg = 'reduce' if reduce_only else 'entry'
    notice, seen = backoff.fail(exchange, symbol, leg, e, 1 if signed_diff > 0 else -1, backoff=not reduce_only)
    extra = {'strategies': names} if names else {}
    hours = int((seen['last_at'] - seen['first_at']) // 3600)
    if notice:
        extra.update(count=seen['count'],
                     since=datetime.utcfromtimestamp(seen['first_at']).isoformat(),
                     **({'reminder': True} if notice == 'reminder' else {}))
    if not reduce_only:
        extra['next_retry_at'] = seen.get('next_retry_at')
    extra['_reject_leg'] = leg
    _record_order_error(symbol, went or exchange, e, extra=extra, repeat=notice is None)
    if notice == 'first':
        logging.error(f"order error {symbol}: {e}")
        return ('order_error', '⚠️ Order failed {symbol}: {error}', {'symbol': symbol, 'error': _reject_plain(e)})
    if notice == 'reminder':
        logging.error(f"order error {symbol}: still failing after {hours}h, {seen['count']} times: {e}")
        return ('order_error_reminder', '⚠️ Order still failing {symbol} ({hours}h, {count} times): {error}',
                {'symbol': symbol, 'error': _reject_plain(e), 'hours': hours, 'count': seen['count']})
    if seen.get('notified_at') is None:
        logging.warning(f"order error {symbol}: {e} — {seen['count']} in a row, told at {REJECT_NOTIFY_AFTER}")
    else:
        logging.debug(f"order error {symbol}: same reason again, already notified")
    return None


class _RejectBackoff:
    """One reconcile round's view of REJECT_BACKOFF_PATH. Every method swallows its own errors:
    whatever is wrong with the file, the round goes on and the leg is sent."""

    def __init__(self, halted):
        global _reject_mem
        self.now = _backoff_clock()
        self.seen = set()
        self.ok, self.legs, self.told, self.fp, self.dirty = False, {}, [], None, False
        try:
            self.ok, doc = _load_reject_backoff()
            legs = doc.get('legs') if isinstance(doc.get('legs'), dict) else {}
            self.legs = {k: e for k, e in legs.items() if isinstance(k, str) and _reject_entry_sane(e, self.now)}
            told = doc.get('told') if isinstance(doc.get('told'), list) else []
            self.told = [t for t in (_num(x) for x in told) if t is not None and 0 <= self.now - t < REJECT_NOTIFY_WINDOW_S]
            self.fp = _reject_backoff_fingerprint()
            self.dirty = doc.get('fp') != self.fp or len(self.legs) != len(legs)
            if len(self.legs) != len(legs):
                logging.warning(f'{REJECT_BACKOFF_PATH}: {len(legs) - len(self.legs)} unusable entries dropped')
            if halted or self.dirty:
                for e in self.legs.values():
                    self._release(e)
        except Exception as e:  # noqa: BLE001 — never stops a round
            logging.warning(f'{REJECT_BACKOFF_PATH}: {type(e).__name__}: {e} — no leg held back')
            self.ok, self.legs, self.told = False, {}, []
        _reject_mem = {'fp': self.fp, 'legs': self.legs, 'told': self.told}

    @staticmethod
    def _key(exchange, symbol, leg):
        return f'{exchange or ""}|{symbol}|{leg}'

    def _release(self, e):
        if isinstance(e, dict):
            for f in ('streak', 'next_retry_at', 'sign'):
                if e.pop(f, None) is not None:
                    self.dirty = True

    def hold(self, exchange, symbol, sign):
        """Seconds this entry leg still waits, else None."""
        try:
            k = self._key(exchange, symbol, 'entry')
            self.seen.add(k)
            e = self.legs.get(k)
            at = _num(e.get('next_retry_at')) if self.ok and isinstance(e, dict) else None
            if at is None:
                return None
            if e.get('sign') != sign:
                self._release(e)
                return None
            return at - self.now if self.now < at else None
        except Exception as e:  # noqa: BLE001
            logging.warning(f'reject backoff hold {symbol}: {type(e).__name__}: {e} — sent')
            return None

    def _may_tell(self):
        """At most REJECT_NOTIFY_ROWS notices per window: a told row must stay in the 5 kept rows
        until the reporter has read it. The rest are told at their next failure."""
        if len(self.told) >= REJECT_NOTIFY_ROWS:
            return False
        self.told.append(self.now)
        return True

    def fail(self, exchange, symbol, leg, error, sign, backoff):
        """Count a rejection → (notice, entry); notice is 'first', 'reminder' or None."""
        try:
            return self._fail(exchange, symbol, leg, error, sign, backoff)
        except Exception as e:  # noqa: BLE001
            logging.warning(f'reject backoff fail {symbol}: {type(e).__name__}: {e}')
            self.legs.pop(self._key(exchange, symbol, leg), None)
            return None, {'count': 1, 'first_at': self.now, 'last_at': self.now}

    def _fail(self, exchange, symbol, leg, error, sign, backoff):
        k = self._key(exchange, symbol, leg)
        self.seen.add(k)
        reason = _order_error_reason(error)
        e = self.legs.get(k)
        stale = not isinstance(e, dict) or self.now - e['last_at'] >= REJECT_REMIND_AFTER_S
        if stale or (leg == 'entry' and e.get('reason') != reason):
            e = self.legs[k] = {'reason': reason, 'first_at': self.now, 'count': 0}
        e['reason'] = reason
        e['count'] = int(e['count']) + 1
        e['last_at'] = self.now
        notice = None
        told = e.setdefault('told', [])
        if e['count'] >= REJECT_NOTIFY_AFTER and reason not in told:
            if self._may_tell():
                told[:] = (told + [reason])[-10:]
                e['notified_at'] = self.now
                e.pop('reminded', None)
                notice = 'first'
        elif (e.get('notified_at') is not None and not e.get('reminded')
                and self.now - e['notified_at'] >= REJECT_REMIND_AFTER_S and self._may_tell()):
            e['reminded'] = True
            notice = 'reminder'
        token = re.match(r'\[order_reject:([a-z_]+)\]', _reject_front(error))
        if backoff and getattr(error, 'no_backoff', None) is True:
            e['sign'], e['next_retry_at'] = sign, int(self.now + REJECT_STEADY_WAIT_S)
        elif backoff and not (token and token.group(1) in _REJECT_NO_BACKOFF):
            e['streak'] = int(e.get('streak') or 0) + 1
            e['sign'] = sign
            step = e['streak'] - (0 if token else REJECT_UNTAGGED_FREE - 1)
            if step >= 1:
                e['next_retry_at'] = int(self.now + REJECT_BACKOFF_STEPS_S[min(step, len(REJECT_BACKOFF_STEPS_S)) - 1])
        self.dirty = True
        self.save()
        return notice, e

    def held(self, reason):
        """Entries AND exits are held for `reason` this round: told at once, not at the third time as a refused
        order, then every 24 h while it lasts. → (notice, entry) as fail()."""
        k = self._key('*', '*', 'held')
        try:
            self.seen.add(k)
            e = self.legs.get(k)
            if not isinstance(e, dict) or e.get('reason') != reason or e.get('notified_at') is None:
                e = self.legs[k] = {'reason': reason, 'first_at': self.now, 'count': 0, 'notified_at': self.now}
                notice = 'first'
            else:
                notice = 'reminder' if self.now - e['notified_at'] >= REJECT_REMIND_AFTER_S else None
                if notice:
                    e['notified_at'] = self.now
            e['count'] = int(e['count']) + 1
            e['last_at'] = self.now
            self.dirty = True
            self.save()
            return notice, e
        except Exception as e:  # noqa: BLE001
            logging.warning(f'reject backoff held: {type(e).__name__}: {e}')
            self.legs.pop(k, None)
            return 'first', {'count': 1, 'first_at': self.now, 'last_at': self.now}

    def went_through(self, exchange, symbol, leg):
        try:
            k = self._key(exchange, symbol, leg)
            self.seen.add(k)
            if self.legs.pop(k, None) is not None:
                self.dirty = True
                self.save()
        except Exception as e:  # noqa: BLE001
            logging.warning(f'reject backoff went_through {symbol}: {type(e).__name__}: {e}')

    def finish(self):
        """End of the round: a leg not asked for this round waits no more; a key quiet a day goes."""
        try:
            for k, e in list(self.legs.items()):
                if self.now - e['last_at'] >= REJECT_REMIND_AFTER_S:
                    del self.legs[k]
                    self.dirty = True
                elif k not in self.seen:
                    self._release(e)
            self.save()
        except Exception as e:  # noqa: BLE001
            logging.warning(f'reject backoff finish: {type(e).__name__}: {e}')

    def save(self):
        if not (self.ok and self.dirty):
            return
        try:
            os.makedirs(os.path.dirname(REJECT_BACKOFF_PATH), exist_ok=True)
            tmp = f'{REJECT_BACKOFF_PATH}.{os.getpid()}.tmp'
            with open(tmp, 'w') as f:
                json.dump({'fp': self.fp, 'legs': self.legs, 'told': self.told}, f, indent=1)
            atomic_replace(tmp, REJECT_BACKOFF_PATH)
            self.dirty = False
        except (OSError, TypeError, ValueError) as e:
            logging.warning(f'{REJECT_BACKOFF_PATH} not written: {e}')


# (symbol, exchange, error or None = it filled, signed_diff, reduce_only, contributors): how TWAP
# executions ended, counted by the next round — REJECT_BACKOFF_PATH has one writer, the round
_async_results = []


def queue_async_result(symbol, exchange, error, signed_diff, reduce_only, contributors=None):
    _async_results.append((symbol, exchange, error, signed_diff, reduce_only, contributors))


def _count_async_results(backoff):
    """Count what _async_results holds; the notices to send."""
    out = []
    while _async_results:
        symbol, exchange, error, signed_diff, reduce_only, contributors = _async_results.pop(0)
        try:
            if error is None:
                backoff.went_through(exchange, symbol, 'reduce' if reduce_only else 'entry')
                continue
            out.append(_book_rejection(backoff, symbol, exchange, error, signed_diff, reduce_only,
                                       _strategy_names(contributors)))
        except Exception as e:  # noqa: BLE001 — never stops a round
            logging.warning(f'[reconcile] {symbol}: async result not counted ({type(e).__name__}: {e})')
    return [n for n in out if n]


def _reject_plain(error):
    """The message without its [order_reject:<kind>] token — for notices read by people (TG, desktop)."""
    try:
        from lib import reject_token
    except ImportError:
        return str(error)
    return reject_token.plain(error)


def order_venue(exchange, error=None):
    """The venue an order really went to, for what is written about it: `exchange` is the strategy's route, and one a
    rebind left behind is sent to the venue bound now (lib/venue_wiring.auto_place_order). A real order's row must not
    say `paper`: the platform and the pages tell those with less urgency. None = `paper`, and it cannot be told."""
    try:
        seen = getattr(error, 'venue', None)
        if isinstance(seen, str) and seen:
            return seen
        # as routed: none, an added account's id, a TW broker, a venue the user wired (no official lib)
        if not isinstance(exchange, str) or not exchange or venue_of(exchange) != exchange \
                or venue_traits.has(venue_of(exchange), 'hand_wired') \
                or not os.path.isfile(f'lib/order_{venue_of(exchange)}.py'):
            return exchange
        from lib.venue_wiring import detect_venue, hand_wired_venue, official_venues, read_env
        env = read_env()
        return exchange if exchange in official_venues(env) else detect_venue(env) or hand_wired_venue() or exchange
    except Exception as e:   # never in the way of the park
        logging.warning(f"[reconcile] the venue bound here cannot be told ({type(e).__name__}): route {exchange}")
        return None if exchange == 'paper' else exchange


def _record_order_error(symbol, exchange, error, extra=None, repeat=False):
    """Last few order failures, for the workspace page — a reconciler that
    fails silently in a tmux log is indistinguishable from one that never
    tried (measured UX complaint). Best-effort; keeps the newest 5.
    No lock on the file, on purpose: two processes writing in the same instant can lose one row of a notice, never an
    order or the book; a rejection comes back next round, and a machine-wide close writes its missing rows at the end.
    `extra` adds fields (e.g. kind/symbols for the platform to route on). True once the row is in the file.
    repeat=True (a throttled repeat, _order_error_fresh): the newest row of this
    symbol + exchange + reason gets last_at and count instead of a new row; none (pushed out of
    the 5) → a new row marked `silent`: the platform sends nothing for it. extra['next_retry_at'] (an entry leg's
    _RejectBackoff) is set on the row either way; None takes it off."""
    try:
        path = 'manager/order_errors.json'
        rows = _order_errors_for_update(path)
        if rows is None:
            return
        if exchange == 'paper' and not _tw_stock(split_key(symbol)[0]):   # every writer's row (lib/execute's too)
            exchange = order_venue(exchange, error)
        extra = dict(extra or {})
        own = extra.pop('_reject_leg', None)   # 'entry' / 'reduce': reconcile's rejection row, stored as `leg`
        # an exchange account's process (BLAVE_ACCOUNT) stamps its id, as orders.jsonl does: the file is
        # every account's, and two accounts of one exchange are told apart by it (none = the legacy one)
        account = os.environ.get('BLAVE_ACCOUNT') or None
        if isinstance(exchange, str) and account and venue_of(exchange) != exchange:
            exchange = venue_of(exchange)
        now = datetime.utcnow().isoformat()
        text = _reject_front(error)[:200]
        same = [r for r in rows if isinstance(r, dict) and r.get('symbol') == symbol
                and r.get('exchange') == exchange and r.get('account') == account
                and _order_error_reason(r.get('error', '')) == _order_error_reason(text)] if repeat else []
        if same:
            row = same[-1]
            row['last_at'] = now
            row['count'] = int(row.get('count') or 1) + 1
        else:
            row = {**(extra or {}), 'ts': now, 'symbol': symbol, 'exchange': exchange, 'error': text}
            if account:
                row['account'] = account
            if own:
                row['leg'] = own
            if repeat:
                row['silent'] = True
            rows.append(row)
        if 'next_retry_at' in (extra or {}):
            row.pop('next_retry_at', None)
            if extra['next_retry_at'] is not None:
                row['next_retry_at'] = int(extra['next_retry_at'])
        _keep_order_error_rows(rows, row)
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w') as f:
            json.dump(rows, f, indent=2)
        atomic_replace(tmp, path)
        return True
    except Exception as e:
        logging.warning(f'failed to record order error: {e}')


ORDER_ERROR_ROWS = 5   # per budget: reconcile's rejection rows, and every other row


def _keep_order_error_rows(rows, row=None):
    """Two budgets of ORDER_ERROR_ROWS, so a rejection that comes back every round never pushes
    out a parked, close-all or any other row, nor the other way round. Rejection rows (`leg`, no
    kind — reconcile's send): a silent one goes first, then the oldest, but not a notice row
    (`since`) inside REJECT_NOTIFY_WINDOW_S while another can go — _RejectBackoff caps those at
    ORDER_ERROR_ROWS per window, so the reporter reads each. Every other row: the oldest goes, but a close_seen_filled
    (said once per order, never again) not inside that window while another can.
    `row`, just written, goes last in its budget."""
    fresh = (datetime.utcnow() - timedelta(seconds=REJECT_NOTIFY_WINDOW_S)).isoformat()
    rej = lambda r: isinstance(r, dict) and r.get('leg') in ('entry', 'reduce') and not r.get('kind')  # noqa: E731
    told = lambda r: r.get('since') is not None and not r.get('silent') and str(r.get('ts') or '') >= fresh  # noqa: E731
    once = lambda r: isinstance(r, dict) and r.get('kind') == KIND_SEEN_FILLED and not r.get('silent') and str(r.get('ts') or '') >= fresh  # noqa: E731
    for mine in (True, False):
        while True:
            idx = [i for i, r in enumerate(rows) if rej(r) == mine]
            if len(idx) <= ORDER_ERROR_ROWS:
                break
            others = [i for i in idx if rows[i] is not row]
            if mine:
                pool = [i for i in others if not told(rows[i])]
                drop = ([i for i in pool if rows[i].get('silent') is True] or pool
                        or [i for i in idx if rows[i] is row and not told(row)] or others)
            else:
                drop = [i for i in others if not once(rows[i])] or others
            del rows[drop[0]]
    return rows


def _order_errors_for_update(path):
    """The rows to append to; None = there but unreadable, write nothing (the platform diffs
    this file for its P1 notice). Not JSON / not a list: set aside as <path>.corrupt, start
    over — skipping would silence every later failure."""
    _keep_in_preview('an order notice')
    try:
        rows = load_json(path)
    except FileNotFoundError:
        return []
    except ValueError:
        rows = None
    except OSError as e:
        logging.warning(f'order error not recorded: {path} unreadable ({type(e).__name__})')
        return None
    if isinstance(rows, list):
        return rows
    atomic_replace(path, path + '.corrupt')
    return []


def _strategy_names(contributors, cap=10):
    """The strategies behind a netted order — their file names, for the order notices."""
    names = [c.get('strategy') for c in contributors or [] if isinstance(c, dict)]
    return list(dict.fromkeys(n for n in names if isinstance(n, str) and n))[:cap]


# designer 028-money-strings §11.4: (one strategy, several) per language and reach. An order_errors row prints as is
# only while it does not start with an [order_reject:…] token or "close-all:" (api notify, desktop, web)
_ROUTE_HELD = {
    ('zh', False): ('{names}的單都先不送，平倉與停損也不送：交易所設定壞了，分不出要送去哪一家。同標的的其他策略也一樣。'
                    '要平倉，到交易所或券商 app 看過委託再平。再請 agent 處理。',) * 2,
    ('zh', True): ('什麼單都先不送，平倉與停損也不送：{names}的交易所設定壞了，分不出要送去哪一家。'
                   '要平倉，到交易所或券商 app 看過委託再平。再請 agent 處理。',) * 2,
    ('cn', False): ('{names}的单都先不送，平仓与止损也不送：交易所设置坏了，分不出要送去哪一家。同标的的其他策略也一样。'
                    '要平仓，到交易所或券商 app 看过委托再平。再请 agent 处理。',) * 2,
    ('cn', True): ('什么单都先不送，平仓与止损也不送：{names}的交易所设置坏了，分不出要送去哪一家。'
                   '要平仓，到交易所或券商 app 看过委托再平。再请 agent 处理。',) * 2,
    ('en', False): tuple('No orders for {names} or others on the same symbol, stops included: ' + x + ' broken. To close, check '
                         'orders in your exchange or broker app first. Then ask your agent.'
                         for x in ('its exchange setting is', 'their exchange settings are')),
    ('en', True): tuple('No orders are going out, stops included: the exchange ' + x + ' broken. To close, check '
                        'orders in your exchange or broker app first. Then ask your agent.'
                        for x in ('setting for {names} is', 'settings for {names} are')),
}


def _route_held_words(codes, everything):
    """The sentence for strategies whose exchange setting cannot be told: display names, two (English: one) and
    the count when there are more; too long for the row's 200 characters = one name fewer, then a cut name, never the end of the sentence."""
    try:
        from lib.strategy_names import label
    except ImportError:
        label = str
    lang, names = _machine_lang(), [label(c) for c in codes]
    text = _ROUTE_HELD[lang, everything][len(names) > 1]
    left, right = '「」' if lang == 'zh' else '“”'

    def said(shown):
        quoted, more = [f'{left}{n}{right}' for n in shown], len(names) - len(shown)
        if lang == 'en':
            return f"{', '.join(quoted)} and {more} more" if more else ' and '.join(quoted)
        return '、'.join(quoted) + (f"等 {len(names)} 支" if more else '')
    first = names[:1] if lang == 'en' and len(names) > 2 else names[:2]
    options = [first, names[:1]] + [[names[0][:n] + '…'] for n in range(len(names[0]) - 1, 0, -1)]
    return next((t for t in (text.replace('{names}', said(o)) for o in options) if len(t) <= 200), text)


def _outcome_unknown(error):
    return _unconfirmed is not None and isinstance(error, _unconfirmed.OrderOutcomeUnknown)


def _machine_lang():
    """The machine's reply language (state/reply_lang, runtime strategy_reporter's file): 'zh'
    (also unset, custom or unreadable), 'cn' (Simplified), or 'en' for any other set code."""
    try:
        with open('state/reply_lang', 'rb') as f:
            raw = f.read(200)
        text = raw.decode('utf-16' if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig')
        code = text.strip().splitlines()[0].strip().lower() if text.strip() else ''
    except (OSError, UnicodeDecodeError, IndexError):
        return 'zh'
    return 'cn' if code == 'cn' else 'en' if code in ('en', 'es', 'pt', 'vi', 'ja') else 'zh'


# the platform's words (api notify order_unconfirmed); never that closes still run: the parked order may be a close
_UNCONFIRMED_TG = {
    'zh': ('🚨 下單結果不明：{strategy}{symbol}（{exchange}）。這筆單可能已經成交。'
           '查到結果前，這個標的暫停開倉，這筆也不重送。請先到交易所核對部位，不要手動補單。'),
    'cn': ('🚨 下单结果不明：{strategy}{symbol}（{exchange}）。这笔单可能已经成交。'
           '查到结果前，这个标的暂停开仓，这笔也不重送。请先到交易所核对部位，不要手动补单。'),
    'en': ("🚨 Order outcome unknown — {symbol} on {exchange}{strategy_en}. This order may have filled. "
            "Until the result is found, new entries on this symbol are paused and this order won't be "
            "resent. Check your position on the exchange and don't place it again yourself."),
}


def _strategy_phrase_en(names):
    if not names:
        return ''
    if len(names) == 1:
        return f", strategy {names[0]}"
    if len(names) == 2:
        return f", strategies {names[0]}, {names[1]}"
    return f", {names[0]} and {len(names) - 1} more strategies"


def _strategy_phrase(names):
    """canon §3 (下單失敗列):策略 A／策略 A、B／A 等 N 支策略, followed by 的; '' without names."""
    if not names:
        return ''
    if len(names) == 1:
        return f"策略 {names[0]} 的 "
    if len(names) == 2:
        return f"策略 {names[0]}、{names[1]} 的 "
    return f"{names[0]} 等 {len(names)} 支策略的 "


# HALT reason prefix for an unknown outcome Blave cannot track: the pages and api notify read
# it (and the symbol after it) to say it in words — the English rest never reaches the user
UNPARKED_TAG = '[order_unconfirmed_unparked]'
# orders whose park entry could not be written (a full disk): retried every round, their
# symbols held in this process meanwhile — 啟動下單 on the same live process cannot resend
# them; a restart forgets them (canon notifications §3: what a full disk still risks)
_park_retry = []
PARK_BUSY_ERROR_S = 600
_park_busy = {"since": None, "told": False}   # this process: since when the park lock has been another's
PARKS_SPOT = True  # an error marked `spot` is looked up on the spot side (venue_wiring._spot_unknown)


def park_or_halt(symbol, exchange, error, signed_diff, reduce_only, asset_spec=None,
                 contributors=None, sign=None, limit=False, book_cap=None, book_cap_cost=None):
    """An order whose outcome is unknown (lib/unconfirmed.OrderOutcomeUnknown). Never reported
    as a rejection — that would let the next round send it again.
    - It carries the ids to look it up: parked; its symbol takes no entries until it is known.
    - It does not (no ids, or a venue / order type with no lookup): parked as manual — the
      symbol is held across 啟動下單 and resolve() can book it — and the whole machine HALTs
      (Wei 10-27: decision 2 A), since nothing will ever settle it by itself.
    - The park file cannot be written (a full disk): HALT; kept in memory and re-parked as
      soon as the file can be written.
    Returns 'parked' or 'halted'."""
    exchange = order_venue(exchange, error)
    names = _strategy_names(contributors)
    manual = not error.parkable()
    pid = None
    args = (symbol, error, signed_diff, reduce_only, asset_spec, contributors)
    kw = {'netted_room': getattr(error, 'netted_room', 0.0),
          'netted_exit': getattr(error, 'netted_exit', False), 'manual': manual,
          'venue': exchange, 'sign': sign,
          'now': time.time()}   # _retry_parks keeps it: parked after a close-all zeroed the book, it is not booked again
    if limit or getattr(error, 'spot', False):  # spot: looked up where it was sent (venue_wiring._spot_unknown)
        kw['limit'] = True
    if book_cap is not None:
        kw['book_cap'] = book_cap
    if book_cap_cost is not None:
        kw['book_cap_cost'] = book_cap_cost
    try:
        pid = _unconfirmed.park(*args, **kw)
    except Exception as e:
        logging.error(f"[reconcile] {symbol}: could not park the unconfirmed order ({e}) — HALT")
        _park_retry.append((args, kw, exchange, names))
    if pid:
        # a manual park gets its row too (designer v034 UX P2-4): the position line and the
        # release have something to show after 啟動下單; the platform sends no event for its
        # first row — the HALT below is the P1 — and the pages do not list it until released
        _record_order_error(symbol, exchange, error,
                            extra={'kind': 'order_unconfirmed', 'strategies': names, 'park_id': pid,
                                   **({'manual': True} if manual else {})})
    if pid and not manual:
        return 'parked'
    reason = (f"{UNPARKED_TAG} {symbol}: an order's outcome is unknown and Blave cannot track it "
              f"({str(error)[:60]}) — check the position, tell the agent what filled")
    try:
        guard.trip_halt(reason[:200], 'reconciler', unconfirmed={'symbol': symbol, 'park_id': pid})
    except Exception as e:  # the in-memory flag is set first (lib/guard)
        logging.error(f"[reconcile] HALT for the unparked order did not persist: {e}")
    return 'halted'


def _fill_qty_unknown(placed):
    """An order reply that says how much filled with something that is not a number: an
    OrderOutcomeUnknown with no ids to look it up by (park_or_halt parks it as manual + HALT), else
    None. Without lib/unconfirmed (half-updated workspace): HALT here, and a plain error."""
    if not isinstance(placed, dict):
        return None
    bad = [f for f in ('executed_qty', 'book_qty', 'netted_qty')
           if placed.get(f) is not None and _num(placed[f]) is None]
    if not bad:
        return None
    msg = f"the fill's {', '.join(bad)} is not a number ({', '.join(repr(placed[f]) for f in bad)})"
    if _unconfirmed is None:
        guard.trip_halt(f"{msg} — check the position, tell the agent what filled"[:200], 'reconciler')
        return RuntimeError(msg)
    return _unconfirmed.OrderOutcomeUnknown(msg)


def _retry_parks():
    """Re-park what a full disk refused; the keys still waiting are held like parked ones."""
    left = []
    for args, kw, exchange, names in _park_retry:
        try:
            _unconfirmed.park(*args, **kw)
        except Exception:
            left.append((args, kw, exchange, names))
    _park_retry[:] = left
    return {a[0] for a, _, _, _ in left}


def _this_accounts(row):
    """Is this row of a file every exchange account writes (order_errors.json, orders.jsonl) this
    process's? A row without `account`, or with the original account's id, is the original account's;
    a process with no BLAVE_ACCOUNT, or the original account's, is the original account's."""
    def key(acct):
        return acct if isinstance(acct, str) and acct and venue_of(acct) != acct else None
    return key(row.get('account')) == key(os.environ.get('BLAVE_ACCOUNT'))


def mark_inflight_released(ids, interrupted=False):
    """The 全部平倉 rows of in-flight orders (inflight_id = the marker's file name) end in place:
    released once the marker is gone. interrupted = reap_dead_inflight took it (that P1 —
    前次執行中斷 — carries it from there, so no filled is claimed). Best-effort."""
    still = set() if interrupted else _still_open('inflight_id', ids)
    try:
        path = 'manager/order_errors.json'
        rows = _order_errors_for_update(path)
        hit = [r for r in rows or [] if isinstance(r, dict) and r.get('inflight_id') in ids
               and not r.get('released') and _this_accounts(r)]
        if not hit:
            return
        now = datetime.utcnow().isoformat()
        for r in hit:
            r.update(released=True, released_at=now)
            if interrupted:
                r['interrupted'] = True
            else:
                r['filled'] = _filled_since(r.get('symbol'), r.get('ts'))
                if not r['filled'] and r.get('symbol') in still:
                    r['still_open'] = True
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w') as f:
            json.dump(_keep_order_error_rows(rows), f, indent=2)
        atomic_replace(tmp, path)
    except Exception as e:
        logging.warning(f'failed to mark inflight rows {ids} released: {e}')


def _filled_since(symbol, ts):
    """Did this account's book get a fill on this symbol at or after ts (orders.jsonl)?"""
    try:
        with open(_ORDERS_LOG_PATH) as f:
            for ln in f:
                if symbol not in ln:
                    continue
                try:
                    e = json.loads(ln)
                except ValueError:
                    continue
                if e.get('symbol') == symbol and _this_accounts(e) and str(e.get('ts') or '') >= str(ts or '') and any(
                        float(l.get('executed_qty') or 0) > 0 for l in e.get('legs') or []):
                    return True
    except OSError:
        pass
    return False


def _close_inflight_rows():
    """Each round: 全部平倉 rows whose inflight marker is gone end (mark_inflight_released, which takes this
    process's account's rows only: the markers are its own)."""
    try:
        rows = load_json('manager/order_errors.json')
    except (OSError, ValueError):
        return
    if not isinstance(rows, list):
        return
    open_ids = {r.get('inflight_id') for r in rows
                if isinstance(r, dict) and r.get('inflight_id') and not r.get('released')}
    if not open_ids:
        return
    try:
        from lib.execute import _INFLIGHT_DIR
    except ImportError:
        return
    gone = {i for i in open_ids if not os.path.exists(os.path.join(_INFLIGHT_DIR, i + '.json'))}
    if gone:
        mark_inflight_released(gone)


def _still_open(field, ids):
    """Symbols of the 全部平倉 rows of `ids` (r[field]) whose close did not fill while trading is still paused and the
    account shows the bot's position open: the release says so (`still_open`), and the user may close it by hand then. Not
    known = left out. Read before the file is taken for writing: it asks the exchange (a TW broker's: its worker's snapshot)."""
    out = set()
    try:
        from lib import venue_wiring
        if not guard.halted():
            return out
        rows = [r for r in load_json('manager/order_errors.json') if isinstance(r, dict)]
        for r in rows:
            if r.get(field) not in ids or r.get('released') or str(r['symbol']).endswith('@spot') or not (
                    r.get('kind') == 'close_unconfirmed' or r.get('close_all') is True and r.get('reduce_only') is True):
                continue
            venue, symbol = _resolve_venue(r['exchange'] if r.get('exchange') not in (None, '*') else _CURRENT), r['symbol']
            b = ledger_positions(venue).get(symbol) or {}
            if b.get('qty') and venue_traits.has(venue_of(venue), 'hand_wired'):
                held = _hand_wired_held(venue, symbol, b, max(str(x.get('ts') or '') for x in rows if x.get('symbol') == symbol))
            else:
                held = b.get('qty') and venue_wiring._held_base(venue_wiring.read_env(), venue, split_key(symbol)[0], b['side'])
            if held and left_by_hand(venue, symbol, b, held) != 0:
                out.add(symbol)
    except Exception as e:
        logging.warning(f'whether {ids} is still open is not known ({type(e).__name__}: {e})')
    return out


def _hand_wired_held(venue, symbol, b, told_at):
    """Lots of the book's month a TW broker's account holds on the bot's side, by its worker's snapshot. None = not known:
    the book's month is a guess, or the read began before the close told at `told_at` (UTC, order_errors) had settled."""
    import importlib
    months = set(b.get('months') or {})
    if not months or b.get('months_guess'):
        return None
    acct = importlib.import_module(f'lib.account_{venue_of(venue)}')
    if venue_traits.has(venue_of(venue), 'resolved_contracts'):   # 群益: a row per contract
        code, net = importlib.import_module(f'lib.order_{venue_of(venue)}').CAPITAL_FUT_RE, 0.0
        for c, row in acct.get_positions({}).items():
            m = code.match(c)
            if m and {'TX': 'TXF', 'MTX': 'MXF', 'TM': 'TMF'}[m.group(1)] == symbol and acct.contract_month(c) in months:
                net += _row_signed(row)
        now = {symbol: {'side': 'long' if net > 0 else 'short', 'size': abs(net)}}
    else:
        now = acct.get_positions({}, book_months={symbol: months})
    held, at = _hand_close_read(venue, symbol, b['side'], now)
    settled = datetime.fromisoformat(told_at).replace(tzinfo=timezone.utc).timestamp() \
        + importlib.import_module(f'lib.{venue_of(venue)}_vault').ORDER_SETTLE_S
    return held if at >= settled else None


def mark_park_released(pid, filled):
    """The order_errors rows of a park that was settled get released / filled, so the pages
    stop painting 暫停開倉 for it and the platform logs the release (P3). A TW broker's close_unconfirmed
    row only gets still_open, and still_open_at = when that was found (UTC, epoch ms: the platform tells a late report by
    it): released, the pages would drop the line that sends the user to the broker. Best-effort."""
    still = set() if filled else _still_open('park_id', {pid})
    try:
        path = 'manager/order_errors.json'
        rows = _order_errors_for_update(path)
        hit = [r for r in rows or [] if isinstance(r, dict) and r.get('park_id') == pid]
        if not hit:
            return
        now = datetime.utcnow().isoformat()
        for r in hit:
            tw_close = r.get('kind') == 'close_unconfirmed'
            if not tw_close:
                r.update(released=True, released_at=now, filled=bool(filled))
            if (tw_close or r.get('close_all') is True) and r.get('symbol') in still:
                r['still_open'] = True
                if tw_close:
                    r.setdefault('still_open_at', int(time.time() * 1000))
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w') as f:
            json.dump(_keep_order_error_rows(rows), f, indent=2)
        atomic_replace(tmp, path)
    except Exception as e:
        logging.warning(f'failed to mark park {pid} released: {e}')


def name_unparked_rows(pid, symbol, venue, since):
    """The park record took a send it could not take when it went out (epoch `since`): its order_errors row, written
    without a park id, gets `pid`, so mark_park_released finds it. Best-effort."""
    try:
        path = 'manager/order_errors.json'
        rows = _order_errors_for_update(path)
        after = datetime.utcfromtimestamp(since).isoformat()
        hit = [r for r in rows or [] if isinstance(r, dict) and r.get('unparked') and not r.get('park_id')
               and r.get('symbol') == symbol and r.get('exchange') == venue_of(venue)
               and r.get('account') == (os.environ.get('BLAVE_ACCOUNT') or None) and str(r.get('ts') or '') >= after]
        if not hit:
            return
        for r in hit:
            r['park_id'] = pid
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w') as f:
            json.dump(_keep_order_error_rows(rows), f, indent=2)
        atomic_replace(tmp, path)
    except Exception as e:
        logging.warning(f'failed to name the rows of park {pid}: {e}')


def mark_rows_released(pick):
    """mark_park_released for rows with no park id: pick(row) → None (leave it) or its
    `filled`. Best-effort."""
    try:
        path = 'manager/order_errors.json'
        rows = _order_errors_for_update(path)
        hit = [(r, f) for r in rows or [] if isinstance(r, dict) and not r.get('released')
               for f in (pick(r),) if f is not None]
        if not hit:
            return
        now = datetime.utcnow().isoformat()
        for r, filled in hit:
            r.update(released=True, released_at=now, filled=bool(filled))
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w') as f:
            json.dump(_keep_order_error_rows(rows), f, indent=2)
        atomic_replace(tmp, path)
    except Exception as e:
        logging.warning(f'failed to mark rows released: {e}')


def _booked_park_ids(field='unconfirmed_park_id'):
    """Park ids already in orders.jsonl under `field` ('unconfirmed_park_id': lib/unconfirmed;
    'late_fill_park_id': the reconciler's hand-wired parks). An unreadable file raises."""
    out = set()
    try:
        with open(_ORDERS_LOG_PATH, encoding='utf-8', errors='replace') as f:
            for ln in f:
                if f'"{field}"' not in ln:
                    continue
                try:
                    out.add(json.loads(ln).get(field))
                except ValueError:
                    continue  # a line cut by a full disk: it booked nothing
    except FileNotFoundError:
        pass
    return out


def late_fill_booked(park_id):
    """True when book_late_fill already wrote `park_id`. Raises when orders.jsonl is unreadable."""
    return park_id in _booked_park_ids('late_fill_park_id')


def book_unconfirmed(key, entry, qty, price, source, pid=None):
    """Book a parked order's fill (lib/unconfirmed) the way a confirmed leg is
    booked: notional signed_diff for the cost, signed_qty for the quantity, and the
    netted part (lib/venue_wiring._netted_room / _netted_exit). A park id the book
    already has is not booked twice (a crash between booking and the release). Raises ValueError
    for a qty or price that is not a number: the order stays parked."""
    if _num(qty) is None or _num(price) is None:
        raise ValueError(f"parked {key}: qty {qty!r} / price {price!r} is not a number — not booked")
    pid = pid or _unconfirmed.park_id(entry)
    if _sent_before_reset(entry.get('venue'), entry.get('parked_at')):
        logging.warning(f"[reconcile] parked {key} {pid} predates {entry.get('venue')}'s book reset — "
                        f"not booked, released")
        guard.audit('order_unconfirmed_dropped_reset', symbol=key, park_id=pid, venue=entry.get('venue'))
        return
    # a close of the whole account position: past the bot's own share it was the user's
    cap = entry.get('book_cap')
    if cap is None and entry.get('book_cap_cost') is not None and price > 0:
        cap = float(entry['book_cap_cost']) / price
    if cap is not None and qty > float(cap):
        qty = float(f"{float(cap):.12g}")
        if qty <= 0:
            return
    if pid in _booked_park_ids():
        logging.info(f"[reconcile] parked {key} {pid} already in the book — not booked again")
        return
    if _zeroed_since(key, entry):
        logging.info(f"[reconcile] parked {key} {pid} was sent before the book of {key} was zeroed — not booked")
        guard.audit('order_unconfirmed_dropped_zeroed', symbol=key, park_id=pid, venue=entry.get('venue'))
        return
    sign = (float(entry['sign']) if entry.get('sign') in (1, -1)
            else 1.0 if float(entry.get('signed_diff') or 0) >= 0 else -1.0)
    lots = venue_traits.has(venue_of(entry.get('venue')), 'native_units')   # a lots book counts lots, not a notional
    leg = {'signed_diff': sign * qty if lots else round(sign * qty * price, 2),
           'reduce_only': bool(entry.get('reduce_only')),
           'fill_price': price, 'executed_qty': qty, 'exchange': entry.get('venue'),
           'signed_qty': sign * qty}
    if float(entry.get('netted_room') or 0) > 0:
        leg['netted_qty'] = float(f"{min(float(entry['netted_room']), qty):.12g}")
    if entry.get('netted_exit'):
        leg['netted_exit'] = True
    _append_reconciler_log({
        'action': 'BUY' if sign > 0 else 'SELL', 'symbol': key,
        'signed_diff': entry.get('signed_diff'), 'exchange': entry.get('venue'),
        'asset_spec': entry.get('asset_spec'), 'contributors': entry.get('contributors') or [],
        'legs': [leg], 'unconfirmed_order_id': entry.get('order_id'),
        'unconfirmed_park_id': pid, 'resolved_by': source}, strict=True)
    guard.audit('order_unconfirmed_booked', symbol=key, park_id=pid,
                executed_qty=qty, avg_price=price, source=source)


def _zeroed_since(key, entry):
    """A close sent before its symbol's book was zeroed (a close-all, a write-off, close_symbol) has nothing left to
    take off: booked on top it would turn the book to the other side, and the next round would trade it back. An entry
    has: its fill is the bot's position whenever it is found. Only a zero row: one re-based to what is left (a
    settled month gone) still holds what this close sold. Raises when the seed cannot be read: the order stays parked."""
    if not entry.get('reduce_only') or not entry.get('parked_at'):
        return False
    seed = _load_ledger_seed()
    row = seed['symbols'].get(_seed_key(key, _book_key(entry.get('venue')))) or {}
    if row.get('size') or row.get('qty'):
        return False
    cutoff = row.get('ts') or _seed_cutoff(seed, _book_key(entry.get('venue')))
    return bool(cutoff) and datetime.utcfromtimestamp(float(entry['parked_at'])) <= datetime.fromisoformat(str(cutoff))


def _other_accounts_park(entry):
    """A parked order of another account without a number: those share state/order_unconfirmed.json. This process has
    no key to ask about it, and its symbol is not held here. Everything else in the file is this one's: rows with no
    venue, a venue that is no account's (hand-wired), and every row when the accounts cannot be read."""
    account, venue = os.environ.get('BLAVE_ACCOUNT'), entry.get('venue') if isinstance(entry, dict) else None
    if not account or not venue or venue_of(account) != account or venue == account:
        return False
    try:
        from lib import accounts
        return bool((accounts.accounts().get(venue) or {}).get('bound'))
    except Exception:
        return False


def _settle_parked(query=None, now=None, cancel=None):
    """Query every parked order first thing in a round (before the book is read, so a
    fill booked here is in this round's diff). Returns {key: parked reduce cost} for the
    keys still held (that cost is what parked closes may already have taken off the
    book — reduce legs leave it alone; a parked entry adds 0, its key alone holds entries);
    None = the park file is unreadable, nothing may trade this round. One order's trouble
    keeps only that order parked."""
    if _unconfirmed is None:
        return {}
    _close_inflight_rows()
    waiting = _retry_parks() if _park_retry else set()
    try:
        rows = _unconfirmed.load()
    except _unconfirmed.ParkUnreadable as e:
        # a running close-all holds the lock and has paused trading first: this round has nothing to send
        busy = isinstance(e, getattr(_unconfirmed, "ParkBusy", ()))
        if not busy:
            _park_busy["since"] = None
        elif _park_busy["since"] is None:
            _park_busy.update(since=time.monotonic(), told=False)
        long = busy and time.monotonic() - _park_busy["since"] > PARK_BUSY_ERROR_S and not _park_busy["told"]
        if long:
            _park_busy["told"] = True   # a holder that hung: once per hold
        (logging.info if busy and guard.halted() and not long else logging.error)(f"[reconcile] {e} — no orders this round")
        return None
    _park_busy["since"] = None
    if not rows:
        return {k: float('inf') for k in waiting}
    if query is None:
        from lib.venue_wiring import query_parked_order as query
    if cancel is None:
        try:
            from lib.venue_wiring import cancel_parked_order as cancel
        except ImportError:  # half-updated workspace
            cancel = lambda entry: False  # noqa: E731
    now = time.time() if now is None else now
    held = {k: float('inf') for k in waiting}

    def _reduce_cost(entry):
        return abs(float(entry.get('signed_diff') or 0)) if entry.get('reduce_only') else 0.0

    for pid, entry in rows.items():
        if _other_accounts_park(entry):
            continue
        key = entry.get('key') if isinstance(entry, dict) else None
        counted = False
        try:
            if entry.get('sending') and pid in _booked_park_ids():
                # manager/flatten booked it and could not take its mark off
                _unconfirmed.release(pid)
                continue
            had_id = entry.get('order_id')
            res = None if entry.get('manual') else query(entry)
            if res is None and entry.get('limit') and not entry.get('manual') and cancel(entry):
                # a limit that may still rest (chase post): pulled, then read to its end
                res = query(entry)
            if res is not None and (_num(res[0]) is None or _num(res[1]) is None):
                logging.error(f"[reconcile] parked {key} {pid}: the venue's answer {res} is not a number "
                              f"— kept parked")
                res = None
            if res is not None:
                qty, price = res

                def _book(e, qty=qty, price=price, pid=pid):
                    if qty > 0:
                        book_unconfirmed(e['key'], e, qty, price, source='venue', pid=pid)

                if _unconfirmed.settle(pid, _book):
                    mark_park_released(pid, qty > 0)
                    guard.audit('order_unconfirmed_resolved', symbol=key, park_id=pid,
                                executed_qty=qty)
                    logging.info(f"[reconcile] parked {key} {pid} resolved: filled {qty:g}")
                continue
            held[key] = held.get(key, 0.0) + _reduce_cost(entry)
            counted = True
            remind = _unconfirmed.remind_due(entry, now)
            fields = {'reads': int(entry.get('reads') or 0) + 1}
            if entry.get('order_id') and not had_id:   # the cancel found it by our id; the park keeps its own id
                fields['order_id'] = entry['order_id']
            if remind:
                fields['reminded_at'] = now
            if _unconfirmed.update(pid, **fields) and remind:
                _record_order_error(
                    key, entry.get('venue'),
                    f"order {pid} outcome still unknown — new entries on this symbol stay "
                    f"paused; check the position on the venue",
                    extra={'kind': 'order_unconfirmed', 'stuck': True, 'park_id': pid,
                           'strategies': _strategy_names(entry.get('contributors')),
                           **({'manual': True} if entry.get('manual') else {})})
        except Exception as e:
            logging.error(f"[reconcile] parked {key} {pid}: {type(e).__name__}: {e} — kept parked")
            if key and not counted:
                held[key] = held.get(key, 0.0) + _reduce_cost(entry)
    return held


# ── self-ledger (bot's own tracked position, decoupled from the exchange's
#    raw account read — see portfolio_config.json["self_ledger"]) ──────────
# Root problem: get_positions_fn() reads the ACCOUNT's real position, which on
# a single-account setup includes whatever the user opened by hand — reconcile()
# then reads that manual position as "already have it" and trades against it
# (adds to it, or closes it down to target). self_ledger fixes this not by
# reading the account differently, but by not reading it AT ALL for diffing:
# the bot instead tracks what IT has bought/sold from its own order log
# (manager/orders.jsonl, already written by _append_reconciler_log below) and
# diffs target against that running total. A position opened outside this
# process is invisible to the ledger by construction, so it can never be
# absorbed. Trade-off (see references/manager.md § self_ledger): the ledger can
# drift from the real account (missed fills, manual trades on the same symbol)
# — this only fixes "bot ignores what it doesn't own", not "bot always knows
# the true account state"; margin/liquidation checks still need the real
# get_positions_fn() read, never the ledger.
#
# UNIT OF THE BOOK — two numbers per symbol, never one. `cost` (signed USD:
# what the fills were worth WHEN THEY HAPPENED) answers "should I trade":
# target is diffed against it, so a held position never moves with the mark
# (Wei 2026-09-21: fixed quantity — what was bought is held until the signal
# changes). `qty` (signed base units the bot bought) answers "how much": a
# reduce leg sells qty × |diff| ÷ |cost|, a close sells the whole qty. The
# book used to be `cost` alone, and a close converted it back at the CURRENT
# mark — measured 2026-09-21 on paper: closing 20% above entry stranded 16.7%
# of the position, closing 20% below left a phantom long that re-sent a dead
# reduce leg every round, and with a manual holding in the same symbol it
# sold the USER's coins (the cap was the whole account, not the bot's share).
_LEDGER_SEED_PATH = 'manager/ledger_seed.json'
_ORDERS_LOG_PATH  = 'manager/orders.jsonl'
_LEDGER_ADOPTION_PATH = 'manager/ledger_migration.json'
_SEED_LOCK_PATH = 'state/ledger_seed.lock'
_SEED_LOCK_TIMEOUT_S = 30
_seed_rlock = threading.RLock()
_seed_held = {'depth': 0, 'fh': None}


@contextmanager
def _seed_lock(timeout=_SEED_LOCK_TIMEOUT_S):
    """Every read-modify-write of the seed holds this: the reconciler, flatten, the bind and
    the unbind write it from separate processes, and a save from a stale read silently drops
    the other's change (an unbind's venue_reset gone, another venue's zeroed row back).
    Across processes (flock / msvcrt), re-entrant inside one. Raises TimeoutError."""
    if not _seed_rlock.acquire(timeout=timeout):
        raise TimeoutError(f"{_SEED_LOCK_PATH} busy in this process past {timeout}s")
    try:
        if _seed_held['depth'] == 0:
            os.makedirs(os.path.dirname(_SEED_LOCK_PATH), exist_ok=True)
            fh = open(_SEED_LOCK_PATH, 'a+')
            deadline = time.time() + timeout
            while True:
                try:
                    if _fcntl is not None:
                        _fcntl.flock(fh, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                    elif _msvcrt is not None:
                        _msvcrt.locking(fh.fileno(), _msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.time() >= deadline:
                        fh.close()
                        raise TimeoutError(f"{_SEED_LOCK_PATH} held by another process past {timeout}s")
                    time.sleep(0.05)
            _seed_held['fh'] = fh
        _seed_held['depth'] += 1
        try:
            yield
        finally:
            _seed_held['depth'] -= 1
            if _seed_held['depth'] == 0:
                _seed_held['fh'].close()
                _seed_held['fh'] = None
    finally:
        _seed_rlock.release()


def _seed_rmw(fn):
    @functools.wraps(fn)
    def run(*a, **kw):
        with _seed_lock():
            return fn(*a, **kw)
    return run


class LedgerSeedBroken(ValueError):
    """manager/ledger_seed.json is there and cannot be parsed. Only _auto_baseline replaces it (set aside as .corrupt)."""


def _no_seed():
    return {'seeded_at': '', 'own_only_basis': None, 'account_seeded_at': {}, 'awaiting_baseline': [],
            'symbols': {}, 'pending': {}, 'venue_reset': {}, 'venue_account': {}}


def _load_ledger_seed():
    """{'seeded_at': iso_str, 'symbols': {symbol: {'size': signed_float,
    'qty': signed_float|None, 'ts': iso_str}}} — 'size' is the signed USD cost
    (the name predates `qty` and stays: a build from before the quantity book
    reads this same file and must keep finding its number there). 'qty' is
    None on a row written by such a build. 'seeded_at' is the whole-account cutoff from
    seed_ledger(): orders.jsonl entries at/before it are excluded for EVERY
    symbol, including symbols with no per-symbol row (a flat account seeds an
    empty symbols map, but its history must still be cut off — measured live
    2026-08-20: without this, a flat-account seed summed the box's prior
    test-trade history into a phantom position). A per-symbol 'ts'
    (zero_ledger_symbols) overrides the global cutoff for that symbol.
    A missing file reads as no seed at all: every entry in orders.jsonl
    counts, from the start of the file. One that is there and cannot be read raises (OSError:
    locked; LedgerSeedBroken: not a seed) — read as empty, a writer would save it back empty and a
    reader would replay the whole history as the bot's position.

    One file for every exchange account of the machine. `account_seeded_at` {account: ts} = the
    cutoff of an account whose baseline was written again beside others' (_with_baseline); an account
    not in it is cut at `seeded_at`. `awaiting_baseline` [account] = the file was lost and another
    account's baseline is in it: these have filled, `seeded_at` does not cover them, and each takes
    its own (_covered).
    Neither is there on a machine with one account.

    Rows are per VENUE (2026-09-23): key "<venue>|<symbol>" with a 'venue'
    field. A key without a venue is a row from before that and applies to every
    venue. `own_only_basis` = this baseline was written for the own-positions
    rule (by this lib, never by the runtime or an older lib) — see book_ready()."""
    try:
        raw = load_json(_LEDGER_SEED_PATH)
        if not isinstance(raw, dict):
            raise ValueError('not an object')
        rows = {}
        for k, v in (raw.get('symbols') or {}).items():
            venue = v.get('venue') or None
            rows[k] = {'size': float(v.get('size', 0) or 0),
                       'qty': (float(v['qty']) if v.get('qty') is not None else None),
                       'ts': str(v.get('ts') or ''),
                       'venue': venue,
                       'symbol': k.split('|', 1)[1] if venue and '|' in k else k}
            if isinstance(v.get('months'), dict):
                # contract month -> signed lots (TW futures, see _ledger_walk)
                rows[k]['months'] = {str(m): float(q) for m, q in v['months'].items()}
        pending = raw.get('pending')
        resets = raw.get('venue_reset')
        accounts = raw.get('venue_account')
        own_cut = raw.get('account_seeded_at')
        return {'seeded_at': str(raw.get('seeded_at') or ''),
                'own_only_basis': raw.get('own_only_basis'),
                'account_seeded_at': ({str(k): str(v) for k, v in own_cut.items() if v}
                                      if isinstance(own_cut, dict) else {}),
                'awaiting_baseline': [str(a) for a in raw.get('awaiting_baseline') or []],
                'symbols': rows,
                'pending': pending if isinstance(pending, dict) else {},
                # {venue: ts}: that venue's book restarts at ts (another account
                # bound there, or the user reset it) — earlier rows and fills are gone
                'venue_reset': ({str(k): str(v) for k, v in resets.items()}
                                if isinstance(resets, dict) else {}),
                # {venue: {'id', 'fp', 'at'}}: the account the book was built on
                # (book_account_check)
                'venue_account': ({str(k): v for k, v in accounts.items() if isinstance(v, dict)}
                                  if isinstance(accounts, dict) else {})}
    except FileNotFoundError:
        return _no_seed()
    except (ValueError, TypeError, AttributeError) as e:
        raise LedgerSeedBroken(f"{_LEDGER_SEED_PATH} cannot be parsed ({type(e).__name__})") from None


def _seed_key(symbol, venue):
    return f"{venue}|{symbol}" if venue else symbol


def _seed_cutoff(seed, venue):
    """Where `venue`'s book starts: its own baseline's time, else the machine's."""
    return seed['account_seeded_at'].get(_book_key(venue)) or seed['seeded_at']


def _covered(seed, venue):
    """Is there a cutoff that says anything about `venue`'s book? False only after the file was lost and another
    account wrote its baseline first: what `venue` holds is not in it."""
    return _book_key(venue) not in seed['awaiting_baseline']


def _bound_beside(venue):
    """The accounts bound here, `venue` among them; None when .env does not say so (unreadable)."""
    try:
        from lib import accounts
        bound = {a for a, r in accounts.accounts().items() if r['bound']}
    except Exception:
        return None
    return bound if _book_key(venue) in bound else None


def _with_baseline(seed, venue, rows, pending, now):
    """`seed` with `venue`'s part replaced by a baseline taken now; every other account's rows, cutoff and
    waiting symbols stay. A machine with one account keeps the one `seeded_at`. Raises when the order log cannot be
    read: whose book there is besides this one is told by it."""
    venue = _book_key(venue)
    filled = set().union(*_fill_venues(strict=True).values()) if venue else set()   # no venue: one book across all
    others = {r['venue'] for r in seed['symbols'].values()} | set(seed['account_seeded_at']) | filled
    others |= {str(k).split('|', 1)[0] for k in seed['pending'] if '|' in str(k)}
    others -= {None, '?', venue}
    doc = {**seed, 'symbols': {}, 'pending': {}}
    if venue and others:
        doc['symbols'] = {k: r for k, r in seed['symbols'].items() if r['venue'] != venue}
        doc['pending'] = {k: v for k, v in seed['pending'].items() if not str(k).startswith(f"{venue}|")}
        doc['account_seeded_at'] = {**seed['account_seeded_at'], venue: now}
        doc['awaiting_baseline'] = [a for a in seed['awaiting_baseline'] if a != venue]
        if not seed['seeded_at']:
            # no baseline here (a lost file): an account bound beside that filled may hold what this one cannot
            # tell. One that never did has nothing of the bot's: it starts here, what is on it is the user's
            awaiting = (filled - set(doc['account_seeded_at'])) & (_bound_beside(venue) or filled)
            doc.update(seeded_at=now, own_only_basis=1, awaiting_baseline=sorted(awaiting))
    else:
        doc.update(seeded_at=now, own_only_basis=1, account_seeded_at={}, awaiting_baseline=[])
    doc['symbols'].update(rows)
    doc['pending'].update(pending)
    return doc


def _restart_book(seed, venue, now):
    """`venue`'s book restarts empty at `now` (an unbind, another account bound), in place. A symbol still waiting to
    be migrated would adopt the NEW account's holding; and an account a lost seed left without a baseline has one now:
    nothing, never what is found on the account when it is bound again."""
    seed['venue_reset'] = {**seed['venue_reset'], venue: now}
    seed['pending'] = {k: v for k, v in seed['pending'].items() if not str(k).startswith(f"{venue}|")}
    if not _covered(seed, venue):
        seed['account_seeded_at'] = {**seed['account_seeded_at'], venue: now}
        seed['awaiting_baseline'] = [a for a in seed['awaiting_baseline'] if a != venue]


_CURRENT = object()  # "the venue this machine trades on" — see book_venue()


def _paper_tw_market(exchange, sym, market):
    """A TW stock on paper is held as cash shares whatever the strategy's
    MARKET says (Wei 10-17): spot pays the full price from cash, no leverage,
    no short — what a real 現股 account can do."""
    return 'spot' if exchange == 'paper' and _tw_stock(sym) else market


def _tw_stock(sym):
    try:
        from lib.paper_data import is_tw_stock
    except ImportError:
        return False
    return is_tw_stock(sym)


_PAPER_TW_CLOSE_PATH = 'state/paper_tw_close.json'


_PAPER_TW_CANCEL = 'close-all: 開盤前已按啟動下單,延後的台股平倉取消,改照策略目標下單'
_PAPER_TW_CANCEL_RESTART = ('close-all: 機器重開後按了啟動下單(重開後要按它才會恢復下單),'
                            '延後的台股平倉一併取消,改照策略目標下單')
_FUT_TW_CANCEL = 'close-all: 開盤前已按啟動下單,延後的台指期平倉取消,改照策略目標下單'
_FUT_TW_CANCEL_RESTART = ('close-all: 機器重開後按了啟動下單(重開後要按它才會恢復下單),'
                          '延後的台指期平倉一併取消,改照策略目標下單')


_TW_DEFER_DROPPED = 'close-all: 更新後取消等開盤的平倉，部位還在、沒有停損，要自己平'
_TW_DEFER_DROPPED_PAPER = 'close-all: 更新後取消等開盤的平倉，模擬部位還在，要平請跟 agent 說'
_TW_DEFER_DROPPED_UNREAD = 'close-all: 更新後取消等開盤的平倉，部位可能還在、沒有停損，要自己查'
_TW_DEFER_DROPPED_UNREAD_PAPER = 'close-all: 更新後取消等開盤的平倉，模擬部位可能還在，要平請跟 agent 說'


def _drop_tw_deferred(diff_actual, halted, book_known=True):
    """A 0.1.53 close-all deferred these keys to the first round after the open
    (state/paper_tw_close.json). Since Wei 11-15 nothing a user pressed moves at the open:
    they are never sent. Every dropped key gets its own failure row (`symbol` = that key, so the
    positions table can match it): under HALT order_error, P1 real / P2 paper — the user was told
    it would close, so it is not dropped quietly; resumed, the old cancel row. A key a readable book
    shows flat (size 0, or no row: the book drops flat rows) is not said; a round with no book to
    read (book_known False: no baseline yet) says every key, as unread. The rows are written only once the file is gone, so they are not
    repeated each round; a file that cannot be removed is retried next round, still never sent."""
    try:
        rec = load_json(_PAPER_TW_CLOSE_PATH)
        keys = set(rec.get('keys') or [])
    except FileNotFoundError:
        return
    except (OSError, ValueError, AttributeError):
        rec, keys = {}, set()
    try:
        os.remove(_PAPER_TW_CLOSE_PATH)
    except FileNotFoundError:
        pass
    except OSError as e:
        logging.error(f"[reconcile] {_PAPER_TW_CLOSE_PATH} not removed ({e}) — its closes stay unsent")
        return
    unread = set() if book_known else {k for k in keys if k not in diff_actual}
    held = {k for k in keys if float((diff_actual.get(k) or {}).get('size') or 0) > 0}
    if not held and not unread:
        return
    restart = bool(rec.get('restart_at'))
    if halted:
        logging.error(f"[reconcile] close-all deferred to the open dropped: {sorted(held | unread)}")
    for k in sorted(held | unread):
        stock = _tw_stock(split_key(k)[0])
        venue = (diff_actual.get(k) or {}).get('exchange') or ('paper' if stock else book_venue())
        paper = venue == 'paper'
        if halted:
            if k in unread:
                text = _TW_DEFER_DROPPED_UNREAD_PAPER if paper else _TW_DEFER_DROPPED_UNREAD
            else:
                text = _TW_DEFER_DROPPED_PAPER if paper else _TW_DEFER_DROPPED
        elif stock:
            text = _PAPER_TW_CANCEL_RESTART if restart else _PAPER_TW_CANCEL
        else:
            text = _FUT_TW_CANCEL_RESTART if restart else _FUT_TW_CANCEL
        _record_order_error(k, venue, text)


def _paper_tw_closed_keys(target, diff_actual):
    """Keys of TW stocks traded on paper while the TWSE session is shut
    (lib.paper_data.tw_session_open): held as is on BOTH sides, like a gated
    symbol — no entry and no close until 09:00, the way the exchange would
    hold them. A daily strategy's after-close signal so fills the next session
    at the latest close. Empty on an older lib/paper_data."""
    try:
        from lib.paper_data import is_tw_stock, tw_session_open
    except ImportError:
        return set()
    keys = set()
    for k in set(target) | set(diff_actual):
        if not is_tw_stock(split_key(k)[0]):
            continue
        venue = (target.get(k) or {}).get('exchange') or (diff_actual.get(k) or {}).get('exchange')
        if (venue or book_venue()) == 'paper':
            keys.add(k)
    if not keys:
        return set()
    try:
        from lib.venue_wiring import read_env
        env = read_env()
    except Exception:
        env = {}
    return set() if tw_session_open(env) else keys


def _venue_paused_keys(target, diff_actual):
    """Keys on the auto-wired venue that it pauses right now (lib.venue_wiring.paused_symbols):
    held on both sides like a closed TW session — an order would only come back refused
    every round. Paper, TW brokers and an older lib: none."""
    try:
        from lib.venue_wiring import hand_wired_venue, paused_symbols
        if hand_wired_venue():
            return set()
        keys = {k for k in set(target) | set(diff_actual)
                if ((target.get(k) or {}).get('exchange') or (diff_actual.get(k) or {}).get('exchange')
                    or book_venue()) != 'paper'}
        return paused_symbols(keys) if keys else set()
    except Exception as e:
        logging.warning(f"[reconcile] venue pause check skipped ({e})")
        return set()


def _signed_size(row):
    if not row:
        return 0.0
    size = float(row.get('size') or 0)
    return -size if row.get('side') == 'short' else size


def _paused_split(paused, target, diff_actual):
    """BingX status 25 forbids OPENING only (FORBIDDEN_TO_OPEN): a reduce or a close of a paused
    key goes out as usual (a venue refusal is reported as any refusal); an entry or an add is
    held; a flip keeps only its close leg. Returns (keys held as is, keys that only close)."""
    hold, close_only = set(), set()
    for k in paused:
        t, a = _signed_size(target.get(k)), _signed_size(diff_actual.get(k))
        if t == 0 or (a != 0 and (t > 0) == (a > 0) and abs(t) <= abs(a)):
            continue
        if a != 0 and (t > 0) != (a > 0):
            close_only.add(k)
        else:
            hold.add(k)
    return hold, close_only


def book_venue():
    """The venue the bot's book is read and written for: the one the reconciler
    trades on (the bound TW broker, else the auto-wired venue). None when no
    venue can be told — the book is then read across venues, as before books
    were per venue."""
    try:
        from lib.venue_wiring import detect_venue, hand_wired_venue, read_env
        hand_wired = hand_wired_venue()
        venue = hand_wired or detect_venue(read_env())
    except Exception:
        return None
    # a process for one exchange account: its book is keyed by the account id (the legacy
    # account's id is its venue, so a machine with one account keys it as before)
    return _book_key(venue)


def _book_key(venue):
    """The book's key for `venue` in this process: the process's exchange account when it is one
    of `venue`'s (the legacy account's id is the venue id), else `venue` as given. Every seed,
    park and reset lookup by a venue goes through it — a venue name in an account's process means
    that account's book, never the legacy one (tests/check_multi_account_b.py scans for it)."""
    account = os.environ.get('BLAVE_ACCOUNT')
    return account if venue and account and venue_of(account) == venue else venue


def _resolve_venue(venue):
    return book_venue() if venue is _CURRENT else _book_key(venue)


def _creds_fp(env, venue):
    """Digest of this venue's credential values (.env `<VENUE>_*`, the prefix
    flatten/_venues and the account reader discover venues by) — only ever
    compared to itself: it tells "the same key as the last id read" (so an
    unreadable id changes nothing), never which account the book is (that is
    the exchange's id)."""
    h = hashlib.sha256()
    prefix = f"{venue_of(venue).upper()}_"
    for k in sorted(env or {}):
        ku = str(k).upper()
        if not ku.startswith(prefix):
            continue
        if ku.endswith(('_API_KEY', '_SECRET_KEY', '_API_SECRET', '_PASSPHRASE', '_PASSWORD',
                        '_BOUND_TS')):
            h.update(f"{ku}={env[k]}\n".encode())
    return h.hexdigest()


def _read_account_id(venue, env):
    """(id, error, transient). id None + error None = no account lib, or one
    without get_account_id (capital) — nothing to compare."""
    import importlib
    try:
        mod = importlib.import_module(f"lib.account_{venue_of(venue)}")
    except ImportError:
        return None, None, False
    fn = getattr(mod, 'get_account_id', None)
    if fn is None:
        return None, None, False
    try:
        uid = fn(env)
    except Exception as e:
        from lib import venue_errors
        try:
            kind = (getattr(mod, 'classify', None) or venue_errors.classify)(e) \
                or venue_errors.classify(e)
        except Exception:
            kind = venue_errors.UNKNOWN
        code = getattr(e, 'code', None) or venue_errors.http_status(e)
        # class and code only: an exception message can carry a signed URL
        return None, f"{type(e).__name__} code={code}", kind == venue_errors.TRANSIENT
    if not uid:
        return None, "no id returned", False
    return str(uid), None, False


def _venue_book_open(venue):
    if not _covered(_load_ledger_seed(), venue):
        return True   # its rows went with the file: not known to be empty
    return any(float(r.get('size') or 0) or float(r.get('qty') or 0)
               for r in (ledger_positions(venue) or {}).values())


def book_account_check(env=None, venue=_CURRENT, account=_CURRENT):
    """Is the bot's book on `venue` the book of the account these credentials
    open? Run before anything trades out of the book after a credentials write
    (the bind, manager/reconciler at start and on every key change, flatten.py).
    Identity is the exchange's own account id
    (lib.account_<venue>.get_account_id), kept per venue in the seed's
    `venue_account` — never the key, so a key rotation keeps the book:
      same id        → 'ok';
      another id     → 'reset': that venue's book restarts now (`venue_reset`)
                       and the new id is recorded, before the caller reads the
                       book and whatever any HALT or its clearing says later;
      no record      → 'ok', id recorded (a book from before ids were kept is
                       taken as this account's);
      id unreadable  → 'ok' only when nothing rides on it: the same credentials
                       as the last read (one key opens one account), no open
                       row in this venue's book, or no record at all (the first
                       check after this lib lands — taken as this key's, as a
                       readable id would be). Else 'unreadable' ('transient'
                       for a network-class error): the caller must not trade
                       this venue's book until the id reads, or until the user
                       answers whether it is the same account
                       (book_account_confirm, runtime `book_account_confirm`).
    'unsupported' = the venue's account lib has no get_account_id (capital).
    `account` = an id the caller already read ((id, error, transient) tuple),
    so the reconciler's guard and this check share one request.
    Returns (verdict, detail)."""
    venue = _resolve_venue(venue)
    if not venue:
        return 'unsupported', 'no venue'
    if env is None:
        from lib.venue_wiring import read_env
        env = read_env()
    uid, err, transient = _read_account_id(venue, env) if account is _CURRENT else account
    if uid is None and err is None:
        return 'unsupported', f"lib.account_{venue_of(venue)} has no get_account_id"
    with _seed_lock():
        return _book_account_decide(venue, env, uid, err, transient)


def _book_account_decide(venue, env, uid, err, transient):
    fp = _creds_fp(env, venue)
    try:
        seed = _load_ledger_seed()
    except LedgerSeedBroken as e:
        # no record to compare with, and nothing is written over the broken file: the first round's
        # baseline replaces it, the check after that records the account
        return 'ok', f"{venue} account id not recorded: {e}"
    except OSError as e:
        return 'transient', f"{venue}: {_LEDGER_SEED_PATH} cannot be read now ({type(e).__name__})"
    accounts = dict(seed.get('venue_account') or {})
    rec = accounts.get(venue)
    now = datetime.utcnow().isoformat()
    verdict, detail = 'ok', None
    if uid is not None:
        if rec is not None and rec.get('id') and str(rec['id']) != uid:
            verdict = 'reset'
            detail = f"another {venue} account is bound — that venue's book was reset"
        elif rec is not None and not rec.get('id') and rec.get('fp') != fp \
                and _venue_book_open(venue):
            verdict = 'unreadable'
            detail = (f"{venue}: Blave's positions there were recorded under a key whose "
                      f"account id could not be read, and the key has changed — confirm "
                      f"whether the new key is the same {venue} account")
        if verdict != 'unreadable':
            new = {'id': uid, 'fp': fp, 'at': now}
            if verdict == 'reset':
                _restart_book(seed, venue, now)
                guard.audit("book_reset", venue=venue, reason="account_changed")
            if verdict == 'reset' or rec is None or rec.get('id') != uid or rec.get('fp') != fp:
                accounts[venue] = new
                seed['venue_account'] = accounts
                _save_ledger_seed(seed)
        return verdict, detail
    if rec is not None and rec.get('fp') == fp:
        return 'ok', f"{venue} account id unreadable ({err}); credentials unchanged"
    if rec is None or not _venue_book_open(venue):
        # nothing recorded yet (a book from before ids were kept is taken as this
        # key's, as with a readable id), or nothing to protect: remember the key.
        # A verified id stays: an unreadable read is no evidence against it, and
        # a later key of another account must still be told apart by the exchange
        accounts[venue] = {'id': (rec or {}).get('id'), 'fp': fp, 'at': now}
        seed['venue_account'] = accounts
        _save_ledger_seed(seed)
        return 'ok', f"{venue} account id unreadable ({err}); recorded against this key"
    return ('transient' if transient else 'unreadable',
            f"{venue}: the new key's account id could not be read ({err}), so Blave "
            f"cannot tell whether its {venue} positions are on this account — confirm "
            f"whether the new key is the same {venue} account")


def account_changed_reason(venue):
    """The HALT reason (and notice) when another exchange account is found on
    `venue` — at bind (runtime) or by the reconciler; one sentence for both."""
    return (f"another {venue} account is bound — Blave's {venue} book was reset and Blave no "
            f"longer manages the positions it opened on the previous account (close them "
            f"there yourself if needed). Press 啟動下單 to trade this account from an empty book")


def _account_guard_state():
    try:
        state = load_json(guard.ACCOUNT_GUARD_PATH)
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def book_hold_asking(venue):
    """Is the report asking the user about `venue` right now
    (account_guard.book_hold with `ask`)?"""
    venue = _book_key(venue)
    hold = _account_guard_state().get('book_hold')
    return (isinstance(hold, dict) and bool(hold.get('ask'))
            and hold.get('venue') in (venue, venue_of(venue)))


@_seed_rmw
def book_account_confirm(venue, same, env=None):
    """The user's answer to a book hold (book_account_check → 'unreadable'):
    is the key now bound on `venue` the same exchange account the bot's book
    there was built on? Never places an order.
      same=True  → the book is kept; the current key (and its id, else the one
                   recorded) becomes the book's account.
      same=False → that venue's book restarts now (`venue_reset`): what the bot
                   held there is the user's; the current key becomes the book's
                   account.
    Idempotent: the answer is stored with the key it was given for, and the
    same answer again changes nothing ('unchanged'). It acts only while the
    report is asking about this venue right now (book_hold_asking) and the
    exchange cannot decide itself; otherwise it changes nothing
    ('nothing_to_confirm'), so a stale or replayed answer can never empty — or
    keep — a book.
    A 'same' after a 'different' for the same key is refused: the reset cannot
    be undone. Audited. Returns the outcome string."""
    venue = _book_key(str(venue or "").lower())
    if env is None:
        from lib.venue_wiring import read_env
        env = read_env()
    fp = _creds_fp(env, venue)
    seed = _load_ledger_seed()
    accounts = dict(seed.get('venue_account') or {})
    rec = accounts.get(venue)
    answer = 'same' if same else 'different'

    def _refuse(why):
        guard.audit("book_account_confirm", venue=venue, same=bool(same), outcome="refused")
        raise ValueError(why)

    uid = None
    answered = rec is not None and rec.get('fp') == fp and rec.get('answer')
    if answered == answer:
        outcome = 'unchanged'
    elif answered == 'different' and same:
        _refuse(f"{venue}: already answered 'different account' for this key — "
                f"the book was reset and cannot be restored")
    elif not book_hold_asking(venue):
        # only the question being asked right now can be answered: a stale or
        # replayed answer (another device, an old dialog) must never touch a book
        outcome = 'nothing_to_confirm'
    elif rec is None or not _venue_book_open(venue):
        outcome = 'nothing_to_confirm'
    else:
        uid = _read_account_id(venue, env)[0]
        # both ids readable: the exchange decides (book_account_check), not the user
        outcome = 'nothing_to_confirm' if uid is not None and rec.get('id') else None
    if outcome:
        guard.audit("book_account_confirm", venue=venue, same=bool(same), outcome=outcome)
        return outcome
    if uid is None:
        uid = _read_account_id(venue, env)[0]
    now = datetime.utcnow().isoformat()
    if same:
        if uid is not None and rec and rec.get('id') and str(rec['id']) != uid:
            _refuse(f"{venue}: the exchange reports another account for this key — "
                    f"not the same account")
        accounts[venue] = {'id': uid or (rec or {}).get('id'), 'fp': fp, 'at': now,
                           'answer': answer}
        outcome = 'kept'
    else:
        _restart_book(seed, venue, now)
        accounts[venue] = {'id': uid, 'fp': fp, 'at': now, 'answer': answer}
        outcome = 'reset'
    seed['venue_account'] = accounts
    _save_ledger_seed(seed)
    guard.audit("book_account_confirm", venue=venue, same=bool(same), outcome=outcome)
    return outcome


_PENDING_SENT_PATHS = {venue_traits.PRESIDENT: 'state/president_pending_sent.json',
                       venue_traits.CAPITAL: 'state/capital_pending_sent.json',
                       # getattr: a half-updated workspace's venue_traits has no SINOPAC yet
                       getattr(venue_traits, 'SINOPAC', None): 'state/sinopac_pending_sent.json'}
# {venue: reset ts}: an unbind's reset whose cleanup (parked orders, pending_sent) is not done yet
_RESET_TODO_PATH = p('state/venue_reset_todo.json')


def _read_reset_todo():
    try:
        todo = load_json(_RESET_TODO_PATH)
    except FileNotFoundError:
        return {}
    if not isinstance(todo, dict):
        raise ValueError(f"{_RESET_TODO_PATH} is not a JSON object")
    return todo


def _write_reset_todo(todo):
    _keep_in_preview('a book reset')
    if not todo:
        try:
            _read_retry(os.remove, _RESET_TODO_PATH)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(_RESET_TODO_PATH), exist_ok=True)
    tmp = f"{_RESET_TODO_PATH}.{os.getpid()}.tmp"
    with open(tmp, 'w') as f:
        json.dump(todo, f)
    atomic_replace(tmp, _RESET_TODO_PATH)


def _finish_venue_reset(venue):
    """The cleanup an unbind's reset owes `venue`: its parked orders released, its
    sent-but-unclaimed file deleted. ([released pids], [what is still left]); the
    todo entry goes only when nothing is left."""
    venue = _book_key(venue)
    released, left = [], []
    if _unconfirmed is not None:
        try:
            rows = _unconfirmed.load()
        except Exception as e:
            rows = {}
            left.append(f"parked orders unreadable ({type(e).__name__})")
        for pid, entry in rows.items():
            if isinstance(entry, dict) and (_book_key(entry.get('venue')) == venue
                                            or str(entry.get('key') or '').startswith(f"{venue}|")):
                try:
                    if _unconfirmed.release(pid):
                        released.append(pid)
                except Exception as e:
                    left.append(f"park {pid} not released ({type(e).__name__})")
    sent = _PENDING_SENT_PATHS.get(venue_of(venue))
    # with its side file (lib/president_vault.park_side): left behind, its rows are read as parked
    from lib import president_vault
    try:
        small = president_vault.unparked_files(sent) if sent else []   # the sends it could not take
    except OSError as e:
        small = []
        left.append(f"{sent}: sends beside it not listed ({type(e).__name__})")
    for path in (sent, sent + '.unsaved', sent + '.filled', *small) if sent else ():
        try:
            _read_retry(os.remove, path)
        except FileNotFoundError:
            pass
        except OSError as e:
            left.append(f"{path} not deleted ({type(e).__name__})")
    if not left:
        with _seed_lock():
            todo = _read_reset_todo()
            if todo.pop(venue, None) is not None:
                _write_reset_todo(todo)
    return released, left


def _venue_reset_at(venue):
    """The seed's venue_reset[venue] as a datetime, None when there is none. Read raw: the
    seed unreadable raises (the caller keeps whatever it was about to book or drop)."""
    venue = _book_key(venue)
    try:
        raw = load_json(_LEDGER_SEED_PATH)
    except FileNotFoundError:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"{_LEDGER_SEED_PATH} is not a JSON object")
    at = (raw.get('venue_reset') or {}).get(venue) if venue else None
    return datetime.fromisoformat(str(at)) if at else None


def _sent_before_reset(venue, sent_epoch):
    """An order sent before `venue`'s book was reset (an unbind, another account) belongs to
    the book that was emptied: booked now it would be a position the bot never held on the
    new one. The seed's venue_reset is the only commit point — this never depends on the
    unbind's cleanup having deleted the order's record. Unknown send time on a venue that
    was reset: not booked (every real park row carries one)."""
    reset = _venue_reset_at(venue)
    if reset is None:
        return False
    try:
        return datetime.utcfromtimestamp(float(sent_epoch)) <= reset
    except (TypeError, ValueError, OverflowError, OSError):
        return True


def _settle_reset_todo(venue):
    """Before `venue`'s book is read: finish an unbind's owed cleanup (release its parked
    orders, delete its pending_sent). Hygiene only — what was sent before the reset is
    never booked anyway (_sent_before_reset) — so nothing here raises: what is still
    left stays owed and is tried again on the next read. A todo entry newer than the
    seed's venue_reset is a reset that never committed: dropped, nothing cleaned; the seed
    unreadable keeps it."""
    venue = _book_key(venue)
    if not os.path.exists(_RESET_TODO_PATH) or getattr(guard, "previewing", lambda: False)():
        return
    try:
        at = _read_reset_todo().get(venue)
        if not at:
            return
        reset = _venue_reset_at(venue)
    except (OSError, ValueError) as e:
        logging.warning(f"[ledger] {venue}: owed unbind cleanup not checked ({type(e).__name__})")
        return
    try:
        if reset is None or reset < datetime.fromisoformat(str(at)):
            with _seed_lock():
                todo = _read_reset_todo()
                todo.pop(venue, None)
                _write_reset_todo(todo)
            return
        released, left = _finish_venue_reset(venue)
    except (OSError, ValueError) as e:
        logging.warning(f"[ledger] {venue}: owed unbind cleanup not done ({type(e).__name__})")
        return
    if released:
        guard.audit("book_reset_cleanup", venue=venue, released=released)
    if left:
        logging.warning(f"[ledger] {venue}: unbind cleanup still owed: {left}")


def reset_venue_book(venue, reason):
    """`venue` was unbound (Wei 2026-11-06): the bot holds nothing there any more.
    Its book restarts now (`venue_reset`, the same cut book_account_check makes for
    another account), its recorded account and to-be-migrated symbols go, and the
    orders still parked or sent-but-unclaimed there are dropped — booked later, any
    of them would grow a position on the empty book. Whatever stays on the account
    is the user's from here on.
    Every other venue's rows, fills and parked orders, `seeded_at` and
    `own_only_basis` are untouched: the seed is edited, never rewritten fresh, or
    book_ready() turns False and the next start adopts the user's positions.
    The seed write is the commit point. Before it, any failure raises and nothing is
    written; after it the reset holds, and a cleanup step that fails (a Windows file
    lock, an unreadable park file) stays owed in state/venue_reset_todo.json and is
    retried on every read of this venue's book (_settle_reset_todo). Correctness never
    waits on it: a parked order or late fill sent before venue_reset is not booked
    (_sent_before_reset). Returns {'released', 'left'}."""
    guard.mark_money_process()  # writes the ledger: Stop in the chat never kills this process (lib/guard)
    venue = _book_key(str(venue or '').lower())
    if not venue:
        raise ValueError('reset_venue_book needs a venue')
    with _seed_lock():
        seed = _load_ledger_seed()  # unreadable raises
        now = datetime.utcnow().isoformat()
        todo = _read_reset_todo()
        todo[venue] = now
        _write_reset_todo(todo)  # owed before the reset counts; a reset that never lands drops it
        _restart_book(seed, venue, now)
        accounts = dict(seed.get('venue_account') or {})
        accounts.pop(venue, None)
        seed['venue_account'] = accounts
        _save_ledger_seed(seed)
    # outside the seed lock: settling a parked order takes the park lock and then the seed's
    released, left = _finish_venue_reset(venue)
    guard.audit("book_reset", venue=venue, reason=reason, released=released, left=left)
    if left:
        logging.warning(f"[ledger] {venue} book reset; cleanup still owed: {left}")
    return {'released': released, 'left': left}


def book_ready(config=None):
    """This account's book has a baseline the own-positions rule can trust: written by this
    lib (`own_only_basis`), or a machine that was already on the book
    (`"self_ledger": true`, whose seed the runtime or seed_ledger.py wrote).
    A bare `seeded_at` is not enough: a newer runtime writes one on a full
    unbind beside an older lib that keeps trading the whole account, and those
    fills are not the bot's book. False too while the seed cannot be read, and for an
    account a lost seed left without its own (_covered)."""
    try:
        seed = _load_ledger_seed()
    except (OSError, ValueError):
        return False
    venue = book_venue()
    if venue in seed['account_seeded_at']:
        return True
    if not seed['seeded_at'] or not _covered(seed, venue):
        return False
    cfg = load_portfolio_config() if config is None else config
    return seed.get('own_only_basis') == 1 or (cfg or {}).get('self_ledger') is True


def _save_ledger_seed(seed):
    _keep_in_preview('the book')
    guard.mark_money_process()  # writes the ledger: Stop in the chat never kills this process (lib/guard)
    # tmp+replace (same convention as lib/guard.py, manager/reconciler.py's
    # last-order marker): flatten() writes this file while the reconciler's
    # 5s poll may be mid-read — a half-written file parses as "no seed at
    # all", which ledger_positions() degrades into summing the entire
    # orders.jsonl from the top (a much larger phantom ledger), and that
    # mis-read would land exactly during a panic close-all.
    os.makedirs('manager', exist_ok=True)
    out = {'seeded_at': seed.get('seeded_at') or '',
           'symbols': {k: {n: v for n, v in r.items() if n != 'symbol' and (n != 'venue' or v)}
                       for k, r in (seed.get('symbols') or {}).items()}}
    if seed.get('own_only_basis') is not None:
        out['own_only_basis'] = seed['own_only_basis']
    if seed.get('account_seeded_at'):
        out['account_seeded_at'] = seed['account_seeded_at']
    if seed.get('awaiting_baseline'):
        out['awaiting_baseline'] = seed['awaiting_baseline']
    if seed.get('pending'):
        out['pending'] = seed['pending']
    if seed.get('venue_reset'):
        out['venue_reset'] = seed['venue_reset']
    if seed.get('venue_account'):
        out['venue_account'] = seed['venue_account']
    tmp = _LEDGER_SEED_PATH + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(out, f, indent=2)
    atomic_replace(tmp, _LEDGER_SEED_PATH)


@_seed_rmw
def claim_unvenued_rows(venue=_CURRENT):
    """Rows written before books were per venue (seed_ledger --absorb, older
    zero rows) carry no venue and would read as the bot's on EVERY bound venue
    — close-all would then close the same quantity on a second venue, out of
    the user's position there. Each is claimed, once, for the venue it belongs
    to:
      - one venue bound: that venue (the row was written for the only one);
      - several: the venue every logged fill of that symbol names
        (orders.jsonl `exchange`). The current route is not evidence — it may
        have moved since. No fill, or fills on two venues: the row is parked
        as "?" — no venue's book reads it (the bot's old share there is left
        alone, never sold on the wrong venue) — and said once.
    A newer row of the same symbol on the claimed venue wins.
    Not in a process started for one account (BLAVE_ACCOUNT): it sees its own keys only and would claim
    every row for itself; the rows were claimed before the machine had a second account."""
    if os.environ.get("BLAVE_ACCOUNT"):
        return
    venue = _resolve_venue(venue)
    if not venue:
        return
    seed = _load_ledger_seed()
    rows = seed['symbols']
    old = [k for k, r in rows.items() if r['venue'] is None]
    if not old:
        return
    bound = _bound_venues(venue)
    fills = _fill_venues() if len(bound) > 1 else None
    parked = []
    for k in old:
        r = rows.pop(k)
        if fills is None:
            v = venue
        else:
            seen = fills.get(r['symbol'], set())
            v = next(iter(seen)) if len(seen) == 1 and next(iter(seen)) in bound else None
        if v is None:
            rows[_seed_key(r['symbol'], '?')] = {**r, 'venue': '?'}
            parked.append(r['symbol'])
            continue
        key = _seed_key(r['symbol'], v)
        if key in rows and rows[key]['ts'] >= r['ts']:
            continue
        rows[key] = {**r, 'venue': v}
    _save_ledger_seed(seed)
    logging.info(f"[ledger] rows without a venue claimed: {sorted(old)}; parked: {parked}")
    if parked:
        guard.audit('ledger_row_parked', symbols=parked, bound=sorted(bound))
        _record_order_error(','.join(sorted(parked)), '*', "ledger: an old book row doesn't say "
                            "which exchange it is on, and the fills don't either — Blave leaves "
                            "that position alone on every exchange; reseed the book to hand it back")


def _bound_venues(venue):
    """The venues this machine has bound — the one it trades on included."""
    try:
        from lib.venue_wiring import official_venues, read_env
        return set(official_venues(read_env())) | {venue}
    except Exception:
        return {venue}


def _fill_venues(strict=False):
    """{symbol: {exchange, …}} over every fill logged in orders.jsonl. strict: raises when it cannot be read."""
    out = {}
    try:
        with open(_ORDERS_LOG_PATH, encoding='utf-8', errors='replace') as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and e.get('symbol') and (e.get('account') or e.get('exchange')):
                    out.setdefault(e['symbol'], set()).add(e.get('account') or e['exchange'])
    except FileNotFoundError:
        pass
    except OSError:
        if strict:
            raise
    return out


def seed_ledger(get_positions_fn, absorb=False, get_qty_fn=None, venue=_CURRENT):
    """One-time baseline for the self-ledger. Two modes — picking the wrong
    one on an account that HOLDS positions trades real money, so the default
    is the one that never touches what the user already owns:

    Default (absorb=False, "fresh start"): everything currently on the
    account belongs to the USER — the bot starts from a zero book and only
    ever manages what it buys from now on. THE mode for the feature's target
    user (has manual positions, wants the bot to leave them alone). Caveat
    the caller must surface: if the BOT also holds live positions at seed
    time, they become the user's — the bot will re-buy its full target on
    top (doubled exposure). Flatten the bot's own positions first.

    absorb=True: the account's current position is 100% BOT-owned as of now.
    Only correct on an account with NO manual positions mixed in (e.g.
    migrating a bot-only machine without closing anything) — on a mixed
    account this adopts the user's manual positions into the bot's book, and
    the bot will later trade them away. get_positions_fn is only called in
    this mode.

    Either mode replaces THIS ACCOUNT's whole book and forgets every fill of it
    recorded before now — a deliberate, explicit action, never called automatically by
    reconcile(); the machine's other accounts keep theirs. A seed file that cannot be
    read raises and nothing is written. To reset only SOME symbols (e.g. after a flatten), use
    zero_ledger_symbols() instead.

    get_qty_fn (absorb only): () -> {symbol: signed base qty}. An absorbed
    row needs the QUANTITY adopted, not just its value today — without it the
    row is a legacy USD-only row (see ledger_book) and closes at the mark
    until it is first flat. lib.venue_wiring.auto_position_qty is the auto-
    wired reader; a lot-based account's `size` already is its quantity.

    Returns the seeded {symbol: signed_size} ({} for fresh start) for the
    caller to show the user.
    """
    guard.mark_money_process()  # writes the ledger: Stop in the chat never kills this process (lib/guard)
    now = datetime.utcnow().isoformat()
    venue = _resolve_venue(venue)
    symbols = {}
    if absorb:
        qtys = (get_qty_fn() or {}) if get_qty_fn else {}
        for symbol, pos in (get_positions_fn() or {}).items():
            size = float(pos.get('size', 0) or 0)
            side = pos.get('side')
            signed = size if side == 'long' else (-size if side == 'short' else 0.0)
            qty = qtys.get(symbol)
            # a quantity on the other side of the value is not this position
            if qty is not None and float(qty) * signed <= 0:
                qty = None
            symbols[_seed_key(symbol, venue)] = {
                'size': signed, 'qty': float(qty) if qty is not None else None,
                'ts': now, 'venue': venue, 'symbol': symbol}
    # 'seeded_at' cuts off history for EVERY symbol, incl. ones with no row —
    # pre-seed orders.jsonl history must never leak into the ledger
    # which account each venue's book belongs to outlives a re-seed: fills from
    # here on are still that account's (book_account_check); so does each venue's
    # last reset (_sent_before_reset)
    with _seed_lock():
        _save_ledger_seed(_with_baseline(_load_ledger_seed(), venue, symbols, {}, now))
    return {v['symbol']: v['size'] for v in symbols.values()}


@_seed_rmw
def zero_ledger_symbols(symbols, venue=_CURRENT):
    """Reset the self-ledger baseline to flat, timestamped now, for exactly
    these symbols — every OTHER symbol's seed and accumulated history is left
    untouched. Use after closing a real position OUTSIDE the normal target-vs-
    ledger diff (flatten/close-all: manager/flatten.py) — those closes get
    logged to manager/orders.jsonl too, and without this they would be summed
    into ledger_positions() as if they were an ordinary bot trade, driving the
    ledger to a phantom position it never actually held (see
    references/manager.md § self_ledger — the flatten interaction). No-op
    (creates a zeroed entry) for a symbol with no prior seed. Safe to call even
    when self_ledger is currently off — the seed file just sits unused until
    it's turned on, and by then this IS the correct baseline.
    Raises, nothing written, when the seed is there and cannot be read.
    """
    guard.mark_money_process()  # writes the ledger: Stop in the chat never kills this process (lib/guard)
    if not symbols:
        return
    venue = _resolve_venue(venue)
    seed = _load_ledger_seed()
    now = datetime.utcnow().isoformat()
    for symbol in symbols:
        seed['symbols'][_seed_key(symbol, venue)] = {'size': 0.0, 'qty': 0.0, 'ts': now,
                                                     'venue': venue, 'symbol': symbol}
    _save_ledger_seed(seed)


def _row_signed(row):
    row = row or {}
    size = float(row.get('size') or 0)
    side = row.get('side')
    return size if side in ('long', 'buy') else (-size if side in ('short', 'sell') else 0.0)


def _spot_holding(sym):
    """Base units of `sym`'s coin in the bound venue's spot wallet. Raises when
    it can't be read — the baseline then waits a round (a spot row without a
    quantity can never be sold, lib.venue_wiring._spot_legacy_refused)."""
    import importlib
    from lib.venue_wiring import _spot_base, detect_venue, read_env
    env = read_env()
    order = importlib.import_module(f"lib.order_{venue_of(detect_venue(env))}")
    return float(order.get_spot_balances(env).get(_spot_base(sym), 0.0))


def _row_signed(row):
    row = row or {}
    size = float(row.get('size') or 0)
    side = row.get('side')
    return size if side in ('long', 'buy') else (-size if side in ('short', 'sell') else 0.0)


def _funded_states_unreadable(config):
    """Funded strategies whose state.json is on disk but can't be parsed this
    round (half-written, corrupt): aggregate_portfolio skips them, so the target
    silently lacks their position. Not counted: a strategy that never ran (no
    file), and a parsed state with no `symbol` — aggregate_portfolio skips that
    one by design every round (a Type C portfolio strategy writes no
    single-symbol state; lib/runner's Type C live branch only writes stats), so
    it is never a position of a single symbol here and waiting on it would
    never end. Unreadable = _read_state's rule (a field of the wrong type too); an amount that
    is not a number ≥ 0 counts as well (its share is held like an unreadable state's)."""
    exchanges = (config or {}).get('exchanges') or {}
    bad = []
    for name, amt in strategy_amounts(config).items():
        if not amt or not exchanges.get(name):
            continue
        if not _amount_ok(amt):
            bad.append(name)
            continue
        try:
            if _read_state(name)[1]:
                bad.append(name)
        except FileNotFoundError:
            continue
    return sorted(bad)


def _state_unreadable(state):
    """Why a parsed state.json cannot be traded from, or None (spec reconciler-bad-files §1.1): not
    an object, or a field of the wrong type — Type C (`weights` present) a weight that is no number,
    else a `symbol` that is not text or a `position` that is no number. A NaN `position` is a NaN
    signal (aggregate_portfolio holds it), and a missing `symbol` a state aggregation skips: neither
    is this."""
    if not isinstance(state, dict):
        return 'not an object'
    weights = state.get('weights')
    if weights is not None:
        if not isinstance(weights, dict):
            return 'weights is not an object'
        for w in weights.values():
            try:
                float(w)
            except (TypeError, ValueError):
                return 'a weight is not a number'
        return None
    if state.get('symbol') is not None and not isinstance(state['symbol'], str):
        return 'symbol is not text'
    if 'position' in state:
        try:
            float(state['position'])
        except (TypeError, ValueError):
            return 'position is not a number'
    return None


def _read_state(name):
    """(state, why) for strategies/<name>/state.json: why is None for a state that can be traded
    from, else why not (it cannot be read after load_json's retry, cannot be parsed, is empty, or
    _state_unreadable). Raises FileNotFoundError when there is none."""
    path = f'strategies/{name}/state.json'
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    try:
        state = load_json(path)
    except FileNotFoundError:
        raise
    except Exception as e:
        return None, f'{type(e).__name__}: {str(e)[:80]}'
    return state, _state_unreadable(state)


def _venue_quantize(venue, key, qty, lots):
    """Floor an unsigned BASE quantity to what the venue can trade; below its
    minimum → 0. Lot-based rows → whole lots.

    Swap: floored to lib.venue_wiring._lot_base (one step in BASE units, the
    contract value already applied — the unit every official lib's sizing uses),
    then format_qty only as the minimum gate. Its return value is never used:
    OKX and Gate.io return CONTRACTS there (0.035 BTC comes back as "3.5" /
    "350"), and each lib's docstring says the same. Spot: format_spot_qty floors
    to the spot step and returns BASE units on every official lib."""
    import importlib
    import math
    if lots:
        return float(math.floor(qty + 1e-9))
    from lib.venue_wiring import _lot_base, read_env
    env = read_env()
    order = importlib.import_module(f"lib.order_{venue_of(venue)}")
    sym, market = split_key(key)
    if market == 'spot':
        try:
            out = order.format_spot_qty(env, sym, qty)
        except ValueError:
            return 0.0
        return float(out) if out else 0.0
    lot = _lot_base(order, env, sym)
    if not lot > 0:
        raise ValueError(f"{sym}: no lot size from lib.order_{venue}")
    q = float(f"{math.floor(qty / lot + 1e-9) * lot:.12g}")
    if q <= 0:
        return 0.0
    try:
        ok = order.format_qty(env, sym, q)
    except ValueError:
        return 0.0
    return q if ok else 0.0


_baseline_seen = None  # the held set the previous round saw, for the two-read confirmation


# a wait that no amount of waiting ends by itself (confirming / inflight / unconfigured do)
_STUCK_REASONS = ('state_unreadable', 'error', 'qty_mismatch', 'no_venue')
_BASELINE_FALLBACK_ROUNDS = 3
_BASELINE_FALLBACK_S = 600
_baseline_wait = None  # {'reason', 'since', 'rounds'} of the current stuck wait
_baseline_error_told = False


def _baseline_stuck(waiting):
    """True once the baseline has waited on the same non-transient reason for
    _BASELINE_FALLBACK_ROUNDS rounds AND _BASELINE_FALLBACK_S seconds."""
    global _baseline_wait
    reason = (waiting or {}).get('reason')
    if reason not in _STUCK_REASONS:
        _baseline_wait = None
        return False
    now = time.time()
    if not _baseline_wait or _baseline_wait['reason'] != reason:
        _baseline_wait = {'reason': reason, 'since': now, 'rounds': 0}
    _baseline_wait['rounds'] += 1
    stuck = (_baseline_wait['rounds'] >= _BASELINE_FALLBACK_ROUNDS
             and now - _baseline_wait['since'] >= _BASELINE_FALLBACK_S)
    if stuck:
        _baseline_wait = None
    return stuck


class _BaselineWait(Exception):
    def __init__(self, reason, symbol):
        super().__init__(reason)
        self.reason, self.symbol = reason, symbol


# account notional up to this × the target notional (same side) is adopted whole
_ADOPT_WHOLE_RATIO = 1.5


def _auto_baseline(target, actual, config, fallback=False):
    """Write the book's baseline on the first round of the own-positions rule
    (a machine from before it, or a lost seed). None = written, reconcile
    normally; otherwise {'reason', 'symbols'} for the snapshot's
    `needs_baseline`, and this round stays read-only.

    Such a machine has been reading the WHOLE account as its own, so its bot
    and manual positions are mixed. The bot's share of each symbol is taken as
    min(|account|, |target|) when the two are on the SAME side (Wei 2026-09-23)
    — the most a strategy can own of what is there — and the rest is the
    user's. Everything else is the user's: a symbol no funded strategy trades
    (a removed strategy's leftover included), a flat target, and an account on
    the other side of its target (a short under a long target: the bot owns 0
    and buys its target from there). Nothing in this rule ever sells: the
    adopted cost is never above the target.

    How much of the quantity (Wei 2026-09-23): up to _ADOPT_WHOLE_RATIO × the
    target's notional, the WHOLE account quantity is the bot's (a profitable
    bot position is worth more than its target; splitting it would leave the
    bot's own last lot to the user). Above that, the target's share, floored to
    the venue step in base units (_venue_quantize); the rest is the user's. A
    venue that reports no quantity (a dict-contract lib) gets a legacy row.

    The decision is permanent, so it waits for inputs it can trust: the
    portfolio is configured, every funded strategy's state is readable, every
    quantity read succeeds, and two rounds in a row saw the same positions (an
    empty or short answer from the venue would make the bot's own positions the
    user's for good). TWAP / chase in flight waits too — seeding now would
    double-count their fills.

    fallback=True (reconcile, after _baseline_stuck): a wait that would never
    end is not waited out — a read-only machine sends no exit either. Every
    symbol whose inputs are fine is decided as above; a symbol whose quantity
    can't be read, and an unreadable strategy's position, are left to the user
    (never guessed as the bot's), recorded in the audit line and one order
    error.

    Only this account's part of the seed is written (_with_baseline). A file that
    cannot be parsed is set aside as .corrupt; one that cannot be read (locked) is
    left alone and the round waits."""
    global _baseline_seen

    def wait(reason, symbols=(), **kw):
        return {'reason': reason, 'symbols': list(symbols), **kw}

    try:
        _load_ledger_seed()
    except LedgerSeedBroken:
        pass
    except OSError as e:   # locked: the baseline may be there
        return wait('error', error=f"{_LEDGER_SEED_PATH}: {type(e).__name__}")
    try:
        from lib.execute import list_inflight
        if list_inflight():
            return wait('inflight')
    except Exception as e:
        return wait('error', error=str(e)[:200])
    if not portfolio_configured():
        return wait('unconfigured')
    held = {k: _row_signed(a) for k, a in (actual or {}).items() if _row_signed(a)}
    seen = sorted((k, _sign(v)) for k, v in held.items())
    if seen != _baseline_seen:
        _baseline_seen = seen
        return wait('confirming')
    bad = _funded_states_unreadable(config)
    # a broken strategy's own symbol waits alone (known from stats.json /
    # strategy.py); only a strategy whose symbol can't be found holds everything
    pending, unknown = {}, []
    for name in bad:
        key = _strategy_key(name)
        if key:
            pending[key] = name
        else:
            unknown.append(name)
    if unknown and not fallback:
        return wait('state_unreadable', unknown)
    venue = book_venue()
    now = datetime.utcnow().isoformat()
    rows, left = {}, {}
    qty_of = _qty_reader()
    try:
        for k, a_s in held.items():
            if k in pending:
                continue
            try:
                row = _adopt_row(k, a_s, (target or {}).get(k), actual[k], venue, now, qty_of)
            except Exception as e:
                if not fallback:
                    raise
                left[k] = (e.reason if isinstance(e, _BaselineWait) else f"{type(e).__name__}: {e}")[:120]
                continue
            if row:
                rows[_seed_key(k, venue)] = row
        waiting = {_seed_key(k, venue): {'strategy': n, 'since': now} for k, n in pending.items()}
        with _seed_lock():
            if book_ready(config):
                return wait('confirming')   # it reads again, with this account's baseline in it
            try:
                doc = _with_baseline(_load_ledger_seed(), venue, rows, waiting, now)
            except LedgerSeedBroken as e:
                doc = _with_baseline(_no_seed(), venue, rows, waiting, now)
                logging.error(f"[ledger] {e} — set aside as .corrupt; {venue} takes a new baseline")
                guard.audit('ledger_seed_corrupt', venue=venue, kept=_LEDGER_SEED_PATH + '.corrupt')
                atomic_replace(_LEDGER_SEED_PATH, _LEDGER_SEED_PATH + '.corrupt')
            _save_ledger_seed(doc)
    except _BaselineWait as e:
        return wait(e.reason, [e.symbol])
    except Exception as e:
        return wait('error', error=f"{type(e).__name__}: {e}"[:200])
    _baseline_seen = None
    adopted = {v['symbol']: {'size': round(v['size'], 2), 'qty': v['qty']} for v in rows.values()}
    guard.audit('ledger_baseline', venue=venue, adopted=adopted, held=sorted(held),
                **({'pending': sorted(pending)} if pending else {}),
                **({'fallback': True, 'left_to_user': left, 'symbol_unknown': unknown}
                   if fallback else {}))
    logging.warning(f"[ledger] baseline written for {venue}: the bot owns {adopted or 'nothing'}; "
                    f"waiting on {sorted(pending) or 'nothing'}; everything else on the account "
                    f"({sorted(held)}) is the user's and is never traded")
    if fallback:
        _record_order_error('*', venue, "ledger: Blave waited and could not read "
                            f"{sorted(left) + sorted(unknown)} (for a strategy: nor tell which coin "
                            "it trades) — those positions are left to you (never traded by Blave); "
                            "everything else trades normally again")
    return None


def _sign(x):
    return 1 if x > 0 else (-1 if x < 0 else 0)


def _qty_reader():
    """One auto_position_qty read per decision, lazily: (sym) -> signed base
    qty, 0.0 when not held, None when the venue reports no quantity."""
    cache = []

    def qty_of(sym):
        if not cache:
            from lib.venue_wiring import auto_position_qty
            cache.append(auto_position_qty())
        return None if cache[0] is None else (cache[0].get(sym) or 0.0)
    return qty_of


def _adopt_row(k, a_s, t, actual_row, venue, now, qty_of):
    """The bot's share of one held symbol under the migration rule
    (_auto_baseline), as a seed row — or None when it owns none of it.
    Raises _BaselineWait / the read's own error when it can't be decided."""
    t = t or {}
    t_s = _row_signed(t)
    if a_s * t_s <= 0:
        return None
    lots = native_units(t.get('asset_spec'), t.get('exchange'),
                        (actual_row or {}).get('exchange'), actual=actual_row)
    sym, market = split_key(k)
    q = a_s if lots else _spot_holding(sym) if market == 'spot' else qty_of(sym)
    if q is not None and float(q) * a_s <= 0:
        raise _BaselineWait('qty_mismatch', k)  # the quantity read disagrees with the position read
    if q is not None and venue is None and not lots:
        raise _BaselineWait('no_venue', k)
    # cost is never above the target: the round after never sells what was adopted
    size = _sign(a_s) * min(abs(a_s), abs(t_s))
    if q is None:  # a venue that reports no quantity: legacy row, as before
        return {'size': size, 'qty': None, 'ts': now, 'venue': venue, 'symbol': k}
    if abs(a_s) <= _ADOPT_WHOLE_RATIO * abs(t_s):
        # close to the target: the whole position is the bot's (Wei 2026-09-23) —
        # a profitable bot position is worth more than its target, and splitting
        # it would leave the bot's own last lot to the user. Already whole lots.
        qq = abs(float(q))
    else:
        # 12 significant digits first: 0.0014 × 50/70 is 0.000999…, and a
        # step floor would take a whole lot off it (same reason as _ledger_walk)
        raw = float(f"{abs(float(q)) * abs(t_s) / abs(a_s):.12g}")
        qq = _venue_quantize(venue, k, raw, lots)
        if qq <= 0:
            return None
        size = a_s * qq / abs(float(q))
    return {'size': size, 'qty': _sign(a_s) * qq, 'ts': now, 'venue': venue, 'symbol': k}


def _strategy_key(name):
    """The book key ("SYM" / "SYM@spot") a strategy trades, without its
    state.json: stats.json (written on every run), else strategy.py's SYMBOL
    constant. None when neither says."""
    sym = None
    try:
        sym = (load_json(f'strategies/{name}/stats.json') or {}).get('symbol')
    except (OSError, ValueError, AttributeError):
        pass
    if not sym:
        try:
            m = _SYMBOL_RE.search(_strategy_source(name))
            sym = m.group(1) if m else None
        except (OSError, ValueError):
            sym = None
    if not sym or not isinstance(sym, str):
        return None
    config = load_portfolio_config()
    sym = execution_symbol(name, sym.replace('-', '').upper(), config)
    return market_key(sym, _paper_tw_market((config.get('exchanges') or {}).get(name), sym,
                                            strategy_market(name)))


def _pending_symbols(venue):
    """Symbols waiting in the seed's `pending` — this venue's (None: every venue's)."""
    venue = _book_key(venue)
    out = set()
    for pk in (_load_ledger_seed().get('pending') or {}):
        v, sym = pk.split('|', 1) if '|' in pk else (None, pk)
        if venue is None or v == venue:
            out.add(sym)
    return out


_SYMBOL_RE = re.compile(r'^\s*SYMBOL\s*=\s*["\']([^"\']+)["\']', re.M)
_pending_seen = {}  # pending key -> the side seen last round (two reads before deciding)


def resolve_pending(target, actual, config):
    """Symbols the baseline left waiting on a strategy whose state was
    unreadable (seed `pending`). Each is decided by the migration rule once its
    strategy reads again and two rounds saw the same side — the strategy's own
    position is then adopted, not bought a second time. Returns the keys of
    this venue still waiting: reconcile keeps them out of both sides of the
    diff, like a signal-gated symbol."""
    venue = book_venue()
    seed = _load_ledger_seed()
    mine = {pk: info for pk, info in (seed.get('pending') or {}).items()
            if (pk.split('|', 1)[0] if '|' in pk else None) == venue}
    if not mine:
        return set()
    unread = set(_funded_states_unreadable(config))
    still, done = set(), {}
    now = datetime.utcnow().isoformat()
    qty_of = _qty_reader()
    for pk, info in mine.items():
        sym = pk.split('|', 1)[1] if '|' in pk else pk
        if (info or {}).get('strategy') in unread:
            still.add(sym)
            continue
        a_s = _row_signed((actual or {}).get(sym))
        if _pending_seen.get(pk) != _sign(a_s):
            _pending_seen[pk] = _sign(a_s)
            still.add(sym)
            continue
        try:
            row = _adopt_row(sym, a_s, (target or {}).get(sym), (actual or {}).get(sym),
                             venue, now, qty_of) if a_s else None
        except Exception as e:
            logging.warning(f"[ledger] {sym}: pending baseline not decided yet ({e})")
            still.add(sym)
            continue
        done[pk] = row or {'size': 0.0, 'qty': 0.0, 'ts': now, 'venue': venue, 'symbol': sym}
    if done:
        with _seed_lock():
            seed = _load_ledger_seed()  # re-read under the lock: the decision above took reads
            # one dropped meanwhile (an unbind's reset) stays dropped
            done = {pk: row for pk, row in done.items() if pk in seed['pending']}
            for pk, row in done.items():
                seed['pending'].pop(pk, None)
                _pending_seen.pop(pk, None)
                seed['symbols'][pk] = row
            if done:
                _save_ledger_seed(seed)
        if done:
            decided = {r['symbol']: {'size': round(r['size'], 2), 'qty': r['qty']} for r in done.values()}
            guard.audit('ledger_baseline_pending', venue=venue, decided=decided)
            logging.warning(f"[ledger] waited-on symbols decided for {venue}: {decided}")
    return still


def _ledger_walk(venue=_CURRENT):
    """({symbol: {'qty', 'cost', 'legacy'}}, notes) — the seed baseline plus
    every fill logged after it, replayed in file order. `notes` is what the
    replay had to decide on its own, for the adoption report.

    Two leg formats. One carrying `signed_qty` was written by this build: an
    add grows qty and cost together, a reduce shrinks cost BY THE SHARE OF QTY
    SOLD (average cost — not by what the sale fetched, which is where the old
    book went wrong), so both reach zero together. One without it predates the
    quantity book: cost moves by `signed_diff` exactly as it always did, so the
    book a machine wakes up with after updating is the book it went to sleep
    with and the update itself never trades; its qty is `executed_qty` signed
    like `signed_diff` — the exchange-confirmed fill, a record, not a guess.

    LEGACY row = a position whose quantity cannot be known: a non-zero seed
    row without `qty` (seed_ledger --absorb from an older build), a fill with
    no `executed_qty` (hand-written place_order returning None), or a replay
    whose qty and cost ended up on opposite sides (the old close oversold into
    a manual holding). Never estimated — such a row keeps the old USD
    arithmetic and the wiring keeps sizing it at the mark, until it is next
    flat or reconcile closes it and writes it off; from there it is a quantity
    row like any other.

    Lot-based rows (capital) need no case of their own: signed_diff and
    executed_qty are both LOTS there, so qty == cost and the share sold is the
    lot count.
    """
    seed = _load_ledger_seed()
    book, notes = {}, {}
    month_fns = {}

    def _row(symbol):
        return book.setdefault(symbol, {'qty': 0.0, 'cost': 0.0, 'legacy': False,
                                        'gross': 0.0, 'netted': 0.0})

    def _month_fn(exchange):
        if exchange not in month_fns:
            month_fns[exchange] = _contract_month_fn(exchange)
        return month_fns[exchange]

    def _note(symbol, **kw):
        notes.setdefault(symbol, {}).update(kw)

    # one venue's book: its own rows and fills, plus rows from before books were
    # per venue (no venue at all). The latest row of a symbol is its baseline.
    venue = _resolve_venue(venue)
    if venue:
        _settle_reset_todo(venue)
    if venue and not _covered(seed, venue):
        raise RuntimeError(f"{venue} has no baseline yet (the ledger seed was lost)")
    reset_at = seed.get('venue_reset', {}).get(venue, '') if venue else ''
    seeded_at = _seed_cutoff(seed, venue)
    base = {}
    for srow in seed['symbols'].values():
        if venue is not None and srow['venue'] not in (None, venue):
            continue
        if srow['venue'] is None and srow['ts'] < seed['account_seeded_at'].get(venue, ''):
            continue  # this account's baseline was taken after it
        if reset_at and srow['ts'] <= reset_at:
            continue  # written for the account that was bound here before
        prev = base.get(srow['symbol'])
        if prev is None or srow['ts'] >= prev['ts']:
            base[srow['symbol']] = srow

    for symbol, srow in base.items():
        r = _row(symbol)
        r['cost'] = srow['size']
        if srow['qty'] is not None:
            r['qty'] = srow['qty']
            r['gross'] = abs(srow['qty'])
        elif abs(srow['size']) > 1e-9:
            r['legacy'] = True
            _note(symbol, old_format=True, legacy='seed row has no qty')
        if _month_fn(srow['venue'] or venue):
            _months_seed(r, srow)

    def _tol(r):
        return max(1e-12, 1e-9 * r['gross'])

    def _settle(symbol, r):
        """Between fills of THIS build and at the end — never between old-
        format fills, whose running total must stay exactly the old book."""
        if r['legacy']:
            return
        flat_qty = abs(r['qty']) <= _tol(r)
        if flat_qty and abs(r['cost']) > 1e-9:
            # the bot holds none of it, so it cannot have cost anything: the
            # phantom the old close left behind (sold everything, booked less)
            _note(symbol, phantom_cost_dropped=round(r['cost'], 2))
            r['qty'] = r['cost'] = 0.0
        elif flat_qty:
            r['qty'] = r['cost'] = 0.0
        if flat_qty:
            r['netted'] = 0.0
            if 'months' in r:
                r['months'], r['guess'] = {}, False
        elif r['qty'] * r['cost'] < 0:
            r['legacy'] = True
            _note(symbol, legacy='qty and cost on opposite sides')

    try:
        with open(_ORDERS_LOG_PATH, encoding='utf-8', errors='replace') as f:
            lines = f.readlines()
    except FileNotFoundError:
        lines = []  # brand-new machine: no fills yet, legitimately empty
    except OSError:
        # an EXISTING-but-unreadable book must not silently collapse to the
        # seed baseline — reconcile would re-buy the entire target on top of
        # real positions (2026-08-20 audit #3). Raise; reconcile's error path
        # surfaces it (Telegram + retreat), no orders placed.
        raise

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # said, and trading stopped, by reconcile (_check_order_log)
        symbol = entry.get('symbol') if isinstance(entry, dict) else None
        if not symbol:
            continue
        # entries at/before this symbol's cutoff are already inside its
        # baseline. Per-symbol ts (zero_ledger_symbols) wins over the global
        # seeded_at, so zeroing one symbol never discards another symbol's
        # history — and seeded_at covers symbols flat at seed time, whose
        # pre-seed history must be excluded too (measured live 2026-08-20).
        if venue is not None and (entry.get('account') or entry.get('exchange')) not in (None, venue):
            continue  # another venue's (or exchange account's) fill: never this book's position
        if reset_at and str(entry.get('ts') or '') <= reset_at:
            continue  # the previous account's fill on this venue
        cutoff = base.get(symbol, {}).get('ts') or seeded_at
        if cutoff and str(entry.get('ts') or '') <= cutoff:
            continue
        for leg in entry.get('legs') or []:
            try:
                d = float(leg.get('signed_diff') or 0)
                sq = leg.get('signed_qty')
                new_fmt = sq is not None
                if new_fmt:
                    sq = float(sq)
                elif leg.get('executed_qty') is not None and d:
                    sq = _sign(d) * abs(float(leg['executed_qty']))
            except (TypeError, ValueError):
                continue
            if not d and not sq:
                continue
            r = _row(symbol)
            before = r['qty']
            if not new_fmt:
                _note(symbol, old_format=True)
                if sq is None and not r['legacy']:
                    r['legacy'] = True
                    _note(symbol, legacy='a fill has no executed_qty')
            else:
                _settle(symbol, r)
            if sq is not None:
                r['gross'] += abs(sq)

            if r['legacy'] or not new_fmt:
                r['cost'] += d
                if sq is not None:
                    r['qty'] += sq
                if abs(r['cost']) < 1e-9:
                    # flat in the old book. Whatever quantity the replay still
                    # shows is what the old close stranded on the account; the
                    # bot stopped counting it as its own then, and adopting it
                    # now would sell coins the user has been looking at as
                    # theirs. Reported, not traded.
                    if not r['legacy'] and abs(r['qty']) > _tol(r):
                        _note(symbol, stranded_qty_not_adopted=r['qty'])
                    r['qty'] = r['cost'] = 0.0
                    r['legacy'] = False
            elif r['qty'] == 0 or r['qty'] * sq > 0:
                r['qty'] += sq
                r['cost'] += d
                # the part of this entry that netted into the user's opposite
                # position on a one-way account (lib.venue_wiring._netted_room)
                try:
                    r['netted'] += min(abs(sq), abs(float(leg.get('netted_qty') or 0)))
                except (TypeError, ValueError):
                    pass
            elif abs(sq) <= abs(r['qty']) + _tol(r):
                r['cost'] -= r['cost'] * min(1.0, abs(sq) / abs(r['qty']))
                r['qty'] += sq
                if leg.get('netted_exit'):
                    r['netted'] = max(0.0, r['netted'] - abs(sq))
                r['netted'] = min(r['netted'], abs(r['qty']))
            else:
                # sold through zero: the excess opens the other side at this
                # fill's own price
                over = sq + r['qty']
                r['cost'] = d * (over / sq)
                r['qty'] = over
                r['netted'] = 0.0
            fn = _month_fn(entry.get('exchange') or venue)
            if fn:
                _months_step(r, before, sq, fn(leg.get('resolved_symbol')), entry.get('ts'))

    for symbol, r in book.items():
        _settle(symbol, r)
    # 12 significant digits: 0.003 + 0.007 is 0.009999999999999998 in floats,
    # and an order lib flooring THAT to a 0.001 step closes 0.009 of a 0.01
    # position. Far finer than any venue's step, far coarser than the noise.
    out = {}
    for k, r in book.items():
        out[k] = {'qty': float(f"{r['qty']:.12g}"), 'cost': r['cost'],
                  'legacy': r['legacy'], 'netted': float(f"{r['netted']:.12g}")}
        if 'months' in r:
            out[k]['months'] = {m: float(f"{q:.12g}") for m, q in r['months'].items()}
            out[k]['guess'] = r['guess']
    return out, notes


# ── contract months (TW futures) ─────────────────────────────────────────────
# A futures book row also says which contract month its lots are in, so the bot
# closes and counts only its own month (the user's other months are theirs) and
# a cash settlement can be booked (settle_expired_months). The month comes from
# each fill's `resolved_symbol` (群益 TX2610, 統一 TXFJ6) through the venue
# account lib's contract_month(); a venue without one (crypto) has no months
# and its rows are exactly what they were. A lot with no recorded month (a fill
# from before resolved_symbol, a seed row) is put in the front month at its
# timestamp and the row marked `guess`: a guessed month is never used to call
# another month the user's (book_months_of answers None for it), only to see a
# settlement that left the account holding nothing of that root.

def _contract_month_fn(venue):
    if not venue_traits.has(venue_of(venue), 'hand_wired'):
        return None
    import importlib
    try:
        return getattr(importlib.import_module(f"lib.account_{venue_of(venue)}"), 'contract_month', None)
    except ImportError:
        return None


def _front_ym_at(ts):
    from lib import president_contracts as tw
    try:
        at = datetime.fromisoformat(str(ts)).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        at = None
    return tw.front_ym(at)


def _months_seed(r, srow):
    r['months'], r['guess'] = {}, False
    if abs(r['qty']) <= 1e-9 or r['legacy']:
        r['guess'] = bool(r['legacy'])
        return
    months = srow.get('months') or {}
    if months and abs(sum(months.values()) - r['qty']) <= 1e-9:
        r['months'] = dict(months)
    else:
        r['months'], r['guess'] = {_front_ym_at(srow['ts']): r['qty']}, True


def _months_step(r, before, q, month, ts):
    """Move one fill of `q` lots (month = the contract it filled in, None if not
    recorded) into r['months'], after r['qty'] went from `before` to its value."""
    tol = 1e-9
    after = r['qty']
    months = r.setdefault('months', {})
    r.setdefault('guess', False)
    if r['legacy'] or q is None:
        r['months'], r['guess'] = {}, True  # a quantity that cannot be known has no month
        return
    if abs(after) <= tol:
        r['months'], r['guess'] = {}, False
        return
    guessed = month is None
    if abs(before) <= tol or before * after < 0:  # opened, or sold through zero
        r['months'], r['guess'] = {month or _front_ym_at(ts): after}, guessed
        return
    if before * q > 0:
        month = month or _front_ym_at(ts)
        months[month] = months.get(month, 0.0) + q
        r['guess'] = r['guess'] or guessed
    else:
        # a close takes from the month it was sent to, then from the others
        take = abs(q)
        for m in ([month] if month in months else []) + sorted(k for k in months if k != month):
            t = min(take, abs(months[m]))
            months[m] -= t if months[m] > 0 else -t
            take -= t
            if take <= tol:
                break
    gap = after - sum(months.values())
    if abs(gap) > tol:
        m = max(months, key=lambda k: abs(months[k])) if months else _front_ym_at(ts)
        months[m] = months.get(m, 0.0) + gap
        r['guess'] = True
    r['months'] = {m: v for m, v in months.items() if abs(v) > tol}


def book_months_of(rows):
    """{symbol: {'YYYY-MM', …} | None} from ledger_positions() rows that carry
    months (TW futures) — what lib.president_contracts.bot_rows and the 群益
    read take as `book_months`. None for a row whose month was guessed, and
    for a row with no months at all (a book replayed with no venue to ask,
    book_venue() None): the calendar keeps deciding that root, as before
    months were recorded. Leaving such a row out would read as "the book
    holds none of this root" and turn the bot's own lots into manual ones."""
    out = {}
    for symbol, row in (rows or {}).items():
        if 'months' not in row or row.get('months_guess'):
            out[symbol] = None
            continue
        out[symbol] = set(row['months'])
    return out


def book_months(venue=_CURRENT, config=None):
    """book_months_of(ledger_positions(venue)), or None when there is no book to
    ask (the account-read mode, no baseline yet, an unreadable book)."""
    try:
        config = load_portfolio_config() if config is None else config
        if not (own_positions_only(config) and book_ready(config)):
            return None
        return book_months_of(ledger_positions(venue))
    except Exception as e:
        logging.warning(f"[ledger] book months unreadable ({type(e).__name__}: {e}) — "
                        f"the calendar decides which contract months are the bot's")
        return None


def past_settlement(row, now=None):
    """True when every contract month an account row carries (`months`, TW
    futures) has passed its settlement time — such a row can vanish from the
    account without anything being wrong (cash settlement)."""
    months = (row or {}).get('months') if isinstance(row, dict) else None
    if not months:
        return False
    from lib import president_contracts as tw
    return all(tw.settled_by_time(m, now) for m in months)


def ledger_book(venue=_CURRENT):
    """{symbol: {'qty': signed base, 'cost': signed USD, 'legacy': bool}} for
    every symbol the bot holds — see _ledger_walk. A legacy row's qty is
    whatever could be replayed and must not be sized from."""
    return {k: r for k, r in _ledger_walk(venue)[0].items() if abs(r['cost']) > 1e-9}


def ledger_positions(venue=_CURRENT):
    """The bot's OWN tracked position per symbol: each symbol's seed_ledger()/
    zero_ledger_symbols() baseline plus every fill logged for it since
    (manager/orders.jsonl legs) — never the exchange's raw account position.

    A symbol with no seed at all (self_ledger turned on but seed_ledger() never
    run) sums EVERY orders.jsonl entry for it from the start of the file —
    on a flat account that is harmlessly correct, but on an account that
    already holds a live bot position it is WRONG unless every fill really is
    in that file (seed_ledger() MUST run first on an account with an existing
    position, or reconcile() re-buys the whole target on top of what already
    exists — see references/manager.md § self_ledger).

    Returns the shape get_positions_fn() returns, {symbol: {'side', 'size'}},
    where `size` is the COST in USD (what compute_diff works in — see UNIT OF
    THE BOOK above), plus 'qty' (unsigned base units; compare it to the
    account's own base size to see drift, no price involved) and
    'legacy': True on a row whose qty is not known.
    """
    out = {}
    for symbol, r in ledger_book(venue).items():
        out[symbol] = {'side': 'long' if r['cost'] > 0 else 'short',
                       'size': abs(r['cost']), 'qty': abs(r['qty']),
                       'netted': r.get('netted', 0.0)}
        if r['legacy']:
            out[symbol]['legacy'] = True
        if 'months' in r:
            # signed lots per contract month ('2026-10'); months_guess = some of
            # it has no recorded month (see _ledger_walk)
            out[symbol]['months'] = dict(r['months'])
            if r['guess']:
                out[symbol]['months_guess'] = True
    return out


# "The account no longer holds it" zeroes a book without an order, so one read
# is not enough to act on: a position endpoint that answers successfully but
# wrong (a row dropped, a read one beat behind a fill) would orphan a live
# position. The wiring reports every such read here; only a second one, at
# least one reconciler poll after the first and with no contradicting read in
# between, counts. Same file shape and helpers as state/signal_gate.json.
_ACCOUNT_SHORT_PATH = p('state/ledger_account_short.json')
_ACCOUNT_SHORT_MIN_S = 5      # manager/reconciler.py POLL_INTERVAL: never the same round
_ACCOUNT_SHORT_MAX_S = 900    # unseen for 3 heartbeat rounds = not consecutive any more


def _load_account_short():
    try:
        raw = load_json(_ACCOUNT_SHORT_PATH)
        return {str(k): {'first': float(v['first']), 'last': float(v['last'])}
                for k, v in (raw or {}).items()}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


def _save_account_short(pending):
    _keep_in_preview('the book')
    try:
        os.makedirs(os.path.dirname(_ACCOUNT_SHORT_PATH), exist_ok=True)
        tmp = _ACCOUNT_SHORT_PATH + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(pending, f, indent=2)
        atomic_replace(tmp, _ACCOUNT_SHORT_PATH)
    except OSError as e:
        logging.warning(f'ledger_account_short persist failed: {e}')


def note_account_short(symbol, short):
    """One account read for a self_ledger reduce leg: `short` = it showed less
    than the book says the bot holds. Returns True when that is CONFIRMED (see
    above) — until then the caller must not treat the book as wrong. A read
    that is not short clears the symbol."""
    pending = _load_account_short()
    now = time.time()
    seen = pending.get(symbol)
    if not short:
        if seen:
            del pending[symbol]
            _save_account_short(pending)
        return False
    first_read = not seen or now - seen['last'] > _ACCOUNT_SHORT_MAX_S
    if first_read:
        seen = {'first': now, 'last': now}
    seen['last'] = now
    pending[symbol] = seen
    _save_account_short(pending)
    return not first_read and now - seen['first'] >= _ACCOUNT_SHORT_MIN_S


def account_short_pending(symbol):
    """True while a short read of `symbol` is on file and unresolved. A record
    older than _ACCOUNT_SHORT_MAX_S is not pending any more (the same expiry
    note_account_short uses): nobody clears it when the close leg is skipped
    before the account is read, and a stale one would hold the entry back
    every round, silently, for good."""
    seen = _load_account_short().get(symbol)
    try:
        return bool(seen) and time.time() - float(seen['last']) <= _ACCOUNT_SHORT_MAX_S
    except (KeyError, TypeError, ValueError):
        return False


# A close-all that did not close a position: the pages send the user to the exchange to close it, and nothing else would
# take those lots off the book — beside the user's own of that symbol, the strategy's next exit would then sell the
# user's (Wei 12-23: what the account loses comes off the bot's book, up to all of it).
# {"watch": {"<venue>|<symbol>": {venue, symbol, side, own, at, short?, live?}}, "changes": [...]}, this account's own.
# `own` = what the account held beside the book when the close failed; None = could not be read, taken at the first read
# under the pause. A fill of the bot's moves account and book alike, so `own` stays what the user holds, and the account
# less `own` is what is left of the bot's. `short` = [first read, last read, the most any of them showed held].
# Swaps and TW futures only: a coin leaves a wallet in other ways too.
_HAND_CLOSE_PATH = p('state/hand_close.json')
_HAND_CLOSE_LOCK_PATH = p('state/hand_close.lock')
_HAND_CLOSE_LOCK_WAIT_S = 10
_HAND_CLOSE_LIVE_S = 120      # started with no read since: how long that symbol's orders wait for one
# While paused nothing waits for the second read, and a book taken to 0 by an exchange that answered "no positions" by
# mistake is bought again after the start: the reads are further apart, and no round is asked for.
_HAND_CLOSE_PAUSED_S = 60
_HAND_CLOSE_PAUSED_MAX_S = 3600   # 永豐's worker reads a flat account every 900 s (sinopac_worker.POS_FLAT_S)
_HAND_CLOSE_PART_MIN = 0.005  # a swap's size can be worked out from its value (account_okx, account_gateio): less gone is noise
_BOOK_CHANGES_MAX = 20
# Which symbols it had when it last read or was saved, for while it does not read (_hand_close_names): {symbols, of (the file it
# was), closed (the close-all that had run by then), since (when it stopped reading, None = it reads)}
_HAND_CLOSE_LAST_PATH = p('state/hand_close_last.json')
_HAND_CLOSE_UNREAD_S = 120   # how long the closes of the other symbols wait for it (Wei 12-24), as _GATE_UNREAD_MAX_S
_hand_close_last = None


def _file_stamp(path):
    """What tells a file from the next one written there; None = no file. A permission does not change it. Raises OSError."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return None
    return [st.st_mtime_ns, st.st_size, st.st_ino]


def _close_all_stamp():
    account = os.environ.get('BLAVE_ACCOUNT') or None
    return [_file_stamp(x) for x in (p('state/last_flatten.json'), f'state/accounts/{account}/last_flatten.json')]


def _load_hand_close_last():
    try:
        last = load_json(_HAND_CLOSE_LAST_PATH)
        return {'symbols': [str(s) for s in last['symbols']], 'of': last['of'], 'closed': last['closed'], 'since': _num(last.get('since'))}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def _note_hand_close_last(new):
    """Kept in this process, and in a file for the next one: refused there, a restart holds everything as if never read."""
    _keep_in_preview('the book')
    global _hand_close_last
    if new == (_hand_close_last or _load_hand_close_last()):
        _hand_close_last = new
        return
    _hand_close_last = new
    try:
        os.makedirs(os.path.dirname(_HAND_CLOSE_LAST_PATH), exist_ok=True)
        tmp = f'{_HAND_CLOSE_LAST_PATH}.{os.getpid()}.tmp'
        with open(tmp, 'w') as f:
            json.dump(new, f)
        atomic_replace(tmp, _HAND_CLOSE_LAST_PATH)
    except OSError as e:
        logging.warning(f'[ledger] {_HAND_CLOSE_LAST_PATH} not saved ({type(e).__name__}: {e})')


def _load_hand_close():
    """_read_hand_close, and what it was is noted for while it does not read."""
    try:
        of, closed = _file_stamp(_HAND_CLOSE_PATH), _close_all_stamp()   # before the read: written meanwhile = not that one
    except OSError:
        of = closed = 'unknown'
    try:
        watch, changes = _read_hand_close()
    except OSError:
        last, now = _hand_close_last or _load_hand_close_last(), time.time()
        if last and (last['since'] is None or last['since'] > now):
            _note_hand_close_last({**last, 'since': now})
        raise
    if of is not None or _hand_close_last or os.path.exists(_HAND_CLOSE_LAST_PATH):
        _note_hand_close_last({'symbols': sorted({str(r.get('symbol')) for r in watch.values()}), 'of': of, 'closed': closed, 'since': None})
    return watch, changes


def _hand_close_names():
    """While hand_close.json does not read: (the symbols it had, since when it has not read). None = not known: never read, written
    since by another process, or a close-all ran since, whose own symbols it could not note there."""
    try:
        now = [_file_stamp(_HAND_CLOSE_PATH), _close_all_stamp()]
    except OSError:
        return None
    for last in (_hand_close_last, _load_hand_close_last()):
        if last and last['since'] is not None and [last['of'], last['closed']] == now and now[0] is not None:
            return set(last['symbols']), last['since']
    return None


def _read_hand_close():
    """(watch, changes); no file = nothing noted. There and not to be read: raises OSError, so nothing is sent by it and
    nothing written over it. Broken: set aside as .corrupt-<time>, then as if nothing was noted."""
    global _hand_close_broke
    try:
        raw = load_json(_HAND_CLOSE_PATH)
    except FileNotFoundError:
        return {}, []
    except ValueError:
        raw = None
    watch, changes = (raw.get('watch', {}), raw.get('changes', [])) if isinstance(raw, dict) else (None, None)
    if not isinstance(watch, dict) or not isinstance(changes, list):
        kept = f"{_HAND_CLOSE_PATH}.corrupt-{time.strftime('%Y%m%d%H%M%S')}"
        atomic_replace(_HAND_CLOSE_PATH, kept)
        logging.error(f'[ledger] {_HAND_CLOSE_PATH} broken — set aside as {kept}: what the user closed by hand is not known')
        guard.audit('hand_close_corrupt', kept=kept)
        _hand_close_broke = True
        return {}, []
    return {k: v for k, v in watch.items() if isinstance(v, dict)}, [c for c in changes if isinstance(c, dict)]


def _save_hand_close(watch, changes):
    _keep_in_preview('the book')
    os.makedirs(os.path.dirname(_HAND_CLOSE_PATH), exist_ok=True)
    tmp = f'{_HAND_CLOSE_PATH}.{os.getpid()}.tmp'
    with open(tmp, 'w') as f:
        json.dump({'watch': watch, 'changes': changes[-_BOOK_CHANGES_MAX:]}, f, indent=2)
    of = _file_stamp(tmp)
    atomic_replace(tmp, _HAND_CLOSE_PATH)
    _note_hand_close_last({'symbols': sorted({str(r.get('symbol')) for r in watch.values()}), 'of': of, 'closed': _close_all_stamp(), 'since': None})


@contextmanager
def _hand_close_edit():
    """(watch, changes) to change in place, saved on the way out: 全部平倉 and the reconciler both write the file. Held for
    the edit alone — no other lock is taken and no account is read inside. Raises OSError (TimeoutError too)."""
    with _file_lock(_HAND_CLOSE_LOCK_PATH, _HAND_CLOSE_LOCK_WAIT_S):
        watch, changes = _load_hand_close()
        before = json.dumps([watch, changes], sort_keys=True)
        yield watch, changes
        if json.dumps([watch, changes], sort_keys=True) != before:
            _save_hand_close(watch, changes)


def _reached(held, own, qty):
    return held <= own + max(1e-9, 1e-6 * qty)


def _hand_left(b, own, held, lots):
    """What is left of the bot's book row `b` when the account holds `held` and the user's own is `own`. None = the book
    stays: nothing is gone, less than a read can be wrong by, or part of it is and whose cannot be told (contract months
    guessed or more than one, an entry that netted into the user's opposite position)."""
    qty = float(b.get('qty') or 0)
    if _reached(held, own, qty):
        return 0.0
    left = held - own
    if qty - left <= max(1e-9, (1e-6 if lots else _HAND_CLOSE_PART_MIN) * qty):
        return None
    if b.get('netted') or b.get('months_guess') or len(b.get('months') or {}) > 1:
        return None
    # 7.003 - 5.003 is 2.0000000000000004, and one like it just under a step is floored a whole step down by an order lib
    return round(left, max(0, 11 - len(str(int(held)))))


def watch_hand_closes(venue, open_rows, closed=()):
    """manager/flatten, at the end of a run: {symbol: (side, own or None)} the run left open, and the symbols it closed.
    A row from an earlier press of the same pause keeps its `own`: the user may have closed some since."""
    venue = _resolve_venue(venue)
    with _hand_close_edit() as (watch, _):
        for symbol in closed:
            watch.pop(f'{venue}|{symbol}', None)
        for symbol, (side, own) in open_rows.items():
            k = f'{venue}|{symbol}'
            old = watch.get(k) or {}
            if old.get('side') == side and old.get('own') is not None:
                continue
            if own is not None and own < -1e-9:   # the account held less than the book: whose is left is not known
                watch.pop(k, None)
            elif not symbol.endswith('@spot'):
                watch[k] = {'venue': venue, 'symbol': symbol, 'side': side, 'own': own, 'at': time.time()}


def left_by_hand(venue, symbol, b, held):
    """What is left of the bot's book row `b` when the account holds `held`, by what an earlier close-all that failed
    noted as the user's own (_hand_left). None = no such record, or the book stands. Raises OSError: not to be read."""
    venue = _resolve_venue(venue)
    row = _load_hand_close()[0].get(f'{venue}|{symbol}') or {}
    if row.get('side') != b.get('side') or row.get('own') is None:
        return None
    return _hand_left(b, float(row['own']), held, venue_traits.has(venue_of(venue), 'hand_wired'))


def note_book_change(venue, symbol, side, before, after, why):
    """The book of `symbol` changes while trading is paused, without an order's report: for the start dialog (the report's
    halt.book_changes). One row per symbol, from what it was when paused to what it is now (settle_hand_closes keeps it so).
    Never raises (False = not saved): it says what was done to the book, and the book is what counts."""
    venue = _resolve_venue(venue)
    try:
        with _hand_close_edit() as (_, changes):
            row = next((c for c in changes if (c.get('venue'), c.get('symbol'), c.get('side')) == (venue, symbol, side)), None)
            if row is None:
                row = {'venue': venue, 'symbol': symbol, 'side': side, 'from': float(before),
                       'unit': 'lots' if venue_traits.has(venue_of(venue), 'hand_wired') else 'base'}
                changes.append(row)
            row.update({'to': float(after), 'at': time.time(), 'why': why})
        return True
    except OSError as e:
        logging.warning(f'[ledger] {symbol}: the change to its book was not noted ({type(e).__name__}: {e})')
        return False


def _hand_close_read(venue, symbol, side, actual):
    """(held on that side or None, when the read began). A TW broker's is the round's own snapshot (the months the book
    holds); an exchange's is read now."""
    import importlib
    if venue_traits.has(venue_of(venue), 'hand_wired'):
        row = actual.get(symbol) or {}
        held = float(row.get('size') or 0) if row.get('side') == side else 0.0
        try:
            acct = importlib.import_module(f'lib.account_{venue_of(venue)}')
            no_data = getattr(acct, 'positions_from_no_data', None)
            return (None if not held and callable(no_data) and no_data() else held), float(acct.get_query_started_at())
        except Exception as e:
            logging.warning(f'[ledger] {symbol}: when the {venue} snapshot was read is not known ({type(e).__name__}: {e})')
            return None, 0.0
    from lib import venue_wiring
    at = time.time()
    return venue_wiring._held_base(venue_wiring.read_env(), venue, split_key(symbol)[0], side), at


def _kick_again(venue, read=True):
    """Another round within seconds, on another read (`read`: a TW broker's worker is asked for one)."""
    import importlib
    try:
        from lib.execute import _touch_kick
        _touch_kick()
        if read and venue_traits.has(venue_of(venue), 'hand_wired'):
            importlib.import_module(f'lib.order_{venue_of(venue)}')._request_snapshot_refresh()
    except Exception as e:
        logging.warning(f'[ledger] second read not asked for ({type(e).__name__}: {e})')


_hand_close_unsaved = {}   # {key: (the row on disk, the row it should be, None = gone)}: what a full disk refused


def settle_hand_closes(actual, parked, halted, venue=_CURRENT, hold=None):
    """Each round, before the book is diffed: what the user closed by hand after a close-all that failed comes off the
    book (_HAND_CLOSE_PATH). Two reads apart, as every correction by an account read, and what both show gone. Returns the
    symbols that send nothing this round: started, and what is left of the bot's lots is not known yet. A symbol waits
    _HAND_CLOSE_LIVE_S at most for a first read, _ACCOUNT_SHORT_MAX_S once one showed lots gone, and as long as the book
    refuses the write. Added to `hold` as they are found: a caller that catches an error here still has them."""
    watch, changes = _load_hand_close()
    hold = set() if hold is None else hold
    if not watch and not changes:
        return hold
    venue, now = _resolve_venue(venue), time.time()
    if venue is None or parked is None:   # None: the park file is unreadable, the round trades nothing
        return hold
    book = ledger_positions(venue)
    if changes:
        try:
            with _hand_close_edit() as (_, changes):
                for c in changes:   # a fill reported since, or another close-all, moved the book on
                    b = book.get(c.get('symbol')) or {}
                    if c.get('venue') == venue:
                        c['to'] = float(b.get('qty') or 0) if b.get('side') == c.get('side') else 0.0
                # `to` back at `from`: noted, and the process died before the book was written — it is noted again below
                changes[:] = [c for c in changes if halted and c.get('to') != c.get('from')]
        except OSError as e:
            logging.warning(f'[ledger] the start dialog keeps the last book changes ({type(e).__name__}: {e})')
    parks = _tw_parked_roots(venue) if watch else set()
    for k in set(_hand_close_unsaved) - set(watch):
        del _hand_close_unsaved[k]
    for k, disk in watch.items():
        was, old = _hand_close_unsaved.pop(k, (None, None))
        old = disk if was != disk else old   # a close-all wrote it since: its row stands
        row, kept = None, False
        if old is not None:
            row, kept = {**old, **({'short': list(old['short'])} if old.get('short') else {})}, True
            try:
                kept = _settle_hand_row(row, venue, book.get(row.get('symbol')) or {}, actual, parked, parks, halted, now, hold)
            except OSError as e:   # the book as it stands is known to be too large
                hold.add(row.get('symbol'))
                logging.error(f"[ledger] {row.get('symbol')}: what the user closed is not off the book ({type(e).__name__}: "
                              f"{e}) — nothing sent on it until it is")
        if kept and row == disk:
            continue
        try:
            with _hand_close_edit() as (rows, _):
                if rows.get(k) == disk:
                    if kept:
                        rows[k] = row
                    else:
                        del rows[k]
        except OSError as e:   # this process goes on with what it holds
            _hand_close_unsaved[k] = (disk, row if kept else None)
            logging.warning(f'[ledger] {k}: hand close progress not saved ({type(e).__name__}: {e})')
    return hold


def _settle_hand_row(row, venue, b, actual, parked, parks, halted, now, hold):
    """One row of the watch against this round's read, changed in place. False = done with it."""
    symbol, side, qty = row.get('symbol'), row.get('side'), float(b.get('qty') or 0)
    lots = venue_traits.has(venue_of(venue), 'hand_wired')
    if row.get('venue') != venue:
        return bool(halted)
    if not qty or b.get('legacy') or b.get('side') != side:
        return False
    if parks is None or symbol in parks or symbol in (parked or {}):
        return True   # an order of the bot's is not settled: its claim comes first
    if halted:
        row.pop('live', None)
    live = None if halted else row.setdefault('live', now)
    if live == now and lots:
        _kick_again(venue)   # its snapshot may be minutes old

    def wait(limit):
        if live and now - live < limit:
            hold.add(symbol)
            if now - live < _HAND_CLOSE_LIVE_S:
                _kick_again(venue, read=False)   # nothing else runs a round before the 5-minute heartbeat

    held, at = _hand_close_read(venue, symbol, side, actual)
    if held is not None and live and at < live:
        held = None   # a snapshot from before the start: the user may have closed since
    if held is None:
        if live and row.get('own') is None:
            return False
        wait(_ACCOUNT_SHORT_MAX_S if row.get('short') else _HAND_CLOSE_LIVE_S)
        return True   # past that its orders go on; the watch stands until the account is read
    if row.get('own') is None:
        row['own'] = held - qty
        return not live and row['own'] >= -1e-9
    own = float(row['own'])
    if _hand_left(b, own, held, lots) is None:
        row.pop('short', None)
        return not live   # started: the bot's own exits close it
    short = row.get('short')
    if len(short or ()) != 3 or at - short[1] > (_ACCOUNT_SHORT_MAX_S if live else _HAND_CLOSE_PAUSED_MAX_S):
        row['short'] = short = [at, at, held]
        if live:
            _kick_again(venue)
    short[1:] = [at, max(short[2], held)]
    if at - short[0] < (_ACCOUNT_SHORT_MIN_S if live else _HAND_CLOSE_PAUSED_S):
        wait(_ACCOUNT_SHORT_MAX_S)
        return True
    left = _hand_left(b, own, short[2], lots)
    if left is not None:
        # noted first: a crash after it is made good next round. Not noted = not taken off yet either
        if halted and not note_book_change(venue, symbol, side, qty, left, 'closed_by_hand'):
            return True
        _take_off_book(symbol, venue, b, left, own=own, held=short[2], halted=bool(halted),
                       short_first=datetime.utcfromtimestamp(short[0]).isoformat(),
                       short_last=datetime.utcfromtimestamp(short[1]).isoformat())
        if not left:
            return False
    more = held < short[2]   # the last read shows more gone than the ones before it: that part is read again
    row.pop('short')
    if live and more:
        row['short'] = [at, at, held]
        _kick_again(venue)
        wait(_ACCOUNT_SHORT_MAX_S)
    return bool(halted or more)


def _take_off_book(symbol, venue, b, left, **detail):
    """The user closed the bot's lots by hand: the book goes from row `b` down to `left`, at the same average cost."""
    reason = 'closed by hand after a close-all that did not close it'
    if not left:
        return apply_ledger_writeoff(symbol, reason, venue=venue, **detail)
    share, sign = left / float(b['qty']), 1.0 if b['side'] == 'long' else -1.0
    months = {m: sign * left for m in b['months']} if b.get('months') else None   # one at most (_hand_left)
    _rebase_ledger_symbol(symbol, venue, months, qty=sign * left, cost=sign * float(b['size']) * share)
    logging.warning(f"[ledger] {symbol}: book {b['qty']:g} → {left:g} ({reason})")
    guard.audit('ledger_writeoff', symbol=symbol, reason=reason, partial=True, venue=venue, left=left,
                qty=sign * (float(b['qty']) - left), cost=round(sign * float(b['size']) * (1 - share), 2), **detail)


def _tw_parked_roots(venue):
    """The roots a TW broker's park file holds a row of; None = unreadable."""
    path = _PENDING_SENT_PATHS.get(venue_of(venue))
    if not path:
        return set()
    try:
        from lib import president_vault
        return {r.get('root') or k for k, r in president_vault.park_rows(path).items()}
    except Exception as e:
        logging.warning(f'[ledger] {path} unreadable ({type(e).__name__}) — no hand close is booked this round')
        return None


def apply_ledger_writeoff(symbol, reason, venue=_CURRENT, **detail):
    """Zero one symbol's book and say so. For what is left after a CLOSE that
    can never be sold: less than one lot, under the venue's minimum, or a
    quantity the account no longer holds (the user closed it by hand, a
    liquidation took it). Carrying it would re-send a reduce leg that cannot
    fill every round — and, worse, read as "already long" at the next entry
    signal, so the strategy would silently sit out. Called when the target for
    that side is flat: bringing the book to what the bot wanted AND what the
    account shows is not a trade and needs nobody's decision. One caller zeroes
    it with the signal still on, so the round after buys again:
    settle_hand_closes, what the user closed by hand after a close-all that
    failed (Wei 12-23) — hence its reads further apart.
    Call AFTER the closing fill is in orders.jsonl — the zero row's timestamp
    is the cutoff, and a fill logged after it would be counted on top."""
    guard.mark_money_process()  # writes the ledger: Stop in the chat never kills this process (lib/guard)
    try:
        row = ledger_book(venue).get(symbol) or {}
    except Exception:
        row = {}
    zero_ledger_symbols({symbol}, venue)
    seen = _load_account_short()
    short = seen.pop(symbol, None)
    if short:
        _save_account_short(seen)
        # what a later notification has to go on: when the account was first
        # and last read short of the book (notifications.md: not yet graded)
        detail['short_first'] = datetime.utcfromtimestamp(short['first']).isoformat()
        detail['short_last'] = datetime.utcfromtimestamp(short['last']).isoformat()
    logging.warning(f"[ledger] {symbol}: wrote off qty={row.get('qty', 0):g} "
                    f"cost={row.get('cost', 0):.2f} ({reason})")
    guard.audit('ledger_writeoff', symbol=symbol, reason=reason,
                qty=row.get('qty', 0), cost=round(row.get('cost', 0) or 0, 2),
                **detail)


def settle_expired_months(actual, venue=_CURRENT, now=None):
    """Book a TW futures cash settlement: a contract month the book holds whose
    settlement time (third Wednesday 13:30 Taipei) has passed and that the
    account no longer holds is dropped from the book — audit `ledger_settled`,
    no notification (an expected roll, not a mismatch) — and the next diff
    re-enters the target in the month trading now. Every round, not only on a
    close: with the signal unchanged nothing else would ever notice.

    Still held past its settlement time = a holiday-postponed settlement (or a
    residue the venue lib already left out of `actual`): kept. 統一 lists its
    contracts (account_president.listed_months): a month it still lists is
    kept, an unread list decides nothing this round. 群益 has no list, so an
    absent row is the evidence. Either way two reads ≥ _ACCOUNT_SHORT_MIN_S
    apart (note_account_short) — one row dropped from one answer must not book
    a live position away. A guessed month (no resolved_symbol on its fill)
    counts only when the account holds nothing of that root at all.
    Returns the symbols whose book changed."""
    venue = _resolve_venue(venue)
    if not _contract_month_fn(venue):
        return set()
    import importlib
    from lib import president_contracts as tw
    try:
        listed_fn = getattr(importlib.import_module(f"lib.account_{venue_of(venue)}"), 'listed_months', None)
    except ImportError:
        listed_fn = None
    changed = set()
    for symbol, r in _ledger_walk(venue)[0].items():
        months = r.get('months') or {}
        held_row = (actual or {}).get(symbol) or {}
        held = held_row.get('months') or {}
        gone = []
        for m in months:
            if not tw.settled_by_time(m, now) or m in held:
                continue
            if r.get('guess') and float(held_row.get('size') or 0):
                continue
            if listed_fn:
                try:
                    listed = listed_fn(symbol)
                except Exception:
                    listed = None
                if listed is None or m in listed:
                    continue
            gone.append(m)
        key = f"{symbol}#settled"
        if not note_account_short(key, bool(gone)):
            continue
        note_account_short(key, False)
        keep = {m: q for m, q in months.items() if m not in gone}
        _rebase_ledger_symbol(symbol, venue, keep)
        pending = _load_account_short()
        if pending.pop(symbol, None):
            _save_account_short(pending)  # that short read was the settlement
        lots = sum(q for m, q in months.items() if m in gone)
        logging.warning(f"[ledger] {symbol}: {lots:+g} lots in {', '.join(sorted(gone))} "
                        f"cash-settled — off the book; the target re-enters in the month trading now")
        guard.audit('ledger_settled', symbol=symbol, venue=venue, months=sorted(gone), qty=lots,
                    guessed=bool(r.get('guess')))
        changed.add(symbol)
    return changed


def book_late_fill(symbol, venue, contract, lots, park_id=None, ordernos=None):
    """One orders.jsonl line for `lots` (signed) of `symbol` in `contract` that
    the venue confirmed only after the order call had returned without the fill
    (統一 'sent' / 'unknown' — manager/reconciler._president_claim_pending). The
    usual replay (_ledger_walk) books it and takes its month from `contract`, so
    the trade history and the book stay one source; a guess row stays a guess.
    No fill price: none was reported.

    `park_id` makes it idempotent, the way book_unconfirmed is: an id already in
    the book is not written again (False), and the line is appended strictly, so
    any failure — the book unreadable, the append refused — raises and the caller
    keeps its park row for the next round. Returns True when the line was written, None
    when it was sent before the venue's book reset (an unbind) and so is not booked.
    Without `park_id` (an older caller): not idempotent, a failed append only HALTs.
    `ordernos`: the parked sends' order numbers, so the line names the send that filled
    (runtime/portfolio_reporter.pair_unconfirmed_orders still pairs by nearest send)."""
    venue = _resolve_venue(venue)
    lots = float(lots)
    if not math.isfinite(lots):
        # raised like a refused append: the caller HALTs and keeps the park row
        raise ValueError(f"late fill {symbol} {park_id}: {lots} lots is not a number — not booked")
    sent = str(park_id).rsplit('@', 1)[-1] if park_id is not None else None
    if _sent_before_reset(venue, sent):
        # None, not False: the caller records it as dropped, not as adopted (reconciler)
        logging.warning(f"[reconcile] late fill {symbol} {park_id} predates {venue}'s book reset — "
                        f"not booked, the row is dropped")
        return None
    if park_id is not None and late_fill_booked(park_id):
        logging.info(f"[reconcile] late fill {symbol} {park_id} already in the book — not booked again")
        return False
    held = (ledger_book(venue).get(symbol) or {}).get('qty') or 0.0
    _append_reconciler_log({'action': 'BUY' if lots > 0 else 'SELL', 'symbol': symbol,
                            'signed_diff': lots, 'exchange': venue_of(venue), 'late_fill': True,
                            'contributors': [],
                            'legs': [{'signed_diff': lots, 'reduce_only': held * lots < 0,
                                      'signed_qty': lots, 'executed_qty': abs(lots),
                                      'resolved_symbol': contract}],
                            **({'late_fill_park_id': park_id} if park_id is not None else {}),
                            **({'late_fill_ordernos': list(ordernos)} if ordernos else {})},
                           strict=park_id is not None)
    return True


@_seed_rmw
def _rebase_ledger_symbol(symbol, venue, months, qty=None, cost=None):
    """One symbol's book restarts now at `months` ({} = flat) — a lots row,
    so its cost is its quantity (a swap's is given). With `qty` and months=None
    the lots have no known month (the seed row is then read as a guessed front
    month)."""
    venue = _book_key(venue)
    guard.mark_money_process()  # writes the ledger: Stop in the chat never kills this process (lib/guard)
    seed = _load_ledger_seed()
    qty = float(sum(months.values())) if qty is None else float(qty)
    row = {'size': qty if cost is None else float(cost), 'qty': qty,
           'ts': datetime.utcnow().isoformat(), 'venue': venue, 'symbol': symbol}
    if months is not None:
        row['months'] = dict(months)
    seed['symbols'][_seed_key(symbol, venue)] = row
    _save_ledger_seed(seed)


def hand_wired_reduce_cap(symbol, sub_diff, book_signed, account_row, venue=_CURRENT,
                          book_row=None, parked_close=0.0):
    """(signed lots to send, writeoff reason | None) for a self_ledger reduce
    leg on a hand-wired venue (lib.venue_traits: 群益, 統一). Neither refuses a
    close larger than what is held the way a crypto reduce-only order is
    refused: 群益 sends sNewClose=2 (auto new/close), so the rest OPENS the
    other side; 統一 refuses it locally, every round, and the book is never
    corrected. So, on the round's own account read (lots): never more than
    the account holds, and an unconfirmed empty read sends nothing.

    This rule has split from the crypto one on purpose — do not "align" them.
    lib.venue_wiring._book_reduce_qty still sends min(book, account), does not
    count a manual close as part of the reduce, and never rebases the book on
    a partial reduce (the venue's reduce-only refusal is its safety net).
    Here the lots the account is short of the book (the user closed them by
    hand) already did that much of the reduce, so only the rest is sent: book
    3, account 2, target 1 sends 1, not 2. On a confirmed short read
    (note_account_short) a full close writes the rest of the book off after
    its fill (the reason returned); a partial one brings the book down to what
    the account holds right here, before the send — otherwise the gap is never
    reconciled until the next flat and every later add stacks on a book that
    is wrong.

    What that rebase trusts: two short reads ≥ _ACCOUNT_SHORT_MIN_S apart AND
    the contract months lining up — the account's months of this root (the
    read row's, plus the months the venue read left out as the user's,
    note_manual_read) must meet the book's. An account that holds this root
    only in months the book does not hold is not a manual close, it is a read
    the book cannot be corrected from (a month the venue lib misjudged, a
    snapshot behind): nothing is sent, nothing rebased, one order_error asks
    for a human (audit `ledger_month_mismatch`). A read that is simply wrong
    in the SAME month (fewer lots than are really there) cannot be told from
    a manual close and is rebased to — the reconciler's snapshot_caught_up
    gate keeps a post-order snapshot out of here. Lives here, not in the
    reconciler's blocks, so a hand-edited reconciler still gets it.

    `parked_close`: the lots of a parked close of this symbol whose outcome is
    unknown (lib/unconfirmed). It may be why the account is short, and it is
    booked once known: corrected here first, the book would lose those lots
    twice and the next round buy them back. So the book is left as it is. (The
    caller holds those lots back from the leg, so it is never a full close.)"""
    owned, want = abs(book_signed), abs(sub_diff)
    row = account_row or {}
    side = 'long' if book_signed > 0 else 'short'
    held = float(row.get('size') or 0) if row.get('side') == side else 0.0
    short = held < owned - 1e-9
    confirmed = note_account_short(symbol, short)
    send = max(0.0, min(want - max(0.0, owned - held), held))
    reason = None
    if short and want < owned - 1e-9:
        venue = _resolve_venue(venue)
        mismatch = _months_mismatch(symbol, venue, book_row, row)
        if mismatch:
            if confirmed:
                _note_months_mismatch(symbol, venue, book_signed, held, *mismatch)
            return 0.0, None
        if confirmed and not parked_close and _tw_parked_roots(venue) is not None:   # unreadable: as a parked close
            _rebase_to_account(symbol, venue, book_signed, held, row,
                               'account short of the book on a partial reduce')
    elif confirmed and short:
        reason = 'account holds none of it' if held <= 0 else 'account held less than the book'
    return (send if sub_diff > 0 else -send), reason


# {venue: {root: {'YYYY-MM': signed lots}}} — the contract months the venue read
# left out of `actual` as the user's (the reconciler's manual rows), per read
_MANUAL_READ = {}
_mismatch_noted = set()


def note_manual_read(venue, by_root):
    """The venue read's manual months this round (see hand_wired_reduce_cap):
    replaces the venue's previous read, {} = none left out."""
    _MANUAL_READ[venue] = {str(k): dict(v or {}) for k, v in (by_root or {}).items()}


def _months_mismatch(symbol, venue, book_row, row):
    """(book months, account months) when the two do not meet, else None.
    No check without a book row that carries months, or on a guessed book."""
    book = book_row or {}
    if not book.get('months') or book.get('months_guess'):
        return None
    acct = set(row.get('months') or {}) | set(_MANUAL_READ.get(venue, {}).get(symbol, {}))
    if not acct or acct & set(book['months']):
        return None
    return sorted(book['months']), sorted(acct)


def _note_months_mismatch(symbol, venue, book_signed, held, book_months, acct_months):
    key = (venue, symbol, tuple(book_months), tuple(acct_months))
    if key in _mismatch_noted:
        return
    _mismatch_noted.add(key)
    logging.error(f"[ledger] {symbol}: book {book_signed:+g} lots in {', '.join(book_months)}, "
                  f"the account holds this root only in {', '.join(acct_months)} — not a manual "
                  f"close: nothing sent, book not corrected, needs a human")
    guard.audit('ledger_month_mismatch', symbol=symbol, venue=venue, book=book_signed, held=held,
                book_months=book_months, account_months=acct_months)
    _record_order_error(symbol, venue, f"帳本與帳戶月份對不上,待人工核對:帳本 {book_signed:+g} 口在 "
                                       f"{'、'.join(book_months)},帳戶只有 {'、'.join(acct_months)}"
                                       f"——本輪不減倉、帳本不動")


def _rebase_to_account(symbol, venue, book_signed, held, row, reason):
    signed = held if book_signed > 0 else -held
    months = row.get('months') if row.get('side') == ('long' if book_signed > 0 else 'short') else {}
    if not isinstance(months, dict) or abs(sum(months.values()) - signed) > 1e-9:
        months = None  # a month split that does not add up is not trusted: guessed front month
    _rebase_ledger_symbol(symbol, venue, months, qty=signed)
    seen = _load_account_short()
    short = seen.pop(symbol, None)
    if short:
        _save_account_short(seen)
    logging.warning(f"[ledger] {symbol}: book {book_signed:+g} lots, the account holds {signed:+g} "
                    f"— book brought down to the account ({reason})")
    guard.audit('ledger_writeoff', symbol=symbol, reason=reason, partial=True, venue=venue,
                qty=book_signed - signed, cost=book_signed - signed,
                short_first=datetime.utcfromtimestamp(short['first']).isoformat() if short else None)


_BAD_LINES_PATH = p('state/order_log_bad_lines.json')   # sha1 of the lines this account was stopped for
_bad_lines = {'stat': None, 'rows': []}
_bad_lines_seen = set()


def _bad_order_lines():
    """[(line, ts of the next row that reads)] of the orders.jsonl lines that are not a row. Read again only when the
    file changed; a last line still being written (another account's process) is read again under the append lock."""
    try:
        st = os.stat(_ORDERS_LOG_PATH)
    except FileNotFoundError:
        return []
    if _bad_lines['stat'] == (st.st_mtime_ns, st.st_size):
        return _bad_lines['rows']

    def _read():
        with open(_ORDERS_LOG_PATH, encoding='utf-8', errors='replace') as f:
            lines = f.read().split('\n')
        rows, waiting = [], []
        for n, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                ts = str(entry.get('ts') or '')
            except (ValueError, AttributeError):
                waiting.append((line.strip(), n == len(lines) - 1))
                continue
            rows += [(raw, ts) for raw, _ in waiting]
            waiting = []
        return rows + [(raw, '') for raw, _ in waiting], any(last for _, last in waiting)

    rows, tail = _read()
    if tail:
        with _orders_log_lock():
            rows, _ = _read()
    _bad_lines.update(stat=(st.st_mtime_ns, st.st_size), rows=rows)
    return rows


def _bad_line_counts(line, next_ts, seed, venue):
    """May `line` hold a fill of `venue`'s book since its baseline? Yes unless what can still be read of it says
    another account, or a time the book does not count from. Two rows can be glued in one line: each is asked."""
    venue = _book_key(venue)

    def _of(part, field):
        m = re.search(r'"%s": "([^"]+)"' % field, part)
        return m.group(1) if m else None

    for part in re.split(r'(?=\{"ts": ")', line):
        if not part.strip():
            continue
        account, exchange, symbol = _of(part, 'account'), _of(part, 'exchange'), _of(part, 'symbol')
        if (account and account != venue) or (exchange and exchange not in (venue, venue_of(venue))):
            continue
        row = seed['symbols'].get(_seed_key(symbol, venue)) or {}
        cutoff = max(row.get('ts') or _seed_cutoff(seed, venue), seed['venue_reset'].get(venue, ''))
        at = _of(part, 'ts') or next_ts
        if not (at and cutoff and at <= cutoff):
            return True
    return False


def _counted_lines(venue, seed):
    """{sha1: line} of the lines that may hold a fill of `venue`'s book."""
    return {hashlib.sha1(line.encode('utf-8', 'replace')).hexdigest(): line
            for line, next_ts in _bad_order_lines() if _bad_line_counts(line, next_ts, seed, venue)}


def _check_order_log(venue, target):
    """Each round, before the book is read: an orders.jsonl line that is not a row is a fill nobody can tell the size
    of, so nothing is guessed — HALT, as for a fill whose quantity is unknown (_fill_qty_unknown) or that could not be
    written (_append_reconciler_log). Once per line and account: 啟動下單 after the user compared the positions, kept
    over a restart; what the account says is then put in the book first (_settle_book_check). Never over a HALT already
    on (it is asked after that one). Raises when the log or the seed cannot be read: the round sends nothing."""
    if not venue:
        return
    lines = _counted_lines(venue, _load_ledger_seed())
    _note_missing_fill(lines, venue, target)   # under a HALT too: the next snapshot no longer tells
    bad = set(lines) - _bad_lines_seen
    if bad:
        try:
            known = load_json(_BAD_LINES_PATH)
        except (OSError, ValueError):
            known = []
        _bad_lines_seen.update(known if isinstance(known, list) else [])
        bad -= _bad_lines_seen
    if not bad or guard.halted():
        return
    guard.audit('order_log_unreadable', venue=venue, lines=len(bad))
    logging.error(f"[ledger] orders.jsonl: {len(bad)} line(s) cannot be read — the book may miss a fill; HALT")
    _bad_lines_seen.update(bad)
    try:
        guard.trip_halt(_BAD_LINE_REASON[_machine_lang()], 'reconciler')
        _write_bad_lines(sorted(_bad_lines_seen))
    except Exception as e:  # the in-memory flag is set first (lib/guard); asked again after a restart
        logging.error(f"[ledger] order log HALT or its record not saved: {type(e).__name__}: {e}")


_BAD_LINE_REASON = {
    'zh': "成交紀錄有一行讀不懂，帳本可能少記一筆，自動下單已暫停。"
          "到交易所或券商核對部位，再按「啟動下單」。",
    'cn': "成交记录有一行读不懂，账本可能少记一笔，自动下单已暂停。"
          "到交易所或券商核对部位，再按“启动下单”。",
    'en': "One line of the fill log can't be read, so the book may be missing a fill and trading is paused. "
          "Check your positions at the exchange or broker, then press Start Trading."}


# A fill missing from the book, after 啟動下單: an entry would be bought a second time, an exit sold a second time — out
# of the user's own when they hold the same symbol. The account tells what was missed when what it held beside the book
# before that order is known, so every round notes it.
# {"beside": {symbol: {own, diff, at}} | None, "beside_at": epoch, "lines": [sha1], "rows": {symbol: {own, left, px, at,
#  found, diff?, seen?, live?, read?, told?}}}
# `beside`: what the account held beside the book as the last round began, and the order that round sent (none kept while
# one is out: a parked or running order leaves the row before it). None = never noted (an update); older than
# _BESIDE_MAX_S (a machine that was off) = not known, the user may have traded since.
# `rows`: a symbol whose fill the book may miss: a line that cannot be read, or one that could not be written. `diff` is
# there until two reads begun after it was found have said what the bot has (`left`; _look_for_fill). None = the
# account's own change does not fit that order, or `own` is not known.
_BOOK_CHECK_PATH = p('state/book_check.json')
_BESIDE_MAX_S = 6 * 3600
_WHOLE_FILL = 0.2   # how far the price may have moved since that order for its fill to count as whole
_BESIDE_SAVE_S = 600   # the same again is not written every round
_book_check = None
_book_check_stat = None   # the file as this process last read or wrote it


def _book_check_file():
    try:
        return os.stat(_BOOK_CHECK_PATH).st_mtime_ns
    except OSError:
        return None


def _load_book_check():
    """What this process holds, plus the rows another one of this account (全部平倉, close_symbol) added to the file."""
    global _book_check, _book_check_stat
    stat = _book_check_file()
    if _book_check is None:
        _book_check, _book_check_stat = _read_book_check(), stat
    elif stat != _book_check_stat:
        other = _read_book_check()
        for k, row in other['rows'].items():
            _book_check['rows'].setdefault(k, row)
        _book_check['lines'] += [h for h in other['lines'] if h not in _book_check['lines']]
        _book_check_stat = stat
    return _book_check


def _read_book_check():
    try:
        raw = load_json(_BOOK_CHECK_PATH)
    except (OSError, ValueError):   # nothing noted: entries wait where the account does not add up, exits go
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    beside, rows, lines = raw.get('beside'), raw.get('rows'), raw.get('lines')
    return {'beside': ({k: v for k, v in beside.items() if isinstance(v, dict) and {'own', 'diff', 'at'} <= set(v)}
                       if isinstance(beside, dict) else None),
            'beside_at': _num(raw.get('beside_at')) or 0.0,
            'rows': ({k: v for k, v in rows.items() if isinstance(v, dict) and {'own', 'left', 'px', 'at', 'found'} <= set(v)}
                     if isinstance(rows, dict) else {}),
            'lines': [x for x in lines if isinstance(x, str)] if isinstance(lines, list) else []}


def _save_book_check(before):
    """Best-effort: this process goes by what it holds (_book_check); a restart, and 全部平倉, by the file."""
    _keep_in_preview('the book')
    global _book_check_stat
    doc = json.dumps(_book_check, sort_keys=True)
    if doc == before:
        return
    try:
        os.makedirs(os.path.dirname(_BOOK_CHECK_PATH), exist_ok=True)
        tmp = f'{_BOOK_CHECK_PATH}.{os.getpid()}.tmp'
        with open(tmp, 'w') as f:
            f.write(doc)
            f.flush()
            os.fsync(f.fileno())   # a power cut is what leaves a half line
        atomic_replace(tmp, _BOOK_CHECK_PATH)
        _book_check_stat = _book_check_file()
    except OSError as e:
        logging.warning(f'book_check persist failed: {e}')


def _account_qty(symbol, actual, venue):
    """Signed quantity of `symbol` on the account by this round's read — lots at a TW broker, every month of the root (a
    month the book does not hold is left out of `actual`, note_manual_read: with an empty book, all of them). None = not known."""
    row = (actual or {}).get(symbol) or {}
    if venue_traits.has(venue_of(venue), 'hand_wired'):
        lots = _row_signed(row) + sum((_MANUAL_READ.get(venue, {}).get(symbol) or {}).values())
        return lots if lots or not _read_no_data(venue) else None
    if not _row_signed(row):
        return 0.0
    if row.get('qty') is not None:
        return _sign(_row_signed(row)) * abs(float(row['qty']))
    if row.get('unit') == 'contracts':
        return _row_signed(row)
    from lib import venue_wiring
    size, qty = getattr(venue_wiring, 'READ_QTY', {}).get(symbol) or (None, None)
    return qty if size == row.get('size') and qty * _row_signed(row) > 0 else None


def _read_no_data(venue):
    """統一 answered 查無資料: no positions, or no answer (_hand_close_read)."""
    import importlib
    try:
        no_data = getattr(importlib.import_module(f'lib.account_{venue_of(venue)}'), 'positions_from_no_data', None)
        return bool(callable(no_data) and no_data())
    except Exception:
        return True


def _same_qty(x, y, lots):
    return abs(x - y) <= max(1e-9, (1e-6 if lots else _HAND_CLOSE_PART_MIN) * max(abs(x), abs(y)))


def _note_beside(actual, ledger, orders, busy, venue):
    """As the round's orders are about to go out: what the account holds beside the book, for _note_missing_fill."""
    doc, now = _load_book_check(), time.time()
    before, last = json.dumps(doc, sort_keys=True), doc['beside'] or {}
    diffs, out = {o['symbol']: float(o['signed_diff']) for o in orders}, {}
    parks = _tw_parked_roots(venue)
    try:   # a broker's snapshot from before the last fill was booked shows it as the user's: the row before it stands
        stale = _read_started_at(venue) < os.path.getmtime(_ORDERS_LOG_PATH)
    except OSError:
        stale = False
    for k in set(actual) | set(ledger) | set(diffs) | set(_MANUAL_READ.get(venue, {})) | set(busy) | set(parks or ()):
        diff = diffs.get(k, 0.0)
        if k in busy or parks is None or k in parks:
            out[k] = last.get(k) or {'own': None, 'diff': diff, 'at': now}
            continue
        if stale:
            was = last.get(k) or {'own': None if doc['beside'] is None else 0.0, 'at': doc['beside_at']}
            out[k] = {**was, 'diff': diff}
            continue
        held, b = _account_qty(k, actual, venue), ledger.get(k) or {}
        own = None if held is None or b.get('legacy') else held - _sign(_row_signed(b)) * float(b.get('qty') or 0)
        if own is None or abs(own) > 1e-9 or diff:
            out[k] = {'own': own, 'diff': diff, 'at': now}
    same = doc['beside'] is not None and {k: (v['own'], v['diff']) for k, v in out.items()} == {
        k: (v['own'], v['diff']) for k, v in last.items()}
    if same and 0 <= now - doc['beside_at'] < _BESIDE_SAVE_S:
        return
    doc.update(beside=out, beside_at=now)
    _save_book_check(before)


def _beside_of(symbol, diff=0.0):
    """{own, diff} of `symbol` before the last order, for a new row; own None = not known."""
    doc, now = _load_book_check(), time.time()
    if doc['beside'] is None or abs(now - doc['beside_at']) > _BESIDE_MAX_S:
        return {'own': None, 'diff': diff}
    seen = doc['beside'].get(symbol) or {'own': 0.0, 'diff': 0.0, 'at': now}
    return {'own': seen['own'] if abs(now - seen['at']) <= _BESIDE_MAX_S else None, 'diff': seen['diff'] or diff}


def _new_check_row(symbol, diff=0.0):
    return {**_beside_of(symbol, diff), 'left': None, 'px': None, 'at': datetime.utcnow().isoformat(), 'found': time.time()}


def _note_missing_fill(lines, venue, target):
    """The symbols a line just found may be a fill of (_BOOK_CHECK_PATH)."""
    doc = _load_book_check()
    new = [line for h, line in lines.items() if h not in doc['lines']]
    if not new:
        return
    before = json.dumps(doc, sort_keys=True)
    named, every = {}, False
    for line in new:
        for part in re.split(r'(?=\{"ts": ")', line):
            m, act = re.search(r'"symbol": "([^"]+)"', part), re.search(r'"action": "(BUY|SELL)"', part)
            if m:   # another process's close (close_symbol): only which way it went is known
                named[m.group(1)] = {'BUY': 1e-9, 'SELL': -1e-9}.get(act and act.group(1), 0.0)
            every = every or bool(part.strip() and not m)
    keys = set(named) | {k for k, v in (doc['beside'] or {}).items() if v['diff']}
    if every:   # it may be of any symbol (a close of another process): one the account agrees with drops out by itself
        keys |= set(target or {}) | set(ledger_book(venue))
    for k in keys - set(doc['rows']):
        doc['rows'][k] = _new_check_row(k, named.get(k, 0.0))
    doc['lines'] += [h for h in lines if h not in doc['lines']]
    _save_book_check(before)


def _note_unwritten_fill(order):
    """A fill orders.jsonl refused (a full disk): no line is left to find, so its symbol is checked against the account
    from here. In this process, and in the file when that write goes through. Never raises."""
    try:
        symbol, doc = str(order['symbol']), _load_book_check()
        if any(_num(leg.get('executed_qty')) != 0 for leg in order.get('legs') or [{}]):
            before = json.dumps(doc, sort_keys=True)
            doc['rows'].setdefault(symbol, _new_check_row(symbol, _num(order.get('signed_diff')) or 0.0))
            _save_book_check(before)
    except Exception as e:
        logging.error(f"[ledger] the fill orders.jsonl refused was not noted ({type(e).__name__}: {e})")


def _look_for_fill(row, b, target_row, held_row, held, at, venue, lots, gap):
    """What the bot has of a symbol by the account, from reads begun after the line was found: two that say the same,
    `gap` seconds apart — an account can answer a moment behind its fill, or with nothing by mistake. True = the book has
    all of it."""
    if row['own'] is None or b.get('legacy'):
        del row['diff']
        return False
    if held is None or at < row['found']:
        return False
    kind, left, px = _which_fill(row, b, target_row, held_row, held, venue, lots)
    seen = row.get('seen')
    if not (seen and seen[1] == kind and _same_qty(seen[2], left, lots)):
        seen = row['seen'] = [at, kind, left]
    if at - seen[0] < gap:
        return False
    if kind == 'fits':
        qty, diff = float(b.get('qty') or 0), abs(float(row['diff']))
        flip = left * qty < 0
        units, paid = abs(left if flip else left - qty), diff - abs(float(b.get('cost') or 0)) if flip else diff
        whole = paid > 0 and abs(units * (px or 0.0) / paid - 1) <= _WHOLE_FILL   # all of the order: it cost what was sent
        row.update(left=left, px=paid / units if whole else px)
    del row['diff'], row['seen']
    return kind == 'same'


def _which_fill(row, b, target_row, held_row, held, venue, lots):
    """('same' as the book / 'fits' the order that was sent / 'no', what the bot has, the price a unit of it is valued at)."""
    qty, cost = float(b.get('qty') or 0), float(b.get('cost') or 0)
    left = held - float(row['own'])
    if _same_qty(left, qty, lots):
        return 'same', qty, None
    left = 0.0 if _same_qty(left, 0.0, lots) else float(f'{left:.12g}')
    size, whole = float((held_row or {}).get('size') or 0), native_units((target_row or {}).get('asset_spec'), venue, actual=held_row)
    px = 1.0 if whole else size / abs(held) if held and size else abs(cost / qty) if qty else None
    return 'fits' if _fits_order(left, qty, cost, px, float(row['diff']), whole) else 'no', left, px


def _fits_order(left, qty, cost, px, diff, whole):
    """Can one order of `diff` (what the round sent, in the book's cost) have taken the bot from `qty` to `left`? Half
    over is allowed for: an entry is rounded to the venue's step, and the price moved. Lots (`whole`) have no price: only
    the rounding to a whole one."""
    if not diff or (left - qty) * diff <= 0:
        return False
    most = (lambda v: v + 0.5) if whole else (lambda v: 1.5 * v)
    if qty * diff < 0:   # a reduce ends at flat; past it only as a flip
        return left * qty >= 0 or (px is not None and abs(diff) > abs(cost) and abs(left) * px <= most(abs(diff) - abs(cost)))
    return px is not None and abs(left - qty) * px <= most(abs(diff))


def _bot_part(left, has, qty, lots):
    """(what the bot has, is that all there is to say) when the account shows `has` beside the user's own. Never more than
    `left` (not known: than the book): what the user bought meanwhile is theirs, what is gone is the bot's (Wei 12-23)."""
    most = qty if left is None else left
    if _same_qty(has, most, lots):
        return most, True
    if has * most <= 0:
        return 0.0, left is not None or bool(most)
    if abs(has) < abs(most):
        return (0.0 if _same_qty(has, 0.0, lots) else float(f'{has:.12g}')), True
    return most, left is not None


def _settle_book_check(target, actual, parked, halted, venue, hold, entries):
    """Started after a fill the book may miss: before anything is sent, the book takes what the account says (_bot_part).
    Adds to `hold` the symbols that send nothing this round, to `entries` those whose entries are held: not told apart, the
    account holds more than the book on the target's side — until that is gone, the strategy is out, or the book of that
    symbol restarts. A book that refuses the write holds its symbol as long. The strategy out and more on the account than the
    book closes: said once (_tell_left_open)."""
    doc, now = _load_book_check(), time.time()
    if not doc['rows'] or parked is None:
        return
    before, rows, lots = json.dumps(doc, sort_keys=True), doc['rows'], venue_traits.has(venue_of(venue), 'hand_wired')
    seed, book, at, parks = _load_ledger_seed(), ledger_book(venue), _read_started_at(venue), _tw_parked_roots(venue)
    left_open = []
    for k, row in list(rows.items()):
        b, want = book.get(k) or {}, _row_signed((target or {}).get(k))
        qty = float(b.get('qty') or 0)
        if _book_restarted(k, row, seed, venue):
            del rows[k]
            continue
        if k in parked or parks is None or k in parks:   # its fill is still to be booked: that comes first
            if not halted:
                (hold if now - row.setdefault('live', now) < _ACCOUNT_SHORT_MAX_S else entries).add(k)
            continue
        if halted:
            row.pop('live', None)
        elif 'live' not in row:
            row['live'] = now
            if lots:
                _kick_again(venue)   # its snapshot may be minutes old
        held = _account_qty(k, actual, venue)
        if 'diff' in row and _look_for_fill(row, b, (target or {}).get(k), (actual or {}).get(k), held, at, venue, lots,
                                            _HAND_CLOSE_PAUSED_S if halted else _ACCOUNT_SHORT_MIN_S):
            del rows[k]
            continue
        idle = not b and not want and row['left'] is None and 'diff' not in row   # nothing of the bot's to close, nothing to buy
        known = row['own'] is not None or row.get('told')   # else what is there may be the user's, and right after a pause they looked
        if idle and not known:
            del rows[k]
            continue
        if halted:
            continue
        if at < row['live'] or 'diff' in row:
            held = None
        if held is not None and row['own'] is not None:
            has = held - float(row['own'])
            bot, sure = _bot_part(row['left'], has, qty, lots)
            if _same_qty(bot, qty if row['left'] is None else row['left'], lots):
                row.pop('read', None)
            else:   # the user traded while paused: read twice
                if not (row.get('read') and _same_qty(row['read'][1], has, lots)):
                    row['read'] = [at, has]
                if at - row['read'][0] < _ACCOUNT_SHORT_MIN_S:
                    held = None
            if held is not None and not _same_qty(bot, qty, lots):
                try:
                    _restore_fill(k, venue, b, bot, row, (actual or {}).get(k) or {})
                except OSError as e:   # the book as it stands is known to be wrong
                    hold.add(k)
                    logging.error(f"[ledger] {k}: what the account shows is not in the book ({type(e).__name__}: {e}) — "
                                  f"nothing sent on it until it is")
                    continue
            if held is not None and sure:
                del rows[k]
                continue
        if held is None:
            if now - row['live'] < _HAND_CLOSE_LIVE_S:
                hold.add(k)
                _kick_again(venue, read=False)
            elif idle:
                del rows[k]
            else:
                entries.add(k)
            continue
        more = held - float(row['own'] or 0.0) - qty
        same = _same_qty(more + qty, qty, lots)
        if same or more * want <= 0:
            del rows[k]   # nothing on the account an entry could have been, or the strategy is out
            if known and not same and not _same_qty(held, 0.0, lots) and more * (qty or more) > 0:
                left_open.append(k)
        else:
            entries.add(k)
    _save_book_check(before)
    for k in left_open:   # once: its row is gone
        _tell_left_open(k, venue)


def _book_restarted(symbol, row, seed, venue):
    """Did the book of `symbol` start again (全部平倉, a new baseline, a correction) after `row` was noted?"""
    return max((seed['symbols'].get(_seed_key(symbol, venue)) or {}).get('ts') or '', _seed_cutoff(seed, venue) or '',
               seed['venue_reset'].get(venue) or '') > row['at']


def book_check_for_close(venue, env, parked=()):
    """manager/flatten, before it sizes a close-all: the bot's part of the symbols whose fill the book may miss, by the
    account as it is now (one read; the user is waiting). Returns ({symbol: the ledger_positions row to close by, {} =
    nothing of the bot's}, the symbols nothing is closed of, the symbols the bot may hold more of than is closed). What the
    account held beside the book not known = not closed unless it holds just the book: the lots may be the user's."""
    venue, rows, none, more = _resolve_venue(venue), {}, set(), set()
    if venue is None or venue != book_venue():   # noted for the reconciler's own venue only
        return rows, none, more
    seed = _load_ledger_seed()
    _note_missing_fill(_counted_lines(venue, seed), venue, {})
    check = {k: v for k, v in _load_book_check()['rows'].items() if not _book_restarted(k, v, seed, venue)}
    parks = _tw_parked_roots(venue)
    check = {k: v for k, v in check.items() if k not in parked and parks is not None and k not in parks}
    if not check:
        return rows, none, more
    lots, book, at = venue_traits.has(venue_of(venue), 'hand_wired'), ledger_book(venue), _read_started_at(venue)
    held_of = _held_now(venue, env, any(k.endswith('@spot') for k in check))
    try:   # a line found just now was written when the file was last touched, at the latest
        logged = os.path.getmtime(_ORDERS_LOG_PATH)
    except OSError:
        logged = float('inf')
    for k, row in check.items():
        b, (held, px) = book.get(k) or {}, held_of(k)
        qty = float(b.get('qty') or 0)
        if b.get('legacy'):
            continue
        px = px or (abs(float(b['cost']) / qty) if qty else 1.0)
        old = at < min(row['found'], logged)
        if held is None or old or row['own'] is None:
            if held is None or old or not _same_qty(held, qty, lots):
                none.add(k)
            continue
        if 'diff' in row:
            kind, left, _ = _which_fill(row, b, None, {'size': abs(held) * px}, held, venue, lots)
            row = {**row, 'left': left if kind != 'no' else None}
        row = {**row, 'px': row['px'] or px}
        bot, sure = _bot_part(row['left'], held - float(row['own']), qty, lots)
        if not sure:
            more.add(k)
        if _same_qty(bot, qty, lots):
            continue
        rows[k] = {}
        if bot:
            rows[k] = {'side': 'long' if bot > 0 else 'short', 'size': abs(_filled_cost(b, bot, row)), 'qty': abs(bot), 'netted': 0.0}
        try:
            _restore_fill(k, venue, b, bot, row, {})
            rows[k] = ledger_positions(venue).get(k) or {}
        except OSError as e:
            logging.error(f"[ledger] {k}: closed by what the account shows, not saved in the book ({type(e).__name__}: {e})")
    return rows, none, more


def _held_now(venue, env, spot):
    """symbol → (signed quantity on the account, read now, every contract month of a TW root; its mark). None = not known."""
    import importlib
    acct, net, marks = importlib.import_module(f'lib.account_{venue_of(venue)}'), {}, {}
    if hasattr(acct, 'position_rows'):   # 統一, 永豐
        for r in acct.position_rows():
            net[r['root']] = net.get(r['root'], 0.0) + float(r['net'])
    else:
        rows = acct.get_positions(env)
        by_lots = venue_traits.has(venue_of(venue), 'hand_wired')
        for r in rows if isinstance(rows, list) else [{'symbol': k, **(x or {})} for k, x in rows.items()]:
            k = str(r.get('symbol') or '').replace('-', '').upper()
            k = _capital_root(k) or k if by_lots else k
            known = by_lots or isinstance(rows, list) or r.get('unit') == 'contracts'
            net[k] = net.get(k, 0.0) + _row_signed(r) if known and net.get(k, 0.0) is not None else None
            marks[k] = None if by_lots else _num(r.get('mark_price'))
    if not net and _read_no_data(venue):
        return lambda k: (None, None)
    if spot:
        from lib.venue_wiring import _spot_base
        coins = importlib.import_module(f'lib.order_{venue_of(venue)}').get_spot_balances(env)
        wallet = lambda k: float(coins.get(_spot_base(split_key(k)[0]), 0.0))   # noqa: E731
    return lambda k: (wallet(k), None) if k.endswith('@spot') else (net.get(k, 0.0), marks.get(k))


def _capital_root(code):
    """群益's contract code (TM2701) → TXF / MXF / TMF, None for anything else."""
    m = re.match(r'^(MTX|TX|TM)(\d{2})(0[1-9]|1[0-2])$', code)
    return m and {'TX': 'TXF', 'MTX': 'MXF', 'TM': 'TMF'}[m.group(1)]


def _read_started_at(venue):
    """When the read behind this round's `actual` began: a TW broker's snapshot says; an exchange's is of this round."""
    if not venue_traits.has(venue_of(venue), 'hand_wired'):
        return time.time()
    import importlib
    try:
        return float(importlib.import_module(f'lib.account_{venue_of(venue)}').get_query_started_at())
    except Exception as e:
        logging.warning(f'[ledger] when the {venue} snapshot was read is not known ({type(e).__name__}: {e})')
        return 0.0


def _filled_cost(b, bot, row):
    qty, cost = float(b.get('qty') or 0), float(b.get('cost') or 0)
    return bot * row['px'] if qty * bot <= 0 else cost * bot / qty if abs(bot) <= abs(qty) else cost + (bot - qty) * row['px']


def _restore_fill(symbol, venue, b, bot, row, held_row):
    """The book of `symbol` becomes `bot` (signed): what is kept stays at its cost, what is added is at the price the
    account valued it at when the line was found."""
    qty = float(b.get('qty') or 0)
    if not bot:
        zero_ledger_symbols({symbol}, venue)
    else:
        months = set(b.get('months') or {}) or set(held_row.get('months') or {}) | set(_MANUAL_READ.get(venue, {}).get(symbol) or {})
        _rebase_ledger_symbol(symbol, venue, {months.pop(): bot} if len(months) == 1 and not b.get('guess') else None,
                              qty=bot, cost=_filled_cost(b, bot, row))
    logging.warning(f"[ledger] {symbol}: book {qty:g} → {bot:g}, by what the account holds beside the user's own "
                    f"{float(row['own']):g} — the fill of the line that could not be read")
    guard.audit('ledger_fill_restored', symbol=symbol, venue=venue, before=qty, after=bot, own=row['own'], seen=row['left'])


KIND_BOOK_UNCLEAR = 'book_unclear'   # not an order the exchange refused: the pages print the sentence as it is
_BOOK_UNCLEAR = {
    'zh': "暫時不開新倉，到這個訊號出場為止。成交紀錄有一行讀不懂，可能漏記一筆。",
    'cn': "暂时不开新仓，到这个信号出场为止。成交记录有一行读不懂，可能漏记一笔。",
    'en': "No new entries until this signal exits: a fill log line can't be read, so a fill may be missing."}
# …and when it has: real money nobody looks after (Wei 12-23: a P1; the words are the designer's, 028-money-strings §3.4)
KIND_LEFT_OPEN = 'position_left_open'
_LEFT_OPEN = {
    'zh': "{symbol} 的訊號出場了，帳戶裡還有部位。可能是漏記的那筆，Blave 不會平。到交易所或券商 app 看，不是你開的就自己平掉。",
    'cn': "{symbol} 的信号出场了，账户里还有部位。可能是漏记的那笔，Blave 不会平。到交易所或券商 app 看，不是你开的就自己平掉。",
    'en': "The {symbol} signal has exited, but the account still holds some, maybe a missed fill. Blave won't close it. If you "
          "didn't open it, close it in your exchange or broker app."}


def _tell_left_open(symbol, venue):
    guard.audit('position_left_open', symbol=symbol, venue=venue)
    _record_order_error(symbol, venue, _LEFT_OPEN[_machine_lang()].replace('{symbol}', symbol.replace('@spot', '')[:20]),
                        extra={'kind': KIND_LEFT_OPEN})


KIND_SEEN_FILLED = 'close_seen_filled'   # manager/reconciler._tell_filled, manager/flatten (028-money-strings §9.1)
_SEEN_FILLED = {
    'zh': "{symbol} 上一筆平倉當作成交，不會再送。帳戶剛好少了同樣口數，但沒收到回報。到券商 app 看那筆委託有沒有成交，沒成交就自己平掉那幾口。",
    'cn': "{symbol} 上一笔平仓当作成交，不会再送。账户刚好少了同样口数，但没收到回报。到券商 app 看那笔委托有没有成交，没成交就自己平掉那几口。",
    'en': "Last {symbol} close counted as filled, not resent. The account fell by that size with no report. In your broker app, "
          "check if that order filled. If unfilled, close that size there."}


def close_seen_filled_row(symbol, park_id):
    """(sentence, extra) of the row for a close counted as filled without a report; mark_park_released finds it by `park_id`."""
    return (_SEEN_FILLED[_machine_lang()].replace('{symbol}', symbol[:20]),
            {'kind': KIND_SEEN_FILLED, **({'park_id': park_id} if park_id else {})})


def tell_close_seen_filled(symbol, venue, park_id):
    """True once its row is written."""
    say, extra = close_seen_filled_row(symbol, park_id)
    return _record_order_error(symbol, venue, say, extra=extra)


def _tell_book_unclear(symbol, venue):
    """One order_errors row per symbol and line: its entry is held."""
    doc = _load_book_check()
    row = doc['rows'].get(symbol)
    if not row or row.get('told'):
        return
    before = json.dumps(doc, sort_keys=True)
    row['told'] = True
    _save_book_check(before)
    guard.audit('entry_held_book_unclear', symbol=symbol, venue=venue)
    # silent: the page shows it; the platform has no words for it and would send it as an order the exchange refused
    _record_order_error(symbol, venue, _BOOK_UNCLEAR[_machine_lang()], extra={'kind': KIND_BOOK_UNCLEAR, 'silent': True})


# What the account's rounds cannot go by, one order_errors row each (symbol '*'); the sentences are the designer's
# (028-money-strings-2026-12-23 §5), 200 characters at most. Not an order the exchange refused: the pages print them as they are
KIND_RECORDS_UNREAD = 'order_records_unread'
KIND_GATE_UNREAD = 'signal_gate_unread'
KIND_HAND_CLOSE_BROKEN = 'hand_close_broken'
KIND_HAND_UNREAD = 'hand_close_unread'
_ACCOUNT_SAY = {
    KIND_RECORDS_UNREAD: {
        'zh': "讀不到下單紀錄，什麼單都先不送，平倉與停損也不會送。要平倉，到交易所或券商 app 看過委託再平。一直這樣就寫信到 info@blave.org。",
        'cn': "读不到下单记录，什么单都先不送，平仓与停损也不会送。要平仓，到交易所或券商 app 看过委托再平。一直这样就写信到 info@blave.org。",
        'en': "Order records can't be read, so nothing is sent, including exits and stops. To close, check orders in your exchange or "
              "broker app first. If this continues, email info@blave.org."},
    KIND_GATE_UNREAD: {
        'zh': "新倉先停，平倉照送：讀不到哪些策略在等新訊號。先暫停下單，再啟動並選「等新訊號」。選「補齊部位」會馬上照訊號下單。",
        'cn': "新仓先停，平仓照送：读不到哪些策略在等新信号。先暂停下单，再启动并选“等新信号”。选“补齐部位”会马上照信号下单。",
        'en': "New entries are on hold, exits still run: can't read which strategies wait for a new signal. Pause, then start with "
              "“Wait for new signals”. “Catch up positions” sends orders right away."},
    KIND_HAND_CLOSE_BROKEN: {
        'zh': "你自己平掉的紀錄壞了，帳本可能多記，策略出場時可能平到你的部位。先核對部位，對不上就暫停下單，寫信到 info@blave.org。",
        'cn': "你自己平掉的记录坏了，账本可能多记，策略出场时可能平到你的部位。先核对部位，对不上就暂停下单，写信到 info@blave.org。",
        'en': "The record of what you closed yourself is broken, so an exit may close your own position. Compare your positions. If "
              "they don't match, pause trading and email info@blave.org."}}
# hand_close_unread (028-money-strings §10): with none on the list / with the symbols that send no close either, the account's / a paper one's
_HAND_UNREAD_NONE = {
    'zh': "新倉先停，平倉照送：讀不到先前的平倉紀錄。不用自己平倉。一直這樣就寫信到 info@blave.org。",
    'cn': "新仓先停，平仓照送：读不到先前的平仓记录。不用自己平仓。一直这样就写信到 info@blave.org。",
    'en': "New entries on hold, exits still run: can't read the record of earlier closes. You don't need to close anything yourself. "
          "If this continues, email info@blave.org."}
_HAND_UNREAD_SAY = {
    'zh': "部分標的的平倉與停損先不送：讀不到先前的平倉紀錄，分不出 {symbols} 你平掉了沒。還沒平的話，到交易所或券商 app 看過委託再平。"
          "新倉也全部先停，其他標的照常平倉。一直這樣就寫信到 info@blave.org。",
    'cn': "部分标的的平仓与止损先不送：读不到先前的平仓记录，分不出 {symbols} 你平掉了没。还没平的话，到交易所或券商 app 看过委托再平。"
          "新仓也全部先停，其他标的照常平仓。一直这样就写信到 info@blave.org。",
    'en': "Some exits and stops on hold: can't tell if you closed {symbols}. If not, check orders in your exchange or broker app, then "
          "close. No new entries. If it lasts, email info@blave.org."}
_HAND_UNREAD_SAY_PAPER = {
    'zh': "部分標的的平倉與停損先不送：讀不到先前的平倉紀錄，分不出 {symbols} 平掉了沒。模擬帳戶的新倉也全部先停，其他標的照常平倉。"
          "沒恢復就寫信到 info@blave.org。",
    'cn': "部分标的的平仓与止损先不送：读不到先前的平仓记录，分不出 {symbols} 平掉了没。模拟账户的新仓也全部先停，其他标的照常平仓。"
          "没恢复就写信到 info@blave.org。",
    'en': "Some exits and stops on hold: can't tell if {symbols} closed. No new entries on your paper account. Other symbols still close. "
          "If it continues, email info@blave.org."}


def _hand_unread_words(symbols, paper):
    """Names 3 symbols (2 in English) and how many there are, fewer when the sentence would not fit the 200 characters a row keeps."""
    lang = _machine_lang()
    names = list(dict.fromkeys(s.replace('@spot', '') for s in symbols))
    if not names:
        return _HAND_UNREAD_NONE[lang]
    for n in range(min(len(names), 2 if lang == 'en' else 3), 0, -1):
        said, more = (', ' if lang == 'en' else '、').join(names[:n]), len(names) - n
        if more:
            said += f' and {more} more' if lang == 'en' else f' 等 {len(names)} {"个" if lang == "cn" else "個"}'
        text = (_HAND_UNREAD_SAY_PAPER if paper else _HAND_UNREAD_SAY)[lang].replace('{symbols} ' if more and lang != 'en' else '{symbols}', said)
        if len(text) <= 200:
            break
    return text


_PAPER_SAY = {KIND_RECORDS_UNREAD: {   # no exchange or broker to look at
    'zh': "讀不到下單紀錄，模擬帳戶什麼單都先不送，平倉與停損也不送。沒恢復就寫信到 info@blave.org。",
    'cn': "读不到下单记录，模拟账户什么单都先不送，平仓与停损也不送。没恢复就写信到 info@blave.org。",
    'en': "Order records can't be read, so your paper account sends no orders, including exits and stops. If it continues, "
          "email info@blave.org."}}
_UNREAD_REPEAT_S = 7200   # as exchange_unreachable (manager/reconciler.UNREACHABLE_REPEAT_S)
_unread_rounds = {}       # {kind: [rounds in a row it did not read, when that was last said]}


def _note_unread(kind, unread, say=True, repeat=False, symbols=()):
    """The account's row for a file its rounds go by: from the second round in a row it does not read (a file being replaced
    is not said), once, or with `repeat` every _UNREAD_REPEAT_S; released once it reads. `say` False: counted, not said."""
    rounds, told = _unread_rounds.get(kind) or [None, None]
    if not unread:
        if rounds != 0:   # also a row the process before this one left
            account = os.environ.get('BLAVE_ACCOUNT') or None
            mark_rows_released(lambda r: False if r.get('kind') == kind and r.get('account') == account else None)
        _unread_rounds[kind] = [0, None]
        return
    rounds, now = (rounds or 0) + 1, time.time()
    if say and rounds > 1 and (told is None or repeat and now - told >= _UNREAD_REPEAT_S):
        venue = book_venue()
        paper = venue_of(venue or '') == 'paper'
        words = _PAPER_SAY.get(kind) if paper else None
        _record_order_error('*', venue, _hand_unread_words(list(symbols), paper) if kind == KIND_HAND_UNREAD
                            else (words or _ACCOUNT_SAY[kind])[_machine_lang()],
                            extra={'kind': kind, **({'symbols': ','.join(symbols)} if symbols else {})})
        told = now
    _unread_rounds[kind] = [rounds, told]


_hand_close_broke = False


def tell_hand_close_broken(venue=_CURRENT, last=True):
    """The row for a hand_close.json set aside as broken (_load_hand_close), once per file and only with something in the
    book. `last` False: another venue of the file is asked next. Never raises."""
    global _hand_close_broke
    if not _hand_close_broke:
        return
    try:
        venue = _resolve_venue(venue)
        held = any(r.get('qty') for r in ledger_positions(venue).values())
        if held:
            _record_order_error('*', venue, _ACCOUNT_SAY[KIND_HAND_CLOSE_BROKEN][_machine_lang()], extra={'kind': KIND_HAND_CLOSE_BROKEN})
        if held or last:
            _hand_close_broke = False
    except Exception as e:   # said at the next round
        logging.warning(f'[ledger] the broken {_HAND_CLOSE_PATH} was not said ({type(e).__name__}: {e})')


def _write_bad_lines(known):
    _keep_in_preview('the book')
    os.makedirs(os.path.dirname(_BAD_LINES_PATH), exist_ok=True)
    with open(_BAD_LINES_PATH + '.tmp', 'w') as f:
        json.dump(known, f)
    atomic_replace(_BAD_LINES_PATH + '.tmp', _BAD_LINES_PATH)


def _report_ledger_adoption():
    """Once per machine: what the quantity book made of a book that predates
    it (manager/ledger_migration.json + one audit line). Nothing is rewritten —
    the replay is a pure function of files this build did not change — so this
    is the record of a decision, not a migration step that can half-run."""
    if os.path.exists(_LEDGER_ADOPTION_PATH):
        return
    try:
        book, notes = _ledger_walk()
        old = {k: v for k, v in notes.items() if v.get('old_format')}
        if not old:
            return
        rows = {k: {'cost': round(book[k]['cost'], 2), 'qty': book[k]['qty'],
                    'mode': 'legacy' if book[k]['legacy'] else 'qty',
                    **{n: v for n, v in old[k].items() if n != 'old_format'}}
                for k in old}
        os.makedirs('manager', exist_ok=True)
        tmp = _LEDGER_ADOPTION_PATH + '.tmp'
        with open(tmp, 'w') as f:
            json.dump({'ts': datetime.utcnow().isoformat(), 'symbols': rows}, f, indent=2)
        atomic_replace(tmp, _LEDGER_ADOPTION_PATH)
        guard.audit('ledger_adopted', symbols=rows)
        logging.warning(f"[ledger] quantity book adopted a pre-quantity ledger: {rows}")
    except Exception as e:
        logging.warning(f"[ledger] adoption report failed: {e}")


# ── signal gate (啟動,等新訊號才進場 — resume_wait) ─────────────────────────
# state/signal_gate.json = {strategy: position_value_recorded_at_resume}.
# Written by the runtime's resume_wait command right before it clears HALT.
# While a funded strategy's CURRENT state.json position keeps its recorded
# direction, that strategy has "no new signal yet": its symbol is excluded from
# reconciling — no catch-up entry, and no close-on-removal against whatever the
# ledger/book already holds — except a reduce once its signal shrank (Wei
# 2026-12-04, reconcile's reduce_ok). The moment the direction changes (0
# included), the gate lifts PERMANENTLY (removed from the file) and the strategy
# trades normally from then on. MultiCharts-style: the start button never
# places orders; only a signal change does.
_SIGNAL_GATE_PATH = p('state/signal_gate.json')


class SignalGateUnread(Exception):
    """signal_gate.json is there and cannot be read: who waits is not known."""


_signal_gate_unread = None   # since when it has not been readable (said once), None = it reads
_GATE_UNREAD_MAX_S = 120     # and how long the closes of a round wait for it then: a stop may be among them


def _gate_closes_wait():
    return _signal_gate_unread is not None and 0 <= time.time() - _signal_gate_unread < _GATE_UNREAD_MAX_S


def _load_signal_gate():
    """{strategy: the value it waits to leave; None = its value is not a number, it waits all the same}. No file = nobody
    waits. Raises SignalGateUnread: anyone may be waiting, so reconcile sends nothing, and past _GATE_UNREAD_MAX_S closes
    only, until it reads (either 啟動下單 writes the file again)."""
    global _signal_gate_unread
    try:
        raw = load_json(_SIGNAL_GATE_PATH)
        if not isinstance(raw, dict):
            raise ValueError('not an object')
    except FileNotFoundError:
        raw = {}
    except (OSError, ValueError) as e:
        if _signal_gate_unread is None:
            _signal_gate_unread = time.time()
            guard.audit('signal_gate_unreadable', error=type(e).__name__)
        raise SignalGateUnread(f'{_SIGNAL_GATE_PATH} unreadable ({type(e).__name__}: {e})') from e
    _signal_gate_unread = None
    return {str(k): _num(v) for k, v in raw.items()}


def _save_signal_gate(gate):
    _keep_in_preview('a signal wait')
    try:
        os.makedirs(os.path.dirname(_SIGNAL_GATE_PATH), exist_ok=True)
        tmp = _SIGNAL_GATE_PATH + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(gate, f, indent=2)
        atomic_replace(tmp, _SIGNAL_GATE_PATH)
    except OSError as e:
        logging.warning(f'signal_gate persist failed: {e}')


# ── what a waiting strategy is judged against (Wei 2026-12-04) ──────────────
# Only the reconciler writes the record below; it starts over when the state is
# `fresh` — a new reconciler process (every 啟動下單 restarts it) or a round
# under HALT — so an amount changed while stopped is never chased.
# state/signal_gate_amounts.json = {strategy: amount when the wait started}: a
# lowered amount is a reduce like a shrunk signal (Wei 2026-12-04)
_GATE_AMOUNTS_PATH = p('state/signal_gate_amounts.json')
# a signal must be at least this much under its recorded size before the wait
# reduces (Wei 2026-12-04): a vol-scaled signal wobbling around its record would
# otherwise send a small reduce on every dip and never buy it back
WAIT_REDUCE_MIN_SHRINK = 0.10
# state/signal_gate_books.json = {key: {book, members: {strategy: {wp, wa, released, left, late}}}} or
# {key: {blocked: true}}. What a waiting key may reduce (Wei 2026-12-05, 12-06) is kept per gated
# strategy: each one's own shrink since its start (wa × wp → amount × signal now, the shrunk ones only)
# less what was already released for it; the key's cap is their sum. A release is booked to the
# strategies by the book's fall (fills, not orders): first to this round's room (left) in proportion,
# then to releases still out from earlier rounds (late) — each of those counts the fall as its own,
# since whose order filled is unknown (sells less, never twice); a book that grows books nothing
# and forgets nothing. A neighbour's held reduce and another waiting strategy's surplus never enter it. When a strategy's start is re-recorded (the
# amounts at a new process or under HALT, the signal at another 啟動，等新訊號), its part held stays
# what it was: released = new start − min(part held, exposure now), never below 0 — a shrink it had
# not released by then counts as used (Wei 12-06 B-1d), one it had released never goes out again, an
# older release of one strategy never eats another's (re-audit r4 B-1h, B-1i). A strategy with no
# record starts at 0 (a new wait). A broken file is kept as .corrupt and every key waiting then is
# blocked until it stops waiting; a malformed entry blocks only its key (B-1g).
_GATE_BOOKS_PATH = p('state/signal_gate_books.json')
_wait_state_loaded = False


def _load_dict(path):
    try:
        d = load_json(path)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _write_dict(path, d):
    _keep_in_preview('a signal wait')
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(d, f, indent=2)
        atomic_replace(tmp, path)
    except OSError as e:
        logging.warning(f'{path} persist failed: {e}')


def _load_gate_amounts():
    return {str(k): float(v) for k, v in (_load_dict(_GATE_AMOUNTS_PATH) or {}).items() if _finite(v)}


def _wait_member_ok(m):
    return (isinstance(m, dict) and all(_finite(m.get(f)) for f in ('wp', 'wa', 'released', 'left'))
            and ('late' not in m or _finite(m['late']))
            and all(float(m.get(f, 0.0)) >= 0 for f in ('released', 'left', 'late')))


def _wait_entry_ok(v):
    if isinstance(v, dict) and v.get('blocked') is True:
        return True
    return (isinstance(v, dict) and _finite(v.get('book')) and isinstance(v.get('members'), dict)
            and all(_wait_member_ok(m) for m in v['members'].values()))


def _wait_book_any(members, fell):
    # a fall read from the book (not this round's own fills): this round's room (left, whether or not its order went
    # out) takes it in proportion, once in total, as _wait_book; whose earlier release filled is unknown, so each
    # member with one still out (late) also counts the rest of the fall it did not take through left, up to its own
    # late — sells less, never twice (re-audit r9 P2-P, r10)
    total = sum(m.get('left', 0.0) for m in members.values())
    share = min(1.0, fell / total) if fell > 0 and total > 0 else 0.0
    for n, m in members.items():
        gl = m.get('left', 0.0) * share
        gt = min(m.get('late', 0.0), fell - gl) if fell > 0 else 0.0
        if gl > 0 or gt > 0:
            members[n] = dict(m, released=m['released'] + gl + gt, left=m.get('left', 0.0) - gl, late=m.get('late', 0.0) - gt)


def _wait_book(members, fell):
    """Book a fall of the key's book to the members: first in proportion to this round's room (left), what
    is over to an older release that has not filled yet (late) — never past either (re-audit r6 P2-A:
    a room never sent must not take another strategy's fill)."""
    for f in ('left', 'late'):
        total = sum(m.get(f, 0.0) for m in members.values())
        if fell <= 0 or total <= 0:
            continue
        if f == 'late':
            # whose older release filled is unknown: each one with a release still out counts it (sells less, never
            # twice; re-audit r8 P2-M)
            for n, m in members.items():
                if m.get(f, 0.0) > 0:
                    got = min(m[f], fell)
                    members[n] = dict(m, released=m['released'] + got, late=m[f] - got)
            continue
        share = min(1.0, fell / total)
        for n, m in members.items():
            if m.get(f, 0.0) > 0:
                members[n] = dict(m, released=m['released'] + m[f] * share, **{f: m[f] * (1 - share)})
        fell -= total * share


def _wait_write(keep):
    _keep_in_preview('a signal wait')
    os.makedirs(os.path.dirname(_GATE_BOOKS_PATH), exist_ok=True)
    tmp = _GATE_BOOKS_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(keep, f, indent=2)
    atomic_replace(tmp, _GATE_BOOKS_PATH)


def _wait_books(target, gated_keys, book):
    """({key: {strategy: room}}, {key: {strategy: released}}) for the gated keys (room = its own shrink
    since its start − released for it; {} = blocked), the records brought up to this round's book and
    starts (see _GATE_BOOKS_PATH). Raises when the record cannot be read for the moment or written: the
    caller releases nothing that round."""
    stored, broken = {}, False
    if os.path.exists(_GATE_BOOKS_PATH):
        try:
            stored = load_json(_GATE_BOOKS_PATH, encoding='utf-8')
        except ValueError:
            stored = None
        # an OSError (locked by a scanner for a moment) propagates: this round releases nothing, the record stays
        if not isinstance(stored, dict):
            # nothing in it can be trusted: kept for a look (an earlier copy too); every key waiting now
            # holds as before the cap
            atomic_replace(_GATE_BOOKS_PATH, f"{_GATE_BOOKS_PATH}.corrupt-{time.strftime('%Y%m%d%H%M%S')}")
            stored, broken = {k: {'blocked': True} for k in gated_keys}, True
    keep, rooms, released = {}, {}, {}
    for k in sorted(gated_keys):
        old = stored.get(k)
        if old is not None and (not _wait_entry_ok(old) or old.get('blocked')):
            keep[k], rooms[k] = {'blocked': True}, {}
            continue
        now_book = _signed_size(book.get(k))
        members = {n: dict(m) for n, m in old['members'].items()} if old else {}
        if old:
            # what the book did since the last round's own fills were booked (_wait_settle): a fall is a
            # late or async fill of a release, or the user's own cut — booked; a growth is not ours — ignored
            ob = float(old['book'])
            _wait_book_any(members, abs(ob) if ob * now_book <= 0 else max(0.0, abs(ob) - abs(now_book)))
        cur = {}
        for c in target[k].get('contributors') or []:
            if 'wait_position' not in c:
                continue   # NaN this round: its record waits as it is
            wp, wa = float(c['wait_position']), float(c['wait_amount'])
            start, now = abs(wa * wp), abs(float(c['amount']) * float(c['position']))
            m = members.get(c['strategy'])
            if m is None:
                m = {'wp': wp, 'wa': wa, 'released': 0.0, 'left': 0.0}
            elif (m['wp'], m['wa']) != (wp, wa):
                # a new start: the part it holds stays; a shrink it had not released counts as used (B-1d)
                held = abs(m['wa'] * m['wp']) - m['released'] if m['wp'] * wp > 0 else start
                m = {'wp': wp, 'wa': wa, 'released': max(0.0, start - min(held, now)), 'left': m['left'], 'late': m.get('late', 0.0)}
            cur[c['strategy']] = float(c.get('wait_shrink') or 0)
            members[c['strategy']] = m
        rooms[k] = {}
        for n, m in members.items():
            room = max(0.0, cur[n] - m['released']) if n in cur else 0.0
            # this round's room is booked first; what was booked-to before and is over this room waits in late
            # for a release that fills after its strategy is back within 10% or reads NaN (re-audit r5 P2-1)
            members[n] = dict(m, left=room, late=max(0.0, m['left'] + m.get('late', 0.0) - room))
            if n in cur:
                rooms[k][n] = room
        keep[k] = {'book': now_book, 'members': members}
        released[k] = {n: m['released'] for n, m in members.items()}
    if broken or keep != stored:
        _wait_write(keep)
    return rooms, released


def _wait_settle(fills):
    """This round's own fills on the keys that released ({key: signed fill}): booked to the members now, so
    a growth arriving with them next round (a late fill of something else) cannot hide them. A failure
    leaves them to next round's fall (_wait_books)."""
    if not fills:
        return
    try:
        stored = load_json(_GATE_BOOKS_PATH, encoding='utf-8')
        for k, f in fills.items():
            e = stored.get(k)
            if not f or not _wait_entry_ok(e) or e.get('blocked'):
                continue
            ob = float(e['book'])
            nb = ob + f
            members = {n: dict(m) for n, m in e['members'].items()}
            _wait_book(members, abs(ob) if ob * nb <= 0 else max(0.0, abs(ob) - abs(nb)))
            stored[k] = {'book': nb, 'members': members}
        _wait_write(stored)
    except Exception as e:  # the next round books it from the book's fall
        logging.warning(f"[reconcile] wait fills not booked ({type(e).__name__}: {e}) — next round reads them from the book")


def _wait_reduce_cap(row, signed_book, room):
    """The target a waiting key may reduce to this round: toward its net target, by at most room (what
    the shrunk gated members have left, _wait_books)."""
    a, t = signed_book, _signed_size(row)
    if native_units(row.get('asset_spec'), row.get('exchange')):
        room = math.floor(room + 1e-9)   # whole lots, never past the shrink
    step = min(abs(a) - abs(t), room)
    return _signed_target_row(row, a - math.copysign(step, a)) if step > 0 else None


def _refresh_gate_amounts(fresh):
    """Record each gated strategy's amount the first round it waits; drop the ones that left."""
    stored = _load_dict(_GATE_AMOUNTS_PATH)
    have = {} if fresh else _load_gate_amounts()
    amounts = strategy_amounts(load_portfolio_config())
    keep = {n: have[n] if n in have else float(amounts[n])
            for n in _load_signal_gate() if _finite(amounts.get(n))}
    if keep != stored:
        _write_dict(_GATE_AMOUNTS_PATH, keep)


# ── market dimension (spot vs swap) ─────────────────────────────────────────
# A strategy declares MARKET = "spot" in its strategy.py (same constant the
# platform's portfolio_reporter reads); undeclared = "swap" — every pre-2026-08
# fleet strategy is a perp strategy, so the default keeps them unchanged.
# Spot and swap flows through the SAME reconcile pipeline, distinguished by the
# target/actual KEY: swap keys stay the plain canonical symbol ("BTCUSDT",
# backward compatible with every existing snapshot/consumer), spot keys carry
# an "@spot" suffix ("BTCUSDT@spot"). place_order wirings split the key via
# split_key() and route to the venue's spot or perp execution.

_MARKET_RE = re.compile(r'^\s*MARKET\s*=\s*["\']([a-z]+)["\']', re.M)
SPOT_SUFFIX = '@spot'


def _strategy_source(name):
    """strategy.py as text for the constant regexes. Decoded as Python would (a PEP 263 coding
    line, else UTF-8); a file in neither (a Big5 save) is read with replacement characters
    rather than raising — the constants are ASCII, and a decode error here used to take the
    whole reconcile round down with it. OSError is the caller's."""
    import tokenize
    try:
        with tokenize.open(f'strategies/{name}/strategy.py') as f:
            return f.read()
    except (SyntaxError, ValueError):
        with open(f'strategies/{name}/strategy.py', 'rb') as f:
            return f.read().decode('utf-8', 'replace')


def strategy_market(name):
    """'spot' | 'swap' from the strategy.py MARKET constant (default swap)."""
    try:
        m = _MARKET_RE.search(_strategy_source(name))
        return m.group(1) if m else 'swap'
    except (OSError, ValueError):
        return 'swap'


def market_key(symbol, market):
    """Canonical reconcile key: plain symbol for swap, symbol@spot for spot."""
    return symbol + SPOT_SUFFIX if market == 'spot' else symbol


def split_key(key):
    """'BTCUSDT@spot' -> ('BTCUSDT', 'spot'); 'BTCUSDT' -> ('BTCUSDT', 'swap')."""
    key = str(key)
    if key.endswith(SPOT_SUFFIX):
        return key[:-len(SPOT_SUFFIX)], 'spot'
    return key, 'swap'


# ── execution contract (TXF / MXF / TMF) ────────────────────────────────────
# The three index futures run on one series (lib.data.fetch_twfutures_ohlcv maps
# MXF/TMF to TXF), so a strategy's SYMBOL only picks the contract it trades.
# portfolio_config["contracts"] = {strategy: root} swaps that contract without
# touching the strategy — a deployment setting written by the UI save
# (runtime _cmd_amounts, UI-authoritative like `amounts`). The book key IS the
# root, so every strategy→key mapping goes through execution_symbol.
TXF_FAMILY = ('TXF', 'MXF', 'TMF')
# TWD per index point: 1 TXF = 4 MXF = 20 TMF. A close of a contract no strategy
# trades any more (the one switched away from) is valued with the KEY's own
# number — the strategy's spec already says the new contract.
TXF_FAMILY_CONTRACT_VALUE = {'TXF': 200, 'MXF': 50, 'TMF': 10}


def txf_root(symbol):
    """'TXF' / 'MXF' / 'TMF' for a family symbol (Shioaji 'R1' suffix accepted), else None."""
    s = str(symbol or '').replace('-', '').upper()
    if s.endswith('R1') and len(s) > 2:
        s = s[:-2]
    return s if s in TXF_FAMILY else None


def execution_symbol(name, signal_symbol, config):
    """The symbol strategy `name` trades: its contracts override when the signal
    symbol is a TXF-family root and the override is one too, else the symbol."""
    if not txf_root(signal_symbol):
        return signal_symbol
    want = ((config or {}).get('contracts') or {}).get(name)
    return want if isinstance(want, str) and want in TXF_FAMILY else signal_symbol


def is_txf_family_key(key):
    sym, market = split_key(key)
    return market != 'spot' and txf_root(sym) is not None


def spot_symbols():
    """Plain symbols whose SPOT inventory the reconciler must read = symbols of
    funded spot strategies (amount != 0 — position 0 still needs the inventory
    visible, or a target that drops to 0 could never sell down). SCOPING RULE:
    only these ever enter `actual` — personal coins in any other symbol must
    never grow sell orders."""
    config = load_portfolio_config()
    amounts = strategy_amounts(config)
    exchanges = config.get('exchanges', {})
    out = set()
    for name, state in load_all_states().items():
        sym = (state.get('symbol') or '').replace('-', '').upper()
        if sym and exchanges.get(name) and float(amounts.get(name, 0)) != 0 \
                and _paper_tw_market(exchanges.get(name), sym, strategy_market(name)) == 'spot':
            out.add(sym)
    return out


_SPOT_SCOPE_PATH = p('manager/spot_scope.json')


# threshold default is manager/reconciler.py THRESHOLD (both lib.execute.RECONCILE_THRESHOLD):
# a scope threshold above the reconcile one strands inventory in scope forever
# (rows below reconcile threshold never sell, never leave scope) — audit L1
def spot_scope(inventory_value_fn, threshold=RECONCILE_THRESHOLD):
    """{symbol: usd_value} of every spot inventory the reconciler must treat
    as `actual` — and the rule that makes REMOVING a spot strategy exit its
    position instead of orphaning it (futures parity: strategy leaves →
    position closes).

    Scope = funded spot strategies (spot_symbols) ∪ previously-managed symbols
    persisted in manager/spot_scope.json. A symbol leaves the persisted scope
    only when its inventory value drops below the reconcile threshold — so
    after removal the actual-only row keeps generating sell orders until the
    inventory is gone. Personal coins in symbols no strategy targets never
    enter. A targeted symbol's wallet is one pool of the bot's and the user's
    coins, so what the bot may sell is never read from it: under
    own_positions_only the diff is against the book and a spot sell is capped
    at min(book quantity, wallet) — a book row without a quantity is not sold
    at all (lib.venue_wiring._spot_legacy_refused). Only the explicit
    `"self_ledger": false` opt-out still trades the whole pool (audit M5).
    inventory_value_fn(symbol) -> USD value; its errors PROPAGATE
    (a failed read silently dropping a symbol from scope would strand
    inventory — same error contract as get_positions)."""
    targeted = spot_symbols()
    try:
        prev = set(load_json(_SPOT_SCOPE_PATH))
    except FileNotFoundError:
        prev = set()
    except (ValueError, TypeError):
        # not a list of symbols (a crash mid-write before atomic writes): what it held is gone
        # either way; set aside so it is not lost for good, start from the targets
        logging.error(f'{_SPOT_SCOPE_PATH} unreadable — set aside as .corrupt; previously '
                      f'managed spot symbols outside the targets are no longer in scope')
        atomic_replace(_SPOT_SCOPE_PATH, _SPOT_SCOPE_PATH + '.corrupt')
        prev = set()
    # any other OSError (still locked after the retries) propagates: a scope read without the
    # persisted symbols would drop them and strand their inventory (the contract above)
    values = {}
    for sym in sorted(targeted | prev):
        values[sym] = float(inventory_value_fn(sym))
    keep = targeted | {s for s, v in values.items() if v >= threshold}
    try:  # best-effort persist — next round recomputes from targets anyway
        os.makedirs(os.path.dirname(_SPOT_SCOPE_PATH), exist_ok=True)
        tmp = f'{_SPOT_SCOPE_PATH}.{os.getpid()}.tmp'  # the reconciler and flatten both write it
        with open(tmp, 'w') as f:
            json.dump(sorted(keep), f)
        atomic_replace(tmp, _SPOT_SCOPE_PATH)
    except OSError as e:
        logging.warning(f'spot_scope persist failed: {e}')
    return values


# ── UI-authoritative 下單設定 (deployment redline L2) ───────────────────────
# manager/amounts.ui.json is written by the platform runtime (command_listener)
# after every successful web save of amounts/exchanges — the LAST UI-confirmed
# copy. When it exists, load_portfolio_config() REPLACES the returned dict's
# amounts/exchanges with it — ONE choke point, so every downstream reader
# (aggregate_portfolio, spot_symbols, strategy_amounts, resume_wait, venue
# detection…) gets the override for free instead of each re-implementing it
# (audit P1-1: a guard on a helper nothing calls is a guard on dead code).
# An agent talked into hand-editing the config can no longer change what
# trades. Missing or corrupt file = fail-open, exactly the pre-guard behavior
# (incl. the legacy weights fallback): the guard only tightens after the
# user's first UI save. A mismatch alerts the user once (24h cooldown via a
# state/ stamp-file mtime) so the override is never silent. Every OTHER key
# (execution, asset_specs, self_ledger…) is untouched — order-style etc. stay
# agent-editable.
_UI_MIRROR_PATH = 'manager/amounts.ui.json'
_UI_ALERT_STAMP_PATH = 'state/ui_amounts_alert'
_UI_ALERT_COOLDOWN_S = 24 * 3600
_UI_ALERT_MSG = ('網頁儲存與機器設定不一致,以投資組合頁為準——'
                 '請重存一次下單設定')
# The event half has its own, shorter stamp. lib/events says "cooldown is the
# platform's job", but the platform's 6h P2 cooldown only gates the Telegram
# exit — every event still lands and counts against DAILY_EVENT_QUOTA (500).
# load_portfolio_config runs on every strategy tick, so a 1-min strategy with
# a persistent mismatch is 1,440 events/day: quota gone by 08:20 and that
# user's P1 halt / order_error silently dropped for the rest of the day.
# 1h (not the TG 24h): 24/day per distinct diff stays far under quota, and
# the workspace event list still sees a mismatch that reappears within the
# day. The stamp body is the diff fingerprint, so a NEW mismatch (different
# strategy / amount) is not hidden behind an old one's window.
_UI_EVENT_STAMP_PATH = 'state/ui_amounts_event'
_UI_EVENT_COOLDOWN_S = 3600


def _load_ui_mirror():
    """{'amounts': {name: float}, 'exchanges': {name: str}[, 'contracts':
    {name: root}][, 'allocations': {name: {account: float}}]} from the UI mirror,
    or None when absent/invalid (fail-open — see section comment; lib.accounts.mirror_valid
    is the same test). `contracts` only when the mirror carries the key: a mirror
    written by a runtime that predates it must not clear the config's overrides
    (that would trade the saved TMF lots as TXF lots). `allocations` likewise only
    when present, but its absence means none (load_portfolio_config)."""
    try:
        raw = load_json(_UI_MIRROR_PATH)
        amounts = raw.get('amounts')
        exchanges = raw.get('exchanges')
        if not isinstance(amounts, dict) or not isinstance(exchanges, dict):
            return None
        out = {'amounts': {str(k): float(v) for k, v in amounts.items()},
               'exchanges': {str(k): str(v if v is not None else '')
                             for k, v in exchanges.items()}}
        if 'contracts' in raw:
            contracts = raw.get('contracts')
            if not isinstance(contracts, dict):
                return None
            out['contracts'] = {str(k): str(v) for k, v in contracts.items() if v in TXF_FAMILY}
        if 'allocations' in raw:
            allocations = raw.get('allocations')
            if not isinstance(allocations, dict) \
                    or not all(isinstance(row, dict) for row in allocations.values()):
                return None
            out['allocations'] = {str(k): {str(a): float(v) for a, v in row.items()}
                                  for k, row in allocations.items()}
        return out
    except (OSError, ValueError, TypeError):
        return None


def _ui_event_due(diff):
    """True unless a ui_override event for this same `diff` landed within
    _UI_EVENT_COOLDOWN_S. Stamps BEFORE the caller emits (same trade-off as
    the Telegram stamp below); any stamp read/write error → True, one extra
    event beats a missed one."""
    try:
        key = hashlib.sha1(json.dumps(diff, sort_keys=True, default=str)
                           .encode()).hexdigest()
    except Exception as e:
        logging.warning(f'ui override event key failed: {e}')
        return True
    try:
        with open(_UI_EVENT_STAMP_PATH) as f:
            same = f.read().strip() == key
        if same and time.time() - os.path.getmtime(_UI_EVENT_STAMP_PATH) < _UI_EVENT_COOLDOWN_S:
            return False
    except OSError:
        pass
    try:
        os.makedirs(os.path.dirname(_UI_EVENT_STAMP_PATH), exist_ok=True)
        with open(_UI_EVENT_STAMP_PATH, 'w') as f:
            f.write(key)
    except OSError as e:
        logging.warning(f'ui override event stamp failed: {e}')
    return True


def _ui_override_alert(diff=None):
    """Tell the user the UI copy overrode the config — Telegram once per 24h,
    event once per 1h per distinct `diff`. Stamps are written BEFORE sending
    so a slow send can't spam; a failed stamp write still sends (a broken disk
    already alerts loudly elsewhere — silence here would hide that the agent's
    change didn't take).
    `diff` = whatever identifies this mismatch (config vs UI amounts/exchanges);
    the event half dedups on it — see _UI_EVENT_STAMP_PATH."""
    try:
        from lib.events import emit
        if _ui_event_due(diff):
            emit("ui_override")
    except Exception:
        pass
    try:
        if os.path.exists(_UI_ALERT_STAMP_PATH) and \
                time.time() - os.path.getmtime(_UI_ALERT_STAMP_PATH) < _UI_ALERT_COOLDOWN_S:
            return
        os.makedirs(os.path.dirname(_UI_ALERT_STAMP_PATH), exist_ok=True)
        with open(_UI_ALERT_STAMP_PATH, 'w') as f:
            f.write(datetime.utcnow().isoformat())
    except OSError as e:
        logging.warning(f'ui override alert stamp failed: {e}')
    try:
        from lib.notify import send_text
        send_text(_UI_ALERT_MSG)
    except Exception as e:
        logging.error(f'[notify-unavailable] ({e}) {_UI_ALERT_MSG}')


_PORTFOLIO_CONFIG_PATH = 'manager/portfolio_config.json'
_unconfigured_logged = False


def portfolio_configured():
    """True once the user has saved amounts at least once: portfolio_config.json
    (or the UI mirror the platform writes just before it) exists. A MISSING file
    is "never configured", not "every amount is 0" — see reconcile()."""
    return os.path.exists(_PORTFOLIO_CONFIG_PATH) or os.path.exists(_UI_MIRROR_PATH)


def own_positions_only(config):
    """True = the bot diffs, sizes and closes against its OWN book (the
    self-ledger), never the account's whole position — a position the bot did
    not open is never touched (Wei 2026-09-23). Every machine, whatever its
    config says, except one whose config explicitly carries
    `"self_ledger": false` (account-read mode kept as an explicit opt-out;
    nothing in Blave writes that value). A missing key used to mean
    account-read, which read a user's manual positions as the bot's and closed
    them whenever no strategy targeted them."""
    return (config or {}).get('self_ledger') is not False


def load_portfolio_config():
    """Load portfolio_config.json from manager/ directory.

    Deployment redline (L2): when manager/amounts.ui.json exists, the
    returned dict's `amounts`/`exchanges` come from IT — see the
    UI-authoritative section above. Single choke point for the override."""
    path = 'manager/portfolio_config.json'
    if not os.path.exists(path):
        config = {'account_value': 0, 'weights': {}, 'exchanges': {}, 'asset_specs': {}}
    else:
        config = load_json(path)
    ui = _load_ui_mirror()
    if ui is not None and isinstance(config, dict):
        if config.get('amounts') != ui['amounts'] \
                or config.get('exchanges') != ui['exchanges'] \
                or ('contracts' in ui and (config.get('contracts') or {}) != ui['contracts']) \
                or (config.get('allocations') or {}) != ui.get('allocations', {}):
            _ui_override_alert((config.get('amounts'), config.get('exchanges'), ui))
        config['amounts'] = ui['amounts']
        config['exchanges'] = ui['exchanges']
        if 'contracts' in ui:
            config['contracts'] = ui['contracts']
        # a new key, never written by an older runtime: a mirror without it saves no allocation,
        # and one hand-written into the config alone does not count (redline L2)
        if 'allocations' in ui:
            config['allocations'] = ui['allocations']
        else:
            config.pop('allocations', None)
    account = os.environ.get('BLAVE_ACCOUNT')
    if account and isinstance(config, dict):
        config = account_config(config, account)
    return config


def _amount_value(v):
    """A saved amount as a float; one that is not a number reads NaN (held as unreadable by
    aggregate_portfolio, spec reconciler-bad-files §2.3), never 0 (closed) and never an error that
    stops the round. Numbers, NaN, inf and negatives come through as they are."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return float('nan')


def _amount_ok(v):
    """A usable amount: a finite number, 0 or more (runtime _cmd_amounts saves nothing else)."""
    return _finite(v) and v >= 0


def account_config(config, account):
    """The config as one exchange account's process trades it (spec multi-account-per-host v3 §5.2):
    `amounts` = that account's dollars, `exchanges` = its venue, `allocations` spent. The legacy
    account keeps `amounts` and `exchanges` as saved — every member, routed to it, its share (0 =
    converge to flat) — less a member whose `exchanges` names another venue (coexist spec §2.2 (3):
    the TW broker or paper account beside it trades that one; an empty or missing route stays, it
    follows the bound venue). Another account's members are those with a cell for it (0 included); a
    strategy funded only elsewhere is no member here, so neither traded nor frozen as unrouted. A cell
    that is not a number reads NaN (_amount_value): held as unreadable, never 0."""
    from lib import accounts
    config = dict(config)
    allocations = config.pop('allocations', None)
    if not accounts.is_scoped(account):
        routes = config.get('exchanges')
        if isinstance(routes, dict):
            other = {n for n, v in routes.items() if v and accounts.venue_of(str(v)) != account}
            if other:
                config['exchanges'] = {n: v for n, v in routes.items() if n not in other}
                if isinstance(config.get('amounts'), dict):
                    config['amounts'] = {n: v for n, v in config['amounts'].items() if n not in other}
        return config
    amounts = config.get('amounts')
    rows = allocations if isinstance(allocations, dict) else {}
    mine = {n: r[account] for n, r in rows.items()
            if isinstance(r, dict) and account in r and (not isinstance(amounts, dict) or n in amounts)}
    config['amounts'] = {n: _amount_value(v) for n, v in mine.items()}
    config['exchanges'] = {n: accounts.venue_of(account) for n in mine}
    config['weights'] = {}  # the pre-`amounts` sizing never reaches an added account
    return config


def portfolio_members():
    """Strategy names that belong to the portfolio — the keys of
    portfolio_config["exchanges"].

    There is deliberately no separate membership list. `exchanges` is already
    the hand-maintained record of "this strategy is deployed to trade on X",
    already the thing manager.py never overwrites, and already what decides
    whether a strategy trades. Making it decide weighting too means one list
    instead of two that can disagree.

    Returns None when nothing has been routed yet — "no list has been drawn up"
    rather than "the list is empty". Callers then weight everything, which is
    the behaviour that existed before members did, so a fresh machine still
    works before the user has deployed anything.

    Why it matters: weights sum to 1 across whatever goes into the optimiser.
    A backtest-only experiment left in that pool takes a share of the capital
    purely by existing, and the strategies actually trading get sized down for
    it — silently, since nothing anywhere reports that split.

    Deployment redline (L2): the exchanges dict read here is already the
    UI-authoritative copy — load_portfolio_config applies the override.
    """
    exchanges = load_portfolio_config().get('exchanges') or {}
    return set(exchanges) or None


def load_all_states():
    """Load all strategy state files. Returns {strategy_name: state_dict} — only states that can be
    traded from (load_states)."""
    return load_states()[0]


def load_states():
    """({strategy: state}, {strategy: why unreadable}) for every strategies/*/state.json: one that
    cannot be traded from (_read_state) is in the second only, so no caller raises on its content."""
    states, unreadable = {}, {}
    for path in glob.glob('strategies/*/state.json'):
        name = os.path.basename(os.path.dirname(path))
        try:
            state, why = _read_state(name)
        except FileNotFoundError:
            continue
        if why:
            logging.debug(f"state {path} unreadable: {why}")
            unreadable[name] = why
        else:
            states[name] = state
    return states, unreadable


def removed_asset_specs(config, target):
    """{key: asset_spec} for the strategies aggregate_portfolio left out (amount
    0, unpicked) whose spec is still in the config — keyed like their target
    row would be, so a close-on-removal row finds the spec its entry used."""
    out = {}
    specs = config.get('asset_specs')
    if not isinstance(specs, dict) or not specs:
        return out
    states = load_all_states()
    for name, spec in specs.items():
        sym = (states.get(name) or {}).get('symbol')
        if not isinstance(spec, dict) or not sym:
            continue
        sym = execution_symbol(name, str(sym).replace('-', '').upper(), config)
        key = market_key(sym, strategy_market(name))
        if key not in target:
            out.setdefault(key, spec)
    for name, spec in specs.items():
        # the contract a strategy was switched away from: its spec now says the
        # new contract, so the old key's close is valued with the key's own
        # contract_value (paper refuses a fill whose value differs from the held)
        root = txf_root((states.get(name) or {}).get('symbol'))
        if not root or not isinstance(spec, dict) or spec.get('type') != 'futures_contracts':
            continue
        for k in TXF_FAMILY:
            if k in target:
                continue
            have = out.get(k)
            if have is None or have.get('contract_value') != TXF_FAMILY_CONTRACT_VALUE[k]:
                # only the unit fields: anything venue-specific in the strategy's
                # spec (a hand-written capital_symbol) names the NEW contract
                out[k] = {f: spec[f] for f in ('type', 'currency', 'lot_size') if f in spec}
                out[k]['contract_value'] = TXF_FAMILY_CONTRACT_VALUE[k]
    return out


def strategy_amounts(config=None):
    """{strategy: dollars} — the per-strategy sizing base.

    `amounts` is canonical (2026-08-03: 金額是介面也是儲存 — what the user
    typed is what sizes positions, and it never drifts with equity). Configs
    from before the change have no `amounts`; for those, fall back to the old
    account_value × leverage × weight expression so existing deployments keep
    trading identically until they are re-saved from the web.

    Deployment redline (L2): a config loaded via load_portfolio_config already
    carries the UI-authoritative amounts (mirror override, incl. over this
    legacy fallback — the mirror always has an `amounts` dict).

    Several accounts (`allocations`, spec multi-account-per-host v3 §3.5): a
    process started for one account (BLAVE_ACCOUNT) gets that account's
    dollars; any other process the sum over every account, so every gate that
    asks "does this strategy trade" sees a strategy funded on any of them.
    """
    config = config if config is not None else load_portfolio_config()
    amounts = config.get('amounts')
    if isinstance(amounts, dict):
        out = {k: _amount_value(v) for k, v in amounts.items()}
        allocations = config.get('allocations')
        if not allocations:
            return out
        from lib import accounts
        account = accounts.current()
        if account:
            return accounts.account_amounts(out, allocations, account)
        return accounts.total_amounts(out, allocations)
    account_value = float(config.get('account_value', 0))
    leverage      = float(config.get('leverage', 1.0))
    weights       = config.get('weights', {}) or {}
    return {k: account_value * leverage * float(w) for k, w in weights.items()}


def funded_names(config=None):
    """Members with money on any account — "is it trading", whatever process asks."""
    config = config if config is not None else load_portfolio_config()
    amounts = config.get('amounts')
    if isinstance(amounts, dict):
        from lib import accounts
        return accounts.funded({k: _amount_value(v) for k, v in amounts.items()}, config.get('allocations'))
    return {k for k, v in strategy_amounts(config).items() if v > 0}


def strategy_venues(name, config=None):
    """The venues `name` trades on: each funded account's venue, else its `exchanges` route."""
    config = config if config is not None else load_portfolio_config()
    from lib import accounts
    return accounts.venues(name, config.get('amounts') or {}, config.get('exchanges') or {},
                           config.get('allocations'))


def _unrouted_member_keys(amounts, exchanges, states, config, book=None):
    """[(name, key)] for every `amounts` member whose routing is blank: the keys its state
    trades (Type C: every weight; else its symbol, routed by its contract), or, with no
    readable state, the key stats.json / SYMBOL name. A member whose key cannot be told at all
    is left out (logged) — it has never traded anything to protect.

    A TW stock key outside spot also holds its `@spot` twin: routed to paper it was
    bought as cash shares (_paper_tw_market), and a blank route no longer says whether
    it was paper — holding only `2330` let the reconciler sell the `2330@spot` it owns.
    `book` (the own-positions book's keys) narrows that to a twin the book really holds,
    so a strategy that never bought on paper does not freeze another one's entry on
    `2330@spot`; None (account-read mode, or the book unreadable) holds the twin."""
    out = []
    for name in amounts:
        if (exchanges or {}).get(name):
            continue
        state = states.get(name) or {}
        market = strategy_market(name)
        keys = []
        if isinstance(state.get('weights'), dict):
            keys = [market_key(str(sym).replace('-', '').upper(), market) for sym in state['weights']]
        elif state.get('symbol'):
            sym = execution_symbol(name, str(state['symbol']).replace('-', '').upper(), config)
            keys = [market_key(sym, market)]
        else:
            k = _strategy_key(name)
            if k:
                keys = [k]
            else:
                logging.warning(f"[portfolio] {name}: no exchange routed and no symbol to hold")
        twins = [market_key(split_key(k)[0], 'spot') for k in keys
                 if split_key(k)[1] != 'spot' and _tw_stock(split_key(k)[0])]
        twins = [t for t in twins if book is None or t in book]
        out.extend((name, k) for k in dict.fromkeys(keys + twins))
    return out


# A funded member that has not written its first state.json yet (just joined — runtime
# _retire_prejoin_signals moved an old one away — or never computed) leaves what it replaces on
# the book until it does. Without it, swapping a strategy for a new version on the same coin closed
# the position one round (the newcomer contributes nothing yet) and bought it back the next.
# What it replaces is fixed at its first trusted round from the previous round's snapshot: the
# shares of the members that no longer contribute (left `amounts`, set to 0, waiting again), each
# bounded by what the book holds beyond the others' share — a target that never reached the book
# (HALT, a rejected order, a hand close, a signal gate) is nothing to keep. In account-read mode the
# book also moves by hand and with the mark: each round the hold shrinks (never grows) to what the
# book has beyond the others' share as of the previous round, so a neighbour's stop after a hand
# close is not absorbed by a hold the book no longer has. Inside the window the key's target is the
# others' target now plus that hold, clamped into [book now, others now] and into [book now, this
# same round's target without the wait] — the second bound is the guarantee: no round sends more
# than, or the other way from, what it would send without the wait. Two newcomers on one key swap
# together (the first to compute waits for the other) only where that bound allows. A newcomer
# routed to another exchange than the book's / the leavers' holds nothing: the old position is on an
# account the newcomer's exits never reach. A member that has had a share of the key is never a
# newcomer: waiting again it is a departure whose own next signal trades. One bar of the newcomer's
# INTERVAL at most, never longer than FIRST_SIGNAL_WAIT_MAX_S: past that it is reconciled as before
# (no state = no contribution), so a member that never computes can never park an exit.
FIRST_SIGNAL_WAIT_MAX_S = 7200
_FIRST_SIGNAL_WAIT_PATH = p('state/first_signal_wait.json')
_FIRST_SIGNAL_CLOCK_SKEW_S = 300
_INTERVAL_RE = re.compile(r'^\s*INTERVAL\s*=\s*["\']([^"\']+)["\']', re.M)
# same rule as the shell's trUniverse (# comments stripped first): what the save dialog can see
# is what is held
_UNIVERSE_RE = re.compile(r'^UNIVERSE\s*=\s*\[([^\]]*)\]', re.M)
# the book a failed write could not persist: newer than the file, so the next round reads it —
# a full disk must not restart every window each round
_first_signal_unsaved = None
_first_signal_errors = set()


def _strip_py_comments(src):
    """src without its # comments; a # inside a '…' / "…" literal on that line is kept."""
    out = []
    for line in src.split('\n'):
        quote, esc, cut = None, False, len(line)
        for i, ch in enumerate(line):
            if esc:
                esc = False
            elif quote:
                if ch == '\\':
                    esc = True
                elif ch == quote:
                    quote = None
            elif ch in '"\'':
                quote = ch
            elif ch == '#':
                cut = i
                break
        out.append(line[:cut])
    return '\n'.join(out)


def _bar_seconds(name):
    """The strategy's INTERVAL in seconds, None without a readable one (Type B)."""
    try:
        m = _INTERVAL_RE.search(_strategy_source(name))
        from lib.bar_ready import interval_to_timedelta
        bar = interval_to_timedelta(m.group(1)).total_seconds() if m else None
    except (OSError, ValueError, OverflowError):
        bar = None
    return bar if bar and bar > 0 else None


def _first_signal_window_s(name):
    bar = _bar_seconds(name)
    return min(bar, FIRST_SIGNAL_WAIT_MAX_S) if bar else FIRST_SIGNAL_WAIT_MAX_S


# A scheduled Type A/C tick that keeps failing leaves state.json at its last good target, and the
# reconciler would keep trading toward it (a US strategy hand-run once, then refused every tick).
# Stale = wait_for_bar's last failure (a failed run, or its expected bar 15 minutes overdue on a
# market whose hours it knows — data_missing_at) is newer than state.json AND recent (a failing strategy
# fails again every few minutes: 300s backoff, a 15-min stall throttle, a 20-min run timeout — so
# TARGET_STALE_RECENT_S covers the slowest repeat) AND state.json is older than TARGET_STALE_BARS
# bars, at least TARGET_STALE_FLOOR_S, plus TARGET_STALE_WEEKEND_S for daily-and-longer bars of
# a market that closes on weekends (not a crypto-only strategy). That age is wall-clock, except for
# an intraday TAIFEX index-futures strategy: session time only (_tw_fut_open_s).
# Recency matters for going stale: one transient error at the start of a data gap (a TAIFEX
# night-to-day gap, a weekend, a holiday) would otherwise read as stale for the whole gap. Once
# held (state/stale_share.json names it), the one way out is the strategy computing again:
# state.json written after the last failure (a good run also clears the failure). Left by
# design: a single failure while the next bar has not landed, on a target already past the age
# limit (after a long holiday), holds until that strategy's next good run. Type B (no INTERVAL,
# no bar_wait contract) is not judged.
# A target a wait_for_bar PRIME wrote (computed_behind: the expected bar not in, the data moved —
# Blave's TAIFEX minutes landing at FinMind's 17:00 with the night session open) is dated by its
# newest bar's close, not by state.json's mtime (_computed_data_at); while that bar is still pending
# the age check runs as if it had just failed. For an intraday TAIFEX index-futures strategy the
# limit is then TARGET_STALE_FLOOR_S of session time whatever the INTERVAL: a 13:45 signal computed
# at 17:05 is over two session hours old and is held at once, a 2h / 4h one included. A ready run
# (computed_behind False) keeps the old rule: an ordinary run while the next bar is pending (a
# weekend, the open's first bar a few seconds late) is not a failure.
# What it holds: only the stale member's own share of the key, and only from growing — see
# _stale_share_targets. The other members on the key trade normally.
TARGET_STALE_BARS = 2
TARGET_STALE_FLOOR_S = 1800
TARGET_STALE_RECENT_S = 2700
TARGET_STALE_WEEKEND_S = 2 * 86400
_stale_targets_logged = set()


_CRYPTO_FETCHERS = frozenset(('fetch_kline', 'fetch_kline_batch', 'fetch_bingx_kline', 'fetch_okx_kline',
                              'fetch_bitunix_kline', 'fetch_hyperliquid_kline'))
_FETCHER_RE = re.compile(r'\bfetch_[a-z0-9_]+\b')


def _named_fetchers(srcs):
    """The fetch_* names the sources mention (comments aside, strings included), less the
    functions they define themselves (the template's fetch_data, a helper) unless one reuses a
    lib.data fetcher's name. SyntaxError / ValueError on a source that does not parse."""
    import ast
    from lib import data
    lib_fetchers = set(data._PRICE_FETCHERS) | set(data._NON_PRICE_FETCHERS)
    found, local = set(), set()
    for src in srcs:
        local |= {n.name for n in ast.walk(ast.parse(src))
                  if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        found |= set(_FETCHER_RE.findall(_strip_py_comments(src)))
    return found - (local - lib_fetchers)


def _crypto_only(name):
    """Every lib.data fetcher the strategy names is a crypto kline (trades 7 days a week)."""
    try:
        found = _named_fetchers([_strategy_source(name)])
    except (OSError, ValueError, SyntaxError):
        return False
    return bool(found) and found <= _CRYPTO_FETCHERS


# TAIFEX index-futures sessions, Taipei (manager/wait_for_bar _TW_FUT_*): day 08:45–13:45, night
# 15:00–05:00, both opening Monday–Friday.
_TW_FUT_SYMBOL_RE = re.compile(r'^SYMBOL\s*=\s*["\'](?:TXF|MXF|TMF)(?:R1)?["\']', re.M)
_TW_FUT_SESSIONS = ((timedelta(hours=8, minutes=45), timedelta(hours=13, minutes=45)),
                    (timedelta(hours=15), timedelta(hours=29)))
_TPE_TZ = timezone(timedelta(hours=8))


def _tw_index_futures(name):
    """wait_for_bar's 'index' kind with TAIFEX data only (_tw_futures_kind + _tw_fut_data):
    TXF / MXF / TMF, every price fetcher a TAIFEX one."""
    try:
        src = _strategy_source(name)
        from lib.data import _PRICE_FETCHERS, _price_fetcher_scan
        names, _ = _price_fetcher_scan(src)
    except Exception:
        return False
    return ('fetch_twfutures_ohlcv' in src and bool(_TW_FUT_SYMBOL_RE.search(src)) and bool(names)
            and all(_PRICE_FETCHERS.get(n) == 'twfutures' for n in names))


def _tw_fut_open_s(t0, t1):
    """Seconds of [t0, t1] (epoch) inside a TAIFEX index-futures session. The holiday table is not
    read: a closed weekday counts as trading, as all of it did before."""
    a, b = datetime.fromtimestamp(t0, _TPE_TZ), datetime.fromtimestamp(t1, _TPE_TZ)
    day = datetime(a.year, a.month, a.day, tzinfo=_TPE_TZ) - timedelta(days=1)
    total = 0.0
    while day <= b:
        if day.weekday() <= 4:
            for lo, hi in _TW_FUT_SESSIONS:
                total += max(0.0, (min(b, day + hi) - max(a, day + lo)).total_seconds())
        day += timedelta(days=1)
    return total


# ── Woke from sleep (desktop 0.1.58, Wei 11-17 甲) ────────────────────────────────────────────────
# manager/reconciler sets this for WAKE_HOLD_MAX_S after the computer wakes. A funded Type A/C
# strategy that has not recomputed since the wake has its share held from growing — the same
# "only shrink" hold as a stale target (_stale_share_targets): entries and adds wait, reduces and
# closes go. The names are kept apart from the stale ones (anchor `wake`) so the stale release
# rule never takes them over: they leave when they recompute or when the window ends.
_wake_hold = None          # {'down_to': epoch, 'until': epoch}
_wake_hold_logged = set()
_TW_STOCK_DAILY_FETCHERS = frozenset(("fetch_twstock_price", "fetch_twstock_price_adj",
                                      "fetch_twstock_price_batch", "fetch_twstock_price_adj_batch",
                                      "fetch_twstock_wide"))


def set_wake_hold(down_to, until):
    global _wake_hold
    _wake_hold = {'down_to': float(down_to), 'until': float(until)}
    _wake_hold_logged.clear()


def clear_wake_hold():
    global _wake_hold
    _wake_hold = None


def _naive_utc(iso):
    try:
        t = datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return None
    return t.astimezone(timezone.utc).replace(tzinfo=None) if t.tzinfo else t


def _tw_stock_daily_one(name, cfg):
    spec = ((cfg or {}).get('asset_specs') or {}).get(name)
    if isinstance(spec, dict) and spec.get('type') == 'futures_contracts':
        return False
    try:
        from lib.data import _price_fetcher_scan
        names, _ = _price_fetcher_scan(_strategy_source(name))
    except Exception:
        return False
    return bool(names) and set(names) <= _TW_STOCK_DAILY_FETCHERS


def _recomputed_since_one(name, down_to, cfg=None):
    """runtime/portfolio_reporter._recomputed_since for one strategy (two update channels, so a
    copy; tests/check_wake_hold.py pins both on one fixture): its last processed bar is at least
    the bar that had just closed at down_to, or a check after down_to found nothing newer and did
    not fail. No INTERVAL (Type B) → True: the reconciler does not trade its signal. Any doubt → False."""
    try:
        bar = _bar_seconds(name)
        if not bar:
            return True
        td = timedelta(seconds=bar)
        epoch = datetime(1970, 1, 1)
        boot = epoch + timedelta(seconds=float(down_to))
        need = epoch + ((boot - epoch) // td) * td - td
        if td == timedelta(days=1) and _tw_stock_daily_one(name, cfg if cfg is not None else load_portfolio_config()):
            while need.weekday() >= 5:
                need -= td
        path = f'state/bar_wait/{name}.json'
        try:
            st = load_json(path)
            checked_after = os.path.getmtime(path) > float(down_to)
        except (OSError, ValueError):
            st, checked_after = {}, False
        st = st if isinstance(st, dict) else {}
        processed = _naive_utc(st.get('last_processed_bar'))
        if processed is not None and processed >= need:
            return True
        seen = _naive_utc(st.get('last_seen_bar'))
        failed_after = any(isinstance(st.get(k), (int, float)) and st[k] > float(down_to)
                           for k in ('last_attempt_failed_at', 'wrapper_error_alerted_at'))
        return bool(checked_after and not failed_after and processed is not None
                    and seen is not None and seen <= processed)
    except Exception as e:
        logging.warning(f"[portfolio] {name}: recompute check failed ({type(e).__name__}: {e}) — held")
        return False


def _wake_held(names, stale, now=None):
    """The names held because the computer woke and they have not recomputed since."""
    hold = _wake_hold
    now = time.time() if now is None else now
    if not hold or now >= hold['until']:
        return set()
    cfg = load_portfolio_config()
    return {n for n in names if n not in stale and not _recomputed_since_one(n, hold['down_to'], cfg)}


def _stale_target_age(name, now=None):
    """Seconds since `name`'s state.json was written when that target is stale, else None. An
    intraday TAIFEX index-futures strategy counts only session time: its target from the night's
    last bar is not hours old at the 08:45 open."""
    bar = _bar_seconds(name)
    if not bar:
        return None
    try:
        wait = load_json(f'state/bar_wait/{name}.json')
        # data_missing_at: the expected bar kept not coming (Blave answering 200 with nothing new)
        # — no run fails, yet the target is as old as if one had
        failed = max((v for v in (wait.get('last_attempt_failed_at'), wait.get('data_missing_at'))
                      if _finite(v)), default=None)
        written = os.path.getmtime(f'strategies/{name}/state.json')
    except (OSError, ValueError, AttributeError):
        return None
    now = time.time() if now is None else now
    data_at = _computed_data_at(wait, written, bar) if wait.get('computed_behind') is True else None
    if data_at is not None:
        written = data_at
        if wait.get('pending_since'):
            failed = now
    if not _finite(failed) or failed < written:
        return None  # the strategy computed after its last failure (a good run clears it too)
    tw_intraday = bar < 86400 and _tw_index_futures(name)
    age = _tw_fut_open_s(written, now) if tw_intraday else now - written
    if now - failed > TARGET_STALE_RECENT_S:
        # Only a hold already in place outlives the failure's recency: the failure aging out
        # is not a new signal, so releasing here would trade the old target back (11-04: a
        # 15:00 target bought back at 17:38). A new hold still needs a recent failure.
        return age if name in _stale_held_names() else None
    limit = (max(TARGET_STALE_BARS * bar, TARGET_STALE_FLOOR_S)
             + (TARGET_STALE_WEEKEND_S if bar >= 86400 and not _crypto_only(name) else 0))
    if data_at is not None and tw_intraday:
        limit = TARGET_STALE_FLOOR_S
    return age if age > limit else None


def _computed_data_at(wait, written, bar):
    """Epoch close of the newest bar the prime that wrote state.json computed on, when that is before
    the write; None when state.json is not that run's (written after computed_at: an agent's hand
    run) or wait_for_bar recorded no computed_at (an older manager). The caller asks only for a prime
    (computed_behind)."""
    done, newest = wait.get('computed_at'), _naive_utc(wait.get('computed_bar'))
    if not _finite(done) or newest is None or written > done + 5:
        return None
    # computed_end: the fetched TXF bars' own END (a 4h strategy on 60m bars: 13:00 + 1h, not + 4h)
    end = wait.get('computed_end') if bar < 86400 else None   # intraday only: a daily bar keeps its label's day
    close = end if _finite(end) else (newest - datetime(1970, 1, 1)).total_seconds() + bar
    return close if close < written else None


_STALE_SHARE_PATH = p('state/stale_share.json')
_stale_share_unsaved = None
_stale_share_last = {}  # the last book this process read or wrote: stands in for a corrupt file


def _stale_share_book():
    """{key: {'names': [...], 'share': signed}} — the share each key's stale members hold."""
    global _stale_share_last
    if _stale_share_unsaved is not None:
        return json.loads(json.dumps(_stale_share_unsaved))
    try:
        book = load_json(_STALE_SHARE_PATH)
    except OSError:
        return {}
    except ValueError:
        logging.warning(f"[reconcile] {_STALE_SHARE_PATH} unreadable — last known shares kept")
        return json.loads(json.dumps(_stale_share_last))
    book = {k: v for k, v in book.items() if isinstance(v, dict) and _finite(v.get('share'))
            and isinstance(v.get('names'), list)} if isinstance(book, dict) else {}
    _stale_share_last = book
    return json.loads(json.dumps(book))


def _stale_held_names():
    """Names a stale hold holds; a name only woken-held (the anchor's `wake`) is not one."""
    return {n for v in _stale_share_book().values() for n in v.get('names') or ()
            if n not in (v.get('wake') or ())}


def _stale_share_save(book):
    _keep_in_preview('a hold')
    global _stale_share_unsaved, _stale_share_last
    try:
        os.makedirs(os.path.dirname(_STALE_SHARE_PATH), exist_ok=True)
        tmp = _STALE_SHARE_PATH + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(book, f, indent=2)
        atomic_replace(tmp, _STALE_SHARE_PATH)
        _stale_share_unsaved = None
        _stale_share_last = book
    except OSError as e:
        _stale_share_unsaved = book
        logging.warning(f'stale_share persist failed (kept in memory): {e}')


def _toward_zero(x, bound):
    """x moved toward 0 so it never passes `bound` and never sits on the other side of it."""
    return min(max(x, min(0.0, bound)), max(0.0, bound))


def _stale_share_targets(target, book, skip_roots=(), stale_keys=None):
    """target with each key's stale members held to the share they had when they went stale.
    The share is fixed in the first stale round from the book and the OTHER members' targets of
    the previous round (what the book held for them — this round's may not be bought yet), kept
    on disk, and from then on only shrinks: toward the stale members' own target, and toward the
    key's book less the others' previous targets on the other side when that is smaller (a hand
    close, a partial fill, a mark drop). The other
    members trade their target as computed. Cleared once no member on the key is stale. A
    contract rollover in progress (skip_roots) is left as computed: the user's own switch moves
    the share to the new contract, and holding it there would close it. stale_keys = every key
    still stale this round, including those another hold takes out of `target`: their share
    stays as recorded."""
    anchors = _stale_share_book()
    if stale_keys is None:
        stale_keys = {k for k, v in target.items() if v.get('stale_target')}
    prev = None
    out, changed = dict(target), False
    for key, row in target.items():
        names = sorted(set(row.get('stale_target') or ()))
        # a waiting key (wait_reduce) stays out even in a round it reduces: no share anchored under the gate
        if not names or row.get('gated') or row.get('awaiting') or row.get('wait_reduce'):
            continue
        wake = sorted(set(row.get('wake_hold') or ()) & set(names))
        sym, market = split_key(key)
        if market != 'spot' and txf_root(sym) in skip_roots:
            continue
        contribs = [c for c in row.get('contributors') or [] if isinstance(c, dict)]
        stale = sum(float(c.get('contribution') or 0) for c in contribs if c.get('strategy') in names)
        others = sum(float(c.get('contribution') or 0) for c in contribs if c.get('strategy') not in names)
        held_book = _row_signed(book.get(key))
        rec = anchors.get(key)
        if prev is None:
            prev = _last_snapshot_target() or {}
        prow = prev.get(key)
        before = (sum(v for n, v in _contribs(prow).items() if n not in names)
                  if isinstance(prow, dict) else others)
        if rec is None or rec['names'] != names:
            share = _toward_zero(stale, held_book - before)
            if rec is not None:
                # the members that joined bring their own previous share, the ones that left take
                # theirs: a residual on the book (a failed exit) never becomes the stale share
                pc = _contribs(prow) if isinstance(prow, dict) else {}
                joined = sum(pc.get(n, 0.0) for n in names if n not in rec['names'])
                left = sum(pc.get(n, 0.0) for n in rec['names'] if n not in names)
                share = _toward_zero(share, float(rec['share']) + joined - left)
            guard.audit('stale_share_held', symbol=key, strategies=names, wants=round(stale, 4),
                        held=round(share, 4), first=True)
        else:
            # the bound is the key's book with the others' opposite side added back: a short of
            # another member beside the stale long (−1.09 beside +6.09, book +5) sold the share
            # down a lot a round, to 0 and past it (11-04). The others' same side stays in: their
            # entry that has not filled yet must not shrink the share.
            share = float(rec['share'])
            bound = held_book - (before if before * share < 0 else 0.0)
            share = _toward_zero(_toward_zero(share, stale), bound)
            if abs(share - rec['share']) > 1e-9:
                guard.audit('stale_share_held', symbol=key, strategies=names,
                            wants=round(stale, 4), held=round(share, 4))
        if (rec is None or rec['names'] != names or abs(share - rec['share']) > 1e-9
                or sorted(rec.get('wake') or ()) != wake):
            logging.warning(f"[reconcile] {key}: {', '.join(names)} not refreshed — its share held "
                            f"at {share:g} (wants {stale:g}); the others trade")
            anchors[key] = dict({'names': names, 'share': share}, **({'wake': wake} if wake else {}))
            changed = True
        signed = others + share
        if native_units(row.get('asset_spec'), row.get('exchange'), actual=book.get(key)):
            signed = math.copysign(math.floor(abs(signed) + 0.5 + 1e-9), signed) if signed else 0.0
        if market == 'spot' and signed < 0:
            signed = 0.0
        out[key] = dict(_signed_target_row(row, signed), stale_held=round(share, 4))
    for key in [k for k in anchors if k not in stale_keys]:
        del anchors[key]
        changed = True
    if changed:
        _stale_share_save(anchors)
    return out


def _first_signal_keys(name):
    """Book keys a not-yet-computed member will trade: its SYMBOL (_strategy_key), else a
    portfolio's literal UNIVERSE, else its last backtest preview's assets. [] = cannot tell."""
    k = _strategy_key(name)
    if k:
        return [k]
    config = load_portfolio_config()
    exchange, market = (config.get('exchanges') or {}).get(name), strategy_market(name)
    key = lambda s: market_key(s, _paper_tw_market(exchange, s, market))
    syms = []
    try:
        m = _UNIVERSE_RE.search(_strip_py_comments(_strategy_source(name)))
        syms = [x[1:-1] for x in re.findall(r'["\'][^"\']{1,32}["\']', m.group(1))] if m else []
    except (OSError, ValueError):
        pass
    if not syms:
        pv = _read_json_state(f'strategies/{name}/backtest_state.json') or {}
        if isinstance(pv.get('weights'), dict):
            syms = list(pv['weights'])
        elif isinstance(pv.get('symbol'), str) and pv['symbol']:
            return [key(execution_symbol(name, pv['symbol'].replace('-', '').upper(), config))]
    return sorted({key(str(s).replace('-', '').upper()) for s in syms if s})


def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _first_signal_book():
    """{'members': {name: {since[, expired]}}, 'anchors': {key: {frozen, seen, departed, cohort}}}."""
    if _first_signal_unsaved is not None:
        return json.loads(json.dumps(_first_signal_unsaved))
    try:
        book = load_json(_FIRST_SIGNAL_WAIT_PATH)
    except (OSError, ValueError):
        book = {}
    book = book if isinstance(book, dict) else {}
    return {part: book[part] if isinstance(book.get(part), dict) else {}
            for part in ('members', 'anchors')}


def _first_signal_save(book):
    _keep_in_preview('a signal wait')
    global _first_signal_unsaved
    try:
        os.makedirs(os.path.dirname(_FIRST_SIGNAL_WAIT_PATH), exist_ok=True)
        tmp = _FIRST_SIGNAL_WAIT_PATH + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(book, f, indent=2)
        atomic_replace(tmp, _FIRST_SIGNAL_WAIT_PATH)
        _first_signal_unsaved = None
    except OSError as e:
        _first_signal_unsaved = book
        logging.warning(f'first_signal_wait persist failed (kept in memory): {e}')


def _first_signal_holds(amounts, exchanges, now=None):
    """{name: (keys, until)} for the members waiting this round. A member's window starts at the
    first round that saw it funded and routed without a state (a re-save does not restart it);
    it leaves the record once it has a state.json or is no longer funded and routed. A start
    that is not a finite time at or before now (a corrupt file, a clock set back) counts from
    now — still one window at most."""
    now = time.time() if now is None else now
    book = _first_signal_book()
    members = book['members']
    want = [n for n, a in amounts.items()
            if a and (exchanges or {}).get(n) and not os.path.exists(f'strategies/{n}/state.json')]
    out, changed = {}, False
    for name in [n for n in members if n not in want]:
        del members[name]
        changed = True
    for name in want:
        rec = members.get(name)
        if not (isinstance(rec, dict) and _finite(rec.get('since'))
                and rec['since'] <= now + _FIRST_SIGNAL_CLOCK_SKEW_S):
            if isinstance(rec, dict):
                logging.warning(f"[portfolio] {name}: first-signal wait start {rec.get('since')!r} "
                                f"is unusable — counted from now")
            keys = _first_signal_keys(name)
            rec = members[name] = {'since': now}
            changed = True
            if keys:
                guard.audit('first_signal_wait', strategy=name, keys=keys,
                            until=round(now + _first_signal_window_s(name)))
            else:
                rec['expired'] = True
                guard.audit('first_signal_wait_no_keys', strategy=name)
                logging.warning(f"[portfolio] {name}: no state.json yet and no SYMBOL / UNIVERSE / "
                                f"preview to tell its keys — nothing held for it")
        if rec.get('expired'):
            continue
        until = rec['since'] + _first_signal_window_s(name)
        keys = _first_signal_keys(name)
        if now >= until or not keys:
            rec['expired'] = True
            changed = True
            guard.audit('first_signal_wait_expired', strategy=name, keys=keys,
                        waited_s=round(now - rec['since']))
            logging.warning(f"[portfolio] {name}: still no state.json after "
                            f"{round(now - rec['since'])}s — {keys} reconciled without it")
            continue
        out[name] = (keys, until)
    held = {k for keys, _ in out.values() for k in keys}
    for key in [k for k in book['anchors'] if k not in held]:
        del book['anchors'][key]
        changed = True
    if changed:
        _first_signal_save(book)
    return out


def _first_signal_anchor_ok(a):
    return (isinstance(a, dict) and _finite(a.get('frozen'))
            and all(isinstance(a.get(p), dict) and all(_finite(v) for v in a[p].values())
                    for p in ('seen', 'departed'))
            and isinstance(a.get('cohort', []), list) and isinstance(a.get('venues', []), list)
            and all(isinstance(x, str) for x in a.get('venues', [])))


def _last_snapshot_target():
    """The previous round's snapshot target (reconcile writes this round's after the diff)."""
    try:
        tg = load_json(_LAST_RECONCILE_PATH).get('target')
    except (OSError, ValueError, AttributeError):
        return None
    return tg if isinstance(tg, dict) else None


def _contribs(row):
    out = {}
    for c in (row or {}).get('contributors') or []:
        if isinstance(c, dict) and c.get('strategy') is not None:
            v = c.get('contribution')
            out[str(c['strategy'])] = float(v) if _finite(v) else 0.0
    return out


# A funded, routed member whose state.json or amount cannot be read (spec reconciler-bad-files §1.2,
# Wei 12-09: as a stale target) keeps the share it had: on each key it is on it contributes what the
# previous snapshot says it did, flagged stale (_stale_share_targets: it only shrinks), and the others
# on the key trade. The keys: those it contributed to in the previous snapshot, those its first signal
# would trade (_first_signal_keys) and its open contract rollover's two contracts. A key the snapshot
# does not give it a share on holds what the book has there beyond the others (_fill_unreadable_shares).
# None found: with a snapshot it had no share anywhere (logged, left out); without one (a new install,
# an unreadable snapshot) where it holds cannot be told, and reconcile HALTs this account — the
# snapshot then names it (unreadable_unplaced), so the rounds after are no source for it either.
STATE_UNREADABLE_NOTIFY_ROUNDS = 3   # target_stale after this many rounds in a row
STATE_UNREADABLE_NOTIFY_S = 60       # and this long since it first read unreadable: a lock blip says nothing
_unreadable_round = {}               # the last aggregate_portfolio's: {'keys', 'why', 'unplaced'}
_unreadable_streak = {}              # name -> {'since', 'rounds', 'told'}
_unreadable_logged = {}              # name -> the line last logged for it


def _last_snapshot_doc():
    try:
        doc = load_json(_LAST_RECONCILE_PATH)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _unreadable_log(name, line):
    if _unreadable_logged.get(name) != line:
        _unreadable_logged[name] = line
        logging.warning(f"[portfolio] {name}: {line}")


def _unreadable_members(unreadable):
    """{name: {key: contributor}} for the members that hold a share — see the comment above.
    `unreadable` = {name: (why — 'amount' or why its state cannot be read, its amount, a member of
    `amounts`, routed, its readable state's signal is flat)}, read by aggregate_portfolio. Records the round in _unreadable_round."""
    global _unreadable_round
    for name in [n for n in _unreadable_logged if n not in unreadable]:
        del _unreadable_logged[name]
    doc = _last_snapshot_doc()
    prev = doc.get('target') if doc is not None and isinstance(doc.get('target'), dict) else None
    blind = doc.get('unreadable_unplaced') if doc is not None else None
    blind = set(blind) if isinstance(blind, list) and all(isinstance(n, str) for n in blind) else set()
    rolls = None
    out, why_of, unplaced = {}, {}, []
    for name in sorted(unreadable):
        reason, amt, member, routed, flat = unreadable[name]
        why = 'amount' if reason == 'amount' else 'state'
        what = 'its amount is not a number ≥ 0' if why == 'amount' else f'state.json cannot be read ({reason})'
        if not member or (why == 'state' and not amt):
            _unreadable_log(name, f"{what} — not funded here, skipped")
            continue
        if why == 'amount' and flat:
            # its signal is flat: the target is 0 whatever the amount — it closes (Wei 12-09)
            _unreadable_log(name, f"{what}, its signal is flat — nothing held, its position closes")
            continue
        if not routed:
            continue  # no exchange routed: the unrouted hold holds its keys
        keys = {}
        for k, row in (prev or {}).items():
            cs = row.get('contributors') if isinstance(row, dict) else None
            c = next((c for c in cs if isinstance(c, dict) and c.get('strategy') == name),
                     None) if isinstance(cs, list) else None
            if c is not None:
                keys[k] = c
        try:
            more = set(_first_signal_keys(name))
        except Exception as e:
            logging.warning(f"[portfolio] {name}: its keys from SYMBOL / UNIVERSE not read ({e})")
            more = set()
        if rolls is None:
            rolls = _load_rollovers() or {}
        rec = rolls.get(name) if isinstance(rolls.get(name), dict) else {}
        more |= {r for r in (rec.get('from'), rec.get('to')) if r}
        for k in sorted(more - set(keys)):
            keys[k] = None
        if not keys:
            if prev is None or name in blind:
                unplaced.append(name)
                _unreadable_log(name, f"{what}, and where it holds cannot be told (no previous snapshot)")
            else:
                _unreadable_log(name, f"{what}; it had no share in the previous snapshot — nothing held")
            continue
        out[name] = {k: _unreadable_contributor(name, why, c, amt) for k, c in keys.items()}
        why_of[name] = why
        _unreadable_log(name, f"{what} — its share of {sorted(keys)} is held and only shrinks; the others trade")
    _unreadable_round = {'keys': {n: sorted(v) for n, v in out.items()}, 'why': why_of, 'unplaced': unplaced}
    return out


def _flat_signal(state):
    """A readable state whose signal is flat: position 0, or every Type C weight 0."""
    if not isinstance(state, dict):
        return False
    try:
        if isinstance(state.get('weights'), dict):
            return all(float(w) == 0 for w in state['weights'].values())
        return float(state.get('position', 0)) == 0
    except (TypeError, ValueError):
        return False


def _unreadable_contributor(name, why, prev, amount):
    """The contributor row an unreadable member keeps on a key: the previous snapshot's numbers
    (`prev`), or 0 marked `from_book` for reconcile to fill (_fill_unreadable_shares)."""
    prev = prev or {}
    row = {'strategy': name,
           'position': float(prev['position']) if _finite(prev.get('position')) else 0.0,
           'amount': (float(prev['amount']) if _finite(prev.get('amount'))
                      else float(amount) if _amount_ok(amount) else 0.0),
           'contribution': round(float(prev['contribution']), 4) if _finite(prev.get('contribution')) else 0.0,
           'unreadable': why}
    if not prev:
        row['from_book'] = True
    return row


def _fill_unreadable_shares(target, book):
    """An unreadable member's share on a key the previous snapshot gives it none on: what `book` (the
    book this round diffs against) holds there beyond the other members' targets this round, same
    side, at most the book — 0 when it holds nothing more. Rows changed in place."""
    for key, row in target.items():
        todo = [c for c in row.get('contributors') or [] if c.get('from_book')]
        if not todo:
            continue
        held = _book_signed(book.get(key))
        others = sum(float(c.get('contribution') or 0) for c in row['contributors'] if not c.get('from_book'))
        room = _within(held - others, held)
        for c in todo:
            c['contribution'] = round(room, 4)
            room = 0.0
            del c['from_book']
        signed = _settled(row, sum(float(c.get('contribution') or 0) for c in row['contributors']))
        row.update(side='long' if signed > 0 else ('short' if signed < 0 else None), size=abs(signed))


def _unreadable_follow_up(halt_unplaced=True):
    """reconcile, after aggregate_portfolio: the target_stale event once a member stays unreadable
    STATE_UNREADABLE_NOTIFY_ROUNDS rounds in a row and STATE_UNREADABLE_NOTIFY_S, and the HALT for one held nowhere — never over a
    HALT already on (its source, reason and mtime are the user's or another check's), and not while
    the book has no baseline (halt_unplaced False). Returns the names it HALTed for."""
    info, now = _unreadable_round or {}, time.time()
    keys_of = info.get('keys') or {}
    for name in [n for n in _unreadable_streak if n not in keys_of]:
        if _unreadable_streak.pop(name)['told']:
            logging.info(f"[portfolio] {name}: readable again — its share is no longer held")
            guard.audit('target_fresh', strategy=name, why='readable')
    for name, keys in keys_of.items():
        rec = _unreadable_streak.setdefault(name, {'since': now, 'rounds': 0, 'told': False})
        rec['rounds'] += 1
        if (rec['told'] or rec['rounds'] < STATE_UNREADABLE_NOTIFY_ROUNDS
                or now - rec['since'] < STATE_UNREADABLE_NOTIFY_S):
            continue
        rec['told'] = True
        cause = f"{info['why'][name]}_unreadable"
        logging.warning(f"[portfolio] {name}: {'amount' if cause == 'amount_unreadable' else 'state.json'} "
                        f"unreadable for {rec['rounds']} rounds — its share of {keys} can only shrink")
        guard.audit('target_stale', strategy=name, keys=keys, age_s=round(now - rec['since']), cause=cause)
        try:
            from lib.events import emit_target_stale
            emit_target_stale(name, keys, now - rec['since'])
        except Exception as e:  # a half-updated workspace's lib/events has no helper yet
            logging.warning(f"[portfolio] target_stale event not written ({e})")
    unplaced = (info.get('unplaced') or []) if halt_unplaced else []
    if unplaced and not guard.halted():
        try:
            guard.trip_halt(_unplaced_reason(unplaced), 'reconciler')
        except Exception as e:  # the in-memory flag is set first (lib/guard)
            logging.error(f"[portfolio] HALT for {unplaced} did not persist: {e}")
    return unplaced


def _unplaced_reason(names):
    """The HALT reason (the platform's halt P1 shows it as is): a sentence the user can act on."""
    more = '…' if len(names) > 3 else ''
    if _machine_lang() == 'en':
        names, text = ', '.join(names[:3]) + more, (
            "Strategy {}: its state.json can't be read and Blave can't tell which symbols it holds, "
            "so trading is paused. Ask the agent to fix or delete that file, then press Start Trading.")
    else:
        names, text = '、'.join(names[:3]) + more, (
            "策略 {} 的 state.json 讀不懂，也看不出它在哪些標的上有部位，自動下單已暫停。"
            "請 agent 修好或刪掉那個檔，再按「啟動下單」。")
    room = 200 - len(text) + 2  # long names are cut, never the instruction
    return text.format(names if len(names) <= room else names[:room - 1] + '…')


def _book_signed(row):
    try:
        v = _signed_row(row if isinstance(row, dict) else None)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) else 0.0


def _within(v, room):
    """The part of v the book can still be holding: same sign as room and no larger, else 0."""
    if v * room <= 0:
        return 0.0
    return v if abs(v) <= abs(room) else room


def _settled(row, s):
    if row.get('market') == 'spot' and s < 0:
        s = 0.0
    if native_units(row.get('asset_spec'), row.get('exchange')):
        s = math.copysign(math.floor(abs(s) + 0.5 + 1e-9), s) if s else 0.0
    return s


def _first_signal_targets(target, trusted, funded, skip=(), book=None, account=False, exchanges=None):
    """reconcile's half of the first-signal wait (see the comment above FIRST_SIGNAL_WAIT_MAX_S).
    Every key a waiting member trades is anchored on its first trusted round, even one another
    gate holds that round — the snapshot it anchors on is the save round's only then. Only a key
    aggregate_portfolio flagged first_signal_hold (held for a first signal and by nothing else)
    gets its window target. `book` is what this round diffs against. While the book cannot be
    trusted (a baseline wait) or the key waits on a pending baseline, nothing is anchored: the
    baseline decides from this round's target what is the bot's. `account` = the book is the
    account read (not self_ledger); `exchanges` = the config's routing."""
    rows = [k for k, v in target.items() if v.get('awaiting')]
    if not rows:
        return target
    target, flagged, book = dict(target), set(), book or {}
    for k in rows:
        if target[k].get('first_signal_hold'):
            flagged.add(k)
            target[k] = {f: v for f, v in target[k].items() if f != 'first_signal_hold'}
    funded = set(funded)
    data = _first_signal_book()
    anchors, changed, last = data['anchors'], False, None
    for k in rows:
        row = target[k]
        if not trusted or k in skip:
            continue
        cur = _contribs(row)
        waiting = set(row.get('awaiting') or {})
        a = anchors.get(k)
        if not _first_signal_anchor_ok(a):
            if a is not None:
                logging.warning(f"[portfolio] {k}: first-signal anchor {a!r} is unusable — re-anchored")
            if last is None:
                last = _last_snapshot_target() or {}
            prev = last.get(k) if isinstance(last.get(k), dict) else {}
            fresh = set(prev.get('awaiting') if isinstance(prev.get('awaiting'), dict) else ())
            fresh |= {str(n) for n in prev.get('cohort') or [] if isinstance(prev.get('cohort'), list)}
            nb = {n: v for n, v in _contribs(prev).items() if n not in fresh}
            gated = {str(c.get('strategy')) for c in prev.get('contributors') or []
                     if isinstance(c, dict) and c.get('gated')}
            removed = [n for n in nb if n not in cur and n not in funded and n not in waiting]
            back = sorted(n for n in nb if n in waiting)
            room = _book_signed(book.get(k)) - sum(v for n, v in nb.items()
                                                   if n not in removed and n not in back)
            # the key was already in a window whose anchor is lost
            prior = prev['frozen'] if prev.get('awaiting') and _finite(prev.get('frozen')) else 0.0
            frozen = _within(prior + sum(nb[n] for n in removed if n not in gated), room)
            room -= frozen
            departed = {}
            for n in [n for n in back if n not in gated]:
                departed[n] = _within(nb[n], room)
                room -= departed[n]
            for n in sorted(n for n in removed + back if n in gated):
                if n in back:
                    departed[n] = room
                else:
                    frozen += room
                room = 0.0
            cohort = sorted((waiting - set(nb)) | {n for n in cur if n in fresh})
            seen = {n: v for n, v in cur.items() if n not in cohort}
            venues = sorted({str(x) for x in (prev.get('exchange'), (book.get(k) or {}).get('exchange'))
                             if x})
            a = anchors[k] = {'frozen': frozen, 'seen': seen, 'departed': departed, 'cohort': cohort,
                              'venues': venues}
            changed = True
        else:
            if account:
                room = _book_signed(book.get(k)) - sum(a['seen'].values())
                frozen = _within(a['frozen'], room)
                room -= frozen
                departed = {}
                for n, c in sorted(a['departed'].items()):
                    departed[n] = _within(c, room)
                    room -= departed[n]
                if frozen != a['frozen'] or departed != a['departed']:
                    a = anchors[k] = dict(a, frozen=frozen, departed=departed)
                    changed = True
            # a neighbour waiting again is a departure, not a newcomer: its next signal trades
            cohort = sorted(set(a.get('cohort') or []) | (waiting - set(a['seen']) - set(a['departed'])))
            seen = {n: v for n, v in cur.items() if n not in cohort}
            departed = dict(a['departed'])
            room = (_book_signed(book.get(k)) - sum(a['seen'].values()) - a['frozen']
                    - sum(departed.values()))
            for n, c in sorted(a['seen'].items()):
                if n not in seen and (n not in funded or n in waiting):
                    room += c
                    departed[n] = _within(c, room)
                    room -= departed[n]
            departed = {n: c for n, c in departed.items() if n not in seen}
            if departed != a['departed'] or seen != a['seen'] or cohort != a.get('cohort'):
                a = anchors[k] = dict(a, seen=seen, departed=departed, cohort=cohort)
                changed = True
        here = (book.get(k) or {}).get('exchange')
        venues = set(a.get('venues') or []) | ({str(here)} if here else set())
        routes = {str((exchanges or {}).get(n)) for n in waiting if (exchanges or {}).get(n)}
        if venues and routes and venues != routes:
            row = {f: v for f, v in target[k].items() if f not in ('awaiting', 'cohort', 'frozen')}
            if k in flagged and not row.get('contributors'):
                del target[k]
            else:
                target[k] = dict(row, gated=False) if k in flagged else row
            continue
        hold = a['frozen'] + sum(a['departed'].values())
        if k in flagged:
            others = _settled(row, sum(a['seen'].values()))
            held = _book_signed(book.get(k))
            s = _settled(row, sum(a['seen'].values()) + hold)
            s = min(max(s, min(others, held)), max(others, held))
            full = _signed_row(row)
            s = min(max(s, min(full, held)), max(full, held))
            target[k] = dict(_signed_target_row(row, s), gated=False)
            if not row.get('contributors') and abs(hold) < 1e-9:
                # nothing held and nobody else on it: the round without the wait has no row
                # here, so its close-on-removal decides, not a target of 0 (reconcile drops it
                # from the diff; the snapshot keeps it for the page)
                target[k]['diff_absent'] = True
        target[k] = dict(target[k], frozen=round(hold, 8))
        done = [n for n in a['cohort'] if n in cur]
        if done:
            target[k]['cohort'] = done
    if changed:
        _first_signal_save(data)
    return target


def _route_doubts(config):
    """lib.venue_wiring's (unknown_routes, venue_guessed); ([], []) beside an older one: exits go on as before."""
    try:
        from lib.venue_wiring import unknown_routes, venue_guessed
    except ImportError:
        return [], []
    return unknown_routes(config.get('exchanges')), venue_guessed(config)


def aggregate_portfolio():
    """
    Aggregate all strategy states into net target positions using portfolio config.

    target[symbol] = Σ(amount_i × position_i)  (in account currency)

    amount_i is the strategy's dollar allocation (portfolio_config["amounts"],
    see strategy_amounts) — "what this strategy trades with at position=1";
    position is the strategy's signal and may be a fractional scaling factor
    (vol-scaled strategies emit 0.5, 1.8, …), not just ±1.

    Returns {symbol: {'side': 'long'|'short'|None, 'size': float,
                       'exchange': str, 'asset_spec': dict|None}}

    exchange and asset_spec are taken from portfolio_config — not from state.json.
    asset_spec: None = fractional sizing (qty = abs(signed_diff) / price). Example for futures:
      {"type": "futures_contracts", "contract_value": 200,
       "currency": "TWD", "lot_size": 1}

    Strategies with no amount, missing symbol, or missing exchange in config are skipped.
    """
    config        = load_portfolio_config()
    amounts       = strategy_amounts(config)
    exchanges     = config.get('exchanges', {})
    unknown = _route_doubts(config)[0]
    if unknown:   # as with no route at all: held as they are, below
        exchanges = {**exchanges, **dict.fromkeys(unknown, '')}
    asset_specs   = config.get('asset_specs', {})
    states, unreadable = load_states()
    # an amount that is not a number ≥ 0 is not 0: held like an unreadable state (spec §2.3)
    unreadable.update({n: 'amount' for n, a in amounts.items() if not _amount_ok(a)})
    totals        = {}
    try:
        gate, no_entry = _load_signal_gate(), False
    except SignalGateUnread as e:   # any of them may be waiting: reconcile holds their orders
        logging.error(f"[portfolio] {e} — orders held")
        gate, no_entry = {}, True
    gate_amounts  = _load_gate_amounts()
    lifted, reset = set(), {}   # reset: a value that was not a number starts at the signal of now

    def _add(key, market, exchange, asset_spec, contribution, contributor, gated):
        if key not in totals:
            totals[key] = {'signed': 0.0, 'exchange': exchange,
                           'asset_spec': asset_spec, 'market': market,
                           'contributors': [], 'gated': False}
        totals[key]['signed'] += contribution
        totals[key]['gated'] = totals[key]['gated'] or gated
        totals[key]['contributors'].append(contributor)

    for name, state in states.items():
        if name in unreadable:
            continue  # its amount is not a number: held above, or not traded
        if isinstance(state.get('weights'), dict):
            # Type C (lib/runner.typec_live_state): {SYMBOL: weight} held from the
            # rebalance bar `rebalance_at` on. Each asset nets with every other
            # strategy on its key exactly like a single-symbol contribution.
            exchange = exchanges.get(name)
            amount = float(amounts.get(name, 0))
            asset_spec = asset_specs.get(name)
            if not exchange or amount == 0:
                continue
            if asset_type(asset_spec) in NATIVE_UNIT_TYPES:
                # amount × weight is account currency; a lots/shares row would take it as a count
                logging.warning(f"[portfolio] {name}: a portfolio (Type C) sized in "
                                f"{asset_type(asset_spec)} is not traded — skipped")
                continue
            gated = False
            if name in gate:
                # the portfolio's "new signal" is its next rebalance
                if gate[name] is None:
                    gate[name] = reset[name] = float(state.get('rebalance_at') or 0)
                if float(state.get('rebalance_at') or 0) != gate[name]:
                    logging.info(f"[portfolio] signal gate lifted for {name} (rebalanced) "
                                 f"— trading normally")
                    lifted.add(name)
                else:
                    gated = True
            market = strategy_market(name)
            for sym, w in state['weights'].items():
                try:
                    w = float(w)
                except (TypeError, ValueError):
                    continue
                if w != w:  # NaN
                    w = 0.0
                m = _paper_tw_market(exchange, sym, market)
                if w < 0 and (m == 'spot' or (exchange == 'paper' and _tw_stock(sym))):
                    # this strategy's own short intent must not cancel another
                    # strategy's long on the same coin — spot cannot short, nor
                    # can a TW stock on paper (Wei 10-17: a short is a close)
                    w = 0.0
                key = market_key(str(sym).replace('-', '').upper(), m)
                _add(key, m, exchange, asset_spec, amount * w,
                     {'strategy': name, 'position': w, 'amount': amount,
                      'contribution': round(amount * w, 4), 'portfolio': True,
                      **({'gated': True} if gated else {})}, gated)
                if gated:
                    totals[key]['hold'] = True
            continue

        symbol     = state.get('symbol')
        # canonical symbol key: dashless uppercase (BTCUSDT) — strategies write
        # Binance-style, OKX reports dashed; without one canon the reconciler
        # sees "BTCUSDT target" and "BTC-USDT actual" as two symbols and churns
        symbol     = symbol.replace('-', '').upper() if symbol else symbol
        symbol     = execution_symbol(name, symbol, config) if symbol else symbol
        exchange   = exchanges.get(name)
        position   = float(state.get('position', 0))
        amount     = float(amounts.get(name, 0))
        asset_spec = asset_specs.get(name)

        if not symbol or not exchange or amount == 0:
            continue

        # signal gate (resume_wait): the strategy's signal kept its direction
        # since the user started with 「等新訊號才進場」 — mark it; the moment
        # the direction changes the gate lifts PERMANENTLY. Checked only for
        # funded strategies (the ones that could trade at all).
        gated = hold = False
        resized = 0
        if not math.isfinite(position):
            # A Type B state.json can carry NaN / Infinity (json round-trips
            # them). Held like a gated symbol: no order either way on this key,
            # the rest of the round trades — read as 0 it would silently close
            # the position, left in it would raise for the whole machine.
            logging.warning(f"[portfolio] {name}: position {position} is not a number — "
                            f"{symbol} held as is, no orders until the strategy writes a valid one")
            position, gated, hold = 0.0, True, True
        elif name in gate:
            # "new signal" = the DIRECTION changed (enter, exit, or flip —
            # sign including zero), not any value change: a vol-scaled
            # strategy re-computing 0.5→0.52 same-direction is a sizing
            # adjustment and must not lift the wait (audit #6, Wei 2026-08-20).
            # A same-direction SHRINK may still reduce what is held (Wei
            # 2026-12-04): `resized` tells reconcile, the gate stays. Judged
            # against the start (recorded signal × amount then), not the last
            # round: a shrink is a signal at least WAIT_REDUCE_MIN_SHRINK under
            # its record, or an amount the user lowered; either way the
            # exposure must come out smaller. More exposure than at the start
            # is growth, held.
            def _sign(x):
                return 1 if x > 0 else (-1 if x < 0 else 0)
            if gate[name] is None:
                gate[name] = reset[name] = position
            if _sign(position) != _sign(gate[name]):
                logging.info(f"[portfolio] signal gate lifted for {name} "
                             f"({gate[name]:g}→{position:g}) — trading normally")
                lifted.add(name)
            else:
                gated = True
                start = gate_amounts.get(name, amount)
                now, then = abs(amount * position), abs(start * gate[name])
                shrunk = (abs(position) <= (1 - WAIT_REDUCE_MIN_SHRINK) * abs(gate[name]) + 1e-12
                          or amount < start)
                resized = 1 if now > then + 1e-9 else (-1 if shrunk and now < then - 1e-9 else 0)
                shrink = then - now if resized == -1 else 0.0

        contribution = amount * position
        if contribution < 0 and exchange == 'paper' and _tw_stock(symbol):
            # Wei 10-17: paper never shorts a TW stock — a short signal is flat,
            # and does not cancel another strategy's long on the same stock
            contribution = 0.0

        # spot and swap are different inventories — same symbol, different key,
        # so a spot strategy and a perp strategy on BTCUSDT never net against
        # each other (they'd converge the WRONG account's position)
        market = _paper_tw_market(exchange, symbol, strategy_market(name))
        key = market_key(symbol, market)

        if key not in totals:
            totals[key] = {'signed': 0.0, 'exchange': exchange,
                           'asset_spec': asset_spec, 'market': market,
                           'contributors': [], 'gated': False}
        totals[key]['signed'] += contribution
        # ANY gated funded contributor gates the whole symbol — with mixed
        # gating, trading the un-gated part would immediately "correct" the
        # gated strategy's absent contribution, defeating the wait
        totals[key]['gated'] = totals[key]['gated'] or gated
        totals[key]['hold'] = totals[key].get('hold', False) or hold
        if resized:
            totals[key]['resized'] = totals[key].get('resized', set()) | {resized}
        if gated and not hold and resized == -1:
            totals[key]['shrink'] = totals[key].get('shrink', 0.0) + shrink
        totals[key]['contributors'].append({
            'strategy':          name,
            'position':          position,
            'amount':            amount,
            'contribution': round(contribution, 4),
            # only when set; a waiting key trades only in a round it reduces, so orders.jsonl rows seldom carry it
            **({'gated': True} if gated else {}),
            # what the wait is judged against (the save dialog predicts with the same rule)
            **({'wait_position': gate[name], 'wait_amount': gate_amounts.get(name, amount), 'wait_shrink': round(shrink, 6)}
               if gated and not hold else {}),
        })

    # a funded, routed member whose state or amount cannot be read keeps its previous share
    held_unreadable = _unreadable_members({n: (why, amounts.get(n), n in amounts, bool((exchanges or {}).get(n)),
                                               _flat_signal(states.get(n)))
                                           for n, why in unreadable.items()})
    for name, keys in held_unreadable.items():
        for key, c in keys.items():
            _add(key, split_key(key)[1], exchanges.get(name), asset_specs.get(name),
                 c['contribution'], c, False)

    result = {}
    for key, data in totals.items():
        s = data['signed']
        if data['market'] == 'spot' and s < 0:
            # spot cannot short — a net-negative spot target is clamped to
            # flat, loudly: the strategy author meant short exposure the venue
            # cannot express, silence would misreport what is being traded
            logging.warning(
                f"[portfolio] {key}: net target {s:.2f} is SHORT on a spot "
                f"market — clamped to 0 (spot cannot short)")
            s = 0.0
        if native_units(data['asset_spec'], data['exchange']):
            # Whole lots, summed first (Wei 2026-10-13): lot rows have no diff
            # gate and the order fns round the DIFF half-up, so a 0.5 target
            # bought 1, read -0.5 and sold it back every round. Half-up away
            # from zero like those fns (never round(): a .5 tie goes to even);
            # 1e-9 keeps a float-summed 0.49999… tie on the same side.
            s = math.copysign(math.floor(abs(s) + 0.5 + 1e-9), s) if s else 0.0
        result[key] = {
            'side':         'long' if s > 0 else ('short' if s < 0 else None),
            'size':    abs(s),
            'exchange':     data['exchange'],
            'asset_spec':   data['asset_spec'],
            'market':       data['market'],
            'contributors': data['contributors'],
            'gated':        data['gated'],
        }
        if data['gated']:
            # what the gated members that shrank gave up, also in a round a member grew or another
            # holds the key: a record retaken that round counts it as used (_wait_books)
            result[key]['wait_shrink'] = round(data.get('shrink', 0.0), 6)
        if data['gated'] and not data.get('hold'):
            # held by signal gates alone: adds wait, a reduce goes out (reconcile
            # checks it against the book) once a gated signal shrank and none grew
            result[key]['wait_reduce'] = True
            if data.get('resized') == {-1}:
                result[key]['wait_shrunk'] = True
    stale = {}
    # an unreadable member is held by its own rule below, not judged by its file's age
    for name in {c['strategy'] for row in result.values() for c in row['contributors']} - set(held_unreadable):
        try:
            age = _stale_target_age(name)
        except Exception as e:  # never a reason to skip this round's exits
            logging.error(f"[portfolio] {name}: stale-target check failed ({e}) — not held")
            age = None
        if age is not None:
            stale[name] = age
    try:
        woke = _wake_held({c['strategy'] for row in result.values() for c in row['contributors']}
                          - set(held_unreadable), stale)
    except Exception as e:  # never a reason to skip this round's exits
        logging.error(f"[portfolio] wake hold failed ({type(e).__name__}: {e}) — not held")
        woke = set()
    for key, row in result.items():
        names = sorted(c['strategy'] for c in row['contributors'] if c['strategy'] in stale)
        held = sorted(c['strategy'] for c in row['contributors'] if c['strategy'] in woke)
        bad = {c['strategy']: c['unreadable'] for c in row['contributors'] if c.get('unreadable')}
        if names or held or bad:
            row['stale_target'] = sorted(set(names) | set(held) | set(bad))
        if held:
            row['wake_hold'] = held
        for why, field in (('state', 'state_unreadable'), ('amount', 'amount_unreadable')):
            if why in bad.values():
                row[field] = sorted(n for n, w in bad.items() if w == why)
    for name in woke - _wake_hold_logged:
        _wake_hold_logged.add(name)
        keys = sorted(k for k, row in result.items() if name in row.get('wake_hold', ()))
        logging.info(f"[portfolio] {name}: not recomputed since the computer woke — its share of {keys} "
                     f"only shrinks until it does (at most until the wake window ends)")
        guard.audit('wake_hold', strategy=name, keys=keys)
    for name in set(stale) - _stale_targets_logged:
        keys = sorted(k for k, row in result.items() if name in row.get('stale_target', ()))
        logging.warning(f"[portfolio] {name}: target {round(stale[name])}s old while its scheduled run "
                        f"keeps failing or computed on data already behind — its share of {keys} can only shrink")
        guard.audit('target_stale', strategy=name, keys=keys, age_s=round(stale[name]))
        try:
            from lib.events import emit_target_stale
            emit_target_stale(name, keys, stale[name])
        except Exception as e:  # a half-updated workspace's lib/events has no helper yet
            logging.warning(f"[portfolio] target_stale event not written ({e})")
    traded = {c['strategy'] for row in result.values() for c in row['contributors']}
    for name in _stale_targets_logged - set(stale):
        why = 'refreshed' if name in traded else 'no longer traded'
        logging.info(f"[portfolio] {name}: target {why} — its share is no longer held")
        guard.audit('target_fresh', strategy=name, why=why)
    _stale_targets_logged.clear()
    _stale_targets_logged.update(stale)
    # A member with no venue (still a key of `amounts`, its routing blank — an unbind keeps the
    # portfolio, Wei 10-14) is "no exchange for now", not "removed": the keys it trades are held
    # as they are on the account (flagged gated + unrouted, so reconcile leaves both sides alone
    # and the snapshot shows why) — no close-on-removal, no entry. A name not in `amounts` is
    # removed and closes as ever.
    held_unrouted = {}
    book = None
    if any(not (exchanges or {}).get(n) for n in amounts) and own_positions_only(config):
        try:
            book = set(ledger_book())
        except Exception:
            book = None
    for name, key in _unrouted_member_keys(amounts, exchanges, states, config, book):
        row = result.get(key)
        if row is None:
            row = result[key] = {'side': None, 'size': 0.0, 'exchange': '', 'asset_spec': asset_specs.get(name),
                                 'market': split_key(key)[1], 'contributors': [], 'gated': True}
        row['gated'] = True
        row.pop('wait_reduce', None)
        row.pop('wait_shrunk', None)
        row['unrouted'] = sorted(set(row.get('unrouted') or []) | {name})
        held_unrouted.setdefault(name, []).append(key)
    for name, keys in held_unrouted.items():
        # both twins held: the line names the one the book actually has
        named = [k for k in keys if k in (book or ())] or keys
        logging.info(f"[portfolio] {name}: no exchange routed — {', '.join(named)} held as is (save 下單設定 to route)")
    # only an optimisation against a close-and-buy-back: no bug in it may stop this round's exits
    try:
        holds = _first_signal_holds(amounts, exchanges)
    except Exception as e:
        holds = {}
        err = f'{type(e).__name__}: {e}'[:200]
        logging.error(f"[portfolio] first-signal wait failed ({err}) — nothing held for it this round")
        if err not in _first_signal_errors:
            _first_signal_errors.add(err)
            guard.audit('first_signal_wait_error', error=err)
    for name, (keys, until) in holds.items():
        for key in keys:
            row = result.get(key)
            if row is None:
                row = result[key] = {'side': None, 'size': 0.0, 'exchange': exchanges.get(name),
                                     'asset_spec': asset_specs.get(name), 'market': split_key(key)[1],
                                     'contributors': [], 'gated': False}
            if not row['gated'] or row.get('first_signal_hold'):
                # reconcile turns it into the window target (_first_signal_targets); any other
                # gate on the key keeps it held as is
                row['gated'] = row['first_signal_hold'] = True
            row['awaiting'] = dict(row.get('awaiting') or {}, **{name: round(until)})
            row.pop('wait_reduce', None)
            row.pop('wait_shrunk', None)
        logging.info(f"[portfolio] {name}: no first signal yet — what it replaces on {keys} is "
                     f"held (at most {round(until - time.time())}s more)")
    if no_entry:
        for row in result.values():
            row['no_entry'] = True
    if lifted or reset:
        # merge-on-save (audit #7): re-load the file and remove ONLY the lifted
        # names — dumping our stale in-memory copy would clobber a gate that
        # resume_wait rewrote mid-round (lost update: the fresh gate entry
        # vanishes and that strategy catches up next round against the user's
        # explicit choice).
        try:
            fresh = _load_signal_gate()
        except SignalGateUnread:   # nothing is written over it; next round does it
            fresh = {}
        changed = False
        for name, value in reset.items():
            if name in fresh and fresh[name] is None:
                fresh[name], changed = value, True
        for name in lifted:
            if name in fresh:
                del fresh[name]
                changed = True
        if changed:
            _save_signal_gate(fresh)
    return result


# ── asset_spec.type: the unit a symbol is reconciled in ─────────────────────
# references/manager.md § asset_spec. `notional` (the default when the key is
# absent — every pre-existing crypto config) diffs target and actual in account
# currency, so the mark moves `actual` and a held position reads as a gap; the
# drift band below exists for that path alone. `futures_contracts` (lots) and
# `shares` (share count) diff in the market's native unit: no currency gate,
# no band, exactly what a quantity book already gives self_ledger.
ASSET_TYPE_NOTIONAL = 'notional'
NATIVE_UNIT_TYPES = frozenset({'futures_contracts', 'shares'})


def asset_type(asset_spec):
    return (asset_spec or {}).get('type') or ASSET_TYPE_NOTIONAL


def native_units(asset_spec, *exchanges, actual=None):
    """True for a row diffed in lots / shares rather than account currency. A
    close-on-removal row has no asset_spec (the strategy left `target`), so
    the capital exchange label — or the account row's own unit ("contracts",
    which the paper venue reports) — stands in for it there."""
    return (asset_type(asset_spec) in NATIVE_UNIT_TYPES
            or any(venue_traits.has(venue_of(e), 'native_units') for e in exchanges)
            or (actual or {}).get('unit') == 'contracts')


# ── drift band (account-read mode only) ────────────────────────────────────
# Without self_ledger, target is a fixed notional and actual is size × mark,
# so their difference is the unrealised P&L, not a position gap — measured
# 2026-09-21 on uid 29026: a 20,000 paper position with an unchanged signal
# produced 34 fills in 4h44m (0 with the book on). The band leaves a SAME-SIDE
# adjustment alone while |diff| is under max(5%, 2 × 30-day daily σ) of the
# target. It never touches a whole-position close or a flip's close leg
# (target flat / opposite side): "the signal said flat and no order went out"
# is the P0 _close_threshold exists to prevent. Known cost, deliberate: a
# same-side SIGNAL change smaller than the band (a vol-scaled 1.0 → 1.03) is
# indistinguishable from drift here and is also left alone — the quantity
# book has no such ambiguity, which is why new machines ship with it on.
_DRIFT_BAND_FLOOR = 0.05
_DRIFT_BAND_CAP = 0.20  # a σ-scaled band never lets a position sit further off target than this
_DRIFT_SIGMA_MULT = 2.0
_DRIFT_SIGMA_DAYS = 30
_DRIFT_SIGMA_RETRIES = 2  # kline attempts per lookup — see _daily_sigma
_DRIFT_BAND_PATH = 'state/drift_band.json'  # {symbol: {'sigma': float|None, 'at': epoch}}
_DRIFT_BAND_TTL_S = 24 * 3600  # one kline fetch per symbol per day, never per round


def _daily_sigma(symbol):
    """Std-dev of the last _DRIFT_SIGMA_DAYS daily close-to-close returns from
    lib/data.fetch_kline (Blave /kline, Binance USDT-M perps — the one kline
    path every lib already uses). None when it cannot be had: no Blave key in
    .env (nothing to call with, and no network round-trip from a bare
    workspace), a symbol the feed does not carry, too few bars."""
    from lib import data
    from lib.accounts import platform_env
    env = platform_env()
    hdrs = {'api-key': env.get('blave_api_key', ''),
            'secret-key': env.get('blave_secret_key', '')}
    if not hdrs['api-key'] and data._kline_source() != 'binance':
        return None
    start = (datetime.utcnow() - timedelta(days=_DRIFT_SIGMA_DAYS + 15)).strftime('%Y-%m-%d')
    # This runs inside a reconcile round: the default 6 retries back off for
    # ~2 min on a 429/5xx, past the 300s heartbeat the web reads as "dead".
    # Two attempts, then the floor for a day (_drift_sigma caches the miss).
    df = data.fetch_kline(symbol, '1d', start, None, hdrs, max_retries=_DRIFT_SIGMA_RETRIES)
    # the last bar is today's, still forming: a half-day move is not a daily return
    rets = df['Close'].iloc[:-1].pct_change().dropna().tail(_DRIFT_SIGMA_DAYS)
    if len(rets) < _DRIFT_SIGMA_DAYS // 2:
        return None
    return float(rets.std())


def _drift_sigma(symbol):
    """Cached _daily_sigma: one lookup per symbol per _DRIFT_BAND_TTL_S,
    failures cached too (a feed that has no bars today has none in 300s)."""
    try:
        cache = load_json(_DRIFT_BAND_PATH) or {}
    except (OSError, ValueError):
        cache = {}
    now = time.time()
    row = cache.get(symbol) if isinstance(cache, dict) else None
    try:
        if row and now - float(row['at']) < _DRIFT_BAND_TTL_S:
            return row['sigma']
    except (KeyError, TypeError, ValueError):
        pass
    sigma = None
    try:
        sigma = _daily_sigma(symbol)
    except Exception as e:
        logging.warning(f"[drift band] {symbol}: daily σ unavailable ({e}) — "
                        f"floor {_DRIFT_BAND_FLOOR:.0%} applies")
    if not isinstance(cache, dict):
        cache = {}
    cache[symbol] = {'sigma': sigma, 'at': now}
    try:
        os.makedirs(os.path.dirname(_DRIFT_BAND_PATH), exist_ok=True)
        tmp = _DRIFT_BAND_PATH + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(cache, f, indent=2)
        atomic_replace(tmp, _DRIFT_BAND_PATH)
    except OSError as e:
        logging.warning(f'drift_band cache persist failed: {e}')
    return sigma


def drift_band(symbol):
    """Relative tolerance for one symbol's same-side notional adjustment:
    max(_DRIFT_BAND_FLOOR, min(_DRIFT_SIGMA_MULT × 30-day daily σ, _DRIFT_BAND_CAP)),
    the floor alone when σ cannot be had. `symbol` may carry a market suffix."""
    sigma = _drift_sigma(split_key(symbol)[0])
    if not sigma or sigma <= 0:
        return _DRIFT_BAND_FLOOR
    return max(_DRIFT_BAND_FLOOR, min(_DRIFT_SIGMA_MULT * float(sigma), _DRIFT_BAND_CAP))


def _resolve_threshold(threshold, symbol, reduce_only=False):
    """`threshold` is either a flat number or a callable(symbol, reduce_only).
    manager/reconciler passes the callable so ENTRY legs can be gated at the
    venue's own minimum order size (an entry under one lot rounds UP to a whole
    lot and then gets sold back — real fees, every round) and REDUCE legs at
    half a lot (an over-target under that would ceil-sell a whole lot and get
    bought straight back). A reduce gate must stay under one lot so a one-lot
    position is always closable. The callable owns its own fallback."""
    return threshold(symbol, reduce_only) if callable(threshold) else threshold


def _close_threshold(threshold, symbol):
    """The gate for a leg that takes the WHOLE position off — target flat, or
    the close leg of a flip: the flat threshold, not the half-lot reduce gate.

    Half a lot is there to stop a PARTIAL reduce from ceil-selling a lot that
    gets bought straight back; a full close has no remainder and nothing buys
    it back (target 0 → no entry leg; a flip's entry leg is gated on its own
    side). Under self_ledger the diff is the book's COST while half a lot is
    priced at the mark, so a one-lot position that more than doubled could
    never be closed — the signal said flat and no order went out, every round.
    Account-read mode is untouched by construction: a swap position is whole
    lots, already over half of one. The flat floor stays, so dust under it is
    left alone exactly as before — except that the reconciler's `.close` lowers
    it by half a lot on a coarse instrument, where a position the bot opened
    can itself cost less than the floor (manager/reconciler._symbol_threshold).
    A callable without
    `.flat` (hand-written) keeps answering for itself."""
    if not callable(threshold):
        return threshold
    close = getattr(threshold, 'close', None)
    if callable(close):
        return close(symbol)
    flat = getattr(threshold, 'flat', None)
    return threshold(symbol, True) if flat is None else flat


def compute_diff(target, actual, threshold=RECONCILE_THRESHOLD, gates=None, drift_band=None):
    """
    Compute required position adjustments.
    target:  output of aggregate_portfolio()
    actual:  {symbol: {'side': 'long'|'short'|None, 'size': float}}
    Returns: list of {symbol, signed_diff, exchange, asset_spec}
      signed_diff > 0 → need to buy
      signed_diff < 0 → need to sell/short
      asset_spec → passed through from portfolio_config for place_order to use

    `threshold` is a flat number or a callable(symbol, reduce_only) (see
    _resolve_threshold); it is account-currency scale (crypto notional) and meaningless
    for a symbol whose 'size' is a native-unit count (asset_specs[strategy]["type"]
    == "futures_contracts" — lots, e.g. capital/TW futures — or "shares"; see
    native_units / strategy_amounts): diffs there are single/low-double-digit
    lots, so a currency threshold of 10 would silently swallow every order,
    including a close-on-removal (target absent, asset_spec None — checked via
    `exchange` too). Those rows skip `threshold` entirely; their own
    place_order_fn applies the real minimum (e.g. reconciler.py's
    _capital_place_order round-half-up gate).

    `drift_band` is an optional callable(symbol) -> fraction (module-level
    drift_band; reconcile passes it in account-read mode only). A same-side
    notional row is then also gated at that fraction of |target|: the mark
    moving `actual` is not a position gap. Never applied to a row whose target
    is flat or on the other side (a whole-position close), nor to a
    native-unit row. None = today's gates alone (hand-written callers).

    `gates` is an optional OUT dict (return value unchanged — hand-written
    callers exist): a row with either side above the flat threshold is recorded
    as {symbol: {'usd': gate this round, 'diff': signed_diff,
    'entry_usd': .., 'reduce_usd': .., 'close_usd': ..[, 'side': 'reduce'][, 'band_usd': ..]}},
    placed or not, so
    the workspace can show the number instead of leaving "diff 22, no order, no
    error" unexplained. `usd`/`diff`/`side` are the shipped shape and do not
    move; BOTH sides are carried because the live diff a reader colours can
    have flipped sign since this round — with one side only it would colour a
    buy against the reduce gate. `band_usd` (the drift band valued at the
    target) is present only on a row it applied to; `usd` already includes it.
    Flat-gate rows are left out on both sides — there is nothing to explain there.
    """
    orders = []
    all_symbols = set(target) | set(actual)

    for symbol in all_symbols:
        t = target.get(symbol, {'side': None, 'size': 0, 'exchange': None, 'asset_spec': None})
        a = actual.get(symbol, {'side': None, 'size': 0})

        t_signed = (t['size']         if t.get('side') == 'long'  else
                    -t['size']        if t.get('side') == 'short' else 0)
        a_signed = (a.get('size', 0)  if a.get('side') == 'long'  else
                    -a.get('size', 0) if a.get('side') == 'short' else 0)

        diff = t_signed - a_signed
        if diff == 0:
            continue
        asset_spec = t.get('asset_spec') or a.get('asset_spec')
        is_lot_based = native_units(asset_spec, t.get('exchange'), a.get('exchange'), actual=a)
        # A row whose |target| is SMALLER than what is held carries a reduce
        # leg (shrink, or a close when the target is gone) — gated on its own
        # side (the reconciler's callable answers half a lot there, never a
        # whole one: that is how a position of exactly one lot becomes
        # impossible to close). A flip is over both legs' gates by
        # construction (|actual| + |target|); its legs are gated per side
        # below.
        reduces = abs(t_signed) < abs(a_signed)
        band_usd = 0.0
        if not is_lot_based:
            # Resolved once and reused: on the reconciler's callable this is a
            # venue round-trip (cached, but only per symbol per round).
            gate = _resolve_threshold(threshold, symbol, reduces)
            # Target flat, or a flip: the row carries a whole-position close,
            # gated flat (_close_threshold). `usd` below records what was
            # applied; entry_usd / reduce_usd stay the symbol's two side gates.
            close_gate = _close_threshold(threshold, symbol)
            applied = (min(gate, close_gate)
                       if a_signed != 0 and t_signed * a_signed <= 0 else gate)
            # Same side, both held: the drift band (see its section) is a
            # second floor under this adjustment. The `<= 0` branch above —
            # every whole-position close — is disjoint from it by construction.
            if drift_band is not None and a_signed != 0 and t_signed * a_signed > 0:
                band_usd = float(drift_band(symbol)) * abs(t_signed)
                applied = max(applied, band_usd)
            # Recorded only when above the flat threshold — the workspace
            # reads absence as "the flat gate, nothing to explain". The
            # reconciler's callable carries its flat value as `.flat`; a bare
            # number is its own, and an older hand-written callable still
            # answers flat on the reduce side (what used to be asked here).
            if gates is not None:
                # The other side too: this snapshot is read against a LIVE
                # diff, which drifts across the gate's own sign — recording one
                # side is what let the page colour a buy-back green against the
                # reduce gate it happened to store last round.
                other = _resolve_threshold(threshold, symbol, not reduces)
                entry_gate, reduce_gate = (other, gate) if reduces else (gate, other)
                flat = getattr(threshold, 'flat', None)
                if flat is None:
                    flat = reduce_gate
                # Either side, not just this round's: a symbol whose reduce gate
                # is flat still needs its entry gate on record for the round the
                # diff flips sign. (Not equivalent to `gate > flat` — that is
                # only this round's side.)
                if entry_gate > flat or reduce_gate > flat or band_usd > flat:
                    # close_usd: what a reader must colour the LIVE diff against
                    # when it holds a position and the target is flat or on the
                    # other side — min(that side's gate, close_usd), the `applied`
                    # above. With the two side gates alone it paints "won't
                    # trade" on a close that does go out.
                    gates[symbol] = {'usd': applied, 'diff': diff,
                                     'entry_usd': entry_gate,
                                     'reduce_usd': reduce_gate,
                                     'close_usd': close_gate}
                    if reduces:
                        gates[symbol]['side'] = 'reduce'
                    if band_usd:
                        gates[symbol]['band_usd'] = band_usd
            if abs(diff) < applied:
                continue

        orders.append({
            'symbol':           symbol,
            'market':           split_key(symbol)[1],
            'signed_diff': diff,
            # Symbols present only in `actual` (closing a strategy that left the
            # portfolio) have no target entry. Auto-wired get_positions does
            # NOT tag rows with a venue, so this is often None there — the
            # order log's legs carry the venue the wiring actually routed to,
            # which is the truthful record anyway.
            'exchange':         t.get('exchange') or a.get('exchange'),
            'asset_spec':       t.get('asset_spec') or a.get('asset_spec'),
            'contributors':     t.get('contributors', []),
        })

    return orders


def _signed_row(row):
    row = row or {}
    size = float(row.get('size') or 0)
    return size if row.get('side') == 'long' else -size if row.get('side') == 'short' else 0.0


def _rollover_reduces(target, book):
    """TXF-family keys still holding something to close: more than the target,
    or any of it on the other side of the target (a flip's close leg)."""
    out = set()
    for k in set(target) | set(book):
        if not is_txf_family_key(k):
            continue
        b, t = _signed_row(book.get(k)), _signed_row(target.get(k))
        if abs(b) > 1e-9 and (b * t <= 0 or abs(b) > abs(t) + 1e-9):
            out.add(k)
    return out


_ROLLOVER_PATH = 'state/contract_rollover.json'
# One writer per file, so neither can lose the other's update: the runtime alone
# writes the records (at the save), this lib alone writes which of them it saw
# finished ({strategy: the record's `id`}); a record whose `id` matches is done.
# The records are the machine's (one `contracts` map); the done-marks are each
# account's (Wei 12-12, coexist spec §6 Q3): one TXF strategy on 永豐 and paper
# rolls on each account's own book, and one finishing never marks the other's.
# Every account's process keeps its own under state/accounts/<id>/, the legacy
# one's too: the bare file is what the runtime reads as the machine's, so a
# legacy account finishing there would close the record for the others.
def _rollover_done_path():
    acct = os.environ.get('BLAVE_ACCOUNT') or ''
    if re.match(r'^[a-z0-9]{2,20}(__a[0-9]{1,3})?$', acct):   # = lib/accounts.ACCOUNT_RE
        return f"state/accounts/{acct}/contract_rollover_done.json"
    return p('state/contract_rollover_done.json')


_ROLLOVER_DONE_PATH = _rollover_done_path()


def _read_json_state(path):
    """dict, {} when absent, None when there but unreadable."""
    try:
        raw = load_json(path)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def _rollover_token(rec):
    """What a done-mark matches: the runtime's per-write `id` (`at` for a record without one)."""
    return rec.get('id', rec.get('at'))


def _load_rollovers():
    """Open rollovers {strategy: {'from', 'to', 'at'}} (`to` None = unpicked:
    nothing to open, the old contract still closing); None = a file is there but
    unreadable (every family entry then waits)."""
    raw = _read_json_state(_ROLLOVER_PATH)
    done = _read_json_state(_ROLLOVER_DONE_PATH)
    if raw is None or done is None:
        return None
    out = {}
    for n, r in raw.items():
        if not isinstance(r, dict) or r.get('from') not in TXF_FAMILY:
            continue
        if r.get('to') is not None and (r['to'] not in TXF_FAMILY or r['to'] == r['from']):
            continue
        if done.get(n) is not None and done.get(n) == _rollover_token(r):
            continue
        out[str(n)] = r
    return out


def _mark_rollovers_done(finished):
    """Record {strategy: at} as finished; entries for records the runtime has
    since rewritten or dropped are pruned here (this file has no other writer)."""
    raw = _read_json_state(_ROLLOVER_PATH) or {}
    done = _read_json_state(_ROLLOVER_DONE_PATH) or {}
    keep = {n: a for n, a in done.items() if isinstance(raw.get(n), dict) and _rollover_token(raw[n]) == a}
    keep.update(finished)
    try:
        from lib.president_vault import replace_json  # O_EXCL temp named like runtime/atomic_file
        replace_json(_ROLLOVER_DONE_PATH, keep)
    except (OSError, ImportError) as e:
        logging.warning(f"[reconcile] contract rollover done-mark not written ({e}) — next round retries")
        return
    for n in finished:
        guard.audit('contract_rollover_done', strategy=n)


def _rollover_strategy_moved(name, rec, config):
    """This round's config already trades `name` where the record says (or, with
    `to` None, no longer has it as a member). A round that read the config
    before the save still targets the old contract — its book matching that
    target says nothing about the switch, so it must not finish the record.
    An account's process whose view does not have `name` holds nothing of it
    to roll: done there (its own done-mark; the others keep theirs)."""
    amounts = (config or {}).get('amounts')
    member = isinstance(amounts, dict) and name in amounts
    if rec.get('to') is None:
        return not member
    if not member:
        return bool(os.environ.get('BLAVE_ACCOUNT'))
    sym = None
    for fname in ('state.json', 'stats.json'):
        try:
            sym = (load_json(f'strategies/{name}/{fname}') or {}).get('symbol')
        except (OSError, ValueError, AttributeError):
            continue
        if sym:
            break
    return txf_root(execution_symbol(name, str(sym or '').upper(), config)) == rec['to']


def _rollovers_this_round(target, book, trusted, config, waiting_keys=(), unreadable=()):
    """(snapshot rows, {new root: [old roots]}) for rollovers still open. Done =
    this round's config already moved the strategy (_rollover_strategy_moved),
    and the old contract has nothing left to close (_rollover_reduces: book
    above target or on the other side of it) and is not waiting on a baseline
    decision (`waiting_keys`: the seed's pending symbols — their lots are not in
    the book yet). `trusted` = the book is a real read (no baseline wait). A strategy in
    `unreadable` (its state or amount cannot be read: its share stays on the old contract as it
    was, so the old contract reads as closed) never finishes its record."""
    recs = _load_rollovers()
    open_roots = {txf_root(split_key(k)[0]) for k in _rollover_reduces(target, book)}
    open_roots |= {txf_root(split_key(k)[0]) for k in waiting_keys} - {None}
    if recs is None:
        logging.warning(f"[reconcile] {_ROLLOVER_PATH} unreadable — every TXF-family entry waits "
                        f"while any family contract has something to close")
        return [], {r: sorted(open_roots - {r}) for r in TXF_FAMILY if open_roots - {r}}
    rows, hold, finished = [], {}, {}
    for name, r in sorted(recs.items()):
        if (trusted and r['from'] not in open_roots and name not in unreadable
                and _rollover_strategy_moved(name, r, config)):
            finished[name] = _rollover_token(r)
            continue
        rows.append({'strategy': name, 'from': r['from'], 'to': r.get('to'), 'since': r.get('at')})
        if r.get('to'):
            hold.setdefault(r['to'], []).append(r['from'])
    if finished:
        _mark_rollovers_done(finished)
    return rows, {k: sorted(set(v)) for k, v in hold.items()}


def _halt_rollover_targets(rolls, target, book):
    """{key: signed lots} for HALT: every open rollover's strategy is counted on
    its OLD contract, not the new one — amount × position in the new contract's
    lots, valued over to the old one (cv_to / cv_from). Per strategy, a non-zero
    share is at least 1 lot on the old contract (same sign): 1 TXF switched to
    9 TMF is 0.45 TXF, which would round away and close the lot with nothing
    bought. Then each touched key is its contributions summed, whole lots
    half-up. An old contract's target is kept between its normal target and its
    book: the hold only stops a close, it never reaches past what is held.
    Held there, the old contract keeps the rolling strategy's lots while halted
    and the new contract reads what the others on it want. A halted round sends
    nothing (HALT is a full freeze), so this only keeps the snapshot honest: it
    lists the orders 啟動下單 would send, close first."""
    sums, olds, news = {}, set(), set()
    for row in rolls:
        frm, to, name = row.get('from'), row.get('to'), row.get('strategy')
        if not to:
            continue
        for k in target:
            if split_key(k)[1] == 'spot' or txf_root(split_key(k)[0]) != to:
                continue
            for c in target[k].get('contributors') or []:
                if c.get('strategy') != name:
                    continue
                share = float(c.get('contribution') or 0)
                if not share:
                    continue
                on_old = share * TXF_FAMILY_CONTRACT_VALUE[to] / TXF_FAMILY_CONTRACT_VALUE[frm]
                if abs(on_old) < 1:
                    on_old = math.copysign(1.0, on_old)
                from_key = next((x for x in list(target) + list(book) if split_key(x)[1] != 'spot'
                                 and txf_root(split_key(x)[0]) == frm), frm)
                sums[k] = sums.get(k, 0.0) - share
                sums[from_key] = sums.get(from_key, 0.0) + on_old
                news.add(k)
                olds.add(from_key)

    def whole(t):
        return math.copysign(math.floor(abs(t) + 0.5 + 1e-9), t) if abs(t) > 1e-9 else 0.0

    out = {}
    for k in olds | news:
        base = sum(float(c.get('contribution') or 0)
                   for c in ((target.get(k) or {}).get('contributors') or []))
        t = whole(base + sums.get(k, 0.0))
        if k in olds:
            normal, held = whole(base), _signed_row(book.get(k))
            t = min(max(t, min(normal, held)), max(normal, held))
        out[k] = t
    return out


def _signed_target_row(row, signed):
    row = dict(row)
    row.update(side='long' if signed > 0 else ('short' if signed < 0 else None), size=abs(signed))
    return row


def _wait_reduces(target_row, book_row):
    t, a = _signed_size(target_row), _signed_size(book_row)
    return t * a > 0 and abs(t) < abs(a)


def _order_phase(order, book):
    """0 = shrinks a held position only, 1 = a flip (close leg first), 2 = adds."""
    a = _signed_row(book.get(order['symbol']))
    t = a + order['signed_diff']
    if a and t * a < 0:
        return 1
    return 0 if abs(t) < abs(a) else 2


def reconcile(get_positions_fn, place_order_fn, threshold=RECONCILE_THRESHOLD, send_telegram_fn=None):
    """
    Full reconciliation cycle:
      1. aggregate_portfolio() → target (weighted positions × account value, in account currency)
      2. get_positions_fn()    → actual exchange positions (in account currency)
      3. compute_diff()        → place orders

    place_order_fn(symbol, signed_diff, asset_spec, reduce_only=False):
      signed_diff > 0 → buy  (increase long / reduce short)
      signed_diff < 0 → sell (increase short / reduce long)
      reduce_only=True → close-only leg of a position flip; pass to exchange reduce-only flag.
      asset_spec: dict from portfolio_config["asset_specs"], or None for default (fractional qty, no lot constraint).
        Use it to convert signed_diff → native qty/contracts/lots.

    Position flips (long→short or short→long) are split into two calls:
      1. place_order_fn(symbol, -actual, asset_spec, reduce_only=True)   ← close existing
      2. place_order_fn(symbol, target,  asset_spec, reduce_only=False)  ← open new
    This prevents simultaneous long+short on hedge-mode exchanges (OKX 兩倉模式, etc.).
    If place_order_fn does not accept reduce_only, the kwarg is silently dropped.

    Kill switch: while state/HALT exists, every leg is denied here — entries,
    reduces, closes, a flip's close leg — (audited to state/audit.jsonl) before
    place_order_fn is called. The one exception is a close-all leg flatten
    deferred to this reconciler (paper TW stocks after hours) — see lib/guard.py.

    Returns the orders that got AT LEAST ONE confirmed fill this round — not
    every order attempted. Callers use truthiness to schedule an immediate
    convergence re-run (force_next); returning failed orders too would turn a
    persistent failure (bad key, insufficient margin) into a poll-interval
    retry storm — failures instead wait for the next state change / heartbeat.
    """
    _keep_in_preview('a reconcile')
    config  = load_portfolio_config()
    msgs    = config.get('messages', {})

    def _msg(key, default, **kw):
        return msgs.get(key, default).format(**kw)

    # A notification is sent only after its order is in orders.jsonl, and a
    # failed one (Telegram 429 / "chat not found", or a bad custom template in
    # messages) is logged and dropped: raising here once lost a real fill from
    # the ledger and skipped every symbol after it in the round.
    def _notify(key, default, **kw):
        if not send_telegram_fn:
            return
        try:
            text = _msg(key, default, **kw)
        except (KeyError, ValueError, IndexError) as e:
            logging.error(f"[reconcile] messages template '{key}' is broken "
                          f"({type(e).__name__}: {e}) — notification not sent for "
                          f"{kw.get('symbol')}")
            return
        try:
            send_telegram_fn(text)
        except Exception as e:
            logging.warning(f"[reconcile] notification dropped ({e}): {key} {kw.get('symbol')}")

    # TOCTOU guard (audit #4): a round that STARTED under HALT must never open
    # exposure, even if the user clears the halt mid-round — this round's gate/
    # target were computed from pre-resume state (e.g. resume_wait writes the
    # signal gate and THEN clears HALT; a round already past its gate read
    # would otherwise place the exact catch-up orders the user opted out of).
    # Clearing HALT changes the reconciler's watched __halt__ mtime, so a
    # clean round follows within one poll tick — the cost is one round's delay.
    halted_at_start = guard.halted()
    backoff = _RejectBackoff(halted_at_start)
    for key, default, kw in _count_async_results(backoff):
        _notify(key, default, **kw)
    # an order the venue took without a known outcome holds its symbol's entries, never the round
    parked = _settle_parked()

    global _wait_state_loaded, _baseline_error_told
    wait_fresh = halted_at_start or not _wait_state_loaded
    _wait_state_loaded = True
    try:
        _refresh_gate_amounts(wait_fresh)
        if wait_fresh and os.path.exists(_WAIT_HOLD_LEFTOVER):
            os.remove(_WAIT_HOLD_LEFTOVER)  # left by a 2026-12-04 build that reduced for neighbours
    except Exception as e:  # without a record every amount reads as the start: nothing more is released
        logging.error(f"[reconcile] wait records not refreshed ({type(e).__name__}: {e})")
    target = aggregate_portfolio()
    if not halted_at_start:
        unknown, guessed = _route_doubts(config)
        unknown = guessed or [n for n in unknown if n in (config.get('amounts') or {})]
        if unknown:
            keys = sorted(k for k, v in target.items() if set(v.get('unrouted') or ()) & set(unknown))
            symbol, why = ','.join(keys) or '*', _route_held_words(unknown, bool(guessed))
            notice, seen = backoff.held(f"{'all' if guessed else 'part'}: {', '.join(unknown)}")
            # `since` = the machine decided this one is due: the platform and the desktop add no cooldown.
            # No `reminder`: that wording says it is the last one. No `strategies`: the sentence names them
            _record_order_error(symbol, None, why, repeat=notice is None, extra={
                'count': seen['count'], 'since': datetime.utcfromtimestamp(seen['first_at']).isoformat()} if notice else None)
            if notice:
                _notify('order_routes_held', '🚨 {error}', symbol=symbol, error=why)
            logging.error(f"[reconcile] BAD_ROUTE (references/manager.md): {unknown} — "
                          f"{'nothing read or sent' if guessed else f'{symbol} held'}")
        else:
            backoff.went_through('*', '*', 'held')   # broken again later is news again
        if guessed:
            return []
    no_entry = any(row.get('no_entry') for row in target.values())   # who waits for a new signal is not known
    own_only = own_positions_only(config)
    try:
        # no book yet: the baseline decides an unreadable strategy's coins itself (pending, or left to
        # the user after its fallback) and the round sends nothing — no HALT for one held nowhere
        unplaced = _unreadable_follow_up(halt_unplaced=not own_only or book_ready(config))
    except Exception as e:  # its notice and HALT are best-effort; the held shares are already in target
        logging.error(f"[reconcile] unreadable-member follow-up failed ({type(e).__name__}: {e})")
        unplaced = []
    actual = get_positions_fn()
    # Defense in depth: target keys are canonical (dashless uppercase) since
    # aggregate; an account lib / hand-written get_positions returning venue
    # format ('BTC-USDT') would otherwise split one instrument into two rows —
    # buy leg on one, close leg on the other, churning fees every round (and
    # once trading resumes the close leg would quietly flatten a real
    # position). Normalize here so no wiring mistake can reach compute_diff.
    def _canon_key(k):
        sym, market = split_key(str(k))
        return market_key(sym.replace('-', '').upper(), market)
    actual = {_canon_key(k): v for k, v in (actual or {}).items()}

    # self_ledger (portfolio_config.json): diff — and every flip/reduce-only
    # decision in the loop below — against the bot's OWN tracked position
    # (lib.portfolio.ledger_positions), not the raw exchange read, so a
    # position the user opened by hand is never read as "already have it" and
    # never split into a reduce-only close leg against it. `actual` (the real
    # exchange read) still feeds the snapshot below for drift comparison / a
    # future workspace view — it is only skipped as the DIFFING input here.
    # See references/manager.md § self_ledger.
    ledger = None
    needs_baseline = None
    pending_keys = set()
    hand_hold = set()   # settle_hand_closes, _settle_book_check
    hand_unread = False
    hand_names = None   # _hand_close_names, while it does not read
    unclear = set()     # _settle_book_check
    if own_only and not book_ready(config):
        # Never replay an unseeded book (audit P1-6: the ENTIRE orders.jsonl
        # history is a plausible-looking but wrong book). Write the baseline
        # from the account read; read-only only while it can't be written.
        needs_baseline = _auto_baseline(target, actual, config)
        if _baseline_stuck(needs_baseline):
            # the same non-transient wait for too long: a read-only machine sends
            # no exit either. Adopt what is certain; what could not be read is
            # left to the user, and said so (never guessed as the bot's).
            needs_baseline = _auto_baseline(target, actual, config, fallback=True)
            if (needs_baseline or {}).get('reason') == 'error':
                # not to be decided without the file (the seed or the order log cannot be read): said, one row
                _record_order_error('*', book_venue(), f"ledger: {needs_baseline.get('error')} — Blave can't tell its "
                                    "positions from yours and sends nothing, exits included, until it reads again",
                                    repeat=_baseline_error_told)
                _baseline_error_told = True
        if needs_baseline is None:
            _baseline_error_told = False
        if needs_baseline is None:
            # the coins this baseline just left waiting stay out of THIS round too —
            # another, readable strategy on the same coin must not trade it now
            pending_keys = _pending_symbols(book_venue())
    elif own_only:
        claim_unvenued_rows()
        try:
            pending_keys = resolve_pending(target, actual, config)
        except Exception as e:
            # can't tell what is still waiting: keep every waited-on symbol out
            logging.warning(f"[ledger] pending baseline read failed ({e})")
            pending_keys = _pending_symbols(None)
    if own_only and needs_baseline is None:
        _check_order_log(book_venue(), target)
        _report_ledger_adoption()
        settle_expired_months(actual)
        try:
            settle_hand_closes(actual, parked, halted_at_start, hold=hand_hold)
        except OSError as e:
            # what the user closed is not known: nothing is sent, as with the park file (parked None). With the symbols it had
            # known, the others' closes go after _HAND_CLOSE_UNREAD_S
            hand_unread, hand_names = True, _hand_close_names()
            hold = "no orders this round" if hand_names is None else f"only closes go, none of {sorted(hand_names[0])}"
            logging.error(f"[reconcile] {_HAND_CLOSE_PATH} unreadable ({type(e).__name__}: {e}) — {hold}")
        except Exception as e:   # the book stays as it is
            logging.error(f"[reconcile] hand closes not settled ({type(e).__name__}: {e})")
        tell_hand_close_broken()
        if book_venue():
            try:
                _settle_book_check(target, actual, parked, halted_at_start or guard.halted(), book_venue(), hand_hold, unclear)
            except Exception as e:   # what was already held stays so; what may be missing from the book is not bought
                unclear |= set(_load_book_check()['rows'])
                logging.error(f"[reconcile] {sorted(unclear)}: the fill an unread line may be was not looked for "
                              f"({type(e).__name__}: {e}) — entries held")
        ledger = {_canon_key(k): v for k, v in (ledger_positions() or {}).items()}
        # A spot row without a quantity can never be sold (the wallet is one pool
        # of the bot's and the user's coins) and would read as "already bought"
        # at every entry. Written off once, said once: the coins stay in the
        # wallet as the user's, and the strategy trades from zero again.
        for k in [k for k, row in ledger.items() if k.endswith('@spot') and row.get('legacy')]:
            _record_order_error(k, book_venue(), "spot: the bot's share of this coin had no recorded "
                                "quantity and can't be told from yours — it is left to you; the "
                                "strategy trades from zero")
            apply_ledger_writeoff(k, 'spot row without a quantity')
            del ledger[k]
        # A book row has no unit of its own; the venue read's does (paper
        # reports lots as unit "contracts"). Without it a removed contract
        # strategy's close-on-removal — no target, no asset_spec — is judged
        # by the currency gate and 2 lots < 10 never closes. A hand-wired
        # venue (群益, 統一) reports no unit either: its rows are lots by
        # trait, so the book's venue stands in (native_units reads `exchange`).
        book = book_venue()
        lots_venue = book if venue_traits.has(venue_of(book), 'native_units') else None
        for k, row in ledger.items():
            unit = (actual.get(k) or {}).get('unit')
            if unit:
                row['unit'] = unit
            if lots_venue:
                row['exchange'] = lots_venue
    # no baseline = no book to diff against; the round is read-only anyway,
    # and the account read must not stand in for the book
    diff_actual = ledger if ledger is not None else ({} if own_only else actual)
    _fill_unreadable_shares(target, diff_actual)
    # A close-on-removal row (held, no target) carries the spec its entry was
    # sized with — the strategy's, still in the config — so the order log and
    # the app read the leg in lots, not as money.
    removed = [k for k, a in diff_actual.items() if k not in target and not a.get('asset_spec')]
    if removed:
        specs = removed_asset_specs(config, target)
        for k in removed:
            if k in specs:
                diff_actual[k]['asset_spec'] = specs[k]

    # Contract rollovers in progress (runtime _cmd_amounts records them at the
    # save): judged BEFORE the gate / pending filters below — an old contract
    # held as is (another strategy on it waits, a NaN signal) still holds what it
    # holds, and its rollover's new contract waits with it. Only that one.
    diff_actual_full = diff_actual
    rolls, hold_roots = _rollovers_this_round(
        target, diff_actual, trusted=needs_baseline is None and portfolio_configured(),
        config=config, waiting_keys=pending_keys, unreadable=set(_unreadable_round.get('keys') or ()))
    halt_targets = _halt_rollover_targets(rolls, target, diff_actual)
    try:
        target = _first_signal_targets(target, trusted=needs_baseline is None,
                                       skip=pending_keys, book=diff_actual,
                                       funded={n for n, a in strategy_amounts(config).items() if a},
                                       account=not own_only, exchanges=config.get('exchanges'))
    except Exception as e:
        # never a reason to hold more: the flagged keys reconcile as if nobody waited
        logging.error(f"[reconcile] first-signal window target failed ({type(e).__name__}: {e}) "
                      f"— those keys reconcile without it this round")
        target = {k: (dict({f: x for f, x in v.items() if f != 'first_signal_hold'}, gated=False)
                      if v.get('first_signal_hold') else v) for k, v in target.items()}

    # a 0.1.53 close-all deferred to the TW open: dropped, never sent (judged on the unfiltered book)
    _drop_tw_deferred(diff_actual_full, halted_at_start, book_known=not (own_only and ledger is None))
    # signal gate (resume_wait): a gated symbol is excluded from BOTH sides of
    # the diff — no catch-up entry, and no close-on-removal against whatever the
    # book holds — except a reduce (Wei 2026-12-04): a gated strategy's shrink
    # since the start (reduce_ok). Same side, smaller, judged on the book this
    # round diffs against, never past 0; the last word after compute_diff keeps
    # only pure reduces. Another strategy's own reduce on a waiting key is held
    # with it (Wei 2026-12-04), and the reduce is at most the shrunk members' own
    # shrink (Wei 2026-12-05, _wait_reduce_cap): a neighbour's reduce and another
    # waiting strategy's surplus stay. The gate lifts inside aggregate_portfolio()
    # when the direction changes; from that round on the symbol diffs normally.
    gated_symbols = {k for k, v in target.items() if v.get('gated')}
    try:   # who waits not known: their records stay as they are
        rooms, released = ({}, {}) if no_entry else _wait_books(target, gated_symbols, diff_actual)
    except Exception as e:  # no usable record: nothing is released this round
        logging.error(f"[reconcile] wait books not refreshed ({type(e).__name__}: {e}) — no wait reduce this round")
        rooms, released = {}, {}
    capped = {}
    for k in sorted(rooms):
        # the save dialog predicts per strategy: max(0, shrink − wait_released) summed (wait_used: older shells,
        # pooled). Blocked = everything used
        cs = target[k].get('contributors') or []
        rel = released.get(k) or {}
        blocked = not rooms[k]
        cs = [dict(c, wait_released=round(abs(float(c.get('wait_amount') or 0) * float(c.get('wait_position') or 0))
                                          if blocked else rel.get(c['strategy'], 0.0), 6))
              if 'wait_position' in c else c for c in cs]
        sh = sum(float(c.get('wait_shrink') or 0) for c in cs)
        target[k] = dict(target[k], contributors=cs,
                         wait_used=round(sum(abs(float(c.get('wait_amount') or 0) * float(c.get('wait_position') or 0)) for c in cs)
                                         if blocked else sh - sum(rooms[k].values()), 6))
    for k in gated_symbols:
        if (k in rooms and target[k].get('wait_shrunk')
                and _wait_reduces(target[k], diff_actual.get(k))):
            row = _wait_reduce_cap(target[k], _signed_size(diff_actual.get(k)), sum(rooms[k].values()))
            if row is not None and _wait_reduces(row, diff_actual.get(k)):
                capped[k] = row
    reduce_ok = set(capped)
    if reduce_ok:
        logging.info(f"[reconcile] waiting for a new signal, its signal shrank — reduces: "
                     f"{ {k: round(capped[k]['size'], 4) for k in sorted(reduce_ok)} }")
        target = {k: dict(capped[k], gated=False) if k in reduce_ok else v for k, v in target.items()}
        gated_symbols -= reduce_ok
    full_target = target  # snapshot keeps gated rows (flagged 'gated': True)
    absent = [k for k, v in target.items() if v.get('diff_absent')]
    if absent:
        target = {k: v for k, v in target.items() if k not in absent}
        # the spec backfill above ran while these keys were still targets: a close-on-removal
        # leg needs the same spec the round without the wait gives it
        late = [k for k in absent if k in diff_actual and not diff_actual[k].get('asset_spec')]
        if late:
            specs = removed_asset_specs(config, target)
            for k in late:
                if k in specs:
                    diff_actual[k]['asset_spec'] = specs[k]
    if gated_symbols:
        logging.info(f"[reconcile] signal-gated (waiting for a new signal): "
                     f"{sorted(gated_symbols)}")
        target = {k: v for k, v in target.items() if k not in gated_symbols}
        diff_actual = {k: v for k, v in diff_actual.items() if k not in gated_symbols}
    if pending_keys:
        # a symbol whose strategy's state was unreadable when the baseline was
        # written: neither bought nor sold until resolve_pending decides it
        logging.info(f"[reconcile] waiting on an unreadable strategy's state: {sorted(pending_keys)}")
        hold = set(pending_keys)
        target = {k: v for k, v in target.items() if k not in hold}
        diff_actual = {k: v for k, v in diff_actual.items() if k not in hold}
    closed_keys = _paper_tw_closed_keys(target, diff_actual)
    if closed_keys:
        logging.info(f"[reconcile] TW market closed — paper holds {sorted(closed_keys)} until the session")
    paused = _venue_paused_keys(target, diff_actual)
    if paused:
        hold, close_only = _paused_split(paused, target, diff_actual)
        if hold:
            logging.info(f"[reconcile] venue forbids opening — holds {sorted(hold)} until it reopens")
            closed_keys |= hold
        for k in close_only:
            logging.info(f"[reconcile] venue forbids opening — {k} only closes (no new side)")
            target[k] = {**target[k], 'size': 0.0}
    if closed_keys:
        target = {k: v for k, v in target.items() if k not in closed_keys}
        diff_actual = {k: v for k, v in diff_actual.items() if k not in closed_keys}
    if parked:
        logging.warning(f"[reconcile] {sorted(parked)}: entries held — an order's outcome is "
                        f"unknown (state/order_unconfirmed.json); closes of the booked part go on")

    # per-symbol venue gates, for the snapshot (unrelated to gated_symbols
    # above — that is the SIGNAL gate). The drift band only when the diff is
    # against the account read: a book's cost does not move with the mark.
    if halted_at_start:
        # HALT holds a rollover's lots on its old contract (_halt_rollover_targets)
        for k, signed in halt_targets.items():
            if k in gated_symbols or k in pending_keys:
                continue  # held as is anyway
            if (full_target.get(k) or {}).get('awaiting'):
                # a first-signal window target leaves the rolling strategy's lots out: held as is
                target = {x: v for x, v in target.items() if x != k}
                diff_actual = {x: v for x, v in diff_actual.items() if x != k}
                continue
            base = target.get(k) or {'exchange': (diff_actual.get(k) or {}).get('exchange'),
                                     'asset_spec': (diff_actual.get(k) or {}).get('asset_spec'),
                                     'market': 'swap', 'contributors': [], 'gated': False}
            target = dict(target)
            target[k] = _signed_target_row(base, signed)
    if (any(v.get('stale_target') for v in full_target.values()) or os.path.exists(_STALE_SHARE_PATH)
            or _stale_share_unsaved is not None):
        skip = ({r.get(e) for r in rolls for e in ('from', 'to')}
                | set(hold_roots) | {x for v in hold_roots.values() for x in v}) - {None}
        try:
            target = _stale_share_targets(target, diff_actual, skip,
                                          {k for k, v in full_target.items() if v.get('stale_target')})
        except Exception as e:  # never a reason to skip this round's exits
            logging.error(f"[reconcile] stale-share hold failed ({type(e).__name__}: {e}) "
                          f"— those keys reconcile as computed this round")
        else:
            full_target = dict(full_target, **{k: v for k, v in target.items()
                                               if v.get('stale_held') is not None})
    entry_gates = {}
    orders = compute_diff(target, diff_actual, threshold, gates=entry_gates,
                          drift_band=None if own_only else drift_band)
    # last word on a key released from the wait: only a pure reduce (phase 0) goes out, whatever
    # changed the target after it was judged (stale share, any later step)
    released = {k for k, v in target.items() if v.get('wait_reduce') and not v.get('gated')}
    dropped = [o for o in orders if o['symbol'] in released and _order_phase(o, diff_actual) != 0]
    if dropped:
        logging.warning(f"[reconcile] waiting key: dropped a leg that is not a pure reduce: "
                        f"{[(o['symbol'], o['signed_diff']) for o in dropped]}")
        orders = [o for o in orders if o not in dropped]

    # Never configured = read-only (Wei 2026-09-23). With no config the target
    # is empty and every position on the account — the user's own manual ones
    # included, without self_ledger — reads as "close it". Setting amounts to 0
    # to flatten still works: that SAVES a config. Here, not in the reconciler
    # loop: every caller of reconcile() (the daemon, a hand-run script) passes
    # through it, and the lib order gates cannot know the caller's intent (Type
    # B strategies trade without any portfolio config). Positions are still
    # read and snapshotted, so the page shows them.
    global _unconfigured_logged
    read_only = not portfolio_configured()
    if read_only:
        if not _unconfigured_logged:
            logging.info("[reconcile] no manager/portfolio_config.json — amounts were never "
                         "saved: read-only, no orders (closes included) until they are")
            _unconfigured_logged = True
        orders = []
    elif _unconfigured_logged:
        logging.info("[reconcile] portfolio config saved — reconciling normally")
        _unconfigured_logged = False
    if needs_baseline is not None:
        orders = []
    if parked is None or hand_unread and hand_names is None:
        orders = []
    hand_wait = hand_names is not None and time.time() - hand_names[1] < _HAND_CLOSE_UNREAD_S
    say = not (read_only or halted_at_start or guard.halted())   # the pause says it all
    if hand_unread or parked is not None or _park_busy['since'] is None:   # busy: a close-all holds the file
        _note_unread(KIND_RECORDS_UNREAD, parked is None or hand_unread and hand_names is None, say, repeat=True)
    if hand_names is None or parked is not None:   # nothing goes: the row above says it
        _note_unread(KIND_HAND_UNREAD, hand_names is not None, say and not hand_wait, repeat=bool(hand_names and hand_names[0]),
                     symbols=sorted(hand_names[0]) if hand_names else ())
    # "exits still run" is true once they do (_GATE_UNREAD_MAX_S)
    _note_unread(KIND_GATE_UNREAD, _signal_gate_unread is not None, say and not _gate_closes_wait())
    parked = parked or {}

    # Reduces before entries (stable: set order means nothing): a contract
    # rollover's close leaves first, and the snapshot lists them as they go.
    orders.sort(key=lambda o: _order_phase(o, diff_actual))

    # Written before placing, so it records the state that WAS acted on. A
    # reconcile that crashes mid-loop still leaves the observation behind.
    # full_target, not the filtered dict (audit #8): a gated strategy's target
    # must stay visible to the workspace view — carrying 'gated': True — not
    # vanish while it waits for its signal.
    # unreadable record under HALT: which contracts roll is unknown, so the whole
    # family holds (no close-only half); said on the page, no new send point
    roll_roots = set(TXF_FAMILY) if _load_rollovers() is None else set()
    halted_now = halted_at_start or guard.halted()
    if roll_roots:
        rolls = [{'strategy': None, 'from': None, 'to': None, 'since': None,
                  'state': 'record_unreadable'}]
    for row in rolls:
        if row.get('state') == 'record_unreadable':
            continue
        # what the page shows: closing the old contract, or waiting because the
        # old contract is held as is (a waiting / unreadable strategy on it)
        olds = [k for k in set(full_target) | set(diff_actual_full)
                if txf_root(split_key(k)[0]) == row['from'] and split_key(k)[1] != 'spot']
        row['state'] = ('halted' if halted_now and row.get('to') else
                        'waiting_gate' if any(k in gated_symbols for k in olds) else
                        'waiting_pending' if any(k in pending_keys for k in olds) else 'closing')
    if ledger is not None and book_venue():
        try:
            from lib.execute import list_inflight
            _note_beside(actual, ledger, orders, set(parked) | {str(m.get('key')).split('#')[0] for m in list_inflight()}, book_venue())
        except Exception as e:   # not noted: an unread line then holds that symbol's entries
            logging.warning(f"[ledger] what is beside the book was not noted ({type(e).__name__}: {e})")
    _write_reconcile_snapshot(full_target, actual, orders, ledger=ledger,
                              gates=entry_gates, read_only=read_only,
                              own_only=own_only, needs_baseline=needs_baseline,
                              baseline_pending=sorted(pending_keys), rollovers=rolls,
                              market_closed=sorted(closed_keys), unreadable_unplaced=unplaced)

    # Checked once via signature inspection (not a runtime try/except TypeError) so a
    # TypeError raised *after* place_order_fn already submitted the order — e.g. while
    # processing the exchange response — can't be misread as "no reduce_only support"
    # and trigger a second, duplicate submission.
    try:
        _place_params = inspect.signature(place_order_fn).parameters
        _has_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in _place_params.values()
        )
        _supports_reduce_only = 'reduce_only' in _place_params or _has_var_kw
        # exchange passthrough lets the wiring refuse a target routed to a
        # DIFFERENT live venue (venue_wiring audit H3) — older hand-wired
        # place_order fns don't take it, same signature-sniff as reduce_only
        _supports_exchange = 'exchange' in _place_params or _has_var_kw
        # contributors passthrough lets lib.execute resolve the per-strategy
        # execution style (市價/TWAP/custom) for this netted order — again
        # optional, so hand-wired place_order fns keep working untouched
        _supports_contributors = 'contributors' in _place_params or _has_var_kw
    except (TypeError, ValueError):
        _supports_reduce_only = False
        _supports_exchange = False
        _supports_contributors = False

    def _call_place(symbol, sub_diff, asset_spec, reduce_only, exchange=None,
                    contributors=None):
        # Returns False if place_order_fn skipped the order (e.g. below exchange minimum).
        # Returns None/truthy on success. Propagates exceptions on failure.
        kw = {}
        if _supports_reduce_only:
            kw['reduce_only'] = reduce_only
        if _supports_exchange:
            kw['exchange'] = exchange
        if _supports_contributors:
            kw['contributors'] = contributors
        if kw:
            return place_order_fn(symbol, sub_diff, asset_spec, **kw)
        return place_order_fn(symbol, sub_diff, asset_spec)

    ledger_venue = book_venue() if ledger is not None else None
    wait_fills = {}  # waiting keys' own reduce fills this round (_wait_settle)
    executed = []  # orders with ≥1 confirmed fill — the return value
    try:  # a lib.execute from before market markers: no marker, as before
        from lib.execute import (_remove_inflight_marker as unmark_inflight,
                                 _write_inflight_marker as mark_inflight)
    except ImportError:
        mark_inflight = unmark_inflight = None
    for order in orders:
        symbol     = order['symbol']
        diff       = order['signed_diff']
        asset_spec = order.get('asset_spec')
        # Same lot-based exemption as compute_diff() (account-currency
        # threshold=10 is meaningless for a symbol sized in LOTS, e.g. capital/
        # TW futures) — this is a SECOND, independent threshold gate a few
        # lines below (per sub-order leg), missed when compute_diff() was
        # patched: a 1-lot diff passed compute_diff() only to be silently
        # `continue`d here, so place_order_fn was never even called (measured
        # live 2026-08-14 — "Converged, nothing filled" with zero attempts).
        a        = diff_actual.get(symbol, {})
        is_lot_based = native_units(asset_spec, order.get('exchange'), actual=a)
        symbol_root = txf_root(split_key(symbol)[0]) if split_key(symbol)[1] != 'spot' else None

        # Detect position flip: split into reduce-only close + directional open
        # to avoid simultaneous long+short on hedge-mode exchanges. Must use
        # diff_actual (ledger, when self_ledger is on) — not actual — or a
        # manual position visible only in the real exchange read would get
        # classified as a flip and generate a reduce-only close leg against it,
        # exactly the touch self_ledger exists to prevent.
        a_signed = (a.get('size', 0)  if a.get('side') == 'long'  else
                    -a.get('size', 0) if a.get('side') == 'short' else 0)
        if symbol in halt_targets and not halted_at_start and guard.halted():
            # halted mid-round: this order was sized off the un-held target
            diff = halt_targets[symbol] - a_signed
            if abs(diff) < 1e-9:
                guard.audit('rollover_halted', symbol=symbol)
                continue
        t_signed = a_signed + diff

        # Third element is is_entry — whether the leg ADDS exposure. A flip's
        # second leg always does; a plain adjustment only when it grows the
        # position (|target| > |actual|).
        if a_signed != 0 and t_signed != 0 and t_signed * a_signed < 0:
            sub_orders = [(-a_signed, True, False), (t_signed, False, True)]
        else:
            # Same-side shrink (incl. full close) is ALSO reduce-only. On a
            # one-way account a plain opposite-side order nets, so this flag
            # was cosmetic — on a hedge-mode account (OKX 雙向) it is the whole
            # difference between reducing the long and opening a fresh short
            # (measured live: a $44 "reduce" opened $44 of shorts, twice).
            shrink = (a_signed != 0 and abs(t_signed) < abs(a_signed)
                      and t_signed * a_signed >= 0)
            sub_orders = [(diff, shrink, abs(t_signed) > abs(a_signed))]

        failed = False
        marked = False
        keep_marker = False  # an unknown outcome that could not be parked: restart HALTs too
        legs = []  # per-leg exchange-confirmed fills for orders.jsonl / the web 交易歷史
        notices = []  # (key, default, kwargs), sent after the ledger write below
        logged = [False]

        def _flush_legs():
            # Log whenever ANYTHING filled — a flip whose close leg executed but
            # whose entry leg then failed (or was halted) moved real money; hiding
            # it because the order "failed" would desync the history from the
            # exchange. `failed` marks the partial. Nothing filled + nothing
            # failed = every leg skipped below-min: no phantom entry.
            if not legs:
                return
            entry = {
                'action':      'BUY' if diff > 0 else 'SELL',
                'symbol':      symbol,
                'signed_diff': diff,
                # place_order knows which venue it actually routed to — trust
                # the fill over the config when both exist
                'exchange':    next((l.get('exchange') for l in legs if l.get('exchange')),
                                    order.get('exchange')),
                'asset_spec':  asset_spec,
                'contributors': order.get('contributors', []),
                'legs':        list(legs),
            }
            if failed:
                entry['failed'] = True
            _append_reconciler_log(entry)
            logged[0] = True
            del legs[:]

        for sub_diff, reduce_only, is_entry in sub_orders:
            if parked and symbol in parked:
                # Wei 10-27: a parked order holds new exposure, not exits (stops keep working).
                # A parked close may already have filled: its cost comes off what this leg
                # wants to reduce and only the rest goes out — a whole close sends book − parked
                if is_entry or not reduce_only:
                    logging.info(f"[reconcile] {symbol} {sub_diff:+.2f} held — parked order "
                                 f"outcome unknown")
                    continue
                sure = max(0.0, min(abs(a_signed), abs(sub_diff)) - parked[symbol])
                if sure <= 1e-9:
                    continue
                if abs(sub_diff) > sure:
                    sub_diff = sure if sub_diff > 0 else -sure
            whole = reduce_only and abs(sub_diff) >= abs(a_signed) - 1e-9
            leg_threshold = (0 if is_lot_based else
                             _close_threshold(threshold, symbol) if whole else
                             _resolve_threshold(threshold, symbol, reduce_only))
            if abs(sub_diff) < leg_threshold:
                continue

            # HALT and a rollover (Wei 10-14): neither contract trades until
            # 啟動下單 lifts HALT, then close first, open next. The freeze below
            # denies the legs anyway; this keeps the rollover's own audit line
            # and the unreadable-record case (no way to tell which contracts
            # roll, so no family leg at all).
            if symbol_root in roll_roots and (halted_at_start or guard.halted()):
                guard.audit('rollover_halted', symbol=symbol, signed_diff=sub_diff)
                logging.info(f"[reconcile] {symbol} {sub_diff:+g} held — contract rollover "
                             f"waits for 啟動下單 (HALT)")
                failed = True
                break

            # Contract rollover: the NEW contract of a rollover in progress gets no
            # entry while the old one still has something to close. Read off the
            # book at the round's start, so a close that failed, filled in part,
            # parked (統一 IOC) or waits on a confirmed short read all keep the
            # entry out; a close that filled lets it go next round (force_next).
            if is_entry and txf_root(split_key(symbol)[0]) in hold_roots \
                    and split_key(symbol)[1] != 'spot':
                waiting = hold_roots[txf_root(split_key(symbol)[0])]
                guard.audit('entry_held_rollover', symbol=symbol, signed_diff=sub_diff,
                            waiting_on=waiting)
                logging.warning(f"[reconcile] {symbol} entry {sub_diff:+g} held — contract "
                                f"rollover, {waiting} not closed yet")
                failed = True
                break

            # Kill switch (a full freeze, Wei 10-17), enforced here rather than
            # only in lib/order_*.py: every reconciler goes through this function,
            # including the hand-written place_order_fn of an exchange that has no
            # official lib/order_* module. Deliberately silent on Telegram — a
            # denial every poll is the noise a pause exists to stop.
            halted_leg = halted_at_start or guard.halted()
            if halted_leg:
                guard.audit('order_denied_halt', symbol=symbol, signed_diff=sub_diff,
                            exchange=order.get('exchange'), source='reconcile',
                            intent='entry' if is_entry else 'reduce')
                logging.warning(
                    f"[reconcile] {symbol} {'entry' if is_entry else 'reduce'} {sub_diff:+.2f} "
                    f"denied — state/HALT is set ({guard.halt_info()})"
                )
                failed = True
                break

            if hand_names is not None and (not reduce_only or hand_wait or symbol in hand_names[0]):
                logging.warning(f"[reconcile] {symbol} {'close' if reduce_only else 'entry'} {sub_diff:+g} held — "
                                f"{_HAND_CLOSE_PATH} cannot be read")
                if reduce_only and symbol not in hand_names[0]:
                    _kick_again(ledger_venue, read=False)   # a round soon, not at the next heartbeat
                failed = True
                break
            if symbol in hand_hold:   # an add too: it would hide what the user closed from the next read
                logging.warning(f"[reconcile] {symbol} {'close' if reduce_only else 'entry'} {sub_diff:+g} waits — the user may "
                                f"have closed the bot's position by hand while paused; the account is being read again")
                failed = True
                break
            if no_entry and (not reduce_only or _gate_closes_wait()):
                logging.warning(f"[reconcile] {symbol} {'close' if reduce_only else 'entry'} {sub_diff:+g} held — "
                                f"{_SIGNAL_GATE_PATH} cannot be read")
                if reduce_only:
                    _kick_again(ledger_venue, read=False)   # a round soon, not at the next heartbeat
                failed = True
                break
            if symbol in unclear and not reduce_only:
                logging.warning(f"[reconcile] {symbol} entry {sub_diff:+g} held — a line of the fill log cannot be read and "
                                f"the account holds more than the book: which of it is the bot's is not known")
                _tell_book_unclear(symbol, order.get('exchange') or ledger_venue)
                failed = True
                break

            cap_writeoff = None
            if (reduce_only and ledger is not None
                    and venue_traits.has(venue_of(order.get('exchange') or ledger_venue), 'hand_wired')):
                capped, cap_writeoff = hand_wired_reduce_cap(
                    symbol, sub_diff, a_signed, actual.get(symbol),
                    venue=order.get('exchange') or ledger_venue, book_row=a,
                    parked_close=(parked or {}).get(symbol, 0.0))
                if abs(capped) < 0.5:  # the hand-wired place_order's half-lot gate
                    if cap_writeoff:
                        apply_ledger_writeoff(symbol, cap_writeoff)
                    elif account_short_pending(symbol):
                        logging.warning(f"[reconcile] {symbol} close {sub_diff:+g} lots not sent — "
                                        f"the account holds less than the book; waiting for "
                                        f"a second read to confirm")
                    continue
                if abs(capped) < abs(sub_diff):
                    logging.warning(f"[reconcile] {symbol} close {sub_diff:+g} lots capped to "
                                    f"{capped:+g} — the account holds less than the book")
                    sub_diff = capped

            # self_ledger flip: the close leg just read the account short of
            # the book and that is not confirmed yet (note_account_short), so
            # whether the old side is closed is not known. Opening the new side
            # on top of that guess is how a 0.01 long became a net −0.002 with
            # a book saying −0.012; the next round settles it either way.
            if (is_entry and ledger is not None and len(sub_orders) == 2
                    and account_short_pending(symbol)):
                logging.warning(f"[reconcile] {symbol} entry {sub_diff:+.2f} held back — "
                                f"the close leg's account read is unconfirmed")
                failed = True
                break

            wait_s = None if reduce_only else backoff.hold(order.get('exchange'), symbol,
                                                            1 if sub_diff > 0 else -1)
            if wait_s:
                logging.info(f"[reconcile] {symbol} entry {sub_diff:+.2f} held — rejected for the "
                             f"same reason, next try in {wait_s / 60:.0f} min")
                failed = True
                break

            if not math.isfinite(sub_diff):
                # a size that is not a number is never sent (an inf diff off a broken book went out as
                # a -inf order, reduce_only False — spec reconciler-bad-files §2.1). Log and audit only:
                # an order_errors row without a kind would read as a venue rejection (下單失敗).
                logging.error(f"[reconcile] {symbol} {sub_diff} not sent — the order size is not a number")
                guard.audit('order_size_not_finite', symbol=symbol, signed_diff=str(sub_diff),
                            exchange=order.get('exchange'))
                failed = True
                break

            # A market fill is only in the book once its orders.jsonl line is: a
            # process killed in between would leave the fill out and buy it again
            # after the restart. The marker (the one TWAP / chase write) outlives
            # such a kill, and the next start's reap_dead_inflight HALTs on it.
            if mark_inflight and not marked:
                ok = mark_inflight(f"{symbol}#market", "market", sub_diff)
                if ok is False:
                    guard.audit('sync_marker_unwritable', symbol=symbol, signed_diff=sub_diff,
                                intent='entry' if is_entry else 'reduce')
                if ok is False and is_entry:
                    # no marker = a kill mid-order leaves no trace (reap_dead_inflight): the full
                    # disk that refused it would refuse the park too — no new exposure this round
                    logging.warning(f"[reconcile] {symbol} entry {sub_diff:+.2f} held — the "
                                    f"inflight marker could not be written")
                    failed = True
                    break
                marked = ok is not False
            try:
                placed = _call_place(symbol, sub_diff, asset_spec, reduce_only,
                                     exchange=order.get('exchange'),
                                     contributors=order.get('contributors'))
                # how much filled is not a number: an order of unknown outcome with nothing to look it
                # up by — parked as manual + HALT below, the one way that holds past 啟動下單
                unknown = _fill_qty_unknown(placed)
                if unknown:
                    raise unknown
            except Exception as e:
                names, went = _strategy_names(order.get('contributors')), order_venue(order.get('exchange'), e)
                if _outcome_unknown(e):
                    # not throttled: every parked order is a different order
                    got = park_or_halt(symbol, went, e, sub_diff, reduce_only,
                                       asset_spec, order.get('contributors'))
                    logging.error(f"order outcome unknown {symbol}: {e} — {got}")
                    if got == 'parked':
                        notices.append(('order_unconfirmed', _UNCONFIRMED_TG[_machine_lang()],
                                        {'symbol': symbol, 'strategy': _strategy_phrase(names),
                                         'strategy_en': _strategy_phrase_en(names),
                                         'exchange': went or ''}))
                    else:
                        keep_marker = True
                    failed = True
                    break
                told = _book_rejection(backoff, symbol, order.get('exchange'), e, sub_diff, reduce_only, names,
                                       went=went)
                if told:
                    notices.append(told)
                failed = True
                break

            if placed is False:
                # place_order skipped: qty below exchange minimum, or the leg was
                # handed to / deferred behind an async executor (lib.execute) —
                # either way nothing filled synchronously, nothing to log here
                logging.info(f"[reconcile] {symbol} skipped by place_order — "
                             f"below minimum or async execution in flight")
                continue
            _order_error_notified.pop((symbol, 'reduce' if reduce_only else 'entry'), None)   # it went through: a later failure is news again
            backoff.went_through(order.get('exchange'), symbol, 'reduce' if reduce_only else 'entry')

            # self_ledger: the wiring closed the bot's whole book on this side
            # and says what is left can never be sold (see
            # apply_ledger_writeoff). Honoured only for a leg that takes the
            # book to flat — the one case where flat is also what was asked for.
            writeoff = None
            if (ledger is not None and reduce_only and isinstance(placed, dict)
                    and abs(sub_diff) >= abs(a_signed) - 1e-9):
                writeoff = placed.get('writeoff')
                if not writeoff and a.get('legacy') and placed.get('executed_qty'):
                    # a legacy row has no quantity to check the close against;
                    # its close is where it ends (references/manager.md)
                    writeoff = 'legacy row closed'
            if (cap_writeoff and not writeoff and isinstance(placed, dict)
                    and float(placed.get('executed_qty') or 0) >= abs(sub_diff) - 1e-9):
                writeoff = cap_writeoff
            if (isinstance(placed, dict) and placed.get('writeoff')
                    and not float(placed.get('executed_qty') or 0)):
                # nothing was sent: no fill to log, no "Closed" to announce
                if writeoff:
                    apply_ledger_writeoff(symbol, writeoff)
                continue

            # 進出場價格:order libs return the exchange-confirmed fill — record
            # it per leg (a flip = close leg 出場價 + open leg 進場價). Older
            # place_order_fn returning bare None still logs the leg, just bare.
            leg = {'signed_diff': round(sub_diff, 2), 'reduce_only': reduce_only}
            if isinstance(placed, dict):
                for src, dst in (('avg_price', 'fill_price'),
                                 ('executed_qty', 'executed_qty'),
                                 ('exchange', 'exchange'),
                                 # one-way netting (lib.venue_wiring._netted_room / _netted_exit)
                                 ('netted_qty', 'netted_qty'),
                                 ('netted_exit', 'netted_exit'),
                                 # 群益: the month contract that filled (TX2610) — the order row's
                                 # symbol is the book key (TXF); the pages show 「大台（TX2610）」
                                 ('resolved_symbol', 'resolved_symbol'),
                                 # 統一's 委託書號: names the send a late fill (late_fill_ordernos) belongs to
                                 ('orderno', 'orderno'),
                                 # TW futures: the lots and month contract actually sent — an unfilled
                                 # send's trade-history row shows these, not the whole diff
                                 ('sent_qty', 'sent_qty'), ('sent_symbol', 'sent_symbol')):
                    if placed.get(src) is not None:
                        leg[dst] = placed[src]
                leg.update(_venue_leg_fields(placed))
                if 'fill_price' in leg and _num(leg['fill_price']) is None:
                    # a price that is not a number is no price: the cost stays the amount asked
                    logging.warning(f"[reconcile] {symbol}: fill price {leg.pop('fill_price')!r} is not a "
                                    f"number — booked at the amount sent")
                if not float(placed.get('executed_qty') or 0):
                    # nothing filled: 群益 hands back the alias it sent (TM0000), not a month contract
                    leg.pop('resolved_symbol', None)
                # self_ledger accounting (2026-08-20 audit P0-2): sub_diff is
                # the PRE-rounding request — capital rounds to a whole lot,
                # crypto floors to a qty step — so it can differ from what
                # actually filled. ledger_positions() sums this field directly,
                # so a signed_diff that doesn't match the real fill drifts the
                # ledger by the rounding gap every round, forever (the next
                # round diffs against the already-wrong ledger, so it never
                # self-corrects). Prefer the exchange-confirmed fill — same
                # convention lib.execute._finish() already uses for the async
                # TWAP/chase/custom path; sub_diff stays the fallback only
                # when executed_qty is unavailable (older/hand-wired
                # place_order_fn implementations).
                # Defensive: the order is ALREADY filled at this point — a bad
                # type from a hand-written place_order_fn must degrade to the
                # sub_diff fallback, never raise and drop the whole leg from
                # orders.jsonl (a filled trade the ledger never hears about).
                try:
                    executed_qty = leg.get('executed_qty')
                    if executed_qty is not None:
                        sign = 1.0 if sub_diff >= 0 else -1.0
                        if is_lot_based:
                            # capital/futures_contracts: executed_qty IS lots,
                            # already the unit compute_diff() worked in
                            filled_signed = sign * abs(float(executed_qty))
                        elif leg.get('fill_price'):
                            # crypto: executed_qty is BASE-currency qty — convert to
                            # account-currency notional to match sub_diff's unit
                            filled_signed = sign * abs(float(executed_qty)) * float(leg['fill_price'])
                        elif not float(executed_qty):
                            # sent, nothing filled, no price: the request did not move, and a
                            # replayed leg without signed_qty adds signed_diff to the cost
                            filled_signed = 0.0
                        else:
                            filled_signed = None
                        if filled_signed is not None:
                            leg['signed_diff'] = round(filled_signed, 2)
                except (TypeError, ValueError) as e:
                    logging.warning(f"[reconcile] {symbol}: fill-based signed_diff "
                                    f"unavailable ({e}) — recording the requested "
                                    f"amount instead")
                # The quantity half of the book (see UNIT OF THE BOOK). Only
                # from an exchange-confirmed fill: a place_order that reports
                # none leaves the field out, and ledger_book then treats the
                # row as legacy rather than inventing a quantity for it.
                # A spot fill's coins moved = book_qty (lib.venue_wiring.spot_book_qty:
                # a buy's fee comes out of the coin bought) — executed_qty stays the
                # venue's pre-fee fill for the trade history.
                if ledger is not None:
                    try:
                        moved = placed.get('book_qty') if isinstance(placed, dict) else None
                        if moved is None:
                            moved = leg.get('executed_qty')
                        if moved is not None:
                            leg['signed_qty'] = ((1.0 if sub_diff >= 0 else -1.0)
                                                 * abs(float(moved)))
                    except (TypeError, ValueError):
                        pass
            legs.append(leg)
            if symbol in reduce_ok:   # what filled, for _wait_settle
                wait_fills[symbol] = wait_fills.get(symbol, 0.0) + float(leg.get('signed_diff') or 0)
            if writeoff:
                # the zero row's timestamp is a cutoff: this close must be in
                # the log before it, and a flip's entry leg after it
                _flush_legs()
                apply_ledger_writeoff(symbol, writeoff)
            if (isinstance(placed, dict) and placed.get('executed_qty') is not None
                    and not float(placed['executed_qty'])):
                # sent, nothing filled yet: the row stays (it is the trade history's row A,
                # runtime/portfolio_reporter.pair_unconfirmed_orders) and so does the re-run
                # that claims a late fill, but "Bought TXF 0 lots" is not news
                continue

            # is_lot_based rows (capital/TW futures) are sized in LOTS, not
            # account-currency notional — the $-formatted default badly
            # understates a real index-futures trade (would send "Bought TXF
            # $1.00" for a 1-lot TXF entry). Same flag as compute_diff()'s
            # threshold exemption above.
            # A paper TW stock row is booked in TWD (the strategy's amount currency), not USD.
            unit = ('{amount:g} shares' if asset_type(asset_spec) == 'shares' else
                    '{amount:g} lots' if is_lot_based else
                    '{amount:,.0f} TWD' if _tw_stock(split_key(symbol)[0]) else '${amount:.2f}')
            if reduce_only:
                key     = 'order_close_long'  if sub_diff < 0 else 'order_close_short'
                default = (f'📉 Closed long {{symbol}} {unit}' if sub_diff < 0 else
                           f'📈 Closed short {{symbol}} {unit}')
            else:
                key     = 'order_buy' if sub_diff > 0 else 'order_sell'
                default = (f'📈 Bought {{symbol}} {unit}' if sub_diff > 0 else
                           f'📉 Sold {{symbol}} {unit}')

            # What filled, not what was asked: leg['signed_diff'] is the
            # exchange-confirmed amount when the order lib reported one (a
            # partial close that sold 0.0003 BTC must not announce the 0.0007
            # it asked for), the rounded request otherwise.
            filled = abs(leg['signed_diff'])
            log_dir = 'BUY' if sub_diff > 0 else 'SELL'
            logging.info(f"{log_dir}{'(reduce)' if reduce_only else ''} {symbol} {filled:.2f}")
            notices.append((key, default, {'symbol': symbol, 'amount': filled}))

        _flush_legs()
        if marked and not keep_marker:
            unmark_inflight(f"{symbol}#market")
        elif marked:
            try:  # left for the next start's reap: not a leg in flight in this process any more
                from lib.execute import disown_inflight_marker
                disown_inflight_marker(f"{symbol}#market")
            except ImportError:
                pass
        if logged[0]:
            executed.append(order)

        for key, default, kw in notices:
            _notify(key, default, **kw)

    backoff.finish()
    _wait_settle(wait_fills)
    return executed
