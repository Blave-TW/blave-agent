"""永豐期貨 1-minute bars for the live tick: the 永豐 worker's own login subscribes the TXF series month's
trades (Shioaji Tick, v1) and this module folds them into state/sinopac_bars_TXF_1m.json — the same one-way
snapshot contract as lib/president_quote and lib/capital_quote, read by lib/data._with_broker_tail to extend the
Blave series past its last bar on a 永豐-bound machine. TXF only: MXF / TMF strategies read the TXF series like
their backtests (lib/data aliases them).

No thread of its own: the worker's main loop calls QuoteFeed.step() between requests, so every SDK call
(subscribe, kbars) runs on the thread that already owns the session, after any pending order. The SDK's
tick callback only puts the tick's fields on a bounded queue (no I/O, no print — fds 1/2 are quiet_sdk's
pipes); step() drains it.

Calls on the user's account (spec sinopac-reduce-phase2 §2: never a poll): one subscribe per login, one more
at the month roll; one kbars after each subscribe or gap to fill it; each kind capped per Taipei day in
state/sinopac_quote_calls.json (the worker restarts on every re-login, so a count in memory would reset), the
unsubscribe before a re-subscribe counted too. kbars waits for a pending order request and has a 5 s timeout.
A subscription that brought trades and then went quiet in a trading minute is re-subscribed at once, then on
a growing spacing (6, 15, 30, 60 minutes; a trade resets it); one that never brought a trade (a holiday) is
left alone.

Conversion — lib/twf_feed's convention, and the api's own tw/sinopac/stream_bars.py (same SDK, the source of the
Blave series): a bar is labelled by its END minute; a trade stamped in a session's closing minute (13:45:xx,
05:00:xx, and 13:30:xx on the contract's own settlement day) belongs to the bar that ends there; Shioaji kbars
already label by the END minute (Taipei wall clock, naive ns). The minute in progress when the subscription
starts is not seen from its first trade: it is never built from ticks, the kbars call (made once that minute
has closed) supplies it and everything before it.

The snapshot is `ok` only when its rows have no hole. Not ok: before the window is filled; in a trading minute
with no trade for SILENT_S; while account reads fail or the SDK reports the session down; after a tick was
dropped (queue full). Every such gap — a silence that ends by itself included — closes on the minute trades
are trusted again, and everything from the last minute seen (maybe cut short) up to it comes from kbars; an
answer missing any minute a trade was seen in (an empty answer once the day's traffic is used up) is not a
fill. A gap that cannot be filled (kbars failing or its cap reached) drops every row before it. lib/data
reads only a fresh `ok` snapshot; anything else is the Blave series alone.

Unmeasured on a real account [待驗, test machine first]: whether subscribe / kbars take the contracts v2 base,
the tick's `code` for a month contract, how soon kbars returns a minute that just closed.
"""
import os
import queue
import re
import time
from datetime import datetime, timedelta

from lib import president_contracts as pc, twf_feed

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(WORKSPACE, "state")
CALLS_PATH = os.path.join(STATE, "sinopac_quote_calls.json")
TAIPEI = pc.TAIPEI
ROOT = "TXF"

QUEUE_MAX = 50000
TICK_GRACE_S = 5              # = api stream_bars: a trade stamped in a minute's last second can arrive after it
CLOSE_HOLD_EXTRA_S = 10       # the logout waits CLOSE_GRACE_S + this past the bell
CLOSE_GRACE_S = 20            # = api stream_bars close_grace_seconds: the closing match prints after the bell
HEARTBEAT_S = 15
SILENT_S = 180                # = lib/capital_quote.SILENT_S
KBARS_AFTER_S = 20            # past the end of the subscribe minute before the one kbars call
KBARS_RETRY_S = 120
KBARS_TAIL_SLACK_MIN = 2      # a quiet minute or two at a gap's end is allowed; more is an answer that stops short
KBARS_TIMEOUT_MS = 5000       # = the worker's UPDATE_STATUS_TIMEOUT_S: an order waiting behind it keeps its time
KBARS_MAX_PER_DAY = 10
SUBSCRIBE_MAX_PER_DAY = 12
RESUB_SPACING_S = (360, 900, 1800, 3600)
ROLL_LEAD = timedelta(minutes=30)   # the next month is subscribed at 14:30 on settlement day (its 15:00 open whole)
GAP_SCAN_MAX_MIN = 4 * 24 * 60

BACKFILL = "QUOTE_BACKFILL"
SILENT = "QUOTE_SILENT"
SESSION = "QUOTE_SESSION"
IDLE = "QUOTE_IDLE"
LOGGED_OUT = "logged_out"     # = lib/data._FEED_LOGGED_OUT
NOT_ENABLED = "QUOTE_NOT_ENABLED"   # = lib/data._PRESIDENT_NOT_ENABLED: setup, not an outage
# how a refused subscribe reads when the API key has no quote right [待驗: the SDK's real answer, test machine]
_NOT_ENABLED_RE = re.compile(r"permission|not\s*enabled|權限|未開通|未申請", re.I)


def snapshot_path(root=ROOT):
    return os.path.join(STATE, f"sinopac_bars_{root}_1m.json")


def _minute(t):
    return t.replace(second=0, microsecond=0)


def tick_start(wall, settle_day):
    """Aware Taipei time of a trade → the START minute of the bar it belongs to (stream_bars: the closing
    minute's prints fold into the bar that ends at the bell)."""
    m = _minute(wall)
    hm = (m.hour, m.minute)
    if hm in (twf_feed.DAY_CUT, twf_feed.NIGHT_CUT) or (hm == twf_feed.SETTLE_CUT and m.date() == settle_day):
        return m - timedelta(minutes=1)
    return m


def _closing_start(s, settle_day):
    end = s + timedelta(minutes=1)
    hm = (end.hour, end.minute)
    return hm in (twf_feed.DAY_CUT, twf_feed.NIGHT_CUT) or (hm == twf_feed.SETTLE_CUT and end.date() == settle_day)


def tick_wall(dt):
    """The tick's naive Taipei datetime → aware; None when unreadable."""
    if not isinstance(dt, datetime):
        return None
    return dt.replace(tzinfo=TAIPEI) if dt.tzinfo is None else dt.astimezone(TAIPEI)


def kbars_items(kb):
    """Shioaji KBars (ts = END label, ns of Taipei wall clock, no tz) → (start, o, h, l, c, v) items."""
    out = []
    try:
        cols = [list(kb.ts), list(kb.Open), list(kb.High), list(kb.Low), list(kb.Close), list(kb.Volume)]
    except (AttributeError, TypeError):
        return out
    for ts, o, h, l, c, v in zip(*cols):
        try:
            end = datetime(1970, 1, 1) + timedelta(microseconds=int(ts) // 1000)
        except (TypeError, ValueError, OverflowError):
            continue
        out.append((end.replace(tzinfo=TAIPEI) - timedelta(minutes=1), o, h, l, c, v))
    return out


def trading_between(a, b, settle_day=None):
    """True when a minute in [a, b) is one a trade can print in (twf_feed.trading; holidays unknown). On
    `settle_day` (the old month's, at the roll) the series has nothing from 13:30 to 15:00."""
    t, n = _minute(a), 0
    while t < b and n < GAP_SCAN_MAX_MIN:
        if twf_feed.trading(t) and not (t.date() == settle_day and twf_feed.in_gap(t, settle_day)):
            return True
        t += timedelta(minutes=1)
        n += 1
    return n >= GAP_SCAN_MAX_MIN


class Budget:
    """Per-Taipei-day counts of the account calls this module makes, on disk before each call. A count that
    cannot be written is a call not made."""

    LIMITS = {"kbars": KBARS_MAX_PER_DAY, "subscribe": SUBSCRIBE_MAX_PER_DAY, "unsubscribe": SUBSCRIBE_MAX_PER_DAY}

    def __init__(self, path=None):
        self.path = path or CALLS_PATH
        self.mem = {}             # day → this process's own counts: a file that went bad never lowers them

    def counts(self, now):
        day = now.astimezone(TAIPEI).date().isoformat()
        got = twf_feed.read_json(self.path)
        if got is None and os.path.exists(self.path):
            return dict(self.LIMITS)   # there but unreadable: the day's count is unknown, so no call
        got = got or {}
        disk = {k: int(got.get(k) or 0) for k in self.LIMITS} if got.get("day") == day else dict.fromkeys(self.LIMITS, 0)
        mem = self.mem.get(day, {})
        return {k: max(disk[k], mem.get(k, 0)) for k in self.LIMITS}

    def take(self, kind, now):
        c = self.counts(now)
        if c[kind] >= self.LIMITS[kind]:
            return False
        c[kind] += 1
        self.mem = {now.astimezone(TAIPEI).date().isoformat(): dict(c)}
        try:
            twf_feed.atomic_write(self.path, {"day": now.astimezone(TAIPEI).date().isoformat(), **c}, durable=True)
        except OSError:
            return False
        return True


class QuoteFeed:
    """The subscription and its bars (module doc). `api`: the worker's logged-in Shioaji; `contract(code)`: the
    order-side resolver (lib/sinopac_worker.contract_for); `sj`: the shioaji module; `beat`: the worker's
    heartbeat, called around the blocking kbars call; `busy()`: an order request is waiting (kbars waits for it).
    Never raises out of step()."""

    def __init__(self, api, contract, sj, log=print, sanitize=str, beat=lambda: None, busy=lambda: False,
                 clock=time.time, now=lambda: datetime.now(TAIPEI), budget=None):
        self.api, self.contract, self.sj = api, contract, sj
        self.log, self.sanitize, self.beat, self.busy = log, sanitize, beat, busy
        self.clock, self.now = clock, now
        self.budget = budget or Budget()
        self.q = queue.Queue(QUEUE_MAX)
        self.books = {}           # productid → {start minute: [o, h, l, c, v]} (kbars and ticks)
        self.code = None          # the month contract subscribed
        self.target = None        # its contract object
        self.first_whole = None   # first minute built from ticks; a trade before it is never folded in
        self.newest = None        # latest minute a trade was folded into
        self.valid_from = None    # rows before this are not served (unfilled gap); None = nothing served yet
        self.gap_from = None      # coverage broken from this minute on (silence, session down), not yet closed
        self.repair_from = None   # a gap [repair_from, first_whole) the next kbars call fills
        self.need = set()         # minutes in that gap a trade was seen in: kbars must return every one
        self.kbars_at = None      # clock time of the next kbars try; None = none wanted
        self.last_tick_at = None  # clock time of the last trade taken from the queue
        self.alive = False        # this subscription has brought a trade
        self.subscribed_at = None
        self.resub_n, self.resub_next = 0, 0.0
        self.overflow = None      # wall time a tick was dropped (set by the callback)
        self.down_flag = False    # the SDK said the session went down (set by its callback)
        self.down = False         # account reads failing or the session down: not ok until a good read
        self.unknown_codes = 0
        self.error = None
        self.written_at = 0.0
        self.callbacks_set = False

    # ── the SDK's threads ─────────────────────────────────────────────────
    def on_tick(self, *args):
        """Tick callback: copy the fields, queue them, nothing else."""
        try:
            t = args[-1]
            item = (str(getattr(t, "code", "") or "").upper(), getattr(t, "datetime", None),
                    getattr(t, "close", None), getattr(t, "volume", None), bool(getattr(t, "simtrade", False)))
            self.q.put_nowait(item)
        except queue.Full:
            if self.overflow is None:
                self.overflow = self.now()
        except Exception:  # noqa: BLE001 — never out of the feed thread
            pass

    def on_down(self, *args):
        """Session-down callback: a flag, nothing else."""
        self.down_flag = True

    # ── the worker's thread ───────────────────────────────────────────────
    def session_down(self):
        """Account reads failing, or the SDK's session down: ticks since the last one may be lost."""
        self.down = True
        self._open_gap()

    def session_up(self, now=None):
        """A good account read after session_down: the gap closes here and goes to kbars."""
        if not self.down:
            return
        self.down = False
        now = now or self.now()
        if self.gap_from is not None and self.code is not None:
            self._break(self.gap_from, _minute(now) + timedelta(minutes=1), now, self.clock())

    def closing(self, now=None):
        """True from a session's bell (13:45, 05:00) until its closing bar is handed out (CLOSE_GRACE_S and a
        little): the worker logs out of a window only after it."""
        if self.code is None:
            return False
        now = now or self.now()
        for h, m in (twf_feed.DAY_CUT, twf_feed.NIGHT_CUT):
            bell = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if bell <= now < bell + timedelta(seconds=CLOSE_GRACE_S + CLOSE_HOLD_EXTRA_S):
                return True
        return False

    def close(self):
        """The login ends: one last step, then the snapshot is stamped `paused: logged_out` until the next login's
        feed writes. lib/data reads it as no session outside the trading minutes and as not ok inside them (a next
        window whose login fails is an outage, never "market closed")."""
        self.step()
        snap = self.write(self.now())
        snap["paused"] = LOGGED_OUT
        try:
            twf_feed.atomic_write(snapshot_path(), snap)
        except OSError as e:
            self.log(f"[sinopac_quote] snapshot write failed: {type(e).__name__}")
        return snap

    def _open_gap(self):
        if self.gap_from is None and self.code is not None:
            self.gap_from = self.newest if self.newest is not None else self.first_whole

    def _break(self, broke, fw, now, t, settle_day=None):
        """Ticks are trusted again from minute `fw`; every minute from `broke` on (the last one seen whole or
        not) is dropped from the book and must come from kbars — or, failing that, is not served."""
        self.gap_from = None
        self.first_whole = max(self.first_whole or fw, fw)
        book = self.books.get(self.code, {})
        for s in [s for s in book if s >= broke]:
            del book[s]
            self.need.add(s)
        self.newest = None        # tick continuity restarts at first_whole (a kbars minute is not a tick)
        if self.valid_from is None or trading_between(broke, self.first_whole, settle_day):
            self.repair_from = min(self.repair_from or broke, broke)
            self.kbars_at = self._clock_at(self.first_whole, now, t) + KBARS_AFTER_S

    def _subscribe(self, code, now, t):
        """(Re)subscribe to `code`: the same month after a silence (its gap goes to kbars), the next one at the
        roll (no series minute between them: coverage goes on), the first one (the whole window from kbars)."""
        target = self.contract(code)   # before the count: a contract list not loaded yet costs no call
        if not self.budget.take("subscribe", now):
            if self.code is None:
                self.error = "QUOTE_BUDGET:subscribe"
            return False
        if not self.callbacks_set:
            self.api.set_on_tick_fop_v1_callback(self.on_tick)
            down_cb = getattr(self.api, "set_session_down_callback", None)
            if down_cb is not None:
                down_cb(self.on_down)
            self.callbacks_set = True
        if self.target is not None and self.budget.take("unsubscribe", now):
            try:
                self.api.unsubscribe(self.target, quote_type=self.sj.QuoteType.Tick, version=self.sj.QuoteVersion.v1)
            except Exception as e:  # noqa: BLE001 — re-subscribing either way
                self.log(f"[sinopac_quote] unsubscribe {self.code}: {self.sanitize(e)}")
        self.api.subscribe(target, quote_type=self.sj.QuoteType.Tick, version=self.sj.QuoteVersion.v1)
        same, old_settle = code == self.code, pc.settlement_at(*pc.month_of(self.code)).date() if self.code else None
        fw = _minute(now) + timedelta(minutes=1)
        self._drain(now, keep=False)
        if self.valid_from is None and self.code is None:
            self.code, self.target, self.first_whole = code, target, fw
            self._break(fw - timedelta(days=twf_feed.KEEP_DAYS), fw, now, t)
        elif same:
            broke = self.gap_from if self.gap_from is not None else (self.newest or self.first_whole)
            self.target = target
            self._break(broke, fw, now, t, old_settle)
        else:
            last = self.newest + timedelta(minutes=1) if self.newest is not None else fw
            self.code, self.target, self.first_whole, self.newest, self.gap_from = code, target, fw, None, None
            if trading_between(last, fw, old_settle):
                self.repair_from = min(self.repair_from or last, last)
                self.kbars_at = self._clock_at(fw, now, t) + KBARS_AFTER_S
        self.subscribed_at, self.alive, self.error = t, False, None
        self.log(f"[sinopac_quote] subscribed {code}")
        return True

    @staticmethod
    def _clock_at(wall, now, t):
        return t + (wall - now).total_seconds()

    def _kbars(self, now, t):
        if self.repair_from is None:
            self.kbars_at = None
            return
        if self.busy():
            self.kbars_at = t + 5
            return
        if not self.budget.take("kbars", now):
            self._give_up("kbars budget used")
            return
        # a day earlier: whether a date names the calendar day or the trading day (night session) is unmeasured
        start = (self.repair_from - timedelta(days=1)).date().isoformat()
        end = (now + timedelta(days=1)).date().isoformat()
        self.beat()
        try:
            kb = self.api.kbars(self.target, start=start, end=end, timeout=KBARS_TIMEOUT_MS)
            got = {}
            for start_m, o, h, l, c, v in kbars_items(kb):
                if self.repair_from <= start_m < self.first_whole:
                    got[start_m] = [float(o), float(h), float(l), float(c), int(v or 0)]
            missing = sorted(m for m in self.need if self.repair_from <= m < self.first_whole and m not in got)
            if missing:
                # an empty or short answer (流量 used up returns empty) is not a filled gap
                raise RuntimeError(f"kbars lacks {len(missing)} traded minute(s) from {missing[0]:%m-%d %H:%M}")
            tail = self._last_series_minute(self.repair_from, self.first_whole) if (self.alive or self.need) else None
            if tail is not None and (not got or max(got) < tail - timedelta(minutes=KBARS_TAIL_SLACK_MIN)):
                # trades are flowing, so the market is open: an answer that stops short of the gap's end has
                # not reached the minutes the tail of the series needs
                raise RuntimeError(f"kbars ends before {tail:%m-%d %H:%M}")
        except Exception as e:  # noqa: BLE001
            self.beat()
            self.error = f"QUOTE_KBARS:{self.sanitize(e)}"[:120]
            if self.budget.counts(now)["kbars"] >= KBARS_MAX_PER_DAY:
                self._give_up("kbars failed, budget used")
            else:
                self.kbars_at = t + KBARS_RETRY_S
            return
        self.beat()
        self.books.setdefault(self.code, {}).update(got)
        if self.valid_from is None:
            self.valid_from = self.repair_from
        self.need = set()
        self.repair_from, self.kbars_at, self.error = None, None, None

    def _last_series_minute(self, a, b):
        """The last minute in [a, b) a series trade can print in, or None."""
        m, n = _minute(b) - timedelta(minutes=1), 0
        while m >= a and n < GAP_SCAN_MAX_MIN:
            if self._series_trading(m):
                return m
            m -= timedelta(minutes=1)
            n += 1
        return None

    def _give_up(self, why):
        """A gap that will not be filled: nothing before the subscription's first whole minute is served."""
        self.log(f"[sinopac_quote] {why}: rows before {self.first_whole:%m-%d %H:%M} dropped")
        self.valid_from = self.first_whole
        self.need = set()
        self.repair_from, self.kbars_at, self.error = None, None, None

    def _drain(self, now, keep=True):
        settle = {}
        while True:
            try:
                code, dt, close, vol, sim = self.q.get_nowait()
            except queue.Empty:
                return
            if not keep or sim:
                continue
            if code != self.code and code != str(getattr(self.target, "target_code", "") or "").upper():
                self.unknown_codes += 1
                continue
            wall = tick_wall(dt)
            try:
                px, q = float(close), int(vol)
            except (TypeError, ValueError):
                continue
            if wall is None or px <= 0 or q <= 0:
                continue
            if self.code not in settle:
                settle[self.code] = pc.settlement_at(*pc.month_of(self.code)).date()
            s = tick_start(wall, settle[self.code])
            self.last_tick_at = self.clock()
            if not self.alive:
                self.alive, self.resub_n = True, 0
            if self.down:
                self.down = False   # trades are arriving: the link is up, whatever the account reads say
            if self.gap_from is not None:
                # trades again on the same subscription after a silence: whatever the quiet hid goes to kbars
                self._break(self.gap_from, s + timedelta(minutes=1), now, self.clock())
            if self.gap_from is None and self.newest is not None and s > self.newest + timedelta(minutes=1) \
                    and self._day_session_since(self.newest, wall):
                # TXF trades every day-session minute: a skipped one is ticks lost without a word (a short
                # reconnect replays nothing) — the minute before it on goes to kbars
                self._break(self.newest, s + timedelta(minutes=1), now, self.clock())
            if s < self.first_whole:
                self.need.add(s)
                continue
            b = self.books.setdefault(self.code, {}).get(s)
            if b is None:
                self.books[self.code][s] = [px, px, px, px, q]
            else:
                b[1], b[2], b[3], b[4] = max(b[1], px), min(b[2], px), px, b[4] + q
            if self.newest is None or s > self.newest:
                self.newest = s

    @staticmethod
    def _day_session_since(newest, wall):
        op = twf_feed.session_open(wall)
        return op is not None and (op.hour, op.minute) == twf_feed.DAY_OPEN and newest >= op

    def step(self):
        now, t = self.now(), self.clock()
        try:
            wanted = pc.series_contract(ROOT, now + ROLL_LEAD)
            if self.code != wanted and t >= self.resub_next:
                try:
                    self._subscribe(wanted, now, t)
                except Exception as e:  # noqa: BLE001
                    if _NOT_ENABLED_RE.search(str(e)):
                        # no quote right on this key: the user's rep has to enable it — never retried this login
                        self.error, self.resub_next = NOT_ENABLED, float("inf")
                    else:
                        self.error = f"QUOTE_SUBSCRIBE:{self.sanitize(e)}"[:120]
                        self._space(t)
            if self.code is not None:
                if self.down_flag:
                    self.down_flag = False
                    self.session_down()
                self._drain(now)
                if self.overflow is not None:
                    at, self.overflow = self.overflow, None
                    self._break(_minute(at) - timedelta(minutes=1), _minute(now) + timedelta(minutes=1), now, t)
                if self.kbars_at is not None and t >= self.kbars_at:
                    self._kbars(now, t)
                if self._silent(now, t):
                    self._open_gap()
                    if self.alive and t >= self.resub_next:
                        self._space(t)
                        self._subscribe(self.code, now, t)
        except Exception as e:  # noqa: BLE001 — the account worker this shares a process with must not notice
            self.error = f"QUOTE_ERROR:{self.sanitize(f'{type(e).__name__}: {e}')}"[:120]
        if t - self.written_at >= HEARTBEAT_S:
            self.written_at = t
            self.write(now, t)

    def _space(self, t):
        self.resub_next = t + RESUB_SPACING_S[min(self.resub_n, len(RESUB_SPACING_S) - 1)]
        self.resub_n += 1

    def _series_trading(self, now):
        """twf_feed.trading, less the minutes the subscribed month has no series bar (13:30–15:00 on its own
        settlement day: it stopped trading, the next month is not the series yet)."""
        if not twf_feed.trading(now):
            return False
        if self.code is None:
            return True
        settle = pc.settlement_at(*pc.month_of(self.code)).date()
        return not (now.date() == settle and twf_feed.in_gap(_minute(now), settle))

    def _silent(self, now, t):
        if not self._series_trading(now) or self.subscribed_at is None:
            return False
        op = twf_feed.session_open(now)
        ref = max(self.last_tick_at or 0, self.subscribed_at, t - (now - op).total_seconds() if op else 0)
        return t - ref > SILENT_S

    def rows(self, now):
        out = []
        for pid, book in self.books.items():
            settle_day = pc.settlement_at(*pc.month_of(pid)).date()
            items = []
            for s, b in book.items():
                if self.valid_from is None or s < self.valid_from:
                    continue
                grace = CLOSE_GRACE_S if _closing_start(s, settle_day) else TICK_GRACE_S
                closed = (s < self.first_whole if pid == self.code else True) or \
                    (self.newest is not None and s < self.newest) or \
                    now >= s + timedelta(minutes=1, seconds=grace)
                if closed:
                    items.append((s,) + tuple(b))
            out += twf_feed.cache_rows(items, pid, now, 1)
        return twf_feed.merge_rows([], out, int(now.timestamp()))

    def trim(self, now):
        floor = now - timedelta(days=twf_feed.KEEP_DAYS, hours=1)
        for pid in list(self.books):
            self.books[pid] = {s: b for s, b in self.books[pid].items() if s >= floor}
            if not self.books[pid] and pid != self.code:
                del self.books[pid]

    def state_error(self, now, t):
        if self.error:
            return self.error
        if self.code is None:
            return IDLE
        if self.down:
            return SESSION
        if self.repair_from is not None:
            return BACKFILL
        if self._silent(now, t):
            return SILENT
        return None

    def write(self, now, t=None):
        t = self.clock() if t is None else t
        self.trim(now)
        err = self.state_error(now, t)
        rows = self.rows(now)
        snap = {"root": ROOT, "broker": "sinopac", "productid": self.code, "source": "ticks", "label": "end",
                "written_at": int(time.time()), "ok": err is None, "error": err,
                "earliest": rows[0][0] if rows else None, "latest": rows[-1][0] if rows else None,
                "rows": rows, "conn": "subscribed" if self.code else "idle",
                "valid_from": int(self.valid_from.timestamp()) if self.valid_from else None,
                "last_event_at": int(now.timestamp() - (t - self.last_tick_at)) if self.last_tick_at else None,
                "unknown_codes": self.unknown_codes, "calls_today": self.budget.counts(now)}
        if not twf_feed.in_session(now):
            snap["paused"] = "closed"
        try:
            twf_feed.atomic_write(snapshot_path(), snap)
        except OSError as e:
            self.log(f"[sinopac_quote] snapshot write failed: {type(e).__name__}")
        return snap


def failed(error):
    """The snapshot for a feed that could not start at all: no rows, not ok (lib/data falls back to Blave)."""
    snap = {"root": ROOT, "broker": "sinopac", "productid": None, "source": "ticks", "label": "end",
            "written_at": int(time.time()), "ok": False, "error": str(error)[:120], "earliest": None,
            "latest": None, "rows": [], "conn": "idle"}
    try:
        twf_feed.atomic_write(snapshot_path(), snap)
    except OSError:
        pass
    return snap


def drop():
    """Unbind / rebind: the snapshot goes with the login (the call counts stay: they are the account's day)."""
    try:
        os.remove(snapshot_path())
    except OSError:
        pass
