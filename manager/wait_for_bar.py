"""
Polls every minute (via cron) for the newly-closed bar a strategy needs, and
only runs the strategy once the data has actually landed.

Why: a plain hourly (or any-interval) cron fires at the bar boundary itself,
but the exchange/Blave API doesn't always have that bar ready that instant —
a fixed "run 5 minutes late" buffer either wastes minutes on fast days or
isn't enough on slow ones. This checks freshness directly instead of guessing
a fixed delay, and stays quiet once the bar for this cycle is processed.

Type A and Type C only. Type B strategies have no INTERVAL/fetch_data
contract to poll — they keep the old fixed-cadence cron straight to
run_strategy.sh (Linux) / strategy.py (Windows), see references/deployment.md.

Cron (replaces the old "N * * * *  bash manager/run_strategy.sh <name>"):
  * * * * * cd $BLAVE_AGENT_HOME/workspace && python3 manager/wait_for_bar.py <name>

Cross-platform by design (Capital/群益 strategies only run on Windows, which
has no bash): the actual strategy subprocess is launched with sys.executable
(whatever interpreter is running this script) directly against strategy.py —
this file does NOT shell out to manager/run_strategy.sh, since that script is
bash-only. It reimplements the same crash-safety contract in Python instead
(capture output, log + Telegram-alert on non-zero exit via
manager/alert_failure.alert(), touch the heartbeat on success) so both
platforms get identical protection.

State: state/bar_wait/<name>.json
  last_processed_bar : ISO timestamp of the bar this strategy already ran on
                        (fast-path exit — no fetch, no log — once this matches
                        the currently-expected bar)
  pending_since       : ISO timestamp of the first poll that found the
                         CURRENTLY-expected bucket not yet ready (reset once
                         it lands; restarted when the data moves but is still
                         short of it — see the not-ready path in _tick)
  last_seen_bar       : ISO timestamp of the latest bar actually observed in
                         fetch_data() on the last check, whether or not it
                         was enough to be "ready" (Type C: the straggler
                         symbol's last_valid_index — see _check_freshness).
                         Used to tell "still landing" apart from "market's
                         closed / data genuinely stuck" — see Market-closed
                         handling below.
  stall_alert_at      : epoch seconds of the last stale-data alert actually
                         sent for the CURRENT episode (None = never alerted
                         this episode yet). This one field is the sole "have
                         we already alerted" sentinel — it also drives the
                         poll throttle below and the STALL_REALERT_SECONDS
                         repeat cadence. Deliberately NOT derived by comparing
                         last_seen_bar against some other stored value: an
                         earlier version compared two independently-nullable
                         fields for equality, which silently NEVER alerted at
                         all for a symbol that had zero data ever (None ==
                         None reads as "already handled") and, separately,
                         could get stuck permanently un-repeating after a
                         state-file upgrade left the two fields already
                         equal. A single monotonic timestamp has neither
                         failure mode.
  last_attempt_failed_at : epoch seconds of the last failed run attempt (a
                            crashed run OR fetch_data() itself raising —
                            e.g. txf_composite_60m's deliberate fail-loud
                            RuntimeError on degraded dividend data), used to
                            back off retries instead of re-running (and
                            re-crashing) every single minute
  feed_wait_source / feed_wait_since / feed_wait_seen_at : an align_feed wait — the feed, the
                         due time (ISO, naive UTC) of the first row it refused for, and when the
                         latest poll that met it began. pending_since stays on feed_wait_since while
                         refusals of the same feed follow each other without a pause past
                         FEED_WAIT_POLL_BREAK (GAP_POLL_BREAK once alerted): a feed that stays out
                         alerts 15 minutes after its first missing row, though each new bar's row is
                         due later. Any other outcome (a run, a failure, a non-feed wait, a quiet
                         close) or such a pause ends it (_feed_wait_continues, _end_feed_wait)
  feed_wait_alert_at  : epoch seconds of that wait's bar_stale (the bars keep moving and clear
                         stall_alert_at, so this dedups it; repeats after STALL_REALERT_SECONDS)
  wrapper_error_alerted_at : epoch seconds of the last time THIS script (not
                              the strategy) alerted on its own uncaught error
  computed_fp / computed_bar : fingerprint of the data a run last computed on (every
                         member's own newest bar) and the newest of those bars
  computed_at / computed_behind : epoch seconds that run finished, and True when it was a prime
                         (the expected bar not in — or a TAIFEX index-futures bar across the session
                         break whose data stops far short of its close, _tw_data_behind; a ready run
                         sets it False). computed_end: a prime's newest TXF bar END (lib.data._tw_bars_end_at),
                         the real date of its data when the strategy resamples finer bars (60m → 4h) lib/portfolio dates
                         the state.json a prime wrote by computed_bar's close instead of its mtime
                         (_stale_target_age): a prime on a feed hours behind (FinMind's 17:00
                         backfill) is an old target
  prime_tried_fp      : fingerprint of the last prime attempt, success or failure — the
                         same data is primed at most once
  tw_bar_map          : TWSE stock daily strategies only: [calendar bar, trading day it maps to,
                         epoch checked] for the last closed day found on the holiday table
                         (_tw_skip_holidays); re-checked every TW_BAR_MAP_RECHECK_SECONDS
  tw_fut_holiday      : TAIFEX and TWSE intraday strategies only: {date: [on the holiday table, asked at]},
                         the last 25 days, each answer reused 6 hours (_tw_fut_holiday_memo)
  tw_fut_night_bar    : stock futures (sized in lots) only: the newest 17:25–05:00 night-session bar
                         this strategy observed; its night session counts as trading for
                         TW_FUT_NIGHT_KEEP_DAYS after it (_tw_fut_lots_night)
  not_waited / dead_noticed : Type C members readiness does not wait for (lib.bar_ready.dead_members),
                         and those of them already notified as long dead (_note_dead)
  lag_since / lag_seen_at : INTERVAL up to 15m only: the start of the poll that first saw data past
                         the last computed bar (or any data, never computed) while the expected bar
                         was still not in, and the end of the latest poll that still did. Cleared
                         when the bar lands, a prime computes, or a quiet close; restarted after a
                         gap in polling
  lag_alert_at        : epoch seconds of the last lag alert (_alert_lag). At most one a day, kept
                         across recoveries on purpose; never touches stall_alert_at or the throttle
  data_missing_at     : epoch seconds of the latest poll that found the expected bar STALE_TIMEOUT_MINUTES
                         late (_on_calendar strategies only). lib/portfolio reads it beside
                         last_attempt_failed_at: a bar that never comes holds the target like a failed
                         run does (target_stale). Separate field: last_attempt_failed_at backs polling off
  gap_since / gap_seen_at / gap_alert_at : _track_gap — the start of the first and the end of the
                         latest poll (in scope) that found no new bar or fetch_data raising, and when data_gap_exposed went
                         out for this gap. Cleared once the bar is in; a quiet close clears gap_since
                         only; a gap in polling (asleep, off) restarts gap_since
  throttle_cell       : the latest stall-throttle minute (:00 / :05 of a quarter, _poll_cell) at or
                         before the last poll that took the lock. A throttled tick polls each such
                         minute at most once (module docstring › Scheduled time)

Priming (Wei: a signal is always computed on the newest data there is): while the expected bar
is not in, a strategy whose data moved since it last computed — any member's newest closed bar
(Type A: the series'; Type C: each column's own) differs from the last run's — runs at once on
that data: new pick or long-running, state.json or not, stalled or not. Lagging Type C columns
go in with their own last bar. Same lock and launcher as a normal run (strategy.py, no
expected-bar gate). last_processed_bar is not touched and the expected bar always runs when it
lands, so a member that was primed around is computed again with its own new bar. Grace: no
prime until the furthest-behind member's next bar is PRIME_GRACE_SECONDS overdue (one bar
behind: the expected bar's close + grace) and no member is still inside its own grace — a
member a minute late is waited for and the bar is computed once, on complete data; a member
stuck for days does not let the others in batch by batch. A column that never had any data blocks priming. Not primed: no data, an unpublished
align_feed row (the live run would refuse it), a TAIFEX contract strategy outside its session
(_tw_futures_closed — weekends, the gap between sessions and closed days on the holiday table;
a typhoon closure is known only once Blave adds it — that evening or the next morning — and a
night session before a holiday is not known, and a prime there is computed once, its
orders then refused every reconcile round until the open). A failed prime backs off like any
failed run and is not retried on the same data.

Market-closed handling: a fixed-interval instrument like TXF doesn't trade
nights/weekends, but `_expected_closed_bar_open` doesn't know a trading
calendar — it just floors wall-clock time, so `expected` keeps advancing
hourly straight through a ~55h weekend close with no new bar ever landing.
Without special-casing this, that reads as an ordinary "still waiting" and
would re-alert once per NEW bucket forever (~55 alerts across one weekend).
Fixed by keying the poll throttle and the alert dedup to `last_seen_bar`
(whether the underlying DATA has moved) instead of to `expected` (whether
wall-clock time has moved): once alerted for a given `last_seen_bar`, further
checks throttle down to once every STALL_POLL_MINUTES instead of every
minute — and resume at full speed the moment the data moves. This needs no
trading-calendar knowledge; it reacts to observed data behavior only.

TAIFEX intraday strategies (_tw_futures_kind, INTERVAL under 1d) do use the calendar for alerting:
while the expected bar is one Blave never publishes (_tw_fut_bar_exists: off-session, weekend,
holiday table) and every bar before it that does exist is in, nothing is late — no bar_stale,
pending_since is cleared (the next real bar is timed from its own close), and polling runs at the
stall throttle's minutes instead of every minute. Without this every session close alerted once
15 minutes later (07:15 and 15:15 Taipei for a 1h TXF strategy) and again daily over weekends.
A bar that does exist and is missing (13:44 never came, the night's 05:00 never came) alerts as
before. A bar observed where the model says none exists (the table is wrong, a stock future's
night session nobody told us about) turns the quiet off for that tick — see _tw_fut_quiet.
On the monthly settlement day (_tw_fut_settlement) Blave's continuous series is the expiring
contract all day, so the day session ends at 13:30 and 13:31–13:45 bars never come; the next
month still trades to 13:45, so a seen bar not yet computed keeps polling until then.
TWSE/TPEx intraday strategies (_tw_stock_minute: fetch_twstock_ohlcv, INTERVAL under 1d) get the
same quiet on the stock session (_tw_stock_bar_exists: 09:00–13:30, weekdays off the holiday
table): a 1m 2330 strategy alerted at 13:47 (29026, 10-27) — the 13:30 closing-auction bar
landed, the clock moved on to bars that never come.

TAIFEX daily strategies (_tw_futures_kind, INTERVAL 1d) too, on when the bar is served rather than
on whether it exists: trading day D's bar is labelled D 00:00 Taipei (16:00Z the day before), the
UTC floor asks for it from 08:00 D, and the api holds it back until D 13:46 (see
_tw_fut_daily_quiet). Without this every trading day alerted at 08:15. Only the word is dropped:
the state, the polling and so the tick a bar is computed on stay what they were with the alert
(the one at 08:15 still sets stall_alert_at and throttles until the data moves). A bar still
missing at 16:00 alerts at 16:15, not 24 hours after the silent one. The desktop's key-free bars
(lib.data._TAIFEX_OPEN_DATA_LAG) arrive the next morning: due D+1 07:50, alerting at 08:05. The UTC
floor asks for the next day's bar from 08:00, so for them it does not decide: the bar expected is the
newest trading day's that is due, and one not computed on yet runs on the poll that first sees it — a
computer opened at 08:30, a bar landing at 08:20 (_tw_free_daily_ready). last_processed_bar is then
that bar's own label.

TWSE/TPEx stock daily strategies (only fetch_twstock_price* prices, _tw_stock_daily) do use the calendar:
their bars exist on trading days only, so the expected bar is the latest weekday not on the
holiday table (TWSE's annual schedule plus the ad-hoc closures Blave adds after the fact).
Otherwise every Sunday, Monday morning and day after a holiday waited on a
bar that never comes, alerted, and ran Monday's bar twice (once for "Sunday", once for itself).

Repeat alerting during a stall: the FIRST alert for a given `last_seen_bar`
fires at STALE_TIMEOUT_MINUTES; after that, as long as it's still the SAME
`last_seen_bar` (no progress at all), a repeat fires every
STALL_REALERT_SECONDS instead of never again — a feed stuck for good would
otherwise get exactly one alert, then silence. The straggler's identity (Type C:
which column; Type A: n/a) is named in the alert text so it is actionable.

Cost note: the freshness check is NOT free — it calls the strategy's real
fetch_data(), the same call the actual run makes (multiple HTTP/cache-backed
sources for a strategy like txf_composite_60m). While a bar is pending and
not yet in a detected stall this runs once a minute; see Market-closed
handling above for what happens once one is detected.

Type A strategies (fetch_data → single DataFrame): ready when its last row's
timestamp reaches the expected bar.
Type C strategies (fetch_data → (close_df, open_df[, ...])): ready when
every column in close_df that is still trading has a valid (non-NaN)
observation at/after the expected bar — wait for the whole universe, not just
the first symbol to update. Not waited for (lib.bar_ready.dead_members): a
Taiwan stock the CDN manifest says did not trade on its last day, and any
member more than DEAD_AFTER_BARS bars / 30 days behind the newest member
(delisted, halted indefinitely) — only ever a minority: when half the universe
or more looks dead, its shared source stopped and the strategy waits as before. Waiting on those held last_processed_bar
empty forever: every signal then came from a prime, which is tried once per
data, so one failed prime lost that day's rebalance, and bar_stale re-fired
daily. A long-dead member is notified once (_note_dead) so it can be taken
out of UNIVERSE. A column that never had any data still blocks.

Timeout: if the bar hasn't landed within STALE_TIMEOUT_MINUTES of when this
script first noticed it pending, send one Telegram alert (not a repeat every
minute) and keep polling — never give up silently. Data that moves forward but is
still short of the bar starts that count again from the poll that saw it move
(an align_feed wait keeps counting from the row's due time). The run itself fetches again and can
see a newer bar than the check did, whose align_feed row is not in yet (e.g. a 1m TXF bar
published inside its bid/ask row's 30 s): lib/runner reports that FeedNotPublished through
FEED_WAIT_ENV and it is the same align_feed wait — no strategy_failed, no backoff, retried on the
next tick.

Lag (INTERVAL up to 15m): a feed that keeps moving but stays one bar short restarts that count
every minute, so the timeout above never fires — a 1m bar always landing after the :35 retry
computes nothing all session (priming stays inside its grace). _track_lag times from the first
poll whose data passed the last computed bar instead, and alerts once STALE_TIMEOUT_MINUTES
pass without a run or a prime moving it (_alert_lag, same bar_stale event). A strategy never
computed yet (just deployed: the runtime deletes its state) counts from its first data. Not
while a stall alert stands (that one already said it), not on a quiet TAIFEX/TWSE close, and a
gap in polling longer than STALE_TIMEOUT_MINUTES (machine off) restarts the count.

Scheduled time: the runtime's tick gate can hold a tick up to 300 s behind shorter-INTERVAL ones
and does not queue a name again while it waits or runs, so one launch can stand for several
minutes. The runtime hands over the earliest of them (BLAVE_TICK_SLOT, epoch seconds; _slot_time).
The stall throttle polls when one of its minutes falls between that and now, once per throttle
minute (throttle_cell): a tick due at :14 that launches at :16:01 is the :15 poll. The poll-gap
clocks (_track_gap, _track_lag) time from it too, so the queueing is not counted as not polling.
Everything else (the expected bar, pending_since, the stale alert) keeps the real start. No slot
(cron, an older runtime, gate off) = the real start, which reduces to the old rule: the tick's own
minute must be a throttle minute.

Concurrency: a stale-safe lock file (state/bar_wait/<name>.lock) guards the
fetch+run section so an overrunning previous tick's subprocess can't overlap
with the next minute's — see _acquire_lock.
"""
import ast
import contextlib
import importlib.util
import json
import logging
import os
import re
import signal
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    from lib.winreplace import load_json  # noqa: E402
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)


# ── Fallback copy of lib/bar_ready ───────────────────────────────────────────
# The readiness and priming rule lives in lib/bar_ready (lib/runner's Type C preview asks it too).
# update_workspace writes file by file, so a workspace can hold this manager beside a lib that
# has no bar_ready yet; without a copy here every Type A/C tick would die at import, before
# main() could alert. Used only then. tests/check_bar_ready_fallback.py keeps both copies giving
# the same answers — change them together.
_FB_PRIME_GRACE_SECONDS = 300
_FB_DEAD_AFTER_BARS = 20
_FB_DEAD_AFTER_FLOOR = timedelta(days=30)
_FB_INTERVAL_RE = re.compile(r"^(\d+)(min|m|h|d|w)$")
_FB_UNIT_TO_KW = {"min": "minutes", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def _fb_interval_to_timedelta(interval):
    m = _FB_INTERVAL_RE.match(interval)
    if not m:
        raise ValueError(f"unrecognized INTERVAL format: {interval!r}")
    n, unit = int(m.group(1)), m.group(2)
    return timedelta(**{_FB_UNIT_TO_KW[unit]: n})


def _fb_expected_closed_bar_open(interval, now):
    td = _fb_interval_to_timedelta(interval)
    epoch = datetime(1970, 1, 1)
    floored = epoch + ((now - epoch) // td) * td
    return floored - td


def _fb_naive_utc(ts):
    import pandas as pd
    ts = pd.Timestamp(ts)
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC").tz_localize(None)
    return ts.to_pydatetime()


def _fb_dead_members(latest, inactive=(), td=None, expected=None):
    anchor = max(latest.values())
    if expected is not None:
        anchor = min(anchor, expected)
    limit = max(_FB_DEAD_AFTER_FLOOR, _FB_DEAD_AFTER_BARS * td) if td else _FB_DEAD_AFTER_FLOOR
    dead = sorted(k for k, v in latest.items() if v < anchor and (k in inactive or anchor - v > limit))
    return dead if 2 * len(dead) < len(latest) else []


def _fb_judge(data, expected, inactive=(), td=None):
    if isinstance(data, tuple):
        close_df = data[0]
        if close_df.empty:
            return None, False, None, None
        last_valid = close_df.apply(lambda col: col.last_valid_index())
        if last_valid.isna().any():
            return None, False, last_valid[last_valid.isna()].index[0], None
        latest = {str(k): _fb_naive_utc(v) for k, v in last_valid.items()}
        dead = set(_fb_dead_members(latest, inactive, td, expected))
        live = {k: v for k, v in latest.items() if k not in dead}
        straggler_symbol = min(live, key=live.get)
        return live[straggler_symbol], all(v >= expected for v in live.values()), straggler_symbol, latest
    if data.empty:
        return None, False, None, None
    last_ts = _fb_naive_utc(data.index[-1])
    return last_ts, last_ts >= expected, None, {"": last_ts}


def _fb_member_in_grace(latest, expected, now, td):
    grace = timedelta(seconds=_FB_PRIME_GRACE_SECONDS)
    return any(m < expected and now < m + 2 * td + grace for m in latest.values())


try:
    from lib.bar_ready import (PRIME_GRACE_SECONDS, dead_members as _dead_members,  # noqa: E402
                               expected_closed_bar_open as _expected_closed_bar_open,
                               interval_to_timedelta as _interval_to_timedelta, judge as _judge,
                               member_in_grace, naive_utc as _naive_utc)
except ImportError:   # half-updated workspace: lib without bar_ready (or an older one)
    PRIME_GRACE_SECONDS = _FB_PRIME_GRACE_SECONDS
    _expected_closed_bar_open, _interval_to_timedelta = _fb_expected_closed_bar_open, _fb_interval_to_timedelta
    _judge, member_in_grace, _naive_utc = _fb_judge, _fb_member_in_grace, _fb_naive_utc
    _dead_members = _fb_dead_members

STALE_TIMEOUT_MINUTES = 15
STALL_POLL_MINUTES = 15            # once a stall is confirmed (alerted, data still hasn't moved),
                                    # only re-check this often instead of every minute
STALL_REALERT_SECONDS = 24 * 3600  # repeat the stale-data alert at most this often while the
                                    # SAME last_seen_bar persists — without this, a permanently
                                    # stuck symbol (delisted) gets exactly one alert ever, then
                                    # silence, even though the strategy never runs again
TW_BAR_MAP_RECHECK_SECONDS = 3600  # a kept tw_bar_map is re-asked this often: an ad-hoc closure
                                    # withdrawn from the table must not stay skipped. Withdrawals
                                    # only happen at the api's 17:55 / 21:40 / 07:10 runs, and each
                                    # ask is an authenticated api call — hourly, not every minute
STATE_DIR = "state/bar_wait"
RUN_TIMEOUT_SECONDS = 1200         # kill a strategy subprocess that hangs (e.g. a stuck order API call).
                                    # A whole-market Type C run (~1,700 TW stocks) took 6 min on an M-series
                                    # Mac; at 600 a slower box was killed every attempt and never computed.
TICK_BUDGET_SECONDS = 1800         # = runtime command_listener.SCHEDULER_TICK_TIMEOUT_SECONDS: the scheduler
                                    # SIGKILLs this whole process past it (no finally, no state write, the
                                    # strategy child orphaned), so the run gets what the probe left of it
TICK_MARGIN_SECONDS = 60           # time kept back for this process to record the run and exit
_STARTED = time.monotonic()
# The lock also has to outlive _check_freshness, which is NOT subprocess-timeout-bounded —
# it runs fetch_data() in-process and can legitimately take several minutes across multiple
# retried HTTP sources (e.g. txf_composite_60m pulls 60m/1d/TAIEX/dividend series). Generous
# on purpose: the lock's job is cleaning up a genuinely-dead process, not a tight SLA — being
# too short risks two ticks racing on the same bucket, which too-long doesn't. This age is
# only the fallback: a lock whose recorded pid is gone is taken over at once (_acquire_lock),
# so a listener restart that kills a mid-flight tick doesn't silence the next 30 ticks.
LOCK_STALE_SECONDS = 1800
TAKEOVER_STALE_SECONDS = 60     # a takeover holds its marker for milliseconds
RETRY_BACKOFF_SECONDS = 300        # after a failed run OR a fetch_data() error, don't re-attempt every single minute
TICK_SLOT_ENV = "BLAVE_TICK_SLOT"  # = runtime command_listener.TICK_SLOT_ENV
# A slot is at most: one cycle skipped while the previous tick still ran (boot included), that
# tick's remaining run, then MAX_WAIT_SECONDS (300) in the queue. Older reads as not ours: a tick
# queued when a laptop lid closed wakes up holding its pre-sleep slot (the gate's clock is
# monotonic), and counting the sleep as polling would page on the first failed wake.
TICK_SLOT_MAX_LAG = timedelta(minutes=10)
WRAPPER_ERROR_COOLDOWN_SECONDS = 6 * 3600         # this script's own crashes, not the strategy's


def _load_strategy_module(name):
    path = f"strategies/{name}/strategy.py"
    if not os.path.isfile(path):
        raise FileNotFoundError(f"{path} not found")
    spec = importlib.util.spec_from_file_location(f"strategy_wait_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_alert_failure_mod = None


def _alert_failure():
    """Loads manager/alert_failure.py by file path, NOT `from manager.alert_failure
    import alert` — measured on a real deployment: when this script is invoked the
    documented way (`python3 manager/wait_for_bar.py <name>`, cwd = workspace root),
    Python auto-prepends the SCRIPT'S OWN DIRECTORY (manager/) to sys.path. Since
    manager/manager.py also exists (the Manager & Reconciler CLI), `import manager`
    resolves to that single file instead of the manager/ package directory at the
    workspace root — an `ImportError` masquerading as "wait_for_bar.py itself is
    broken" while it's actually just failing to report a DIFFERENT failure. Loading
    by path sidesteps sys.path resolution entirely, same pattern as
    _load_strategy_module above and lib/allocator.py's load()."""
    global _alert_failure_mod
    if _alert_failure_mod is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alert_failure.py")
        spec = importlib.util.spec_from_file_location("wait_for_bar_alert_failure", path)
        _alert_failure_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_alert_failure_mod)
    return _alert_failure_mod


def _default_state():
    return {
        "last_processed_bar": None,
        "pending_since": None,
        "last_seen_bar": None,
        "stall_alert_at": None,
        "last_attempt_failed_at": None,
        "feed_wait_source": None,
        "feed_wait_since": None,
        "feed_wait_seen_at": None,
        "feed_wait_alert_at": None,
        "wrapper_error_alerted_at": None,
        "computed_fp": None,
        "computed_bar": None,
        "computed_at": None,
        "computed_behind": None,
        "computed_end": None,
        "prime_tried_fp": None,
        "not_waited": [],
        "dead_noticed": [],
        "lag_since": None,
        "lag_seen_at": None,
        "lag_alert_at": None,
        "data_missing_at": None,
        "gap_since": None,
        "gap_seen_at": None,
        "gap_alert_at": None,
        "throttle_cell": None,
    }


def _load_state(name):
    path = f"{STATE_DIR}/{name}.json"
    if os.path.exists(path):
        try:
            return {**_default_state(), **load_json(path)}
        except Exception as e:
            print(f"[wait_for_bar] {name}: state file corrupt ({e}), resetting")
    return _default_state()


def _save_state(name, state):
    try:
        from lib.winreplace import atomic_replace
    except ImportError:  # half-updated workspace: plain replace
        atomic_replace = os.replace
    os.makedirs(STATE_DIR, exist_ok=True)
    path = f"{STATE_DIR}/{name}.json"
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    atomic_replace(tmp, path)


def _pid_alive(pid):
    """False only when the pid is known to be gone; any doubt (no permission to probe,
    pid recycled by something else) counts as alive and leaves the age fallback in charge.
    Windows: os.kill(pid, 0) is TerminateProcess there (runtime/turn_slots.py), so probe with
    OpenProcess + a zero wait like runtime/local_daemon._wait_pid_nt."""
    if os.name == "nt":
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not h:
            return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER: no such pid
        try:
            return k.WaitForSingleObject(h, 0) != 0  # only WAIT_OBJECT_0 = exited; FAILED/ABANDONED = doubt
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _lock_pids(lock_path):
    """Line 1 = the wait_for_bar.py holder, line 2 (if any) = its strategy.py child."""
    try:
        with open(lock_path) as f:
            return [int(x) for x in f.read().split()]
    except (OSError, ValueError):
        return []


def _lock_holder_dead(lock_path):
    """Dead only when EVERY recorded pid is gone. A SIGKILLed/OOM-killed holder leaves its
    strategy.py child running as an orphan (up to RUN_TIMEOUT_SECONDS); taking over while it
    still runs would start a second strategy.py for the same bar."""
    pids = _lock_pids(lock_path)
    if not pids:
        return False  # no pid recorded — only the age fallback can decide
    return all(pid > 0 and pid != os.getpid() and not _pid_alive(pid) for pid in pids)


def _lock_note_child(name, pid):
    try:
        with open(f"{STATE_DIR}/{name}.lock", "a") as f:
            f.write(f"\n{pid}")
    except OSError:
        pass


def _lock_stale(path, max_age):
    try:
        age = time.time() - os.path.getmtime(path)
    except OSError:
        age = 0
    return age > max_age or _lock_holder_dead(path)


def _acquire_lock(name, _retried=False):
    """Atomic-create lock file, cross-platform (no fcntl/msvcrt — those differ
    by OS). A lock whose recorded holder pid is gone, or that is older than
    LOCK_STALE_SECONDS, is assumed abandoned by a crashed/killed process and
    is taken over once (_take_over), then retried."""
    os.makedirs(STATE_DIR, exist_ok=True)
    lock_path = f"{STATE_DIR}/{name}.lock"
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return lock_path
    except FileExistsError:
        if _retried:
            return None
        judged = _lock_pids(lock_path)  # before the verdict: what _take_over re-checks against
        if _lock_stale(lock_path, LOCK_STALE_SECONDS):
            return _take_over(name, lock_path, judged)
        return None  # another run is genuinely still in flight — skip this tick


def _take_over(name, lock_path, judged):
    """Several ticks can judge the same lock dead at once. Moving or deleting it unguarded lets a
    slower one remove the lock a faster one has just re-created (both then run strategy.py for the
    same bar). So takeovers are serialized by an O_EXCL marker, and under it the lock is removed
    only if it still holds the pids that were judged dead and is still stale; the live holder's
    lock is never touched, so lock_path is never missing while someone holds it."""
    marker = lock_path + ".takeover"
    try:
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        # a taker killed between create and remove would block every later takeover
        if _lock_stale(marker, TAKEOVER_STALE_SECONDS):
            try:
                os.remove(marker)
            except OSError:
                pass
        return None
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        if _lock_pids(lock_path) != judged or not _lock_stale(lock_path, LOCK_STALE_SECONDS):
            return None
        try:
            os.remove(lock_path)
        except OSError:
            return None
        return _acquire_lock(name, _retried=True)
    finally:
        try:
            os.remove(marker)
        except OSError:
            pass


def _release_lock(lock_path):
    pids = _lock_pids(lock_path)
    if pids and pids[0] != os.getpid():
        return  # taken over while we were (wrongly) judged dead — the lock is theirs now
    try:
        os.remove(lock_path)
    except OSError:
        pass


class _FeedWait(str):
    """Straggler marker for "bars landed, an align_feed row has not been published"."""
    def __new__(cls, exc):
        obj = super().__new__(cls, str(getattr(exc, "source", "feed")))
        obj.due_at = exc.due_at
        obj.need, obj.last_bar = getattr(exc, "need", None), getattr(exc, "last_bar", None)
        return obj


FEED_WAIT_ENV = "BLAVE_FEED_WAIT_FILE"   # = lib/runner FEED_WAIT_ENV


FEED_WAIT_MTIME_SLACK_S = 2   # coarse file timestamps (FAT: 2 s)


def _read_feed_wait(path, started):
    """The _FeedWait a run's lib/runner _note_feed_wait left at `path`, or None. Only a file
    written since `started` (epoch, the run's launch) counts: one an earlier run left behind,
    because removing it failed (a Windows lock), must not pass a real failure off as a wait."""
    try:
        if os.path.getmtime(path) < started - FEED_WAIT_MTIME_SLACK_S:
            return None
        raw = load_json(path, encoding="utf-8")
        fields = {k: raw[k] for k in ("source", "need", "due_at", "last_bar")}
        fields["due_at"], fields["last_bar"] = _naive_utc(fields["due_at"]), _naive_utc(fields["last_bar"])
        refused = _FeedWait(SimpleNamespace(**fields))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)
    return refused


def _is_feed_wait(exc):
    try:
        from lib.data import FeedNotPublished
    except ImportError:
        return False
    return isinstance(exc, FeedNotPublished)


def _check_freshness(mod, expected):
    """Calls the strategy's own fetch_data() and returns (observed_ts, ready, straggler, latest):
      observed_ts : the latest bar timestamp actually seen (None if there's
                    no data at all yet) — Type C uses the STRAGGLER symbol's
                    last_valid_index, i.e. whichever symbol is furthest
                    behind, since that's what determines whether the universe
                    made any forward progress at all.
      ready       : True if that's enough to run — Type A: observed_ts is
                    at/after `expected`. Type C: every column still trading has a
                    valid observation at/after `expected` (lib.bar_ready.dead_members
                    are not waited for: a Taiwan stock the CDN manifest says did not
                    trade on its last day, any member far behind the newest one).
      straggler   : Type A: always None (no per-symbol concept). Type C: the
                    column still trading that is furthest behind — named so an alert
                    can point at the actual symbol to investigate.

      latest      : {member: its newest bar} — Type C every column, Type A {"": observed_ts};
                    None without data. Priming's fingerprint (_fingerprint).

    Raises whatever fetch_data() raises (network errors, or a strategy's own
    deliberate fail-loud guard like txf_composite_60m's degraded-dividend
    check) — the caller is responsible for treating that as a failed attempt,
    not a "not ready yet".
    """
    global _dead
    env = _platform_env()
    hdrs = {"api-key": env.get("blave_api_key", ""), "secret-key": env.get("blave_secret_key", "")}

    # Same closed-bars-only scope as the runner's tick: a forming crypto bar must not count
    # as the expected bar having landed.
    try:
        from lib.data import closed_bars_only
    except ImportError:
        from contextlib import nullcontext as closed_bars_only
    try:  # this probe IS a live tick's fetch: align_feed raises on an unpublished row
        from lib.data import live_feeds
    except ImportError:
        from contextlib import nullcontext as live_feeds
    try:  # and the US-stock gate reads which strategy is fetching
        from lib.data import us_live_strategy
    except ImportError:
        from contextlib import nullcontext
        us_live_strategy = lambda *a: nullcontext()
    with closed_bars_only(), live_feeds(), \
            us_live_strategy(_name_of(mod), getattr(mod, "SYMBOL", None)):
        data = mod.fetch_data(hdrs)
    inactive = set()
    if isinstance(data, tuple):
        try:
            from lib.data import tw_not_trading
            inactive = tw_not_trading(data[0].columns, expected.strftime("%Y-%m-%d"))
        except ImportError:
            pass
    try:
        td = _interval_to_timedelta(getattr(mod, "INTERVAL", ""))
    except ValueError:
        td = None
    verdict = _judge(data, expected, inactive, td)
    if verdict[3] and len(verdict[3]) > 1:
        _dead = (_dead_members(verdict[3], inactive, td, expected),
                 _dead_members(verdict[3], (), td, expected))
    return verdict


def _name_of(mod):
    """The strategy folder _load_strategy_module loaded `mod` from — the key the 下單設定 routes."""
    n = getattr(mod, "__name__", "")
    return n[len("strategy_wait_"):] if n.startswith("strategy_wait_") else getattr(mod, "STRATEGY_NAME", None)


def _fingerprint(latest):
    """(fingerprint, newest ISO) of _check_freshness's `latest`, or (None, None)."""
    if not latest:
        return None, None
    import hashlib
    body = json.dumps(sorted((k, v.isoformat()) for k, v in latest.items()))
    return hashlib.sha1(body.encode()).hexdigest(), max(latest.values()).isoformat()


_fetched_since = None   # naive UTC: when this tick's _check_freshness began fetching
_dead = None            # _check_freshness: (members not waited for, those of them long dead); None = not judged


def _alert_failed_run(name, exit_code, output, transient):
    """alert() for a failed run. short_held marks a TwHistoryShort failure (it repeats every run until the
    user acts) while `name` still holds a real position: the desktop pops one notice for it, once until a
    run succeeds again. Remembered (_short_told) only when the event landed: one that did not is told next run."""
    told = _short_told(name)
    held = "TwHistoryShort" in output[-500:] and not told.exists() and bool(_exposed_keys(name))
    landed = _alert_failure().alert(name, exit_code, output, transient=transient, **({"short_held": True} if held else {}))
    if held and landed:
        try:
            told.parent.mkdir(parents=True, exist_ok=True)
            told.touch()
        except OSError as e:
            print(f"[wait_for_bar] {name}: {told} not written ({e}) — the notice may repeat")


def _short_told(name):
    return Path(f"{STATE_DIR}/{name}.short_told")


def _run_strategy_protected(name):
    """Cross-platform equivalent of manager/run_strategy.sh's crash-safety
    contract — launches strategy.py with the SAME interpreter running this
    script (sys.executable, so it's whatever venv/python cron is already
    using, no hardcoded 'python3'/'bash'), catches a hang with a timeout,
    logs + Telegram-alerts on failure, touches the heartbeat on success.

    Returns True on success, a _FeedWait when the run's own fetch met an align_feed row not
    published yet (lib/runner _note_feed_wait — not a failure, nothing alerted), False otherwise.
    """
    strategy_dir = f"strategies/{name}"
    os.makedirs(strategy_dir, exist_ok=True)
    script_path = f"{strategy_dir}/strategy.py"
    feed_wait_path = os.path.abspath(f"{STATE_DIR}/{name}.feed_wait.json")
    try:
        os.remove(feed_wait_path)
    except OSError:
        pass

    timeout = int(min(RUN_TIMEOUT_SECONDS, TICK_BUDGET_SECONDS - TICK_MARGIN_SECONDS
                      - (time.monotonic() - _STARTED)))
    if timeout < TICK_MARGIN_SECONDS:
        output = (f"[wait_for_bar] not started: the freshness check took "
                  f"{int(time.monotonic() - _STARTED)}s of the {TICK_BUDGET_SECONDS}s tick budget")
        _alert_failure().alert(name, "timeout", output)
        return False

    # Popen rather than subprocess.run: the child pid goes into the lock (_lock_holder_dead)
    # before the run, and the except/kill mirrors run()'s own so a SIGTERM→SystemExit still
    # takes the child down with us.
    # Inherited, not passed: env stays None (the run's environment untouched) when there is
    # no BLAVE_FETCH_FRESH_SINCE — tests/check_twstock_bulk_fetch pins that. Unset after launch.
    os.environ[FEED_WAIT_ENV] = feed_wait_path
    env = None
    if _fetched_since is not None:
        # this tick's freshness check just fetched the same data: the run reads it from the
        # cache instead of asking the api again (lib/data.py › _fresh_since)
        env = {**os.environ, "BLAVE_FETCH_FRESH_SINCE": _fetched_since.strftime("%Y-%m-%dT%H:%M:%S")}
    started = time.time()
    try:
        proc = subprocess.Popen([sys.executable, script_path], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=env)
    finally:
        os.environ.pop(FEED_WAIT_ENV, None)
    with proc:
        _lock_note_child(name, proc.pid)
        try:
            out, err = proc.communicate(timeout=timeout)
            output, returncode = (out or "") + (err or ""), proc.returncode
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
            output = (out or "") + \
                f"\n[wait_for_bar] killed after exceeding {timeout}s timeout"
            returncode = -1
        except BaseException:
            proc.kill()
            raise

    if returncode != 0:
        # a timeout kill (-1) or a signal is never a wait, whatever file the run left
        refused = _read_feed_wait(feed_wait_path, started) if returncode > 0 else None
        if refused is not None:
            print(f"[wait_for_bar] {name}: {refused} row for {refused.need} not published yet "
                  f"(due {refused.due_at}) — not ready, retried next tick")
            return refused
        try:
            with open(f"{strategy_dir}/strategy.log", "a") as f:
                f.write(output)
        except OSError:
            pass
        _alert_failed_run(name, returncode, output, "TwCalendarUnavailable" in output[-500:])
        return False

    os.makedirs("state/heartbeat", exist_ok=True)
    Path(f"state/heartbeat/{name}").touch()
    try:
        _short_told(name).unlink()
    except OSError:
        pass
    return True


def _label(name):
    try:
        from lib.strategy_names import label
        return label(name)
    except Exception:
        return name


def _alert_stale(name, expected, minutes_waited, straggler_symbol, computed=False):
    landed = None
    try:
        from lib.events import emit
        landed = emit("bar_stale", strategy=name, symbol=straggler_symbol,
                      minutes=minutes_waited, computed=bool(computed))
    except Exception:
        pass
    if landed:   # 平台送(P2);computed=true 訊號已算出,是 P3:平台不送、頁面也不畫(designer notification-balance §6)
        return
    who = f"卡住的是 {straggler_symbol}。若已下市或長期停牌，請從 UNIVERSE 移除。" \
        if straggler_symbol is not None else ""
    if isinstance(straggler_symbol, _FeedWait):
        due = straggler_symbol.due_at.strftime('%m-%d %H:%M')
        if straggler_symbol == "twstock_price":   # the bars themselves are late (Blave CDN behind)
            who = f"等的是台股日 K 本身，應在 {due} 前發布。"
        else:
            who = f"K 棒已到，等的是外部資料 {straggler_symbol}，應在 {due} 前發布。"
    try:
        from lib.notify import send_text
        send_text(
            f"⚠️「{_label(name)}」：{expected.strftime('%m-%d %H:%M')} 的 K 棒晚了 {minutes_waited} 分鐘。"
            + ("訊號已先用最新資料算出，那檔沿用最後一筆。" if computed else "仍在重試，訊號會晚發。")
            + (f"\n{who}" if who else "")
        )
    except Exception as e:  # best-effort — the alerter itself must never crash the cron job
        logging.warning(f"[wait_for_bar] stale-bar notification dropped ({e})")


def _alert_lag(name, minutes, straggler_symbol):
    landed = None
    try:
        from lib.events import emit
        landed = emit("bar_stale", strategy=name, symbol=straggler_symbol, minutes=minutes, computed=False)
    except Exception:
        pass
    if landed:   # 平台送,同 _alert_stale
        return
    who = f"（落後的是 {straggler_symbol}）" if straggler_symbol is not None else ""
    try:
        from lib.notify import send_text
        send_text(f"⚠️「{_label(name)}」K 棒一直晚一根才到{who}。已 {minutes} 分鐘沒算出訊號，仍在重試。")
    except Exception as e:  # best-effort, like _alert_stale
        logging.warning(f"[wait_for_bar] lag notification dropped ({e})")


def _track_lag(name, state, now, td, observed_ts, straggler_symbol, tw_kind=None, holiday_fn=None,
               lots_night=False):
    """Lag (module docstring). Not-ready path, after the stall alert had its say this tick.
    tw_kind / holiday_fn / lots_night as _tick has them: the minutes reported count sessions only."""
    if td > timedelta(minutes=STALE_TIMEOUT_MINUTES) or observed_ts is None or \
            isinstance(straggler_symbol, _FeedWait) or state.get("stall_alert_at") is not None:
        state["lag_since"] = None
        return
    computed = [b for b in (state.get("last_processed_bar"), state.get("computed_bar")) if b]
    try:   # never computed (a new deployment) and data in: every bar of it is uncomputed
        past = not computed or observed_ts > max(datetime.fromisoformat(b) for b in computed)
    except (TypeError, ValueError):   # a foreign state file
        past = False
    if not past:   # nothing past the last computed bar: a stall, bar_stale's case
        state["lag_since"] = None
        return
    try:
        gap = now - datetime.fromisoformat(state["lag_seen_at"])
    except (TypeError, ValueError):
        gap = None
    state["lag_seen_at"] = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()   # see _track_gap
    if state.get("lag_since") is None or gap is None or gap > timedelta(minutes=STALE_TIMEOUT_MINUTES):
        state["lag_since"] = now.isoformat()   # first look, or polling stopped (machine off) in between
        return
    waited = now - datetime.fromisoformat(state["lag_since"])
    last = state.get("lag_alert_at")
    if waited >= timedelta(minutes=STALE_TIMEOUT_MINUTES) and \
            (last is None or time.time() - last >= STALL_REALERT_SECONDS):
        minutes = _session_minutes(datetime.fromisoformat(state["lag_since"]), now, tw_kind, False, False,
                                   holiday_fn, lots_night)   # the gate above stays wall clock: same alert times
        _alert_lag(name, int(waited.total_seconds() // 60) if minutes is None
                   else max(STALE_TIMEOUT_MINUTES, minutes), straggler_symbol)
        state["lag_alert_at"] = time.time()


GAP_ALERT_BARS = 2                 # data_gap_exposed: this many bars in a row without a new one…
GAP_ALERT_FLOOR_MINUTES = 30       # …and at least this long
GAP_SNAPSHOT_MAX_AGE_S = 24 * 3600
# Longest a polling machine goes between one poll's end and the next poll's slotted time
# (_slot_time: the tick gate's queueing does not count): the retry backoff, then up to the
# throttle grid's widest step (:05 → :15). 20 minutes, not more: a machine asleep longer than
# this restarts the count instead of paging on its first failed wake.
GAP_POLL_BREAK = timedelta(minutes=STALL_POLL_MINUTES + RETRY_BACKOFF_SECONDS // 60)
# An align_feed wait polls every minute until it alerts or the session closes (then at the stall
# throttle's minutes): a longer pause between two refusals (asleep, stopped, a lock held by a
# long run) starts a new wait from its own due, so a refusal right after waking is not dated
# from before the sleep.
FEED_WAIT_POLL_BREAK = timedelta(minutes=3)


def _feed_wait_continues(state, refused, slot, throttled=False):
    """`refused` (a _FeedWait) continues the wait in state: same feed, and the previous poll
    that met it ended no longer ago than polling allows (GAP_POLL_BREAK once it alerted, or
    while this tick polls on the throttle's minutes — a TAIFEX close)."""
    try:
        seen = datetime.fromisoformat(state["feed_wait_seen_at"])
    except (KeyError, TypeError, ValueError):
        return False
    if state.get("feed_wait_since") is None or state.get("feed_wait_source") != str(refused):
        return False
    limit = GAP_POLL_BREAK if throttled or state.get("feed_wait_alert_at") is not None \
        else FEED_WAIT_POLL_BREAK
    return slot - seen <= limit


def _end_feed_wait(state):
    """Any poll whose outcome is not an align_feed refusal ends the wait (and its alert)."""
    for k in ("feed_wait_source", "feed_wait_since", "feed_wait_seen_at", "feed_wait_alert_at"):
        state[k] = None


_CRYPTO_FETCHERS = frozenset(("fetch_kline", "fetch_kline_batch", "fetch_bingx_kline", "fetch_okx_kline",
                              "fetch_bitunix_kline", "fetch_hyperliquid_kline"))


def _crypto_only(name):
    """Every price the strategy reads is a crypto kline (7×24, no closed days). Text only."""
    try:
        with open(f"strategies/{name}/strategy.py", encoding="utf-8", errors="replace") as f:
            fetchers = _price_fetchers(f.read())
    except OSError:
        return False
    return bool(fetchers) and fetchers <= _CRYPTO_FETCHERS


def _on_calendar(name, tw_kind, daily, tw_stock=False, us_stock=False):
    """Strategies whose closed hours this script knows: crypto (never closed), TAIFEX / TWSE
    intraday (_tw_fut_quiet), TWSE and US stock daily (expected mapped to a trading day). Anything
    else (CME, mixed feeds) waits on a bar every weekend — counting that as missing would hold its
    target and page the user every Saturday."""
    return bool(tw_stock or us_stock or (tw_kind and not daily)) or _crypto_only(name)


def _snapshot_paths():
    """manager/last_reconcile.json of every exchange account here (one per reconciler)."""
    from lib import guard
    p = getattr(guard, "p", None) or (lambda path, account=None: path)   # an older guard: one account
    try:
        from lib import accounts
        scoped = sorted(a for a in accounts.accounts() if accounts.is_scoped(a)) if hasattr(guard, "p") else []
    except Exception:  # an older lib, or no account list: the one reconciler's
        scoped = []
    return [p("manager/last_reconcile.json", "")] + [p("manager/last_reconcile.json", a) for a in scoped]


def _exposed_keys(name):
    """Ledger keys `name` holds a share of that are open on an account, from the reconcilers' own
    last snapshots (manager/last_reconcile.json, one per account: no venue module, no exchange
    call). A snapshot over a day old or unreadable → no claim from it. Paper trading is not money."""
    out = set()
    for path in _snapshot_paths():
        out.update(_exposed_in(path, name))
    return sorted(out)[:20]


def _exposed_in(path, name):
    try:
        snap = load_json(path)
        age = (datetime.now(timezone.utc).replace(tzinfo=None) - datetime.fromisoformat(snap["ts"])).total_seconds()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []
    if not 0 <= age <= GAP_SNAPSHOT_MAX_AGE_S:
        return []
    book = snap.get("ledger") if isinstance(snap.get("ledger"), dict) else snap.get("actual")
    book = book if isinstance(book, dict) else {}

    def nonzero(v):
        try:
            return abs(float(v)) > 1e-12
        except (TypeError, ValueError):
            return False
    out = []
    for key, row in (snap.get("target") or {}).items():
        if not isinstance(row, dict) or row.get("exchange") == "paper":
            continue
        mine = any(isinstance(c, dict) and c.get("strategy") == name and nonzero(c.get("contribution"))
                   for c in row.get("contributors") or ())
        pos = book.get(key)
        if mine and isinstance(pos, dict) and nonzero(pos.get("size")):
            out.append(str(key))
    return out


def _alert_gap(name, keys, minutes):
    landed = None
    try:
        from lib.events import emit
        landed = emit("data_gap_exposed", strategy=name, keys=[k[:64] for k in keys], minutes=minutes)
    except Exception:
        pass
    if landed:   # 平台送(P1:TG＋email),電腦版由外殼 P1 通知
        return
    try:
        from lib.notify import send_text
        send_text(f"🚨「{_label(name)}」{minutes} 分鐘沒拿到新 K 棒，訊號停在上一根。"
                  f"帳上還有 {'、'.join(keys)} 的部位，這段時間不會照策略調整。Blave 會繼續重試，請先看一下部位。")
    except Exception as e:  # best-effort, like _alert_stale
        logging.warning(f"[wait_for_bar] data-gap notification dropped ({e})")


def _track_gap(name, state, now, td):
    """A poll in scope that got no new bar to compute on (not ready, or fetch_data raising). Once
    GAP_ALERT_BARS bars / GAP_ALERT_FLOOR_MINUTES have gone by since the first such poll and the
    strategy still holds a position, one data_gap_exposed for this gap. A prime that computes
    resets it (a Type C straggler the others are computed around is not a gap). Polling that
    stopped for more than GAP_POLL_BREAK in between (machine asleep or off) restarts the count,
    like _track_lag: the time it was not polling says nothing about the data. gap_seen_at is
    when this poll ended, not when the tick started: the backoff runs from the fetch's end, so
    a fetch that took 20 minutes to raise must not count as 20 minutes of not polling.
    _track_lag's lag_seen_at is recorded the same way; `now` for both is the tick's slotted
    time (_slot_time)."""
    try:
        idle = now - datetime.fromisoformat(state["gap_seen_at"])
    except (KeyError, TypeError, ValueError):
        idle = None
    state["gap_seen_at"] = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    if state.get("gap_since") is None or idle is None or idle > GAP_POLL_BREAK:
        state["gap_since"] = now.isoformat()
        return
    if state.get("gap_alert_at") is not None:
        return
    try:
        waited = now - datetime.fromisoformat(state["gap_since"])
    except (TypeError, ValueError):
        state["gap_since"] = now.isoformat()
        return
    if waited < max((GAP_ALERT_BARS - 1) * td, timedelta(minutes=GAP_ALERT_FLOOR_MINUTES)):
        return
    keys = _exposed_keys(name)
    if not keys:   # flat: nothing unmanaged. Not marked, so a position found later still alerts
        return
    _alert_gap(name, keys, int(waited.total_seconds() // 60))
    state["gap_alert_at"] = time.time()


def _gap_closed(state):
    state["gap_since"] = state["gap_alert_at"] = state["gap_seen_at"] = None


def _note_dead(name, state, dead, long_dead, latest=None):
    """Members readiness stopped waiting for: logged when the set changes; one long dead
    (delisted, most likely) is notified once — again only if it trades and stops once more.
    latest: {member: its newest bar}, for the event's last_trade."""
    if dead != state.get("not_waited", []):
        print(f"[wait_for_bar] {name}: not waiting for {', '.join(dead) or 'none'} "
              f"(no bar coming: not trading, or far behind the rest)")
    new = [m for m in long_dead if m not in state.get("dead_noticed", [])]
    state["not_waited"], state["dead_noticed"] = dead, long_dead
    if not new:
        return
    landed = None
    try:
        from lib.events import emit
        last = [latest[m] for m in new if latest and latest.get(m) is not None]
        # Capped here, not left to the platform: a payload over its 4KB limit is dropped whole
        landed = emit("dead_members", strategy=name, symbols=[str(m)[:40] for m in new[:50]],
                      last_trade=max(last).date().isoformat() if last else None)
    except Exception:
        pass
    if landed:   # 平台送,同 _alert_stale
        return
    shown = "、".join(new[:10]) + (f" 等 {len(new)} 檔" if len(new) > 10 else "")
    try:
        from lib.notify import send_text
        send_text(f"ℹ️「{_label(name)}」：{shown} 已經一個月以上沒有新資料（多半是已下市），排程不再等它，"
                  f"訊號照其他標的準時算。若已下市，請從 UNIVERSE 移除，以免策略還配權重給它。")
    except Exception as e:  # best-effort, like _alert_stale
        logging.warning(f"[wait_for_bar] dead-member notification dropped ({e})")


def _alert_wrapper_error(name, exc):
    """wait_for_bar.py's OWN failure (bad INTERVAL, fetch_data raising, import
    error, etc.) — this happens BEFORE run_strategy's protection ever
    engages, so without this the failure would be entirely silent (cron
    swallows the traceback, no Telegram, nothing)."""
    state_path = f"{STATE_DIR}/{name}.json"
    now = time.time()
    try:
        state = load_json(state_path) if os.path.exists(state_path) else {}
    except Exception:
        state = {}
    # 事件在冷卻檢查之前落檔:冷卻(6h)是給 Telegram 那一半的,平台自己會去重。
    landed = None
    try:
        from lib.events import emit
        landed = emit("scheduler_error", strategy=name,
                      error="".join(traceback.format_exception(
                          type(exc), exc, exc.__traceback__))[-500:])
    except Exception:
        pass
    if landed:   # 平台送,同 _alert_stale
        return

    last = state.get("wrapper_error_alerted_at") or 0
    if now - last < WRAPPER_ERROR_COOLDOWN_SECONDS:
        return
    try:
        from lib.notify import send_text
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-1500:]
        send_text(f"⚠️ wait_for_bar.py 本身出錯（策略「{_label(name)}」），排程可能完全停擺：\n\n{tb}")
    except Exception as e:
        logging.warning(f"[wait_for_bar] wrapper-error notification dropped ({e})")
    state["wrapper_error_alerted_at"] = now
    try:
        _save_state(name, {**_default_state(), **state})
    except Exception:
        pass


def _slot_time(now):
    """The earliest scheduler cycle this tick stands for (module docstring › Scheduled time), naive
    UTC; `now` when the runtime did not say or the value is not a recent past time. Taken out of
    the environment so the strategy child does not inherit it."""
    raw = os.environ.pop(TICK_SLOT_ENV, None)
    try:
        slot = datetime.fromtimestamp(float(raw), timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError, OSError):
        return now
    return slot if timedelta(0) <= now - slot <= TICK_SLOT_MAX_LAG else now


def _poll_cell(t):
    """The latest stall-throttle minute (minute % STALL_POLL_MINUTES in (0, grace)) at or before t."""
    t = t.replace(second=0, microsecond=0)
    q = t.minute % STALL_POLL_MINUTES
    grace = PRIME_GRACE_SECONDS // 60
    return t - timedelta(minutes=q - grace if q >= grace else q)


def _tick(name):
    global _fetched_since, _dead
    mod = _load_strategy_module(name)
    interval = getattr(mod, "INTERVAL", None)
    if not interval:
        print(f"[wait_for_bar] {name}: no INTERVAL in strategy.py — Type B strategies "
              f"don't use wait_for_bar.py, check references/deployment.md")
        return

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    slot = _slot_time(now)
    expected = _expected_closed_bar_open(interval, now)
    td = _interval_to_timedelta(interval)
    tw_stock = interval == "1d" and _tw_stock_daily(name)
    us_stock = interval == "1d" and not tw_stock and _us_stock_daily(name)
    if tw_stock:
        expected = _tw_skip_weekend(expected)
    elif us_stock:
        expected = _us_expected(now)
    expected_iso = expected.isoformat()

    state = _load_state(name)

    # Fast path: this bar's already been run — stay quiet, no fetch, no log, no lock.
    if state.get("last_processed_bar") == expected_iso:
        if (tw_stock or us_stock) and (state.get("pending_since") or state.get("stall_alert_at")):
            _clear_wait(name, state)   # a wait left by an older wait_for_bar on a closed day
        return

    # Backoff: don't hammer a run (or a fetch_data() that itself keeps raising)
    # every single minute right after it just failed.
    last_failed = state.get("last_attempt_failed_at")
    if last_failed and time.time() - last_failed < RETRY_BACKOFF_SECONDS:
        return

    # A TAIFEX or TWSE intraday strategy between sessions: quiet (module docstring, _tw_fut_quiet).
    # A TAIFEX daily one before its bar is served only drops the alert, polling must not change.
    tw_kind = holiday_fn = None
    lots_night = False
    free_due = None
    daily = td == timedelta(days=1)
    if not (tw_stock or us_stock) and td <= timedelta(days=1):
        tw_kind = _tw_futures_kind(name)
        if tw_kind and not _tw_fut_data(name):
            tw_kind = None   # sized in contracts, priced off something else: its own hours
        if tw_kind is None and not daily and _tw_stock_minute(name):
            tw_kind = "stock"
    if tw_kind:
        holiday_fn = _tw_fut_holiday_memo(state)
    if tw_kind and not daily:
        lots_night = _tw_fut_lots_night(state, now)
        quiet = _tw_fut_quiet(tw_kind, expected, td, state.get("last_seen_bar"), holiday_fn,
                              lots_night)
        # The settlement day's 13:30 bar landing after 13:31: the next month trades to 13:45 and
        # _maybe_prime computes only until then, so keep polling every minute.
        if quiet and tw_kind != "stock" and _uncomputed(state) and not _tw_futures_closed(name, now):
            quiet = False
    else:
        quiet = False

    # Stall throttle: once we've confirmed a stall (alerted at least once this
    # episode — see stall_alert_at), stop polling every minute — this is what a
    # TXF weekend close looks like. Resumes full speed the moment data moves.
    # Also polled right after the priming grace (:05 of each quarter): with a member stuck the
    # bar is primed then, on everything that landed by the grace, not 15 minutes later.
    # A quiet TAIFEX close polls on the same minutes: a bar the calendar got wrong still lands
    # within 10 minutes.
    cell = _poll_cell(now)
    if state.get("stall_alert_at") is not None or quiet:
        if cell < slot.replace(second=0, microsecond=0) or cell.isoformat() == state.get("throttle_cell"):
            return   # no state write outside the lock: the memo is kept by the next polled tick

    # After the fast path and the throttle: the holiday table is a request, and this runs every minute.
    if tw_stock:
        mapped = _tw_skip_holidays(expected, state)
        if mapped != expected:
            expected, expected_iso = mapped, mapped.isoformat()
            if state.get("last_processed_bar") == expected_iso:
                _clear_wait(name, state)
                return

    lock_path = _acquire_lock(name)
    if lock_path is None:
        return  # a previous tick's run is still in flight — skip, don't overlap
    state["throttle_cell"] = cell.isoformat()
    try:
        on_calendar = _on_calendar(name, tw_kind, daily, tw_stock, us_stock)
        gap_scope = on_calendar and td < timedelta(days=1) and not quiet
        try:
            _fetched_since = datetime.now(timezone.utc).replace(tzinfo=None)
            _dead = None
            try:
                from lib.data import _tw_bars_reset
                _tw_bars_reset()
            except ImportError:   # an older lib: no session-break check
                pass
            observed_ts, ready, straggler_symbol, latest = _check_freshness(mod, expected)
            if ready and tw_kind == "index" and not daily and _tw_data_behind(expected, td, now, holiday_fn):
                ready = False   # a bar across the session break with its data stopped hours short: a prime
            free_due = _tw_free_daily_due(now, holiday_fn) if tw_kind and daily else None
            if free_due is not None:   # key-free daily bars: not the UTC floor's bar (module docstring)
                expected = free_due
                ready = _tw_free_daily_ready(state, observed_ts, latest, expected)
                expected_iso = _fingerprint(latest)[1]
            if _dead is not None:   # a frame without data says nothing about who is dead
                _note_dead(name, state, *_dead, latest=latest)
        except Exception as e:
            if not _is_feed_wait(e):
                # fetch_data() itself raised — network error, or a strategy's own
                # deliberate fail-loud guard (e.g. txf_composite_60m's degraded-
                # dividend check). This is NOT a wait_for_bar.py bug, so route it
                # through the normal failed-run alert (its own 24h cooldown) —
                # not main()'s "wrapper itself is broken" alert — and back off
                # like any other failed attempt instead of retrying every minute.
                output = f"fetch_data() raised while checking freshness: {e}\n" + traceback.format_exc()
                held = _source_did_not_answer(e)
                if held:   # last: alert() keeps the tail of the output
                    output += "\n" + held
                _alert_failed_run(name, "fetch_error", output, held is not None)
                state["last_attempt_failed_at"] = time.time()
                _end_feed_wait(state)
                if gap_scope:
                    _track_gap(name, state, slot, td)
                _save_state(name, state)
                return
            # Bars are in, an align_feed row they need is not published yet: "not ready",
            # not a failed run — no fetch_error alert, no backoff.
            observed_ts, ready, straggler_symbol, latest = _naive_utc(e.last_bar), False, _FeedWait(e), None

        observed_iso = observed_ts.isoformat() if observed_ts is not None else None
        fp, newest_iso = _fingerprint(latest)

        if tw_kind == "lots" and not daily and observed_ts is not None and _tw_fut_night_label(observed_ts, td):
            state["tw_fut_night_bar"] = observed_iso   # on the ready path too: a prompt feed is never pending

        if ready:
            state["lag_since"] = None   # the bar is in: a failing run is strategy_failed's, not lag
            _gap_closed(state)          # …and not a data gap either
            ran = _run_strategy_protected(name)
            if not isinstance(ran, _FeedWait):
                _end_feed_wait(state)
                if ran:
                    state["last_processed_bar"] = expected_iso
                    state["pending_since"] = None
                    state["last_seen_bar"] = observed_iso
                    state["stall_alert_at"] = None
                    state["last_attempt_failed_at"] = state["data_missing_at"] = None
                    state["computed_fp"], state["computed_bar"] = fp, newest_iso
                    state["computed_at"], state["computed_behind"] = time.time(), False
                    state["computed_end"] = None
                else:
                    state["last_attempt_failed_at"] = time.time()
                _save_state(name, state)
                return
            # The run's own fetch saw a newer bar than this check did, and that bar's align_feed
            # row is not in yet: the same "not ready" as the check meeting it itself.
            observed_ts, straggler_symbol, latest = ran.last_bar, ran, None
            observed_iso = observed_ts.isoformat()

        _maybe_prime(name, state, now, expected, td, latest,
                     straggler_symbol)

        # Not ready yet. Data moved forward (even if still not enough) since the
        # last check → this is fresh lag, not a stall; clear stall_alert_at so a
        # NEW stall (if this stalls again at the new position) alerts fresh.
        # observed_iso is None whenever the strategy has NEVER returned any data
        # at all (empty fetch, or a Type C column with zero valid rows) — that
        # must NOT be read as "no progress, still None" and skipped here; it's
        # handled correctly below purely because stall_alert_at (not this block)
        # is what decides "already alerted", so a permanently-None observed_iso
        # still gets exactly one alert then a 24h repeat, never zero.
        # The wait restarts here too: a pending_since left from an earlier episode (last night's
        # close) would re-alert at once and set stall_alert_at again, which throttles this tick
        # and denies the runtime's same-minute retry — a 1m bar landing after :05 then never ran.
        # Timed from now, like a first poll, not from the expected bar's close: a strategy's first
        # look at a bar already 15 minutes due must not alert before waiting at all. A _FeedWait
        # keeps its due time.
        if observed_iso is not None and observed_iso != state.get("last_seen_bar"):
            try:   # forward only: a Type C straggler that steps back is not new progress
                forward = observed_ts > datetime.fromisoformat(state["last_seen_bar"])
            except (TypeError, ValueError):   # None (first look) or a state file from elsewhere
                forward = True
            state["last_seen_bar"] = observed_iso
            state["stall_alert_at"] = None
            if forward and not isinstance(straggler_symbol, _FeedWait):
                state["pending_since"] = now.isoformat()

        if tw_kind and not daily and not isinstance(straggler_symbol, _FeedWait) and \
                _tw_fut_quiet(tw_kind, expected, td, observed_iso, holiday_fn,
                              _tw_fut_lots_night(state, now)):
            state["pending_since"] = None   # stall_alert_at stays: it may be a real stall's
            state["lag_since"] = state["gap_since"] = None   # gap_alert_at stays: a close is not a recovery
            _end_feed_wait(state)
            _save_state(name, state)
            return

        feed_wait = isinstance(straggler_symbol, _FeedWait)
        if feed_wait:
            # count lateness from when the row was DUE, not from the first poll: a daily
            # feed due at 20:00 polled from 15:00 on must not alert at 15:15. A run of
            # refusals polled back to back is one wait, timed from its FIRST due: every new 1m
            # bar has a later due, and timing from the newest one never reached 15 minutes
            # while the feed stayed out (no bar_stale, no data_missing_at, no target_stale).
            if not _feed_wait_continues(state, straggler_symbol, slot, throttled=quiet):
                _end_feed_wait(state)
                state["feed_wait_source"] = str(straggler_symbol)
                state["feed_wait_since"] = _naive_utc(straggler_symbol.due_at).isoformat()
            state["feed_wait_seen_at"] = now.isoformat()
            state["pending_since"] = state["feed_wait_since"]
        else:
            _end_feed_wait(state)

        if state.get("pending_since") is None:
            state["pending_since"] = now.isoformat()
        else:
            waited = now - datetime.fromisoformat(state["pending_since"])
            if waited >= timedelta(minutes=STALE_TIMEOUT_MINUTES):
                if on_calendar:
                    state["data_missing_at"] = time.time()
                stall_alert_at = state.get("stall_alert_at")
                # stall_alert_at is None ⇒ never alerted for this episode yet (covers
                # both a brand-new stall AND a strategy that has NEVER had a single
                # data point — see comment above, that must not silently never-alert).
                due = stall_alert_at is None or (time.time() - stall_alert_at >= STALL_REALERT_SECONDS)
                if feed_wait:   # the bars keep moving (clearing stall_alert_at): one alert per episode
                    said = state.get("feed_wait_alert_at")
                    due = due and (said is None or time.time() - said >= STALL_REALERT_SECONDS)
                daily_mute = daily and tw_kind and not isinstance(straggler_symbol, _FeedWait)
                bar_due = _tw_fut_daily_due()
                # The silent one below said nothing, so its 24-hour repeat must not hold back the real one
                late_after_mute = bool(daily_mute and stall_alert_at is not None and observed_iso) and \
                    _tw_fut_daily_quiet(observed_iso, datetime.fromtimestamp(stall_alert_at, timezone.utc).replace(tzinfo=None), holiday_fn, bar_due) and \
                    not _tw_fut_daily_quiet(observed_iso, now - timedelta(minutes=STALE_TIMEOUT_MINUTES), holiday_fn, bar_due)
                if due or late_after_mute:
                    computed = bool(state.get("computed_bar") and observed_iso
                                    and state["computed_bar"] > observed_iso)
                    minutes = STALE_TIMEOUT_MINUTES if late_after_mute else int(waited.total_seconds() // 60)
                    session = None if late_after_mute else _session_minutes(
                        datetime.fromisoformat(state["pending_since"]), now, tw_kind, tw_stock, us_stock,
                        holiday_fn, lots_night)
                    if session is not None:
                        minutes = max(STALE_TIMEOUT_MINUTES, session)
                    if not (daily_mute and _tw_fut_daily_quiet(observed_iso, now, holiday_fn, bar_due)):   # not late yet: no word, same polling
                        _alert_stale(name, expected + _TPE if free_due else expected, minutes, straggler_symbol,
                                     computed=computed)   # a free bar by its trading date, not 16:00Z the day before
                    state["stall_alert_at"] = time.time()
                    if feed_wait:
                        state["feed_wait_alert_at"] = state["stall_alert_at"]
        _track_lag(name, state, slot, td, observed_ts, straggler_symbol, tw_kind, holiday_fn, lots_night)
        if isinstance(straggler_symbol, _FeedWait):
            _gap_closed(state)   # the bars are in; an align_feed row is late — bar_stale's case
        elif gap_scope:
            _track_gap(name, state, slot, td)
        _save_state(name, state)
    finally:
        _release_lock(lock_path)


# Same detection as tick-winpid's _tw_index_futures_strategy (keep one copy when it merges).
_TW_FUT_SYMBOL_RE = re.compile(r'^SYMBOL\s*=\s*["\'](?:TXF|MXF|TMF)(?:R1)?["\']', re.M)
_TW_FUT_FETCH = "fetch_twfutures_ohlcv"
_TPE = timedelta(hours=8)
# TAIFEX sessions, Taipei minutes of the day, [open, close): day Mon–Fri; night opens Mon–Fri and
# runs past midnight. Index futures open the night at 15:00, the stock futures that have one
# (TSMC, UMC… — not all) at 17:25. Shared by _tw_futures_closed and _tw_fut_bar_exists.
_TW_FUT_DAY_OPEN, _TW_FUT_DAY_CLOSE = 8 * 60 + 45, 13 * 60 + 45
_TW_FUT_NIGHT_OPEN, _TW_FUT_LOTS_NIGHT_OPEN, _TW_FUT_NIGHT_CLOSE = 15 * 60, 17 * 60 + 25, 5 * 60
# Blave's continuous series on the settlement day: the expiring contract, last bar 13:30
# (api tw/twfutures/settlement.py). Bars only: _tw_futures_closed keeps 13:45, the next month trades.
_TW_FUT_SETTLE_CLOSE = 13 * 60 + 30


def _tw_futures_kind(name):
    """'index' (TXF/MXF/TMF read off TAIFEX data), 'lots' (any other strategy the 下單設定 sizes
    in contracts — stock futures: day session only), or None. Text and config only: this
    process must not import a venue module (tests/check_signals_without_venue)."""
    try:
        with open(f"strategies/{name}/strategy.py", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        text = ""
    if _TW_FUT_FETCH in text and _TW_FUT_SYMBOL_RE.search(text):
        return "index"
    return "lots" if _sized_in_lots(name) else None


def _sized_in_lots(name):
    try:
        cfg = load_json("manager/portfolio_config.json", encoding="utf-8")
        spec = (cfg.get("asset_specs") or {}).get(name)
    except (OSError, ValueError, AttributeError):
        spec = None
    return isinstance(spec, dict) and spec.get("type") == "futures_contracts"


def _tw_closed_types():
    """lib.data.TW_CLOSED_TYPES, or None from a lib without it (then every row counts)."""
    try:
        from lib.data import TW_CLOSED_TYPES
        return TW_CLOSED_TYPES
    except Exception:
        return None


def _platform_env():
    """The Blave data key (lib.accounts.platform_env). A half-updated workspace whose lib has no
    lib/accounts.py yet (tests/check_version_matrix.py V6-08) reads it through the old
    venue_wiring.read_env, which returns the whole .env."""
    try:
        from lib.accounts import platform_env
    except ImportError:
        from lib.venue_wiring import read_env as platform_env
    return platform_env()


def _tw_holiday(day, unknown=False):
    """True when `day` (a date) is a closed day on the holiday table — TWSE's annual schedule
    plus the ad-hoc (typhoon) closures Blave adds the evening of the day or the next morning;
    TAIFEX closes with it. Only rows of lib.data.TW_CLOSED_TYPES count, so a future row that
    is not a closure is not read as one. Table unreachable or unpublished → `unknown` (False:
    the weekday rules still hold)."""
    types = _tw_closed_types()
    try:
        from lib.data import fetch_twstock_holidays
        env = _platform_env()
        table = fetch_twstock_holidays({"api-key": env.get("blave_api_key", ""),
                                        "secret-key": env.get("blave_secret_key", "")}, day.year)
    except Exception:
        return unknown
    if table is None or table.empty:
        return unknown
    if types is not None:
        table = table[table["type"].isin(types)]
    return any(d.date() == day for d in table["date"])


def _tw_futures_closed(name, now):
    """A TAIFEX contract strategy and `now` (naive UTC) outside its session: day 08:45–13:45
    Mon–Fri; night (index futures only) 15:00–05:00, opening Mon–Fri; and a day on the TWSE
    holiday table (the night part after midnight belongs to the day before). Not known: a
    typhoon closure before Blave adds it (that evening or the next morning), and a night
    session skipped before a holiday. The full slot table is
    tick-winpid's _tw_fut_slot."""
    kind = _tw_futures_kind(name)
    if kind is None:
        return False
    t = now + _TPE
    hm, wd = t.hour * 60 + t.minute, t.weekday()
    if wd <= 4 and _TW_FUT_DAY_OPEN <= hm < _TW_FUT_DAY_CLOSE:
        session_day = t.date()
    elif kind == "index" and wd <= 4 and hm >= _TW_FUT_NIGHT_OPEN:
        session_day = t.date()
    elif kind == "index" and 1 <= wd <= 5 and hm < _TW_FUT_NIGHT_CLOSE:
        session_day = t.date() - timedelta(days=1)
    else:
        return True
    return _tw_holiday(session_day)


def _tw_fut_settlement(day, holiday_fn):
    """TAIFEX's monthly settlement day: the third Wednesday, or the first trading day after a run
    of closed days that holds it. Without holiday_fn: never."""
    if holiday_fn is None or day.weekday() > 4 or holiday_fn(day):
        return False
    for _ in range(22):
        if day.weekday() == 2 and 15 <= day.day <= 21:
            return True
        day -= timedelta(days=1)
        if day.weekday() <= 4 and not holiday_fn(day):
            return False
    return False


def _tw_fut_sessions(kind, day, lots_night, holiday_fn=None):
    """[open, close) as naive Taipei datetimes of the sessions opening on `day` (a weekday); the
    day session's bars end at 13:30 on a settlement day holiday_fn finds."""
    d = datetime(day.year, day.month, day.day)
    close = _TW_FUT_SETTLE_CLOSE if _tw_fut_settlement(day, holiday_fn) else _TW_FUT_DAY_CLOSE
    out = [(d + timedelta(minutes=_TW_FUT_DAY_OPEN), d + timedelta(minutes=close))]
    night = _TW_FUT_NIGHT_OPEN if kind == "index" else _TW_FUT_LOTS_NIGHT_OPEN if lots_night else None
    if night is not None:
        out.append((d + timedelta(minutes=night), d + timedelta(days=1, minutes=_TW_FUT_NIGHT_CLOSE)))
    return out


def _open_minutes(kind, since, now, holiday_fn=None, lots_night=False):
    """Minutes of [since, now) (naive UTC) inside the market's sessions: bar_stale's 「盤中等了 N 分鐘」
    (0.1.56: a stall held over a weekend or a night read as thousands of minutes). kind: a TAIFEX
    kind (_tw_fut_sessions) or "stock" (TWSE 09:00–13:30). Daily bars and align_feed rows count the
    same sessions: their wait runs past the close, but only session time is reported. A day counts
    when it is a weekday off holiday_fn (None: weekdays only)."""
    a, b = since + _TPE, now + _TPE
    total = timedelta(0)
    day = a.date() - timedelta(days=1)
    while day <= b.date():
        d = datetime(day.year, day.month, day.day)
        if kind == "stock":
            spans = [(d + timedelta(minutes=_TW_STOCK_OPEN), d + timedelta(minutes=_TW_STOCK_CLOSE - 1))]
        else:
            spans = _tw_fut_sessions(kind, day, lots_night, holiday_fn)
        part = sum((min(b, hi) - max(a, lo) for lo, hi in spans if max(a, lo) < min(b, hi)), timedelta(0))
        if part and day.weekday() <= 4 and not (holiday_fn and holiday_fn(day)):
            total += part
        day += timedelta(days=1)
    return int(total.total_seconds() // 60)


def _session_minutes(since, now, tw_kind, tw_stock, us_stock, holiday_fn=None, lots_night=False):
    """bar_stale's minutes for [since, now) (naive UTC): session time on a market that closes,
    None on a 24-hour one (the wall clock stands). TWSE daily asks the holiday table itself
    (_tick sets holiday_fn for intraday TAIFEX / TWSE only); it runs at alert time, not every tick."""
    if us_stock:
        return _us_open_minutes(since, now)
    if tw_kind:
        return _open_minutes(tw_kind, since, now, holiday_fn, lots_night)
    if tw_stock:
        return _open_minutes("stock", since, now, _tw_holiday)
    return None


_US_OPEN, _US_CLOSE = (9, 30), (16, 0)   # NYSE regular session, New York; early closes count as full


def _us_open_minutes(since, now):
    """Minutes of [since, now) (naive UTC) inside NYSE regular sessions, on the days
    _us_last_session calls trading days."""
    import pandas as pd
    ny = lambda t: pd.Timestamp(t).tz_localize("UTC").tz_convert("America/New_York")
    utc = lambda d, hm: pd.Timestamp(datetime(d.year, d.month, d.day, *hm)).tz_localize(
        "America/New_York").tz_convert("UTC").tz_localize(None).to_pydatetime()
    total = timedelta(0)
    day = ny(since).date()
    while day <= ny(now).date():
        midnight = datetime(day.year, day.month, day.day)
        lo, hi = max(since, utc(day, _US_OPEN)), min(now, utc(day, _US_CLOSE))
        if lo < hi and _us_last_session(midnight) == midnight:
            total += hi - lo
        day += timedelta(days=1)
    return int(total.total_seconds() // 60)


def _tw_fut_bar_exists(kind, bar_open, td, holiday_fn, lots_night=False):
    """Blave publishes a TAIFEX bar that ends a wait for `bar_open` (naive UTC, as
    _expected_closed_bar_open gives it; INTERVAL under 1d). A different question from
    _tw_futures_closed ("is `now` inside a session"), and the answers differ in the closing
    minute: 13:45 and 05:00 are closed, yet the bar holding their last trade exists.

    Blave's labels (twfutures3 cache, TXF / CDF / DHF, 2026-09-21..10-23 — pinned by
    tests/check_tw_futures_quiet.py): 1m bars are labelled by their CLOSE minute — the day
    session is 08:46..13:45, the night 15:01..05:00, no 08:45 and no 15:00. Longer bars bucket
    those 1m labels on their own grid, labelled at the bucket start: 5m 08:45 (holds 08:46–08:49)
    .. 13:45 (holds only the 13:45 one), 15m 08:45..13:45, 30m 08:30..13:30, 60m 08:00..13:00 and
    15:00..05:00 — so the night's last trade makes its own 60m 05:00 bar and there is no 14:00 or
    06:00 bar. Put as one rule: a wait for bar_open ends when some trading minute (open-time
    minute inside a session) falls in [bar_open − 1m, bar_open + td) — the −1m being the 1m
    label that already satisfies the wait's `>=` (the 08:46 label ends the wait for 08:45).

    A session counts when it opens on a weekday that is not on the holiday table (the night
    part after midnight belongs to the day before); on a settlement day (_tw_fut_settlement) the
    day session ends at 13:30, so 1m 13:31–13:45 and 5m/15m 13:45 do not exist that afternoon.
    holiday_fn(date) is asked for each weekday the bar's span passes and the weekdays before it
    back to the last trading day. Stock futures' night is counted only with lots_night (most
    have none). Not known, so counted as existing: typhoon closures, a night session skipped
    before a holiday, and a settlement day moved by a closure the table does not hold yet."""
    lo = bar_open + _TPE - timedelta(minutes=1)
    hi = bar_open + _TPE + td
    day = lo.date() - timedelta(days=1)
    while day <= hi.date():
        if day.weekday() <= 4 and any(lo < b and a < hi
                                      for a, b in _tw_fut_sessions(kind, day, lots_night, holiday_fn)) \
                and not holiday_fn(day):
            return True
        day += timedelta(days=1)
    return False


def _tw_fut_last_bar_before(kind, bar_open, td, holiday_fn, lots_night=False, days=21):
    """The newest bar on bar_open's grid before it that _tw_fut_bar_exists; None within `days`
    (21: the Lunar New Year closure runs 9–12 calendar days with its weekends).
    Session by session, newest first: in a session [a, b) the last such bar is the grid floor of
    min(bar_open − td, b), if it still reaches past a − td."""
    epoch = datetime(1970, 1, 1)
    day = (bar_open + _TPE).date()
    for _ in range(days + 2):
        if day.weekday() <= 4:
            for a, b in reversed(_tw_fut_sessions(kind, day, lots_night, holiday_fn)):
                cap = min(bar_open - td, b - _TPE)
                last = epoch + ((cap - epoch) // td) * td
                if last + _TPE > a - td and last >= bar_open - timedelta(days=days) \
                        and not holiday_fn(day):
                    return last
        day -= timedelta(days=1)
    return None


def _tw_bars_end():
    """lib.data._tw_bars_end_at (the newest TXF bar's END this process fetched), None from an older lib."""
    try:
        from lib.data import _tw_bars_end_at
        return _tw_bars_end_at()
    except ImportError:
        return None


TW_BEHIND_MINUTES = 30   # = lib/portfolio TARGET_STALE_FLOOR_S: session minutes a "whole" bar may lack


def _tw_data_behind(expected, td, now, holiday_fn):
    """An intraday TAIFEX index-futures bar judged in (its label reached) whose fetched data
    (lib.data._tw_bars_end_at: the newest TXF bar's END) stops more than TW_BEHIND_MINUTES session minutes
    before the bar's close, PRIME_GRACE_SECONDS after that close. A 4h bar labelled 12:00 holds the
    15:00–16:00 night hour; at FinMind's 17:05 backfill (Blave's live minutes stopped) its data ends
    13:45 — read as ready, the night traded on that signal. A bar polled within the grace of its close
    keeps the old reading (its last minutes may still be landing)."""
    end = _tw_bars_end()
    close = expected + td
    if end is None or (now - close).total_seconds() < PRIME_GRACE_SECONDS:
        return False
    end_at = datetime(1970, 1, 1) + timedelta(seconds=end)
    return end_at < close and _open_minutes("index", end_at, close, holiday_fn) > TW_BEHIND_MINUTES


def _uncomputed(state):
    """The newest bar seen is past every bar a run has covered."""
    done = [b for b in (state.get("last_processed_bar"), state.get("computed_bar")) if b]
    return bool(done and state.get("last_seen_bar") and state["last_seen_bar"] > max(done))


def _tw_fut_holiday_memo(state):
    """_tw_holiday kept in state (tw_fut_holiday) so the minute ticks do not ask the table every
    minute. A False may only mean the table was unreachable: that errs
    toward "the bar exists", the old alerting, and is asked again after 6 hours."""
    memo = state.get("tw_fut_holiday") or {}
    today = datetime.now(timezone.utc).date()
    memo = {k: v for k, v in memo.items() if (today - datetime.fromisoformat(k).date()).days <= 25}
    state["tw_fut_holiday"] = memo

    def closed(day):
        hit = memo.get(day.isoformat())
        if hit and time.time() - hit[1] < 6 * 3600:
            return hit[0]
        memo[day.isoformat()] = [bool(_tw_holiday(day)), time.time()]
        return memo[day.isoformat()][0]
    return closed


def _tw_fut_quiet(kind, expected, td, seen_iso, holiday_fn, lots_night=False):
    """kind: _tw_futures_kind's, or "stock" (_tw_stock_minute; lots_night unused).
    Nothing is late: the expected bar is one Blave never publishes, and `seen_iso` (the newest
    bar observed) has reached the last one before it that it does. Not quiet when the seen bar is
    itself one the model says does not exist — the calendar is wrong for this series (a holiday
    that traded, an unknown night session), so it is waited on and alerted as before."""
    try:
        seen = datetime.fromisoformat(seen_iso)
    except (TypeError, ValueError):   # None (no data yet) or a state file from elsewhere
        return False
    if kind == "stock":
        exists = lambda b: _tw_stock_bar_exists(b, td, holiday_fn)
        before = lambda b: _tw_stock_last_bar_before(b, td, holiday_fn)
    else:
        exists = lambda b: _tw_fut_bar_exists(kind, b, td, holiday_fn, lots_night)
        before = lambda b: _tw_fut_last_bar_before(kind, b, td, holiday_fn, lots_night)
    if exists(expected) or not exists(seen):
        return False
    last = before(expected)
    return last is not None and seen >= last


# api tw/sinopac/services._SCHEMA_MINUTES["1d"] = 826: a daily bar is held back until 13:46 on its own
# trading date (the label + 826 minutes), then up to 5 minutes of api cache. A strategy that joins it
# with TAIFEX's after-close data shows the bar later still (a PCR strategy computed at 14:52 on 11-03,
# TAIFEX publishes ~15:00): a bar missing past 16:00 is late, before that it is not known to be.
# The desktop's key-free bars come the next morning instead: _tw_fut_daily_due.
_TW_FUT_DAILY_DUE = timedelta(hours=16)


def _tw_fut_daily_due():
    """When a trading day's bar is due, from that day's Taipei midnight: lib.data._tw_daily_lag for the
    key-free series this tick's fetch used, 16:00 for Blave's (and from an older lib)."""
    try:
        from lib.data import _tw_daily_lag
        return _tw_daily_lag() or _TW_FUT_DAILY_DUE
    except ImportError:
        return _TW_FUT_DAILY_DUE


def _tw_fut_day_due(now, holiday_fn, due):
    """The newest trading day (Taipei date) whose bar is due at `now` (naive UTC), or None."""
    day = (now + _TPE - due).date()
    for _ in range(22):   # as _tw_fut_last_bar_before: the longest closure runs 9–12 calendar days
        if day.weekday() <= 4 and not holiday_fn(day):
            return day
        day -= timedelta(days=1)
    return None


def _tw_free_daily_due(now, holiday_fn):
    """The label (naive UTC) of the newest key-free daily bar due, when this tick's fetch used that series;
    None for Blave's bars and from an older lib."""
    try:
        from lib.data import _tw_daily_lag
        lag = _tw_daily_lag()
    except ImportError:
        return None
    day = _tw_fut_day_due(now, holiday_fn, lag) if lag else None
    return None if day is None else datetime(day.year, day.month, day.day) - _TPE


def _tw_free_daily_ready(state, observed_ts, latest, expected):
    """Every member holds the newest bar there is, no older than `expected` (the bar due), and no run has
    computed on it yet. Anything short of that is priming's, or already done."""
    fp, newest_iso = _fingerprint(latest)
    if fp is None or observed_ts < max(expected, max(latest.values())):
        return False
    if state.get("computed_fp") is not None:
        return fp != state["computed_fp"] and newest_iso >= (state.get("computed_bar") or "")
    return newest_iso > (state.get("last_processed_bar") or "")


def _tw_fut_daily_quiet(seen_iso, now, holiday_fn, due=_TW_FUT_DAILY_DUE):
    """A TAIFEX daily strategy (naive UTC `now`): `seen_iso` already holds the newest trading day
    whose bar is due. Weekends and closed days on the holiday table have no bar. Not quiet, so
    waited on and alerted as before: no data yet, a label that is not Taipei midnight (a series
    with another convention), a seen bar on a day the calendar says did not trade (the table is
    wrong), the table unreachable on a closed day. A night session belongs to the next trading
    day's bar, so it never changes the answer. Not known: a typhoon closure before Blave adds it."""
    try:
        seen = datetime.fromisoformat(seen_iso) + _TPE
    except (TypeError, ValueError):
        return False
    if (seen.hour, seen.minute, seen.second) != (0, 0, 0) or seen.weekday() > 4 or holiday_fn(seen.date()):
        return False
    day = _tw_fut_day_due(now, holiday_fn, due)
    return day is not None and seen.date() >= day


# TWSE/TPEx regular session, Taipei minutes of the day, [open, close) in minute-START labels:
# 09:00 .. 13:30 (the closing auction's own bar).
_TW_STOCK_OPEN, _TW_STOCK_CLOSE = 9 * 60, 13 * 60 + 31


def _tw_stock_minute(name):
    """A TWSE/TPEx intraday strategy: it reads fetch_twstock_ohlcv and no price fetcher outside
    the Taiwan stock session (crypto, futures, US). Text only, like _tw_stock_daily; a mixed
    strategy keeps the old alerting."""
    try:
        with open(f"strategies/{name}/strategy.py", encoding="utf-8", errors="replace") as f:
            fetchers = _price_fetchers(f.read())
    except OSError:
        return False
    return "fetch_twstock_ohlcv" in fetchers and \
        fetchers <= _TW_STOCK_DAILY_FETCHERS | {"fetch_twstock_ohlcv"}


def _tw_stock_bar_exists(bar_open, td, holiday_fn):
    """Blave publishes a TWSE minute-line bar labelled `bar_open` (naive UTC; INTERVAL under 1d).

    fetch_twstock_ohlcv labels (2330 cache, 2026-07-01..08-06 — pinned by
    tests/check_tw_stock_quiet.py): 1m by the minute START, 09:00..13:24 and 13:30 (the closing
    auction); 5m..60m bucket those on the UTC grid, labelled at the bucket start — 5m ..13:20,
    13:30; 15m ..13:30; 30m ..13:00, 13:30; 60m ..13:00 (holds 13:30). Rule: some minute of
    [09:00, 13:31) on a trading day falls in [bar_open, bar_open + td). Unlike TAIFEX there is no
    −1m: the label itself ends the wait. 13:25–13:29 (the call auction, no trades for a stock)
    count as existing: TAIEX prints them, and for a stock the wait they open ends with the 13:30
    bar a minute later. A day counts when it is a weekday off the holiday table; not known, so
    counted: a typhoon closure before Blave adds it."""
    lo = bar_open + _TPE
    hi = lo + td
    day = lo.date()
    while day <= hi.date():
        if day.weekday() <= 4:
            d = datetime(day.year, day.month, day.day)
            if lo < d + timedelta(minutes=_TW_STOCK_CLOSE) and d + timedelta(minutes=_TW_STOCK_OPEN) < hi \
                    and not holiday_fn(day):
                return True
        day += timedelta(days=1)
    return False


def _tw_stock_last_bar_before(bar_open, td, holiday_fn, days=21):
    """The newest bar on bar_open's grid before it that _tw_stock_bar_exists; None within `days`
    (as _tw_fut_last_bar_before). Day by day, newest first: the grid floor of
    min(bar_open − td, 13:30), if that bucket still reaches past 09:00."""
    epoch = datetime(1970, 1, 1)
    day = (bar_open + _TPE).date()
    for _ in range(days + 2):
        if day.weekday() <= 4:
            d = datetime(day.year, day.month, day.day) - _TPE
            cap = min(bar_open - td, d + timedelta(minutes=_TW_STOCK_CLOSE - 1))
            last = epoch + ((cap - epoch) // td) * td
            if last + td > d + timedelta(minutes=_TW_STOCK_OPEN) \
                    and last >= bar_open - timedelta(days=days) and not holiday_fn(day):
                return last
        day -= timedelta(days=1)
    return None


TW_FUT_NIGHT_KEEP_DAYS = 14   # > the longest closure (Lunar New Year, ~12 days); a strategy moved to
                              # a day-only contract stops expecting a night within two weeks


def _tw_fut_night_label(bar_open, td):
    """A bar only a stock future's 17:25–05:00 night session explains — not a day bar, and not a
    stray label between 13:45 and 17:25 that no session explains."""
    never = lambda d: False
    return _tw_fut_bar_exists("lots", bar_open, td, never, True) and \
        not _tw_fut_bar_exists("lots", bar_open, td, never, False)


def _tw_fut_lots_night(state, now):
    """The stock future's night session counts as trading: a night bar was observed within
    TW_FUT_NIGHT_KEEP_DAYS."""
    try:
        seen = datetime.fromisoformat(state.get("tw_fut_night_bar"))
    except (TypeError, ValueError):
        return False
    return now - seen <= timedelta(days=TW_FUT_NIGHT_KEEP_DAYS)


def _tw_fut_data(name):
    """Every price fetcher the strategy calls is a TAIFEX one (lib.data._price_fetcher_scan, read
    as code); unreadable source or an older lib → False, the old alerting."""
    try:
        from lib.data import _PRICE_FETCHERS, _price_fetcher_scan
        with open(f"strategies/{name}/strategy.py", encoding="utf-8", errors="replace") as f:
            names, _ = _price_fetcher_scan(f.read())
    except Exception:
        return False
    return bool(names) and all(_PRICE_FETCHERS.get(n) == "twfutures" for n in names)


# runtime/strategy_reporter._PRICE_FETCHERS' names (this process cannot import runtime;
# tests/check_tw_stock_bar_calendar pins the copies equal).
_PRICE_FETCHERS = frozenset((
    "fetch_kline", "fetch_kline_batch", "fetch_bingx_kline", "fetch_okx_kline", "fetch_bitunix_kline",
    "fetch_hyperliquid_kline",
    "fetch_twstock_price", "fetch_twstock_price_adj", "fetch_twstock_price_batch",
    "fetch_twstock_price_adj_batch", "fetch_twstock_wide", "fetch_twstock_ohlcv",
    "fetch_twfutures_ohlcv", "fetch_twfutures_ohlcv_batch", "fetch_txf_daily_public",
    "fetch_stock_futures_batch_daily",
    "fetch_usstock_price", "fetch_forex_price", "fetch_db_kline"))
# UTC-midnight trading-date labels. fetch_twstock_ohlcv is labelled at Taipei midnight and
# stays on the calendar floor.
_TW_STOCK_DAILY_FETCHERS = frozenset((
    "fetch_twstock_price", "fetch_twstock_price_adj", "fetch_twstock_price_batch",
    "fetch_twstock_price_adj_batch", "fetch_twstock_wide"))


def _price_fetchers(src):
    """The lib.data price fetchers `src` refers to — runtime/strategy_reporter._referenced_fetchers'
    rule: ast, so comments and strings never count (TEMPLATE_C names fetch_twstock_price in a
    comment); comment-stripped regex when the file does not parse."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        code = "\n".join(line.split("#", 1)[0] for line in src.splitlines())
        return set(re.findall(r"\bfetch_[a-z0-9_]+\b", code)) & _PRICE_FETCHERS
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            found.update(a.name for a in node.names)
    return found & _PRICE_FETCHERS


def _tw_stock_daily(name):
    """Every price the strategy reads is a TWSE/TPEx stock daily bar (Type A or a Type C
    universe), and it is not sized in contracts. Any other price fetcher beside them (mixed)
    keeps the calendar floor: a Taiwan strategy that also reads BTC as a feature then gets the
    old weekend alert back — wrong in the noisy direction, never a crypto bar silently skipped.
    Text and config only, like _tw_futures_kind."""
    try:
        with open(f"strategies/{name}/strategy.py", encoding="utf-8", errors="replace") as f:
            fetchers = _price_fetchers(f.read())
    except OSError:
        return False
    return bool(fetchers) and fetchers <= _TW_STOCK_DAILY_FETCHERS and not _sized_in_lots(name)


def _us_stock_daily(name):
    """Every price the strategy reads is a US daily bar (fetch_usstock_price): bars exist on NYSE
    trading days only. Text only, like _tw_stock_daily."""
    try:
        with open(f"strategies/{name}/strategy.py", encoding="utf-8", errors="replace") as f:
            fetchers = _price_fetchers(f.read())
    except OSError:
        return False
    return fetchers == {"fetch_usstock_price"}


_US_FINAL_HOUR = 17   # New York; = lib.data FEED_TIMING['usstock_price'] (tests/check_usstock_live pins it)


def _us_expected(now):
    """`now` (naive UTC) → the latest NYSE session whose bar is final, as a naive midnight — the
    label fetch_usstock_price gives it. The bar is final at 17:00 New York, so the signal runs
    then, not at the next UTC midnight the plain floor would wait for."""
    import pandas as pd
    ny = pd.Timestamp(now).tz_localize("UTC").tz_convert("America/New_York")
    day = datetime(ny.year, ny.month, ny.day)
    if ny.hour < _US_FINAL_HOUR:
        day -= timedelta(days=1)
    return _us_last_session(day)


def _us_last_session(day):
    """`day` (naive midnight) → the latest NYSE trading day at or before it (lib.data
    us_market_closed; weekends only when that lib is older). A holiday is skipped, never waited
    on: its bar does not exist, the position stays as the last session left it."""
    try:
        from lib.data import us_market_closed
    except ImportError:
        us_market_closed = lambda d: d.weekday() >= 5
    for _ in range(10):   # bounded: no NYSE closure runs this long
        if not us_market_closed(day):
            break
        day -= timedelta(days=1)
    return day


def _source_did_not_answer(exc):
    """The sentence to close the alert with when the data source did not answer this round —
    retrying can succeed — else None. UsStockNotHere (a routing refusal) subclasses
    UsStockUnavailable but repeats every run until the setup changes. One import per source: an
    older lib/data.py without the BingX name must not take the US one down with it."""
    try:
        from lib.data import UsStockNotHere, UsStockUnavailable
        if isinstance(exc, UsStockUnavailable) and not isinstance(exc, UsStockNotHere):
            return "美股日線這輪抓不到，沒有算訊號。部位維持原樣，稍後自動再試。"
    except ImportError:
        pass
    try:
        from lib.data import BingXBusy
        if isinstance(exc, BingXBusy):
            return "BingX 這輪沒回 K 線，沒有算訊號。部位維持原樣，稍後自動再試。"
    except ImportError:
        pass
    try:
        from lib.data import TwCalendarUnavailable
        if isinstance(exc, TwCalendarUnavailable):
            return str(exc)
    except ImportError:
        pass
    return None


def _clear_wait(name, state):
    """Nothing is pending on a closed day: a wait or alert left from before (holiday table
    down, an older wait_for_bar) must not date or mute the next real stall."""
    state["pending_since"] = state["stall_alert_at"] = None
    _end_feed_wait(state)
    _save_state(name, state)


def _tw_skip_weekend(day):
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _tw_skip_holidays(expected, state):
    """`expected` (a weekday) → the latest TWSE trading day at or before it, stopping at
    last_processed_bar. A day found closed is kept in state["tw_bar_map"] so the table is
    asked every TW_BAR_MAP_RECHECK_SECONDS, not every minute; a re-check that reads the table
    and no longer finds the closure (an ad-hoc row withdrawn) walks again, so `expected` is
    computed — an unreadable table keeps the map (a blip must not raise a stall alert on a
    closed day). Without a map an unknown table counts as open (the stall alert then fires as
    before)."""
    memo = state.get("tw_bar_map")
    if memo and memo[0] == expected.isoformat():
        if len(memo) > 2 and 0 <= time.time() - memo[2] < TW_BAR_MAP_RECHECK_SECONDS:
            return datetime.fromisoformat(memo[1])
        if _tw_holiday(expected.date(), unknown=None) is None:
            state["tw_bar_map"] = [memo[0], memo[1], time.time()]
            return datetime.fromisoformat(memo[1])
    day = expected
    for _ in range(31):   # bounded: a bad table must not spin the tick
        if day.isoformat() == state.get("last_processed_bar") or not _tw_holiday(day.date()):
            break
        day = _tw_skip_weekend(day - timedelta(days=1))
    if day != expected:
        state["tw_bar_map"] = [expected.isoformat(), day.isoformat(), time.time()]
    else:
        state.pop("tw_bar_map", None)
    return day


def _maybe_prime(name, state, now, expected, td, latest, straggler_symbol):
    """Priming (module docstring). Caller holds the lock and has found `expected` not in."""
    fp, newest_iso = _fingerprint(latest)
    if fp is None or isinstance(straggler_symbol, _FeedWait):
        return
    if state.get("computed_fp") is not None:
        if fp == state["computed_fp"]:
            return  # already computed on exactly this data
    elif state.get("last_processed_bar") and \
            datetime.fromisoformat(newest_iso) <= datetime.fromisoformat(state["last_processed_bar"]):
        return  # state from before priming: its last run covered this data
    if state.get("prime_tried_fp") == fp:
        return
    if member_in_grace(latest, expected, now, td):
        return
    if _tw_futures_closed(name, now):
        return  # re-checked on later ticks; the first inside the session computes
    tried, state["prime_tried_fp"] = state.get("prime_tried_fp"), fp
    ran = _run_strategy_protected(name)
    if isinstance(ran, _FeedWait):
        state["prime_tried_fp"] = tried   # not a failure: the same data may be primed again next tick
    elif ran:
        state["computed_fp"], state["computed_bar"] = fp, newest_iso
        state["computed_at"], state["computed_behind"] = time.time(), True
        state["computed_end"] = _tw_bars_end() if td < timedelta(days=1) else None
        state["lag_since"] = None
        _end_feed_wait(state)
        _gap_closed(state)
        print(f"[wait_for_bar] {name}: computed on data up to {newest_iso} "
              f"(expected {expected.isoformat()} not in yet)")
    else:
        state["last_attempt_failed_at"] = time.time()


def main():
    if len(sys.argv) < 2:
        print("usage: wait_for_bar.py <strategy_name>")
        return
    name = sys.argv[1]
    # as manager/run_strategy.sh: a strategy run is never part of an agent turn, even one started from inside it,
    # or lib/guard would hold the turn order lock for it and refuse its orders while another turn holds it
    os.environ.pop("BLAVE_TURN_INTERRUPT_FILE", None)
    os.environ.pop("BLAVE_TURN_PID", None)
    # systemctl stop / a listener restart SIGTERMs the whole cgroup: turn it into SystemExit
    # so _tick's finally releases the lock and subprocess.run() kills the strategy child with
    # us. Never delivered on Windows (TerminateProcess) — there the pid probe is the cleanup.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        _tick(name)
    except Exception as e:
        print(f"[wait_for_bar] {name}: uncaught error: {e}")
        traceback.print_exc()
        _alert_wrapper_error(name, e)


if __name__ == "__main__":
    main()
