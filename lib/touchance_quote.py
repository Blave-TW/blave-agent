"""達錢 TOUCHANCE 1-minute bars for the live tick, on the Windows desktop app only:
the user's own TOUCHANCE (QuoteZMQService on this computer) answers the TXF series
month's 1K history over ZMQ; this module turns it into
state/touchance_bars_TXF_1m.json — the same one-way snapshot contract as the 統一 /
群益 ones (lib/president_quote, lib/capital_quote), read first by
lib/data._with_broker_tail. Quotes only: no order, no account read, no history
backfill for backtests (references/touchance.md).

Run as a script by runtime/touchance_local.py (this daemon's child, the workspace
venv): no argument = the worker loop; --check = the connect modal's three checks once,
one JSON line on stdout; --check --snapshot = the same checks read off the running
worker's snapshot (no second session on the same TOUCHANCE).

Conversion to the cache convention (lib/twf_feed), measured on Wei's Windows 12-03
(spec touchance-live-tail §2.1): `Date` YYYYMMDD + `Time` unpadded HHMMSS are **UTC**
and name the bar's **END** (4600 = 00:46 UTC = the 08:46 Taipei first day bar); the
night session (07:01–21:00 UTC) never crosses a UTC midnight, so its `Date` is the
UTC day it opened — neither the Taipei calendar day (統一 / 群益 use that) nor the
trading day. Rows are converted by absolute time only; twf_feed.cache_rows drops the
closing-match, settlement-day and out-of-series bars; a volume-0 bar (a minute with no trade, which the
Blave cache skips) is dropped first. Prices and volumes are strings of points and contracts, no divisor. The series month comes from
president_contracts.series_contract (not TOUCHANCE's HOT alias), so the roll is
Blave's own rule.

Safety (spec §8): host 127.0.0.1 only, the SUB port from LOGIN checked by port_int,
5 s send / receive timeouts with LINGER 0, JSON strings only (no object serialisation), every
Request checked against ALLOWED before it is sent. SessionKey, ServiceKey and
TOUCHANCE's raw replies never reach the snapshot, the status or the log.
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

import json
import threading
import time
from datetime import datetime, timedelta, timezone

if __package__ == "lib":  # never a same-named file elsewhere on sys.path
    from lib import president_contracts as pc, twf_feed
else:  # run as a script: lib/ is sys.path[0]
    import president_contracts as pc
    import twf_feed

WORKSPACE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(WORKSPACE, "state")
CACHE = os.path.join(WORKSPACE, "cache")
UTC = timezone.utc
ROOT = "TXF"
SYMBOL_ROOT = "TC.F.TWF.FITX"

HOST = "127.0.0.1"
REQ_PORT = 51237              # QuoteZMQService's REQ port (measured 12-03; whether it moves on restart is M5)
# the fixed pair of TOUCHANCE's public sample TOUCHANCE/TCPY quote_sample.py — not a user credential
APPID = "ZMQ"
SERVICE_KEY = "8076c9867a372d2a9a814ae710c256e2"
ALLOWED = frozenset({"LOGIN", "LOGOUT", "PONG", "QUERYINSTRUMENTINFO", "SUBQUOTE", "UNSUBQUOTE", "GETHISDATA"})

REQ_TIMEOUT_MS = 5000
LOGOUT_TIMEOUT_MS = 1000
POLL_S = 10                   # 1K poll spacing (spec §4.5 time budget; M2 may change it)
HEARTBEAT_S = 15              # snapshot re-stamped this often when no new row came
GRACE_S = 5                   # a minute is closed this long after its END (M2 12-03: the forming bar settles ≤ 3.3 s after)
PING_DEAD_S = 60              # no PING for this long = the link is down (M3 12-03: a PING every 20.0 s)
BACKOFF_S = (5, 10, 30, 60)
PAGE_MAX = 60
EMPTY_PAGES = 3
EMPTY_WAIT_MS = 2000
CHECK_HOURS = 26              # ③: the last closed session(s), at most ~1,100 bars
MATCH_MIN_N = 200
MATCH_OK = 0.98
MATCH_SHIFT_MAX = 0.05
NO_LIB_EXIT = 4               # = runtime/touchance_local.NO_LIB_EXIT: pyzmq missing, never restarted

NOT_RUNNING = "TC_NOT_RUNNING"
REFUSED = "TC_LOGIN_REFUSED"
NO_QUOTE = "TC_NO_QUOTE"
DOWN = "TC_DOWN"
NO_LIB = "TC_NO_LIB"


def _log(msg):
    print(f"[touchance_quote] {msg}", flush=True)


def snapshot_path(root=ROOT):
    return os.path.join(STATE, f"touchance_bars_{root}_1m.json")


class TcError(Exception):
    """A step failed with one of the TC_* codes (the only thing that leaves this module)."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Timeout(Exception):
    """The REQ socket got no reply within its timeout (the socket was rebuilt)."""


def guard(req):
    if req not in ALLOWED:
        raise RuntimeError(f"refused: {req!r} is not an allowed TOUCHANCE request")


def port_int(v):
    """1–65535 as an int, surrounding blanks allowed; anything else (a host, a colon) raises."""
    s = str(v).strip()
    if not s.isdigit():
        raise ValueError("bad port")
    p = int(s)
    if not 1 <= p <= 65535:
        raise ValueError("port out of range")
    return p


def parse_reply(raw):
    """TOUCHANCE puts a prefix in front of the JSON: everything before the first `{` goes."""
    text = (raw if isinstance(raw, str) else bytes(raw).rstrip(b"\x00").decode("utf-8", "replace"))
    i = text.find("{")
    if i < 0:
        raise ValueError("reply has no JSON")
    d = json.loads(text[i:])
    if not isinstance(d, dict):
        raise ValueError("reply is not an object")
    return d


def label_end(rec):
    """`Date` YYYYMMDD + `Time` unpadded HHMMSS (UTC, the bar's END) → aware UTC datetime; None when unreadable.
    `Date` is the UTC day: never read it as the Taipei calendar day or the trading day."""
    try:
        d = str(rec.get("Date", "")).strip()
        t = str(rec.get("Time", "")).strip()
        if not (len(d) == 8 and d.isdigit() and t.isdigit() and len(t) <= 6):
            return None
        return datetime.strptime(d + t.zfill(6), "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    except (AttributeError, ValueError):
        return None


def symbol_for(productid):
    y, m = pc.month_of(productid)
    return f"{SYMBOL_ROOT}.{y:04d}{m:02d}"


def utc_hour(t):
    return t.astimezone(UTC).strftime("%Y%m%d%H")


def _volume(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def to_cache_rows(records, productid, now):
    """HisData records → sorted cache rows [ts_end_utc, o, h, l, c, v]: back to the START minute and through
    twf_feed.cache_rows like 群益's LiveKBook; a bar is closed GRACE_S after its END. A volume-0 bar is dropped:
    TOUCHANCE fills a minute with no trade, the Blave cache skips it (M9 12-03; Wei: same as Blave)."""
    items = []
    for rec in records or []:
        end = label_end(rec) if isinstance(rec, dict) else None
        if end is None or not _volume(rec.get("Volume") or 0):
            continue
        items.append((end - timedelta(minutes=1), rec.get("Open"), rec.get("High"), rec.get("Low"),
                      rec.get("Close"), rec.get("Volume")))
    return twf_feed.cache_rows(items, productid, now - timedelta(seconds=GRACE_S), 1)


# ── chips (Wei 12-03: ship with the 1-minute bars) ─────────────────────────────
# One row per minute END in state/touchance_chips_TXF/<UTC day>.json, kept (never rolled off) from the day the
# worker first ran: [ts_end_utc, up_volume, down_volume, unch_volume, up_tick, down_tick, total_bid_count,
# total_bid_volume, total_ask_count, total_ask_volume, session]. The first five come with each 1K bar (history
# included; TOUCHANCE's own up / down split, Up + Down + Unch = Volume measured, never compared with Blave's); the
# four book totals are the session-cumulative order counts / contracts of the REALTIME push, the minute's last push
# (no history, from the first day only). `session` = trading day + D (day) / N (night): the totals restart at
# every session open. A field TOUCHANCE did not give is null. lib/data.fetch_twfutures_touchance_chips reads it.
FLOW_KEYS = ("UpVolume", "DownVolume", "UnchVolume", "UpTick", "DownTick")
BOOK_KEYS = ("TotalBidCount", "TotalBidVolume", "TotalAskCount", "TotalAskVolume")
CHIP_COLUMNS = ("up_volume", "down_volume", "unch_volume", "up_tick", "down_tick",
                "total_bid_count", "total_bid_volume", "total_ask_count", "total_ask_volume", "session")


def chip_path(day):
    return os.path.join(STATE, f"touchance_chips_{ROOT}", f"{day:%Y-%m-%d}.json")


def _num(v):
    s = str(v).strip() if v is not None else ""
    return int(s) if s.isdigit() else None


def session_of(start):
    """The session a minute (its START, any tz) trades in: 'YYYYMMDDD' / 'YYYYMMDDN' by the session's opening
    Taipei day (the night's early hours belong to the day before); None for a minute outside both."""
    t = start.astimezone(twf_feed.TAIPEI)
    hm = (t.hour, t.minute)
    if twf_feed.DAY_OPEN <= hm < twf_feed.DAY_CUT:
        return f"{t:%Y%m%d}D"
    if hm >= twf_feed.NIGHT_OPEN:
        return f"{t:%Y%m%d}N"
    if hm < twf_feed.NIGHT_CUT:
        return f"{t - timedelta(days=1):%Y%m%d}N"
    return None


def flow_items(records, productid, now):
    """{ts_end: [UpVolume, DownVolume, UnchVolume, UpTick, DownTick]} for the bars to_cache_rows keeps (volume-0,
    forming, closing-match and out-of-series bars dropped the same way); an unreadable field is None, a bar with
    none of the five is left out."""
    kept = {r[0] for r in to_cache_rows(records, productid, now)}
    out = {}
    for rec in records or []:
        end = label_end(rec) if isinstance(rec, dict) else None
        if end is None or int(end.timestamp()) not in kept:
            continue
        vals = [_num(rec.get(k)) for k in FLOW_KEYS]
        if any(v is not None for v in vals):
            out[int(end.timestamp())] = vals
    return out


class Book:
    """REALTIME pushes → the minute's last (TotalBidCount, TotalBidVolume, TotalAskCount, TotalAskVolume). A minute is
    the one the push was received in (the machine clock; TOUCHANCE's own time fields mix zones, M1); a push resent
    with the same PreciseTime and values is dropped, so an old one resent after a newer one never wins (M1: resends
    measured). A push of another symbol, or with any of the four unreadable, is skipped."""

    def __init__(self):
        self.symbol = None
        self.minute = None
        self.last = None
        self.seen = set()
        self.done = []

    def on_quote(self, quote, at):
        if not isinstance(quote, dict) or (self.symbol and quote.get("Symbol") not in (None, self.symbol)):
            return
        vals = [_num(quote.get(k)) for k in BOOK_KEYS]
        if any(v is None for v in vals):
            return
        start = at.astimezone(UTC).replace(second=0, microsecond=0)
        if start != self.minute:
            self._close()
            self.minute = start
        key = (str(quote.get("PreciseTime") or ""), tuple(vals))
        if key in self.seen:
            return
        self.seen.add(key)
        self.last = vals

    def _close(self):
        if self.minute is not None and self.last is not None:
            self.done.append((self.minute, self.last))
        self.minute, self.last, self.seen = None, None, set()

    def take(self, now):
        """The minutes closed by `now`: [(start, vals)]."""
        if self.minute is not None and now >= self.minute + timedelta(minutes=1):
            self._close()
        out, self.done = self.done, []
        return out


def book_items(closed, productid):
    """Book minutes → {ts_end: (vals, session)}: only minutes the cache has room for (no closing match, settlement
    day 13:30+ or another month's span)."""
    settle_day = pc.settlement_at(*pc.month_of(productid)).date()
    span_from, span_to = twf_feed.series_span(productid)
    out = {}
    for start, vals in closed:
        tpe = start.astimezone(twf_feed.TAIPEI)
        if not (span_from <= start < span_to) or twf_feed.in_gap(tpe, settle_day) or session_of(start) is None:
            continue
        out[int((start + timedelta(minutes=1)).timestamp())] = (list(vals), session_of(start))
    return out


def write_chips(flow=None, book=None):
    """Merge into the per-UTC-day files: flow fields from `flow`, book fields from `book`; a field not given keeps
    what the file had. Never raises (logged)."""
    by_day = {}
    for ts in set(flow or {}) | set(book or {}):
        by_day.setdefault(datetime.fromtimestamp(ts, UTC).date(), []).append(ts)
    for day, stamps in sorted(by_day.items()):
        path = chip_path(day)
        old = twf_feed.read_json(path) or {}
        rows = {int(r[0]): r for r in (old.get("rows") or []) if isinstance(r, list) and len(r) == 11}
        for ts in stamps:
            row = rows.get(ts) or [ts] + [None] * 9 + [session_of(datetime.fromtimestamp(ts - 60, UTC))]
            if flow and ts in flow:
                row[1:6] = flow[ts]
            if book and ts in book:
                row[6:10], row[10] = book[ts][0], book[ts][1]
            rows[ts] = row
        try:
            twf_feed.atomic_write(path, {"root": ROOT, "columns": ["ts"] + list(CHIP_COLUMNS),
                                         "rows": [rows[k] for k in sorted(rows)]})
        except OSError as e:
            _log(f"chip write failed: {type(e).__name__}")


# ── history backfill of the up / down split (Wei 12-03: "用戶要回測一定要有全部歷史") ──────────────────────
# Once linked, the worker walks back one UTC day at a time from yesterday to TOUCHANCE's first 1K day, in the
# background of the same loop: one request per step, never in a step that ran the live 1K poll, never when the live
# poll is due within LIVE_GUARD_S, and HIST_GAP_S between requests. Rate: the 12-03 probe paged 3 days (~3,400 bars,
# 68 pages of 50) in 2 s, ~30 ms a page; one page every 0.3 s keeps the backfill to ~10 % of what TOUCHANCE served
# then, and the whole span (~2,600 trading days × ~25 requests) to roughly 5–6 hours of background time.
# Progress is chips/_backfill.json (resumes after a restart); the book fields of these days stay null (no history).
HIST_EARLIEST = datetime(2016, 10, 1, tzinfo=UTC)   # TOUCHANCE: TXF 1K from 2016-10-01 (docs; 12-03 probe: 10-03 has bars)
HIST_GAP_S = 0.3
LIVE_GUARD_S = 1.0
HIST_EMPTY_STOP = 30          # this many calendar days in a row with no bar in either mode = before the data starts
# Continuous near-month alias. M11 (12-03): HOT has 1K with Up / Down / UnchVolume every day from 2016-10-03, rolls
# after the settlement day's 13:30 close and trades the next month from 15:01 (Blave's rule). The bare root
# TC.F.TWF.FITX is NOT the near month (no night session, other hours); HOT1 / 00 answer the instrument query but no bar.
# A day the alias answers nothing for is stitched from the month contracts (series_span) — only ever
# TC.F.TWF.FITX.<YYYYMM>, never the bare root — and from then on only those.
HIST_CONT_SYMBOL = SYMBOL_ROOT + ".HOT"


def backfill_path():
    return os.path.join(STATE, f"touchance_chips_{ROOT}", "_backfill.json")


def day_contracts(day):
    """The series months a UTC day's bars can belong to (two around a roll)."""
    start = datetime(day.year, day.month, day.day, tzinfo=UTC)
    return sorted({pc.series_contract(ROOT, start), pc.series_contract(ROOT, start + timedelta(hours=23, minutes=59))})


def stitch_flow(records, now):
    """Records of a continuous alias → flow items, each bar judged against the series month of its own START
    (Blave's roll: settlement day's expiring month to 13:30, the next one from 15:01)."""
    groups = {}
    for rec in records or []:
        end = label_end(rec) if isinstance(rec, dict) else None
        if end is not None:
            groups.setdefault(pc.series_contract(ROOT, end - timedelta(minutes=1)), []).append(rec)
    out = {}
    for pid, recs in groups.items():
        out.update(flow_items(recs, pid, now))
    return out


class Backfill:
    """One request per step() (SUBQUOTE, one GETHISDATA page or UNSUBQUOTE); the caller decides when a step may run."""

    def __init__(self, clock=time.time, now=lambda: datetime.now(UTC)):
        self.clock, self.now = clock, now
        self.next_at = 0.0
        self.gen = None
        prog = twf_feed.read_json(backfill_path()) or {}
        self.mode = prog.get("mode") if prog.get("mode") in ("cont", "month") else "cont"
        self.done = bool(prog.get("done"))
        self.empty_run = int(prog.get("empty_run") or 0)
        try:
            self.oldest = datetime.strptime(prog["oldest"], "%Y-%m-%d").replace(tzinfo=UTC)
        except (KeyError, TypeError, ValueError):
            self.oldest = None

    def status(self):
        return {"oldest": self.oldest.strftime("%Y-%m-%d") if self.oldest else None, "done": self.done,
                "mode": self.mode, "empty_run": self.empty_run, "target": HIST_EARLIEST.strftime("%Y-%m-%d"),
                "updated_at": int(time.time())}

    def _save(self):
        try:
            twf_feed.atomic_write(backfill_path(), self.status())
        except OSError as e:
            _log(f"backfill progress not written: {type(e).__name__}")

    def due(self, t):
        return not self.done and t >= self.next_at

    def step(self, client, live_symbol):
        """Run one request; TcError / Timeout go to the caller (the link resets; the day restarts later)."""
        self.next_at = self.clock() + HIST_GAP_S
        try:
            if self.gen is None:
                self.gen = self._run(live_symbol)
                next(self.gen)      # up to the first request, none sent yet
            self.gen.send(client)   # exactly one request, then on to the next one's yield
        except StopIteration:
            self.gen = None
        except BaseException:
            self.gen = None
            raise

    def _pages(self, symbol, start, end, live_symbol):
        """Generator: SUBQUOTE, the pages, UNSUBQUOTE (never the live month); yields before each request, returns the records."""
        client = yield
        d = client.call({"Request": "SUBQUOTE", "Param": {"Symbol": symbol, "SubDataType": "1K",
                                                        "StartTime": start, "EndTime": end}})
        if not _sub_ok(d):
            return None
        rows, qry, seen = [], "", set()
        for _ in range(PAGE_MAX):
            client = yield
            d = client.call({"Request": "GETHISDATA", "Param": {"Symbol": symbol, "SubDataType": "1K", "StartTime": start,
                                                              "EndTime": end, "QryIndex": qry}})
            page = d.get("HisData") if _ok(d) else None
            if not isinstance(page, list) or not page:
                break
            rows.extend(r for r in page if isinstance(r, dict))
            nxt = str(page[-1].get("QryIndex", "")) if isinstance(page[-1], dict) else ""
            if not nxt or nxt in seen:
                break
            seen.add(nxt)
            qry = nxt
        if symbol != live_symbol:
            client = yield
            client.call({"Request": "UNSUBQUOTE", "Param": {"Symbol": symbol, "SubDataType": "1K"}})
        return rows

    def _run(self, live_symbol):
        today = self.now().astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        day = (self.oldest or today) - timedelta(days=1)
        while day >= HIST_EARLIEST and not self.done:
            start, end = utc_hour(day), utc_hour(day + timedelta(days=1))
            now = self.now()
            flow = {}
            if self.mode == "cont":
                recs = yield from self._pages(HIST_CONT_SYMBOL, start, end, live_symbol)
                flow = stitch_flow(recs, now) if recs else {}
                if not flow and day.weekday() < 5:
                    month = {}
                    for pid in day_contracts(day.date()):
                        r = yield from self._pages(symbol_for(pid), start, end, live_symbol)
                        month.update(flow_items(r or [], pid, now))
                    if month:   # the alias stops short of this day: month contracts from here on
                        self.mode, flow = "month", month
            else:
                for pid in day_contracts(day.date()):
                    r = yield from self._pages(symbol_for(pid), start, end, live_symbol)
                    flow.update(flow_items(r or [], pid, now))
            if flow:
                write_chips(flow=flow)
                self.empty_run = 0
            else:
                self.empty_run += 1
            self.oldest = day
            if self.empty_run >= HIST_EMPTY_STOP or day - timedelta(days=1) < HIST_EARLIEST:
                self.done = True
            self._save()
            day -= timedelta(days=1)


def raw_last(records, now):
    """Epoch END label of the newest closed record, volume-0 bars included (None when there is none): how far the
    link has really answered. The rows drop those bars (to_cache_rows); lib/data measures 達錢's age on this, so a
    quiet night with no trade is not taken for a stalled link."""
    cut = now - timedelta(seconds=GRACE_S)
    ends = [e for e in (label_end(r) for r in records or [] if isinstance(r, dict)) if e is not None and e <= cut]
    return int(max(ends).timestamp()) if ends else None


def build_snapshot(prev, new_rows, productid, now, conn, last_poll_ok_at, error=None, raw_last_label=None):
    prev = prev if isinstance(prev, dict) else {}
    now_epoch = int(now.timestamp())
    rows = twf_feed.merge_rows(prev.get("rows"), new_rows, now_epoch)
    if error is None and conn != "subscribed":
        error = DOWN
    return {"root": ROOT, "broker": "touchance", "productid": productid, "source": "1k", "label": "end",
            "written_at": int(time.time()), "ok": error is None, "error": error,
            "earliest": rows[0][0] if rows else None, "latest": rows[-1][0] if rows else None,
            "rows": rows, "conn": conn, "last_poll_ok_at": int(last_poll_ok_at) if last_poll_ok_at else None,
            "raw_last_label": _newer(prev.get("raw_last_label"), raw_last_label)}


def _newer(a, b):
    vals = [int(v) for v in (a, b) if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return max(vals) if vals else None


def write_snapshot(snap, root=ROOT):
    try:
        twf_feed.atomic_write(snapshot_path(root), snap)
    except OSError as e:
        _log(f"snapshot write failed: {type(e).__name__}")
    return snap


def pause(reason, root=ROOT, conn=None):
    """Outside the feed windows: re-stamp the last snapshot (rows, ok and error kept) with `paused`, whatever
    state the link is in — the reader then says "market closed", never "feed down". `conn` (the link's state now)
    lets the data page tell "connected, market closed" from "TOUCHANCE closed"."""
    snap = twf_feed.read_json(snapshot_path(root)) or {
        "root": root, "broker": "touchance", "productid": None, "source": "1k", "label": "end",
        "ok": False, "error": None, "earliest": None, "latest": None, "rows": []}
    snap["paused"] = reason
    snap["written_at"] = int(time.time())
    if conn is not None:
        snap["conn"] = conn
    return write_snapshot(snap, root)


# ── the ZMQ link ───────────────────────────────────────────────────────────────

class Client:
    """One TOUCHANCE session: a REQ socket to REQ_PORT and, after LOGIN, a SUB socket to the SubPort it named.
    `zmq` is the pyzmq module (tests hand in a fake). One thread only: ZMQ sockets do not cross threads."""

    def __init__(self, zmq, ctx, clock=time.time, port=REQ_PORT):
        self.zmq, self.ctx, self.clock = zmq, ctx, clock
        self.port = port_int(port)
        self.req = self.sub = None
        self.key = None
        self.last_ping = None
        self.on_push = None
        self._new_req()

    def _new_req(self):
        if self.req is not None:
            self.req.close(linger=0)
        s = self.ctx.socket(self.zmq.REQ)
        s.setsockopt(self.zmq.RCVTIMEO, REQ_TIMEOUT_MS)
        s.setsockopt(self.zmq.SNDTIMEO, REQ_TIMEOUT_MS)
        s.setsockopt(self.zmq.LINGER, 0)
        s.connect("tcp://%s:%d" % (HOST, self.port))
        self.req = s

    def call(self, obj, timeout_ms=None):
        guard(obj.get("Request"))
        if self.key and obj["Request"] != "LOGIN":
            obj = dict(obj, SessionKey=self.key)
        if timeout_ms is not None:
            self.req.setsockopt(self.zmq.RCVTIMEO, timeout_ms)
            self.req.setsockopt(self.zmq.SNDTIMEO, timeout_ms)
        try:
            self.req.send_string(json.dumps(obj))
            return parse_reply(self.req.recv())
        except self.zmq.Again:
            self._new_req()   # a REQ socket that missed its reply is stuck in the wrong state
            raise Timeout(obj["Request"])

    def login(self):
        """→ None, or raises TcError: no answer = TOUCHANCE not running; Success ≠ OK or a bad SubPort = refused."""
        try:
            d = self.call({"Request": "LOGIN", "Param": {"SystemName": APPID, "ServiceKey": SERVICE_KEY}})
        except Timeout:
            raise TcError(NOT_RUNNING)
        except ValueError:
            raise TcError(REFUSED)
        if d.get("Success") != "OK" or not d.get("SessionKey"):
            raise TcError(REFUSED)
        try:
            sub_port = port_int(d.get("SubPort"))
        except ValueError:
            raise TcError(REFUSED)
        self.key = str(d["SessionKey"])
        self.sub = self.ctx.socket(self.zmq.SUB)
        self.sub.setsockopt(self.zmq.LINGER, 0)
        self.sub.connect("tcp://%s:%d" % (HOST, sub_port))
        self.sub.setsockopt_string(self.zmq.SUBSCRIBE, "")
        self.last_ping = self.clock()

    def drain(self, wait_ms=0):
        """Every queued SUB message first (a PING answered with PONG at once), then wait up to wait_ms for one more.
        Any other push goes to on_push (the REALTIME book); a failing callback never breaks the link."""
        if self.sub is None:
            return
        end = self.clock() + wait_ms / 1000.0
        while True:
            if not self.sub.poll(max(0, int((end - self.clock()) * 1000))):
                return   # the poll itself waited out what was left
            try:
                msg = parse_reply(self.sub.recv())
            except ValueError:
                continue
            if msg.get("DataType") == "PING":
                self.last_ping = self.clock()
                self.call({"Request": "PONG", "ID": "TC"})
            elif self.on_push is not None:
                try:
                    self.on_push(msg)
                except Exception:  # noqa: BLE001
                    pass

    def close(self):
        """LOGOUT first (best effort, short timeout), then both sockets: TOUCHANCE keeps no orphaned session."""
        if self.key:
            try:
                self.call({"Request": "LOGOUT"}, timeout_ms=LOGOUT_TIMEOUT_MS)
            except Exception:  # noqa: BLE001 — best effort
                pass
            self.key = None
        for s in (self.req, self.sub):
            if s is not None:
                try:
                    s.close(linger=0)
                except Exception:  # noqa: BLE001
                    pass
        self.req = self.sub = None


def _ok(d):
    return d.get("Success", "OK") == "OK"


def _sub_ok(d):
    """A SUBQUOTE for a symbol this session already subscribed answers Success: Fail, ErrMsg: Already sub, and the
    data keeps coming (M2 12-03): harmless."""
    return _ok(d) or str(d.get("ErrMsg", "")).strip().lower() == "already sub"


def fetch(client, symbol, start, end, subscribe):
    """1K records for [start, end] (UTC hour strings), paged by QryIndex; SUBQUOTE first when `subscribe`.
    The SUB queue is drained between pages (PING answered mid-walk). Raises TcError(NO_QUOTE) on a refusal."""
    if subscribe:
        d = client.call({"Request": "SUBQUOTE", "Param": {"Symbol": symbol, "SubDataType": "1K",
                                                        "StartTime": start, "EndTime": end}})
        if not _sub_ok(d):
            raise TcError(NO_QUOTE)
    rows, qry, seen, empty = [], "", set(), 0
    for _ in range(PAGE_MAX):
        client.drain()
        d = client.call({"Request": "GETHISDATA", "Param": {"Symbol": symbol, "SubDataType": "1K", "StartTime": start,
                                                          "EndTime": end, "QryIndex": qry}})
        if not _ok(d):
            raise TcError(NO_QUOTE)
        page = d.get("HisData") or []
        if not isinstance(page, list):
            page = []
        if not page:
            if rows or empty >= EMPTY_PAGES:
                break
            empty += 1
            client.drain(EMPTY_WAIT_MS)
            continue
        rows.extend(r for r in page if isinstance(r, dict))
        nxt = str(page[-1].get("QryIndex", "")) if isinstance(page[-1], dict) else ""
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        qry = nxt
    return rows


# ── the worker loop ────────────────────────────────────────────────────────────

class Feed:
    """The link state machine (spec §4.4): out → logged in → subscribed; any failure closes the session (LOGOUT,
    both sockets) and waits 5 → 10 → 30 → 60 s. Outside the feed windows the snapshot is only re-stamped
    `paused` and nothing is polled; a held session keeps answering PING."""

    def __init__(self, zmq, clock=time.time, now=lambda: datetime.now(UTC), log=_log):
        self.zmq, self.clock, self.now, self.log = zmq, clock, now, log
        self.ctx = zmq.Context()
        self.client = None
        self.state = "out"            # out | in | subscribed
        self.error = None
        self.retries = 0
        self.next_try = 0.0
        self.productid = None
        self.sub_end = None           # the EndTime hour the current SUBQUOTE covers
        self.last_poll_at = 0.0
        self.last_poll_ok_at = None
        self.written_at = 0.0
        self.said = None
        self.book = Book()
        self.backfill = Backfill(clock=clock, now=now)

    def _say(self, msg):
        if msg != self.said:
            self.log(msg)
            self.said = msg

    def _reset(self, code):
        if self.client is not None:
            self.client.close()
        self.client, self.state, self.error = None, "out", code
        self.sub_end = None
        d = BACKOFF_S[min(self.retries, len(BACKOFF_S) - 1)]
        self.retries += 1
        self.next_try = self.clock() + d
        self._say(f"link {code}, retry in {d}s")

    def _login(self):
        self.client = Client(self.zmq, self.ctx, self.clock)
        self.client.on_push = self._on_push
        try:
            self.client.login()
        except TcError as e:
            self._reset(e.code)
            return
        self.state, self.error = "in", None
        self._say("logged in")

    def _on_push(self, msg):
        if msg.get("DataType") == "REALTIME":
            self.book.on_quote(msg.get("Quote"), self.now())

    def _realtime(self, op, pid):
        """SUBQUOTE / UNSUBQUOTE the REALTIME push of `pid` (the book totals only — liveness never looks at it).
        A refusal only costs the book; Already sub is fine (M2)."""
        try:
            d = self.client.call({"Request": op, "Param": {"Symbol": symbol_for(pid), "SubDataType": "REALTIME"}})
        except Timeout:
            raise TcError(DOWN)
        if op == "SUBQUOTE" and not _sub_ok(d):
            self._say("REALTIME refused: no book totals")

    def _since(self, pid, now):
        since = max(now - timedelta(days=twf_feed.KEEP_DAYS), twf_feed.series_span(pid)[0] - timedelta(minutes=1))
        prev = twf_feed.read_json(snapshot_path()) or {}
        rows = prev.get("rows") or []
        if rows and isinstance(rows[-1], list) and prev.get("productid") == pid:
            # from the last row's START minute, one bar earlier again (overlap of one)
            since = max(since, datetime.fromtimestamp(rows[-1][0], UTC) - timedelta(minutes=2))
        return since, prev

    def _poll(self, now):
        """One 1K poll → True when a row the snapshot did not have came in (written at once)."""
        pid = pc.series_contract(ROOT, now)
        rolled = self.productid is not None and pid != self.productid
        if rolled:
            try:
                self.client.call({"Request": "UNSUBQUOTE", "Param": {"Symbol": symbol_for(self.productid),
                                                                    "SubDataType": "1K"}})
            except Timeout:
                raise TcError(DOWN)
            self._realtime("UNSUBQUOTE", self.productid)
            self.sub_end = None
        book_sub = self.state == "in" or rolled
        since, prev = self._since(pid, now)
        start, end = utc_hour(since), utc_hour(now + timedelta(hours=1))
        subscribe = self.state == "in" or self.sub_end is None or end > self.sub_end
        try:
            records = fetch(self.client, symbol_for(pid), start, end, subscribe)
        except Timeout:
            raise TcError(DOWN)
        if subscribe:
            self.sub_end = end
        if book_sub:
            self._realtime("SUBQUOTE", pid)
            self.book.symbol = symbol_for(pid)
        self.state, self.productid, self.retries = "subscribed", pid, 0
        self.last_poll_ok_at = self.clock()
        new = to_cache_rows(records, pid, now)
        have = {r[0] for r in (prev.get("rows") or []) if isinstance(r, list) and r}
        raw = raw_last(records, now)
        snap = build_snapshot(prev, new, pid, now, "subscribed", self.last_poll_ok_at, raw_last_label=raw)
        # a new row, or a new volume-0 bar (the link moved on): written at once, not on the heartbeat
        fresh = any(r[0] not in have for r in new) or snap["raw_last_label"] != prev.get("raw_last_label")
        if fresh or prev.get("productid") != pid or not prev.get("ok") or prev.get("paused"):
            write_snapshot(snap)
            self.written_at = self.clock()
        if any(r[0] not in have for r in new):
            write_chips(flow=flow_items(records, pid, now))
        self.error = None
        self._say("subscribed")
        return fresh

    def write(self, now):
        self.written_at = self.clock()
        if not twf_feed.in_session(now.astimezone(twf_feed.TAIPEI)):
            return pause("closed", conn=self.state)
        prev = twf_feed.read_json(snapshot_path())
        pid = self.productid or pc.series_contract(ROOT, now)
        conn = self.state if self.state == "subscribed" else "down"
        return write_snapshot(build_snapshot(prev, [], pid, now, conn, self.last_poll_ok_at, self.error))

    def step(self):
        now, t = self.now(), self.clock()
        session = twf_feed.in_session(now.astimezone(twf_feed.TAIPEI))
        try:
            if self.client is not None and self.state != "out":
                self.client.drain()
                if t - (self.client.last_ping or t) > PING_DEAD_S:
                    raise TcError(DOWN)
            if self.state == "out" and t >= self.next_try:
                self._login()
                if self.state == "out" and session:
                    self.write(now)       # TC_NOT_RUNNING / TC_LOGIN_REFUSED reach the reader at once
            polled = False
            if session and self.state in ("in", "subscribed") and t - self.last_poll_at >= POLL_S:
                self.last_poll_at = t
                polled = True
                self._poll(now)
            # history backfill: never in a step that polled, never when the live poll is about due (in a session)
            if not polled and self.state in ("in", "subscribed") and self.backfill.due(t) \
                    and not (session and t - self.last_poll_at >= POLL_S - LIVE_GUARD_S):
                self.backfill.step(self.client, symbol_for(self.productid) if self.productid else None)
        except TcError as e:
            self._reset(e.code)
            if session:
                self.write(now)
        except Timeout:
            self._reset(DOWN)
            if session:
                self.write(now)
        closed = self.book.take(now)
        if closed and self.productid:
            write_chips(book=book_items(closed, self.productid))
        if t - self.written_at >= HEARTBEAT_S:
            self.write(now)

    def wait(self, ms=1000):
        """Up to `ms` on the SUB socket (a PING answered as it lands), or a plain sleep while logged out."""
        if self.client is not None and self.client.sub is not None:
            try:
                self.client.drain(ms)
                return
            except (TcError, Timeout):
                self._reset(DOWN)
                return
        time.sleep(ms / 1000.0)

    def close(self):
        if self.client is not None:
            self.client.close()
            self.client = None
        try:
            self.ctx.term()
        except Exception:  # noqa: BLE001
            pass


# ── the connect modal's checks (--check) ───────────────────────────────────────

def blave_rows(since_epoch, cache_dir=None):
    """The local Blave TXF 1m cache from `since_epoch` as [ts_end_utc, o, h, l, c, v]; [] when there is none.
    Read straight from the parquet files lib/data writes (cache/twfutures3_1m_TXF/<YYYY-MM>.parquet, naive UTC
    END labels): this process never imports lib/data, and nothing is downloaded for the check."""
    base = os.path.join(cache_dir or CACHE, "twfutures3_1m_TXF")
    try:
        names = sorted(n for n in os.listdir(base) if n.endswith(".parquet") and len(n) == 15)
    except OSError:
        return []
    floor = datetime.fromtimestamp(since_epoch, UTC).strftime("%Y-%m")
    names = [n for n in names if n[:7] >= floor]
    if not names:
        return []
    try:
        import pandas as pd
    except ImportError:
        return []
    out = []
    for n in names:
        try:
            df = pd.read_parquet(os.path.join(base, n))
        except Exception:  # noqa: BLE001 — a half-written month is skipped, never fatal
            continue
        idx = pd.to_datetime(df.index)
        if getattr(idx, "tz", None) is not None:
            idx = idx.tz_convert("UTC").tz_localize(None)
        ts = idx.as_unit("s").asi8.tolist()
        for i, t in enumerate(ts):
            if t >= since_epoch:
                r = df.iloc[i]
                out.append([int(t), float(r["Open"]), float(r["High"]), float(r["Low"]), float(r["Close"]),
                            float(r.get("Volume", 0) or 0)])
    return out


def compare(tc_rows, bl_rows):
    """③: (verdict, n, rate). n = minutes both have; rate = share whose O/H/L/C are equal; `skip` under
    MATCH_MIN_N; `ok` needs rate ≥ MATCH_OK and, shifted one minute, a match rate under MATCH_SHIFT_MAX (a flat
    stretch would otherwise pass a whole-bar label error)."""
    bl = {int(r[0]): r for r in bl_rows}

    def same(a, b):
        return all(abs(float(a[i]) - float(b[i])) < 1e-6 for i in range(1, 5))

    ov = [r for r in tc_rows if int(r[0]) in bl]
    if len(ov) < MATCH_MIN_N:
        return "skip", len(ov), None
    rate = sum(1 for r in ov if same(r, bl[int(r[0])])) / len(ov)
    shifted = [r for r in tc_rows if int(r[0]) - 60 in bl]
    shift_rate = (sum(1 for r in shifted if same(r, bl[int(r[0]) - 60])) / len(shifted)) if shifted else 0.0
    verdict = "ok" if rate >= MATCH_OK and shift_rate < MATCH_SHIFT_MAX else "bad"
    return verdict, len(ov), round(rate, 4)


def _match_into(out, rows, now, cache_dir):
    since = int(now.timestamp()) - CHECK_HOURS * 3600
    verdict, n, rate = compare([r for r in rows if r[0] >= since], blave_rows(since, cache_dir))
    out["match"], out["match_n"] = verdict, n
    if rate is not None:
        out["match_rate"] = rate


def check_live(zmq, now=None, cache_dir=None, clock=time.time):
    """--check with no worker running: its own session, closed (LOGOUT) before returning."""
    now = now or datetime.now(UTC)
    out = {"at": int(time.time()), "alive": "fail", "quote": None, "match": "skip"}
    if zmq is None:
        out["why"] = NO_LIB
        return out
    ctx = zmq.Context()
    client = None
    try:
        client = Client(zmq, ctx, clock)
        try:
            client.login()
        except TcError as e:
            out["why"] = e.code
            return out
        out["alive"] = "ok"
        pid = pc.series_contract(ROOT, now)
        try:
            records = fetch(client, symbol_for(pid), utc_hour(now - timedelta(hours=CHECK_HOURS)),
                            utc_hour(now + timedelta(hours=1)), True)
        except (TcError, Timeout):
            records = []
        rows = to_cache_rows(records, pid, now)
        if not rows:
            out["quote"], out["why"] = "fail", NO_QUOTE
            return out
        out["quote"], out["price"], out["price_at"] = "ok", rows[-1][4], rows[-1][0]
        _match_into(out, rows, now, cache_dir)
        return out
    finally:
        if client is not None:
            client.close()
        try:
            ctx.term()
        except Exception:  # noqa: BLE001
            pass


def check_snapshot(now=None, cache_dir=None):
    """--check --snapshot: the running worker's snapshot answers ① and ②, its rows ③ — no LOGIN."""
    now = now or datetime.now(UTC)
    out = {"at": int(time.time()), "alive": "fail", "quote": None, "match": "skip"}
    snap = twf_feed.read_json(snapshot_path())
    if not snap:
        out["why"] = NOT_RUNNING
        return out
    if not snap.get("ok"):
        out["why"] = str(snap.get("error") or NOT_RUNNING)[:32]
        return out
    out["alive"] = "ok"
    rows = [r for r in (snap.get("rows") or []) if isinstance(r, list) and len(r) == 6]
    if not rows:
        out["quote"], out["why"] = "fail", NO_QUOTE
        return out
    out["quote"], out["price"], out["price_at"] = "ok", rows[-1][4], rows[-1][0]
    _match_into(out, rows, now, cache_dir)
    return out


def _import_zmq():
    try:
        import zmq
        return zmq
    except ImportError:
        return None


def _stop_on_stdin_close(flag):
    """The daemon closes our stdin to ask us to stop (the LOGOUT then still goes out on Windows, where the kill
    that follows cannot be caught)."""
    def watch():
        try:
            while sys.stdin.buffer.read(1024):
                pass
        except (OSError, ValueError, AttributeError):
            return
        flag.set()
    threading.Thread(target=watch, daemon=True, name="stdin-watch").start()


def main(argv):
    if "--check" in argv:
        out = check_snapshot() if "--snapshot" in argv else check_live(_import_zmq())
        print(json.dumps(out), flush=True)
        return 0
    zmq = _import_zmq()
    if zmq is None:
        _log("pyzmq is not installed")
        return NO_LIB_EXIT
    stop = threading.Event()
    try:
        import signal
        signal.signal(signal.SIGTERM, lambda *a: stop.set())
    except (ValueError, OSError, AttributeError):
        pass
    if "--stdin-stop" in argv:
        _stop_on_stdin_close(stop)
    feed = Feed(zmq)
    try:
        while not stop.is_set():
            try:
                feed.step()
            except Exception as e:  # noqa: BLE001 — a bug in one step never ends the worker
                feed._say(f"step failed: {type(e).__name__}")
                feed._reset(DOWN)
            feed.wait(1000)
    finally:
        feed.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
