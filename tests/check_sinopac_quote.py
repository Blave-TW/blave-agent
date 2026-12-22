"""永豐 own-account quote feed (lib/sinopac_quote) without a broker — Shioaji is faked, nothing logs in.

A. Conversion: a trade in a closing minute (13:45, 05:00, 13:30 on the contract's settlement day) folds into
   the bar ending at the bell, any other minute stays; kbars' END label → START; the same trades read as kbars
   and as ticks give the same cache rows.
B. One subscription to the series MONTH contract (never R1), the callback set once; the minute in progress at
   the subscribe is never built from ticks; one kbars call once that minute has closed (timeout under
   WORKER_STALE_S); not ok until then, ok after with the kbars rows and the tick rows joined.
C. Daily caps on disk: kbars and subscribe counts survive a restart (a new feed), stop at the cap, reset on a new
   Taipei day; a cap reached at the start serves no row before the subscription's first whole minute.
D. Holes: a trading minute with no trade for SILENT_S is not ok; a subscription that brought trades is
   re-subscribed at once, then on a spacing; the last minute before the silence and the quiet comes from kbars,
   not ok until then; a silence that ends by itself on the same subscription goes to kbars too; one that never
   brought a trade (a holiday) is not re-subscribed; a dropped tick (queue full) is not ok until kbars refills
   it; an empty or short kbars answer is not a fill, retried inside the cap and past it the rows before the gap
   are dropped; the SDK's session-down callback and a failed account read are not ok until a good read, then
   the gap goes to kbars; the subscribe cap does not stick on a subscription whose trades come back; a pending
   order request holds the kbars call.
E. The roll: the next month at 14:30 on settlement day, the old one unsubscribed, no kbars for a gap with no
   series minute; both months' rows in the snapshot. The closing minute waits CLOSE_GRACE_S. Outside the
   sessions the snapshot is `paused`. step() never raises (a subscribe that raises is the snapshot's error).
F. lib/data: 永豐's snapshot file; the cloud gate lets 永豐 and 群益 through and still not 統一; an ok snapshot
   extends Blave, a not-ok / stale one leaves the Blave series exactly as it was (the tick then waits for its
   bar), a closed session with a bad feed reads not_ok; a feed starting after Blave's last bar is no_overlap
   (measured: Blave stopped for three days → no tail).
G. Worker: the feed starts only on a live login inside _serve (never login(), --once or simulation); a feed
   whose SDK calls all raise leaves the account snapshots and the loop as they were; an unbind drops the bars;
   lib/sinopac_quote is never a module-level import (missing: no feed, the worker as before); a failed account
   read marks the feed down, a good one up.
R. Runtime: unbinding 永豐 removes the bars snapshot; the Linux cloud live tick env carries BLAVE_TW_BROKER;
   the frozen list carries lib/sinopac_quote.py.

Mutations (each turns at least one check red): tick_start without the fold; the R1 contract instead of the
month; kbars right at the subscribe (no KBARS_AFTER_S); ticks of the subscribe minute kept; ok before the
kbars call; Budget.take never refusing; Budget day ignored; _silent always False; re-subscribe without
`alive`; overflow ignored; ROLL_LEAD 0; CLOSE_GRACE_S = TICK_GRACE_S; data._tw_feed_broker cloud gate
without SINOPAC; _quote_start without the live check; kbars taken without the `need` check; a resumed silence
not sent to kbars; the newest minute kept across a gap; session_down not making the snapshot not ok; busy()
ignored; the worker's unbind not dropping the bars.

Run: cd blave-agent && .venv/bin/python tests/check_sinopac_quote.py
"""
import ast, json, os, sys, tempfile, threading, time, types
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="sinopac-quote-")
os.chdir(TMP)
os.makedirs("state", exist_ok=True)
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = TMP

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


class _E:
    def __init__(self, v):
        self.value = v


sj = types.ModuleType("shioaji")
sj.__version__ = "1.7.11"
sj.QuoteType = types.SimpleNamespace(Tick=_E("tick"), BidAsk=_E("bidask"))
sj.QuoteVersion = types.SimpleNamespace(v1=_E("v1"))
sys.modules["shioaji"] = sj

from lib import sinopac_quote as sq, twf_feed, president_contracts as pc  # noqa: E402

sq.STATE = os.path.join(TMP, "state")
sq.CALLS_PATH = os.path.join(TMP, "state", "sinopac_quote_calls.json")
TPE = sq.TAIPEI


def at(y, mo, d, h, mi, s=0):
    return datetime(y, mo, d, h, mi, s, tzinfo=TPE)


class Clock:
    def __init__(self, when):
        self.t = when.timestamp()

    def now(self):
        return datetime.fromtimestamp(self.t, TPE)

    def clock(self):
        return self.t

    def go(self, when):
        self.t = when.timestamp()


class Base:
    def __init__(self, code):
        self.code, self.target_code = code, None


def kb_of(bars):
    """[(END label aware, o, h, l, c, v)] → a KBars-shaped object (ts = ns of Taipei wall clock, no tz)."""
    epoch = datetime(1970, 1, 1)
    ts = [int((e.replace(tzinfo=None) - epoch).total_seconds() * 1e9) for e, *_ in bars]
    cols = list(zip(*[b[1:] for b in bars])) if bars else [(), (), (), (), ()]
    return types.SimpleNamespace(ts=ts, Open=list(cols[0]), High=list(cols[1]), Low=list(cols[2]),
                                 Close=list(cols[3]), Volume=list(cols[4]))


class QApi:
    def __init__(self, kbars=lambda code, start, end: [], sub_raises=None, kbars_raises=None):
        self.calls, self.cb, self.kbars_fn = [], None, kbars
        self.sub_raises, self.kbars_raises = sub_raises, kbars_raises

    def set_on_tick_fop_v1_callback(self, cb, bind=False):
        self.calls.append("cb")
        self.cb = cb

    def subscribe(self, c, quote_type=None, version=None):
        self.calls.append(("sub", c.code, getattr(quote_type, "value", None), getattr(version, "value", None)))
        if self.sub_raises:
            raise self.sub_raises

    def unsubscribe(self, c, quote_type=None, version=None):
        self.calls.append(("unsub", c.code))

    def kbars(self, c, start=None, end=None, timeout=None):
        self.calls.append(("kbars", c.code, start, end, timeout))
        if self.kbars_raises:
            raise self.kbars_raises
        return kb_of(self.kbars_fn(c.code, start, end))

    def n(self, kind):
        return sum(1 for x in self.calls if isinstance(x, tuple) and x[0] == kind)


def tick(code, wall, px, qty=1, sim=False):
    return types.SimpleNamespace(code=code, datetime=wall.replace(tzinfo=None), close=str(px), volume=qty,
                                 simtrade=sim)


def fresh():
    for p in (sq.CALLS_PATH, sq.snapshot_path()):
        if os.path.exists(p):
            os.remove(p)


def feed_for(api, clk, **kw):
    return sq.QuoteFeed(api, Base, sj, log=lambda m: None, clock=clk.clock, now=clk.now, **kw)


def snap():
    return twf_feed.read_json(sq.snapshot_path()) or {}


def labels(s):
    return [datetime.fromtimestamp(r[0], TPE).strftime("%m-%d %H:%M") for r in s.get("rows", [])]


def row_at(s, label):
    for r in s.get("rows", []):
        if datetime.fromtimestamp(r[0], TPE).strftime("%m-%d %H:%M") == label:
            return r
    return None


def write_now(feed, clk):
    feed.written_at = 0.0
    feed.step()
    return snap()


# ── A. conversion ────────────────────────────────────────────────────────────
SETTLE = pc.settlement_at(2027, 1).date()   # 2027-01-20, TXFA7's own
check(sq.tick_start(at(2026, 12, 22, 13, 45, 0), SETTLE) == at(2026, 12, 22, 13, 44)
      and sq.tick_start(at(2026, 12, 23, 5, 0, 30), SETTLE) == at(2026, 12, 23, 4, 59)
      and sq.tick_start(at(2027, 1, 20, 13, 30, 0), SETTLE) == at(2027, 1, 20, 13, 29)
      and sq.tick_start(at(2027, 1, 21, 13, 30, 0), SETTLE) == at(2027, 1, 21, 13, 30)
      and sq.tick_start(at(2026, 12, 22, 10, 7, 59), SETTLE) == at(2026, 12, 22, 10, 7),
      "closing-minute trades (13:45, 05:00, 13:30 on the contract's settlement day) fold into the bar ending "
      "at the bell; any other minute stays")
items = sq.kbars_items(kb_of([(at(2026, 12, 22, 8, 46), 1, 2, 0.5, 1.5, 7)]))
check(items and items[0][0] == at(2026, 12, 22, 8, 45) and items[0][5] == 7,
      "kbars ts (END label, Taipei wall clock ns) → the START minute 08:45 of the 08:46 bar", items)

# the same trades as kbars (END labels, the closing print in the 13:45 bar) and as ticks → the same rows
trades = [(at(2026, 12, 22, 13, 43, 10), 100, 2), (at(2026, 12, 22, 13, 43, 50), 103, 1),
          (at(2026, 12, 22, 13, 44, 20), 101, 3), (at(2026, 12, 22, 13, 45, 0), 99, 5)]
book = {}
for wall, px, q in trades:
    s0 = sq.tick_start(wall, SETTLE)
    b = book.get(s0)
    book[s0] = [px, px, px, px, q] if b is None else [b[0], max(b[1], px), min(b[2], px), px, b[4] + q]
tick_rows = twf_feed.cache_rows([(k,) + tuple(v) for k, v in book.items()], "TXFA7", at(2026, 12, 22, 14, 0), 1)
kb_rows = twf_feed.cache_rows(sq.kbars_items(kb_of([(at(2026, 12, 22, 13, 44), 100, 103, 100, 103, 3),
                                                    (at(2026, 12, 22, 13, 45), 101, 101, 99, 99, 8)])),
                              "TXFA7", at(2026, 12, 22, 14, 0), 1)
check(tick_rows == kb_rows and len(tick_rows) == 2 and tick_rows[-1][5] == 8,
      "ticks folded here = Shioaji kbars (Blave's own source) bar for bar, 13:45 closing print included",
      (tick_rows, kb_rows))

# ── B. start: subscribe, partial minute, one kbars ───────────────────────────
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))   # Tuesday, day session


def kb_day(code, start, end):
    """Every bar since yesterday's open up to the current clock's minute — the forming one too: must never be taken."""
    out, t = [], at(2026, 12, 21, 8, 46)
    while t <= clk.now().replace(second=0) + timedelta(minutes=1):
        if twf_feed.trading(t - timedelta(minutes=1)) or (t.hour, t.minute) in ((13, 45), (5, 0)):
            out.append((t, 200, 201, 199, 200, 10))
        t += timedelta(minutes=1)
    return out


api = QApi(kbars=kb_day)
f = feed_for(api, clk)
s = write_now(f, clk)
check(api.calls[:2] == ["cb", ("sub", "TXFA7", "tick", "v1")] and api.n("sub") == 1,
      "one Tick v1 subscription to the series MONTH contract (TXFA7), never TXFR1; callback set first", api.calls)
check(s.get("ok") is False and s.get("error") == sq.BACKFILL and not s.get("rows"),
      "before the window is filled: not ok (QUOTE_BACKFILL), no rows", s.get("error"))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 0, 30), 111))      # the subscribe minute: half seen
clk.go(at(2026, 12, 22, 9, 1, 5))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 1, 5), 300, 2))
s = write_now(f, clk)
check(api.n("kbars") == 0 and s.get("ok") is False, "no kbars before the subscribe minute has closed + "
      f"{sq.KBARS_AFTER_S}s (it would miss that minute)", api.calls)
check(at(2026, 12, 22, 9, 0) not in f.books.get("TXFA7", {}),
      "the half-seen subscribe minute never enters the book from ticks (a gap with no kbars later would serve it)",
      sorted(f.books.get("TXFA7", {}))[:3])
clk.go(at(2026, 12, 22, 9, 1, 25))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 1, 40), 305, 1))
s = write_now(f, clk)
kb = [c for c in api.calls if isinstance(c, tuple) and c[0] == "kbars"]
check(len(kb) == 1 and kb[0][4] == sq.KBARS_TIMEOUT_MS and sq.KBARS_TIMEOUT_MS < 30000,
      "one kbars call, with a timeout under the worker's 30 s staleness", kb)
check(s.get("ok") is True and row_at(s, "12-22 09:01") is not None and row_at(s, "12-22 09:01")[4] == 200.0
      and row_at(s, "12-21 13:45") is not None,
      "ok after: the subscribe minute's bar (09:01) is kbars' (200), never the half-seen tick (111); the window "
      "reaches back to yesterday", (s.get("error"), labels(s)[-3:]))
check(row_at(s, "12-22 09:02") is None, "the minute still trading (09:02, kbars' forming bar too) is not served")
clk.go(at(2026, 12, 22, 9, 2, 1))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 2, 0), 306, 1))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 1, 50), 999, 9, sim=True))   # inside the bar the check reads
api.cb(tick("TXFR1", at(2026, 12, 22, 9, 1, 51), 999, 9))
s = write_now(f, clk)
r = row_at(s, "12-22 09:02")
check(r == [r[0], 300.0, 305.0, 300.0, 305.0, 3] and s.get("ok") is True,
      "09:02 bar from the ticks once a later minute traded: o/h/l/c/v 300/305/300/305/3; trial match and "
      "another code dropped", r)
check(s.get("unknown_codes") == 1, "a tick of another code is counted, not used", s.get("unknown_codes"))

# ── C. caps on disk ──────────────────────────────────────────────────────────
c = sq.Budget().counts(clk.now())
check(c == {"kbars": 1, "subscribe": 1, "unsubscribe": 0}, "the day's counts are on disk", c)
twf_feed.atomic_write(sq.CALLS_PATH, {"day": "2026-12-22", "kbars": sq.KBARS_MAX_PER_DAY, "subscribe": 1})
clk2 = Clock(at(2026, 12, 22, 10, 0, 10))
api2 = QApi(kbars=kb_day)
f2 = feed_for(api2, clk2)          # a restart: the worker re-logged in
f2.step()
api2.cb(tick("TXFA7", at(2026, 12, 22, 10, 0, 40), 50))
clk2.go(at(2026, 12, 22, 10, 1, 25))
api2.cb(tick("TXFA7", at(2026, 12, 22, 10, 1, 30), 51))
clk2.go(at(2026, 12, 22, 10, 2, 5))
api2.cb(tick("TXFA7", at(2026, 12, 22, 10, 2, 1), 52))
s = write_now(f2, clk2)
check(api2.n("kbars") == 0 and api2.n("sub") == 1 and sq.Budget().counts(clk2.now())["subscribe"] == 2,
      "after a restart the day's kbars count holds: at the cap no kbars call; the subscribe is counted", api2.calls)
check(s.get("ok") is True and labels(s) == ["12-22 10:02"],
      "kbars cap reached at the start: nothing before the first whole minute is served (no hole, just shorter)",
      labels(s))
twf_feed.atomic_write(sq.CALLS_PATH, {"day": "2026-12-22", "kbars": 1, "subscribe": sq.SUBSCRIBE_MAX_PER_DAY})
api3 = QApi()
f3 = feed_for(api3, Clock(at(2026, 12, 22, 11, 0, 0)))
f3.step()
s = write_now(f3, Clock(at(2026, 12, 22, 11, 0, 0)))
check(api3.n("sub") == 0 and s.get("ok") is False and "BUDGET" in str(s.get("error")),
      "subscribe cap reached: no call, not ok", (api3.calls, s.get("error")))
check(sq.Budget().counts(at(2026, 12, 23, 9, 0)) == {"kbars": 0, "subscribe": 0, "unsubscribe": 0},
      "a new Taipei day starts from zero")
os.chmod(os.path.join(TMP, "state"), 0o500)
try:
    fresh_ok = not sq.Budget(os.path.join(TMP, "state", "nope.json")).take("kbars", at(2026, 12, 22, 9, 0))
finally:
    os.chmod(os.path.join(TMP, "state"), 0o700)
check(fresh_ok, "a count that cannot be written is a call not made")

# ── D. holes ─────────────────────────────────────────────────────────────────
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(kbars=kb_day)
f = feed_for(api, clk)
f.step()
clk.go(at(2026, 12, 22, 9, 1, 25))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 1, 2), 300))
f.step()
clk.go(at(2026, 12, 22, 9, 3, 0))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 2, 59), 301))
s = write_now(f, clk)
check(s.get("ok") is True and api.n("kbars") == 1, "steady state ok", s.get("error"))
clk.go(at(2026, 12, 22, 9, 6, 30))        # 3.5 min without a trade in the day session
s = write_now(f, clk)
check(s.get("ok") is False and api.n("sub") == 2 and ("unsub", "TXFA7") in api.calls,
      "silent past SILENT_S in a trading minute after trades came: not ok, re-subscribed (unsubscribe first)",
      (s.get("error"), api.calls[-3:]))
clk.go(at(2026, 12, 22, 9, 7, 25))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 7, 10), 310))
s = write_now(f, clk)
check(api.n("kbars") == 2 and s.get("ok") is True and row_at(s, "12-22 09:05") is not None,
      "the gap the silence left is refilled by one kbars call, then ok", (api.calls[-2:], labels(s)[-4:]))
check(row_at(s, "12-22 09:03")[4] == 200.0,
      "the last minute before the silence (maybe cut short) is kbars' (200), not the tick's (301)", row_at(s, "12-22 09:03"))
clk.go(at(2026, 12, 22, 9, 11, 0))
s = write_now(f, clk)
check(api.n("sub") == 2 and s.get("ok") is False and s.get("error") == sq.SILENT,
      f"silent again inside the spacing ({sq.RESUB_SPACING_S[0]} s after the first re-subscribe): not ok, no "
      "re-subscribe yet", (api.n("sub"), s.get("error")))
clk.go(at(2026, 12, 22, 9, 12, 10))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 12, 5), 320))
s = write_now(f, clk)
check(s.get("ok") is False and s.get("error") == sq.BACKFILL and api.n("sub") == 2,
      "trades come back on the same subscription: never ok straight away — the quiet goes to kbars first",
      s.get("error"))
clk.go(at(2026, 12, 22, 9, 13, 25))
s = write_now(f, clk)
check(api.n("kbars") == 3 and s.get("ok") is True and row_at(s, "12-22 09:10")[4] == 200.0
      and row_at(s, "12-22 09:13")[4] == 200.0,
      "…kbars fills the quiet minutes and the half-seen minute it ended in, then ok", (api.n("kbars"), labels(s)[-4:]))
clk.go(at(2026, 12, 22, 9, 22, 0))
f.step()
check(api.n("sub") == 3, "silent again past the spacing: re-subscribed", api.n("sub"))

# an empty or short kbars answer (traffic used up) is not a filled gap
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
short = {"n": 0}


def kb_short(code, s0, e0):
    short["n"] += 1
    return [] if short["n"] == 1 else [b for b in kb_day(code, s0, e0) if b[0] <= at(2026, 12, 22, 8, 59)]


api = QApi(kbars=kb_short)
f = feed_for(api, clk)
f.step()
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 0, 40), 111))
clk.go(at(2026, 12, 22, 9, 1, 25))
s = write_now(f, clk)
check(api.n("kbars") == 1 and s.get("ok") is False and "lacks" in str(s.get("error")),
      "kbars answering empty while the subscribe minute traded: not filled, not ok", s.get("error"))
clk.go(at(2026, 12, 22, 9, 3, 30))
s = write_now(f, clk)
check(api.n("kbars") == 2 and s.get("ok") is False and "lacks" in str(s.get("error")),
      "kbars stopping two minutes short of the subscribe minute: still not filled", s.get("error"))
short["n"] = 99
twf_feed.atomic_write(sq.CALLS_PATH, {**sq.Budget().counts(clk.now()), "day": "2026-12-22",
                                      "kbars": sq.KBARS_MAX_PER_DAY - 1})
clk.go(at(2026, 12, 22, 9, 5, 40))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 4, 1), 501))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 5, 1), 502))
s = write_now(f, clk)
check(api.n("kbars") == 3 and s.get("ok") is True and labels(s) == ["12-22 09:05"],
      "short again at the cap: given up — nothing before the first whole minute served, then ok (no hole)",
      (api.n("kbars"), labels(s)))

# a gap's kbars answer without the last minute seen before it (maybe cut short): not a fill
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
cut = {"before": None}
api = QApi(kbars=lambda code, s0, e0: [b for b in kb_day(code, s0, e0)
                                       if cut["before"] is None or b[0] <= cut["before"]])
f = feed_for(api, clk)
f.step()
clk.go(at(2026, 12, 22, 9, 1, 25))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 1, 1), 300))
f.step()
clk.go(at(2026, 12, 22, 9, 2, 5))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 2, 1), 301))
f.step()
cut["before"] = at(2026, 12, 22, 9, 2)          # kbars now ends with the 09:02 label: the 09:02 minute missing
clk.go(at(2026, 12, 22, 9, 6, 0))
f.step()                                         # silent → re-subscribed, gap from the 09:02 minute
clk.go(at(2026, 12, 22, 9, 7, 25))
s = write_now(f, clk)
check(api.n("sub") == 2 and s.get("ok") is False and "lacks" in str(s.get("error")),
      "a gap's kbars without the minute the last trade was in (cut short by the silence): not a fill, not ok",
      (api.n("sub"), s.get("error")))

# account reads failing / the SDK's session down: not ok; the good read after it sends the gap to kbars
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(kbars=kb_day)
api.set_session_down_callback = lambda cb: api.calls.append("down_cb") or setattr(api, "down", cb)
f = feed_for(api, clk)
f.step()
clk.go(at(2026, 12, 22, 9, 1, 25))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 1, 1), 300))
f.step()
clk.go(at(2026, 12, 22, 9, 2, 5))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 2, 1), 301))
s = write_now(f, clk)
check("down_cb" in api.calls and s.get("ok") is True, "steady (session-down callback registered)", s.get("error"))
api.down()
s = write_now(f, clk)
check(s.get("ok") is False and s.get("error") == sq.SESSION, "the SDK's session-down callback: not ok", s.get("error"))
f.session_up(clk.now())
clk.go(at(2026, 12, 22, 9, 3, 1))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 3, 0), 302))
s = write_now(f, clk)
check(s.get("ok") is False and s.get("error") == sq.BACKFILL and api.n("kbars") == 1,
      "a good read after it: the gap goes to kbars (not ok until then)", s.get("error"))
clk.go(at(2026, 12, 22, 9, 3, 25))
s = write_now(f, clk)
check(api.n("kbars") == 2 and s.get("ok") is True and row_at(s, "12-22 09:03")[4] == 200.0
      and row_at(s, "12-22 09:02")[4] == 300.0,
      "…then ok: the minute the session went down in (09:02–09:03) from kbars, the whole one before it kept",
      (row_at(s, "12-22 09:02"), row_at(s, "12-22 09:03")))
f.session_down()
s = write_now(f, clk)
check(s.get("ok") is False and s.get("error") == sq.SESSION, "the worker's failed account read: not ok", s.get("error"))

# the subscribe cap while a subscription is up: the snapshot is not stuck on it
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(kbars=kb_day)
f = feed_for(api, clk)
f.step()
clk.go(at(2026, 12, 22, 9, 1, 25))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 1, 1), 300))
f.step()
twf_feed.atomic_write(sq.CALLS_PATH, {**sq.Budget().counts(clk.now()), "day": "2026-12-22",
                                      "subscribe": sq.SUBSCRIBE_MAX_PER_DAY})
clk.go(at(2026, 12, 22, 9, 5, 0))
s = write_now(f, clk)
check(api.n("sub") == 1 and s.get("error") == sq.SILENT, "silent at the subscribe cap: no call, not ok",
      (api.n("sub"), s.get("error")))
clk.go(at(2026, 12, 22, 9, 6, 10))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 6, 1), 330))
f.step()
clk.go(at(2026, 12, 22, 9, 7, 25))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 7, 2), 331))
s = write_now(f, clk)
check(s.get("ok") is True and "BUDGET" not in str(s.get("error")),
      "trades back on the old subscription: refilled and ok, never stuck on the cap", s.get("error"))

# an order waiting: kbars waits for it
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
waiting = {"v": True}
api = QApi(kbars=kb_day)
f = feed_for(api, clk, busy=lambda: waiting["v"])
f.step()
clk.go(at(2026, 12, 22, 9, 1, 25))
f.step()
check(api.n("kbars") == 0, "an order request waiting: no kbars call in front of it")
waiting["v"] = False
clk.go(at(2026, 12, 22, 9, 1, 31))
f.step()
check(api.n("kbars") == 1, "…the kbars call once the request was taken")

# a holiday: subscribed, never a trade → silent, never re-subscribed
fresh()
clk = Clock(at(2026, 12, 25, 8, 50, 0))   # Friday, treated by the weekday table as a session
api = QApi(kbars=lambda *a: [])
f = feed_for(api, clk)
f.step()
for m in (9, 10, 11, 12):
    clk.go(at(2026, 12, 25, m, 0, 0))
    f.step()
s = write_now(f, clk)
check(api.n("sub") == 1 and s.get("ok") is False and s.get("error") == sq.SILENT,
      "a subscription that never brought a trade (a holiday) is not re-subscribed; the snapshot stays not ok",
      (api.n("sub"), s.get("error")))

# a dropped tick: not ok until kbars refills the minute
fresh()
saved = sq.QUEUE_MAX
sq.QUEUE_MAX = 3
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(kbars=kb_day)
f = feed_for(api, clk)
sq.QUEUE_MAX = saved
f.step()
clk.go(at(2026, 12, 22, 9, 1, 25))
f.step()
clk.go(at(2026, 12, 22, 9, 3, 10))
for sec in range(5):
    api.cb(tick("TXFA7", at(2026, 12, 22, 9, 3, sec), 400 + sec))
s = write_now(f, clk)
check(s.get("ok") is False and s.get("error") == sq.BACKFILL,
      "a tick dropped (queue full): not ok until refilled", s.get("error"))
clk.go(at(2026, 12, 22, 9, 5, 25))
s = write_now(f, clk)
check(api.n("kbars") == 2 and s.get("ok") is True and row_at(s, "12-22 09:04")[4] == 200.0,
      "the dropped minute comes from kbars (200), never from the ticks that made it through (400–402)",
      row_at(s, "12-22 09:04"))

# kbars failing: retried inside the cap, past it the rows before the gap are dropped
fresh()
twf_feed.atomic_write(sq.CALLS_PATH, {"day": "2026-12-22", "kbars": sq.KBARS_MAX_PER_DAY - 2, "subscribe": 0})
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(kbars_raises=TimeoutError("timed out"))
f = feed_for(api, clk)
f.step()
clk.go(at(2026, 12, 22, 9, 1, 25))
s = write_now(f, clk)
check(api.n("kbars") == 1 and s.get("ok") is False and "KBARS" in str(s.get("error")),
      "kbars raising: not ok with the error", s.get("error"))
clk.go(at(2026, 12, 22, 9, 3, 30))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 3, 1), 500))
clk.go(at(2026, 12, 22, 9, 4, 1))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 4, 0), 501))
s = write_now(f, clk)
check(api.n("kbars") == 2 and s.get("ok") is True and labels(s) == ["12-22 09:04"],
      "kbars failing up to the cap: the rows before the subscription's first whole minute are dropped, then ok "
      "(no hole)", (api.n("kbars"), labels(s)))

# ── E. roll, closing grace, outside the sessions, raising SDK ────────────────
fresh()
clk = Clock(at(2027, 1, 20, 13, 0, 10))   # settlement day of TXFA7
api = QApi(kbars=lambda code, s0, e0: [(at(2027, 1, 20, 13, 1), 7, 7, 7, 7, 1)])
f = feed_for(api, clk)
f.step()
check(("sub", "TXFA7", "tick", "v1") in api.calls, "settlement day before 13:30: the expiring month", api.calls)
clk.go(at(2027, 1, 20, 13, 1, 25))
f.step()
clk.go(at(2027, 1, 20, 13, 29, 30))
api.cb(tick("TXFA7", at(2027, 1, 20, 13, 29, 30), 600))
api.cb(tick("TXFA7", at(2027, 1, 20, 13, 30, 0), 601, 4))      # the expiring month's closing match
clk.go(at(2027, 1, 20, 13, 30, 10))
s = write_now(f, clk)
check(row_at(s, "01-20 13:30") is None, "settlement-day closing bar waits CLOSE_GRACE_S (not served at +10 s)")
clk.go(at(2027, 1, 20, 13, 30, 25))
s = write_now(f, clk)
r = row_at(s, "01-20 13:30")
check(r is not None and r[4] == 601.0 and r[5] == 5, "…and then holds the closing match (close 601, volume 5)", r)
clk.go(at(2027, 1, 20, 14, 31, 0))
nk = api.n("kbars")
f.step()
check(("unsub", "TXFA7") in api.calls and ("sub", "TXFB7", "tick", "v1") in api.calls and api.n("kbars") == nk,
      "14:30 on settlement day: TXFA7 unsubscribed, TXFB7 subscribed, no kbars (no series minute in the gap)",
      api.calls[-3:])
clk.go(at(2027, 1, 20, 15, 1, 2))
api.cb(tick("TXFB7", at(2027, 1, 20, 15, 0, 1), 700))
api.cb(tick("TXFB7", at(2027, 1, 20, 15, 1, 1), 701))
s = write_now(f, clk)
check(row_at(s, "01-20 13:30") is not None and row_at(s, "01-20 15:01") is not None and s.get("ok") is True
      and s.get("productid") == "TXFB7",
      "both months in the snapshot: TXFA7 to 13:30, TXFB7 from 15:01 (the series' own roll)", labels(s)[-3:])
clk.go(at(2026, 12, 26, 10, 0, 0))     # Saturday
s = write_now(f, clk)
check(s.get("paused") == "closed", "outside the sessions the snapshot says paused")

fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(sub_raises=RuntimeError("Token is expired person_id=A123456789"))
f = feed_for(api, clk, sanitize=lambda e: str(e).replace("A123456789", "<id>"))
raised = None
try:
    f.step()
    s = write_now(f, clk)
except Exception as e:  # noqa: BLE001
    raised = e
check(raised is None and s.get("ok") is False and "QUOTE_SUBSCRIBE" in s.get("error", "")
      and "A123456789" not in json.dumps(s),
      "a subscribe that raises is the snapshot's error (sanitized), never out of step()", (raised, s.get("error")))
n0 = api.n("sub")
clk.go(at(2026, 12, 22, 9, 3, 0))
f.step()
check(api.n("sub") == n0, "…and is not retried every step (spacing)", api.n("sub"))

# B1: settlement day — the old month stops at 13:30: no silence, no re-subscribe, one kbars, one roll
fresh()
clk = Clock(at(2027, 1, 20, 13, 0, 10))


def kb_all(code, s0, e0):
    out, t = [], at(2027, 1, 19, 8, 46)
    while t <= clk.now().replace(second=0) + timedelta(minutes=1):
        if twf_feed.trading(t - timedelta(minutes=1)):
            out.append((t, 7, 7, 7, 7, 1))
        t += timedelta(minutes=1)
    return out


api = QApi(kbars=kb_all)
f = feed_for(api, clk)
f.step()
for mm in range(1, 30):                          # the old month trades every minute up to its 13:30 close
    clk.go(at(2027, 1, 20, 13, mm, 25))
    api.cb(tick("TXFA7", at(2027, 1, 20, 13, mm, 2), 600))
    f.step()
errs = []
for hh, mm, tk in ((13, 30, True), (13, 33, False), (13, 36, False), (13, 44, False), (14, 0, False), (14, 31, False),
                   (15, 1, True), (15, 2, True)):
    clk.go(at(2027, 1, 20, hh, mm, 5))
    if tk:
        api.cb(tick("TXFA7" if hh == 13 else "TXFB7", at(2027, 1, 20, hh, mm, 1), 600))
    errs.append((f"{hh}:{mm:02d}", write_now(f, clk).get("error")))
c = sq.Budget().counts(clk.now())
check(c == {"kbars": 1, "subscribe": 2, "unsubscribe": 1} and not any(e == sq.SILENT for _, e in errs),
      "settlement day: no silence between the old month's 13:30 and the new one's 15:00; calls kbars 1 / subscribe 2 / "
      "unsubscribe 1", (c, errs))

# B2: a skipped day-session minute (ticks lost in a short reconnect, no silence) is a gap
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(kbars=kb_day)
f = feed_for(api, clk)
f.step()
clk.go(at(2026, 12, 22, 9, 1, 25))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 1, 2), 300))
f.step()
clk.go(at(2026, 12, 22, 9, 3, 2))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 3, 1), 302))     # 09:02 never came
s = write_now(f, clk)
check(s.get("ok") is False and s.get("error") == sq.BACKFILL,
      "day session: a minute skipped by the ticks (09:02) opens a gap at once, never served as a whole bar", s.get("error"))
clk.go(at(2026, 12, 22, 9, 4, 25))
s = write_now(f, clk)
check(s.get("ok") is True and row_at(s, "12-22 09:03")[4] == 200.0, "…refilled from kbars, then ok",
      row_at(s, "12-22 09:03"))
fresh()
clk = Clock(at(2026, 12, 22, 2, 0, 10))
api = QApi(kbars=kb_day)
f = feed_for(api, clk)
f.step()
clk.go(at(2026, 12, 22, 2, 1, 25))
api.cb(tick("TXFA7", at(2026, 12, 22, 2, 1, 2), 300))
f.step()
nk = api.n("kbars")
clk.go(at(2026, 12, 22, 2, 3, 2))
api.cb(tick("TXFA7", at(2026, 12, 22, 2, 3, 1), 302))
s = write_now(f, clk)
check(api.n("kbars") == nk and s.get("ok") is True, "night session: a quiet minute is not a gap (no call)", s.get("error"))

# B3: trades flowing but kbars stopping minutes before the gap's end: not a fill
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(kbars=lambda code, s0, e0: [b for b in kb_day(code, s0, e0) if b[0] <= at(2026, 12, 22, 8, 55)])
f = feed_for(api, clk)
f.step()
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 0, 40), 111))
clk.go(at(2026, 12, 22, 9, 0, 50))
f.step()
f.need.clear()                                     # the subscribe minute's own trade aside: only the tail check
clk.go(at(2026, 12, 22, 9, 1, 25))
f.alive = True
s = write_now(f, clk)
check(s.get("ok") is False and "ends before" in str(s.get("error")),
      "kbars ending before the gap's last trading minutes while trades flow: not a fill", s.get("error"))

# B8: a minute is not handed out before TICK_GRACE_S past its end (a last-second trade can still arrive)
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(kbars=kb_day)
f = feed_for(api, clk)
f.step()
clk.go(at(2026, 12, 22, 9, 1, 25))
api.cb(tick("TXFA7", at(2026, 12, 22, 9, 1, 30), 300))
f.step()
clk.go(at(2026, 12, 22, 9, 2, 3))
early = row_at(write_now(f, clk), "12-22 09:02")
clk.go(at(2026, 12, 22, 9, 2, 6))
late = row_at(write_now(f, clk), "12-22 09:02")
check(early is None and late is not None, f"the 09:01 minute waits {sq.TICK_GRACE_S} s past its end (= api stream_bars)",
      (early, late))

# B5: a count file there but unreadable: no call; the process's own count never goes down
fresh()
open(sq.CALLS_PATH, "w").write("{not json")
b5 = sq.Budget()
check(b5.take("kbars", at(2026, 12, 22, 9, 0)) is False, "count file unreadable: no call (the day's count is unknown)")
os.remove(sq.CALLS_PATH)
b5 = sq.Budget()
for _ in range(3):
    b5.take("kbars", at(2026, 12, 22, 9, 0))
twf_feed.atomic_write(sq.CALLS_PATH, {"day": "2026-12-22", "kbars": 0, "subscribe": 0})
check(b5.counts(at(2026, 12, 22, 9, 0))["kbars"] == 3, "a file that went back to 0 does not lower this process's count")

# B6: an error that only says unauthorized / forbidden is not taken as "no quote right" (the regex is narrow)
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(sub_raises=RuntimeError("403 Forbidden: Unauthorized"))
f = feed_for(api, clk)
f.step()
s = write_now(f, clk)
check(str(s.get("error")).startswith("QUOTE_SUBSCRIBE:"), "unauthorized / forbidden: a subscribe error, retried "
      "on the spacing — never QUOTE_NOT_ENABLED", s.get("error"))

# B6: a key without quote right: QUOTE_NOT_ENABLED, never retried, lib/data reads not_enabled (not an outage)
fresh()
clk = Clock(at(2026, 12, 22, 9, 0, 10))
api = QApi(sub_raises=RuntimeError("Permission denied: quote not enabled for this account"))
f = feed_for(api, clk)
f.step()
for mm in (10, 30, 59):
    clk.go(at(2026, 12, 22, 10, mm, 0))
    f.step()
s = write_now(f, clk)
check(s.get("error") == sq.NOT_ENABLED and api.n("sub") == 1,
      "a subscribe refused for no quote right: QUOTE_NOT_ENABLED, never retried this login", (s.get("error"), api.n("sub")))

# ── F. lib/data ──────────────────────────────────────────────────────────────
import pandas as pd  # noqa: E402
from lib import data, venue_traits  # noqa: E402

data._STATE_DIR = __import__("pathlib").Path(TMP) / "state"
data.is_tw_trading_day = lambda *a, **k: True
check(data._tw_feed_file(venue_traits.SINOPAC, "TXF") == "sinopac_bars_TXF_1m.json",
      "lib/data reads 永豐's own snapshot file")
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_SCHEDULED_RUN"):
    os.environ.pop(k, None)
os.environ["BLAVE_MODE"] = "live"
got = {}
for b in ("sinopac", "capital", "president"):
    os.environ["BLAVE_TW_BROKER"] = b
    got[b] = data._tw_feed_broker()
check(got == {"sinopac": "sinopac", "capital": "capital", "president": None},
      "cloud live tick: 永豐 and 群益 read their feed, 統一 still does not (spec §3 not in this round)", got)
os.environ["BLAVE_AGENT_LOCAL"] = "1"
check(data._tw_feed_broker() == "president", "desktop: 統一 as before")
os.environ.pop("BLAVE_AGENT_LOCAL")
os.environ["BLAVE_TW_BROKER"] = "sinopac"

now = time.time()
end = pd.Timestamp(int(now // 60 * 60) - 120, unit="s")     # Blave: last bar two minutes ago
hist = pd.DataFrame({"Open": 1.0, "High": 1.0, "Low": 1.0, "Close": 1.0, "Volume": 1.0},
                    index=pd.date_range(end=end, periods=30, freq="1min"))
hist.index.name = "time"


def feed_snap(ok=True, age=0, extra=2, error=None, paused=None, start_after=None):
    first = int(hist.index[-5].timestamp()) if start_after is None else start_after
    rows = [[t, 1.0, 1.0, 1.0, 1.0, 1] for t in range(first, int(hist.index[-1].timestamp()) + 60 * extra + 1, 60)]
    s0 = {"root": "TXF", "broker": "sinopac", "ok": ok, "error": error, "written_at": int(now - age), "rows": rows}
    if paused:
        s0["paused"] = paused
    twf_feed.atomic_write(os.path.join(TMP, "state", "sinopac_bars_TXF_1m.json"), s0)


def live_source():
    return json.load(open(os.path.join(TMP, "state", "twfutures_live_source.json")))


feed_snap()
out = data._with_broker_tail(hist, "TXF", "1m", ["sinopac"])
check(len(out) == len(hist) + 2 and live_source()["source"] == "sinopac",
      "an ok, fresh 永豐 snapshot adds the minutes Blave does not have yet", (len(out), live_source()))
for kw, why in (({"ok": False, "error": sq.SILENT}, "not_ok:QUOTE_SILENT"), ({"age": 120}, "stale"),
                ({"ok": False, "error": sq.BACKFILL}, "not_ok:QUOTE_BACKFILL")):
    feed_snap(**kw)
    out = data._with_broker_tail(hist, "TXF", "1m", ["sinopac"])
    check(out.equals(hist) and live_source()["source"] == "blave" and live_source()["reason"] == why,
          f"{why}: the Blave series exactly as it was — its last bar stays the last, so the tick waits for the "
          "next one (manager/wait_for_bar), never computes on an older bar", live_source())
feed_snap(ok=False, error=sq.NOT_ENABLED)
data._with_broker_tail(hist, "TXF", "1m", ["sinopac"])
check(live_source()["reason"] == "not_enabled", "QUOTE_NOT_ENABLED reads as not_enabled (setup, never a fallback notice)",
      live_source())
feed_snap(ok=False, error=sq.SILENT, paused="closed")
data._with_broker_tail(hist, "TXF", "1m", ["sinopac"])
check(live_source()["reason"].startswith("not_ok:"),
      "closed with a feed that was bad at the close: not_ok (the app must not say 永豐's quotes are in use)",
      live_source())
feed_snap(start_after=int(hist.index[-1].timestamp()) + 60, extra=3)
out = data._with_broker_tail(hist, "TXF", "1m", ["sinopac"])
check(live_source()["reason"] == "no_overlap",
      "a feed whose first bar is after Blave's last (Blave stopped longer than the 2-day window: Monday after a "
      "Friday stop) is no_overlap → Blave alone, no tail", live_source())

# ── G. worker ────────────────────────────────────────────────────────────────
from lib import sinopac_worker as w  # noqa: E402

src = open(os.path.join(ROOT, "lib", "sinopac_worker.py"), encoding="utf-8").read()
tree = ast.parse(src)
callers = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
           and any(isinstance(c, ast.Call) and getattr(c.func, "id", None) == "_quote_start" for c in ast.walk(n))}
check(callers == {"_serve"}, "the feed starts in _serve only (never login(), run_once / --once, --sim-test)", callers)
check(w._quote_start(object(), {"live": False}) is None, "a simulation login starts no feed")
top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
check(not any("sinopac_quote" in ast.unparse(n) for n in top),
      "the worker never imports lib/sinopac_quote at module level (a half-updated workspace still logs in)")
import lib as _libpkg  # noqa: E402
_saved_mod = sys.modules.get("lib.sinopac_quote")
sys.modules["lib.sinopac_quote"] = None
delattr(_libpkg, "sinopac_quote")
try:
    half = w._quote_start(object(), {"live": True})
    w._drop_snapshot()
    half_ok = half is None
except Exception as e:  # noqa: BLE001
    half_ok = e
finally:
    sys.modules["lib.sinopac_quote"] = _saved_mod
    _libpkg.sinopac_quote = _saved_mod
check(half_ok is True, "lib/sinopac_quote missing: no feed, and the worker's unbind path does not raise", half_ok)
serve = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_serve")
read_try = next(n for n in ast.walk(serve) if isinstance(n, ast.Try) and n.handlers and n.orelse
                and "read_account" in ast.unparse(n.body[0]))
check(any(isinstance(n, ast.If) and ast.unparse(n.test) == "err_kind" and "session_down" in ast.unparse(n)
          for n in ast.walk(read_try.handlers[-1]))
      and "_quote_call(feed, 'session_up')" in "\n".join(ast.unparse(b) for b in read_try.orelse),
      "only a failed read that says the session went (token, Solace down) marks the feed session_down; a good "
      "read session_up (trades arriving bring it up too — D section)")

# the scheduled-login loop (lib/sinopac_worker._serve, windows): a feed per login, stepped every pass, closed
# before each logout, the night close held until its closing bar is out; reads and orders unaffected
for name in ("OUT_PATH", "HEARTBEAT_PATH", "RETRY_PATH", "RECOVERED_PATH", "ENABLED_PATH", "WANTED_PATH",
             "STOP_PATH", "TAGS_PATH", "COUNT_PATH", "PENDING_PATH"):
    setattr(w, name, os.path.join(TMP, "state", os.path.basename(getattr(w, name))))
w.ORDERS_DIR = os.path.join(TMP, "state", "sinopac_orders")
w.REFRESH_FLAG = os.path.join(TMP, "state", "sinopac_refresh")
w.POLL_S, w.REQUEST_CHECK_S, w.LOGIN_CONFIRM_S = 0.05, 0.005, 0.0
w.sinopac_vault.bound_env = lambda k, s0: {"sinopac_api_key": "fp"}
w._bound_key = lambda: "fp"
w.contract_for = lambda api, code: Base(code)
sq.HEARTBEAT_S = 0
KEYS = {"w": ("day", "day:x", time.time() + 3600)}
w.window = lambda now=None: KEYS["w"]


class LApi:
    def __init__(self, n):
        self.n, self.logged_out = n, False

    def logout(self):
        self.logged_out = True


feeds, logins, stepped = [], [], []
_real_start = w._quote_start


class SpyFeed:
    def __init__(self, api, c):
        self.api, self.steps, self.closed, self.hold = api, 0, False, 0
        feeds.append(self)

    def step(self):
        self.steps += 1
        stepped.append(self.api.n)

    def close(self):
        self.closed = True

    def closing(self):
        if self.hold > 0:
            self.hold -= 1
            return True
        return False

    def session_down(self):
        pass

    def session_up(self):
        pass


w._quote_start = lambda api, c: SpyFeed(api, c) if c.get("live") else None


def _login(c, k=None, o=None, until=None):
    api = LApi(len(logins) + 1)
    logins.append(api)
    return api, types.SimpleNamespace(account_id="F1")


w._login_with_retry = _login
reads = {"n": 0}


def fake_read(api, acct, started=None, close=False):
    reads["n"] += 1
    return {"ok": True, "error": None, "positions": [], "query_started_at": time.time(), "margin_read_at": time.time()}


w.read_account = w.read_positions = fake_read
w.read_margin = lambda api, acct: {"margin_read_at": time.time()}
w._settle_before_logout = lambda api, acct, cur: cur
fresh()


def flip():
    time.sleep(0.25)
    feeds[-1].hold = 3                     # the bell just rang: the closing bar is still due for three passes
    KEYS["w"] = ("night", "night:x", time.time() + 3600)   # a new window: logout, a new login
    time.sleep(0.25)
    w._STOP.set()


threading.Thread(target=flip, daemon=True).start()
try:
    rc = w._serve({"sinopac_api_key": "k", "sinopac_secret_key": "s", "live": True})
finally:
    w._STOP.clear()
check(rc == 0 and len(logins) == 2 and len(feeds) == 2 and feeds[0].api is logins[0] and feeds[1].api is logins[1],
      "a new feed on every login, on that login's api", (rc, len(logins), len(feeds)))
check(feeds[0].steps > 10 and feeds[1].steps > 5, "the feed is stepped on every pass of the loop",
      [f.steps for f in feeds])
check(feeds[0].closed and logins[0].logged_out and feeds[0].hold == 0,
      "before the logout: the closing bar's hold is waited out, then the feed closed, then logged out",
      (feeds[0].closed, feeds[0].hold))
check(reads["n"] >= 2, "account reads go on beside the feed", reads["n"])
KEYS["w"] = ("post", "post:x", time.time() + 3600)
n_feeds = len(feeds)
threading.Timer(0.2, w._STOP.set).start()
try:
    w._serve({"sinopac_api_key": "k", "sinopac_secret_key": "s", "live": True})
finally:
    w._STOP.clear()
check(len(feeds) == n_feeds, "the post-close read window logs in without a feed (no subscribe, no kbars)")
w._quote_start = _real_start

# the real feed: every quote call raising leaves the loop and the reads as they were
KEYS["w"] = ("day", "day:y", time.time() + 3600)


class WApi(QApi):
    def __init__(self):
        super().__init__(sub_raises=RuntimeError("quote down"), kbars_raises=RuntimeError("quote down"))
        self.logged_out = False

    def set_on_tick_fop_v1_callback(self, cb, bind=False):
        raise AttributeError("no quote in this SDK")

    def logout(self):
        self.logged_out = True


wapi = WApi()
w._login_with_retry = lambda c, k=None, o=None, until=None: (wapi, types.SimpleNamespace(account_id="F1"))
reads["n"] = 0
threading.Timer(0.4, w._STOP.set).start()
try:
    rc = w._serve({"sinopac_api_key": "k", "sinopac_secret_key": "s", "live": True})
finally:
    w._STOP.clear()
qs = snap()
check(rc == 0 and reads["n"] >= 1 and wapi.logged_out and qs.get("ok") is False and qs.get("error"),
      "every quote call raising: the reads go on, the worker leaves normally, the quote snapshot says why",
      (rc, reads["n"], qs.get("error")))
twf_feed.atomic_write(sq.snapshot_path(), {"ok": True})
w._drop_snapshot()
check(not os.path.exists(sq.snapshot_path()), "an unbind / rebind seen by the worker drops the bars snapshot")

# QuoteFeed.closing / close
fresh()
clk = Clock(at(2026, 12, 22, 4, 59, 0))
api = QApi(kbars=kb_day)
f = feed_for(api, clk)
f.step()
held = []
for sec in (-5, 0, 25, 29, 31):
    held.append(f.closing(at(2026, 12, 22, 5, 0, 0) + timedelta(seconds=sec)))
check(held == [False, True, True, True, False], "closing(): from the bell until CLOSE_GRACE_S + 10 s", held)
clk.go(at(2026, 12, 22, 5, 0, 31))
s = f.close()
check(s.get("paused") == sq.LOGGED_OUT and snap().get("paused") == sq.LOGGED_OUT,
      "close(): the last snapshot is stamped paused: logged_out", s.get("paused"))
clk = Clock(at(2026, 12, 22, 13, 50, 5))         # the day logout: outside the feed windows, still logged_out
f = feed_for(QApi(kbars=kb_day), clk)
f.step()
check(f.close().get("paused") == sq.LOGGED_OUT, "close() at the day logout (13:50) is logged_out too, not closed")
twf_feed.atomic_write(os.path.join(TMP, "state", "sinopac_bars_TXF_1m.json"),
                      {"root": "TXF", "ok": True, "error": None, "paused": sq.LOGGED_OUT,
                       "written_at": int(at(2026, 12, 22, 5, 0, 31).timestamp()), "rows": [[1, 1, 1, 1, 1, 1]]})
_in = data._read_broker_bars("sinopac", "TXF", at(2026, 12, 22, 9, 30).timestamp())[1]
_out = data._read_broker_bars("sinopac", "TXF", at(2026, 12, 22, 6, 30).timestamp())[1]
_eve = data._read_broker_bars("sinopac", "TXF", at(2026, 12, 22, 14, 0).timestamp())[1]
check(_in == "not_ok:QUOTE_LOGGED_OUT" and _out == "paused" and _eve == "paused",
      "logged_out read in a trading minute (the next window's login failed) is not ok — counted, the fallback "
      "notice goes; outside the trading minutes it is no session", (_in, _out, _eve))

# ── R. runtime ───────────────────────────────────────────────────────────────
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import sinopac_service  # noqa: E402

ws = os.path.join(TMP, "ws")
os.makedirs(os.path.join(ws, "state"), exist_ok=True)
bars = os.path.join(ws, "state", "sinopac_bars_TXF_1m.json")
open(bars, "w").write("{}")
sinopac_service.drop(workspace=ws)
check(not os.path.exists(bars), "unbinding 永豐 (runtime sinopac_service.drop) removes the bars snapshot")
cl = open(os.path.join(ROOT, "runtime", "command_listener.py"), encoding="utf-8").read()
fn = next(n for n in ast.walk(ast.parse(cl)) if isinstance(n, ast.FunctionDef) and n.name == "_strategy_subprocess_env")
last_if = [n for n in fn.body if isinstance(n, ast.If)][-1]
check(ast.unparse(last_if.test) == "mode == 'live'" and "_sinopac_tw_flag()" in ast.unparse(last_if)
      and isinstance(fn.body[-1], ast.Return) and fn.body.index(last_if) == len(fn.body) - 2,
      "Linux cloud: the live tick env carries _sinopac_tw_flag() (the last branch, live only)", ast.unparse(last_if))
flag = next(n for n in ast.walk(ast.parse(cl)) if isinstance(n, ast.FunctionDef) and n.name == "_sinopac_tw_flag")
ns = {"sinopac_service": sinopac_service, "WORKSPACE": ws}
exec(compile(ast.Module(body=[flag], type_ignores=[]), "flag", "exec"), ns)
wanted_now = sinopac_service.wanted(ws)[0]
unbound_flag = ns["_sinopac_tw_flag"]()
open(os.path.join(ws, ".env"), "w").write("".join(f"{k}=vault:x\n" for k in sinopac_service.SECRETS))
open(os.path.join(ws, sinopac_service.WANTED), "w").write("{}")
check(ns["_sinopac_tw_flag"]() == ({"BLAVE_TW_BROKER": "sinopac"} if sinopac_service.wanted(ws)[0] else {})
      and sinopac_service.wanted(ws)[0] is True and not wanted_now and unbound_flag == {},
      "_sinopac_tw_flag: BLAVE_TW_BROKER=sinopac exactly while the 永豐 worker is wanted (none on an unbound machine)",
      (sinopac_service.wanted(ws), ns["_sinopac_tw_flag"]()))
import secret_code  # noqa: E402
check("lib/sinopac_quote.py" in secret_code.SECRET_CODE_FILES, "the frozen list carries lib/sinopac_quote.py")

print(f"\n{'ALL OK' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
